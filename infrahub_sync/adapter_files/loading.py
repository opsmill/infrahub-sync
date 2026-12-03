# pylint: disable=too-many-lines  # the nine steps of the loading of a run, their refusals and their log line
"""Load the registered adapter file of a run, in the process of that run (spec 031, research R10).

This module is the only place where the code of an adapter file is imported for a run. The Sync
API, the registration, the install, the activation and the health check never call it.

:func:`load_registered_adapter` does these steps in this order, and refuses with one
:class:`AdapterLoadError` whose ``code`` is a cause code of ``contracts/http-api.md``:

1. Refuse a stored package that sets ``source.adapter`` (``adapter-override-not-supported``),
   also when its source names an adapter of the Sync package.
2. Read the active version of the adapter that the source names (FR-026). An adapter with no
   active version is refused (``adapter-not-installed``). The Sync package holds only the
   adapters ``infrahub`` and ``genericrestapi``, which load nothing here (FR-022b).
3. Read the row of the adapter version. Refuse a removed version, a version whose stored
   declaration cannot be read (``adapter-declaration-unreadable``), a version whose
   ``sync_versions`` does not include this Sync version, a version that requires a library that
   this Sync release does not provide, and a file that does not fit the interpreter or the
   processor type of this process.
4. When the configuration version has no recorded validation with that adapter version,
   validate it (FR-026a). A pass is recorded. An error finding refuses the run with the code and
   the location of each finding, and no message, and writes nothing: the refusal is for this
   configuration version, and a new configuration version or a schedule changed to a valid
   version is the remedy.
5. Read the file from the cache of the worker or from the object store, and verify its size and
   its SHA-256 in both cases.
6. Refuse a file with compiled code when the directory that it is unpacked into is on a mount
   that does not allow loading compiled code (``adapter-unpack-dir-noexec``), before any member
   is written and before a copy is verified. Without ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``, unpack
   it into a new directory of its own below the scratch directory of the stage, with the limits
   of the deployment. With it, use the unpacked copy of the worker for this checksum (research
   R24): verify it against the file of step 5, or unpack it when it is absent or differs. A disk
   error in the directory that the file is unpacked into, for example a full disk, refuses the
   run (``adapter-unpack-dir-error``), with the class of the error and no text of it.
7. Append that directory to the import path of the process. It is never placed first, so a
   module of Sync or of a provided library is always found before a module of the file.
8. Record the adapter name, version and checksum for the run (``run_adapter_uses``). The row of
   a run is never changed: a run that recorded another adapter version in an earlier execution
   stops here before any import (``adapter-version-changed``), and the next action is a new
   plan. An install or an activation between two executions is such a change. This is a
   safeguard: the Sync API does not start a plan or a sync of a run again, and an apply, a
   resume and a verify load no source adapter, so they never reach this step.
9. Import the classes that ``entry`` names, and refuse a module that was not loaded from the
   directory of step 6.

The cache holds the archive, and each use hashes the archive again. An unpacked copy is verified
against that archive before each run that uses it: the list of its files and directories, their
modes, and the size, CRC-32 and SHA-256 of each file. Adapter code runs as the same user as the
worker and can write the copy, so a manifest kept on the worker would not be enough; the expected
values come from the archive that the run has just verified (research R24). An adapter of an
earlier run therefore cannot change what a later run imports (FR-028). A cache or a copy that
cannot be read or written is not a reason to refuse a run: the file is then read from the object
store, or unpacked for the stage only, and one log line says so.

Each run that loads an adapter file or is refused from step 2 on logs one line with the time of each step that
completed, in seconds (``check``, ``read``, ``hash``, ``cache_write``, ``verify``, ``unpack``,
``record`` for the row of step 8, and ``import``): ``adapter loaded for the run``, or ``adapter not
loaded for the run`` with the cause code when it is refused (FR-030b). ``read_seconds`` and
``hash_seconds`` are apart when the file comes from the cache of the worker (``file_source=cache``).
When it comes from the object store (``file_source=object_store``), the product store verifies the
SHA-256 as part of the read, so ``read_seconds`` includes the hash and the line has no
``hash_seconds``. With an unpacked copy, ``copy_reused`` says whether the run used it without
unpacking; ``verify_seconds`` is the time of its verification, and the line has no
``unpack_seconds`` when the copy was reused.

No error and no log line of this module holds content of an adapter file, a member name, a
setting value or the text of an exception that adapter code raised.

Any other error of the loading step, such as a store error, a database error or an internal Sync
error, is not a refusal and has no cause code (FR-030f). It is raised again as an
:class:`AdapterLoadStepError` that holds the class of the error and not its text, so neither the
failure record nor the run log holds its message.
"""

from __future__ import annotations

import errno
import hashlib
import importlib
import os
import platform as host_platform
import sys
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp, mkstemp
from time import perf_counter
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol

import structlog

from infrahub_sync.adapter_files.archive import (
    DEFAULT_ARCHIVE_LIMITS,
    AdapterFileError,
    ArchiveLimits,
    expected_tree,
    unpack,
)
from infrahub_sync.adapter_files.declaration import SYNC_ADAPTER_NAMES
from infrahub_sync.adapter_files.libraries import (
    PURE_PLATFORM,
    PURE_PYTHON_TAG,
    check_stored_libraries,
    packaged_provided_libraries,
    target_of,
)
from infrahub_sync.product_store.adapter_versions import (
    ConfigurationAdapterChangedError,
    active_adapter_version,
    declaration_of,
    installed_sync_version,
)
from infrahub_sync.product_store.models import AdapterVersionRef
from infrahub_sync.product_store.store import (
    AdapterFileChecksumError,
    AdapterFileTooLargeError,
    AdapterFileUnavailableError,
)

try:
    from infrahub_sync.adapter_files import unpacked_copies
except ImportError:  # pragma: no cover - no `fcntl`: not a platform that the worker runs on
    unpacked_copies = None  # ty: ignore[invalid-assignment]

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration
    from infrahub_sync.adapter_files.libraries import ProvidedLibraries
    from infrahub_sync.configuration.capabilities import DeclarationSource
    from infrahub_sync.configuration.models import ConfigurationPackage
    from infrahub_sync.configuration.validation import AdapterValidation
    from infrahub_sync.product_store.adapter_installs import ActiveVersion
    from infrahub_sync.product_store.models import AdapterVersion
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
    "adapter-platform-mismatch",
    "adapter-file-unavailable",
    "adapter-file-too-large",
    "adapter-file-unreadable",
    "adapter-checksum-mismatch",
    "adapter-unpack-dir-noexec",
    "adapter-unpack-dir-error",
    "adapter-declaration-unreadable",
    "adapter-entry-outside-file",
    "adapter-load-failed",
    "adapter-version-changed",
]
"""The cause codes of a run that cannot load its adapter (``contracts/http-api.md``)."""

DEFAULT_CACHE_DIRECTORY: Final = Path("/var/lib/infrahub-sync/adapters")
"""Where a worker keeps the adapter files that it read, each as ``<sha256>.zip``."""

DEFAULT_CACHE_MAX_BYTES: Final = 256 * 1024 * 1024

_CACHE_SUFFIX: Final = ".zip"
_TEMPORARY_PREFIX: Final = ".writing-"
_UNPACK_PREFIX: Final = "infrahub-sync-adapter-"
_UNPACKED_NAME: Final = "files"
_LIBRARY_CAUSES: Final = frozenset({"adapter-library-version", "adapter-library-provided", "adapter-library-missing"})
_UNPACK_CAUSES: Final = frozenset({"adapter-file-unreadable", "adapter-file-too-large"})
ADAPTER_UNPACK_DIR_SETTING: Final = "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR"
"""The setting that names the directory where a worker unpacks adapter files.

The same name as ``infrahub_sync.service.settings.ADAPTER_UNPACK_DIR_ENV``, which this module
does not import: the loading step imports no service module.
"""
# What the message of a cause code adds, when the cause names a setting to change.
_MESSAGE_ADDITIONS: Final[dict[str, str]] = {
    "adapter-unpack-dir-noexec": (
        f"; set {ADAPTER_UNPACK_DIR_SETTING} to a directory on a mount that allows loading compiled code"
    ),
}
# How often step 2 to step 4 start again when an install or an activation changes the active
# version between the read of step 2 and the validation of step 4.
_ACTIVE_VERSION_RETRIES: Final = 3
_MACHINES: Final = {"amd64": "x86_64", "arm64": "aarch64"}
# The errors of an unpack that come from the name of a member, which the file system refuses: a
# fact of the file (``adapter-file-unreadable``). Every other error of the file system there is a
# disk error of the directory, a condition of the deployment (``adapter-unpack-dir-error``).
_MEMBER_NAME_ERRNOS: Final = frozenset({errno.ENAMETOOLONG, errno.EILSEQ, errno.EINVAL})


class AdapterLoadError(Exception):
    """A run cannot load the active version of its adapter. Nothing of the source was read.

    ``code`` is the cause code. ``adapter_name`` is the adapter that the source names, and
    ``adapter_version`` its active version, or ``None`` when it has none. ``findings`` holds the
    code and the location of each error finding of the validation at run start, for
    ``adapter-version-not-validated``; it never holds a message. ``error_type`` is the class
    name of the exception that an import raised, for ``adapter-load-failed``, or of the disk
    error, for ``adapter-unpack-dir-error``.
    """

    def __init__(
        self,
        code: AdapterLoadCause,
        *,
        adapter_name: str,
        adapter_version: str | None = None,
        findings: Sequence[tuple[str, str]] = (),
        error_type: str | None = None,
    ) -> None:
        self.code: AdapterLoadCause = code
        self.adapter_name = adapter_name
        self.adapter_version = adapter_version
        self.findings: tuple[tuple[str, str], ...] = tuple(findings)
        self.error_type = error_type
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


@dataclass(frozen=True)
class AdapterLoadSettings:
    """The deployment settings of the loading step. The caller reads them and passes them in.

    ``cache_directory`` is ``None`` for no cache. ``unpack_directory`` is the value of
    ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``, or ``None`` for the scratch directory of the stage.
    ``copies_max_bytes`` bounds the unpacked copies that the worker keeps below
    ``unpack_directory`` (research R24); ``None`` takes ``limits.max_unpacked_bytes``.
    """

    limits: ArchiveLimits = DEFAULT_ARCHIVE_LIMITS
    cache_directory: Path | None = DEFAULT_CACHE_DIRECTORY
    cache_max_bytes: int = DEFAULT_CACHE_MAX_BYTES
    unpack_directory: Path | None = None
    copies_max_bytes: int | None = None


@dataclass(frozen=True)
class LoadedAdapter:
    """The adapter version that a run loaded, and its two classes.

    ``directory`` is the directory that the file was unpacked into, which is on the import path
    of the process. ``sha256`` is the checksum that the run verified.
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

    def read_adapter_file(
        self, adapter_name: str, adapter_version: str, sha256_hex: str, *, size_bytes: int, limit: int
    ) -> bytes:
        """Return the bytes of an adapter file, only when they have the recorded size and SHA-256."""
        ...

    def record_run_adapter_use(
        self, run_id: str, *, adapter_name: str, adapter_version: str, sha256_hex: str, now: datetime | None = None
    ) -> RunAdapterUse:
        """Record the adapter version that a run loaded for its source, and return the row of the run."""
        ...


@dataclass
class _LoadTimes:
    """The time of each loading step of one run that completed, for the log line of the run (FR-030b)."""

    run_id: str
    started: float = field(default_factory=perf_counter)
    last: float = 0.0
    seconds: dict[str, float] = field(default_factory=dict)
    adapter: str | None = None
    adapter_version: str | None = None
    file_source: Literal["cache", "object_store"] | None = None
    size_bytes: int | None = None
    copy_reused: bool | None = None

    def __post_init__(self) -> None:
        self.last = self.started

    def step(self, name: str) -> None:
        """Record that the step ``name`` completed now; its time runs from the end of the step before."""
        now = perf_counter()
        self.seconds[f"{name}_seconds"] = round(now - self.last, 3)
        self.last = now

    def log(self, *, cause: str | None = None, error_type: str | None = None) -> None:
        """Log the line of the run: loaded when ``cause`` is ``None``, not loaded with ``cause`` otherwise.

        The line holds names, a version, a size, a cause code, the class name of an error and
        times. It holds no value of a setting and no text of an error.
        """
        fields: dict[str, Any] = {
            "run_id": self.run_id,
            "adapter": self.adapter,
            "adapter_version": self.adapter_version,
        }
        if cause is not None:
            fields["cause"] = cause
        if error_type is not None:
            fields["error_type"] = error_type
        if self.file_source is not None:
            fields["file_source"] = self.file_source
        if self.size_bytes is not None:
            fields["size_bytes"] = self.size_bytes
        if self.copy_reused is not None:
            fields["copy_reused"] = self.copy_reused
        fields.update(self.seconds)
        fields["load_seconds"] = round(perf_counter() - self.started, 3)
        if cause is None:
            logger.info("adapter loaded for the run", **fields)
        else:
            logger.warning("adapter not loaded for the run", **fields)


@dataclass
class _ProcessRecord:
    """What this process loaded: the result of each run, the directories it must remove, and its leases.

    A lease is the open lock file of an unpacked copy that a run of this process uses (research
    R24). The shared lock on it keeps another process from removing the copy until it is closed.
    It is also the open lock file of a private directory below ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``,
    whose path is in ``locks``: the exclusive lock on it keeps another run from sweeping it.
    """

    results: dict[str, LoadedAdapter | None] = field(default_factory=dict)
    holders: list[Path] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    leases: list[int] = field(default_factory=list)
    locks: list[Path] = field(default_factory=list)


# A second call for the same run in this process returns the first result: a ``sync`` asks twice.
_RECORD: Final = _ProcessRecord()


def load_registered_adapter(  # pylint: disable=too-many-arguments
    store: AdapterLoadStore,
    *,
    run_id: str,
    config_id: str,
    registry_version: int,
    package: ConfigurationPackage,
    scratch: Path,
    settings: AdapterLoadSettings,
    declarations: DeclarationSource | None = None,
    sync_version: str | None = None,
    provided: ProvidedLibraries | None = None,
) -> LoadedAdapter | None:
    """Load the active version of the adapter of a run's source, and return its classes.

    ``package`` is the stored package of the configuration version ``registry_version``, whose
    checksum the caller verified. ``scratch`` is the scratch directory of the stage; the file is
    unpacked below ``settings.unpack_directory`` when that is set. ``declarations`` gives the
    declaration of the destination adapter to the validation of step 4. ``sync_version`` and
    ``provided`` are those of this Sync when they are not given.

    Returns ``None``, and loads nothing, when the source names ``infrahub`` or ``genericrestapi``,
    which are part of Sync (FR-022b).

    The first result for ``run_id`` in this process is returned again by a later call. Call
    :func:`release_loaded_adapters` when the stage ends.

    Raises:
        AdapterLoadError: the run cannot load its adapter. See the module documentation.
        AdapterLoadStepError: a store, database or internal error; it holds the class of the
            error and not its text.
    """
    if run_id in _RECORD.results:
        return _RECORD.results[run_id]
    source = package.configuration.source
    # Before the check on the adapters of the Sync package: a stored version that sets the field is refused
    # whatever adapter its source names (FR-024a). This refusal reads nothing, logs nothing and
    # imports nothing, so it has no loading time to report.
    if source.adapter:
        raise AdapterLoadError(code="adapter-override-not-supported", adapter_name=source.name)
    times = _LoadTimes(run_id)
    times.adapter = source.name
    try:
        if source.name in SYNC_ADAPTER_NAMES:
            _RECORD.results[run_id] = None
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
    _RECORD.results[run_id] = loaded
    times.log()
    return loaded


def _loaded(  # pylint: disable=too-many-arguments
    store: AdapterLoadStore,
    version: AdapterVersion,
    *,
    run_id: str,
    scratch: Path,
    settings: AdapterLoadSettings,
    times: _LoadTimes,
) -> LoadedAdapter:
    """Do steps 5 to 9 for a checked and validated adapter version, and record the time of each step.

    Raises:
        AdapterLoadError: the run cannot load its adapter, or an earlier execution of the run
            recorded another adapter version (``adapter-version-changed``).
    """
    name, number = version.adapter_name, version.adapter_version
    times.adapter, times.adapter_version = name, number

    def refusal(code: AdapterLoadCause, **details: Any) -> AdapterLoadError:
        return AdapterLoadError(code, adapter_name=name, adapter_version=number, **details)

    data = _verified_file(store, version, settings, times)
    times.size_bytes = len(data)
    directory = _unpacked(data, version, scratch, settings, times)
    path = str(directory)
    sys.path.append(path)
    _RECORD.paths.append(path)
    recorded = store.record_run_adapter_use(
        run_id, adapter_name=name, adapter_version=number, sha256_hex=version.sha256
    )
    if (recorded.adapter_name, recorded.adapter_version, recorded.sha256) != (name, number, version.sha256):
        # The row of a run is never changed. An earlier execution of this run loaded another
        # adapter version, before an install or an activation, so this execution must not read
        # the source with this one: the run would mix the two.
        raise refusal(code="adapter-version-changed")
    # The database write of step 8 is timed apart, so that the import time is the import only.
    times.step("record")
    declaration = _declaration(version)
    try:
        adapter_class = _imported_class(declaration.entry.adapter, directory)
        model_base = _imported_class(declaration.entry.model, directory)
    except _EntryOutsideFileError:
        raise refusal(code="adapter-entry-outside-file") from None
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


def release_loaded_adapters() -> None:
    """Remove what :func:`load_registered_adapter` left in this process, when the stage ends.

    The directories unpacked for the stage are removed. An unpacked copy below
    ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`` stays for a later run, and its lease is closed. The
    entries leave the import path, the modules that were loaded from them leave ``sys.modules``,
    and the record of the process is emptied. Calling it when nothing was loaded changes nothing.
    """
    for path in _RECORD.paths:
        with suppress(ValueError):
            sys.path.remove(path)
        for module_name, module in list(sys.modules.items()):
            if _is_below(getattr(module, "__file__", None), Path(path)):
                del sys.modules[module_name]
    for holder in _RECORD.holders:
        rmtree(holder, ignore_errors=True)
    # Before the lock is released: a lock file with no lock and no directory is swept anyway.
    for lock_path in _RECORD.locks:
        with suppress(OSError):
            lock_path.unlink()
    for lease in _RECORD.leases:
        with suppress(OSError):
            os.close(lease)
    _RECORD.paths.clear()
    _RECORD.holders.clear()
    _RECORD.leases.clear()
    _RECORD.locks.clear()
    _RECORD.results.clear()
    importlib.invalidate_caches()


# --- Steps 2 to 4: the adapter version, its checks and the validation ------------------------------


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
    still the active version. When an install or an activation changed it in between, the steps
    start again with the new version, so the version that is returned is the one that the
    validation row names.
    """
    for _ in range(_ACTIVE_VERSION_RETRIES):
        version = active_adapter_version(store, source_name)
        if version is None:
            raise AdapterLoadError(code="adapter-not-installed", adapter_name=source_name)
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


def _require_usable(version: AdapterVersion, sync_version: str, provided: ProvidedLibraries | None) -> None:
    """Refuse an adapter version that this process cannot use (step 3)."""

    def refusal(code: AdapterLoadCause) -> AdapterLoadError:
        return AdapterLoadError(code, adapter_name=version.adapter_name, adapter_version=version.adapter_version)

    if version.state != "registered":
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
        # Not a processor type that the Sync image is published for: no file states it.
        raise refusal(code="adapter-platform-mismatch") from None
    findings = check_stored_libraries(version.libraries, provided, target)
    if findings:
        code = findings[0].code
        raise refusal(code if code in _LIBRARY_CAUSES else "adapter-library-version")  # ty: ignore[invalid-argument-type]
    if not _fits_this_process(version, machine):
        raise refusal(code="adapter-platform-mismatch")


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


def _fits_this_process(version: AdapterVersion, machine: str) -> bool:
    """Whether the interpreter and the processor type of this process can load the file."""
    if version.platform == PURE_PLATFORM:
        return version.python_tag == PURE_PYTHON_TAG
    name = _MACHINES.get(machine.lower(), machine.lower())
    return (
        sys.platform == "linux"
        and version.platform == f"linux_{name}"
        and version.python_tag == f"cp{sys.version_info.major}{sys.version_info.minor}"
    )


# --- Step 5: the file, from the cache or from the object store ------------------------------------


def _verified_file(
    store: AdapterLoadStore, version: AdapterVersion, settings: AdapterLoadSettings, times: _LoadTimes
) -> bytes:
    """Return the bytes of the adapter file, with the size and the SHA-256 of the row.

    Records the steps ``read`` and ``hash`` for a file of the cache, and ``read``, which includes
    the hash, and ``cache_write`` for a file of the object store.
    """

    def refusal(code: AdapterLoadCause) -> AdapterLoadError:
        return AdapterLoadError(code, adapter_name=version.adapter_name, adapter_version=version.adapter_version)

    if version.size_bytes > settings.limits.max_file_bytes:
        raise refusal(code="adapter-file-too-large")
    cached = _read_cached(version, settings, times)
    if cached is not None:
        logger.info(
            "adapter file read from the cache of the worker",
            adapter=version.adapter_name,
            adapter_version=version.adapter_version,
        )
        return cached
    try:
        data = store.read_adapter_file(
            version.adapter_name,
            version.adapter_version,
            version.sha256,
            size_bytes=version.size_bytes,
            limit=settings.limits.max_file_bytes,
        )
    except AdapterFileTooLargeError:
        raise refusal(code="adapter-file-too-large") from None
    except AdapterFileUnavailableError:
        raise refusal(code="adapter-file-unavailable") from None
    except AdapterFileChecksumError:
        raise refusal(code="adapter-checksum-mismatch") from None
    times.file_source = "object_store"
    times.step("read")
    logger.info(
        "adapter file read from the object store",
        adapter=version.adapter_name,
        adapter_version=version.adapter_version,
    )
    _write_cached(data, version, settings)
    times.step("cache_write")
    return data


def _cache_path(version: AdapterVersion, directory: Path) -> Path:
    return directory / f"{version.sha256}{_CACHE_SUFFIX}"


def _read_cached(version: AdapterVersion, settings: AdapterLoadSettings, times: _LoadTimes) -> bytes | None:
    """Return the cached file when it has the size and the SHA-256 of the row, or ``None`` when absent.

    The file is hashed on each use. A cached file that differs from the row is removed and the
    run is refused: something changed a file that only Sync writes.

    Raises:
        AdapterLoadError: with the code ``adapter-checksum-mismatch``.
    """
    if settings.cache_directory is None:
        return None
    path = _cache_path(version, settings.cache_directory)
    try:
        if path.is_symlink() or not path.is_file():
            if path.is_symlink():
                path.unlink()
            return None
        matches = path.stat().st_size == version.size_bytes
        data = path.read_bytes() if matches else b""
    except OSError as error:
        logger.warning("adapter file cache cannot be read; reading the object store", error_type=type(error).__name__)
        return None
    times.file_source = "cache"
    times.step("read")
    verified = matches and len(data) == version.size_bytes and hashlib.sha256(data).hexdigest() == version.sha256
    if matches:
        times.step("hash")
    if not verified:
        with suppress(OSError):
            path.unlink()
        logger.warning(
            "cached adapter file differs from its record and was removed",
            adapter=version.adapter_name,
            adapter_version=version.adapter_version,
        )
        raise AdapterLoadError(
            code="adapter-checksum-mismatch", adapter_name=version.adapter_name, adapter_version=version.adapter_version
        )
    with suppress(OSError):
        # The time of the last use, which decides what is removed first.
        os.utime(path)
    return data


def _write_cached(data: bytes, version: AdapterVersion, settings: AdapterLoadSettings) -> None:
    """Keep a verified file in the cache, and remove the files used least recently over the limit.

    The file is written under a temporary name and renamed, so another process never reads a
    part of it. A file larger than the whole cache is not kept. A failure is logged once and
    does not refuse the run.
    """
    directory = settings.cache_directory
    if directory is None or len(data) > settings.cache_max_bytes:
        return
    path = _cache_path(version, directory)
    temporary: Path | None = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        # A new name that no other process or thread can hold, created with mode 0600.
        descriptor, name = mkstemp(prefix=_TEMPORARY_PREFIX, dir=directory)
        temporary = Path(name)
        with os.fdopen(descriptor, "wb") as sink:
            sink.write(data)
        temporary.replace(path)
        _evict(directory, keep=path, max_bytes=settings.cache_max_bytes)
    except OSError as error:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink()
        logger.warning("adapter file cache cannot be written; the run goes on", error_type=type(error).__name__)


def _evict(directory: Path, *, keep: Path, max_bytes: int) -> None:
    """Remove cached files, the one used least recently first, until the cache fits ``max_bytes``."""
    entries: list[tuple[float, int, Path]] = []
    for entry in directory.iterdir():
        if entry.name.endswith(_CACHE_SUFFIX) and not entry.is_symlink() and entry.is_file():
            status = entry.stat()
            entries.append((status.st_mtime, status.st_size, entry))
    total = sum(size for _, size, _ in entries)
    for _, size, entry in sorted(entries, key=lambda item: (item[0], item[2].name)):
        if total <= max_bytes:
            return
        if entry == keep:
            continue
        with suppress(FileNotFoundError):
            entry.unlink()
        total -= size


# --- Steps 6 and 7: the directory of the stage ----------------------------------------------------


def _unpacked(
    data: bytes,
    version: AdapterVersion,
    scratch: Path,
    settings: AdapterLoadSettings,
    times: _LoadTimes | None = None,
) -> Path:
    """Return the resolved path of a directory that holds the file unpacked, verified for this run.

    The mount of the base directory is checked first, so a file that cannot load from it is
    refused before any directory is created below it, before a copy is verified and before any
    member is written.

    When ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`` is set, the directory is the unpacked copy of the
    worker for this checksum, verified against the file before it is used, or made when it is
    absent (research R24). Otherwise the file is unpacked into a new directory of its own below
    the scratch directory of the stage. Records the steps ``verify`` and ``unpack`` that ran.

    Raises:
        AdapterLoadError: with the code ``adapter-unpack-dir-noexec``, ``adapter-unpack-dir-error``,
            ``adapter-file-unreadable`` or ``adapter-file-too-large``.
    """
    times = times if times is not None else _LoadTimes(run_id="")
    base = settings.unpack_directory or scratch
    try:
        base.mkdir(parents=True, exist_ok=True)
        _require_loadable_mount(base, version)
    except OSError as error:
        raise _unpack_dir_refusal(error, version) from None
    if settings.unpack_directory is not None and unpacked_copies is not None:
        # What a stopped process left there: nothing removes the scratch directory of its stage.
        unpacked_copies.sweep_private_directories(base, _UNPACK_PREFIX)
        try:
            return _copy_for_run(data, version, base / unpacked_copies.COPIES_NAME, settings, times)
        except OSError as error:
            # A copy that cannot be read, locked or written is not a reason to refuse the run.
            logger.warning(
                "unpacked copy of the adapter file cannot be used; unpacking for this run only",
                adapter=version.adapter_name,
                adapter_version=version.adapter_version,
                error_type=type(error).__name__,
            )
    directory = _private_unpack(data, version, base, settings.limits, sweepable=settings.unpack_directory is not None)
    times.step("unpack")
    return directory


def _unpack_refusal(error: AdapterFileError, version: AdapterVersion) -> AdapterLoadError:
    code: AdapterLoadCause = error.code if error.code in _UNPACK_CAUSES else "adapter-file-unreadable"
    return AdapterLoadError(code, adapter_name=version.adapter_name, adapter_version=version.adapter_version)


def _unpack_dir_refusal(error: OSError, version: AdapterVersion) -> AdapterLoadError:
    """Return the refusal of a disk error in the directory that the file is unpacked into (FR-030d).

    The refusal holds the class of the error, never its text: the text holds the path of the
    directory or of a member. A condition of the deployment, outside the repair list.
    """
    logger.warning(
        "the directory that the worker unpacks adapter files into gives a disk error",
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


def _private_unpack(
    data: bytes, version: AdapterVersion, base: Path, limits: ArchiveLimits, *, sweepable: bool = False
) -> Path:
    """Unpack the file into a new directory of its own below ``base``, removed when the stage ends.

    ``sweepable`` is true below ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``, which outlives a stage: the
    run then holds a lock on the directory until the stage ends, so that a later run removes a
    directory that a stopped process left (:func:`unpacked_copies.sweep_private_directories`).
    """
    try:
        if sweepable and unpacked_copies is not None:
            holder, lease = unpacked_copies.private_directory(base, _UNPACK_PREFIX)
            _RECORD.leases.append(lease)
            _RECORD.locks.append(unpacked_copies.private_lock_path(holder))
        else:
            holder = Path(mkdtemp(prefix=_UNPACK_PREFIX, dir=base))
        _RECORD.holders.append(holder)
        directory = holder / _UNPACKED_NAME
        unpack(data, directory, limits)
        return directory.resolve()
    except AdapterFileError as error:
        raise _unpack_refusal(error, version) from None
    except OSError as error:
        # The text of the error holds the path of the member or of the directory, so it is not
        # kept. A member name that the file system refuses is a fact of the file; any other error
        # is a disk error of the directory, for example a full disk.
        if error.errno in _MEMBER_NAME_ERRNOS:
            raise AdapterLoadError(
                code="adapter-file-unreadable",
                adapter_name=version.adapter_name,
                adapter_version=version.adapter_version,
            ) from None
        raise _unpack_dir_refusal(error, version) from None


# --- Step 6 with INFRAHUB_SYNC_ADAPTER_UNPACK_DIR: the verified unpacked copy (research R24) ----------


def _copy_for_run(
    data: bytes, version: AdapterVersion, copies: Path, settings: AdapterLoadSettings, times: _LoadTimes
) -> Path:
    """Return the verified copy of the file for this run, and keep a lease on it until the stage ends.

    The expected content is read from ``data``, whose size and SHA-256 the run has just verified.
    A copy that differs is removed and made again, and one line is logged. When another run uses
    that copy, it cannot be removed: this run then unpacks the file into a directory of its own.

    Raises:
        AdapterLoadError: with the code ``adapter-file-unreadable`` or ``adapter-file-too-large``.
        OSError: the copy cannot be read, locked or written.
    """
    assert unpacked_copies is not None
    max_bytes = settings.copies_max_bytes
    max_bytes = settings.limits.max_unpacked_bytes if max_bytes is None else max_bytes

    def made() -> bool:
        try:
            return unpacked_copies.make_copy(data, name, copies, expected, limits=settings.limits, max_bytes=max_bytes)
        except AdapterFileError as error:
            raise _unpack_refusal(error, version) from None

    try:
        expected = expected_tree(data, settings.limits)
    except AdapterFileError as error:
        raise _unpack_refusal(error, version) from None
    copies.mkdir(parents=True, exist_ok=True)
    name = version.sha256
    directory = copies / name
    lease = unpacked_copies.lock(copies / f"{name}{unpacked_copies.USE_SUFFIX}", exclusive=False)
    _RECORD.leases.append(lease)
    with suppress(OSError):
        # The time of the last use, which decides which unused copy is removed first.
        os.utime(lease)
    times.copy_reused = False
    # When another run made the copy while this run waited, this run verifies it like any copy.
    if not os.path.lexists(directory) and made():
        times.step("unpack")
        return directory.resolve()
    mismatch = unpacked_copies.copy_mismatch(directory, expected)
    times.step("verify")
    if mismatch is None:
        times.copy_reused = True
        return directory.resolve()
    logger.warning(
        "unpacked copy of the adapter file differs from the file",
        adapter=version.adapter_name,
        adapter_version=version.adapter_version,
        mismatch=mismatch,
    )
    # Without waiting: a lock that another run holds means that run uses the copy.
    if unpacked_copies.try_exclusive(lease):
        unpacked_copies.remove_copy(copies, name)
        # Back to a shared lock: other runs may use the copy as soon as it is made.
        unpacked_copies.share(lease)
        if made():
            times.step("unpack")
            return directory.resolve()
    logger.warning(
        "unpacked copy of the adapter file is in use; unpacking for this run only",
        adapter=version.adapter_name,
        adapter_version=version.adapter_version,
    )
    private = _private_unpack(data, version, copies.parent, settings.limits, sweepable=True)
    times.step("unpack")
    return private


def _require_loadable_mount(directory: Path, version: AdapterVersion) -> None:
    """Refuse a file with compiled code whose directory is on a mount that does not allow loading it.

    Compiled code cannot be loaded from a mount with the option ``noexec`` (research R23). The
    cause and the message say so, and the administrator sets ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``
    to a directory on a mount that allows it. ``directory`` is the directory that the file is
    unpacked below; a directory created in it is on the same mount.

    Raises:
        AdapterLoadError: with the code ``adapter-unpack-dir-noexec``.
    """
    if version.platform == PURE_PLATFORM:
        return
    noexec = getattr(os, "ST_NOEXEC", 0)
    if noexec and os.statvfs(directory).f_flag & noexec:
        raise AdapterLoadError(
            code="adapter-unpack-dir-noexec", adapter_name=version.adapter_name, adapter_version=version.adapter_version
        )


# --- Step 9: the classes ---------------------------------------------------------------------------


class _EntryOutsideFileError(Exception):
    """A module that ``entry`` names was not loaded from the unpacked file."""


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
        _EntryOutsideFileError: the module was loaded from another place.
        AttributeError: the module has no such class.
    """
    module_name, _, class_name = entry.partition(":")
    module = importlib.import_module(module_name)
    if not _is_below(getattr(module, "__file__", None), directory):
        raise _EntryOutsideFileError
    found = getattr(module, class_name, None)
    if not isinstance(found, type):
        msg = "the module has no class with the name that the declaration states"
        raise AttributeError(msg)  # noqa: TRY004 - the declaration names an attribute that is no class
    return found
