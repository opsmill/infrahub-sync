# Remove plan approval from Infrahub Sync V3

**Feature branch** `035-remove-plan-approval`
**Created** 2026-12-08
**Status** Draft
**Source** The design "Remove plan approval from Infrahub Sync V3" (2026-12-08), approved by the
product owner, and its implementation plan. Both are committed on `feature/v3-develop`
(`fadfc0ba3`, `2e4bf0915`).

## User scenarios and testing

### US1 — Apply a reviewed plan without a separate approval (P1)

A network engineer plans a run, reviews the saved plan and applies it by its checksum. The
checksum they give is their review. No one records an approval first.

1. Given a deployment that still sets `INFRAHUB_SYNC_REQUIRE_APPROVAL=true`, when the engineer
   applies a planned run with `--expected-checksum`, Sync accepts the apply as it does today when
   the variable is unset.
2. Given the same deployment, when the engineer starts a `sync`, Sync accepts it after the
   interactive confirmation or `--yes`.
3. Given an interrupted write, when the engineer resumes it after a `verify` that passed, Sync
   accepts the resume with the checksum and no approval.
4. Given a script that still calls `infrahub-sync approve`, when it runs, the CLI reports an
   unknown command and exits with code 2.
5. Given a client that still calls `POST /runs/{run_id}/approve`, the Sync API answers 404, like
   any unknown route.

### US2 — Schedule writes to the default branch without an approval setting (P1)

An operator creates a schedule that writes to the default branch with
`--write-to-default-branch`. Creating the schedule with that explicit choice is the human
decision.

1. Given `INFRAHUB_SYNC_REQUIRE_APPROVAL=true` in the environment, when the operator creates a
   default-branch write schedule, Sync accepts it.
2. Given that schedule, when its start time comes, Sync starts the run. Sync no longer stops the
   schedule at start-up and no longer skips a start for approval.
3. Given a schedule with branch review, Sync behaves as today: the merge of the proposed change
   in Infrahub is the review, and the start outcome `skipped-approved-change-open` stays.

### US3 — Resume a lost run automatically (P2)

Given `INFRAHUB_SYNC_AUTOMATIC_RESUME` is set and a worker disappeared during a write, when the
other conditions for automatic resume hold, Sync resumes the run. Sync no longer holds a run back
because it has no recorded approval.

### US4 — Read runs, accounts and schedules without approval data (P2)

An operator opens a run, the accounts page or a schedule in the CLI or the web interface. No
screen, field or message talks about plan approval.

1. `infrahub-sync whoami` and `GET /me` show no `approval_required`.
2. `infrahub-sync runs show`, a run resource and the run page show no approval.
3. The run page has no approve button. The schedule pages and dialogs do not explain an approval
   rule and do not show the removed stop reason or start outcome.
4. The accounts page does not list approvals among the records that name an account.

### US5 — Start from a fresh product database (P3)

An operator upgrades a development or test deployment from an earlier V3 alpha. The upgrade page
tells them that approval was removed and that a product database created by an earlier alpha is
created again, for example with `invoke dev.destroy`.

### Edge cases

- A deployment sets `INFRAHUB_SYNC_REQUIRE_APPROVAL` to a value that was invalid before, such as
  `maybe`. The service starts, with no warning, because it no longer reads the variable.
- A product database created by an earlier build still has the four approval columns. The
  behaviour of the new build is known and tested: it either works with the extra columns or
  refuses at start-up with a message that names the table. It never fails later during a run.
- An Account Manager approves or declines a role request (spec 034). This still works. It is not
  plan approval.
- A branch-review schedule reads Infrahub's proposed change state `approved`. This still works.
  It is not plan approval.

## Requirements

| ID | Required behavior |
| --- | --- |
| FR-01 | Remove the `infrahub-sync approve` command and its client call and models. |
| FR-02 | Remove `POST /runs/{run_id}/approve`. A call answers 404. Remove its entry in the route permission map and the `approve` mapping in the run operation permission function. |
| FR-03 | Stop reading `INFRAHUB_SYNC_REQUIRE_APPROVAL` anywhere. Print no warning when it is set. Remove it and its comments from every Compose file. |
| FR-04 | `apply`, `runs resume`, `sync`, automatic resume and schedules behave as they do today with `INFRAHUB_SYNC_REQUIRE_APPROVAL` unset. Remove the refusals `approval-required`, `approval-checksum-mismatch`, `approval-required-for-sync`, `approval-required-for-schedule` and `already-approved`. |
| FR-05 | Remove `approval_required` from `GET /me` and `whoami`, and the `approval` field from the run resource and `runs show`. |
| FR-06 | Remove the columns `approved_by`, `approved_at`, `approved_checksum` and `approval_reason` from the `product_runs` table definition, with every read and write of them, the stored approval record, its mutation receipts, the approval run event and the receipt validation exemption for approve. No migration. |
| FR-07 | Remove the values `approval-missing` (automatic resume reason), `approval-required` (schedule stop reason) and `skipped-approval-required` (schedule start outcome). |
| FR-08 | Accept a schedule that writes to the default branch whatever the environment holds. Remove the start-up stop of default-branch schedules and the approval skip in schedule start admission. |
| FR-09 | Remove the approve action, the approve button and the approval section from the web interface; remove the approval rule text, the removed stop reason and the removed start outcome from the schedule pages; remove approvals from the accounts page; regenerate the frontend API types. |
| FR-10 | Reword the plan and apply messages that say "approved" about Sync approval so they describe the checksum the person reviewed. No behaviour change. |
| FR-11 | Amend the constitution to the next major version (4.0.0 after the merge of PR #465, research R7) with the Principle I meaning of human approval in the design: the checksum for `apply` and `runs resume`; the interactive confirmation or `--yes` for a `sync`; the schedule's creation with `--write-to-default-branch` for a default-branch schedule; the proposed change merge for branch review; the interrupted run's own write for automatic resume. Update the review rule that flags "`sync` runs without approval". |
| FR-12 | Add an architecture decision record for the removal. Mark ADR 0037 superseded and the approval parts of ADR 0052 and ADR 0056 amended by the new record, with links. Do not delete them. |
| FR-13 | Remove approval from user and developer documentation under `docs/docs/` (except release notes), `AGENTS.md`, the demo, the UI screenshot fixtures and `tasks/dev.py`. Drop `settings.requireApproval` from the Kubernetes page. Say on the upgrade page that approval was removed and an earlier alpha database is created again. Regenerate the CLI reference. Add one changelog fragment of type `removed`. Specs under `dev/specs/` other than this one, the V2 documentation under `docs/versioned_docs/` and the released changelog are records of earlier work and are not edited. |
| FR-14 | Keep unchanged: the saved plan and its checksum, `verify`, `apply --expected-checksum`, resume, `--confirm-left-out`, `--write-to-default-branch`, branch-review schedules, Infrahub's proposed change state `approved` and the start outcome `skipped-approved-change-open`, and the role request decision `approve` / `decline`. |
| FR-15 | Leave no trace kept "for history" or "for compatibility": no read-only field, deprecated alias, warning about the old setting, or enumeration value that only old records carry. |

### Key entities

- **Saved plan**: the repeatable diff of a run, identified by its checksum. Unchanged.
- **Run**: loses its approval record (who approved, when, which checksum, why).
- **Schedule**: loses the stop reason `approval-required` and the start outcome
  `skipped-approval-required`.
- **Role request** (spec 034): keeps its `approve` / `decline` decision.

## Success criteria

- **SC-01** With `INFRAHUB_SYNC_REQUIRE_APPROVAL=true` set, an apply by checksum, a `sync`, a
  resume, an automatic resume and a default-branch schedule start each succeed with zero approval
  steps.
- **SC-02** A search of the tracked files for "approv", outside the records listed in FR-13 and
  the three superseded or amended ADRs, finds zero mentions of Sync plan approval. Every
  remaining mention belongs to a meaning listed in `research.md` as one that stays, for
  example: the constitution's term "human approval" and its history, "(human approval
  required)" on CLI lines of `AGENTS.md`, Infrahub's proposed change state `approved` and
  `skipped-approved-change-open`, the role request `approve` / `decline`, and agent tooling
  under `.specify/` and `.agents/` about a person approving an agent's work.
- **SC-03** `infrahub-sync --help`, `configs --help` and `runs --help` list no `approve` command.
- **SC-04** Every role request test passes, and the full unit tier, lint and the frontend checks
  pass.

## Assumptions and scope

- V3 is in alpha (3.0.0a7) and has no production deployment, so a breaking change to the CLI,
  the HTTP API and the product storage is accepted.
- The product storage has no migration mechanism. A database created by an earlier build is
  discarded and created again.
- The new CLI needs to work only with the new API. Compatibility with an older API is not
  required.
- The Helm chart lives in another repository. Removing `settings.requireApproval` from the chart
  is a follow-up there.
- Specs under `dev/specs/` (archived or not, except this one), released changelog entries and the
  V2 documentation are not edited. They record what was built at the time. The design named only
  `dev/specs/archive/`; the active specs 017 to 034 were added because they record finished work
  in the same way.
- This work starts from branch `034-delegate-account-roles` (PR #466) and is rebased onto
  `feature/v3-develop` after that PR merges. The design said to start after the merge; starting
  from the PR branch was chosen so the work can begin now, with the same files.
- Out of scope: writing to destinations other than Infrahub. That is the second project.
