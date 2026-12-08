# Tasks: Remove plan approval from Infrahub Sync V3

**Input**: [spec](spec.md), [plan](plan.md), [research](research.md), [stored data](data-model.md),
[removed interfaces](contracts/removed-interfaces.md), [acceptance guide](quickstart.md),
[critique](critiques/critique-20261208.md).

**Rules for every task**

- Work in `/Users/bkohler/automation/opsmill/infrahub-sync/.worktrees/remove-plan-approval`,
  branch `035-remove-plan-approval`. Do not push and do not open a pull request.
- Locate code by content (function, literal, refusal code), never by a line number (research R6).
- Keep every meaning of "approv" listed in research R2 (constitution's "human approval", Infrahub
  proposed change `approved`, `skipped-approved-change-open`, role request `approve` / `decline`,
  agent tooling, records). Do not edit `dev/specs/` other than this spec, `dev/specs/archive/`,
  `docs/versioned_docs/`, `changelog/` released entries, `CHANGELOG.md` or
  `docs/docs/release-notes/`.
- Tests first: write the failing tests of a task, run them and see them fail, then change the
  code.
- Before each commit: `uv run invoke format`, then the task's tests. Commit with explicit paths
  (`git add` only for new files, then `git commit -- <paths>`). Every commit message ends with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and has no `Claude-Session` trailer.
- Run test commands whose output can exceed 20 lines through `ctx_execute` with `| tail -80`.

## Phase 1: Setup

- [X] T001 Check the development profile in the worktree: `uv run python -c "import fastapi, prefect"` and `pnpm --dir frontend exec vitest --version` succeed; if not, run `uv sync --extra dev --extra prefect --extra service` and `pnpm --dir frontend install --frozen-lockfile`.
- [X] T002 Write the OpenAPI dump script `/private/tmp/claude-503/s/446367286603/scratchpad/035/dump_openapi.py` (outside the repository) that builds the application with every optional router as `_application` in `tests/service/test_worker_route_boundary.py` does, over a temporary `local_product_projection`, and prints `application.openapi()` as JSON. Run it on the unchanged branch, generate types with `pnpm --dir frontend exec openapi-typescript <json> --output /private/tmp/claude-503/s/446367286603/scratchpad/035/types.before.ts`, and compare with `frontend/src/api/types.generated.ts` (format both with biome first). Record the result in `dev/specs/035-remove-plan-approval/research.md` under R3: the method is used in T033 only if the files are the same or every difference is explained (research R3).

## Phase 2: Foundational (governing text)

- [X] T003 Amend `docs/docs/development/constitution.md`: version 2.3.0 → 3.0.0, then 4.0.0 after the merge of PR #465 (research R7), last amended 2026-12-08; rewrite Principle I so human approval means: for `apply` and `runs resume`, the person who gives the checksum of the plan they reviewed (`--expected-checksum`); for a `sync` a person starts, the interactive confirmation or `--yes`; for a schedule that writes to the default branch, its creation with the explicit choice `--write-to-default-branch` (delete the sentence that refuses it while the Sync API requires an approved plan); for a schedule with branch review, the merge of the proposed change in Infrahub (unchanged); for automatic resume, the interrupted run's own write, which a person or a schedule started (delete the sentence about a run without a recorded approval). Update the governance rule that cites "`sync` runs without approval" as a Principle I violation, and the default-to-read-only line that says `sync` and `apply` "require explicit approval", to the same meaning. Add a history entry.
- [X] T004 Find any other copy of the review rule with `git grep -n "without approval" -- .agents .specify docs/docs/development AGENTS.md` and update it to the T003 wording, except text that is about a person approving an agent's work (research R2).
- [X] T005 Create `dev/adr/0071-plan-approval-is-removed.md` in the format of `dev/adr/0066-*.md`: Status Accepted, date 2026-12-08; Context (the approval record, `INFRAHUB_SYNC_REQUIRE_APPROVAL`, ADR 0037, 0052, 0056; the product owner's reasons from the design: Sync cannot reproduce Infrahub's review, the checksum is the review, other destinations need no second path, no production deployment); Decision (one line per area of the spec's requirements FR-01 to FR-09 and FR-15); Consequences (an earlier database is refused and created again; the CLI and the API are upgraded together; a second reviewer uses branch review). No internal links (no Slack, Jira or agent links).
- [X] T006 Set the status line of `dev/adr/0037-*.md` to `Superseded by [ADR 0071](0071-plan-approval-is-removed.md)`, and of `dev/adr/0052-*.md` and `dev/adr/0056-*.md` to `Amended by [ADR 0071](0071-plan-approval-is-removed.md)` for their approval parts. Do not change their bodies. Add ADR 0071 to `dev/adr/README.md` and `docs/docs/development/adr-index.mdx`.
- [X] T007 Run `uv run rumdl check docs dev/adr` (no findings) and commit T003 to T006: `docs: amend the constitution and record the removal of plan approval`.

## Phase 3: User Story 1 — Apply a reviewed plan without a separate approval (P1)

**Goal**: apply, sync and resume need no approval; the command and the route are gone.
**Independent test**: with `INFRAHUB_SYNC_REQUIRE_APPROVAL=true`, apply by checksum and sync are accepted; `POST /runs/{run_id}/approve` answers 404; `infrahub-sync approve` exits with code 2.

- [X] T008 [US1] Write failing tests in `tests/service/test_http_api.py`, using the fixtures the file already has for a planned run and a registered configuration: `test_apply_without_approval_when_old_setting_is_set` (monkeypatch `INFRAHUB_SYNC_REQUIRE_APPROVAL=true`, apply with the expected checksum → accepted), `test_sync_when_old_setting_is_set` (→ accepted), and in the settings test file that covers `validate_settings` (find it with `git grep -ln validate_settings tests/service`) `test_service_starts_with_old_setting_invalid_value` (`maybe` → no exception). Run them: they fail.
- [X] T009 [US1] In `infrahub_sync/service/service.py`, remove the `approval-required-for-sync` refusal and the apply and resume checks that call `approval_required()` (including the `approval-checksum-mismatch` and `approval-required` refusals), and the import if unused. In `infrahub_sync/service/settings.py`, remove only the validation of the variable from `validate_settings`; keep `approval_required()` and `REQUIRE_APPROVAL_ENV` until T029 (critique E1). Update `infrahub_sync/service/app.py` docstrings that describe the approval check. Delete `tests/service/test_approval_required.py`; remove approval cases from `tests/service/test_resume_run.py`.
- [X] T010 [US1] Run `uv run pytest tests/service -q -k "http_api or resume_run or settings"`; pass; commit: `refactor(service): stop requiring an approved plan before a write`.
- [X] T011 [US1] Write failing tests in `tests/service/test_http_api.py`: `test_approve_route_is_gone` (`POST /runs/{id}/approve` → 404) and an OpenAPI assertion that no path ends with `/approve` under `/runs`. Run them: they fail.
- [X] T012 [US1] Remove `approve_router` and its registration from `infrahub_sync/service/app.py`; `RunService.approve_run` and the `already-approved` replay from `infrahub_sync/service/service.py`; the `/runs/{run_id}/approve` entry from `infrahub_sync/service/route_permissions.py`; the `"approve"` → `APPLY` mapping and its docstring line from `run_operation_permission` in `infrahub_sync/account_roles.py` (it returns `Permission(operation)`); `"approve": ("destination",)` from `infrahub_sync/configuration/credential_admission.py`; `SERVICE_ANSWERED_OPERATIONS` and its use in `MutationReceipt._require_accepted_response` in `infrahub_sync/product_store/models.py`. Delete `tests/service/test_approval.py`; remove approve cases from `tests/service/test_permissions.py`, `tests/service/test_run_roles.py`, `tests/service/test_cancel_planned_run.py`, `tests/product_store/test_credential_admission.py` (or the credential admission test file that `git grep -ln credential_admission tests` finds) and `tests/service/test_worker_route_boundary.py` if it lists the route.
- [X] T013 [US1] Run `uv run pytest tests/service tests/product_store -q` through `ctx_execute`; pass; commit: `refactor: remove the plan approval route`.
- [X] T014 [US1] Write failing tests: `tests/cli/test_client_commands.py::test_approve_command_is_gone` (`runner.invoke(app, ["approve", "run-1"])` → exit code 2 and "No such command"). Run: fails.
- [X] T015 [US1] Remove `approve_cmd`, `_APPROVAL_REQUIRED`, the `approval-required` hint and the approval wording in the help of `apply`, `sync` and `runs resume` from `infrahub_sync/cli.py`; remove `approve_run`, its retry wrapper and `ApproveRunRequest`, `ApprovedPlanSummaryResource`, `ApprovedRunResource` from `infrahub_sync/client/client.py`, `infrahub_sync/client/models.py` and `infrahub_sync/client/__init__.py`. Keep the role request `approve` (`cli_accounts.py`, the client's role request model). Remove approve cases from `tests/cli/test_client_commands.py`, `tests/cli/test_runs_resume.py`, `tests/client/test_client.py`, `tests/client/test_models.py`.
- [X] T016 [US1] Run `uv run pytest tests/cli tests/client -q` and `uv run infrahub-sync --help`, `uv run infrahub-sync runs --help` (no `approve`); commit: `refactor(cli): remove the approve command`.
- [X] T017 [P] [US1] Rename `ChecksumApprovalRefusal` to `ChecksumMismatchRefusal` in `infrahub_sync/plan/review.py` and its users; reword Sync-approval messages and docstrings in `infrahub_sync/plan/errors.py`, `plan/writer.py`, `plan/reader.py`, `potenda/__init__.py`, `utils.py`, `configuration/stored_package.py`, `service/flow.py` (the docstrings about approval gating the plan reads, critique E2), `service/account_routes.py` and `service/branch_review.py` so they name "the checksum you reviewed". Keep Infrahub's proposed change `approved`. Update the message assertions in `tests/plan/test_format_5.py`, `tests/cache/test_apply_plan.py`, `tests/test_potenda_check_plan.py` first and see them fail. No behaviour change.
- [X] T018 [US1] Run `uv run pytest tests/plan tests/cache tests/test_potenda_check_plan.py tests/service -q -k "not postgresql"` through `ctx_execute`; pass; commit: `refactor: describe the apply checksum without approval wording`.

## Phase 4: User Story 3 — Resume a lost run automatically (P2)

**Goal**: automatic resume no longer holds a run back for a missing approval.
**Independent test**: with both variables set and no approval, the decision is to resume.

- [X] T019 [US3] In `tests/service/test_automatic_resume.py`, turn the "approval missing" case into `test_automatic_resume_when_old_setting_is_set` (the decision is to resume). Run: fails.
- [X] T020 [US3] Remove the `approval-missing` branch from `infrahub_sync/service/liveness.py`, its text from `infrahub_sync/service/resume_view.py`, and `"approval-missing"` from `AutomaticResumeReason` in `infrahub_sync/product_store/models.py` (data model: the value is removed, all others stay). Remove approval cases from `tests/service/test_schedule_automatic_resume.py` and `tests/product_store/test_resume_admissions.py`.
- [X] T021 [US3] Run `uv run pytest tests/service tests/product_store -q -k "resume"`; pass; commit: `refactor(service): resume a lost run without an approval check`.

## Phase 5: User Story 2 — Schedule writes to the default branch (P1)

**Goal**: default-branch schedules are created and start whatever the environment holds.
**Independent test**: with the old variable set, `POST /schedules` with `write_target: default-branch` answers 201 and `decide_start` returns a run.

- [X] T022 [US2] Write failing tests: `tests/service/test_schedule_admission.py::test_default_branch_start_when_old_setting_is_set` (a run, no `schedule.start_skipped` event) and `tests/service/test_schedule_routes.py::test_create_default_branch_schedule_when_old_setting_is_set` (201). Run: fail.
- [X] T023 [US2] Remove the `default-branch and approval_required()` branch and its docstring from `decide_start` in `infrahub_sync/service/schedule_admission.py`; the `approval-required` stop reason, `_reason_holds(..., "approval-required")`, the start-up stop of default-branch schedules and the `approval-required-for-schedule` refusal from `infrahub_sync/service/schedules.py`; `_stopped_by_approval` from `infrahub_sync/service/flow.py`. In `infrahub_sync/product_store/models.py`, `ScheduleStateReason` becomes `Literal["owner-not-found", "repeated-failures"]` and `skipped-approval-required` leaves the start outcomes (`skipped-approved-change-open` stays). In `infrahub_sync/product_store/store.py`, the cause set that holds `approval-required` becomes `{"owner-not-found"}`. Delete `tests/service/test_schedule_approval.py`; remove approval cases from `tests/service/test_schedule_admission.py`, `tests/service/test_schedule_routes.py`, `tests/product_store/test_schedules.py` and `tests/dev_stack/smoke/test_scheduled_run.py`.
- [X] T024 [US2] Run `uv run pytest tests/service -q -k schedule` and `uv run pytest tests/product_store/test_schedules.py -q`; pass; commit: `refactor(schedules): let default-branch schedules run without an approval setting`.

## Phase 6: User Story 4 — Read runs, accounts and schedules without approval data (P2)

**Goal**: no field, column, screen or message about plan approval.
**Independent test**: a run and `/me` have no approval fields; `product_runs` has no approval column; an earlier database is refused; the web interface shows no approval.

- [X] T025 [US4] Write failing tests: in `tests/service/test_http_api.py`, `test_run_resource_has_no_approval_field` and `test_me_has_no_approval_required_field`; in the product store schema tests (find with `git grep -ln "pragma_table_info\|table_info" tests/product_store`), `test_product_runs_has_no_approval_columns` (none of `approved_by`, `approved_at`, `approved_checksum`, `approval_reason`) and `test_earlier_database_with_approval_columns_is_refused` (create `product_runs` with those columns, open the store → `EarlierProductDatabaseError` whose message names `product_runs`, the columns and says to replace the database; critique P3, P4). Run: fail.
- [X] T026 [US4] In `infrahub_sync/product_store/store.py`: remove the four columns from the `product_runs` `CREATE TABLE`, from every column list and `SELECT`, the `record_approval` methods, `_approval_columns` and the helper that turns an approval into column values, and the approval run event; add `"product_runs": ("approved_by", "approved_at", "approved_checksum", "approval_reason")` to `_COLUMNS_REMOVED_SINCE_AN_EARLIER_BUILD` (research R1). In `infrahub_sync/product_store/models.py`: remove `RunApproval`, `not_approvable_message`, `approval_error_body`, `already_approved_body` and the run record's `approval` field.
- [X] T027 [US4] Remove the `approval` field and its account name from the run resource in `infrahub_sync/service/models.py` and `infrahub_sync/service/presentation.py`; remove `approval_required` from `/me` in `infrahub_sync/service/app.py`; remove `RunApprovalResource`, `RunResource.approval` and `MeResource.approval_required` from `infrahub_sync/client/models.py`; remove `approval_required` from `whoami` and the approval lines of `runs show` in `infrahub_sync/cli.py`.
- [X] T028 [US4] Remove approval cases from `tests/product_store/test_run_approval.py` (delete the file), `tests/product_store/test_postgresql_isolation.py`, `tests/product_store/test_write_admission.py`, `tests/product_store/test_account_deletion.py`, `tests/service/test_account_presentation.py`, `tests/cli/test_login_commands.py` and the other tests that `git grep -ln "approval\b\|approved_by\|approval_required" tests` lists, except role request tests. Add `tests/cli/test_client_commands.py::test_whoami_prints_no_approval_line` and `tests/client/test_models.py::test_me_resource_without_approval_required_parses`.
- [X] T029 [US4] Delete `approval_required()` and `REQUIRE_APPROVAL_ENV` from `infrahub_sync/service/settings.py`; `git grep -n "approval_required\|REQUIRE_APPROVAL" -- infrahub_sync tests` returns nothing (critique E1).
- [X] T030 [US4] Run `uv run pytest tests/service tests/product_store tests/cli tests/client -q` through `ctx_execute`; pass. If the PostgreSQL legs skip or cannot start because Docker does not answer, write that down for the report as missing evidence (research R4, critique E4); do not call them passed. Commit: `refactor: remove the plan approval record and its fields`.
- [X] T031 [P] [US4] Update the frontend tests first: `frontend/src/features/runs/RunAccess.test.tsx` (no approve button on a planned run), the schedule form rules test (no approval rule text), `frontend/src/domain/schedule-events.test.ts` (no `approval-required` reason), and the run and schedule tests that `git grep -ln -i approv frontend/src` lists, except `features/accounts/RoleRequests*` and `RoleDialog*`. Run `pnpm --dir frontend test`: fails.
- [X] T032 [US4] Remove the approve action, button, dialog, the comment about approving with the apply permission and its `apply` check from `frontend/src/features/runs/RunActions.tsx` and `RunPage.tsx`; the approval section from `run-sections.tsx`; approval text from `RunsPage.tsx` and `StartRunDialog.tsx`; the approval rule texts and the removed stop reason and start outcome from `frontend/src/features/schedules/ScheduleFormDialog.tsx`, `ScheduleActionDialogs.tsx`, `form-rules.ts`, `frontend/src/domain/schedules.ts`, `schedule-events.ts`, `schedule-list.ts`, `schedule-page.ts`; approvals from the record lists in `frontend/src/routes/accounts.tsx`; approval calls from `frontend/src/api/actions.ts`, `queries.ts` and `features/configurations/detail.ts`. Keep `features/accounts/RoleRequests.tsx` and `RoleDialog.tsx`.
- [X] T033 [US4] Regenerate `frontend/src/api/types.generated.ts` with the method of T002 from this branch's application (research R3). If T002 rejected the method, edit the file by hand, removing only the approval schemas and fields, and record that in the report.
- [X] T034 [US4] Run `pnpm --dir frontend test`, `pnpm --dir frontend typecheck` and `pnpm --dir frontend check`; pass; commit: `refactor(frontend): remove plan approval from the run and schedule pages`.

## Phase 7: User Story 5 — Start from a fresh product database (P3)

**Goal**: the operator learns that approval was removed and that an earlier database is created again.
**Independent test**: the upgrade page says so; the changelog fragment exists.

- [X] T035 [P] [US5] Remove `INFRAHUB_SYNC_REQUIRE_APPROVAL` and its comments from `docker-compose.yml`, `development/docker-compose.yml`, `development/docker-compose.infrahub.yml`, `infrahub_sync/testcontainers/docker-compose.yml`; remove approval from `tasks/dev.py`, `infrahub_sync/demo/__init__.py`, `infrahub_sync/demo/prepare.py`, `scripts/capture_ui_screenshots.py` and `scripts/ui_screenshot_fixtures.json`. Update `tests/demo/test_prepare.py` and the compose tests if they assert the variable.
- [X] T036 [US5] Remove plan approval from every page that `git grep -il approv -- docs/docs ':!docs/docs/release-notes'` lists, keeping the meanings of research R2. Drop `settings.requireApproval` from `docs/docs/kubernetes-deployment.mdx`. On the upgrade page (`docs/docs/v2-to-v3.mdx` or the page that `git grep -il "upgrade" docs/docs` shows for alpha upgrades), say: plan approval was removed; review a plan and apply its checksum; use branch review for a second reviewer (critique P2); a product database created by an earlier alpha is refused and must be created again, for example with `invoke dev.destroy` (critique P3); upgrade the CLI and the Sync API together (critique E3).
- [X] T037 [US5] Update `AGENTS.md`: remove the `approve` command line, `approve` from the list of run operations, `approval_required` from `whoami`, "refused when the Sync API requires approval" from `sync`, `INFRAHUB_SYNC_REQUIRE_APPROVAL`, and "approved a plan" from the Sync frontend rule. Keep "(human approval required)", operating principle 2 and the "Approval checklist".
- [X] T038 [US5] Run `uv run invoke docs.generate` (CLI reference) and create `changelog/+remove-plan-approval.removed.md` with: "Removed plan approval: the `approve` command, `POST /runs/{run_id}/approve`, `INFRAHUB_SYNC_REQUIRE_APPROVAL` and `approval_required`. Review a plan, then apply its checksum. A product database created by an earlier alpha is refused and must be created again. Upgrade the CLI and the Sync API together."
- [X] T039 [US5] Run `uv run pytest tests/dev_stack/test_compose_valid.py tests/compose tests/test_workflow_contracts.py tests/demo -q`, `uv run rumdl check .` and `uv run invoke docs.docusaurus`; pass; commit: `docs: remove plan approval from deployment files and documentation`.

## Phase 8: Polish and cross-cutting checks

- [X] T040 Run `git grep -niE approv -- ':!dev/specs' ':!changelog' ':!CHANGELOG.md' ':!docs/docs/release-notes' ':!docs/versioned_docs' ':!dev/adr/0037-*' ':!dev/adr/0052-*' ':!dev/adr/0056-*' ':!.specify' ':!.agents' ':!.claude'` and check every file left against the table of research R2. Remove every mention of Sync plan approval that remains. Also check `git grep -niE approv -- dev/specs/035-remove-plan-approval` is only this spec's own text.
- [X] T041 Run the role request tests: `uv run pytest tests -q -k "role_request or role_requests or decide_role"` and `pnpm --dir frontend test RoleRequests RoleDialog`; pass.
- [X] T042 Run `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`; exit 0.
- [X] T043 Run `uv run invoke tests.tests-unit` through `ctx_execute` with `| tail -80`, and `uv run invoke tests.check-310`; pass. Record any leg that cannot run.
- [X] T044 Run `uv run infrahub-sync --help`, `uv run infrahub-sync configs --help`, `uv run infrahub-sync runs --help`: no `approve`.
- [X] T045 Commit any fix-ups: `chore: remove the last mentions of plan approval`. List in the implementation report: the PostgreSQL evidence that is missing (critique E4), the follow-up for `settings.requireApproval` in the Helm chart repository (critique E5), the constitution version collision with `feat/git-only-adapter-alpha` (research R7), and the rebase onto `feature/v3-develop` after #466 merges (research R5).

## Dependencies

- Phase 1 → Phase 2 → US1 → US3 → US2 → US4 → US5 → Phase 8.
- The order inside the user stories follows the callers of `approval_required()`: US1 and US3
  remove the service callers, US2 the schedule callers, US4 the last one (`/me`) and then the
  function (T029).
- T017 can run in parallel with T014 to T016 (different files). T031 can start while T026 to T030
  run. T035 can run in parallel with T036.

## Implementation strategy

US1 first: it removes the command, the route and the write checks, which is the behaviour the
product owner asked for. Each later story is a separate commit that keeps the tests passing.
