"""Install, activate or add the adapter files of the Sync image at each start (spec 031, FR-031, FR-032, FR-032a).

The Sync image holds adapter files under ``/opt/infrahub-sync/adapters/``, and the image build wrote
the name, the version and the SHA-256 of each of them to ``/opt/infrahub-sync/image_adapters.json``.
The bootstrap job calls :func:`register_image_adapters` once at each start, so that a new deployment
has one active version of each adapter of its image with no action from an administrator and no
access to a package index (FR-031), and an upgraded deployment gets the versions of its new image.

contracts/adapter-file.md, "The adapter files that a start installs or adds", is the rule:

1. A file whose SHA-256 the list does not hold is skipped, with one log line. A derived image or a
   mounted directory can add a file; only the list that the image build wrote makes a start install
   or add one. No setting changes where that list is read (decision 4).
2. The file passes the checks that an install applies to a file (``adapter_checks``): the archive,
   the declaration, ``sync_versions`` and the libraries. The limits on the archive are the defaults,
   which are also the limits of the build that made the file. The declaration must state the name
   and the version that the list states for the SHA-256 of the file.
3. A name and version that has a row in the state ``removed`` is left as it is, so a version that
   an administrator removed, or whose file was removed automatically, is never added again. When a
   row holds another checksum, one log line says so: a version does not change (FR-014).
4. Otherwise, by the start rule (decision E): when the adapter has no active version, or its active
   version cannot run under this Sync release, the file is stored, recorded with the origin
   ``image`` and made active, validated and warned as an install is, with the history action
   ``start`` and the event ``adapter.installed``. A ``registered`` row with the same checksum is
   made active as it is. Otherwise the file is stored and recorded as a kept version that is not
   active, and a version ordered after the active version is logged as a newer maintained version.
5. After each new row, the versions that FR-058 no longer keeps are removed, each with the event
   ``adapter.removed`` by ``sync:expiry``, as after an install.

The versions of one adapter are handled from the highest to the lowest, so a new deployment whose
image carries two versions of an adapter activates the highest one and keeps the other.

The start decides which adapter version runs: decision E reverses the rule that bootstrap decides
nothing about configurations (research R25). It changes no configuration version and registers none.
It is safe to repeat: a second call with the same image finds each row and writes nothing.

A failure on one file does not stop the others. Each failure is logged with its code, and the result
counts it, so that the bootstrap job can refuse to complete. No log line holds content of a file
other than names, versions and checksums.

The actor of these actions is :data:`BOOTSTRAP_ACTOR`. It is no account: the Sync API refuses a
request whose credential resolves to it.
"""

from __future__ import annotations

import hashlib
import platform
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Final

import structlog
from packaging.version import InvalidVersion, Version
from pydantic import ValidationError

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries, target_of
from infrahub_sync.adapter_files.names import image_adapter_files
from infrahub_sync.product_store import AdapterFileStoreError, AdapterVersionExistsError
from infrahub_sync.product_store.adapter_installs import EXPIRY_ACTOR, EXPIRY_REASON

from .adapter_checks import AdapterFileRefusedError, check_adapter_file
from .adapter_health import is_ordered_after, version_causes
from .events import ADAPTER_INSTALLED, ADAPTER_REMOVED, adapter_event

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import datetime

    from infrahub_sync.adapter_files.archive import ArchiveLimits
    from infrahub_sync.adapter_files.libraries import ProvidedLibraries, Target
    from infrahub_sync.adapter_files.names import ImageAdapterFile
    from infrahub_sync.product_store import (
        AdapterVersion,
        AdapterVersionChange,
        AuditEvent,
        NewAdapterVersion,
        ProductProjection,
    )
    from infrahub_sync.product_store.adapter_installs import AdapterAction

logger = structlog.get_logger(__name__)

# The actor of the actions of a start; never an account. The Sync API refuses a request whose
# credential resolves to it, and shows it as `BOOTSTRAP_DISPLAY_NAME` (data-model.md).
BOOTSTRAP_ACTOR: Final = "sync:bootstrap"
BOOTSTRAP_DISPLAY_NAME: Final = "Sync (start)"
BOOTSTRAP_START_OPERATION: Final = "adapter-start"
# Where the Sync image holds its adapter files (`development/Dockerfile`).
IMAGE_ADAPTERS_DIRECTORY: Final = Path("/opt/infrahub-sync/adapters")
ADAPTER_FILE_PATTERN: Final = "*.adapter.zip"

# The codes of the failures that are not a check of `contracts/adapter-file.md`.
FILE_UNREADABLE: Final = "adapter-file-unreadable"
FILE_TOO_LARGE: Final = "adapter-file-too-large"
DECLARATION_INVALID: Final = "adapter-declaration-invalid"
LIST_MISMATCH: Final = "image-adapter-list-mismatch"
OBJECT_STORE_UNAVAILABLE: Final = "object-store-unavailable"
PRODUCT_STORE_UNAVAILABLE: Final = "product-store-unavailable"

_CHUNK_BYTES: Final = 1024 * 1024
_NEXT_ACTION: Final = "make it active with `infrahub-sync adapters activate`"


@dataclass(frozen=True)
class ImageAdaptersResult:
    """What one call of :func:`register_image_adapters` did.

    ``registered`` holds ``<name>@<version>`` for each adapter version that the call recorded: made
    active, or added as a kept version. ``activated`` holds each version that the call made active,
    a new one or a kept one. ``present`` counts the files that the call left as they were: their
    name and version had a row already. ``not_listed`` counts the files that the list of the image
    does not hold. ``failed`` counts the files that could not be handled; each has one log line
    with its code.
    """

    registered: tuple[str, ...] = ()
    activated: tuple[str, ...] = ()
    present: int = 0
    not_listed: int = 0
    failed: int = 0


class _FileFailedError(Exception):
    """One file cannot be handled. ``code`` names the cause; the name and the version are known or ``None``."""

    def __init__(self, code: str, *, name: str | None = None, version: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.name = name
        self.version = version


@dataclass(frozen=True)
class _Candidate:
    """A listed file that passed the checks: its path, its checksum and its record."""

    path: Path
    checksum: str
    new: NewAdapterVersion


def _file_sha256(path: Path) -> str:
    """Return the SHA-256 of a file, read in chunks.

    Raises:
        _FileFailedError: ``adapter-file-unreadable``.
    """
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(_CHUNK_BYTES):
                digest.update(chunk)
    except OSError:
        raise _FileFailedError(FILE_UNREADABLE) from None
    return digest.hexdigest()


def _file_bytes(path: Path, checksum: str, limits: ArchiveLimits) -> bytes:
    """Return the bytes of a listed file, when they are within the file limit and still have ``checksum``.

    Raises:
        _FileFailedError: ``adapter-file-too-large`` or ``adapter-file-unreadable``.
    """
    try:
        with path.open("rb") as handle:
            data = handle.read(limits.max_file_bytes + 1)
    except OSError:
        raise _FileFailedError(FILE_UNREADABLE) from None
    if len(data) > limits.max_file_bytes:
        raise _FileFailedError(FILE_TOO_LARGE)
    if hashlib.sha256(data).hexdigest() != checksum:
        # The file changed between two reads.
        raise _FileFailedError(FILE_UNREADABLE)
    return data


def _same_version(first: str, second: str) -> bool:
    try:
        return Version(first) == Version(second)
    except InvalidVersion:
        return False


def _version_key(candidate: _Candidate) -> Version:
    # The checks normalized the version, and a version that cannot be ordered is refused before.
    return Version(candidate.new.adapter_version)


def _installed_event(now: datetime | None) -> Callable[[AdapterAction], AuditEvent]:
    """Return the builder of the event of an activation by a start, which the store writes with the history entry."""

    def build(action: AdapterAction) -> AuditEvent:
        return adapter_event(
            ADAPTER_INSTALLED,
            actor=BOOTSTRAP_ACTOR,
            operation=BOOTSTRAP_START_OPERATION,
            name=action.adapter_name,
            version=action.adapter_version,
            sha256=action.sha256,
            from_version=action.previous_version,
            source_kind=action.source.kind,
            invalid_configurations=len(action.configurations_not_valid),
            created_at=now,
        )

    return build


def _expired_event(now: datetime | None) -> Callable[[AdapterVersionChange], AuditEvent]:
    """Return the builder of the event of an automatic removal after a start (FR-058), by ``sync:expiry``."""

    def build(change: AdapterVersionChange) -> AuditEvent:
        version = change.version
        return adapter_event(
            ADAPTER_REMOVED,
            actor=EXPIRY_ACTOR,
            operation=BOOTSTRAP_START_OPERATION,
            name=version.adapter_name,
            version=version.adapter_version,
            sha256=version.sha256,
            reason=EXPIRY_REASON,
            created_at=now,
        )

    return build


@dataclass(frozen=True)
class _Start:
    """What every file of one call is checked and handled with."""

    projection: ProductProjection
    listed: dict[str, ImageAdapterFile]
    provided: ProvidedLibraries
    target: Target | None
    machine: str
    limits: ArchiveLimits
    now: datetime | None

    def check(self, path: Path) -> _Candidate | None:
        """Check one file. Return ``None`` when the list does not hold its checksum.

        Raises:
            _FileFailedError: the file fails a check.
        """
        checksum = _file_sha256(path)
        entry = self.listed.get(checksum)
        if entry is None:
            logger.info(
                "adapter file of the image skipped: its checksum is not listed", file=path.name, sha256=checksum
            )
            return None
        data = _file_bytes(path, checksum, self.limits)
        try:
            checked = check_adapter_file(
                data, checksum, limits=self.limits, provided=self.provided, machine=self.machine
            )
        except AdapterFileRefusedError as error:
            raise _FileFailedError(error.code, name=error.name, version=error.version) from None
        name, version = checked.name, checked.version
        if name != entry.name or not _same_version(version, entry.version):
            raise _FileFailedError(LIST_MISMATCH, name=name, version=version)
        try:
            new = checked.new_version(origin="image")
        except ValidationError:
            raise _FileFailedError(DECLARATION_INVALID, name=name, version=version) from None
        return _Candidate(path=path, checksum=checksum, new=new)

    def cannot_run(self, version: AdapterVersion) -> bool:
        """Return whether a run of the adapter version would be refused under this Sync release (FR-032)."""
        return bool(version_causes(version, self.provided, self.target))

    def handle(self, candidate: _Candidate) -> AdapterAction | None:
        """Apply the start rule to one checked file. Return ``None`` when nothing was written.

        Raises:
            _FileFailedError: the file cannot be stored or recorded.
        """
        new = candidate.new
        name, version = new.adapter_name, new.adapter_version
        try:
            existing = self.projection.read_adapter_version(name, version)
            if existing is not None and existing.sha256 != candidate.checksum:
                _log_other_checksum(new, existing.state)
                return None
            if existing is None:
                data = _file_bytes(candidate.path, candidate.checksum, self.limits)
                self.projection.put_adapter_file(name, version, data)
            return self.projection.start_adapter_version(
                new,
                actor=BOOTSTRAP_ACTOR,
                cannot_run=self.cannot_run,
                now=self.now,
                event_for=_installed_event(self.now),
                expired_event_for=_expired_event(self.now),
            )
        except _FileFailedError as error:
            raise _FileFailedError(error.code, name=name, version=version) from None
        except AdapterFileStoreError:
            raise _FileFailedError(OBJECT_STORE_UNAVAILABLE, name=name, version=version) from None
        except AdapterVersionExistsError:
            # Another action recorded another checksum for the key since the read above.
            _log_other_checksum(new, None)
            return None
        except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # The product store: its providers share no error base, and their text can hold an address.
            raise _FileFailedError(PRODUCT_STORE_UNAVAILABLE, name=name, version=version) from None


def _log_other_checksum(new: NewAdapterVersion, state: str | None) -> None:
    logger.warning(
        "adapter file of the image skipped: its version is recorded with another checksum",
        adapter=new.adapter_name,
        version=new.adapter_version,
        state=state,
        sha256=new.sha256,
    )


def _log_action(action: AdapterAction) -> None:
    """Write the log lines of one action of a start: an activation, or a kept version that was added."""
    common = {"adapter": action.adapter_name, "version": action.adapter_version, "sha256": action.sha256}
    if action.changed_active_version:
        invalid = len(action.configurations_not_valid)
        logger.info(
            "adapter version of the image made active by the start",
            previous_version=action.previous_version,
            validated_configurations=action.validated,
            **common,
        )
        if invalid:
            logger.warning(
                "configurations are not valid with the adapter version that the start made active",
                configurations_not_valid=invalid,
                next_action="register a fixed configuration version with `infrahub-sync configs version`",
                **common,
            )
        return
    logger.info(
        "adapter version of the image added as a kept version", active_version=action.previous_version, **common
    )
    if action.previous_version is not None and is_ordered_after(action.adapter_version, action.previous_version):
        logger.warning(
            "a newer maintained adapter version is available",
            active_version=action.previous_version,
            next_action=_NEXT_ACTION,
            **common,
        )


def register_image_adapters(  # pylint: disable=too-many-locals
    projection: ProductProjection,
    *,
    directory: Path = IMAGE_ADAPTERS_DIRECTORY,
    listed: Sequence[ImageAdapterFile] | None = None,
    provided: ProvidedLibraries | None = None,
    machine: str | None = None,
    limits: ArchiveLimits = DEFAULT_ARCHIVE_LIMITS,
    now: datetime | None = None,
) -> ImageAdaptersResult:
    """Install, activate or add each listed adapter file of ``directory`` by the start rule (FR-032).

    ``listed`` is the list that the image build wrote, ``provided`` the provided libraries of the
    Sync package and ``machine`` the processor type of this process; each default is read from the
    image, the Sync package or the process. A directory
    that does not exist, or that holds no adapter file, handles nothing and is no failure: a Sync
    that does not run from its image has no such directory.

    A second call with the same files writes nothing.

    Raises:
        ValueError: a list does not have the shape that Sync reads.
        OSError: the list of the image exists but cannot be read.
    """
    paths = (
        sorted(path for path in directory.glob(ADAPTER_FILE_PATTERN) if path.is_file()) if directory.is_dir() else []
    )
    if not paths:
        logger.info("no adapter file of the image to install", directory=str(directory))
        return ImageAdaptersResult()
    files = image_adapter_files() if listed is None else listed
    provided = provided or packaged_provided_libraries()
    machine = machine or platform.machine()
    try:
        target: Target | None = target_of(provided, machine)
    except ValueError:
        target = None
    start = _Start(
        projection=projection,
        listed={file.sha256: file for file in files},
        provided=provided,
        target=target,
        machine=machine,
        limits=limits,
        now=now,
    )
    candidates: list[_Candidate] = []
    registered: list[str] = []
    activated: list[str] = []
    present = not_listed = failed = 0

    def fail(path: Path, error: _FileFailedError) -> None:
        nonlocal failed
        failed += 1
        logger.error(
            "adapter file of the image not installed",
            file=path.name,
            code=error.code,
            adapter=error.name,
            version=error.version,
        )

    for path in paths:
        try:
            candidate = start.check(path)
        except _FileFailedError as error:
            fail(path, error)
            continue
        if candidate is None:
            not_listed += 1
        else:
            candidates.append(candidate)
    candidates.sort(key=lambda candidate: candidate.new.adapter_name)
    for _name, group in groupby(candidates, key=lambda candidate: candidate.new.adapter_name):
        for candidate in sorted(group, key=_version_key, reverse=True):
            try:
                action = start.handle(candidate)
            except _FileFailedError as error:
                fail(candidate.path, error)
                continue
            if action is None:
                present += 1
                continue
            label = f"{action.adapter_name}@{action.adapter_version}"
            if action.outcome != "unchanged":
                registered.append(label)
            if action.changed_active_version:
                activated.append(label)
            _log_action(action)
    return ImageAdaptersResult(
        registered=tuple(registered),
        activated=tuple(activated),
        present=present,
        not_listed=not_listed,
        failed=failed,
    )
