"""Where `configs convert` reads the declaration of the source adapter (spec 031, research R18).

The source adapter of a v2 configuration is an installed adapter in V3, so the conversion reads
its declaration from the Sync API: the declaration of the active version of the adapter, which is
the version that registration of the converted sync configuration validates it with
(``RegistryDeclarationSource.for_configuration``). The option ``--adapter-file`` is removed with the
adapter file (spec 031, T220, T222).

The Infrahub adapter is part of Sync, so its declaration always comes from the Sync package. The
Sync package holds no other declaration, so an adapter that has no active version in the Sync API
has none, which is the rule that registration follows (``missing-adapter``).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final, Protocol

from infrahub_sync.adapter_files.declaration import SYNC_ADAPTER_NAMES, AdapterDeclarationError, parse_declaration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration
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

    A run of the converted sync configuration would be refused, so the conversion does not fall back on the
    Sync package. ``versions`` holds the active version.
    """

    def __init__(self, name: str, versions: tuple[str, ...]) -> None:
        self.name = name
        self.versions = versions
        listed = ", ".join(versions)
        super().__init__(
            f"the active version of the {name} adapter does not support the version of the Sync API "
            f"(active: {listed}); an Adapter Manager installs a version that supports it"
        )


class ConversionDeclarations:
    """The declarations one conversion reads: the source adapter's, then the Sync package's.

    ``source`` is the declaration of the source adapter read from the Sync API, or ``None`` when
    the Sync API holds none for it: the Infrahub adapter, or an adapter with no active version. ``registered`` names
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

        The declaration of the adapter of the Sync package (``infrahub``) always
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


def needs_declaration(source_name: str) -> bool:
    """Return whether the source adapter's declaration comes from the Sync API.

    The Infrahub adapter is part of Sync: its declaration always comes from the Sync package
    (FR-022b). Every other adapter, the generic REST API adapter included, is installed.
    """
    return source_name not in SYNC_ADAPTER_NAMES


def declarations_from_api(client: AdapterVersionReader, source_name: str) -> ConversionDeclarations:
    """Return the declarations of a conversion, with the source adapter's read from the Sync API.

    The declaration is the one of the active version of ``source_name`` (spec 031, FR-022). With
    no active version, the declarations hold none for the source adapter, so the conversion refuses
    it as registration does (``missing-adapter``): an Adapter Manager installs the adapter with
    ``infrahub-sync adapters install``. The Sync package holds only the Infrahub declaration.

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
