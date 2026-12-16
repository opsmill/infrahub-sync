"""Two plans against an Infrahub destination, the second reading only the changed nodes (spec 038, Phase 7).

Each test plans the same sync twice through `Potenda`. The first plan reads the destination in
full and is retained as a dry run, with its cursors and schema sub-hash; between the two plans,
a few destination nodes are changed, renamed, deleted or added (`WarmNodes`). The second plan
reads the destination warm (`WarmDestination`, which has a safe cursor) and is compared with a
full plan of the same state: the same creates and updates, the same records in the destination
store, the same last changes, and the same writes when both are applied.

The source is an in-memory adapter that reads in full on every plan, so only the destination
side reads warm. The fake client (`WarmClient`) counts the nodes read with values, the peers
read by id and the ids read by the id-only read (SC-002).
"""

from __future__ import annotations

import copy
import json
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import pytest
from diffsync import Adapter
from infrahub_sdk.schema import BranchSchema
from structlog.testing import capture_logs

from infrahub_sync import IncrementalConfig, SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncInstance
from infrahub_sync.adapters.infrahub import PeerResolver
from infrahub_sync.cache.cursors import CursorTier
from infrahub_sync.cache.paths import cache_root_for
from infrahub_sync.plan.last_changes import NOT_RECORDED
from infrahub_sync.plan.models import PlannedOperation
from infrahub_sync.potenda import Potenda
from tests.adapters.test_infrahub_metadata_read import SCHEMAS, Destination, LabDevice, LabSite, LabTag
from tests.helpers.infrahub_group_post import use_recording_client
from tests.plan.infrahub_warm_fixtures import (
    BEFORE_CURSOR,
    DEVICE_KIND,
    LOAD_ORDER,
    SITE_KIND,
    TAG_KIND,
    WarmClient,
    WarmDestination,
    WarmNodes,
    device_row,
    named_row,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from infrahub_sdk.node import InfrahubNodeSync

pytestmark = [pytest.mark.usefixtures("_cache_dir")]

SYNC_NAME = "warm-destination"
SCHEMA_SUBHASH = "warm-destination-schema"
SITES = ("paris", "lyon", "nice")
TAGS = ("gold", "silver", "bronze")
FIRST_RUN = "20261111T100000-first001"
SECOND_RUN = "20261111T110000-second01"
FULL_RUN = "20261111T120000-fullread"
ALICE_ID = "account-alice"
# The test schemas, each keyed by its name, so the plan can prove that a create keys itself.
KEYED_SCHEMAS = {
    kind: schema.model_copy(update={"human_friendly_id": ["name__value"]}) for kind, schema in SCHEMAS.items()
}


@pytest.fixture
def _cache_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFRAHUB_SYNC_CACHE_DIR", str(tmp_path / "cache"))


# ---------------------------------------------------------------------------------------
# The configuration, the destination state and the source
# ---------------------------------------------------------------------------------------


def _config(
    *, tags_reference: bool = True, full_resync_every: int | None = None, device_identifiers: list[str] | None = None
) -> SyncInstance:
    """The sync of sites, tags and devices; a device references its site and its tags.

    Without `tags_reference`, the devices map `tags` with no `reference`. `full_resync_every`
    sets `incremental.full_resync_every`; None leaves the `incremental` block out (default 10).
    `device_identifiers` replaces the devices' identifiers (`name`).
    """

    def model(kind: str, fields: list[SchemaMappingField], identifiers: list[str] | None = None) -> SchemaMappingModel:
        return SchemaMappingModel(name=kind, mapping=kind, identifiers=identifiers or ["name"], fields=fields)

    def field(name: str, reference: str | None = None) -> SchemaMappingField:
        return SchemaMappingField(name=name, mapping=name, reference=reference)

    return SyncInstance(
        name=SYNC_NAME,
        directory="/nonexistent/examples/warm",
        source=SyncAdapter(name="memory", adapter="x:x"),
        destination=SyncAdapter(name="infrahub", adapter="x:x"),
        order=list(LOAD_ORDER),
        schema_mapping=[
            model(SITE_KIND, [field("name")]),
            model(TAG_KIND, [field("name")]),
            model(
                DEVICE_KIND,
                [
                    field("name"),
                    field("description"),
                    field("site", SITE_KIND),
                    field("tags", TAG_KIND if tags_reference else None),
                ],
                device_identifiers,
            ),
        ],
        incremental=None if full_resync_every is None else IncrementalConfig(full_resync_every=full_resync_every),
    )


def _device_name(index: int) -> str:
    return f"edge-{index:05d}"


def destination_state(size: int) -> WarmNodes:
    """Three sites, three tags and `size` devices, each at one site with one tag, stamped before the cursor."""
    nodes = WarmNodes()
    for index, name in enumerate(SITES):
        nodes.add(SITE_KIND, named_row(f"site-{index}", name), at=BEFORE_CURSOR)
    for index, name in enumerate(TAGS):
        nodes.add(TAG_KIND, named_row(f"tag-{index}", name), at=BEFORE_CURSOR)
    for index in range(size):
        nodes.add(
            DEVICE_KIND,
            device_row(
                f"device-{index}",
                _device_name(index),
                description=f"device {index}",
                site=f"site-{index % 3}",
                tags=(f"tag-{index % 3}",),
            ),
            at=BEFORE_CURSOR,
        )
    return nodes


def source_records(size: int) -> dict[str, list[dict[str, Any]]]:
    """The source's records: the destination's, but device 0 has another description and one device is new."""
    devices = [
        {
            "name": _device_name(index),
            "description": f"device {index}",
            "site": SITES[index % 3],
            "tags": [TAGS[index % 3]],
        }
        for index in range(size)
    ]
    devices[0]["description"] = "from the source"
    devices.append({"name": "edge-new", "description": "new", "site": SITES[0], "tags": [TAGS[0]]})
    return {
        SITE_KIND: [{"name": name} for name in SITES],
        TAG_KIND: [{"name": name} for name in TAGS],
        DEVICE_KIND: devices,
    }


class MemorySource(Adapter):
    """A source that holds its records in memory and reads every kind in full on every plan."""

    LabSite = LabSite
    LabTag = LabTag
    LabDevice = LabDevice
    top_level: ClassVar[list[str]] = list(LOAD_ORDER)
    type = "memory"

    def __init__(self, records: Mapping[str, list[dict[str, Any]]]) -> None:
        super().__init__()
        self.records = copy.deepcopy(dict(records))

    def cursor_tier_for(self, model_name: str) -> CursorTier:  # noqa: ARG002, PLR6301  # pylint: disable=unused-argument
        """No kind of this source has a cursor, so every plan reads it in full."""
        return CursorTier.NONE

    def model_loader(self, model_name: str, model: type[Any]) -> None:
        """Add every record of `model_name`."""
        for record in self.records.get(model_name, []):
            self.add(model(**record))

    def load(self) -> None:
        """Read every kind in full."""
        for kind in self.top_level:
            self.model_loader(kind, getattr(self, kind))


# ---------------------------------------------------------------------------------------
# Running a plan
# ---------------------------------------------------------------------------------------


@dataclass
class Plan:
    """A plan written to its run directory, with what the destination read for it."""

    potenda: Potenda
    client: WarmClient
    run_dir: Path
    # The counters of the client once both sides were read, before the plan reads last changes.
    nodes_with_values: int
    peers_read: int
    ids_read: int
    kind_reads: list[tuple[str, str, str]]

    @property
    def destination(self) -> Destination:
        """The destination adapter of the plan."""
        return self.potenda.destination  # ty: ignore[invalid-return-type]

    @property
    def manifest(self) -> dict[str, Any]:
        """The plan's manifest."""
        return json.loads((self.run_dir / "plan" / "manifest.json").read_text(encoding="utf-8"))

    def operations(self) -> list[dict[str, Any]]:
        """Every operation of the plan, as written."""
        lines = (self.run_dir / "plan" / "operations.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line]

    def creates_and_updates(self) -> list[dict[str, Any]]:
        """The plan's operations other than deletes, which a warm destination read does not compute."""
        return sorted(
            (operation for operation in self.operations() if operation["action"] != "delete"),
            key=lambda operation: json.dumps(operation, sort_keys=True),
        )

    def last_changes(self) -> list[dict[str, Any]]:
        """The records of `plan/last_changes.jsonl`, sorted."""
        path = self.run_dir / "plan" / "last_changes.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        return sorted(
            (json.loads(line) for line in lines if line), key=lambda record: json.dumps(record, sort_keys=True)
        )

    def stored(self) -> dict[str, list[tuple[str, str | None]]]:
        """The destination store: the unique id and node id of each record, by kind."""
        return {
            kind: sorted(
                (item.get_unique_id(), getattr(item, "local_id", None)) for item in self.destination.get_all(kind)
            )
            for kind in LOAD_ORDER
        }


def run_plan(  # noqa: PLR0913 - one keyword per part of a plan a test varies
    nodes: WarmNodes,
    records: Mapping[str, list[dict[str, Any]]],
    run_id: str,
    *,
    destination_class: type[Destination] = WarmDestination,
    force_full: bool = False,
    retain: bool = False,
    schema_subhash: str = SCHEMA_SUBHASH,
    tags_reference: bool = True,
    client_class: type[WarmClient] = WarmClient,
    source_class: type[MemorySource] = MemorySource,
    full_resync_every: int | None = None,
    device_identifiers: list[str] | None = None,
    concurrent_load: bool = False,
) -> Plan:
    """Plan the sync of `records` to a destination holding `nodes`, with a new client.

    A new client each plan: the SDK store keeps every node a client read. With `retain`, the
    run is recorded as a successful dry run, so the next plan can read warm from it.
    """
    config = _config(
        tags_reference=tags_reference, full_resync_every=full_resync_every, device_identifiers=device_identifiers
    )
    client = client_class(nodes)
    destination = destination_class(client)
    destination.config = config
    destination.schema = dict(KEYED_SCHEMAS)
    cache_root = cache_root_for(SYNC_NAME)
    run_dir = cache_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    potenda = Potenda(
        source=source_class(records),
        destination=destination,
        config=config,
        top_level=list(LOAD_ORDER),
        run_dir=run_dir,
        run_id=run_id,
        cache_root=cache_root,
        schema_subhash=schema_subhash,
        concurrent_load=concurrent_load,
    )
    potenda.force_full_extract = force_full
    with capture_logs() as events:
        potenda.load_both_sides()
    counts = (client.nodes_with_values, client.peers_read, client.ids_returned)
    potenda.write_plan(potenda.diff())
    if retain:
        potenda.persist_cursors_for_run(side="A")
        potenda.persist_cursors_for_run(side="B")
        (run_dir / "run.json").write_text(json.dumps({"status": "dry-run"}), encoding="utf-8")
        (run_dir / "schema-sub-hash.txt").write_text(schema_subhash, encoding="utf-8")
    kind_reads = [
        (event["kind"], event["mode"], event["reason"])
        for event in events
        if event.get("event") == "Kind read" and event["side"] == "B"
    ]
    return Plan(potenda, client, run_dir, *counts, kind_reads=kind_reads)


def change_between_plans(nodes: WarmNodes) -> None:
    """Change a description, rename a device and delete a device at the destination."""
    nodes.change(DEVICE_KIND, "device-1", "description", "changed in Infrahub")
    nodes.rename(DEVICE_KIND, "device-2", "edge-renamed")
    nodes.delete(DEVICE_KIND, "device-3")


def two_plans(size: int, *, source_change: bool = False) -> tuple[Plan, Plan, Plan]:
    """The first plan, the warm second plan and a full plan of the second plan's state.

    With `source_change`, the source proposes another description for device 4, a node the
    destination did not change, so the warm plan takes its record from the snapshot.
    """
    nodes = destination_state(size)
    records = source_records(size)
    first = run_plan(nodes, records, FIRST_RUN, retain=True)
    change_between_plans(nodes)
    if source_change:
        records[DEVICE_KIND][4]["description"] = "changed in the source"
    warm = run_plan(nodes, records, SECOND_RUN)
    full = run_plan(nodes, records, FULL_RUN, force_full=True)
    return first, warm, full


# ---------------------------------------------------------------------------------------
# T021: two plans end to end (US1, US3, SC-002, SC-003)
# ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "size",
    [
        pytest.param(200, id="200-devices"),
        pytest.param(11_000, id="11000-devices", marks=pytest.mark.integration),
    ],
)
def test_second_plan_reads_only_changed_nodes_and_proposes_what_a_full_plan_proposes(size: int) -> None:
    """The warm plan proposes the full plan's creates and updates, from under 1 % of the nodes read with values."""
    started = time.perf_counter()
    first, warm, full = two_plans(size)
    elapsed = time.perf_counter() - started

    assert warm.potenda._side_full_extract["B"] is False
    assert sorted(warm.kind_reads) == [(kind, "warm", "changed nodes only") for kind in sorted(LOAD_ORDER)]
    assert warm.creates_and_updates() == full.creates_and_updates()
    actions = {(operation["action"], operation["kind"]) for operation in warm.creates_and_updates()}
    assert ("create", DEVICE_KIND) in actions
    assert ("update", DEVICE_KIND) in actions
    # The renamed and the deleted device leave no stale record (US3.1 to US3.4).
    assert warm.stored() == full.stored()
    device_ids = {local_id for _, local_id in warm.stored()[DEVICE_KIND]}
    assert "device-3" not in device_ids
    assert (_device_name(2), "device-2") not in warm.stored()[DEVICE_KIND]
    assert ("edge-renamed", "device-2") in warm.stored()[DEVICE_KIND]
    # SC-002: the nodes read with values on the second plan are fewer than 1 % of the first's.
    assert first.nodes_with_values == size + len(SITES) + len(TAGS)
    assert warm.nodes_with_values == 2
    assert warm.nodes_with_values < first.nodes_with_values / 100
    assert warm.ids_read == size - 1 + len(SITES) + len(TAGS)
    print(  # noqa: T201 - the SC-002 counts, read off the test output
        f"\nSC-002 size={size}: nodes with values first={first.nodes_with_values} second={warm.nodes_with_values}; "
        f"peers read second={warm.peers_read}; ids read second={warm.ids_read}; "
        f"three plans in {elapsed:.1f} s"
    )


def test_a_renamed_peer_sends_its_referrers_to_a_full_read_and_the_plans_agree() -> None:
    """A site renamed at the destination: devices read in full, and the warm plan proposes the full plan's operations."""
    nodes = destination_state(30)
    records = source_records(30)
    run_plan(nodes, records, FIRST_RUN, retain=True)
    nodes.rename(SITE_KIND, "site-1", "lyon-renamed")

    warm = run_plan(nodes, records, SECOND_RUN)
    full = run_plan(nodes, records, FULL_RUN, force_full=True)

    assert sorted(warm.kind_reads) == [
        (DEVICE_KIND, "full", "peer changed identity"),
        (SITE_KIND, "warm", "changed nodes only"),
        (TAG_KIND, "warm", "changed nodes only"),
    ]
    assert warm.creates_and_updates() == full.creates_and_updates()
    assert warm.stored() == full.stored()
    updated = {
        operation["identity"]["name"] for operation in warm.creates_and_updates() if operation["action"] == "update"
    }
    assert {_device_name(index) for index in range(1, 30, 3)} <= updated


def test_a_renamed_peer_mapped_without_reference_sends_its_referrers_to_a_full_read() -> None:
    """A tag renamed at the destination, devices mapping `tags` with no `reference`: devices read in full."""
    nodes = destination_state(30)
    records = source_records(30)
    run_plan(nodes, records, FIRST_RUN, retain=True, tags_reference=False)
    nodes.rename(TAG_KIND, "tag-1", "silver-renamed")

    warm = run_plan(nodes, records, SECOND_RUN, tags_reference=False)
    full = run_plan(nodes, records, FULL_RUN, force_full=True, tags_reference=False)

    assert sorted(warm.kind_reads) == [
        (DEVICE_KIND, "full", "peer changed identity"),
        (SITE_KIND, "warm", "changed nodes only"),
        (TAG_KIND, "warm", "changed nodes only"),
    ]
    assert warm.creates_and_updates() == full.creates_and_updates()
    assert warm.stored() == full.stored()


def test_an_added_node_is_read_and_planned_as_a_full_plan_plans_it() -> None:
    """A device added at the destination is read warm; the source's device of that name is not created twice."""
    nodes = destination_state(30)
    records = source_records(30)
    run_plan(nodes, records, FIRST_RUN, retain=True)
    nodes.add(DEVICE_KIND, device_row("device-new", "edge-new", description="new", site="site-0", tags=("tag-0",)))

    warm = run_plan(nodes, records, SECOND_RUN)
    full = run_plan(nodes, records, FULL_RUN, force_full=True)

    assert warm.potenda._side_full_extract["B"] is False
    assert warm.nodes_with_values == 1
    assert warm.creates_and_updates() == full.creates_and_updates()
    assert not [operation for operation in warm.creates_and_updates() if operation["action"] == "create"]
    assert warm.stored() == full.stored()


class DeletingBetweenPagesClient(WarmClient):
    """`WarmClient` with pages of 10 ids, which deletes `device-0` once the first page of device ids is read.

    The later pages then start one node further on, so the id-only read skips `device-10`.
    """

    def __init__(self, nodes: WarmNodes) -> None:
        super().__init__(nodes, pagination_size=10)
        self.deleted = False

    def execute_graphql(self, *args: Any, **kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
        response = super().execute_graphql(*args, **kwargs)
        is_id_page = self.calls and self.calls[-1][0] == "id_only" and self.calls[-1][1]["kind"] == DEVICE_KIND
        if is_id_page and not self.deleted:
            self.warm_nodes.delete(DEVICE_KIND, "device-0")
            self.deleted = True
        return response


def test_a_node_skipped_by_a_deletion_between_two_pages_keeps_its_record() -> None:
    """A deletion between two pages of the id-only read moves an existing node off the pages; the confirmation read finds it."""
    nodes = destination_state(30)
    records = source_records(30)
    run_plan(nodes, records, FIRST_RUN, retain=True)

    warm = run_plan(nodes, records, SECOND_RUN, client_class=DeletingBetweenPagesClient)

    assert warm.client.ids_returned == 29 + len(SITES) + len(TAGS)
    confirmations = [kwargs for name, kwargs in warm.client.calls if name == "id_confirm"]
    assert confirmations == [{"kind": DEVICE_KIND, "ids": ["device-10"], "limit": 1}]
    assert (_device_name(10), "device-10") in warm.stored()[DEVICE_KIND]
    assert sorted(warm.kind_reads) == [(kind, "warm", "changed nodes only") for kind in sorted(LOAD_ORDER)]


def test_a_schema_hash_change_reads_the_destination_in_full() -> None:
    """A previous run whose schema sub-hash differs gives no warm read."""
    nodes = destination_state(30)
    records = source_records(30)
    first = run_plan(nodes, records, FIRST_RUN, retain=True)
    change_between_plans(nodes)

    second = run_plan(nodes, records, SECOND_RUN, schema_subhash="another-schema")

    assert second.potenda._side_full_extract["B"] is True
    assert sorted(second.kind_reads) == [(kind, "full", "schema changed") for kind in sorted(LOAD_ORDER)]
    assert second.nodes_with_values == first.nodes_with_values - 1


# ---------------------------------------------------------------------------------------
# T022: the product adapter path has no safe cursor (FR-001, SC-001)
# ---------------------------------------------------------------------------------------


def test_without_a_safe_cursor_a_second_plan_reads_every_kind_in_full_and_computes_deletes() -> None:
    """The product `InfrahubAdapter` defines no safe cursor, so a second plan reads in full and derives deletes."""
    nodes = destination_state(30)
    records = source_records(30)
    first = run_plan(nodes, records, FIRST_RUN, destination_class=Destination, retain=True)
    change_between_plans(nodes)

    second = run_plan(nodes, records, SECOND_RUN, destination_class=Destination)

    assert not hasattr(Destination, "safe_cursor_before_load")
    assert second.potenda._side_full_extract["B"] is True
    assert sorted(second.kind_reads) == [(kind, "full", "no safe cursor") for kind in sorted(LOAD_ORDER)]
    assert second.nodes_with_values == first.nodes_with_values - 1
    assert second.ids_read == 0
    assert second.manifest["delete_operations_computed"] is True
    deletes = [operation for operation in second.operations() if operation["action"] == "delete"]
    assert [operation["identity"]["name"] for operation in deletes] == ["edge-renamed"]


# ---------------------------------------------------------------------------------------
# T023: the last changes of a warm plan (FR-005, US2.1)
# ---------------------------------------------------------------------------------------


def test_warm_plan_shows_the_last_change_of_every_updated_value() -> None:
    """Each value an update changes shows who last changed it and when, as on a full plan, from the snapshot too."""
    _, warm, full = two_plans(30, source_change=True)

    records = warm.last_changes()
    assert records == full.last_changes()
    updates = {
        operation["operation_id"]: operation
        for operation in warm.creates_and_updates()
        if operation["action"] == "update"
    }
    # Device 4 changed in the source only: its destination record was taken from the snapshot.
    snapshot_update = next(op for op in updates.values() if op["destination_id"] == "device-4")
    assert {record["operation_id"] for record in records} == set(updates)
    assert any(record["operation_id"] == snapshot_update["operation_id"] for record in records)
    for record in records:
        assert (record["updated_by"], record["updated_at"]) != (NOT_RECORDED.updated_by, NOT_RECORDED.updated_at)
        assert record["updated_by"]["id"] == ALICE_ID
        assert record["updated_at"]


# ---------------------------------------------------------------------------------------
# T024: applying a warm plan writes what a full plan writes (FR-008, SC-004)
# ---------------------------------------------------------------------------------------


class ApplyClient(WarmClient):
    """`WarmClient` that answers an apply: each mutation is recorded, each peer lookup filtered by value."""

    def __init__(self, nodes: WarmNodes) -> None:
        super().__init__(nodes)
        self.schema.set_cache(BranchSchema(hash="warm", nodes=dict(KEYED_SCHEMAS)))
        self.mutations: list[str] = []
        self.resolved: list[tuple[str, dict[str, Any], list[str]]] = []

    def execute_graphql(self, *args: Any, **kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
        query = kwargs["query"]
        match = re.search(r"mutation\s*\{\s*(\w+)", query)
        if match is None:
            return super().execute_graphql(*args, **kwargs)
        self.mutations.append(query)
        return {match.group(1): {"ok": True, "object": {"id": "created-node"}}}

    def filters(self, **kwargs: Any) -> list[InfrahubNodeSync]:  # noqa: ANN401
        values = {key: value for key, value in kwargs.items() if key.endswith("__value")}
        if kwargs.get("populate_store") is not False or not values:
            return super().filters(**kwargs)
        kind = kwargs["kind"]
        rows = [
            row
            for row in self.warm_nodes.select(kind)
            if all(row[key.removesuffix("__value")]["value"] == value for key, value in values.items())
        ]
        self.rows = {kind: rows}
        nodes = self._nodes(kind, include_metadata=False, populate_store=False)
        self.resolved.append((kind, values, [str(node.id) for node in nodes]))
        return nodes


def _apply(plan: Plan, nodes: WarmNodes) -> ApplyClient:
    """Apply the plan's creates and updates, in order, through a recording client."""
    client = ApplyClient(nodes)
    adapter = WarmDestination(client)
    adapter.config = _config()
    adapter.schema = dict(KEYED_SCHEMAS)
    adapter.resolve_lineage()
    use_recording_client(adapter, client)
    peers = PeerResolver(adapter)
    for record in plan.creates_and_updates():
        adapter.apply_planned_operation(operation=PlannedOperation.model_validate(record), peers=peers)
    return client


def test_applying_a_warm_plan_writes_what_a_full_plan_writes() -> None:
    """The same writes, and the same peer ids resolved, including for a device taken from the snapshot."""
    _, warm, full = two_plans(30, source_change=True)

    warm_writes = _apply(warm, copy.deepcopy(warm.client.warm_nodes))
    full_writes = _apply(full, copy.deepcopy(full.client.warm_nodes))

    assert warm_writes.mutations
    assert warm_writes.mutations == full_writes.mutations
    assert warm_writes.resolved == full_writes.resolved
    # The update of device 4, whose record came from the snapshot, is written to its node id.
    assert any('"device-4"' in mutation for mutation in warm_writes.mutations)
    assert (SITE_KIND, {"name__value": SITES[1]}, ["site-1"]) in warm_writes.resolved


# ---------------------------------------------------------------------------------------
# Delete proposals on a warm plan (FR-017)
# ---------------------------------------------------------------------------------------


def _deletes(plan: Plan) -> list[dict[str, Any]]:
    """The plan's delete operations, sorted."""
    return sorted(
        (operation for operation in plan.operations() if operation["action"] == "delete"),
        key=lambda operation: json.dumps(operation, sort_keys=True),
    )


def test_a_warm_destination_plan_proposes_the_deletes_a_full_plan_proposes() -> None:
    """A source read in full and a destination read warm: the plan computes deletes, as a full plan does."""
    _, warm, full = two_plans(30)

    assert warm.potenda._side_full_extract == {"A": True, "B": False}
    assert warm.manifest["delete_operations_computed"] is True
    assert _deletes(warm) == _deletes(full)
    # The renamed device holds a name the source does not have; the deleted device is not proposed.
    assert [operation["identity"]["name"] for operation in _deletes(warm)] == ["edge-renamed"]
    assert warm.operations() == full.operations()


def test_a_destination_without_an_id_only_read_reads_in_full_and_computes_deletes() -> None:
    """A destination adapter with no id-only read reads each kind in full, so deletes stay correct."""

    class NoIdReadDestination(WarmDestination):
        def implements_list_existing_local_ids(self) -> bool:  # noqa: PLR6301 - the hook's signature
            return False

    nodes = destination_state(30)
    records = source_records(30)
    run_plan(nodes, records, FIRST_RUN, destination_class=NoIdReadDestination, retain=True)
    change_between_plans(nodes)

    second = run_plan(nodes, records, SECOND_RUN, destination_class=NoIdReadDestination)

    assert sorted(second.kind_reads) == [(kind, "full", "no id-only read") for kind in sorted(LOAD_ORDER)]
    assert second.ids_read == 0
    assert second.manifest["delete_operations_computed"] is True
    assert [operation["identity"]["name"] for operation in _deletes(second)] == ["edge-renamed"]


# ---------------------------------------------------------------------------------------
# The count of `incremental.full_resync_every` (FR-018)
# ---------------------------------------------------------------------------------------


def _cadence_run(index: int) -> str:
    return f"20261111T13{index:02d}00-cadence{index:02d}"


def _plan_series(count: int, full_resync_every: int | None) -> list[Plan]:
    """`count` retained plans in a row, with one destination change before each plan after the first."""
    nodes = destination_state(30)
    records = source_records(30)
    plans = []
    for index in range(count):
        if index:
            nodes.change(DEVICE_KIND, f"device-{index}", "description", f"change {index}")
        plans.append(run_plan(nodes, records, _cadence_run(index), retain=True, full_resync_every=full_resync_every))
    return plans


def _modes(plans: list[Plan]) -> list[str]:
    """The destination read mode of each plan: `full` or `warm`."""
    return ["full" if plan.potenda._side_full_extract["B"] else "warm" for plan in plans]


def test_every_nth_plan_reads_in_full_and_the_next_plan_reads_warm_again() -> None:
    """With `full_resync_every: 3`, two warm plans follow each full plan; a full plan keeps its cursors."""
    plans = _plan_series(7, full_resync_every=3)

    assert _modes(plans) == ["full", "warm", "warm", "full", "warm", "warm", "full"]
    assert sorted(plans[3].kind_reads) == [(kind, "full", "full plan due") for kind in sorted(LOAD_ORDER)]
    assert plans[3].potenda._side_full_extract == {"A": True, "B": True}
    assert json.loads((plans[3].run_dir / "read-modes.json").read_text(encoding="utf-8")) == {"A": "full", "B": "full"}
    assert json.loads((plans[1].run_dir / "read-modes.json").read_text(encoding="utf-8")) == {
        "A": "full",
        "B": "incremental",
    }


def test_full_resync_every_1_reads_every_plan_in_full() -> None:
    """`full_resync_every: 1` allows no warm plan."""
    plans = _plan_series(3, full_resync_every=1)

    assert _modes(plans) == ["full", "full", "full"]
    assert sorted(plans[1].kind_reads) == [(kind, "full", "full plan due") for kind in sorted(LOAD_ORDER)]


def test_full_resync_every_0_turns_the_count_off() -> None:
    """A value below 1 never forces a full plan."""
    plans = _plan_series(4, full_resync_every=0)

    assert _modes(plans) == ["full", "warm", "warm", "warm"]


def test_without_an_incremental_block_the_tenth_plan_reads_in_full() -> None:
    """The default `full_resync_every` is 10: nine warm plans follow the first full plan."""
    plans = _plan_series(11, full_resync_every=None)

    assert _modes(plans) == ["full"] + ["warm"] * 9 + ["full"]


def test_a_previous_run_that_does_not_record_its_read_modes_makes_the_next_plan_full() -> None:
    """A run of an earlier build has no `read-modes.json`: the count is not known, so the next plan reads in full once."""
    nodes = destination_state(30)
    records = source_records(30)
    first = run_plan(nodes, records, _cadence_run(0), retain=True)
    (first.run_dir / "read-modes.json").unlink()

    second = run_plan(nodes, records, _cadence_run(1), retain=True)
    third = run_plan(nodes, records, _cadence_run(2), retain=True)

    assert sorted(second.kind_reads) == [(kind, "full", "full plan due") for kind in sorted(LOAD_ORDER)]
    assert _modes([second, third]) == ["full", "warm"]


class LabDeviceBySite(LabDevice):
    """A device identified by its name and its site, a relationship."""

    _identifiers = ("name", "site")
    _attributes = ("description", "tags")


class BySiteDestination(WarmDestination):
    LabDevice = LabDeviceBySite


class BySiteSource(MemorySource):
    LabDevice = LabDeviceBySite


def _move_without_a_new_timestamp(nodes: WarmNodes, device_id: str, site_id: str) -> None:
    """Move a device to another site and keep its `updated_at`, as Infrahub does for some relationship changes."""
    at, row = nodes.nodes[DEVICE_KIND][device_id]
    row["site"]["node"].update({"id": site_id, "display_label": site_id})
    nodes.nodes[DEVICE_KIND][device_id] = (at, row)


def test_a_warm_kind_whose_identity_holds_a_relationship_leaves_deletes_uncomputed() -> None:
    """Devices identified by name and site: a site change that keeps `updated_at` leaves a stale identity (FR-017).

    The warm read keeps the device under its old site, so its deletes would differ from a full
    plan's; the plan says it computed none.
    """
    nodes = destination_state(30)
    records = source_records(30)
    options: dict[str, Any] = {
        "destination_class": BySiteDestination,
        "source_class": BySiteSource,
        "device_identifiers": ["name", "site"],
    }
    run_plan(nodes, records, FIRST_RUN, retain=True, **options)
    _move_without_a_new_timestamp(nodes, "device-5", "site-0")

    warm = run_plan(nodes, records, SECOND_RUN, **options)
    full = run_plan(nodes, records, FULL_RUN, force_full=True, **options)

    assert (DEVICE_KIND, "warm", "changed nodes only") in warm.kind_reads
    # The warm store still holds the device at its old site; the full read finds it at the new one.
    moved = [uid for uid, local_id in warm.stored()[DEVICE_KIND] if local_id == "device-5"]
    assert moved == [f"{_device_name(5)}__{SITES[2]}"]
    assert [uid for uid, local_id in full.stored()[DEVICE_KIND] if local_id == "device-5"] == [
        f"{_device_name(5)}__{SITES[0]}"
    ]
    assert [operation["identity"] for operation in _deletes(full)] == [
        {"name": _device_name(5), "site": {"identity": {"name": SITES[0]}, "peer_kind": SITE_KIND}}
    ]
    assert warm.potenda._side_presence_complete["B"] is False
    assert warm.manifest["delete_operations_computed"] is False
    assert _deletes(warm) == []


def test_a_plan_that_loads_both_sides_at_once_records_both_read_modes() -> None:
    """The two loads run on two threads; the read modes are written once, after both (FR-018)."""
    nodes = destination_state(30)
    records = source_records(30)
    first = run_plan(nodes, records, _cadence_run(0), retain=True, concurrent_load=True)
    second = run_plan(nodes, records, _cadence_run(1), retain=True, concurrent_load=True)

    assert json.loads((first.run_dir / "read-modes.json").read_text(encoding="utf-8")) == {"A": "full", "B": "full"}
    assert json.loads((second.run_dir / "read-modes.json").read_text(encoding="utf-8")) == {
        "A": "full",
        "B": "incremental",
    }


@pytest.mark.parametrize(
    ("site_reference", "schema_holds_site"),
    [
        pytest.param(SITE_KIND, False, id="mapping-reference"),
        pytest.param(None, True, id="schema-relationship"),
    ],
)
def test_a_relationship_identifier_is_found_in_the_mapping_or_in_any_schema_mapping(
    site_reference: str | None, *, schema_holds_site: bool
) -> None:
    """The identifier `site` is a relationship through its `reference` or through a schema that is not a `dict`."""
    from types import MappingProxyType, SimpleNamespace

    from infrahub_sync.potenda import _identity_holds_relationship  # noqa: PLC2701 - the helper under test

    config = _config(device_identifiers=["name", "site"])
    for element in config.schema_mapping:
        for mapped in element.fields:
            if mapped.name == "site":
                mapped.reference = site_reference
    relationships = [SimpleNamespace(name="site")] if schema_holds_site else []
    adapter = SimpleNamespace(schema=MappingProxyType({DEVICE_KIND: SimpleNamespace(relationships=relationships)}))

    assert _identity_holds_relationship(config, adapter, DEVICE_KIND) is True  # ty: ignore[invalid-argument-type]
    assert _identity_holds_relationship(config, adapter, SITE_KIND) is False  # ty: ignore[invalid-argument-type]
