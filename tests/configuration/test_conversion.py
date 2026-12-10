"""The v1 and v2 configuration conversion in ``configuration/conversion.py``."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import pytest
import yaml

from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.configuration import conversion
from infrahub_sync.configuration.capabilities import (
    PACKAGED_DECLARATIONS,
    credential_field_map,
)
from infrahub_sync.configuration.conversion import (
    V2_ENVIRONMENT_FIRST,
    ConversionResult,
    CredentialEntry,
    CredentialSettingEntry,
    EnvironmentSetting,
    SettingOriginEntry,
    convert_v2_configuration,
    credential_name,
    visible_v2_variables,
)
from infrahub_sync.configuration.conversion_declarations import ConversionDeclarations
from infrahub_sync.configuration.models import (
    CREDENTIAL_NAME_PATTERN,
    ValidationFinding,
    parse_sync_configuration,
)
from infrahub_sync.configuration.validation import collect_findings
from infrahub_sync.product_store import configs as configs_service
from infrahub_sync.product_store.store import local_product_projection
from tests.declaration_sources import (
    InMemoryDeclarationSource,
    capabilities_with_projects,
    project_declaration,
    use_adapter_code,
)
from tests.helpers.installed_destination import (
    PEERINGMANAGER,
    install_peeringmanager,
    parsed_destination_declaration,
    source_only_declaration,
)
from tests.helpers.stored_credentials import create_stored_credential_names

# The NetBox declaration left the Sync package (spec 031, T063); `tests/conftest.py` gives it to
# `PACKAGED_DECLARATIONS` for each test, so the conversion here still knows the NetBox adapter.
PACKAGED_CAPABILITIES = capabilities_with_projects()

if TYPE_CHECKING:
    from collections.abc import Iterator

_EXAMPLES = Path(__file__).resolve().parents[1] / "data" / "v2_examples"

# --- V2_ENVIRONMENT_FIRST: one row per line of research R2 ------------------------------

_R2_ROWS: list[tuple[str, str, tuple[str, ...], str, str]] = [
    ("infrahub", "url", ("INFRAHUB_ADDRESS", "INFRAHUB_URL"), "address", "variable"),
    ("infrahub", "token", ("INFRAHUB_API_TOKEN",), "credential", "variable"),
    ("netbox", "url", ("NETBOX_ADDRESS", "NETBOX_URL"), "address", "variable"),
    ("netbox", "token", ("NETBOX_TOKEN",), "credential", "variable"),
    ("nautobot", "url", ("NAUTOBOT_ADDRESS", "NAUTOBOT_URL"), "address", "variable"),
    ("nautobot", "token", ("NAUTOBOT_TOKEN",), "credential", "variable"),
    ("aci", "url", ("CISCO_APIC_URL",), "address", "variable"),
    ("aci", "username", ("CISCO_APIC_USERNAME",), "credential", "variable"),
    ("aci", "password", ("CISCO_APIC_PASSWORD",), "credential", "variable"),
    ("aci", "verify", ("CISCO_APIC_VERIFY",), "other", "variable"),
    ("ipfabricsync", "base_url", ("IPF_URL",), "address", "file"),
    ("ipfabricsync", "auth", ("IPF_TOKEN",), "credential", "file"),
    ("prometheus", "url", ("PROM_URL", "PROM_ADDRESS"), "address", "variable"),
    ("prometheus", "username", ("PROM_USERNAME",), "credential", "variable"),
    ("prometheus", "password", ("PROM_PASSWORD",), "credential", "variable"),
    ("prometheus", "token", ("PROM_TOKEN",), "credential", "variable"),
    ("genericrestapi", "url", ("URL", "ADDRESS"), "address", "variable"),
    ("genericrestapi", "token", ("TOKEN",), "credential", "variable"),
    ("genericrestapi", "username", ("USERNAME",), "credential", "variable"),
    ("genericrestapi", "password", ("PASSWORD",), "credential", "variable"),
    ("peeringmanager", "url", ("PEERING_MANAGER_ADDRESS", "PEERING_MANAGER_URL"), "address", "variable"),
    ("peeringmanager", "token", ("PEERING_MANAGER_TOKEN",), "credential", "variable"),
    ("peeringmanager", "username", ("USERNAME",), "credential", "variable"),
    ("peeringmanager", "password", ("PASSWORD",), "credential", "variable"),
]


def _row(adapter: str, setting: str) -> EnvironmentSetting:
    matches = [entry for entry in V2_ENVIRONMENT_FIRST[adapter] if entry.setting == setting]
    assert len(matches) == 1, f"{adapter}.{setting} appears {len(matches)} times"
    return matches[0]


@pytest.mark.parametrize(
    ("adapter", "setting", "variables", "kind", "precedence"),
    _R2_ROWS,
    ids=[f"{row[0]}-{row[1]}" for row in _R2_ROWS],
)
def test_environment_first_row(
    adapter: str, setting: str, variables: tuple[str, ...], kind: str, precedence: str
) -> None:
    """Each row names v2's variables in v2's order, the kind, and which value v2 preferred."""
    assert _row(adapter, setting) == EnvironmentSetting(setting, variables, kind, precedence)  # ty: ignore[invalid-argument-type]


def test_environment_first_has_no_other_rows() -> None:
    """The table holds the R2 rows and nothing else; ``slurpitsync`` read no variable."""
    actual = {(adapter, entry.setting) for adapter, entries in V2_ENVIRONMENT_FIRST.items() for entry in entries}
    assert actual == {(row[0], row[1]) for row in _R2_ROWS}
    assert V2_ENVIRONMENT_FIRST["slurpitsync"] == ()


def test_environment_first_covers_every_bundled_adapter() -> None:
    """Every adapter with a declaration but Microsoft Graph and Webex, which research R2 has no row for.

    The Microsoft Graph and Webex adapters never had a packaged declaration; their modules left the
    Sync package with T071 and T069, and their declarations are the ones of `adapters/msgraphsync/` and
    `adapters/webex/`.
    """
    assert set(V2_ENVIRONMENT_FIRST) == set(PACKAGED_CAPABILITIES) - {"msgraphsync", "webex"}


@pytest.mark.parametrize(
    ("adapter", "setting"),
    [(row[0], row[1]) for row in _R2_ROWS if row[3] == "credential"],
)
def test_credential_row_is_a_declared_credential_setting(adapter: str, setting: str) -> None:
    """Every ``credential`` row is a ``credential_setting_paths`` entry of the adapter."""
    assert setting in PACKAGED_CAPABILITIES[adapter].credential_setting_paths


@pytest.mark.parametrize(
    ("adapter", "setting"),
    [(row[0], row[1]) for row in _R2_ROWS if row[3] != "credential"],
)
def test_non_credential_row_is_not_a_credential_setting(adapter: str, setting: str) -> None:
    assert setting not in PACKAGED_CAPABILITIES[adapter].credential_setting_paths


# --- credential_name ---------------------------------------------------------------------

_EXPECTED_NAMES: dict[tuple[str, tuple[str, ...]], str] = {
    ("aci", ("username", "password")): "aci-account",
    ("genericrestapi", ("token",)): "genericrestapi-token",
    ("genericrestapi", ("username", "password")): "genericrestapi-account",
    ("infrahub", ("token",)): "infrahub-token",
    ("ipfabricsync", ("auth",)): "ipfabricsync-auth",
    ("nautobot", ("token",)): "nautobot-token",
    ("netbox", ("token",)): "netbox-token",
    ("peeringmanager", ("token",)): "peeringmanager-token",
    ("peeringmanager", ("username", "password")): "peeringmanager-account",
    ("prometheus", ("token",)): "prometheus-token",
    ("prometheus", ("username", "password")): "prometheus-account",
    ("slurpitsync", ("api_key",)): "slurpitsync-api-key",
}


@pytest.mark.parametrize(
    ("adapter", "settings"), list(_EXPECTED_NAMES), ids=[f"{a}-{'-'.join(s)}" for a, s in _EXPECTED_NAMES]
)
def test_credential_name(adapter: str, settings: tuple[str, ...]) -> None:
    """One setting gives ``<adapter>-<setting>``; a username and a password give ``<adapter>-account``."""
    name = credential_name(adapter, settings, declarations=PACKAGED_DECLARATIONS)
    assert name == _EXPECTED_NAMES[adapter, settings]
    assert re.fullmatch(CREDENTIAL_NAME_PATTERN, name)


@pytest.mark.parametrize(("adapter", "setting"), [("netbox", "url"), ("aci", "verify"), ("infrahub", "branch")])
def test_credential_name_refuses_a_setting_that_is_not_a_credential(adapter: str, setting: str) -> None:
    with pytest.raises(ValueError, match="is not a credential setting"):
        credential_name(adapter, (setting,), declarations=PACKAGED_DECLARATIONS)


def test_credential_name_refuses_no_setting() -> None:
    with pytest.raises(ValueError, match="needs no credential"):
        credential_name("prometheus", (), declarations=PACKAGED_DECLARATIONS)


# --- visible_v2_variables ---------------------------------------------------------------

_CREDENTIAL_VARIABLES = sorted(
    {
        name
        for entries in V2_ENVIRONMENT_FIRST.values()
        for entry in entries
        if entry.kind == "credential"
        for name in entry.variables
    }
)


def test_visible_variables_returns_set_address_and_other_names_in_table_order() -> None:
    environ = {
        "NETBOX_URL": "https://netbox.example",
        "INFRAHUB_ADDRESS": "http://infrahub:8000",
        "CISCO_APIC_VERIFY": "false",
    }
    visible = visible_v2_variables(environ)
    assert dict(visible) == environ
    assert tuple(visible) == ("INFRAHUB_ADDRESS", "NETBOX_URL", "CISCO_APIC_VERIFY")


def test_visible_variables_ignores_an_empty_variable() -> None:
    assert dict(visible_v2_variables({"NETBOX_URL": ""})) == {}


@pytest.mark.parametrize("name", _CREDENTIAL_VARIABLES)
def test_visible_variables_never_returns_a_credential_variable(name: str) -> None:
    """A credential variable set where the command runs is neither returned nor read."""

    class _RecordingEnviron(Mapping[str, str]):
        def __init__(self, data: dict[str, str]) -> None:
            self._data = data
            self.read: list[str] = []

        def __getitem__(self, key: str) -> str:
            self.read.append(key)
            return self._data[key]

        def __iter__(self) -> Iterator[str]:
            return iter(self._data)

        def __len__(self) -> int:
            return len(self._data)

    environ = _RecordingEnviron({name: "canary-credential-value"})
    assert dict(visible_v2_variables(environ)) == {}
    assert name not in environ.read


@pytest.mark.parametrize("name", ["HOME", "PATH", "INFRAHUB_SYNC_CREDENTIAL_NETBOX_TOKEN", "NETBOX_SOMETHING", "url"])
def test_visible_variables_never_returns_an_unrelated_name(name: str) -> None:
    assert dict(visible_v2_variables({name: "value"})) == {}


# --- convert_v2_configuration: shared builders ------------------------------------------

_CANARY = "canary-literal-credential-value"


def _config(
    source_settings: dict[str, Any] | None = None,
    destination_settings: dict[str, Any] | None = None,
    *,
    source_name: str = "netbox",
    **top: object,
) -> dict[str, Any]:
    """Return a v2 configuration mapping; settings default to two remote addresses."""
    data: dict[str, Any] = {
        "name": "from-netbox",
        "source": {
            "name": source_name,
            "settings": {"url": "https://netbox.example.com"} if source_settings is None else source_settings,
        },
        "destination": {
            "name": "infrahub",
            "settings": {"url": "http://infrahub.example.com:8000"}
            if destination_settings is None
            else destination_settings,
        },
    }
    data.update(top)
    return data


def _convert(
    data: dict[str, Any],
    visible: Mapping[str, str] | None = None,
    *,
    source_url: str | None = None,
    destination_url: str | None = None,
) -> ConversionResult:
    return convert_v2_configuration(
        data,
        {} if visible is None else visible,
        source_url=source_url,
        destination_url=destination_url,
        declarations=PACKAGED_DECLARATIONS,
    )


def _configuration(result: ConversionResult) -> Mapping[str, Any]:
    assert result.refusals == (), result.refusals
    assert result.sync_configuration is not None
    return result.sync_configuration["configuration"]


def _credential(result: ConversionResult, location: str) -> CredentialEntry:
    """Return the entry of one block, by its location (``source.credential``)."""
    matches = [entry for entry in result.credentials if entry.location == location]
    assert len(matches) == 1, result.credentials
    return matches[0]


def _credential_setting(result: ConversionResult, location: str) -> CredentialSettingEntry:
    """Return the entry of one credential setting, by its location (``source.settings.token``)."""
    matches = [setting for entry in result.credentials for setting in entry.settings if setting.location == location]
    assert len(matches) == 1, result.credentials
    return matches[0]


def _origin(result: ConversionResult, location: str) -> SettingOriginEntry:
    matches = [entry for entry in result.setting_origins if entry.location == location]
    assert len(matches) == 1, result.setting_origins
    return matches[0]


def _example(directory: str) -> dict[str, Any]:
    loaded = yaml.safe_load((_EXAMPLES / directory / "config.yml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


# --- Credentials: one stored credential named by each block (spec 027 FR-009) ------------


@pytest.mark.parametrize(
    ("token", "origin", "origin_variable"),
    [
        (_CANARY, "literal", None),
        ("${MY_NETBOX_TOKEN}", "placeholder", "MY_NETBOX_TOKEN"),
        (None, "variable", "NETBOX_TOKEN"),
    ],
    ids=["literal", "placeholder", "no-value"],
)
def test_source_token_becomes_a_named_credential(token: str | None, origin: str, origin_variable: str | None) -> None:
    settings: dict[str, Any] = {"url": "https://netbox.example.com"}
    if token is not None:
        settings["token"] = token
    result = _convert(_config(settings))
    source = _configuration(result)["source"]
    assert source["credential"] == "netbox-token"
    assert "token" not in source["settings"]
    assert result.sync_configuration is not None
    assert "credentials" not in result.sync_configuration
    entry = _credential(result, "source.credential")
    assert (entry.name, entry.fields) == ("netbox-token", ("token",))
    assert entry.command == "infrahub-sync credentials create netbox-token"
    setting = _credential_setting(result, "source.settings.token")
    assert (setting.field, setting.origin, setting.origin_variable) == ("token", origin, origin_variable)
    assert _CANARY not in repr(result)


def test_block_keeps_name_then_credential_then_settings() -> None:
    assert list(_configuration(_convert(_config()))["source"]) == ["name", "credential", "settings"]


def test_literal_adds_the_still_holds_warning() -> None:
    result = _convert(_config({"url": "https://netbox.example.com", "token": _CANARY}))
    entry = _credential(result, "source.credential")
    assert any("config.yml still holds a literal value for source.settings.token" in w for w in entry.warnings)


@pytest.mark.parametrize("token", ["${NETBOX_TOKEN}", None])
def test_placeholder_or_no_value_adds_no_warning(token: str | None) -> None:
    settings: dict[str, Any] = {"url": "https://netbox.example.com"}
    if token is not None:
        settings["token"] = token
    assert _credential(_convert(_config(settings)), "source.credential").warnings == ()


def test_destination_infrahub_token_names_the_infrahub_credential() -> None:
    result = _convert(_config())
    destination = _configuration(result)["destination"]
    assert destination["credential"] == "infrahub-token"
    assert "token" not in destination["settings"]
    setting = _credential_setting(result, "destination.settings.token")
    assert (setting.origin, setting.origin_variable) == ("variable", "INFRAHUB_API_TOKEN")


_REST = {"api_endpoint": "/api"}
_ACCOUNT = ("username", "password")


@pytest.mark.parametrize(
    ("source_name", "settings", "filled", "name", "fields"),
    [
        ("netbox", {}, {"token"}, "netbox-token", ("token",)),
        ("nautobot", {}, {"token"}, "nautobot-token", ("token",)),
        ("infrahub", {}, {"token"}, "infrahub-token", ("token",)),
        ("aci", {}, {"username", "password"}, "aci-account", _ACCOUNT),
        ("ipfabricsync", {}, {"auth"}, "ipfabricsync-auth", ("token",)),
        ("genericrestapi", _REST, {"token"}, "genericrestapi-token", ("token",)),
        ("genericrestapi", {**_REST, "auth_method": "token"}, {"token"}, "genericrestapi-token", ("token",)),
        ("genericrestapi", {**_REST, "auth_method": "x-auth-token"}, {"token"}, "genericrestapi-token", ("token",)),
        ("genericrestapi", {**_REST, "auth_method": "api-key"}, {"token"}, "genericrestapi-token", ("token",)),
        ("genericrestapi", {**_REST, "auth_method": "key"}, {"token"}, "genericrestapi-token", ("token",)),
        (
            "genericrestapi",
            {**_REST, "auth_method": "basic"},
            {"username", "password"},
            "genericrestapi-account",
            _ACCOUNT,
        ),
        ("genericrestapi", {**_REST, "auth_method": "none"}, set(), None, ()),
        ("peeringmanager", {}, {"token"}, "peeringmanager-token", ("token",)),
        ("peeringmanager", {"auth_method": "basic"}, {"username", "password"}, "peeringmanager-account", _ACCOUNT),
        ("peeringmanager", {"auth_method": "none"}, set(), None, ()),
        ("prometheus", {}, set(), None, ()),
        ("prometheus", {"auth_method": "none"}, set(), None, ()),
        ("prometheus", {"auth_method": "basic"}, {"username", "password"}, "prometheus-account", _ACCOUNT),
        ("prometheus", {"auth_method": "bearer"}, {"token"}, "prometheus-token", ("token",)),
        ("slurpitsync", {}, {"api_key"}, "slurpitsync-api-key", ("token",)),
    ],
)
def test_block_credential_follows_the_authentication_method(
    source_name: str, settings: dict[str, Any], filled: set[str], name: str | None, fields: tuple[str, ...]
) -> None:
    """``filled`` are the settings the stored credential fills; ``fields`` the stored fields it must hold."""
    address = "base_url" if source_name == "ipfabricsync" else "url"
    result = _convert(_config({address: "https://source.example.com", **settings}, source_name=source_name))
    source = _configuration(result)["source"]
    declared = set(PACKAGED_CAPABILITIES[source_name].credential_setting_paths)
    assert source.get("credential") == name
    assert declared & set(source["settings"]) == set()
    entries = [entry for entry in result.credentials if entry.location == "source.credential"]
    assert [(entry.name, entry.fields) for entry in entries] == ([] if name is None else [(name, fields)])
    assert {setting.location for entry in entries for setting in entry.settings} == {
        f"source.settings.{setting}" for setting in filled
    }
    not_referenced = {
        note.text.split(" ", 3)[2] for note in result.notes if note.text.startswith("not referenced: source.")
    }
    assert not_referenced == {f"source.settings.{setting}" for setting in declared - filled}


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        (
            {"auth_method": "basic"},
            "not referenced: source.settings.token (auth_method basic does not use it)",
        ),
        ({}, "not referenced: source.settings.token (auth_method none, the v2 default, does not use it)"),
    ],
)
def test_unused_credential_is_noted_with_the_authentication_method(settings: dict[str, Any], expected: str) -> None:
    result = _convert(_config({"url": "https://prometheus.example.com", **settings}, source_name="prometheus"))
    assert expected in {note.text for note in result.notes}


def test_slurpit_token_is_not_referenced_because_v2_did_not_read_it() -> None:
    result = _convert(_config({"url": "https://slurpit.example.com"}, source_name="slurpitsync"))
    assert "not referenced: source.settings.token (v2's slurpitsync adapter does not read it)" in {
        note.text for note in result.notes
    }


def test_unused_credential_that_holds_a_value_is_left_out_and_noted() -> None:
    """A block whose method needs no credential cannot name one, so the value has no place in the sync configuration."""
    settings = {"url": "https://prometheus.example.com", "username": _CANARY, "token": "${PROM_TOKEN}", "password": ""}
    result = _convert(_config(settings, source_name="prometheus"))
    source = _configuration(result)["source"]
    assert "credential" not in source
    assert {"username", "token", "password"} & set(source["settings"]) == set()
    assert all(entry.location != "source.credential" for entry in result.credentials)
    notes = {note.text for note in result.notes}
    reason = "auth_method none, the v2 default, does not use it"
    assert f"not referenced: source.settings.username ({reason}); its value in config.yml is left out" in notes
    assert f"not referenced: source.settings.token ({reason}); its value in config.yml is left out" in notes
    assert f"not referenced: source.settings.password ({reason})" in notes
    assert _CANARY not in repr(result)


@pytest.mark.parametrize(
    ("source_name", "auth_method", "value"),
    [
        ("genericrestapi", "oauth", "oauth"),
        ("genericrestapi", "Token", "Token"),
        ("peeringmanager", None, None),
        ("prometheus", "digest", "digest"),
    ],
)
def test_unknown_authentication_method_is_refused_naming_the_setting(
    source_name: str, auth_method: str | None, value: str | None
) -> None:
    settings = {"url": "https://source.example.com", **_REST, "auth_method": auth_method}
    result = _convert(_config(settings, source_name=source_name))
    assert result.sync_configuration is None
    refusal = next(item for item in result.refusals if item.location == "source.settings.auth_method")
    assert refusal.value == value
    assert "did not accept this authentication method" in refusal.reason
    assert not any(note.text.startswith("not referenced:") for note in result.notes)


def test_authentication_method_placeholder_is_refused_once() -> None:
    settings = {"url": "https://rest.example.com", **_REST, "auth_method": "${AUTH_METHOD}"}
    result = _convert(_config(settings, source_name="genericrestapi"))
    assert [item.location for item in result.refusals] == ["source.settings.auth_method"]


def test_device42_example_names_one_credential_with_a_username_and_a_password() -> None:
    result = _convert(_example("device42_to_infrahub"))
    source = _configuration(result)["source"]
    assert source["credential"] == "genericrestapi-account"
    assert {"username", "password", "token"} & set(source["settings"]) == set()
    entry = _credential(result, "source.credential")
    assert entry.fields == ("username", "password")
    assert entry.command == "infrahub-sync credentials create genericrestapi-account --username <username>"


def test_prometheus_example_names_no_source_credential() -> None:
    result = _convert(_example("prometheus_to_infrahub (node_exporter)"))
    assert {entry.location for entry in result.credentials} == {"destination.credential"}
    assert "credential" not in _configuration(result)["source"]


def test_device42_configuration_needs_the_fields_the_report_lists() -> None:
    """The fields in the report are the ones registration asks of the named credential."""
    result = _convert(_example("device42_to_infrahub"))
    assert result.sync_configuration is not None
    sync_configuration = parse_sync_configuration(copy.deepcopy(dict(result.sync_configuration)))
    source = sync_configuration.configuration.source
    needed = credential_field_map(source.name, dict(source.settings or {}), declarations=PACKAGED_DECLARATIONS).fields
    assert needed == set(_credential(result, "source.credential").fields)
    assert [
        finding
        for finding in collect_findings(sync_configuration, declarations=PACKAGED_DECLARATIONS)
        if finding.severity == "error"
    ] == []


def test_setting_without_v2_variable_and_value_has_origin_none() -> None:
    result = _convert(_config({"url": "https://slurpit.example.com"}, source_name="slurpitsync"))
    setting = _credential_setting(result, "source.settings.api_key")
    assert (setting.field, setting.origin, setting.origin_variable) == ("token", "none", None)


@pytest.mark.parametrize("source_name", ["netbox", "aci", "infrahub", "slurpitsync"])
def test_no_result_names_a_credential_variable_or_the_env_provider(source_name: str) -> None:
    """The old format (a ``credentials`` block, ``provider: env``, ``$credential``) is never produced."""
    result = _convert(_config({"url": "https://source.example.com"}, source_name=source_name))
    assert result.sync_configuration is not None
    text = repr(result)
    assert "INFRAHUB_SYNC_CREDENTIAL_" not in text
    assert "$credential" not in text
    assert "provider" not in text
    assert all(not hasattr(entry, "identifier") for entry in result.credentials)


def test_a_credential_name_in_the_file_is_kept() -> None:
    data = _config()
    data["source"]["credential"] = "lab-netbox"
    result = _convert(data)
    assert _configuration(result)["source"]["credential"] == "lab-netbox"
    assert _credential(result, "source.credential").name == "lab-netbox"
    assert all(entry.location != "source.credential" for entry in result.dropped)


@pytest.mark.parametrize("name", ["Lab_NetBox", 7, ""], ids=["pattern", "not-text", "empty"])
def test_a_credential_name_in_the_file_that_cannot_be_a_name_is_dropped(name: object) -> None:
    data = _config()
    data["source"]["credential"] = name
    result = _convert(data)
    assert _configuration(result)["source"]["credential"] == "netbox-token"
    dropped = {entry.location: entry.reason for entry in result.dropped}
    assert "is not a credential name" in dropped["source.credential"]


def test_a_credential_name_in_a_block_that_needs_none_is_dropped() -> None:
    data = _config({"url": "https://prometheus.example.com"}, source_name="prometheus")
    data["source"]["credential"] = "prometheus-token"
    result = _convert(data)
    assert "credential" not in _configuration(result)["source"]
    dropped = {entry.location: entry.reason for entry in result.dropped}
    assert "needs no credential" in dropped["source.credential"]


# --- T010: environment-first settings (FR-010 to FR-014, FR-029, FR-030) ----------------

_FILE_URL = "https://netbox-file.example.com"
_VARIABLE_URL = "https://netbox-variable.example.com"


@pytest.mark.parametrize(
    ("file_url", "visible", "expected"),
    [
        (_FILE_URL, {}, (_FILE_URL, "config.yml", None, None)),
        (None, {"NETBOX_URL": _VARIABLE_URL}, (_VARIABLE_URL, "variable", "NETBOX_URL", None)),
        (_FILE_URL, {"NETBOX_URL": _FILE_URL}, (_FILE_URL, "variable", "NETBOX_URL", None)),
        (_FILE_URL, {"NETBOX_ADDRESS": _VARIABLE_URL}, (_VARIABLE_URL, "variable", "NETBOX_ADDRESS", _FILE_URL)),
    ],
    ids=["file-only", "variable-only", "both-equal", "both-differ"],
)
def test_grilling_table(
    file_url: str | None, visible: dict[str, str], expected: tuple[str, str, str | None, str | None]
) -> None:
    """``expected`` is the value written, its origin, the origin variable and the value that lost."""
    settings = {} if file_url is None else {"url": file_url}
    result = _convert(_config(settings), visible)
    assert _configuration(result)["source"]["settings"]["url"] == expected[0]
    entry = _origin(result, "source.settings.url")
    assert (entry.value, entry.origin, entry.origin_variable, entry.other_value) == expected


def test_neither_file_nor_variable_is_refused_naming_flag_and_variables() -> None:
    result = _convert(_config({}))
    assert result.sync_configuration is None
    refusal = next(item for item in result.refusals if item.location == "source.settings.url")
    assert "--source-url" in refusal.reason
    assert "NETBOX_ADDRESS" in refusal.reason
    assert "NETBOX_URL" in refusal.reason


@pytest.mark.parametrize("value", [{"host": _CANARY}, [_CANARY]], ids=["mapping", "list"])
def test_mapping_or_list_address_is_refused_without_printing_it(value: object) -> None:
    result = _convert(_config({"url": value}), {"NETBOX_ADDRESS": "https://netbox.example.com"})
    assert result.sync_configuration is None
    refusal = next(item for item in result.refusals if item.location == "source.settings.url")
    assert refusal.value is None
    assert "mapping or list" in refusal.reason
    assert all(entry.location != "source.settings.url" for entry in result.setting_origins)
    assert _CANARY not in repr((result.refusals, result.setting_origins, result.notes, result.credentials))


def test_destination_without_address_names_the_destination_flag() -> None:
    result = _convert(_config(destination_settings={}))
    refusal = next(item for item in result.refusals if item.location == "destination.settings.url")
    assert "--destination-url" in refusal.reason
    assert "INFRAHUB_ADDRESS" in refusal.reason


def test_variables_are_tried_in_v2_order() -> None:
    visible = {"NETBOX_URL": "https://second.example.com", "NETBOX_ADDRESS": "https://first.example.com"}
    entry = _origin(_convert(_config({}), visible), "source.settings.url")
    assert (entry.value, entry.origin_variable) == ("https://first.example.com", "NETBOX_ADDRESS")


def test_flags_override_file_and_variables() -> None:
    visible = {"NETBOX_URL": _VARIABLE_URL, "INFRAHUB_ADDRESS": "http://infrahub-variable.example.com"}
    result = _convert(
        _config({"url": _FILE_URL}),
        visible,
        source_url="https://flag.example.com",
        destination_url="http://infrahub-flag.example.com",
    )
    settings = _configuration(result)
    assert settings["source"]["settings"]["url"] == "https://flag.example.com"
    assert settings["destination"]["settings"]["url"] == "http://infrahub-flag.example.com"
    assert _origin(result, "source.settings.url").origin == "--source-url"
    assert _origin(result, "destination.settings.url").origin == "--destination-url"


@pytest.mark.parametrize(
    ("file_url", "visible", "value", "origin"),
    [
        (
            "https://ipf-file.example.com",
            {"IPF_URL": "https://ipf-variable.example.com"},
            "https://ipf-file.example.com",
            "config.yml",
        ),
        (None, {"IPF_URL": "https://ipf-variable.example.com"}, "https://ipf-variable.example.com", "variable"),
    ],
    ids=["file-wins", "variable-when-file-empty"],
)
def test_ipfabric_reads_the_file_first(file_url: str | None, visible: dict[str, str], value: str, origin: str) -> None:
    settings = {} if file_url is None else {"base_url": file_url}
    entry = _origin(_convert(_config(settings, source_name="ipfabricsync"), visible), "source.settings.base_url")
    assert (entry.value, entry.origin) == (value, origin)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
def test_loopback_address_warns(host: str) -> None:
    result = _convert(_config(destination_settings={"url": f"http://{host}:8000"}))
    entry = _origin(result, "destination.settings.url")
    assert entry.is_loopback
    assert any("container" in warning for warning in entry.warnings)


def test_remote_address_does_not_warn() -> None:
    entry = _origin(_convert(_config()), "destination.settings.url")
    assert not entry.is_loopback
    assert entry.warnings == ()


@pytest.mark.parametrize("variable", ["URL", "ADDRESS"])
def test_generic_rest_variable_warns(variable: str) -> None:
    settings = {"api_endpoint": "/api", "url": "https://rest-file.example.com"}
    result = _convert(_config(settings, source_name="genericrestapi"), {variable: "https://rest.example.com"})
    entry = _origin(result, "source.settings.url")
    assert entry.origin_variable == variable
    assert any(variable in warning and "generic" in warning for warning in entry.warnings)


def test_aci_verify_placeholder_reads_its_own_variable() -> None:
    settings = {"url": "${CISCO_APIC_URL}", "verify": "${CISCO_APIC_VERIFY}", "api_endpoint": "api"}
    visible = {"CISCO_APIC_URL": "https://apic.example.com", "CISCO_APIC_VERIFY": "false"}
    result = _convert(_config(settings, source_name="aci"), visible)
    source = _configuration(result)["source"]["settings"]
    assert (source["url"], source["verify"]) == ("https://apic.example.com", "false")
    entry = _origin(result, "source.settings.verify")
    assert (entry.origin, entry.origin_variable) == ("variable", "CISCO_APIC_VERIFY")


def test_placeholder_does_not_change_the_v2_variable_order() -> None:
    visible = {"NETBOX_ADDRESS": "https://address.example.com", "NETBOX_URL": "https://url.example.com"}
    result = _convert(_config({"url": "${NETBOX_URL}"}), visible)
    assert _configuration(result)["source"]["settings"]["url"] == "https://address.example.com"
    entry = _origin(result, "source.settings.url")
    assert (entry.origin, entry.origin_variable) == ("variable", "NETBOX_ADDRESS")


def test_placeholder_naming_the_second_variable_reads_it_when_the_first_is_not_set() -> None:
    result = _convert(_config({"url": "${NETBOX_URL}"}), {"NETBOX_URL": "https://url.example.com"})
    entry = _origin(result, "source.settings.url")
    assert (entry.value, entry.origin_variable) == ("https://url.example.com", "NETBOX_URL")


def test_ipfabric_placeholder_counts_as_no_file_value() -> None:
    settings = {"base_url": "${IPF_URL}"}
    result = _convert(_config(settings, source_name="ipfabricsync"), {"IPF_URL": "https://ipf.example.com"})
    entry = _origin(result, "source.settings.base_url")
    assert (entry.value, entry.origin, entry.origin_variable) == ("https://ipf.example.com", "variable", "IPF_URL")


def test_aci_verify_without_value_is_refused_naming_setting_and_variable() -> None:
    settings = {"url": "https://apic.example.com", "verify": "${CISCO_APIC_VERIFY}"}
    result = _convert(_config(settings, source_name="aci"))
    refusal = next(item for item in result.refusals if item.location == "source.settings.verify")
    assert "CISCO_APIC_VERIFY" in refusal.reason


def test_aci_verify_absent_everywhere_is_left_out() -> None:
    result = _convert(_config({"url": "https://apic.example.com"}, source_name="aci"))
    assert "verify" not in _configuration(result)["source"]["settings"]
    assert all(entry.location != "source.settings.verify" for entry in result.setting_origins)


def test_placeholder_naming_another_variable_is_not_read() -> None:
    class _RecordingEnviron(Mapping[str, str]):
        def __init__(self, data: dict[str, str]) -> None:
            self._data = data
            self.read: list[str] = []

        def __getitem__(self, key: str) -> str:
            self.read.append(key)
            return self._data[key]

        def __iter__(self) -> Iterator[str]:
            return iter(self._data)

        def __len__(self) -> int:
            return len(self._data)

    visible = _RecordingEnviron({"NETBOX_TOKEN": _CANARY})
    result = _convert(_config({"url": "${NETBOX_TOKEN}"}), visible)
    assert "NETBOX_TOKEN" not in visible.read
    assert any("NETBOX_TOKEN" in note.text and "not read" in note.text for note in result.notes)
    assert any(item.location == "source.settings.url" for item in result.refusals)
    assert _CANARY not in repr(result)


_CLEAN_NETBOX = "https://netbox.example.com"
_CLEAN_IPF = "https://ipf.example.com"


@pytest.mark.parametrize(
    ("source_name", "setting", "settings", "visible", "source_url", "origin"),
    [
        ("netbox", "url", {"url": f"https://user:{_CANARY}@netbox.example.com"}, {}, None, "config.yml"),
        (
            "netbox",
            "url",
            {"url": _CLEAN_NETBOX},
            {"NETBOX_URL": f"https://{_CANARY}@netbox.example.com"},
            None,
            "NETBOX_URL",
        ),
        ("netbox", "url", {"url": f"user:{_CANARY}@netbox.example.com"}, {}, None, "config.yml"),
        ("netbox", "url", {"url": f"user@{_CANARY}.example.com"}, {}, None, "config.yml"),
        (
            "netbox",
            "url",
            {"url": f"user:{_CANARY}@netbox.example.com"},
            {"NETBOX_ADDRESS": _CLEAN_NETBOX},
            None,
            "config.yml",
        ),
        (
            "netbox",
            "url",
            {},
            {"NETBOX_ADDRESS": _CLEAN_NETBOX, "NETBOX_URL": f"user:{_CANARY}@netbox.example.com"},
            None,
            "NETBOX_URL",
        ),
        (
            "netbox",
            "url",
            {"url": f"user:{_CANARY}@netbox.example.com"},
            {},
            _CLEAN_NETBOX,
            "config.yml",
        ),
        ("netbox", "url", {"url": _CLEAN_NETBOX}, {}, f"user:{_CANARY}@netbox.example.com", "--source-url"),
        (
            "ipfabricsync",
            "base_url",
            {"base_url": _CLEAN_IPF},
            {"IPF_URL": f"user:{_CANARY}@ipf.example.com"},
            None,
            "IPF_URL",
        ),
    ],
    ids=[
        "file",
        "variable",
        "scheme-less-file-winner",
        "scheme-less-user-only",
        "scheme-less-file-loser-to-a-variable",
        "second-variable",
        "file-loser-to-the-flag",
        "flag",
        "ipfabricsync-variable-loser",
    ],
)
def test_address_with_user_information_is_refused_without_printing_it(  # noqa: PLR0913 -- one parameter per case column
    *,
    source_name: str,
    setting: str,
    settings: dict[str, str],
    visible: dict[str, str],
    source_url: str | None,
    origin: str,
) -> None:
    result = _convert(_config(settings, source_name=source_name), visible, source_url=source_url)
    location = f"source.settings.{setting}"
    assert result.sync_configuration is None
    refusal = next(item for item in result.refusals if item.location == location)
    assert refusal.value is None
    assert "user name or password" in refusal.reason
    assert origin in refusal.reason
    assert _CANARY not in repr(result)
    assert all(entry.location != location for entry in result.setting_origins)


def test_address_with_an_at_sign_in_its_path_is_converted() -> None:
    address = "https://netbox.example.com/path@x"
    result = _convert(_config({"url": address}))
    assert _configuration(result)["source"]["settings"]["url"] == address


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("https://user:secret@netbox.example.com", True),
        ("user:secret@netbox.example.com", True),
        ("user@netbox.example.com:8443/api", True),
        ("https://netbox.example.com/path@x", False),
        ("https://netbox.example.com:8443?q=a@b", False),
        ("https://netbox.example.com#a@b", False),
        ("netbox.example.com:8443", False),
    ],
)
def test_user_information_is_read_from_the_authority_only(address: str, *, expected: bool) -> None:
    assert conversion._has_user_information(address) is expected


def test_visible_variables_entry_lists_names_only() -> None:
    visible = {"NETBOX_URL": _VARIABLE_URL, "CISCO_APIC_VERIFY": "false"}
    result = _convert(_config(), visible)
    assert result.visible_variables is not None
    assert result.visible_variables.names == ("NETBOX_URL", "CISCO_APIC_VERIFY")


def test_visible_variables_entry_is_empty_when_none_is_set() -> None:
    result = _convert(_config())
    assert result.visible_variables is not None
    assert result.visible_variables.names == ()


# --- T011: copied and dropped keys (FR-016 to FR-019) -----------------------------------

_SCHEMA_MAPPING = [
    {
        "name": "BuiltinTag",
        "mapping": "extras.tags",
        "identifiers": ["name"],
        "fields": [{"name": "name", "mapping": "name"}],
    }
]


def test_top_level_and_destination_settings_are_copied_unchanged() -> None:
    destination = {
        "url": "http://infrahub.example.com:8000",
        "branch": "v2-import",
        "source": "netbox-import",
        "owner": "network-team",
        "verify_ssl": False,
    }
    data = _config(
        destination_settings=destination,
        schema_mapping=copy.deepcopy(_SCHEMA_MAPPING),
        order=["BuiltinTag"],
        diffsync_flags=["SKIP_UNMATCHED_DST"],
    )
    configuration = _configuration(_convert(data))
    assert configuration["name"] == "from-netbox"
    assert configuration["schema_mapping"] == _SCHEMA_MAPPING
    assert configuration["order"] == ["BuiltinTag"]
    assert configuration["diffsync_flags"] == ["SKIP_UNMATCHED_DST"]
    settings = configuration["destination"]["settings"]
    for key in ("branch", "verify_ssl"):
        assert settings[key] == destination[key]


@pytest.mark.parametrize("setting", ["source", "owner"])
def test_v2_lineage_group_name_becomes_a_named_account_group(setting: str) -> None:
    data = _config(destination_settings={"url": "http://infrahub.example.com:8000", setting: "network-team"})
    result = _convert(data)
    settings = _configuration(result)["destination"]["settings"]
    assert settings[setting] == {"kind": "CoreAccountGroup", "name": "network-team"}
    assert any(f"destination.settings.{setting}" in note.text and "stops the run" in note.text for note in result.notes)


def test_named_lineage_node_is_copied_unchanged() -> None:
    owner = {"kind": "CoreAccount", "name": "sync-bot"}
    data = _config(destination_settings={"url": "http://infrahub.example.com:8000", "owner": copy.deepcopy(owner)})
    result = _convert(data)
    assert _configuration(result)["destination"]["settings"]["owner"] == owner
    assert not any("destination.settings.owner" in note.text for note in result.notes)


@pytest.mark.parametrize("source_name", ["infrahub", "nautobot", "netbox"])
def test_incremental_is_copied_for_sources_that_support_it(source_name: str) -> None:
    data = _config({"url": "https://source.example.com"}, source_name=source_name, incremental={"full_resync_every": 5})
    result = _convert(data)
    assert result.sync_configuration is not None, result.refusals
    assert result.sync_configuration["configuration"]["incremental"] == {"full_resync_every": 5}
    assert all(entry.location != "incremental" for entry in result.dropped)


@pytest.mark.parametrize("source_name", ["aci", "prometheus", "slurpitsync"])
def test_incremental_is_dropped_for_other_sources(source_name: str) -> None:
    data = _config({"url": "https://source.example.com"}, source_name=source_name, incremental={"full_resync_every": 5})
    result = _convert(data)
    dropped = next(entry for entry in result.dropped if entry.location == "incremental")
    assert source_name in dropped.reason
    if result.sync_configuration is not None:
        assert "incremental" not in result.sync_configuration["configuration"]


def test_store_and_adapters_path_are_dropped_with_reasons() -> None:
    data = _config(store={"type": "redis", "settings": {"host": "localhost"}}, adapters_path=["./adapters"])
    result = _convert(data)
    configuration = _configuration(result)
    assert "store" not in configuration
    assert "adapters_path" not in configuration
    reasons = {entry.location: entry.reason for entry in result.dropped}
    assert "memory" in reasons["store"]
    assert "install a custom adapter from Git" in reasons["adapters_path"]


def test_generic_rest_env_vars_settings_are_dropped() -> None:
    settings = {
        "url": "https://rest.example.com",
        "api_endpoint": "/api",
        "url_env_vars": ["CUSTOM_URL"],
        "token_env_vars": ["CUSTOM_TOKEN"],
    }
    result = _convert(_config(settings, source_name="genericrestapi"), {})
    locations = {entry.location for entry in result.dropped}
    assert {"source.settings.url_env_vars", "source.settings.token_env_vars"} <= locations
    if result.sync_configuration is not None:
        assert "url_env_vars" not in result.sync_configuration["configuration"]["source"]["settings"]


def test_generation_note_is_present() -> None:
    result = _convert(_config())
    assert any("no generation step" in note.text for note in result.notes)


@pytest.mark.parametrize("adapter", ["infrahub_sync.adapters.netbox", "infrahub_sync.adapters.netbox:NetboxAdapter"])
def test_v2_module_of_a_registered_adapter_is_noted_and_left_out(adapter: str) -> None:
    data = _config()
    data["source"]["adapter"] = adapter
    result = _convert(data)
    assert "adapter" not in _configuration(result)["source"]
    assert any(
        "source.adapter" in note.text and "V3 uses the registered netbox adapter" in note.text for note in result.notes
    )


# --- T012: the pre-write check (FR-020) -------------------------------------------------


def test_netbox_example_configuration_parses_without_error_findings() -> None:
    result = _convert(_example("netbox_to_infrahub"))
    assert result.refusals == ()
    assert result.sync_configuration is not None
    sync_configuration = parse_sync_configuration(copy.deepcopy(dict(result.sync_configuration)))
    assert [
        item
        for item in collect_findings(sync_configuration, declarations=PACKAGED_DECLARATIONS)
        if item.severity == "error"
    ] == []


def test_error_finding_becomes_a_refusal_naming_its_code(monkeypatch: pytest.MonkeyPatch) -> None:
    forced = ValidationFinding(
        code="forced-error", severity="error", location="/configuration/name", message="forced for the test"
    )
    monkeypatch.setattr(conversion, "collect_findings", lambda _sync_configuration, **_declarations: (forced,))
    result = _convert(_config())
    assert result.sync_configuration is None
    assert any("forced-error" in item.reason for item in result.refusals)


def test_warning_finding_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    warning = ValidationFinding(
        code="forced-warning", severity="warning", location="/configuration/name", message="forced for the test"
    )
    monkeypatch.setattr(conversion, "collect_findings", lambda _sync_configuration, **_declarations: (warning,))
    result = _convert(_config())
    assert result.sync_configuration is not None
    assert result.findings == (warning,)


# --- T019: a v1 configuration converts the same way -------------------------------------


def test_v1_netbox_example_converts_like_the_v2_example() -> None:
    """v1 has the v2 keys without ``incremental``; neither NetBox example sets it."""
    v1_input = _example("v1_netbox_to_infrahub")
    v2_result = _convert(_example("netbox_to_infrahub"))
    v1_result = _convert(copy.deepcopy(v1_input))
    v1_configuration = _configuration(v1_result)
    v2_configuration = _configuration(v2_result)
    assert v1_result.sync_configuration is not None
    assert v2_result.sync_configuration is not None
    assert "credentials" not in v1_result.sync_configuration
    assert "credentials" not in v2_result.sync_configuration
    assert v1_configuration["source"] == v2_configuration["source"]
    assert v1_configuration["destination"] == v2_configuration["destination"]
    expected = copy.deepcopy(v1_input)
    del expected["source"]["settings"]["token"]
    expected["source"]["credential"] = "netbox-token"
    expected["destination"]["settings"].pop("token", None)
    expected["destination"]["credential"] = "infrahub-token"
    assert dict(v1_configuration) == expected
    assert "incremental" not in v1_configuration
    assert _credential_setting(v1_result, "source.settings.token").origin == "literal"
    assert _credential_setting(v2_result, "source.settings.token").origin == "variable"


# --- T020: refusals (FR-015, FR-016) ----------------------------------------------------

_KNOWN_NAMES = ", ".join(sorted(PACKAGED_CAPABILITIES))
_CUSTOM_ADAPTER_REASON = (
    "an adapter value other than the v2 module of the named adapter is not supported; "
    "install the adapter from Git as an adapter version"
)


def _with_source_adapter(adapter: str) -> dict[str, Any]:
    data = _config()
    data["source"]["adapter"] = adapter
    return data


def _with_destination(name: str, settings: dict[str, Any]) -> dict[str, Any]:
    data = _config()
    data["destination"] = {"name": name, "settings": settings}
    return data


_REFUSAL_CASES: list[tuple[dict[str, Any], str, str | None, str]] = [
    (
        _config({"db_path": "./mock_db.json"}, source_name="mockdb"),
        "source.name",
        "mockdb",
        f"mockdb is not a registered adapter; the known adapters are {_KNOWN_NAMES}",
    ),
    (
        _with_source_adapter("./custom_adapter.py:MockdbAdapter"),
        "source.adapter",
        "./custom_adapter.py:MockdbAdapter",
        _CUSTOM_ADAPTER_REASON,
    ),
    (
        _with_source_adapter("my_company.adapters.netbox:NetboxAdapter"),
        "source.adapter",
        "my_company.adapters.netbox:NetboxAdapter",
        _CUSTOM_ADAPTER_REASON,
    ),
    (_with_source_adapter("mockdb_plugin"), "source.adapter", "mockdb_plugin", _CUSTOM_ADAPTER_REASON),
    (
        _with_source_adapter("infrahub_sync.adapters.nautobot"),
        "source.adapter",
        "infrahub_sync.adapters.nautobot",
        _CUSTOM_ADAPTER_REASON,
    ),
    (
        _with_destination("peeringmanager", {"url": "https://peering.example.com"}),
        "destination.name",
        "peeringmanager",
        # `tests/conftest.py` gives the declaration of the Peering Manager project, which states the role source only.
        "the peeringmanager adapter does not declare the role destination",
    ),
    (
        _config({"url": "https://netbox.example.com", "site_filter": "paris"}),
        "source.settings.site_filter",
        None,
        "the netbox adapter does not accept this setting",
    ),
    (
        _config(destination_settings={"url": "http://infrahub.example.com:8000", "branch": "${SYNC_BRANCH}"}),
        "destination.settings.branch",
        "${SYNC_BRANCH}",
        "v2 did not read this setting from the environment and used the placeholder text as its value; "
        "write the value in config.yml",
    ),
]


@pytest.mark.parametrize(
    ("data", "location", "value", "reason"),
    _REFUSAL_CASES,
    ids=[
        "name-not-registered",
        "adapter-filesystem-path",
        "adapter-dotted-path",
        "adapter-entry-point",
        "adapter-module-of-another-adapter",
        "destination-peeringmanager",
        "unaccepted-setting",
        "placeholder-not-read-by-v2",
    ],
)
def test_refusal(data: dict[str, Any], location: str, value: str | None, reason: str) -> None:
    result = _convert(data)
    assert result.sync_configuration is None
    assert [(item.location, item.value, item.reason) for item in result.refusals] == [(location, value, reason)]


def test_every_refusal_in_one_file_is_reported_in_location_order() -> None:
    data: dict[str, Any] = {
        "name": "everything-refused",
        "destination": {"name": "peeringmanager", "settings": {"url": "https://peering.example.com"}},
        "source": {
            "name": "netbox",
            "adapter": "./custom_adapter.py:MockdbAdapter",
            "settings": {
                "url": "https://netbox.example.com",
                "site_filter": "paris",
                "verify_ssl": "${NETBOX_VERIFY}",
            },
        },
    }
    first = _convert(data)
    second = _convert(copy.deepcopy(data))
    assert first.sync_configuration is None
    assert [(item.location, item.value) for item in first.refusals] == [
        ("source.adapter", "./custom_adapter.py:MockdbAdapter"),
        ("source.settings.site_filter", None),
        ("source.settings.verify_ssl", "${NETBOX_VERIFY}"),
        ("destination.name", "peeringmanager"),
    ]
    assert first.refusals == second.refusals


# --- a destination adapter other than Infrahub (spec 036, FR-021, SC-005) ---------------------


def _to_peeringmanager() -> dict[str, Any]:
    return _with_destination(PEERINGMANAGER, {"url": "https://peering.example.com", "auth_method": "none"})


def _read_no_schema(*_: object) -> None:
    msg = "the conversion reads no destination schema"
    raise AssertionError(msg)


def test_a_destination_that_declares_the_role_converts_and_registers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The converter keeps a Peering Manager destination; registration finds no error (SC-005)."""
    use_adapter_code(monkeypatch, PEERINGMANAGER, destination_schema_accessor=_read_no_schema)
    declarations = ConversionDeclarations(project_declaration("netbox"), destination=parsed_destination_declaration())
    projection = local_product_projection(tmp_path.resolve())
    install_peeringmanager(projection)
    create_stored_credential_names(projection, "netbox-token")

    result = convert_v2_configuration(_to_peeringmanager(), {}, declarations=declarations)

    assert result.refusals == ()
    assert result.sync_configuration is not None
    assert result.sync_configuration["configuration"]["destination"] == {
        "name": PEERINGMANAGER,
        "settings": {"url": "https://peering.example.com", "auth_method": "none"},
    }
    assert [finding for finding in result.findings if finding.severity == "error"] == []
    registered = configs_service.register(sync_configuration=result.sync_configuration, projection=projection)
    assert registered.version.registry_version == 1


def test_a_destination_whose_declaration_states_only_the_role_source_is_refused_for_the_role() -> None:
    source_only = parse_declaration(json.dumps(source_only_declaration()).encode())
    declarations = ConversionDeclarations(project_declaration("netbox"), destination=source_only)

    result = convert_v2_configuration(_to_peeringmanager(), {}, declarations=declarations)

    assert result.sync_configuration is None
    assert [(item.location, item.value, item.reason) for item in result.refusals] == [
        ("destination.name", PEERINGMANAGER, "the peeringmanager adapter does not declare the role destination")
    ]


def test_a_source_whose_declaration_states_only_the_role_destination_is_refused_for_the_role() -> None:
    destination_only = project_declaration("netbox").model_copy(update={"roles": ("destination",)})
    declarations = ConversionDeclarations(destination_only, destination=parsed_destination_declaration())

    result = convert_v2_configuration(_to_peeringmanager(), {}, declarations=declarations)

    assert result.sync_configuration is None
    assert [(item.location, item.value, item.reason) for item in result.refusals] == [
        ("source.name", "netbox", "the netbox adapter does not declare the role source")
    ]


def test_a_destination_with_no_declaration_is_not_a_registered_adapter() -> None:
    """A Peering Manager destination with no active version is refused as the source would be."""
    declarations = ConversionDeclarations(project_declaration("netbox"), fallback=InMemoryDeclarationSource())

    result = convert_v2_configuration(_to_peeringmanager(), {}, declarations=declarations)

    assert [(item.location, item.reason) for item in result.refusals] == [
        ("destination.name", "peeringmanager is not a registered adapter; the known adapters are netbox")
    ]


def test_unregistered_names_on_both_sides_are_both_reported() -> None:
    data = _config({"db_path": "./mock_db.json"}, source_name="mockdb")
    data["destination"] = {"name": "mysink", "settings": {"url": "https://sink.example.com"}}
    data["source"]["adapter"] = "./custom_adapter.py:MockdbAdapter"
    result = _convert(data)
    assert [item.location for item in result.refusals] == ["source.name", "source.adapter", "destination.name"]
    assert all(_KNOWN_NAMES in item.reason for item in result.refusals if item.location.endswith(".name"))


def test_generic_rest_env_vars_settings_are_not_refused_as_unaccepted() -> None:
    settings = {"url": "https://rest.example.com", "api_endpoint": "/api", "url_env_vars": ["CUSTOM_URL"]}
    result = _convert(_config(settings, source_name="genericrestapi"))
    assert all(item.location != "source.settings.url_env_vars" for item in result.refusals)


@pytest.mark.parametrize(
    "data",
    [
        _with_destination("peeringmanager", {"url": "https://peering.example.com", "token": _CANARY}),
        _with_source_adapter("./custom_adapter.py:MockdbAdapter"),
        _config({"db_path": "./mock_db.json", "token": _CANARY, "password": _CANARY}, source_name="mockdb"),
        _config({"url": "https://netbox.example.com", "token": _CANARY, "site_filter": "paris"}),
        _config({"url": f"https://user:{_CANARY}@netbox.example.com", "token": _CANARY}),
    ],
    ids=["destination", "adapter", "unregistered-name", "unaccepted-setting", "address-user-information"],
)
def test_a_refusal_never_carries_a_credential_value(data: dict[str, Any]) -> None:
    data["source"]["settings"]["token"] = _CANARY
    result = _convert(data)
    assert result.sync_configuration is None
    assert result.refusals
    assert _CANARY not in repr(result)


# --- Entry invariants -------------------------------------------------------------------


@pytest.mark.parametrize("origin", ["placeholder", "variable"])
def test_credential_setting_entry_needs_the_variable_for_its_origin(origin: Literal["placeholder", "variable"]) -> None:
    with pytest.raises(ValueError, match="origin_variable"):
        CredentialSettingEntry(location="source.settings.token", field="token", origin=origin)


def test_credential_entry_gives_the_command_that_creates_it() -> None:
    token = CredentialEntry(location="source.credential", name="netbox-token", fields=("token",))
    account = CredentialEntry(location="source.credential", name="aci-account", fields=("username", "password"))
    assert token.command == "infrahub-sync credentials create netbox-token"
    assert account.command == "infrahub-sync credentials create aci-account --username <username>"


def test_setting_origin_entry_needs_the_variable_for_the_variable_origin() -> None:
    with pytest.raises(ValueError, match="origin_variable"):
        SettingOriginEntry("source.settings.url", "https://netbox.example.com", "variable")


@pytest.mark.parametrize(
    ("value", "is_loopback"),
    [
        ("http://localhost:8000", True),
        ("http://127.0.0.1", True),
        ("https://netbox.example.com", False),
        ("true", False),
    ],
)
def test_setting_origin_entry_derives_loopback_from_its_value(value: str, *, is_loopback: bool) -> None:
    assert SettingOriginEntry("source.settings.url", value, "config.yml").is_loopback is is_loopback


@pytest.mark.parametrize(
    ("sync_configuration", "refusals"),
    [
        ({"format_version": 1}, (conversion.RefusalEntry("source.name", "not registered"),)),
        (None, ()),
    ],
    ids=["configuration-and-refusals", "neither"],
)
def test_conversion_result_holds_a_configuration_or_refusals(
    sync_configuration: dict[str, Any] | None, refusals: tuple[conversion.RefusalEntry, ...]
) -> None:
    with pytest.raises(ValueError, match="configuration"):
        ConversionResult(sync_configuration=sync_configuration, refusals=refusals)


# --- Review fixes: replaced v2 variables, unread keys and value comparison --------------


@pytest.mark.parametrize("source_name", ["genericrestapi", "peeringmanager"])
def test_env_vars_list_stops_the_default_address_variables_from_being_read(source_name: str) -> None:
    settings = {"url": "https://file.example.com", "api_endpoint": "/api", "url_env_vars": ["MY_URL"]}
    visible = {"URL": "https://unrelated.example.com", "PEERING_MANAGER_ADDRESS": "https://unrelated.example.com"}
    result = _convert(_config(settings, source_name=source_name), visible)
    assert _configuration(result)["source"]["settings"]["url"] == "https://file.example.com"
    origin = _origin(result, "source.settings.url")
    assert origin.origin == "config.yml"
    assert origin.other_value is None


def test_env_vars_list_without_a_file_address_names_the_flag() -> None:
    settings = {"api_endpoint": "/api", "url_env_vars": ["MY_URL"]}
    result = _convert(_config(settings, source_name="genericrestapi"), {"URL": "https://unrelated.example.com"})
    refusal = next(item for item in result.refusals if item.location == "source.settings.url")
    assert "--source-url" in refusal.reason


def test_env_vars_list_equal_to_the_defaults_keeps_them() -> None:
    settings = {"api_endpoint": "/api", "url_env_vars": ["URL", "ADDRESS"]}
    result = _convert(_config(settings, source_name="genericrestapi"), {"URL": "https://rest.example.com"})
    assert _origin(result, "source.settings.url").origin_variable == "URL"


def test_env_vars_list_is_named_as_the_credential_origin() -> None:
    settings = {"url": "https://rest.example.com", "api_endpoint": "/api", "token_env_vars": ["MY_TOKEN"]}
    result = _convert(_config(settings, source_name="genericrestapi"))
    entry = _credential_setting(result, "source.settings.token")
    assert entry.origin == "variable"
    assert entry.origin_variable == "a variable named in token_env_vars"


def test_peering_manager_env_vars_settings_are_dropped_not_refused() -> None:
    settings = {"url": "https://peering.example.com", "token_env_vars": ["PM_TOKEN"]}
    result = _convert(_config(settings, source_name="peeringmanager"))
    assert result.refusals == ()
    assert "source.settings.token_env_vars" in {entry.location for entry in result.dropped}


def test_source_and_destination_naming_the_same_credential_is_noted() -> None:
    data = _config({"url": "https://a.example.com"}, {"url": "https://b.example.com"}, source_name="infrahub")
    result = _convert(data)
    configuration = _configuration(result)
    assert configuration["source"]["credential"] == configuration["destination"]["credential"] == "infrahub-token"
    assert any(
        "source.credential and destination.credential name the same stored credential infrahub-token" in note.text
        for note in result.notes
    )


def test_unread_keys_of_an_adapter_block_are_dropped() -> None:
    data = _config()
    data["source"]["description"] = "not read by v2"
    result = _convert(data)
    assert "description" not in _configuration(result)["source"]
    assert conversion.DroppedEntry("source.description", "v2 did not read this key") in result.dropped


@pytest.mark.parametrize("settings", [[], "", 0])
def test_settings_that_are_not_a_mapping_are_refused_as_input(settings: object) -> None:
    data = _config()
    data["source"]["settings"] = settings
    with pytest.raises(conversion.ConversionInputError, match=r"source\.settings"):
        _convert(data, {"NETBOX_ADDRESS": "https://netbox.example.com"})


def test_setting_name_that_is_not_text_is_refused_without_a_crash() -> None:
    settings: dict[Any, Any] = {"url": "https://rest.example.com", 1: "x"}
    result = _convert(_config(settings, source_name="genericrestapi"))
    assert "source.settings.1" in {item.location for item in result.refusals}


def test_boolean_file_value_equal_to_the_variable_reports_no_other_value() -> None:
    settings = {"url": "https://apic.example.com", "verify": False}
    result = _convert(_config(settings, source_name="aci"), {"CISCO_APIC_VERIFY": "false"})
    origin = _origin(result, "source.settings.verify")
    assert origin.value == "false"
    assert origin.other_value is None
