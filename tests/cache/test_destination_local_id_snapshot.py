"""The warm-incremental path must carry the destination's `local_id` across runs.

An update operation is keyed by the destination object's Infrahub `id`, and derivation reads
that id off the destination model's `local_id`. A live destination load sets it, but the
warm path rebuilt destination models **without** it: the snapshot persisted identifiers and
attributes only, and the runtime model defaults `local_id` to `None`. A warm run would then
have found no id for an update it had every other reason to derive.

So side B's snapshot carries `local_id` as its own column. It is never conflated with the
engine-controlled `_source_id`: that column is DiffSync's unique-id string, which is a
different thing from the destination's node id and is not usable as a write key.

A snapshot written before this change has no such column. That is treated as a cache miss
for the destination side — the destination is fully extracted and the reason is logged —
rather than as a plan that silently derives unkeyed updates.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

from diffsync import Adapter, DiffSyncModel

from infrahub_sync.cache.cursors import CursorState, CursorTier
from infrahub_sync.cache.incremental import destination_identity_metadata, hydrate_from_parquet
from infrahub_sync.cache.parquet_io import write_resource_side
from infrahub_sync.plan.derive import operations_from_diff
from infrahub_sync.potenda import Potenda

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

DESTINATION_ID = "18d52a8a-7e7d-9bf5-3967-c51149d169da"


class _Device(DiffSyncModel):
    """A destination model shaped like a generated one: it carries `local_id`."""

    _modelname: ClassVar[str] = "InfraDevice"
    _identifiers: ClassVar[tuple[str, ...]] = ("name",)
    _attributes: ClassVar[tuple[str, ...]] = ("description",)

    name: str
    description: str | None = None
    local_id: str | None = None


class _StubAdapter(Adapter):
    """An adapter that records which load path the engine chose for it."""

    InfraDevice = _Device
    top_level: ClassVar[list[str]] = ["InfraDevice"]
    type = "Stub"

    def __init__(self, *, name: str, deltas: list[dict] | None = None) -> None:
        super().__init__(name=name)
        self.calls: list[tuple[str, object]] = []
        self.deltas = deltas or []

    def model_loader(self, model_name: str, model: Any) -> None:  # noqa: ANN401, ARG002
        self.calls.append(("model_loader", model_name))

    def load(self) -> None:
        self.calls.append(("full_load", None))

    def cursor_tier_for(self, _model_name: str) -> CursorTier:  # noqa: PLR6301
        return CursorTier.TIMESTAMP

    def safe_cursor_before_load(self, _model_name: str) -> CursorState:  # noqa: PLR6301
        """Provide the synthetic source's guaranteed pre-query bound."""
        return CursorState(tier=CursorTier.TIMESTAMP, value="2026-05-17T10:00:00+00:00", safe=True)

    def list_changed_since(self, _model_name: str, cursor: CursorState) -> list[dict]:
        self.calls.append(("delta", cursor))
        return list(self.deltas)

    def list_existing_local_ids(self, model_name: str) -> list[str]:
        """The id-only read: every stored node still exists, so a warm read drops nothing."""
        return [item.local_id for item in self.get_all(model_name) if item.local_id]  # ty: ignore[unresolved-attribute]


def run_directory(potenda: Potenda) -> Path:
    """`Potenda.run_dir` narrowed: these fixtures always set one."""
    assert potenda.run_dir is not None
    return potenda.run_dir


def make_potenda(tmp_path: Path) -> tuple[Potenda, _StubAdapter, _StubAdapter]:
    """A `Potenda` over two stub adapters, with its run directory prepared."""
    from types import SimpleNamespace

    source = _StubAdapter(name="src")
    destination = _StubAdapter(name="dst")
    config = SimpleNamespace(diffsync_flags=[], incremental=None, name="test-sync")
    potenda = Potenda(
        source=source,
        destination=destination,
        config=config,  # ty: ignore[invalid-argument-type]
        top_level=["InfraDevice"],
        concurrent_load=False,
    )
    potenda.run_dir = tmp_path / "run-current"
    potenda.run_dir.mkdir(parents=True)
    potenda.cache_root = tmp_path
    return potenda, source, destination


def snapshot_columns(run_dir: Path, side: str, resource: str) -> list[str]:
    """The column names of one side's snapshot of one resource."""
    from pyarrow.parquet import read_table

    return list(read_table(str(run_dir / side / f"{resource}.parquet")).column_names)


def write_prior_run(
    tmp_path: Path,
    rows: list[dict[str, object]],
    *,
    source_ids: list[str],
    source_rows: list[dict[str, object]] | None = None,
) -> Path:
    """A completed prior run whose side-B snapshot holds `rows`.

    `source_rows` additionally seeds side A, which the end-to-end case needs: a warm run that
    derives anything has to hydrate **both** sides from the previous run.
    """
    prev_run = tmp_path / "2026-05-17T10-00-00Z"
    prev_run.mkdir(parents=True)
    sides: dict[str, list[dict[str, object]]] = {"B": rows}
    if source_rows is not None:
        sides["A"] = source_rows
    for side, side_rows in sides.items():
        write_resource_side(
            run_dir=prev_run,
            side=side,
            resource="InfraDevice",
            rows=side_rows,
            source_ids=source_ids if side == "B" else [str(row["name"]) for row in side_rows],
            extract_ts=datetime(2026, 5, 17, 10, 0, tzinfo=UTC),
            # A destination snapshot marked `unique` may read warm (spec 038, research R6).
            metadata=destination_identity_metadata(ambiguous=False) if side == "B" else None,
        )
    (prev_run / "run.json").write_text(json.dumps({"status": "applied"}))
    # A full plan, so the count of `full_resync_every` allows the next plan to read warm.
    (prev_run / "read-modes.json").write_text(json.dumps({"A": "full", "B": "full"}))
    (prev_run / "schema-sub-hash.txt").write_text("HASHFIXED")
    cursors = {side: {"InfraDevice": "safe-v1:TIMESTAMP:2026-05-17T10:00:00Z"} for side in sides}
    (prev_run / "cursors.json").write_text(json.dumps(cursors))
    return prev_run


def test_a_destination_snapshot_written_now_retains_local_id(tmp_path: Path) -> None:
    """The recorded destination id has to survive the run boundary to be usable next time."""
    potenda, _source, destination = make_potenda(tmp_path)
    destination.add(_Device(name="device-a", description="first", local_id=DESTINATION_ID))

    potenda._write_side_snapshot("B", destination)

    assert "local_id" in snapshot_columns(run_directory(potenda), "B", "InfraDevice")


def test_the_destination_local_id_is_not_the_diffsync_source_id(tmp_path: Path) -> None:
    """`_source_id` is DiffSync's unique-id string and keys no destination write."""
    potenda, _source, destination = make_potenda(tmp_path)
    destination.add(_Device(name="device-a", description="first", local_id=DESTINATION_ID))

    potenda._write_side_snapshot("B", destination)

    rehydrated: list[dict[str, Any]] = []
    hydrate_from_parquet(
        run_dir=run_directory(potenda),
        side="B",
        resource="InfraDevice",
        add_row=lambda _resource, payload: rehydrated.append(payload),
    )

    assert rehydrated[0]["local_id"] == DESTINATION_ID
    assert rehydrated[0].get("_source_id") is None, "The engine-controlled column must stay out of the payload."


def test_a_warm_destination_load_rebuilds_models_carrying_their_local_id(tmp_path: Path) -> None:
    """The warm path is only safe for updates if the id comes back with the model."""
    potenda, _source, destination = make_potenda(tmp_path)
    potenda._schema_subhash = "HASHFIXED"
    write_prior_run(
        tmp_path,
        [{"name": "device-a", "description": "first", "local_id": DESTINATION_ID}],
        source_ids=["device-a"],
    )

    potenda.load_one_side(side="B", adapter=destination)

    hydrated = destination.get(_Device, "device-a")
    assert isinstance(hydrated, _Device)
    assert hydrated.local_id == DESTINATION_ID
    assert ("full_load", None) not in destination.calls, "A usable snapshot must not force a full extract."


def test_a_snapshot_missing_the_column_despite_a_safe_cursor_forces_a_full_destination_extract(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A destination snapshot with no `local_id` column cannot key updates, so it is a cache miss.

    A genuine pre-change run saved an unqualified cursor, which the safe-cursor gate already
    rejects. This fixture is the other case: a snapshot that lost the column (damaged or
    hand-edited) while its cursor is safe, so the gate accepts it and only this check applies.
    """
    potenda, _source, destination = make_potenda(tmp_path)
    potenda._schema_subhash = "HASHFIXED"
    write_prior_run(tmp_path, [{"name": "device-a", "description": "first"}], source_ids=["device-a"])

    with caplog.at_level("INFO", logger="infrahub_sync"):
        potenda.load_one_side(side="B", adapter=destination)

    assert any(call[0] in {"full_load", "model_loader"} for call in destination.calls), (
        "A snapshot with no local_id column must be re-extracted, not hydrated."
    )
    assert any("local_id" in record.getMessage() for record in caplog.records), (
        "The reason for the re-extract must be logged."
    )


def test_a_source_snapshot_is_unaffected_by_the_destination_column(tmp_path: Path) -> None:
    """Side A keys nothing at the destination, so its snapshot shape does not change."""
    potenda, source, _destination = make_potenda(tmp_path)
    source.add(_Device(name="device-a", description="first", local_id=DESTINATION_ID))

    potenda._write_side_snapshot("A", source)

    assert "local_id" not in snapshot_columns(run_directory(potenda), "A", "InfraDevice")


# ---------------------------------------------------------------------------------------
# End to end: a warm run whose source changed and whose destination did not
# ---------------------------------------------------------------------------------------


def test_a_warm_source_only_change_derives_an_update_carrying_the_hydrated_id(tmp_path: Path) -> None:
    """The join between the two halves, which neither half's own test can settle.

    The snapshot test proves the column survives a write and a hydrate; the derivation test
    proves an update records whatever `local_id` the destination store holds. Between them
    sits the case this change exists for and the one a warm run actually takes: the source
    changed, the destination did **not**, so the destination is never re-read — and the id
    the update is keyed by can only have come from the previous run's snapshot.

    A broken join shows up here as `MissingDestinationIdError`, which is the refusal that
    would have made every warm incremental plan fail.
    """
    potenda, source, destination = make_potenda(tmp_path)
    potenda._schema_subhash = "HASHFIXED"
    write_prior_run(
        tmp_path,
        [{"name": "device-a", "description": "first", "local_id": DESTINATION_ID}],
        source_ids=["device-a"],
        # Side A's snapshot holds nothing for this object, so the only place the source's
        # view of it can come from is its changed-set — which is what makes the destination
        # id the one thing in the derived update that had to survive from the last run.
        source_rows=[],
    )
    # The source moved; the destination did not, so its changed-set is empty.
    source.deltas = [{"name": "device-a", "description": "second"}]
    destination.deltas = []

    potenda.load_one_side(side="A", adapter=source)
    potenda.load_one_side(side="B", adapter=destination)
    operations = operations_from_diff(
        destination.diff_from(source),
        config=None,
        tier_of=lambda _kind: 0,
        source_adapter=source,
        destination_adapter=destination,
    )

    assert [(operation.action, operation.destination_id) for operation in operations] == [("update", DESTINATION_ID)], (
        "The warm update must be keyed by the id the previous run's snapshot carried."
    )
    assert all(call[0] != "full_load" for call in destination.calls), (
        "A usable destination snapshot must not trigger a full extract."
    )
    assert all(call[0] != "model_loader" for call in destination.calls), (
        "Nor a per-resource destination read: the whole point is that the destination is not re-read."
    )
