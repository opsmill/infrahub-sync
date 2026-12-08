# Implementation report: spec 037, retry a request with the same key after a stop

**Status** DONE · **Spec directory** `dev/specs/037-recover-interrupted-receipts` ·
**Base commit** `8fd27881a` · **Head commit** `f45147c30` · **Branch**
`037-recover-interrupted-receipts` (not pushed, no pull request) · **Issue**
[#469](https://github.com/opsmill/infrahub-sync/issues/469)

24 of 24 tasks done. Unit tier: 14357 passed, 0 failed (baseline 14171). Review: `/code-review`,
no high-severity finding; two findings fixed, two recorded.

## 1. Chunk ledger

| # | Chunk | Tasks | ✅ / ⚠️ / ❌ | Commits | Flagged upward |
| --- | --- | --- | --- | --- | --- |
| 1 | Phase 1: Setup | T001–T002 | 2 / 0 / 0 | `ce9866138` (merge), `25f81d0da` | Base dropped Python 3.10 and moved to `datetime.UTC`; context-mode sandbox broken, Bash used |
| 2 | Phase 2: Foundational | T003–T008 | 6 / 0 / 0 | `3024c2fd3` | `claim_mutation` locks and decides in Python to log the reclaim age (WARNING); `ReceiptClaimLostError` lives in `store.py`; three names added to the public store surface |
| 3 | Phase 3: US1 adapter removal | T009–T010 | 2 / 0 / 0 | `fd2357aec`, `fee3ac899`, `456e58cde` | `AdapterActions.resource` made store calls; the store now reads the active version and readiness rows itself (`AdapterRemoval` dataclass, close to the service name `AdapterRemovals`) |
| 4a | Phase 4: US2 adapter install | T011 | 1 / 0 / 0 | `50a033210`, `fb2315679` | Added `ReceiptAnswer.status_for` (an install that makes a kept version active answers `200`) |
| 4b | Phase 4: US2 adapter sources, credentials | T012–T013 | 2 / 0 / 0 | `0514b34d2`, `ade7c6784` | Credential retry leaves one revision; `_mutate(answer=)` renamed `body_for=` |
| 4c | Phase 4: US2 configurations | T014 | 1 / 0 / 0 | `9f7134b46` | Accepted event built by an `event_for` builder in the transaction; `proven_pre_effect` removed; service module is `product_store/configs.py` |
| 4d | Phase 4: US2 schedules | T015 | 1 / 0 / 0 | `f7b669483`, `5fe8a906e` | `replace_accepted_response_body` added; a lost claim records a refusal event |
| — | Merge of the PR #463 head `fc7092c09` | — | — | `f99fd4cfc` | Conflicts with upstream `ec2f376df` (release in `finally`) resolved by keeping both; `killed_process()` test helper added |
| — | Release form for credentials, configurations, schedules (FR-003) | — | — | `d8a087eb0` | Same `finally` release as the adapter services; `_save_stop` error now releases |
| 4e | Phase 4: US2 run cancel, run submission | T016–T017 | 2 / 0 / 0 | `0fdc2bdf5`, `5f8ba556e`, `44fceeb3a`, `1707e370e` | T017 found a real gap (retry answered `503`), fixed in the store; cancel reruns at once, kept and documented (research R6) |
| 5 | Phase 5: US3 | T018 | 1 / 0 / 0 | `fd53c9168`, `7b75d3018` | Library checks share the 600-second install deadline; 15 minutes covers the longest bounded install |
| 6 | Phase 6: US4 | T019 | 1 / 0 / 0 | `e21a2fbd5`, `0641a6bc3` | Found a second gap: an `apply` retried after a cancel answered `503` forever; fixed in the store |
| 7 | Phase 7: Polish | T020–T024 | 5 / 0 / 0 | `78156102c`, `d028a29f7`, `3d98dd3aa`, `f8bce5d4c`, `af098fedb`, `e18bab8f7` | Configuration `409` now carries `mutation_id`; T020 removed nothing |
| — | Review fixes | — | — | `f45147c30` | See §4 |

## 2. Tasks not completed

None. Every task in `tasks.md` is `[X]`.

## 3. Local-pass evidence

All runs on macOS, Python 3.11, `uv sync --extra dev --extra prefect --extra service`. Service tests
run on SQLite. The PostgreSQL legs ran afterwards against a disposable `postgres:16-alpine` container
(the image of `docker-compose.yml`), see the last row.

| Test id | Type | Run command | Passed at (ISO 8601) | Environment context | Verbatim pass line |
| --- | --- | --- | --- | --- | --- |
| `tests/product_store/test_receipt_claims.py` (19 tests, incl. `status_for`) | unit | `uv run pytest tests/product_store/test_receipt_claims.py -q -rA -p no:randomly` | 2026-12-08T20:38:40Z | SQLite; PostgreSQL legs deselected (`integration`) | `19 passed, 18 deselected in 9.89s` |
| `tests/product_store/test_contract.py::test_public_surface_is_exactly_the_supported_contract` | unit | as in chunk 2 | 2026-12-08T20:14:49Z | SQLite | `PASSED tests/product_store/test_contract.py::test_public_surface_is_exactly_the_supported_contract` |
| `tests/service/test_interrupted_adapter_removal.py` (5) | unit (service) | `uv run pytest -n 8 -q -rA <9 files>` | 2026-12-08T21:33:52Z | SQLite | `162 passed, 8 warnings in 49.24s` |
| `tests/service/test_interrupted_adapter_install.py` (6) | unit (service, loopback Git and index) | `uv run pytest -n 8 -q -rA tests/service/test_receipt_in_progress.py tests/service/test_interrupted_adapter_install.py` | 2026-12-08T22:02:30Z | SQLite, loopback servers | `8 passed, 8 warnings in 12.21s` |
| `tests/service/test_interrupted_adapter_sources.py` (15) and `test_interrupted_credentials.py` (20 + 4 release tests) | unit (service) | `uv run pytest -n 8 -q -rA <10 files>` | 2026-12-08T21:39:01Z | SQLite | `649 passed, 8 warnings in 26.11s` |
| `tests/service/test_interrupted_configurations.py` (12 + 2 release tests) | unit (service) | `uv run pytest tests/service/test_interrupted_configurations.py -v -p no:randomly -k "in_progress_is_refused or late_commit"` and the 10-file run above | 2026-12-08T22:22:47Z | SQLite | `4 passed, 10 deselected, 1 warning in 1.11s` |
| `tests/service/test_interrupted_schedules.py` (53 + 9 release tests) | unit (service) | `uv run pytest -n 8 -q <8 files>` | 2026-12-08T22:32:13Z | SQLite | `945 passed, 8 warnings in 33.36s` |
| `tests/service/test_interrupted_run_cancel.py` (4) | unit (service) | same run | 2026-12-08T22:32:13Z | SQLite | `945 passed, 8 warnings in 33.36s` |
| `tests/service/test_interrupted_run_submission.py` (13, incl. T019 and the cancel-then-retry test) | unit (service) | same run | 2026-12-08T22:32:13Z | SQLite | `945 passed, 8 warnings in 33.36s` |
| `tests/product_store/test_contract.py::test_same_receipt_appending_its_own_flow_run_again_is_a_duplicate[local\|postgresql-emulated]`, `…during_a_cancellation_is_a_duplicate[local\|postgresql-emulated]` | unit | same run | 2026-12-08T22:32:13Z | SQLite and emulated PostgreSQL | `945 passed, 8 warnings in 33.36s` |
| `tests/service/test_receipt_in_progress.py` (2) | unit (service, HTTP API, threads) | see install row | 2026-12-08T22:02:30Z | SQLite, loopback servers | `PASSED tests/service/test_receipt_in_progress.py::test_install_in_progress_is_reclaimed_after_the_reclaim_age_and_its_late_commit_fails` |
| Modified: `tests/service/test_config_routes.py` (6 tests), `tests/product_store/test_configs_service.py` (1), `tests/service/test_http_api.py` (1), `tests/service/schedule_fixtures.py` (fixture) | unit | 10-file run and full tier | 2026-12-08T22:19:13Z | SQLite | `14357 passed, 6 skipped, 6 xfailed, 168 warnings in 135.15s (0:02:15)` |
| Full unit tier | unit | `uv run invoke tests.tests-unit` | 2026-12-08T22:19:13Z | SQLite | `14357 passed, 6 skipped, 6 xfailed, 168 warnings in 135.15s (0:02:15)` |
| PostgreSQL legs of `tests/product_store` (incl. `test_receipt_claims.py[postgresql]`, `test_contract.py`, `test_write_admission.py`, `test_schedules.py`, `test_stored_credentials.py`) and `tests/service/test_apply_versus_verify_race.py` | integration (PostgreSQL) | `PRODUCT_STORE_TEST_POSTGRESQL_DSN=postgresql://…@127.0.0.1:55437/… uv run pytest tests/product_store tests/service/test_apply_versus_verify_race.py tests/service/test_health_postgresql.py -m integration -q -p no:randomly` | 2026-12-08T22:49:47Z | `postgres:16-alpine@sha256:cf78e766…` container, removed after the run | `603 passed, 1914 deselected, 1 warning in 205.20s (0:03:25)` |

No E2E or integration test was added. The full tier ran before the review fixes of
`f45147c30`; the files those fixes touch were run again afterwards (the `945 passed` run).

## 4. Review findings

Review mode: command (/code-review), level high, range `fc7092c09..HEAD` (the merged PR #463 head,
so the diff holds only this spec's changes).

| Severity | File | Finding | Action |
| --- | --- | --- | --- |
| pre-existing | `infrahub_sync/service/schedules.py` (`create`) | The receipt was claimed before the `try`/`finally` that releases it; an error while building the record left it `processing` for 15 minutes | Fixed in `f45147c30`: the record is built inside the `try` |
| nit | `infrahub_sync/product_store/store.py` (`_require_append_owner`) | The same-flow-run branch could not run, because `_raise_if_own_execution` raises first | Fixed in `f45147c30`: branch removed, docstring points to the real check |
| nit | `infrahub_sync/service/config_routes.py` | A registration whose transaction committed still answers `503` and records `unavailable` if the read-back after the commit fails; the retry replays `201` | Fixed in cf35cd618: with a stored answer, the registration returns the configuration that the transaction read to build the answer and reads nothing after the commit, so the first attempt answers `201` and records only `accepted` |
| nit | `infrahub_sync/service/schedules.py` (`_replayed`) | After a stop before the body replacement, every replay returns the stored first body (`prefect_synced: false`) even after the match succeeds | Fixed in 455c2be55: when the stored body still says `prefect_synced` false and the match succeeds, the replay replaces it with the body read after the match and returns it; later replays return that body unchanged (research R5) |

## 5. Autonomous decisions

- **Two gaps outside the original task text were fixed** (in scope of FR-001): the run submission
  retry (`44fceeb3a`) and the `apply` retry after a cancel (`0641a6bc3`). Research R1 had wrongly
  called run requests safe; it now records the correction.
- **Run cancel keeps rerunning at once** instead of waiting for the reclaim age (research R6
  correction). A cancel can run twice without harm; the retry after a Prefect `503` relies on it.
- **Upstream's `finally` release was kept and extended** to every service (`f99fd4cfc`,
  `d8a087eb0`), beyond the plan's "release on every error". With the claim-time check it is always
  safe. Tests simulate a kill with `killed_process()`, because a killed process runs no `finally`.
- **The shared mechanism grew three extensions** during the chunks: `ReceiptAnswer.status_for`,
  an `event_for` builder for configurations, and store-side reads so that answer builders make no
  store call.
- **Chunk merges:** the run cancel and run submission tasks (T016, T017) ran as one chunk; the
  fixes found by T017 and T019 ran as separate clean-context agents.
- **PostgreSQL:** no local server existed, so the PostgreSQL legs ran against a disposable
  `postgres:16-alpine` container on port 55437, removed afterwards: 603 passed.
- **Review triage:** two `nit` findings deferred as described in §4.

## 6. Suggested next steps

1. Merge the PR #463 head again before pushing, and agree the merge order with the T281 and 036
   branches (`031-t281-load-destination-adapter`, `036-write-non-infrahub-destinations`), which do
   not touch the receipt functions.
2. Push the branch and open the pull request.

## Details recorded during the run

### Baseline (T002)

- Base branch merged (T001): `origin/feat/adapter-runtime-and-browser-session` at
  `64a0079f0cc24ef88942d0fc8520d2018921e3b7`, merged without conflicts in merge commit
  `ce986613877ac734f7069fb3dde29398e41fe5ce`.
- After the merge, the project requires Python 3.11 to 3.13 (`requires-python = ">=3.11,<3.14"`),
  `invoke tests.check-310` no longer exists, and code uses `datetime.UTC` instead of `timezone.utc`.
- Date: 2026-12-08
- Commands: `uv sync --extra dev --extra prefect --extra service`, then `uv run invoke tests.tests-unit`
  (Python 3.11)
- Result: 14171 passed, 0 failed, 6 skipped, 6 xfailed, 168 warnings, in 125 seconds.
- Failing tests: none.

This count of 14171 passing tests is the baseline for SC-004.

### Install duration (T018)

Answer: yes. Since commits `52867dc61` ("bound the package index reads of an install by its
deadline") and `1736e9018` ("stop reading a slow package index answer at the install deadline"),
both in this branch, the reads of the package indexes for the locked libraries run under the same
`FETCH_TIME_LIMIT_SECONDS` (600 seconds) deadline as the Git fetch.

Code path:

- `fetch_and_check` in `infrahub_sync/service/adapter_source_install.py` creates one deadline,
  `deadline = Deadline.after(FETCH_TIME_LIMIT_SECONDS)`, and passes it to `_read` (the Git read) and
  to `_locked_libraries(read_libraries, source.lock, provided, network, (name, version), deadline)`.
- `_locked_libraries` calls `read_libraries(..., deadline=deadline)`, which is
  `read_locked_libraries` in `infrahub_sync/adapter_files/wheel_metadata.py`.
- `read_locked_libraries` builds `_Reader(..., timeout=timeout, deadline=deadline)`. `_Reader.get`
  refuses a request when `self._deadline.remaining() <= 0`, sets the request timeout to
  `min(timeout, remaining)`, and reads the answer in parts with `response.iter_bytes()`, checking
  the deadline between parts. `_DeadlinePassedError` becomes
  `WheelMetadataError(INDEX_UNAVAILABLE, "the reads of the package index passed the time limit of the install")`,
  which the install answers `502 adapter-package-index-unavailable`.

Does 15 minutes exceed the longest install: yes, with a margin of about 5 minutes. The fetch and
the index reads stop at 600 seconds, with one exception: `_Reader.get` sets the request timeout to
`min(timeout, remaining)` when the request starts, and httpx applies it to each read of the
connection, so a read that starts just before the deadline can end up to `DEFAULT_TIMEOUT_SECONDS`
(30 seconds) after it. Some steps are not under the deadline:

- `check_source` and `pack_source`, between the Git read and the index reads;
- the check of the stored libraries against each image target, after the index reads;
- the store transaction that saves the install.

They read and write local data only, so the sources give no reason to expect them to take the
remaining 270 seconds, but no limit bounds them. `MUTATION_RECEIPT_RECLAIM_AGE` (900 seconds)
is therefore longer than the longest install that the code bounds.

Tests (`tests/service/test_receipt_in_progress.py`): the store keeps the default reclaim age, and
the test moves the claim time of the receipt 16 minutes back in the SQLite database, because the
projection reads the real time and there is no clock to move.

- `test_install_in_progress_answers_a_second_request_409_within_the_reclaim_age`: while the fetch
  of the first request waits on an event, a second request with the same key through the HTTP API
  answers `409 idempotency-in-progress`; the first request then installs (`201`).
- `test_install_in_progress_is_reclaimed_after_the_reclaim_age_and_its_late_commit_fails`: once the
  claim is older than 15 minutes, the second request installs (`201`); the first request's late
  commit answers `409 idempotency-in-progress`; one install event and one history entry are saved.

The cases of a stopped first request stay in `tests/service/test_interrupted_adapter_install.py`
and are not repeated.

### Removal of unused code (T020)

Nothing was removed. `grep -rn "complete_mutation" infrahub_sync` finds four callers, which are the
ones the task keeps:

- the run submission answer (`infrahub_sync/service/service.py`, `202`);
- the cancel refusal (`infrahub_sync/service/service.py`, `409 execution-terminal`);
- `adapters install --check` (`infrahub_sync/service/adapter_actions.py`);
- the schedule requests that make no write (`infrahub_sync/service/schedules.py`).

Every parameter of `complete_mutation` has a caller in `infrahub_sync`: `event` (run submission,
cancel refusal), `events` (schedules), `secrets` (run submission, install check, schedules) and
`claimed_at` (install check, schedules). The optional parameters that this branch added
(`answer`, `event_for`, `body_for`) each have a caller in `infrahub_sync`. For the functions,
classes and constants that this branch added under `infrahub_sync`, a count of the name in the
source files of `infrahub_sync` (comments included) found none that appears only at its
definition. A dead-code tool was not run.

### Configuration answer without `mutation_id`

A configuration request refused with `409 idempotency-in-progress` carried no `mutation_id`, both
when another attempt held the receipt and when a newer attempt claimed it (`ConfigsClaimLostError`).
The other services include it, and the contract says that the `mutation_id` of an answer is the
receipt of the first attempt. Both answers now carry it (commit `78156102c`). The two tests
`test_interrupted_configuration_request_in_progress_is_refused_before_the_reclaim_age` and
`test_interrupted_configuration_request_with_a_late_commit_after_a_reclaim_is_refused_and_keeps_the_second_claim`
in `tests/service/test_interrupted_configurations.py` check it; they failed (4 cases) before the fix.

### Gates (T023)

Date: 2026-12-08, Python 3.11.

- `uv run invoke format`: passed, no file changed.
- `uv run invoke lint`: passed (exit 0). ty reports 37 warnings and no error: 35
  `unused-ignore-comment` and 2 `possibly-missing-submodule`, all in test files that this chunk did
  not change.
- `uv run ruff check .`: all checks passed.
- `uv run invoke tests.tests-unit`: 14357 passed, 0 failed, 6 skipped, 6 xfailed, 168 warnings, in
  135 seconds.
- `uv run invoke tests.check-310`: not run. The merged base removed Python 3.10 support and the
  task no longer exists.
- Store tests on PostgreSQL: not run. `PRODUCT_STORE_TEST_POSTGRESQL_DSN` is not set in this
  environment.
- `uv run infrahub-sync --help`, `configs --help`, `runs --help`: exit 0.

### Acceptance guide (T024)

1. `uv run pytest tests/service -k "interrupted" -q`: 171 passed, 4338 deselected.
2. `uv run pytest tests/service -k "in_progress" -q`: 30 passed, 4479 deselected.
3. `uv run invoke tests.tests-unit`: 14357 passed, 0 failed. Against the T002 baseline of 14171
   passed, 186 more tests pass and none fails (SC-004). `git diff fc7092c09..HEAD --diff-filter=M
   -- tests` shows that the expected results of existing tests changed in one file only,
   `tests/service/test_config_routes.py`, for the behaviour that the contract changes on purpose
   (row "First attempt failed with an error in a live process"):
   - a configuration request that fails with a `503` now releases its receipt for every error
     family, so the retry runs again (`retry.status_code == status`, events
     `["unavailable", "unavailable"]`) instead of answering `409 idempotency-in-progress`;
   - a failure that occurs after the commit now replays the stored answer
     (`receipt.state == "accepted"`) instead of answering `409 idempotency-in-progress`.

   No other existing test of replay, `idempotency-conflict` or `idempotency-in-progress` changed
   its expected result. The two configuration tests above also check `mutation_id` now.
4. PostgreSQL: not run, because `PRODUCT_STORE_TEST_POSTGRESQL_DSN` is not set. The row lock of the
   fence is tested on SQLite only in this environment.
5. Gates: `invoke format`, `invoke lint` and `ruff check .` passed, as listed above.
   `invoke tests.check-310` no longer exists.
