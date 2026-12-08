# Remove Plan Approval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove every trace of plan approval from Infrahub Sync V3: command, route, setting, stored data, values, screens and documentation.

**Architecture:** Pure removal. Write paths (`apply`, `runs resume`, `sync`, automatic resume, schedules) keep the behaviour they have today when `INFRAHUB_SYNC_REQUIRE_APPROVAL` is unset. The removal goes from the governing text (constitution, ADR) to the service rules, then the stored record and its API, then the client and CLI, the web interface, deployment files and documentation, ending with a repository-wide check.

**Tech Stack:** Python 3.11–3.13, FastAPI, Typer, SQLite/PostgreSQL product store, Prefect worker; React + TypeScript frontend (vitest, biome, tsc); Docusaurus docs.

**Spec:** `docs/superpowers/specs/2026-12-08-remove-plan-approval-design.md`

## Global Constraints

- Start after PR #466 (`034-delegate-account-roles`) merges into `feature/v3-develop`. Work on a new branch `feat/remove-plan-approval` cut from `feature/v3-develop` at that point. Do not open a pull request without an explicit request from the user.
- Nothing about plan approval remains: no command, route, setting, request or response field, refusal, event, stored column, stored value or screen. No read-only field, deprecated alias, warning about the old setting, or enumeration value that only old records carry.
- `INFRAHUB_SYNC_REQUIRE_APPROVAL` is not read anywhere, and no warning is printed when it is set.
- `POST /runs/{run_id}/approve` answers 404, like any unknown route.
- No migration: the approval columns leave the `CREATE TABLE` statement. A database from an earlier alpha is discarded and created again.
- Unchanged: the saved plan, its checksum, `verify`, `apply --expected-checksum`, resume, `--confirm-left-out`, `--write-to-default-branch`, branch-review schedules.
- Words that stay because they are not plan approval:
  - Infrahub's proposed change state `approved`, and the start outcome `skipped-approved-change-open`;
  - the role request decision `approve` / `decline` (spec 034: `cli_accounts.py`, `account_actions.py`, `RoleRequests.tsx`, the client's role request model).
- ADR 0037, 0052 and 0056 are marked superseded, not deleted. `dev/specs/archive/` and `changelog/` released entries are not edited. ADRs cite no internal sources.
- Commit with explicit paths (`git commit -- <paths>`). Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and carries no `Claude-Session` trailer.
- Before each commit: `uv run invoke format`, then the task's tests. `uv run invoke lint` and `uv run ruff check .` run at Task 9.

## Review Focus

- A database file created before this change, opened by the new build: the service either starts or refuses with a clear message; it never fails later on a missing or extra column. Pinned in Task 4.
- A deployment that still sets `INFRAHUB_SYNC_REQUIRE_APPROVAL=true`: `apply`, `sync`, automatic resume and default-branch schedules all proceed. Pinned in Tasks 2 and 3.
- A script that still calls `infrahub-sync approve`: Typer's unknown-command error, exit code 2. Pinned in Task 5.
- The new CLI talking to the new API: the client parses a `/me` and a run resource that have no approval fields. Compatibility with an older API is not required (alpha). Pinned in Task 5.
- A role request being approved (spec 034) still works after the bulk removal of the word. Pinned in Task 9 by running the role request tests.

---

### Task 1: Amend the constitution and record the decision

**Files:**
- Modify: `docs/docs/development/constitution.md` (Principle I, version line, governance history)
- Create: `dev/adr/00NN-plan-approval-is-removed.md` (next free number after the highest in `dev/adr/` on the branch)
- Modify: `dev/adr/0037-*.md`, `dev/adr/0052-*.md`, `dev/adr/0056-*.md` (status line), `dev/adr/README.md`, `docs/docs/development/adr-index.mdx`
- Modify: the review rule that names "`sync` runs without approval" (`git grep -n "without approval" -- .agents .specify docs/docs/development`)

**Interfaces:**
- Produces: the ADR file name, linked from Task 8 docs.

- [ ] **Step 1:** Bump the constitution to 2.0.0 and rewrite Principle I with the meaning of human approval fixed in the spec's "Constitution" section, word for word in substance:
  - `apply` and `runs resume`: the person who gives the checksum of the plan they reviewed;
  - a `sync` a person starts: the interactive confirmation or `--yes`;
  - a default-branch schedule: its creation with `--write-to-default-branch`; delete "MUST be refused while the Sync API requires an approved plan";
  - branch review: unchanged;
  - automatic resume: the interrupted run's own write; delete the sentence about a run without a recorded approval.
- [ ] **Step 2:** Write the ADR: Context (approval record and setting, ADR 0037/0052/0056), Decision (the spec's Goals and "What changes" headings in one line each), Consequences (database recreated; review is the checksum). Status Accepted, date 2026-12-08, no internal links.
- [ ] **Step 3:** Set the status of ADR 0037 to `Superseded by [ADR NN](...)`, and of 0052 and 0056 to `Amended by [ADR NN](...)` for their approval parts. Add the new ADR to both indexes.
- [ ] **Step 4:** Update the review rule to drop the "`sync` runs without approval" violation.
- [ ] **Step 5:** `uv run rumdl check docs dev/adr` — expected: no findings.
- [ ] **Step 6:** Commit: `docs: amend the constitution and record the removal of plan approval`.

### Task 2: Stop enforcing approval in the service

**Files:**
- Modify: `infrahub_sync/service/settings.py` (delete `REQUIRE_APPROVAL_ENV`, `approval_required()`, its validation in `validate_settings`)
- Modify: `infrahub_sync/service/service.py` (delete the `approval-required-for-sync` refusal near line 538 and the apply/resume check near lines 1139–1170)
- Modify: `infrahub_sync/service/app.py` (docstring near line 645)
- Modify: `infrahub_sync/service/liveness.py` (delete the `approval-missing` branch near line 240)
- Modify: `infrahub_sync/service/resume_view.py` (delete the `approval-missing` text)
- Modify: `infrahub_sync/product_store/models.py` (`AutomaticResumeReason`: drop `"approval-missing"`)
- Test: `tests/service/test_approval_required.py` (delete), `tests/service/test_automatic_resume.py`, `tests/service/test_resume_run.py`, `tests/service/test_http_api.py`

**Interfaces:**
- Produces: `infrahub_sync.service.settings` no longer exports `approval_required` or `REQUIRE_APPROVAL_ENV`. Task 3 removes the schedule callers.

- [ ] **Step 1: Write the failing tests** in `tests/service/test_http_api.py`:

```python
def test_apply_without_approval_is_accepted_when_old_setting_is_set(monkeypatch, client_with_planned_run):
    monkeypatch.setenv("INFRAHUB_SYNC_REQUIRE_APPROVAL", "true")
    response = client_with_planned_run.apply(expected_checksum=client_with_planned_run.checksum, confirm_writes=True)
    assert response.status_code == 202

def test_sync_is_accepted_when_old_setting_is_set(monkeypatch, client_with_config):
    monkeypatch.setenv("INFRAHUB_SYNC_REQUIRE_APPROVAL", "true")
    assert client_with_config.start_run(operation="sync").status_code == 202

def test_service_starts_with_an_invalid_old_setting(monkeypatch):
    monkeypatch.setenv("INFRAHUB_SYNC_REQUIRE_APPROVAL", "maybe")
    validate_settings()  # no exception
```

Use the fixtures the file already has for a planned run and a registered configuration; the names above are placeholders for them. In `tests/service/test_automatic_resume.py`, change the "approval missing" case into: with the variable set and no approval, the decision is `resume`.

- [ ] **Step 2:** `uv run pytest tests/service/test_http_api.py tests/service/test_automatic_resume.py -q` — expected: the new cases FAIL (409 / `ValueError` / `approval-missing`).
- [ ] **Step 3:** Delete the listed code. Delete `tests/service/test_approval_required.py`.
- [ ] **Step 4:** `uv run pytest tests/service -q -k "http_api or automatic_resume or resume_run or settings"` — expected: PASS.
- [ ] **Step 5:** Commit: `refactor(service): stop requiring an approved plan before a write`.

### Task 3: Remove approval from schedules

**Files:**
- Modify: `infrahub_sync/service/schedule_admission.py` (the `default-branch and approval_required()` branch near line 303 and its docstring)
- Modify: `infrahub_sync/service/schedules.py` (the `approval-required` stop reason, `_StopReason`, `_reason_holds(..., "approval-required")`, start-up stop near lines 800–850, `approval-required-for-schedule` refusal near line 1379)
- Modify: `infrahub_sync/service/flow.py` (`_stopped_by_approval`)
- Modify: `infrahub_sync/product_store/models.py` (`ScheduleStateReason` becomes `Literal["owner-not-found", "repeated-failures"]`; drop `"approval-required"` from the start outcome list near line 1597)
- Modify: `infrahub_sync/product_store/store.py` (the cause set near line 5814 becomes `{"owner-not-found"}`)
- Test: `tests/service/test_schedule_approval.py` (delete), `tests/service/test_schedule_admission.py`, `tests/service/test_schedule_routes.py`, `tests/product_store/test_schedules.py`, `tests/dev_stack/smoke/test_scheduled_run.py`

**Interfaces:**
- Consumes: Task 2 removed `approval_required` from `settings.py`.

- [ ] **Step 1: Write the failing tests:**
  - `test_schedule_admission.py::test_default_branch_start_runs_when_old_setting_is_set` — with `INFRAHUB_SYNC_REQUIRE_APPROVAL=true`, `decide_start` for a `default-branch` schedule returns a run, and no `schedule.start_skipped` event.
  - `test_schedule_routes.py::test_create_default_branch_schedule_when_old_setting_is_set` — `POST /schedules` with `write_target: default-branch` answers 201.
- [ ] **Step 2:** Run both — expected: FAIL.
- [ ] **Step 3:** Delete the listed code. Delete `tests/service/test_schedule_approval.py`; remove approval cases from the other listed tests.
- [ ] **Step 4:** `uv run pytest tests/service -q -k schedule` and `uv run pytest tests/product_store/test_schedules.py -q` — expected: PASS.
- [ ] **Step 5:** Commit: `refactor(schedules): let default-branch schedules run without an approval setting`.

### Task 4: Remove the approval record, the route and its storage

**Files:**
- Modify: `infrahub_sync/service/app.py` (delete `approve_router` and its registration)
- Modify: `infrahub_sync/service/service.py` (delete `approve_run` and the `already-approved` replay near line 1264)
- Modify: `infrahub_sync/service/route_permissions.py` (delete the `/runs/{run_id}/approve` entry)
- Modify: `infrahub_sync/account_roles.py` (`run_operation_permission(operation)` returns `Permission(operation)`; drop the approve line in the docstring)
- Modify: `infrahub_sync/configuration/credential_admission.py` (delete `"approve": ("destination",)`)
- Modify: `infrahub_sync/product_store/models.py` (delete `SERVICE_ANSWERED_OPERATIONS` and its use in `MutationReceipt._require_accepted_response`, `RunApproval`, `not_approvable_message`, `approval_error_body`, `already_approved_body`, the `approval` field of the run record)
- Modify: `infrahub_sync/product_store/store.py` (the four columns in the `product_runs` `CREATE TABLE` near line 190, the three `record_approval` methods, `_approval_columns`, every read of the columns, the approval run event)
- Modify: `infrahub_sync/service/models.py`, `infrahub_sync/service/presentation.py` (the `approval` field of the run resource and its account name)
- Test: delete `tests/service/test_approval.py`, `tests/product_store/test_run_approval.py`; edit `tests/service/test_cancel_planned_run.py`, `test_resume_run.py`, `test_account_presentation.py`, `test_permissions.py`, `test_run_roles.py`, `tests/product_store/test_postgresql_isolation.py`, `test_write_admission.py`, `test_resume_admissions.py`, `test_account_deletion.py`, `test_credential_admission.py`

**Interfaces:**
- Produces: run resources and `GET /me` without `approval` / `approval_required`. Task 5 mirrors that in the client.

- [ ] **Step 1: Write the failing tests:**
  - `tests/service/test_http_api.py::test_approve_route_is_gone` — `POST /runs/{id}/approve` answers 404.
  - `tests/service/test_http_api.py::test_run_resource_has_no_approval_field` — `"approval" not in GET /runs/{id}` JSON.
  - `tests/service/test_http_api.py::test_me_has_no_approval_required_field`.
  - `tests/product_store/test_store_schema.py::test_product_runs_has_no_approval_columns` (or the existing schema test file) — `PRAGMA table_info(product_runs)` names none of `approved_by`, `approved_at`, `approved_checksum`, `approval_reason`.
  - Review Focus: `test_database_from_earlier_build_with_approval_columns` — create `product_runs` with the four extra columns, open the store; assert that start-up and a run read both work (extra nullable columns are ignored). If the store refuses unknown columns instead, assert the refusal message names the table.
- [ ] **Step 2:** Run them — expected: FAIL.
- [ ] **Step 3:** Delete the listed code and tests.
- [ ] **Step 4:** `uv run pytest tests/service tests/product_store -q` (through `ctx_execute` with `| tail -80`) — expected: PASS.
- [ ] **Step 5:** Commit: `refactor: remove the plan approval record and its route`.

### Task 5: Remove approval from the client and the CLI

**Files:**
- Modify: `infrahub_sync/client/models.py` (delete `ApproveRunRequest`, `RunApprovalResource`, `ApprovedPlanSummaryResource`, `ApprovedRunResource`, `RunResource.approval`, `MeResource.approval_required`, approval comments)
- Modify: `infrahub_sync/client/client.py` (delete `approve_run` and its retry wrapper), `infrahub_sync/client/__init__.py` (exports)
- Modify: `infrahub_sync/cli.py` (delete `approve_cmd`, `_APPROVAL_REQUIRED`, the `approval-required` hint entry near line 3014, `approval_required` in `whoami`, the approval lines of `runs show`, approval wording in `apply` / `sync` / `runs resume` help)
- Test: `tests/cli/test_client_commands.py`, `tests/cli/test_runs_resume.py`, `tests/client/test_models.py`, `tests/client/test_client.py`, `tests/cli/test_login_commands.py`

**Interfaces:**
- Consumes: Task 4's resources without approval fields.

- [ ] **Step 1: Write the failing tests:**
  - `tests/cli/test_client_commands.py::test_approve_command_is_gone` — `runner.invoke(app, ["approve", "run-1"])` has `exit_code == 2` and "No such command" in the output.
  - `tests/cli/test_client_commands.py::test_whoami_prints_no_approval_line` — output contains no "approval".
  - `tests/client/test_models.py::test_me_resource_without_approval_required_parses`.
- [ ] **Step 2:** Run them — expected: FAIL.
- [ ] **Step 3:** Delete the listed code; remove approval cases from the listed tests.
- [ ] **Step 4:** `uv run pytest tests/cli tests/client -q` — expected: PASS. Then `uv run infrahub-sync --help` and `uv run infrahub-sync runs --help` show no `approve`.
- [ ] **Step 5:** Commit: `refactor(cli): remove the approve command and approval output`.

### Task 6: Remove approval wording from the plan, apply and helper code

**Files:**
- Modify: `infrahub_sync/plan/review.py` (rename `ChecksumApprovalRefusal` to `ChecksumMismatchRefusal`; messages say "the checksum you reviewed" instead of "approved")
- Modify: `infrahub_sync/plan/errors.py`, `plan/writer.py`, `plan/reader.py`, `potenda/__init__.py`, `utils.py`, `demo/__init__.py`, `demo/prepare.py`, `configuration/stored_package.py`, `cli_accounts.py`, `service/account_routes.py`, `service/branch_review.py` (Sync-approval wording only; keep Infrahub proposed change `approved`)
- Test: `tests/plan/test_format_5.py`, `tests/cache/test_apply_plan.py`, `tests/test_potenda_check_plan.py`, `tests/demo/test_prepare.py` (message assertions)

- [ ] **Step 1:** Update the message assertions in the listed tests to the new wording; run them — expected: FAIL.
- [ ] **Step 2:** Rename and reword. No behaviour change.
- [ ] **Step 3:** `uv run pytest tests/plan tests/cache tests/test_potenda_check_plan.py tests/demo -q` — expected: PASS.
- [ ] **Step 4:** Commit: `refactor: describe the apply checksum without approval wording`.

### Task 7: Remove approval from the web interface

**Files:**
- Modify: `frontend/src/features/runs/RunActions.tsx`, `RunPage.tsx` (the `"approve"` dialog, button, comment near line 591 and the `apply` check), `run-sections.tsx` (approval section), `RunsPage.tsx`, `StartRunDialog.tsx`
- Modify: `frontend/src/features/schedules/ScheduleFormDialog.tsx`, `ScheduleActionDialogs.tsx`, `form-rules.ts`, `frontend/src/domain/schedules.ts`, `schedule-events.ts`, `schedule-list.ts`, `schedule-page.ts`
- Modify: `frontend/src/routes/accounts.tsx` (drop "approvals" from the lists of records that name an account), `frontend/src/api/actions.ts`, `queries.ts`, `features/configurations/detail.ts`
- Regenerate: `frontend/src/api/types.generated.ts` (`INFRAHUB_SYNC_API_URL=<local service> pnpm --dir frontend codegen:openapi` against a service built from this branch)
- Test: the matching `*.test.ts(x)` files, including `RunAccess.test.tsx` and `ScheduleAccess.test.tsx`
- Keep: `features/accounts/RoleRequests.tsx`, `RoleDialog.tsx` (role request `approve`)

- [ ] **Step 1:** Update the tests: no approve button on a planned run (`RunAccess.test.tsx`), no approval rule text in the schedule form (`form-rules.test.ts`), no `approval-required` reason in `schedule-events.test.ts`. Run `pnpm --dir frontend test` — expected: FAIL.
- [ ] **Step 2:** Remove the code and regenerate the types.
- [ ] **Step 3:** `pnpm --dir frontend test && pnpm --dir frontend typecheck && pnpm --dir frontend check` — expected: PASS.
- [ ] **Step 4:** Commit: `refactor(frontend): remove plan approval from the run and schedule pages`.

### Task 8: Remove approval from deployment files and documentation

**Files:**
- Modify: `docker-compose.yml`, `development/docker-compose.yml`, `development/docker-compose.infrahub.yml`, `infrahub_sync/testcontainers/docker-compose.yml`, `tasks/dev.py`, `scripts/capture_ui_screenshots.py`, `scripts/ui_screenshot_fixtures.json`
- Modify: every page under `docs/docs/` that `git grep -il approv -- docs/docs` lists, except `release-notes/`; `docs/docs/kubernetes-deployment.mdx` drops `settings.requireApproval`; `docs/docs/v2-to-v3.mdx` (or the upgrade page) says approval was removed and an earlier alpha database is created again
- Modify: `AGENTS.md` (CLI list: `approve`, `approval_required`, `INFRAHUB_SYNC_REQUIRE_APPROVAL`)
- Regenerate: `uv run invoke docs.generate` (CLI reference)
- Create: `changelog/+remove-plan-approval.removed.md`
- Test: `tests/dev_stack/test_compose_valid.py`, `tests/compose/test_lifecycle.py`, `tests/test_workflow_contracts.py`

- [ ] **Step 1:** Edit the files. Changelog text: "Removed plan approval: the `approve` command, `POST /runs/{run_id}/approve`, `INFRAHUB_SYNC_REQUIRE_APPROVAL` and `approval_required`. Review a plan, then apply its checksum. A product database created by an earlier alpha must be created again."
- [ ] **Step 2:** `uv run pytest tests/dev_stack/test_compose_valid.py tests/compose tests/test_workflow_contracts.py -q`, `uv run rumdl check .`, `uv run invoke docs.docusaurus` — expected: PASS.
- [ ] **Step 3:** Commit: `docs: remove plan approval from deployment files and documentation`.

### Task 9: Check that nothing remains and run every gate

- [ ] **Step 1:** `git grep -niE "approv" -- ':!dev/specs/archive' ':!changelog' ':!CHANGELOG.md' ':!docs/docs/release-notes' ':!dev/adr/0037-*' ':!dev/adr/0052-*' ':!dev/adr/0056-*'` — every remaining line is one of: the new ADR, the constitution's history, Infrahub proposed change `approved` / `skipped-approved-change-open`, or the role request `approve` / `decline`. Remove anything else.
- [ ] **Step 2:** `uv run pytest tests -q -k "role_request or role_requests"` and `pnpm --dir frontend test RoleRequests` — expected: PASS (role request approval still works).
- [ ] **Step 3:** `uv run invoke format && uv run invoke lint && uv run ruff check .` — expected: exit 0.
- [ ] **Step 4:** `uv run invoke tests.tests-unit` through `ctx_execute` with `| tail -80` — expected: PASS.
- [ ] **Step 5:** `uv run infrahub-sync --help`, `configs --help`, `runs --help` — expected: no `approve`.
- [ ] **Step 6:** Commit any fix-ups: `chore: remove the last mentions of plan approval`. Do not push or open a pull request without an explicit request.
