# Contract: the start sequence of the Sync API, and its failure families

**Specification**: [spec.md](../spec.md) | **Research**: [research.md](../research.md)

This contract applies to `python -m infrahub_sync.service.serve`, the command that the `sync-api` service of
Compose runs. [The bootstrap command](bootstrap-command.md) uses steps 2 to 8, with the differences that its
contract lists.

## Order of the steps

1. The Sync API validates the settings that it reads before the start check, as today: encryption key, worker token,
   CA directory, health settings, accounts and idle period.
2. It computes the setup hash from its settings. This step sends no request and refuses nothing.
3. It opens one connection to PostgreSQL, and reads the bootstrap record and the setup hash.
4. It compares them with its own version, work pool and hash, by the table in
   [data-model.md](../data-model.md#how-a-start-compares-the-record-with-itself):
    - **match**: it closes the connection and continues with step 9;
    - **later version**: it logs both versions and `python -m infrahub_sync.service.bootstrap`, and ends;
    - **otherwise**: it continues with step 5.
5. It validates the settings of the setup (the required settings, the object store client, and the agreement
   between the endpoint and the bundled object store). It then checks, with reads only, that the product
   database is not from an earlier build. A start that matches does none of this, because it must work while
   the object store is stopped.
6. It takes the setup lock on the same connection, reads the record and the hash again, and compares them by the
   same table: a match continues with step 9, and a later version ends the start.
7. It runs the setup steps, in this order:
    1. object store checks and bucket;
    2. work pool;
    3. product schema, on a second connection;
    4. deployment, with its pull steps;
    5. request to create the scheduled runs.
8. It writes the record and the hash in one transaction on the connection that holds the lock, and closes that
   connection, which releases the lock.
9. It builds the application, and then answers HTTP requests. The settings of automatic resume and of adapter files
   are validated here, as today.
10. In the background, it stops the schedules whose owner is disabled or deleted, and matches the schedules. It
    repeats both 60 s after each attempt that failed, until one succeeds. One match at a time runs in a process: the
    requests that change a schedule during a match wait for its end, and share one match that starts after it. A match
    of another process, such as the bootstrap command, can run at the same time.

Before each part of step 7, and before step 8, the process runs one statement on the connection of the lock. When this
statement fails, the setup ends. No transaction stays open on this connection between two steps. The connection is idle
during each step, so the process turns off `idle_session_timeout` for it, when the server has this setting.

When the wait for the lock ends without the lock, the process reads the record and the hash once more. It
continues with step 9 when they match, and otherwise ends with `setup-lock-not-held`.

A process that ends before the transaction of step 8 has written no record. The next start repeats the setup, unless
another process has written a matching record.

## Time limits

Each call of steps 3 to 8 has its own limit, apart from the four cases below. The setup as a whole has none, and can hold
the lock for longer than another process waits for it.

| Call | Limit | What happens at the limit |
|---|---|---|
| PostgreSQL connection | 5 s for each address | The start ends with `product-store-unavailable` |
| PostgreSQL statement | 40 s | The start ends with the family of the step |
| Wait for the lock | 35 s | The process reads the record once more, as described above |
| Object store request | 3 s to connect, 5 s for each read, 3 attempts: 27 s when each answer comes in one read | The start ends with `object-store-unavailable` |
| Work pool step | 10 s | The start ends with `work-pool-unavailable` |
| Deployment step, with its pull steps | 30 s | The start ends with `deployment-failed` |
| Request to create the scheduled runs | 20 s | The error is logged, and the setup continues |

[Research R5](../research.md#r5-the-time-limits-of-the-start) gives the reason for each limit and the sum: 240 s, and
4,800 s with 40 s for each PostgreSQL statement. The sum is not a maximum, because of the four cases below. The Compose
health check allows 170 s. A start in which one service does not answer ends before that, apart from the last three cases.
A longer start continues after Compose reported `sync-api` as unhealthy, and then logs its failure family or serves.

No limit of Infrahub Sync ends these four cases
([research R4](../research.md#r4-each-call-has-its-own-time-limit-and-nothing-ends-the-setup-as-a-whole)):

- **Name resolution.** The resolver gives up after 10 to 20 s for each attempt, and the call then fails with its family.
- **A PostgreSQL server that stops in the middle of a statement, on a host that still answers.** The start waits, and logs
  no failure family, until PostgreSQL runs again or its host closes the connection.
- **A commit that waits for a synchronous standby.** PostgreSQL does not apply the limit of a statement to this wait. It
  reaches only an external PostgreSQL server with synchronous replication.
- **An object store that sends its answer slowly.** The 5 s apply to each read, and not to the whole answer. In a
  measurement, one request took 144 s.

Step 10 has no limit, and is not part of the start.

## Failure families

Every failure of steps 3 to 8 ends the process with exit status 1, except the request to create the scheduled runs: its
error is logged, and Prefect then creates the runs itself.

- **PostgreSQL does not answer, refuses the sign-in, or has no such database, or a read or the schema step fails**:
  `product-store-unavailable`.
- **A required setting is missing** (`INFRAHUB_SYNC_DATABASE_URL`, `INFRAHUB_SYNC_S3_BUCKET`, `PREFECT_API_URL`,
  `INFRAHUB_SYNC_SERVICE_WORK_POOL`): `required-setting-missing`.
- **The stored record cannot be read as a record, or its version is not a PEP 440 version**:
  `bootstrap-record-failed`.
- **The product database is from an earlier build, or several configurations have one name**:
  `product-database-from-earlier-build`.
- **The object store endpoint is malformed, or holds a user name or a password**: `object-store-endpoint-invalid`.
- **The endpoint names `object-store`, and that name does not resolve**: `object-store-endpoint-not-set`. After a restart
  of the Docker host, the cause can also be a container `object-store` that does not run yet.
- **The endpoint does not name `object-store`, and that name resolves**: `bundled-object-store-not-left-out`.
- **Another setting of the object store client is refused**: `object-store-setting-invalid`.
- **The object store does not answer, its certificate is not trusted, or it answers with another error**:
  `object-store-unavailable`.
- **The object store answers 403**: `object-store-access-refused`.
- **The object store answers 501, or accepts a second create-only write**: `object-store-unsupported`.
- **Prefect does not answer, or refuses the sign-in, in the work pool step**: `work-pool-unavailable`.
- **The work pool has another type**: `work-pool-conflict`.
- **The deployment cannot be applied**: `deployment-failed`.
- **The lock was not obtained, or its session was lost before the record was written**: `setup-lock-not-held`.
  This is the only new family. The line before it says which of the two cases applies.
- **The record and the hash cannot be written**: `bootstrap-record-failed`.

A later version ends the start with the fixed message of the start check, `refusing to start:`, and no family. A
refused setting of step 1 ends it with a message that names the variable, as today.

These refusals come in step 9, after the record was written. The next start performs no setup:

- a refused setting of automatic resume or of adapter files, which ends the process as it does today;
- the API token of `admin` or the token of `worker` is the API token of another account;
- an account named `worker` exists that the environment does not manage.

## Failures that can follow the apply

Each apply deletes the scheduled runs of a deployment with schedules, until the setup asks Prefect for them, or until
Prefect creates them itself. When one of the failures below ends a start, the next start applies the deployment again
([research R14](../research.md#r14-the-order-of-the-setup-steps-and-what-a-failed-setup-repeats)), unless another process
has written a matching record. When that process has another version or other settings, a late apply of the first process
can stay in Prefect, and the repair command corrects it
([research R3](../research.md#r3-the-lock-and-the-session-that-holds-it)). The failures are:

- `deployment-failed`, when Prefect refuses the pull steps, or when the step reaches its limit after the apply;
- `setup-lock-not-held`, when the session of the lock is lost;
- `bootstrap-record-failed`, when the record cannot be written;
- a stop of the process or of its host before step 8 ended.

## What the log holds

- Each step of a setup logs one INFO line when it ends, with the texts of today and in the order of step 7. Today, the
  lines are written together after the last step. When Compose reports `sync-api` as unhealthy, the log therefore shows the
  last completed step.
- Two lines differ from today:
    - `schedules handed to the task manager` is logged only by the bootstrap command, after its schedule match;
    - `bootstrap recorded for Sync version <version> and work pool <pool>` follows the write of the record, and the line
      after it gives the time in seconds for which the lock was held.
- A process that waits for the lock logs one line when the wait starts.
- A failure is one line, `refused: <failure family>`. A line before it can name a setting, a table, a configuration or a
  class of error, as today. When a Prefect step reaches its limit, this line names the step and the limit in seconds. No
  line holds a credential, an address or the text of a provider.
- The refusal of a later version keeps the text `the bootstrap record names`.
- A failed attempt of step 10 is a debug line when its failure is the one of the attempt before. Otherwise it is an
  error line when the product store failed or the error is unexpected, and a warning when a call to Prefect failed or
  Prefect holds no deployment. When the Prefect deployment is missing, the warning names
  `python -m infrahub_sync.service.bootstrap`. One INFO line reports the success after a failure.

## Processes that keep the read-only check

`uvicorn --factory`, which `dev.api` uses, and the worker call `check_bootstrap_record`. It compares the Sync version and
the work pool, ignores the setup hash and writes nothing. Step 10 also runs under `uvicorn --factory`, because it
belongs to the application.
