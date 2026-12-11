"""The fetch and the checks of an install from an adapter source, in the Sync API (spec 031, T237).

During the install request, the Sync API reads the tree of the commit below the directory with
``git`` (FR-079), applies the rules of a source to the files as data, refuses the name of the adapter
that is part of Sync, checks the Sync versions and the module names, packs the stored source under the
size limit of the deployment (FR-091), reads the metadata of each locked wheel from the package index
for ``linux/amd64`` and ``linux/arm64`` (research R33, T235), and checks the libraries for both
processor types (FR-015). No code of the project or of a library runs (FR-008, FR-064).

:func:`fetch_and_check` returns what the install stores, or raises :class:`SourceInstallRefusedError`
with the status, the code and the message of the refusal. Nothing is stored here: the caller writes the
stored source, the version row, the history entry and the event in one transaction
(``install_adapter_version`` of the product store).

The token of the adapter source goes to the ``git`` processes of this fetch only, for the address
stored with it (FR-069). No error, message or log line holds it, a password of an index or a proxy
value.
"""

from __future__ import annotations

import hashlib
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

import structlog

from infrahub_sync.adapter_files.git_source import GIT_UNAVAILABLE, GitReadError, GitTree, read_repository
from infrahub_sync.adapter_files.libraries import check_stored_libraries, check_sync_versions, source_module_findings
from infrahub_sync.adapter_files.lock import LOCK_FILE_NAME, LockError
from infrahub_sync.adapter_files.process_group import Deadline, TimeLimitPassedError
from infrahub_sync.adapter_files.source_archive import SourceArchiveError, check_source, source_archive_limits
from infrahub_sync.adapter_files.wheel_metadata import WheelMetadataError, image_targets, read_locked_libraries
from infrahub_sync.adapter_files.worker_download import INDEX_UNAVAILABLE
from infrahub_sync.product_store.adapter_sources_stored import StoredSourceTooLargeError, pack_source
from infrahub_sync.product_store.models import normalized_adapter_version

from .adapter_checks import AdapterFileRefusedError, check_sync_adapter_name

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from infrahub_sync.adapter_files.libraries import LibraryFinding, ProvidedLibraries
    from infrahub_sync.adapter_files.lock import ProjectLock
    from infrahub_sync.adapter_files.source_archive import AdapterSource
    from infrahub_sync.product_store.adapter_sources_stored import StoredSource

    from .settings import RuntimeNetwork

logger = structlog.get_logger(__name__)

FETCH_TIME_LIMIT_SECONDS: Final = 600
"""How long the fetch of one install may take, in seconds: every ``git`` process and every read of
the package index together. The CLI waits 60 seconds more for the answer.

The time limit of a build job of the alpha, 600 seconds by default; step 27 removes its setting.
"""
_REFUSED_STATUS: Final = 422
# A server that the Sync API reads did not answer: the repository or the package index.
_UNAVAILABLE_STATUS: Final = 502
_UNAVAILABLE_CODES: Final = frozenset({GIT_UNAVAILABLE, INDEX_UNAVAILABLE})
_DECLARATION_INVALID: Final = "adapter-declaration-invalid"
_VERSION_MESSAGE: Final = "the declaration states a version that an adapter version cannot record"
_TIME_MESSAGE: Final = "the read of the adapter source passed the time limit of an install"


class SourceInstallRefusedError(Exception):
    """An install from an adapter source is refused. Nothing was stored.

    ``status`` and ``code`` are those of the answer; ``details`` names a library, a field or a
    limit. ``name`` and ``version`` are those of the declaration once it was read, for the event of
    the refusal. The message holds names, versions and paths that the source states, and no value.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        status: int,
        code: str,
        message: str,
        *,
        details: Mapping[str, Any] | None = None,
        name: str | None = None,
        version: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = dict(details) if details else None
        self.name = name
        self.version = version


class RepositoryReader(Protocol):
    """Reads the tree of a commit of an adapter source: :func:`read_repository`."""

    def __call__(  # pylint: disable=too-many-arguments
        self,
        address: str,
        reference: str,
        directory: str | None,
        *,
        token: str | None,
        work: Path,
        deadline: Deadline,
        limits: Any,
        ca_bundle: Path | None = None,
        program: str | None = None,
        proxy: Mapping[str, str] | None = None,
        provided: Collection[str] = (),
    ) -> GitTree:
        """Return the files of the project at the commit, below the directory, and of each directory that its lock names."""
        ...


@dataclass(frozen=True)
class FetchedSource:
    """A source that passed every check of an install, and what the install stores of it.

    ``version`` is the version of the declaration in its normal form. ``libraries`` is the JSON text
    of the requirements of each locked library (``adapter_versions.libraries``). ``stored`` is the
    stored source, whose SHA-256 is the checksum of the version.
    """

    source: AdapterSource = field(repr=False)
    commit: str
    name: str
    version: str
    libraries: str = field(repr=False)
    stored: StoredSource = field(repr=False)
    lock_sha256: str


def _refused(status: int, code: str, message: str, **keywords: Any) -> SourceInstallRefusedError:
    return SourceInstallRefusedError(status, code, message, **keywords)


def _status(code: str) -> int:
    return _UNAVAILABLE_STATUS if code in _UNAVAILABLE_CODES else _REFUSED_STATUS


def _first(findings: Sequence[LibraryFinding], name: str, version: str) -> SourceInstallRefusedError | None:
    if not findings:
        return None
    first = findings[0]
    details = {"findings": [{"code": finding.code, "message": finding.message} for finding in findings]}
    return _refused(_REFUSED_STATUS, first.code, first.message, details=details, name=name, version=version)


def _read(  # pylint: disable=too-many-arguments
    read: RepositoryReader,
    *,
    address: str,
    reference: str,
    directory: str,
    token: str | None,
    network: RuntimeNetwork,
    max_source_bytes: int,
    deadline: Deadline,
    provided: Collection[str],
) -> GitTree:
    try:
        with tempfile.TemporaryDirectory(prefix="adapter-install-") as work:
            return read(
                address,
                reference,
                directory,
                token=token,
                work=Path(work),
                deadline=deadline,
                limits=source_archive_limits(max_source_bytes),
                ca_bundle=network.ca_bundle,
                proxy=network.proxy,
                provided=provided,
            )
    except GitReadError as error:
        raise _refused(_status(error.code), error.code, str(error)) from None
    except SourceArchiveError as error:
        raise _refused(_REFUSED_STATUS, error.code, str(error), details=error.details) from None
    except TimeLimitPassedError:
        raise _refused(_UNAVAILABLE_STATUS, GIT_UNAVAILABLE, _TIME_MESSAGE) from None


def fetch_and_check(  # pylint: disable=too-many-arguments,too-many-locals
    *,
    address: str,
    reference: str,
    directory: str,
    token: str | None,
    provided: ProvidedLibraries,
    network: RuntimeNetwork,
    max_source_bytes: int,
    read: RepositoryReader = read_repository,
    read_libraries: Callable[..., str] = read_locked_libraries,
) -> FetchedSource:
    """Fetch the source of an install and run every check of FR-015 on it, as data.

    ``provided`` holds the libraries and the version of this Sync. ``network`` holds the sync configuration
    indexes, the proxy variables and the certificates of the Sync API. ``max_source_bytes`` is the
    size limit of a stored source (``INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES``); it bounds the read of
    the tree and the stored source. The Git read and the reads of the package index share one
    deadline, :data:`FETCH_TIME_LIMIT_SECONDS` from the start.

    Raises:
        SourceInstallRefusedError: the refusal of the first check that fails. Nothing is stored.
    """
    deadline = Deadline.after(FETCH_TIME_LIMIT_SECONDS)
    tree = _read(
        read,
        address=address,
        reference=reference,
        directory=directory,
        token=token,
        network=network,
        max_source_bytes=max_source_bytes,
        deadline=deadline,
        provided=provided.versions,
    )
    try:
        source = check_source(tree.files, provided=provided.versions, reserved=check_sync_adapter_name)
    except SourceArchiveError as error:
        raise _refused(_REFUSED_STATUS, error.code, str(error), details=error.details) from None
    except AdapterFileRefusedError as error:
        raise _refused(
            _REFUSED_STATUS, error.code, str(error), details=error.details, name=error.name, version=error.version
        ) from None
    name = source.declaration.name
    try:
        version = normalized_adapter_version(source.declaration.version)
    except ValueError:
        raise _refused(_REFUSED_STATUS, _DECLARATION_INVALID, _VERSION_MESSAGE, details={"field": "version"}) from None
    refusal = _first(check_sync_versions(source.declaration, provided.sync_version), name, version)
    refusal = refusal or _first(source_module_findings(source.installed_paths, provided), name, version)
    if refusal is not None:
        raise refusal
    try:
        stored = pack_source(tree.files, max_bytes=max_source_bytes)
    except StoredSourceTooLargeError as error:
        raise _refused(
            _REFUSED_STATUS, error.code, str(error), details=error.details, name=name, version=version
        ) from None
    libraries = _locked_libraries(read_libraries, source.lock, provided, network, (name, version), deadline)
    for target in image_targets(provided):
        refusal = _first(check_stored_libraries(libraries, provided, target), name, version)
        if refusal is not None:
            raise refusal
    logger.info(
        "adapter source fetched and checked",
        adapter=name,
        version=version,
        commit=tree.commit,
        files=len(tree.files),
        sha256=stored.sha256,
    )
    return FetchedSource(
        source=source,
        commit=tree.commit,
        name=name,
        version=version,
        libraries=libraries,
        stored=stored,
        lock_sha256=hashlib.sha256(tree.files.get(LOCK_FILE_NAME, b"")).hexdigest(),
    )


def _locked_libraries(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    read_libraries: Callable[..., str],
    lock: ProjectLock,
    provided: ProvidedLibraries,
    network: RuntimeNetwork,
    subject: tuple[str, str],
    deadline: Deadline,
) -> str:
    """Read the requirements of each locked wheel from the package index of the Sync API (T235).

    ``subject`` is the name and the version of the declaration. The reads stop at ``deadline``.
    """
    name, version = subject
    try:
        return read_libraries(
            lock,
            provided=provided.versions,
            targets=image_targets(provided),
            setting=network.setting,
            ca_bundle=network.ca_bundle,
            proxy=network.proxy,
            deadline=deadline,
        )
    except WheelMetadataError as error:
        details = {
            key: value
            for key, value in (
                ("library", error.library),
                ("version", error.version),
                ("processor", error.processor),
                ("address", error.address),
            )
            if value is not None
        }
        raise _refused(
            _status(error.code), error.code, str(error), details=details or None, name=name, version=version
        ) from None
    except LockError as error:
        details = {"library": error.library} if error.library is not None else None
        raise _refused(_REFUSED_STATUS, error.code, str(error), details=details, name=name, version=version) from None
