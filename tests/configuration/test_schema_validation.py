"""Destination schema validation — the explicit opt-in checks outside the declared-content core.

Everything here exercises :mod:`infrahub_sync.configuration.schema_validation` and the
accessor seam on :mod:`infrahub_sync.configuration.capabilities`. Schema snapshots are
injected through the seam; no test contacts a live server (the live-read exercise is the
opt-in integration test). The declared-content core and its frozen tests stay untouched —
this module carries the schema-path mirror of the core's exact-set and reachability tests.
"""

from __future__ import annotations

import ast
import copy
import json
import re
from collections.abc import ItemsView, Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pydantic
import pytest
from infrahub_sdk import exceptions as sdk_exceptions

import infrahub_sync
from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.adapter_files.libraries import PURE_PLATFORM, PURE_PYTHON_TAG
from infrahub_sync.configuration import capabilities as capabilities_module
from infrahub_sync.configuration import schema_validation
from infrahub_sync.configuration.capabilities import (
    PACKAGED_DECLARATIONS,
    AdapterCode,
    AdapterConfigurationCapabilities,
    DestinationAccess,
    DestinationSchemaAccessor,
    DestinationSchemaReadError,
    LineageCheck,
    get_adapter_capabilities,
)
from infrahub_sync.configuration.credentials import CredentialConfigurationError
from infrahub_sync.configuration.schema_validation import (
    DestinationSchemaOptions,
    collect_destination_schema_findings,
    resolve_declared_destination_branch,
)
from infrahub_sync.configuration.validation import collect_findings, validate_configuration_credentials
from infrahub_sync.runtime_schema import compute_consumed_schema_fingerprint, normalize_destination_schema
from tests.configuration.validation_configurations import (
    configuration_data,
    credential_configuration_data,
    sync_configuration,
)
from tests.declaration_sources import changed_declaration, packaged_with

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration
    from infrahub_sync.configuration import SyncConfiguration


# A real destination schema snapshot shape, exactly what the accessor contract returns:
# each kind's ordered identity paths, its attributes (name -> kind, optional, default,
# unique) and its relationships (name -> peer, cardinality, optional, kind).
def _attribute(
    kind: str = "Text", *, optional: bool = True, default: object = None, unique: bool = False
) -> dict[str, Any]:
    return {"kind": kind, "optional": optional, "default_value": default, "unique": unique}


def _relationship(peer: str, cardinality: str, *, optional: bool = True, kind: str = "Attribute") -> dict[str, Any]:
    return {"peer": peer, "cardinality": cardinality, "optional": optional, "kind": kind}


_SNAPSHOT: dict[str, Any] = {
    "InfraDevice": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {"name": _attribute(optional=False, unique=True), "description": _attribute()},
        "relationships": {
            "site": _relationship("LocationSite", "one"),
            "tags": _relationship("BuiltinTag", "many", kind="Generic"),
        },
    },
    "LocationSite": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {"name": _attribute(optional=False, unique=True)},
        "relationships": {},
    },
}


# A snapshot the accessor could deliver but the closed runtime domain refuses: a
# relationship cardinality outside the declared domain.
_UNSUPPORTED_SNAPSHOT: dict[str, Any] = {
    "InfraDevice": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {"name": _attribute(optional=False, unique=True)},
        "relationships": {"site": _relationship("LocationSite", "several")},
    },
}


class _SpiedAccessor:
    """An injected accessor that records every read and returns a fixed snapshot."""

    def __init__(self, snapshot: Mapping[str, Any] | None = None) -> None:
        self.snapshot = _SNAPSHOT if snapshot is None else snapshot
        self.calls: list[str | None] = []

    def __call__(self, sync_configuration_: SyncConfiguration, branch: str | None) -> Mapping[str, Any]:
        del sync_configuration_
        self.calls.append(branch)
        return self.snapshot


def _raising_accessor(reason: str) -> Callable[[SyncConfiguration, str | None], Mapping[str, Any]]:
    def read(sync_configuration_: SyncConfiguration, branch: str | None) -> Mapping[str, Any]:
        del sync_configuration_
        msg = f"schema read failed for branch {branch!r}"
        raise DestinationSchemaReadError(msg, reason=reason)

    return read


_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

# The code that Sync selects by adapter name, as it ships.
_SHIPPED_CODE = dict(capabilities_module.ADAPTER_CODE)


def _table_with_accessor(
    accessor: Callable[[SyncConfiguration, str | None], Mapping[str, Any]],
) -> dict[str, AdapterCode]:
    """Return the shipped adapter code, with ``accessor`` as the schema read of infrahub and no access read."""
    table = dict(_SHIPPED_CODE)
    table["infrahub"] = replace(
        table["infrahub"], destination_schema_accessor=accessor, destination_access_accessor=None
    )
    return table


_DESTINATION_TOKEN = "test-token"  # noqa: S105 - a test value, not a secret.


def _stored_fields(name: str) -> dict[str, str]:
    """Return the fields of the stored credential that the destination names."""
    del name
    return {"token": _DESTINATION_TOKEN}


# The destination names a stored credential, so each validation reads its fields through this.
_OPTIONS = DestinationSchemaOptions(credential_values=_stored_fields)


def _inject(
    monkeypatch: pytest.MonkeyPatch,
    table: dict[str, AdapterCode],
) -> None:
    """Replace the code that Sync selects by adapter name. A declaration is data and carries no code."""
    monkeypatch.setattr(capabilities_module, "ADAPTER_CODE", table)


def _mapping_configuration_data(
    fields: list[dict[str, Any]] | None = None,
    *,
    kind: str = "InfraDevice",
) -> dict[str, Any]:
    data = credential_configuration_data()
    data["configuration"]["schema_mapping"] = [
        {"name": kind, "mapping": "dcim.devices", "fields": [] if fields is None else fields}
    ]
    return data


def _codes_and_locations(findings: tuple[Any, ...]) -> list[tuple[str, str]]:
    return [(finding.code, finding.location) for finding in findings]


def test_schema_validation_names_a_read_only_selected_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = copy.deepcopy(_SNAPSHOT)
    snapshot["InfraDevice"]["attributes"]["name"]["read_only"] = True
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor(snapshot)))
    content = _mapping_configuration_data(fields=[{"name": "name", "mapping": "name"}])
    content["configuration"]["schema_mapping"][0]["identifiers"] = ["name"]

    findings = collect_destination_schema_findings(
        sync_configuration(content), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    ).findings

    assert any(
        finding.code == "destination-schema-mismatch" and "name__value" in finding.message for finding in findings
    )


def test_schema_validation_refuses_a_float_identifier(monkeypatch: pytest.MonkeyPatch) -> None:
    # The worker refuses to build the models of this kind (`build_runtime_models`), so the
    # configuration check names the same defect at the mapping's identifiers.
    snapshot = copy.deepcopy(_SNAPSHOT)
    snapshot["InfraDevice"]["attributes"]["position"] = _attribute("Float")
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor(snapshot)))
    content = _mapping_configuration_data(
        fields=[{"name": "name", "mapping": "name"}, {"name": "position", "mapping": "position"}]
    )
    content["configuration"]["schema_mapping"][0]["identifiers"] = ["name", "position"]

    findings = collect_destination_schema_findings(
        sync_configuration(content), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    ).findings

    assert [(finding.code, finding.location) for finding in findings if "Float" in finding.message] == [
        ("destination-schema-mismatch", "/configuration/schema_mapping/0/identifiers")
    ]


def test_a_float_identifier_does_not_hide_a_read_only_identity_component(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = copy.deepcopy(_SNAPSHOT)
    snapshot["InfraDevice"]["attributes"]["name"]["read_only"] = True
    snapshot["InfraDevice"]["attributes"]["position"] = _attribute("Float")
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor(snapshot)))
    content = _mapping_configuration_data(
        fields=[{"name": "name", "mapping": "name"}, {"name": "position", "mapping": "position"}]
    )
    content["configuration"]["schema_mapping"][0]["identifiers"] = ["name", "position"]

    findings = collect_destination_schema_findings(
        sync_configuration(content), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    ).findings

    identity_findings = [
        finding for finding in findings if finding.location == "/configuration/schema_mapping/0/identifiers"
    ]
    assert len(identity_findings) == 2
    assert any("Float" in finding.message for finding in identity_findings)
    assert any("name__value" in finding.message for finding in identity_findings)


def test_a_kind_whose_only_key_holds_a_float_cannot_be_keyed(monkeypatch: pytest.MonkeyPatch) -> None:
    # The identity must cover a whole key, and a `Float` attribute cannot be an identifier, so a
    # kind whose every key holds a `Float` attribute gets a finding whichever identifiers it selects.
    snapshot = copy.deepcopy(_SNAPSHOT)
    device = snapshot["InfraDevice"]
    device["attributes"]["name"]["unique"] = False
    device["attributes"]["position"] = _attribute("Float")
    device["human_friendly_id"] = []
    device["uniqueness_constraints"] = [["name__value", "position__value"]]
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor(snapshot)))

    for identifiers in (["name"], ["name", "position"]):
        content = _mapping_configuration_data(
            fields=[{"name": "name", "mapping": "name"}, {"name": "position", "mapping": "position"}]
        )
        content["configuration"]["schema_mapping"][0]["identifiers"] = identifiers

        findings = collect_destination_schema_findings(
            sync_configuration(content), _OPTIONS, declarations=PACKAGED_DECLARATIONS
        ).findings

        assert _codes_and_locations(findings) == [
            ("destination-schema-mismatch", "/configuration/schema_mapping/0/identifiers")
        ]


def test_schema_validation_accepts_a_mapped_float_attribute(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = copy.deepcopy(_SNAPSHOT)
    snapshot["InfraDevice"]["attributes"]["position"] = _attribute("Float")
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor(snapshot)))
    content = _mapping_configuration_data(
        fields=[{"name": "name", "mapping": "name"}, {"name": "position", "mapping": "position"}]
    )

    validation = collect_destination_schema_findings(
        sync_configuration(content), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    )

    assert validation.findings == ()
    assert validation.schema_fingerprint is not None


def test_schema_validation_refuses_a_kind_with_no_selected_or_declared_key(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = copy.deepcopy(_SNAPSHOT)
    snapshot["InfraDevice"]["human_friendly_id"] = []
    snapshot["InfraDevice"]["uniqueness_constraints"] = []
    snapshot["InfraDevice"]["attributes"]["name"]["unique"] = False
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor(snapshot)))
    content = _mapping_configuration_data(fields=[{"name": "name", "mapping": "name"}])

    findings = collect_destination_schema_findings(
        sync_configuration(content), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    ).findings

    assert any(
        finding.code == "destination-schema-mismatch" and "no declared destination key" in finding.message
        for finding in findings
    )


# --- The accessor seam (registration-time invariant) ---------------------------------


# Schema validation without an accessor is accepted since spec 036 (FR-006): see
# `tests/configuration/test_destination_capabilities.py`.


def _installed_destination() -> AdapterFileDeclaration:
    """The declaration of the test destination `peeringmanager`, which declares the schema read."""
    document = json.loads((_FIXTURES / "declarations" / "peeringmanager-destination.json").read_bytes())
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return parse_declaration(json.dumps(document).encode())


def test_a_destination_that_declares_the_read_without_an_accessor_here_is_not_read() -> None:
    # Spec 036, T007 (FR-022 fallback): no process of the Sync API holds the schema read of a
    # destination outside Sync, so the check says why it did not read, and adds no error.
    declarations = packaged_with(_installed_destination())
    data = credential_configuration_data()
    data["configuration"]["destination"]["name"] = "peeringmanager"

    result = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=declarations)

    assert result.schema_read is False
    assert result.read_failure_reason is None
    assert result.not_read_reason == "worker"
    assert result.schema_fingerprint is None
    assert [finding for finding in result.findings if finding.severity == "error"] == []


def test_a_destination_with_its_accessor_is_read_and_has_no_not_read_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor()))

    result = collect_destination_schema_findings(
        sync_configuration(configuration_data()), declarations=PACKAGED_DECLARATIONS
    )

    assert result.schema_read is True
    assert result.not_read_reason is None


def test_an_accessor_without_the_declaration_is_a_registration_time_error() -> None:
    with pytest.raises(ValueError, match="schema"):
        AdapterConfigurationCapabilities(
            adapter_name="accessor-without-declaration",
            roles=frozenset({"destination"}),
            destination_schema_accessor=_SpiedAccessor(),
        )


def test_the_bundled_infrahub_declaration_binds_the_live_accessor() -> None:
    capabilities = get_adapter_capabilities("infrahub", declarations=PACKAGED_DECLARATIONS)
    assert capabilities.destination_schema_validation is True
    assert capabilities.destination_schema_accessor is capabilities_module._read_infrahub_destination_schema


def test_a_read_error_requires_a_short_lowercase_reason() -> None:
    error = DestinationSchemaReadError("boom", reason="timeout")
    assert error.reason == "timeout"
    with pytest.raises(ValueError, match="reason"):
        DestinationSchemaReadError("boom", reason="Not A Word!")


# --- The interim branch-resolution helper (SYNC-79 direction) -------------------------


def test_the_declared_branch_setting_is_resolved() -> None:
    data = credential_configuration_data()
    data["configuration"]["destination"]["settings"]["branch"] = "staging"
    assert resolve_declared_destination_branch(sync_configuration(data)) == "staging"


def test_an_absent_branch_setting_resolves_to_main() -> None:
    assert resolve_declared_destination_branch(sync_configuration(credential_configuration_data())) == "main"


def test_a_non_string_branch_setting_resolves_to_main() -> None:
    data = credential_configuration_data()
    data["configuration"]["destination"]["settings"]["branch"] = 5
    assert resolve_declared_destination_branch(sync_configuration(data)) == "main"


def test_the_ambient_environment_is_never_read_for_the_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    # The helper reads the declared setting only — never the environment (SYNC-79).
    monkeypatch.setenv("INFRAHUB_BRANCH", "ambient-branch")
    monkeypatch.setenv("INFRAHUB_DEFAULT_BRANCH", "ambient-branch")
    assert resolve_declared_destination_branch(sync_configuration(credential_configuration_data())) == "main"


def test_the_schema_read_consumes_the_resolved_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    accessor = _SpiedAccessor()
    _inject(monkeypatch, _table_with_accessor(accessor))
    data = credential_configuration_data()
    data["configuration"]["destination"]["settings"]["branch"] = "staging"

    collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS)

    assert accessor.calls == ["staging"]


def test_schema_client_ignores_ambient_git_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    """The schema accessor's SDK default agrees with its explicit schema argument."""
    from infrahub_sdk import Config

    monkeypatch.setenv("INFRAHUB_DEFAULT_BRANCH", "ambient")
    monkeypatch.setenv("INFRAHUB_DEFAULT_BRANCH_FROM_GIT", "true")
    monkeypatch.setenv("INFRAHUB_ADDRESS", "invalid-ambient-address")
    content = credential_configuration_data()
    with capabilities_module.destination_token(_DESTINATION_TOKEN):
        _, settings = capabilities_module._resolved_client_settings(sync_configuration(content), "review")

    config = Config(**settings)
    assert config.default_branch_from_git is False
    assert config.default_infrahub_branch == "review"


def test_schema_client_never_takes_authority_from_the_worker_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """A sync configuration declaring no token or TLS setting gets neither from ``INFRAHUB_*`` variables."""
    from infrahub_sdk import Config

    monkeypatch.setenv("INFRAHUB_API_TOKEN", "ambient-token")
    monkeypatch.setenv("INFRAHUB_USERNAME", "ambient-user")
    monkeypatch.setenv("INFRAHUB_PASSWORD", "ambient-password")
    monkeypatch.setenv("INFRAHUB_TLS_INSECURE", "true")
    monkeypatch.setenv("INFRAHUB_ADDRESS", "https://ambient-infrahub.example")
    content = credential_configuration_data()
    del content["configuration"]["destination"]["credential"]
    url, settings = capabilities_module._resolved_client_settings(sync_configuration(content), "main")

    config = Config(**settings)
    assert config.address == url
    assert config.api_token is None
    assert config.username is None
    assert config.password is None
    assert config.tls_insecure is False


# --- AR3: the four error fixtures against an injected snapshot ------------------------


def test_an_unknown_kind_is_an_error_finding(monkeypatch: pytest.MonkeyPatch) -> None:
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor()))
    # The bogus field under the unknown kind is judged nowhere deeper: the kind made the
    # subtree unevaluable, so exactly one finding names the defect (the OES-15 rule).
    data = _mapping_configuration_data([{"name": "bogus"}], kind="NopeKind")

    result = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS)

    assert _codes_and_locations(result.findings) == [
        ("destination-schema-mismatch", "/configuration/schema_mapping/0/name")
    ]


def test_an_unknown_field_is_an_error_finding(monkeypatch: pytest.MonkeyPatch) -> None:
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor()))
    data = _mapping_configuration_data([{"name": "serial_number", "mapping": "serial"}])

    result = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS)

    assert _codes_and_locations(result.findings) == [
        ("destination-schema-mismatch", "/configuration/schema_mapping/0/fields/0/name"),
        ("destination-schema-mismatch", "/configuration/schema_mapping/0/identifiers"),
    ]


def test_a_reference_on_an_attribute_is_a_wrong_type_error_finding(monkeypatch: pytest.MonkeyPatch) -> None:
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor()))
    # `name` is an attribute of InfraDevice; a reference can only bind a relationship.
    data = _mapping_configuration_data([{"name": "name", "mapping": "name", "reference": "LocationSite"}])

    result = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS)

    assert _codes_and_locations(result.findings) == [
        ("destination-schema-mismatch", "/configuration/schema_mapping/0/fields/0/reference")
    ]


@pytest.mark.parametrize(
    ("field", "location"),
    [
        pytest.param(
            {"name": "site", "static": ["a", "b"]},
            "/configuration/schema_mapping/0/fields/0/static",
            id="list-static-on-cardinality-one",
        ),
        pytest.param(
            {"name": "tags", "static": "a"},
            "/configuration/schema_mapping/0/fields/0/static",
            id="scalar-static-on-cardinality-many",
        ),
    ],
)
def test_a_wrong_relationship_cardinality_is_an_error_finding(
    monkeypatch: pytest.MonkeyPatch, field: dict[str, Any], location: str
) -> None:
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor()))

    result = collect_destination_schema_findings(
        sync_configuration(_mapping_configuration_data([field])), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    )

    assert _codes_and_locations(result.findings) == [
        ("destination-schema-mismatch", location),
        ("destination-schema-mismatch", "/configuration/schema_mapping/0/identifiers"),
    ]


def test_a_conforming_mapping_yields_no_findings_and_a_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor()))
    data = _mapping_configuration_data(
        [
            {"name": "name", "mapping": "name"},
            {"name": "site", "mapping": "site.name", "reference": "LocationSite"},
            {"name": "tags", "static": ["managed"]},
        ]
    )
    parsed = sync_configuration(data)

    result = collect_destination_schema_findings(parsed, _OPTIONS, declarations=PACKAGED_DECLARATIONS)

    assert result.findings == ()
    assert result.schema_fingerprint == compute_consumed_schema_fingerprint(
        configuration=parsed.configuration, snapshot=normalize_destination_schema(_SNAPSHOT)
    )


# --- AR2: capability gating -----------------------------------------------------------


def test_an_explicit_request_against_a_non_declaring_destination_is_an_error_finding() -> None:
    # peeringmanager is a real destination that does not declare schema validation, and it
    # declares no write operation, so the shipped infrahub_to_peering-manager
    # shape — creates requested, none declared — reports both defects (AR5 fixture).
    data = credential_configuration_data()
    data["configuration"]["destination"]["name"] = "peeringmanager"

    result = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS)

    assert _codes_and_locations(result.findings) == [
        ("destination-schema-validation-unsupported", "/configuration/destination"),
        ("unsupported-destination-write", "/configuration/destination"),
    ]
    assert result.schema_fingerprint is None
    assert result.schema_read is False


def test_an_update_only_request_against_peeringmanager_is_refused_as_an_unsupported_write() -> None:
    # SKIP_UNMATCHED_SRC removes create, and delete is never requested under the supported
    # live-sync profile even though SKIP_UNMATCHED_DST is not configured (SYNC-78).
    data = credential_configuration_data()
    data["configuration"]["destination"]["name"] = "peeringmanager"
    data["configuration"]["diffsync_flags"] = ["SKIP_UNMATCHED_SRC"]

    result = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS)

    assert [finding.code for finding in result.findings] == [
        "destination-schema-validation-unsupported",
        "unsupported-destination-write",
    ]


def test_an_unknown_destination_adapter_adds_no_schema_findings() -> None:
    # The core already reports missing-adapter for the destination and keeps judging
    # everything independent of it; the schema checks add nothing on the unevaluable subtree.
    data = credential_configuration_data()
    data["configuration"]["destination"]["name"] = "doesnotexist"
    data["configuration"]["source"]["settings"]["bogus_source"] = "x"
    parsed = sync_configuration(data)

    result = collect_destination_schema_findings(parsed, _OPTIONS, declarations=PACKAGED_DECLARATIONS)
    core = collect_findings(parsed, declarations=PACKAGED_DECLARATIONS)

    assert result.findings == ()
    assert result.schema_fingerprint is None
    assert result.schema_read is False
    assert ("missing-adapter", "/configuration/destination") in _codes_and_locations(core)
    assert ("undeclared-setting", "/configuration/source/settings/bogus_source") in _codes_and_locations(core)


# --- AR9: a failed schema read is a typed error finding -------------------------------


@pytest.mark.parametrize("reason", ["timeout", "unauthorized", "unreachable", "rejected"])
def test_a_failed_schema_read_is_an_error_finding_not_a_raise(monkeypatch: pytest.MonkeyPatch, reason: str) -> None:
    _inject(monkeypatch, _table_with_accessor(_raising_accessor(reason)))

    result = collect_destination_schema_findings(
        sync_configuration(credential_configuration_data()), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    )

    assert _codes_and_locations(result.findings) == [("destination-schema-read-failed", "/configuration/destination")]
    assert reason in result.findings[0].message
    assert result.schema_fingerprint is None


@pytest.mark.parametrize(
    "reason",
    ["timeout", "unreachable", "unauthorized", "forbidden", "nobranch", "rejected", "unconfigured", "credentials"],
)
def test_a_failed_schema_read_returns_its_reason(monkeypatch: pytest.MonkeyPatch, reason: str) -> None:
    _inject(monkeypatch, _table_with_accessor(_raising_accessor(reason)))

    result = collect_destination_schema_findings(
        sync_configuration(configuration_data()), declarations=PACKAGED_DECLARATIONS
    )

    assert result.read_failure_reason == reason
    assert result.schema_read is False
    assert [finding.code for finding in result.findings] == ["destination-schema-read-failed"]


def test_a_failed_access_read_returns_its_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    """The schema was read and fingerprinted, but `schema_read` covers the access read too."""

    def failing_access(sync_configuration_: SyncConfiguration, branch: str) -> DestinationAccess:
        del sync_configuration_
        msg = f"access read failed for branch {branch!r}"
        raise DestinationSchemaReadError(msg, reason="forbidden")

    table = _table_with_accessor(_SpiedAccessor())
    table["infrahub"] = replace(table["infrahub"], destination_access_accessor=failing_access)
    _inject(monkeypatch, table)

    result = collect_destination_schema_findings(
        sync_configuration(configuration_data()), declarations=PACKAGED_DECLARATIONS
    )

    assert result.read_failure_reason == "forbidden"
    assert result.schema_read is False
    assert result.schema_fingerprint is not None
    assert "destination-schema-read-failed" in [finding.code for finding in result.findings]


def test_a_successful_read_returns_no_read_failure_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor()))

    result = collect_destination_schema_findings(
        sync_configuration(configuration_data()), declarations=PACKAGED_DECLARATIONS
    )

    assert result.read_failure_reason is None
    assert result.schema_read is True


def test_a_failed_schema_read_does_not_suppress_the_write_operations_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # An update-only destination that also declares schema validation, whose read fails:
    # the two checks are independent, so both report (the accumulating contract).
    table = dict(_SHIPPED_CODE)
    table["peeringmanager"] = AdapterCode(destination_schema_accessor=_raising_accessor("timeout"))
    _inject(monkeypatch, table)
    data = credential_configuration_data()
    data["configuration"]["destination"]["name"] = "peeringmanager"

    result = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS)

    assert _codes_and_locations(result.findings) == [
        ("destination-schema-read-failed", "/configuration/destination"),
        ("unsupported-destination-write", "/configuration/destination"),
    ]


# --- AR6: determinism and ordering -----------------------------------------------------


def test_the_same_configuration_and_snapshot_produce_byte_identical_findings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor()))
    data = _mapping_configuration_data([{"name": "bogus"}, {"name": "also_bogus"}])

    first = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS)
    second = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS)

    assert first.findings == second.findings
    assert first.schema_fingerprint == second.schema_fingerprint


def test_schema_findings_arrive_in_the_stable_sort_order(monkeypatch: pytest.MonkeyPatch) -> None:
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor()))
    data = credential_configuration_data()
    data["configuration"]["schema_mapping"] = [
        {"name": "InfraDevice", "mapping": "dcim.devices", "fields": [{"name": "bogus"}]},
        {"name": "NopeKind", "mapping": "dcim.nope"},
    ]

    result = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS)

    assert _codes_and_locations(result.findings) == [
        ("destination-schema-mismatch", "/configuration/schema_mapping/0/fields/0/name"),
        ("destination-schema-mismatch", "/configuration/schema_mapping/0/identifiers"),
        ("destination-schema-mismatch", "/configuration/schema_mapping/1/name"),
    ]


# --- AR4 (retained): the wrapper path never performs a schema read ---------------------


def test_the_wrapper_and_the_core_never_call_a_schema_accessor(monkeypatch: pytest.MonkeyPatch) -> None:
    accessor = _SpiedAccessor()
    table = _table_with_accessor(accessor)
    _inject(monkeypatch, table)
    defective = credential_configuration_data()
    defective["configuration"]["destination"]["settings"]["bogus_dest"] = "x"

    assert (
        validate_configuration_credentials(
            sync_configuration(credential_configuration_data()), declarations=PACKAGED_DECLARATIONS
        )
        is None
    )
    with pytest.raises(CredentialConfigurationError, match="bogus_dest"):
        validate_configuration_credentials(sync_configuration(defective), declarations=PACKAGED_DECLARATIONS)
    collect_findings(sync_configuration(defective), declarations=PACKAGED_DECLARATIONS)

    assert accessor.calls == []


# --- AR8: the schema module's own exact-set and reachability tests ---------------------


FROZEN_SCHEMA_CODES = frozenset(
    {
        # The destination-schema-mismatch family: declared mappings judged against the
        # snapshot, and the capability gate for a destination that cannot be judged at all.
        "destination-schema-mismatch",
        "destination-schema-validation-unsupported",
        # The unsupported-destination-write family.
        "unsupported-destination-write",
        # AR9's schema-read-failure family.
        "destination-schema-read-failed",
        # The closed-domain family: a snapshot the shared runtime domain refuses.
        "destination-schema-unsupported-semantics",
        # Spec 007 FR-034: a literal Dropdown value outside the attribute's choices.
        "destination-dropdown-value-not-in-choices",
        # Spec 007 FR-036: the destination-access family.
        "destination-permission-missing",
        "destination-lineage-node-not-found",
        "destination-lineage-node-ambiguous",
    }
)


def _access_accessor(sync_configuration_: SyncConfiguration, branch: str) -> DestinationAccess:
    """An access read in which the account lacks one write permission and each lineage check fails once."""
    del sync_configuration_
    return DestinationAccess(
        branch=branch,
        missing_by_kind={"InfraDevice": ("object:Infra:Device:create",)},
        lineage=(
            LineageCheck(
                setting="owner",
                kind="CoreAccountGroup",
                name="team",
                outcome="permission_missing",
                missing=("object:Core:AccountGroup:view",),
            ),
            LineageCheck(setting="source", kind="CoreAccount", name="netbox", outcome="not_found"),
            LineageCheck(setting="source", kind="CoreAccount", name="netbox", outcome="ambiguous"),
        ),
    )


def _declared_codes(tree: ast.AST) -> set[str]:
    declared: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        names = [target.id for target in node.targets if isinstance(target, ast.Name)]
        if any(name.startswith("_CODE_") for name in names) and isinstance(node.value, ast.Constant):
            declared.add(str(node.value.value))
    return declared


_KEBAB_LITERAL = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)+$")


def _kebab_literals(tree: ast.AST) -> set[str]:
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and _KEBAB_LITERAL.fullmatch(node.value) is not None
    }


def test_the_schema_module_can_emit_exactly_the_frozen_schema_code_enumeration() -> None:
    # The schema-path mirror of the core's exact-set test: collected from the implementation,
    # not restated, and extended only by new enumerated surface — never by loosening this.
    tree = ast.parse(Path(schema_validation.__file__).read_text(encoding="utf-8"))

    assert _declared_codes(tree) == FROZEN_SCHEMA_CODES
    assert _kebab_literals(tree) == FROZEN_SCHEMA_CODES


def test_every_frozen_schema_code_is_reachable_and_nothing_else_is_emitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reached: set[str] = set()
    severities: set[str] = set()

    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor()))
    for finding in collect_destination_schema_findings(
        sync_configuration(_mapping_configuration_data(kind="NopeKind")), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    ).findings:
        reached.add(finding.code)
        severities.add(finding.severity)
    _inject(monkeypatch, _table_with_accessor(_raising_accessor("timeout")))
    for finding in collect_destination_schema_findings(
        sync_configuration(credential_configuration_data()), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    ).findings:
        reached.add(finding.code)
        severities.add(finding.severity)
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor(_UNSUPPORTED_SNAPSHOT)))
    for finding in collect_destination_schema_findings(
        sync_configuration(credential_configuration_data()), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    ).findings:
        reached.add(finding.code)
        severities.add(finding.severity)
    # Spec 007: a Dropdown literal outside its choices, and an access read that finds gaps.
    table = _table_with_accessor(_SpiedAccessor(_dropdown_snapshot(["active"])))
    table["infrahub"] = replace(table["infrahub"], destination_access_accessor=_access_accessor)
    _inject(monkeypatch, table)
    dropdown = _mapping_configuration_data(
        [{"name": "name", "mapping": "name"}, {"name": "status", "static": "retired"}]
    )
    for finding in collect_destination_schema_findings(
        sync_configuration(dropdown), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    ).findings:
        reached.add(finding.code)
        severities.add(finding.severity)
    _inject(monkeypatch, dict(_SHIPPED_CODE))
    non_declaring = credential_configuration_data()
    non_declaring["configuration"]["destination"]["name"] = "peeringmanager"
    for finding in collect_destination_schema_findings(
        sync_configuration(non_declaring), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    ).findings:
        reached.add(finding.code)
        severities.add(finding.severity)

    assert reached == FROZEN_SCHEMA_CODES
    assert severities == {"error"}


# --- Correction round 1 (F1): the live accessor's classification arms, mocked client ----


# The real live accessor, with an update-only write declaration.
#
# Update-only makes the write-operations check report (creates are requested by
# default), so every read-failure test also witnesses that an independent check
# still reports alongside the typed finding.
_UPDATE_ONLY = packaged_with(changed_declaration("infrahub", destination_write_operations=("update",)))


class _FakeSchemaEndpoint:
    def __init__(self, exception: Exception) -> None:
        self._exception = exception

    def all(self, branch: str) -> None:
        del branch
        raise self._exception


class _FakeClient:
    def __init__(self, exception: Exception) -> None:
        self.schema = _FakeSchemaEndpoint(exception)


def _mock_schema_read_failure(monkeypatch: pytest.MonkeyPatch, exception: Exception) -> None:
    # The validation reads the token of the destination's stored credential through `_OPTIONS`;
    # without it, the credentials arm reports before the mocked client is ever constructed.

    def _fake_client(address: str, config: object) -> _FakeClient:
        del address, config
        return _FakeClient(exception)

    monkeypatch.setattr("infrahub_sdk.InfrahubClientSync", _fake_client)


def _read_failure_and_write_findings(reason: str, options: DestinationSchemaOptions | None = _OPTIONS) -> None:
    result = collect_destination_schema_findings(
        sync_configuration(credential_configuration_data()), options, declarations=_UPDATE_ONLY
    )

    assert _codes_and_locations(result.findings) == [
        ("destination-schema-read-failed", "/configuration/destination"),
        ("unsupported-destination-write", "/configuration/destination"),
    ]
    assert reason in result.findings[0].message
    assert result.schema_fingerprint is None


def _http_status_error(status_code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "http://localhost:8000")
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError("refused", request=request, response=response)


@pytest.mark.parametrize(
    ("exception", "reason"),
    [
        pytest.param(httpx.TimeoutException("timed out"), "timeout", id="httpx-timeout"),
        pytest.param(
            sdk_exceptions.ServerNotResponsiveError(url="http://localhost:8000"),
            "timeout",
            id="sdk-not-responsive",
        ),
        pytest.param(sdk_exceptions.AuthenticationError("denied"), "unauthorized", id="sdk-authentication"),
        pytest.param(_http_status_error(401), "unauthorized", id="http-status-401"),
        # A 403 is a missing permission, never a refused token.
        pytest.param(_http_status_error(403), "forbidden", id="http-status-403"),
        pytest.param(_http_status_error(500), "unreachable", id="http-status-500"),
        pytest.param(httpx.ConnectError("refused"), "unreachable", id="httpx-transport"),
        pytest.param(
            sdk_exceptions.ServerNotReachableError(address="http://localhost:8000"),
            "unreachable",
            id="sdk-not-reachable",
        ),
        pytest.param(
            sdk_exceptions.GraphQLError(errors=[{"message": "boom"}]),
            "rejected",
            id="sdk-error-graphql",
        ),
    ],
)
def test_every_live_accessor_classification_arm_lands_as_a_typed_finding(
    monkeypatch: pytest.MonkeyPatch, exception: Exception, reason: str
) -> None:
    _mock_schema_read_failure(monkeypatch, exception)

    _read_failure_and_write_findings(reason)


def test_a_schema_read_without_permission_quotes_the_missing_permission(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 403 on the schema read is recorded as a missing permission and names the permission."""
    request = httpx.Request("GET", "http://localhost:8000/api/schema", headers={"X-INFRAHUB-KEY": "test-token"})
    response = httpx.Response(
        403,
        json={"errors": [{"message": "You do not have the following permission: global:manage_schema:allow_all"}]},
        request=request,
    )
    _mock_schema_read_failure(monkeypatch, httpx.HTTPStatusError("refused", request=request, response=response))

    result = collect_destination_schema_findings(
        sync_configuration(credential_configuration_data()), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    )

    message = result.findings[0].message
    assert "forbidden" in message
    assert "`global:manage_schema:allow_all`" in message
    assert "unauthorized" not in message
    assert "test-token" not in message


def test_a_missing_branch_lands_as_a_typed_finding_not_a_boundary_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The review F1 reproduction: a typo'd declared branch makes the SDK raise
    # BranchNotFoundError, which escaped the accessor untyped and surfaced as the
    # generic service-boundary refusal.
    _mock_schema_read_failure(monkeypatch, sdk_exceptions.BranchNotFoundError("no-such-branch"))

    _read_failure_and_write_findings("nobranch")


def _live_accessor() -> DestinationSchemaAccessor:
    accessor = _SHIPPED_CODE["infrahub"].destination_schema_accessor
    assert accessor is not None
    return accessor


def test_the_accessor_classifies_a_missing_branch_as_nobranch(monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-002: the SDK's BranchNotFoundError is a missing branch, not a generic rejection."""
    _mock_schema_read_failure(monkeypatch, sdk_exceptions.BranchNotFoundError("demo-test"))

    with pytest.raises(DestinationSchemaReadError) as caught, capabilities_module.destination_token(_DESTINATION_TOKEN):
        _live_accessor()(sync_configuration(credential_configuration_data()), "demo-test")

    assert caught.value.reason == "nobranch"
    assert caught.value.detail is None


def test_an_http_400_on_the_schema_endpoint_reads_as_a_missing_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Critique E9: the installed SDK turns any HTTP 400 on `/api/schema` into BranchNotFoundError.

    The real client runs here; only its HTTP requester is replaced. Infrahub answers 400 on that
    endpoint for an unknown branch (its own BranchNotFoundError). If the SDK changes that mapping,
    this test fails and the classification must be revisited.
    """
    import infrahub_sdk  # pylint: disable=import-outside-toplevel

    real_client = infrahub_sdk.InfrahubClientSync
    requested: list[str] = []

    def _answer_400(
        url: str, method: object, headers: object, timeout: object, payload: object = None
    ) -> httpx.Response:
        del method, headers, timeout, payload
        requested.append(url)
        return httpx.Response(400, json={"errors": [{"message": "Branch: demo-test not found."}]})

    def _client_with_400(address: str, config: infrahub_sdk.Config) -> infrahub_sdk.InfrahubClientSync:
        return real_client(address=address, config=config.model_copy(update={"sync_requester": _answer_400}))

    monkeypatch.setattr("infrahub_sdk.InfrahubClientSync", _client_with_400)

    with pytest.raises(DestinationSchemaReadError) as caught, capabilities_module.destination_token(_DESTINATION_TOKEN):
        _live_accessor()(sync_configuration(credential_configuration_data()), "demo-test")

    assert caught.value.reason == "nobranch"
    assert len(requested) == 1
    assert "/api/schema?branch=demo-test" in requested[0]


def _pydantic_validation_error() -> pydantic.ValidationError:
    try:
        pydantic.TypeAdapter(int).validate_python("not-a-number")
    except pydantic.ValidationError as exc:
        return exc
    raise AssertionError


@pytest.mark.parametrize(
    "exception",
    [
        pytest.param(ValueError("bad declared value"), id="value-error"),
        pytest.param(_pydantic_validation_error(), id="pydantic-validation-error"),
    ],
)
def test_an_unusable_declared_client_configuration_lands_as_a_typed_finding(
    monkeypatch: pytest.MonkeyPatch, exception: Exception
) -> None:
    def _refusing_config(**kwargs: object) -> object:
        del kwargs
        raise exception

    monkeypatch.setattr("infrahub_sdk.Config", _refusing_config)

    _read_failure_and_write_findings("unconfigured")


def test_an_unresolvable_declared_token_lands_as_a_typed_finding() -> None:
    # The destination names a stored credential, and this validation has no way to read it.
    _read_failure_and_write_findings("credentials", options=None)


def test_a_missing_declared_url_lands_as_a_typed_finding() -> None:
    data = credential_configuration_data()
    del data["configuration"]["destination"]["settings"]["url"]

    result = collect_destination_schema_findings(sync_configuration(data), _OPTIONS, declarations=_UPDATE_ONLY)

    assert _codes_and_locations(result.findings) == [
        ("destination-schema-read-failed", "/configuration/destination"),
        ("unsupported-destination-write", "/configuration/destination"),
    ]
    assert "unconfigured" in result.findings[0].message
    assert result.schema_fingerprint is None


# --- Pre-PR correction F3: a malformed schema response is a typed read failure ----------


class _ReturningSchemaEndpoint:
    def __init__(self, response: object) -> None:
        self._response = response

    def all(self, branch: str) -> object:
        del branch
        return self._response


class _ReturningClient:
    def __init__(self, response: object) -> None:
        self.schema = _ReturningSchemaEndpoint(response)


def _mock_schema_read_response(monkeypatch: pytest.MonkeyPatch, response: object) -> None:
    def _fake_client(address: str, config: object) -> _ReturningClient:
        del address, config
        return _ReturningClient(response)

    monkeypatch.setattr("infrahub_sdk.InfrahubClientSync", _fake_client)


class _MalformedNode:
    """A node whose attributes are plain dicts rather than SDK attribute objects."""

    attributes = ({"name": "hostname", "kind": "Text"},)
    relationships = ()


@pytest.mark.parametrize(
    "response",
    [
        # A read the client call accepted but that cannot be normalized into a snapshot.
        # Before normalization moved inside the typed boundary, each escaped the accessor
        # as an untyped AttributeError/TypeError the service boundary could only report
        # as ConfigsInternalError.
        pytest.param(None, id="none-root"),
        pytest.param(["InfraDevice"], id="wrong-type-root"),
        pytest.param({"InfraDevice": _MalformedNode()}, id="malformed-member"),
    ],
)
def test_a_malformed_schema_response_lands_as_a_typed_finding(
    monkeypatch: pytest.MonkeyPatch, response: object
) -> None:
    _mock_schema_read_response(monkeypatch, response)

    _read_failure_and_write_findings("rejected")


# --- Property closure P3: schema normalization is one total typed boundary --------------


class _RaisingItemsSchema(Mapping):
    """A real ``Mapping`` whose ``items()`` raises an arbitrary ordinary exception."""

    def __getitem__(self, key: str) -> object:
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return 0

    def items(self) -> ItemsView[str, object]:  # noqa: PLR6301 - protocol hook, self unused by design
        msg = "items() exploded: third-party secret text"
        raise RuntimeError(msg)


class _RaisingIterationSchema(Mapping):
    """A real ``Mapping`` whose iteration raises once ``items()`` is consumed."""

    def __getitem__(self, key: str) -> object:
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        msg = "iteration exploded"
        raise RuntimeError(msg)

    def __len__(self) -> int:
        return 0


class _RaisingAttributesNode:
    """A member node whose ``attributes`` property raises a non-AttributeError."""

    relationships: tuple[object, ...] = ()

    @property
    def attributes(self) -> tuple[object, ...]:
        msg = "attributes exploded"
        raise RuntimeError(msg)


class _NonStringShapeNode:
    """A member node the SDK contract does not promise: a non-string attribute kind."""

    class _Attribute:
        name = "hostname"
        kind = 123

    attributes = (_Attribute(),)
    relationships: tuple[object, ...] = ()


@pytest.mark.parametrize(
    "response",
    [
        # Every schema-read normalization failure is the same typed finding. Before the
        # whole normalization ran inside one boundary, only enumerated exception types
        # were classified: a RuntimeError from items(), from member iteration, or from a
        # raising attribute property escaped validate() as ConfigsInternalError.
        pytest.param(_RaisingItemsSchema(), id="raising-items"),
        pytest.param(_RaisingIterationSchema(), id="raising-iteration"),
        pytest.param({"InfraDevice": _RaisingAttributesNode()}, id="raising-attribute-property"),
        pytest.param({"InfraDevice": _NonStringShapeNode()}, id="non-string-member-shape"),
        pytest.param({1: _MalformedNode()}, id="non-string-kind"),
    ],
)
def test_every_normalization_failure_lands_as_a_typed_finding(
    monkeypatch: pytest.MonkeyPatch, response: object
) -> None:
    _mock_schema_read_response(monkeypatch, response)

    _read_failure_and_write_findings("rejected")


def test_a_normalization_refusal_carries_the_fixed_message_only() -> None:
    # The rejection reads nothing from the exception — not even its type name, whose
    # read a hostile metaclass executes on — so the message is one fixed sentence.
    with pytest.raises(DestinationSchemaReadError) as caught:
        capabilities_module._normalized_schema_snapshot(_RaisingItemsSchema())

    message = str(caught.value)
    assert message == "destination returned an unusable schema response"
    assert "third-party secret text" not in message
    assert caught.value.reason == "rejected"


# --- Pre-PR correction F5: the schema-module enumeration is documented ------------------


def test_every_frozen_schema_code_is_documented_for_an_operator() -> None:
    # The schema-path mirror of the core's documentation guard: a stable identifier an
    # operator can meet - opt-in emission included - must be one they can look up.
    reference = Path(infrahub_sync.__file__).parents[1] / "docs" / "docs" / "reference" / "durable-product-records.mdx"
    documented = reference.read_text(encoding="utf-8")

    assert "### Finding codes" in documented
    assert {code for code in FROZEN_SCHEMA_CODES if f"`{code}`" not in documented} == set()


# --- F5: unsupported closed-domain semantics are a finding, not a silent null -----------


def test_a_snapshot_outside_the_closed_domain_reports_a_finding(monkeypatch: pytest.MonkeyPatch) -> None:
    # Validation and the worker share one closed domain, so a snapshot the domain refuses
    # must be visible to an operator rather than only erasing the fingerprint.
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor(_UNSUPPORTED_SNAPSHOT)))

    result = collect_destination_schema_findings(
        sync_configuration(credential_configuration_data()), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    )

    assert result.schema_fingerprint is None
    assert "destination-schema-unsupported-semantics" in {finding.code for finding in result.findings}
    assert all(finding.severity == "error" for finding in result.findings)


# --- Spec 007 FR-034 (T061): a literal Dropdown value outside the attribute's choices ----


def _dropdown_snapshot(choices: list[str] | None) -> dict[str, Any]:
    snapshot = copy.deepcopy(_SNAPSHOT)
    status = _attribute("Dropdown")
    if choices is not None:
        status["choices"] = choices
    snapshot["InfraDevice"]["attributes"]["status"] = status
    return snapshot


def _dropdown_findings(monkeypatch: pytest.MonkeyPatch, *, choices: list[str] | None, value: str) -> list[Any]:
    _inject(monkeypatch, _table_with_accessor(_SpiedAccessor(_dropdown_snapshot(choices))))
    data = _mapping_configuration_data([{"name": "name", "mapping": "name"}, {"name": "status", "static": value}])
    findings = collect_destination_schema_findings(
        sync_configuration(data), _OPTIONS, declarations=PACKAGED_DECLARATIONS
    ).findings
    assert "destination-schema-read-failed" not in {finding.code for finding in findings}
    return [finding for finding in findings if finding.code == "destination-dropdown-value-not-in-choices"]


def test_a_literal_dropdown_value_outside_the_choices_names_kind_attribute_value_and_choices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = _dropdown_findings(monkeypatch, choices=["active", "planned"], value="decommissioning")

    assert [(finding.severity, finding.location) for finding in found] == [
        ("error", "/configuration/schema_mapping/0/fields/1/static")
    ]
    for named in ("InfraDevice", "status", "decommissioning", "active", "planned"):
        assert named in found[0].message


def test_a_literal_dropdown_value_among_the_choices_gives_no_finding(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _dropdown_findings(monkeypatch, choices=["active", "planned"], value="planned") == []


def test_a_dropdown_whose_choices_the_schema_does_not_state_gives_no_finding(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _dropdown_findings(monkeypatch, choices=None, value="anything") == []
