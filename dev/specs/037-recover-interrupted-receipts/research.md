# Research: retry a request with the same key after a stop

Code references are to branch `037-recover-interrupted-receipts` at `82cd69d55`. The issue's line
numbers are from `c93ca1118` and have moved; functions are named so a reader can find them.
`store.py` is `infrahub_sync/product_store/store.py`.

## R1. Which requests have the gap

Each request reserves a receipt (`reserve_mutation`), claims it (`claim_mutation` moves it from
`reserved` to `processing`), makes its change, then stores the answer with `complete_mutation`,
a separate transaction. A retry that finds `processing` fails the claim. Nothing recovers a
`processing` receipt by age: `updated_at` is set by the claim and read by nothing.

| Request | Function | Change | What sits between change and answer | A rerun after a saved change |
| --- | --- | --- | --- | --- |
| Adapter removal | `AdapterRemoval.remove` (`service/adapter_removal.py`) | `remove_adapter_version`, one transaction, with its event | Nothing. `complete_mutation` is outside the `try`, so a failure there also leaves `processing` | Same `200` answer: a removed version gives `unchanged` |
| Adapter install | `install_adapter_source` (`service/adapter_actions.py`) | Git fetch and checks with no transaction open, then `install_adapter_version`, one transaction, with its events | Nothing | `200 unchanged` instead of `201`, a different body |
| Adapter sources | `_mutate` (`service/adapter_access_actions.py`), create, set token, delete | `create_adapter_source`, `set_adapter_source_token`, `delete_adapter_source`, one transaction each, with the `event_for` event | Nothing | Create: `409 adapter-source-exists`. Set token: a second event. Delete: `404` |
| Credentials | `_mutate` (`service/credential_actions.py`), create, set, describe, delete | `create_stored_credential`, `change_stored_credential_value`, `set_stored_credential_description`, `delete_stored_credential`, one transaction each, with the `event_for` event | Nothing | Create: `409 credential-exists`. Set: a second revision. Describe: a second event. Delete: `404` |
| Configurations | `mutate` (`service/config_routes.py`), register and new version | `create_configuration` or `add_configuration_version`, one transaction each, in the same database as the receipts | Nothing, but the accepted `config_event` is saved with the answer, not with the change. A `503` leaves the receipt `processing` on purpose | Register: `409 configuration-name-in-use`. Version: `200 retrieved` instead of `201` |
| Schedules | `_reserve` and `_answer` (`service/schedules.py`) | `create_schedule` or `update_schedule`, one transaction, `prefect_synced = false` | `_match()` calls Prefect and may write `record_schedule_prefect_sync`. The accepted event is saved with the answer. The answer is read after the match | Create: `409 schedule-name-in-use`. Others: `200` with no write |
| Run cancel | `cancel_run` (`service/service.py`) | `request_execution_cancellation`, then Prefect `cancel`, then `acknowledge_execution_cancellation`, which completes the receipt in its own transaction | A stop after the claim and before the intent write leaves `processing` with nothing that completes it. A stop after the intent: the cancellation deadline completes it | The intent path reuses `cancellation_requested_at`, so a rerun is safe |
| Run start and run actions | `_submit` (`service/service.py`) | Prefect submit with `prefect_key`, then `add_prefect_execution` | The receipt is never claimed; it stays `reserved` | Already safe: a retry submits again with the same Prefect key and handles `DuplicatePrefectExecutionError` |

**Decision.** Every request except run start and run actions has the gap. Run start and run
actions get the test of FR-011 only, to pin the behaviour they already have.

**Correction found during implementation (T017).** The last row was wrong. A retry of a run
request after a stop between `add_prefect_execution` and `complete_mutation` answered
`503 service-unavailable` on every attempt: `_require_append_owner` refused the receipt's second
append ("this mutation receipt has already appended its one execution") before the duplicate
check that raises `DuplicatePrefectExecutionError`. The store now treats the same flow run for
the same receipt as a duplicate, so the retry observes the execution and answers `202` once. A
different flow run for that receipt is still refused.

## R2. How to close the gap: store the answer with the change

**Decision.** Store the answer in the same transaction as the change, for every request whose
change is a store transaction. A store write that serves a request takes an optional
`ReceiptAnswer` (see [data-model.md](data-model.md)): the receipt, its claim time, the status, a
function that builds the answer body from the row the transaction wrote, and the events to save
with the answer. At the start of its transaction the store locks the receipt row and checks
that it is still `processing` with the same claim time; at the end it stores the answer. If the
check fails, the transaction raises and rolls the change back.

A stop then leaves one of two states: the change and the answer both saved, so a retry returns
the answer; or neither saved, so the request can run again.

**The answer builder makes no store call.** `body_for` runs inside the open write
transaction. A read through another store method opens another connection, which does not see
the uncommitted row and on SQLite can wait for the lock. So `body_for` is a pure function of the
values the store passes it. When the answer needs more than the written row, the store method
reads it with its own cursor in the same transaction and passes it in:

- configuration registration reads the configuration summary that `register` reads today with
  `lookup_configuration` after its write;
- the injected `AdapterRemoval._resource` and the adapter install `install_result` are checked to
  be pure; if one is not, the store passes what it reads;
- a schedule answer stored with the change is built from the written schedule row; fields that
  need other reads (`last_run_id`, `open_branch`, adapter fields) are filled when the answer is
  replaced after the match with Prefect (R5).

**Requests that answer without a store write.** Some requests finish without a store write:

- `adapters install --check`, which changes nothing;
- a schedule change, pause, resume or delete whose schedule is already in the target state
  (`wanted is schedule` in `schedules.py`).

These keep `complete_mutation`, which takes the claim time and stores the answer only when the
receipt is still `processing` with that claim time, and raises `ReceiptClaimLostError`
otherwise. A stop before it leaves no change behind, so a reclaim runs the request again safely.
An adapter removal of a version already removed (`unchanged`) and a new configuration version
with a known checksum still run their store transaction, so they use `ReceiptAnswer` like the
other cases.

**Rationale.**

- It removes the cause instead of guessing after the fact: no rule has to decide whether a
  change was saved.
- `cancel_planned_run` with `_answer_receipt_row` already completes a receipt inside the
  change's transaction, and the store writes already take an `event_for` callback built in the
  same way. The new parameter follows those two patterns.
- The redacting wrappers (`ProductStoreProjection`) already redact a stored answer and events in
  `complete_mutation`; the same redaction moves to the new parameter (FR-010).

**Alternatives considered.**

- *Recover a `processing` receipt older than a set time, and rerun the request.* Rejected as
  the only fix. A rerun after a saved change is refused or answers differently at most sites
  (R1, last column): `credential-exists`, `adapter-source-exists`, `configuration-name-in-use`,
  a second credential revision, `200` instead of `201`. Telling whether the change was saved
  would need a lookup written for each request. A time limit also cannot tell a live install,
  which fetches for up to 600 seconds, from a dead one.
- *An ambient transaction that store writes join (a context variable).* Rejected: store writes
  and reads open their own connection each; a hidden shared transaction would change what every
  read inside it sees, and would tempt holding a transaction open during the Git fetch of an
  install. Principle VII (simplicity) prefers the explicit parameter.

## R3. A stop before the change: reclaim an old claim

With R2, a receipt left `processing` by a dead process means the change was not saved. It still
blocks the key, because `claim_mutation` claims only `reserved`.

**Decision.** `claim_mutation` also claims a `processing` receipt whose claim is older than the
reclaim age, and returns the claim time it set. The reclaim age is a constant of 15 minutes, a
parameter of the store for tests. It is meant to be longer than the longest request: an adapter
install fetches under `FETCH_TIME_LIMIT_SECONDS = 600`
(`service/adapter_source_install.py`). Whether the checks of the locked libraries against the
package indexes fall under the same deadline was not confirmed; T018 measures it. The age is a
matter of comfort, not of safety: a live request older than 15 minutes is reclaimed, and the
check below makes its late commit fail, so only one attempt saves a change.

The operator sees the age: after a stop before the change, a retry answers
`409 idempotency-in-progress` until the claim is 15 minutes old, then runs. The spec states this
(FR-002).

`reserve_mutation` on an existing receipt inserts nothing and does not write `updated_at`
(checked: it only inserts a new row), so the claim time stays the value the claim set.

**Fence.** A reclaim sets a new claim time. The first attempt, if it is in fact still alive,
fails the check of R2 when it reaches its transaction, so its change is rolled back and only one
attempt saves a change (FR-004). The check locks the receipt row first, as
`cancel_planned_run` locks the run row, so a reclaim and a commit never both succeed. The claim
time is the existing `updated_at` column, so no column is added (FR-006, SC-003).

**Details from the critique.**

- `release_mutation` also takes the claim time and releases only a `processing` receipt with
  that claim time. Without this, a first attempt that lost its claim would release the claim of
  the attempt that reclaimed it (critique E1).
- A commit that fails the check raises `ReceiptClaimLostError`. The service answers
  `409 idempotency-in-progress` with the receipt's `mutation_id`, because a newer attempt holds
  the key (E2).
- The claim time is written with `isoformat(timespec="microseconds")` in UTC, so every value has
  the same length and text comparison in SQL orders it correctly (E5).
- Each reclaim is logged as `mutation receipt reclaimed`, with the receipt, the operation and
  the age of the claim, and no secret (E8).
- Several Sync API processes compare a claim time written by one clock with a cutoff computed by
  another. Clock differences of seconds are small against 15 minutes, and the check, not the age,
  prevents a double change (E3).

**Alternatives considered.** A new column for an owner or a claim token: no gain over
`updated_at`, which the claim already sets, and a column would need a schema change on stores
that exist. A setting for the age: no operator need is known; a constant keeps the surface small.

## R4. A failure inside a live process: release the receipt

**Decision.** On any error from the request, the service releases the receipt
(`release_mutation`), including the configuration `503` that leaves it `processing` on purpose
today. With R2 this is safe: if the transaction committed, the receipt is `accepted` and the
release, which updates only a `processing` receipt, does nothing; if it did not commit, nothing
was saved and the request can run again. The answer step can no longer fail after the change,
because it is part of the change's transaction (FR-007).

## R5. Schedules: the answer depends on Prefect

**Decision.** The schedule write stores the answer and the accepted event with the change, built
from the schedule row (`prefect_synced = false`). After the match with Prefect, the service
replaces the stored body with the body read after the match, for that `accepted` receipt only. A
stop between the two leaves the first body, which says that Prefect has not matched; a retry
returns it and runs the match again, as a replay does today (`_replayed`). The `503
orchestration-unavailable` answer stays as today.

**Correction after review.** A retry now completes the replacement. When the stored body still says
`prefect_synced` false and the match with Prefect succeeds, the retry replaces the stored body with
the body read after the match and returns it, as the first attempt would have done. Later retries
return that body unchanged. A stored body that says `prefect_synced` true is returned unchanged, so
an ordinary replay still returns the first answer (SC-004). When the match fails, the retry answers
`503 orchestration-unavailable` and leaves the stored body as it is.

**Alternative considered.** Answering the retry with a body read at the time of the retry:
rejected, because a replay would then differ from the first answer (`next_start_at` moves), which
changes the replay tests (SC-004).

## R6. Run cancel

**Decision.** No new code path: the reclaim of R3 covers a stop between the claim and the intent
write. A stop after the intent write keeps today's recovery by the cancellation deadline, which
completes the receipt. The test of FR-011 covers both stops.

Cancel completes its receipt without the check of R2 (`_complete_receipt_row`,
`complete_mutation`), so after a reclaim two cancel attempts can both run. This is accepted:
`request_execution_cancellation` reuses the first request time and a Prefect cancel of a flow run
that is already cancelling changes nothing. A test runs two attempts (critique E4).

**Correction found during implementation (T016).** Run cancel does not use the reclaim age.
`cancel_run` claims a receipt only while it is `reserved`; a retry that finds it `processing`
goes straight to the intent write, at once, as it did before this spec. So for cancel, the
15-minute wait of FR-002 and FR-006 does not apply: a retry runs the cancel again immediately.
This is kept, because a cancel can run twice without harm (one cancellation request, one stored
answer, one accepted event; Prefect is asked twice), and the retry after a Prefect `503` relies
on it. A test pins it. The same attempt also recorded an `unavailable` event next to the other
attempt's stored `202`; it now records `replayed`.

## R7. Other requests on a run (FR-008)

`_other_receipt_unresolved` blocks writes, verify, resume and withdrawal while a receipt of
`plan`, `verify`, `apply`, `sync` or `resume` on the run is not `accepted`. Those receipts are
never claimed (R1, last row), so the gap of this spec never leaves one `processing`. Cancel
receipts are excluded from the check. FR-008 needs no code; a test pins it.

## R8. Receipts stuck before the upgrade

Not repaired (spec Assumptions). Note: after this change, R3 reclaims such a receipt after 15
minutes and runs the request again. For an old receipt whose change was saved, that rerun can be
refused (for example `credential-exists`). V3 alpha product databases are created again on
upgrade, so this case is not expected.
