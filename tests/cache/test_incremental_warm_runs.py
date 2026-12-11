"""A warm incremental run starts from the destination ids that the previous run recorded."""

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from diffsync import Adapter, DiffSyncModel

from infrahub_sync.cache.cursors import CursorState, CursorTier
from infrahub_sync.cache.incremental import load_cursors
from infrahub_sync.cache.parquet_io import read_table, write_resource_side
from infrahub_sync.potenda import Potenda

SUBHASH = "MATCH"
CURSOR_TS = datetime(2026, 5, 17, 10, tzinfo=timezone.utc)


class _Device(DiffSyncModel):
    _modelname: ClassVar[str] = "InfraDevice"
    _identifiers: ClassVar[tuple[str, ...]] = ("name",)
    _attributes: ClassVar[tuple[str, ...]] = ("description",)

    name: str
    description: str | None = None
    local_id: str | None = None


class _Destination(Adapter):
    InfraDevice = _Device
    top_level: ClassVar[list[str]] = ["InfraDevice"]
    type = "Stub"

    def __init__(self, *, deltas: list[dict] | None = None) -> None:
        super().__init__(name="dst")
        self.calls: list[str] = []
        self.deltas = deltas or []

    def model_loader(self, model_name: str, model: Any) -> None:  # noqa: ANN401, ARG002
        self.calls.append("model_loader")

    def load(self) -> None:
        self.calls.append("full_load")

    def cursor_tier_for(self, _model_name: str) -> CursorTier:  # noqa: PLR6301
        return CursorTier.TIMESTAMP

    def list_changed_since(self, _model_name: str, _cursor: CursorState) -> list[dict]:
        self.calls.append("delta")
        return list(self.deltas)


def _potenda(
    tmp_path: Path,
    destination: Adapter,
    run_id: str = "run-current",
    *,
    source: Adapter | None = None,
    continue_on_error: bool = False,
) -> Potenda:
    config = SimpleNamespace(diffsync_flags=[], incremental=None, name="test-sync")
    pot = Potenda(
        # An adapter with no record is falsy (`Adapter.__len__`), so `or` would replace it.
        source=source if source is not None else _Destination(),
        destination=destination,
        config=config,  # ty: ignore[invalid-argument-type]
        top_level=["InfraDevice"],
        show_progress=False,
        concurrent_load=False,
        run_dir=tmp_path / run_id,
        cache_root=tmp_path,
        schema_subhash=SUBHASH,
        continue_on_error=continue_on_error,
    )
    assert pot.run_dir is not None
    pot.run_dir.mkdir(parents=True)
    return pot


def _previous_run(tmp_path: Path, rows: list[dict]) -> None:
    prev = tmp_path / "20260517T1000-00000000"
    prev.mkdir()
    (prev / "run.json").write_text(json.dumps({"status": "applied"}))
    (prev / "schema-sub-hash.txt").write_text(SUBHASH)
    (prev / "cursors.json").write_text(json.dumps({"B": {"InfraDevice": f"TIMESTAMP:{CURSOR_TS.isoformat()}"}}))
    write_resource_side(
        run_dir=prev,
        side="B",
        resource="InfraDevice",
        rows=rows,
        source_ids=[row["name"] for row in rows],
        extract_ts=CURSOR_TS,
    )


def test_the_snapshot_records_the_destination_id_of_each_record(tmp_path: Path) -> None:
    destination = _Destination()
    destination.add(_Device(name="leaf1", description="a", local_id="id-1"))
    pot = _potenda(tmp_path, destination)

    pot.record_run_state(wrote=True)

    assert pot.run_dir is not None
    table = read_table(str(pot.run_dir / "B" / "InfraDevice.parquet"))
    assert table.column("local_id").to_pylist() == ["id-1"]


def test_a_warm_run_restores_the_destination_ids(tmp_path: Path) -> None:
    _previous_run(tmp_path, [{"name": "leaf1", "description": "a", "local_id": "id-1"}])
    destination = _Destination()
    pot = _potenda(tmp_path, destination)

    pot.load_one_side(side="B", adapter=destination)

    assert destination.calls == ["delta"]
    assert getattr(destination.get("InfraDevice", "leaf1"), "local_id", None) == "id-1"


def test_a_snapshot_without_destination_ids_reads_the_kind_in_full(tmp_path: Path) -> None:
    _previous_run(tmp_path, [{"name": "leaf1", "description": "a"}])
    destination = _Destination()
    pot = _potenda(tmp_path, destination)

    pot.load_one_side(side="B", adapter=destination)

    assert destination.calls == ["model_loader"]


def test_a_changed_record_replaces_the_one_of_the_snapshot(tmp_path: Path) -> None:
    _previous_run(tmp_path, [{"name": "leaf1", "description": "old", "local_id": "id-1"}])
    destination = _Destination(deltas=[{"name": "leaf1", "description": "new", "local_id": "id-1"}])
    pot = _potenda(tmp_path, destination)

    pot.load_one_side(side="B", adapter=destination)

    records = destination.get_all("InfraDevice")
    assert [(r.get_unique_id(), r.get_attrs()["description"]) for r in records] == [("leaf1", "new")]


def test_a_node_created_again_with_the_same_identifiers_takes_its_new_id(tmp_path: Path) -> None:
    _previous_run(tmp_path, [{"name": "leaf1", "description": "a", "local_id": "id-old"}])
    destination = _Destination(deltas=[{"name": "leaf1", "description": "a", "local_id": "id-new"}])
    pot = _potenda(tmp_path, destination)

    pot.load_one_side(side="B", adapter=destination)

    assert [getattr(r, "local_id", None) for r in destination.get_all("InfraDevice")] == ["id-new"]


def test_a_renamed_node_stays_one_record(tmp_path: Path) -> None:
    _previous_run(tmp_path, [{"name": "leaf1", "description": "a", "local_id": "id-1"}])
    destination = _Destination(deltas=[{"name": "leaf1-renamed", "description": "a", "local_id": "id-1"}])
    pot = _potenda(tmp_path, destination)

    pot.load_one_side(side="B", adapter=destination)

    assert [r.get_unique_id() for r in destination.get_all("InfraDevice")] == ["leaf1-renamed"]


@pytest.mark.parametrize(
    ("snapshot", "deltas", "expected"),
    [
        pytest.param(
            [{"name": "leaf1", "local_id": "id-1"}],
            [{"name": "leaf1", "local_id": "id-2"}, {"name": "leaf1-renamed", "local_id": "id-1"}],
            [("leaf1", "id-2"), ("leaf1-renamed", "id-1")],
            id="renamed-and-its-name-taken-by-a-new-node",
        ),
        pytest.param(
            [{"name": "leaf1", "local_id": "id-1"}, {"name": "leaf2", "local_id": "id-2"}],
            [{"name": "leaf2", "local_id": "id-1"}, {"name": "leaf1", "local_id": "id-2"}],
            [("leaf1", "id-2"), ("leaf2", "id-1")],
            id="two-nodes-swap-names",
        ),
    ],
)
def test_a_changed_record_that_takes_the_name_of_a_replaced_record_is_kept(
    tmp_path: Path, snapshot: list[dict], deltas: list[dict], expected: list[tuple[str, str]]
) -> None:
    _previous_run(tmp_path, snapshot)
    destination = _Destination(deltas=deltas)
    pot = _potenda(tmp_path, destination)

    pot.load_one_side(side="B", adapter=destination)

    records = destination.get_all("InfraDevice")
    assert sorted((r.get_unique_id(), getattr(r, "local_id", None)) for r in records) == expected


class _CopyingDestination(_Destination):
    """A destination whose store returns a new object on each lookup, as the Redis store does."""

    def get(self, obj: Any, identifier: Any) -> Any:  # noqa: ANN401
        return super().get(obj, identifier).model_copy()


@pytest.mark.parametrize(
    ("snapshot", "deltas", "expected"),
    [
        pytest.param(
            [{"name": "leaf1", "description": "old", "local_id": "id-1"}],
            [{"name": "leaf1", "description": "new", "local_id": "id-1"}],
            [("leaf1", "id-1")],
            id="changed-attribute",
        ),
        pytest.param(
            [{"name": "leaf1", "local_id": "id-1"}, {"name": "leaf2", "local_id": "id-2"}],
            [{"name": "leaf2", "local_id": "id-1"}, {"name": "leaf1", "local_id": "id-2"}],
            [("leaf1", "id-2"), ("leaf2", "id-1")],
            id="two-nodes-swap-names",
        ),
    ],
)
def test_changed_records_replace_the_snapshot_when_the_store_returns_copies(
    tmp_path: Path, snapshot: list[dict], deltas: list[dict], expected: list[tuple[str, str]]
) -> None:
    _previous_run(tmp_path, snapshot)
    destination = _CopyingDestination(deltas=deltas)
    pot = _potenda(tmp_path, destination)

    pot.load_one_side(side="B", adapter=destination)

    records = destination.get_all("InfraDevice")
    assert sorted((r.get_unique_id(), getattr(r, "local_id", None)) for r in records) == expected


@pytest.mark.parametrize("continue_on_error", [False, True])
def test_a_changed_record_that_fails_validation_reads_the_kind_in_full(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, *, continue_on_error: bool
) -> None:
    """The full read drops the snapshot's record and applies the adapter's own rule for invalid records."""
    _previous_run(tmp_path, [{"name": "leaf1", "description": "a", "local_id": "id-1"}])
    # The node lost its name: a required peer of an identifier was skipped, for example.
    destination = _Destination(deltas=[{"description": "do-not-log-me", "local_id": "id-1"}])
    pot = _potenda(tmp_path, destination, continue_on_error=continue_on_error)

    pot.load_one_side(side="B", adapter=destination)

    assert destination.calls == ["delta", "model_loader"]
    assert destination.get_all("InfraDevice") == []
    assert "fails validation" in caplog.text
    assert "do-not-log-me" not in caplog.text


class _TimedSource(_Destination):
    """A source whose full load records the time it ran."""

    loaded_at: datetime | None = None

    def load(self) -> None:
        self.loaded_at = datetime.now(timezone.utc)
        self.add(_Device(name="leaf1"))


def test_the_source_cursor_is_the_time_its_load_started(tmp_path: Path) -> None:
    """A record changed in the source while the load runs is read again by the next warm run."""
    source = _TimedSource()
    pot = _potenda(tmp_path, _Destination(), source=source)

    pot.source_load()
    pot.persist_cursors_for_run(side="A")

    assert pot.run_dir is not None
    cursor = load_cursors(pot.run_dir / "cursors.json", side="A")["InfraDevice"]
    assert cursor.value is not None
    assert source.loaded_at is not None
    assert datetime.fromisoformat(cursor.value) <= source.loaded_at


def test_the_run_state_persists_the_cursors_of_both_sides(tmp_path: Path) -> None:
    destination = _Destination()
    destination.add(_Device(name="leaf1", local_id="id-1"))
    pot = _potenda(tmp_path, destination)
    pot.source.add(_Device(name="leaf1"))
    pot.source_load()

    pot.record_run_state(wrote=True)

    assert pot.run_dir is not None
    cursors = json.loads((pot.run_dir / "cursors.json").read_text())
    assert set(cursors["A"]) == {"InfraDevice"}
    assert set(cursors["B"]) == {"InfraDevice"}
