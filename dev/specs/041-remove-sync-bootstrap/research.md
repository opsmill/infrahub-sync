# Research: The Sync API sets up its own deployment, without the `sync-bootstrap` container

**Specification**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-12-29

The measurements below were made on 2026-12-29 with the versions that `uv.lock` names: Prefect 3.8.6, boto3
and botocore 1.43.118, psycopg 3.3.6 with libpq 18.0.6, httpx 0.28.1. The client measurements ran on Python
3.11 on macOS. The name resolution and import measurements ran in throw-away containers of the image
`registry.opsmill.io/opsmill/infrahub-sync:3.0.0a8` (Python 3.13, Debian 12, glibc 2.36). The PostgreSQL
measurements used a throw-away `postgres:16-alpine` container. No Infrahub Sync stack was started or
stopped.

## R1. Where the setup runs, and how the start calls it

**Decision**: `serve.main()` passes a start check to `build_process_service(start_check=...)`, which passes
it to `build_service` and `build_app`. The start check runs the setup function of `bootstrap.py`.
`build_process_service` without the argument, which `uvicorn --factory` calls, keeps
`check_bootstrap_record`.

`build_process_service` also calls `validate_settings()` and `process_adapter_settings()`, next to
`credential_settings()`, before it builds anything. It raises their errors as one new class,
`ServiceSettingsError`, and `main()` catches that class.

**Rationale**:

- `build_app` calls `start_check(work_pool)` after it validated the CA directory, the health settings, the
  account settings, the encryption key and the idle period, and before it builds the projection
  (`infrahub_sync/service/serve.py`, line 242).
- The two other functions run later, in `create_app` (`infrahub_sync/service/app.py`, lines 669 and 670). They
  read the setting of automatic resume, the limits of adapter files, the package index settings and the
  `.netrc` file. Without the earlier call, a refused value would stop the process after the setup had applied
  the deployment and recorded the new version. `main()` catches neither error today.
- The two functions raise a plain `ValueError` in some cases. `main()` does not catch `ValueError`, because another
  part of the start could raise one with a text that holds a value of a setting.
- `uvicorn.run` is called after `build_process_service` returned, so no HTTP request is answered during the
  setup (FR-006), and `asyncio.run` is valid because no event loop runs.
- `serve.main()` also needs an `except BootstrapError` clause that logs `refused: <failure family>` and exits
  with status 1.
- The INFO lines of the setup are printed by the Sync API without a change: `install_custom_ca_bundle`, the
  first call of `build_app`, calls `configure_service_logging`.

**Alternatives considered**: a call in `main()` before `build_process_service`. Rejected, because the setup
would then write before the settings of the Sync API are validated.

## R2. The read-only start check of the worker and of `dev.api` ignores the setup hash

**Decision**: `check_bootstrap_record` compares the Sync version and the work pool only, as today (FR-016).

**Rationale**: `dev.api` runs on the host. It reaches the object store and Prefect at other addresses than the
container in which `dev.deps` ran the setup, so its hash would always differ. The worker reads its own copy of
the settings, and FR-016 limits its check.

## R3. The lock, and the session that holds it

**Decision**: the process uses one PostgreSQL session for the first read of the record, the lock, the second
read, and the write of the record and the hash. It takes
`pg_advisory_lock(hashtextextended('infrahub_sync.service.setup.' || current_schema(), 0))` with
`lock_timeout`, and releases the lock by closing the session.

The connection is built with `PsycopgConnectionFactory` of `service/storage.py`, around `psycopg.connect` with a
connect timeout. The key has the form that the schema lock of `product_store/store.py` already uses, so one
lock exists for each schema of each database.

**Rationale**:

- `PsycopgConnectionFactory` removes the driver text and keeps the SQLSTATE
  (`ProductStoreProviderError.sqlstate`), which separates a lock timeout (`55P03`) from a lost session.
  `connect_guard_session` of `service/apply_guard.py` returns a plain psycopg connection, and `ApplyGuard` adds
  messages about a configuration write guard, a deadline of its own and a label with a run ID. Neither
  builder sets a connect timeout, so the setup passes its own `connect`.
- A lock taken with `pg_advisory_lock` stays held after a commit and after a rollback of the session.
  Measured: one granted lock remained after `commit()` and `rollback()`.
- Measured: a second session with `lock_timeout` of 1.5 s failed after 1.50 s with SQLSTATE `55P03`, and after
  `rollback()` the same session read the bootstrap record.

**What happens when the session is lost during the setup**: PostgreSQL releases the lock, and another process
can start its own setup. The first process cannot undo what it wrote. Three rules follow:

1. Before each step, the process runs one statement on the lock session. When it fails, the setup ends with
   the failure family `setup-lock-not-held`. Measured: after the server ended the session, the next statement
   failed at once with SQLSTATE `57P01`.
2. The record and the hash are written on the lock session itself. A process that lost its session cannot write
   them, so a record always comes from a process that still held the lock.
3. Every step can be repeated, and the start that follows runs the whole setup again.

A process whose host loses power does not close its session, and PostgreSQL keeps the lock until it detects the
loss. The lock session sets `tcp_keepalives_idle` to 10 s, `tcp_keepalives_interval` to 5 s and
`tcp_keepalives_count` to 3 with `set_config`, so PostgreSQL ends it after about 25 s. PostgreSQL 16 accepted the
three settings; the 25 s were calculated, not measured.

`python -m infrahub_sync.service.deploy` and the bootstrap of 3.0.0a8 apply the deployment and take no lock. The
setup cannot order them.

**Alternatives considered**:

- `pg_advisory_xact_lock`, as for the schema. Rejected: the transaction would stay open during the requests to
  the object store and to Prefect.
- `ProductProjection.write_bootstrap_record` on a connection of its own, as today. Rejected: a process that lost
  the lock could still write the record. The method is removed, and one module function that takes a
  connection replaces it, next to `read_bootstrap_record`.

## R4. A timer ends the process, because no client limits name resolution or a slow server

**Decision**: a daemon `threading.Timer` runs during each phase that has a limit in R5. When it expires, it logs
one line with the name of the running step and the limit in seconds, then `refused: <failure family of the
step>`, and calls `os._exit(1)`.

**Rationale**: the lock must be held for less time than another process waits for it (FR-008), whatever a
service does. Two cases escape the limits of the clients:

- **Name resolution.** With a DNS server that never answers, `getaddrinfo`, `psycopg.connect` with a connect
  timeout, and `httpx` with a timeout inside `asyncio.wait_for` each took 10.0 s, and 20 s with the three search
  domains and `ndots:5` of Kubernetes. An exception or a signal handler of Python cannot interrupt the resolver.
  A timer that calls `os._exit(1)` ended the process at its limit of 4.0 s, because `getaddrinfo` releases the
  interpreter lock.
- **Prefect.** The Prefect client has a request timeout of 60 s and up to 5 retries, so it can retry for minutes
  against a server that accepts connections and never answers.

The timer needs no further limit around the Prefect steps, and `deploy.py` does not change.

**What the timer leaves behind**:

- PostgreSQL frees the lock when the process ends. Measured with a process that held an advisory lock and was
  ended by such a timer after 1.0 s: the line was written, the exit status was 1, and a second session got the
  lock after 1.01 s.
- The empty object of the create-only check can stay in the bucket. A setup that is stopped today can leave it
  too.

**Alternatives considered**:

- `RES_OPTIONS="timeout:2 attempts:1"` in the environment of the process. Rejected: it changes name resolution for
  the clients that serve runs, and does not limit Prefect.
- `asyncio.wait_for` around each Prefect step. Rejected: `asyncio.run` waits for the thread that resolves a
  name, so the timer is needed in any case.

## R5. The time limits of the start

**Decision**: the limits of the calls are:

| Call | Limit | Mechanism, checked against the installed version |
|---|---|---|
| Object store request | 3 s to connect, 5 s to read, 3 attempts | `arguments["config"].merge(Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 3}))` on a client that only the setup uses |
| PostgreSQL connection | 5 s for each address | `psycopg.connect(dsn, connect_timeout=5, tcp_user_timeout=10000)`. A server that never answers gave `ConnectionTimeout` after the limit (measured with 3 s). |
| Wait for the lock | 35 s | `set_config('lock_timeout', ...)`. For this statement alone, `statement_timeout` is 40 s, because the lower of the two limits ends the wait. |
| PostgreSQL statement of the setup, the schema step included | 10 s | `set_config('statement_timeout', ...)` after the connection. The `options` keyword is not used, because it replaces the `options` of the connection string (`service/health.py`, `database_check`). |
| Prefect request, name resolution | None of its own | The timer (R4) |

Three attempts, and not one: today the client makes 5. With one attempt, a single answer 503 of an external object
store would end the start, `docker compose up -d --wait` could return 1, and the worker could stay `Created`. Three
attempts add no wait for a store that stays unavailable beyond the limit of the setup.

Measured for one object store request with three attempts:

- a refused port: 2.0 s;
- a store that never answers: 16.0 s;
- a store that always answers 503: 2.0 s, after 3 requests;
- a store that answers 403: at once, after 1 request, so a refused key is reported without a retry.

The limits of the parts of a start are:

| Part of a start that runs the setup | Limit | What enforces it |
|---|---|---|
| Python start, imports, settings | 10 s allowed | Nothing. Measured: 0.93 s for the imports of `serve.py` and `bootstrap.py` in the 3.0.0a8 image with one CPU. |
| Before the lock: connection, first read, settings of the setup, check of the database | 20 s | The timer |
| The lock: the wait, and the last read when the wait ended without the lock | 40 s, of which 35 s for the wait | `lock_timeout`, and the timer |
| The setup: from the moment when the lock is obtained to the end of the transaction that writes the record | 30 s | The timer |
| Product store, accounts, health checker, uvicorn | 5 s allowed | Nothing. Measured: 0.05 s to open an existing product database. |

**Arithmetic**:

- Time that the lock is held, compared with the time that another process waits for it: 30 s < 35 s. The 30 s start
  when the statement that takes the lock returns, so they include the second read of the record.
- Longest start: 10 + 20 + 40 + 30 + 5 = 105 s.
- Budget of the Compose health check: 20 + 30 x 5 = 170 s. The margin is 65 s.

**What the arithmetic does not cover**:

- The parts marked "allowed" are not enforced. After the setup, the start uses the clients that serve requests,
  whose settings do not change. When PostgreSQL stops answering between the setup and the first request, the
  start can be longer (FR-010).
- When the host of the process that holds the lock loses power, PostgreSQL frees the lock about 25 s later (R3).
  Another process can then end with `setup-lock-not-held` and start again.
- When three processes start together and the first setup fails late, the third can wait for longer than one setup. It
  then ends with `setup-lock-not-held` and starts again. After a setup that succeeded, the second process releases
  the lock at once, because the record matches.

Measured duration of the steps, on a private Prefect server with its database on PostgreSQL:

- creation of the work pool: 0.05 s;
- creation of the deployment: 0.10 s, and 2.88 s for an apply on a deployment with 200 schedules;
- request to create the scheduled runs of 200 schedules: 1.98 s;
- product schema on an empty database: 0.47 s.

**A setup that needs more time cannot complete**, also with the bootstrap command, because its limits are the
same. The step that can grow is the schema step: it runs in one transaction and can create indexes on tables
that hold data. Its duration on a large product database was not measured. The margin of 65 s allows higher
limits. Pull request 1 measures the duration with the real image before it is merged ([plan](plan.md)).

## R6. The failure family of each error

**Decision**: every error ends the start, and no error is tried again by the setup, apart from the three attempts of
one object store request. The families are those of today, with one addition, `setup-lock-not-held`. The list is in
[contracts/start-sequence.md](contracts/start-sequence.md#failure-families).

**Rationale**:

- In Compose, `depends_on` orders the start, so a service that does not answer is a fault that the operator has to
  view. Elsewhere, the restart policy starts the process again (D-2 of the specification).
- The functions of today already give each error its family (`_refusal`, `converge_bucket`, `converge_work_pool`,
  `_converge`), so the setup needs no table that separates a slow service from a wrong setting.
- PostgreSQL gave `OperationalError` with no SQLSTATE for a wrong password, a missing role, a missing database and
  a refused port, so these four have one family, `product-store-unavailable`.
- `GET /ready` of Prefect is not requested. The work pool step is the first request to Prefect, and reports a
  server that does not answer as `work-pool-unavailable`. Measured: a refused port took about 1.5 s.

**Product database of an earlier build**: today the schema step finds it, after the Prefect writes. FR-011 asks for a
refusal at once, so the start runs the two read-only checks of `_RelationalRunStore._initialize` (missing or
removed columns, duplicate configuration names) before it takes the lock. They become module functions that take a
cursor and the dialect, and `_initialize` calls the same functions.

**Alternatives considered**: a wait of up to 60 s for the services inside the process. Rejected: Compose operators do
not need it, it needs a second table that decides which errors to wait for, and it delays the report of a wrong
database password.

## R7. Scheduled runs after an apply

**Decision**: the setup calls `create_scheduled_runs` directly after the apply. A failure of this request is logged and
does not end the setup, because Prefect then creates the runs itself.

**Measured** on a private Prefect server with its database on PostgreSQL, with 200 schedules: an apply changed the
number of scheduled flow runs from 600 to 0.

**Measured** on a private Prefect server with its database on SQLite, with three schedules `* * * * *` and 183
scheduled flow runs:

- The three schedules were still there after each of six applies.
- After four of the six applies, the first read found no scheduled flow run. 183 existed again after 0.7 s, 0.9 s,
  1.8 s and 4.3 s, without any request from Infrahub Sync.
- After the two other applies, the first read found 3 scheduled flow runs. Whether the apply left them, or Prefect
  had already created them, was not checked.

The time was not measured on PostgreSQL for this plan.
[The research of spec 021](../archive/021-scheduled-runs/research.md) observed it on the development stack, whose
Prefect server uses PostgreSQL: the flow runs existed 0.7 s after an apply. It also gives the reason: an apply
changes the `updated` time of the deployment, and a loop of the Prefect scheduler that runs every 5 s then creates the
flow runs again, from the current time on.

**What remains**: a start that falls due between the apply and the request is still missed.

## R8. The schedule match runs in the background until it succeeds

**Decision**: the lifespan of the application starts one task that calls `ScheduleService.start()` and calls it again
60 s after each attempt that failed. The task ends at the first success. The start does not wait for it, and the
lifespan cancels it when the application stops.

**Where the loop lives**: a task of its own in `app.py`, next to `_adapter_start_loop`, which does the same for adapter
installs. The liveness loop cannot carry it: that loop runs its steps one after the other, and a match that creates
200 schedules took 132.5 s (0.66 s each), during which no run would be reconciled. The liveness loop also does not
exist when the application has no reconciler.

**What triggers the repeat**: `ScheduleService.start()` returns the failure of its attempt, or nothing.

- It includes the step that stops the schedules whose owner is disabled or deleted, so this step runs before each
  match. When it fails, the match is skipped and the attempt counts as failed.
- `prefect_synced` is not used, because it stays true when the first read of the match fails.
- An unexpected error is logged with its class and counts as a failed attempt, as in `_adapter_start_loop`.

**Log level**: an attempt logs its failure as a warning only when the failure differs from the one of the attempt
before. A repeated failure is logged at debug level. One INFO line reports the success after a failure.

**A missing Prefect deployment is told apart from a Prefect that does not answer.** Measured: without a deployment,
`read_schedules` raised `OrchestrationUnavailableError` with the class name `ObjectNotFound`. The class name alone is
not enough, because a schedule that no longer exists gives the same one. Every schedule call reads the deployment
through `_deployment_id` (`service/orchestration.py`, line 548), so this function raises a subclass,
`DeploymentMissingError`, when Prefect answers 404. The handlers around its callers do not catch it, because it is in none of the classes of
`_SCHEDULE_CALL_ERRORS`. `_match` returns this failure under its own name, and the warning names the bootstrap command.

The warning appears only when a match runs: at a start of the Sync API, at a request that changes a schedule, or in the
liveness loop for a schedule that a worker paused. A Sync API that keeps running while the Prefect database is lost can
log no such line, because its background task has already ended. Two other signs show the loss. In a probe, the worker
process ended once, its second process repeated `Work pool '<name>' not found!` at each heartbeat, and it was online
again within 15 s after the work pool existed. `GET /api/health` answers `unhealthy`, with `workers` in the state
`unknown` (`infrahub_sync/service/health.py`, `workers_health`).

**The background match and other matches can overlap.** Nothing orders them: each request that creates or changes a
schedule runs `match_prefect_schedules`, and the liveness loop runs it for a schedule that a worker paused. Prefect
refuses the second schedule with the same slug (`prefect/server/api/deployments.py`, status 409 on PostgreSQL), so no
duplicate can exist.

**Measured**, with 12 stored schedules, none in Prefect, and two matches started together against a private Prefect
server on PostgreSQL: one match succeeded. The other had 12 refused creates and failed; its second attempt succeeded.
Prefect then held 12 schedules with 12 slugs, and every stored schedule was marked as synced.

**The bootstrap command makes a second attempt** when its match failed, and exits with status 1 when both failed. This
is enough for an overlap: the first attempt tries every stored schedule, so at its end each one exists, created by one
match or the other.

The match reads and writes the product store with synchronous calls on the event loop, as the liveness loop and the
requests on schedules do today.

**What remains**: a user request that changes a schedule while the background match creates schedules can answer
`503 orchestration-unavailable`, as two such requests can today. The change is stored. A schedule whose second create
was refused can keep the mark "not synced", although Prefect holds it, until the next match: at the next change of any
schedule or the next restart, as today.

**Alternatives considered**:

- Handle the refused create in `_match_one`, with a second read of the Prefect schedules. Rejected as the larger
  change: the Prefect client raises a general HTTP error, which needs a new error class, and on SQLite, which the
  tests use, Prefect does not answer 409. It would also remove the case under "What remains".
- The match as a step of the setup, under the lock. Rejected: the time to create the schedules has no upper limit, and
  each failed match would apply the deployment again at the next start.

## R9. The setup hash

**Decision**: the SHA-256, in hexadecimal, of the canonical JSON of the fields in
[data-model.md](data-model.md#setup-hash). `canonical_json_bytes` of `infrahub_sync/plan/canonical.py` writes the
JSON with sorted keys, so the order of a dictionary and the process do not change it.

- The values are the effective ones, after the defaults: the prefix without its outer slashes, and the addressing
  style `path`, `virtual` or `auto`.
- The deployment definition is `SERVICE_DEFINITION.to_deployment_input()`, the plain data that the library sends to
  Prefect, with the flow name and the pull steps, which that data does not hold.
- A user name and a password in `PREFECT_API_URL` are removed before the hash (FR-003). The S3 endpoint setting
  already refuses both.

**What happens on the first start after an upgrade**:

- **A new Sync release**, with or without a new Prefect version or a new definition: the record names an earlier
  version, so the setup runs.
- **A source checkout whose definition changed at the same version**: the hash differs, so the setup runs.
- **A source checkout whose Prefect version changed at the same Sync version**: the hash does not hold the Prefect
  version, so the setup does not run. Prefect moves its own database when its server starts, and the setup does not
  update the job template of an existing work pool (out of scope).
- **3.0.0a8 to this version**: the table is absent, and the record names an earlier version. The setup runs.

**Not covered**: a region that comes only from `AWS_REGION` or an AWS profile is not a setting of Infrahub Sync, so its
change does not change the hash.

## R10. The table of the hash

**Decision**: a new one-row table in the schema text of `product_store/store.py`, after `bootstrap_record`. No entry is
added to `_COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD`.

**Rationale**: a new table is created by `CREATE TABLE IF NOT EXISTS` on a database of 3.0.0a8, and that start-up check
reads only the tables that it lists. A start of 3.0.0a8 on a database with the new table is not refused either, because
the check looks at no unknown table. When 3.0.0a8 replaces the record, the row of the hash stays, and the next start
of this version runs the setup because the record names an earlier version.

## R11. How Compose reports a start that fails

All series ran on macOS with OrbStack, Docker 29.8.2 and Compose 5.5.0. Docker on Linux and other Compose versions were
not measured.

- **A one-off service that fails, as `sync-bootstrap` today**: `docker compose up -d --wait` returned 1 in 3 of 3 runs,
  and left the service that depends on it `Created`.
- **A service that always exits, under `restart: unless-stopped` and with the health check of `sync-api`**: `up`
  returned 1 in 19 of 19 runs, after 0.9 to 16 s, with `dependency failed to start: container <name> is unhealthy`.
  The service that waits for it stayed `Created`. Compose prints neither the exit status nor the log of the
  failed service, so the operator reads the reason in `docker compose logs sync-api`.
- **A service that recovers after two exits**: `up` returned 1 in 5 of 10 runs. A return of 1 therefore does not show
  that the failure is permanent.

## R12. The number of the decision record

**Decision**: `dev/adr/0077-the-sync-api-sets-up-its-own-deployment-when-it-starts.md`.

**Rationale**: the last record on this branch is 0075. The local branch `040-prometheus-metrics` uses 0076. No local or
remote-tracking branch holds a record 0077 or later.

## R13. The throw-away container of the Compose tests

**Decision**: `PROBE_SERVICE` in `tests/compose/lifecycle.py` becomes `sync-api`, with the same command:
`docker compose run --rm --no-deps -T --quiet-pull sync-api python -c <script>`. `run_bootstrap` calls
`python -m infrahub_sync.service.bootstrap` in the same service.

**Rationale**: `docker compose run` publishes no port unless `--service-ports` is given, so it does not conflict with the
running Sync API. The service has the settings that the probes read: the database, the object store and Prefect.
`sync-worker` is not used, because it mounts the volume of the installed adapters.
