# Implementation plan: retry a request with the same key after a stop

**Branch** `037-recover-interrupted-receipts`, cut from `feat/adapter-runtime-and-browser-session`
(PR #463) at `82cd69d55`. [Specification](spec.md) · [Research](research.md) ·
[Stored data](data-model.md) · [Contract](contracts/retry-after-interruption.md) ·
[Acceptance guide](quickstart.md).

## Summary

A request that changes something stores its answer on its receipt in a separate transaction
after the change. A stop between the two leaves the receipt `processing`, and every retry with
the same key answers `409 idempotency-in-progress` ([#469](https://github.com/opsmill/infrahub-sync/issues/469)).

The plan closes the gap with three rules that apply in the same way to every request:

1. **The answer is stored in the transaction of the change** (research R2). A store write takes
   an optional `ReceiptAnswer`, checks the claim at the start of its transaction and stores the
   answer and the acceptance events at the end.
2. **An old claim can be claimed again** (R3). `claim_mutation` also claims a `processing`
   receipt older than 15 minutes and returns the claim time. The claim time is the fence: a late
   commit with an older claim time fails and rolls back.
3. **Every failure releases the receipt** (R4), which is safe once rules 1 and 2 hold.

Schedules store their answer with the change and refresh it once after the match with Prefect
(R5). Run start and run actions already rerun safely and only get tests (R1). Run cancel is
covered by rule 2 (R6).

## Technical context

- Python 3.11–3.13 (service profile); the product store on SQLite and PostgreSQL.
- Code: `infrahub_sync/product_store/store.py` (the record store, the protocol and the redacting
  projection), `infrahub_sync/service/adapter_removal.py`, `adapter_actions.py`,
  `adapter_access_actions.py`, `credential_actions.py`, `config_routes.py`, `configs.py`,
  `schedules.py`, `service.py`.
- Tests: `tests/product_store/` and `tests/service/`. A stop is simulated by raising a test-only
  `ProcessStop(BaseException)` (not an `Exception`, so no `except Exception` releases the
  receipt; not `KeyboardInterrupt`, which stops pytest). The stop points are in
  [quickstart.md](quickstart.md).
- No new dependency, no migration, no new setting, no API change.

## Constitution check

| Principle | Before design | After design |
| --- | --- | --- |
| I, deliberate writes | No change to what needs a human act. | Unchanged. A reclaimed request is the operator's own retry with the same key and content. |
| II, retry safety | The issue is a breach of "operations that can be retried without compounding their effect". | Rules 1–3 make every listed request retryable with one effect (FR-004); the fence prevents two attempts from both saving. |
| IV, typed contracts | `claim_mutation` returns a `bool`. | It returns the claim time or `None`; `ReceiptAnswer` is a typed, frozen model. The protocol, the record store and the projection change together. |
| V, tests | Tests first for each request. | One interrupted-request test per request (FR-011), on SQLite, and the fence on PostgreSQL where available. |
| VI, secrets | Stored answers are redacted in `complete_mutation`. | The same redaction applies to `ReceiptAnswer` in the projection (FR-010). |
| VII, simplicity | One explicit parameter, not an ambient transaction (R2). | No new column or setting (R3). |

Gate: passes.

## Project structure and delivery

Each step starts with tests that fail, ends with `uv run invoke format`, its own tests and one
commit with explicit paths. Commits end with `Co-Authored-By: Claude Opus 5.5
<noreply@anthropic.com>` and carry no `Claude-Session` trailer. Nothing is pushed and no pull
request is opened without the user asking.

0. **Merge** the head of `feat/adapter-runtime-and-browser-session` into this branch (it has
   moved past `82cd69d55`). Merge, not rebase, so that no push needs force.
1. **Store: claim time, reclaim and fence.** `claim_mutation` returns the claim time, claims
   `reserved` or a `processing` receipt older than the reclaim age (store parameter, default 15
   minutes), and logs `mutation receipt reclaimed` for a reclaim. The claim time is written with
   `isoformat(timespec="microseconds")` in UTC. `release_mutation` takes the claim time and
   releases only that claim. Add `ReceiptAnswer` to `product_store/models.py` and a record-store
   helper that, in a caller's open transaction, locks the receipt row and checks `processing`
   with the claim time (start), raising `ReceiptClaimLostError` otherwise, then writes `accepted`
   with the answer and events (end). The projection redacts it. Update every caller of
   `claim_mutation` and `release_mutation` for the new signatures, with no behaviour change yet.
   Each service maps `ReceiptClaimLostError` to `409 idempotency-in-progress` with the
   `mutation_id`.
2. **Adapter removal.** `remove_adapter_version` takes `answer: ReceiptAnswer | None`.
   `AdapterRemoval.remove` passes it and no longer calls `complete_mutation`. Release on every
   error.
3. **Adapter install.** `install_adapter_version` takes the answer; the body is
   `install_result(action)`.
4. **Adapter sources.** `create_adapter_source`, `set_adapter_source_token`,
   `delete_adapter_source` take the answer; `_mutate` passes it.
5. **Credentials.** `create_stored_credential`, `change_stored_credential_value`,
   `set_stored_credential_description`, `delete_stored_credential` take the answer; `_mutate`
   passes it.
6. **Configurations.** `create_configuration` and `add_configuration_version` take the answer
   and the accepted `config_event`; `configs.py` passes them through; `config_routes.mutate`
   releases the receipt on every error, including the `503` cases (R4).
7. **Schedules.** `create_schedule` and `update_schedule` take the answer and the accepted
   event; after the match, a new projection method replaces the body of the `accepted` receipt
   (R5).
8. **Run cancel, run start and run actions.** Tests only: a stop after the claim and before the
   intent write is reclaimed; a stop after the intent is completed by the deadline; run start
   and run actions rerun with the same Prefect key; a stuck receipt does not block another
   request on the run (R6, R7).
9. **Remove the dead path.** `complete_mutation` keeps only the callers that still need it (run
   submission and the cancel refusal); remove any parameter no caller passes.
10. **Documentation and changelog.** The knowledge page that describes receipts
    (`docs/docs/development/knowledge/`, found by searching for `idempotency-in-progress`)
    describes the three rules. The user documentation of `idempotency-in-progress` says that a
    request interrupted by a stop can be sent again with the same key after 15 minutes. One news
    fragment `changelog/469.fixed.md`.
11. **Gates.** `invoke format`, `invoke lint`, `ruff check .`, `invoke tests.tests-unit`,
    `invoke tests.check-310`, and the acceptance guide.

## Risks

- **The PR #463 branch moves.** Steps 2–7 touch files that PR #463 and the session building
  spec 031 T281 (branch `031-t281-load-destination-adapter`) also change: that session changes
  `install_adapter_version` as little as it can and may add a migration to `run_adapter_uses`.
  Merge it in before step 1, before step 3 and before the pull request, and agree the merge order
  with that session. Another session is dropping Python 3.10 on that branch and replacing
  `timezone.utc` with `UTC` across about 200 files; new code follows the form the merged branch
  uses, and `invoke tests.check-310` runs only if it still exists.
- **A reclaimed live install.** A live install longer than 15 minutes is reclaimed; the fence
  rolls back its late commit, and the first attempt answers `409 idempotency-in-progress`. The
  fetch limit (600 seconds) makes this unlikely; whether the library checks share that limit is
  measured in T018.
- **Requests with no store write** (`adapters install --check`, a schedule already in the target
  state) keep `complete_mutation`, checked against the claim time (research R2).
- **Lexical comparison of times.** The claim time is stored as an ISO 8601 text in UTC with the
  same offset everywhere, so the age comparison in SQL compares text. Step 1 tests it on both
  databases.
