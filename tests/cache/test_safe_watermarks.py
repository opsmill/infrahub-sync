"""Source-guaranteed watermarks and full extraction when no bound is safe."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from diffsync import Adapter, DiffSyncModel

from infrahub_sync.cache import parquet_io
from infrahub_sync.cache.cursors import CursorState, CursorTier
from infrahub_sync.cache.incremental import load_cursors
from infrahub_sync.cache.parquet_io import read_table
from infrahub_sync.potenda import Potenda


class _Device(DiffSyncModel):
    _modelname: ClassVar[str] = "Device"
    _identifiers: ClassVar[tuple[str, ...]] = ("name",)
    _attributes: ClassVar[tuple[str, ...]] = ("description",)

    name: str
    description: str
    local_id: str | None = None


class _Empty(_Device):
    _modelname: ClassVar[str] = "Empty"


# The source rounds timestamps to seconds. Even a change after the first query
# can therefore equal the truncated source clock at extraction start.
SOURCE_START = datetime(2026, 1, 1, 0, 0, 1, 999999, tzinfo=UTC)
CHANGE_TIME = SOURCE_START.replace(microsecond=0)
SAFE_BOUND = CHANGE_TIME - timedelta(seconds=1)


class _TimestampSource(Adapter):
    Device = _Device
    Empty = _Empty
    top_level: ClassVar[list[str]] = ["Device", "Empty"]

    def __init__(self, rows: dict[str, list[dict]], *, safe: bool, exclusive: bool, mutate: bool) -> None:
        """Initialize synthetic rows, cursor guarantees, and query tracking."""
        super().__init__(name="timestamp-source")
        self.rows = rows
        self.safe = safe
        self.exclusive = exclusive
        self.mutate = mutate
        self.calls: list[tuple[str, object]] = []

    def cursor_tier_for(self, _model_name: str) -> CursorTier:  # noqa: PLR6301
        """Advertise timestamp queries for each synthetic resource."""
        return CursorTier.TIMESTAMP

    def safe_cursor_before_load(self, model_name: str) -> CursorState | None:
        """Return a source bound that accounts for precision and query boundaries."""
        self.calls.append(("bound", model_name))
        # The synthetic source guarantees this bound precedes all changes that
        # can commit after the queries start, including its precision bucket.
        bound = SAFE_BOUND if self.exclusive else CHANGE_TIME
        return CursorState(CursorTier.TIMESTAMP, bound.isoformat(), safe=True) if self.safe else None

    def model_loader(self, model_name: str, model: type[DiffSyncModel]) -> None:
        """Load a resource and optionally change rows during the final query."""
        self.calls.append(("full", model_name))
        for row in self.rows[model_name]:
            self.add(model(**row))
        if self.mutate and model_name == self.top_level[-1]:
            self.rows["Device"][0]["description"] = "new"
            if "Empty" in self.top_level:
                self.rows["Empty"] = [{"name": "appeared", "description": "new", "local_id": "appeared-id"}]

    def load(self) -> None:
        """Load every configured synthetic resource in order."""
        for model_name in self.top_level:
            self.model_loader(model_name, getattr(self, model_name))

    def list_changed_since(self, model_name: str, cursor: CursorState) -> list[dict]:
        """Return repeated changed rows using the configured timestamp boundary."""
        self.calls.append(("delta", cursor))
        assert cursor.value is not None
        bound = datetime.fromisoformat(cursor.value)
        include = bound < CHANGE_TIME if self.exclusive else bound <= CHANGE_TIME
        # Deliberate overlap and repeated rows must update cached objects in memory.
        rows = [dict(row) for row in self.rows[model_name]] if include else []
        return rows + rows

    def list_existing_local_ids(self, model_name: str) -> list[str]:
        """Return the destination ids of the current rows: the id-only read of a warm destination kind."""
        return [row["local_id"] for row in self.rows[model_name] if row.get("local_id")]


def _engine(root: Path, run: str, source: _TimestampSource, side: str) -> Potenda:
    """Build a sequential engine with an isolated run directory."""
    other = _TimestampSource({"Device": [], "Empty": []}, safe=False, exclusive=False, mutate=False)
    pot = Potenda(
        source=source if side == "A" else other,
        destination=source if side == "B" else other,
        config=SimpleNamespace(diffsync_flags=[]),  # ty: ignore[invalid-argument-type]
        top_level=["Device", "Empty"] if "Empty" in source.rows else ["Device"],
        concurrent_load=False,
        run_dir=root / run,
        cache_root=root,
        schema_subhash="matching-schema",
    )
    assert pot.run_dir is not None
    pot.run_dir.mkdir()
    return pot


@pytest.mark.parametrize("side", ["A", "B"])
@pytest.mark.parametrize("multiple_resources", [False, True])
@pytest.mark.parametrize("exclusive", [False, True])
@pytest.mark.parametrize("safe", [False, True])
def test_in_flight_change_is_read_next_run(
    tmp_path: Path, side: str, *, multiple_resources: bool, exclusive: bool, safe: bool
) -> None:
    """Mid-load changes survive precision loss, strict boundaries and clock skew."""
    rows = {"Device": [{"name": "device", "description": "old", "local_id": "original-id"}]}
    if multiple_resources:
        rows["Empty"] = []
    first_source = _TimestampSource(rows, safe=safe, exclusive=exclusive, mutate=True)
    first = _engine(tmp_path, "run-1", first_source, side)
    load_first = first.source_load if side == "A" else first.destination_load
    before_load = datetime.now(UTC)
    load_first()
    assert first_source.get("Device", "device").description == "old"  # ty: ignore[unresolved-attribute]
    first.persist_cursors_for_run(side=side)
    assert first.run_dir is not None
    # The host's diagnostic timestamp is far ahead of the source. It must never
    # become the query bound, even for an empty resource.
    metadata_ts = read_table(str(first.run_dir / side / "Device.parquet")).column("_extract_ts")[0].as_py()
    assert metadata_ts >= before_load
    saved = load_cursors(first.run_dir / "cursors.json", side=side)
    if safe:
        assert set(saved) == set(rows)
        expected_bound = SAFE_BOUND if exclusive else CHANGE_TIME
        assert all(cursor.safe and cursor.value == expected_bound.isoformat() for cursor in saved.values())
    else:
        assert saved == {}
    assert first_source.calls[: len(rows)] == [("bound", resource) for resource in rows]
    (first.run_dir / "schema-sub-hash.txt").write_text("matching-schema")
    (first.run_dir / "run.json").write_text(json.dumps({"status": "dry-run"}))
    # A full plan, so the count of `full_resync_every` allows the next plan to read warm.
    (first.run_dir / "read-modes.json").write_text(json.dumps({"A": "full", "B": "full"}))

    second_source = _TimestampSource(rows, safe=safe, exclusive=exclusive, mutate=False)
    second = _engine(tmp_path, "run-2", second_source, side)
    load_second = second.source_load if side == "A" else second.destination_load
    load_second()
    device = second_source.get("Device", "device")
    assert device.description == "new"  # ty: ignore[unresolved-attribute]
    assert len(second_source.get_all("Device")) == 1
    if side == "B":
        assert device.local_id == "original-id"  # ty: ignore[unresolved-attribute]
    if multiple_resources:
        assert second_source.get("Empty", "appeared").description == "new"  # ty: ignore[unresolved-attribute]
    assert any(call[0] == "delta" for call in second_source.calls) is safe
    assert second._side_full_extract[side] is not safe


def test_failed_load_does_not_persist_a_candidate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Discard the captured source bound when extraction fails."""
    source = _TimestampSource({"Device": []}, safe=True, exclusive=False, mutate=False)
    pot = _engine(tmp_path, "run-1", source, "A")

    def fail() -> None:
        """Raise a synthetic extraction failure."""
        msg = "load failed"
        raise RuntimeError(msg)

    monkeypatch.setattr(source, "load", fail)
    with pytest.raises(ValueError, match="load failed"):
        pot.source_load()
    pot.persist_cursors_for_run(side="A")
    assert pot.run_dir is not None
    assert not (pot.run_dir / "cursors.json").exists()


@pytest.mark.parametrize("side", ["A", "B"])
@pytest.mark.parametrize("stage", ["load", "snapshot"])
@pytest.mark.parametrize("interrupt_type", [KeyboardInterrupt, SystemExit])
def test_interrupted_reload_cannot_advance_cursor_against_retained_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    side: str,
    stage: str,
    interrupt_type: type[BaseException],
) -> None:
    """Reusing a successful run after interruption must retain its safe bound."""
    rows = {"Device": [{"name": "device", "description": "old", "local_id": "original-id"}]}
    source = _TimestampSource(rows, safe=True, exclusive=False, mutate=False)
    first = _engine(tmp_path, "run-1", source, side)
    load = first.source_load if side == "A" else first.destination_load
    load()
    first.persist_cursors_for_run(side=side)
    assert first.run_dir is not None
    cursor_path = first.run_dir / "cursors.json"
    saved_cursors = cursor_path.read_bytes()
    snapshot_path = first.run_dir / side / "Device.parquet"
    saved_snapshot = snapshot_path.read_bytes()
    (first.run_dir / "schema-sub-hash.txt").write_text("matching-schema")
    (first.run_dir / "run.json").write_text(json.dumps({"status": "dry-run"}))
    # A full plan, so the count of `full_resync_every` allows the next plan to read warm.
    (first.run_dir / "read-modes.json").write_text(json.dumps({"A": "full", "B": "full"}))

    rows["Device"][0]["description"] = "new"
    interrupt = interrupt_type("reload interrupted")
    events: list[str] = []

    def reload() -> None:
        """Update the stored row and optionally interrupt extraction."""
        events.append("load")
        row = rows["Device"][0]
        source.update_or_add_model_instance(
            _Device(name=row["name"], description=row["description"], local_id=row["local_id"])
        )
        if stage == "load":
            raise interrupt

    def interrupt_snapshot(**_kwargs: object) -> None:
        """Interrupt snapshot writing before any bytes are written."""
        raise interrupt

    def safe_cursor_before_load(_resource: str) -> CursorState:
        """Record when the bound is taken and return one later than the saved bound."""
        events.append("bound")
        return CursorState(CursorTier.TIMESTAMP, (CHANGE_TIME + timedelta(seconds=10)).isoformat(), safe=True)

    with monkeypatch.context() as patch:
        patch.setattr(source, "safe_cursor_before_load", safe_cursor_before_load)
        patch.setattr(source, "load", reload)
        patch.setattr("infrahub_sync.cache.parquet_io.write_resource_side", interrupt_snapshot)
        with pytest.raises(interrupt_type) as caught:
            load()
        assert caught.value is interrupt

    # A bound taken after the load would cover changes the snapshot never saw. At the
    # load stage the interrupt arrives before such a bound exists, so only the order
    # shows it; at the snapshot stage the bound comes first only when taken before.
    assert events[0] == "bound"
    assert events.index("load") > events.index("bound")

    first.persist_cursors_for_run(side=side)
    assert cursor_path.read_bytes() == saved_cursors
    assert snapshot_path.read_bytes() == saved_snapshot

    next_source = _TimestampSource(rows, safe=True, exclusive=False, mutate=False)
    second = _engine(tmp_path, "run-2", next_source, side)
    load_next = second.source_load if side == "A" else second.destination_load
    load_next()
    assert any(call[0] == "delta" for call in next_source.calls)
    assert next_source.get("Device", "device").description == "new"  # ty: ignore[unresolved-attribute]


def test_forced_full_extract_does_not_request_a_safe_cursor(tmp_path: Path) -> None:
    """Bypass source cursor hooks during forced full extraction."""
    source = _TimestampSource({"Device": []}, safe=True, exclusive=False, mutate=False)
    pot = _engine(tmp_path, "run-1", source, "A")
    pot.force_full_extract = True
    pot.source_load()
    assert source.calls == [("full", "Device")]
    pot.persist_cursors_for_run(side="A")
    assert pot.run_dir is not None
    assert not (pot.run_dir / "cursors.json").exists()

    # The next direct run has no cursor to resume from, so it extracts in full.
    (pot.run_dir / "schema-sub-hash.txt").write_text("matching-schema")
    (pot.run_dir / "run.json").write_text(json.dumps({"status": "dry-run"}))
    # A full plan, so the count of `full_resync_every` allows the next plan to read warm.
    (pot.run_dir / "read-modes.json").write_text(json.dumps({"A": "full", "B": "full"}))
    next_source = _TimestampSource({"Device": []}, safe=True, exclusive=False, mutate=False)
    second = _engine(tmp_path, "run-2", next_source, "A")
    second.source_load()
    assert ("full", "Device") in next_source.calls
    assert not any(call[0] == "delta" for call in next_source.calls)
    assert second._side_full_extract["A"] is True


def test_partial_snapshot_write_keeps_the_old_cursor_usable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Interrupt on the second resource's snapshot write, after the first was rewritten."""
    rows = {
        "Device": [{"name": "device", "description": "old", "local_id": "original-id"}],
        "Empty": [],
    }
    source = _TimestampSource(rows, safe=True, exclusive=False, mutate=False)
    first = _engine(tmp_path, "run-1", source, "A")
    first.source_load()
    first.persist_cursors_for_run(side="A")
    assert first.run_dir is not None
    cursor_path = first.run_dir / "cursors.json"
    saved_cursors = cursor_path.read_bytes()
    (first.run_dir / "schema-sub-hash.txt").write_text("matching-schema")
    (first.run_dir / "run.json").write_text(json.dumps({"status": "dry-run"}))
    # A full plan, so the count of `full_resync_every` allows the next plan to read warm.
    (first.run_dir / "read-modes.json").write_text(json.dumps({"A": "full", "B": "full"}))

    rows["Device"][0]["description"] = "new"
    rows["Empty"] = [{"name": "appeared", "description": "new"}]
    interrupt = KeyboardInterrupt("snapshot interrupted")
    real_write = parquet_io.write_resource_side
    writes: list[str] = []

    def interrupt_second_write(**kwargs: Any) -> None:  # noqa: ANN401
        """Write the first resource, then interrupt on the second."""
        if writes:
            raise interrupt
        writes.append(kwargs["resource"])
        real_write(**kwargs)

    # The interrupted reload reports a different bound than the saved one, so saving
    # the reloaded source's cursor would change cursors.json.
    reloaded = _TimestampSource(rows, safe=True, exclusive=True, mutate=False)
    first.source = reloaded
    with monkeypatch.context() as patch:
        patch.setattr(parquet_io, "write_resource_side", interrupt_second_write)
        with pytest.raises(KeyboardInterrupt) as caught:
            first.source_load()
        assert caught.value is interrupt
    assert writes == ["Device"]
    # Every resource's bound must be taken before the first query.
    assert reloaded.calls[:2] == [("bound", "Device"), ("bound", "Empty")]

    first.persist_cursors_for_run(side="A")
    assert cursor_path.read_bytes() == saved_cursors

    next_source = _TimestampSource(rows, safe=True, exclusive=False, mutate=False)
    second = _engine(tmp_path, "run-2", next_source, "A")
    second.source_load()
    assert any(call[0] == "delta" for call in next_source.calls)
    assert next_source.get("Device", "device").description == "new"  # ty: ignore[unresolved-attribute]
    assert next_source.get("Empty", "appeared").description == "new"  # ty: ignore[unresolved-attribute]


def test_legacy_watermark_is_not_used_even_with_a_safe_source(tmp_path: Path) -> None:
    """Replace an unqualified host watermark with a full extraction."""
    source = _TimestampSource(
        {"Device": [{"name": "device", "description": "old"}]}, safe=True, exclusive=False, mutate=True
    )
    first = _engine(tmp_path, "run-1", source, "A")
    first.source_load()
    assert first.run_dir is not None
    (first.run_dir / "run.json").write_text(json.dumps({"status": "dry-run"}))
    # A full plan, so the count of `full_resync_every` allows the next plan to read warm.
    (first.run_dir / "read-modes.json").write_text(json.dumps({"A": "full", "B": "full"}))
    (first.run_dir / "schema-sub-hash.txt").write_text("matching-schema")
    # An old, host-derived bound can be later than changes the cache never saw.
    (first.run_dir / "cursors.json").write_text(json.dumps({"A": {"Device": "TIMESTAMP:2099-01-01T00:00:00Z"}}))
    second_source = _TimestampSource(source.rows, safe=True, exclusive=False, mutate=False)
    second = _engine(tmp_path, "run-2", second_source, "A")
    second.source_load()
    assert second_source.get("Device", "device").description == "new"  # ty: ignore[unresolved-attribute]
    assert not any(call[0] == "delta" for call in second_source.calls)


@pytest.mark.parametrize("delta_id", [None, "replacement-id"])
def test_an_unkeyable_destination_overlap_reads_the_kind_in_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delta_id: str | None
) -> None:
    """A changed destination row the warm read cannot key sends the kind to a full read; nothing is written.

    A changed row without a destination id cannot be matched with the id-only read, and a
    changed row that carries another destination id under the cached identity is a node deleted
    and created again: the warm read cannot tell which node owns the identity. Either way the
    kind is read in full (spec 038, research R4) and the full read's id and values are kept.
    """
    rows = {"Device": [{"name": "device", "description": "cached", "local_id": "cached-id"}]}
    first_source = _TimestampSource(rows, safe=True, exclusive=False, mutate=False)
    first = _engine(tmp_path, "run-1", first_source, "B")
    first.destination_load()
    first.persist_cursors_for_run(side="B")
    assert first.run_dir is not None
    (first.run_dir / "run.json").write_text(json.dumps({"status": "dry-run"}))
    # A full plan, so the count of `full_resync_every` allows the next plan to read warm.
    (first.run_dir / "read-modes.json").write_text(json.dumps({"A": "full", "B": "full"}))
    (first.run_dir / "schema-sub-hash.txt").write_text("matching-schema")

    source = _TimestampSource(rows, safe=True, exclusive=False, mutate=False)
    second = _engine(tmp_path, "run-2", source, "B")
    delta = {"name": "device", "description": ""}
    if delta_id is not None:
        delta["local_id"] = delta_id
    monkeypatch.setattr(
        source,
        "list_changed_since",
        lambda _resource, _cursor: [{"name": "device", "description": "earlier"}, delta, delta],
    )

    def refuse_write(*_args: object, **_kwargs: object) -> None:
        """Fail if extraction invokes a destination write method."""
        pytest.fail("extraction must not invoke a model write method")

    monkeypatch.setattr(_Device, "update", refuse_write)
    second.destination_load()
    device = source.get("Device", "device")
    assert isinstance(device, _Device)
    assert len(source.get_all("Device")) == 1
    assert device.local_id == "cached-id"
    assert device.description == "cached"
    assert ("full", "Device") in source.calls


def _plan_engine(root: Path, run: str, source: _TimestampSource, destination: _TimestampSource) -> Potenda:
    """Build a real mapped engine that can write and read a saved plan."""
    from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncInstance

    config = SyncInstance(
        name="safe-watermarks",
        directory=str(root),
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="infrahub"),
        order=list(source.rows),
        schema_mapping=[
            SchemaMappingModel(
                name=kind,
                mapping=kind,
                identifiers=["name"],
                fields=[SchemaMappingField(name=field, mapping=field) for field in ("name", "description")],
            )
            for kind in source.rows
        ],
    )
    engine = Potenda(
        source=source,
        destination=destination,
        config=config,
        top_level=list(source.rows),
        concurrent_load=False,
        run_dir=root / run,
        run_id=run,
        cache_root=root,
        schema_subhash="matching-schema",
    )
    assert engine.run_dir is not None
    engine.run_dir.mkdir()
    return engine


def _retain_run(engine: Potenda) -> None:
    """Retain the successful run metadata and explicit direct-caller cursors."""
    assert engine.run_dir is not None
    engine.persist_cursors_for_run(side="A")
    engine.persist_cursors_for_run(side="B")
    (engine.run_dir / "run.json").write_text(json.dumps({"status": "dry-run"}))
    # A full plan, so the count of `full_resync_every` allows the next plan to read warm.
    (engine.run_dir / "read-modes.json").write_text(json.dumps({"A": "full", "B": "full"}))
    (engine.run_dir / "schema-sub-hash.txt").write_text("matching-schema")


@pytest.mark.parametrize(
    ("safe_source", "safe_destination"),
    [(False, False), (True, False), (False, True), (True, True)],
)
def test_complete_fallback_records_delete_proposals_only_when_the_source_is_full(
    tmp_path: Path, *, safe_source: bool, safe_destination: bool
) -> None:
    """Deletes count as computed when the source ran a full extract and the destination is complete.

    A destination read warm is complete: its warm kinds run the id-only read (spec 038, FR-017).
    """
    from infrahub_sync.plan.reader import load_plan_artifact

    deletes_computed = not safe_source
    source_rows = {"Device": [{"name": "device", "description": "unchanged"}]}
    # Destination rows carry their node id, which the id-only read of a warm destination kind returns.
    destination_rows = {
        "Device": [
            {"name": "device", "description": "unchanged", "local_id": "device-id"},
            {"name": "orphan", "description": "destination-only", "local_id": "orphan-id"},
        ]
    }
    first = _plan_engine(
        tmp_path,
        "run-1",
        _TimestampSource(source_rows, safe=safe_source, exclusive=False, mutate=False),
        _TimestampSource(destination_rows, safe=safe_destination, exclusive=False, mutate=False),
    )
    first.load_both_sides()
    first.write_plan(first.diff())
    assert first.run_dir is not None
    full_plan = load_plan_artifact(first.run_dir)
    assert full_plan.manifest.delete_operations_computed is True
    assert len(full_plan.operations) == 1
    _retain_run(first)
    second = _plan_engine(
        tmp_path,
        "run-2",
        _TimestampSource(source_rows, safe=safe_source, exclusive=False, mutate=False),
        _TimestampSource(destination_rows, safe=safe_destination, exclusive=False, mutate=False),
    )
    second.load_both_sides()
    second.write_plan(second.diff())
    assert second.run_dir is not None
    plan = load_plan_artifact(second.run_dir)
    assert second._side_full_extract == {"A": not safe_source, "B": not safe_destination}
    assert plan.manifest.delete_operations_computed is deletes_computed
    deletes = [operation for operation in plan.operations if operation.action == "delete"]
    assert [operation.identity for operation in deletes] == ([{"name": "orphan"}] if deletes_computed else [])
    assert plan.manifest.operations_count == len(deletes)
    assert isinstance(second.destination, _TimestampSource)
    assert [call[0] for call in second.destination.calls] == ["bound", "full" if not safe_destination else "delta"]

    # Identical input encodes identically when deletes are computed, whichever way the
    # destination was read. A warm source changes both the delete disclosure and the checksum.
    assert (plan.manifest.plan_checksum == full_plan.manifest.plan_checksum) is deletes_computed


def test_incremental_source_does_not_claim_source_deletions_were_reconciled(tmp_path: Path) -> None:
    """An object deleted at the source stays in the hydrated cache, so deletes are not computed."""
    from infrahub_sync.plan.reader import load_plan_artifact

    both = {"Device": [{"name": "device", "description": "unchanged"}, {"name": "gone", "description": "x"}]}
    first = _plan_engine(
        tmp_path,
        "run-1",
        _TimestampSource({k: list(v) for k, v in both.items()}, safe=True, exclusive=False, mutate=False),
        _TimestampSource({k: list(v) for k, v in both.items()}, safe=False, exclusive=False, mutate=False),
    )
    first.load_both_sides()
    _retain_run(first)

    remaining = {"Device": [both["Device"][0]]}
    second = _plan_engine(
        tmp_path,
        "run-2",
        _TimestampSource(remaining, safe=True, exclusive=False, mutate=False),
        _TimestampSource({k: list(v) for k, v in both.items()}, safe=False, exclusive=False, mutate=False),
    )
    second.load_both_sides()
    second.write_plan(second.diff())
    assert second.run_dir is not None
    plan = load_plan_artifact(second.run_dir)
    assert second._side_full_extract == {"A": False, "B": True}
    assert {d.get_unique_id() for d in second.source.get_all("Device")} == {"device", "gone"}
    assert plan.manifest.delete_operations_computed is False


@pytest.mark.parametrize("snapshot_state", ["missing", "empty"])
def test_source_snapshot_cache_miss_does_not_delete_existing_objects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, snapshot_state: str
) -> None:
    """An absent cache requires a full query; a valid empty cache can use a delta."""
    from infrahub_sync.plan.reader import load_plan_artifact

    rows = {"Device": [{"name": "device", "description": "unchanged"}], "Empty": []}
    first_source_rows = rows if snapshot_state == "missing" else {"Device": [], "Empty": []}
    first = _plan_engine(
        tmp_path,
        "run-1",
        _TimestampSource(first_source_rows, safe=True, exclusive=False, mutate=False),
        _TimestampSource(rows, safe=False, exclusive=False, mutate=False),
    )
    first.load_both_sides()
    _retain_run(first)
    assert first.run_dir is not None
    assert load_cursors(first.run_dir / "cursors.json", side="A")["Device"].safe
    if snapshot_state == "missing":
        (first.run_dir / "A" / "Device.parquet").unlink()

    source = _TimestampSource(rows, safe=True, exclusive=False, mutate=False)
    # The existing Device has not changed since the saved cursor. A missing
    # baseline plus an empty delta must not reconstruct an empty source store.
    if snapshot_state == "missing":
        monkeypatch.setattr(source, "list_changed_since", lambda _resource, _cursor: [])
    second = _plan_engine(
        tmp_path,
        "run-2",
        source,
        _TimestampSource(rows, safe=False, exclusive=False, mutate=False),
    )
    second.load_both_sides()
    second.write_plan(second.diff())
    assert second.run_dir is not None
    plan = load_plan_artifact(second.run_dir)
    assert plan.manifest.delete_operations_computed is False
    assert plan.operations == []
    assert len(source.get_all("Device")) == 1
    assert (("full", "Device") in source.calls) is (snapshot_state == "missing")
    # Empty is still incremental; a single full resource does not make A full.
    assert second._side_full_extract == {"A": False, "B": True}


def test_empty_snapshots_choose_delta_for_source_and_full_for_destination(tmp_path: Path) -> None:
    """An empty source snapshot keeps its qualified cursor; an empty destination snapshot has no local_id."""
    empty = {"Device": [], "Empty": []}
    first = _plan_engine(
        tmp_path,
        "run-1",
        _TimestampSource(empty, safe=True, exclusive=False, mutate=False),
        _TimestampSource(empty, safe=True, exclusive=False, mutate=False),
    )
    first.load_both_sides()
    _retain_run(first)
    source = _TimestampSource(empty, safe=True, exclusive=False, mutate=False)
    destination = _TimestampSource(empty, safe=True, exclusive=False, mutate=False)
    second = _plan_engine(tmp_path, "run-2", source, destination)
    second.load_both_sides()

    assert all(call[0] != "full" for call in source.calls)
    assert [call[0] for call in source.calls].count("delta") == 2
    assert [call for call in destination.calls if call[0] == "full"] == [("full", "Device"), ("full", "Empty")]
    assert all(call[0] != "delta" for call in destination.calls)
    assert second._side_full_extract == {"A": False, "B": True}


@pytest.mark.parametrize("side", ["A", "B"])
def test_missing_required_model_refuses_before_resource_queries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, side: str
) -> None:
    """A missing source model cannot become an apparently absent source kind."""
    rows = {"Device": [{"name": "device", "description": "unchanged"}], "Empty": []}
    first = _plan_engine(
        tmp_path,
        "run-1",
        _TimestampSource(rows, safe=False, exclusive=False, mutate=False),
        _TimestampSource(rows, safe=False, exclusive=False, mutate=False),
    )
    first.load_both_sides()
    _retain_run(first)
    second = _plan_engine(
        tmp_path,
        "run-2",
        _TimestampSource(rows, safe=False, exclusive=False, mutate=False),
        _TimestampSource(rows, safe=False, exclusive=False, mutate=False),
    )
    adapter = second.source if side == "A" else second.destination
    assert isinstance(adapter, _TimestampSource)
    monkeypatch.setattr(adapter, "Empty", None)
    with pytest.raises(ValueError, match="required model 'Empty' is missing"):
        second.load_both_sides()
    assert all(call[0] == "bound" for call in adapter.calls)
    assert second._side_full_extract[side] is False
    second.persist_cursors_for_run(side=side)
    assert second.run_dir is not None
    assert not (second.run_dir / "cursors.json").exists()
    assert not (second.run_dir / "plan").exists()


@pytest.mark.parametrize("side", ["A", "B"])
def test_failed_resource_fallback_is_not_marked_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, side: str
) -> None:
    """One successful resource cannot certify a failed multi-resource extraction."""
    rows = {"Device": [], "Empty": []}
    first = _plan_engine(
        tmp_path,
        "run-1",
        _TimestampSource(rows, safe=False, exclusive=False, mutate=False),
        _TimestampSource(rows, safe=False, exclusive=False, mutate=False),
    )
    first.load_both_sides()
    _retain_run(first)
    source = _TimestampSource(rows, safe=True, exclusive=False, mutate=False)
    second = _engine(tmp_path, "run-2", source, side)
    completed: list[str] = []

    def fail_later_resource(model_name: str, model: type[DiffSyncModel]) -> None:  # noqa: ARG001
        """Fail the later resource after recording the first successful query."""
        if model_name == "Empty":
            msg = "later resource failed"
            raise RuntimeError(msg)
        completed.append(model_name)

    monkeypatch.setattr(source, "model_loader", fail_later_resource)
    load = second.source_load if side == "A" else second.destination_load
    with pytest.raises(ValueError, match="later resource failed"):
        load()
    assert completed == ["Device"]
    assert second._side_full_extract[side] is False
    second.persist_cursors_for_run(side=side)
    assert second.run_dir is not None
    assert not (second.run_dir / "cursors.json").exists()


@pytest.mark.parametrize("packed", ["safe-v2:TIMESTAMP:2026-01-01T00:00:00+00:00", "safe-v1:UNKNOWN:x"])
def test_unknown_cursor_version_or_tier_is_no_cursor(tmp_path: Path, packed: str) -> None:
    """Fail safe: an unrecognised cursor entry is dropped so the resource loads in full."""
    path = tmp_path / "cursors.json"
    path.write_text(json.dumps({"A": {"Device": packed}}))
    assert load_cursors(path, side="A") == {}
