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

- The process stops after the change and before the answer, which the test simulates by
  raising an error that is not an `Exception` (such as `KeyboardInterrupt`) at that point. The
  retry with the same key returns the answer of an uninterrupted request. The test counts one
  change and one acceptance event.
- The process stops after the claim and before the change. Once the claim is older than the
  reclaim age (a short age in the test), the retry runs the request as a first attempt.
- A live first attempt is reclaimed and then reaches its transaction. Its commit fails, and the
  test counts one change (the fence of research R3).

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
