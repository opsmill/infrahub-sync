from __future__ import annotations

import logging
import sys
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from diffsync.enum import DiffSyncFlags
from diffsync.exceptions import ObjectNotFound
from pydantic import ValidationError
from tqdm import tqdm

from infrahub_sync import IncrementalConfig

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime
    from pathlib import Path

    from diffsync import Adapter
    from diffsync.diff import Diff

    from infrahub_sync import SyncInstance


def _has_local_id(model_cls: type) -> bool:
    """Return whether a DiffSync model class declares a `local_id` field."""
    return "local_id" in (getattr(model_cls, "model_fields", None) or {})


def _snapshot_has_local_ids(parquet_path: Path, model_cls: type) -> bool:
    """Return whether a destination snapshot holds the destination id of each of its records.

    A snapshot written before the snapshot carried `local_id` has no such column. Its records
    could not be updated, and their peers not resolved, without reading them again, so the
    kind is then read in full once. A model without a `local_id` field needs no id.
    """
    if not _has_local_id(model_cls) or not parquet_path.exists():
        return True
    from infrahub_sync.cache.parquet_io import read_table

    table = read_table(str(parquet_path))
    if table.num_rows == 0:
        return True
    if "local_id" not in table.column_names:
        return False
    return table.column("local_id").null_count == 0


def _validation_error_summary(exc: ValidationError) -> list[dict[str, Any]]:
    """Return where each validation error is and its type, without the input values (no secret in logs)."""
    return [
        {"loc": error["loc"], "type": error["type"]}
        for error in exc.errors(include_url=False, include_context=False, include_input=False)
    ]


def _merge_changed_records(adapter: Adapter, resource: str, records: Iterable[Any]) -> None:
    """Put the records that changed since the cursor in place of those the snapshot loaded.

    A changed record replaces the snapshot's record with the same unique id whole, `local_id`
    included: merging only its attributes would keep the id of a node that was deleted and
    created again with the same identifiers. When the change edited an identifier, the
    snapshot's record has another unique id but the same `local_id`: it is removed too, so one
    node does not become two records.
    """
    by_local_id: dict[str, Any] | None = None
    for record in records:
        stale = []
        with suppress(ObjectNotFound):
            stale.append(adapter.get(resource, record.get_unique_id()))
        local_id = getattr(record, "local_id", None)
        if local_id:
            if by_local_id is None:
                by_local_id = {
                    existing.local_id: existing  # ty: ignore[missing-attribute]
                    for existing in adapter.get_all(resource)
                    if getattr(existing, "local_id", None)
                }
            renamed = by_local_id.get(local_id)
            if renamed is not None and renamed.get_unique_id() != record.get_unique_id():
                stale.append(renamed)
            by_local_id[local_id] = record
        for existing in stale:
            # The adapter removes a record by its unique id. An earlier changed record may have
            # removed this record and taken its unique id, as when two nodes swap names, so the
            # record is removed only while the record stored under that unique id is the same
            # node. Compared by `local_id`: a store such as Redis returns a new object each time.
            with suppress(ObjectNotFound):
                current = adapter.get(resource, existing.get_unique_id())
                if getattr(current, "local_id", None) == getattr(existing, "local_id", None):
                    adapter.remove(current)
        adapter.add(record)


class Potenda:
    def __init__(
        self,
        source: Adapter,
        destination: Adapter,
        config: SyncInstance,
        top_level: list[str],
        partition=None,
        show_progress: bool | None = None,
        verbosity: int | None = None,
        tiers: list[set[str]] | None = None,
        run_dir: Path | None = None,
        run_id: str | None = None,
        cache_root: Path | None = None,
        schema_subhash: str = "",
        continue_on_error: bool = False,
        concurrent_load: bool = True,
    ):
        self.top_level = top_level
        self.tiers: list[set[str]] | None = tiers
        self.continue_on_error = continue_on_error
        self.concurrent_load = concurrent_load
        if self.tiers:
            for idx, tier in enumerate(self.tiers):
                logger.info("Potenda tier %d (%d): %s", idx, len(tier), sorted(tier))
        # Cache/run identity — passed at construction so the object is fully
        # valid on return rather than mutated into shape by the caller.
        self.run_dir: Path | None = run_dir
        self.run_id: str | None = run_id
        self.cache_root: Path | None = cache_root
        self._schema_subhash: str = schema_subhash
        self._counts: dict[str, int] = {}
        self._did_full_extract: bool = False
        self._side_extract_ts: dict[str, datetime] = {}
        self._prev_run_resolved: bool = False
        self._prev_run_cached: Path | None = None
        # Runtime toggle set per-command by the CLI just before load.
        self.force_full_extract: bool = False

        self.config = config

        self.source = source
        self.destination = destination

        # diffsync's `Adapter.top_level` is a ClassVar but the library supports per-instance overrides.
        self.source.top_level = top_level  # ty: ignore[invalid-attribute-access]
        self.destination.top_level = top_level  # ty: ignore[invalid-attribute-access]

        # Propagate continue_on_error so adapters can skip bad peers in-loop.
        # Adapters that don't read the attribute just ignore it.
        self.source.continue_on_error = continue_on_error  # ty: ignore[missing-attribute]
        self.destination.continue_on_error = continue_on_error  # ty: ignore[missing-attribute]

        self.partition = partition
        self.progress_bar = None
        self.show_progress = show_progress if show_progress is not None else sys.stderr.isatty()

        if verbosity is not None:
            logging.getLogger("diffsync").setLevel(verbosity)

        # Combine DiffSyncFlags from the configuration. `config` is typed as
        # SyncInstance but tests pass None — guard explicitly.
        self.flags: DiffSyncFlags = DiffSyncFlags.NONE
        if self.config is not None:
            for flag in self.config.diffsync_flags or []:
                self.flags |= flag if isinstance(flag, DiffSyncFlags) else DiffSyncFlags[flag]

        # Fallback to `SKIP_UNMATCHED_DST` if nothing is define
        if self.flags == DiffSyncFlags.NONE:
            self.flags = DiffSyncFlags.SKIP_UNMATCHED_DST

    @property
    def schema_subhash(self) -> str:
        """Return the schema sub-hash of this run, or an empty string when the schema was not available."""
        return self._schema_subhash

    def _print_callback(self, stage: str, elements_processed: int, total_models: int):
        """Callback for DiffSync progress tracking."""
        if self.show_progress:
            if self.progress_bar is None:
                self.progress_bar = tqdm(total=total_models, desc=stage, unit="models")

            self.progress_bar.n = elements_processed
            self.progress_bar.refresh()

            if elements_processed == total_models:
                self.progress_bar.close()
                self.progress_bar = None
        elif elements_processed == total_models:
            logger.info("%s: %d/%d models processed", stage, elements_processed, total_models)

    def _previous_run(self) -> Path | None:
        """Cached lookup of the most recent successful run dir.

        Called once per side load — recompute is wasteful since both sides
        share the same cache_root and the answer is invariant within a run.
        """
        if not self._prev_run_resolved:
            from infrahub_sync.cache.incremental import previous_successful_run_dir

            self._prev_run_cached = previous_successful_run_dir(self.cache_root) if self.cache_root else None
            self._prev_run_resolved = True
        return self._prev_run_cached

    def _write_side_snapshot(self, side: str, adapter: Adapter, extract_ts: datetime | None = None) -> None:
        """Write the snapshot of one side, stamped `extract_ts`, or the current time when it is None.

        The cursor that the next warm run starts from is this stamp.
        """
        if not self.run_dir:
            return
        from datetime import datetime, timezone

        from infrahub_sync.cache.parquet_io import write_resource_side

        extract_ts = extract_ts or datetime.now(timezone.utc)
        # Remember when this side started loading so persist_cursors_for_run
        # can anchor a cursor for resources whose snapshot is empty (e.g. the
        # destination on a fresh Infrahub — nothing exists pre-sync, but the
        # next warm run still needs a cursor to query `_updated_at__gte` from).
        self._side_extract_ts[side] = extract_ts
        for kind in adapter.top_level:
            records = list(adapter.get_all(kind))
            # Include both identifiers AND attributes so hydrate_from_parquet
            # can reconstruct a complete payload — without identifiers, replaying
            # a row through `model_cls(**payload)` fails pydantic validation for
            # any required identifier field. `get_identifiers` is guarded for
            # adapter stubs that don't implement it; falling back to just
            # attributes is what the pre-fix behavior did.
            rows = [
                {
                    **(r.get_identifiers() if hasattr(r, "get_identifiers") else {}),
                    **r.get_attrs(),
                    # The destination id of the record: a warm run updates a node and resolves
                    # its peers by this id, without reading them again.
                    **({"local_id": getattr(r, "local_id", None)} if _has_local_id(type(r)) else {}),
                }
                for r in records
            ]
            source_ids = [r.get_unique_id() for r in records]
            if side == "A":
                self._counts[kind] = len(records)
            write_resource_side(
                run_dir=self.run_dir,
                side=side,
                resource=kind,
                rows=rows,
                source_ids=source_ids,
                extract_ts=extract_ts,
            )

    def load_one_side(self, *, side: str, adapter: Adapter) -> None:
        """Load one side, choosing incremental vs full based on cursors.

        Falls back to the legacy full-extract path (``adapter.load()``) when
        there is no prior successful run, the schema-subhash mismatches, or
        the caller asked for ``--full-extract``.
        """
        from infrahub_sync.cache.cursors import CursorTier
        from infrahub_sync.cache.incremental import (
            hydrate_from_parquet,
            load_cursors,
            should_use_incremental,
        )
        from infrahub_sync.cache.sidecars import RunCounterFile

        cache_root = self.cache_root
        prev_run = self._previous_run()

        inc_config = self.config.incremental if self.config else None
        cadence = inc_config.full_resync_every if inc_config else IncrementalConfig().full_resync_every

        runs_since_full = 0
        if cache_root is not None:
            counter = RunCounterFile.load_or_default(cache_root / "run-counter.json")
            runs_since_full = counter.runs_since_full

        use_inc = should_use_incremental(
            prev_run_dir=prev_run,
            current_subhash=self._schema_subhash,
            force_full=self.force_full_extract,
            runs_since_full=runs_since_full,
            cadence=cadence,
        )

        # OR-accumulate so the second side cannot silently overwrite the
        # first side's True (persist_baseline_counts resets the run-counter
        # only when no side ran the incremental path).
        self._did_full_extract = self._did_full_extract or (not use_inc)

        if not use_inc or prev_run is None:
            adapter.load()
            return

        def _add(model_name: str, payload: dict, _adapter: Adapter = adapter) -> None:
            model_cls = getattr(_adapter, model_name)
            _adapter.add(model_cls(**payload))

        cursors = load_cursors(prev_run / "cursors.json", side=side)
        for resource in adapter.top_level:
            tier_supported = adapter.cursor_tier_for(resource)  # ty: ignore[missing-attribute]
            cursor = cursors.get(resource)
            model_cls = getattr(adapter, resource, None)
            if model_cls is None:
                continue
            if cursor is None or tier_supported is CursorTier.NONE:
                reason = "cursor tier NONE" if tier_supported is CursorTier.NONE else "no cursor in prior run"
                logger.info("Incremental disabled: %s (side=%s, resource=%s)", reason, side, resource)
                adapter.model_loader(model_name=resource, model=model_cls)  # ty: ignore[missing-attribute]
                continue

            if side == "B" and not _snapshot_has_local_ids(prev_run / side / f"{resource}.parquet", model_cls):
                logger.info(
                    "Incremental disabled: prior snapshot has no destination ids (side=%s, resource=%s)",
                    side,
                    resource,
                )
                adapter.model_loader(model_name=resource, model=model_cls)  # ty: ignore[missing-attribute]
                continue

            hydrate_from_parquet(
                run_dir=prev_run,
                side=side,
                resource=resource,
                add_row=_add,
            )
            changed = adapter.list_changed_since(resource, cursor)  # ty: ignore[missing-attribute]
            try:
                records = [model_cls(**row) for row in changed]
            except ValidationError as exc:
                # The snapshot's record of that node may no longer be valid either, and whether an
                # invalid record is skipped or fails the load is the adapter's rule: its full read
                # of the kind decides, as on a cold run.
                logger.warning(
                    "Incremental disabled: a changed record fails validation (side=%s, resource=%s, errors=%s)",
                    side,
                    resource,
                    _validation_error_summary(exc),
                )
                for existing in list(adapter.get_all(resource)):
                    adapter.remove(existing)
                adapter.model_loader(model_name=resource, model=model_cls)  # ty: ignore[missing-attribute]
                continue
            _merge_changed_records(adapter, resource, records)

    def source_load(self):
        from datetime import datetime, timezone

        try:
            logger.info("Load: Importing data from %s", self.source)
            # The source snapshot is stamped with the time its load started, so the next warm run
            # also reads the records that changed in the source while this load ran.
            load_started = datetime.now(timezone.utc)
            self.load_one_side(side="A", adapter=self.source)
            self._write_side_snapshot("A", self.source, extract_ts=load_started)
        except Exception as exc:
            msg = f"An error occurred while loading {self.source}: {exc!s}"
            raise ValueError(msg) from exc

    def destination_load(self):
        try:
            logger.info("Load: Importing data from %s", self.destination)
            self.load_one_side(side="B", adapter=self.destination)
            self._write_side_snapshot("B", self.destination)
        except Exception as exc:
            msg = f"An error occurred while loading {self.destination}: {exc!s}"
            raise ValueError(msg) from exc

    def load_both_sides(self) -> None:
        """Load source and destination.

        When ``self.concurrent_load`` is True (the default), the two loads
        run on a 2-thread ``ThreadPoolExecutor`` since they hit independent
        services, write to independent ``DiffSyncStore``s, and write to
        disjoint cache subdirectories. Roughly halves wall-clock time on
        real APIs.

        When ``self.concurrent_load`` is False, falls back to sequential
        execution (``source_load`` then ``destination_load``) — useful when
        a custom adapter isn't thread-safe.

        Exceptions from either side are surfaced: the first failure to
        complete is re-raised, just like the sequential path would do.
        """
        if not self.concurrent_load:
            self.source_load()
            self.destination_load()
            return

        from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait

        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="potenda-load") as pool:
            src_fut = pool.submit(self.source_load)
            dst_fut = pool.submit(self.destination_load)
            wait([src_fut, dst_fut], return_when=FIRST_EXCEPTION)
            # Surface the failure (if any). Both futures have run or are
            # being cancelled by the pool's shutdown. ``.result()`` re-raises.
            for fut in (src_fut, dst_fut):
                fut.result()

    def load(self):
        try:
            self.load_both_sides()
        except Exception as exc:
            msg = f"An error occurred while loading the sync: {exc!s}"
            raise ValueError(msg) from exc

    def diff(self) -> Diff:
        logger.info("Diff: Comparing data from %s to %s", self.source, self.destination)
        self.progress_bar = None
        return self.destination.diff_from(self.source, flags=self.flags, callback=self._print_callback)

    def sync(self, diff: Diff | None = None):
        logger.info("Sync: Importing data from %s to %s based on Diff", self.source, self.destination)
        self.progress_bar = None
        return self.destination.sync_from(self.source, diff=diff, flags=self.flags, callback=self._print_callback)

    def _diff_to_rows(self, diff: Any) -> list[dict[str, str]]:
        """Materialize a diffsync.Diff into plan-row dicts (one per change).

        Pulled out so sync_in_tiers can accumulate rows across per-tier
        diffs before writing a single plan.parquet for the whole run.
        """
        import json

        rows: list[dict[str, str]] = []
        children = getattr(diff, "children", None) or {}
        for resource, elements_by_name in children.items():
            # `elements_by_name` is the diffsync `{name: DiffElement}` mapping.
            for element in elements_by_name.values():
                action = getattr(element, "action", None) or ""
                if not action:
                    # Skip elements with no actionable change (no-op).
                    continue
                attrs_diffs = element.get_attrs_diffs() if hasattr(element, "get_attrs_diffs") else {}
                old_attrs = attrs_diffs.get("-") or {}
                new_attrs = attrs_diffs.get("+") or {}
                rows.append(
                    {
                        "action": action,
                        "resource": resource,
                        "source_id": getattr(element, "name", "") or "",
                        "dest_id": "",
                        "attribute": "",
                        "old_value": json.dumps(old_attrs, sort_keys=True, default=str) if old_attrs else "",
                        "new_value": json.dumps(new_attrs, sort_keys=True, default=str) if new_attrs else "",
                        "owner": "",
                        "skip_reason": "",
                        "conflict_class": "",
                    }
                )
        return rows

    def write_plan(self, diff: Any) -> None:
        """Serialize the diffsync Diff into <run_dir>/plan.parquet."""
        if not self.run_dir:
            return
        from infrahub_sync.cache.parquet_io import write_plan

        write_plan(run_dir=self.run_dir, rows=self._diff_to_rows(diff))

    def apply_plan(self) -> None:
        """Dispatch each row in plan.parquet to the destination adapter.

        The destination's `apply_cached_row(*, resource, action, source_id,
        attribute, new_value)` method is expected to perform the actual
        write. Adapters that don't implement it yet will raise
        AttributeError; the operator is told to fall back to `sync`.
        """
        from infrahub_sync.cache.parquet_io import read_plan

        if not self.run_dir:
            msg = "Potenda.apply_plan requires run_dir to be set."
            raise ValueError(msg)
        if not hasattr(self.destination, "apply_cached_row"):
            msg = (
                f"Destination adapter {type(self.destination).__name__} does "
                "not implement apply_cached_row. Use `infrahub-sync sync` "
                "until the adapter is upgraded."
            )
            raise NotImplementedError(msg)
        apply_cached_row = getattr(self.destination, "apply_cached_row")
        table = read_plan(run_dir=self.run_dir)
        for i in range(table.num_rows):
            apply_cached_row(
                resource=table.column("resource")[i].as_py(),
                action=table.column("action")[i].as_py(),
                source_id=table.column("source_id")[i].as_py(),
                attribute=table.column("attribute")[i].as_py(),
                new_value=table.column("new_value")[i].as_py(),
            )

    def persist_cursors_for_run(self, *, side: str) -> None:
        """Walk the run_dir snapshot files for `side`, compute per-resource
        cursors (max `_extract_ts`), and persist into `<run_dir>/cursors.json`.
        """
        if not self.run_dir:
            return
        import pyarrow.compute as pc

        from infrahub_sync.cache.cursors import CursorState, CursorTier
        from infrahub_sync.cache.incremental import persist_cursors
        from infrahub_sync.cache.parquet_io import read_table

        side_dir = self.run_dir / side
        if not side_dir.exists():
            return

        adapter = self.source if side == "A" else self.destination
        fallback_ts = self._side_extract_ts.get(side)
        cursors: dict[str, CursorState] = {}
        for parquet_path in side_dir.glob("*.parquet"):
            resource = parquet_path.stem
            tier = adapter.cursor_tier_for(resource)  # ty: ignore[missing-attribute]
            if tier is CursorTier.NONE:
                continue
            table = read_table(str(parquet_path))
            if table.num_rows == 0:
                # Empty snapshot (e.g. destination on a fresh Infrahub).
                # Anchor the cursor to when this side started loading so the
                # next warm run's `_updated_at__gte=<cursor>` picks up
                # whatever this run wrote afterwards.
                if fallback_ts is not None:
                    cursors[resource] = CursorState(tier=tier, value=fallback_ts.isoformat())
                continue
            max_ts = pc.max(table.column("_extract_ts")).as_py()  # ty: ignore[missing-attribute]
            cursors[resource] = CursorState(tier=tier, value=max_ts.isoformat())

        if cursors:
            persist_cursors(self.run_dir / "cursors.json", side=side, cursors=cursors)

    def record_run_state(self, *, wrote: bool) -> None:
        """Record what the next warm run starts from, after a successful sync.

        When the sync wrote, the destination is snapshotted again, so the next warm run
        starts from the state after the writes and not from the state before them. The
        source was final when it was loaded. Then the cursors of both sides are persisted.
        """
        if wrote:
            self._write_side_snapshot("B", self.destination)
        self.persist_cursors_for_run(side="A")
        self.persist_cursors_for_run(side="B")

    def persist_baseline_counts(self) -> None:
        """Write the source-side row counts to the canonical baseline file.

        Called only after a successful sync — a failed run must not poison
        the baseline. Also bumps run-counter.json toward the cadence
        threshold (or resets it to zero if this run was a full extract).
        """
        if not self.run_dir:
            return
        from infrahub_sync.cache.paths import cache_root_for
        from infrahub_sync.cache.sidecars import RowcountsFile, RunCounterFile

        root = cache_root_for(self.config.name if self.config else "_unknown")
        counts_file = RowcountsFile.load_or_default(root / "last-successful-rowcounts.json")
        for k, v in self._counts.items():
            counts_file.set(k, v)
        counts_file.save()

        counter = RunCounterFile.load_or_default(root / "run-counter.json")
        if self._did_full_extract:
            counter.runs_since_full = 0
        else:
            counter.runs_since_full += 1
        counter.save()

    def check_rowcount_guardrail(self, *, allow_drop: bool) -> None:
        if not self.run_dir or not self.config:
            return
        from infrahub_sync.cache.guardrails import RowcountGuardrail
        from infrahub_sync.cache.paths import cache_root_for
        from infrahub_sync.cache.sidecars import RowcountsFile

        root = cache_root_for(self.config.name)
        baseline = RowcountsFile.load_or_default(root / "last-successful-rowcounts.json")
        guard = RowcountGuardrail(previous=baseline.counts, allow_drop=allow_drop)
        for resource, current in self._counts.items():
            guard.check(resource, current=current)

    def sync_in_tiers(self, *, parallel: bool = False, allow_rowcount_drop: bool = False) -> None:
        """Run diff+sync one tier at a time.

        When `parallel=False`, falls back to the existing serial pathway.
        When `parallel=True`, narrows the destination's top_level to each
        tier in turn and runs them sequentially. Aggregates per-tier diff
        rows into a single plan.parquet so `apply` and operators can
        review the whole change set.
        """
        if not self.tiers:
            self.load_both_sides()
            self.check_rowcount_guardrail(allow_drop=allow_rowcount_drop)
            diff = self.diff()
            self.write_plan(diff)
            wrote = diff.has_diffs()
            if wrote:
                self.sync(diff=diff)
            self.persist_baseline_counts()
            self.record_run_state(wrote=wrote)
            return

        self.load_both_sides()
        self.check_rowcount_guardrail(allow_drop=allow_rowcount_drop)
        saved_top = self.destination.top_level
        aggregated_rows: list[dict[str, str]] = []
        any_writes = False
        try:
            for idx, tier in enumerate(self.tiers):
                tier_list = sorted(tier)
                logger.info("Sync tier %d (%d): %s", idx, len(tier), tier_list)
                self.destination.top_level = tier_list  # ty: ignore[invalid-attribute-access]
                diff = self.diff()
                aggregated_rows.extend(self._diff_to_rows(diff))
                if diff.has_diffs():
                    self.sync(diff=diff)
                    any_writes = True
        finally:
            self.destination.top_level = saved_top  # ty: ignore[invalid-attribute-access]

        if self.run_dir:
            from infrahub_sync.cache.parquet_io import write_plan as _write_plan_file

            _write_plan_file(run_dir=self.run_dir, rows=aggregated_rows)
        self.persist_baseline_counts()
        self.record_run_state(wrote=any_writes)
        _ = parallel  # reserved for diffsync v3 thread fan-out; see backport doc
