# Implementation plan: read only the changed nodes of an Infrahub destination

**Branch** `038-infrahub-incremental-read`, cut from `origin/feature/v3-develop` with the four
large-group commits applied (`a62433912`, `fc24a8138`, `6b19274e2`, `6d37e277a`).
[Specification](spec.md) · [Research](research.md) · [Stored data](data-model.md) ·
[Contract](contracts/warm-destination-read.md) · [Acceptance guide](quickstart.md).

## Summary

The engine's warm read of a destination exists but is reached only by tests, and for an
Infrahub destination it is incomplete: the adapter refuses it while metadata is read, its
changed-node read skips the full read's selection and paging, a renamed or deleted node leaves a
stale record, and a warm read hides identity ambiguities. Infrahub gives no safe cursor, so the
product keeps full reads (spec, decision of 2026-12-11).

The plan makes the warm path correct for an Infrahub destination and tests it with a test
adapter that returns a safe cursor:

1. **Metadata gate** (R2): `cursor_tier_for` returns `NONE` only for built-in kinds; the
   changed-node read no longer reads metadata.
2. **Aligned changed read** (R3): `list_changed_since` uses the full read's selection, paging
   and paged peer reads.
3. **Renames and collisions** (R4): `apply_changed_rows` removes a renamed node's old record and
   sends a kind with an identity collision to a full read.
4. **Deleted nodes** (R5): a new optional hook, `list_existing_local_ids`, reads node ids only;
   records whose node id is gone are dropped.
5. **Ambiguity mark** (R6): the destination snapshot records whether its read found an identity
   ambiguity; an ambiguous kind reads in full.
6. **Log line** (R7): one structured line per kind and side says warm or full, and why.
7. **Peers that changed identity** (R12): kinds that reference a renamed or dropped node read in
   full.
8. **Tests** (R8, R9, R13), the **Infrahub request** draft (R10), the opt-in check of which
   relationship changes move `updated_at` (FR-015) and the **knowledge file** (R11).

The service is not changed (R1): it keeps `full_extract=True` and saves no cursor.

## Technical context

- Python 3.10–3.13; DiffSync store; Parquet snapshots through `cache/parquet_io.py`; the
  Infrahub Python SDK.
- Code: `infrahub_sync/adapters/infrahub.py`, `infrahub_sync/cache/incremental.py`,
  `infrahub_sync/potenda/__init__.py`, `infrahub_sync/__init__.py` (the adapter hook default).
- Tests: `tests/adapters/` (adapter reads), `tests/cache/` (engine warm path), a new
  `tests/plan/test_infrahub_warm_destination.py` (two plans end to end with the fake client).
- No new dependency, setting, configuration key, CLI flag or API change.
- Scale target (SC-002): 11,000 devices, 10 changed; nodes read with values below 1 % of the full
  read; the id-only read's size recorded.

## Constitution check

| Principle | Before design | After design |
| --- | --- | --- |
| I, read-only by default | Plans read only. | Unchanged. No write path changes; the warm path is reached only by tests. |
| II, idempotency and safety | A warm read could keep stale or hidden records. | R4–R6 keep the warm store equal to a full read's, or fall back to a full read. Deletes stay uncomputed on a warm plan, as today. |
| III, adapter symmetry | The Infrahub adapter still lives in this repository on `feature/v3-develop`; spec 031 moves it. | The new hook is optional, with a default on the mixin that raises `NotImplementedError` and an `implements_…` check, like `list_changed_records`; any adapter without it reads in full. If spec 031 lands first, the adapter changes move to `opsmill/infrahub-sync-adapters`: an older adapter with a newer Sync reads in full (no hook); a newer adapter with an older Sync is never asked for the hook. Neither combination changes a plan, because no product adapter gives a safe cursor. |
| IV, type safety | — | New hook and exception typed; `ty` clean, no overrides. |
| V, tests | Tests first per step. | Each step starts with failing tests; the unit tier runs at checkpoints. |
| VI, secrets | — | Log lines carry kind, side, mode and reason only. |
| VII, simplicity | — | Reuses `_store_node`, `_read_all`, `_load_missing_peers` and the snapshot metadata pattern; no new storage. |

Gate: passes.

## Project structure and delivery

Documentation in `dev/specs/038-infrahub-incremental-read/`: `spec.md`, `research.md`,
`data-model.md`, `contracts/warm-destination-read.md`, `quickstart.md`, `infrahub-request.md`,
`tasks.md`.

Source changes:

```text
infrahub_sync/
├─ __init__.py                 # DiffSyncMixin.list_existing_local_ids default (None = not supported)
├─ adapters/infrahub.py        # cursor_tier_for, list_changed_since, list_existing_local_ids
├─ cache/incremental.py        # apply_changed_rows (rename, collision), drop_missing_local_ids,
│                              # destination identity mark helpers
└─ potenda/__init__.py         # load_one_side: new checks, fallback on collision, log line;
                               # _write_side_snapshot: identity mark on side B
tests/
├─ adapters/test_infrahub_incremental.py
├─ adapters/test_infrahub_metadata_read.py   # two expected results change (R2)
├─ cache/test_destination_warm_read.py        # rename, collision, deleted nodes, mark, log
├─ plan/test_infrahub_warm_destination.py     # two plans end to end, apply comparison, SC-002
└─ integration/test_infrahub_updated_at_relationships.py  # FR-015, opt-in
dev/knowledge/incremental-and-cache.md
changelog/+infrahub-warm-read.housekeeping.md
```

Order of steps (each one tests first, then `uv run invoke format`, its own tests, `ruff check`
over the touched tests, and one commit with explicit paths):

1. Draft `infrahub-request.md` (R10), and the opt-in integration test of FR-015 (run only on
   the preview stack, never with a v2 stack running).
2. Metadata gate and changed-node read, the boundary test and the request-count test (R2, R3,
   R13), and the test that the product adapter has no `safe_cursor_before_load` (FR-016).
3. Id-only read hook and its Infrahub implementation, with the paging, empty-page and 403
   tests (R5, adapter side).
4. Engine: rename and collision in `apply_changed_rows`, dropping missing ids with the
   safeguard, the identity mark, the log line, the peers that changed identity (R4–R7, R12).
5. End-to-end tests with the test adapter, including apply and SC-002 at both sizes (R8, R9,
   R13).
6. Knowledge file and changelog fragment (R11).
7. Checkpoint: `uv run invoke lint`, `uv run ty check .`, `uv run ruff check .`, the unit tier.

Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and carry no
`Claude-Session` trailer. Nothing is pushed and no pull request is opened without the user
asking.

## Complexity tracking

| Addition | Why it is needed now | Simpler alternative rejected |
| --- | --- | --- |
| An engine path and a hook (`list_existing_local_ids`) with no product caller until US5 | The product owner decided on 2026-12-11 to keep full reads until Infrahub gives a safe bound, and to have the warm read ready and tested when it does (spec, Summary). The path already exists and is wrong for Infrahub today; leaving it wrong would let US5 turn on a read that keeps stale records. | Do nothing until US5: the defects found (renames, deletes, ambiguities, peers) would then be fixed under time pressure, after a server change. Review this choice when the Infrahub team answers the request. |
