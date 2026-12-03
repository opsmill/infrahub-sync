"""The declaration model: one case for each rule of the table in ``contracts/adapter-file.md``."""

from __future__ import annotations

import copy
import json
import subprocess  # noqa: S404 -- a new interpreter proves the import order
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from infrahub_sync.adapter_files.declaration import (
    KNOWN_RULES,
    AdapterDeclarationError,
    AdapterFileDeclaration,
    PackagedDeclaration,
    apply_rules,
    declared_capabilities,
    declared_credential_field_map,
    parse_declaration,
    parse_packaged_declaration,
)
from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.configuration.capabilities import UnknownCredentialMethodError

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_PROJECTS = REPO_ROOT / "tests" / "fixtures" / "adapter_projects" / "sample"
INFRAHUB_DECLARATION = REPO_ROOT / "infrahub_sync" / "adapters" / "infrahub.adapter.json"

# The example of the contract.
_VALID: dict[str, Any] = {
    "format_version": 1,
    "name": "netbox",
    "version": "1.5.0",
    "sync_versions": ">=3.0.0a6,<4",
    "python_tag": "py3",
    "platform": "any",
    "roles": ["source"],
    "allowed_settings": ["url", "token", "verify_ssl"],
    "credential_setting_paths": ["token"],
    "credential_fields": {"fixed": {"token": "token"}, "by_setting": None},
    "incremental_extraction": True,
    "rules": [],
    "entry": {
        "adapter": "infrahub_sync_netbox.adapter:NetboxAdapter",
        "model": "infrahub_sync_netbox.adapter:NetboxModel",
    },
    "credential_environment_hints": ["NETBOX_TOKEN"],
    "request_error_modules": ["pynetbox."],
}
_BY_SETTING: dict[str, Any] = {
    "fixed": {},
    "by_setting": {
        "setting": "auth_method",
        "default": "token",
        "values": {"token": {"token": "token"}, "basic": {"username": "username", "password": "password"}, "none": {}},
    },
}


def _document(**changes: object) -> bytes:
    """Return the valid document with top-level fields replaced; a value of `...` removes the field."""
    data = copy.deepcopy(_VALID)
    for field, value in changes.items():
        if value is ...:
            del data[field]
        else:
            data[field] = value
    return json.dumps(data).encode()


def _with_methods(**changes: object) -> dict[str, Any]:
    """Return the fields of a declaration whose credential fields depend on ``auth_method``."""
    return {
        "allowed_settings": ["url", "auth_method", "token", "username", "password"],
        "credential_setting_paths": ["token", "username", "password"],
        "credential_fields": copy.deepcopy(_BY_SETTING),
        **changes,
    }


def _refusal(document: bytes | None) -> AdapterDeclarationError:
    with pytest.raises(AdapterDeclarationError) as refused:
        parse_declaration(document)
    return refused.value


# --- A valid document ----------------------------------------------------------------------------


def test_the_example_of_the_contract_is_read() -> None:
    declaration = parse_declaration(_document())

    assert isinstance(declaration, AdapterFileDeclaration)
    assert declaration.name == "netbox"
    assert declaration.roles == ("source",)
    assert declaration.allowed_settings == ("url", "token", "verify_ssl")
    assert declaration.entry.adapter == "infrahub_sync_netbox.adapter:NetboxAdapter"
    assert declaration.request_error_modules == ("pynetbox.",)


@pytest.mark.parametrize("version", ["1.0.0", "1.1.0"])
def test_the_declaration_of_the_test_adapter_is_read(version: str) -> None:
    document = (SAMPLE_PROJECTS / version / "infrahub-sync-adapter.json").read_bytes()

    declaration = parse_declaration(document)

    assert (declaration.name, declaration.version) == ("sample", version)


def test_a_declaration_cannot_be_changed_after_it_is_read() -> None:
    declaration = parse_declaration(_document())

    with pytest.raises(ValidationError):
        declaration.name = "other"


def test_credential_fields_that_depend_on_a_setting_are_read() -> None:
    declaration = parse_declaration(_document(**_with_methods()))

    by_setting = declaration.credential_fields.by_setting
    assert by_setting is not None
    assert (by_setting.setting, by_setting.default) == ("auth_method", "token")
    assert list(by_setting.values) == ["token", "basic", "none"]


# --- The three codes -----------------------------------------------------------------------------


def test_a_file_without_a_declaration_is_refused() -> None:
    refused = _refusal(None)

    assert (refused.code, refused.field) == ("adapter-declaration-missing", None)
    assert "infrahub-sync-adapter.json" in str(refused)


@pytest.mark.parametrize("format_version", [0, 2, 99])
def test_another_format_version_is_refused(format_version: int) -> None:
    refused = _refusal(_document(format_version=format_version))

    assert (refused.code, refused.field) == ("adapter-format-unsupported", "format_version")


def test_a_later_format_with_a_new_field_is_refused_for_its_format_and_not_for_the_field() -> None:
    refused = _refusal(_document(format_version=2, new_field=True))

    assert refused.code == "adapter-format-unsupported"


@pytest.mark.parametrize(
    "document",
    [b"", b"not json", b"\xff\xfe", b"[]", b'"text"', b"null", b"[" * 100_000],
    ids=["empty", "not-json", "not-utf-8", "array", "string", "null", "nested-too-deep"],
)
def test_a_document_that_is_not_a_json_object_is_refused(document: bytes) -> None:
    refused = _refusal(document)

    assert (refused.code, refused.field) == ("adapter-declaration-invalid", None)


# --- One case for each rule of the table ---------------------------------------------------------

_INVALID_CASES: list[tuple[str, dict[str, Any], str]] = [
    # format_version
    ("format-version-absent", {"format_version": ...}, "format_version"),
    ("format-version-text", {"format_version": "1"}, "format_version"),
    ("format-version-boolean", {"format_version": True}, "format_version"),
    ("format-version-decimal", {"format_version": 1.0}, "format_version"),
    # name
    ("name-absent", {"name": ...}, "name"),
    ("name-uppercase", {"name": "NetBox"}, "name"),
    ("name-starts-with-digit", {"name": "1netbox"}, "name"),
    ("name-empty", {"name": ""}, "name"),
    ("name-not-text", {"name": 5}, "name"),
    # version
    ("version-absent", {"version": ...}, "version"),
    ("version-not-orderable", {"version": "latest"}, "version"),
    ("version-not-text", {"version": 1}, "version"),
    # sync_versions
    ("sync-versions-absent", {"sync_versions": ...}, "sync_versions"),
    ("sync-versions-not-a-specifier", {"sync_versions": "three"}, "sync_versions"),
    ("sync-versions-empty", {"sync_versions": ""}, "sync_versions"),
    # python_tag, platform
    ("python-tag-absent", {"python_tag": ...}, "python_tag"),
    ("python-tag-empty", {"python_tag": ""}, "python_tag"),
    ("platform-absent", {"platform": ...}, "platform"),
    ("platform-with-space", {"platform": "any other"}, "platform"),
    # roles
    ("roles-absent", {"roles": ...}, "roles"),
    ("roles-destination", {"roles": ["destination"]}, "roles"),
    ("roles-both", {"roles": ["source", "destination"]}, "roles"),
    ("roles-empty", {"roles": []}, "roles"),
    ("roles-source-twice", {"roles": ["source", "source"]}, "roles"),
    ("roles-unknown", {"roles": ["observer"]}, "roles.0"),
    ("roles-not-a-list", {"roles": "source"}, "roles"),
    # allowed_settings
    ("allowed-settings-absent", {"allowed_settings": ...}, "allowed_settings"),
    ("allowed-settings-uppercase", {"allowed_settings": ["url", "Token"]}, "allowed_settings"),
    ("allowed-settings-dotted", {"allowed_settings": ["url", "token", "a.b"]}, "allowed_settings"),
    ("allowed-settings-twice", {"allowed_settings": ["url", "token", "url"]}, "allowed_settings"),
    ("allowed-settings-not-text", {"allowed_settings": ["url", 5]}, "allowed_settings.1"),
    # credential_setting_paths
    ("credential-paths-absent", {"credential_setting_paths": ...}, "credential_setting_paths"),
    ("credential-paths-not-allowed", {"credential_setting_paths": ["token", "secret"]}, "credential_setting_paths"),
    ("credential-paths-twice", {"credential_setting_paths": ["token", "token"]}, "credential_setting_paths"),
    ("credential-paths-not-a-path", {"credential_setting_paths": ["token", "token..x"]}, "credential_setting_paths"),
    # credential_fields
    ("credential-fields-absent", {"credential_fields": ...}, "credential_fields"),
    (
        "credential-fields-unknown-stored-field",
        {"credential_fields": {"fixed": {"token": "secret"}, "by_setting": None}},
        "credential_fields.fixed.token",
    ),
    (
        "credential-fields-setting-not-a-credential-path",
        {"credential_fields": {"fixed": {"url": "token"}, "by_setting": None}},
        "credential_fields",
    ),
    ("credential-fields-without-by-setting", {"credential_fields": {"fixed": {}}}, "credential_fields.by_setting"),
    ("credential-fields-without-fixed", {"credential_fields": {"by_setting": None}}, "credential_fields.fixed"),
    (
        "credential-fields-unknown-field",
        {"credential_fields": {"fixed": {}, "by_setting": None, "by_role": {}}},
        "credential_fields.by_role",
    ),
    (
        "credential-fields-both-tables",
        _with_methods(credential_fields={**copy.deepcopy(_BY_SETTING), "fixed": {"token": "token"}}),
        "credential_fields.by_setting",
    ),
    (
        "credential-fields-default-not-a-value",
        _with_methods(
            credential_fields={"fixed": {}, "by_setting": {**copy.deepcopy(_BY_SETTING["by_setting"]), "default": "x"}}
        ),
        "credential_fields.by_setting.values",
    ),
    (
        "credential-fields-without-default",
        _with_methods(
            credential_fields={
                "fixed": {},
                "by_setting": {"setting": "auth_method", "values": {"token": {"token": "token"}}},
            }
        ),
        "credential_fields.by_setting.default",
    ),
    (
        "credential-fields-fixed-dotted-key",
        {
            "allowed_settings": ["url", "oauth"],
            "credential_setting_paths": ["oauth.secret"],
            "credential_fields": {"fixed": {"oauth.secret": "token"}, "by_setting": None},
        },
        "credential_fields.fixed",
    ),
    (
        "credential-fields-by-setting-dotted-key",
        _with_methods(
            allowed_settings=["url", "auth_method", "oauth"],
            credential_setting_paths=["oauth.secret"],
            credential_fields={
                "fixed": {},
                "by_setting": {
                    "setting": "auth_method",
                    "default": "token",
                    "values": {"token": {"oauth.secret": "token"}},
                },
            },
        ),
        "credential_fields.by_setting.values",
    ),
    (
        "credential-fields-selecting-setting-not-allowed",
        _with_methods(allowed_settings=["url", "token", "username", "password"]),
        "credential_fields",
    ),
    # incremental_extraction
    ("incremental-absent", {"incremental_extraction": ...}, "incremental_extraction"),
    ("incremental-text", {"incremental_extraction": "true"}, "incremental_extraction"),
    ("incremental-number", {"incremental_extraction": 1}, "incremental_extraction"),
    # rules
    ("rules-absent", {"rules": ...}, "rules"),
    ("rules-unknown-name", {"rules": ["run-this-code"]}, "rules"),
    ("rules-twice", {"rules": ["relative-mapping-endpoints", "relative-mapping-endpoints"]}, "rules"),
    # entry
    ("entry-absent", {"entry": ...}, "entry"),
    ("entry-null", {"entry": None}, "entry"),
    ("entry-without-class", {"entry": {**_VALID["entry"], "adapter": "infrahub_sync_netbox.adapter"}}, "entry.adapter"),
    ("entry-with-path", {"entry": {**_VALID["entry"], "model": "../adapter:NetboxModel"}}, "entry.model"),
    ("entry-without-model", {"entry": {"adapter": _VALID["entry"]["adapter"]}}, "entry.model"),
    ("entry-unknown-field", {"entry": {**_VALID["entry"], "factory": "a:b"}}, "entry.factory"),
    # credential_environment_hints
    ("hints-absent", {"credential_environment_hints": ...}, "credential_environment_hints"),
    ("hints-not-a-name", {"credential_environment_hints": ["NETBOX TOKEN"]}, "credential_environment_hints"),
    ("hints-a-value", {"credential_environment_hints": ["token=abc"]}, "credential_environment_hints"),
    # request_error_modules
    ("request-error-modules-absent", {"request_error_modules": ...}, "request_error_modules"),
    ("request-error-modules-not-a-module", {"request_error_modules": ["py netbox."]}, "request_error_modules"),
    # An unknown field is refused.
    ("unknown-field", {"validator": "infrahub_sync_netbox.adapter:validate"}, "validator"),
    # A key that the author chose is quoted, with each character that is not printable replaced.
    ("unknown-field-control-characters", {"\x1b[31mx\ny": True}, "' [31mx y'"),
    ("unknown-field-with-a-dot", {"a.b": True}, "'a.b'"),
    (
        "credential-fields-key-control-characters",
        {"credential_fields": {"fixed": {"tok\x00en": "secret"}, "by_setting": None}},
        "credential_fields.fixed.'tok en'",
    ),
    ("unknown-field-of-a-packaged-declaration", {"destination_write_operations": []}, "destination_write_operations"),
]


@pytest.mark.parametrize(
    ("changes", "field"),
    [pytest.param(changes, field, id=name) for name, changes, field in _INVALID_CASES],
)
def test_a_document_that_breaks_a_rule_is_refused_with_the_field_name(changes: dict[str, Any], field: str) -> None:
    refused = _refusal(_document(**changes))

    assert (refused.code, refused.field) == ("adapter-declaration-invalid", field)
    assert field in str(refused)


def test_a_refusal_does_not_repeat_a_value_of_the_document() -> None:
    refused = _refusal(_document(name="Not-A-Name-s3cr3t", version="s3cr3t-version"))

    assert "s3cr3t" not in str(refused)


@pytest.mark.parametrize("rule", sorted(KNOWN_RULES))
def test_each_rule_that_this_release_knows_is_accepted(rule: str) -> None:
    assert parse_declaration(_document(rules=[rule])).rules == (rule,)


# --- A declaration stored in the Sync package ----------------------------------------------------


def _packaged(**changes: object) -> bytes:
    data = json.loads(_document(version=..., sync_versions=..., python_tag=..., platform=...))
    data["entry"] = {
        "adapter": "infrahub_sync.adapters.netbox:NetboxAdapter",
        "model": "infrahub_sync.adapters.netbox:NetboxModel",
    }
    for field, value in changes.items():
        if value is ...:
            del data[field]
        else:
            data[field] = value
    return json.dumps(data).encode()


def _packaged_refusal(document: bytes) -> AdapterDeclarationError:
    with pytest.raises(AdapterDeclarationError) as refused:
        parse_packaged_declaration(document)
    return refused.value


def test_the_infrahub_declaration_has_both_roles_and_no_entry() -> None:
    declaration = parse_packaged_declaration(INFRAHUB_DECLARATION.read_bytes())

    assert isinstance(declaration, PackagedDeclaration)
    assert declaration.name == "infrahub"
    assert declaration.roles == ("source", "destination")
    assert declaration.entry is None
    assert declaration.destination_write_operations == ("create", "update")


def test_the_infrahub_declaration_is_not_a_declaration_of_an_adapter_file() -> None:
    refused = _refusal(INFRAHUB_DECLARATION.read_bytes())

    assert refused.code == "adapter-declaration-invalid"


def test_an_adapter_file_cannot_take_both_roles_under_the_name_infrahub() -> None:
    refused = _refusal(_document(name="infrahub", roles=["source", "destination"]))

    assert (refused.code, refused.field) == ("adapter-declaration-invalid", "roles")


def test_a_packaged_declaration_of_a_source_adapter_is_read() -> None:
    declaration = parse_packaged_declaration(_packaged())

    assert declaration.roles == ("source",)
    assert declaration.entry is not None
    assert declaration.destination_write_operations == ()


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        pytest.param({"roles": ["source", "destination"]}, "roles", id="both-roles-under-another-name"),
        pytest.param({"name": "infrahub", "roles": ["destination"]}, "roles", id="destination-only"),
        pytest.param({"name": "infrahub", "roles": ["destination", "source"]}, "roles", id="roles-in-another-order"),
        pytest.param({"destination_write_operations": ["create"]}, "destination_write_operations", id="writes"),
        pytest.param(
            {"name": "infrahub", "roles": ["source", "destination"], "destination_write_operations": ["drop"]},
            "destination_write_operations.0",
            id="unknown-write-operation",
        ),
        pytest.param({"python_tag": "py3"}, "python_tag", id="python-tag"),
        pytest.param({"platform": "any"}, "platform", id="platform"),
        pytest.param({"version": "1.0.0"}, "version", id="version"),
        pytest.param({"sync_versions": ">=3"}, "sync_versions", id="sync-versions"),
        pytest.param({"format_version": ...}, "format_version", id="format-version-absent"),
    ],
)
def test_a_packaged_declaration_that_breaks_a_rule_is_refused(changes: dict[str, Any], field: str) -> None:
    refused = _packaged_refusal(_packaged(**changes))

    assert (refused.code, refused.field) == ("adapter-declaration-invalid", field)


def test_a_packaged_declaration_of_another_format_is_refused() -> None:
    assert _packaged_refusal(_packaged(format_version=2)).code == "adapter-format-unsupported"


# --- The facts that validation reads -------------------------------------------------------------


def test_the_facts_of_a_declaration_are_the_ones_validation_reads() -> None:
    capabilities = declared_capabilities(parse_declaration(_document()))

    assert capabilities.adapter_name == "netbox"
    assert capabilities.roles == frozenset({"source"})
    assert capabilities.allowed_settings == frozenset({"url", "token", "verify_ssl"})
    assert capabilities.credential_setting_paths == ("token",)
    assert capabilities.incremental_extraction is True
    assert capabilities.supported_destination_write_operations == frozenset()
    assert capabilities.destination_schema_validation is False


def test_the_facts_of_a_declaration_hold_no_check_of_a_package() -> None:
    declaration = parse_declaration(_document(rules=["relative-mapping-endpoints"]))

    assert not hasattr(declared_capabilities(declaration), "validator")
    assert declaration.rules == ("relative-mapping-endpoints",)


def test_a_fixed_credential_field_map_does_not_depend_on_the_settings() -> None:
    declaration = parse_declaration(_document())

    field_map = declared_credential_field_map(declaration, {"auth_method": "anything"})

    assert (field_map.adapter_name, dict(field_map.settings)) == ("netbox", {"token": "token"})


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({}, {"token": "token"}),
        ({"auth_method": "basic"}, {"username": "username", "password": "password"}),
        ({"auth_method": "none"}, {}),
    ],
)
def test_a_credential_field_map_follows_the_setting_that_selects_it(
    settings: dict[str, Any], expected: dict[str, str]
) -> None:
    declaration = parse_declaration(_document(**_with_methods()))

    assert dict(declared_credential_field_map(declaration, settings).settings) == expected


@pytest.mark.parametrize("value", ["bearer", 5, None])
def test_a_value_that_the_adapter_does_not_accept_is_refused_with_the_accepted_values(value: object) -> None:
    declaration = parse_declaration(_document(**_with_methods()))

    with pytest.raises(UnknownCredentialMethodError) as refused:
        declared_credential_field_map(declaration, {"auth_method": value})

    assert str(refused.value) == "auth_method of adapter 'netbox' must be one of token, basic, none"


# --- The rule ------------------------------------------------------------------------------------


def _package(mappings: list[dict[str, Any]]) -> ConfigurationPackage:
    return ConfigurationPackage.model_validate(
        {
            "format_version": 1,
            "configuration": {
                "name": "rule",
                "source": {"name": "genericrestapi", "settings": {}},
                "destination": {"name": "infrahub", "settings": {}},
                "schema_mapping": mappings,
            },
        }
    )


def test_the_rule_refuses_each_endpoint_that_is_not_a_relative_path() -> None:
    package = _package(
        [
            {"name": "InfraDevice", "mapping": "api/devices"},
            {"name": "InfraSite", "mapping": "https://other.example/api/sites"},
            {"name": "InfraRack", "mapping": "api/racks?token=1"},
            {"name": "InfraVlan"},
        ]
    )

    findings = apply_rules(["relative-mapping-endpoints"], package, "source")

    assert [(item.code, item.severity, item.location) for item in findings] == [
        ("unsafe-rest-request-endpoint", "error", "/configuration/schema_mapping/1/mapping"),
        ("unsafe-rest-request-endpoint", "error", "/configuration/schema_mapping/2/mapping"),
    ]
    assert findings[0].message == (
        "genericrestapi schema mapping endpoints must be a relative request path without authority, "
        "user information, query parameters, or fragments"
    )


def test_no_rule_gives_no_finding() -> None:
    package = _package([{"name": "InfraSite", "mapping": "https://other.example/api/sites"}])

    assert apply_rules([], package, "source") == ()


# --- Reading a declaration runs no adapter code --------------------------------------------------


def test_the_module_is_imported_first_without_an_adapter_module() -> None:
    """A new interpreter imports the module before any other Sync module, and loads no adapter."""
    script = (
        "import sys\n"
        "import infrahub_sync.adapter_files.declaration as declaration\n"
        # The package `infrahub_sync` loads shared helpers under `infrahub_sync.adapters` by itself.
        "before = {name for name in sys.modules if name.startswith('infrahub_sync.adapters')}\n"
        "declaration.parse_declaration(sys.stdin.buffer.read())\n"
        "after = {name for name in sys.modules if name.startswith('infrahub_sync.adapters')}\n"
        "adapters = {'aci', 'genericrestapi', 'infrahub', 'ipfabricsync', 'msgraphsync', 'nautobot', 'netbox',\n"
        "            'peeringmanager', 'prometheus', 'slurpitsync', 'webex'}\n"
        "print(sorted((after - before) | {name for name in after if name.rpartition('.')[2] in adapters}))\n"
    )

    result = subprocess.run(  # noqa: S603  # The interpreter of the test run, with a fixed script.
        [sys.executable, "-c", script], input=_document(), capture_output=True, check=False, cwd=REPO_ROOT
    )

    assert result.returncode == 0, result.stderr.decode()
    assert result.stdout.decode().strip() == "[]"
