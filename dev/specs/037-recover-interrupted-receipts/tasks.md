# Tasks: retry a request with the same key after a stop

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/retry-after-interruption.md](contracts/retry-after-interruption.md),
[quickstart.md](quickstart.md).

**Tests**: required. FR-011 asks for a test per request; each task below that changes behaviour
starts with tests that fail.

**Conventions for every task**:

- Work in `/Users/bkohler/automation/opsmill/infrahub-sync/.worktrees/037-recover-interrupted-receipts`.
- `store.py` is `infrahub_sync/product_store/store.py`. It has three layers that change
  together: the `ProductStore` protocol (around line 1509), the record store (the SQL
  implementation, `claim_mutation` around line 4229) and the redacting projection
  (`ProductStoreProjection`, `claim_mutation` around line 8186). Find code by name; line numbers
  move.
- A stop is simulated with the test-only `ProcessStop(BaseException)` of T003, never with
  `KeyboardInterrupt` (it stops pytest).
- After each task: `uv run invoke format`, the tests the task touches, then one commit with
  explicit paths (`git commit -- <paths>`), ending with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and no `Claude-Session` trailer.
  Do not push and do not open a pull request.

## Phase 1: Setup

- [X] T001 Merge the current head of `origin/feat/adapter-runtime-and-browser-session` into this branch (`git fetch origin` then `git merge origin/feat/adapter-runtime-and-browser-session`). That branch has moved past `82cd69d55`; it is about to drop Python 3.10 and to replace `timezone.utc` with `UTC` across about 200 files, so new code follows whichever form the merged branch uses. If the merge has conflicts outside `dev/specs/037-recover-interrupted-receipts/`, stop and report them.
- [X] T002 Run `uv sync --extra dev --extra prefect --extra service` and `uv run invoke tests.tests-unit` once, and record the number of passing tests in `dev/specs/037-recover-interrupted-receipts/opsmill-implement-report.md` as the baseline for SC-004.

## Phase 2: Foundational (claim time, reclaim and fence — blocks every story)

**Goal**: the store can store an answer in a write's transaction, reclaim an old claim, and refuse a late commit (research R2, R3, R4; critique E1, E2, E5, E8).

- [ ] T003 [P] Add the test helper `ProcessStop(BaseException)` and a fixture that gives a record store with a short reclaim age (for example 1 second, or a clock that the test moves) in `tests/product_store/receipt_helpers.py`. Docstring: why `BaseException` and why not `KeyboardInterrupt`.
- [ ] T004 Write failing store tests in `tests/product_store/test_receipt_claims.py`:
  - `claim_mutation` returns the claim time for a `reserved` receipt and `None` for a `processing` receipt younger than the reclaim age;
  - it returns a new claim time for a `processing` receipt older than the reclaim age, and logs `mutation receipt reclaimed` with the receipt, the operation and the age (read through `caplog`);
  - the claim time text has the format of `isoformat(timespec="microseconds")` in UTC, including a time whose microseconds are zero;
  - `release_mutation` with the current claim time sets `reserved`; with an older claim time it changes nothing;
  - the transaction helper of T006 stores the answer and events when the claim time matches, and raises `ReceiptClaimLostError` and rolls back a row written in the same transaction when it does not;
  - an `accepted` receipt is never reclaimed.
- [ ] T005 Add `ReceiptAnswer` (frozen Pydantic model or dataclass, matching the style of `MutationReceipt`) to `infrahub_sync/product_store/models.py` with the fields of `data-model.md`: `receipt_id: str`, `claimed_at: str`, `status: int`, `body_for: Callable[[T], Mapping[str, Any]]`, `events: Sequence[AuditEvent] = ()`. Add `ReceiptClaimLostError` next to the store's other errors (find `class AdapterVersionNotFoundError` for where they live) with a docstring that says a newer attempt holds the receipt.
- [ ] T006 In the record store of `infrahub_sync/product_store/store.py`:
  - change `claim_mutation` to return `str | None` (the claim time) and to claim `state = 'reserved'` or `state = 'processing' AND updated_at < cutoff`, where the cutoff is now minus the reclaim age; add the reclaim age as a constructor parameter, default 15 minutes, as a named module constant; log a reclaim with `structlog`;
  - change `release_mutation` to take `claimed_at: str` and update only `state = 'processing' AND updated_at = claimed_at`;
  - add a helper used at the start of a write's transaction that locks the receipt row with the write-first pattern used in `cancel_planned_run` (`UPDATE ... SET receipt_id = receipt_id WHERE receipt_id = ? AND state = 'processing' AND updated_at = ?`) and raises `ReceiptClaimLostError` when no row matches, and a helper used at its end that writes `accepted`, the status, the body and the events (reuse `_answer_receipt_row` and `_insert_event`);
  - write every receipt `updated_at` with `isoformat(timespec="microseconds")` in UTC;
  - give `complete_mutation` an optional `claimed_at: str | None`; when it is set, store the answer only for `state = 'processing' AND updated_at = claimed_at`, and raise `ReceiptClaimLostError` otherwise. It serves requests that answer without a store write (research R2).
  - `body_for` is called with values the store passes and must make no store call: a read through another store method opens another connection that does not see the uncommitted row. When an answer needs more than the written row, the store method reads it with its own cursor in the transaction.
- [ ] T007 Update the `ProductStore` protocol and the projection in `infrahub_sync/product_store/store.py` for the new signatures. The projection redacts the `ReceiptAnswer` (receipt, body, events) with the request's secrets as `complete_mutation` does. Add a projection helper that redacts a `ReceiptAnswer`, for T010 to T017 to call.
- [ ] T008 Update every caller of `claim_mutation` and `release_mutation` for the new return type and parameter, with no other behaviour change: `infrahub_sync/service/adapter_removal.py`, `adapter_actions.py`, `adapter_access_actions.py`, `credential_actions.py`, `schedules.py`, `config_routes.py`, `service.py` (find them with `grep -rn "claim_mutation\|release_mutation" infrahub_sync tests`). Tests that call them directly change with them. Run T004 and `uv run pytest tests/service tests/product_store -q -x` until green.

**Checkpoint**: run `uv run invoke tests.tests-unit`. The count matches T002 plus the new tests.

## Phase 3: User Story 1 — retry an adapter version removal after a stop (P1) 🎯 MVP

**Goal**: US1 of the spec. **Independent test**: `uv run pytest tests/service/test_interrupted_adapter_removal.py -q`.

- [ ] T009 [US1] Write failing tests in `tests/service/test_interrupted_adapter_removal.py`, one per stop point of `quickstart.md` section 1: stop after the commit and before the HTTP answer (retry returns `200` with the version `removed`, one removal event); stop inside the transaction after the change (nothing saved; after the reclaim age the retry removes the version); stop after the claim and before the change; late commit after a reclaim (`409 idempotency-in-progress` with `mutation_id`, one change, the second claim kept). Use the fixtures of `tests/service/test_adapter_removal_route.py`.
- [ ] T010 [US1] `remove_adapter_version` in `infrahub_sync/product_store/store.py` (protocol, record store, projection) takes `answer: ReceiptAnswer | None = None`; with an answer it runs the T006 helpers inside its transaction. `AdapterRemoval.remove` in `infrahub_sync/service/adapter_removal.py` passes the answer (body `self._resource(change.version).model_dump(mode="json")`, status `_REMOVED_STATUS`; first check that the injected `_resource` makes no store call, and if it does, have the store read what it needs with its own cursor), no longer calls `complete_mutation`, releases with the claim time on every error, and maps `ReceiptClaimLostError` to `409 idempotency-in-progress`.

**Checkpoint**: T009 passes; `uv run pytest tests/service/test_adapter_removal_route.py tests/product_store/test_adapter_removal.py -q` passes unchanged.

## Phase 4: User Story 2 — retry every other request that writes, after a stop (P1)

**Goal**: US2 of the spec, request by request. Each task is one request family and can be done in any order after Phase 2.

- [ ] T011 [P] [US2] Adapter install. Failing tests in `tests/service/test_interrupted_adapter_install.py` (the four stop points; the retry answers `201` with the body of `install_result(action)`, not `200 unchanged`). Then `install_adapter_version` in `store.py` takes the answer, and `install_adapter_source` in `infrahub_sync/service/adapter_actions.py` passes it and stops calling `complete_mutation` for an install. An install with `check: true` changes nothing and keeps `complete_mutation`, with the claim time; test that a stop before it lets a reclaim run the check again. Keep the change to `install_adapter_version` to the new parameter only: the T281 session changes the same function.
- [ ] T012 [P] [US2] Adapter sources. Failing tests in `tests/service/test_interrupted_adapter_sources.py` for create, set token and delete. Then `create_adapter_source`, `set_adapter_source_token` and `delete_adapter_source` in `store.py` take the answer, and `_mutate` in `infrahub_sync/service/adapter_access_actions.py` passes it (the `act` callables receive it). No answer holds the token (FR-010): assert it in the tests.
- [ ] T013 [P] [US2] Credentials. Failing tests in `tests/service/test_interrupted_credentials.py` for create, set, describe and delete; the set retry must leave one new revision, not two. Then `create_stored_credential`, `change_stored_credential_value`, `set_stored_credential_description` and `delete_stored_credential` in `store.py` take the answer, and `_mutate` in `infrahub_sync/service/credential_actions.py` passes it. No answer, log or error holds the value (FR-010).
- [ ] T014 [P] [US2] Configurations. Failing tests in `tests/service/test_interrupted_configurations.py` for register and new version; the version retry answers `201` with `CONFIG_VERSION_REGISTERED`, not `200 retrieved`; one `config_event`. Then `create_configuration` and `add_configuration_version` in `store.py` take the answer, `register` and `create_version` in `infrahub_sync/service/configs.py` pass it through (the configuration summary that `register` reads with `lookup_configuration` after its write is read by `create_configuration` with its own cursor and passed to `body_for`), the accepted `config_event` moves into `ReceiptAnswer.events`, and `mutate` in `infrahub_sync/service/config_routes.py` releases with the claim time on every error, including the `503` cases that leave the receipt `processing` today (research R4). Update the comment there that explains why the receipt stays `processing`.
- [ ] T015 [P] [US2] Schedules. Failing tests in `tests/service/test_interrupted_schedules.py` for create, change, pause, resume, delete and take over, using `tests/service/schedule_fixtures.py`: a stop before the Prefect match leaves a stored answer with `prefect_synced` false; the retry returns it and runs the match; one accepted event; one Prefect schedule. Then `create_schedule` and `update_schedule` in `store.py` take the answer with the accepted event, its body built from the written schedule row only (fields that need other reads are filled by the replacement after the match); a request whose schedule is already in the target state (`wanted is schedule`) makes no write and keeps `complete_mutation` with the claim time; add a projection method that replaces `response_body` of an `accepted` receipt (`UPDATE ... WHERE receipt_id = ? AND state = 'accepted'`), redacted; `_answer` in `infrahub_sync/service/schedules.py` calls it after the match instead of `complete_mutation`. The `503 orchestration-unavailable` answer stays as today (research R5).
- [ ] T016 [P] [US2] Run cancel. Failing-first tests in `tests/service/test_interrupted_run_cancel.py`: a stop after the claim and before `request_execution_cancellation` is reclaimed and the retry cancels; a stop after the intent is completed by the cancellation deadline and the retry replays it; two attempts after a reclaim produce one cancellation request (research R6). Change code in `infrahub_sync/service/service.py` only if a test fails.
- [ ] T017 [P] [US2] Run start and run actions. Tests in `tests/service/test_interrupted_run_submission.py` that pin today's behaviour for `plan`, `sync`, `verify`, `apply` and `runs resume`: a stop after `add_prefect_execution` and before `complete_mutation` leaves the receipt `reserved`; the retry submits with the same Prefect key, creates no second flow run and returns `202` with one accepted event. No code change expected.

**Checkpoint**: every T011–T017 file passes; `uv run invoke tests.tests-unit` passes.

## Phase 5: User Story 3 — a request that is still running keeps its protection (P1)

**Goal**: FR-006, SC-003. **Independent test**: `uv run pytest tests/service/test_receipt_in_progress.py -q`.

- [ ] T018 [US3] Tests in `tests/service/test_receipt_in_progress.py`: an adapter install whose fetch is held (patch the fetch to wait on an event) answers a second request with the same key `409 idempotency-in-progress` while the claim is younger than the default reclaim age (move the clock, do not sleep); once the claim is older, the second request runs, the first one's late commit fails with `409 idempotency-in-progress`, and the test counts one saved install. Also find whether the checks of the locked libraries against the package indexes (`read_locked_libraries` in `infrahub_sync/service/adapter_source_install.py`) run under the same `FETCH_TIME_LIMIT_SECONDS` deadline as the fetch, and record the answer in `opsmill-implement-report.md`.

## Phase 6: User Story 4 — other requests on a run are not blocked (P2)

**Goal**: FR-008, research R7.

- [ ] T019 [US4] Test in `tests/service/test_interrupted_run_submission.py` (same file as T017, run after it): after a stop of an `apply` between `add_prefect_execution` and `complete_mutation`, a `runs cancel` on the run is not refused with `run-execution-conflict` once the `apply` retry has completed its receipt. No code change expected.

## Phase 7: Polish and cross-cutting concerns

- [ ] T020 Remove what has no caller left: `grep -rn "complete_mutation" infrahub_sync`. Keep `complete_mutation` for run submission, the cancel refusal, `adapters install --check` and the schedule requests that make no write; remove parameters that no caller passes. In `infrahub_sync/product_store/store.py`.
- [ ] T021 [P] Documentation. Find the developer page that describes receipts (`grep -rln "idempotency" docs/docs/development`) and describe the three rules of `plan.md` (answer with the change, reclaim after 15 minutes with the claim time as the check, release on every error). In `docs/docs/reference/sync-http-api.mdx`, where `idempotency-in-progress` is described, add that a request interrupted by a stop can be sent again with the same key after 15 minutes. Follow the organization writing rules: plain English, the operator as the subject.
- [ ] T022 [P] Add the news fragment: `uv run --extra dev towncrier create -c "A request interrupted by a stop of the Sync API can be sent again with the same Idempotency-Key: the retry returns the stored answer, or runs the request again after 15 minutes, instead of answering 409 idempotency-in-progress." 469.fixed.md`.
- [ ] T023 Gates: `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`, `uv run invoke tests.tests-unit`, and `uv run invoke tests.check-310` if the merged branch still has it (T001 may have removed Python 3.10). Run the store tests on PostgreSQL when `PRODUCT_STORE_TEST_POSTGRESQL_DSN` is set; otherwise record in `opsmill-implement-report.md` that they did not run.
- [ ] T024 Walk through `quickstart.md` sections 1–5 and record each result in `dev/specs/037-recover-interrupted-receipts/opsmill-implement-report.md`, with the test count against the T002 baseline (SC-004).

## Dependencies

- T001 → T002 → Phase 2 (T003 ∥ T005, then T004, T006, T007, T008).
- Phase 2 blocks every story.
- US1 (T009–T010) first, as the model for the others.
- US2 tasks T011–T017 are independent of each other after Phase 2 and US1. They touch different service files, but T011–T015 all change `store.py`: run them one after another, or in parallel only with a merge of `store.py` after each.
- US3 (T018) after T011. US4 (T019) after T017.
- Phase 7 after all stories.

## Parallel examples

- Phase 2: T003 and T005 together.
- Phase 4: T016 and T017 (tests only, no `store.py` change) in parallel with any one of T011–T015.
- Phase 7: T021 and T022 together.

## Implementation strategy

- **MVP**: Phase 1, Phase 2 and US1 close the gap that issue #469 reports (adapter removal) and prove the shared mechanism.
- **Then**: US2 request by request, each a commit that can be reviewed alone; US3 and US4 pin the guarantees.
- **Stop points**: after each phase checkpoint, the unit tier passes.
