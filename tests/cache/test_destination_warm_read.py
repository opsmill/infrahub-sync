"""The warm read of a destination kind (spec 038)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, ClassVar

import pytest
from diffsync import Adapter, DiffSyncModel
from structlog.testing import capture_logs

from infrahub_sync import DiffSyncMixin, SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncInstance
from infrahub_sync.cache.cursors import CursorState, CursorTier
from infrahub_sync.cache.incremental import (
    WarmReadCollision,
    apply_changed_rows,
    destination_identity_metadata,
    destination_snapshot_is_unique,
    drop_missing_local_ids,
)
from infrahub_sync.cache.parquet_io import read_schema, write_resource_side
from infrahub_sync.potenda import Potenda

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence
    from pathlib import Path


class _BareAdapter(DiffSyncMixin):
    """An adapter that keeps the default id-only read."""


class _IdOnlyAdapter(DiffSyncMixin):
    """An adapter that overrides the id-only read."""

    def list_existing_local_ids(self, model_name: str) -> Iterable[str]:  # noqa: ARG002, PLR6301
        return ["id-1", "id-2"]


def test_default_list_existing_local_ids_raises() -> None:
    """The default id-only read raises NotImplementedError and names the adapter."""
    with pytest.raises(NotImplementedError, match=r"_BareAdapter\.list_existing_local_ids"):
        list(_BareAdapter().list_existing_local_ids("InfraDevice"))


def test_implements_list_existing_local_ids_false_without_override() -> None:
    """A mixin subclass that keeps the default does not implement the id-only read."""
    assert _BareAdapter().implements_list_existing_local_ids() is False


def test_implements_list_existing_local_ids_true_with_override() -> None:
    """A mixin subclass that overrides the id-only read implements it."""
    adapter = _IdOnlyAdapter()
    assert adapter.implements_list_existing_local_ids() is True
    assert list(adapter.list_existing_local_ids("InfraDevice")) == ["id-1", "id-2"]


# ---------------------------------------------------------------------------------------
# apply_changed_rows on side B: renames and collisions (T012)
# ---------------------------------------------------------------------------------------

SAFE_CURSOR = CursorState(tier=CursorTier.TIMESTAMP, value="2026-05-17T10:00:00+00:00", safe=True)


class _Device(DiffSyncModel):
    """A destination model shaped like a generated one: it carries `local_id`."""

    _modelname: ClassVar[str] = "InfraDevice"
    _identifiers: ClassVar[tuple[str, ...]] = ("name",)
    _attributes: ClassVar[tuple[str, ...]] = ("description",)

    name: str
    description: str | None = None
    local_id: str | None = None


class _ChangedRows(Adapter):
    """An adapter that serves a fixed list of changed rows."""

    InfraDevice = _Device
    top_level: ClassVar[list[str]] = ["InfraDevice"]

    def __init__(self, *, rows: list[dict[str, Any]]) -> None:
        super().__init__(name="destination")
        self.rows = rows

    def list_changed_since(self, _model_name: str, _cursor: CursorState) -> list[dict[str, Any]]:
        return list(self.rows)


def _stored(adapter: Adapter) -> dict[str, str | None]:
    """The stored devices, as name -> local_id."""
    return {item.name: item.local_id for item in adapter.get_all("InfraDevice")}  # ty: ignore[unresolved-attribute]


def test_a_renamed_node_keeps_one_record_under_its_new_identity() -> None:
    """A changed row with a known `local_id` under a new unique id replaces the old record."""
    adapter = _ChangedRows(rows=[{"name": "device-a2", "local_id": "L1"}])
    adapter.add(_Device(name="device-a", local_id="L1"))
    adapter.add(_Device(name="device-b", local_id="L2"))

    renamed = apply_changed_rows(adapter, "InfraDevice", _Device, SAFE_CURSOR, destination=True)

    assert renamed is True
    assert _stored(adapter) == {"device-a2": "L1", "device-b": "L2"}


class _IndexedChangedRows(DiffSyncMixin, _ChangedRows):
    """A read-loop adapter that serves a fixed list of changed rows and keeps a peer index."""

    def list_changed_since(self, model_name: str, cursor: CursorState) -> list[dict[str, Any]]:  # noqa: ARG002
        return list(self.rows)


def test_a_rename_drops_the_peer_index_entry_of_the_old_identity() -> None:
    """After a rename, the peer lookup of the node finds its record under the new unique id."""
    adapter = _IndexedChangedRows(rows=[{"name": "device-a2", "local_id": "L1"}])
    adapter.add(_Device(name="device-a", local_id="L1"))
    adapter._read_state.peer_index["InfraDevice", "L1"] = "device-a"  # pylint: disable=protected-access

    renamed = apply_changed_rows(adapter, "InfraDevice", _Device, SAFE_CURSOR, destination=True)

    assert renamed is True
    assert adapter.stored_peer_unique_id("InfraDevice", "L1") == "device-a2"


def test_two_renames_in_one_read_are_both_handled() -> None:
    """The `local_id` map follows each row, so a node renamed twice in one read keeps one record."""
    adapter = _ChangedRows(
        rows=[
            {"name": "device-a2", "local_id": "L1"},
            {"name": "device-b2", "local_id": "L2"},
            {"name": "device-a3", "local_id": "L1"},
        ]
    )
    adapter.add(_Device(name="device-a", local_id="L1"))
    adapter.add(_Device(name="device-b", local_id="L2"))

    renamed = apply_changed_rows(adapter, "InfraDevice", _Device, SAFE_CURSOR, destination=True)

    assert renamed is True
    assert _stored(adapter) == {"device-a3": "L1", "device-b2": "L2"}


def test_a_changed_value_under_the_same_identity_is_no_rename() -> None:
    """A changed row under its stored identity updates the record and renames nothing."""
    adapter = _ChangedRows(rows=[{"name": "device-a", "description": "new", "local_id": "L1"}])
    adapter.add(_Device(name="device-a", description="old", local_id="L1"))

    renamed = apply_changed_rows(adapter, "InfraDevice", _Device, SAFE_CURSOR, destination=True)

    assert renamed is False
    stored = adapter.get(_Device, "device-a")
    assert (stored.description, stored.local_id) == ("new", "L1")  # ty: ignore[unresolved-attribute]


def test_a_unique_id_held_by_another_node_raises_a_collision() -> None:
    """A changed row whose unique id a record with another `local_id` holds is a collision."""
    adapter = _ChangedRows(rows=[{"name": "device-b", "local_id": "L3"}])
    adapter.add(_Device(name="device-a", local_id="L1"))
    adapter.add(_Device(name="device-b", local_id="L2"))

    with pytest.raises(WarmReadCollision) as raised:
        apply_changed_rows(adapter, "InfraDevice", _Device, SAFE_CURSOR, destination=True)

    assert (raised.value.resource, raised.value.unique_id) == ("InfraDevice", "device-b")
    assert _stored(adapter) == {"device-a": "L1", "device-b": "L2"}, "A collision must leave the store untouched."


def test_a_source_merge_keeps_both_records_of_a_renamed_node() -> None:
    """Without `destination=True` the merge stays as before: no rename check, nothing renamed."""
    adapter = _ChangedRows(rows=[{"name": "device-a2", "local_id": "L1"}])
    adapter.add(_Device(name="device-a", local_id="L1"))

    renamed = apply_changed_rows(adapter, "InfraDevice", _Device, SAFE_CURSOR)

    assert renamed is False
    assert _stored(adapter) == {"device-a": "L1", "device-a2": "L1"}


def test_drop_missing_local_ids_removes_the_deleted_nodes() -> None:
    """Every record whose `local_id` the id-only read did not return is removed and counted."""
    adapter = _ChangedRows(rows=[])
    adapter.add(_Device(name="device-a", local_id="L1"))
    adapter.add(_Device(name="device-b", local_id="L2"))

    dropped = drop_missing_local_ids(adapter, "InfraDevice", _Device, {"L1"})

    assert dropped == 1
    assert _stored(adapter) == {"device-a": "L1"}


# ---------------------------------------------------------------------------------------
# The engine: a warm destination kind or a full read (T013)
# ---------------------------------------------------------------------------------------

FULL_ROWS: list[dict[str, Any]] = [{"name": "full-1", "local_id": "F1"}, {"name": "full-2", "local_id": "F2"}]


class _PlainDestination(Adapter):
    """A destination with a changed-node read and no id-only read.

    Its full read stores `FULL_ROWS`, which differ from every snapshot of these tests, so a
    full read that does not start from an empty kind leaves stale records.
    """

    InfraDevice = _Device
    top_level: ClassVar[list[str]] = ["InfraDevice"]
    type = "Stub"

    def __init__(self, *, deltas: list[dict[str, Any]] | None = None) -> None:
        super().__init__(name="destination")
        self.calls: list[str] = []
        self.deltas = deltas or []

    def model_loader(self, model_name: str, model: type[DiffSyncModel]) -> None:  # noqa: ARG002
        self.calls.append("model_loader")
        for row in FULL_ROWS:
            self.add(model(**row))

    def load(self) -> None:
        self.calls.append("full_load")

    def cursor_tier_for(self, _model_name: str) -> CursorTier:  # noqa: PLR6301
        return CursorTier.TIMESTAMP

    def safe_cursor_before_load(self, _model_name: str) -> CursorState:  # noqa: PLR6301
        return SAFE_CURSOR

    def list_changed_since(self, _model_name: str, _cursor: CursorState) -> list[dict[str, Any]]:
        self.calls.append("delta")
        return list(self.deltas)


class _IdOnlyDestination(_PlainDestination):
    """A destination that also reads the node ids of a kind."""

    def __init__(self, *, deltas: list[dict[str, Any]] | None = None, existing: list[str] | Exception) -> None:
        super().__init__(deltas=deltas)
        self.existing = existing

    def list_existing_local_ids(self, _model_name: str) -> Iterator[str]:
        """Yield the ids lazily, so a failure fires on iteration as with a paged query."""
        self.calls.append("ids")
        if isinstance(self.existing, Exception):
            raise self.existing
        yield from self.existing


SNAPSHOT_ROWS: list[dict[str, Any]] = [
    {"name": "device-a", "description": "a", "local_id": "L1"},
    {"name": "device-b", "description": "b", "local_id": "L2"},
]


def _warm_potenda(tmp_path: Path, destination: Adapter, rows: list[dict[str, Any]] | None = None) -> Potenda:
    """A `Potenda` whose previous run holds a side-B snapshot of `rows` (`SNAPSHOT_ROWS`) and a safe cursor."""
    rows = SNAPSHOT_ROWS if rows is None else rows
    prev_run = tmp_path / "2026-05-17T10-00-00Z"
    prev_run.mkdir(parents=True)
    write_resource_side(
        run_dir=prev_run,
        side="B",
        resource="InfraDevice",
        rows=rows,
        source_ids=[str(row["name"]) for row in rows],
        extract_ts=datetime(2026, 5, 17, 10, tzinfo=UTC),
        metadata=destination_identity_metadata(ambiguous=False),
    )
    (prev_run / "run.json").write_text(json.dumps({"status": "applied"}))
    # A full plan, so the count of `full_resync_every` allows the next plan to read warm.
    (prev_run / "read-modes.json").write_text(json.dumps({"A": "full", "B": "full"}))
    (prev_run / "schema-sub-hash.txt").write_text("HASHFIXED")
    (prev_run / "cursors.json").write_text(json.dumps({"B": {"InfraDevice": "safe-v1:TIMESTAMP:2026-05-17T10:00:00Z"}}))
    config = SimpleNamespace(diffsync_flags=[], incremental=None, name="test-sync", schema_mapping=[])
    potenda = Potenda(
        source=_PlainDestination(),
        destination=destination,
        config=config,  # ty: ignore[invalid-argument-type]
        top_level=["InfraDevice"],
        concurrent_load=False,
    )
    potenda.force_full_extract = False
    potenda.run_dir = tmp_path / "run-current"
    potenda.run_dir.mkdir(parents=True)
    potenda.cache_root = tmp_path
    potenda._schema_subhash = "HASHFIXED"
    return potenda


def test_engine_reads_a_kind_warm_and_applies_a_rename(tmp_path: Path) -> None:
    """A rename in the changed nodes leaves one record under the new identity, with no full read."""
    destination = _IdOnlyDestination(deltas=[{"name": "device-a2", "local_id": "L1"}], existing=["L1", "L2"])
    potenda = _warm_potenda(tmp_path, destination)

    potenda.load_one_side(side="B", adapter=destination)

    assert _stored(destination) == {"device-a2": "L1", "device-b": "L2"}
    assert destination.calls == ["delta", "ids"]
    assert potenda._side_full_extract["B"] is False


def test_engine_drops_a_node_missing_from_the_id_only_read(tmp_path: Path) -> None:
    """A node the id-only read does not return was deleted, so its record is dropped."""
    destination = _IdOnlyDestination(existing=["L1"])
    potenda = _warm_potenda(tmp_path, destination)

    potenda.load_one_side(side="B", adapter=destination)

    assert _stored(destination) == {"device-a": "L1"}
    assert "model_loader" not in destination.calls
    assert potenda._side_full_extract["B"] is False


@pytest.mark.parametrize(
    "existing",
    [pytest.param([], id="no-id"), pytest.param(RuntimeError("refused"), id="failed-read")],
)
def test_engine_reads_in_full_when_the_id_only_read_fails_or_returns_nothing(
    tmp_path: Path, existing: list[str] | Exception
) -> None:
    """No id while the snapshot held records, or a failed id-only read, sends the kind to a full read."""
    destination = _IdOnlyDestination(existing=existing)
    potenda = _warm_potenda(tmp_path, destination)

    potenda.load_one_side(side="B", adapter=destination)

    assert _stored(destination) == {"full-1": "F1", "full-2": "F2"}
    assert destination.calls == ["delta", "ids", "model_loader"]
    assert potenda._side_full_extract["B"] is True


class _ConfirmingDestination(_IdOnlyDestination):
    """A destination that also confirms, by a second read, which missing node ids have no node."""

    def __init__(self, *, existing: list[str], still_missing: set[Any] | Exception) -> None:
        super().__init__(existing=existing)
        self.still_missing = still_missing
        self.asked: list[set[str]] = []

    def confirm_missing_local_ids(self, _model_name: str, local_ids: Iterable[str]) -> set[Any]:
        self.calls.append("confirm")
        self.asked.append(set(local_ids))
        if isinstance(self.still_missing, Exception):
            raise self.still_missing
        return self.still_missing


THREE_ROWS: list[dict[str, Any]] = [*SNAPSHOT_ROWS, {"name": "device-c", "description": "c", "local_id": "L3"}]


def test_engine_keeps_a_record_whose_node_the_confirmation_read_finds(tmp_path: Path) -> None:
    """A node the id-only read skipped, but that exists, keeps its record and the kind stays warm."""
    destination = _ConfirmingDestination(existing=["L1"], still_missing=set())
    potenda = _warm_potenda(tmp_path, destination)

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert _stored(destination) == {"device-a": "L1", "device-b": "L2"}
    assert destination.calls == ["delta", "ids", "confirm"]
    assert destination.asked == [{"L2"}]
    assert _device_kind_reads(events) == [("warm", "changed nodes only")]


@pytest.mark.parametrize(
    "still_missing",
    [
        pytest.param({"3", "1"}, id="text-ids"),
        pytest.param({3, 1}, id="integer-ids"),
    ],
)
def test_engine_drops_only_the_confirmed_missing_nodes(tmp_path: Path, still_missing: set[Any]) -> None:
    """Only a missing node the confirmation read also misses is dropped; an id it names that was not missing is kept."""
    rows = [{**row, "local_id": row["local_id"].removeprefix("L")} for row in THREE_ROWS]
    destination = _ConfirmingDestination(existing=["1"], still_missing=still_missing)
    potenda = _warm_potenda(tmp_path, destination, rows)

    potenda.load_one_side(side="B", adapter=destination)

    assert _stored(destination) == {"device-a": "1", "device-b": "2"}
    assert destination.asked == [{"2", "3"}]
    assert "model_loader" not in destination.calls


def test_engine_reads_in_full_when_the_confirmation_read_fails(tmp_path: Path) -> None:
    """A failed confirmation read sends the kind to a full read, as a failed id-only read does."""
    destination = _ConfirmingDestination(existing=["L1"], still_missing=RuntimeError("refused"))
    potenda = _warm_potenda(tmp_path, destination)

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert destination.calls == ["delta", "ids", "confirm", "model_loader"]
    assert _stored(destination) == {"full-1": "F1", "full-2": "F2"}
    assert _device_kind_reads(events) == [("full", "id-only read failed")]


def test_engine_sends_no_confirmation_read_when_no_node_is_missing(tmp_path: Path) -> None:
    destination = _ConfirmingDestination(existing=["L1", "L2"], still_missing=RuntimeError("not expected"))
    potenda = _warm_potenda(tmp_path, destination)

    potenda.load_one_side(side="B", adapter=destination)

    assert destination.calls == ["delta", "ids"]
    assert _stored(destination) == {"device-a": "L1", "device-b": "L2"}


def test_default_confirm_missing_local_ids_returns_the_given_ids() -> None:
    """The default hook trusts the id-only read: every missing id is confirmed."""
    assert _BareAdapter().confirm_missing_local_ids("InfraDevice", ["id-1", "id-2"]) == {"id-1", "id-2"}


def test_engine_reads_in_full_on_an_identity_collision(tmp_path: Path) -> None:
    """A collision discards the kind's records; the store then holds the full read's records only."""
    destination = _IdOnlyDestination(deltas=[{"name": "device-b", "local_id": "L3"}], existing=["L1", "L2", "L3"])
    potenda = _warm_potenda(tmp_path, destination)

    potenda.load_one_side(side="B", adapter=destination)

    assert _stored(destination) == {"full-1": "F1", "full-2": "F2"}
    assert destination.calls == ["delta", "model_loader"]
    assert potenda._side_full_extract["B"] is True


def _device_kind_reads(events: Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """The mode and reason of the `Kind read` line of the devices."""
    return [
        (event["mode"], event["reason"])
        for event in events
        if event.get("event") == "Kind read" and event["kind"] == "InfraDevice"
    ]


def test_engine_reads_in_full_when_the_id_only_read_returns_an_unknown_id(tmp_path: Path) -> None:
    """A node id that no record carries after the merge is a node the snapshot missed, so the kind reads in full."""
    destination = _IdOnlyDestination(existing=["L1", "L2", "L9"])
    potenda = _warm_potenda(tmp_path, destination)

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert destination.calls == ["delta", "ids", "model_loader"]
    assert _stored(destination) == {"full-1": "F1", "full-2": "F2"}
    assert _device_kind_reads(events) == [("full", "id-only read found unknown ids")]
    assert potenda._side_full_extract["B"] is True


def test_engine_compares_integer_node_ids_as_text(tmp_path: Path) -> None:
    """Node ids the id-only read yields as integers match the records' text ids: nothing dropped, the kind stays warm."""
    rows = [{"name": "device-a", "local_id": "1"}, {"name": "device-b", "local_id": "2"}]
    destination = _IdOnlyDestination(existing=[1, 2])  # ty: ignore[invalid-argument-type]
    potenda = _warm_potenda(tmp_path, destination, rows)

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert _stored(destination) == {"device-a": "1", "device-b": "2"}
    assert "model_loader" not in destination.calls
    assert _device_kind_reads(events) == [("warm", "changed nodes only")]


def test_engine_reads_in_full_when_a_stored_record_has_no_local_id(tmp_path: Path) -> None:
    """A snapshot record without a node id cannot be matched with the id-only read, so the kind reads in full."""
    rows = [{"name": "device-a", "local_id": "L1"}, {"name": "device-b", "local_id": None}]
    destination = _IdOnlyDestination(existing=["L1", "L2"])
    potenda = _warm_potenda(tmp_path, destination, rows)

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert "model_loader" in destination.calls
    assert _stored(destination) == {"full-1": "F1", "full-2": "F2"}
    assert _device_kind_reads(events) == [("full", "no local_id")]


@pytest.mark.parametrize(
    "delta",
    [
        pytest.param({"name": "device-a", "description": "new"}, id="known-identity"),
        pytest.param({"name": "device-c"}, id="new-identity"),
    ],
)
def test_engine_reads_in_full_when_a_changed_node_has_no_local_id(tmp_path: Path, delta: dict[str, Any]) -> None:
    """A changed node without a node id, under a stored identity or a new one, sends the kind to a full read."""
    destination = _IdOnlyDestination(deltas=[delta], existing=["L1", "L2"])
    potenda = _warm_potenda(tmp_path, destination)

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert "model_loader" in destination.calls
    assert _stored(destination) == {"full-1": "F1", "full-2": "F2"}
    assert _device_kind_reads(events) == [("full", "no local_id")]


def test_drop_missing_local_ids_keeps_a_record_without_local_id() -> None:
    """A record with no node id is never removed: the id-only read cannot tell whether its node exists."""
    adapter = _ChangedRows(rows=[])
    adapter.add(_Device(name="device-a", local_id="L1"))
    adapter.add(_Device(name="device-b", local_id=None))

    dropped = drop_missing_local_ids(adapter, "InfraDevice", _Device, {"L2"})

    assert dropped == 1
    assert _stored(adapter) == {"device-b": None}


class _IntDevice(DiffSyncModel):
    """A destination model whose `local_id` is an integer, as some adapters return it."""

    _modelname: ClassVar[str] = "InfraDevice"
    _identifiers: ClassVar[tuple[str, ...]] = ("name",)
    _attributes: ClassVar[tuple[str, ...]] = ()

    name: str
    local_id: int | None = None


@pytest.mark.parametrize(
    ("existing", "kept"),
    [
        pytest.param({1, 2}, {"device-a", "device-b"}, id="integer-ids"),
        pytest.param({"1"}, {"device-a"}, id="text-ids"),
    ],
)
def test_drop_missing_local_ids_compares_node_ids_as_text(existing: set[Any], kept: set[str]) -> None:
    """Integer and text node ids match on both sides: the read's ids and the records' `local_id`."""
    adapter = _ChangedRows(rows=[])
    adapter.add(_IntDevice(name="device-a", local_id=1))
    adapter.add(_IntDevice(name="device-b", local_id=2))

    drop_missing_local_ids(adapter, "InfraDevice", _IntDevice, existing)

    assert {item.name for item in adapter.get_all("InfraDevice")} == kept  # ty: ignore[unresolved-attribute]


def test_engine_reads_in_full_without_an_id_only_read(tmp_path: Path) -> None:
    """A destination adapter without `list_existing_local_ids` reads its kinds in full."""
    destination = _PlainDestination(deltas=[{"name": "device-a2", "local_id": "L1"}])
    potenda = _warm_potenda(tmp_path, destination)

    potenda.load_one_side(side="B", adapter=destination)

    assert destination.calls == ["model_loader"]
    assert _stored(destination) == {"full-1": "F1", "full-2": "F2"}
    assert potenda._side_full_extract["B"] is True


# ---------------------------------------------------------------------------------------
# The identity mark, peers that changed identity and the log line (T016)
# ---------------------------------------------------------------------------------------

IDENTITY_KEY = b"infrahub_sync.destination_identity"

# The only reasons the `Kind read` line may carry (data-model.md, "Decision per kind and side").
KIND_READ_REASONS = frozenset(
    {
        "forced full read",
        "no previous run",
        "schema changed",
        "no snapshot",
        "no safe cursor",
        "built-in kind",
        "no local_id",
        "identity ambiguity",
        "no id-only read",
        "identity collision",
        "id-only read failed",
        "id-only read found unknown ids",
        "peer changed identity",
        "changed nodes only",
        # Source side only (the read loop of `_load_source_kinds`).
        "no changed-record read",
        "problems in changed records",
    }
)


class _Site(DiffSyncModel):
    _modelname: ClassVar[str] = "LocationSite"
    _identifiers: ClassVar[tuple[str, ...]] = ("name",)
    _attributes: ClassVar[tuple[str, ...]] = ()

    name: str
    local_id: str | None = None


class _Rack(DiffSyncModel):
    _modelname: ClassVar[str] = "LocationRack"
    _identifiers: ClassVar[tuple[str, ...]] = ("name",)
    _attributes: ClassVar[tuple[str, ...]] = ()

    name: str
    local_id: str | None = None


KIND_ROWS: dict[str, list[dict[str, Any]]] = {
    "LocationSite": [{"name": "site-1", "local_id": "S1"}, {"name": "site-2", "local_id": "S2"}],
    "LocationRack": [{"name": "rack-1", "local_id": "R1"}],
    "InfraDevice": [{"name": "device-a", "description": "a", "local_id": "D1"}],
}


class _KindsDestination(Adapter):
    """A destination of several kinds, each with its own changed nodes, node ids and full read.

    By default the full read and the id-only read return `KIND_ROWS`, the rows of every
    previous snapshot of these tests.
    """

    LocationSite = _Site
    LocationRack = _Rack
    InfraDevice = _Device
    type = "Stub"

    def __init__(
        self,
        *,
        deltas: dict[str, list[dict[str, Any]]] | None = None,
        existing: dict[str, list[str]] | None = None,
        full: dict[str, list[dict[str, Any]]] | None = None,
        no_cursor: frozenset[str] = frozenset(),
    ) -> None:
        super().__init__(name="destination")
        self.calls: list[tuple[str, str]] = []
        self.deltas = deltas or {}
        self.existing = existing or {}
        self.full = full or {}
        self.no_cursor = no_cursor

    def model_loader(self, model_name: str, model: type[DiffSyncModel]) -> None:
        self.calls.append((model_name, "full"))
        for row in self.full.get(model_name, KIND_ROWS[model_name]):
            self.add(model(**row))

    def load(self) -> None:
        for kind in self.top_level:
            self.model_loader(kind, getattr(self, kind))

    def cursor_tier_for(self, _model_name: str) -> CursorTier:  # noqa: PLR6301
        return CursorTier.TIMESTAMP

    def safe_cursor_before_load(self, model_name: str) -> CursorState | None:
        return None if model_name in self.no_cursor else SAFE_CURSOR

    def list_changed_since(self, model_name: str, _cursor: CursorState) -> list[dict[str, Any]]:
        self.calls.append((model_name, "delta"))
        return list(self.deltas.get(model_name, []))

    def list_existing_local_ids(self, model_name: str) -> list[str]:
        if model_name in self.existing:
            return list(self.existing[model_name])
        return [str(row["local_id"]) for row in KIND_ROWS[model_name]]

    def read_in_full(self) -> set[str]:
        """The kinds this read read in full."""
        return {kind for kind, call in self.calls if call == "full"}


def _kinds_config(references: dict[str, str]) -> SyncInstance:
    """A configuration in which each kind of `references` references the kind it names as a peer."""
    return SyncInstance(
        name="peer-kinds",
        directory=".",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="infrahub"),
        schema_mapping=[
            SchemaMappingModel(
                name=kind,
                mapping=kind,
                fields=(
                    [SchemaMappingField(name="peer", mapping="peer", reference=references[kind])]
                    if kind in references
                    else []
                ),
            )
            for kind in KIND_ROWS
        ],
    )


def _kinds_potenda(  # noqa: PLR0913 - one keyword per part of the previous run
    tmp_path: Path,
    destination: Adapter,
    *,
    top_level: list[str],
    references: dict[str, str] | None = None,
    mark: str | None = "unique",
    marks: Mapping[str, str | None] | None = None,
    previous_run: bool = True,
    side: str = "B",
) -> Potenda:
    """A `Potenda` whose previous run holds a marked snapshot and a safe cursor of each kind of `side`.

    `marks` gives a kind its own mark; the other kinds carry `mark`.
    """
    if previous_run:
        prev_run = tmp_path / "2026-05-17T10-00-00Z"
        prev_run.mkdir(parents=True)
        for kind in top_level:
            kind_mark = (marks or {}).get(kind, mark)
            write_resource_side(
                run_dir=prev_run,
                side=side,
                resource=kind,
                rows=KIND_ROWS[kind],
                source_ids=[str(row["name"]) for row in KIND_ROWS[kind]],
                extract_ts=datetime(2026, 5, 17, 10, tzinfo=UTC),
                metadata=None if kind_mark is None else {IDENTITY_KEY.decode(): kind_mark},
            )
        (prev_run / "run.json").write_text(json.dumps({"status": "applied"}))
        # A full plan, so the count of `full_resync_every` allows the next plan to read warm.
        (prev_run / "read-modes.json").write_text(json.dumps({"A": "full", "B": "full"}))
        (prev_run / "schema-sub-hash.txt").write_text("HASHFIXED")
        cursors = dict.fromkeys(top_level, "safe-v1:TIMESTAMP:2026-05-17T10:00:00Z")
        (prev_run / "cursors.json").write_text(json.dumps({side: cursors}))
    potenda = Potenda(
        source=_KindsDestination(),
        destination=destination,
        config=_kinds_config(references or {}),
        top_level=top_level,
        concurrent_load=False,
    )
    potenda.force_full_extract = False
    potenda.run_dir = tmp_path / "run-current"
    potenda.run_dir.mkdir(parents=True)
    potenda.cache_root = tmp_path
    potenda._schema_subhash = "HASHFIXED"
    return potenda


def _kind_reads(events: Sequence[Mapping[str, Any]]) -> list[tuple[str, str, str, str]]:
    """The `Kind read` entries, as (side, kind, mode, reason)."""
    return [
        (event["side"], event["kind"], event["mode"], event["reason"])
        for event in events
        if event.get("event") == "Kind read"
    ]


def test_a_side_b_snapshot_carries_the_unique_mark(tmp_path: Path) -> None:
    """A destination without ambiguities marks each kind's snapshot `unique`."""
    destination = _KindsDestination()
    potenda = _kinds_potenda(tmp_path, destination, top_level=["LocationSite"], previous_run=False)
    destination.load()

    potenda._write_side_snapshot("B", destination)

    metadata = read_schema(str(tmp_path / "run-current" / "B" / "LocationSite.parquet")).metadata or {}
    assert metadata[IDENTITY_KEY] == b"unique"
    assert destination_snapshot_is_unique(run_dir=tmp_path / "run-current", side="B", resource="LocationSite") is True


def test_a_side_b_snapshot_of_an_ambiguous_kind_carries_the_ambiguous_mark(tmp_path: Path) -> None:
    """A kind named by `destination_identity_ambiguities` is marked `ambiguous`; the others `unique`."""
    destination = _KindsDestination()
    destination.destination_identity_ambiguities = [SimpleNamespace(kind="LocationSite")]  # ty: ignore[unresolved-attribute]
    potenda = _kinds_potenda(tmp_path, destination, top_level=["LocationSite", "LocationRack"], previous_run=False)
    destination.load()

    potenda._write_side_snapshot("B", destination)

    site = read_schema(str(tmp_path / "run-current" / "B" / "LocationSite.parquet")).metadata or {}
    rack = read_schema(str(tmp_path / "run-current" / "B" / "LocationRack.parquet")).metadata or {}
    assert (site[IDENTITY_KEY], rack[IDENTITY_KEY]) == (b"ambiguous", b"unique")
    assert destination_snapshot_is_unique(run_dir=tmp_path / "run-current", side="B", resource="LocationSite") is False


def test_a_side_a_snapshot_carries_no_identity_mark(tmp_path: Path) -> None:
    """The identity mark belongs to the destination's snapshots only."""
    source = _KindsDestination()
    potenda = _kinds_potenda(tmp_path, source, top_level=["LocationSite"], previous_run=False)
    source.load()

    potenda._write_side_snapshot("A", source)

    metadata = read_schema(str(tmp_path / "run-current" / "A" / "LocationSite.parquet")).metadata or {}
    assert IDENTITY_KEY not in metadata


@pytest.mark.parametrize("mark", [pytest.param(None, id="no-mark"), pytest.param("ambiguous", id="ambiguous")])
def test_a_snapshot_without_the_unique_mark_reads_in_full(tmp_path: Path, mark: str | None) -> None:
    """A snapshot with no mark, or marked `ambiguous`, sends the kind to a full read."""
    destination = _KindsDestination()
    potenda = _kinds_potenda(tmp_path, destination, top_level=["LocationSite"], mark=mark)

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert destination.calls == [("LocationSite", "full")]
    assert _kind_reads(events) == [("B", "LocationSite", "full", "identity ambiguity")]


@pytest.mark.parametrize(
    "top_level",
    [
        pytest.param(["LocationSite", "InfraDevice"], id="referrer-read-after"),
        pytest.param(["InfraDevice", "LocationSite"], id="referrer-read-before"),
    ],
)
@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"deltas": {"LocationSite": [{"name": "site-1b", "local_id": "S1"}]}}, id="rename"),
        pytest.param({"existing": {"LocationSite": ["S2"]}}, id="drop"),
    ],
)
def test_a_peer_that_changed_identity_sends_its_referrers_to_a_full_read(
    tmp_path: Path, top_level: list[str], change: dict[str, Any]
) -> None:
    """A rename or a drop in a site makes the devices, which reference sites, read in full."""
    destination = _KindsDestination(**change)
    potenda = _kinds_potenda(tmp_path, destination, top_level=top_level, references={"InfraDevice": "LocationSite"})

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert destination.read_in_full() == {"InfraDevice"}
    assert sorted(_kind_reads(events)) == [
        ("B", "InfraDevice", "full", "peer changed identity"),
        ("B", "LocationSite", "warm", "changed nodes only"),
    ]
    assert potenda._side_full_extract["B"] is False


def test_a_peer_unchanged_in_identity_keeps_its_referrers_warm(tmp_path: Path) -> None:
    """A changed node under the same identity renames nothing, so referrers stay warm."""
    destination = _KindsDestination(deltas={"LocationSite": [{"name": "site-1", "local_id": "S1"}]})
    potenda = _kinds_potenda(
        tmp_path, destination, top_level=["LocationSite", "InfraDevice"], references={"InfraDevice": "LocationSite"}
    )

    potenda.load_one_side(side="B", adapter=destination)

    assert destination.read_in_full() == set()


def test_a_peer_read_in_full_with_unchanged_identities_keeps_its_referrers_warm(tmp_path: Path) -> None:
    """A kind read in full (here without a safe cursor) whose nodes kept their identities marks nothing."""
    destination = _KindsDestination(no_cursor=frozenset({"LocationSite"}))
    potenda = _kinds_potenda(
        tmp_path, destination, top_level=["LocationSite", "InfraDevice"], references={"InfraDevice": "LocationSite"}
    )

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert destination.read_in_full() == {"LocationSite"}
    assert sorted(_kind_reads(events)) == [
        ("B", "InfraDevice", "warm", "changed nodes only"),
        ("B", "LocationSite", "full", "no safe cursor"),
    ]


def test_a_peer_read_in_full_whose_identities_moved_sends_its_referrers_to_a_full_read(tmp_path: Path) -> None:
    """A kind read in full on a warm run, whose node S1 now holds another identity, counts as changed."""
    destination = _KindsDestination(
        no_cursor=frozenset({"LocationSite"}),
        full={"LocationSite": [{"name": "site-1b", "local_id": "S1"}, {"name": "site-2", "local_id": "S2"}]},
    )
    potenda = _kinds_potenda(
        tmp_path, destination, top_level=["LocationSite", "InfraDevice"], references={"InfraDevice": "LocationSite"}
    )

    potenda.load_one_side(side="B", adapter=destination)

    assert destination.read_in_full() == {"LocationSite", "InfraDevice"}


def test_a_peer_change_reaches_every_kind_of_a_chain_of_references(tmp_path: Path) -> None:
    """A site renamed: racks reference sites and read in full; their identities moved, so devices follow."""
    destination = _KindsDestination(
        deltas={"LocationSite": [{"name": "site-1b", "local_id": "S1"}]},
        full={"LocationRack": [{"name": "rack-1b", "local_id": "R1"}]},
    )
    potenda = _kinds_potenda(
        tmp_path,
        destination,
        top_level=["LocationSite", "LocationRack", "InfraDevice"],
        references={"LocationRack": "LocationSite", "InfraDevice": "LocationRack"},
    )

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert [call for call in destination.calls if call[1] == "full"] == [
        ("LocationRack", "full"),
        ("InfraDevice", "full"),
    ]
    assert sorted(_kind_reads(events)) == [
        ("B", "InfraDevice", "full", "peer changed identity"),
        ("B", "LocationRack", "full", "peer changed identity"),
        ("B", "LocationSite", "warm", "changed nodes only"),
    ]


def test_a_peer_change_stops_where_identities_did_not_move(tmp_path: Path) -> None:
    """Racks read in full keep their identities, so devices, which reference racks only, stay warm."""
    destination = _KindsDestination(deltas={"LocationSite": [{"name": "site-1b", "local_id": "S1"}]})
    potenda = _kinds_potenda(
        tmp_path,
        destination,
        top_level=["LocationSite", "LocationRack", "InfraDevice"],
        references={"LocationRack": "LocationSite", "InfraDevice": "LocationRack"},
    )

    potenda.load_one_side(side="B", adapter=destination)

    assert destination.read_in_full() == {"LocationRack"}


class _PeerKindsDestination(_KindsDestination):
    """A destination whose devices hold site peers that the configuration maps without `reference`."""

    def peer_kinds_of(self, model_name: str) -> set[str]:  # noqa: PLR6301
        return {"LocationSite"} if model_name == "InfraDevice" else set()


def test_a_peer_kind_the_adapter_names_sends_its_referrers_to_a_full_read(tmp_path: Path) -> None:
    """A site renamed: devices, whose peers the adapter names as sites with no `reference`, read in full."""
    destination = _PeerKindsDestination(deltas={"LocationSite": [{"name": "site-1b", "local_id": "S1"}]})
    potenda = _kinds_potenda(tmp_path, destination, top_level=["LocationSite", "InfraDevice"])

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert destination.read_in_full() == {"InfraDevice"}
    assert sorted(_kind_reads(events)) == [
        ("B", "InfraDevice", "full", "peer changed identity"),
        ("B", "LocationSite", "warm", "changed nodes only"),
    ]


def test_the_default_peer_kinds_of_are_the_referenced_kinds() -> None:
    """Without an override, an adapter's peer kinds of a kind are the kinds its mapping fields reference."""
    adapter = _BareAdapter()
    adapter.config = _kinds_config({"InfraDevice": "LocationSite"})

    assert adapter.peer_kinds_of("InfraDevice") == {"LocationSite"}
    assert adapter.peer_kinds_of("LocationSite") == set()


def test_a_kind_with_an_ambiguous_snapshot_read_in_full_sends_its_referrers_to_a_full_read(tmp_path: Path) -> None:
    """A snapshot of one record for two nodes cannot show a rename of the hidden node, so it counts as changed."""
    destination = _KindsDestination()
    potenda = _kinds_potenda(
        tmp_path,
        destination,
        top_level=["LocationSite", "InfraDevice"],
        references={"InfraDevice": "LocationSite"},
        marks={"LocationSite": "ambiguous"},
    )

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert destination.read_in_full() == {"LocationSite", "InfraDevice"}
    assert sorted(_kind_reads(events)) == [
        ("B", "InfraDevice", "full", "peer changed identity"),
        ("B", "LocationSite", "full", "identity ambiguity"),
    ]


def test_a_kind_without_a_snapshot_read_in_full_keeps_its_referrers_warm(tmp_path: Path) -> None:
    """A kind with no snapshot has no identities to compare, so its referrers stay warm (research R12)."""
    destination = _KindsDestination()
    potenda = _kinds_potenda(
        tmp_path, destination, top_level=["LocationSite", "InfraDevice"], references={"InfraDevice": "LocationSite"}
    )
    (tmp_path / "2026-05-17T10-00-00Z" / "B" / "LocationSite.parquet").unlink()

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert sorted(_kind_reads(events)) == [
        ("B", "InfraDevice", "warm", "changed nodes only"),
        ("B", "LocationSite", "full", "no snapshot"),
    ]


def test_log_one_kind_read_line_per_kind_and_side(tmp_path: Path) -> None:
    """Each kind of a warm side B gets one line, at info, with only the listed reasons."""
    destination = _KindsDestination(no_cursor=frozenset({"LocationRack"}))
    potenda = _kinds_potenda(tmp_path, destination, top_level=["LocationSite", "LocationRack", "InfraDevice"])
    (tmp_path / "2026-05-17T10-00-00Z" / "B" / "InfraDevice.parquet").unlink()

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert sorted(_kind_reads(events)) == [
        ("B", "InfraDevice", "full", "no snapshot"),
        ("B", "LocationRack", "full", "no safe cursor"),
        ("B", "LocationSite", "warm", "changed nodes only"),
    ]
    assert all(event["log_level"] == "info" for event in events if event.get("event") == "Kind read")


def test_log_one_kind_read_line_per_kind_of_a_warm_source(tmp_path: Path) -> None:
    """Each kind of a warm side A without the read loop gets one line, with only the listed reasons."""
    source = _KindsDestination(no_cursor=frozenset({"LocationRack"}))
    potenda = _kinds_potenda(tmp_path, source, top_level=["LocationSite", "LocationRack", "InfraDevice"], side="A")
    (tmp_path / "2026-05-17T10-00-00Z" / "A" / "InfraDevice.parquet").unlink()

    with capture_logs() as events:
        potenda.load_one_side(side="A", adapter=source)

    assert sorted(_kind_reads(events)) == [
        ("A", "InfraDevice", "full", "no snapshot"),
        ("A", "LocationRack", "full", "no safe cursor"),
        ("A", "LocationSite", "warm", "changed nodes only"),
    ]


def test_log_one_kind_read_line_per_kind_for_a_built_in_kind(tmp_path: Path) -> None:
    """A kind whose tier is NONE because its full read asks for metadata logs `built-in kind`."""
    destination = _KindsDestination()
    destination.cursor_tier_for = lambda _kind: CursorTier.NONE  # ty: ignore[invalid-assignment]
    destination._reads_metadata = lambda kind: kind == "LocationSite"  # ty: ignore[unresolved-attribute]
    potenda = _kinds_potenda(tmp_path, destination, top_level=["LocationSite", "LocationRack"])

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    assert sorted(_kind_reads(events)) == [
        ("B", "LocationRack", "full", "no safe cursor"),
        ("B", "LocationSite", "full", "built-in kind"),
    ]


@pytest.mark.parametrize(
    ("forced", "previous_run", "subhash", "reason"),
    [
        pytest.param(True, True, "HASHFIXED", "forced full read", id="forced"),
        pytest.param(False, False, "HASHFIXED", "no previous run", id="no-previous-run"),
        pytest.param(False, True, "HASHOTHER", "schema changed", id="schema-changed"),
    ],
)
@pytest.mark.parametrize("side", ["A", "B"])
def test_log_one_kind_read_line_per_kind_on_the_side_wide_full_read(  # noqa: PLR0913 - one parameter per case column
    tmp_path: Path, side: str, *, forced: bool, previous_run: bool, subhash: str, reason: str
) -> None:
    """A side read in full logs one line per kind, with the side-wide reason."""
    adapter = _KindsDestination()
    potenda = _kinds_potenda(tmp_path, adapter, top_level=["LocationSite", "InfraDevice"], previous_run=previous_run)
    potenda.force_full_extract = forced
    potenda._schema_subhash = subhash

    with capture_logs() as events:
        potenda.load_one_side(side=side, adapter=adapter)

    assert _kind_reads(events) == [
        (side, "LocationSite", "full", reason),
        (side, "InfraDevice", "full", reason),
    ]
    assert potenda._side_full_extract[side] is True


def test_log_kind_read_reasons_are_only_the_listed_ones(tmp_path: Path) -> None:
    """Every reason the `Kind read` lines of a mixed read carry is one of data-model.md."""
    destination = _KindsDestination(
        deltas={"LocationSite": [{"name": "site-1b", "local_id": "S1"}]}, no_cursor=frozenset({"LocationRack"})
    )
    potenda = _kinds_potenda(
        tmp_path,
        destination,
        top_level=["LocationSite", "LocationRack", "InfraDevice"],
        references={"InfraDevice": "LocationSite"},
    )

    with capture_logs() as events:
        potenda.load_one_side(side="B", adapter=destination)

    reads = _kind_reads(events)
    assert len(reads) == 3
    assert {reason for *_, reason in reads} <= KIND_READ_REASONS
