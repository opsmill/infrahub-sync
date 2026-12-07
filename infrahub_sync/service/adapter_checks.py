"""The checks on an adapter file that every registration applies (spec 031, contracts/adapter-file.md).

Two callers record an adapter file: the install route (``adapter_actions``) and the start, which
installs or adds the adapter files of the image (``adapter_bootstrap``). Both call
:func:`check_adapter_file`, so a file is checked in the same way and in the same order whichever of
the two records it:

1. the archive rules and the limits on the unpacked size and on the members;
2. the declaration, the name and the version that a record can hold, then the reserved names
   (``adapter-name-reserved``): ``infrahub`` and ``genericrestapi`` for every caller, and the names of
   :func:`check_reserved_name` or :func:`check_reserved_file_name` for an install;
3. ``sync_versions`` against the version of this Sync;
4. the libraries, the modules, the members and the platform, against the libraries that Sync provides.

The reserved names (FR-020): ``infrahub`` and ``genericrestapi`` are part of Sync and are never
installed, and the names of the list that the image build wrote are installed only from an adapter
source whose address is the OpsMill repository, at a release tag of it, or from a prebuilt file
when the account that installs it gives the option ``allow_reserved_name`` (decision of 2026-12-01). A source
archive and an adapter source call :func:`check_reserved_name`; a prebuilt file calls
:func:`check_reserved_file_name`. A start passes no such check, because it installs or adds the
files of the image under their reserved names.

This module reads the bytes and the metadata of a file. It never imports, runs or unpacks anything
from it (FR-008). A refusal holds names and versions that the file states, and no other content.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import urlsplit

from infrahub_sync.adapter_files.archive import AdapterFileError, ArchiveLimits, read_archive
from infrahub_sync.adapter_files.declaration import (
    SYNC_ADAPTER_NAMES,
    AdapterDeclarationError,
    parse_declaration,
)
from infrahub_sync.adapter_files.libraries import check_libraries, check_sync_versions, stored_libraries, target_of
from infrahub_sync.product_store import AdapterFileKeyError, NewAdapterVersion
from infrahub_sync.product_store.models import ADAPTER_NAME_PATTERN, normalized_adapter_version
from infrahub_sync.product_store.store import adapter_file_key

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence

    from infrahub_sync.adapter_files.archive import ArchiveView
    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration
    from infrahub_sync.adapter_files.libraries import LibraryFinding, ProvidedLibraries
    from infrahub_sync.product_store.models import AdapterOrigin

# The one repository from which a name of the image is installed, at a release tag (FR-020).
OPSMILL_REPOSITORY: Final = "https://github.com/opsmill/infrahub-sync"
ADAPTER_NAME_RESERVED: Final = "adapter-name-reserved"


_OPSMILL_HOST: Final = "github.com"
_OPSMILL_PATH: Final = "/opsmill/infrahub-sync"


def is_opsmill_repository(address: str) -> bool:
    """Return whether ``address`` is the OpsMill repository, the one source of a reserved name (FR-020).

    The spellings of :data:`OPSMILL_REPOSITORY` that GitHub serves as the same repository are
    equivalent: any letter case of the scheme and of the host, one trailing ``/``, and one trailing
    ``.git`` (also ``.git/``), so the clone address counts. The path is compared as written
    otherwise, with its letter case. An address with a user, a port, a query or a fragment, another
    host, another path, or ``http`` is not the OpsMill repository. Only the decision on a reserved
    name reads this: the stored address, the address that ``git`` reads and the binding of the token
    stay as the administrator wrote them.
    """
    try:
        parts = urlsplit(address)
    except ValueError:
        return False
    if parts.scheme.lower() != "https" or parts.netloc.lower() != _OPSMILL_HOST or parts.query or parts.fragment:
        return False
    if "?" in address or "#" in address:
        return False
    path = parts.path.removesuffix("/")
    path = path.removesuffix(".git")
    return path == _OPSMILL_PATH


_ADAPTER_NAME: Final = re.compile(ADAPTER_NAME_PATTERN)
_DECLARATION_INVALID: Final = "adapter-declaration-invalid"
_PLATFORM_MISMATCH: Final = "adapter-platform-mismatch"
_SYNC_NAME_MESSAGE = "the adapter name {name!r} is reserved: this adapter is part of Sync and is never installed"
_IMAGE_NAME_MESSAGE = (
    "the adapter name {name!r} is reserved: the Sync image carries this adapter, so a version of it is installed "
    "only from an adapter source of the OpsMill repository ({repository}) at a release tag; give your adapter "
    "another name, such as {name}-acme"
)
_IMAGE_NAME_FILE_MESSAGE = (
    "the adapter name {name!r} is reserved: the Sync image carries this adapter, so a version of it is installed "
    "from an adapter source of the OpsMill repository ({repository}) at a release tag, or from a prebuilt file "
    "only with the option allow_reserved_name (`infrahub-sync adapters install --file FILE "
    "--allow-reserved-name`), which takes the origin of the file on trust; give your own adapter another name, "
    "such as {name}-acme"
)
_NAME_OR_VERSION_MESSAGE = (
    "declaration field {field!r} is invalid: an adapter name holds at most 128 characters, and a version "
    "holds at most 64 characters once it is normalized"
)
_TARGET_MESSAGE = (
    "this Sync API runs on a processor type that the Sync image is not published for, so it cannot check "
    "the platform of an adapter file"
)
_LIMIT_MAXIMUM: Final = {
    "file-bytes": "max_file_bytes",
    "unpacked-bytes": "max_unpacked_bytes",
    "members": "max_members",
}


class AdapterFileRefusedError(Exception):
    """An adapter file fails a check of ``contracts/adapter-file.md``.

    ``code`` is the code of the check, and the text of the error is its message. ``details`` is what
    the error envelope of the route carries, or ``None``. ``name`` and ``version`` are those of the
    declaration, the version in its normal form; both are ``None`` for a refusal that comes before
    the declaration gives a name and a version that a record can hold.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        name: str | None = None,
        version: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = details
        self.name = name
        self.version = version


@dataclass(frozen=True)
class CheckedAdapterFile:
    """An adapter file that passed the checks, and what a registration records of it.

    ``version`` is the version of the declaration in its normal form. ``sha256`` and ``size_bytes``
    are those of the bytes of the file.
    """

    name: str
    version: str
    sha256: str
    size_bytes: int
    declaration: AdapterFileDeclaration
    view: ArchiveView

    def new_version(self, *, origin: AdapterOrigin) -> NewAdapterVersion:
        """Return the record of this file for one registration.

        Raises:
            pydantic.ValidationError: the declaration states a value that the record refuses. The
                checks hold every rule of the record, so this answers a rule added there later.
        """
        return NewAdapterVersion(
            adapter_name=self.name,
            adapter_version=self.version,
            sha256=self.sha256,
            size_bytes=self.size_bytes,
            python_tag=self.declaration.python_tag,
            platform=self.declaration.platform,
            declaration=self.declaration.model_dump(mode="json"),
            sync_versions=self.declaration.sync_versions,
            libraries=stored_libraries(self.view),
            origin=origin,
        )


def _limit_details(error: AdapterFileError, limits: ArchiveLimits) -> dict[str, Any] | None:
    if error.limit is None:
        return None
    return {"limit": error.limit, "maximum": getattr(limits, _LIMIT_MAXIMUM[error.limit])}


def _named(declaration: AdapterFileDeclaration, checksum: str) -> tuple[str, str]:
    """Return the name and the normalized version of the declaration.

    Raises:
        AdapterFileRefusedError: ``adapter-declaration-invalid`` for a name or a version that a
            record cannot hold, and ``adapter-name-reserved`` for the name ``infrahub``.
    """
    field: str | None = None
    version = ""
    if _ADAPTER_NAME.fullmatch(declaration.name) is None:
        field = "name"
    else:
        try:
            version = normalized_adapter_version(declaration.version)
            adapter_file_key(declaration.name, version, checksum)
        except (ValueError, AdapterFileKeyError):
            field = "version"
    if field is not None:
        raise AdapterFileRefusedError(
            _DECLARATION_INVALID, _NAME_OR_VERSION_MESSAGE.format(field=field), details={"field": field}
        )
    if declaration.name in SYNC_ADAPTER_NAMES:
        raise AdapterFileRefusedError(
            ADAPTER_NAME_RESERVED,
            _SYNC_NAME_MESSAGE.format(name=declaration.name),
            details={"name": declaration.name},
            name=declaration.name,
            version=version,
        )
    return declaration.name, version


def _require_no_finding(findings: Sequence[LibraryFinding], name: str, version: str) -> None:
    """Refuse a file with a finding: the code and the message of the first, and each finding in ``details``."""
    if not findings:
        return
    first = findings[0]
    details = {"findings": [{"code": finding.code, "message": finding.message} for finding in findings]}
    raise AdapterFileRefusedError(first.code, first.message, details=details, name=name, version=version)


def check_reserved_name(
    name: str,
    version: str | None = None,
    *,
    image_names: Collection[str],
    opsmill_release_tag: bool = False,
) -> None:
    """Refuse an install under a reserved name (FR-020, SC-016), whatever its source.

    ``infrahub`` and ``genericrestapi`` are part of Sync and are always refused. A name of
    ``image_names``, the names of the list that the image build wrote, is accepted only when
    ``opsmill_release_tag`` is true: the source is an adapter source whose address is
    :data:`OPSMILL_REPOSITORY` and the request names a release tag of it, never a commit
    identifier alone. Only the adapter source route can establish that; a source archive always
    passes ``False``. A prebuilt file has its own check, :func:`check_reserved_file_name`.

    Raises:
        AdapterFileRefusedError: ``adapter-name-reserved``, with the reserved name in ``details``
            and in the message.
    """
    if name in SYNC_ADAPTER_NAMES:
        message = _SYNC_NAME_MESSAGE.format(name=name)
    elif name in image_names and not opsmill_release_tag:
        message = _IMAGE_NAME_MESSAGE.format(name=name, repository=OPSMILL_REPOSITORY)
    else:
        return
    raise AdapterFileRefusedError(ADAPTER_NAME_RESERVED, message, details={"name": name}, name=name, version=version)


def check_reserved_file_name(
    name: str,
    version: str | None = None,
    *,
    image_names: Collection[str],
    allow_reserved_name: bool,
) -> None:
    """Refuse a prebuilt file under a reserved name unless the installing account gave the option (FR-020, T181).

    Decision of 2026-12-01: a name of ``image_names`` is accepted for a prebuilt file only with
    ``allow_reserved_name``, the option ``allow_reserved_name`` of the install route
    (``adapters install --file --allow-reserved-name``). The account that installs the file, an
    Adapter Manager or an administrator, then takes its origin on trust; the install records it.
    ``infrahub`` and ``genericrestapi`` stay refused with the option. A name that is not reserved
    passes, with or without the option.

    Raises:
        AdapterFileRefusedError: ``adapter-name-reserved``, with the reserved name in ``details``
            and in the message.
    """
    if name in SYNC_ADAPTER_NAMES:
        check_reserved_name(name, version, image_names=image_names)
    if name in image_names and not allow_reserved_name:
        message = _IMAGE_NAME_FILE_MESSAGE.format(name=name, repository=OPSMILL_REPOSITORY)
        raise AdapterFileRefusedError(
            ADAPTER_NAME_RESERVED, message, details={"name": name}, name=name, version=version
        )


def check_adapter_file(  # pylint: disable=too-many-arguments
    data: bytes,
    checksum: str,
    *,
    limits: ArchiveLimits,
    provided: ProvidedLibraries,
    machine: str,
    reserved: Callable[[str, str], None] | None = None,
) -> CheckedAdapterFile:
    """Apply the checks of a registration to the adapter file ``data``, in their order.

    ``checksum`` is the SHA-256 of ``data``. ``limits`` are the limits on an archive, ``provided``
    holds the libraries and the version of this Sync, and ``machine`` is the processor type of the
    process that will load the file. ``reserved`` is called with the name and the version right
    after the declaration is read, before ``sync_versions``: an install passes
    :func:`check_reserved_name`, and a start passes nothing.

    Raises:
        AdapterFileRefusedError: the refusal of the first check that fails.
    """
    try:
        view = read_archive(data, limits)
    except AdapterFileError as error:
        raise AdapterFileRefusedError(error.code, str(error), details=_limit_details(error, limits)) from None
    try:
        declaration = parse_declaration(view.declaration)
    except AdapterDeclarationError as error:
        details = None if error.field is None else {"field": error.field}
        raise AdapterFileRefusedError(error.code, str(error), details=details) from None
    name, version = _named(declaration, checksum)
    if reserved is not None:
        reserved(name, version)
    _require_no_finding(check_sync_versions(declaration, provided.sync_version), name, version)
    try:
        target = target_of(provided, machine)
    except ValueError:
        raise AdapterFileRefusedError(_PLATFORM_MISMATCH, _TARGET_MESSAGE, name=name, version=version) from None
    _require_no_finding(check_libraries(view, declaration, provided, target), name, version)
    return CheckedAdapterFile(
        name=name, version=version, sha256=checksum, size_bytes=len(data), declaration=declaration, view=view
    )
