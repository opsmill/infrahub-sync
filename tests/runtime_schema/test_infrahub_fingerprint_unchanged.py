"""The schema fingerprint and the plan checksum of an Infrahub destination do not change (FR-015, SC-002).

Spec 036 lets Sync write to destinations other than Infrahub. A different Infrahub fingerprint or
plan checksum after that work would refuse every plan saved before the upgrade, so this module
records the values of a named list of Infrahub fixtures **before** any product change of spec 036
and compares each later computation with them.

The expected values are literals captured at commit `6f4840351` of the branch
`036-write-non-infrahub-destinations`. Computing both sides at run time would prove nothing. A case
whose value changes on purpose needs a decision recorded in the spec, not a new literal.

The fixtures, by name:

- `projection-snapshot` and `projection-generic-snapshot`: the snapshots of
  `tests/runtime_schema/test_projection.py`, with its configuration.
- `validate-configuration` and `validate-configuration-with-mapping`: the configuration of
  `tests/product_store/test_validate_destination_schema.py`, with its snapshot.
- `destination-only-peer-plan`: the `default` IP namespace case of
  `tests/plan/test_destination_only_peer.py`, a prefix whose namespace only the destination holds.
- `relationship-update-plan`: a device whose tags differ between source and destination, so the plan
  holds an update with a relationship.

The snapshots and configurations are restated here rather than imported, so a later edit to those
test modules cannot move the values this module pins. The operations are derived with the helpers
of the modules that own the comparison fakes, so they are the operations a real plan records.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.configuration import SyncConfiguration
from infrahub_sync.plan.config_version import default_config_version
from infrahub_sync.plan.derive import operations_from_diff
from infrahub_sync.plan.models import (
    DestinationBindingRecord,
    LineageAccountRecord,
    LineageNodeRecord,
    PlanLineageRecord,
)
from infrahub_sync.plan.writer import write_plan_artifact
from infrahub_sync.runtime_schema import compute_consumed_schema_fingerprint, normalize_destination_schema
from tests.plan.test_destination_only_peer import (
    BUILT_IN_NAMESPACE,
    NAMESPACE_SCHEMA,
    derive,
    namespace_config,
    prefix_element,
)
from tests.test_potenda_plan_artifact import (
    _FakeDiff,
    _FakeElement,
    build_config,
    derivation_destination,
    qualified_source,
    resolver,
)

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.plan.models import PlannedOperation

# --- The snapshots and configuration of tests/runtime_schema/test_projection.py -------------------

_PROJECTION_SNAPSHOT: dict[str, Any] = {
    "InfraDevice": {
        "human_friendly_id": ["name__value", "site__name__value"],
        "uniqueness_constraints": [["name__value", "site__name__value"]],
        "attributes": {
            "name": {"kind": "Text", "optional": False, "default_value": None, "unique": True},
            "role": {"kind": "Dropdown", "optional": True, "default_value": "leaf", "unique": False},
            "asn": {"kind": "Number", "optional": False, "default_value": None, "unique": False},
        },
        "relationships": {
            "site": {"peer": "LocationSite", "cardinality": "one", "optional": True, "kind": "Attribute"},
            "tags": {"peer": "BuiltinTag", "cardinality": "many", "optional": True, "kind": "Generic"},
            "owner": {"peer": "CoreAccount", "cardinality": "one", "optional": False, "kind": "Attribute"},
        },
    },
    "LocationSite": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {"name": {"kind": "Text", "optional": False, "default_value": None, "unique": True}},
        "relationships": {},
    },
}


def _projection_configuration() -> SyncConfig:
    return SyncConfig(
        name="fingerprint-example",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="infrahub"),
        schema_mapping=[
            SchemaMappingModel(
                name="InfraDevice",
                fields=[
                    SchemaMappingField(name="name"),
                    SchemaMappingField(name="role"),
                    SchemaMappingField(name="site"),
                ],
            )
        ],
    )


def _projection_generic_configuration() -> SyncConfig:
    """The configuration of `test_generic_projection_records_only_mapped_peers`."""
    configuration = _projection_configuration()
    configuration.schema_mapping.append(
        SchemaMappingModel(name="LocationSite", fields=[SchemaMappingField(name="name")])
    )
    configuration.schema_mapping[0].fields.append(SchemaMappingField(name="tags", reference="SharedGeneric"))
    return configuration


def _projection_generic_snapshot() -> dict[str, Any]:
    """The snapshot of `test_generic_projection_records_only_mapped_peers`."""
    snapshot = copy.deepcopy(_PROJECTION_SNAPSHOT)
    snapshot["InfraDevice"]["relationships"]["tags"]["peer"] = "SharedGeneric"
    snapshot["SharedGeneric"] = {
        "used_by": ["LocationSite", "UnmappedKind"],
        "human_friendly_id": [],
        "uniqueness_constraints": [],
        "attributes": {},
        "relationships": {},
    }
    return snapshot


# --- The configuration and snapshot of tests/product_store/test_validate_destination_schema.py ----

_VALIDATE_SNAPSHOT: dict[str, Any] = {
    "InfraDevice": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {"name": {"kind": "Text", "optional": False, "default_value": None, "unique": True}},
        "relationships": {
            "site": {"peer": "LocationSite", "cardinality": "one", "optional": True, "kind": "Attribute"}
        },
    },
}


def _validate_configuration_data() -> dict[str, Any]:
    """The sync configuration of `tests/configuration/validation_configurations.credential_configuration_data`."""
    return {
        "format_version": 1,
        "configuration": {
            "name": "from-netbox",
            "source": {
                "name": "netbox",
                "credential": "netbox-token",
                "settings": {"url": "https://demo.netbox.dev"},
            },
            "destination": {
                "name": "infrahub",
                "credential": "infrahub-token",
                "settings": {"url": "http://localhost:8000"},
            },
        },
    }


def _validate_configuration(*, mapping: bool) -> SyncConfig:
    data = _validate_configuration_data()
    if mapping:
        # `_mapping_configuration_data("InfraDevice")` of the validate test module.
        data["configuration"]["schema_mapping"] = [{"name": "InfraDevice", "mapping": "dcim.devices"}]
    return SyncConfiguration.model_validate(data).configuration


def _fingerprint(configuration: SyncConfig, snapshot: dict[str, Any]) -> str:
    return compute_consumed_schema_fingerprint(
        configuration=configuration, snapshot=normalize_destination_schema(snapshot)
    )


# --- The values captured at 6f4840351 -------------------------------------------------------------

EXPECTED_PROJECTION_FINGERPRINT = "97de4e1367b4a5675ca45a157bb21d8edd2edc4e14aab31eeee10a8f6049b897"
EXPECTED_PROJECTION_GENERIC_FINGERPRINT = "b80e3fb720abba224bdeadecce525ed5be76e66e866a24e0fd2c2b11b051935e"
EXPECTED_VALIDATE_FINGERPRINT = "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"
EXPECTED_VALIDATE_WITH_MAPPING_FINGERPRINT = "629f5b68e7106dcd1e39c29cb7b6b56be6ad9e59b717cd2d43e94abc4c175fb2"
EXPECTED_DESTINATION_ONLY_PEER_PLAN_CHECKSUM = "19cb66e288985d069ee639bfa399c51e1995fbe3434f814932f706fd5e81e2d4"
# Changed on purpose by the rename of the sync configuration (decision of 9 December 2026, no backward
# compatibility): the plan artifact names the checksum of a configuration binding
# `configuration_checksum`, not `package_checksum`. The value captured at `6f4840351` was
# 175533f42c2e515f23fb09ea053ef44b883e524881f233609de61bae50ee050a.
EXPECTED_RELATIONSHIP_UPDATE_PLAN_CHECKSUM = "b995480104f07c09e7c26d7441403e0de661e1ebda8d66082cd6e4125aaa5061"

# --- The schema fingerprints ----------------------------------------------------------------------


def test_the_projection_snapshot_fingerprint_is_unchanged() -> None:
    assert _fingerprint(_projection_configuration(), _PROJECTION_SNAPSHOT) == EXPECTED_PROJECTION_FINGERPRINT


def test_the_projection_generic_snapshot_fingerprint_is_unchanged() -> None:
    fingerprint = _fingerprint(_projection_generic_configuration(), _projection_generic_snapshot())

    assert fingerprint == EXPECTED_PROJECTION_GENERIC_FINGERPRINT


def test_the_validate_configuration_fingerprint_is_unchanged() -> None:
    assert _fingerprint(_validate_configuration(mapping=False), _VALIDATE_SNAPSHOT) == EXPECTED_VALIDATE_FINGERPRINT


def test_the_validate_configuration_with_a_mapping_fingerprint_is_unchanged() -> None:
    fingerprint = _fingerprint(_validate_configuration(mapping=True), _VALIDATE_SNAPSHOT)

    assert fingerprint == EXPECTED_VALIDATE_WITH_MAPPING_FINGERPRINT


# --- The plan checksums ---------------------------------------------------------------------------

_RUN_ID = "20260726T1804-9f3ac210"
_INFRAHUB_BINDING = DestinationBindingRecord(url="http://localhost:8000", branch="main")
_LINEAGE = PlanLineageRecord(
    import_account=LineageAccountRecord(name="sync-import", id="18d52a8a-7e7d-9bf5-3967-c51149d169db"),
    source=LineageNodeRecord(kind="CoreAccount", name="sync-import"),
    protect=False,
)
# A registered plan's configuration binding: configuration id, registry version, sync configuration checksum.
_CONFIGURATION_CHECKSUM = "5f2c9b1e7a4d3c8f5f2c9b1e7a4d3c8f5f2c9b1e7a4d3c8f5f2c9b1e7a4d3c8f"
_CONFIGURATION_BINDING = ("cfg-0001", 1, _CONFIGURATION_CHECKSUM)


def _destination_only_peer_operations() -> list[PlannedOperation]:
    operations = derive(elements=[prefix_element(BUILT_IN_NAMESPACE)], destination_schema=NAMESPACE_SCHEMA)
    (operation,) = operations
    # The case is the literal peer identity; a checksum over any other plan would pin nothing.
    assert operation.action == "create"
    assert operation.identity["ip_namespace"] == {
        "peer_kind": "IpamNamespace",
        "identity": {"name": BUILT_IN_NAMESPACE},
    }
    return operations


def _relationship_update_operations() -> list[PlannedOperation]:
    element = _FakeElement(
        kind="DcimDevice",
        name="d1__r1__hq",
        keys={"name": "d1", "rack": "r1__hq"},
        source_attrs={"model": "c9300", "tags": ["zeta", "alpha"]},
        dest_attrs={"model": "c9300", "tags": ["prod"]},
    )
    operations = operations_from_diff(
        _FakeDiff({"DcimDevice": [element]}),
        config=build_config(),
        tier_of=resolver(),
        source_adapter=qualified_source(),
        destination_adapter=derivation_destination(),
    )
    (operation,) = operations
    # The case is an update that changes a relationship and carries the destination node id.
    assert operation.action == "update"
    assert operation.destination_id is not None
    tags = next(reference for reference in operation.relationships or () if reference.field == "tags")
    assert tags.peers == [{"name": "alpha"}, {"name": "zeta"}]
    return operations


def test_the_destination_only_peer_plan_checksum_is_unchanged(tmp_path: Path) -> None:
    """A plan as the command line writes it: no configuration binding, the configuration's own version."""
    manifest = write_plan_artifact(
        run_dir=tmp_path,
        run_id=_RUN_ID,
        config_version=default_config_version(namespace_config()),
        source_snapshot=[],
        deletes_computed=True,
        operations=_destination_only_peer_operations(),
        destination_binding=_INFRAHUB_BINDING,
        lineage=_LINEAGE,
    )

    assert manifest.plan_checksum == EXPECTED_DESTINATION_ONLY_PEER_PLAN_CHECKSUM


def test_the_relationship_update_plan_checksum_is_unchanged(tmp_path: Path) -> None:
    """A plan as a Sync service run writes it: bound to a registered configuration and a schema fingerprint."""
    manifest = write_plan_artifact(
        run_dir=tmp_path,
        run_id=_RUN_ID,
        config_version=_CONFIGURATION_CHECKSUM,
        source_snapshot=[],
        deletes_computed=True,
        operations=_relationship_update_operations(),
        destination_binding=_INFRAHUB_BINDING,
        configuration_binding=_CONFIGURATION_BINDING,
        schema_fingerprint=EXPECTED_PROJECTION_FINGERPRINT,
        lineage=_LINEAGE,
    )

    assert manifest.plan_checksum == EXPECTED_RELATIONSHIP_UPDATE_PLAN_CHECKSUM
