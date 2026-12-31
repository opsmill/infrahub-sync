---
title: "Repository tour"
---

## Repository tour

> Part of: Develop > Knowledge | Related: [Sync architecture](sync-architecture.md), [The shared execution surface](execution-surface.md), [Testing tiers](../guidelines/testing-tiers.md)

Find the module responsible for a change, from CLI requests to worker execution and
stored results. For service components and the registered-run lifecycle, start with
[Sync architecture](sync-architecture.md); for the test suite to run, see
[Testing tiers](../guidelines/testing-tiers.md).

The module inventory was verified on 2026-09-16 against
[`61b6a1b`][src-revision]. Inventory links retain that revision; the execution trace
below links to the released [`f98a845`][route-revision] source. The modules of the registered
adapters (specification 031) were added on 2026-11-26 from the code of that specification. They do
not exist at the pinned revision, so they are named by path without a link.

### Execution routes {#the-one-boundary-to-hold-on-to}

| Route | Purpose | Modules |
|---|---|---|
| Registered V3 execution | Register a sync configuration with the Sync API, plan, review and apply destination writes. | [`infrahub_sync/service/`][src-infrahub-sync-service], [`infrahub_sync/product_store/`][src-infrahub-sync-product-store], [`infrahub_sync/configuration/`][src-infrahub-sync-configuration] |
| Internal generation and local plugins | Render DiffSync modules and load filesystem adapters during adapter development. | [`infrahub_sync/generator/`][src-infrahub-sync-generator], [`infrahub_sync/plugin_loader.py`][src-infrahub-sync-plugin-loader-py] |
| Direct Prefect planning (retired in 3.0) | Refuse every request. Before, it ran a read-only plan for a configuration in a local directory, without the Sync API. | [`infrahub_sync/orchestration/flow.py`][route-direct-flow], [`run_remote_request`][route-remote-request] |

A fourth category is historical evidence — archived specifications and decision records under
`dev/`. It documents why the code is shaped this way; it is not a description of current
behavior.

### The command-line client and its HTTP client

- [`infrahub_sync/cli.py`][src-infrahub-sync-cli-py] — the Typer entry point. It is a client of
  the Sync HTTP API: it constructs no HTTP request itself and reads neither the source system
  nor a local plan file. `configs convert` is the exception: it reads a v1 or v2 `config.yml`
  and writes a sync configuration on the machine where it runs. It reads the declaration of the source
  adapter from the Sync API, the declaration of the active version, through
  `configuration/conversion_declarations.py`. With `--live-schema` it also reads the destination
  Infrahub schema without a token, through `configuration/conversion_live_schema.py`.
- [`infrahub_sync/client/`][src-infrahub-sync-client] — the only place that builds Sync API requests.
  `client.py` holds the synchronous client, `models.py` its typed request and response shapes,
  and `errors.py` its error taxonomy.
- `infrahub_sync/cli_accounts.py` — the commands of the local accounts: `login`, `logout`,
  `password`, and the `tokens` and `accounts` groups. `cli.py` calls its `register` once; the
  module imports nothing from `cli.py`. It never takes a password as an argument: it reads it from
  a prompt without echo, or from standard input with `--password-stdin`.
- `infrahub_sync/cli_credentials.py` — the `credentials` group for stored credentials: `list`,
  `show`, `create`, `set`, `describe` and `delete`. `cli.py` calls its `register` once, with the same helpers
  as the account commands. It never takes a value as an argument: it reads it from a prompt without
  echo, or from standard input with `--token-stdin` or `--password-stdin`, and it prints no value.
- `infrahub_sync/cli_adapters.py` — the `adapters` group: `list`, `show`, `history`, `install` and the
  `sources` subgroup. `cli.py` calls its `register` once; the module imports nothing from `cli.py`.
  Every command is a client of the Sync API.
- `infrahub_sync/cli_session.py` — the session file that `login` writes: `sessions.json` in the
  directory that `typer.get_app_dir("infrahub-sync")` returns, mode `0600`, one session token and
  account name for each normalized Sync API address. It needs no `service` extra, so it works in
  the base install. The lookup is
  in the CLI, not in `SyncClient`, so a script that uses the client as a library reads no file.

The command surface is `configs` (including the local `configs convert`), `runs`, `plan`,
`verify`, `sync`, `apply`, `events`, `whoami`, `login`, `logout`, `password`, `tokens`,
`accounts`, `credentials`, `schedules`, `demo` and `adapters`. See the
[CLI reference](../../docs/docs/reference/cli.mdx) for every option.

To trace a registered run from a CLI command to execution, follow these modules:

| Stage | Module and action |
|---|---|
| CLI command | [`cli.py`][route-cli] calls `SyncClient` to submit a plan, sync or apply request. |
| HTTP request | [`client/client.py`][route-client] sends the request to the Sync API and reads run, plan and result resources. |
| Service submission | [`service/app.py`][route-api] handles HTTP requests; [`service/service.py`][route-service] records and submits work through [`service/orchestration.py`][route-orchestration] to Prefect. |
| Worker execution | The process worker executes [`service/flow.py`][route-flow], which resolves the registered configuration and calls the core plan, verify and apply operations. |
| Core operation | [`execution.py`][route-execution] executes each operation. Registered `sync` composes plan, verify and apply in the service flow. |

The CLI reads results through the API. For the execution stages and retained records,
see [the registered-run lifecycle](sync-architecture.md#one-registered-run).

### Configuration admission

`infrahub_sync/configuration/` decides what a registered sync configuration is allowed to declare. It
performs no I/O against a source or destination unless a caller explicitly opts in: to the
destination-schema checks, or to the schema read of `configs convert --live-schema`.

| Module | Owns |
|---|---|
| `models.py` | The sync configuration envelope, its parser, and the finding type |
| `capabilities.py` | `AdapterConfigurationCapabilities`, built from an adapter's declaration; `DeclarationSource`, which a caller gives each reader of adapter facts; the declarations of the Sync package (`PACKAGED_DECLARATIONS`); and the code that Sync selects by adapter name (`ADAPTER_CODE`), which only the Infrahub adapter has |
| `infrahub_lineage.py` | The parser and validator for an Infrahub destination's `source`, `owner` and `protect` settings |
| `validation.py` | The finding-producing checks and their fixed execution order |
| `credentials.py` | How an adapter selects a credential setting at run time (`select_runtime_credential`, which reads no environment variable for a registered sync configuration), and how a declared setting name is rendered into a diagnostic |
| `credential_admission.py` | The check that each stored credential a block names exists and holds the fields the block needs (`credential-not-found`, `credential-field-missing`, `credential-method-unknown`). It reads no store and no value |
| `removed_credential_format.py` | The refusal of the removed `credentials` block and `$credential` references, and its fixed texts |
| `stored_configuration.py` | `parse_stored_sync_configuration`: reads the content of a stored version, ignores the empty `credentials` block that an earlier build wrote, and returns the checksum of the content as stored |
| `schema_validation.py` | The opt-in destination-schema checks |
| `warnings.py` | Intentional omissions and unqualified optional features |
| `runtime.py` | Runtime resolution, including the effective destination branch |
| `conversion.py` | `configs convert`: the pure conversion of a v1 or v2 `config.yml` into a sync configuration, and the tables of what v2 read from the environment |
| `conversion_authentication.py` | Which credential settings each v2 authentication method used, so the stored credential that a converted block names needs only those fields |
| `conversion_credentials.py` | The name of the stored credential that a converted block names, and the report entry that says which credential to create, with which fields and which command |
| `conversion_declarations.py` | `configs convert`: the declaration of the source adapter, read from the active version of the adapter in the Sync API; the Infrahub adapter's from the Sync package |
| `conversion_live_schema.py` | `configs convert --live-schema`: the destination-schema read without a token, and the fill of an unmapped IP namespace with `default` |
| `conversion_report.py` | The text of the conversion report, the refusals and the next steps |

[Configuration foundation](configuration-foundation.md) explains the declared identity,
the `credential` key of a block and the connection-free capability declaration in full.
`capabilities.py` also holds `credential_field_map`, which says which stored field fills which
setting of each adapter.

### The Sync service and its worker

`infrahub_sync/service/` is the optional service extra. It holds the FastAPI application
(`app.py`, `serve.py`, `config_routes.py`), authentication (`auth.py`), the Prefect worker and
deployment (`worker.py`, `deploy.py`, `orchestration.py`, `flow.py`), liveness and checkpoint
policy (`liveness.py`, `checkpoints.py`), per-stage scratch directories (`scratch.py`), the
write guard (`apply_guard.py`), artifact storage (`storage.py`), the one-shot start-up job of
the Compose deployment (`bootstrap.py`) and the trust of the operator's CA certificates
(`trust_store.py`). `prefect_server.py` holds
`create_prefect_app`, the application factory that the root `docker-compose.yml`, the
development stack's `development/docker-compose.yml` and the copy that
`infrahub_sync.testcontainers` ships (`infrahub_sync/testcontainers/docker-compose.yml`) pass to uvicorn. These stacks run the Prefect server from the Sync image, so they need no
separate Prefect image.

Two facts about it are often missed:

- Each stage creates its own private scratch directory. The service reads no shared cache
  location.
- It resolves its flow as an installed module, so it declares no working directory and needs
  no source tree.

[The configuration write guard](apply-guard.md) covers the advisory lock that serializes one
configuration's writes.

The local accounts live in these service modules
([ADR 0049](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0049-sign-in-uses-local-accounts-and-the-environment-defines-admin.md),
[ADR 0050](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0050-a-record-holds-an-account-identifier-and-a-deletion-empties-the-account-row.md)):

- `auth.py` resolves the caller of each request. `StoreAccountResolver` reads the SHA-256 digest
  of the bearer value (an API token `ifs_pat_…`, a session token `ifs_ses_…` or the token of
  `admin`) in the product store, with its account, for every request, and caches nothing.
  `Principal.actor` holds the account identifier and `Principal.name` the account name.
  `apply_admin_account` makes the `admin` account match the environment at start.
- `credentials.py` hashes and verifies passwords with `hashlib.scrypt`, makes token and session
  values, computes their digests, limits the password checks and hashes that run at the same
  time (`VerificationGate`), and lets one password check for each account name run at a time in
  the process (`one_check_per_name`).
- `settings.py` also reads `INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD`,
  `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN` and `INFRAHUB_SYNC_SESSION_IDLE_SECONDS`. `serve.py`
  applies the `admin` variables, then removes the password variable from the environment of the
  process.
- `account_routes.py` declares the routes `/auth/sign-in`, `/auth/sign-out`, `/accounts…`,
  `/me/password` and `/me/tokens`; each calls one function of `account_actions.py`, which holds
  the requests, the answers, the rights and the audit events of the account actions.
- `presentation.py` holds `AccountNameMiddleware`, which replaces the account identifiers in
  every JSON answer, replayed answers included, with the account name, or with
  `Deleted account <short identifier>`.

[Local accounts and sign-in](local-accounts.md) describes how these modules work together, with
the CLI session file and the sign-in pages of the web interface.

Six service modules carry what a run tells the operator:

- `failure_cause.py` builds the stage failure record: it classifies the error into a
  `failure_type` and copies a fixed set of fields of typed errors (system, Infrahub error code,
  node kind, attribute, record, field). It never copies `str(exc)`; an error class missing from
  its classification table becomes `internal_error`. ADR 0021 records why.
- `run_artifact.py` builds the markdown artifact the worker publishes on each Prefect flow run,
  including the left-out and problem counts and the review commands of a plan that leaves out
  records.
- `read_progress.py` stores the read state of the source and of the destination while a `plan`
  or `sync` stage runs, and derives the `reads` field of the run response from the stored
  documents. The engine side of the report is `infrahub_sync/potenda/read_progress.py`.
- `events.py` builds the event of a request, a configuration change or a stage result, and its
  type (`infrahub_sync.run.accepted`, `infrahub_sync.run.planned` and the others). The store
  saves the event of an accepted request or a stage result in the transaction that saves the
  answer or the result. ADR 0033 records why, and which events are saved by a call of their own.
- `run_log.py` keeps the lines that Sync wrote out of a run's Prefect log, for
  `GET /runs/{run_id}/logs`. [How the Sync API reads a run's log](orchestration-prefect.md#how-the-sync-api-reads-a-runs-log)
  describes it.
- `flow.py` also stops a `sync` whose plan leaves out records, after the plan checkpoint and
  before any write. The stage result carries a `failure` with `failure_type:
  left_out_review_required`, and the store releases the run's write admission in the same
  commit (`release_write_admission` in `product_store/models.py`).

Five service modules carry the schedules of spec 021. There is no scheduling loop: Prefect's
scheduler creates the flow runs, and [A scheduled run](sync-architecture.md#a-scheduled-run)
describes the path of one start.

- `schedules.py` holds `ScheduleService`, the application service of the schedule routes, and
  `match_prefect_schedules`, the step that makes the Prefect schedules of the deployment
  `infrahub-sync-service/run` match the stored schedules. The API process runs that step after
  each schedule request and at start-up, and `bootstrap.py` runs it too. `ScheduleService` takes
  the set of write targets that the build can run; `serve.py` passes
  `DELIVERED_SCHEDULE_WRITE_TARGETS`, which holds both write targets, `branch-review` and
  `default-branch`, in this build. A write target outside that set is refused with
  `schedule-setting-not-available`, before the configuration is read.
- `schedule_routes.py` holds the FastAPI routes under `/schedules`.
- `schedule_cadence.py` validates a cron expression and a time zone, and computes start times,
  with the server-side `CronSchedule` of the installed Prefect, the class that Prefect's
  scheduler uses.
- `schedule_admission.py` decides whether one start of a schedule runs: missed and late starts,
  a version that can no longer be run, the overlap policy, and the earlier proposed changes of
  branch review. It derives the branch name of a run with branch review
  (`branch_review_branch`). The worker calls it from `flow.py` for a flow run that carries
  `schedule_id`.
- `branch_review.py` creates and deletes the branch of a scheduled run, and opens, reads and
  closes its proposed change, with the Infrahub SDK. Each failure is a `BranchReviewError`
  subclass that `failure_cause.py` maps to a failure type.

`paging.py` holds the cursor that the three lists share: `GET /runs`, `GET /configs` and
`GET /configs/{config_id}/versions`. A cursor is URL-safe base64 of a JSON object with two keys:
`k`, the sort key of the last row returned, and `f`, the first 16 hexadecimal characters of the
SHA-256 of the list's name and filters. `decode_cursor` raises `InvalidCursorError` for a value
that does not decode, that is longer than 2,048 characters or nested too deeply, or whose digest
differs from the request's; the HTTP layer returns `422 invalid-cursor`. `validate_limit` applies
the limits in `client/models.py` (`DEFAULT_LIMIT` 50, `MAX_LIMIT` 200). ADR 0032 records the
paging rules.

Two service modules report the health of a deployment (spec 029,
[ADR 0055](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0055-the-health-endpoint-replaces-status.md)):

- `health.py` builds the answer of `GET /api/health`. `HealthChecker` runs the four component
  checks (`database_check`, `object_store_check`, `task_manager_check`,
  `task_manager_db_check`) and the read of the work pool at the same time, each under
  `INFRAHUB_SYNC_HEALTH_CHECK_TIMEOUT`, and reuses the report of a round for one second after it
  ended. `classify_error` maps a failure to one of seven categories; it reads the error text only
  to choose a category and never logs or returns it. `workers_health` lists the workers with a
  heartbeat in the last 24 hours, decides `live` or `stale` with `worker_is_live` from
  `orchestration.py`, and shows a name that is not `infrahub-sync-service-<uuid>` as `other`.
  `overall_status` applies `INFRAHUB_SYNC_HEALTH_MIN_WORKERS`.
- `worker_alive.py` holds the worker's alive file. `run_alive_writer` writes
  `<epoch seconds> <interval seconds>` to `$TMPDIR/infrahub-sync-worker-alive` every heartbeat
  interval, on a timer that calls no other service. `WORKER_HEALTHCHECK_COMMAND` is the
  standard-library command that the `sync-worker` health check of both Compose files runs; a test
  checks that both files carry exactly that text.

`worker_is_live` in `orchestration.py` is the shared application-side worker liveness rule:
Prefect reports the worker online and its last heartbeat is within
`max(3 × heartbeat interval, 30)` seconds. The health report and `_owner_is_fresh` in
`liveness.py` both call it. `WORKER_HEALTHCHECK_COMMAND` in `worker_alive.py` applies the same
`max(3 × interval, 30)` threshold to the alive file, so a change to the threshold changes both.

Four service modules carry the stored credentials
([ADR 0057](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0057-the-sync-api-stores-credentials-and-releases-them-to-the-worker-account.md)):

- `credential_routes.py` declares the routes for accounts (`GET /credentials`,
  `GET /credentials/{name}`, `POST /credentials`, `PUT /credentials/{name}/value`,
  `PATCH /credentials/{name}` and `DELETE /credentials/{name}`) and the two routes for the `worker` account
  (`POST /worker/runs/{run_id}/credentials` and
  `POST /worker/schedules/{schedule_id}/proposed-change-states`). Each route calls one method of
  `CredentialActions`.
- `credential_models.py` holds the request and answer models of these routes.
- `credential_actions.py` holds the permission check (`manage-credentials`), the changes with
  their mutation receipts and audit events, and the two worker actions. `delete` answers
  `409 credential-in-use` while the latest version of a configuration, or a schedule that is not
  deleted, names the credential; the store makes that check and the deletion in one transaction
  that locks the credential row first, as a registration does. `release` checks that a
  worker claimed the execution and that it has not ended, then decrypts and writes the
  `run_credential_uses` rows. `RunService` in `service.py` reads those rows into
  `credentials_used` of each run resource it builds. `proposed_change_states` reads Infrahub with the destination
  credential of a schedule's stored version and returns the states only.
- `credential_crypto.py` holds `CredentialCipher`: AES-256-GCM with the key of
  `INFRAHUB_SYNC_ENCRYPTION_KEY`, the key identifier stored with each revision, and the keyed
  fingerprint of a credential request. The product store never imports it.
- `credential_client.py` holds the worker's calls to the two worker routes, their timeout and
  retries, and `CredentialUnavailableError`, which `failure_cause.py` maps to the failure type
  `credential_unavailable`.

`auth.py` also applies the `worker` account at start (`apply_worker_account`) and marks its
principal, which passes the routes under `/worker/` and no other route. `settings.py` reads
`INFRAHUB_SYNC_ENCRYPTION_KEY` and `INFRAHUB_SYNC_WORKER_TOKEN` for `sync-api`, and
`INFRAHUB_SYNC_WORKER_TOKEN` and `INFRAHUB_SYNC_API_URL` for each worker. `service/credentials.py`
is not part of this: it holds the password hashes and the token values of the local accounts.

`product_store/stored_credentials.py` holds the statements of the tables `stored_credentials`,
`stored_credential_revisions`, `configuration_version_credentials` and `run_credential_uses`. The
store holds the key identifier, the nonce and the ciphertext of a revision, never a value. No
code reads or writes the `worker_environments` table of an earlier build; an existing table
stays in the database.

How a run loads the registered adapter of its source:

- `adapter_files/loading.py` is the only module that imports the code of an installed adapter for a
  run. `load_registered_adapter` reads the adapter version of the configuration, validates the
  configuration version when no validation is recorded, reads the stored source of the version from
  the product store, compares the installed directory of the version with its manifest and installs it
  from the stored source when it is absent or differs, appends the directory to the import path,
  records the row of `run_adapter_uses` with the commit SHA and the SHA-256 of the lock, and imports
  the two classes. No run reaches Git.
- `adapter_files/unpacked_copies.py` keeps the directory of each installed version below
  `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`. It leases a directory, publishes a new one by rename, and removes
  the directories of versions that are no longer active and that no stage leases, under `flock` locks
  shared by the processes that use one volume.
- `service/flow.py` calls it in `_worker_execution_context` for a `plan` and a `sync`, before the
  request for the stored credentials, and releases what was loaded when the stage ends.
- `runtime_schema/worker.py` takes the classes of a run. For the source, it takes the classes
  loaded from the installed directory; when nothing was loaded, the source must be the Infrahub adapter,
  and `_source_classes_of_sync` imports its classes by module and class name. Any other source
  raises `UnsupportedSourceAdapterError` before the schema read. For the destination, it imports
  the Infrahub adapter by module and class name. No run resolves a class through
  `plugin_loader.py`.
- `service/failure_cause.py` maps `AdapterLoadError` to the failure type `adapter_unavailable`.

How the Compose deployment reaches its object store and trusts a private CA:

- `storage.s3_client_arguments` builds the arguments of every S3 client. `bootstrap.py` calls
  it directly, and `sync-api` and `sync-worker` call it through
  `storage.service_product_projection`. All three check the endpoint, the region and the
  addressing style (`INFRAHUB_SYNC_S3_ADDRESSING_STYLE`, `path` or `virtual`) the same way,
  before any client exists.
- `bootstrap.py` checks that the endpoint and the bundled store agree: it refuses an endpoint
  that names another store while the host name of the bundled store resolves, and an endpoint
  that names the bundled store while that host name does not resolve. It reads no value of
  `INFRAHUB_SYNC_BUNDLED_OBJECT_STORE`; Compose reads that setting to leave the bundled store
  out. It then checks for the bucket with `HeadBucket` and creates the bucket only when the
  store reports it absent. Last, it writes one new check key create-only twice, to confirm that
  the store accepts the first write and refuses the second, and deletes the key. Each failure
  is one fixed name, printed as `refused: <name>`. The operator page lists the names
  ([Use your own S3-compatible store](../../docs/docs/deploy/install/configure.mdx#use-your-own-s3-compatible-store-with-compose)).
- `bootstrap.main()`, `worker.main()` and `serve.build_app()` call
  `trust_store.install_custom_ca_bundle()` before they build any client. When the directory
  that `INFRAHUB_SYNC_CA_DIRECTORY` names holds `*.pem` or `*.crt` files, it writes one bundle,
  the public roots of `certifi` followed by those files, to a new file in the process's
  temporary directory, and points `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `AWS_CA_BUNDLE` and
  `INFRAHUB_TLS_CA_FILE` at it. A variable that already holds a value is kept, and a warning
  names it. An empty variable counts as unset. `tests/service/test_trust_store_entry_points.py`
  checks the three calls.
- The trust store refuses a file in the directory that holds a private key, whatever the file's
  name, and a `*.pem` or `*.crt` file that does not load as a certificate. The error names the
  file, never its content.

### Runtime schema

[`infrahub_sync/runtime_schema/`][src-infrahub-sync-runtime-schema] discovers the destination schema at run time and builds
DiffSync models in memory from it, rather than from committed generated code. `domain.py`
holds the domain types, `projection.py` the projection onto DiffSync models, `worker.py` the
out-of-process discovery path, and `errors.py` its failures, among them
`UnsupportedSourceAdapterError` for a plan or sync whose source is neither a loaded installed adapter
nor the Infrahub adapter.

### One run: the shared execution surface

[`infrahub_sync/execution.py`][route-execution] provides `execute_run` for service worker
stages. The CLI uses the HTTP client. The direct Prefect flow is retired in 3.0 and refuses
every request; it called [`run_remote_request`][route-remote-request], which resolves a local
configuration and calls `execute_run` for a plan, and which has no caller in a deployment now. The execution module imports no Prefect symbols and
remains importable in a base install. See
[the shared execution surface](execution-surface.md) for callers, operation inputs and
return types.

### Plans

[`infrahub_sync/plan/`][src-infrahub-sync-plan] owns the saved plan artifact and everything that reads or writes it:

| Module | Owns |
|---|---|
| `models.py`, `canonical.py`, `checksum.py` | The artifact shape, its canonical encoding, and the checksum |
| `writer.py`, `reader.py` | Writing and reading the artifact |
| `derive.py`, `identity.py`, `keying.py`, `ownership.py` | Deriving operations, their identifiers, keyedness and ownership |
| `review.py` | The review projection the CLI renders |
| `verify.py`, `errors.py` | Pre-write verification and the error taxonomy |
| `write_surface.py` | `PlannedWriteDestination`, the destination write surface an apply goes through |
| `config_version.py`, `destination_only_peer.py` | Version binding and destination-only peers |
| `problems.py` | The problem pass of a plan: `run_problem_pass` finds the problems, walks the required relationships to the records that depend on a left-out record, keeps records with an optional link to one, and selects the operations the plan writes. The writer saves the result as `plan/report.jsonl` (plan format 4) |

[The saved plan artifact](plan-artifact.md) and [Planned writes and apply](planned-write-and-apply.md)
are the deep documents.

### Product storage

`infrahub_sync/product_store/` is the durable record of configurations, runs and artifacts.
`configs.py` is the configuration service boundary — register, version, list, show, validate —
`store.py` the durable projection, `models.py` the record types and `bundle.py` the artifact
bundle. [Durable product records](../../docs/docs/reference/durable-product-records.mdx) documents what
is kept.

`accounts.py` holds the statements of the four account tables (`accounts`, `account_tokens`,
`account_sessions`, `sign_in_attempts`): creating and reading accounts, tokens and sessions by
digest, the deletion that empties an account row, the `admin` row that the environment manages,
and the count of failed sign-ins. Each function takes the caller's cursor, so `store.py` owns
the transaction, and it receives digests, never token values.

`destination_checks.py` holds the statements of the table `destination_check_jobs` in the same way: writing
a destination check job, its claim by a sync worker, its result or failure, its replacement by a later
check and its removal. `create_check` counts the checks of the account that have not ended before it
writes a new one. At `CHECK_ACCOUNT_LIMIT` (five) it raises `DestinationCheckLimitError`, which
`service/config_routes.py` answers with `429 destination-check-limit`. The reasons are in
[ADR 0076](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0076-an-account-can-have-five-destination-checks-that-have-not-ended.md).

The store serves the lists from its own tables only. `list_runs`, `list_configuration_page` and
`list_configuration_version_page` each read one page in a fixed order, newest first, and one row
more to tell whether another page follows:

- runs by `(started_at, run_id)`, without loading artifact references or execution links;
- configurations by `(created_at, config_id)`, with an exact-match filter on `name`;
- versions by `registry_version`. One more query for the page
  (`_SELECT_LATEST_VERSION_RUNS`) finds each version's newest run by `started_at` and its most
  recently applied run by `finished_at`. An apply updates the plan's run, so `started_at` is the
  time the plan was created and `finished_at` is the time the apply finished.

The columns a list filters on or shows are written with the row: `product_runs.destination_branch`
when the run is created, `configuration_versions.registered_by` and `registration_reason` and
`configurations.name` in the transaction that registers a version.

Start-up creates the list indexes, each with `CREATE INDEX IF NOT EXISTS`
(`_RUN_LISTING_INDEXES` in `store.py`):

| Index | Serves |
|---|---|
| `product_runs_started (started_at, run_id)` | The run list without a filter |
| `product_runs_config_started (config_id, started_at, run_id)` | The run list of one configuration |
| `product_runs_binding_started (config_id, registry_version, started_at, run_id)` | The run list of one version, and each version's newest run |
| `product_runs_binding_applied (config_id, registry_version, finished_at, run_id) WHERE phase = 'applied'` | Each version's most recently applied run |
| `configurations_created (created_at, config_id)` | The order of the configuration list |
| `product_runs_schedule_started (schedule_id, started_at, run_id)` | The run list of one schedule |

A configuration name is unique among configurations: the unique index
`configurations_name_unique (name)` (`_CONFIGURATION_UNIQUE_INDEXES`) holds the rule and serves the
`name` filter of the configuration list. A configuration without a name holds `NULL`, which the
index does not constrain. It replaces the plain index `configurations_name` of an earlier build,
which start-up drops. `_insert_configuration_version_row` checks the name in the transaction that
registers a version and raises `ConfigurationNameInUseError`; when two registrations both pass the
check, the index refuses the second and the same check, run again, names the configuration. Before
it creates the index, start-up refuses a database where several configurations have one name with
`DuplicateConfigurationNamesError`, which names them.

The schedule records live in the tables `schedules` and `schedule_branches`. Three unique
indexes hold their rules: `product_runs_schedule_start (schedule_id, scheduled_start_at)` allows
one run for each start of a schedule, and `schedules_name_not_deleted` and
`schedules_config_not_deleted` allow one schedule that is not deleted for each name and each
configuration. `admit_scheduled_start` in `store.py` saves the decision on one start, with the run
when the start runs, in one transaction. [Durable product records](../../docs/docs/reference/durable-product-records.mdx#schedule-records)
documents the records.

### Adapters

[`infrahub_sync/adapters/`][src-infrahub-sync-adapters] holds the one adapter of the Sync package,
`infrahub`, with its declaration (`infrahub.adapter.json`), plus the shared helpers `rest_api_client.py`,
`utils.py`, `references.py` and `endpoint_records.py` that the adapter projects import. A source that
names `infrahub` records and loads no adapter version (spec 031, FR-022b). The `aci`,
`genericrestapi`, `ipfabricsync`, `msgraphsync`, `nautobot`, `netbox`, `peeringmanager`,
`prometheus`, `slurpitsync` and `webex` adapters left the package (spec 031): they are
[the projects of `opsmill/infrahub-sync-adapters`](#adapter-projects), and a run loads their active
adapter versions. `rest_api_client.py` holds the REST client that the generic REST API, Peering
Manager and Webex adapter projects use. `endpoint_records.py` holds
the endpoint lookup and the record conversion that the NetBox and Nautobot adapter projects import.
`references.py` resolves a source reference to its peer (`peer_unique_id`, `peer_unique_ids`,
`reference_is_required`). Through an optional relationship, it records a peer that is not
loaded or not in the source in the adapter's load report, and only logs a peer that a filter
removed. Through a required relationship, it raises an error that `load_record` records.

The source adapters read through the loop that `DiffSyncMixin` owns in
`infrahub_sync/__init__.py`: an adapter lists its records (`list_records`) and converts each
one (`record_to_data`), and `load_record` admits it or records why it cannot.
`InfrahubAdapter` keeps its own `model_loader`, because it also fills the SDK store, and admits
each record through `load_record` too. The entries go
to the adapter's `load_report`, whose types are in `infrahub_sync/load_report.py`; the problem
pass of a plan reads them. `infrahub_sync/warm_read.py` holds the methods a warm read of the
source calls on the adapter (`list_changed_records`, `load_changed_records`), so that the
changed records go through `load_record` too.

`infrahub.adapter.json` is the declaration of the Infrahub adapter. A source adapter's
declaration is the `infrahub-sync-adapter.json` of its project, stored with the source of each
installed version.
[Adapter anatomy](adapter-anatomy.md) explains the contract, and
[Adding an adapter](../guides/adding-an-adapter.md) is the procedure.

### Registered adapters

A source adapter other than Infrahub is installed from a Git repository. During the install request,
the Sync API reads the project, checks it as data and stores its files as the stored source of the
version; each sync worker installs the version from that stored source, and a run loads the installed
directory. [Install and manage adapters](../../docs/docs/deploy/install/adapters.mdx#how-an-adapter-reaches-a-sync) describes the path. These modules read,
check, store, install and load the versions.

`infrahub_sync/adapter_files/` reads, checks, installs and loads adapter versions. Only `loading.py`, in
the process of a run, imports code of an adapter; an install imports nothing.

| Module | Owns |
|---|---|
| `declaration.py` | The declaration: `AdapterFileDeclaration` for `infrahub-sync-adapter.json`, `PackagedDeclaration` for a declaration of the Sync package, the rule `relative-mapping-endpoints`, and `SYNC_ADAPTER_NAMES`, which holds `infrahub` only |
| `libraries.py` | The libraries that Sync provides (`provided_libraries.json`), the checks of an adapter against them, and the module names of a source (`source_module_findings`) |
| `lock.py` | Reading the `uv.lock` of a project as data, and following the requirements of the project for a target without Sync and the libraries it provides; the index, the version and the wheels with their SHA-256 of each library; the refusal of a library from a local path |
| `source_archive.py` | The rules of a source, with one refusal code for each rule, applied to the files that an install reads |
| `git_source.py` | The read of an adapter source: `git` over HTTPS reads the tree of a tag or a commit below a directory; the token goes to the stored address only, as a header given in the environment of `git` |
| `git_references.py` | The rules of the tag or commit and of the directory of an install from an adapter source, shared by the route, the client and the reader |
| `wheel_metadata.py` | `read_locked_libraries`: the requirements of each locked wheel, read from the package index for `linux/amd64` and `linux/arm64` during an install, with no file written |
| `worker_download.py` | `uv pip install --target` of the locked wheels on a sync worker, one run of `uv` for each package index, each index with its own user name and password |
| `git_runtime.py` | `prepare_directory`, which writes the directory of a version from the stored source and the installed wheels; `directory_digest`; and the comparison of the installed libraries with the stored ones (`adapter-library-metadata-mismatch`) |
| `manifest.py` | The manifest of an installed directory, `<sha256>.manifest.json`, with the digest of the directory |
| `unpacked_copies.py` | The directories of installed versions that a worker keeps below `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`, their leases and their removal |
| `process_group.py` | Running one program in a process group of its own, which a time limit ends |
| `loading.py` | `load_registered_adapter`: the only module that imports the code of an installed adapter for a run; `preheat_version` and `remove_inactive_versions` for the pre-heat |
| `archive.py` | The limits of an adapter version (`ArchiveLimits`), and the reading of a zip archive, which the loading step and the tests use |
| `build_network.py` | The address rules of a package index and the proxy variables of an install. The build code of adapter files is removed (T248 of spec 031) |

The Sync API and the worker side, in `infrahub_sync/service/`:

| Module | Owns |
|---|---|
| `adapter_routes.py` | The routes under `/adapters`: list and view for every signed-in account; the install from an adapter source, run in a thread pool, and the removal of a version that is not active, for an administrator |
| `adapter_source_install.py` | `fetch_and_check`: the fetch of a project from Git during an install, with a time limit of 600 seconds that the reads of the package index share, its checks, and the stored source |
| `adapter_actions.py` | The action of each route, the validation of the configurations, and the event of the removal of stored sources |
| `adapter_checks.py` | `check_sync_adapter_name`, which refuses `infrahub` with `adapter-name-reserved` in the checks of an install from an adapter source |
| `adapter_models.py` | The answer models of the routes |
| `adapter_removal.py` | The removal of an adapter version that is not active by an administrator: it removes the stored source and records the account and the reason |
| `adapter_access_routes.py`, `adapter_access_actions.py`, `adapter_access_models.py` | The adapter sources: their routes, actions and models |
| `adapter_bootstrap.py` | The install of the versions that the list of maintained adapters names, by a start of the Sync API, with the actor `sync:bootstrap`, shown as `Sync (start)` |
| `maintained_adapters.py` | The reader of the list of maintained adapters of the Sync package, `maintained_adapters.json`, and the release check of the list, `listed_version_causes`, which `invoke tests.tests-maintained-adapters` runs |
| `adapter_health.py` | The health check `adapters` and its report at the start of the Sync API: causes, readiness, pre-heat errors and pending installs |
| `adapter_preheat.py` | The pre-heat on a sync worker: one `LISTEN` connection on `infrahub_sync_adapters`, the install of each active version, the readiness rows every 60 seconds, and the removal of inactive versions |
| `worker_install.py` | The install of a version on a sync worker from its stored source, and the loading settings of a worker |

The product store side, in `infrahub_sync/product_store/`:

| Module | Owns |
|---|---|
| `adapter_versions.py` | The statements of the table `adapter_versions`, and `RegistryDeclarationSource`, which gives the declaration of the active version that a sync configuration is validated with |
| `adapter_installs.py` | The install transaction: the version, the stored source, the history entry, the active version, the PostgreSQL notification, and the removal of the stored sources that no unfinished run uses (`expire_sources`) |
| `adapter_sources_stored.py` | The stored source of a version, `adapter_version_sources`: packing, the size limit and reading |
| `adapter_sources.py`, `adapter_access_value.py` | The adapter sources and their encrypted tokens |
| `pending_installs.py` | The table `adapter_pending_installs`, and the retry interval of 300 seconds |
| `adapter_health.py` | The read behind the health check `adapters` |
| `run_adapter_uses.py` | The statements of the table `run_adapter_uses`: the adapter name, version, checksum, commit SHA and SHA-256 of the lock that a run loaded |

`provided_libraries.json` of the Sync package holds the libraries that the Sync image provides, written
by `invoke adapters.provided-libraries`. Sync verifies no signature of an adapter: the signature,
its key list and the list of maintained names were removed (decision F of 2026-11-30).

`tasks/adapters.py` holds `adapters.provided-libraries`. The Sync image carries no adapter. The Sync package carries the list of maintained adapters, `maintained_adapters.json`, which a start of the Sync API reads.
[Install and manage adapters](../../docs/docs/deploy/install/adapters.mdx) is the operator page.

#### Adapter projects {#adapter-projects}

This repository holds no adapter project. `adapters/` of
[`opsmill/infrahub-sync-adapters`](https://github.com/opsmill/infrahub-sync-adapters) holds one standalone
project for each maintained source adapter: `aci`, `genericrestapi`, `ipfabricsync`, `msgraphsync`,
`nautobot`, `netbox`, `peeringmanager`, `prometheus`, `slurpitsync` and `webex`, each with its unit tests
(spec 031, T284). The parity tests and the CI job `adapters` were removed from this repository with the
projects; spec 031 (T279) moves the parity tests to that repository, and when is not known. `tests/fixtures/maintained_adapters/` of this repository
holds a copy of their declarations and of the NetBox module, for the tests of Sync that use them as
example sources.

`infrahub_sync/infrahub_errors.py` sits outside the adapters package because the apply, the
destination schema read and the service worker's failure record all use it. It classifies an
Infrahub error as a refused token (HTTP 401) or a missing permission (HTTP 403, or a GraphQL
permission denial). It quotes the permission Infrahub names. When a 403 names no permission, it
quotes the server message instead, with control characters removed and its length capped at
300 characters. `classify_infrahub_error_chain`
walks the cause chain, because a plan wraps every load failure in a `ValueError`.
`rejected_write()` reads the error code, node kind, attribute and message of a write that
Infrahub rejected, for the `destination_rejected_write` failure record.

`infrahub_sync/infrahub_relationship_input.py` asks Infrahub in which form it takes the relationships of a
create or an update, and puts a rendered input in the form of Infrahub 1.13. See
[The form of a relationship](planned-write-and-apply.md#the-form-of-a-relationship).

### Cache and incremental extraction

[`infrahub_sync/cache/`][src-infrahub-sync-cache] persists a run's snapshots and drives incremental extraction:
`cursors.py` (tiers and cursor state), `incremental.py`, `guardrails.py` (row-count
protection), `fingerprint.py`, `paths.py`, `locks.py`, `parquet_io.py` and `sidecars.py`.
[Incremental sync and cache](incremental-and-cache.md) is the full document, and
[Cache layout](../../docs/docs/reference/cache-layout.mdx) the on-disk reference.

### Generation, plugin loading and ordering

These three are development and internal machinery, not the registered route:

- `infrahub_sync/generator/` renders DiffSync adapter and model modules from
  `templates/diffsync_adapter.j2` and `templates/diffsync_models.j2`. Registered execution
  builds its models through `runtime_schema/` instead.
- `infrahub_sync/plugin_loader.py` resolves an adapter class from a name, a dotted path, a
  filesystem path or an entry point, for a run that does not go through the Sync API. No route of
  a deployment starts such a run since the direct Prefect flow was retired. A registered run loads its source adapter from the installed directory of its active version
  instead (`adapter_files/loading.py`), and a registered sync configuration cannot declare an adapter target.
  Since spec 031 (T073) the only adapter module of the Sync package that the loader can resolve
  by name is `infrahub`. `resolve_installed_adapter_class` and `resolve_installed_model_base`
  have no caller outside the tests. See [Build an adapter](../../docs/docs/automate/build-an-adapter.mdx).
- [`infrahub_sync/dependency_graph.py`][src-infrahub-sync-dependency-graph-py] computes write-order tiers from a configuration's
  `schema_mapping`, which is why `order` can be omitted.

### The engine

[`infrahub_sync/potenda/`][src-infrahub-sync-potenda] is the Potenda engine: it drives load and diff for
planning, then applies verified saved-plan operations. It also owns the destination SDK exception
boundary. [`infrahub_sync/utils.py`][src-infrahub-sync-utils-py] assembles the pieces — configuration, plugin loading,
runtime models, cache paths and the engine — into a runnable instance.
`infrahub_sync/log.py` holds the logging configuration every module shares: it delivers each
`structlog` event through the standard `logging` module, and sets the package's level and
fallback handler in the service processes.
For the service components and registered-run lifecycle, see
[Sync architecture](sync-architecture.md).

### Optional orchestration

`infrahub_sync/orchestration/` contains the direct flow (`flow.py`) and its serve entry point
(`serve.py`). The [direct flow][route-direct-flow] is retired in 3.0: it refuses every request
and no longer calls [`run_remote_request`][route-remote-request]. `flow.py` also holds the log
bridge that the service worker uses. Registered
runs use the service integration. See [Prefect orchestration](orchestration-prefect.md)
for the two integrations, their inputs and their result locations.

### The end-to-end test class

`infrahub_sync/testcontainers/` is the optional, experimental `testcontainers` extra, for
Python 3.11 or later. `helpers.py` holds `TestInfrahubSyncDocker`, a pytest base class that
starts Infrahub through `infrahub-testcontainers` and the Sync service from
`docker-compose.yml`, a byte-equal copy of the root deployment file shipped with the package.
Importing the module without the extra raises an `ImportError` that names the extra.

### Vendored extras

[`opsmill_prefect_extras/`][src-opsmill-prefect-extras] is a frozen, byte-identical copy of a private upstream package,
kept at its original import name so nothing rewrites imports. Its upstream unit tests are
copied under `tests/vendored_prefect_extras/`. Do not edit it; `opsmill_prefect_extras/VENDORED.md`
records the upstream commit and the local additions.

### Tasks

[`tasks/`][src-tasks] holds the Invoke definitions the workflow is built from:

| Module | Owns |
|---|---|
| `__init__.py` | The `format` and `lint` aggregates, the only top-level tasks |
| `linter.py`, `docs.py` | The individual lint and documentation legs |
| `tests.py` | `tests.tests-unit`, `tests.tests-integration` and `tests.all` |
| `dev.py` | The local development stack: the `dev` namespace (`dev.start` and its presets `dev.infrahub`, `dev.preview` and `dev.demo`, `dev.deps`, `dev.api`, `dev.worker`, `dev.restart`, `dev.smoke` and the rest) |
| `smoke_dataset.py` | The smoke dataset that `dev.seed` and `dev.smoke` load; no task of its own |
| `netbox.py` | The local NetBox for adapter work: the `netbox` namespace (`netbox.start`, `netbox.seed`, `netbox.destroy`, and dataset dump, restore and change tasks) |
| `bench.py` | The NetBox benchmark runner: the `bench` namespace. It reads the Infrahub port and admin token of its destination through `resolved_compose()` in `dev.py` |
| `release.py` | Keeping the image pin in `docker-compose.yml` in step with the package version |
| `adapters.py` | The `adapters` namespace: `adapters.provided-libraries` writes `infrahub_sync/provided_libraries.json` |

[Quality gates](quality-gates.md) explains what the aggregates really run, and
[Testing tiers](../guidelines/testing-tiers.md) which test task to reach for.

### The development stack and the deployment file

- [`development/`][src-development] holds the local stacks. `docker-compose.yml` is the
  development stack the `dev` tasks run, formerly `docker-compose.dev.yml`; it includes the
  Infrahub services from `docker-compose.infrahub.yml`, with `docker-compose.infrahub-ports.yml`
  as the override file of that include, which changes only their host ports.
  PostgreSQL, the object store and `prefect-server` have no profile; `sync-bootstrap`,
  `sync-api` and `sync-worker` have the `sync` profile; every included Infrahub service has the
  `infrahub` profile. A preset decides the profiles: `sync`, the default, turns on only `sync`
  for `dev.start` and no profile for `dev.deps`; `infrahub` and `preview` add `infrahub`, and
  `preview` also starts the local NetBox from `tasks/netbox.py`. An Infrahub network
  (`--infrahub-network`) selects `sync`. Without `--preset` or `INFRAHUB_SYNC_DEV_PRESET`,
  `select_preset()` follows the stack's containers, which never select `preview`. The
  tasks read ports, the project name and the Infrahub admin token from
  `docker compose config --format json` (`dev_settings()` in `tasks/dev.py`), so a setting has
  one default, in the Compose file. ADR 0029 records why. Runtime state the
  tasks and tests write lives under `.dev/`, which Git ignores.
  [Local development stack](../../docs/docs/development-stack.mdx) is the procedure.
- The root `docker-compose.yml` is the operator deployment. It pulls the released image from
  `registry.opsmill.io/opsmill/infrahub-sync` and carries its own database bootstrap script;
  the development stack in `development/docker-compose.yml` builds from the checkout instead.
  `infrahub_sync/testcontainers/docker-compose.yml` is a copy of it that a contract test keeps
  byte-equal.
  With the default settings, every image other than the Sync image is named by its `sha256`
  digest in the root file and in `development/docker-compose.yml`. Two tests of
  `tests/compose/test_compose_contract.py`, one for each file, fail on an image named by tag
  alone; the byte-equal test covers the copy. The Sync image itself is pinned by tag in the
  root file (ADR 0016) and built from the checkout in the development stack.
  [Install Infrahub Sync](../../docs/docs/deploy/install/install.mdx) is the operator page.
- [`examples/`][src-examples] holds seventeen directories, and they are not uniform. Five —
  `aci_to_infrahub`, `custom_adapter`, `netbox_to_infrahub`,
  `prometheus_to_infrahub (node_exporter)` and `slurpit_to_infrahub` — pair a `config.yml` with
  the `sync-configuration.yml` envelope, and a product test holds each pair to its envelope. Eleven carry a
  `config.yml` alone, with no registry envelope. One, `prefect_remote_run`, has neither: it is an
  orchestration fixture holding a schema and sample flow-run request bodies. Counts verified
  on 2026-11-26.

### Tests

[`tests/`][src-tests] mirrors the source tree: `adapters/`, `adapter_files/`, `api/`, `cache/`,
`cli/`, `client/`, `configuration/`, `conformance/`, `plan/`, `product_store/`, `runtime_schema/`,
`service/`, `orchestration/`, `release/` and `testcontainers/`, plus `dev_stack/` for the development
stack's tasks, Compose file and smoke suite (`dev_stack/smoke/`, whose `smoke`-marked tests are
opt-in), the opt-in
`integration/`, `image/` and `compose/` suites, and the frozen `vendored_prefect_extras/` copy.
`tests/adapters/` holds the tests of the Infrahub adapter. The tests of a source adapter are in its
project, in `opsmill/infrahub-sync-adapters`.

Two fixture directories serve the v1 and v2 conversion. `tests/data/v2_examples/` holds
byte-for-byte copies of the example `config.yml` files of the `2.0.2` tag, and of the NetBox
example of the `1.6.1` tag. Its README says not to edit them and how to copy them again from
their tag. `tests/data/v2_gate/` holds the reviewed lists that the nightly `v2-gate` suite
compares the first V3 plan with.

Which of these the default gate runs, and which need something live, is
[Testing tiers](../guidelines/testing-tiers.md).

### Historical evidence

[`dev/adr/`][src-dev-adr] holds the decision records, and [`dev/specs/archive/`][src-dev-specs-archive] the completed specifications
whose durable output became the pages under `dev/`. Both explain why a boundary
exists. Neither is a current inventory: when an archived document and the code disagree, the
code is right and the page you are reading should be corrected.

### Related

- [Sync architecture](sync-architecture.md) — service components and the registered-run lifecycle.
- [Testing tiers](../guidelines/testing-tiers.md) — which suite covers which part of this tree.
- [Quality gates](quality-gates.md) — what `invoke lint` and `invoke format` run.
- [Decision records](../adr/README.md) — why the architecture is shaped this way.

[src-dev-adr]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/dev/adr
[src-dev-specs-archive]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/dev/specs/archive
[src-development]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/development
[src-examples]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/examples
[src-infrahub-sync-adapters]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/adapters
[src-infrahub-sync-cache]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/cache
[src-infrahub-sync-cli-py]: https://github.com/opsmill/infrahub-sync/blob/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/cli.py
[src-infrahub-sync-client]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/client
[src-infrahub-sync-configuration]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/configuration
[src-infrahub-sync-dependency-graph-py]: https://github.com/opsmill/infrahub-sync/blob/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/dependency_graph.py
[src-infrahub-sync-generator]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/generator
[src-infrahub-sync-plan]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/plan
[src-infrahub-sync-plugin-loader-py]: https://github.com/opsmill/infrahub-sync/blob/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/plugin_loader.py
[src-infrahub-sync-potenda]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/potenda
[src-infrahub-sync-product-store]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/product_store
[src-infrahub-sync-runtime-schema]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/runtime_schema
[src-infrahub-sync-service]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/service
[src-infrahub-sync-utils-py]: https://github.com/opsmill/infrahub-sync/blob/61b6a1b9dccae637b522084f563858dfcd5e31a9/infrahub_sync/utils.py
[src-opsmill-prefect-extras]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/opsmill_prefect_extras
[src-revision]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9
[src-tasks]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/tasks
[src-tests]: https://github.com/opsmill/infrahub-sync/tree/61b6a1b9dccae637b522084f563858dfcd5e31a9/tests

[route-revision]: https://github.com/opsmill/infrahub-sync/tree/f98a845986d1f03503d321ce5561b65a3946bf74
[route-cli]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/cli.py#L535-L659
[route-client]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/client/client.py#L258-L312
[route-api]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/service/app.py#L167-L211
[route-service]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/service/service.py#L606-L650
[route-orchestration]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/service/orchestration.py#L138-L147
[route-flow]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/service/flow.py#L805-L885
[route-execution]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/execution.py#L1073-L1149
[route-direct-flow]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/orchestration/flow.py#L110-L170
[route-remote-request]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/execution.py#L1304-L1325
