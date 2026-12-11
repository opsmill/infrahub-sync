"""Where `configs convert` reads the declarations of its adapters (spec 031, research R18; spec 036, FR-021).

The source adapter of a v2 configuration is an installed adapter in V3, so the conversion reads
its declaration from the Sync API: the declaration of the active version of the adapter, which is
the version that registration of the converted sync configuration validates it with
(``RegistryDeclarationSource.for_configuration``). A destination adapter other than Infrahub is an
installed adapter too, and the conversion reads the declaration of its active version the same
way, as registration does. The option ``--adapter-file`` is removed with the adapter file (spec
031, T220, T222).

The Infrahub adapter is part of Sync, so its declaration always comes from the Sync package. The
Sync package holds no other declaration, so an adapter that has no active version in the Sync API
has none, which is the rule that registration follows (``missing-adapter``).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final, Protocol

from infrahub_sync.adapter_files.declaration import (
    INFRAHUB_ADAPTER_NAME,
    SYNC_ADAPTER_NAMES,
    AdapterDeclarationError,
    parse_declaration,
)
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
    """The declarations one conversion reads: the source and destination adapters', then the Sync package's.

    ``source`` is the declaration of the source adapter read from the Sync API, or ``None`` when
    the Sync API holds none for it: the Infrahub adapter, or an adapter with no active version.
    ``destination`` is the declaration of a destination adapter other than Infrahub read from the
    Sync API, or ``None``. ``registered`` names the adapters that have an active version in the
    Sync API; :meth:`names` lists them with the Sync package's, for a refusal of a name that none
    of them holds.
    """

    def __init__(
        self,
        source: AdapterDeclaration | None = None,
        *,
        destination: AdapterDeclaration | None = None,
        registered: Iterable[str] = (),
        fallback: ListedDeclarationSource = PACKAGED_DECLARATIONS,
    ) -> None:
        self._read = tuple(declaration for declaration in (source, destination) if declaration is not None)
        self._registered = frozenset(registered)
        self._fallback = fallback

    def get(self, name: str) -> AdapterDeclaration | None:
        """Return the declaration of the adapter with exactly this name, or ``None``.

        The declaration of the adapter of the Sync package (``infrahub``) always comes from the
        Sync package, even when a declaration read from the Sync API names it (research R18, FR-022b).
        """
        if name not in SYNC_ADAPTER_NAMES:
            for declaration in self._read:
                if declaration.name == name:
                    return declaration
        return self._fallback.get(name)

    def names(self) -> tuple[str, ...]:
        """Return the name of each adapter that the conversion knows, sorted."""
        names = set(self._fallback.names()) | self._registered
        names.update(declaration.name for declaration in self._read)
        return tuple(sorted(names))


def needs_declaration(name: str) -> bool:
    """Return whether the declaration of the adapter ``name`` comes from the Sync API.

    The Infrahub adapter is part of Sync: its declaration always comes from the Sync package
    (FR-022b), as a source and as a destination. Every other adapter, the generic REST API
    adapter included, is installed.
    """
    return name not in SYNC_ADAPTER_NAMES


def declarations_from_api(
    client: AdapterVersionReader, source_name: str, *, destination: str = INFRAHUB_ADAPTER_NAME
) -> ConversionDeclarations:
    """Return the declarations of a conversion, with the installed adapters' read from the Sync API.

    The declaration of the source adapter ``source_name`` is the one of its active version (spec
    031, FR-022). The declaration of the destination adapter ``destination``, when it is not
    Infrahub, is the one of its active version too (spec 036, FR-021); one adapter that is both
    the source and the destination is read once. An adapter that is part of Sync is not read: its
    declaration comes from the Sync package, which holds only the Infrahub declaration. With no
    active version, the declarations hold none for the adapter, so the conversion refuses it as
    registration does (``missing-adapter``): an Adapter Manager installs the adapter with
    ``infrahub-sync adapters install``.

    Raises:
        NoSupportedAdapterVersionError: an active version does not support the version of the
            Sync API.
        SyncClientError: the Sync API cannot be reached or refuses the request.
        AdapterDeclarationError: the Sync API sends a declaration that is not one.
    """
    installed = tuple(item for item in client.iter_adapters() if item.active is not None)
    source = _active_declaration(client, installed, source_name) if needs_declaration(source_name) else None
    read = None
    if needs_declaration(destination):
        read = source if destination == source_name else _active_declaration(client, installed, destination)
    return ConversionDeclarations(source, destination=read, registered=(item.name for item in installed))


def _active_declaration(
    client: AdapterVersionReader, installed: tuple[AdapterResource, ...], name: str
) -> AdapterDeclaration | None:
    """Return the declaration of the active version of ``name``, or ``None`` when it has no active version."""
    adapter = next((item for item in installed if item.name == name), None)
    if adapter is None or adapter.active is None:
        return None
    if not adapter.active.supports_this_sync_version:
        raise NoSupportedAdapterVersionError(name, (adapter.active.version,))
    detail = client.get_adapter_version(name, adapter.active.version)
    declaration = parse_declaration(json.dumps(detail.declaration).encode())
    if declaration.name != name:
        msg = "the Sync API sent the declaration of another adapter"
        raise AdapterDeclarationError(_INVALID, msg, field="name")
    return declaration
