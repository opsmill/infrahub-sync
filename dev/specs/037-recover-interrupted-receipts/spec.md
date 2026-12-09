# Retry a request with the same key after a stop between its change and its stored answer

**Feature branch** `037-recover-interrupted-receipts`
**Created** 2026-12-08
**Status** Draft
**Source** [GitHub issue #469](https://github.com/opsmill/infrahub-sync/issues/469), raised by the
cubic review on [#465](https://github.com/opsmill/infrahub-sync/pull/465#discussion_r4838751996).
Branch based on PR [#463](https://github.com/opsmill/infrahub-sync/pull/463)
(`feat/adapter-runtime-and-browser-session`, commit `82cd69d55`).

## Summary

An operator sends a request that changes something, with a retry key (the `Idempotency-Key`
header). The Sync API records the request as a receipt, makes the change, then stores the answer
on the receipt in a separate step. When the Sync API process stops between the change and the
stored answer, the change is saved but the receipt stays `processing`. A retry with the same key
then answers `409 idempotency-in-progress`, on every later attempt, and the operator never gets
the answer of the change that succeeded. Sending the request again with a new key does not help
either: for example, a credential create then answers `credential-exists` for the credential
that the first attempt created.

What is needed: after such a stop, a retry with the same key returns the stored answer, or runs
the request again with the same result as the first attempt. The behaviour is the same for every
request that has the gap.

Not decided by this spec: how the Sync API closes the gap. The two options in the issue are to
store the answer in the same transaction as the change, or to let a later attempt recover a
`processing` receipt. The plan chooses, in `research.md`.

## User scenarios and testing

### US1 — Retry an adapter version removal after a stop (P1)

An administrator removes an adapter version with `infrahub-sync adapters remove NAME VERSION`.
The Sync API process stops after the version is removed and before the answer is stored. The
administrator sends the same command again with the same retry key.

1. Given a removal whose change was saved and whose answer was not stored, when the
   administrator retries with the same key, the Sync API answers `200` with the version in the
   state `removed`, the same answer the first attempt would have given.
2. Given the same retry, the Sync API records the removal event once, not twice.
3. Given a retry with the same key and a different version, the Sync API answers
   `409 idempotency-conflict`, as it does today.

### US2 — Retry every other request that writes, after a stop (P1)

An operator or an administrator sends one of the requests below, and the Sync API process stops
between the change and its stored answer. They retry with the same key.

- Install an adapter version from an adapter source (`adapters install`).
- Create, change or delete an adapter source, or change its token (`adapters sources`).
- Create, change, describe or delete a stored credential (`credentials`).
- Create, change, pause, resume, delete or take over a schedule (`schedules`).
- Register a configuration or add a version (`configs`).
- Start a run (`plan`, `sync`), act on a run (`verify`, `apply`, `runs resume`) or cancel one
  (`runs cancel`).

1. Given a request whose change was saved and whose answer was not stored, when the operator
   retries with the same key, the Sync API returns the answer of the change that was saved.
   It does not answer `409 idempotency-in-progress`, and it does not refuse the retry because of
   the change the first attempt made (for example `credential-exists` for a credential the first
   attempt created).
2. Given a request whose change was not saved when the process stopped, when the operator
   retries with the same key 15 minutes or more after the first attempt began, the Sync API runs
   the request as a first attempt. A retry sooner answers `409 idempotency-in-progress`, because
   the Sync API cannot tell a stopped request from one that is still running.
3. Given either case, the Sync API records the request's audit event once.

### US3 — A request that is still running keeps its protection (P1)

An Adapter Manager installs an adapter version. The fetch of the source takes up to 600 seconds.
While it runs, a second request with the same key arrives.

1. Given a request that has been running for less than 15 minutes in a live Sync API process, a
   second request with the same key answers `409 idempotency-in-progress`, as it does today.
2. Given a request that has been running for 15 minutes or more, a second request with the same
   key runs. The first request then cannot save its change: it answers
   `409 idempotency-in-progress`, and only the second request's change and answer are saved.
3. Whatever the timing, one request saves its change once.

### US4 — Other requests on a run are not blocked by a stuck receipt (P2)

An operator's `apply` of a run stops between the change and its stored answer. Another operator
then sends a request on the same run, such as `runs cancel` or `runs resume`.

1. Given the fix, the stuck receipt does not make the other request answer
   `run-execution-conflict` after the first request's change is complete.

### Edge cases

- **A failure, not a stop.** The answer can also be lost when the step that stores it raises an
  error inside a live process, for example a database error during that step or an error while
  building the answer. A retry with the same key then behaves as after a stop.
- **An outcome that is not known.** Registering a configuration leaves the receipt `processing`
  on purpose when the Sync API cannot tell whether the change was saved (`unavailable`). A retry
  with the same key returns the stored answer when the change was saved, and runs the request
  when it was not.
- **A change made outside the store.** Two requests act on Prefect after the store change:
  schedules match Prefect's schedule and run requests submit a flow run. A retry with the same
  key does not create a second Prefect schedule or a second flow run.
- **The answer depends on Prefect.** A schedule answer records whether Prefect matched the store.
  When the stop came before the match, the stored answer says that Prefect has not matched. A
  retry returns that answer and runs the match again, as a replay does today, so Prefect matches
  the store after the retry.
- **Receipts stuck before the upgrade.** This spec does not repair receipts that a V3 alpha left
  `processing` before this change. See Assumptions.

## Requirements

| ID | Required behavior |
| --- | --- |
| FR-001 | After the Sync API process stops between a request's change and its stored answer, a retry with the same retry key, the same account and the same request content returns the answer of the saved change. It does not answer `409 idempotency-in-progress`. |
| FR-002 | After the Sync API process stops before a request's change is saved, a retry with the same key, sent 15 minutes or more after the first attempt began, runs the request as a first attempt. A retry sooner answers `409 idempotency-in-progress`. |
| FR-003 | FR-001 and FR-002 hold for every request listed in US1 and US2. The fix applies to all of them in the same way. |
| FR-004 | The retry never applies a change twice: one adapter version removed or installed, one credential, adapter source, schedule or configuration version created or changed, and one Prefect schedule or flow run for one request. |
| FR-005 | The Sync API records the audit event of a request once, whether or not a retry follows a stop. |
| FR-006 | A request that has been running for less than 15 minutes keeps today's protection: another request with the same key answers `409 idempotency-in-progress`, and nothing else stores an answer on its receipt. A request running longer can be taken over by a retry; it then answers `409 idempotency-in-progress` and saves nothing. |
| FR-007 | A failure inside a live process between the change and the stored answer (an error while storing or building the answer) leaves the receipt in a state that FR-001 recovers. |
| FR-008 | A stuck receipt on a run does not make another request on the run answer `run-execution-conflict` once FR-001 or FR-002 applies to it. |
| FR-009 | A retry with the same key and different request content still answers `409 idempotency-conflict`. |
| FR-010 | No stored answer, log record or error message holds a secret value (credential values, adapter source tokens). The redaction that applies to stored answers today applies to answers stored by the fix. |
| FR-011 | Each request in US1 and US2 has a test that stops or fails the request between its change and its stored answer, then retries with the same key and checks FR-001, FR-004 and FR-005. |

## Key entities

- **Receipt** (`mutation_receipts`). One per account and retry key. Holds the request's content
  fingerprint, its state (`reserved`, `processing`, `accepted`) and, once `accepted`, the stored
  answer that a retry returns.
- **Change.** What the request saves: an adapter version, an adapter source, a stored
  credential, a schedule, a configuration version, a run or a run execution.
- **Audit event.** The record of the request in the event log, saved with the answer today for
  configurations, schedules and runs.

## Success criteria

- **SC-001** For each request in US1 and US2, a retry with the same key after a stop between the
  change and its stored answer gets the answer of the saved change, in 100 % of the tests that
  FR-011 adds.
- **SC-002** In those tests, the number of saved changes and audit events after the retry equals
  the number after one uninterrupted request.
- **SC-003** A second request with the same key, sent while the first request has been running
  for less than 15 minutes, answers `409 idempotency-in-progress` in 100 % of the tests, including
  an adapter install held during its fetch. When the first request has run longer and a retry
  takes it over, the tests count one saved change.
- **SC-004** No existing test of idempotent replay, idempotency conflict or in-progress refusal
  changes its expected result.

## Assumptions

- Product databases created by an earlier V3 alpha are created again on upgrade, as for spec 035.
  A receipt already stuck `processing` before this change is not repaired by this spec.
- An operator retries with the same key, the same account and the same request content. A retry
  with a new key is a new request, as today.
- The CLI and the web interface keep sending the same retry key on a retry. This spec changes
  only what the Sync API answers.
- The list of requests comes from issue #469, checked against the current branch. The plan's
  `research.md` records, for each request, whether it has the gap; a request without the gap
  still gets the test of FR-011.

## Out of scope

- Changing the retry key format, the receipt table's retention or the `409` answers for a
  conflict.
- Retries with a different key.
- Repairing receipts left `processing` by an earlier build.
