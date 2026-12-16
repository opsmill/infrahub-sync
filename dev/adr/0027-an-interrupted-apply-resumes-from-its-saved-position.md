# 27. An interrupted apply resumes from its saved position

**Status**: Accepted; amended by [ADR 0056](0056-a-lost-worker-resumes-automatically-when-the-site-allows-it.md) [ADR 0071](0071-plan-approval-is-removed.md) and [ADR 0075](0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md)
**Date**: 2026-11-13, amended 2026-11-24 (see [Amendment, 2026-11-24](#amendment-2026-11-24-automatic-resume)), 2026-12-08 (see [Amendment, 2026-12-08](#amendment-2026-12-08-plan-approval-is-removed)) and 2026-12-15 (see [Amendment, 2026-12-15](#amendment-2026-12-15-a-resume-checks-each-create-before-it-writes))
**Source**: `dev/specs/archive/016-resume-interrupted-apply/research.md` (R1, R2, R4, R5, R6, R7, R8, R11, R12, R13, R14)

## Context

[ADR 0010](0010-a-managed-write-ends-in-a-verdict-not-a-retry.md) ends a write that may have
reached the destination in the verdict `interrupted` / `ambiguous` with
`product_runs.reconciliation_required` set. It states that nothing clears that column, that one
run admits one write, that a read needs a run that has admitted no write, and that an uncertain
run is terminal: the operator inspects the destination and creates a new plan. It rejected a
write-attempt table because the attempts would say how many writes were tried, not what reached
the destination.

On a large import, a new plan repeats hours of work. A first sync of the tier L benchmark
(87,815 objects) takes about 8.5 hours, and a crash late in that apply means reading both sides
again and writing again.

Three facts of the current code make a cheaper recovery possible:

- A saved plan cannot change, and apply writes its operations in the order the plan records
  them.
- Apply writes one operation at a time and stops at the first failure. At any moment, the
  operations before the current one are committed, the current one is uncertain, and the ones
  after it were not reached.
- Every create, update and relationship write of the Infrahub destination adapter is a
  convergent upsert keyed by the recorded destination ID or the complete human-friendly ID
  ([ADR 0012](0012-the-convergent-upsert-is-the-replace-set-write.md),
  [ADR 0013](0013-writes-are-keyed-by-recorded-id-and-complete-hfid.md)). Writing a committed
  operation again leaves the destination unchanged.

## Decision

- **Progress marker.** During an apply, a `sync` and a resume, the worker saves the position of
  the last committed operation in the plan's order in `prefect_executions.apply_progress`. It
  saves after every 500 committed creates and updates, at the first commit after 30 seconds, when
  an operation fails and after the plan's last operation. It does not save when the kind changes:
  the plan is sorted by tier and then by operation ID, a hash, so the kinds of one tier
  interleave, and a save at each change of kind would follow nearly every commit. A position is
  saved only after every operation up to it was committed. The update applies only while the execution is not terminal. When saves fail
  for 5 minutes, counted from the first failed save, the apply stops and the run is interrupted.
  When the store answers that the execution has already ended, for example because the liveness
  monitor ended it while the worker kept writing, no later save can succeed, so the apply stops
  before its next write.
- **`verify` on an interrupted run.** A run is resumable when `reconciliation_required` is set,
  the run is not cancelled, no execution of it is unfinished and its plan review document is
  published. A `sync` whose worker was ended while it was still planning keeps
  `reconciliation_required`: ending the execution does not stop the worker, which can still
  publish its plan and write afterwards. The rule is checked when a request arrives, so such a
  run becomes resumable once its plan is published. Until then `verify`, `approve` and
  `runs resume` refuse it. A `verify` is admitted on a
  resumable run; this is the one exception to "a read needs a run that has admitted no write".
  After the pre-write checks pass, `verify` reads the nodes of the uncertain operations from the
  destination and reports each create and update as `matches`, `differs` or `missing`. The report
  never makes `verify` fail. A create whose key more than one destination node holds is reported
  as `differs`, as the apply's peer resolver refuses that key as ambiguous.
- **Uncertain operations.** They start after the saved position. They run through the failing
  operation when the failure record of the latest write execution names it; the worker stores
  the execution's `flow_run_id` in the record, because results are merged across executions.
  They run through the 500th create or update, with the recorded deletes between them, when the
  last save is known to have succeeded. In every other case, including a killed worker, they are
  every remaining operation: no stored data tells a worker whose saves failed, and that kept
  writing for up to 5 minutes, from one whose saves succeeded.
- **Approval of an interrupted run.** `approve` accepts a resumable run as it accepts a run in
  phase `planned`. Otherwise a site that requires approval could never resume a run that was
  not approved before its write, such as a `sync` run.
- **Resume.** `POST /runs/{run_id}/resume` and `infrahub-sync runs resume` add a new execution of
  purpose `resume` to the same run. A resume passes the conditions of `apply`, and is admitted
  only when the latest `verify` of the run came after its latest write execution and passed. It
  is recorded in a new `resume_admissions` table; the run's `write_admissions` row is kept, so
  "one run admits one write" still holds for every other stage. A resume applies the saved plan
  from the operation after the highest saved position over all the run's write executions, and
  it never reads the source or creates a plan.
- **Clearing the reconciliation column.** When a resume execution ends `succeeded`, the store
  clears `reconciliation_required` and sets the phase `applied` in the same transaction. This
  replaces "nothing clears it" for this one case.
- **Counts of the whole run.** The summary of a write that succeeds counts the whole plan. The
  written count of a failure counts the creates and updates at or before the position the
  execution started after, plus the ones it wrote. Each resume keeps its own written count.

## Consequences

- An interrupted run is no longer terminal when its writes are safe to repeat. A resume repeats
  the operations after the saved position that were already written: at most 500 creates and
  updates, or 30 seconds of writes, when every save succeeded.
- After a killed worker, every operation after the saved position is uncertain, so `verify`
  reads up to 2,000 of them and reports how many it left out.
- A site that requires approval can approve an interrupted run. An approval recorded before the
  interruption stays valid for the resume.
- After a kill, operations an earlier execution wrote past its last saved position are counted
  as written only once a later execution writes them again, so the written count is a lower
  bound in that case.
- A resume writes the plan's values over every node reported as `differs`, including a change
  made at the destination after the plan. The `verify` output says so.
- A resume that ends interrupted leaves the run resumable, and a new `verify` is required
  before the next resume.
- Each apply adds one row update to the store per save: about one per 500 committed creates
  and updates, or per 30 seconds of writes, plus one when the apply stops or ends.
- A destination adapter whose writes are not safe to repeat cannot use this mechanism. Today the
  Infrahub adapter is the only one that applies a saved plan.
- Pre-release V3 development databases are recreated rather than migrated across the new column
  and table, as ADR 0010 states for its own changes.

## Alternatives considered

**A write-attempt table with generations**, the alternative ADR 0010 rejected. Its objection
was that the attempts would not say what reached the destination. The progress marker and the
per-operation `verify` report now say that, and the retry is safe because each write is a
convergent upsert. The resume reuses the run and its executions instead of a separate attempt
table.

**A row for each committed operation.** It would cost about 88,000 inserts on tier L, while the
fixed order makes one position enough.

**A marker for each kind.** A crash late in a large kind would repeat hours of writes.

**Keeping the marker in the run's local state file or an artifact.** Artifacts are written once,
and the local state file stays on the worker, so the last position of a killed worker would be
lost.

**Leaving `reconciliation_required` unset for a `sync` that saved no plan.** A `sync` publishes
its plan before its first write, so when the liveness monitor ends such an execution nothing
has been written yet. But the worker may still be running, publish its plan and write, so the
absence of a plan does not prove that nothing will be written. Clearing the column could hide
a write.

## Amendment, 2026-11-24: automatic resume

[ADR 0056](0056-a-lost-worker-resumes-automatically-when-the-site-allows-it.md) lets the Sync API
run the `verify` and the resume of this decision by itself, as the reserved actor
`sync:automatic-resume`, when the liveness reconciler ended the write because its worker
disappeared and the Sync API runs with `INFRAHUB_SYNC_AUTOMATIC_RESUME` on. The body above is
unchanged: the automatic resume passes every condition of a resume, including a passing `verify`
newer than the latest write.

## Amendment, 2026-12-08: plan approval is removed

[ADR 0071](0071-plan-approval-is-removed.md) removes plan approval from Infrahub Sync. `approve` of an interrupted run and the approval recorded before a resume no longer exist. The body above is unchanged; where it describes plan approval, this amendment takes precedence.

## Amendment, 2026-12-15: a resume checks each create before it writes

[ADR 0075](0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md) replaces the convergent upsert with
`<Kind>Create` and `<Kind>Update`. A `Create` sent again for a node that exists is refused, so a resume no
longer relies on writes that are safe to repeat. Before it prepares a create, a resume reads whether a node
already holds the create's key:

- no node: the create is sent as `<Kind>Create`;
- one node whose key values hold the run's source: the create is sent as `<Kind>Update` with that node's id;
- one node with another source or none, several nodes, or a key that cannot be filtered: the operation is
  refused before any write, and the operator makes a new plan.

An update is still keyed by its recorded id and is sent again as `<Kind>Update`. With groups in flight, the
uncertain operations run through the last position the stopped execution sent, which its failure record names
(`last_sent_position`); after a successful save, through the 500th create or update plus
`write_batch_size × write_concurrency`. The body above is unchanged; where it says that each write is a
convergent upsert, that apply writes one operation at a time, that the uncertain operations run through the
500th create or update, or that a resume repeats at most 500 creates and updates, this amendment takes
precedence.
