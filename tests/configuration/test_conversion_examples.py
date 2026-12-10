"""The v2 ``2.0.2`` examples through ``convert_v2_configuration`` (spec SC-002, research R3).

The 12 examples that read from a declared adapter and write to Infrahub convert, and each
sync configuration parses and has no error finding, so it registers with no edit. ``custom_adapter`` and
``infrahub_to_peering-manager`` are refused with their reasons: the declaration of the Peering Manager
project that the tests hold states the role ``source`` only. With a version that declares the role
``destination``, ``infrahub_to_peering-manager`` converts (spec 036, FR-021).

Two inputs need help from the person converting them, as a customer would give it:

- The ACI example holds ``url: ${CISCO_APIC_URL}`` and ``verify: ${CISCO_APIC_VERIFY}``. v2 read
  both variables before the file, so the test sets them in the visible variables (FR-029).
- The Observium and Slurpit examples hold placeholder text instead of an address
  (``url: "OBSERVIUM_URL"`` and ``url: "<URL>"``). The sync configuration check refuses that text as
  ``endpoint-not-absolute``, which is correct for that input. The test converts them with
  ``source_url``, as a customer would pass ``--source-url``, and a separate test asserts the
  refusal without it.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.conversion import ConversionResult, convert_v2_configuration
from infrahub_sync.configuration.conversion_declarations import ConversionDeclarations
from infrahub_sync.configuration.models import parse_sync_configuration
from infrahub_sync.configuration.validation import collect_findings
from tests.helpers.installed_destination import PEERINGMANAGER, parsed_destination_declaration

_EXAMPLES = Path(__file__).resolve().parents[1] / "data" / "v2_examples"

_ACI_VARIABLES = {"CISCO_APIC_URL": "https://apic.example.com", "CISCO_APIC_VERIFY": "true"}

_PLACEHOLDER_ADDRESS = {
    "observium_to_infrahub": "https://observium.example.com",
    "slurpit_to_infrahub": "https://slurpit.example.com",
}

CONVERTED = [
    "aci_to_infrahub",
    "device42_to_infrahub",
    "ipfabric_to_infrahub",
    "librenms_to_infrahub",
    "nautobot-v1_to_infrahub",
    "nautobot-v2_to_infrahub",
    "netbox_to_infrahub",
    "observium_to_infrahub",
    "peering-manager_to_infrahub",
    "peeringdb_to_infrahub",
    "prometheus_to_infrahub (node_exporter)",
    "slurpit_to_infrahub",
]

REFUSED: dict[str, list[tuple[str, str]]] = {
    "custom_adapter": [
        ("source.name", "mockdb is not a registered adapter; the known adapters are "),
        (
            "source.adapter",
            "an adapter value other than the v2 module of the named adapter is not supported; install the adapter from Git as an adapter version",
        ),
    ],
    "infrahub_to_peering-manager": [
        ("destination.name", "the peeringmanager adapter does not declare the role destination"),
    ],
}


def _load(example: str) -> dict[str, Any]:
    return yaml.safe_load((_EXAMPLES / example / "config.yml").read_text(encoding="utf-8"))


def _convert(example: str) -> ConversionResult:
    visible = _ACI_VARIABLES if example == "aci_to_infrahub" else {}
    return convert_v2_configuration(
        _load(example), visible, source_url=_PLACEHOLDER_ADDRESS.get(example), declarations=PACKAGED_DECLARATIONS
    )


def test_the_lists_cover_the_14_v2_examples() -> None:
    examples = {path.name for path in _EXAMPLES.iterdir() if path.is_dir() and not path.name.startswith("v1_")}

    assert len(CONVERTED) == 12
    assert examples == {*CONVERTED, *REFUSED}


@pytest.mark.parametrize("example", CONVERTED)
def test_example_converts_and_its_configuration_has_no_error_finding(example: str) -> None:
    data = _load(example)

    result = _convert(example)

    assert result.refusals == ()
    assert result.sync_configuration is not None
    assert result.sync_configuration["configuration"]["name"] == data["name"]
    assert result.sync_configuration["configuration"]["destination"]["name"] == "infrahub"
    errors = [
        finding
        for finding in collect_findings(
            parse_sync_configuration(copy.deepcopy(dict(result.sync_configuration))), declarations=PACKAGED_DECLARATIONS
        )
        if finding.severity == "error"
    ]
    assert errors == []


# The stored credential each v2 example's source block names, written out by hand: the fields v2
# ``2.0.2`` read for that example decide the name. ``None`` is a source that used no authentication.
_SOURCE_CREDENTIAL: dict[str, tuple[str, tuple[str, ...]] | None] = {
    "aci_to_infrahub": ("aci-account", ("username", "password")),
    "device42_to_infrahub": ("genericrestapi-account", ("username", "password")),
    "ipfabric_to_infrahub": ("ipfabricsync-auth", ("token",)),
    "librenms_to_infrahub": ("genericrestapi-token", ("token",)),
    "nautobot-v1_to_infrahub": ("nautobot-token", ("token",)),
    "nautobot-v2_to_infrahub": ("nautobot-token", ("token",)),
    "netbox_to_infrahub": ("netbox-token", ("token",)),
    "observium_to_infrahub": ("genericrestapi-account", ("username", "password")),
    "peering-manager_to_infrahub": ("peeringmanager-token", ("token",)),
    "peeringdb_to_infrahub": ("genericrestapi-token", ("token",)),
    "prometheus_to_infrahub (node_exporter)": None,
    "slurpit_to_infrahub": ("slurpitsync-api-key", ("token",)),
}
_CREDENTIAL_SETTINGS = ("token", "username", "password", "api_key", "auth")


def test_the_source_credentials_cover_the_converted_examples() -> None:
    assert set(_SOURCE_CREDENTIAL) == set(CONVERTED)


@pytest.mark.parametrize("example", CONVERTED)
def test_example_configuration_names_a_stored_credential_in_each_authenticated_block(example: str) -> None:
    """Each block that uses authentication names one stored credential (spec 027 FR-009, SC-005)."""
    result = _convert(example)
    assert result.sync_configuration is not None
    configuration = result.sync_configuration["configuration"]
    expected = _SOURCE_CREDENTIAL[example]

    assert configuration["source"].get("credential") == (None if expected is None else expected[0])
    assert configuration["destination"]["credential"] == "infrahub-token"
    listed = {entry.location: (entry.name, entry.fields) for entry in result.credentials}
    assert listed.get("source.credential") == expected
    assert listed["destination.credential"] == ("infrahub-token", ("token",))


@pytest.mark.parametrize("example", CONVERTED)
def test_example_configuration_has_no_credentials_block_no_env_reference_and_no_value(example: str) -> None:
    """The old format is not produced, and no credential setting stays in a block (SC-005)."""
    result = _convert(example)
    assert result.sync_configuration is not None
    configuration = result.sync_configuration["configuration"]
    written = yaml.safe_dump(dict(result.sync_configuration))

    assert "credentials" not in result.sync_configuration
    assert "$credential" not in written
    assert "provider: env" not in written
    assert "INFRAHUB_SYNC_CREDENTIAL_" not in written
    for role in ("source", "destination"):
        assert set(_CREDENTIAL_SETTINGS) & set(configuration[role]["settings"]) == set()


@pytest.mark.parametrize(("example", "reasons"), list(REFUSED.items()), ids=list(REFUSED))
def test_example_is_refused_with_its_reasons(example: str, reasons: list[tuple[str, str]]) -> None:
    result = convert_v2_configuration(_load(example), {}, declarations=PACKAGED_DECLARATIONS)

    assert result.sync_configuration is None
    assert [refusal.location for refusal in result.refusals] == [location for location, _ in reasons]
    for refusal, (_, reason) in zip(result.refusals, reasons, strict=True):
        assert refusal.reason.startswith(reason)


@pytest.mark.parametrize("example", sorted(_PLACEHOLDER_ADDRESS))
def test_placeholder_address_without_the_flag_is_refused_as_not_absolute(example: str) -> None:
    result = convert_v2_configuration(_load(example), {}, declarations=PACKAGED_DECLARATIONS)

    assert result.sync_configuration is None
    assert [refusal.location for refusal in result.refusals] == ["/configuration/source/settings/url"]
    assert result.refusals[0].reason.startswith("endpoint-not-absolute: ")


def test_the_peering_manager_destination_example_converts_with_a_destination_declaration() -> None:
    """An active Peering Manager version that declares the role `destination` keeps the destination (SC-005)."""
    declarations = ConversionDeclarations(destination=parsed_destination_declaration())

    result = convert_v2_configuration(_load("infrahub_to_peering-manager"), {}, declarations=declarations)

    assert result.refusals == ()
    assert result.sync_configuration is not None
    destination = result.sync_configuration["configuration"]["destination"]
    assert destination["name"] == PEERINGMANAGER
    assert destination["credential"] == "peeringmanager-token"
    assert "token" not in destination["settings"]
    sync_configuration = parse_sync_configuration(copy.deepcopy(dict(result.sync_configuration)))
    assert [
        finding
        for finding in collect_findings(sync_configuration, declarations=declarations)
        if finding.severity == "error"
    ] == []
