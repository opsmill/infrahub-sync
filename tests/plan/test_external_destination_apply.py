"""Plan, apply, `verify` and resume with a destination outside Sync (spec 036, User Story 1, T014).

The destination is the test adapter `peeringmanager` of `tests/helpers/external_destination.py`,
given to the run as its run parameter `registered_destination`, which a run fills from the
destination adapter version that it loaded (spec 031, T281). It has no branches and writes to an in-memory store that every
adapter instance of one test shares, so the plan, the apply, `verify` and the resume each build
their own instance, as the stages of a run do.

The comparison is a stand-in diff (`tests/test_potenda_plan_artifact.py`): this module tests what
Sync does with the destination from the derived operations on, through `Potenda.write_plan_artifact`,
`PlanApplier` and `Potenda.apply_plan`, not how a DiffSync adapter loads it.

The scenarios, by number in spec.md:

1. the plan reads the schema through `read_destination_schema` and lists creates and updates;
2. the apply writes each operation through `apply_planned_operation` and resolves peers through
   the destination's resolver;
3. `verify` reports `matches`, then `differs` after a change, then `missing` after a removal;
4. an apply stopped after two operations resumes without writing them again;
5. the plan's destination binding holds the address and no branch;
6. a changed snapshot between plan and apply is refused as schema drift.

And FR-004: a destination class without `destination_binding` is refused before the plan is saved.
And FR-018a: a failed HTTP write is a failed operation with its partial apply record, and the run
resumes after it. An HTTP request that could not be sent escapes as a defect.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any, ClassVar

import httpx
import pytest
import requests

from infrahub_sync.plan.destination_check import reported_operations, verification_report
from infrahub_sync.plan.errors import OperationApplyFailedError, PlanVerificationError
from infrahub_sync.plan.models import DestinationBindingRecord, DestinationHeldRecord
from infrahub_sync.plan.reader import load_plan_artifact
from infrahub_sync.plan.writer import PLAN_DIR_NAME
from infrahub_sync.potenda import Potenda
from infrahub_sync.potenda.apply_progress import ApplyProgressLostError
from infrahub_sync.runtime_schema import build_runtime_model_plan
from infrahub_sync.utils import PlanApplier, stored_run_dir
from tests.helpers.external_destination import (
    ADAPTER_NAME,
    DESTINATION_URL,
    SCHEMA_SNAPSHOT,
    InMemoryPeerResolver,
    InMemoryStore,
    PeeringmanagerAdapter,
    StoredNode,
    write_error,
)
from tests.helpers.registered_destination import (
    peeringmanager_configuration,
    peeringmanager_declarations,
    peeringmanager_instance,
    registered_destination,
)
from tests.plan.ownership_fixtures import granted_ownership
from tests.test_potenda_plan_artifact import _FakeAdapter, _FakeDiff, _FakeElement, _FakeRecord

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from infrahub_sync import SyncInstance
    from infrahub_sync.configuration import SyncConfiguration
    from infrahub_sync.plan.models import PlannedOperation
    from infrahub_sync.runtime_schema import RuntimeModelPlan

RUN_ID = "20261208T120000-03600014"
ORDER = ["InfraBGPCommunity", "InfraAutonomousSystem"]
CONFIGURATION_BINDING = ("cfg_" + "a" * 32, 1)


class _PlannedPeeringmanager(PeeringmanagerAdapter):
    """The test destination as a run constructs it, recording each write and each peer it resolves.

    A run builds the destination class with the keyword arguments of a DiffSync adapter
    (`config`, `target`, `adapter`, `internal_storage_engine`) and no `branch`, since the
    destination has none. The store is the class attribute `shared_store`, so each stage's new
    instance reads and writes the same nodes. `get_all` presents the stored nodes to plan
    derivation as the loaded destination records, with their node ids as `local_id`.
    """

    shared_store: ClassVar[InMemoryStore]
    snapshot: ClassVar[Mapping[str, Any]]
    instances: ClassVar[list[_PlannedPeeringmanager]]
    # A write failure for every instance: the error `write_failure` builds is raised by the write
    # that follows `fail_after` successful writes of one instance. `None` writes every operation.
    write_failure: ClassVar[Callable[[], Exception] | None] = None
    fail_after: ClassVar[int] = 0

    def __init__(self, **kwargs: Any) -> None:  # noqa: ANN401 - the keyword arguments of a DiffSync adapter
        super().__init__(store=self.shared_store)
        self.constructed_with = dict(kwargs)
        self.written: list[str] = []
        self.resolved: list[tuple[str, str]] = []
        self.top_level: list[str] = []
        self.instances.append(self)

    @classmethod
    def read_destination_schema(cls, sync_configuration: SyncConfiguration, branch: str | None) -> Mapping[str, Any]:
        del sync_configuration
        assert branch is None
        return copy.deepcopy(dict(cls.snapshot))

    def new_peer_resolver(self) -> InMemoryPeerResolver:
        destination = self

        class _Recording(InMemoryPeerResolver):
            def resolve(self, *, peer_kind: str, identity: Mapping[str, Any], referring_operation_id: str) -> str:
                destination.resolved.append((peer_kind, referring_operation_id))
                return super().resolve(
                    peer_kind=peer_kind, identity=identity, referring_operation_id=referring_operation_id
                )

        return _Recording(self.store)

    def apply_planned_operation(self, *, operation: PlannedOperation, peers: InMemoryPeerResolver) -> str:
        failure = type(self).write_failure
        if failure is not None and len(self.written) == self.fail_after:
            raise failure()
        node_id = super().apply_planned_operation(operation=operation, peers=peers)
        self.written.append(operation.operation_id)
        return node_id

    def get_all(self, kind: str) -> list[_FakeRecord]:
        return [
            _FakeRecord(node.kind, node.identity, node.attributes, local_id=node_id)
            for node_id, node in self.store.nodes.items()
            if node.kind == kind
        ]


@pytest.fixture(name="destination_class")
def _destination_class() -> type[_PlannedPeeringmanager]:
    """A destination class over a store that holds one autonomous system, AS 64501."""

    class _Bound(_PlannedPeeringmanager):
        shared_store = InMemoryStore()
        snapshot = SCHEMA_SNAPSHOT
        instances: ClassVar[list[_PlannedPeeringmanager]] = []

    node_id = _Bound.shared_store.new_id()
    _Bound.shared_store.nodes[node_id] = StoredNode(
        kind="InfraAutonomousSystem", identity={"asn": 64501}, attributes={"asn": 64501, "name": "Old name"}
    )
    return _Bound


def _runtime_models(
    sync_configuration: SyncConfiguration, instance: SyncInstance, adapter_class: type[Any]
) -> RuntimeModelPlan:
    return build_runtime_model_plan(
        sync_configuration=sync_configuration,
        instance=instance,
        run_branch=None,
        scope="destination",
        declarations=peeringmanager_declarations(),
        registered_destination=registered_destination(adapter_class),
    )


def _instance(tmp_path: Path, adapter_class: type[Any]) -> SyncInstance:
    """The run's configuration, with the runtime models built from the destination's own schema read."""
    sync_configuration = peeringmanager_configuration()
    instance = peeringmanager_instance(sync_configuration, tmp_path)
    instance._runtime_models = _runtime_models(sync_configuration, instance, adapter_class)
    instance._configuration_binding = (*CONFIGURATION_BINDING, sync_configuration.checksum())
    return instance


def _diff() -> _FakeDiff:
    """Two new communities, a new autonomous system that refers to both, and a renamed AS 64501."""
    return _FakeDiff(
        {
            "InfraBGPCommunity": [
                _FakeElement(
                    kind="InfraBGPCommunity",
                    name="blackhole",
                    keys={"name": "blackhole"},
                    source_attrs={"value": "65535:666"},
                ),
                _FakeElement(
                    kind="InfraBGPCommunity",
                    name="graceful-shutdown",
                    keys={"name": "graceful-shutdown"},
                    source_attrs={"value": "65535:0"},
                ),
            ],
            "InfraAutonomousSystem": [
                _FakeElement(
                    kind="InfraAutonomousSystem",
                    name="64500",
                    keys={"asn": 64500},
                    source_attrs={"name": "Example", "communities": ["blackhole", "graceful-shutdown"]},
                ),
                _FakeElement(
                    kind="InfraAutonomousSystem",
                    name="64501",
                    keys={"asn": 64501},
                    source_attrs={"name": "New name"},
                    dest_attrs={"name": "Old name"},
                ),
            ],
        }
    )


def _source() -> _FakeAdapter:
    """The source store holds every record of the diff, so the references resolve and nothing is deleted."""
    return _FakeAdapter(
        "source",
        [
            _FakeRecord("InfraBGPCommunity", {"name": "blackhole"}, {"value": "65535:666"}),
            _FakeRecord("InfraBGPCommunity", {"name": "graceful-shutdown"}, {"value": "65535:0"}),
            _FakeRecord(
                "InfraAutonomousSystem",
                {"asn": 64500},
                {"name": "Example", "communities": ["blackhole", "graceful-shutdown"]},
            ),
            _FakeRecord("InfraAutonomousSystem", {"asn": 64501}, {"name": "New name"}),
        ],
    )


def _plan(
    tmp_path: Path, destination_class: type[_PlannedPeeringmanager], *, binding: bool = True
) -> tuple[SyncInstance, Path]:
    """Plan the stand-in diff against the destination; return the configuration and the run directory.

    `binding=False` plans with a destination instance that has no `destination_binding`.
    """
    instance = _instance(tmp_path, destination_class)
    run_dir = stored_run_dir(instance.name, RUN_ID, base_directory=tmp_path)
    run_dir.mkdir(parents=True)
    destination = destination_class()
    if not binding:
        del destination.destination_binding
    potenda = Potenda(
        source=_source(),  # ty: ignore[invalid-argument-type]
        destination=destination,  # ty: ignore[invalid-argument-type]
        config=instance,
        top_level=list(ORDER),
        run_dir=run_dir,
        run_id=RUN_ID,
        concurrent_load=False,
    )
    potenda._side_full_extract = {"A": True, "B": True}
    assert potenda.write_plan_artifact([_diff()]) is not None
    return instance, run_dir


def _applier(instance: SyncInstance, tmp_path: Path) -> PlanApplier:
    return PlanApplier.open_existing(instance, run_id=RUN_ID, base_directory=tmp_path)


def _verify(destination_class: type[_PlannedPeeringmanager], run_dir: Path) -> dict[str, str]:
    """The `verify` report of the saved plan, by operation kind and identity: one state for each."""
    operations = load_plan_artifact(run_dir).operations
    reported, _left_out = reported_operations(operations, range(len(operations)))
    reads = destination_class().read_planned_nodes(reported)
    return {
        f"{entry['kind']} {next(o.identity for o in reported if o.operation_id == entry['operation_id'])}": entry[
            "state"
        ]
        for entry in verification_report(reported, reads)
    }


class _StopAfter:
    """An apply progress observer whose `should_stop` turns true after `count` committed operations."""

    def __init__(self, count: int) -> None:
        self.count = count
        self.committed_positions: list[int] = []
        self.stopped_positions: list[int] = []
        self.finished_kind_positions: list[int] = []

    def committed(self, index: int, operation: PlannedOperation) -> None:
        del operation
        self.committed_positions.append(index)

    def kind_finished(self, index: int) -> None:
        self.finished_kind_positions.append(index)

    def stopped(self, index: int) -> None:
        self.stopped_positions.append(index)

    def should_stop(self) -> bool:
        return len(self.committed_positions) >= self.count


# --- Scenarios 1 and 5: the plan --------------------------------------------------------------------


def test_the_plan_lists_creates_and_updates_and_binds_the_destination_without_a_branch(
    tmp_path: Path, destination_class: type[_PlannedPeeringmanager]
) -> None:
    instance, run_dir = _plan(tmp_path, destination_class)

    loaded = load_plan_artifact(run_dir)
    actions = sorted((operation.action, operation.kind) for operation in loaded.operations)
    assert actions == [
        ("create", "InfraAutonomousSystem"),
        ("create", "InfraBGPCommunity"),
        ("create", "InfraBGPCommunity"),
        ("update", "InfraAutonomousSystem"),
    ]
    (update,) = [operation for operation in loaded.operations if operation.action == "update"]
    assert update.destination_id == "pm-1"
    assert loaded.manifest.destination_binding == DestinationBindingRecord(url=DESTINATION_URL, branch=None)
    assert instance._runtime_models is not None
    assert loaded.manifest.schema_fingerprint == instance._runtime_models.schema_fingerprint
    assert instance._runtime_models.destination.adapter_class is destination_class


def test_the_plan_lists_the_changed_fields_of_each_update_with_no_last_change(
    tmp_path: Path, destination_class: type[_PlannedPeeringmanager]
) -> None:
    """Live run 20261209T1341-0daa1070: review learns the changed fields of an update from `last_changes.jsonl`.

    A destination outside Sync reads no last changes, so each changed field gets a record whose
    author and time are not recorded, and the manifest says that no metadata was read.
    """
    _instance, run_dir = _plan(tmp_path, destination_class)

    loaded = load_plan_artifact(run_dir)
    (update,) = [operation for operation in loaded.operations if operation.action == "update"]
    assert loaded.manifest.last_changes is not None
    assert loaded.manifest.last_changes.metadata_read is False
    assert loaded.last_changes is not None
    assert [(record.operation_id, record.field, record.field_type) for record in loaded.last_changes] == [
        (update.operation_id, "name", "attribute")
    ]
    assert all(record.updated_by is None and record.updated_at is None for record in loaded.last_changes)
    # Item 7 (product owner, 2026-12-09): the value the destination held when the plan was made.
    assert [record.destination_held for record in loaded.last_changes] == [DestinationHeldRecord(value="Old name")]


# --- Scenarios 2 and 3: apply, then verify ------------------------------------------------------------


def test_the_apply_writes_each_operation_and_resolves_peers_through_the_destination(
    tmp_path: Path, destination_class: type[_PlannedPeeringmanager]
) -> None:
    instance, run_dir = _plan(tmp_path, destination_class)
    manifest = load_plan_artifact(run_dir).manifest

    applier = _applier(instance, tmp_path)
    record = applier.apply_plan(ownership=granted_ownership(), expected_checksum=manifest.plan_checksum)

    destination = applier.engine.destination
    assert isinstance(destination, destination_class)
    assert "branch" not in destination.constructed_with
    assert destination.constructed_with["target"] == "destination"
    operations = load_plan_artifact(run_dir).operations
    assert destination.written == [operation.operation_id for operation in operations]
    assert list(record.applied_operations) == destination.written
    (system_create,) = [o for o in operations if o.action == "create" and o.kind == "InfraAutonomousSystem"]
    assert destination.resolved == [
        ("InfraBGPCommunity", system_create.operation_id),
        ("InfraBGPCommunity", system_create.operation_id),
    ]
    store = destination_class.shared_store
    (system_id,) = store.matching("InfraAutonomousSystem", {"asn": 64500})
    assert store.nodes[system_id].peers["communities"] == frozenset(
        store.matching("InfraBGPCommunity", {"name": "blackhole"})
        + store.matching("InfraBGPCommunity", {"name": "graceful-shutdown"})
    )
    assert store.nodes["pm-1"].attributes["name"] == "New name"


def test_verify_reports_matches_then_differs_then_missing(
    tmp_path: Path, destination_class: type[_PlannedPeeringmanager]
) -> None:
    instance, run_dir = _plan(tmp_path, destination_class)
    manifest = load_plan_artifact(run_dir).manifest
    _applier(instance, tmp_path).apply_plan(ownership=granted_ownership(), expected_checksum=manifest.plan_checksum)

    assert set(_verify(destination_class, run_dir).values()) == {"matches"}

    store = destination_class.shared_store
    (community_id,) = store.matching("InfraBGPCommunity", {"name": "blackhole"})
    store.nodes[community_id].attributes["value"] = "65535:999"
    changed = _verify(destination_class, run_dir)
    assert changed["InfraBGPCommunity {'name': 'blackhole'}"] == "differs"

    (other_id,) = store.matching("InfraBGPCommunity", {"name": "graceful-shutdown"})
    del store.nodes[other_id]
    removed = _verify(destination_class, run_dir)
    assert removed["InfraBGPCommunity {'name': 'graceful-shutdown'}"] == "missing"


# --- Scenario 4: resume --------------------------------------------------------------------------------


def test_an_apply_stopped_after_two_operations_resumes_without_writing_them_again(
    tmp_path: Path, destination_class: type[_PlannedPeeringmanager]
) -> None:
    instance, run_dir = _plan(tmp_path, destination_class)
    manifest = load_plan_artifact(run_dir).manifest
    operations = load_plan_artifact(run_dir).operations
    observer = _StopAfter(2)

    first = _applier(instance, tmp_path)
    with pytest.raises(ApplyProgressLostError):
        first.apply_plan(ownership=granted_ownership(), expected_checksum=manifest.plan_checksum, progress=observer)
    stopped_destination = first.engine.destination
    assert isinstance(stopped_destination, _PlannedPeeringmanager)
    assert stopped_destination.written == [operation.operation_id for operation in operations[:2]]
    nodes_after_stop = len(destination_class.shared_store.nodes)

    resumed = _applier(instance, tmp_path)
    record = resumed.apply_plan(
        ownership=granted_ownership(),
        expected_checksum=manifest.plan_checksum,
        start_after=observer.committed_positions[-1],
    )

    resumed_destination = resumed.engine.destination
    assert isinstance(resumed_destination, _PlannedPeeringmanager)
    assert resumed_destination.written == [operation.operation_id for operation in operations[2:]]
    assert list(record.applied_operations) == resumed_destination.written
    created_after_stop = sum(o.action == "create" for o in operations[2:])
    assert len(destination_class.shared_store.nodes) == nodes_after_stop + created_after_stop
    assert set(_verify(destination_class, run_dir).values()) == {"matches"}


# --- FR-018a: a failed HTTP write ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "write_failure",
    [
        pytest.param(lambda: write_error(422), id="requests-http-error"),
        pytest.param(lambda: requests.ReadTimeout("the write timed out"), id="requests-timeout"),
        pytest.param(lambda: write_error(503, client="httpx"), id="httpx-http-status-error"),
        pytest.param(lambda: requests.ConnectionError("connection refused"), id="requests-connection-error"),
        pytest.param(lambda: httpx.ConnectError("connection refused"), id="httpx-connect-error"),
        pytest.param(lambda: httpx.ReadError("connection reset"), id="httpx-read-error"),
        pytest.param(lambda: httpx.ReadTimeout("the write timed out"), id="httpx-timeout"),
        pytest.param(lambda: write_error(409, wrapped=True), id="adapter-error-from-an-http-error"),
    ],
)
def test_a_failed_http_write_is_a_failed_operation_with_its_partial_record_and_the_run_resumes(
    tmp_path: Path, destination_class: type[_PlannedPeeringmanager], write_failure: Callable[[], Exception]
) -> None:
    instance, run_dir = _plan(tmp_path, destination_class)
    loaded = load_plan_artifact(run_dir)
    operations = loaded.operations
    destination_class.write_failure = write_failure
    destination_class.fail_after = 2

    first = _applier(instance, tmp_path)
    with pytest.raises(OperationApplyFailedError) as failed:
        first.apply_plan(ownership=granted_ownership(), expected_checksum=loaded.manifest.plan_checksum)

    record = failed.value.apply_record
    assert list(record.applied_operations) == [operation.operation_id for operation in operations[:2]]
    assert record.failed_operation == operations[2].operation_id
    assert record.failed_operation_detail is not None
    assert record.failed_operation_detail["kind"] == operations[2].kind
    assert type(failed.value.__cause__) is type(write_failure())

    destination_class.write_failure = None
    resumed = _applier(instance, tmp_path)
    resumed.apply_plan(
        ownership=granted_ownership(),
        expected_checksum=loaded.manifest.plan_checksum,
        start_after=len(record.applied_operations) - 1,
    )

    resumed_destination = resumed.engine.destination
    assert isinstance(resumed_destination, _PlannedPeeringmanager)
    assert resumed_destination.written == [operation.operation_id for operation in operations[2:]]
    assert set(_verify(destination_class, run_dir).values()) == {"matches"}


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(requests.exceptions.InvalidURL("invalid address"), id="requests-invalid-url"),
        pytest.param(requests.exceptions.MissingSchema("no scheme"), id="requests-missing-schema"),
        pytest.param(requests.exceptions.InvalidHeader("invalid header"), id="requests-invalid-header"),
        pytest.param(httpx.UnsupportedProtocol("no scheme"), id="httpx-unsupported-protocol"),
        pytest.param(httpx.RemoteProtocolError("malformed answer"), id="httpx-protocol-error"),
    ],
)
def test_an_http_request_that_could_not_be_sent_escapes_as_a_defect_with_its_partial_record(
    tmp_path: Path, destination_class: type[_PlannedPeeringmanager], error: Exception
) -> None:
    instance, run_dir = _plan(tmp_path, destination_class)
    loaded = load_plan_artifact(run_dir)
    destination_class.write_failure = lambda: error
    destination_class.fail_after = 1

    with pytest.raises(type(error)) as escaped:
        _applier(instance, tmp_path).apply_plan(
            ownership=granted_ownership(), expected_checksum=loaded.manifest.plan_checksum
        )

    assert escaped.value is error
    carried = getattr(escaped.value, "apply_record", None)
    assert carried is not None
    assert carried.failed_operation == loaded.operations[1].operation_id


# --- Scenario 6: schema drift -----------------------------------------------------------------------


def test_a_snapshot_changed_between_plan_and_apply_is_refused_as_schema_drift(
    tmp_path: Path, destination_class: type[_PlannedPeeringmanager]
) -> None:
    pytest.importorskip("prefect")
    from infrahub_sync.plan.errors import PlanSchemaChangedError
    from infrahub_sync.service import flow as service_flow

    instance, run_dir = _plan(tmp_path, destination_class)
    manifest = load_plan_artifact(run_dir).manifest
    sync_configuration = peeringmanager_configuration()

    # The check of a registered apply, before it constructs the destination (`service/flow.py`).
    unchanged = _runtime_models(sync_configuration, instance, destination_class)
    service_flow._require_planned_schema(run_id=RUN_ID, manifest=manifest, models=unchanged)

    changed = copy.deepcopy(SCHEMA_SNAPSHOT)
    changed["InfraAutonomousSystem"]["attributes"]["name"]["optional"] = True
    destination_class.snapshot = changed
    drifted = _runtime_models(sync_configuration, instance, destination_class)

    with pytest.raises(PlanSchemaChangedError):
        service_flow._require_planned_schema(run_id=RUN_ID, manifest=manifest, models=drifted)
    assert destination_class.instances[0].written == []


# --- FR-004: a destination without a binding ----------------------------------------------------------


def test_a_destination_class_without_a_binding_is_refused_before_the_plan_is_saved(
    tmp_path: Path, destination_class: type[_PlannedPeeringmanager]
) -> None:
    with pytest.raises(PlanVerificationError) as refused:
        _plan(tmp_path, destination_class, binding=False)

    assert ADAPTER_NAME in str(refused.value)
    assert "destination_binding" in str(refused.value)
    run_dir = stored_run_dir("to-peering-manager", RUN_ID, base_directory=tmp_path)
    assert not (run_dir / PLAN_DIR_NAME).exists()
