"""Helpers for incremental (changed-since) extraction.

Pure functions only — engine wiring lives in `potenda/__init__.py`.
"""

from __future__ import annotations

import json
from collections.abc import Callable  # noqa: TC003
from datetime import datetime  # noqa: TC003
from typing import TYPE_CHECKING

import structlog

from infrahub_sync.cache.cursors import CursorState, CursorTier
from infrahub_sync.cache.parquet_io import SNAPSHOT_INTERNAL_COLUMNS, read_schema, read_table
from infrahub_sync.cache.sidecars import CursorsFile
from infrahub_sync.plan.reference_candidates import reference_candidates

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from diffsync import Adapter, DiffSyncModel

    from infrahub_sync import SyncConfig

logger = structlog.get_logger(__name__)


_SUCCESS_STATUSES = frozenset({"applied", "dry-run"})


# The file of a run folder that records whether each side read in full (spec 038, FR-018).
READ_MODES_FILE = "read-modes.json"


def successful_run_dirs(cache_root: Path) -> list[Path]:
    """Return every `<run_id>/` whose run.json status is 'applied' or 'dry-run', oldest first."""
    if not cache_root.exists():
        return []
    candidates: list[Path] = []
    for run_dir in cache_root.iterdir():
        if not run_dir.is_dir():
            continue
        run_file = run_dir / "run.json"
        if not run_file.exists():
            continue
        try:
            payload = json.loads(run_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if payload.get("status") in _SUCCESS_STATUSES:
            candidates.append(run_dir)
    return sorted(candidates, key=lambda p: p.name)


def previous_successful_run_dir(cache_root: Path) -> Path | None:
    """Return the most recent `<run_id>/` whose run.json status is
    'applied' or 'dry-run'. Returns None when no such run exists.
    """
    runs = successful_run_dirs(cache_root)
    return runs[-1] if runs else None


def record_read_modes(run_dir: Path, full_by_side: Mapping[str, bool]) -> None:
    """Record in `run_dir` whether each side ("A" and "B") read in full, in one write."""
    if set(full_by_side) != {"A", "B"}:
        msg = f"full_by_side must name sides 'A' and 'B', got {sorted(full_by_side)!r}"
        raise ValueError(msg)
    modes = {side: "full" if full else "incremental" for side, full in full_by_side.items()}
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / READ_MODES_FILE).write_text(json.dumps(modes, sort_keys=True), encoding="utf-8")


def _read_both_sides_in_full(run_dir: Path) -> bool | None:
    """Whether the run read both sides in full.

    None when its read modes are not recorded, or when the record does not name each side
    with `full` or `incremental`.
    """
    path = run_dir / READ_MODES_FILE
    try:
        modes = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if (
        not isinstance(modes, dict)
        or not {"A", "B"} <= modes.keys()
        or any(modes[side] not in {"full", "incremental"} for side in ("A", "B"))
    ):
        return None
    return modes["A"] == "full" and modes["B"] == "full"


def plans_since_full_read(cache_root: Path) -> int | None:
    """Count the successful plans since the last one that read both sides in full.

    Returns 0 when there is no successful plan, or when the latest one read both sides in full.
    Returns None when a successful plan newer than the last full plan does not record its read
    modes (a run of an earlier build), so the count is not known.
    """
    count = 0
    for run_dir in reversed(successful_run_dirs(cache_root)):
        full = _read_both_sides_in_full(run_dir)
        if full is None:
            return None
        if full:
            return count
        count += 1
    return count


def should_use_incremental(
    *,
    prev_run_dir: Path | None,
    current_subhash: str,
    force_full: bool,
    runs_since_full: int = 0,
    cadence: int = 0,
) -> bool:
    """Gate the incremental path. False = full extract.

    Bails out when: the caller asked for a full extract, no prior run exists,
    the cadence threshold is reached, or the schema-subhash changed
    (mapping or destination schema moved under us, so prior snapshot is
    no longer trustworthy).

    ``cadence=0`` disables the cadence check entirely (0 is falsy), and that is
    what every current caller gets: nothing supplies ``runs_since_full`` or
    ``cadence``, because the run counter they compared against is gone. The two
    parameters stay for the caller a durable counter would give this gate.
    """
    if force_full:
        logger.info("Incremental disabled: the caller requested a full extract")
        return False
    if prev_run_dir is None:
        logger.info("Incremental disabled: no prior successful run")
        return False
    if cadence and runs_since_full >= cadence:
        logger.info(
            "Incremental disabled: cadence reached (%d/%d runs since full)",
            runs_since_full,
            cadence,
        )
        return False
    subhash_path = prev_run_dir / "schema-sub-hash.txt"
    if not subhash_path.exists():
        logger.info("Incremental disabled: prior run has no schema-sub-hash.txt")
        return False
    prev_subhash = subhash_path.read_text(encoding="utf-8").strip()
    if prev_subhash != current_subhash:
        logger.info(
            "Incremental disabled: schema-subhash changed (prev=%s, now=%s)",
            prev_subhash,
            current_subhash,
        )
        return False
    return True


def load_cursors(path: Path, *, side: str) -> dict[str, CursorState]:
    """Load ``{model_name: CursorState}`` for the given side.

    Returns an empty dict when the file does not exist or the side has no
    entries yet.  ``side`` must be ``"A"`` or ``"B"``.
    """
    if side not in {"A", "B"}:
        msg = f"side must be 'A' or 'B', got {side!r}"
        raise ValueError(msg)
    raw = CursorsFile.load_or_default(path).cursors.get(side, {})
    out: dict[str, CursorState] = {}
    for model_name, packed in raw.items():
        safe = packed.startswith("safe-v1:")
        tier_name, _, value = packed.removeprefix("safe-v1:").partition(":")
        if tier_name not in CursorTier.__members__:
            # An unknown tier or version prefix (for example from a newer release)
            # is no cursor at all: the resource falls back to a full extraction.
            continue
        tier = CursorTier[tier_name]
        out[model_name] = CursorState(tier=tier, value=value or None, safe=safe)
    return out


def persist_cursors(
    path: Path,
    *,
    side: str,
    cursors: dict[str, CursorState],
) -> None:
    """Merge ``cursors`` into the sidecar for the given side and save.

    Existing entries for other sides (or other models in the same side) are
    preserved.  ``side`` must be ``"A"`` or ``"B"``.
    """
    if side not in {"A", "B"}:
        msg = f"side must be 'A' or 'B', got {side!r}"
        raise ValueError(msg)
    sidecar = CursorsFile.load_or_default(path)
    bucket = sidecar.cursors.setdefault(side, {})
    for model_name, state in cursors.items():
        prefix = "safe-v1:" if state.safe else ""
        bucket[model_name] = f"{prefix}{state.tier.name}:{state.value or ''}"
    sidecar.save()


def required_resource_models(*, adapter: Adapter, side: str) -> dict[str, type[DiffSyncModel]]:
    """Resolve every mapped model before extraction; missing kinds must not look empty."""
    models: dict[str, type[DiffSyncModel]] = {}
    for resource in adapter.top_level:
        model_cls = getattr(adapter, resource, None)
        if model_cls is None:
            msg = f"Cannot load side {side}: required model {resource!r} is missing"
            raise ValueError(msg)
        models[resource] = model_cls
    return models


def snapshot_carries_local_id(*, run_dir: Path, side: str, resource: str) -> bool:
    """Whether one side's snapshot holds the destination node id column.

    Destination snapshots written before plan format 3 carry identifiers and attributes
    only. Hydrating from one rebuilds destination models with no `local_id`, and an update
    derived against such a model has no key — so the caller treats a snapshot without the
    column as a cache miss rather than planning unkeyed updates from it.

    A **missing** snapshot answers `False` as well: there is nothing to hydrate either way,
    and the caller's response — extract the resource in full — is the same.
    """
    parquet_path = run_dir / side / f"{resource}.parquet"
    if not parquet_path.exists():
        return False
    return "local_id" in read_schema(str(parquet_path)).names


# The source snapshot metadata key of an adapter with the read loop (research R22), and its
# values. `complete`: the read of the kind recorded no load report entry and no filtered
# record, and every row carries its source record ID in `local_id`.
SOURCE_READ_METADATA_KEY = "infrahub_sync.source_read"
SOURCE_READ_COMPLETE = "complete"
SOURCE_READ_INCOMPLETE = "incomplete"


def source_snapshot_is_complete(*, run_dir: Path, resource: str) -> bool:
    """Whether the source snapshot of `resource` can rebuild the kind for a warm read.

    Only a snapshot marked `complete` qualifies. A snapshot written before the marker existed
    holds no source record ID and not the records the read left out, so it answers `False`,
    as a missing snapshot does: the caller reads the kind cold.
    """
    parquet_path = run_dir / "A" / f"{resource}.parquet"
    if not parquet_path.exists():
        return False
    metadata = read_schema(str(parquet_path)).metadata or {}
    return metadata.get(SOURCE_READ_METADATA_KEY.encode()) == SOURCE_READ_COMPLETE.encode()


# The destination snapshot metadata key (spec 038, research R6), and its values. `ambiguous`:
# the read that wrote the snapshot found two or more destination nodes of the kind with one
# mapped identity (`destination_identity_ambiguities`), so the snapshot holds one record for them.
DESTINATION_IDENTITY_METADATA_KEY = "infrahub_sync.destination_identity"
DESTINATION_IDENTITY_UNIQUE = "unique"
DESTINATION_IDENTITY_AMBIGUOUS = "ambiguous"


def destination_identity_metadata(*, ambiguous: bool) -> dict[str, str]:
    """The Parquet metadata that marks a destination snapshot's identities `unique` or `ambiguous`."""
    return {
        DESTINATION_IDENTITY_METADATA_KEY: DESTINATION_IDENTITY_AMBIGUOUS if ambiguous else DESTINATION_IDENTITY_UNIQUE
    }


def destination_snapshot_is_unique(*, run_dir: Path, side: str, resource: str) -> bool:
    """Whether the destination snapshot of `resource` is marked `unique`, so the kind may read warm.

    A snapshot marked `ambiguous` hides a node behind another node's record. A snapshot written
    before the mark existed, or a missing snapshot, answers `False` as well: the caller reads
    the kind in full, and its next snapshot carries the mark.
    """
    parquet_path = run_dir / side / f"{resource}.parquet"
    if not parquet_path.exists():
        return False
    metadata = read_schema(str(parquet_path)).metadata or {}
    return metadata.get(DESTINATION_IDENTITY_METADATA_KEY.encode()) == DESTINATION_IDENTITY_UNIQUE.encode()


def snapshot_unique_ids_by_local_id(*, run_dir: Path, side: str, resource: str) -> dict[str, str]:
    """The unique id (`_source_id`) of each record of a snapshot, by its `local_id`.

    Tombstoned rows and rows without `local_id` are left out. A missing snapshot, or one
    without the `local_id` column, answers an empty map.
    """
    if not snapshot_carries_local_id(run_dir=run_dir, side=side, resource=resource):
        return {}
    table = read_table(str(run_dir / side / f"{resource}.parquet"))
    return {
        str(local_id): str(unique_id)
        for local_id, unique_id, tombstone in zip(
            table.column("local_id").to_pylist(),
            table.column("_source_id").to_pylist(),
            table.column("_tombstone").to_pylist(),
            strict=True,
        )
        if local_id is not None and not tombstone
    }


def referenced_kinds(config: SyncConfig | None, kind: str) -> set[str]:
    """Return the peer kinds the mapping fields of `kind` reference.

    A reference to a generic counts as a reference to each mapped concrete kind of that
    generic (`reference_candidates`), since the read stores records under those kinds only.
    """
    return {peer_kind for peer_kinds in reference_candidates(config, kind).values() for peer_kind in peer_kinds}


def hydrate_from_parquet(
    *,
    run_dir: Path,
    side: str,
    resource: str,
    add_row: Callable[[str, dict], None],
) -> tuple[int, datetime | None]:
    """Replay ``<run_dir>/<side>/<resource>.parquet`` into the adapter.

    Calls ``add_row(resource, payload)`` for each non-tombstoned row.
    Returns ``(rows_loaded, max_extract_ts)``. When the file is missing
    returns ``(0, None)``.
    """
    parquet_path = run_dir / side / f"{resource}.parquet"
    if not parquet_path.exists():
        return 0, None

    table = read_table(str(parquet_path))
    if table.num_rows == 0:
        return 0, None

    cols = [c for c in table.column_names if c not in SNAPSHOT_INTERNAL_COLUMNS]
    pylist = table.select(cols).to_pylist()
    extract_ts_col = table.column("_extract_ts").to_pylist()
    tombstones = table.column("_tombstone").to_pylist()

    rows_loaded = 0
    max_ts: datetime | None = None
    for payload, ts, tomb in zip(pylist, extract_ts_col, tombstones, strict=True):
        if tomb:
            continue
        add_row(resource, payload)
        rows_loaded += 1
        if ts is not None and (max_ts is None or ts > max_ts):
            max_ts = ts
    return rows_loaded, max_ts


class WarmReadCollision(Exception):  # noqa: N818  # the name of the spec's contract
    """A changed destination node holds a unique id that a stored record of another node holds.

    The warm read cannot tell which node owns the identity; the engine reads the kind in full,
    which records the ambiguity.
    """

    def __init__(self, resource: str, unique_id: str) -> None:
        super().__init__(f"{resource}: the unique id {unique_id!r} is held by two destination nodes")
        self.resource = resource
        self.unique_id = unique_id


class WarmReadNoLocalId(Exception):  # noqa: N818  # named as `WarmReadCollision`
    """A changed destination node carries no node id (`local_id`).

    The id-only read cannot match the node's record, so the engine reads the kind in full.
    """

    def __init__(self, resource: str, unique_id: str) -> None:
        super().__init__(f"{resource}: the changed node {unique_id!r} carries no local_id")
        self.resource = resource
        self.unique_id = unique_id


def _local_id_of(record: DiffSyncModel) -> str | None:
    """The destination node id a record carries, as text, or None when it carries none.

    An adapter may hold node ids as integers; the text form compares equal to the ids an
    id-only read returns.
    """
    value = getattr(record, "local_id", None)
    text = None if value is None else str(value)
    return text or None


def apply_changed_rows(
    adapter: Adapter,
    resource: str,
    model_cls: type[DiffSyncModel],
    cursor: CursorState,
    *,
    destination: bool = False,
) -> bool:
    """Apply changed rows to the hydrated store without writing to the system.

    Overlap can return cached identifiers repeatedly. The stored object is persisted
    after each change because a store may hand back a detached copy.

    With `destination=True` (side B), each row's `local_id` is matched against the stored
    records of `resource`: a record holding that `local_id` under another unique id is the
    node's old identity and is removed (a rename); a record holding the row's unique id with
    another `local_id` raises `WarmReadCollision` before the store changes, and a row with no
    `local_id` raises `WarmReadNoLocalId` before the store changes for that row. Returns
    whether a record was renamed; always False for a source.
    """
    unique_id_of: dict[str, str] = {}
    if destination:
        for record in adapter.get_all(model_cls):
            local_id = _local_id_of(record)
            if local_id is not None:
                unique_id_of[local_id] = record.get_unique_id()
    renamed = False
    for row in adapter.list_changed_since(resource, cursor):  # ty: ignore[unresolved-attribute]
        item = model_cls(**row)
        row_local_id = _local_id_of(item) if destination else None
        if destination and row_local_id is None:
            raise WarmReadNoLocalId(resource, item.get_unique_id())
        if row_local_id is not None:
            renamed = _replace_old_identity(adapter, resource, model_cls, item, row_local_id, unique_id_of) or renamed
        stored, _ = adapter.update_or_add_model_instance(item)
        if "local_id" in row and hasattr(stored, "local_id"):
            # TODO: type mapped models with their declared local_id field.
            setattr(stored, "local_id", item.local_id)  # noqa: B010  # ty: ignore[unresolved-attribute]
        adapter.update(stored)
        if row_local_id is not None:
            unique_id_of[row_local_id] = item.get_unique_id()
    return renamed


def _replace_old_identity(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    adapter: Adapter,
    resource: str,
    model_cls: type[DiffSyncModel],
    item: DiffSyncModel,
    local_id: str,
    unique_id_of: dict[str, str],
) -> bool:
    """Check a changed destination row against the stored identities, and remove its old record.

    Raises `WarmReadCollision` when another node's record holds the row's unique id. Returns
    whether the node's record under its old unique id was removed. The peer index of a
    `DiffSyncMixin` adapter then no longer names the old unique id: its lookup finds the
    renamed record in the store again.
    """
    unique_id = item.get_unique_id()
    held = adapter.get_or_none(model_cls, unique_id)
    if held is not None:
        held_local_id = _local_id_of(held)
        if held_local_id is not None and held_local_id != local_id:
            raise WarmReadCollision(resource, unique_id)
    old_unique_id = unique_id_of.get(local_id)
    if old_unique_id is None or old_unique_id == unique_id:
        return False
    old = adapter.get_or_none(model_cls, old_unique_id)
    if old is not None:
        adapter.remove(old)
    read_state = getattr(adapter, "_read_state", None)
    if read_state is not None:
        read_state.peer_index.pop((resource, local_id), None)
    return True


def has_record_without_local_id(adapter: Adapter, model_cls: type[DiffSyncModel]) -> bool:
    """Whether a stored record of a destination kind carries no node id (`local_id`)."""
    return any(_local_id_of(record) is None for record in adapter.get_all(model_cls))


def unknown_local_ids(adapter: Adapter, model_cls: type[DiffSyncModel], existing: Iterable[object]) -> set[str]:
    """The node ids of `existing` that no stored record of a destination kind carries.

    Both sides are compared as text. An unknown id is a node the stored records miss.
    """
    known = {_local_id_of(record) for record in adapter.get_all(model_cls)}
    return {str(local_id) for local_id in existing} - known


def stored_local_ids(adapter: Adapter, model_cls: type[DiffSyncModel]) -> set[str]:
    """The node ids, as text, of the stored records of a destination kind that carry one."""
    return {local_id for record in adapter.get_all(model_cls) if (local_id := _local_id_of(record)) is not None}


def drop_missing_local_ids(
    adapter: Adapter,
    resource: str,  # noqa: ARG001  # pylint: disable=unused-argument  # named for the caller's log and symmetry
    model_cls: type[DiffSyncModel],
    existing: Iterable[object],
) -> int:
    """Remove the stored records of a destination kind whose `local_id` is not in `existing`.

    `existing` holds the node ids to keep: the ids the id-only read returned, and the missing
    ids whose node the confirmation read found. A record whose node is not among them was
    deleted since the previous plan. Both sides are compared as text. A record with no
    `local_id` is never removed: the id-only read cannot tell whether its node exists.
    Returns the number of records removed.
    """
    existing_ids = {str(local_id) for local_id in existing}
    missing = [
        record
        for record in adapter.get_all(model_cls)
        if (local_id := _local_id_of(record)) is not None and local_id not in existing_ids
    ]
    for record in missing:
        adapter.remove(record)
    return len(missing)
