# Contract: the start sequence of the Sync API, and the failure family of each error

**Specification**: [spec.md](../spec.md) | **Research**: [research.md](../research.md)

This contract applies to `python -m infrahub_sync.service.serve`, the command that the `sync-api` service of
Compose runs. [The bootstrap command](bootstrap-command.md) uses the same sequence, with two differences.

## Order of the steps

1. The Sync API validates its own settings, as today: encryption key, worker token, CA directory, health
   settings, accounts.
2. It computes the setup hash from its settings. This step sends no request and refuses nothing.
3. It waits for PostgreSQL. On the first connection that answers, it reads the bootstrap record and the
   setup hash. It closes this connection after step 6.
4. It compares them with its own version, work pool and hash, by the table in
   [data-model.md](../data-model.md#how-a-start-compares-the-record-with-itself):
    - **match**: it continues with step 11;
    - **later version**: it logs both versions and `python -m infrahub_sync.service.bootstrap`, and ends;
    - **otherwise**: it continues with step 5.
5. It validates the settings of the setup: the required settings, the object store client, and the
   agreement between the endpoint and the bundled object store. A start that matches does not validate
   them, because it must work while the object store is stopped.
6. It checks, with reads only, that the product database is not from an earlier build.
7. It waits for the object store, then for Prefect.
8. It opens a new connection, takes the setup lock on it, and reads the record and the hash again. When they
   now match, it closes the connection and continues with step 11.
9. It runs the setup steps in the order of today: object store checks and bucket, work pool, deployment,
   product schema, schedule match, creation of the scheduled runs.
10. It writes the record and the hash in one transaction on the connection that holds the lock, and closes
    that connection, which releases the lock.
11. It builds the application, and then answers HTTP requests.

No transaction stays open on the connection of the lock between two steps.

When the wait for the lock ends without the lock, the process reads the record and the hash once more. It
continues with step 11 when they match, and otherwise ends with `setup-lock-not-held`.

A process that ends before step 10 has written no record, so the next start repeats the setup.

## Time limits

| Steps | Limit | Family reported when the limit is reached |
|---|---|---|
| 3 to 7, together | 60 s | The family of the service that did not answer, or of the check that was running |
| 8 | 40 s, of which 35 s for the wait for the lock | `setup-lock-not-held` |
| 9 and 10, together | 30 s | The family of the step that was running |

Between two attempts of a wait, the process pauses for 2 s. It starts no attempt in the last 10 s of the
60 s. A single attempt normally takes less than 10 s. It can take longer when a name server does not
answer, and the process then ends at 60 s.
[Research R5](../research.md#r5-the-time-limit-of-each-call-and-of-each-phase) gives the limit of each call and
the arithmetic of the whole start.

## Errors before the lock: wait or refuse

"Wait" means that the process tries again until the limit, then ends with the family. "Refuse" means that
the process ends with the family as soon as it finds the error.

### PostgreSQL

| Condition | Result | Failure family |
|---|---|---|
| `INFRAHUB_SYNC_DATABASE_URL` is missing | Refuse | `required-setting-missing` |
| `INFRAHUB_SYNC_DATABASE_URL` is not a PostgreSQL connection string | Refuse | `product-store-unavailable` |
| The connection fails: name, port, time limit, sign-in, missing role or database | Wait | `product-store-unavailable` |
| A read fails without an SQLSTATE, or with class `08`, class `53`, `57014` or `57P01` to `57P05` | Wait | `product-store-unavailable` |
| A read fails with another SQLSTATE | Refuse | `product-store-unavailable` |
| The stored record cannot be read as a record, or its version is not a PEP 440 version | Refuse | `bootstrap-record-failed` |
| The product database is from an earlier build, or several configurations have one name | Refuse | `product-database-from-earlier-build` |

### Object store

| Condition | Result | Failure family |
|---|---|---|
| `INFRAHUB_SYNC_S3_BUCKET` is missing | Refuse | `required-setting-missing` |
| The endpoint is malformed, or holds a user name or a password | Refuse | `object-store-endpoint-invalid` |
| Another setting of the client is refused, for example half of a key pair | Refuse | `object-store-setting-invalid` |
| No credential is found (`NoCredentialsError`, `PartialCredentialsError`) | Refuse | `object-store-setting-invalid` |
| The endpoint names `object-store`, and that name does not resolve | Refuse | `object-store-endpoint-not-set` |
| The endpoint does not name `object-store`, and that name resolves | Refuse | `bundled-object-store-not-left-out` |
| The certificate is not trusted (`SSLCertVerificationError` in the wrapped errors) | Refuse | `object-store-unavailable` |
| Another botocore `ConnectionError` or `HTTPClientError`: name, port, time limit, closed connection, TLS | Wait | `object-store-unavailable` |
| `ClientError` with status 408, 429 or 5xx, except 501 | Wait | `object-store-unavailable` |
| `ClientError` with status 403 | Refuse | `object-store-access-refused` |
| `ClientError` with status 501 | Refuse | `object-store-unsupported` |
| `ClientError` with status 404 | The store answers: the bucket is absent, and step 9 creates it | None |
| `ClientError` with another status, or any other error | Refuse | `object-store-unavailable` |

### Prefect

| Condition | Result | Failure family |
|---|---|---|
| `PREFECT_API_URL` or `INFRAHUB_SYNC_SERVICE_WORK_POOL` is missing | Refuse | `required-setting-missing` |
| The URL is not accepted by the HTTP client (`InvalidURL`, `UnsupportedProtocol`) | Refuse | `work-pool-unavailable` |
| The certificate is not trusted (`SSLCertVerificationError` in the wrapped errors) | Refuse | `work-pool-unavailable` |
| Another `httpx.TransportError`: name, port, time limit, closed connection | Wait | `work-pool-unavailable` |
| `GET /ready` answers a status other than 2xx | Wait | `work-pool-unavailable` |

`GET /ready` needs no sign-in, so a refused `PREFECT_API_AUTH_STRING` is found in step 9.

## Failure families from the lock on: an error ends the setup

- **The connection of the lock cannot be opened**: `product-store-unavailable`.
- **The lock was not obtained, or its session was lost before the record was written**:
  `setup-lock-not-held`. This is the only new family. The line before it states which of the two cases
  applies.
- **Object store checks and bucket**: the families of today, which are `object-store-unavailable`,
  `object-store-access-refused` and `object-store-unsupported`.
- **Work pool**: `work-pool-unavailable`, or `work-pool-conflict` for a pool of another type.
- **Deployment**: `deployment-failed`.
- **Product schema**: `product-store-unavailable`, or `product-database-from-earlier-build`.
- **Schedule match**: `schedules-not-matched`.
- **Record and hash**: `bootstrap-record-failed`.

One failure does not end the setup, as today: when Prefect refuses the request that creates the scheduled
runs, the error is logged, and Prefect creates the runs itself.

## What the log holds

- Each step of a setup logs one INFO line, with the texts of today. `bootstrap recorded for Sync version
  <version> and work pool <pool>` is the last one.
- A process that waits logs one line when it starts to wait for a service, with the name of the service and
  the time limit, and one line when the service answers. It does not log each attempt.
- A failure is one line, `refused: <failure family>`. A line before it can name a setting, a table, a
  configuration or a class of error. No line holds a credential, an address or the text of a provider.
- The refusal of a later version keeps the text `the bootstrap record names`.
- The exit status is 1.

## Processes that keep the read-only check

`uvicorn --factory`, which `dev.api` uses, and the worker call `check_bootstrap_record`. It compares the Sync
version and the work pool, ignores the setup hash, waits for nothing and writes nothing.
