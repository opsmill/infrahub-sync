"""The capabilities of a destination, from its declaration and from the code of Sync (spec 036, T005).

FR-006: in a process that has not loaded the destination adapter, the declared field
``destination_schema_read`` sets ``destination_schema_validation`` without a schema-read function.
FR-007: the Infrahub destination keeps its schema read from ``ADAPTER_CODE``. FR-009: a destination
with neither is not admitted, so its capabilities say no schema validation.
"""

from __future__ import annotations

import json
import typing
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.adapter_files.declaration import declared_capabilities, parse_declaration
from infrahub_sync.adapter_files.libraries import PURE_PLATFORM, PURE_PYTHON_TAG
from infrahub_sync.configuration import capabilities as capabilities_module
from infrahub_sync.configuration.capabilities import (
    ADAPTER_CODE,
    AdapterConfigurationCapabilities,
    DestinationSchemaAccessor,
    DestinationSchemaReadError,
    adapter_capabilities,
)
from tests.configuration.validation_configurations import sync_configuration
from tests.declaration_sources import packaged_declaration, project_declaration

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration, AdapterFileDeclaration
    from infrahub_sync.configuration import SyncConfiguration

PEERINGMANAGER_DESTINATION = (
    Path(__file__).resolve().parents[1] / "fixtures" / "declarations" / "peeringmanager-destination.json"
)


def _destination_declaration() -> AdapterFileDeclaration:
    """The declaration of the test destination, as registration reads it."""
    document = json.loads(PEERINGMANAGER_DESTINATION.read_bytes())
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return parse_declaration(json.dumps(document).encode())


def _read_schema(sync_configuration_: SyncConfiguration, branch: str | None) -> Mapping[str, Any]:
    """An accessor for a destination without branches: ``branch`` is ``None``."""
    del sync_configuration_
    return {} if branch is None else {"branch": branch}


# --- destination_schema_validation -------------------------------------------------------------------


def test_a_declared_schema_read_without_an_accessor_gives_schema_validation() -> None:
    capabilities = declared_capabilities(_destination_declaration())

    assert capabilities.destination_schema_validation is True
    assert capabilities.destination_schema_accessor is None


def test_the_installed_destination_has_no_code_in_sync_and_still_gives_schema_validation() -> None:
    declaration = _destination_declaration()

    capabilities = adapter_capabilities(declaration)

    assert declaration.name not in ADAPTER_CODE
    assert capabilities.destination_schema_validation is True
    assert capabilities.destination_schema_accessor is None


def test_the_infrahub_accessor_gives_schema_validation_without_the_declared_field() -> None:
    declaration = packaged_declaration("infrahub")

    capabilities = adapter_capabilities(declaration)

    assert declaration.destination_schema_read is False
    assert capabilities.destination_schema_validation is True
    assert capabilities.destination_schema_accessor is capabilities_module._read_infrahub_destination_schema


def test_neither_a_declared_schema_read_nor_an_accessor_gives_no_schema_validation() -> None:
    capabilities = adapter_capabilities(project_declaration("netbox"))

    assert capabilities.destination_schema_validation is False


# --- The invariant of the capabilities ------------------------------------------------------------


def test_schema_validation_without_an_accessor_is_accepted() -> None:
    capabilities = AdapterConfigurationCapabilities(
        adapter_name="declared-without-accessor",
        roles=frozenset({"destination"}),
        destination_schema_validation=True,
    )

    assert capabilities.destination_schema_accessor is None


def test_an_accessor_without_schema_validation_is_refused() -> None:
    with pytest.raises(ValueError, match="accessor"):
        AdapterConfigurationCapabilities(
            adapter_name="accessor-without-declaration",
            roles=frozenset({"destination"}),
            destination_schema_accessor=_read_schema,
        )


# --- Write operations -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "declaration",
    [
        pytest.param(_destination_declaration(), id="installed"),
        pytest.param(packaged_declaration("infrahub"), id="packaged"),
    ],
)
def test_the_write_operations_come_from_the_declaration(declaration: AdapterDeclaration) -> None:
    capabilities = adapter_capabilities(declaration)

    assert capabilities.supported_destination_write_operations == frozenset({"create", "update"})


# --- The accessor type ---------------------------------------------------------------------------


def test_the_schema_accessor_takes_none_as_the_branch() -> None:
    parameters, _ = typing.get_args(DestinationSchemaAccessor)

    assert parameters[1] == str | None


def test_the_infrahub_accessor_refuses_a_read_without_a_branch() -> None:
    with pytest.raises(DestinationSchemaReadError) as refused:
        capabilities_module._read_infrahub_destination_schema(sync_configuration(), None)

    assert refused.value.reason == "nobranch"


def test_an_accessor_for_a_destination_without_branches_is_bound() -> None:
    accessor: DestinationSchemaAccessor = _read_schema
    capabilities = AdapterConfigurationCapabilities(
        adapter_name="without-branches",
        roles=frozenset({"destination"}),
        destination_schema_validation=True,
        destination_schema_accessor=accessor,
    )

    assert capabilities.destination_schema_accessor is _read_schema
