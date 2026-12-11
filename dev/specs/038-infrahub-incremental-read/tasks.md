# Tasks: read only the changed nodes of an Infrahub destination

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/warm-destination-read.md](contracts/warm-destination-read.md),
[quickstart.md](quickstart.md).

**Tests**: required. The plan works tests first: each phase writes its failing tests, then the
code. Every new or changed test must be observed to pass locally once.

**Rules for every phase**:

- Run `uv run invoke format`, the tests of the phase, and `uv run ruff check <touched test files>`
  before the commit (CI runs ruff over `tests/`, `invoke lint` does not).
- One commit per phase, with explicit paths (`git commit -- <paths>`), ending with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and no `Claude-Session` trailer.
- Never push, never open a pull request.
- The product `InfrahubAdapter` must not gain `safe_cursor_before_load` (FR-016). The service
  (`infrahub_sync/service/`) and `execute_run` are not changed (research R1).
- Reason strings for the log line are exactly those of `data-model.md`, "Decision per kind and
  side": `forced full read`, `no previous run`, `schema changed`, `no snapshot`,
  `no safe cursor`, `built-in kind`, `no local_id`, `identity ambiguity`, `no id-only read`,
  `identity collision`, `id-only read failed`, `id-only read found unknown ids`,
  `peer changed identity`, on the source side
  `no changed-record read` and `problems in changed records`, and `changed nodes only` for a
  warm kind.

## Phase 1: Setup — the request to the Infrahub team and the relationship check

**Goal**: the product owner can send the request before the rest of the work (FR-011), and
the opt-in test of FR-015 exists.

- [X] T001 Draft `dev/specs/038-infrahub-incremental-read/infrahub-request.md` (FR-011, research R10): the guarantee needed for a safe lower bound of `node_metadata__updated_at__after` (same clock as `updated_at`, its resolution, the exclusive `__after` boundary, a change stamped before the bound that commits after it); why the machine clock, the HTTP `Date` header and the latest returned `updated_at` do not give it (`dev/knowledge/incremental-and-cache.md`, "Cursor safety and current reachability"); the question whether Infrahub can list the nodes of a kind deleted since a bound; the question which relationship changes move `updated_at`, with a "Results of the integration test" section left as "not run yet"; how the adapter would use the answer (`safe_cursor_before_load`). Plain English, neutral tone, status "draft, not sent".
- [X] T002 [P] Write the opt-in integration test `tests/integration/test_infrahub_updated_at_relationships.py` (FR-015), marked `@pytest.mark.integration` like the other files in `tests/integration/` (read one first, for example `tests/integration/test_infrahub_large_relationship_integration.py`, and reuse its fixtures and skip rules). One test per case, each asserting that `node_metadata.updated_at` changes on the nodes whose relationship changed: a peer added, a peer removed, a one-peer relationship changed, a peer deleted, a peer renamed, a branch merged. Run it only if the preview Infrahub stack is up and no v2 stack runs; otherwise state that it was not run and why. Do not record results in T001's file unless it ran.

## Phase 2: Foundational — the id-only hook on the mixin and the test adapter

**Goal**: the shared pieces every later phase uses.

- [X] T003 Add to `DiffSyncMixin` in `infrahub_sync/__init__.py` the method `list_existing_local_ids(self, model_name: str) -> Iterable[str]`, whose default raises `NotImplementedError`, and `implements_list_existing_local_ids(self) -> bool`, modelled on `implements_list_changed_records` (find it with grep). Docstrings per `contracts/warm-destination-read.md`. Add unit tests in `tests/cache/test_destination_warm_read.py` (new file): the default raises; `implements_…` is false for a bare mixin subclass and true for one that overrides it.
- [X] T004 Create the test adapter and fake client in `tests/plan/infrahub_warm_fixtures.py` (research R8): a fake SDK client derived from `MetadataClient` in `tests/adapters/test_infrahub_metadata_read.py:208` (import or copy the minimum; read that file first) that holds nodes with an `updated_at` each, honours `node_metadata__updated_at__after` as an exclusive bound, honours `ids`, serves an id-only read, and counts separately nodes returned with values, peers read and ids returned; and `WarmDestination(InfrahubAdapter)` (based on `Destination` at line 261 of the same file) whose `safe_cursor_before_load(model_name)` returns `CursorState(tier=CursorTier.TIMESTAMP, value=<fixed ISO time>, safe=True)`. Helpers to change, rename, delete and add a node between two plans. This module lives under `tests/` only (FR-016).

## Phase 3: User story 2 — the metadata gate and the changed-node read (P1)

**Goal**: an Infrahub destination kind is eligible for a warm read whether or not metadata is
read, except built-in kinds; the changed-node read matches the full read's selection and
paging (FR-004, FR-005, FR-013, FR-016).

**Independent test**: `uv run pytest -q tests/adapters/test_infrahub_incremental.py tests/adapters/test_infrahub_metadata_read.py`.

- [X] T005 [P] [US2] Tests in `tests/adapters/test_infrahub_incremental.py`: `cursor_tier_for` returns `NONE` for a built-in kind (`IpamNamespace`) when `metadata_read` is true and the adapter's target is destination; `TIMESTAMP` for a mapped kind in the schema when `metadata_read` is true; `NONE` for a kind not in the schema. A test that `InfrahubAdapter` has no attribute `safe_cursor_before_load` (FR-016).
- [X] T006 [P] [US2] Change in `tests/adapters/test_infrahub_metadata_read.py` the expected results of `test_with_metadata_the_destination_is_loaded_in_full` (line ~601) and `test_the_incremental_read_asks_for_metadata_when_metadata_is_read` (line ~616): a non-built-in kind now gets `TIMESTAMP`, and the changed-node read asks for no metadata and records no last change. Rename the tests to say what they now check.
- [X] T007 [P] [US2] Tests in `tests/adapters/test_infrahub_incremental.py` for `list_changed_since` with the fake client of T004: it uses the same field selection as `model_loader` for the kind; it reads peers absent from the store in pages of ids, and the number of requests for a changed node with N peers (N = 1, 100, 1,000) is one node page plus one request per page of peer ids (research R13); a node stamped exactly at the cursor value is not returned and one stamped after it is; each yielded row carries `local_id`.
- [X] T008 [US2] In `infrahub_sync/adapters/infrahub.py`, change `cursor_tier_for` (~line 1430): `NONE` when the kind is not in the schema or `self._reads_metadata(model_name)` is true, `TIMESTAMP` otherwise. Rewrite its docstring with the current reason (only the full read marks built-in nodes, `_record_builtin_node`; last changes are read after the comparison by `read_last_changes`).
- [X] T009 [US2] In `infrahub_sync/adapters/infrahub.py`, rewrite `list_changed_since` (~line 1452) to read through the same helpers as `model_loader`/`_read_model_nodes` (field selection, `_read_all` paging with the `_TIMESTAMP_FILTER_KW` filter added, `_load_missing_peers`), without `include_metadata` and without `_record_last_changes`. Keep the `NotImplementedError` for a kind not in the schema. T005–T007 pass.

## Phase 4: User story 3 — the Infrahub id-only read (P1)

**Goal**: the Infrahub adapter lists the node ids of a kind, and nothing else (FR-007, research R5).

**Independent test**: `uv run pytest -q tests/adapters/test_infrahub_incremental.py -k existing_local_ids`.

- [X] T010 [P] [US3] Tests in `tests/adapters/test_infrahub_incremental.py` for `InfrahubAdapter.list_existing_local_ids` with a fake client: the query asks for `id` only (no attribute, no relationship); several pages are read with the page size `_read_all` uses; an empty kind yields nothing; a refused query (403 from the SDK) raises the SDK error; `implements_list_existing_local_ids()` is true; a kind not in the schema raises `NotImplementedError`.
- [X] T011 [US3] Implement `list_existing_local_ids` in `infrahub_sync/adapters/infrahub.py`, next to `list_existing_ids` (leave `list_existing_ids` unchanged): one GraphQL query per page asking for `edges { node { id } }` and `count` for the kind, paged with the page size of `_read_all`; yields the ids as strings. T010 passes.

## Phase 5: User story 3 — renames, collisions and deleted nodes in the engine (P1)

**Goal**: a warm destination kind holds the same records as a full read, or falls back to a
full read (FR-006, FR-007, FR-009, research R4, R5).

**Independent test**: `uv run pytest -q tests/cache/test_destination_warm_read.py`.

- [X] T012 [P] [US3] Tests in `tests/cache/test_destination_warm_read.py` for `apply_changed_rows` on side B with a stub adapter (pattern: `_StubAdapter` in `tests/cache/test_destination_local_id_snapshot.py`): a changed row with a known `local_id` under a new unique id removes the old record and keeps one record under the new identity; two renames in one read are both handled (the `local_id` map is updated after each row); a changed row whose unique id is held by a record with another `local_id` raises `WarmReadCollision`; a source that does not inherit `DiffSyncMixin` keeps today's behaviour (existing tests in `tests/cache/test_detached_store_delta.py` still pass).
- [X] T013 [P] [US3] Tests in `tests/cache/test_destination_warm_read.py` for the engine (`Potenda.load_one_side`, pattern: `tests/cache/test_safe_watermarks.py` and `test_destination_local_id_snapshot.py`, two runs with a temporary cache root and `force_full_extract=False`): a node missing from the id-only read is dropped; an id-only read that returns no id while the snapshot held records sends the kind to a full read; a failed id-only read sends the kind to a full read; `WarmReadCollision` sends the kind to a full read and the store then holds the full read's records; an adapter without `list_existing_local_ids` reads destination kinds in full.
- [X] T014 [US3] In `infrahub_sync/cache/incremental.py`: add `class WarmReadCollision(Exception)` (with `resource` and `unique_id`); give `apply_changed_rows` a keyword `destination: bool = False` that, when true, builds the `local_id` → unique id map of the kind's stored records, removes a renamed node's old record, raises `WarmReadCollision` on a collision, updates the map after each row, and returns whether it renamed any record; add `drop_missing_local_ids(adapter, resource, model_cls, existing: set[str]) -> int` that removes records whose `local_id` is not in `existing` and returns the count. Typed, docstrings.
- [X] T015 [US3] In `infrahub_sync/potenda/__init__.py` `load_one_side` (~lines 780-818), for side B: read a kind warm only when `adapter.implements_list_existing_local_ids()`; call `apply_changed_rows(..., destination=True)`; then read `list_existing_local_ids` and call `drop_missing_local_ids`; on `WarmReadCollision`, on a failed id-only read, or on no ids while the snapshot held records, discard the kind's records (a side-B helper modelled on `discard_kind` in `infrahub_sync/cache/warm_read.py:103`, which removes the kind's records from the DiffSync store) and read the kind through `adapter.model_loader`, and count it as a full resource. Keep `_side_full_extract` correct. T012–T013 pass.

## Phase 6: User story 3 — the identity mark, peers that changed identity, the log line (P1)

**Goal**: ambiguities are never hidden by a warm read, records never keep a peer's old
identity, and the run's log says how each kind was read (FR-009, FR-010, FR-014, research R6,
R7, R12).

**Independent test**: `uv run pytest -q tests/cache/test_destination_warm_read.py -k "mark or peer or log"`.

- [X] T016 [P] [US3] Tests in `tests/cache/test_destination_warm_read.py`: a side-B snapshot carries the Parquet metadata key `infrahub_sync.destination_identity` with `unique` or `ambiguous` (the latter when the kind appears in `destination_identity_ambiguities`); a snapshot without the key, or with `ambiguous`, makes the kind read in full; a rename or a drop in kind K makes every warm kind that references K as a peer (mapping field `reference`) read in full, whether it was read before or after K; with structlog's capture (`structlog.testing.capture_logs`), one `Kind read` entry per kind and side with `side`, `kind`, `mode` and `reason`, including one per kind on the side-wide full-read branch, using only the reason strings listed at the top of this file.
- [X] T017 [US3] In `infrahub_sync/cache/incremental.py`, add `destination_identity_metadata(ambiguous: bool) -> dict[str, str]` and `destination_snapshot_is_unique(*, run_dir: Path, side: str, resource: str) -> bool`, modelled on `source_snapshot_is_complete` (~line 187); key `infrahub_sync.destination_identity`, values `unique` / `ambiguous` (data-model.md).
- [X] T018 [US3] In `infrahub_sync/potenda/__init__.py`: `_write_side_snapshot` (~lines 665-717) writes the mark on side B, from the kinds named by `getattr(adapter, "destination_identity_ambiguities", None)` (no ambiguity attribute means `unique`); `load_one_side` reads a side-B kind in full when `destination_snapshot_is_unique` is false (reason `identity ambiguity`).
- [X] T019 [US3] In `infrahub_sync/potenda/__init__.py` `load_one_side`: record the side-B kinds in which `apply_changed_rows` renamed or `drop_missing_local_ids` removed a record; after all kinds, discard and read in full every warm kind whose mapping references one of them as a peer (reason `peer changed identity`), repeating until no kind is added; keep `_side_full_extract` correct.
- [X] T020 [US3] In `infrahub_sync/potenda/__init__.py` `load_one_side`: log `logger.info("Kind read", side=side, kind=resource, mode=..., reason=...)` once per kind and side where the decision is final, with the reason constants of data-model.md defined once as module constants; on the side-wide full-read branch (~lines 750-755) log one line per kind of `adapter.top_level` with that branch's reason (`forced full read`, `no previous run` or `schema changed`) before `adapter.load()`. Keep the existing `%`-style messages. T016 passes.

## Phase 7: User stories 1 and 4 — two plans end to end, and apply (P1, P2)

**Goal**: a second plan reads only changed nodes and proposes what a full plan proposes; it
shows the last change of each updated value; applying it writes what a full plan writes
(US1, US2.1, US4, FR-001, FR-005, FR-008, SC-002 to SC-004).

**Independent test**: `uv run pytest -q tests/plan/test_infrahub_warm_destination.py`.

- [X] T021 [P] [US1] In `tests/plan/test_infrahub_warm_destination.py`, with `tests/plan/infrahub_warm_fixtures.py`: two plans through `Potenda` (first full, second with `force_full_extract=False`); after changing a few destination nodes, the second plan proposes the same creates and updates as a full plan of the same state; a renamed node and a deleted node leave no stale record (US3.1–US3.4 end to end); a schema hash change reads in full. Parametrize the size: 200 devices in the unit tier, and 11,000 under `@pytest.mark.integration`; assert that nodes read with values on the second plan are fewer than 1 % of the first plan's, and print the counts of peers read and ids read (SC-002).
- [X] T022 [P] [US1] In the same file: with no safe cursor (the product `InfrahubAdapter` path), a second plan reads every kind in full and its plan has `delete_operations_computed` true (FR-001, SC-001).
- [X] T023 [P] [US2] In the same file: on the warm plan, every value an update changes on a node taken from the snapshot shows who last changed it and when (`read_last_changes`, by `destination_id`), as on a full plan; none shows "not recorded" (FR-005, US2.1).
- [X] T024 [P] [US4] In the same file: apply a warm plan and a full plan with the same operations through a recording client (pattern: `RecordingClient` in `tests/adapters/test_infrahub_planned_write.py:293`) and assert the same writes and the same resolved peer ids, including a peer taken from the snapshot (FR-008, SC-004).
- [X] T025 [US1] Fix any defect T021–T024 expose in the code of phases 3–6 (or record that none was found), then run `uv run pytest -q tests/cache tests/plan tests/adapters` and confirm it passes.

## Phase 8: Polish — knowledge, changelog, checkpoint

- [X] T026 [P] Update `dev/knowledge/incremental-and-cache.md`: the metadata reason in "Cursor safety and current reachability" (NONE only for built-in kinds, last changes read after the comparison), `list_existing_local_ids` in "What an adapter implements", the destination identity mark, renames and peers that changed identity, the `Kind read` log line and its reasons, and that the service plans in a scratch folder deleted after each stage, so it cannot read warm (research R1). Keep the file's style; lint with `uv run rumdl check dev/knowledge/incremental-and-cache.md`.
- [X] T027 [P] Add `changelog/+infrahub-warm-read.housekeeping.md` with `uv run --extra dev towncrier create -c "Prepare the Infrahub destination's incremental read: renamed, deleted and ambiguous nodes are handled, and only built-in kinds need a full read. Plans still read Infrahub in full." +infrahub-warm-read.housekeeping.md`.
- [X] T028 Checkpoint: `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`, `uv run ty check .`, `uv run invoke tests.tests-unit`, `uv run infrahub-sync --help`, `uv run infrahub-sync list --directory examples/`. All pass; fix what fails.

## Phase 9: Decisions of 2026-12-11 — deletes on a warm plan and the plan count

- [X] T029 [US1] Compute delete proposals when the source read in full and the destination store is exact (`Potenda._side_presence_complete`), in `infrahub_sync/potenda/__init__.py`; tests in `tests/plan/test_infrahub_warm_destination.py` and `tests/cache/test_safe_watermarks.py` (FR-017).
- [X] T030 [US1] Record each side's read mode in `read-modes.json` and count plans since the last full plan (`record_read_mode`, `plans_since_full_read` in `infrahub_sync/cache/incremental.py`; `_full_plan_due` in the engine), with the reason `full plan due`; tests in `tests/cache/test_plans_since_full_read.py` and `tests/plan/test_infrahub_warm_destination.py` (FR-018).
- [X] T031 Update `docs/docs/reference/incremental-extraction.mdx`, `dev/knowledge/incremental-and-cache.md`, the spec, `data-model.md` and the report.

## Dependencies

- Phase 1 has no dependency; T001 should be done first so the request can be sent.
- Phase 2 blocks phases 3–7.
- Phase 3 (adapter read) and Phase 4 (adapter id read) are independent of each other.
- Phase 5 needs phases 2 and 4. Phase 6 needs Phase 5.
- Phase 7 needs phases 3–6. Phase 8 needs all.

## Parallel work

- Phase 1: T001 and T002.
- Phase 3: T005, T006, T007 (different test files or sections), before T008–T009.
- Phase 5: T012 and T013 before T014–T015.
- Phase 7: T021–T024 are one file; write them in sequence, run them together.

## Implementation strategy

Deliver phase by phase in the order above; each phase is one commit and leaves the unit tier
green. The product behaviour does not change at any step (FR-001): every plan still reads in
full until US5, which is not part of these tasks.
