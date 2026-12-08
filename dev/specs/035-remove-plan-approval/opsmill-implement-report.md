# Implementation report: removal of plan approval

- **Status**: COMPLETE. All 45 tasks are done. The important review finding is fixed after the
  review, in `31c62ff6f`: `infrahub-sync sync` now asks to confirm the destination branch, and
  `--yes` skips the question (see "Decisions after the review"). The PostgreSQL legs have not run.
- **Spec directory**: `dev/specs/035-remove-plan-approval`
- **Branch**: `035-remove-plan-approval`, cut from `034-delegate-account-roles` (PR #466) at
  `d49639440`. Not pushed; no pull request.
- **Base commit** (after preparation): `abcfa8e5c`. **Head commit**: the commit of this report.
- **Tasks**: 45 of 45 done.

## Chunk ledger

| Chunk | Tasks | Outcome | Commits | Flagged |
| --- | --- | --- | --- | --- |
| Phase 1, setup | T001–T002 | 2 ✅ | `d379ad367` | Type generation from an in-process OpenAPI dump matches the committed file byte for byte with Python 3.13; with 3.11 only two HTTP status descriptions differ. T033 uses a Python 3.13 environment outside the worktree. |
| Phase 2, constitution and ADR | T003–T007 | 5 ✅ | `482b7e387` | Constitution 2.3.0 → 3.0.0, and 4.0.0 after the merge of PR #465. The constitution has no history block, so the version is recorded in ADR 0071 and the ADR README, as earlier amendments did. ADR 0052 and 0056 read "Accepted; amended by ADR 0071". |
| US1, service rules and route | T008–T013 | 6 ✅ | `af75d41c8`, `dc360385b` | Tests outside the task list changed because they used the route (account presentation, account routes, account deletion, free text, role surface, plan format 5). Two automatic-resume "refused" cases now use a `credential-not-found` refusal. |
| US1, CLI and wording | T014–T018 | 5 ✅ | `f819ab9c6`, `228bd7495` | `ChecksumApprovalRefusal` renamed `ChecksumMismatchRefusal`. An integration test that ran `approve` after an account was disabled was deleted. |
| US3, automatic resume | T019–T021 | 3 ✅ | `cd6d0d06d` | One test, "the next record ends at once and the run counts once", used the approval setting and was deleted; no other reason ends the next record at once, so that case has no test now. |
| US2, schedules | T022–T024 | 3 ✅ | `b34477d83` | `approval-required` also removed from `_STOPPED_ACTIONS` in `cli.py`. A store test of a stop in the admission was deleted; the service test of the owner stop covers that path. The smoke test now only checks that a default-branch schedule starts on time. |
| US4, record and fields | T025–T030 | 6 ✅ | `30eafa603` | An earlier database with the four approval columns is refused at start-up (research R1). `RUN_CANCELLED_MESSAGE` and the `runs cancel` help say "cannot be applied". |
| US4, web interface | T031–T034 | 4 ✅ | `d010123e6` | The frontend test run needed `git submodule update --init --depth 1 frontend/vendor/infrahub`; nothing tracked changed. The regenerated types lose only approval items. |
| US5, deployment and documentation | T035–T039 | 5 ✅ | `5cb7760f6` | Help text in `cli.py` and `cli_accounts.py` changed so the generated CLI reference has no approval. The upgrade text is a section of `compose-deployment.mdx`. `kubernetes-deployment.mdx` keeps one sentence: the Sync API does not read what `settings.requireApproval` sets. `scripts/capture_ui_screenshots.py` and its fixtures are not tracked on this branch. |
| Final checks | T040–T045 | 6 ✅ | `9c92d3b54` | ADR bodies are records: ADRs 0027, 0029, 0033, 0036, 0038, 0046, 0050, 0057 and 0066 now carry "amended by ADR 0071" in their status line, and ADR 0071 lists them. |

Orchestrator commits: `0ddd19b4f` (spec FR-11 names version 3.0.0) and `8741cfad4` (review fixes).

## Tasks not completed

None.

## Local-pass evidence

| Test id | Type | Run command | Passed at | Environment | Pass line |
| --- | --- | --- | --- | --- | --- |
| `tests/service/test_http_api.py::test_apply_without_approval_when_old_setting_is_set`, `::test_sync_when_old_setting_is_set`, `tests/service/test_settings.py::test_service_starts_with_old_setting_invalid_value` | unit | `uv run pytest -q <ids>` | 2026-12-08T11:40:38Z | macOS, Python 3.11, SQLite | `3 passed, 1 warning in 1.47s` |
| `tests/service/test_http_api.py::test_approve_route_is_gone`, `::test_the_openapi_document_has_no_approve_route_under_runs`, changed "refused" cases of `test_automatic_resume.py` | unit | `uv run pytest -q <ids> tests/service/test_automatic_resume.py -k "approve_route or refused"` | 2026-12-08T11:54:12Z | same | `11 passed, 84 deselected, 1 warning in 2.73s` |
| `tests/cli/test_client_commands.py::test_approve_command_is_gone` and changed CLI/client tests | unit | `uv run pytest tests/cli tests/client -q -n 8` | 2026-12-08T11:57:06Z | same | `1523 passed, 8 warnings in 8.85s` |
| Renamed checksum tests in `tests/cache/test_apply_plan.py`, `tests/test_potenda_check_plan.py`, `tests/plan/test_format_5.py` | unit | `uv run pytest tests/cache/test_apply_plan.py tests/test_potenda_check_plan.py tests/plan/test_format_5.py -q` | 2026-12-08T12:02:16Z | same | `68 passed in 0.25s` |
| `tests/service/test_automatic_resume.py::test_automatic_resume_when_old_setting_is_set` and changed resume tests | unit | `uv run pytest tests/service tests/product_store -q -n 8 -k "resume"` | 2026-12-08T12:04:26Z | same | `319 passed, 8 warnings in 26.49s` |
| `tests/service/test_schedule_admission.py::test_default_branch_start_when_old_setting_is_set`, `tests/service/test_schedule_routes.py::test_create_default_branch_schedule_when_old_setting_is_set` | unit | `uv run pytest -q -v <ids>` | 2026-12-08T12:10:46Z | same | `2 passed, 1 warning in 1.55s` |
| Changed schedule tests | unit | `uv run pytest tests/service -q -n 8 -k schedule` | 2026-12-08T12:09:55Z | same | `420 passed, 8 warnings in 33.46s` |
| `test_me_has_no_approval_required_field`, `test_run_resource_has_no_approval_field`, `test_product_runs_has_no_approval_columns`, `test_earlier_database_with_approval_columns_is_refused`, `test_whoami_prints_no_approval_line`, `test_me_resource_without_approval_required_parses`, `test_the_server_projects_no_approval_into_the_run_resource`, `test_an_answer_reads_its_accounts_with_one_store_call` | unit | `uv run pytest -q <ids>` | 2026-12-08T12:22Z | same | `8 passed, 1 warning in 1.46s` |
| Backend suites after the record removal | unit | `uv run pytest tests/service tests/product_store tests/cli tests/client -q -n 8` | 2026-12-08T12:21:37Z | same | `7991 passed, 4 skipped, 4 xfailed, 10 warnings in 154.82s` |
| Frontend tests (8 changed files) | unit | `pnpm --dir frontend test` | 2026-12-08T12:32:33Z | Node, vitest | `Tests  728 passed (728)` |
| `tests/dev_stack/test_compose_valid.py::test_no_service_sets_the_removed_approval_setting[operator]`, `[development]` | unit | `uv run pytest tests/dev_stack/test_compose_valid.py tests/compose tests/test_workflow_contracts.py tests/demo tests/testcontainers/test_packaging.py -q -n 8 -rs` | 2026-12-08T12:40:15Z | macOS, Python 3.11, no Docker | `696 passed, 1 warning in 26.90s` |
| Reworded tests in 11 files (T040) | unit | `uv run pytest -q -p no:randomly <files>` | 2026-12-08T12:47:28Z | same | `569 passed, 104 deselected, 1 warning in 40.43s` |
| Role request tests | unit | `uv run pytest tests -q -k "role_request or role_requests or decide_role"` and `pnpm --dir frontend test RoleRequests RoleDialog` | 2026-12-08T12:48:13Z | same | `4 passed`; `Tests 7 passed (7)` |
| Unit tier | unit | `uv run invoke tests.tests-unit` | 2026-12-08T12:49:57Z | same | `1 failed, 14900 passed, 5 skipped, 6 xfailed`; the failure, `tests/test_benchmark_runner.py`, passes alone (`174 passed in 14.88s`, 12:52:25Z) and this branch does not touch it |
| Python 3.10 legs | unit | `uv run invoke tests.check-310` | 2026-12-08T12:52:45Z | Python 3.10 | `9828 passed, 149 skipped, 2 xfailed` |
| Review fixes (schedules, role request fixtures) | unit | `uv run pytest tests/service -q -n 8 -k schedule`; `pnpm --dir frontend test RoleRequests RoleDialog` | 2026-12-08 after 13:00Z | same | `420 passed, 8 warnings in 42.51s`; `Tests 7 passed (7)` |
| `tests/product_store/test_postgresql_isolation.py` (approval races removed, apply race changed) | integration | `uv run pytest tests/product_store/test_postgresql_isolation.py -m integration` | deferred — local PostgreSQL not available | Docker engine does not answer | only `--collect-only` ran: `7/15 tests collected` |
| `tests/dev_stack/smoke/test_scheduled_run.py::test_a_schedule_on_the_default_branch_starts_on_time`, `tests/dev_stack/smoke/test_run_review.py`, `test_service_api.py`, `tests/compose/test_lifecycle.py`, `tests/integration/test_infrahub_lineage_integration.py`, `test_infrahub_keyed_write_integration.py`, `test_managed_write_guard_live.py` | e2e | `uv run invoke dev.smoke`; `uv run pytest -m integration <files>` | deferred — local E2E not supported here | Docker engine does not answer | only `python -m py_compile` ran |

Gates: `uv run invoke format`, `uv run invoke lint` (rumdl, ruff, pylint 0 diagnostics, yamllint,
ty 0 errors), `uv run ruff check .`, frontend `pnpm check` and `typecheck`, `rumdl check .`, the
Docusaurus build, and `infrahub-sync --help`, `configs --help`, `runs --help` (no `approve`).

## Review findings

Review mode: command (/code-review)

| Severity | File | Summary | Handling |
| --- | --- | --- | --- |
| important | `docs/docs/development/constitution.md` (Principle I), ADR 0071, spec FR-11 | The new Principle I says a `sync` a person starts is approved by "the interactive confirmation, or `--yes`". The CLI `sync` command has neither: it sends `confirm_writes` by itself. Only the web interface asks for a confirmation. This was already so on `feature/v3-develop`; the design said "as today, nothing new is built". With approval gone, nothing gates a CLI `sync`. | Fixed in `31c62ff6f`, after the user asked the advisor: `sync` reads the configuration version and asks to write to the branch the worker resolves; `--yes` skips the question, and without a terminal `sync` needs `--yes`. This is new scope beyond the design's "nothing new is built". |
| nit | `infrahub_sync/service/settings.py` | No warning when `INFRAHUB_SYNC_REQUIRE_APPROVAL` is still set. | Not changed: the design forbids a warning (anti-goal). |
| nit | `changelog/` | Unreleased fragments still announce approval: `+plan-approval.added.md`, `+web-interface-approve.added.md`, and approval sentences in `+resume-interrupted-apply.added.md`, `+scheduled-runs.added.md`, `+withdrawn-plan-stays-withdrawn.fixed.md`, `+web-sign-in.added.md`. | Fixed in `4416f7131`, on the user's request. |
| nit | `infrahub_sync/product_store/store.py` | The comment of the removed-columns table named only spec 031. | Fixed in `8741cfad4`. |
| nit | `frontend/src/features/accounts/RoleRequests.test.tsx`, `RoleDialog.test.tsx` | Fixtures still set `approval_required`. | Fixed in `8741cfad4`. |
| nit | `infrahub_sync/service/schedules.py` | `_reason_holds` ignored its `reason` argument. | Fixed in `8741cfad4`: renamed `_owner_missing(schedule)`. |

## Autonomous decisions

- Worked on a branch cut from PR #466 instead of waiting for its merge (research R5).
- Constitution 3.0.0, not the design's 2.0.0, because this branch already has 2.3.0 from PR #463
  (research R7). `feat/git-only-adapter-alpha` also sets 3.0.0; the second branch to merge takes
  the next major version. PR #465 merged first, so this branch sets 4.0.0.
- ADR 0071, because `feat/git-only-adapter-alpha` uses 0067 to 0070.
- An earlier database is refused at start-up through the existing removed-column check (R1).
- Specs under `dev/specs/` other than this one are left as records, like the archived ones (R2).
- Older ADRs whose bodies describe approval keep their bodies and get "amended by ADR 0071" in
  their status line.
- The `before_specify` git hook was not run, because the branch already existed.
- The PostgreSQL legs, the smoke tests, the Compose lifecycle test and the live integration tests
  were not run, because the Docker engine on this machine does not answer (deferred rows in the
  evidence table).
- One test was deleted without a replacement: "an automatic resume interrupted before the move
  counts once when the next record ends" used the approval setting to end the next record at
  once, and no other reason does that. This is lost coverage of the resume count, not of approval.
- `docs/docs/kubernetes-deployment.mdx` keeps one sentence saying that the Sync API does not read
  the variable that `settings.requireApproval` sets, because the Helm chart still has the value.
- Gates rerun at the final commit: `invoke format`, `invoke lint` (exit 0, pylint 0 diagnostics),
  `ruff check .`, `docs.generate` and the type regeneration left the tree unchanged. A search of
  `infrahub_sync/cli.py` confirms that only `configs convert`, `runs cancel` and
  `schedules delete` ask for a confirmation.
- The design and the constitution wording were approved by the product owner as reported by
  another session; this session did not receive that approval directly.

## Decisions after the review

A second review (`/code-review xhigh --fix`) and the user's answers led to these commits:

- `f193e21c9`: review fixes. It deletes the unused `_unfinished_execution_purpose`, corrects the
  `cancel` comment, restores a paragraph break, and rewrites five deleted tests without approval.
- `4416f7131`: on the user's request, removes the upgrade sections that kept an earlier alpha
  database, the Kubernetes note on `settings.requireApproval`, and plan approval from the
  unreleased changelog fragments. It also names the PostgreSQL race helper after its one competitor.
- `a91bbfbff`: the user decided that no upgrade migration is needed, because no deployment is in
  production. It removes the step that added `schedules.operation` and the tests of a database
  from before account roles. The start-up refusal of an earlier database stays.
- `31c62ff6f`: the confirmation prompt and `--yes` of `infrahub-sync sync`.

Two tests deleted with approval are not rewritten, as the user decided: the automatic-resume failure
count when the next record ends at once, and an apply of a version stored with an empty `credentials`
block.

## Suggested next steps

1. Run the PostgreSQL legs (`tests/product_store/test_postgresql_isolation.py` and the
   PostgreSQL parametrisations) and the smoke tests once Docker answers.
2. Open a follow-up in the Helm chart repository to remove `settings.requireApproval`.
3. After PR #466 merges, rebase this branch onto `feature/v3-develop`, then open a pull request
   when asked.
