# Research: The Sync API sets up its own deployment, without the `sync-bootstrap` container

**Specification**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-12-29

The measurements below were made on 2026-12-29 with the versions that `uv.lock` names: Prefect 3.8.6, boto3
and botocore 1.43.118, psycopg 3.3.6 with libpq 18.0.6, httpx 0.28.1. The client measurements ran on Python
3.11 on macOS. The name resolution and import measurements ran in throw-away containers of the image
`registry.opsmill.io/opsmill/infrahub-sync:3.0.0a8` (Python 3.13, Debian 12, glibc 2.36). The PostgreSQL
measurements used a throw-away `postgres:16-alpine` container. The Docker and Compose measurements used
throw-away `alpine` containers. No Infrahub Sync stack was started or stopped.

## R1. Where the setup runs, and how the start calls it

**Decision**: `serve.main()` passes a start check to `build_process_service(start_check=...)`, which passes
it to `build_service` and `build_app`. The start check runs the setup function of `bootstrap.py`.
`build_process_service` without the argument, which `uvicorn --factory` calls, keeps
`check_bootstrap_record`.

**Rationale**:

- `build_app` calls `start_check(work_pool)` after it validated the CA directory, the health settings, the
  account settings, the encryption key and the idle period, and before it builds the projection
  (`infrahub_sync/service/serve.py`, line 242). The setup takes the place of this call, so these settings are
  still validated before anything is written.
- `uvicorn.run` is called after `build_process_service` returned, so no HTTP request is answered during the
  setup (FR-006), and `asyncio.run` is valid because no event loop runs.
- `serve.main()` also needs an `except BootstrapError` clause that logs `refused: <failure family>` and exits
  with status 1.
- The INFO lines of the setup are printed by the Sync API without a change: `install_custom_ca_bundle`, the
  first call of `build_app`, calls `configure_service_logging`.

**Settings that are read after the setup**: `create_app` reads the settings of automatic resume and of adapter files
later (`infrahub_sync/service/app.py`, lines 669 and 670). A refused value stops the Sync API after the setup
wrote the record. Today, the same value stops the Sync API after `sync-bootstrap` wrote the record, so this
specification changes nothing there.

**Alternatives considered**: a call in `main()` before `build_process_service`. Rejected, because the setup
would then write before `build_app` validates its settings.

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

The connection is built with `PsycopgConnectionFactory` of `service/storage.py`, around `psycopg.connect` with the
limits of [R5](#r5-the-time-limits-of-the-start). The schema step opens a second session with the same connect
function. The key has the form that the schema lock of `product_store/store.py` already uses, so one
lock exists for each schema of each database.

**Rationale**:

- `PsycopgConnectionFactory` removes the driver text and keeps the SQLSTATE
  (`ProductStoreProviderError.sqlstate`), which separates a lock timeout (`55P03`) from a lost session.
  `connect_guard_session` of `service/apply_guard.py` returns a plain psycopg connection, and `ApplyGuard` adds
  messages about a configuration write guard, a time limit of its own and a label with a run ID. Neither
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
3. Every step can be repeated. The start that follows runs the whole setup again, unless another process has written a
   matching record.

In one narrow case, the third rule corrects nothing. A process with another version or other settings loses the lock
while its apply is on the way, and the other process completes its setup before Prefect applies it. The deployment then
has the definition or the work pool of the first process, while the record and the hash match the second. The next start
performs no setup, and the bootstrap command corrects it. This was read from the code, not run.

A process whose host loses power does not close its session, and PostgreSQL keeps the lock until it detects the
loss. The lock session sets `tcp_keepalives_idle` to 10 s, `tcp_keepalives_interval` to 5 s and
`tcp_keepalives_count` to 3 with `set_config`, so PostgreSQL ends it after about 25 s, which is less than the 35 s
for which another process waits. PostgreSQL 16 accepted the three settings; the 25 s were calculated, not measured.

The lock session is idle while a step runs on another connection. A server that sets `idle_session_timeout` lower than
the longest step ended this session, and each start then failed with `setup-lock-not-held`. The session therefore sets
`idle_session_timeout` to 0. PostgreSQL has this setting since version 14, and `set_config` refuses a name that it does
not know. No document of Infrahub Sync states a lowest version of PostgreSQL, so the statement sets the value only when
`pg_settings` lists the name. Measured with PostgreSQL 16 and a limit of 300 ms on the server: without the setting, a
setup that no test held in a step ended with `setup-lock-not-held`; with it, every test of the lock passed. A version
before 14 was not run. A test replaces the name with one that the server does not know, and the session still gets its
other limits.

`python -m infrahub_sync.service.deploy` and the bootstrap of 3.0.0a8 apply the deployment and take no lock. The
setup cannot order them.

**Alternatives considered**:

- `pg_advisory_xact_lock`, as for the schema. Rejected: the transaction would stay open during the requests to
  the object store and to Prefect.
- `ProductProjection.write_bootstrap_record` on a connection of its own, as today. Rejected: a process that lost
  the lock could still write the record. The method is removed, and one module function that takes a
  connection replaces it, next to `read_bootstrap_record`.

## R4. Each call has its own time limit, and nothing ends the setup as a whole

**Decision**: the Sync API gives a fixed limit to each call that it sends before the lock and while it holds the lock
([R5](#r5-the-time-limits-of-the-start)). Four cases, described below, escape these limits. No limit covers the whole
setup, so a setup can hold the lock for longer than another process waits for it.

**Rationale**:

- A wait that ends without the lock is safe. The process reads the record once more, serves when it matches, and
  otherwise exits. Its next start finds the record, or runs the setup (FR-009).
- An operator whose setup takes long can complete it with the bootstrap command, as long as each call stays below its
  own limit.
- Each limit belongs to the client that sends the call, or to one `asyncio.wait_for`. The process ends as it does for any
  other failure, with its family in the log.

**The three Prefect steps get an `asyncio.wait_for` each**, because the Prefect client has a request timeout of 60 s and
up to 5 retries, and can retry for minutes against a server that accepts connections and never answers. Measured with a
limit of 3 s: the work pool step and the deployment step both ended after 3.04 s, against a server that never answers
and against one that always answers 503.

- The deployment step is `deploy.main()`, which owns its event loop. It gets an optional time limit and puts the
  `asyncio.wait_for` around `_deploy()`, which also updates the pull steps. `python -m infrahub_sync.service.deploy` passes
  no limit, as today.
- `bootstrap.apply_deployment` stays a synchronous function. Three test files replace it with a function that takes no
  argument, and change: `tests/service/test_compose_bootstrap.py`, `tests/service/test_bootstrap_adapters.py` and
  `tests/service/test_schedule_bootstrap.py`.

**Name resolution has no limit of Infrahub Sync.** The resolver gives up by itself, and the call then fails with its
family. An `asyncio.wait_for` does not end it, because `asyncio.run` waits for the thread that resolves the name.
Measured in a container with a DNS server that never answers, and again with the three search domains and `ndots:5` of
Kubernetes, one run each:

- `getaddrinfo` and `psycopg.connect` with a connect timeout: 10.0 s, and 20 s;
- one object store request with three attempts: 31.0 s, and 61.8 s, because each attempt resolves the name again;
- the work pool step with a limit of 10 s: 10.0 s, and 20.1 s.

**A PostgreSQL server that stops in the middle of a statement, on a host that still answers, has no limit either.** The
server enforces the limits of a statement and of the wait for the lock, and the host continues to answer the
keepalives of the client. Measured: with the processes of PostgreSQL paused during a statement, the client still waited
after 60 s. The Sync API then logs no failure family, and Docker does not restart it, because the process has not
ended. The start continues or fails when PostgreSQL runs again or its host closes the connection. The bootstrap of
today has the same case. A PostgreSQL server that is already stopped or paused when the start opens its connection is
reported after the connect limit.

**A commit that waits for a synchronous standby has no limit.** PostgreSQL does not apply `statement_timeout` to this wait.
Measured by the [critique](critiques/critique-20261229.md): with a limit of 3 s and a standby that did not exist, the
commit still waited after 45 s. This reaches only an external PostgreSQL server with synchronous replication. The schema
step and the write of the record both commit.

**An object store that sends its answer slowly has no total limit.** The read limit of botocore applies to each read, and
not to the whole answer. Measured by the critique with the limits of R5, against a server that sent one byte every 2 s: one
request ended successfully after 144.4 s.

In these two cases, the start continues when the service answers, and another process ends with `setup-lock-not-held`
after 35 s. The bootstrap of today has both cases too.

**Alternative considered**: a timer that ends the process after a limit for the whole setup. Rejected: the lock already
orders the setups without it, and it would also end a long setup that an operator starts with the bootstrap command. Its
only advantage is that it would end the four cases above earlier.

## R5. The time limits of the start

**Decision**: these are the limits of the calls that a start sends when it runs the setup.

| Call | Number of calls | Limit of one call | Product |
|---|---|---|---|
| PostgreSQL connection | 2 | 5 s for each address | 10 s |
| PostgreSQL statement | 114 | 40 s | 4,560 s |
| Wait for the lock | 1 | 35 s | 35 s |
| Object store request | 5 | 27 s: 3 attempts of 3 s to connect and 5 s for each read, and up to 3 s between them | 135 s |
| Work pool step | 1 | 10 s | 10 s |
| Deployment step, with its pull steps | 1 | 30 s | 30 s |
| Request to create the scheduled runs | 1 | 20 s | 20 s |

**The sum is 4,800 s, and 240 s without the PostgreSQL statements.** Both are above the 170 s of the Compose health check
(20 s start period and 30 checks of 5 s). A start reaches such a sum only when each call ends just before its limit. The
sum is not a maximum, because the four cases of
[R4](#r4-each-call-has-its-own-time-limit-and-nothing-ends-the-setup-as-a-whole) can add to it.

- The 114 statements are 90 of the schema step, counted on an empty PostgreSQL database, and 24 on the session of the
  lock, counted from this design.
- The sum counts one attempt of the schema step. After a deadlock or a duplicate catalog entry, this step makes a second
  attempt, with a third connection and 90 more statements.
- The five object store requests are the check of the bucket, its creation, two writes and one deletion.
- A deployment that gets temporary object store keys for a role sends one more request, with the same limit of 27 s.
- The 27 s are for an object store that sends each answer in one read.

**The calls before the lock**, with what limits each of them:

- the first connection to PostgreSQL: 5 s;
- the first read of the record and of the hash, and the read-only check for an earlier build: 40 s for each statement;
- the lookup of the name `object-store`: no limit of Infrahub Sync, and 10.0 s with a DNS server that never answers (R4);
- the creation of the S3 client. Without any key in the settings, boto3 asks the metadata service of a virtual machine at
  this point. Measured: 2.1 s, on macOS and in a container.

**Measured duration of the steps**, on a private Prefect server with its database on PostgreSQL:

- creation of the work pool: 0.05 s;
- product schema: 0.47 s on an empty database, and 0.05 s on an existing one;
- creation of the deployment: 0.10 s, and 2.88 s for an apply on a deployment with 200 schedules;
- request to create the scheduled runs of 200 schedules: 1.98 s;
- Python start: 0.93 s for the imports of `serve.py` and `bootstrap.py` in the 3.0.0a8 image with one CPU.

These add up to about 6 s for an upgrade with 200 schedules. The gate before the merge measured the whole setup with the
real image: 0.6 s for a first install, and 0.6 s for an upgrade with 10 schedules
([results](measurements/acceptance.md#duration-of-the-setup)).

### The reason for each limit

- **PostgreSQL connection, 5 s**: `psycopg.connect(dsn, connect_timeout=5)`. Its duration does not grow with the data of
  the deployment. A server that never answers gave `ConnectionTimeout` after the limit (measured with 3 s).
- **PostgreSQL statement, 40 s**: `set_config('statement_timeout', ...)` after the connection. It must be higher than the
  wait for the lock, because the lower of the two limits ends that wait. It is 85 times the duration of the whole schema
  step on an empty database. The `options` keyword is not used, because it replaces the `options` of the connection string
  (`service/health.py`, `database_check`).
- **PostgreSQL host that is lost during a statement**: the client sets `tcp_user_timeout=10000`, `keepalives_idle=5`,
  `keepalives_interval=5` and `keepalives_count=2`. Measured, with the four settings together and in one run on Linux: the
  statement failed 10.5 s after the host left the network. Without them, the client still waited after 60 s.
- **Wait for the lock, 35 s**: `set_config('lock_timeout', ...)`. An upgrade with 200 schedules takes about 5 s without the
  Python start, and one object store request that needs its three attempts adds up to 27 s. A setup of this kind ends
  before the other process stops waiting.
- **Object store request, 3 s, 5 s and 3 attempts**: today the client makes 5 attempts of 60 s and 60 s. With one attempt, a
  single answer 503 of an external store would end the start, and could leave the worker `Created`. Measured for one
  request with three attempts:
    - a refused port: 2.0 s;
    - a store that never answers: 16.0 s;
    - a store that always answers 503: 2.0 s, after 3 requests;
    - a store that answers 403: at once, after 1 request, so a refused key is reported without a retry (SC-005).
- **Work pool step, 10 s**: at most two requests, 200 times the measured duration. The duration does not grow with the data
  of the deployment.
- **Deployment step, 30 s, and request to create the scheduled runs, 20 s**: ten times the measured duration with 200
  schedules. Both can grow with the number of schedules.

The limits of the object store are the default of a botocore session that only the setup uses, and from which it makes its
boto3 client: `set_default_client_config(Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 3}))`.
This also limits the request for the temporary keys of a role. Measured with a sign-in server that never answers, one run
each: with the limits on the S3 client alone, the request still waited after 40 s; with the default of the session, it
ended after 16.0 s. When boto3 reads the keys from the metadata service of a virtual machine or of a container, it uses
its own limits, which were not measured. The clients that serve runs keep their settings.

### What ends a start in which one service does not answer

The first call that reaches its limit ends the start. The service is reported after the times below. They do not apply to
the three cases of R4 in which the start waits: the PostgreSQL server that stops in the middle of a statement, the
synchronous standby and the slow answer of the object store.

- PostgreSQL that does not answer: 5 s. A statement that is blocked in PostgreSQL: 40 s.
- An object store that does not answer: 27 s. When its name does not resolve: 31.0 s and 61.8 s (measured, R4). When the
  store stops after the check of the bucket, these values double, because the setup also tries to delete its check object.
- Prefect that does not answer: 10 s in the work pool step, and 30 s in the deployment step. The request to create the
  scheduled runs does not end the start.

Before that, the process can wait up to 35 s for the lock. With this wait and the 6 s of the other steps, a service that
never answers is reported after about 103 s at most (61.8 + 35 + 6). When name resolution stops after the check of the
bucket, the start takes about 165 s (2 x 61.8 + 35 + 6). Both values were calculated, and are below 170 s.

### What an operator views when a start needs more than 170 s

- Compose reports that `sync-api` is unhealthy, `docker compose up -d --wait` returns 1, and the worker stays `Created`.
- Docker does not stop or restart the container. The setup continues, and logs one line for each completed step.
- The start then logs its failure family, or serves. Measured with a stand-in service that became ready after `up` had
  returned 1: the container changed to healthy without a restart, and the next `docker compose up -d --wait` returned 0
  and started the service that waits for it (one run).

### What can still not complete

A call that always needs more than its limit fails at each start, also with the bootstrap command. Two calls can grow:

- **The apply**, with the number of schedules. Only 200 schedules were measured, and the number has no upper limit.
- **One statement of the schema step** that creates an index or a constraint on a large table. Its duration on a large
  product database was not measured. Since 3.0.0a8, the schema text has no new table or index except the table of the
  setup hash.

## R6. The failure family of each error

**Decision**: every error ends the start, and the setup repeats no step. Only the clients repeat a request: up to three
attempts for the object store, and the retries of the Prefect client within the limit of its step. The families are
those of today, with one addition, `setup-lock-not-held`. The list is in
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

**Alternatives considered**: a wait of up to 60 s for the services inside the process, as the idea brief of this
specification asked. Rejected after the critique (D-2): Compose operators do not need it, it needs a second table that
decides which errors to wait for, and it delays the report of a wrong database password.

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

**Log level**: an attempt logs a failure that differs from the one of the attempt before with the rule of a schedule
request. A failure of the product store and an unexpected error are logged at error level. A failed call to Prefect and
a missing Prefect deployment are logged as a warning. A repeated failure is logged at debug level. One INFO line
reports the success after a failure.

**A missing Prefect deployment is told apart from a Prefect that does not answer.** Measured: without a deployment,
`read_schedules` raised `OrchestrationUnavailableError` with the class name `ObjectNotFound`. The class name alone is
not enough, because a schedule that no longer exists gives the same one. Every schedule call reads the deployment
through `_deployment_id` (`service/orchestration.py`, line 548), so this function raises a subclass,
`DeploymentMissingError`, when Prefect answers 404. The handlers around its callers do not catch it, because it is in none
of the classes of `_SCHEDULE_CALL_ERRORS`. `_match` returns this failure under its own name, and the warning names the bootstrap command.

The warning appears only when a match runs: at a start of the Sync API, at a request that changes a schedule, or in the
liveness loop while a paused schedule is not synced. A Sync API that keeps running while the Prefect database is lost can
log no such line, because its background task has already ended. Two other signs show the loss. In a probe, the worker
process ended once, its second process repeated `Work pool '<name>' not found!` at each heartbeat, and it was online
again within 15 s after the work pool existed. `GET /api/health` answers `unhealthy`, with `workers` in the state
`unknown` (`infrahub_sync/service/health.py`, `workers_health`).

**Two matches can overlap only when they run in two processes.** Each request that creates or changes a schedule runs
`match_prefect_schedules`, and the liveness loop runs it while a paused schedule is not synced. A lock in
`ScheduleService` orders the matches of one Sync API process: the callers that arrive during a match wait for its end,
and share one match, which then reads the store and Prefect itself. Nothing orders the matches of two processes, such as
two Sync API processes, or a Sync API and the bootstrap command. Prefect refuses the second schedule with the same slug
(`prefect/server/api/deployments.py`, status 409 on PostgreSQL), so no duplicate can exist.

**The review of the implementation found the case of one process**, because the first version had no such lock. After
Prefect lost its schedules and the Sync API restarted, the background match and the match of a request could both read
an empty list from Prefect. The match whose create was refused then marked the schedule as not synced, after the other
match had marked it as synced, and the request answered `503 orchestration-unavailable`. The background task had
already ended, so the mark stayed until the next match.

**The callers that wait share the next match.** With the lock alone, each caller ran a match of its own. An independent
review measured the result while Prefect accepted connections and never answered: each request added a whole match to
the queue, also a request whose client had gone.

- Each caller stores its change before it asks for a match, and a match reads the store after it starts. One match that
  starts after several callers arrived therefore contains the change of each of them.
- The match that runs when a caller arrives is never the match of that caller, because it can have read the store before
  the change.
- A match that was cancelled is the match of no caller. The next caller that waits runs its own.
- Each caller returns, logs and answers a failure of the shared match as a failure of its own match.

**Measured** with a Prefect address that accepts connections and never answers, and scaled limits (1 s for each request
of the Prefect client, 1 retry), one run each. Four clients each pause a schedule and give up after 1 s. A fifth client
then sends a request:

| | Each caller runs its own match | The callers that wait share a match |
|---|---|---|
| Matches | 5 | 2 |
| Answer to the fifth request, after it was sent | 18.8 s | 7.4 s |
| Return of the liveness loop, with 4 pause requests before it | 19.8 s | 8.4 s |

**Measured**, with 12 stored schedules, none in Prefect, and two matches started together against a private Prefect
server on PostgreSQL: one match succeeded. The other had 12 refused creates and failed; its second attempt succeeded.
Prefect then held 12 schedules with 12 slugs, and every stored schedule was marked as synced.

**The bootstrap command makes a second attempt** when its match failed, and exits with status 1 when both failed. This
is enough for an overlap: the first attempt tries every stored schedule, so at its end each one exists, created by one
match or the other.

The match reads and writes the product store with synchronous calls on the event loop, as the liveness loop and the
requests on schedules do today. The review of the implementation found that the application, which now serves during
the match of its start, answered nothing during these calls. The stop step and the match therefore let the other tasks
of the event loop run before each schedule.

**Measured** with PostgreSQL in a container, over loopback and without TLS, and a replaced task manager that already
held every schedule. The longest block is the longest time in which the event loop ran nothing else:

| Active schedules | Longest block before | Longest block after | Whole step, before and after |
|------------------|----------------------|---------------------|------------------------------|
| 10               | 0.10 s               | 0.016 s             | 0.17 s                       |
| 100              | 0.79 s               | 0.018 s             | 1.5 s                        |
| 500              | 3.9 s                | 0.043 s             | 7.5 s                        |

The longest block that remains is the read of the list of the schedules, which has no pause between its pages of 200,
together with the account lookup before it.

**What remains**:

- A request that changes a schedule during a match waits for the rest of that match and for the next one, whatever the
  number of requests. The liveness loop also waits while a paused schedule is not synced, and reconciles no run during that
  time. The wait is long in two cases:
    - Prefect lost many schedules: a match that created 200 schedules took 132.5 s.
    - Prefect accepts connections and does not answer: with the limits of the Prefect client (60 s for each request and
      5 retries), one match takes about 6 to 7 minutes. This figure is calculated, not measured.
- A match of another process can still overlap. A request that changes a schedule can then answer
  `503 orchestration-unavailable`, as today. The change is stored. A schedule whose second create was refused can keep
  the mark "not synced", although Prefect holds it, until the next match. This match comes at the latest at the next
  change of any schedule or at a restart of the Sync API. It comes earlier in two cases:
    - The match of the start has not succeeded yet: the next attempt starts 60 s after the end of each attempt that
      failed, until one succeeds.
    - A paused schedule is not synced: the liveness loop then runs a match in each of its iterations.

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
- **A service that becomes ready after `up` reported it unhealthy**: `up` returned 1, the container changed to healthy
  without a restart, and the next `up -d --wait` returned 0 and started the service that waits for it (one run).
- **The time between two starts of a service that always exits** (300 s, one run for each):
    - a process that ended after 2 s started again after delays that grew to about 60 s;
    - a process that ended after 15 s started again at once, 19 times.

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

## R14. The order of the setup steps, and what a failed setup repeats

**Decision**: the steps under the lock run in this order:

1. object store checks and bucket;
2. work pool;
3. product schema;
4. deployment, with its pull steps;
5. request to create the scheduled runs;
6. bootstrap record and setup hash, in one transaction.

Compared with today, the product schema moves one place forward, before the deployment.

**Rationale**:

- The apply is the only step whose repetition removes something: on a deployment with schedules, it deletes the scheduled
  runs (R7). A failure of the schema step now comes before it. The deployment step reads nothing from the product
  database, and the schema step needs nothing from Prefect.
- The object store comes first, because a refused key then leaves the product database and Prefect as they were.
- The work pool comes before the schema, so a Prefect that does not answer is found before the schema changes.

**Failures that can still follow the apply**:

- `deployment-failed`: Prefect refuses the update of the pull steps, or the step reaches its limit of 30 s after Prefect
  received the apply;
- `setup-lock-not-held`: the session of the lock was lost;
- `bootstrap-record-failed`: PostgreSQL refuses the write of the record;
- the process or its host is stopped before the record is written.

**What each start repeats while a setup keeps failing.** Today, `sync-bootstrap` has `restart: "no"`, so the writes are made
once for each `docker compose up`. The Sync API is restarted by Docker, and each start writes again:

- the check object in the bucket, which the setup deletes. When the store refuses the deletion
  (`object-store-access-refused`), one empty object stays for each start under `.infrahub-sync/bootstrap-check`;
- the apply, when the failure follows it. Each apply deletes the scheduled runs of a deployment with schedules, until the
  setup asks Prefect for them, or until Prefect creates them itself after up to about 5 s (R7). A start that falls due in
  between is missed.

The bucket, the work pool and the schema are created once, and later starts find them.

Docker waits up to about 60 s between two starts that fail within a few seconds, and repeats a start that lasted 15 s at
once (R11). From which duration on it stops waiting was not measured. A deployment step that always reaches its limit of
30 s therefore repeats the apply about every 35 s (calculated).
