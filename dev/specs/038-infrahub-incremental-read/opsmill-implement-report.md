# Implementation report: read only the changed nodes of an Infrahub destination

**Status**: DONE. All 31 tasks are done (28 planned, 3 added for the product decisions of
2026-12-11). The integration test of FR-015 ran on 2026-12-11 against Infrahub 1.11.9 and 1.12.5:
2 passed and 4 are expected failures that record changes which do not move `updated_at` on a
branch (see §4 and `infrahub-request.md`). On main of Infrahub 1.12.5, only a renamed peer does
not move `updated_at` on the node that holds it.

- Feature: spec 038, `038-infrahub-incremental-read`
- Spec folder: `dev/specs/038-infrahub-incremental-read`
- Base commit: `b60ccae80` (tasks and alignment check)
- Head commit: `96e122a47`
- Change: 33 files, 5,546 lines added, 242 removed. Pushed to `origin/038-infrahub-incremental-read`
  on 2026-12-11; no pull request.

## 1. What the product does now

Nothing changes for an operator: the product `InfrahubAdapter` still has no
`safe_cursor_before_load`, so every plan reads Infrahub in full, and the service keeps
`full_extract=True`. The engine's warm read of an Infrahub destination is now correct and tested
behind a test adapter that supplies a safe cursor.

On a warm plan, where earlier runs are kept (direct execution and the tests):

- a plan that reads the source in full proposes deletes when the destination was read warm with
  the id-only read, unless a warm kind has a relationship among its identifiers (FR-017);
- `incremental.full_resync_every` N makes every Nth plan read both sides in full (FR-018).

## 2. Chunk ledger

| # | Chunk (tasks.md phase) | Tasks | ✅ / ⚠️ / ❌ | Commits | Flagged upward |
| --- | --- | --- | --- | --- | --- |
| 1 | Phase 1: Setup, the request and the relationship check | 2 | 1 / 1 / 0 | `4dff0e282` | T002 not run: no Infrahub server. The "preview stack" named in the spec and plan has been removed from the repository (`dev/guidelines/testing-tiers.md`); the test uses the development stack settings. The merge case writes to `main`; run it only on a disposable Infrahub. |
| 2 | Phase 2: Foundational | 2 | 2 / 0 / 0 | `1ed661535` | A pylint `too-many-public-methods` disable on `DiffSyncMixin`. A second plan needs a new fake client over the same node state. |
| 3 | Phase 3: US2, metadata gate and changed-node read | 5 | 5 / 0 / 0 | `cb843ae80`, `0fe48c3df` | `_read_all` sends a read with the `updated_at` filter to `client.filters`. Code written before tests. |
| 4 | Phase 4: US3, Infrahub id-only read | 2 | 2 / 0 / 0 | `ac3a8edf9` | Pages through `execute_graphql` with `client.pagination_size`. |
| 5 | Phase 5: US3, renames, collisions, deleted nodes | 4 | 4 / 0 / 0 | `8f8553510` | A new `local_id` under the same unique id is now a collision (one existing test changed its expected result). |
| 6 | Phase 6: US3, identity mark, peers, log line | 5 | 5 / 0 / 0 | `5336992cf`, `6504db5e9` | Older tests that wrote side-B snapshots by hand gained the `unique` mark. Two source-side reasons named the wrong cause; fixed in chunk 7. |
| 7 | Phase 7: US1 and US4, end to end | 5 | 5 / 0 / 0 | `d3b00a1f1` | No defect found; the tests were shown to fail when two key lines were removed. Second plan of 11,000 devices: 2 nodes read with values (11,006 on the first plan), 4 peers, 11,005 ids. |
| 8 | Phase 8: Polish | 3 | 2 / 1 / 0 | `c191501e4` | `infrahub-sync list` does not exist in the v3 CLI (AGENTS.md is out of date); every other checkpoint command passed. A log-filter test was narrowed because of the new `Kind read` line. |
| — | Review fixes | — | — | `fea89e0b3`, `0caec9fbd`, `4ca5a2250`, `0475f236e` | See §5. |
| — | Live checks on Infrahub 1.11.9 and 1.12.5 | — | — | `f896cab64`, `1ff3d1594`, `6262fb1bf` | Four relationship changes made on a branch do not move `updated_at`, on both versions; strict `xfail` marks. A later check on main with built-in kinds: only a renamed peer does not move it. |
| 9 | Phase 9: decisions of 2026-12-11 (T029–T031) | 3 | 3 / 0 / 0 | `6d91c930f`, `aa1d489c7`, `96e122a47` | Done in this session, not by a chunk subagent. Hand-built previous runs in 12 tests gained a `read-modes.json`. |
| — | Timing on Infrahub 1.12.5 | — | — | `c92602829`, `96e122a47` | `timing/README.md`: a large-group plan and apply take 18.1 s instead of 146.6 s. |

## 3. Tasks not completed

All 31 boxes are ticked. One task is partial:

- **T028**: `uv run infrahub-sync list --directory examples/` fails with "No such command 'list'",
  on the base commit as well; the command is not part of the v3 CLI.

## 4. Local-pass evidence

Environment for every row: macOS, Python 3.11.8, the venv synced with
`uv sync --frozen --extra dev --extra prefect --extra service` (the CI extras), commands run
with `uv run --no-sync`.

| Test id | Type | Run command | Passed at (ISO 8601) | Environment context | Verbatim pass line |
| --- | --- | --- | --- | --- | --- |
| `tests/integration/test_infrahub_updated_at_relationships.py` (6 tests) | integration | `INFRAHUB_ADDRESS=http://127.0.0.1:8000 INFRAHUB_API_TOKEN=<dev token> uv run --no-sync pytest -m integration tests/integration/test_infrahub_updated_at_relationships.py -rA -p no:randomly` | 2026-12-11T13:20:43Z (1.11.9); 2026-12-11T13:49:11Z (1.12.5, `2 passed, 4 xfailed in 68.89s`) | development stack started from this worktree, Infrahub 1.11.9, then 1.12.5 on fresh data | `2 passed, 4 xfailed in 55.05s`. The first run failed the first test with `SchemaNotFoundError` before the SDK saw the new schema; the fixture now waits for it. The 4 cases that do not move `updated_at` are marked `xfail(strict=True)` |
| `tests/cache/test_destination_warm_read.py` (default hook, `implements_…`) and `tests/plan/test_infrahub_warm_fixtures.py` (chunk 2, 16 tests) | unit | `uv run pytest -v tests/cache/test_destination_warm_read.py tests/plan/test_infrahub_warm_fixtures.py` | 2026-12-11T10:15:44Z | n/a | `16 passed in 0.21s` |
| `tests/adapters/test_infrahub_incremental.py` and `test_infrahub_metadata_read.py`: cursor tier (3), no product safe cursor, field selection, missing peers in pages `[1, 100, 1000]`, exclusive bound, two renamed metadata tests, `test_list_changed_since_uses_updated_at_filter` (chunk 3) | unit | `uv run pytest -q tests/adapters/test_infrahub_incremental.py tests/adapters/test_infrahub_metadata_read.py` | 2026-12-11T10:23:11Z | n/a | `47 passed in 0.49s` |
| `tests/adapters/test_infrahub_incremental.py -k existing_local_ids` (chunk 4, 8 cases) | unit | `uv run pytest -q tests/adapters/test_infrahub_incremental.py -k existing_local_ids` | 2026-12-11T10:25:41Z | n/a | `8 passed, 17 deselected in 0.26s` |
| `tests/cache/test_destination_warm_read.py`: renames, collision, drops, engine fallbacks; changed stubs in `test_safe_watermarks.py`, `test_incremental_engine.py`, `test_destination_local_id_snapshot.py` (chunk 5) | unit | `uv run pytest -q tests/cache/ tests/plan/test_warm_read_problems.py tests/plan/test_source_identity_collision.py tests/test_potenda_plan_artifact.py tests/adapters/test_infrahub_incremental.py` | 2026-12-11T10:33:30Z | n/a | `279 passed in 2.71s` |
| `tests/cache/test_destination_warm_read.py -k "mark or peer or log"` and `tests/plan/test_warm_read_problems.py::test_log_one_kind_read_line_per_source_kind_of_the_read_loop` (chunk 6) | unit | `uv run --no-sync pytest -q tests/cache/test_destination_warm_read.py tests/cache/test_destination_local_id_snapshot.py tests/cache/test_incremental_engine.py tests/plan/test_warm_read_problems.py` | 2026-12-11T10:56:19Z | n/a | `60 passed in 1.05s` |
| `tests/plan/test_infrahub_warm_destination.py` (7 unit tests) and the two source-reason tests of `test_warm_read_problems.py` (chunk 7) | unit | `uv run --no-sync pytest -q tests/plan/test_infrahub_warm_destination.py tests/plan/test_warm_read_problems.py tests/cache/test_destination_warm_read.py` | 2026-12-11T11:02:59Z | n/a | `57 passed, 1 deselected in 1.08s` |
| `test_second_plan_reads_only_changed_nodes_and_proposes_what_a_full_plan_proposes[11000-devices]` | integration (fake client, no server) | `uv run --no-sync pytest -q tests/plan/test_infrahub_warm_destination.py -m integration -s -p no:randomly` | 2026-12-11T11:02:36Z | fake client | `1 passed, 7 deselected in 3.73s` |
| `tests/test_potenda_read_progress.py` (filter narrowed, chunk 8) | unit | `uv run --no-sync pytest -q tests/test_potenda_read_progress.py` | 2026-12-11T11:08Z | n/a | `17 passed in 0.23s` |
| Review fixes, round 1 (15 new tests: unknown ids, integer ids, no `local_id`, `peer_kinds_of`, ambiguous snapshot, renamed peer without `reference`; renamed `test_an_unkeyable_destination_overlap_reads_the_kind_in_full`) | unit | `uv run --no-sync pytest -q -n auto tests/cache tests/plan tests/adapters tests/test_potenda_plan_artifact.py tests/test_potenda_read_progress.py` | 2026-12-11T11:45:02Z | n/a | `1732 passed, 2 xfailed, 18 warnings in 4.92s` |
| Review fixes, round 2 (confirmation read: 13 new tests, including `test_a_node_skipped_by_a_deletion_between_two_pages_keeps_its_record`) | unit | `uv run --no-sync pytest -q -n auto tests/cache tests/plan tests/adapters tests/test_potenda_plan_artifact.py tests/test_potenda_read_progress.py` | 2026-12-11T12:03:41Z | n/a | `1745 passed, 2 xfailed, 18 warnings in 5.25s` |
| Unit tier | unit | `uv run --no-sync invoke tests.tests-unit` | 2026-12-11T11:57:41Z (on `0caec9fbd`; `4ca5a2250` changes docstrings and docs only) | n/a | `16705 passed, 7 skipped, 6 xfailed, 168 warnings in 143.54s (0:02:23)` |
| Phase 9 and its review fixes: `tests/cache/test_plans_since_full_read.py` (9), the delete, cadence, concurrent-load and relationship-identity tests of `tests/plan/test_infrahub_warm_destination.py`, the changed `test_complete_fallback_records_delete_proposals_only_when_the_source_is_full` | unit | `uv run --no-sync invoke tests.tests-unit` | 2026-12-11T15:23:08Z (on `96e122a47`) | n/a | `16725 passed, 7 skipped, 6 xfailed, 168 warnings in 136.75s (0:02:16)` |
| Timing of a large-group plan and apply (`timing/bench.py`, 3 runs per version) | live measurement | `timing/series.py http://127.0.0.1:8000` | 2026-12-11T14:41:17Z | Infrahub 1.12.5, 11,100 devices, one group of 11,000 members | every run: `"members_correct": true` |
| Lint and the warm-read tests at the head of the first implementation (`4ca5a2250`) | unit | `uv run --no-sync invoke lint`; `uv run --no-sync pytest -q -n auto tests/cache tests/plan tests/adapters tests/test_potenda_plan_artifact.py tests/test_potenda_read_progress.py` | 2026-12-11T12:08:05Z | n/a | lint exit 0 (`All linters have been executed!`, the 37 existing `ty` warnings); `1745 passed, 2 xfailed, 18 warnings in 13.76s` |
| Relationship changes on main and on a branch, built-in kinds (`checks/updated_at_main_and_branch.py`) | live check | `checks/updated_at_main_and_branch.py http://127.0.0.1:8000 infrahub-sync-dev-infrahub-server-1 [ua-branch-check]` | 2026-12-11T18:15:33Z (main), 2026-12-11T18:15:58Z (branch) | Infrahub 1.12.5, development stack | main: every edge change moves `updated_at` on both ends, rename does not; branch: remove and the old parent go back in time, rename does not |

## 5. Review findings

Review mode: command (/code-review), at the `xhigh` level it reused.

| Severity | File | Finding | Outcome |
| --- | --- | --- | --- |
| important | `infrahub_sync/adapters/infrahub.py` | The id-only read pages by offset; a node deleted between two pages hides another node's id, and its record is dropped. | Fixed in `0caec9fbd`. The first fix (`fea89e0b3`) pinned every page with `at` from the sync host's clock, which the project rejects as a source of time for Infrahub. It was replaced: ids missing from the id-only read are confirmed by a read by id (`confirm_missing_local_ids`), and only confirmed ids are dropped. |
| important | `infrahub_sync/potenda/__init__.py` | Ids returned by the id-only read that no record carries were ignored, so a skipped node stayed missing. | Fixed in `fea89e0b3`: the kind reads in full (reason `id-only read found unknown ids`). |
| important | `infrahub_sync/potenda/__init__.py` | Integer ids never matched the stored text ids, so every record was dropped. | Fixed in `fea89e0b3`: ids compared as text on both sides. |
| important | `infrahub_sync/cache/incremental.py` | A record without `local_id` was dropped as if deleted. | Fixed in `fea89e0b3`: the kind reads in full (reason `no local_id`); the drop never removes such a record. |
| important | `infrahub_sync/potenda/__init__.py` | Referrers were found only through `reference`, but the Infrahub conversion stores peer ids for every mapped relationship. | Fixed in `fea89e0b3`: new hook `peer_kinds_of`, implemented on `InfrahubAdapter` from the destination schema, including generics. |
| important | `infrahub_sync/potenda/__init__.py` | A rename of the node hidden by an ambiguous snapshot was not seen. | Fixed in `fea89e0b3`: a kind read in full whose snapshot is not marked `unique` counts as changed in identity. |

No finding was deferred. The first review covered `b60ccae80..c191501e4`. The three fix commits
(`fea89e0b3`, `0caec9fbd`, `4ca5a2250`) were reviewed on 2026-12-11 with `/code-review` (xhigh)
over `c191501e4..f896cab64`. It found one important problem, fixed in the next commit:

| Severity | File | Finding | Outcome |
|----------|------|---------|---------|
| important | `infrahub_sync/adapters/infrahub.py` | `peer_kinds_of` found the kinds of a generic peer only through their `inherit_from`. Infrahub lists every node kind in `CoreNode.used_by` without `CoreNode` in its `inherit_from`, so a group whose `members` held a renamed device stayed warm with the old unique id. | Fixed in `0475f236e`: a kind also counts when the generic's `used_by` lists it; the test now has a kind listed only in `used_by`. |

Phase 9 (`0475f236e..6d91c930f`) was reviewed with `/code-review` (xhigh). Three important
findings, all fixed in `aa1d489c7`:

| Severity | File | Finding | Outcome |
|----------|------|---------|---------|
| important | `infrahub_sync/potenda/__init__.py` | The two side loads run on two threads and both rewrote `read-modes.json`, so one side's entry could be lost and the next plan read in full. | Fixed: the read modes are written once, after both loads; a test loads both sides at once. |
| important | `infrahub_sync/potenda/__init__.py` | A plan whose destination was marked as read in full without `load_one_side` computed no deletes. | Fixed: a destination read in full counts as complete. |
| important | `infrahub_sync/potenda/__init__.py` | A warm kind whose identity holds a relationship can keep an old identity, because a relationship change does not always move `updated_at`; the plan still said deletes were computed. | Fixed: such a kind leaves deletes uncomputed. |

`aa1d489c7` was then reviewed twice: `/code-review` (xhigh, `6d91c930f..aa1d489c7`) found
nothing; Codex (`/codex:review --base 6d91c930f`, which also covered the timing commit) found 7
findings, all fixed in `96e122a47`:

| Severity | File | Finding | Outcome |
|----------|------|---------|---------|
| P1 | `timing/bench.py` | `INFRAHUB_ADDRESS` or `INFRAHUB_URL` in the environment overrode the address given, so a run could write to another Infrahub. | Fixed: both are ignored, and the script stops when the destination differs. |
| P2 | `timing/bench.py` | `ty check .` reported an error on `group.members.peers`. | Fixed: the type is checked first. |
| P2 | `infrahub_sync/potenda/__init__.py` | The relationship-identifier check read the schema only when it was a `dict`. | Fixed: any mapping; a unit test covers it. |
| P2 | `timing/bench.py` | The comparison step's memory samples were discarded. | Fixed: recorded; the README limits its memory claim to the read and the apply. |
| P2 | `docs/docs/reference/incremental-extraction.mdx` | The user docs did not state the relationship-identifier exception. | Fixed. |
| P2 | `tests/plan/test_infrahub_warm_destination.py` | The relationship-identity test kept a device model identified by name only. | Fixed: a device identified by name and site moves without a new `updated_at`. |
| P3 | `timing/series.py` | `INFRAHUB_TIMEOUT=900` had no effect; both versions used 60 s. | Fixed: the timeout is recorded and the README corrected. |

## 6. Autonomous decisions

- The venv had drifted from CI (an earlier `uv run` removed the `prefect` and `service` extras), which made 403 service tests error. I synced it with the CI extras and made every chunk use `uv run --no-sync`.
- Phase 6 logged two source-side reasons that named the wrong cause. Phase 7 added the reasons `no changed-record read` and `problems in changed records`, and recorded them in `data-model.md` and `tasks.md`.
- For FR-014, a kind read in full on a warm run counts as changed in identity only when its identities moved compared with its snapshot (or its snapshot is not marked `unique`), so built-in kinds that always read in full do not force their referrers to full reads.
- The review's first `at` fix was replaced by a confirmation read, because it depended on the sync host's clock.
- Review findings were all fixed rather than deferred, because each one could drop or keep a record wrongly on a warm read.
- Kinds that may now read in full on every warm plan: a kind whose full read stores fewer records than the destination has nodes (unknown ids), and every referrer of a kind that stays ambiguous.
- `peer_kinds_of`: configuration validation accepts a mapped relationship field without `reference` (read from the code, not run).
- The confirmation read writes the ids into the query text, not as a GraphQL variable. Both reads ran against Infrahub 1.11.9 and 1.12.5 on 2026-12-11 (see §7).
- The product owner confirmed "most of the rest" of the recommendations on 2026-12-11 and named no exception; every open decision of the spec is recorded as confirmed in "Decisions made", and can still be changed.
- Phase 9 was done in this session, not by a chunk subagent, because it followed the product owner's answer directly.
- Existing tests whose expected result changed:
    - `test_overlap_updates_are_in_memory` in `tests/cache/test_safe_watermarks.py`, both cases, now `test_an_unkeyable_destination_overlap_reads_the_kind_in_full`: a changed row without `local_id`, or with a new `local_id` under the same unique id, now reads the kind in full instead of staying warm;
    - the stubs in `test_safe_watermarks.py`, `test_incremental_engine.py` and `test_destination_local_id_snapshot.py`, which gained `list_existing_local_ids`, ids on their rows, or the `unique` mark;
    - the two metadata-read tests in `tests/adapters/test_infrahub_metadata_read.py`, renamed: a mapped kind now has the `TIMESTAMP` tier;
    - the log filter of `tests/test_potenda_read_progress.py`, narrowed to messages that start with `Load: `.
- The project requires Python 3.11 or later (`pyproject.toml`), so no run on 3.10 was needed.

## 7. Suggested next steps

1. Done on 2026-12-11: the integration test of FR-015 ran (results in `infrahub-request.md`), and the id-only read and the confirmation read ran once against `BuiltinTag` on a branch of the development Infrahub, with a page size of 2: 5 of 5 ids listed with no duplicate; of 7 ids asked (5 real, 2 unknown), the 2 unknown ones were reported missing; after one node was deleted, its id was reported missing.
2. Done on 2026-12-11: `/code-review` over `c191501e4..f896cab64`; its one finding is fixed.
3. Review and send `infrahub-request.md` to the Infrahub team (the product owner sends it). The relationship question is filed as [opsmill/infrahub#11988](https://github.com/opsmill/infrahub/issues/11988).
4. Done on 2026-12-11: the open product questions are decided (spec.md, "Decisions made"), and FR-017 and FR-018 are built.
5. Replace the "preview stack" in plan.md and quickstart.md with the development stack, and remove `infrahub-sync list` from AGENTS.md (separate change).
6. Reduce the last-change read of a large relationship: on Infrahub 1.12.5 it reads the last change of all 11,000 member edges of a group when 200 change (`timing/README.md`).
7. When ready, open a pull request into `feature/v3-develop`; the changelog fragments `+infrahub-warm-read.housekeeping.md` and `+incremental-full-resync.changed.md` are in place.
