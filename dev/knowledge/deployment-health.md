---
title: "Deployment health"
---

## Deployment health

`GET /api/health` reports whether a Sync deployment can serve: the four components the Sync API
depends on, the workers of the work pool, and the check `adapters`. A monitoring tool or a
load balancer reads it without signing in. The worker container has a health check of its own,
which shows only that the worker's process runs.
[ADR 0055](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0055-the-health-endpoint-replaces-status.md)
records why this endpoint replaces `GET /api/status`. This page describes how the answer is built.

The code is in `infrahub_sync/service/health.py`, `infrahub_sync/service/worker_alive.py`,
`worker_is_live` in `infrahub_sync/service/orchestration.py` and the route in
`infrahub_sync/service/app.py`.

### The answer

- The answer has `status` (`healthy` or `unhealthy`), `dependencies`, `workers`, `timestamp`
  (the start of the round) and `adapters`.
- The status code is `200` when the status is `healthy`, and `503` otherwise. A `503` carries
  the unhealthy report, or the error envelope `service-unavailable` when the Sync API has no
  health checker.
- Every answer has `Cache-Control: no-store`. `HEAD /api/health` gives the same status code and
  headers without a body, and is left out of the OpenAPI document.
- The check `adapters` names the adapters, their versions and the cause codes only for a
  signed-in caller. Any other caller gets its status and its counts. The check never changes the
  status or the status code.

### The overall status

The status is `healthy` only when all of these hold:

- every component is `up`
- the work pool was read (the worker state is `known`)
- at least `INFRAHUB_SYNC_HEALTH_MIN_WORKERS` workers are live (a whole number from 1, default 1)

`expected_health_status` in `infrahub_sync/client/models.py` holds this rule. The Sync API
builds its report with it, and the client refuses a report that breaks it.

### The four component checks

| Name | Check |
|------|-------|
| `database` | Opens a connection to the product database, runs `SELECT 1` and closes it. It passes no server setting, because an `options` keyword would replace the `options` of the database URL, and a connection pooler such as PgBouncer refuses it. |
| `object_store` | Calls `head_bucket` on the configured bucket, with a client built from the product store's S3 settings, timeouts equal to the time limit and no retries. |
| `task_manager` | `GET {PREFECT_API_URL}/health` with a plain HTTP client, because the Prefect client retries a `503` before it returns. |
| `task_manager_db` | `GET {PREFECT_API_URL}/ready`, which Prefect answers with `503` when its database is not available. |

### Rounds and the time limit

- One round runs the four checks, the read of the work pool and the check `adapters` at the
  same time. Each runs under `asyncio.wait_for` with the time limit
  `INFRAHUB_SYNC_HEALTH_CHECK_TIMEOUT` (whole seconds from 1 to 60, default 3).
- `HealthChecker` reuses the report of a round for one second after the round ended, and a
  caller that waited for the round's lock receives that report. So a monitoring tool that polls
  often does not add load on the components.
- The time limit cannot stop a blocking call on a thread. The object store check and the check
  `adapters` each run their call on a thread of their own. While the call that an earlier round
  started has not returned, the check starts no other call: the object store check reports
  `timeout` at once, and the check `adapters` reports `unknown`. A component that does not
  answer therefore holds at most one thread.
- A failure of any type is caught at the boundary of one check. The component becomes `down`,
  the workers `unknown`, or the check `adapters` `unknown`; the answer is never replaced with the
  error envelope.

### Error categories

A component that is `down` has one of the seven error categories of Infrahub's health endpoint:
`timeout`, `connection_refused`, `connection_closed`, `name_resolution_failed`, `unavailable`,
`unknown_error`, or `none` for a component that is `up`.

`classify_error` searches the exception and the errors it wraps (the members of an exception
group, the error a botocore `EndpointConnectionError` holds, `__cause__` and `__context__`),
depth first, and returns the first category it finds:

- Timeouts of asyncio, httpx and botocore, and psycopg `ConnectionTimeout`, give `timeout`.
- `socket.gaierror` gives `name_resolution_failed`.
- `ConnectionRefusedError` gives `connection_refused`.
- A reset, aborted or closed connection (including `httpx.RemoteProtocolError` and botocore
  `ConnectionClosedError`) gives `connection_closed`.
- A Prefect answer that is not `2xx` and a botocore `ClientError` give `unavailable`.
- psycopg 3.3.6 puts no `OSError` in the chain, so a psycopg `OperationalError` is classified by
  fixed markers in its message text (for example `could not translate host name` or
  `Connection refused`). Any other psycopg error, such as a refused login or a missing database,
  gives `unavailable`. The Sync image runs with the C locale, so libpq messages are in English,
  and a unit test pins each marker with the recorded text.
- Anything else gives `unknown_error`.

The text of an error is read only to choose a category. It is never logged, returned or raised
again, because a client error can quote a host name, an address or a connection string. A
failed check logs the component, the category and the error class name only. See the
[secret-redaction guideline](../guidelines/secret-redaction.md).

### Workers and the shared liveness rule

`worker_is_live(worker, now)` in `infrahub_sync/service/orchestration.py` is the one rule that
says whether a worker is live: its Prefect status is `online` and its last heartbeat is within
`max(3 × heartbeat interval, 30)` seconds. A worker with no heartbeat or no positive interval is
not live, and a heartbeat later than `now` counts as zero seconds old. Three readers use it:

- the health report (`workers_health`)
- the liveness reconciler, to decide whether the worker that claimed a write is still fresh
  (`_owner_is_fresh` in `infrahub_sync/service/liveness.py`)
- the automatic resume, which submits a check or a resume only when a live worker exists
  (`live_workers` in the same module)

The worker section of the report comes from one read of the work pool (`pool_status`):

- When the read fails, times out, or returns a snapshot without worker detail, the state is
  `unknown` and no worker is listed. One malformed Prefect record makes the whole snapshot
  unavailable. Skipping that record would let the liveness reconciler mark a running apply
  `interrupted` when the malformed record is the one of its claiming worker.
- Otherwise the state is `known`, with `live_workers`, `queue_depth` and the workers whose last
  heartbeat is within 24 hours, newest first and then by name. Each is `live` or `stale`.
- A worker name that is not `infrahub-sync-service-<UUID>`, the name the Sync worker entrypoint
  registers, is shown as `other`. So the answer never holds a name chosen elsewhere, such as an
  account identifier, and the account-name step of the answer never reads the database for it.
  A PostgreSQL outage therefore still returns the health report.

### The worker container's health check

The worker writes `<epoch seconds> <interval seconds>` to `$TMPDIR/infrahub-sync-worker-alive`
(`/tmp` when `TMPDIR` is unset or empty) on an asyncio timer of its own, through a temporary
file so a reader never sees a partial line. The timer calls no other service, so the file shows
only that the process and its event loop run. A stopped process, or an event loop blocked by
synchronous code, stops the writes; an outage of PostgreSQL or Prefect does not.

The worker removes the file when its process starts, before its bootstrap check. Otherwise a
file left by the previous process would pass the health check after a container restart, until
it grew too old.

The `sync-worker` health check of both Compose files runs `WORKER_HEALTHCHECK_COMMAND` with
`python -I -c`. The command imports only the standard library, so it does not import the Sync
package every ten seconds. It exits `0` when the file was written within
`max(3 × interval, 30)` seconds, the same bound as `worker_is_live`, and otherwise prints one
line that names the reason, without the path.

<!-- Extracted from dev/specs/archive/029-api-health on 2026-12-15 -->
