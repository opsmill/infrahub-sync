# Acceptance guide

All checks run offline, in the full development profile:

```bash
uv sync --extra dev --extra prefect --extra service
```

## 1. The interrupted-request tests (FR-011, SC-001, SC-002)

```bash
uv run pytest tests/service -k "interrupted" -q
```

Expected: one test per request of [the contract](contracts/retry-after-interruption.md), for
each of these cases, all passing on SQLite:

A test simulates a stop by raising a test-only `ProcessStop(BaseException)` from a patched call.
It is not an `Exception`, so no `except Exception` releases the receipt, as with a real stop.
`KeyboardInterrupt` is not used, because pytest treats it as a user interrupt and stops the
session.

- **Stop after the commit, before the HTTP answer.** The retry with the same key returns the
  stored answer, the same as an uninterrupted request. The test counts one change and one
  acceptance event.
- **Stop inside the transaction, after the change.** The change rolls back and the receipt stays
  `processing`. Once the claim is older than the reclaim age (a short age in the test), the retry
  runs the request as a first attempt.
- **Stop after the claim, before the change.** Same result as the previous case.
- **Late commit after a reclaim.** A first attempt is reclaimed, then reaches its transaction.
  Its commit fails with `ReceiptClaimLostError`, it answers `409 idempotency-in-progress`, its
  release leaves the second attempt's claim in place, and the test counts one change.

## 2. The live request keeps its protection (FR-006, SC-003)

```bash
uv run pytest tests/service -k "in_progress" -q
```

Expected: a second request with the same key during a running request answers
`409 idempotency-in-progress`, including an adapter install whose fetch is held for longer than
any other test's reclaim age.

## 3. Existing replay behaviour is unchanged (SC-004)

```bash
uv run invoke tests.tests-unit
```

Expected: all pass. No existing test of replay, `idempotency-conflict` or
`idempotency-in-progress` changes its expected result.

## 4. PostgreSQL

The store tests that run on PostgreSQL when `PRODUCT_STORE_TEST_POSTGRESQL_DSN` is set (see
`tests/product_store/postgresql_isolation.py`) cover the row lock of the fence. Run them where a PostgreSQL server is available; record the result in the
implementation report if it cannot run.

## 5. Gates

```bash
uv run invoke format
uv run invoke lint
uv run ruff check .
uv run invoke tests.check-310
```
