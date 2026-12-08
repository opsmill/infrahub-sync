# Implementation report: spec 036, Sync writes to destinations other than Infrahub

- Status: INCOMPLETE. Every task that could start now is done except T017, which is partly done. T027 to T033 are blocked by design (see "Tasks not completed"). No test evidence is missing.
- Spec directory: `dev/specs/036-write-non-infrahub-destinations`
- Base commit: `6f4840351`
- Head commit before the review fixes: `8ef7199df`
- Head commit after the review fixes: `f01c18a32`, followed by the commit of this report
- Wall-clock time: about 5.5 hours (from 14:50Z to 20:15Z on 2026-12-08)
- Mode: autonomous parent. Each chunk ran in its own subagent with a clean context.

## Chunk ledger

The chunk subagents did not return their reports through the hand-back channel. For each chunk, the orchestrator checked the state itself:

- the tree is clean
- nothing changed under `infrahub_sync/adapters/`
- the chunk's tasks are ticked
- the commit trailers are correct
- the chunk's tests pass when run again

| Chunk | Tasks | Done / partial / blocked | Commits | Notes |
|-------|-------|--------------------------|---------|-------|
| 1. Setup | T001, T002 | 2 / 0 / 0 | `9791b0ec4`, `9370ecd19` | T001 holds literal fingerprints and plan checksums captured at `6f4840351`. T002 adds `tests/plan/test_external_destination_helper.py`. |
| 2. Foundational | T003–T007 | 5 / 0 / 0 | `e51c65c7d`, `1d941e7d8` | Removed the old test that refused both roles under the name `infrahub`. The reserved name is still refused at install with `adapter-name-reserved` (T003). |
| 3. US3 registration | T008–T011 | 4 / 0 / 0 | `9c77e425c`, `0445304e1`, `40646f9f3` | The declaration parity golden file gains `destination-branch-unsupported` findings. Added `tests/helpers/installed_destination.py`. |
| 4. US1 run parameter | T012–T017 | 5 / 1 / 0 | `ec202f88f`, `1c50237a6` | T017 is partly done (see below). |
| 5. US2 Infrahub unchanged | T018, T019 | 2 / 0 / 0 | `2a917faba`, `8746bddbb` | 7 CLI tests fail when `FORCE_COLOR=0` is set. They also fail at the base commit, so this branch did not cause them. |
| 6. US4 failures | T020–T024 | 5 / 0 / 0 | `f68932bee`, `e8e09d72d`, `055307c21` | `frontend/src/api/types.generated.ts` did not need to change, because it holds no failure-type values. |
| 7. US5 converter | T025, T026 | 2 / 0 / 0 | `9133393d7`, `3e3bbece3` | The CLI reference was regenerated. |
| 8. Documents | T034–T039 | 6 / 0 / 0 | `2fb70f4cc`, `48781d1da`, `2d2b529a9`, `8ef7199df` | ADR 0072 marks the worker-job check as proposed. `2fb70f4cc` fixes rumdl indentation in the design document. |

## Tasks not completed

- T017, partly done. The Protocol `infrahub_sync/plan/peer_resolver.py` and its `ty` and runtime test are done. The import change at `infrahub_sync/plan/write_surface.py:23` is not made, because with it `ty` refuses `InfrahubAdapter` as a `PlannedWriteDestination`: the adapter types `peers` with its own resolver class. The fix belongs in `infrahub_sync/adapters/infrahub.py`, which this run must not edit (PR #465 or the move of the module).
- T027, T028 and T032 are done (2026-12-08), after the product owner amended Principle VI to version 4.1.0 and
  decided that every destination runs the check as a worker job. See tasks.md.
- T029 and T030 are done (2026-12-08). T281 is done, and this branch is stacked on its branch
  (`031-t281-load-destination-adapter`). T031 waits for the Peering Manager adapter.
- T033 is a question for the product owner. It contains no code.

## Local-pass evidence

The orchestrator ran each chunk's tests again after the chunk ended. All runs are offline unit tests on macOS with Python 3.11.

| Test id | Type | Run command | Passed at (ISO 8601) | Environment context | Verbatim pass line |
|---------|------|-------------|----------------------|---------------------|--------------------|
| `tests/runtime_schema/test_infrahub_fingerprint_unchanged.py` (6 tests) | unit | `uv run pytest tests/runtime_schema/test_infrahub_fingerprint_unchanged.py -q` | 2026-12-08T18:18:23Z | n/a | `6 passed in 8.10s` |
| `tests/plan/test_external_destination_helper.py` (11 tests) | unit | `uv run pytest tests/plan/test_external_destination_helper.py -q` | 2026-12-08T15:04:00Z | n/a | `11 passed in 0.19s` |
| `tests/adapter_files/test_destination_declaration.py`, `tests/configuration/test_destination_capabilities.py`, `tests/configuration/test_schema_validation.py`, and T001 | unit | `uv run pytest <files> -q` | 2026-12-08T15:26:12Z | n/a | `122 passed in 0.45s` |
| `tests/product_store/test_destination_declaration_source.py`, `tests/configuration/test_destination_branches.py`, `tests/service/test_schedule_admission.py`, `tests/service/test_worker_credentials_route.py`, and T001 | unit (SQLite legs) | `uv run pytest <files> -q` | 2026-12-08T16:05:23Z | SQLite only; the PostgreSQL legs did not run | `99 passed, 1 warning in 42.09s` |
| `tests/runtime_schema/test_registered_destination.py`, `tests/plan/test_external_destination_apply.py`, `tests/plan/test_destination_only_peer.py`, `tests/plan/test_peer_resolver_protocol.py`, and T001 | unit | `uv run pytest <files> -q` | 2026-12-08T16:50:50Z | n/a | `82 passed in 1.28s` |
| `tests/test_potenda_check_plan.py` | unit | `uv run pytest tests/test_potenda_check_plan.py -q` | 2026-12-08T16:59:38Z | n/a | `12 passed in 0.37s` |
| `tests/service/test_failure_cause.py`, `tests/plan/test_external_destination_apply.py`, `tests/service/test_flow_and_prefect.py`, `tests/cli/test_failure_output.py`, and T001 | unit | `env -u FORCE_COLOR uv run pytest <files> -q` | 2026-12-08T17:41:22Z | `FORCE_COLOR` unset; a temporary Prefect server is started by the tests | `1918 passed, 1 warning in 6.69s` |
| `tests/configuration/test_conversion.py`, `tests/configuration/test_conversion_declarations.py`, `tests/cli/test_convert_command.py`, and T001 | unit | `env -u FORCE_COLOR uv run pytest <files> -q` | 2026-12-08T18:06:06Z | `FORCE_COLOR` unset | `320 passed in 1.74s` |
| Review fixes: the ten test files listed under "Review findings" | unit (SQLite legs) | `env -u FORCE_COLOR uv run pytest <files> -q -p no:randomly` | 2026-12-08T20:12:03Z | `FORCE_COLOR` unset; the PostgreSQL legs did not run | `2190 passed, 1 warning in 5.48s` |
| Full unit tier after the review fixes | unit | `env -u FORCE_COLOR uv run invoke tests.tests-unit` | 2026-12-08T20:11:56Z | `FORCE_COLOR` unset | `15975 passed, 5 skipped, 6 xfailed, 168 warnings in 145.93s` |
| Full unit tier before the review fixes (includes the other modified tests: `tests/adapter_files/test_declaration.py`, `tests/configuration/test_validation_core.py`, `tests/configuration/test_conversion_examples.py`, `tests/configuration/test_conversion_live_schema.py`, `tests/adapter_files/test_names.py`, `tests/plan/test_report_models.py`, `tests/service/test_run_log_next_step.py`) | unit | `env -u FORCE_COLOR uv run invoke tests.tests-unit` | 2026-12-08T18:18:18Z | `FORCE_COLOR` unset | `15936 passed, 5 skipped, 6 xfailed` |

## Review findings

Review mode: command (/code-review)

The `code-review` skill reviewed the `infrahub_sync/` code in `6f4840351..8ef7199df` at the `high` level. It did not review the documents or the tests line by line, and it ran no tests. It reported ten findings: five rated important and five rated nit (minor). The user ruled that every finding is critical and must be fixed, with none deferred. A clean-context subagent fixed all ten, and the orchestrator checked the fixes.

| # | Severity | File | Summary | Outcome |
|---|----------|------|---------|---------|
| 1 | important | `infrahub_sync/service/schedules.py`, `store.py`, `flow.py` | Schedule creation, the worker's adapter load and the revalidation after an install validated without the installed destination declaration, so they reported `missing-adapter`. | Fixed in `541dc7696` and `1b35ce16b`. The store adds the active destination version (`_with_installed_destination`). Test: `tests/service/test_schedules_adapter_validation.py`. |
| 2 | important | `infrahub_sync/service/flow.py` | `_declarations_of_run` did not pass `destination_name`, so the worker could not resolve the settings and credentials of an installed destination. | Fixed in `541dc7696`. Test: `tests/service/test_declarations_of_run.py`. |
| 3 | important | `infrahub_sync/runtime_schema/worker.py` | When the schema read of a destination outside Sync failed, the message blamed Infrahub and named an empty branch. | Fixed in `9a835f467`. A new error in `runtime_schema/errors.py` names the adapter and gives no branch. Test: `tests/runtime_schema/test_registered_destination.py`. |
| 4 | important | `infrahub_sync/potenda/__init__.py` | Broad HTTP client errors were treated as operational failures for every destination, Infrahub included. | Fixed in `edd965d6f`. The errors now apply only to destinations other than Infrahub, narrowed to `requests.HTTPError`, `ConnectionError` and `Timeout`, and `httpx.HTTPStatusError`, `NetworkError` and `TimeoutException`. For Infrahub they stay defects. FR-018a in spec.md and `contracts/failure-types.md` are updated to the user's ruling. Tests: `tests/cache/test_apply_plan.py`, `tests/plan/test_external_destination_apply.py`. |
| 5 | important | `infrahub_sync/potenda/__init__.py` | A `PlanArtifactError` from an outside adapter was printed verbatim, so its text could carry a response body or a token. | Fixed in `edd965d6f`. For a destination other than Infrahub, only the type name is printed. Test: `tests/cli/test_failure_output.py`. |
| 6 | nit | `infrahub_sync/configuration/conversion.py` | `configs convert` accepted a source adapter whose declaration states only the role `destination`. | Fixed in `94fe077c0`, with the documents updated in `f01c18a32`. Test: `tests/configuration/test_conversion.py`. |
| 7 | nit | `infrahub_sync/service/failure_cause.py` | The classification of a failed write did not read `request_error_modules` from the destination declaration. | Fixed in `541dc7696`. Test: `tests/service/test_failure_declarations.py`. |
| 8 | nit | `infrahub_sync/runtime_schema/worker.py` | One refusal message covered two different conditions. | Fixed in `9a835f467`. Each condition has its own message. Test: `tests/runtime_schema/test_registered_destination.py`. |
| 9 | nit | `infrahub_sync/potenda/__init__.py` | The apply failure message named the operation twice. | Fixed in `edd965d6f`. Test: `tests/cli/test_failure_output.py`. |
| 10 | nit | `infrahub_sync/service/flow.py` | `_failure_destination` caught the broad `except Exception`. | Fixed in `230a4a00e`. It now catches `LookupError`, `ConfigurationPackageParseError` and the store read errors. The other `except Exception` clauses in `flow.py` were there before this run. |

Evidence after the rebase onto `origin/feat/adapter-runtime-and-browser-session` (`55c8cbd90`) and the follow-ups,
at head `8bcd64c9d`, on 2026-12-08 (UTC). It replaces the evidence at `f01c18a32`, which ran before the rebase.

- `uv run invoke lint` exited with 0. `rumdl` found no issue in 211 files, Ruff printed `All checks passed!`, and
  `ty` printed 38 warnings and no error.
- `env -u FORCE_COLOR uv run invoke tests.tests-unit` printed
  `16024 passed, 5 skipped, 6 xfailed, 168 warnings in 140.56s`.
- `env -u FORCE_COLOR uv run pytest tests/runtime_schema/test_infrahub_fingerprint_unchanged.py -q` printed
  `6 passed`. The six pinned values were not changed.
- `uv run invoke docs.generate` exited with 0 and changed no generated file.
- [quickstart-results.md](./quickstart-results.md) records the same runs.

Limits of this review:

- The seven fix commits, `541dc7696` to `f01c18a32`, were not reviewed again.
- Step 6 of `plan.md` named `requests.RequestException` and `httpx.HTTPError` until commit `8bcd64c9d`, which aligns it with spec.md (FR-018a) and the contract.

## Autonomous decisions

- The status is INCOMPLETE, not DONE, because T017 is partly done. T017 waits on an annotation in `infrahub_sync/adapters/infrahub.py`, which this run must not edit. T027 to T033 are blocked by design and do not count as failures of this run.
- FR-018a in spec.md and `contracts/failure-types.md` were narrowed to the HTTP error classes of the user's ruling on review finding 4. The text records the change as made by the review of 2026-12-08.
- T017: the Protocol was added without changing the `write_surface.py` import, and the task is recorded as partly done. Redesigning around the type error would have meant editing `infrahub_sync/adapters/`.
- The session working on PR #465 has not been told about the new Protocol at `infrahub_sync/plan/peer_resolver.py`. The lead needs to relay this. tasks.md asks for that message before the T017 commit, but this run cannot ask anyone.
- This run did not rebase on PR #465 around the `[#465]` tasks (T013, T017), although tasks.md asks for it. The lead's rules forbid a rebase.
- The checkpoint-commit skill says to run `git add -A`. Instead, every commit names its paths explicitly, as the lead's rules require.
- The chunk reports did not come back through the hand-back channel, so the orchestrator checked each chunk itself.
- The chunk 1 subagent ran `uv sync --all-groups --all-extras` because the worktree lacked pytest-cov and xdist. `uv.lock` did not change.
- The Hivemind memory server could not be reached for most of the run, so no notes were written to it.

## Suggested next steps

1. Tell the session on PR #465 about `infrahub_sync/plan/peer_resolver.py` and the `peers` annotation that blocks the rest of T017.
2. T281 is done and stacked under this branch; T029 and T030 are done. Do T031 when the Peering Manager adapter
   exists, then finish T017.
3. The product owner answered R8 (T027, T028 and T032 are done) and R11 (T033). Ask the product owner to confirm
   that "an administrator" in the 4.1.0 text of Principle VI covers an account with the Configuration Manager role
   (spec.md, "Decided by the product owner (2026-12-08)").
4. Run the PostgreSQL legs of the changed service and product-store tests.
5. Open a pull request when the lead decides to.
