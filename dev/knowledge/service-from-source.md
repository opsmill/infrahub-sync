# Run the Sync service from source

Contributors run the Sync API and a Sync worker from a repository checkout. This page holds the steps that the customer reference for the Sync HTTP API no longer carries: installing the service profile, deploying the service flow, starting a worker and starting the API. A Docker Compose installation does all of this for you; see the deployment pages of the documentation.

## Install the service profile

The service profile requires Python 3.11 or later. Install it from a repository checkout on
the API host and on every worker that can run its deployment:

```bash
uv sync --extra dev --extra prefect --extra service
```

The profile directly installs FastAPI, HTTPX, Uvicorn, Prefect 3.8.6, Psycopg, and Boto3.
The NetBox and Nautobot client libraries are not part of it: the locks of the NetBox and Nautobot
adapters name them, and a worker installs them with the adapter. The profile no longer names
`prometheus-client`, but Prefect requires it, so the profile still installs it and the lock of the
Prometheus adapter does not name it. On Python 3.11 to 3.13 the `dev`
extra installs `infrahubctl`; the `service` extra and the image do not. The OpsMill
Prefect Extras integration ships with the package itself as a vendored copy of upstream
commit `97465e75137f6121d0377cd637383cfb3530d734`. The base installation does not import
any of these modules. Ordinary CLI and Python API imports remain Prefect-free.

You also need:

- a Prefect API and an existing process work pool;
- a Sync worker that takes runs from that work pool;
- PostgreSQL for product records; and
- an S3-compatible bucket for immutable artifacts.

The API and worker each create a process-local client from the same PostgreSQL/S3 settings.
They share durable records and artifacts through those services, not through a product filesystem.
S3 credentials use Boto3's standard credential-provider chain.

## Deploy the service flow

Set the work pool name, then apply the service deployment:

```bash
export PREFECT_API_URL="http://127.0.0.1:4200/api"
export INFRAHUB_SYNC_SERVICE_WORK_POOL="sync-process-pool"
python -m infrahub_sync.service.deploy
```

The command validates and applies `infrahub-sync-service/run` through OpsMill Prefect
Extras, then drives the deployment's pull steps to empty. It does not create a work pool
or start a worker.

Apply the deployment again each time you install a new release, before that release's Sync API
serves. The Sync API or the bootstrap command of the new release does this as part of the setup
described below. A release can change the definition of the deployment, which
`deployment_definition()` in `infrahub_sync/service/deploy.py` holds: the entry point of the flow,
the tags and the pull steps. It holds no list of the parameters that the flow accepts.

The setup creates the bucket and the work pool when they are missing, initializes the product
schema, applies this deployment, and writes the bootstrap record as its last step. A Sync API that
you start with `python -m infrahub_sync.service.serve` runs it before it serves, when the record or
the hash of the settings does not match. It refuses to start when the record names a later Sync
version.
[When the Sync API sets up the deployment](../../docs/docs/deploy/install/install.mdx#setup-at-the-start)
lists the settings that the hash covers, and
[ADR 0077](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0077-the-sync-api-sets-up-its-own-deployment-when-it-starts.md)
gives the reasons.

The worker, and a Sync API that you start with `uvicorn --factory`, as `dev.api` does, never run the
setup. They read the bootstrap record when they start, and refuse to start until it names their Sync
version and work pool. `python -m infrahub_sync.service.deploy` does not write that record. To run
the setup without `infrahub_sync.service.serve`, run `python -m infrahub_sync.service.bootstrap` with
the same database, object store and Prefect settings as the Sync API. It runs the whole setup
whatever the record holds, and then makes the Prefect schedules match the stored ones. When no process
of your deployment runs `infrahub_sync.service.serve`, run the command again each time you install a
new release or change the work pool.

The deployment's entrypoint is the installed module path
`infrahub_sync.service.flow.service_sync_run`. A worker resolves it by importing the
installed `infrahub-sync` distribution, so it needs no repository checkout, no declared
working directory, and no source-pull step. Applying the deployment removes any pull step
an earlier release installed; without that, workers would keep entering a source tree
that need not exist on their host. Install the same `infrahub-sync` version on every
worker.

## Start service workers

Start each worker through the service entry point. The work pool must already exist, and a setup
of this release must have written the bootstrap record for this work pool. So first
[start the Sync API](#start-the-api), or run the bootstrap command:

```bash
python -m infrahub_sync.service.worker \
  --pool "$INFRAHUB_SYNC_SERVICE_WORK_POOL"
```

Each invocation generates a new UUID-suffixed worker name. After its Prefect heartbeat,
the worker reads the exact Worker record for that name and work pool and records the
server-issued UUID as its Prefect backend identity. Prefect 3.8.6 passes that identity
to each `ProcessJobConfiguration` and injects `PREFECT__WORKER_ID` into that worker's
flow-run child. The deployment stores no worker identity.

A restarted process generates a new name and resolves its current server Worker UUID.
It does not reuse an identity from the previous process.

Plan, verify, apply, and sync share no Sync filesystem. Each stage creates its own
private scratch directory, hands the next stage what it needs through internal artifacts
in the product store, and releases the directory when it ends. An apply therefore runs on
any worker, including one that never saw the plan: it resolves the plan from the run's
internal checkpoint and refuses if that checkpoint is missing, oversized, corrupt,
digest-mismatched, or another run's.

Use this entry point for every worker eligible to run the service deployment; manually
named or standard Prefect process workers are outside the supported topology.

The worker does not poll for runs until its heartbeat is complete and the pool returns
exactly one online record with its name, work pool, and a standard UUID string. An
absent, malformed, offline, wrong-pool, or ambiguous record keeps polling disabled and
fails with fixed, value-free text.

Configure the worker environment before it starts:

| Variable | Requirement |
| --- | --- |
| `PREFECT_API_URL` | Prefect API used by the deployment and worker. |
| `INFRAHUB_SYNC_DATABASE_URL` | Non-empty PostgreSQL connection string accepted by Psycopg for product records. |
| `INFRAHUB_SYNC_S3_BUCKET` | Non-empty bucket for immutable product artifacts. |
| `INFRAHUB_SYNC_S3_PREFIX` | Optional object-key prefix; defaults to `infrahub-sync`. |
| `INFRAHUB_SYNC_S3_ENDPOINT_URL` | Optional absolute `http` or `https` URL with no userinfo. The value reaches Boto3 unchanged; Boto3 owns any narrower SDK compatibility. |
| `INFRAHUB_SYNC_S3_REGION` | Optional region passed to Boto3. |
| `INFRAHUB_SYNC_S3_ADDRESSING_STYLE` | Optional: `path` puts the bucket in the request path, `virtual` in the host name. Unset, it is `path` when an endpoint URL is set, and Boto3 chooses when none is. Any other value stops the process. |
| `INFRAHUB_SYNC_CA_DIRECTORY` | Optional directory of PEM CA certificate files, named `*.pem` or `*.crt`, that the process trusts next to the public roots of `certifi`. A file that holds a private key or is not a readable certificate stops the process. See [Trust a private certificate authority](../../docs/docs/deploy/install/private-ca.mdx#trust-a-private-certificate-authority). |
| `INFRAHUB_SYNC_SERVICE_WORK_POOL` | Name of the existing Prefect pool used by the deployment, worker, and API reconciliation. It is never returned by the API. |
| `INFRAHUB_SYNC_RUN_ADMISSION_TTL_SECONDS` | Optional decimal integer from 1 through 86400; defaults to 300. An unclaimed execution becomes abandoned at this inclusive deadline. |
| `PREFECT_WORKER_QUERY_SECONDS` | Prefect worker polling interval. It must be a finite positive decimal no greater than 3600; the API derives its liveness thresholds from the same value. |
| `INFRAHUB_SYNC_API_URL` | Address of the Sync API, for example `http://sync-api:8000`. An `http://` or `https://` address with a host and no user name or password. The worker asks this address for the stored credential values of each stage. |
| `INFRAHUB_SYNC_WORKER_TOKEN` | Token of the `worker` account, the same value as on the Sync API. See Stored credentials in the Sync HTTP API reference. |

The worker reads no token, username or password of a source or a destination from its
environment for a registered sync configuration, and adapter URL variables such as `NETBOX_URL` do not
replace the declared URLs. No `INFRAHUB_SYNC_CREDENTIAL_*` variable is read.

The service flow accepts exactly eight bounded parameters:

| Parameter | Type | Purpose |
| --- | --- | --- |
| `run_id` | `str` | API-created Sync run identity. |
| `stage` | `plan`, `verify`, `apply`, or `sync` | Execution stage accepted by the API. |
| `config_id` | `str` or `null` | Registered configuration identity. |
| `registry_version` | `int` or `null` | Immutable version of the registered configuration. |
| `configuration_checksum` | `str` or `null` | Checksum bound to the registered sync configuration. |
| `branch` | `str` or `null` | Optional Infrahub branch. |
| `expected_checksum` | SHA-256 string or `null` | Reviewed checksum required by `apply`. |
| `confirm_writes` | `bool` | Required for `apply` and composed `sync`. |

`config_id`, `registry_version`, and `configuration_checksum` must all be present. The worker
refuses an execution when any of them is `null`, and it refuses a run that has no registered
configuration, before it reads the source or the destination.

The API rejects configured secret values in flow-bound request fields. Credentials,
endpoints, adapter instances, and filesystem paths are never flow parameters.

## Start the API

Set the same durable-store contract used by the worker and start Uvicorn through the packaged
entry point:

```bash
export PREFECT_API_URL="http://127.0.0.1:4200/api"
export INFRAHUB_SYNC_DATABASE_URL="postgresql://sync:replace-me@postgres/infrahub_sync"
export INFRAHUB_SYNC_S3_BUCKET="infrahub-sync-artifacts"
export INFRAHUB_SYNC_S3_PREFIX="infrahub-sync"
export INFRAHUB_SYNC_SERVICE_HOST="127.0.0.1"
export INFRAHUB_SYNC_SERVICE_WORK_POOL="sync-process-pool"
python -m infrahub_sync.service.serve
```

When the deployment is not set up for this Sync version and these settings, the command first runs the
setup, which needs `INFRAHUB_SYNC_SERVICE_WORK_POOL`. When a step of the setup fails, the command logs
`refused: <name>` and exits with status 1.
[Failures of the setup at the start of the Sync API](../../docs/docs/deploy/troubleshoot.mdx#failures-of-the-setup-at-the-start-of-the-sync-api)
gives the action for each name.

:::warning A product database created by an earlier version is not upgraded

Startup creates the tables, indexes and constraints of the product database when they are
missing. It does not add a column to a table that already exists, so a table that an earlier
version created keeps the columns of that version.

Start this version on an empty database. On a database that an earlier version created,
startup fails, or a later request fails, when it reaches a missing column. The runs,
configurations and audit events in the earlier database are not copied to the new one.

Several processes can start at the same time on the same database, whether it is empty or
already has the tables.

:::

Also export `INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD`, and optionally
`INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN`, as Accounts and API tokens in the Sync HTTP API reference
describes. Without the password, the API does not start.

Also export `INFRAHUB_SYNC_ENCRYPTION_KEY` (32 bytes, base64-encoded) and
`INFRAHUB_SYNC_WORKER_TOKEN`. Without either, the API does not start, and the message names the
missing variable. A value that is not accepted stops the start in the same way: a key that is
not base64 or not 32 bytes, or a worker token that breaks the rules of the `admin` token or
equals it. No message holds a value.

The server listens on port `8000`. Its host defaults to `127.0.0.1`. Put TLS and any
network access controls at your ingress boundary. Accounts and tokens authenticate the callers
of the application. They do not replace transport security.

Open `http://127.0.0.1:8000/api/docs`, select **Authorize**, and enter an API token or a
session token without the `Bearer` prefix. Swagger UI adds the complete `Authorization` header.
