# Remove plan approval from Infrahub Sync V3

Date: 2026-12-08. Status: design, waiting for approval.

This is the first of two projects. The second, writing to destinations other than Infrahub, has its
own design document and starts after this one.

## Intent

Today a team can record an approval of a run's saved plan (`infrahub-sync approve`, by checksum).
When the Sync API sets `INFRAHUB_SYNC_REQUIRE_APPROVAL`, it refuses `apply`, `runs resume` and
`sync` without a matching approval, and it limits schedules that write to the default branch.

The product owner decided to remove approval completely, for every destination. After this
project, Infrahub Sync has no notion of plan approval: no code, no stored data, no setting, no
documentation for it. The reasons they gave:

- Approval should be simpler. Sync cannot reproduce Infrahub's branch and proposed change review,
  and the approval record does not replace it.
- The saved plan stays: it is a repeatable diff, applied exactly by checksum, and resumable. The
  person who runs `apply --expected-checksum` has reviewed that checksum. That is the review.
- The second project opens destinations such as Peering Manager. Without approval, those
  destinations have no second review path to support.
- V3 has no production deployment, so no stored approval needs to be kept.

## Goals

- No command, route, setting, request or response field, refusal, event, stored column, stored
  value or screen about plan approval remains.
- `apply`, `runs resume`, `sync`, automatic resume and schedules behave as they do today with
  `INFRAHUB_SYNC_REQUIRE_APPROVAL` unset.

## Non-goals

- No change to the saved plan, its checksum, `verify`, `apply --expected-checksum` or resume.
- No change to branch-review schedules and their proposed changes in Infrahub. Merging the
  proposed change in Infrahub is Infrahub's review, not Sync approval. Infrahub's own proposed
  change state `approved`, which `schedule_admission.py` reads, stays.
- No change to `--confirm-left-out`. It stays on `apply` and `runs resume`. It is a flag on the
  request, not a stored record. It protects against applying a plan without knowing that some
  records are not written. That risk exists for every destination.

## Anti-goals

- Keeping any trace of approval "for history" or "for compatibility": a read-only field, a
  deprecated alias, a warning about the old setting, an enumeration value that only old records
  carry.

## Constraints

- V3 is in alpha (3.0.0a7) and has no production deployment. A breaking change to the CLI, the
  HTTP API and the product storage is accepted. The changelog fragment says so, under `removed`.
- The product storage has no migration mechanism: a column exists through its `CREATE TABLE`
  statement (`infrahub_sync/product_store/store.py`). The approval columns leave those statements.
  A database created by an earlier build is discarded and created again, for example with
  `invoke dev.destroy`. This also removes the stored approvals, their receipts and their events.
- Architecture decision records stay in `dev/adr/` and cite no internal sources.
- This project starts after PR #466 (spec 034, roles) merges, so the conflicts in the same files
  are resolved once.

## Approaches considered

- **A. Remove everything in one change (chosen).** The command, the route, the setting, the
  stored data and the web screens go in one release. Chosen because V3 is in alpha and has no
  production deployment.
- **B. One alpha of transition.** `approve` stays for one alpha, does nothing and prints a
  warning, then goes. Rejected: two releases for a feature that nobody depends on in production.

## What changes

### CLI

- `infrahub-sync approve` is removed, with its client call and models
  (`infrahub_sync/client/`).
- `infrahub-sync whoami` no longer prints `approval_required`.
- `runs show` no longer prints an approval.
- The help and refusal messages of `apply`, `sync`, `runs resume` and the schedule commands no
  longer mention approval.

### HTTP API

- `POST /runs/{run_id}/approve` is removed (`approve_router` in `infrahub_sync/service/app.py`,
  `RunService.approve_run`). A call answers 404, like any unknown route.
- `GET /me` no longer returns `approval_required`.
- A run resource no longer has an `approval` field.
- The refusals `approval-required`, `approval-checksum-mismatch`, `approval-required-for-sync`,
  `approval-required-for-schedule` and `already-approved` are removed.
- `"approve"` leaves `SERVICE_ANSWERED_OPERATIONS` and the credential admission table
  (`infrahub_sync/configuration/credential_admission.py`). The exemption that
  `MutationReceipt._require_accepted_response` gives to approve receipts goes with it.

### Product storage

- The columns `approved_by`, `approved_at`, `approved_checksum` and `approval_reason` leave
  `product_runs`, with `record_approval`, the run approval model and everything that reads or
  writes them.
- The run event of an accepted approval is removed.

### Setting

- `INFRAHUB_SYNC_REQUIRE_APPROVAL` is no longer read anywhere, and `approval_required()` leaves
  `infrahub_sync/service/settings.py`. A deployment that still sets it gets no warning: the
  variable is unknown, like any other unknown variable.
- The setting and its comments leave `docker-compose.yml`, `development/docker-compose*.yml` and
  `infrahub_sync/testcontainers/docker-compose.yml`.
- The Helm chart is not in this repository. `docs/docs/kubernetes-deployment.mdx` drops
  `settings.requireApproval`, and removing the value from the chart is a follow-up in the chart's
  repository.

### Schedules

- A schedule that writes to the default branch is accepted whatever the environment holds.
  `--write-to-default-branch` stays: it is the explicit choice of write target, not an approval.
- The API process no longer stops default-branch schedules at start-up, and `decide_start` in
  `infrahub_sync/service/schedule_admission.py` no longer skips a start for approval.
- The stop reason `approval-required` and the start outcome `skipped-approval-required` are
  removed.

### Automatic resume

- The reason `approval-missing` leaves `infrahub_sync/service/liveness.py` and
  `AutomaticResumeReason`. A lost run is resumed automatically when
  `INFRAHUB_SYNC_AUTOMATIC_RESUME` is set and the other conditions hold.

### Roles (after PR #466)

PR #466 removed `Permission.APPROVE` in commit `63e4a09e0` on `034-delegate-account-roles`. Until
this project, `POST /runs/{run_id}/approve` requires `Permission.APPLY`. This project removes:

- the `/runs/{run_id}/approve` entry in `route_permissions.py`;
- the `"approve"` → `APPLY` mapping of `run_operation_permission(operation)` in
  `infrahub_sync/account_roles.py`, docstring included;
- the comment near the approve button in `frontend/src/features/runs/RunPage.tsx` and the
  button's `apply` check;
- the approve cases in `RunAccess.test.tsx` and `tests/service/test_permissions.py`.

#466 already removed the sentence "an account that can apply can also approve" from its
documentation, spec 034 FR-05, `contracts/authorization.md` and ADR 0066 (commit `d49639440`).

### Web interface

- The approve action and button go (`frontend/src/features/runs/RunActions.tsx`, `RunPage.tsx`),
  with the approval section of the run page (`run-sections.tsx`).
- The schedule form, dialogs and schedule pages stop explaining the approval rule for the default
  branch, and stop showing the removed stop reason and start outcome
  (`frontend/src/features/schedules/`, `frontend/src/domain/schedule*.ts`).
- The accounts page stops listing approvals among the records that name an account
  (`frontend/src/routes/accounts.tsx`).
- Generated API types are regenerated (`frontend/src/api/types.generated.ts`).

### Constitution

`docs/docs/development/constitution.md` (version 1.5.0), Principle I, requires human approval for
`sync` and `apply` and relies on the approval setting for default-branch schedules and automatic
resume. The constitution overrides architecture decision records, so this project amends it first.
Redefining a principle is a major version: 2.0.0. The product owner approved the amendment as
maintainer on 2026-12-08, with this meaning of human approval:

- `apply` and `runs resume`: the person who gives the checksum of the plan they reviewed
  (`--expected-checksum`).
- A `sync` that a person starts: the interactive confirmation, or `--yes`, as today when approval
  is not required. Nothing new is built.
- A schedule that writes to the default branch: the creation of the schedule, with the explicit
  choice `--write-to-default-branch`. The sentence that refuses it while the Sync API requires an
  approved plan is removed.
- A schedule with branch review: unchanged, the merge of the proposed change in Infrahub.
- Automatic resume: the interrupted run's own write, which a person or a schedule started. The
  sentence about a run without a recorded approval is removed.

The review rule that flags "`sync` runs without approval" as a Principle I violation is updated to
match.

### Documentation and records

- A new architecture decision record supersedes ADR 0037 and the approval parts of ADR 0052 and
  ADR 0056. Those records are marked superseded, with a link to the new record. Decision records
  are the history of the architecture, so they are not deleted.
- User and developer documentation under `docs/docs/` drops approval. The upgrade page says that
  approval was removed and that a database created by an earlier alpha is created again.
- `AGENTS.md` drops `approve` and `approval_required` from the CLI list.
- `docs.generate` regenerates the CLI reference.
- The demo (`infrahub_sync/demo/`), the UI screenshot fixtures (`scripts/`) and `tasks/dev.py`
  drop their mentions of approval.
- One changelog fragment of type `removed`.
- Archived specs under `dev/specs/archive/` stay as they are: they record what was built at the
  time.

## Left to the builder

- The exact ADR number and title.
- Which tests are deleted and which become tests of "approval no longer exists": for example, a
  404 on the route, `whoami` without the field, and a default-branch schedule that starts with
  `INFRAHUB_SYNC_REQUIRE_APPROVAL` set.
- A final `git grep -i approv` over the tracked files, outside `dev/specs/archive/`, the
  changelog and the superseded ADRs, to confirm that nothing about plan approval remains.
  Two exceptions are expected: Infrahub's proposed change state `approved`, and the decision
  `approve` / `decline` on a role request (spec 034), which is not plan approval.
