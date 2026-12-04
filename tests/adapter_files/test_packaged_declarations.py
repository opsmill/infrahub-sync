"""The two packaged declarations state exactly the facts that the four adapter tables held for them.

Until spec 031, the code held four tables: ``BUILTIN_ADAPTER_CAPABILITIES`` and
``_FIXED_CREDENTIAL_FIELDS`` in ``configuration/capabilities.py``, ``ADAPTER_CREDENTIAL_ENV_VARS`` in
``execution.py`` and ``_REQUEST_ERROR_MODULES`` in ``service/failure_cause.py``. The tables are
removed, so their values are frozen here as literal data. The parity test
``tests/configuration/test_declaration_parity.py`` holds the findings of validation. The request
error modules are in ``tests/service/test_declared_request_error_modules.py``, because the service
modules are not imported on every Python version of the unit tier.

The NetBox, Nautobot, Prometheus, ACI, Slurp'it, Peering Manager and IP Fabric declarations left
the Sync package with their adapters (spec 031, T063, T064, T067, T068, T070, T066 and T072). Their
facts are literal in ``tests/adapters_parity/test_netbox_project.py``,
``tests/adapters_parity/test_nautobot_project.py``, ``tests/adapters_parity/test_prometheus_project.py``,
``tests/adapters_parity/test_aci_project.py``, ``tests/adapters_parity/test_slurpitsync_project.py``,
``tests/adapters_parity/test_peeringmanager_project.py`` and
``tests/adapters_parity/test_ipfabricsync_project.py``, which check the declaration of each adapter
file against them. The generic REST API declaration left with T065 and came back with T147 (FR-076):
it is stored next to the Infrahub declaration, ``infrahub_sync/adapters/genericrestapi.adapter.json``.
The methods of the v2 conversion are checked against the declaration of the Sync package or of the
project of each adapter.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync import execution
from infrahub_sync.adapter_files.declaration import (
    RELATIVE_MAPPING_ENDPOINTS,
    PackagedDeclaration,
    apply_rules,
    declared_credential_field_map,
    parse_packaged_declaration,
    relative_mapping_endpoints,
)
from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.configuration.capabilities import (
    PACKAGED_DECLARATIONS,
    UnknownCredentialMethodError,
    adapter_capabilities,
    adapter_validator,
    credential_field_map,
)
from infrahub_sync.configuration.conversion_authentication import V2_AUTHENTICATION_METHODS
from tests.declaration_sources import PROJECT_ADAPTER_NAMES, project_declaration

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration, AdapterRole
    from infrahub_sync.configuration.capabilities import CredentialFieldMap

# This module checks the declarations of the Sync package as it is, without the declarations of the
# moved adapters that `tests/conftest.py` adds for the tests that use them as their example source.
pytestmark = pytest.mark.registered_declarations_only

REPO_ROOT = Path(__file__).resolve().parents[2]
ADAPTERS = REPO_ROOT / "infrahub_sync" / "adapters"
DECLARATION_FILES = {
    "genericrestapi": ADAPTERS / "genericrestapi.adapter.json",
    "infrahub": ADAPTERS / "infrahub.adapter.json",
}

_GENERIC_REST_SETTINGS = (
    "api_endpoint",
    "auth_method",
    "password",
    "response_key_pattern",
    "timeout",
    "token",
    "url",
    "username",
    "verify_ssl",
)
_TOKEN = {"token": "token"}
_BASIC = {"username": "username", "password": "password"}
_REST_METHODS = {
    "setting": "auth_method",
    "default": "token",
    "values": {"token": _TOKEN, "x-auth-token": _TOKEN, "api-key": _TOKEN, "key": _TOKEN, "basic": _BASIC, "none": {}},
}

# The facts of `BUILTIN_ADAPTER_CAPABILITIES`, as the table held them before spec 031. A source
# adapter had no destination write operation. The check of `genericrestapi` and of the moved
# `peeringmanager` is the rule now.
CAPABILITY_FACTS: dict[str, dict[str, Any]] = {
    "genericrestapi": {
        "roles": {"source"},
        "allowed_settings": set(_GENERIC_REST_SETTINGS),
        "credential_setting_paths": ("token", "username", "password"),
        "rules": (RELATIVE_MAPPING_ENDPOINTS,),
    },
    "infrahub": {
        "roles": {"source", "destination"},
        "allowed_settings": {
            "branch",
            "owner",
            "parallel_read_kinds",
            "protect",
            "source",
            "token",
            "url",
            "verify_ssl",
        },
        "credential_setting_paths": ("token",),
        "destination_write_operations": {"create", "update"},
        "incremental_extraction": True,
    },
}
NAMES = sorted(CAPABILITY_FACTS)

# `_FIXED_CREDENTIAL_FIELDS` as it was: the adapters whose credential settings do not depend on
# an `auth_method`, and the stored field that fills each setting.
FIXED_CREDENTIAL_FIELDS: dict[str, dict[str, str]] = {
    "infrahub": _TOKEN,
}

# The `auth_method` tables that `credential_field_map` read for the other adapters: the setting,
# the default method, and for each method the settings that a stored field of the same name fills.
# `peeringmanager`, the other adapter that had one, left the Sync package (T066).
CREDENTIAL_FIELDS_BY_METHOD: dict[str, dict[str, Any]] = {
    "genericrestapi": _REST_METHODS,
}

# `ADAPTER_CREDENTIAL_ENV_VARS` as it was. An adapter that is absent had no hint.
CREDENTIAL_ENVIRONMENT_HINTS: dict[str, tuple[str, ...]] = {
    "infrahub": ("INFRAHUB_ADDRESS", "INFRAHUB_API_TOKEN"),
    "genericrestapi": (
        "GENERICRESTAPI_URL",
        "GENERICRESTAPI_TOKEN",
        "GENERICRESTAPI_USERNAME",
        "GENERICRESTAPI_PASSWORD",
    ),
}

AUTH_METHODS: tuple[object, ...] = (
    None,
    "token",
    "x-auth-token",
    "api-key",
    "key",
    "basic",
    "none",
    "bearer",
    "not-a-method",
    5,
)


def _declaration(name: str) -> PackagedDeclaration:
    return parse_packaged_declaration(DECLARATION_FILES[name].read_bytes())


def _maintained_declaration(name: str) -> AdapterDeclaration:
    """The declaration of the Sync package for an adapter of the Sync package, else the one of its project."""
    return _declaration(name) if name in DECLARATION_FILES else project_declaration(name)


def test_there_is_one_declaration_for_each_adapter_of_the_table() -> None:
    assert sorted(DECLARATION_FILES) == NAMES
    assert len(NAMES) == 2
    assert list(PACKAGED_DECLARATIONS.names()) == NAMES


def test_the_sync_package_has_no_declarations_directory() -> None:
    """The IP Fabric declaration was the last one in `declarations/` (T072); the reading is gone (T073)."""
    assert not (ADAPTERS / "declarations").exists()


@pytest.mark.parametrize("name", NAMES)
def test_a_declaration_has_the_name_of_its_file(name: str) -> None:
    assert _declaration(name).name == name


@pytest.mark.parametrize("name", NAMES)
def test_the_packaged_source_gives_the_declaration_of_the_file(name: str) -> None:
    assert PACKAGED_DECLARATIONS.get(name) == _declaration(name)


# --- BUILTIN_ADAPTER_CAPABILITIES ----------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_a_declaration_states_the_facts_of_the_capability_table(name: str) -> None:
    expected = CAPABILITY_FACTS[name]
    declaration = _declaration(name)

    facts = adapter_capabilities(declaration)

    assert facts.adapter_name == name
    assert facts.roles == expected["roles"]
    assert facts.allowed_settings == expected["allowed_settings"]
    assert facts.credential_setting_paths == expected["credential_setting_paths"]
    assert facts.supported_destination_write_operations == expected.get("destination_write_operations", set())
    assert facts.incremental_extraction is expected.get("incremental_extraction", False)
    assert facts.contract_version == 1
    assert declaration.rules == expected.get("rules", ())
    # The accessors and the lineage check of the Infrahub adapter are code and stay code.
    assert facts.destination_schema_validation is (name == "infrahub")
    assert (facts.destination_schema_accessor is not None) is (name == "infrahub")
    assert (facts.destination_access_accessor is not None) is (name == "infrahub")
    if name == "infrahub":
        assert adapter_validator(declaration) is not None
    else:
        assert (adapter_validator(declaration) is not None) is bool(declaration.rules)


def test_only_the_infrahub_declaration_states_a_destination() -> None:
    destinations = [name for name in NAMES if "destination" in _declaration(name).roles]

    assert destinations == ["infrahub"]


# --- _FIXED_CREDENTIAL_FIELDS and the auth_method tables -----------------------------------------


def test_each_adapter_has_fixed_credential_fields_or_a_method_table() -> None:
    assert sorted([*FIXED_CREDENTIAL_FIELDS, *CREDENTIAL_FIELDS_BY_METHOD]) == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_a_declaration_states_the_fixed_credential_fields_of_the_table(name: str) -> None:
    fixed = _declaration(name).credential_fields.fixed

    assert list(fixed.items()) == list(FIXED_CREDENTIAL_FIELDS.get(name, {}).items())


@pytest.mark.parametrize("name", NAMES)
def test_a_declaration_states_the_methods_of_the_auth_method_table(name: str) -> None:
    by_setting = _declaration(name).credential_fields.by_setting
    expected = CREDENTIAL_FIELDS_BY_METHOD.get(name)

    if expected is None:
        assert by_setting is None
        return
    assert by_setting is not None
    assert by_setting.setting == expected["setting"]
    assert by_setting.default == expected["default"]
    # The order of the methods is the order of the message that refuses an unknown method.
    assert list(by_setting.values) == list(expected["values"])
    assert {method: dict(fields) for method, fields in by_setting.values.items()} == expected["values"]


def test_the_declarations_and_the_v2_conversion_name_the_same_adapters_with_methods() -> None:
    """The v2 conversion names adapters with methods; their declarations are in the Sync package or their projects."""
    assert sorted(set(V2_AUTHENTICATION_METHODS) - set(PROJECT_ADAPTER_NAMES)) == sorted(CREDENTIAL_FIELDS_BY_METHOD)
    assert sorted(set(V2_AUTHENTICATION_METHODS) & set(PROJECT_ADAPTER_NAMES)) == ["peeringmanager", "prometheus"]


@pytest.mark.parametrize("name", sorted(V2_AUTHENTICATION_METHODS))
def test_a_declaration_states_the_methods_that_the_v2_conversion_reads(name: str) -> None:
    """The conversion reads the v2 table and the declaration for the same block, so the two must agree.

    The declaration is the one of the Sync package, or of the project of the adapter (`adapters/<name>/`).
    """
    declaration = _maintained_declaration(name)
    by_setting = declaration.credential_fields.by_setting
    methods = V2_AUTHENTICATION_METHODS[name]

    assert by_setting is not None
    assert by_setting.setting == "auth_method"
    assert by_setting.default == methods.default
    assert list(by_setting.values) == list(methods.uses)
    for method, used in methods.uses.items():
        # Each stored field fills the setting of the same name.
        assert list(by_setting.values[method].items()) == [(setting, setting) for setting in used]


def _expected_field_map(name: str, method: object) -> tuple[object, ...]:
    """Return what the tables gave for a block of ``name`` with this ``auth_method`` (``None``: not set)."""
    fixed = FIXED_CREDENTIAL_FIELDS.get(name)
    if fixed is not None:
        return ("map", list(fixed.items()))
    table = CREDENTIAL_FIELDS_BY_METHOD[name]
    chosen = table["default"] if method is None else method
    if not isinstance(chosen, str) or chosen not in table["values"]:
        return ("refused", f"auth_method of adapter {name!r} must be one of {', '.join(table['values'])}")
    return ("map", list(table["values"][chosen].items()))


def _field_map_or_refusal(read: Callable[[], CredentialFieldMap]) -> tuple[object, ...]:
    """Return the field map that ``read`` gives, or the message of its refusal."""
    try:
        field_map = read()
    except UnknownCredentialMethodError as error:
        return ("refused", str(error))
    return ("map", list(field_map.settings.items()))


@pytest.mark.parametrize("method", AUTH_METHODS, ids=repr)
@pytest.mark.parametrize("name", NAMES)
def test_a_declaration_gives_the_credential_field_map_of_the_tables(name: str, method: object) -> None:
    settings: dict[str, Any] = {} if method is None else {"auth_method": method}
    expected = _expected_field_map(name, method)

    from_source = _field_map_or_refusal(
        lambda: credential_field_map(name, settings, declarations=PACKAGED_DECLARATIONS)
    )
    from_declaration = _field_map_or_refusal(lambda: declared_credential_field_map(_declaration(name), settings))

    assert from_source == expected
    assert from_declaration == expected


# --- ADAPTER_CREDENTIAL_ENV_VARS -----------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_a_declaration_states_the_environment_hints_of_the_table(name: str) -> None:
    assert _declaration(name).credential_environment_hints == CREDENTIAL_ENVIRONMENT_HINTS.get(name, ())


def test_the_environment_hint_table_names_no_other_adapter() -> None:
    """Each packaged adapter has a hint; the other source adapters left the Sync package (T063 to T072)."""
    assert set(CREDENTIAL_ENVIRONMENT_HINTS) == set(NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_the_missing_credential_hint_names_the_variables_of_the_declaration(name: str) -> None:
    detail = f"Error initializing {name.capitalize()}Adapter: the token must be specified"
    variables = CREDENTIAL_ENVIRONMENT_HINTS.get(name, ())

    hint = execution._missing_credential_hint(detail, PACKAGED_DECLARATIONS)

    if not variables:
        assert not hint
        return
    joined = " and ".join(variables) if len(variables) < 3 else ", ".join(variables[:-1]) + f", and {variables[-1]}"
    assert hint == f" Set the runner-environment variables {joined}."


# --- The rule gives the findings of the function it replaces -------------------------------------

_ENDPOINTS: tuple[str | None, ...] = (
    None,
    "",
    "api/devices",
    "/api/devices/",
    "https://other.example/api/sites",
    "//other.example/api/roles",
    "user:password@other.example/api",
    "api/racks?token=1",
    "api/tags#first",
    "http://[::1/api",
    "mailto:someone@other.example",
    "dcim.devices",
)


def _package(source: str, destination: str) -> ConfigurationPackage:
    mappings = [
        {"name": f"InfraKind{index}"} if endpoint is None else {"name": f"InfraKind{index}", "mapping": endpoint}
        for index, endpoint in enumerate(_ENDPOINTS)
    ]
    return ConfigurationPackage.model_validate(
        {
            "format_version": 1,
            "configuration": {
                "name": "rule",
                "source": {"name": source, "settings": {}},
                "destination": {"name": destination, "settings": {}},
                "schema_mapping": mappings,
            },
        }
    )


# The endpoints of `_ENDPOINTS` that the removed check of the adapter table refused, by index:
# a scheme, an authority, user information, a query, a fragment, and an address that cannot be read.
_REFUSED_ENDPOINTS = (4, 5, 6, 7, 8, 9, 10)


@pytest.mark.parametrize("role", ["source", "destination"])
@pytest.mark.parametrize("source", ["genericrestapi", "peeringmanager", "netbox"])
def test_the_rule_gives_the_findings_of_the_check_it_replaces(source: str, role: AdapterRole) -> None:
    package = _package(source, "infrahub")
    block = source if role == "source" else "infrahub"
    message = (
        f"{block} schema mapping endpoints must be a relative request path without authority, "
        "user information, query parameters, or fragments"
    )

    findings = relative_mapping_endpoints(package, role)

    assert [(item.code, item.severity, item.location, item.message) for item in findings] == [
        ("unsafe-rest-request-endpoint", "error", f"/configuration/schema_mapping/{index}/mapping", message)
        for index in _REFUSED_ENDPOINTS
    ]
    assert apply_rules([RELATIVE_MAPPING_ENDPOINTS], package, role) == findings


@pytest.mark.parametrize("name", ["genericrestapi", "peeringmanager"])
def test_the_check_of_a_declaration_with_the_rule_gives_the_findings_of_the_rule(name: str) -> None:
    """The declaration is the one of the Sync package, or of the project of the adapter (`adapters/<name>/`)."""
    package = _package(name, "infrahub")
    validator = adapter_validator(_maintained_declaration(name))

    assert validator is not None
    assert validator(package, "source") == relative_mapping_endpoints(package, "source")
    assert len(validator(package, "source")) == len(_REFUSED_ENDPOINTS)


@pytest.mark.parametrize("name", [name for name in NAMES if name not in {"genericrestapi", "peeringmanager"}])
def test_no_other_declaration_names_a_rule(name: str) -> None:
    assert _declaration(name).rules == ()
