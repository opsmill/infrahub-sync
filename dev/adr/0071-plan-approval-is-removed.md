# 71. Plan approval is removed, and the checksum of the reviewed plan is the approval of a write

**Status**: Accepted
**Date**: 2026-12-08
**Source**: `dev/specs/035-remove-plan-approval/spec.md` (FR-01 to FR-15, SC-01 to SC-04),
`dev/specs/035-remove-plan-approval/research.md` (R1, R2, R7),
`dev/specs/035-remove-plan-approval/data-model.md`,
`dev/specs/035-remove-plan-approval/contracts/removed-interfaces.md`

Supersedes [ADR 0037](0037-an-approval-is-a-record-on-the-run.md). Amends the approval parts of
[ADR 0052](0052-a-scheduled-write-to-a-branch-that-sync-creates-needs-no-approval.md) and
[ADR 0056](0056-a-lost-worker-resumes-automatically-when-the-site-allows-it.md).

Records amended: the approval parts of
[ADR 0027](0027-an-interrupted-apply-resumes-from-its-saved-position.md),
[ADR 0029](0029-the-development-stack-is-one-compose-file-with-profiles.md),
[ADR 0033](0033-an-event-is-saved-in-the-transaction-of-its-decision.md),
[ADR 0036](0036-verify-runs-every-pre-write-check-of-apply-through-one-shared-gate.md),
[ADR 0038](0038-cancelling-a-finished-plan-withdraws-it.md),
[ADR 0046](0046-saved-plan-format-5-records-an-emptied-one-peer-relationship.md),
[ADR 0050](0050-a-record-holds-an-account-identifier-and-a-deletion-empties-the-account-row.md),
[ADR 0057](0057-the-sync-api-stores-credentials-and-releases-them-to-the-worker-account.md) and
[ADR 0066](0066-built-in-roles-grant-the-operations-of-an-account.md) no longer hold. Each carries
"amended by ADR 0071" in its status line, and its body is unchanged.

This record is the written proposal and the migration plan that the Governance section of the
constitution requires for an amendment. It amends principle I and sets the constitution version
to 4.0.0.

## Context

[ADR 0037](0037-an-approval-is-a-record-on-the-run.md) made an approval a record on the run:
`infrahub-sync approve` stored who accepted which checksum of the saved plan, and when, in four
columns of `product_runs`. When the Sync API set `INFRAHUB_SYNC_REQUIRE_APPROVAL`, it refused an
`apply` or a `runs resume` without a matching approval, and refused every `sync`.
[ADR 0052](0052-a-scheduled-write-to-a-branch-that-sync-creates-needs-no-approval.md) refused, under
the same setting, a schedule that writes to the default branch, and stopped such a schedule.
[ADR 0056](0056-a-lost-worker-resumes-automatically-when-the-site-allows-it.md) did not resume a run
automatically when the setting was on and the run had no approval. Principle I of the
constitution relied on the setting for default-branch schedules and for automatic resume.

The product owner decided to remove plan approval for every destination, for these reasons:

- Infrahub Sync cannot reproduce the review of a branch and its proposed change in Infrahub, and
  an approval record does not replace that review.
- The saved plan is a repeatable difference that `apply` writes exactly, by checksum, and that
  `runs resume` continues. The person who runs `apply --expected-checksum` has reviewed the plan
  with that checksum, so that is the review.
- Infrahub Sync will write to destinations other than Infrahub. Without approval, those
  destinations need no second review path.
- Version 3 has no production deployment, so no stored approval needs to be kept.

## Decision

- **Principle I is amended.** Human approval for a write means: for `apply` and `runs resume`,
  the checksum of the reviewed plan that the person gives with `--expected-checksum`; for a
  `sync` that a person starts, the interactive confirmation or `--yes`; for a schedule that
  writes to the default branch, its creation with the explicit choice `--write-to-default-branch`;
  for a schedule with branch review, the merge of its proposed change in Infrahub, as before; for
  an automatic resume, the interrupted run's own write, which a person or a schedule started. The
  constitution version is 4.0.0, because the versioning rule of the constitution counts the
  redefinition of a principle as a major change. Records 0067 and 0069 had already set it to
  3.0.0 for their own amendments of principles III and VI.
- **The command.** `infrahub-sync approve` is removed, with its client call and its models
  (FR-01).
- **The route.** `POST /runs/{run_id}/approve` is removed and answers 404, like any unknown
  route. Its entry in the route permission map and the `approve` operation in the run operation
  permission function are removed (FR-02).
- **The setting.** `INFRAHUB_SYNC_REQUIRE_APPROVAL` is not read anywhere. A deployment that still
  sets it receives no warning. The Compose files no longer set it (FR-03).
- **The writes.** `apply`, `runs resume`, `sync`, automatic resume and schedules behave as they
  did with the setting unset. The refusals `approval-required`, `approval-checksum-mismatch`,
  `approval-required-for-sync`, `approval-required-for-schedule` and `already-approved` are
  removed (FR-04).
- **The account and the run.** `GET /me` and `whoami` no longer return `approval_required`. A run
  resource and `runs show` no longer have an approval (FR-05).
- **The stored data.** The columns `approved_by`, `approved_at`, `approved_checksum` and
  `approval_reason` leave `product_runs`, with every read and write of them, the approval record,
  its mutation receipts, the run event of an accepted approval and the receipt validation
  exemption for `approve`. There is no migration (FR-06).
- **The stored values.** The automatic resume reason `approval-missing`, the schedule stop reason
  `approval-required` and the schedule start outcome `skipped-approval-required` are removed
  (FR-07).
- **The schedules.** A schedule that writes to the default branch is accepted whatever the
  environment holds. The API process no longer stops default-branch schedules when it starts, and
  the worker no longer skips a scheduled start for approval (FR-08).
- **The web interface.** The approve action, the approval section of the run page, the approval
  rule text on the schedule pages, the removed stop reason and start outcome, and the approvals
  on the accounts page are removed. The generated API types are generated again (FR-09).
- **No trace is kept.** No read-only field, deprecated alias, warning about the old setting or
  enumeration value that only old records carry remains (FR-15).
- **What stays.** The saved plan and its checksum, `verify`, `apply --expected-checksum`,
  `runs resume`, `--confirm-left-out`, `--write-to-default-branch`, schedules with branch review,
  the proposed change state `approved` that Infrahub reports, the start outcome
  `skipped-approved-change-open`, and the decision `approve` or `decline` of a role request.

## Consequences

- A database that an earlier build created has the approval columns in `product_runs`. The
  product store refuses to open it, with a message that names the table and the columns and says
  to replace the database. The operator discards it and creates it again, for example with
  `invoke dev.destroy`. The stored approvals, their receipts and their events go with it.
- The CLI and the Sync API are upgraded together. An earlier CLI that sends `approve` receives
  404.
- A team that wants a second person to review a write before it reaches the default branch uses a
  schedule with branch review: the second person reviews and merges the proposed change in
  Infrahub.
- A team can no longer record that a plan was accepted at one time and applied at another. The
  run records who applied which checksum.
- The Helm chart is in another repository. Removing its `settings.requireApproval` value is a
  change in that repository.

## Alternatives considered

- **Keep `approve` for one alpha version, with no effect and a warning, then remove it.**
  Rejected: two releases for a feature that no production deployment uses.
