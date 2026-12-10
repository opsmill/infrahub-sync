"""Parity of validation between the adapter tables and the adapter declarations (spec 031, FR-012).

The JSON files under ``tests/data/declaration_parity/`` were produced from the fixed adapter tables,
before any reader was changed. A fixed set of sync configurations must give the same findings, the same warnings
and the same credential field maps after the readers take their facts from the declarations.

The test reaches validation through four functions only: `_evaluate`, `_stored_credentials`,
`_destination_schema` and `_field_map`. Each passes `_declaration_arguments()` to the public functions
it calls. When the public functions get a new argument (for example a declaration source), return it
from `_declaration_arguments` and change nothing else.

To write the files again, run::

    INFRAHUB_SYNC_WRITE_DECLARATION_PARITY=1 uv run pytest tests/configuration/test_declaration_parity.py -q

Without the variable the test only compares, and a missing file is a failure. Write the files again only
when a finding is meant to change; a change that keeps parity never needs it.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

import pytest
import yaml

from infrahub_sync.configuration import SyncConfiguration, ValidationFinding, collect_findings
from infrahub_sync.configuration.capabilities import (
    PACKAGED_DECLARATIONS,
    UnknownAdapterCapabilitiesError,
    UnknownCredentialMethodError,
    credential_field_map,
)
from infrahub_sync.configuration.credential_admission import stored_credential_findings
from infrahub_sync.configuration.schema_validation import collect_destination_schema_findings
from infrahub_sync.configuration.validation import ADAPTER_OVERRIDE_NOT_SUPPORTED
from infrahub_sync.configuration.warnings import (
    accumulate_intentional_omissions,
    accumulate_unqualified_optional_features,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "examples"
BASELINE = REPO_ROOT / "tests" / "data" / "declaration_parity"
FINDINGS_FILE = BASELINE / "findings.json"
FIELD_MAPS_FILE = BASELINE / "credential_field_maps.json"
WRITE_VARIABLE = "INFRAHUB_SYNC_WRITE_DECLARATION_PARITY"

# The nine adapters that have an entry in the tables. Written out, not read from a table: the set is
# part of what the baseline holds.
ADAPTERS = (
    "aci",
    "genericrestapi",
    "infrahub",
    "ipfabricsync",
    "nautobot",
    "netbox",
    "peeringmanager",
    "prometheus",
    "slurpitsync",
)
UNKNOWN_ADAPTER = "mockdb"
# Every setting name that one of the nine adapters allows, and one that none allows.
SETTING_NAMES = (
    "api_endpoint",
    "api_key",
    "auth",
    "auth_method",
    "base_url",
    "branch",
    "depth",
    "endpoint",
    "mode",
    "owner",
    "password",
    "promql",
    "protect",
    "response_key_pattern",
    "source",
    "timeout",
    "token",
    "unknown_setting",
    "url",
    "username",
    "verify",
    "verify_ssl",
)
# Every `auth_method` value that one of the adapters accepts, one that none accepts, and a value that
# is not text. `None` stands for a block without the setting.
AUTH_METHODS: tuple[tuple[str, object], ...] = (
    ("absent", None),
    ("token", "token"),
    ("x-auth-token", "x-auth-token"),
    ("api-key", "api-key"),
    ("key", "key"),
    ("basic", "basic"),
    ("none", "none"),
    ("bearer", "bearer"),
    ("not-a-method", "not-a-method"),
    ("not-text", 5),
)
ROLES = ("source", "destination")
DESTINATION_SCHEMA_PREFIX = "destination-schema/"
# Examples that the current code cannot parse, each with the reason. None today.
SKIPPED_EXAMPLES: dict[str, str] = {}


# --- The functions that reach validation ---------------------------------------------------------


def _declaration_arguments() -> dict[str, Any]:
    """Return the keyword arguments that tell a public function where the adapter facts come from.

    The functions read the declarations stored in the Sync package.
    """
    return {"declarations": PACKAGED_DECLARATIONS}


def _evaluate(sync_configuration: SyncConfiguration) -> dict[str, Any]:
    """Return the findings and the two warning families of one sync configuration."""
    return {
        "findings": _findings(
            tuple(
                finding
                for finding in collect_findings(sync_configuration, **_declaration_arguments())
                # Not a fact of a declaration: the finding exists for every sync configuration that sets
                # `source.adapter`, whatever the declarations say, and it was added after the baseline
                # was recorded (spec 031, FR-024). `test_adapter_override.py` holds its tests.
                if finding.code != ADAPTER_OVERRIDE_NOT_SUPPORTED
            )
        ),
        "omission_warnings": _findings(accumulate_intentional_omissions(sync_configuration)),
        "optional_feature_warnings": _findings(
            accumulate_unqualified_optional_features(sync_configuration, **_declaration_arguments())
        ),
    }


def _stored_credentials(sync_configuration: SyncConfiguration) -> dict[str, Any]:
    """Return the stored credential findings when no credential exists, and when each holds no field."""
    return {
        "credential_does_not_exist": _stored(
            stored_credential_findings(sync_configuration, lambda _name: None, **_declaration_arguments())
        ),
        "credential_holds_no_field": _stored(
            stored_credential_findings(sync_configuration, lambda _name: (), **_declaration_arguments())
        ),
    }


def _destination_schema(sync_configuration: SyncConfiguration) -> dict[str, Any]:
    """Return the destination schema findings of a sync configuration whose destination is not read over the network.

    Only the sync configurations named ``destination-schema/...`` are evaluated here. Their destination either
    declares no schema validation, or names a stored credential that no caller gives, which refuses
    the read before any request.
    """
    validation = collect_destination_schema_findings(sync_configuration, **_declaration_arguments())
    return {
        "destination_schema_findings": _findings(validation.findings),
        "destination_schema_fingerprint": validation.schema_fingerprint,
    }


def _field_map(adapter_name: str, settings: dict[str, Any]) -> dict[str, Any]:
    """Return the credential field map of one block, or the error that refuses it."""
    try:
        field_map = credential_field_map(adapter_name, settings, **_declaration_arguments())
    except (UnknownAdapterCapabilitiesError, UnknownCredentialMethodError) as exc:
        return {"error": type(exc).__name__, "message": str(exc)}
    return {
        "adapter_name": field_map.adapter_name,
        # A list of pairs: the order of the settings is part of the baseline.
        "settings": [[setting, field] for setting, field in field_map.settings.items()],
        "fields": sorted(field_map.fields),
        "needs_credential": field_map.needs_credential,
    }


# --- Serialization -------------------------------------------------------------------------------


def _findings(findings: tuple[ValidationFinding, ...]) -> list[dict[str, str]]:
    return [
        {"code": item.code, "severity": item.severity, "location": item.location, "message": item.message}
        for item in findings
    ]


def _stored(findings: tuple[Any, ...]) -> list[dict[str, Any]]:
    return [
        {
            "code": item.code,
            "block": item.block,
            "name": item.name,
            "message": item.message,
            "missing_fields": list(item.missing_fields),
            "needed_fields": list(item.needed_fields),
        }
        for item in findings
    ]


def _dump(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


# --- The fixed set of sync configurations -------------------------------------------------------------------


def _content(source: dict[str, Any], destination: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "format_version": 1,
        "configuration": {
            "name": "parity",
            "source": source,
            "destination": destination or {"name": "infrahub", "settings": {"url": "http://localhost:8000"}},
        },
    }


def _in_role(role: str, block: dict[str, Any]) -> dict[str, Any]:
    """Return a sync configuration with ``block`` as the source, or as the destination of a NetBox source."""
    if role == "source":
        return _content(block)
    return _content({"name": "netbox", "settings": {"url": "https://netbox.example"}}, block)


def _crafted_configurations() -> dict[str, dict[str, Any]]:
    """Return the sync configurations written for the finding codes that depend on a declaration."""
    sync_configurations: dict[str, dict[str, Any]] = {}
    for adapter in (*ADAPTERS, UNKNOWN_ADAPTER):
        for role in ROLES:
            # Every setting name with no value: only the check of the allowed settings reports.
            sync_configurations[f"settings-without-value/{role}/{adapter}"] = _in_role(
                role, {"name": adapter, "settings": dict.fromkeys(SETTING_NAMES)}
            )
            # Every setting name with a value: the credential settings and the URL settings report too.
            sync_configurations[f"settings-with-value/{role}/{adapter}"] = _in_role(
                role, {"name": adapter, "settings": dict.fromkeys(SETTING_NAMES, "https://value.example/path")}
            )
        incremental = _content({"name": adapter, "settings": {}})
        incremental["configuration"]["incremental"] = {"full_resync_every": 5}
        sync_configurations[f"incremental/{adapter}"] = incremental
        endpoints = _content({"name": adapter, "settings": {}})
        endpoints["configuration"]["schema_mapping"] = [
            {"name": "InfraDevice", "mapping": "api/devices"},
            {"name": "InfraSite", "mapping": "https://other.example/api/sites"},
            {"name": "InfraRack", "mapping": "api/racks?token=1"},
            {"name": "InfraTag", "mapping": "api/tags#first"},
            {"name": "InfraRole", "mapping": "//other.example/api/roles"},
            {"name": "InfraVlan"},
        ]
        sync_configurations[f"mapping-endpoints/{adapter}"] = endpoints
        for label, method in AUTH_METHODS:
            settings = {} if method is None else {"auth_method": method}
            sync_configurations[f"named-credential/{adapter}/{label}"] = _content(
                {"name": adapter, "credential": "source-credential", "settings": settings}
            )
        sync_configurations[f"{DESTINATION_SCHEMA_PREFIX}{adapter}"] = _in_role(
            "destination",
            {"name": adapter, "credential": "destination-credential", "settings": {"url": "https://value.example"}},
        )
    omissions = _content({"name": "netbox", "settings": {"url": "https://netbox.example"}})
    omissions["configuration"]["schema_mapping"] = [
        {"name": "InfraDevice", "mapping": "dcim.devices", "fields": [{"name": "serial_number", "mapping": "serial"}]}
    ]
    omissions["omissions"] = [
        {"kind": "InfraDevice", "fields": ["serial_number"]},
        {"kind": "InfraCircuit", "reason": "not synchronized"},
    ]
    sync_configurations["omissions/netbox"] = omissions
    return sync_configurations


def _example_configurations() -> dict[str, dict[str, Any]]:
    """Return each example under ``examples/`` that has a ``sync-configuration.yml``, by directory name."""
    sync_configurations: dict[str, dict[str, Any]] = {}
    for path in sorted(EXAMPLES.glob("*/sync-configuration.yml")):
        if path.parent.name in SKIPPED_EXAMPLES:
            continue
        sync_configurations[f"example/{path.parent.name}"] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return sync_configurations


def _configurations() -> dict[str, dict[str, Any]]:
    return {**_example_configurations(), **_crafted_configurations()}


def _field_map_cases() -> dict[str, tuple[str, dict[str, Any]]]:
    cases: dict[str, tuple[str, dict[str, Any]]] = {}
    for adapter in (*ADAPTERS, UNKNOWN_ADAPTER):
        for label, method in AUTH_METHODS:
            cases[f"{adapter}/{label}"] = (adapter, {} if method is None else {"auth_method": method})
    return cases


CONFIGURATIONS = _configurations()
FIELD_MAP_CASES = _field_map_cases()


def _configuration_result(name: str) -> dict[str, Any]:
    sync_configuration = SyncConfiguration.model_validate(copy.deepcopy(CONFIGURATIONS[name]))
    result = {**_evaluate(sync_configuration), **_stored_credentials(sync_configuration)}
    if name.startswith(DESTINATION_SCHEMA_PREFIX):
        result.update(_destination_schema(sync_configuration))
    return result


def _current_findings() -> dict[str, Any]:
    return {name: _configuration_result(name) for name in CONFIGURATIONS}


def _current_field_maps() -> dict[str, Any]:
    return {name: _field_map(adapter, settings) for name, (adapter, settings) in FIELD_MAP_CASES.items()}


def _baseline(path: Path) -> dict[str, Any]:
    if not path.is_file():
        pytest.fail(f"{path.relative_to(REPO_ROOT)} is missing; see the module docstring to write it")
    return json.loads(path.read_text(encoding="utf-8"))


# --- Writing the files, on request only ----------------------------------------------------------


@pytest.fixture(scope="module", autouse=True)
def _write_baseline_on_request() -> None:
    """Write the two files when the variable is set; the tests then compare with what was written."""
    if os.environ.get(WRITE_VARIABLE) != "1":
        return
    BASELINE.mkdir(parents=True, exist_ok=True)
    FINDINGS_FILE.write_text(_dump(_current_findings()), encoding="utf-8")
    FIELD_MAPS_FILE.write_text(_dump(_current_field_maps()), encoding="utf-8")


# --- The comparison ------------------------------------------------------------------------------


def test_the_baseline_holds_exactly_the_fixed_set_of_configurations() -> None:
    assert sorted(_baseline(FINDINGS_FILE)) == sorted(CONFIGURATIONS)


def test_the_baseline_holds_exactly_the_fixed_set_of_credential_blocks() -> None:
    assert sorted(_baseline(FIELD_MAPS_FILE)) == sorted(FIELD_MAP_CASES)


@pytest.mark.parametrize("name", sorted(CONFIGURATIONS))
def test_a_configuration_gives_the_findings_of_the_baseline(name: str) -> None:
    assert _configuration_result(name) == _baseline(FINDINGS_FILE)[name]


@pytest.mark.parametrize("name", sorted(FIELD_MAP_CASES))
def test_a_block_gives_the_credential_field_map_of_the_baseline(name: str) -> None:
    adapter, settings = FIELD_MAP_CASES[name]

    assert _field_map(adapter, settings) == _baseline(FIELD_MAPS_FILE)[name]


def test_every_example_with_a_configuration_is_in_the_set() -> None:
    examples = {path.parent.name for path in EXAMPLES.glob("*/sync-configuration.yml")}

    assert examples
    assert {f"example/{name}" for name in examples - set(SKIPPED_EXAMPLES)} <= set(CONFIGURATIONS)


# --- The baseline is not empty where a declaration decides ---------------------------------------


def _codes(name: str, family: str = "findings") -> set[str]:
    return {item["code"] for item in _baseline(FINDINGS_FILE)[name][family]}


@pytest.mark.parametrize(
    ("name", "family", "code"),
    [
        ("settings-without-value/source/netbox", "findings", "undeclared-setting"),
        ("settings-without-value/source/mockdb", "findings", "missing-adapter"),
        ("settings-without-value/destination/netbox", "findings", "adapter-role-mismatch"),
        ("settings-with-value/source/netbox", "findings", "inline-credential-value"),
        ("settings-with-value/source/slurpitsync", "findings", "inline-credential-value"),
        ("mapping-endpoints/genericrestapi", "findings", "unsafe-rest-request-endpoint"),
        ("mapping-endpoints/peeringmanager", "findings", "unsafe-rest-request-endpoint"),
        ("incremental/aci", "findings", "optional-feature-unqualified"),
        ("incremental/aci", "optional_feature_warnings", "optional-feature-unqualified"),
        ("named-credential/prometheus/absent", "findings", "credential-not-used"),
        ("named-credential/genericrestapi/none", "findings", "credential-not-used"),
        ("named-credential/netbox/absent", "credential_does_not_exist", "credential-not-found"),
        ("named-credential/aci/absent", "credential_holds_no_field", "credential-field-missing"),
        ("named-credential/peeringmanager/bearer", "credential_holds_no_field", "credential-method-unknown"),
        ("omissions/netbox", "omission_warnings", "intentional-omission"),
        ("destination-schema/netbox", "destination_schema_findings", "unsupported-destination-write"),
        ("destination-schema/netbox", "destination_schema_findings", "destination-schema-validation-unsupported"),
        ("destination-schema/infrahub", "destination_schema_findings", "destination-schema-read-failed"),
    ],
)
def test_the_baseline_holds_the_finding_that_a_configuration_was_written_for(name: str, family: str, code: str) -> None:
    assert code in _codes(name, family)


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("mapping-endpoints/netbox", "unsafe-rest-request-endpoint"),
        ("incremental/netbox", "optional-feature-unqualified"),
        ("incremental/nautobot", "optional-feature-unqualified"),
        ("incremental/infrahub", "optional-feature-unqualified"),
        ("destination-schema/infrahub", "destination-schema-validation-unsupported"),
    ],
)
def test_the_baseline_holds_no_finding_where_the_declaration_allows(name: str, code: str) -> None:
    family = "destination_schema_findings" if name.startswith(DESTINATION_SCHEMA_PREFIX) else "findings"

    assert code not in _codes(name, family)


def test_the_baseline_holds_the_order_of_the_accepted_methods() -> None:
    refused = _baseline(FIELD_MAPS_FILE)["genericrestapi/not-a-method"]

    assert refused["error"] == "UnknownCredentialMethodError"
    assert refused["message"].endswith("token, x-auth-token, api-key, key, basic, none")
