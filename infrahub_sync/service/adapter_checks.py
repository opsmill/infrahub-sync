"""The checks on an adapter that every install applies (spec 031, contracts/adapter-file.md).

An install calls :func:`check_adapter_view` on the directory that it prepared from Git. No install
records an adapter file since the start rule and the file installs are removed (T217, T222), and the
check of an adapter file went with the build code (T248). The order of the checks:

1. the archive rules and the limits on the unpacked size and on the members;
2. the declaration, the name and the version that a record can hold, then the names of the adapters
   that are part of Sync (``SYNC_ADAPTER_NAMES``, ``adapter-name-reserved``);
3. ``sync_versions`` against the version of this Sync;
4. the libraries, the modules, the members and the platform, against the libraries that Sync provides.

The reserved names of the image are removed (FR-020 removed, T217): any name is installed from any
adapter source. ``infrahub`` stays refused while it is part of Sync (``SYNC_ADAPTER_NAMES``); an
adapter source calls :func:`check_sync_adapter_name` for it too. The generic REST API adapter left
the Sync package (T282) and is installed like any other adapter.

This module reads the bytes and the metadata of a file. It never imports, runs or unpacks anything
from it (FR-008). A refusal holds names and versions that the file states, and no other content.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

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
    from collections.abc import Callable, Mapping, Sequence

    from infrahub_sync.adapter_files.archive import ArchiveView
    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration
    from infrahub_sync.adapter_files.libraries import LibraryFinding, ProvidedLibraries
    from infrahub_sync.product_store.models import AdapterOrigin

ADAPTER_NAME_RESERVED: Final = "adapter-name-reserved"


_ADAPTER_NAME: Final = re.compile(ADAPTER_NAME_PATTERN)
_DECLARATION_INVALID: Final = "adapter-declaration-invalid"
_PLATFORM_MISMATCH: Final = "adapter-platform-mismatch"
_SYNC_NAME_MESSAGE = "the adapter name {name!r} is reserved: this adapter is part of Sync and is never installed"
_NAME_OR_VERSION_MESSAGE = (
    "declaration field {field!r} is invalid: an adapter name holds at most 128 characters, and a version "
    "holds at most 64 characters once it is normalized"
)
_TARGET_MESSAGE = (
    "this Sync API runs on a processor type that the Sync image is not published for, so it cannot check "
    "the platform of an adapter file"
)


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

    def new_version(self, *, origin: AdapterOrigin, sha256: str, fetched: Mapping[str, str]) -> NewAdapterVersion:
        """Return the record of this file for one install.

        ``sha256`` is the SHA-256 of the stored source (FR-013, FR-091). ``fetched`` holds what the
        install fetched (FR-013): ``adapter_source_name``, ``adapter_source_address``,
        ``git_reference``, ``directory``, ``git_commit`` and ``lock_sha256``.

        Raises:
            pydantic.ValidationError: the declaration or ``fetched`` states a value that the record
                refuses. The checks hold every rule of the record, so this answers a rule added there later.
        """
        return NewAdapterVersion.model_validate(
            {
                "adapter_name": self.name,
                "adapter_version": self.version,
                "sha256": sha256,
                "declaration": self.declaration.model_dump(mode="json"),
                "sync_versions": self.declaration.sync_versions,
                "libraries": stored_libraries(self.view),
                "origin": origin,
                **fetched,
            }
        )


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


def check_sync_adapter_name(name: str, version: str | None = None) -> None:
    """Refuse an install of an adapter that is part of Sync (``SYNC_ADAPTER_NAMES``: ``infrahub``).

    Raises:
        AdapterFileRefusedError: ``adapter-name-reserved``, with the name in ``details`` and in the
            message.
    """
    if name in SYNC_ADAPTER_NAMES:
        raise AdapterFileRefusedError(
            ADAPTER_NAME_RESERVED,
            _SYNC_NAME_MESSAGE.format(name=name),
            details={"name": name},
            name=name,
            version=version,
        )


def check_adapter_view(
    view: ArchiveView,
    checksum: str,
    size: int,
    *,
    provided: ProvidedLibraries,
    machine: str,
    reserved: Callable[[str, str], None] | None = None,
) -> CheckedAdapterFile:
    """Check the declaration, wheel contents and target of a prepared adapter."""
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
        name=name, version=version, sha256=checksum, size_bytes=size, declaration=declaration, view=view
    )
