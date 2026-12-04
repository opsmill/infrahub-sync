"""The optional ``credential`` key of the source and destination blocks (spec 027, T014)."""

from __future__ import annotations

import re
from typing import Any

import pytest

from infrahub_sync.configuration import (
    ConfigurationPackageParseError,
    parse_configuration_package,
)
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.models import CREDENTIAL_NAME_PATTERN, CREDENTIAL_SETTING_NAMES
from infrahub_sync.configuration.validation import collect_findings
from infrahub_sync.product_store.models import STORED_CREDENTIAL_NAME_PATTERN
from tests.configuration.validation_packages import package_data
from tests.declaration_sources import InMemoryDeclarationSource, capabilities_with_projects, project_declaration

# The Microsoft Graph adapter never had a packaged declaration, and its module left the Sync package
# with T071. Parsing does not refuse its credential setting `client_secret`: validation with its
# declaration refuses it beside a named credential (`inline-credential-value`).
_NEVER_PACKAGED = frozenset({"msgraphsync"})


def _capabilities_that_parsing_refuses() -> dict[str, Any]:
    return {name: item for name, item in capabilities_with_projects().items() if name not in _NEVER_PACKAGED}


_ROLES = ("source", "destination")
_INLINE_VALUE = "credential-value-canary"
# The checksum of the shared package when no block names a credential: the content that the
# checksum covers holds no ``credential`` key and no ``credentials`` block.
_CHECKSUM_WITHOUT_CREDENTIAL_KEY = "5f28cef30017a131051ad6fdf70ce7fda5f6e28326eed9a2b4d96eaf498b2020"


def _named_credential_data(**names: str) -> dict[str, Any]:
    """Return the shared package with ``credential`` set on the given roles only, and no token setting."""
    data = package_data()
    for role, name in names.items():
        data["configuration"][role]["credential"] = name
    return data


@pytest.mark.parametrize("role", _ROLES)
def test_a_block_accepts_a_credential_name(role: str) -> None:
    parsed = parse_configuration_package(_named_credential_data(**{role: "netbox-lab"}))

    block = getattr(parsed.configuration, role)
    assert block.credential == "netbox-lab"
    assert parsed.declared_content()["configuration"][role]["credential"] == "netbox-lab"
    assert collect_findings(parsed, declarations=PACKAGED_DECLARATIONS) == ()


@pytest.mark.parametrize("role", _ROLES)
def test_a_block_without_a_credential_name_keeps_its_declared_content(role: str) -> None:
    parsed = parse_configuration_package(_named_credential_data())

    assert getattr(parsed.configuration, role).credential is None
    assert "credential" not in parsed.declared_content()["configuration"][role]


def test_a_package_without_the_credential_key_keeps_its_checksum() -> None:
    parsed = parse_configuration_package(_named_credential_data())

    assert "credentials" not in parsed.declared_content()
    assert parsed.checksum() == _CHECKSUM_WITHOUT_CREDENTIAL_KEY


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("a", id="one-letter"),
        pytest.param("netbox-lab", id="hyphen"),
        pytest.param("infrahub2", id="digit"),
        pytest.param("a" + "b" * 62, id="63-characters"),
    ],
)
@pytest.mark.parametrize("role", _ROLES)
def test_the_credential_name_pattern_accepts(role: str, name: str) -> None:
    assert (
        getattr(parse_configuration_package(_named_credential_data(**{role: name})).configuration, role).credential
        == name
    )


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("", id="empty"),
        pytest.param("Netbox", id="uppercase"),
        pytest.param("1netbox", id="leading-digit"),
        pytest.param("-netbox", id="leading-hyphen"),
        pytest.param("netbox_lab", id="underscore"),
        pytest.param("netbox lab", id="space"),
        pytest.param("a" + "b" * 63, id="64-characters"),
    ],
)
@pytest.mark.parametrize("role", _ROLES)
def test_the_credential_name_pattern_refuses(role: str, name: str) -> None:
    with pytest.raises(ConfigurationPackageParseError) as caught:
        parse_configuration_package(_named_credential_data(**{role: name}))

    assert str(caught.value) == (
        f"configuration package is invalid at /configuration/{role}/credential: does not match required pattern"
    )


@pytest.mark.parametrize("role", _ROLES)
def test_a_credential_name_that_is_not_a_string_is_refused(role: str) -> None:
    data = _named_credential_data()
    data["configuration"][role]["credential"] = 7

    with pytest.raises(ConfigurationPackageParseError, match=f"/configuration/{role}/credential: wrong type"):
        parse_configuration_package(data)


def test_the_stored_credential_name_pattern_is_the_block_pattern() -> None:
    assert STORED_CREDENTIAL_NAME_PATTERN == CREDENTIAL_NAME_PATTERN == r"^[a-z][a-z0-9-]{0,62}$"


@pytest.mark.parametrize("role", _ROLES)
def test_a_block_that_names_a_credential_refuses_its_credential_settings(role: str) -> None:
    data = _named_credential_data(**{role: "netbox-lab"})
    data["configuration"][role]["settings"]["token"] = _INLINE_VALUE

    with pytest.raises(ConfigurationPackageParseError) as caught:
        parse_configuration_package(data)

    message = str(caught.value)
    assert message == (
        f"configuration package is invalid at /configuration/{role}/settings/token: "
        "credential setting refused because the block names a credential"
    )
    assert "canary" not in message


@pytest.mark.parametrize(
    ("adapter", "setting"),
    [
        pytest.param(adapter, setting, id=f"{adapter}-{setting}")
        for adapter, capabilities in sorted(_capabilities_that_parsing_refuses().items())
        for setting in capabilities.credential_setting_paths
    ],
)
def test_every_credential_setting_of_a_source_adapter_is_refused(adapter: str, setting: str) -> None:
    data = _named_credential_data(source="lab")
    data["configuration"]["source"] = {
        "name": adapter,
        "credential": "lab",
        "settings": {setting: "credential-value-canary"},
    }

    with pytest.raises(ConfigurationPackageParseError, match=re.escape(f"/configuration/source/settings/{setting}:")):
        parse_configuration_package(data)


def test_the_refused_setting_names_are_the_declared_credential_settings() -> None:
    """The packaged declarations and the declarations of the moved adapters state them.

    `api_key` is declared by the Slurp'it adapter only, whose declaration left the Sync package (T070).
    """
    declared = {
        path for item in _capabilities_that_parsing_refuses().values() for path in item.credential_setting_paths
    }

    assert declared == CREDENTIAL_SETTING_NAMES


def test_validation_refuses_the_microsoft_graph_client_secret_beside_a_named_credential() -> None:
    """The declaration of `adapters/msgraphsync/` names `client_secret`, which parsing lets through."""
    infrahub = PACKAGED_DECLARATIONS.get("infrahub")
    assert infrahub is not None
    data = _named_credential_data(source="entra-application")
    data["configuration"]["source"] = {
        "name": "msgraphsync",
        "credential": "entra-application",
        "settings": {"tenant_id": "tenant", "client_id": "client", "client_secret": "credential-value-canary"},
    }
    data["configuration"]["schema_mapping"] = [
        {
            "name": "IdentityEmployee",
            "mapping": "users",
            "identifiers": ["name"],
            "fields": [{"name": "name", "mapping": "userPrincipalName"}],
        }
    ]
    declarations = InMemoryDeclarationSource([project_declaration("msgraphsync"), infrahub])

    findings = collect_findings(parse_configuration_package(data), declarations=declarations)

    assert "client_secret" not in CREDENTIAL_SETTING_NAMES
    assert [(finding.code, finding.location) for finding in findings] == [
        ("inline-credential-value", "/configuration/source/settings/client_secret")
    ]
    assert all("canary" not in finding.message for finding in findings)


@pytest.mark.parametrize("role", _ROLES)
def test_a_block_without_a_credential_name_keeps_its_credential_setting_for_validation_to_refuse(role: str) -> None:
    data = _named_credential_data()
    data["configuration"][role]["settings"]["token"] = _INLINE_VALUE

    parsed = parse_configuration_package(data)

    assert "token" in getattr(parsed.configuration, role).settings
    findings = collect_findings(parsed, declarations=PACKAGED_DECLARATIONS)
    assert [(item.code, item.location) for item in findings] == [
        ("inline-credential-value", f"/configuration/{role}/settings/token")
    ]
    assert all("canary" not in item.message for item in findings)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        pytest.param({"source": "netbox-lab"}, {"source": "netbox-prod"}, id="source-renamed"),
        pytest.param({"destination": "infrahub-a"}, {"destination": "infrahub-b"}, id="destination-renamed"),
        pytest.param({}, {"source": "netbox-lab"}, id="source-added"),
        pytest.param({"source": "shared"}, {"destination": "shared"}, id="moved-to-the-other-block"),
    ],
)
def test_the_checksum_changes_when_the_credential_name_changes(first: dict[str, str], second: dict[str, str]) -> None:
    first_checksum = parse_configuration_package(_named_credential_data(**first)).checksum()
    second_checksum = parse_configuration_package(_named_credential_data(**second)).checksum()

    assert first_checksum != second_checksum
