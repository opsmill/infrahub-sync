"""Where `configs convert` reads the declaration of the source adapter (spec 031, research R18).

The source adapter of a v2 configuration is a registered adapter file in V3, so the conversion
reads its declaration from one of two places:

- an adapter file that the engineer gives with ``--adapter-file``. The declaration is read from
  the archive as data: no code of the file is imported or run, and the Sync API is not asked.
- the Sync API. The declaration is the one of the active version of the adapter, which is the
  version that registration of the converted package validates it with
  (``RegistryDeclarationSource.for_package``).

The Infrahub adapter is part of Sync, so its declaration always comes from the Sync package. The
Sync package holds no other declaration, so an adapter that has no active version in the Sync API
has none, which is the rule that registration follows (``missing-adapter``).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final, Protocol

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive
from infrahub_sync.adapter_files.declaration import SYNC_ADAPTER_NAMES, AdapterDeclarationError, parse_declaration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration, AdapterFileDeclaration
    from infrahub_sync.client.models import AdapterResource, AdapterVersionDetailResource
    from infrahub_sync.configuration.capabilities import ListedDeclarationSource


_INVALID: Final = "adapter-declaration-invalid"


class AdapterVersionReader(Protocol):
    """What :func:`declarations_from_api` reads; ``SyncClient`` provides it."""

    def iter_adapters(self, name: str | None = None, *, limit: int | None = None) -> Iterator[AdapterResource]:
        """Yield every adapter, with its active version."""
        ...

    def get_adapter_version(self, name: str, version: str) -> AdapterVersionDetailResource:
        """Return one adapter version with its declaration."""
        ...


class NoSupportedAdapterVersionError(Exception):
    """The active version of the adapter does not support the version of the Sync API.

    A run of the converted package would be refused, so the conversion does not fall back on the
    Sync package. ``versions`` holds the active version.
    """

    def __init__(self, name: str, versions: tuple[str, ...]) -> None:
        self.name = name
        self.versions = versions
        listed = ", ".join(versions)
        super().__init__(
            f"the active version of the {name} adapter does not support the version of the Sync API "
            f"(active: {listed}); an Adapter Manager installs or activates a version that supports it"
        )


class ConversionDeclarations:
    """The declarations one conversion reads: the source adapter's, then the Sync package's.

    ``source`` is the declaration of the source adapter read from an adapter file or the Sync
    API, or ``None`` when the source adapter comes from the Sync package. ``registered`` names
    the adapters that have an active version in the Sync API; :meth:`names` lists them with the Sync package's,
    for a refusal of a name that none of them holds.
    """

    def __init__(
        self,
        source: AdapterDeclaration | None = None,
        *,
        registered: Iterable[str] = (),
        fallback: ListedDeclarationSource = PACKAGED_DECLARATIONS,
    ) -> None:
        self._source = source
        self._registered = frozenset(registered)
        self._fallback = fallback

    def get(self, name: str) -> AdapterDeclaration | None:
        """Return the declaration of the adapter with exactly this name, or ``None``.

        The declaration of an adapter of the Sync package (``infrahub``, ``genericrestapi``) always
        comes from the Sync package, even when the source declaration names it (research R18, FR-022b).
        """
        if self._source is not None and name == self._source.name and name not in SYNC_ADAPTER_NAMES:
            return self._source
        return self._fallback.get(name)

    def names(self) -> tuple[str, ...]:
        """Return the name of each adapter that the conversion knows, sorted."""
        names = set(self._fallback.names()) | self._registered
        if self._source is not None:
            names.add(self._source.name)
        return tuple(sorted(names))


class AdapterFileNameError(Exception):
    """The adapter file declares another adapter than the source of the configuration."""

    def __init__(self, declared: str, source: str) -> None:
        self.declared = declared
        self.source = source
        super().__init__(
            f"the adapter file declares the {declared} adapter, and config.yml names {source} as its source"
        )


def needs_declaration(source_name: str) -> bool:
    """Return whether the source adapter's declaration comes from an adapter file or the Sync API.

    The Infrahub adapter and the generic REST API adapter are part of Sync: their declarations
    always come from the Sync package (FR-022b, FR-076).
    """
    return source_name not in SYNC_ADAPTER_NAMES


def declaration_from_file(path: Path) -> AdapterFileDeclaration:
    """Read the declaration of an adapter file, as registration reads it, without running its code.

    Raises:
        OSError: the file cannot be read.
        AdapterFileError: the file is not an adapter archive within the limits of the contract.
        AdapterDeclarationError: the archive holds no declaration, or one that breaks a rule.
    """
    view = read_archive(path, DEFAULT_ARCHIVE_LIMITS)
    return parse_declaration(view.declaration)


def declarations_from_file(path: Path, source_name: str) -> ConversionDeclarations:
    """Return the declarations of a conversion whose source adapter is declared by an adapter file.

    Raises:
        AdapterFileNameError: the file declares another adapter than ``source_name``.
        OSError, AdapterFileError, AdapterDeclarationError: as :func:`declaration_from_file`.
    """
    declaration = declaration_from_file(path)
    if declaration.name != source_name:
        raise AdapterFileNameError(declaration.name, source_name)
    return ConversionDeclarations(declaration)


def declarations_from_api(client: AdapterVersionReader, source_name: str) -> ConversionDeclarations:
    """Return the declarations of a conversion, with the source adapter's read from the Sync API.

    The declaration is the one of the active version of ``source_name`` (spec 031, FR-022). With
    no active version, the declarations hold none for the source adapter, so the conversion refuses
    it as registration does (``missing-adapter``): an Adapter Manager installs the adapter with
    ``infrahub-sync adapters install``, or the engineer passes ``--adapter-file``. The Sync package
    holds only the Infrahub declaration.

    Raises:
        NoSupportedAdapterVersionError: the active version does not support the version of the
            Sync API.
        SyncClientError: the Sync API cannot be reached or refuses the request.
        AdapterDeclarationError: the Sync API sends a declaration that is not one.
    """
    installed = tuple(item for item in client.iter_adapters() if item.active is not None)
    adapter = next((item for item in installed if item.name == source_name), None)
    if adapter is None or adapter.active is None:
        return ConversionDeclarations(registered=(item.name for item in installed))
    if not adapter.active.supports_this_sync_version:
        raise NoSupportedAdapterVersionError(source_name, (adapter.active.version,))
    detail = client.get_adapter_version(source_name, adapter.active.version)
    declaration = parse_declaration(json.dumps(detail.declaration).encode())
    if declaration.name != source_name:
        msg = "the Sync API sent the declaration of another adapter"
        raise AdapterDeclarationError(_INVALID, msg, field="name")
    return ConversionDeclarations(declaration, registered=(item.name for item in installed))
