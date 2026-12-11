# pylint: disable=too-many-lines  # the nine steps of the loading of a run, their refusals and their log line
"""Load the installed adapter version of a run, in the process of that run (spec 031, research R10).

This module is the only place where the code of an installed adapter is imported for a run. The
Sync API, the registration, the install and the health check never call it.

:func:`load_registered_adapter` does these steps in this order, and refuses with one
:class:`AdapterLoadError` whose ``code`` is a cause code of ``contracts/http-api.md``:

1. Refuse a stored sync configuration that sets ``source.adapter`` (``adapter-override-not-supported``),
   also when its source names an adapter of the Sync package.
2. Read the active version of the adapter that the source names (FR-026). An adapter with no
   active version is refused (``adapter-not-installed``). The Sync package holds only the
   adapter ``infrahub``, which loads nothing here (FR-022b).
3. Read the row of the adapter version. Refuse a removed version, a version whose stored
   declaration cannot be read (``adapter-declaration-unreadable``), a version whose
   ``sync_versions`` does not include this Sync version, and a version that requires a library
   that this Sync release does not provide.
4. When the configuration version has no recorded validation with that adapter version,
   validate it (FR-026a). A pass is recorded. An error finding refuses the run with the code and
   the location of each finding, and no message, and writes nothing: the refusal is for this
   configuration version, and a new configuration version or a schedule changed to a valid
   version is the remedy.
5. Refuse a version with compiled code when the directory of installed versions is on a mount that
   does not allow loading compiled code (``adapter-unpack-dir-noexec``). Lease the directory of the
   version, ``installed/<name>/<version>/<sha256>`` below ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``, or
   below the scratch directory of the stage when the setting is not set (T229), and compare its
   digest with its manifest (FR-027, FR-030c). A missing directory is installed by the run: the
   stored source is read from the product store and checked against the checksum of the version
   (``adapter-version-removed`` when the expiry task removed it, ``adapter-checksum-mismatch`` when
   it differs), then ``AdapterLoadSettings.install`` installs it with the package index, and the
   directory and its manifest are published by atomic rename (T241). A failed install refuses the
   run with the code of the download step (T230). A directory that differs from its manifest is
   installed again only when no other stage leases it; otherwise the run is refused
   (``adapter-checksum-mismatch``, T230). A directory whose declaration states a Python tag or a
   platform that this process cannot load fails the step with no cause code. A disk error in that
   directory, for example a full disk, refuses the run (``adapter-unpack-dir-error``), with the
   class of the error and no text of it.
6. Append that directory to the import path of the process. It is never placed first, so a
   module of Sync or of a provided library is always found before a module of the adapter.
7. Record the adapter name, version and checksum for the run (``run_adapter_uses``). The row of
   a run is never changed: a run that recorded another adapter version in an earlier execution
   stops here before any import (``adapter-version-changed``), and the next action is a new
   plan. An install between two executions is such a change. This is a
   safeguard: the Sync API does not start a plan or a sync of a run again, and an apply, a
   resume and a verify load no source adapter, so they never reach this step.
8. Import the classes that ``entry`` names.

:func:`load_destination_adapter` loads the destination adapter that the configuration names, with
steps 3 and 5 to 8 and the role ``destination`` in ``run_adapter_uses`` (T281). The destination
``infrahub`` is part of the Sync package and loads nothing. A plan and a sync load the active
version and record it. An apply, a ``verify`` and a resume load the version that the plan recorded,
also after a newer install, so that the plan is applied with the code that built it; a version that
an account removed, or one that this Sync version does not run, is refused with the cause code of
step 3. A version that the expiry task removed is not refused for its state, because the Sync API
still admits the verify of a withdrawn plan: the worker loads the directory that it still holds. A
worker without that directory cannot install it again: step 5 refuses it with
``adapter-version-removed``, because the stored source is gone, or fails with
:class:`AdapterDirectoryUnavailableError` when the worker has no install. A load with no run, for a
check that has no run, records nothing. A plan and a sync also validate the configuration version
with the destination version, once, as step 4 does for the source: a pass is recorded in
``configuration_version_adapters`` with the role ``destination``, and an error finding of the
destination block refuses the run (``adapter-version-not-validated``). The recorded version is not
validated again by an apply, a ``verify`` or a resume (T278, decided on 2026-12-08).

The directories of a source and of a destination are both appended to the import path. Step 8
checks that the module of each class comes from the directory of its own version, so two adapters
whose top-level packages have the same name never exchange their classes: the second one fails with
no cause code. A library that both directories hold is imported once, from the first directory.

The adapter file, its cache on the worker and its unpacked copies are removed (spec 031, FR-099,
T222). The causes that described the file are removed with it: ``adapter-platform-mismatch``,
``adapter-file-unavailable``, ``adapter-file-too-large``, ``adapter-file-unreadable`` and
``adapter-entry-outside-file``. The checks that gave them stay, and fail the loading step as an
ordinary failure with no cause code (FR-030f): a directory that does not fit the interpreter or the
processor type of this process (:class:`AdapterPlatformError`), a version that is not installed from
an adapter source or that this process cannot install (:class:`AdapterDirectoryUnavailableError`),
and a module that ``entry`` names that was not loaded from the directory of the version
(:class:`AdapterEntryOutsideDirectoryError`).

Each run that loads an adapter or is refused from step 2 on logs one line with the time of each
step that completed, in seconds (``check``; ``install`` when the run installed the version itself;
``verify`` for the check of the digest; ``record`` for the row of step 7; and ``import``), and
``ready``, whether the version was installed and matched its manifest before the run: ``adapter
loaded for the run``, or ``adapter not loaded for the run`` with the cause code when it is refused
(FR-030b).

No error and no log line of this module holds content of an adapter, a file name, a setting value
or the text of an exception that adapter code raised.

Any other error of the loading step, such as a store error, a database error or an internal Sync
error, is not a refusal and has no cause code (FR-030f). It is raised again as an
:class:`AdapterLoadStepError` that holds the class of the error and not its text, so neither the
failure record nor the run log holds its message.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import platform as host_platform
import sys
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol

import structlog

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, ArchiveLimits
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME, SYNC_ADAPTER_NAMES
from infrahub_sync.adapter_files.libraries import (
    PURE_PLATFORM,
    PURE_PYTHON_TAG,
    check_stored_libraries,
    packaged_provided_libraries,
    target_of,
)
from infrahub_sync.adapter_files.manifest import MANIFEST_SUFFIX
from infrahub_sync.adapter_files.worker_download import DownloadError
from infrahub_sync.product_store.adapter_installs import EXPIRY_ACTOR
from infrahub_sync.product_store.adapter_versions import (
    ConfigurationAdapterChangedError,
    active_adapter_version,
    declaration_of,
    installed_sync_version,
)
from infrahub_sync.product_store.models import AdapterVersionRef
from infrahub_sync.product_store.run_adapter_uses import DESTINATION_ROLE, SOURCE_ROLE

try:
    from infrahub_sync.adapter_files import unpacked_copies
except ImportError:  # pragma: no cover - no `fcntl`: not a platform that the worker runs on
    unpacked_copies = None  # ty: ignore[invalid-assignment]

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence
    from datetime import datetime

    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration
    from infrahub_sync.adapter_files.libraries import ProvidedLibraries
    from infrahub_sync.configuration.capabilities import DeclarationSource
    from infrahub_sync.configuration.models import SyncConfiguration
    from infrahub_sync.configuration.validation import AdapterValidation
    from infrahub_sync.product_store.adapter_installs import ActiveVersion, InstallSource
    from infrahub_sync.product_store.adapter_sources_stored import StoredSource
    from infrahub_sync.product_store.models import AdapterVersion
    from infrahub_sync.product_store.pending_installs import PendingInstall
    from infrahub_sync.product_store.run_adapter_uses import RunAdapterUse

logger = structlog.get_logger(__name__)

AdapterLoadCause = Literal[
    "adapter-override-not-supported",
    "adapter-not-installed",
    "adapter-version-not-validated",
    "adapter-version-removed",
    "adapter-sync-version-unsupported",
    "adapter-library-version",
    "adapter-library-provided",
    "adapter-library-missing",
    "adapter-checksum-mismatch",
    "adapter-unpack-dir-noexec",
    "adapter-unpack-dir-error",
    "adapter-declaration-unreadable",
    "adapter-load-failed",
    "adapter-version-changed",
    "adapter-package-index-unavailable",
    "adapter-library-hash-mismatch",
    "adapter-library-no-wheel",
]
"""The cause codes of a run that cannot load its adapter (``contracts/http-api.md``).

The last three are the codes of the download step, which a failed install by a run reuses (T230).
"""

_LIBRARY_CAUSES: Final = frozenset({"adapter-library-version", "adapter-library-provided", "adapter-library-missing"})
# The codes of the download step that end a run whose install of its version failed (T230).
_INSTALL_CAUSES: Final = frozenset(
    {"adapter-package-index-unavailable", "adapter-library-hash-mismatch", "adapter-library-no-wheel"}
)
# The directory below the unpack directory, or the scratch directory, that holds the installed versions.
INSTALLED_DIRECTORY: Final = "installed"
ADAPTER_UNPACK_DIR_SETTING: Final = "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR"
"""The setting that names the directory where a worker keeps its installed adapter versions.

The same name as ``infrahub_sync.service.settings.ADAPTER_UNPACK_DIR_ENV``, which this module
does not import: the loading step imports no service module.
"""
# What the message of a cause code adds, when the cause names a setting to change.
_MESSAGE_ADDITIONS: Final[dict[str, str]] = {
    "adapter-unpack-dir-noexec": (
        f"; set {ADAPTER_UNPACK_DIR_SETTING} to a directory on a mount that allows loading compiled code"
    ),
}
# How often step 2 to step 4 start again when an install changes the active
# version between the read of step 2 and the validation of step 4.
_ACTIVE_VERSION_RETRIES: Final = 3
_MACHINES: Final = {"amd64": "x86_64", "arm64": "aarch64"}


class AdapterLoadError(Exception):
    """A run cannot load the active version of its adapter. Nothing of the source was read.

    ``code`` is the cause code. ``adapter_name`` is the adapter that the source names, and
    ``adapter_version`` its active version, or ``None`` when it has none. ``findings`` holds the
    code and the location of each error finding of the validation at run start, for
    ``adapter-version-not-validated``; it never holds a message. ``error_type`` is the class
    name of the exception that an import raised, for ``adapter-load-failed``, or of the disk
    error, for ``adapter-unpack-dir-error``. ``pending_cause`` is the cause code of the pending
    install of the adapter by a start, for ``adapter-not-installed`` (FR-097, T267). ``role`` is
    ``source``, or ``destination`` for a refusal of :func:`load_destination_adapter` (T281).
    """

    def __init__(
        self,
        code: AdapterLoadCause,
        *,
        adapter_name: str,
        adapter_version: str | None = None,
        findings: Sequence[tuple[str, str]] = (),
        error_type: str | None = None,
        pending_cause: str | None = None,
    ) -> None:
        self.code: AdapterLoadCause = code
        self.adapter_name = adapter_name
        self.adapter_version = adapter_version
        self.findings: tuple[tuple[str, str], ...] = tuple(findings)
        self.error_type = error_type
        self.pending_cause = pending_cause
        self.role: str = SOURCE_ROLE
        version = "" if adapter_version is None else f" {adapter_version}"
        addition = _MESSAGE_ADDITIONS.get(code, "")
        super().__init__(f"the adapter {adapter_name}{version} cannot be loaded for the run: {code}{addition}")


class AdapterLoadStepError(RuntimeError):
    """The loading step failed for a reason that is not a refusal: a store, database or internal error.

    The run fails as an ordinary failure, with no adapter cause code (FR-030f, decision 3 of
    2026-11-30). ``error_type`` is the class name of the error. Neither the message of this error
    nor its chain holds the text of that error, which can hold an address, a path or a value.
    """

    def __init__(self, *, adapter_name: str | None, error_type: str) -> None:
        self.adapter_name = adapter_name
        self.error_type = error_type
        adapter = "of the source" if adapter_name is None else adapter_name
        super().__init__(f"the loading step of the adapter {adapter} failed with {error_type}")


class AdapterPlatformError(RuntimeError):
    """The installed version does not fit the interpreter or the processor type of this process.

    Not a refusal: its cause code went with the adapter file (T222), and the loading step fails as
    an ordinary failure (FR-030f) until the Git-only model names one (T230).
    """


class AdapterDirectoryUnavailableError(RuntimeError):
    """The version is not installed from an adapter source, or this process has no way to install its directory.

    Not a refusal, as :class:`AdapterPlatformError`. A version that an earlier build recorded from
    an adapter file has no directory to install: an install of the version from Git replaces it.
    """


class AdapterEntryOutsideDirectoryError(RuntimeError):
    """A module that ``entry`` names was not loaded from the directory of the version.

    Not a refusal, as :class:`AdapterPlatformError`.
    """


@dataclass(frozen=True)
class AdapterLoadSettings:
    """The deployment settings of the loading step. The caller reads them and passes them in.

    ``unpack_directory`` is the value of ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``, or ``None`` for the
    scratch directory of the stage. ``install`` installs a version from its stored source, whose
    SHA-256 the loading step checked, into a scratch directory, and returns the directory
    (``infrahub_sync.service.worker_install``, T241).
    """

    limits: ArchiveLimits = DEFAULT_ARCHIVE_LIMITS
    unpack_directory: Path | None = None
    install: Callable[[AdapterVersion, StoredSource, Path], Path] | None = None


@dataclass(frozen=True)
class LoadedAdapter:
    """The adapter version that a run loaded, and its two classes.

    ``directory`` is the directory of the version, which is on the import path of the process.
    ``sha256`` is the checksum that the run verified.
    """

    name: str
    version: str
    sha256: str
    declaration: AdapterFileDeclaration = field(repr=False)
    adapter_class: type[Any] = field(repr=False)
    model_base: type[Any] = field(repr=False)
    directory: Path


class AdapterLoadStore(Protocol):
    """What the loading step reads and writes; ``ProductProjection`` provides it."""

    def read_active_version(self, adapter_name: str) -> ActiveVersion | None:
        """Return the active version of an adapter, or ``None`` when it has none."""
        ...

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> AdapterVersion | None:
        """Return the row of one adapter version in any state, or ``None``."""
        ...

    def read_adapter_install_source(self, version: AdapterVersion) -> InstallSource:
        """Read the recorded immutable installation origin."""
        ...

    def read_stored_source(self, adapter_name: str, adapter_version: str) -> StoredSource | None:
        """Return the stored source of an adapter version, or ``None`` when the expiry task removed it."""
        ...

    def read_pending_installs(self) -> tuple[PendingInstall, ...]:
        """Return the installs of a listed version that a start could not make (FR-097)."""
        ...

    def validate_version_for_adapter(
        self,
        config_id: str,
        registry_version: int,
        *,
        declarations: DeclarationSource | None = None,
        secrets: Sequence[str] = (),
        now: datetime | None = None,
        expected: AdapterVersionRef | None = None,
    ) -> AdapterValidation | None:
        """Validate a configuration version with the active version of its adapter, and record a pass."""
        ...

    def validate_version_for_destination(
        self,
        config_id: str,
        registry_version: int,
        *,
        adapter: AdapterVersionRef,
        declarations: DeclarationSource | None = None,
        now: datetime | None = None,
    ) -> AdapterValidation:
        """Validate a configuration version with one destination adapter version, once, and record a pass."""
        ...

    def record_run_adapter_use(  # pylint: disable=too-many-arguments
        self,
        run_id: str,
        *,
        adapter_name: str,
        adapter_version: str,
        sha256_hex: str,
        git_commit: str | None = None,
        lock_sha256: str | None = None,
        now: datetime | None = None,
        role: str = ...,
    ) -> RunAdapterUse:
        """Record the adapter version that a run loaded for ``role``, and return the row of the run for that role."""
        ...

    def read_run_adapter_use(self, run_id: str, role: str = ...) -> RunAdapterUse | None:
        """Return the adapter version that a run recorded for ``role``, or ``None``."""
        ...


@dataclass
class _LoadTimes:
    """The time of each loading step of one run that completed, for the log line of the run (FR-030b)."""

    run_id: str | None
    started: float = field(default_factory=perf_counter)
    last: float = 0.0
    seconds: dict[str, float] = field(default_factory=dict)
    adapter: str | None = None
    adapter_version: str | None = None
    # ``destination`` for the destination adapter; the line of a source names no role, as before T281.
    role: str | None = None
    # Whether the directory of the version was installed and matched its manifest before the run (FR-030b).
    ready: bool | None = None

    def __post_init__(self) -> None:
        self.last = self.started

    def step(self, name: str, *, apart: dict[str, float] | None = None) -> None:
        """Record that the step ``name`` completed now; its time runs from the end of the step before.

        ``apart`` holds the times of steps that ran inside this one, such as the install of the
        version inside the check of its directory: each is recorded on its own and left out of
        the time of ``name``.
        """
        now = perf_counter()
        inside = sum((apart or {}).values())
        for other, seconds in (apart or {}).items():
            self.seconds[f"{other}_seconds"] = round(seconds, 3)
        self.seconds[f"{name}_seconds"] = round(max(now - self.last - inside, 0.0), 3)
        self.last = now

    def log(self, *, cause: str | None = None, error_type: str | None = None) -> None:
        """Log the line of the run: loaded when ``cause`` is ``None``, not loaded with ``cause`` otherwise.

        The line holds names, a version, whether the version was ready before the run, a cause
        code, the class name of an error and times. It holds no value of a setting, no file name
        and no text of an error (FR-030b).
        """
        fields: dict[str, Any] = {
            "run_id": self.run_id,
            "adapter": self.adapter,
            "adapter_version": self.adapter_version,
        }
        if self.role is not None:
            fields["role"] = self.role
        if cause is not None:
            fields["cause"] = cause
        if error_type is not None:
            fields["error_type"] = error_type
        if self.ready is not None:
            fields["ready"] = self.ready
        fields.update(self.seconds)
        fields["load_seconds"] = round(perf_counter() - self.started, 3)
        if cause is None:
            logger.info("adapter loaded for the run", **fields)
        else:
            logger.warning("adapter not loaded for the run", **fields)


@dataclass
class _ProcessRecord:
    """What this process loaded: the result of each run, its entries of the import path, and its leases.

    A lease is the open lock file of a directory that a run of this process uses. The shared lock
    on it keeps another process from removing the directory until it is closed.
    """

    # By run and role: the source and the destination of one run are two results.
    results: dict[tuple[str, str], LoadedAdapter | None] = field(default_factory=dict)
    paths: list[str] = field(default_factory=list)
    leases: list[int] = field(default_factory=list)


# A second call for the same run in this process returns the first result: a ``sync`` asks twice.
_RECORD: Final = _ProcessRecord()


def load_registered_adapter(  # pylint: disable=too-many-arguments
    store: AdapterLoadStore,
    *,
    run_id: str,
    config_id: str,
    registry_version: int,
    sync_configuration: SyncConfiguration,
    scratch: Path,
    settings: AdapterLoadSettings,
    declarations: DeclarationSource | None = None,
    sync_version: str | None = None,
    provided: ProvidedLibraries | None = None,
) -> LoadedAdapter | None:
    """Load the active version of the adapter of a run's source, and return its classes.

    ``sync_configuration`` is the stored sync configuration of the configuration version ``registry_version``, whose
    checksum the caller verified. ``scratch`` is the scratch directory of the stage; the directory
    of the version is kept below ``settings.unpack_directory`` when that is set. ``declarations`` gives the
    declaration of a destination adapter of the Sync package to the validation of step 4; the
    store adds the active version of an installed destination adapter (spec 036, FR-010). ``sync_version`` and
    ``provided`` are those of this Sync when they are not given.

    Returns ``None``, and loads nothing, when the source names ``infrahub``, which is part of Sync
    (FR-022b).

    The first result for ``run_id`` in this process is returned again by a later call. Call
    :func:`release_loaded_adapters` when the stage ends.

    Raises:
        AdapterLoadError: the run cannot load its adapter. See the module documentation.
        AdapterLoadStepError: a store, database or internal error; it holds the class of the
            error and not its text.
    """
    key = (run_id, SOURCE_ROLE)
    if key in _RECORD.results:
        return _RECORD.results[key]
    source = sync_configuration.configuration.source
    # Before the check on the adapters of the Sync package: a stored version that sets the field is refused
    # whatever adapter its source names (FR-024a). This refusal reads nothing, logs nothing and
    # imports nothing, so it has no loading time to report.
    if source.adapter:
        raise AdapterLoadError(code="adapter-override-not-supported", adapter_name=source.name)
    times = _LoadTimes(run_id)
    times.adapter = source.name
    try:
        if source.name in SYNC_ADAPTER_NAMES:
            _RECORD.results[key] = None
            return None
        version = _validated_version(
            store,
            config_id=config_id,
            registry_version=registry_version,
            source_name=source.name,
            declarations=declarations,
            sync_version=sync_version or installed_sync_version(),
            provided=provided,
        )
        times.step("check")
        loaded = _loaded(store, version, run_id=run_id, scratch=scratch, settings=settings, times=times)
    except AdapterLoadError as error:
        times.adapter, times.adapter_version = error.adapter_name, error.adapter_version
        times.log(cause=error.code, error_type=error.error_type)
        raise
    # Any other error of the step is not a refusal (FR-030f): its class is kept, its text is not.
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # Only the class name: the text of an error can be text of adapter code, an address of
        # the database or a value. Raised from nothing, so no log and no failure record holds it.
        error_type = type(error).__name__
        times.log(cause="error", error_type=error_type)
        raise AdapterLoadStepError(adapter_name=source.name, error_type=error_type) from None
    _RECORD.results[key] = loaded
    times.log()
    return loaded


def load_destination_adapter(  # pylint: disable=too-many-arguments
    store: AdapterLoadStore,
    *,
    run_id: str | None,
    sync_configuration: SyncConfiguration,
    scratch: Path,
    settings: AdapterLoadSettings,
    recorded: bool = False,
    config_id: str | None = None,
    registry_version: int | None = None,
    declarations: DeclarationSource | None = None,
    sync_version: str | None = None,
    provided: ProvidedLibraries | None = None,
) -> LoadedAdapter | None:
    """Load the destination adapter that a configuration names, and return its classes (T281).

    Returns ``None``, and reads and loads nothing, when the destination names ``infrahub``, which
    is part of Sync (FR-022b). The run then writes through the Infrahub adapter of the Sync package.

    With ``recorded`` false, for a plan or a sync, the active version of the adapter is loaded and
    recorded for ``run_id`` with the role ``destination``. With ``run_id`` ``None`` it is loaded and
    nothing is recorded: for a check that has no run, such as the scheduled-start check.

    With ``recorded`` true, for an apply, a ``verify`` or a resume of the run ``run_id``, the
    version that the plan of the run recorded with the role ``destination`` is loaded, whatever
    version is active (spec 031, T278, decided by the product owner on 2026-12-08).

    With ``recorded`` false and ``config_id`` and ``registry_version`` given, the configuration
    version is validated with the active destination version before its directory is used, and a
    pass is recorded once (``validate_version_for_destination``). ``declarations`` gives the
    declarations of the other adapters to that validation.

    ``sync_configuration`` is the stored sync configuration whose checksum the caller verified. ``scratch``,
    ``settings``, ``sync_version`` and ``provided`` are those of :func:`load_registered_adapter`.
    The first result for the destination of ``run_id`` in this process is returned again by a
    later call. Call :func:`release_loaded_adapters` when the stage ends.

    Raises:
        ValueError: ``recorded`` is true and ``run_id`` is ``None``.
        AdapterLoadError: ``adapter-not-installed`` when a plan finds no active
            version; ``adapter-version-not-validated`` when the configuration version has an
            error finding for the destination version; ``adapter-version-changed`` when the run
            recorded another adapter, or no destination version, before this stage;
            ``adapter-version-removed``, ``adapter-sync-version-unsupported`` and
            ``adapter-checksum-mismatch`` when the recorded version cannot run; and the other
            cause codes of steps 3 and 5 to 8.
        AdapterLoadStepError: a store, database or internal error; it holds the class of the
            error and not its text.
    """
    if recorded and run_id is None:
        msg = "an apply, a verify or a resume loads the destination adapter version of its run"
        raise ValueError(msg)
    destination = sync_configuration.configuration.destination
    if destination.name in SYNC_ADAPTER_NAMES:
        return None
    key = None if run_id is None else (run_id, DESTINATION_ROLE)
    if key is not None and key in _RECORD.results:
        return _RECORD.results[key]
    # A sync configuration that sets `destination.adapter` does not parse, so no override reaches this step.
    times = _LoadTimes(run_id)
    times.adapter, times.role = destination.name, DESTINATION_ROLE
    try:
        version = (
            _recorded_destination_version(store, run_id, destination.name)
            if recorded and run_id is not None
            else _active_destination_version(store, destination.name)
        )
        # A saved-plan stage accepts a version that the expiry task removed, as the Sync API admits
        # it: only a withdrawn plan can still be verified then, and the worker loads the directory
        # that it still holds. A worker without it cannot install it: its stored source is gone.
        expired = recorded and version.state == "removed" and version.removed_by == EXPIRY_ACTOR
        _require_usable(version, sync_version or installed_sync_version(), provided, expired=expired)
        if not recorded and config_id is not None and registry_version is not None:
            _require_valid_for_destination(store, version, config_id, registry_version, declarations)
        times.step("check")
        loaded = _loaded(
            store, version, run_id=run_id, scratch=scratch, settings=settings, times=times, role=DESTINATION_ROLE
        )
    except AdapterLoadError as error:
        # The failure record of the run names the destination as the system that failed.
        error.role = DESTINATION_ROLE
        times.adapter, times.adapter_version = error.adapter_name, error.adapter_version
        times.log(cause=error.code, error_type=error.error_type)
        raise
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # As for the source: the class of the error is kept, its text is not (FR-030f).
        error_type = type(error).__name__
        times.log(cause="error", error_type=error_type)
        raise AdapterLoadStepError(adapter_name=destination.name, error_type=error_type) from None
    if key is not None:
        _RECORD.results[key] = loaded
    times.log()
    return loaded


def _active_destination_version(store: AdapterLoadStore, adapter_name: str) -> AdapterVersion:
    """Return the active version of the destination adapter, or refuse a plan when it has none."""
    version = active_adapter_version(store, adapter_name)
    if version is None:
        raise AdapterLoadError(
            code="adapter-not-installed", adapter_name=adapter_name, pending_cause=_pending_cause(store, adapter_name)
        )
    return version


def _require_valid_for_destination(
    store: AdapterLoadStore,
    version: AdapterVersion,
    config_id: str,
    registry_version: int,
    declarations: DeclarationSource | None,
) -> None:
    """Refuse a configuration version with an error finding for the destination version, as step 4 does.

    The refusal holds the code and the location of each finding, and no message.
    """
    validation = store.validate_version_for_destination(
        config_id,
        registry_version,
        adapter=AdapterVersionRef(name=version.adapter_name, version=version.adapter_version),
        declarations=declarations,
    )
    if not validation.valid:
        raise AdapterLoadError(
            code="adapter-version-not-validated",
            adapter_name=version.adapter_name,
            adapter_version=version.adapter_version,
            findings=tuple((finding.code, finding.location) for finding in validation.errors),
        )


def _recorded_destination_version(store: AdapterLoadStore, run_id: str, adapter_name: str) -> AdapterVersion:
    """Return the destination adapter version that the plan of a run recorded.

    Raises:
        AdapterLoadError: ``adapter-version-changed`` when the run recorded no destination version,
            or one of another adapter: the plan was not built with an installed version of this
            adapter, and the next action is a new plan. ``adapter-version-removed`` when the row of
            the version is gone. ``adapter-checksum-mismatch`` when the version row holds another
            checksum than the one that the plan recorded.
    """
    used = store.read_run_adapter_use(run_id, role=DESTINATION_ROLE)
    if used is None or used.adapter_name != adapter_name:
        raise AdapterLoadError(code="adapter-version-changed", adapter_name=adapter_name)
    version = store.read_adapter_version(used.adapter_name, used.adapter_version)
    if version is None:
        # The row of an adapter version is never deleted; read as removed if it ever is.
        raise AdapterLoadError(
            code="adapter-version-removed", adapter_name=adapter_name, adapter_version=used.adapter_version
        )
    if version.sha256 != used.sha256:
        raise AdapterLoadError(
            code="adapter-checksum-mismatch", adapter_name=adapter_name, adapter_version=used.adapter_version
        )
    return version


def _loaded(  # pylint: disable=too-many-arguments
    store: AdapterLoadStore,
    version: AdapterVersion,
    *,
    run_id: str | None,
    scratch: Path,
    settings: AdapterLoadSettings,
    times: _LoadTimes,
    role: str = SOURCE_ROLE,
) -> LoadedAdapter:
    """Do steps 5 to 8 for a checked and validated adapter version, and record the time of each step.

    The row of step 7 is written for ``role``; no row is written when ``run_id`` is ``None``.

    Raises:
        AdapterLoadError: the run cannot load its adapter, or an earlier execution of the run
            recorded another adapter version (``adapter-version-changed``).
    """
    name, number = version.adapter_name, version.adapter_version
    times.adapter, times.adapter_version = name, number

    def refusal(code: AdapterLoadCause, **details: Any) -> AdapterLoadError:
        return AdapterLoadError(code, adapter_name=name, adapter_version=number, **details)

    origin = store.read_adapter_install_source(version)
    if origin.details.get("runtime") != "git-directory":
        # A version that an earlier build recorded from an adapter file: the file path is removed.
        raise AdapterDirectoryUnavailableError
    acquired = _installed_directory(store, version, scratch, settings)
    times.ready = not acquired.installed
    times.step("verify", apart={"install": acquired.install_seconds} if acquired.installed else None)
    directory = acquired.path
    if not _fits_this_process(_DirectoryDeclaration(_directory_declaration(directory)), host_platform.machine()):
        # The directory of another worker type: the install writes the tags of this worker (T241).
        raise AdapterPlatformError
    path = str(directory)
    sys.path.append(path)
    _RECORD.paths.append(path)
    if run_id is not None:
        recorded = store.record_run_adapter_use(
            run_id,
            adapter_name=name,
            adapter_version=number,
            sha256_hex=version.sha256,
            git_commit=version.git_commit,
            lock_sha256=version.lock_sha256,
            role=role,
        )
        if (recorded.adapter_name, recorded.adapter_version, recorded.sha256) != (name, number, version.sha256):
            # The row of a run is never changed. An earlier execution of this run loaded another
            # adapter version, before an install, so this execution must not read
            # the source, or write the destination, with this one: the run would mix the two.
            raise refusal(code="adapter-version-changed")
        # The database write of step 7 is timed apart, so that the import time is the import only.
        times.step("record")
    declaration = _declaration(version)
    try:
        adapter_class = _imported_class(declaration.entry.adapter, directory)
        model_base = _imported_class(declaration.entry.model, directory)
    except AdapterEntryOutsideDirectoryError:
        # Not `adapter-load-failed`: the module imported, from another place (T222).
        raise
    except Exception as error:  # noqa: BLE001 - adapter code can raise any error when it is imported
        # The text of the error is text of adapter code, and can hold paths: only its class name
        # is kept, and the error is not chained, so no log and no failure record holds its text.
        raise refusal(code="adapter-load-failed", error_type=type(error).__name__) from None
    times.step("import")
    return LoadedAdapter(
        name=name,
        version=number,
        sha256=version.sha256,
        declaration=declaration,
        adapter_class=adapter_class,
        model_base=model_base,
        directory=directory,
    )


@dataclass(frozen=True)
class _DirectoryDeclaration:
    """The declaration of an installed directory, read as :func:`_fits_this_process` reads a version."""

    declaration: dict[str, Any]


def _directory_declaration(directory: Path) -> dict[str, Any]:
    """Return the declaration that the install wrote into the directory, or an empty mapping.

    The install states the ``python_tag`` and the ``platform`` of the worker there, and the version
    row holds neither (T233, T241).
    """
    try:
        document = json.loads((directory / DECLARATION_FILE_NAME).read_bytes())
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def _installed_directory(
    store: AdapterLoadStore, version: AdapterVersion, scratch: Path, settings: AdapterLoadSettings
) -> unpacked_copies.AcquiredDirectory:
    """Lease the installed directory of the version for the stage, as :func:`_acquired_directory` does."""
    acquired = _acquired_directory(store, version, scratch, settings)
    _RECORD.leases.append(acquired.lease)
    return acquired


class PreheatStore(Protocol):
    """What the pre-heat reads; ``ProductProjection`` provides it."""

    def read_adapter_install_source(self, version: AdapterVersion) -> InstallSource:
        """Return the provenance of a version."""
        ...

    def read_stored_source(self, adapter_name: str, adapter_version: str) -> StoredSource | None:
        """Return the stored source of a version, or ``None``."""
        ...


def preheat_version(store: PreheatStore, version: AdapterVersion, settings: AdapterLoadSettings) -> bool:
    """Install the directory of an active version below the unpack directory before a run needs it (FR-094).

    The same install as the one of a run (:func:`_acquired_directory`): the stored source checked
    against the SHA-256 of the version, the directory checked against its manifest, and published
    by atomic rename. The lease is closed at once, so the pre-heat never blocks an install again
    (T230) or the removal of a directory. Returns whether this call installed the directory; a
    directory that matches its manifest is not installed again.

    Raises:
        AdapterDirectoryUnavailableError: the version is not installed from Git, the worker has no
            unpack directory, or no install.
        AdapterLoadError: the version cannot be installed, with its cause code.
    """
    if settings.unpack_directory is None:
        raise AdapterDirectoryUnavailableError
    if store.read_adapter_install_source(version).details.get("runtime") != "git-directory":
        raise AdapterDirectoryUnavailableError
    acquired = _acquired_directory(store, version, settings.unpack_directory, settings)
    os.close(acquired.lease)
    return acquired.installed


def installed_ready(settings: AdapterLoadSettings, name: str, version: str, sha256: str) -> bool:
    """Whether the directory of a version and its manifest exist below the unpack directory of this worker.

    The readiness of a worker (FR-095) reads this: it computes no digest. Each run still compares the
    directory with its manifest before the import.
    """
    if settings.unpack_directory is None:
        return False
    directory = settings.unpack_directory / INSTALLED_DIRECTORY / name / version / sha256
    return directory.is_dir() and (directory.with_name(f"{sha256}{MANIFEST_SUFFIX}")).is_file()


def remove_inactive_versions(settings: AdapterLoadSettings, active: Collection[tuple[str, str]]) -> None:
    """Remove the installed directories of versions that are not in ``active`` and that no stage leases (FR-030c).

    ``active`` holds the ``(adapter name, version)`` of each active version, which is never removed.
    A worker with no unpack directory keeps nothing between stages, so nothing is removed.

    Raises:
        OSError: the directory of installed versions cannot be read.
    """
    if settings.unpack_directory is None or unpacked_copies is None:
        return
    unpacked_copies.remove_inactive_directories(settings.unpack_directory / INSTALLED_DIRECTORY, active)


def _acquired_directory(
    store: PreheatStore, version: AdapterVersion, scratch: Path, settings: AdapterLoadSettings
) -> unpacked_copies.AcquiredDirectory:
    """Lease the installed directory of the version, checked against its manifest, installing it on a miss.

    The directory is ``<base>/installed/<name>/<version>/<sha256 of the stored source>`` (T229), below
    ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`` or the scratch directory of the stage. On a miss, the stored
    source is read from the product store and its SHA-256 is checked against the version row before
    the install (FR-030c); the run installs the version from it and the package index (FR-030).

    Raises:
        AdapterLoadError: ``adapter-version-removed`` when the expiry task removed the stored source;
            ``adapter-checksum-mismatch`` when the stored source does not have the checksum of the
            version, or when the directory differs from its manifest and another stage leases it
            (T230); a code of the download step when the install failed (T230);
            ``adapter-unpack-dir-noexec`` or ``adapter-unpack-dir-error``.
        AdapterDirectoryUnavailableError: this process has no install.
    """
    name, number = version.adapter_name, version.adapter_version

    def refusal(code: AdapterLoadCause) -> AdapterLoadError:
        return AdapterLoadError(code, adapter_name=name, adapter_version=number)

    def prepare(work: Path) -> Path:
        if settings.install is None:
            raise AdapterDirectoryUnavailableError
        stored = store.read_stored_source(name, number)
        if stored is None:
            raise refusal(code="adapter-version-removed")
        if stored.sha256 != version.sha256 or hashlib.sha256(stored.content).hexdigest() != version.sha256:
            raise refusal(code="adapter-checksum-mismatch")
        try:
            return settings.install(version, stored, work)
        except DownloadError as error:
            if error.code in _INSTALL_CAUSES:
                raise refusal(code=error.code) from None  # ty: ignore[invalid-argument-type]
            raise

    base = settings.unpack_directory or scratch
    if unpacked_copies is None:
        raise refusal(code="adapter-unpack-dir-error")
    try:
        base.mkdir(parents=True, exist_ok=True)
        _require_loadable_mount(base, version)
        acquired = unpacked_copies.acquire_git_directory(
            base / INSTALLED_DIRECTORY,
            name,
            number,
            version.sha256,
            limits=settings.limits,
            prepare=prepare,
        )
    except unpacked_copies.InstalledDirectoryMismatchError:
        raise refusal(code="adapter-checksum-mismatch") from None
    except OSError as error:
        raise _unpack_dir_refusal(error, version) from None
    return acquired


def release_loaded_adapters() -> None:
    """Remove what :func:`load_registered_adapter` left in this process, when the stage ends.

    The directory of each version stays for a later run, and its lease is closed. The
    entries leave the import path, the modules that were loaded from them leave ``sys.modules``,
    and the record of the process is emptied. Calling it when nothing was loaded changes nothing.
    """
    for path in _RECORD.paths:
        with suppress(ValueError):
            sys.path.remove(path)
        for module_name, module in list(sys.modules.items()):
            if _is_below(getattr(module, "__file__", None), Path(path)):
                del sys.modules[module_name]
    for lease in _RECORD.leases:
        with suppress(OSError):
            os.close(lease)
    _RECORD.paths.clear()
    _RECORD.leases.clear()
    _RECORD.results.clear()
    importlib.invalidate_caches()


# --- Steps 2 to 4: the adapter version, its checks and the validation ------------------------------


def _pending_cause(store: AdapterLoadStore, adapter_name: str) -> str | None:
    """Return the cause of the pending install of the adapter by a start, or ``None`` (FR-097, T267)."""
    for pending in store.read_pending_installs():
        if pending.adapter_name == adapter_name:
            return pending.cause
    return None


def _validated_version(  # pylint: disable=too-many-arguments
    store: AdapterLoadStore,
    *,
    config_id: str,
    registry_version: int,
    source_name: str,
    declarations: DeclarationSource | None,
    sync_version: str,
    provided: ProvidedLibraries | None,
) -> AdapterVersion:
    """Return the active version of the adapter of the source, checked and validated.

    The validation of step 4 is made, and recorded, only while the version that step 2 read is
    still the active version. When an install changed it in between, the steps
    start again with the new version, so the version that is returned is the one that the
    validation row names.
    """
    for _ in range(_ACTIVE_VERSION_RETRIES):
        version = active_adapter_version(store, source_name)
        if version is None:
            raise AdapterLoadError(
                code="adapter-not-installed", adapter_name=source_name, pending_cause=_pending_cause(store, source_name)
            )
        _require_usable(version, sync_version, provided)
        try:
            validation = store.validate_version_for_adapter(
                config_id,
                registry_version,
                declarations=declarations,
                expected=AdapterVersionRef(name=version.adapter_name, version=version.adapter_version),
            )
        except ConfigurationAdapterChangedError:
            continue
        if validation is None:
            continue
        if not validation.valid:
            raise AdapterLoadError(
                code="adapter-version-not-validated",
                adapter_name=version.adapter_name,
                adapter_version=version.adapter_version,
                findings=tuple((finding.code, finding.location) for finding in validation.errors),
            )
        return version
    msg = "the active version of the adapter changed each time the run read it"
    raise RuntimeError(msg)


def _require_usable(
    version: AdapterVersion, sync_version: str, provided: ProvidedLibraries | None, *, expired: bool = False
) -> None:
    """Refuse an adapter version that this process cannot use (step 3).

    With ``expired``, a version that the expiry task removed is not refused for its state.
    """

    def refusal(code: AdapterLoadCause) -> AdapterLoadError:
        return AdapterLoadError(code, adapter_name=version.adapter_name, adapter_version=version.adapter_version)

    if version.state != "registered" and not expired:
        raise refusal(code="adapter-version-removed")
    # Before the validation of step 4, which reads the same declaration.
    _declaration(version)
    if not version.supports_sync_version(sync_version):
        raise refusal(code="adapter-sync-version-unsupported")
    provided = provided or packaged_provided_libraries()
    machine = host_platform.machine()
    try:
        target = target_of(provided, machine)
    except ValueError:
        # Not a processor type that the Sync image is published for: no version states it.
        raise AdapterPlatformError from None
    findings = check_stored_libraries(version.libraries, provided, target)
    if findings:
        code = findings[0].code
        raise refusal(code if code in _LIBRARY_CAUSES else "adapter-library-version")  # ty: ignore[invalid-argument-type]


def _declaration(version: AdapterVersion) -> AdapterFileDeclaration:
    """Return the stored declaration of an adapter version, or refuse a run that cannot read it.

    Raises:
        AdapterLoadError: with the code ``adapter-declaration-unreadable`` (FR-030e). The error
            names the adapter version, and holds no field and no value of the document.
    """
    try:
        return declaration_of(version)
    except (ValueError, TypeError):
        # `AdapterDeclarationError` is a `ValueError`; a stored document that is not a mapping
        # gives a `TypeError` or a `ValueError`.
        raise AdapterLoadError(
            code="adapter-declaration-unreadable",
            adapter_name=version.adapter_name,
            adapter_version=version.adapter_version,
        ) from None


class _Declared(Protocol):
    """A version row, or the declaration of an installed directory: what states the target."""

    @property
    def declaration(self) -> Mapping[str, Any]:
        """The declaration document."""
        ...


def _declared_target(version: _Declared) -> tuple[str, str]:
    """Return the Python tag and the platform that a declaration states, pure by default.

    The version row holds neither since T233; the install writes them into the declaration of the
    directory (T241).
    """
    python_tag = version.declaration.get("python_tag", PURE_PYTHON_TAG)
    platform = version.declaration.get("platform", PURE_PLATFORM)
    return str(python_tag), str(platform)


def _has_compiled_code(version: _Declared) -> bool:
    """Whether a version carries compiled code: a stored library with a tag of a platform, or a declared platform.

    Read before the install, from the row: the tags that the install stored for each locked wheel
    (T235), and the platform of a declaration that states one.
    """
    if _declared_target(version)[1] != PURE_PLATFORM:
        return True
    try:
        document = json.loads(getattr(version, "libraries", None) or "{}")
    except ValueError:
        return False
    libraries = document.get("libraries") if isinstance(document, dict) else None
    for library in libraries if isinstance(libraries, list) else ():
        tags = library.get("tags") if isinstance(library, dict) else None
        for tag in tags if isinstance(tags, list) else ():
            if isinstance(tag, str) and not tag.endswith(f"-{PURE_PLATFORM}"):
                return True
    return False


def _fits_this_process(version: _Declared, machine: str) -> bool:
    """Whether the interpreter and the processor type of this process can load what the declaration states."""
    python_tag, platform = _declared_target(version)
    if platform == PURE_PLATFORM:
        return python_tag == PURE_PYTHON_TAG
    name = _MACHINES.get(machine.lower(), machine.lower())
    return (
        sys.platform == "linux"
        and platform == f"linux_{name}"
        and python_tag == f"cp{sys.version_info.major}{sys.version_info.minor}"
    )


def _unpack_dir_refusal(error: OSError, version: AdapterVersion) -> AdapterLoadError:
    """Return the refusal of a disk error in the directory of installed versions (FR-030d).

    The refusal holds the class of the error, never its text: the text holds the path of the
    directory or of a member. A condition of the deployment, outside the repair list.
    """
    logger.warning(
        "the directory of the installed adapter versions of the worker gives a disk error",
        adapter=version.adapter_name,
        adapter_version=version.adapter_version,
        error_type=type(error).__name__,
    )
    return AdapterLoadError(
        code="adapter-unpack-dir-error",
        adapter_name=version.adapter_name,
        adapter_version=version.adapter_version,
        error_type=type(error).__name__,
    )


def _require_loadable_mount(directory: Path, version: AdapterVersion) -> None:
    """Refuse a version with compiled code whose directory is on a mount that does not allow loading it.

    Compiled code cannot be loaded from a mount with the option ``noexec`` (research R23). The
    cause and the message say so, and the administrator sets ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``
    to a directory on a mount that allows it. ``directory`` is the directory that the version is
    kept below; a directory created in it is on the same mount.

    Raises:
        AdapterLoadError: with the code ``adapter-unpack-dir-noexec``.
    """
    if not _has_compiled_code(version):
        return
    noexec = getattr(os, "ST_NOEXEC", 0)
    if noexec and os.statvfs(directory).f_flag & noexec:
        raise AdapterLoadError(
            code="adapter-unpack-dir-noexec", adapter_name=version.adapter_name, adapter_version=version.adapter_version
        )


# --- Step 8: the classes ---------------------------------------------------------------------------


def _is_below(origin: object, directory: Path) -> bool:
    """Whether the file ``origin`` is below ``directory``, with both paths resolved."""
    if not isinstance(origin, str):
        return False
    try:
        return directory in Path(origin).resolve().parents
    except OSError:
        return False


def _imported_class(entry: str, directory: Path) -> type[Any]:
    """Import ``module:Class`` and return the class, only when the module comes from ``directory``.

    Raises:
        AdapterEntryOutsideDirectoryError: the module was loaded from another place.
        AttributeError: the module has no such class.
    """
    module_name, _, class_name = entry.partition(":")
    module = importlib.import_module(module_name)
    if not _is_below(getattr(module, "__file__", None), directory):
        raise AdapterEntryOutsideDirectoryError
    found = getattr(module, class_name, None)
    if not isinstance(found, type):
        msg = "the module has no class with the name that the declaration states"
        raise AttributeError(msg)  # noqa: TRY004 - the declaration names an attribute that is no class
    return found
