# Acceptance guide: The Sync API sets up its own deployment

**Specification**: [spec.md](spec.md) | **Contracts**: [start sequence](contracts/start-sequence.md),
[bootstrap command](contracts/bootstrap-command.md)

The commands are for the implementation. None of them was run for this plan, because the code does not exist
yet. The names of new test files come from the [plan](plan.md#tests-for-each-requirement).

## Prerequisites

- The dependencies: `uv sync --extra dev --extra prefect --extra service`.
- For part 2, a disposable PostgreSQL server, as described in
  [testing tiers](../../guidelines/testing-tiers.md).
- For part 3, Docker, and an image of this commit:
  `docker build -f development/Dockerfile -t infrahub-sync:compose-test .`

## 1. Offline checks

```bash
uv run --no-sync pytest -q tests/service/test_setup_at_start.py tests/service/test_compose_bootstrap.py \
  tests/service/test_start_check.py tests/service/test_serve.py tests/service/test_schedule_prefect.py
uv run --no-sync ruff check .
```

Expected: all tests pass. They cover the comparison of the record, the table of errors, the hash in another
process, the deadlines, and a start that matches and sends no request to the object store.

## 2. Lock and record on PostgreSQL

```bash
PRODUCT_STORE_TEST_POSTGRESQL_DSN=... APPLY_GUARD_TEST_POSTGRESQL_DSN=... \
  uv run --no-sync invoke tests.tests-product-store-postgresql
```

Expected: two setups that start together give one setup; a holder whose session ends writes no record; a
database made by 3.0.0a8 is accepted.

## 3. The deployment with the real image

```bash
INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync VERSION=compose-test \
  uv run --no-sync pytest -m compose tests/compose
```

| Scenario | Expected result | Criterion |
|---|---|---|
| `docker compose up -d --wait` on empty volumes | Returns 0. The worker runs. `docker compose ps --all` lists no `sync-bootstrap`. | SC-001 |
| `prefect-server` and `object-store` stopped, then `sync-api` restarted | Healthy. The log of this start holds no line of a setup step. | SC-002 |
| Two one-off containers of `sync-api` started together on an empty deployment | Both answer `/api/version`. The two logs together hold one `bootstrap recorded for` line. | SC-003 |
| `sync-api` started 20 s before PostgreSQL, Prefect and an object store with another host name | Healthy, with the same container start time and a restart count of 0. | SC-004 |
| A wrong key for an external object store | `up` fails, and the log of `sync-api` holds `refused: object-store-access-refused` within 15 s after the start of the process. | SC-005 |
| An earlier version in the record, and a schedule due in the next minute | The Prefect schedule exists, and the start has its flow run. | SC-006 |

SC-001 asks for 10 runs and SC-003 for 20. Before the merge, repeat only those tests:

```bash
for run in $(seq 1 20); do
  INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync VERSION=compose-test \
    uv run --no-sync pytest -q -m compose tests/compose/test_setup_in_compose.py -k "two_processes" || break
done
```

After the merge, the nightly workflow repeats the whole suite on fresh runners with its input
`compose_repeat` (1 to 20). Record the results under `dev/specs/041-remove-sync-bootstrap/measurements/`.

## 4. Repair by an operator

On a running deployment, delete the Prefect deployment `infrahub-sync-service/run` in the Prefect interface,
then run the command of [the bootstrap command](contracts/bootstrap-command.md).

Expected: exit status 0, the Prefect deployment exists again, and the Sync API and the worker did not restart.
