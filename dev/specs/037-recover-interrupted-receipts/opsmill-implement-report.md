# Implementation report: spec 037

## Baseline (T002)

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

## Install duration (T018)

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

## Removal of unused code (T020)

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

## Configuration answer without `mutation_id`

A configuration request refused with `409 idempotency-in-progress` carried no `mutation_id`, both
when another attempt held the receipt and when a newer attempt claimed it (`ConfigsClaimLostError`).
The other services include it, and the contract says that the `mutation_id` of an answer is the
receipt of the first attempt. Both answers now carry it (commit `78156102c`). The two tests
`test_interrupted_configuration_request_in_progress_is_refused_before_the_reclaim_age` and
`test_interrupted_configuration_request_with_a_late_commit_after_a_reclaim_is_refused_and_keeps_the_second_claim`
in `tests/service/test_interrupted_configurations.py` check it; they failed (4 cases) before the fix.

## Gates (T023)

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

## Acceptance guide (T024)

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
