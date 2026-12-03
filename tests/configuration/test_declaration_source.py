"""The source of declarations that the readers of configuration facts take (spec 031, FR-009)."""

from __future__ import annotations

import subprocess  # noqa: S404 - runs this interpreter with a fixed script.
import sys

import pytest

from infrahub_sync.adapter_files.declaration import RELATIVE_MAPPING_ENDPOINTS
from infrahub_sync.configuration import capabilities
from infrahub_sync.configuration.capabilities import (
    ADAPTER_CODE,
    PACKAGED_DECLARATIONS,
    PackagedDeclarationSource,
    adapter_capabilities,
    adapter_validator,
)
from infrahub_sync.configuration.infrahub_lineage import validate_infrahub_lineage_settings

# The adapters that are part of the Sync package: Infrahub, and the generic REST API adapter (FR-076).
PACKAGED_NAMES = ("genericrestapi", "infrahub")


def test_the_packaged_source_states_the_adapters_of_the_sync_package_only() -> None:
    assert PackagedDeclarationSource().names() == PACKAGED_NAMES


@pytest.mark.parametrize("name", PACKAGED_NAMES)
def test_the_packaged_source_returns_the_declaration_of_a_name(name: str) -> None:
    declaration = PackagedDeclarationSource().get(name)

    assert declaration is not None
    assert declaration.name == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        "Infrahub",
        "INFRAHUB",
        "infrahub ",
        "aci",
        "GenericRestApi",
        "generic-rest-api",
        "ipfabricsync",
        "nautobot",
        "netbox",
        "peeringmanager",
        "prometheus",
        "slurpitsync",
        "webex",
        "declarations",
    ],
)
def test_the_packaged_source_matches_the_exact_name_only(name: str) -> None:
    assert PackagedDeclarationSource().get(name) is None


def test_the_packaged_source_reads_the_documents_on_first_use_and_keeps_them() -> None:
    source = PackagedDeclarationSource()

    assert source._declarations is None
    first = source.get("infrahub")

    assert source._declarations is not None
    assert source.get("infrahub") is first


def test_importing_the_module_reads_no_declaration_and_reading_imports_no_adapter() -> None:
    code = (
        "import sys\n"
        "from infrahub_sync.configuration import capabilities\n"
        "assert capabilities.PACKAGED_DECLARATIONS._declarations is None\n"
        "before = {name for name in sys.modules if name.startswith('infrahub_sync.adapters')}\n"
        "assert capabilities.PACKAGED_DECLARATIONS.names()\n"
        "after = {name for name in sys.modules if name.startswith('infrahub_sync.adapters')}\n"
        "assert after == before, sorted(after - before)\n"
        "assert 'infrahub_sync.adapters.netbox' not in after\n"
    )

    subprocess.run([sys.executable, "-c", code], check=True, timeout=120)  # noqa: S603


def test_only_the_infrahub_adapter_has_code_in_sync() -> None:
    assert set(ADAPTER_CODE) == {"infrahub"}
    code = ADAPTER_CODE["infrahub"]
    assert code.destination_schema_accessor is capabilities._read_infrahub_destination_schema
    assert code.destination_access_accessor is capabilities._read_infrahub_destination_access
    assert code.validator is validate_infrahub_lineage_settings


@pytest.mark.parametrize("name", PACKAGED_NAMES)
def test_only_the_infrahub_declaration_gets_accessors(name: str) -> None:
    declaration = PACKAGED_DECLARATIONS.get(name)
    assert declaration is not None

    facts = adapter_capabilities(declaration)

    assert facts.adapter_name == name
    assert facts.destination_schema_validation is (name == "infrahub")
    assert (facts.destination_schema_accessor is not None) is (name == "infrahub")
    assert (facts.destination_access_accessor is not None) is (name == "infrahub")


@pytest.mark.parametrize("name", PACKAGED_NAMES)
def test_a_declaration_gets_a_check_from_its_rules_or_from_its_name(name: str) -> None:
    declaration = PACKAGED_DECLARATIONS.get(name)
    assert declaration is not None

    validator = adapter_validator(declaration)

    if name == "infrahub":
        assert validator is validate_infrahub_lineage_settings
    else:
        # The generic REST API adapter has no code of its own in Sync; its rule is its check.
        assert declaration.rules == (RELATIVE_MAPPING_ENDPOINTS,)
        assert validator is not None
        assert name not in ADAPTER_CODE
