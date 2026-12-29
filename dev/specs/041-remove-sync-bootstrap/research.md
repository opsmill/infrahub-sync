# Research: The Sync API sets up its own deployment, without the `sync-bootstrap` container

**Specification**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-12-29

The measurements below were made on 2026-12-29 at commit `a757de875`, with the versions that `uv.lock`
names: Prefect 3.8.6, boto3 and botocore 1.43.118, psycopg 3.3.6 with libpq 18.0.6, httpx 0.28.1. The
client measurements ran on Python 3.11 on macOS. The name resolution and import measurements ran in
throw-away containers of the image `registry.opsmill.io/opsmill/infrahub-sync:3.0.0a8` (Python 3.13,
Debian 12, glibc 2.36). The PostgreSQL measurements used a throw-away `postgres:16-alpine` container.
No Infrahub Sync stack was started or stopped.

## R1. Where the setup runs, and how the start calls it

**Decision**: `serve.main()` passes a start check to `build_process_service(start_check=...)`, which
passes it to `build_service` and `build_app`. The start check runs the setup function of
`bootstrap.py`. `build_process_service` without the argument, which `uvicorn --factory` calls, keeps
`check_bootstrap_record`.

**Rationale**:

- `build_app` calls `start_check(work_pool)` after it validated the CA directory, the health settings,
  the account settings, the encryption key and the idle period, and before it builds the projection
  (`infrahub_sync/service/serve.py`, line 242). `build_service` already passes `start_check` on. Only
  `build_process_service` does not take it.
- `uvicorn.run` is called after `build_process_service` returned, so no HTTP request is answered during
  the setup (FR-006), and `asyncio.run` is valid because no event loop runs.
- `serve.main()` catches `StartRefusedError` and does not catch `BootstrapError`. It needs an
  `except BootstrapError` clause that logs `refused: <failure family>` and exits with status 1.
- The INFO lines of the setup are printed by the Sync API without a change: `install_custom_ca_bundle`,
  the first call of `build_app`, calls `configure_service_logging`.

**Alternatives considered**: a call in `main()` before `build_process_service`. Rejected, because the
setup would then write before the account settings and the encryption key are validated.

## R2. The read-only start check of the worker and of `dev.api` ignores the setup hash

**Decision**: `check_bootstrap_record` compares the Sync version and the work pool only, as today
(FR-016).

**Rationale**: `dev.api` runs on the host. It reaches the object store and Prefect at other addresses
than the container in which `dev.deps` ran the setup, so its hash would always differ. The worker reads
its own copy of the settings, and FR-016 limits its check.

## R3. The lock, and the session that holds it

**Decision**: one PostgreSQL session for the setup, opened after the waits for the services. An earlier,
short connection makes the first read of the record, so no session is idle during the waits. On the session
of the setup, the process:

- takes `pg_advisory_lock(hashtextextended('infrahub_sync.service.setup.' || current_schema(), 0))` on
  it, with `lock_timeout`;
- reads the record and the hash a second time;
- writes the record and the hash, in one transaction;
- releases the lock by closing it.

The connection is built with `PsycopgConnectionFactory` of `service/storage.py`, around
`psycopg.connect` with a connect timeout. The key has the form that the schema lock of
`product_store/store.py` already uses, so one lock exists for each schema of each database.

**Rationale**:

- `PsycopgConnectionFactory` removes the driver text and keeps the SQLSTATE
  (`ProductStoreProviderError.sqlstate`), which the setup needs. `connect_guard_session` of
  `service/apply_guard.py` returns a plain psycopg connection, and `ApplyGuard` adds messages about a
  configuration write guard, a deadline of its own and a label with a run ID. Neither builder sets a
  connect timeout, so the setup passes its own `connect`.
- A lock taken with `pg_advisory_lock` stays held after a commit and after a rollback of the session.
  Measured: one granted lock remained after `commit()` and `rollback()`.
- Measured: a second session with `lock_timeout` of 1.5 s failed after 1.50 s with SQLSTATE `55P03`, and
  after `rollback()` the same session read the bootstrap record.

**What happens when the session is lost during the setup**: PostgreSQL releases the lock, and another
process can start its own setup. The first process cannot undo what it wrote. Three rules follow:

1. Before each step, the process runs one statement on the lock session. When it fails, the setup ends
   with the failure family `setup-lock-not-held`. Measured: after the server ended the session, the next
   statement failed at once with SQLSTATE `57P01`.
2. The record and the hash are written on the lock session itself. A process that lost its session
   cannot write them, so a record always comes from a process that still held the lock.
3. Every step can be repeated, and the start that follows runs the whole setup again.

A process whose host loses power does not close its session, and PostgreSQL keeps the lock until it
detects the loss. The lock session sets `tcp_keepalives_idle` to 10 s, `tcp_keepalives_interval` to 5 s
and `tcp_keepalives_count` to 3 with `set_config`, so PostgreSQL ends it after about 25 s. PostgreSQL 16
accepted the three settings; the 25 s were calculated, not measured.

**Alternatives considered**:

- `pg_advisory_xact_lock`, as for the schema. Rejected: the transaction would stay open during the
  requests to the object store and to Prefect.
- `ProductProjection.write_bootstrap_record` on a connection of its own, as today. Rejected: a process
  that lost the lock could still write the record. The method is removed, and one module function that
  takes a connection replaces it, next to `read_bootstrap_record`.

## R4. No client setting limits name resolution, so a timer ends the process

**Decision**: each phase of the setup has a deadline, and a daemon `threading.Timer` runs until that
deadline. When it expires, it logs `refused: <failure family of the current phase or step>` and calls
`os._exit(1)`. The limits of each call (R5) end a slow call earlier in the ordinary cases, with an
ordinary exception.

**Rationale**: with a DNS server that never answers, every client waited for the resolver, whatever its
time limit:

| Call, with its limit | One name server | With the three search domains and `ndots:5` of Kubernetes |
|---|---|---|
| `getaddrinfo("object-store.")`, the check of the bundled store | 10.0 s | 10.0 s |
| `getaddrinfo("prefect-server")` | 10.0 s | 20.0 s |
| `psycopg.connect(connect_timeout=3)` | 10.0 s | 20.0 s |
| `httpx` with `timeout=3`, in `asyncio.wait_for(..., 3)` and `asyncio.run` | 10.0 s | 20.1 s |
| `getaddrinfo` with a timer of 4 s that calls `os._exit(1)` | ended at 4.0 s | ended at 4.0 s |

`asyncio.wait_for` stops waiting, but `asyncio.run` then waits for the thread that resolves the name. An
exception or a signal handler of Python cannot interrupt the resolver either. The timer can, because
`getaddrinfo` releases the interpreter lock.

The timer also limits the calls that are slow without an error, for example an object store that
answers each of its requests just before the read timeout. This is what makes the time that the lock is
held smaller than the lock wait by construction (FR-008).

Ending the process this way has one effect: the empty object of the create-only check can stay in the
bucket. A setup that is stopped today can leave it too.

**Alternatives considered**:

- `RES_OPTIONS="timeout:2 attempts:1"` in the environment of the process. Rejected: it changes name
  resolution for the clients that serve runs.
- A thread that resolves each host name before each call. Rejected: every client resolves the name again
  for itself.
- No limit for name resolution. Rejected: the setup could then hold the lock longer than another process
  waits for it.

## R5. The time limit of each call and of each phase

**Decision**: the limits of the calls are:

| Call | Limit | Mechanism, checked against the installed version |
|---|---|---|
| Object store request | 3 s to connect, 5 s to read, 1 attempt | `arguments["config"].merge(Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 1}))` on a client that only the setup uses. A server that never answers gave `ReadTimeoutError` after 5.00 s. |
| PostgreSQL connection | 5 s for each address | `psycopg.connect(dsn, connect_timeout=5, tcp_user_timeout=10000)`. A server that never answers gave `ConnectionTimeout` after the limit (measured with 3 s). |
| Wait for the lock | 35 s | `set_config('lock_timeout', ...)`. For this statement alone, `statement_timeout` is 40 s, because the lower of the two limits ends the wait. |
| PostgreSQL statement of the setup | 10 s | `set_config('statement_timeout', ...)` after the connection. The `options` keyword is not used, because it replaces the `options` of the connection string (`service/health.py`, `database_check`). |
| Prefect readiness | 5 s | `task_manager_db_check(url, 5)` of `service/health.py`: one `GET {PREFECT_API_URL}/ready` with a plain httpx client. It answers 503 without the Prefect database. |
| Prefect step: work pool, deployment, schedules | The time that remains for the setup, less 2 s | `asyncio.run(asyncio.wait_for(step, limit))`. Against a server that never answers, the pool step and the deployment step ended after 3.04 s with a limit of 3 s. |
| Name resolution | None of its own | The timer of the phase (R4). |

The Prefect client keeps its own request timeout (60 s) and retries (5). `asyncio.wait_for` cancels them,
so no Prefect setting changes. The clients that serve runs keep their settings.

The limits of the phases are:

| Phase of a start that runs the setup | Limit | What enforces it |
|---|---|---|
| Python start, imports, settings | 10 s allowed | Nothing. Measured: 0.93 s for the imports of `serve.py` and `bootstrap.py` in the 3.0.0a8 image with one CPU. |
| From the first attempt to reach PostgreSQL to the answer of Prefect: the three waits, the check of the settings, the check of the database | 60 s | One deadline for all, and the timer |
| Lock: the connection, the wait, and the second read of the record | 40 s, of which 35 s for the wait | `lock_timeout` of 35 s, and the timer at 40 s |
| Setup steps, while the lock is held | 30 s | One deadline for all steps, and the timer |
| Product store, accounts, health checker, uvicorn | 5 s allowed | Nothing. Measured: 0.05 s to open an existing product database. |
| Schedule match of the start | 10 s | `asyncio.wait` with a timeout; the match then continues (R8) |

**Arithmetic**:

- Time that the lock is held, compared with the time that another process waits for it: 30 s < 35 s.
- Longest start: a process waits 60 s for the services, then waits 35 s for a lock whose holder ends
  without a record, then runs its own setup: 10 + 60 + 40 + 30 + 5 + 10 = 155 s.
- Budget of the Compose health check: 20 + 30 x 5 = 170 s. The margin is 15 s.

The lookup of the name `object-store` is part of the first phase, because it can block for 10 s (R4).

The two phases marked "allowed" are not enforced. After the setup, the start uses the clients that serve
runs, whose timeouts do not change. When PostgreSQL stops answering between the setup and the first
request, the start can be longer.

Measured duration of the steps, on a private Prefect server with its database on PostgreSQL:

- creation of the work pool: 0.05 s;
- creation of the deployment: 0.10 s, and 2.88 s for an apply on a deployment with 200 schedules;
- product schema on an empty database: 0.47 s;
- schedule match without a stored schedule: 0.04 s.

The Prefect server was ready 5 s after its start on an empty PostgreSQL database.

**Limit on the number of schedules**: the creation of 200 schedules, one after the other, took 132.5 s,
or 0.66 s each. About 40 missing schedules therefore fit in the 30 s. An apply keeps the schedules
(R7), so many schedules are missing only when the Prefect database was lost and the product database
was kept. With more than about 40, the setup ends with `schedules-not-matched`. The schedules that it
created stay, and the next start continues with the others. `docker compose up -d --wait` can then
fail while the Sync API recovers after some restarts. Today the container has no time limit, so this is
a change. See "Decisions for the product owner" in the [plan](plan.md).

## R6. Which errors the start waits for, and which end it at once

**Decision**: the start separates the two kinds only before it takes the lock, where it makes its own
requests: a connection to PostgreSQL, `HeadBucket`, and `GET /ready`. After it holds the lock, every
failure ends the setup at once with the family of the step. The complete table is in
[contracts/start-sequence.md](contracts/start-sequence.md).

**Rationale**: the type of an error alone does not separate the two kinds.

- **Object store**: status 403 and status 503 are both `ClientError`, so the HTTP status is part of the
  rule. `NoCredentialsError` is a `BotoCoreError` like the connection errors, but not a
  `botocore.exceptions.ConnectionError` or `HTTPClientError`, which are the parents of the errors that a
  wait can correct.
- **Certificates**: a certificate that is not trusted gives `ssl.SSLCertVerificationError` inside
  `botocore.exceptions.SSLError` and inside `httpx.ConnectError`. A TLS request to a port without TLS
  gives the same `SSLError` around a plain `ssl.SSLError`. The rule therefore searches the wrapped errors
  for `SSLCertVerificationError`. The function `_wrapped` of `service/health.py` already lists them.
- **PostgreSQL**: a wrong password, a missing role, a missing database and a refused port all gave
  `OperationalError` with no SQLSTATE. The start waits for all of them, as the specification decided.
  After the connection, the SQLSTATE separates the errors.
- **Prefect**: `/ready` needs no sign-in, so a wrong `PREFECT_API_AUTH_STRING` is found by the work pool
  step, after the lock. The vendored `apply_deployments` returns the same "failed" result for a refused
  port and for an answer 401, and
  [`opsmill_prefect_extras/VENDORED.md`](../../../opsmill_prefect_extras/VENDORED.md) forbids local
  changes. This does not matter when every failure after the lock ends the setup.

**Order of the waits**: PostgreSQL, then the object store, then Prefect. A refused object store key is
then reported although Prefect does not answer (SC-005).

**Product database of an earlier build**: today the schema step finds it, after the Prefect writes.
FR-011 asks for a refusal at once, so the start runs the two read-only checks of
`_RelationalRunStore._initialize` (missing or removed columns, duplicate configuration names) on its
first connection, before it waits for the object store and Prefect. They become module functions that
take a cursor and the dialect, and `_initialize` calls the same functions.

**Not checked**: which status the bundled object store answers while it starts. In Compose the Sync API
starts after the store is healthy.

## R7. Scheduled runs after an apply

**Decision**: `match_prefect_schedules` gets a keyword, `create_runs`, which is false by default. The
setup passes true, so the function calls `create_scheduled_runs` whether or not it changed a schedule.

**Measured** on a private Prefect server with its database on PostgreSQL, with 200 schedules: an apply
changed the number of scheduled flow runs from 600 to 0.

**Measured** on a private Prefect server with its database on SQLite, with three schedules `* * * * *` and
183 scheduled flow runs:

- The three schedules were still there after each of six applies.
- After four of the six applies, the first read found no scheduled flow run. 183 existed again after
  0.7 s, 0.9 s, 1.8 s and 4.3 s, without any request from Infrahub Sync.
- After the two other applies, the first read found 3 scheduled flow runs. Whether the apply left them, or
  Prefect had already created them, was not checked.

The time was not measured on PostgreSQL for this plan.
[The research of spec 021](../archive/021-scheduled-runs/research.md) observed it on the development stack,
whose Prefect server uses PostgreSQL: the flow runs existed 0.7 s after an apply. It also gives the reason: an
apply changes the `updated` time of the deployment, and a loop of the Prefect scheduler that runs every 5 s
then creates the flow runs again, from the current time on.

**Difference from the specification**: FR-014 said that a start due within about a minute can be
missed after an apply. That minute applies to a change of one schedule, which does not change the
`updated` time. After an apply the time is about 5 s. The requirement stays, because a start that falls
due in those seconds is missed. The sentence in the specification was corrected.

A failure of the request that creates the flow runs is logged and does not end the setup, as today, because
Prefect then creates them itself.

**What remains**: a start that falls due between the apply and the request that creates the flow runs is
still missed. The two calls follow each other. With 200 schedules, the request itself took 1.98 s.

## R8. The schedule match of an ordinary start no longer delays the start

**Decision**: the lifespan of the application runs `schedules.start()` as a task and waits for it for at
most 10 s. The task then continues, and the lifespan cancels it when the application stops, as it does
for the liveness loop.

**Rationale**: `schedules.start()` runs before uvicorn answers its first request, and its Prefect client
has a timeout of 60 s and 5 retries. A Prefect server that accepts connections and never answers holds
the start for minutes, which FR-010 does not allow. The match takes no lock, as today. A match that is
cut off after 10 s would leave stored schedules without a Prefect schedule until the next start, so the
task is not cancelled.

`ScheduleService.start` never raises an error, by its own contract. After the 10 s, its match can run at the
same time as the match of a request. This was read in the code, not tested: each request that creates or
changes a schedule already runs `match_prefect_schedules`, the liveness loop runs it for a schedule that a
worker paused, and no lock orders these calls. The change therefore adds one more caller to a case that
exists today.

**Alternatives considered**: no change. FR-010 then does not hold when Prefect accepts connections and never
answers.

## R9. The setup hash

**Decision**: the SHA-256, in hexadecimal, of the canonical JSON of the fields in
[data-model.md](data-model.md#setup-hash). `canonical_json_bytes` of `infrahub_sync/plan/canonical.py`
writes the JSON with sorted keys, so the order of a dictionary and the process do not change it.

- The values are the effective ones, after the defaults: the prefix without its outer slashes, and the
  addressing style `path`, `virtual` or `auto`.
- The deployment definition is `SERVICE_DEFINITION.to_deployment_input()`, the plain data that the
  library sends to Prefect, with the flow name and the pull steps, which that data does not hold.
- A user name and a password in `PREFECT_API_URL` are removed before the hash (FR-003). The S3 endpoint
  setting already refuses both.
- The field `format` is a number in the code. A maintainer raises it when a step of the setup changes in
  a way that no other field shows, so that a source checkout of the same version runs the setup again.

**What happens on the first start after an upgrade**:

- **A new Sync release**, with or without a new Prefect version or a new definition: the record names an
  earlier version, so the setup runs.
- **A source checkout whose definition changed at the same version**: the hash differs, so the setup
  runs.
- **A source checkout whose Prefect version changed at the same Sync version**: the hash does not hold
  the Prefect version, so the setup does not run. Prefect moves its own database when its server starts,
  and the setup does not update the job template of an existing work pool (out of scope).
- **3.0.0a8 to this version**: the table is absent, and the record names an earlier version. The setup
  runs.

**Not covered**: a region that comes only from `AWS_REGION` or an AWS profile is not a setting of
Infrahub Sync, so its change does not change the hash.

## R10. The table of the hash

**Decision**: a new one-row table in the schema text of `product_store/store.py`, after
`bootstrap_record`. No entry is added to `_COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD`.

**Rationale**: a new table is created by `CREATE TABLE IF NOT EXISTS` on a database of 3.0.0a8, and that
start-up check reads only the tables that it lists. A start of 3.0.0a8 on a database with the new table
is not refused either, because the check looks at no unknown table. When 3.0.0a8 replaces the record,
the row of the hash stays, and the next start of this version runs the setup because the record names
an earlier version.

## R11. How Compose reports a start that fails

**Measured**, with Docker 29.8.2 and Compose 5.5.0, an `alpine` service that always exits with status 1
under `restart: unless-stopped`, with the health check of `sync-api`, and a second service that waits for
it to be healthy: `docker compose up -d --wait` returned 1 in 12 of 12 runs, after 3 to 16 s, with
`dependency failed to start: container <name> is unhealthy`. Three further runs did not start, because
Docker had no free network address. A separate series with the same kind of service returned 1 in 7 of 7
runs, after 0.9 to 12.8 s, and left the second service in the state `Created`. Compose prints neither the exit
status nor the log of the failed service. The operator therefore reads the reason in
`docker compose logs sync-api`, as User Story 1 says.

A return of 1 does not show that the failure is permanent: Docker was still restarting the service, and a
service that recovers after two exits also gave 1 in 5 of 10 runs (D-2 of the specification).

Both series ran on macOS with OrbStack. Docker on Linux and other Compose versions were not measured.

## R12. The number of the decision record

**Decision**: `dev/adr/0077-the-sync-api-sets-up-its-own-deployment-when-it-starts.md`.

**Rationale**: the last record on this branch is 0075. The local branch `040-prometheus-metrics` uses
0076. No local or remote-tracking branch holds a record 0077 or later.

## R13. The throw-away container of the Compose tests

**Decision**: `PROBE_SERVICE` in `tests/compose/lifecycle.py` becomes `sync-api`, with the same command:
`docker compose run --rm --no-deps -T --quiet-pull sync-api python -c <script>`. `run_bootstrap` calls
`python -m infrahub_sync.service.bootstrap` in the same service.

**Rationale**: `docker compose run` publishes no port unless `--service-ports` is given, so it does not
conflict with the running Sync API. The service has the settings that the probes read: the database, the
object store and Prefect. `sync-worker` is not used, because it mounts the volume of the installed
adapters.
