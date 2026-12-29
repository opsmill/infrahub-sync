# Contract: the start sequence of the Sync API, and its failure families

**Specification**: [spec.md](../spec.md) | **Research**: [research.md](../research.md)

This contract applies to `python -m infrahub_sync.service.serve`, the command that the `sync-api` service of
Compose runs. [The bootstrap command](bootstrap-command.md) uses steps 2 to 8, with the differences that its
contract lists.

## Order of the steps

1. The Sync API validates its own settings: encryption key, worker token, CA directory, health settings,
   accounts, automatic resume, adapter files and package indexes.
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
7. It runs the setup steps: object store checks and bucket, work pool, deployment, request to create the
   scheduled runs, product schema.
8. It writes the record and the hash in one transaction on the connection that holds the lock, and closes that
   connection, which releases the lock.
9. It builds the application, and then answers HTTP requests.
10. In the background, it stops the schedules whose owner is disabled or deleted, and matches the schedules. It
    repeats both 60 s after each attempt that failed, until one succeeds.

No transaction stays open on the connection of the lock between two steps.

When the wait for the lock ends without the lock, the process reads the record and the hash once more. It
continues with step 9 when they match, and otherwise ends with `setup-lock-not-held`.

A process that ends before the transaction of step 8 has written no record, so the next start repeats the setup.

## Time limits

| Steps | Limit | Failure family when the limit is reached |
|---|---|---|
| 3 to 5 | 20 s | `product-store-unavailable`, or `object-store-unavailable` during the check of the endpoint |
| 6, until the lock is obtained or the wait has ended | 40 s, of which 35 s for the wait | `setup-lock-not-held` |
| 6, from the moment when the lock is obtained, to 8 | 30 s | The family of the step that is running |

The process ends at the limit. A line before the failure family names the step and the limit in seconds.
[Research R5](../research.md#r5-the-time-limits-of-the-start) gives the limit of each call and the arithmetic of the
whole start. Step 10 has no limit, and is not part of the start.

## Failure families

Every failure of steps 3 to 8 ends the process with exit status 1.

- **PostgreSQL does not answer, refuses the sign-in, or has no such database, or a read fails**:
  `product-store-unavailable`.
- **A required setting is missing** (`INFRAHUB_SYNC_DATABASE_URL`, `INFRAHUB_SYNC_S3_BUCKET`, `PREFECT_API_URL`,
  `INFRAHUB_SYNC_SERVICE_WORK_POOL`): `required-setting-missing`.
- **The stored record cannot be read as a record, or its version is not a PEP 440 version**:
  `bootstrap-record-failed`.
- **The product database is from an earlier build, or several configurations have one name**:
  `product-database-from-earlier-build`.
- **The object store endpoint is malformed, or holds a user name or a password**: `object-store-endpoint-invalid`.
- **The endpoint names `object-store`, and that name does not resolve**: `object-store-endpoint-not-set`.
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

One failure does not end the setup: when Prefect refuses the request that creates the scheduled runs, the error is
logged, and Prefect creates the runs itself.

A later version ends the start with the fixed message of the start check, `refusing to start:`, and no family. A
refused setting of step 1 ends it with a message that names the variable. Three refusals come in step 9, after the
record was written, because they need the product database: the API token of `admin` or the token of `worker` is the API
token of another account, or an account named `worker` exists that the environment does not manage.

## What the log holds

- Each step of a setup logs one INFO line, with the texts of today. The line `schedules handed to the task manager` is
  the exception: only the bootstrap command logs it, after its schedule match. `bootstrap recorded for Sync version
  <version> and work pool <pool>` follows the write of the record, and the line after it gives the time in seconds
  for which the lock was held.
- A process that waits for the lock logs one line when the wait starts.
- A failure is one line, `refused: <failure family>`. A line before it can name a step, a limit, a setting, a table, a
  configuration or a class of error. No line holds a credential, an address or the text of a provider.
- The refusal of a later version keeps the text `the bootstrap record names`.
- A failed attempt of step 10 is a warning when its failure differs from the one of the attempt before, and a
  debug line otherwise. When the Prefect deployment is missing, the warning names
  `python -m infrahub_sync.service.bootstrap`. One INFO line reports the success after a failure.

## Processes that keep the read-only check

`uvicorn --factory`, which `dev.api` uses, and the worker call `check_bootstrap_record`. It compares the Sync version and
the work pool, ignores the setup hash and writes nothing. Step 10 also runs under `uvicorn --factory`, because it
belongs to the application.
