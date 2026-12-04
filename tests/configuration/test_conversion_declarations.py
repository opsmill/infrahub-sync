"""Where `configs convert` reads the declaration of the source adapter (spec 031, research R18)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.adapter_files.declaration import AdapterDeclarationError, AdapterFileDeclaration
from infrahub_sync.client.models import (
    AdapterActiveVersionResource,
    AdapterResource,
    AdapterVersionDetailResource,
)
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.conversion_declarations import (
    ConversionDeclarations,
    NoSupportedAdapterVersionError,
    declarations_from_api,
    needs_declaration,
)
from tests.declaration_sources import project_declaration

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.registered_declarations_only


def _adapter(name: str, version: str | None, *, supported: bool = True) -> AdapterResource:
    """Return one adapter of the list of the Sync API, with ``version`` active, or no active version."""
    active = (
        None
        if version is None
        else AdapterActiveVersionResource(
            version=version,
            sha256="ab" * 32,
            origin="image",
            origin_text="from the Sync image",
            supports_this_sync_version=supported,
        )
    )
    return AdapterResource(name=name, active=active, kept_versions=(), configurations=0)


class _Reader:
    """A Sync API that holds some adapters, and the declaration it sends for each active version."""

    def __init__(self, *adapters: AdapterResource, declared_name: str | None = None) -> None:
        self.adapters = adapters
        self.declared_name = declared_name
        self.details: list[tuple[str, str]] = []

    def iter_adapters(self, name: str | None = None, *, limit: int | None = None) -> Iterator[AdapterResource]:
        assert (name, limit) == (None, None)
        return iter(self.adapters)

    def get_adapter_version(self, name: str, version: str) -> AdapterVersionDetailResource:
        self.details.append((name, version))
        document: dict[str, Any] = project_declaration("netbox").model_dump(mode="json")
        document["name"] = self.declared_name or name
        document["version"] = version
        return AdapterVersionDetailResource(
            name=name,
            version=version,
            state="registered",
            kept=True,
            active=True,
            origin="image",
            sha256="ab" * 32,
            size_bytes=1,
            python_tag="py3",
            platform="any",
            sync_versions=">=3.0.0a1,<4",
            supports_this_sync_version=True,
            registered_by="root",
            registered_at=datetime(2026, 11, 24, tzinfo=timezone.utc),
            declaration=document,
        )


def test_the_active_version_gives_the_declaration() -> None:
    reader = _Reader(_adapter("netbox", "1.10.0"), _adapter("other", "5.0.0"))

    declarations = declarations_from_api(reader, "netbox")

    assert reader.details == [("netbox", "1.10.0")]
    declaration = declarations.get("netbox")
    assert isinstance(declaration, AdapterFileDeclaration)
    assert declaration.version == "1.10.0"
    assert {"netbox", "other", "infrahub"} <= set(declarations.names())


@pytest.mark.parametrize("adapters", [(_adapter("other", "1.0.0"),), (_adapter("aci", None),)])
def test_no_active_version_gives_no_declaration_of_the_adapter(adapters: tuple[AdapterResource, ...]) -> None:
    """The Sync package holds the Infrahub declaration only (spec 031, T073)."""
    reader = _Reader(*adapters)

    declarations = declarations_from_api(reader, "aci")

    assert reader.details == []
    assert declarations.get("aci") is None
    assert declarations.get("infrahub") == PACKAGED_DECLARATIONS.get("infrahub")
    assert declarations.get("netbox") is None
    assert "aci" not in declarations.names()


def test_an_active_version_that_does_not_support_the_sync_api_is_refused() -> None:
    reader = _Reader(_adapter("netbox", "2.0.0", supported=False))

    with pytest.raises(NoSupportedAdapterVersionError) as caught:
        declarations_from_api(reader, "netbox")

    assert caught.value.versions == ("2.0.0",)
    assert reader.details == []


def test_declaration_of_another_adapter_from_the_sync_api_is_refused() -> None:
    reader = _Reader(_adapter("netbox", "1.0.0"), declared_name="nautobot")

    with pytest.raises(AdapterDeclarationError) as caught:
        declarations_from_api(reader, "netbox")

    assert caught.value.field == "name"


def test_source_declaration_takes_precedence_over_the_sync_package() -> None:
    netbox = project_declaration("netbox")

    declarations = ConversionDeclarations(netbox)

    assert declarations.get("netbox") is netbox
    assert declarations.get("infrahub") == PACKAGED_DECLARATIONS.get("infrahub")
    assert declarations.names() == tuple(sorted({*PACKAGED_DECLARATIONS.names(), "netbox"}))


def test_a_source_declaration_named_infrahub_never_replaces_the_sync_package() -> None:
    """The Infrahub declaration always comes from the Sync package (research R18, FR-022b)."""
    infrahub = project_declaration("netbox").model_copy(update={"name": "infrahub"})

    declarations = ConversionDeclarations(infrahub)

    assert declarations.get("infrahub") == PACKAGED_DECLARATIONS.get("infrahub")
    assert declarations.get("infrahub") is not infrahub


@pytest.mark.parametrize(("name", "needed"), [("infrahub", False), ("netbox", True), ("aci", True)])
def test_only_the_infrahub_source_needs_no_declaration(name: str, *, needed: bool) -> None:
    assert needs_declaration(name) is needed
