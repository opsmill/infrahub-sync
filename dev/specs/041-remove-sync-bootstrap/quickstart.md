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
  tests/service/test_start_check.py tests/service/test_serve.py tests/service/test_serve_required_settings.py \
  tests/service/test_schedule_prefect.py tests/service/test_schedule_bootstrap.py
uv run --no-sync ruff check .
```

Expected: all tests pass. They cover the comparison of the record, each failure family, the hash in another
process, the time limit of each call, the order of the setup steps, a start that matches and sends no request to the
object store, and a schedule match that is repeated until it succeeds.

## 2. Lock and record on PostgreSQL

```bash
PRODUCT_STORE_TEST_POSTGRESQL_DSN=... APPLY_GUARD_TEST_POSTGRESQL_DSN=... \
  uv run --no-sync invoke tests.tests-product-store-postgresql
```

Expected: two setups that start together give one setup; a process that waited for the lock without getting it reads the
record once more; a holder whose session ends writes no record; a database made by 3.0.0a8 is accepted.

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
| PostgreSQL, Prefect or an object store with another host name is stopped, and a one-off container of `sync-api` starts | A status other than 0, the failure family of that service, and no record. After the service answers, the next start is healthy. | SC-004 |
| A wrong key for an external object store | `up` fails, and the log of `sync-api` holds `refused: object-store-access-refused` within 15 s after the start of the process. | SC-005 |
| An earlier version in the record, and 10 stored schedules, one of them due in the next minute. Five Prefect schedules were deleted before the start, but not the one that is due. | The 10 Prefect schedules exist within 30 s after `sync-api` is healthy, and the start has its flow run. | SC-006 |
| A later version in the record, then the bootstrap command, then `up` | The first start is refused. After the command, `sync-api` is healthy. | User Story 4 |
| Another bucket in `.env`, then `docker compose up -d --wait` | The bucket exists, the log of `sync-api` holds one new `bootstrap recorded for` line, and `sync-api` is healthy. | User Story 3 |

SC-001 asks for 10 runs and SC-003 for 20. Before the merge, repeat only their tests. For
SC-003:

```bash
for run in $(seq 1 20); do
  INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync VERSION=compose-test \
    uv run --no-sync pytest -q -m compose tests/compose/test_setup_in_compose.py -k "two_processes" || break
done
```

After the merge, the nightly workflow repeats the whole suite on fresh runners with its input
`compose_repeat` (1 to 20). Record the results under `dev/specs/041-remove-sync-bootstrap/measurements/`.

## 4. Repair after the loss of the Prefect database

On a deployment with stored schedules, delete the Prefect database and create it again, start `prefect-server`, then run
`docker compose up -d --wait`. The command returns 0 and creates nothing again. Check the two signs of the loss:

- the worker process ends once, Docker starts it again, and the log of `sync-worker` repeats
  `Work pool '<name>' not found!`;
- `GET /api/health` answers `unhealthy`, with `workers` in the state `unknown`.

Restart `sync-api`: its log holds one warning that names the bootstrap command. Then run the command of
[the bootstrap command](contracts/bootstrap-command.md).

Expected: exit status 0; the Prefect deployment `infrahub-sync-service/run` exists again, with one Prefect schedule for
each stored schedule; the Sync API and the worker do not restart while the command runs; the health report lists a live
worker again.

## 5. Duration of the setup, before the merge

Follow [the gate of the plan](plan.md#gate-before-the-merge): one first install, and one upgrade with stored schedules,
with the real image.

Expected: both start sequences complete. The duration of each step is information. Compare it with the limit of its calls in
[research R5](research.md#r5-the-time-limits-of-the-start).
