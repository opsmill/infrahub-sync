"""Plan, apply and verify a decimal value between two tools other than Infrahub.

The destination is the test adapter `peeringmanager` of spec 036 (`tests/helpers/external_destination.py`),
whose schema snapshot here gives the autonomous system a `latitude` attribute of kind `Float`. The
source and the destination records go through the runtime models that Sync builds from that snapshot,
so each value is the one a load gives: a source "46.20" and a stored 42 are floats.

The comparison is the stand-in diff of `tests/test_potenda_plan_artifact.py`, which compares the
attributes of the two records as DiffSync does. `tests/runtime_schema/test_float_kind.py` runs the same
values through a real DiffSync diff.
"""

from __future__ import annotations

import copy
from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar

from infrahub_sync.configuration import parse_sync_configuration
from infrahub_sync.plan.reader import load_plan_artifact
from infrahub_sync.potenda import Potenda
from infrahub_sync.runtime_schema import build_runtime_model_plan
from infrahub_sync.utils import PlanApplier, stored_run_dir
from tests.helpers.external_destination import SCHEMA_SNAPSHOT, InMemoryStore, StoredNode
from tests.helpers.registered_destination import (
    peeringmanager_configuration_data,
    peeringmanager_declarations,
    peeringmanager_instance,
    registered_destination,
)
from tests.plan.ownership_fixtures import granted_ownership
from tests.plan.test_external_destination_apply import ORDER, _PlannedPeeringmanager, _verify
from tests.test_potenda_plan_artifact import _FakeAdapter, _FakeRecord, diff_between, read_operations_bytes

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync import SyncInstance
    from infrahub_sync.plan.models import PlannedOperation

RUN_ID = "20261210T120000-f10a7000"
SYSTEM = "InfraAutonomousSystem"

FLOAT_SNAPSHOT: dict[str, Any] = copy.deepcopy(SCHEMA_SNAPSHOT)
FLOAT_SNAPSHOT[SYSTEM]["attributes"]["latitude"] = {
    "kind": "Float",
    "optional": True,
    "default_value": None,
    "unique": False,
    "read_only": False,
}

# What the source reads: a decimal string, an int and a changed decimal.
SOURCE_ROWS: list[dict[str, Any]] = [
    {"asn": 64500, "name": "Example", "latitude": "46.20"},
    {"asn": 64501, "name": "Unchanged", "latitude": 42},
    {"asn": 64502, "name": "Moved", "latitude": 2.25},
]


class _FloatDestination(_PlannedPeeringmanager):
    """The spec 036 test destination, whose records go through the runtime model of their kind."""

    models: ClassVar[dict[str, Any]] = {}

    def get_all(self, kind: str) -> list[_FakeRecord]:
        model = self.models[kind]
        records = []
        for node_id, node in self.store.nodes.items():
            if node.kind != kind:
                continue
            loaded = model(**node.attributes)
            records.append(_FakeRecord(kind, loaded.get_identifiers(), loaded.get_attrs(), local_id=node_id))
        return records


def _destination_class() -> type[_FloatDestination]:
    """A destination that holds AS 64501 at latitude 42.0 and AS 64502 at latitude 2.5."""

    class _Bound(_FloatDestination):
        shared_store = InMemoryStore()
        snapshot = FLOAT_SNAPSHOT
        instances: ClassVar[list[_PlannedPeeringmanager]] = []
        models: ClassVar[dict[str, Any]] = {}

    for asn, name, latitude in [(64501, "Unchanged", 42.0), (64502, "Moved", 2.5)]:
        _Bound.shared_store.nodes[_Bound.shared_store.new_id()] = StoredNode(
            kind=SYSTEM, identity={"asn": asn}, attributes={"asn": asn, "name": name, "latitude": latitude}
        )
    return _Bound


def _instance(directory: Path, destination_class: type[_FloatDestination]) -> SyncInstance:
    """The run's configuration, which maps `latitude` and leaves the communities out."""
    data = peeringmanager_configuration_data()
    (system,) = [mapping for mapping in data["configuration"]["schema_mapping"] if mapping["name"] == SYSTEM]
    system["fields"] = [
        {"name": "asn", "mapping": "asn"},
        {"name": "name", "mapping": "name"},
        {"name": "latitude", "mapping": "latitude"},
    ]
    sync_configuration = parse_sync_configuration(data)
    instance = peeringmanager_instance(sync_configuration, directory)
    instance._runtime_models = build_runtime_model_plan(
        sync_configuration=sync_configuration,
        instance=instance,
        run_branch=None,
        scope="destination",
        declarations=peeringmanager_declarations(),
        registered_destination=registered_destination(destination_class),
    )
    instance._configuration_binding = ("cfg_" + "f" * 32, 1, sync_configuration.checksum())
    destination_class.models = dict(instance._runtime_models.destination.models)
    return instance


def _source(destination_class: type[_FloatDestination]) -> _FakeAdapter:
    model = destination_class.models[SYSTEM]
    loaded = [model(**row) for row in SOURCE_ROWS]
    return _FakeAdapter("source", [_FakeRecord(SYSTEM, row.get_identifiers(), row.get_attrs()) for row in loaded])


def _plan(directory: Path, destination_class: type[_FloatDestination]) -> tuple[SyncInstance, Path]:
    """Compare the source with what the destination holds now, and save the plan."""
    instance = _instance(directory, destination_class)
    run_dir = stored_run_dir(instance.name, RUN_ID, base_directory=directory)
    run_dir.mkdir(parents=True)
    source = _source(destination_class)
    destination = destination_class()
    potenda = Potenda(
        source=source,  # ty: ignore[invalid-argument-type]
        destination=destination,  # ty: ignore[invalid-argument-type]
        config=instance,
        top_level=list(ORDER),
        run_dir=run_dir,
        run_id=RUN_ID,
        concurrent_load=False,
    )
    potenda._side_full_extract = {"A": True, "B": True}
    diff = diff_between(
        source=source,
        destination=destination,  # ty: ignore[invalid-argument-type]
        kinds=list(ORDER),
    )
    potenda.write_plan_artifact([diff])
    return instance, run_dir


def _changes(operations: list[PlannedOperation]) -> list[tuple[str, Any, Any]]:
    return sorted((operation.action, operation.identity["asn"], operation.payload) for operation in operations)


def test_the_plan_writes_each_changed_decimal_and_leaves_an_equal_one_alone(tmp_path: Path) -> None:
    destination_class = _destination_class()

    _, run_dir = _plan(tmp_path, destination_class)

    operations = load_plan_artifact(run_dir).operations
    # AS 64501: the source's 42 is the destination's 42.0, so it holds no update.
    assert _changes(operations) == [
        ("create", 64500, {"asn": 64500, "latitude": 46.2, "name": "Example"}),
        ("update", 64502, {"asn": 64502, "latitude": 2.25, "name": "Moved"}),
    ]
    assert all(type(operation.payload["latitude"]) is float for operation in operations if operation.payload)


def test_the_same_values_give_the_same_plan_bytes_and_checksum(tmp_path: Path) -> None:
    _, first = _plan(tmp_path / "a", _destination_class())
    _, second = _plan(tmp_path / "b", _destination_class())

    assert read_operations_bytes(first) == read_operations_bytes(second)
    assert b'"latitude":46.2' in read_operations_bytes(first)
    assert load_plan_artifact(first).manifest.plan_checksum == load_plan_artifact(second).manifest.plan_checksum


def test_the_apply_writes_the_decimals_and_verify_and_a_second_plan_find_them(tmp_path: Path) -> None:
    destination_class = _destination_class()
    instance, run_dir = _plan(tmp_path / "first", destination_class)
    manifest = load_plan_artifact(run_dir).manifest

    PlanApplier.open_existing(instance, run_id=RUN_ID, base_directory=tmp_path / "first").apply_plan(
        ownership=granted_ownership(), expected_checksum=manifest.plan_checksum
    )

    store = destination_class.shared_store
    latitudes = {node.identity["asn"]: node.attributes["latitude"] for node in store.nodes.values()}
    assert latitudes == {64500: 46.2, 64501: 42.0, 64502: 2.25}
    assert set(_verify(destination_class, run_dir).values()) == {"matches"}

    # A destination that returns its decimals as `Decimal` or as strings, as a Django REST
    # Framework API can, still matches the plan.
    (created,) = store.matching(SYSTEM, {"asn": 64500})
    (moved,) = store.matching(SYSTEM, {"asn": 64502})
    store.nodes[created].attributes["latitude"] = Decimal("46.20")
    store.nodes[moved].attributes["latitude"] = "2.250"
    assert set(_verify(destination_class, run_dir).values()) == {"matches"}

    _, second_run_dir = _plan(tmp_path / "second", destination_class)
    assert load_plan_artifact(second_run_dir).operations == []


def test_a_decimal_can_be_part_of_a_uniqueness_constraint(tmp_path: Path) -> None:
    # The plan reads each key of the kind, so a decimal member of one must encode like any value.
    destination_class = _destination_class()
    snapshot = copy.deepcopy(FLOAT_SNAPSHOT)
    snapshot[SYSTEM]["uniqueness_constraints"] = [["asn__value"], ["name__value", "latitude__value"]]
    destination_class.snapshot = snapshot

    _, run_dir = _plan(tmp_path, destination_class)

    assert sorted(operation.action for operation in load_plan_artifact(run_dir).operations) == ["create", "update"]
