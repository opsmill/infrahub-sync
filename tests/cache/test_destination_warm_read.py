"""The warm read of a destination kind (spec 038)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, ClassVar

import pytest
from diffsync import Adapter, DiffSyncModel

from infrahub_sync import DiffSyncMixin
from infrahub_sync.cache.cursors import CursorState, CursorTier
from infrahub_sync.cache.incremental import WarmReadCollision, apply_changed_rows, drop_missing_local_ids
from infrahub_sync.cache.parquet_io import write_resource_side
from infrahub_sync.potenda import Potenda

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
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


def _warm_potenda(tmp_path: Path, destination: Adapter) -> Potenda:
    """A `Potenda` whose previous run holds a side-B snapshot of `SNAPSHOT_ROWS` and a safe cursor."""
    prev_run = tmp_path / "2026-05-17T10-00-00Z"
    prev_run.mkdir(parents=True)
    write_resource_side(
        run_dir=prev_run,
        side="B",
        resource="InfraDevice",
        rows=SNAPSHOT_ROWS,
        source_ids=[str(row["name"]) for row in SNAPSHOT_ROWS],
        extract_ts=datetime(2026, 5, 17, 10, tzinfo=UTC),
    )
    (prev_run / "run.json").write_text(json.dumps({"status": "applied"}))
    (prev_run / "schema-sub-hash.txt").write_text("HASHFIXED")
    (prev_run / "cursors.json").write_text(json.dumps({"B": {"InfraDevice": "safe-v1:TIMESTAMP:2026-05-17T10:00:00Z"}}))
    config = SimpleNamespace(diffsync_flags=[], incremental=None, name="test-sync")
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


def test_engine_reads_in_full_on_an_identity_collision(tmp_path: Path) -> None:
    """A collision discards the kind's records; the store then holds the full read's records only."""
    destination = _IdOnlyDestination(deltas=[{"name": "device-b", "local_id": "L3"}], existing=["L1", "L2", "L3"])
    potenda = _warm_potenda(tmp_path, destination)

    potenda.load_one_side(side="B", adapter=destination)

    assert _stored(destination) == {"full-1": "F1", "full-2": "F2"}
    assert destination.calls == ["delta", "model_loader"]
    assert potenda._side_full_extract["B"] is True


def test_engine_reads_in_full_without_an_id_only_read(tmp_path: Path) -> None:
    """A destination adapter without `list_existing_local_ids` reads its kinds in full."""
    destination = _PlainDestination(deltas=[{"name": "device-a2", "local_id": "L1"}])
    potenda = _warm_potenda(tmp_path, destination)

    potenda.load_one_side(side="B", adapter=destination)

    assert destination.calls == ["model_loader"]
    assert _stored(destination) == {"full-1": "F1", "full-2": "F2"}
    assert potenda._side_full_extract["B"] is True
