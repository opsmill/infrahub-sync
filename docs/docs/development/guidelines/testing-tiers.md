---
title: "Testing tiers"
---

## Testing tiers

> Part of: Develop > Guidelines | Related: [Testing](testing.md), [Quality gates](../knowledge/quality-gates.md), [Contributing](../../contributing.mdx#ci-checks)

**Checked 2026-09-29 against source revision
[`d9ef147c569a42ec4471bba78ec270c343cdfa28`](https://github.com/opsmill/infrahub-sync/tree/d9ef147c569a42ec4471bba78ec270c343cdfa28).** The commands, markers,
settings and skip behavior below were read at that revision from
[`tasks/tests.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tasks/tests.py),
[`tasks/__init__.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tasks/__init__.py),
the modules under [`tests/integration/`](https://github.com/opsmill/infrahub-sync/tree/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/integration) and the
`[tool.pytest.ini_options]` markers in [`pyproject.toml`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/pyproject.toml). The unit tier
and the Python 3.10 check (now `tests.check-310`) were run at that revision. The integration sequence below was not replayed
live for this revision; the nightly workflow runs a similar sequence.

The Redis rows and steps were removed afterward, because V3 refuses configured sync stores; that part of the guide describes the later test classification, not this revision. The preview stack was removed afterward too: the live sequences below use the development stack (`development/docker-compose.yml`), and the smoke suite moved to `tests/dev_stack/smoke/` under the `smoke` marker.

Which test command to run, what each one needs before it can prove anything, and what it
writes. [Testing](testing.md) covers what makes an individual test worth having; this page
covers which suite it belongs in and which gate runs it.

### A skipped check is not a pass

Most of the suites below skip themselves when their prerequisite is missing, and a skip exits
zero. That is deliberate for the live tiers: a missing external service or a stack that is not
running leaves those tests skipped rather than blocking you. It does **not** extend to
everything — the offline default needs the `docker compose` CLI (see
[The offline default](#the-offline-default)).

Where a suite does skip, **a green result only proves what actually ran**. Before claiming a
tier passed, confirm it was collected and executed, not skipped. The two places this matters
most are the smoke suite, where every test skips when the stack is unreachable, and
`uv run invoke tests.check-310`, which skips all three of its legs at once.

### The offline default

```bash
uv run invoke tests.tests-unit
```

This is the single offline default, and it is what a change has to keep green. It runs:

```text
pytest -m "not integration and not smoke and not docker and not compose and not network" -n auto
```

So it excludes five marker families: `integration`, `smoke`, `docker`, `compose` and `network`. It needs no network, no credentials and no running stack.

The tests run in parallel through pytest-xdist, with one worker process per processor core. On a CI runner with 2 processor cores, the run takes about 3.5 minutes instead of about 14, which keeps the unit test jobs inside their 15-minute limit. To run the tests in one process, for example to find a test that depends on the order of other tests, pass `--workers 0`:

```bash
uv run invoke tests.tests-unit --workers 0
```

**It does need the `docker compose` CLI on your PATH.** Unmarked modules under
`tests/compose/` and `tests/dev_stack/` run `docker compose … config --format json` to resolve
the repository's Compose files. That command resolves the files and starts no service. Install
Docker Desktop, or the Compose plugin, before treating a red offline run as a real regression.

Below Python 3.11 the task adds two ignores, because the Sync service is unavailable there:

```text
--ignore=tests/service --ignore=tests/runtime_schema/test_worker_path.py
```

A bare `pytest` selects the same tests: `addopts` in `pyproject.toml` holds the same marker
expression. A `-m` on the command line replaces that expression, so `pytest -m integration` or
`pytest -m smoke` selects the live tests against whatever environment your shell happens to name.
Prefer the task over a hand-written `pytest` invocation: it adds the parallel workers and the
Python 3.10 ignores.

### The tiers

| Tier | Command | Needs | Writes |
|---|---|---|---|
| Unit | `uv run invoke tests.tests-unit` | The installed extras, plus the `docker compose` CLI on your PATH | Nothing outside `tmp_path` |
| Integration | `uv run invoke tests.tests-integration` | Varies by family — see below; no single set of variables covers the tier | Varies by family: read-only, temporary local state, or a disposable live target — see below |
| Smoke | `uv run invoke dev.smoke` | The development stack with a local Infrahub, started with `dev.infrahub` | Seeds and writes to the disposable stack |
| Image smoke | `uv run pytest -m docker tests/image/test_image_artifact.py tests/image/test_no_vendor_client.py tests/image/test_build_proxy.py` | A locally built image named by `INFRAHUB_SYNC_DOCKER_IMAGE` and `VERSION`, and a Docker daemon | Throwaway containers it starts and removes |
| Compose (opt-in) | `INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync VERSION=compose-test uv run pytest -m compose tests/compose` | A Docker daemon and a locally built `infrahub-sync:compose-test` image | A real container stack it brings up and tears down |
| Adapter projects (opt-in) | `uv run pytest -m network tests/adapters_parity` | The program `uv` and the package index, which the installer reads for the vendor client of each adapter project under `adapters/` | Nothing outside `tmp_path` |

#### Integration

```bash
uv run invoke tests.tests-integration
```

Runs `pytest -m integration`, which is repository-wide. **This tier is not homogeneous, and it
is not confined to `tests/integration/`.** It selects several families with different
prerequisites and different live targets, each skipping on its own, so configuring one family
leaves the others green and unproven. Route by family rather than assuming one setup covers the
tier:

The two tables below are the complete reference: the first names each family and what it
needs, the second names each setting and where to get it.

| Family | Needs | Where |
|---|---|---|
| Infrahub destination | `INFRAHUB_ADDRESS`, `INFRAHUB_API_TOKEN` | destination schema read, keyed write, node conversion, replace-set shrink |
| Apply guard | A disposable PostgreSQL at `APPLY_GUARD_TEST_POSTGRESQL_DSN`, plus `psycopg` (and Prefect for the managed variant) | apply-guard and managed write-guard |
| Saved-plan apply | `INFRAHUB_ADDRESS` and `INFRAHUB_API_TOKEN` **plus** `INFRAHUB_SYNC_API_URL`, `INFRAHUB_SYNC_API_TOKEN`, `NETBOX_URL` and `NETBOX_TOKEN`, and a running development stack whose worker reaches that NetBox | saved-plan apply |
| Durable store | `INFRAHUB_SYNC_STORAGE_INTEGRATION_DATABASE_URL`, `_S3_BUCKET` and `_S3_ENDPOINT_URL`, plus `boto3` and `psycopg` | service storage, isolated worker handoff |
| Live stack | A running development stack, probed rather than configured | managed write-guard live |
| Prefect idempotency | The `prefect` and `opsmill_prefect_extras` imports only | [`tests/integration/test_service_prefect_idempotency.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/integration/test_service_prefect_idempotency.py) |
| Product store on PostgreSQL | A disposable PostgreSQL at `PRODUCT_STORE_TEST_POSTGRESQL_DSN`, plus `psycopg` | [`tests/product_store/test_contract.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/product_store/test_contract.py), [`test_configuration_baseline.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/product_store/test_configuration_baseline.py), [`test_write_admission.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/product_store/test_write_admission.py), [`tests/service/test_apply_versus_verify_race.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/service/test_apply_versus_verify_race.py) |

| Setting | Points to | How to get it from the local stacks |
|---|---|---|
| `INFRAHUB_ADDRESS`, `INFRAHUB_API_TOKEN` | A disposable Infrahub | The development stack's Infrahub: `http://127.0.0.1:8000`, and the development admin token `06438eb2-8019-4776-878c-0941b1f1d1ec` that `development/docker-compose.infrahub.yml` defaults to. This token is public, so use it only while the stack publishes Infrahub on `127.0.0.1`. When `INFRAHUB_BIND_ADDRESS` publishes Infrahub on another address, export `INFRAHUB_INITIAL_ADMIN_TOKEN` with a token of your own and use the same value as `INFRAHUB_API_TOKEN`. If that address is not `0.0.0.0`, also set `INFRAHUB_ADDRESS` to `http://<that address>:8000` (or the port in `INFRAHUB_PORT`) |
| `NETBOX_URL`, `NETBOX_TOKEN` | A NetBox with the `seed` dataset | Printed by `uv run invoke netbox.seed` |
| `APPLY_GUARD_TEST_POSTGRESQL_DSN` | A disposable PostgreSQL database | A separate database on the development stack's PostgreSQL (port 5440). These tests terminate backends on it |
| `PRODUCT_STORE_TEST_POSTGRESQL_DSN` | A disposable PostgreSQL database | A second separate database on the development stack's PostgreSQL |
| `INFRAHUB_SYNC_STORAGE_INTEGRATION_DATABASE_URL` | A disposable PostgreSQL database | A third separate database on the development stack's PostgreSQL |
| `INFRAHUB_SYNC_STORAGE_INTEGRATION_S3_BUCKET`, `INFRAHUB_SYNC_STORAGE_INTEGRATION_S3_ENDPOINT_URL` | An S3-compatible bucket | The development stack's object store: bucket `infrahub-sync` at `http://127.0.0.1:9010`. `dev.start` creates the bucket |
| `INFRAHUB_SYNC_STORAGE_INTEGRATION_S3_PREFIX`, `INFRAHUB_SYNC_STORAGE_INTEGRATION_S3_REGION` | Optional; the key prefix and region | Defaults: `integration` for the storage test, `us-east-1` for the region |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Credentials for that bucket | The development defaults `devaccesskey` and `devsecretkey` from `development/docker-compose.yml` |

Use a separate, empty database for each of the three PostgreSQL settings when you run the
families one by one. `invoke tests.tests-product-store-postgresql` is the exception: it runs the
product store and the apply guard families together, and both settings may name the same
disposable database, as in the pull-request job. Do not reuse the development stack's own
`infrahub_sync` database: these tests lock, terminate, create, and drop objects in the database
they receive.

Three families need more detail than the tables give:

- **Saved-plan apply** plans and applies through the Sync API of the development stack: the
  test registers a bounded package, and the worker of the stack runs it with the registered
  NetBox adapter file. The test process resolves no source adapter. It needs a NetBox seeded with
  the fixed dataset the test module's own docstring describes (sites `site-a`/`site-b`/`site-c`,
  racks `rack-site-<x>-<n>`, devices `dev-01`…`dev-40`, tags `tag-01`…`tag-10`), which the worker
  reads at `http://netbox:8080`. `NETBOX_URL` and `NETBOX_TOKEN` only switch the module on.
  `development/netbox/` provisions exactly that NetBox, disposable and local:

  ```bash
  uv run invoke netbox.seed        # starts NetBox, resets it, loads the `seed` dataset, and prints the URL and token
  ```

  `netbox.seed` starts NetBox itself and prints its URL and development token when it
  finishes — running `netbox.start` first is unnecessary and makes NetBox run its first
  migration twice; on a small host that first migration can take 15 minutes or more. Use
  `netbox.start` on its own only for an empty NetBox with nothing loaded, or to reprint the
  banner later without touching the already-running containers.
  `netbox.seed` accepts `--dataset`: `seed` (the default) for this test, or `demo` for
  [the `from-netbox` example check](#the-from-netbox-example-check). Each dataset replaces
  the whole NetBox database. Start the development stack after NetBox, so that `dev.infrahub`
  connects the worker to NetBox and stores the credentials `netbox-token` and `infrahub-token`,
  which the package names. Point
  `INFRAHUB_ADDRESS` and
  `INFRAHUB_API_TOKEN` at the Infrahub of that stack with the schema library loaded, and
  `INFRAHUB_SYNC_API_URL` and `INFRAHUB_SYNC_API_TOKEN` at its Sync API (see step 4 of
  [Run the complete tier](#run-the-complete-tier)) — the test writes to the default branch and does not clean up, so reset it
  (`invoke dev.destroy`, `dev.infrahub`, reload the schema) between runs. Then:

  ```bash
  uv run pytest -m integration tests/integration/test_saved_plan_apply_integration.py
  ```

  `uv run invoke netbox.destroy` removes the NetBox containers and their data volumes.
- **Prefect idempotency** needs no external service. It skips unless `prefect` and
  `opsmill_prefect_extras` import, then starts Prefect's own isolated temporary API server with
  `PREFECT_HOME` and `PREFECT_LOCAL_STORAGE_PATH` redirected under `tmp_path`. It writes only
  that temporary state and tears it down.
- **Product store on PostgreSQL** is two different things under one DSN. Three modules —
  [`test_configuration_baseline.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/product_store/test_configuration_baseline.py),
  [`test_write_admission.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/product_store/test_write_admission.py) and
  [`tests/service/test_apply_versus_verify_race.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/service/test_apply_versus_verify_race.py)
  — parametrize their contracts over SQLite and PostgreSQL, and only the `postgresql`
  parameter carries the `integration` mark. Alongside them,
  [`test_contract.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/product_store/test_contract.py) contributes two standalone
  marked tests that are not parametrized: `test_postgresql_run_store_initializes_against_a_real_server`,
  a schema-bootstrap check, and `test_postgresql_initialization_ignores_same_named_constraints_in_a_sibling_schema`,
  which creates two schemas. It also adds a `postgresql` parameter to its redaction tests. Only a
  real server can make these checks.

  Both kinds need two things. Set `PRODUCT_STORE_TEST_POSTGRESQL_DSN` to a connection string
  for a PostgreSQL server you can write to, either a URL or `key=value` pairs. Install the
  `psycopg` driver (`psycopg[binary]` works).

  The tests do not touch existing tables. The module-level fixtures create one generated
  schema per test module for the session. Each standalone or redaction case creates its own
  schema. Every fixture drops only the schemas it created. Its scoped `search_path` excludes
  `public`, so a DSN aimed at the wrong database cannot reach another schema's tables:

  ```bash
  PRODUCT_STORE_TEST_POSTGRESQL_DSN="postgresql://postgres:probe@127.0.0.1:55433/storeprobe" \
    uv run --with 'psycopg[binary]' pytest -m integration tests/product_store tests/service
  ```

  On a pull request that changes files matched by the `sync_all` filter in
  `.github/file-filters.yml`, CI runs the `product-store-postgresql` job ("Product store on
  PostgreSQL") in `workflow-tests.yml`, which starts the same pinned `postgres:16-alpine` image the Compose
  bundle ships and runs `tests/product_store`, `tests/service/test_apply_versus_verify_race.py`
  and the write-lock integration tests in `tests/integration/test_apply_guard_integration.py`.
  The job sets both `PRODUCT_STORE_TEST_POSTGRESQL_DSN` and `APPLY_GUARD_TEST_POSTGRESQL_DSN`
  to that server and uses `invoke tests.tests-product-store-postgresql`, which fails when
  either setting is unset, when any test skips (a missing `psycopg` or an unreachable server
  skips rather than fails under plain `pytest -m integration`), or when no test is selected.
  The write-lock tests terminate backends, so point both settings at a disposable database
  only. To run the same check locally:

  ```bash
  docker run -d --name product-store-pg -e POSTGRES_PASSWORD=probe -e POSTGRES_DB=probe \
    -p 127.0.0.1:55439:5432 postgres:16-alpine@sha256:cf78e76683b9ca8c5733cbbdce6c9262b45b6767934dd0a95e671f9a0fc20685
  for i in $(seq 30); do
    docker exec product-store-pg pg_isready -U postgres -d probe && break
    sleep 2
  done
  export PRODUCT_STORE_TEST_POSTGRESQL_DSN="host=127.0.0.1 port=55439 user=postgres password=probe dbname=probe"
  export APPLY_GUARD_TEST_POSTGRESQL_DSN="$PRODUCT_STORE_TEST_POSTGRESQL_DSN"
  uv run invoke tests.tests-product-store-postgresql
  ```

  To confirm the check refuses to pass without a server, unset either variable or point it at
  a closed port (`port=1`); the task exits non-zero in both cases. Clean up with
  `docker rm -f -v product-store-pg`.

  Real PostgreSQL also backs three other checks: the opt-in `integration` selection above, the
  nightly end-to-end workflow, and the Compose lifecycle qualification, which starts `sync-api`
  on PostgreSQL. The pull-request job is the only one of these that runs on pull requests and fails
  when the product store tests cannot run. It runs when a pull request changes files that
  trigger the `sync_all` filter, not on every pull request.

  In `tests/product_store/test_contract.py`, the `postgresql-emulated` profile and the
  `..._on_sqlite_and_emulated_postgresql` tests run against SQLite through a
  `%s`-translating adapter. They check the store's PostgreSQL code paths, not a PostgreSQL
  server; the real-server cases are the `integration`-marked ones listed above.

V3 refuses configured sync stores, including Redis. The refusal checks are unit tests and
need no Redis server:

```bash
uv run pytest tests/test_sync_store_policy.py tests/service/test_sync_store_policy.py
```

Most of the modules under [`tests/integration/`](https://github.com/opsmill/infrahub-sync/tree/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/integration)
also describe their setup in a module docstring, including the warnings about disposable
targets.

##### Run the complete tier

This sequence uses the development stack and the local NetBox. Run it
from the repository root. The values in angle brackets come from the `netbox.seed` output; do
not commit them. The other values are the development defaults of `development/docker-compose.yml`.

1. Start the services and create the three test databases:

   ```bash
   uv run invoke dev.infrahub
   for database in apply_guard_test product_store_test storage_test; do
     docker exec infrahub-sync-dev-postgres-1 createdb -U postgres "$database"
   done
   ```

2. Set the environment:

   ```bash
   export INFRAHUB_ADDRESS="http://127.0.0.1:8000"
   export INFRAHUB_API_TOKEN="06438eb2-8019-4776-878c-0941b1f1d1ec"
   export APPLY_GUARD_TEST_POSTGRESQL_DSN="postgresql://postgres:devpassword@127.0.0.1:5440/apply_guard_test"
   export PRODUCT_STORE_TEST_POSTGRESQL_DSN="postgresql://postgres:devpassword@127.0.0.1:5440/product_store_test"
   export INFRAHUB_SYNC_STORAGE_INTEGRATION_DATABASE_URL="postgresql://postgres:devpassword@127.0.0.1:5440/storage_test"
   export INFRAHUB_SYNC_STORAGE_INTEGRATION_S3_BUCKET="infrahub-sync"
   export INFRAHUB_SYNC_STORAGE_INTEGRATION_S3_ENDPOINT_URL="http://127.0.0.1:9010"
   export AWS_ACCESS_KEY_ID="devaccesskey"
   export AWS_SECRET_ACCESS_KEY="devsecretkey"
   ```

3. Run the tier with the skip report. Leave `NETBOX_URL` and `NETBOX_TOKEN` unset here, because
   the saved-plan family needs its own fresh Infrahub (step 4):

   ```bash
   uv run pytest -m integration -rs
   ```

   The default summary gives only a skip count. `-rs` adds one `SKIPPED` line for each skipped
   test, and the line names the missing setting or unreachable service. Check those lines before
   you report the tier as passed.

4. Run the saved-plan family on a fresh Infrahub, with the schema snapshot loaded:

   ```bash
   uv run invoke dev.destroy
   uv run invoke netbox.seed
   uv run invoke dev.infrahub
   uv run infrahubctl schema load tests/data/nightly_schema --wait 120
   export INFRAHUB_SYNC_API_URL="http://127.0.0.1:8001"
   export INFRAHUB_SYNC_API_TOKEN="infrahub-sync-dev-token"
   export NETBOX_URL="<URL printed by netbox.seed>"
   export NETBOX_TOKEN="<token printed by netbox.seed>"
   uv run pytest -m integration -rs tests/integration/test_saved_plan_apply_integration.py
   ```

   `dev.destroy` also removes the three test databases, so run step 4 after step 3.

5. Remove the services and their data:

   ```bash
   uv run invoke dev.destroy
   uv run invoke netbox.destroy
   ```

The nightly workflow runs the same families through `.github/scripts/nightly_e2e.py`, which
derives the settings from the development stack's resolved Compose file.

What these tests do to their targets differs, and the difference matters when you choose what to
point them at:

- **Prefect idempotency** contacts nothing external. It writes only temporary local state under
  `tmp_path` and tears it down.
- [`test_destination_schema_live_read.py`](https://github.com/opsmill/infrahub-sync/blob/d9ef147c569a42ec4471bba78ec270c343cdfa28/tests/integration/test_destination_schema_live_read.py)
  reads a live Infrahub's schema and performs no mutation.
- **Every other live-backed family** mutates, locks or writes the target it names — Infrahub
  branches and nodes, the guard and product-store databases, the durable store, or the
  development stack. Point each of those at something disposable.

##### The `from-netbox` example check

The `from-netbox` example check runs the shipped `examples/netbox_to_infrahub` package
through the Sync API: register it, then `plan` and `sync` into an Infrahub branch. It is not a
pytest test. Run it by hand when you change the example mapping, the NetBox adapter, or the
pinned NetBox image, and record the result in the pull request. The nightly
end-to-end workflow also runs it against the pinned local `demo` dataset.

It runs against the local `demo` dataset, never the public NetBox demo. The public demo is
shared, so other users change its data between runs. The `demo` dataset is the official
NetBox demo data from `netbox-community/netbox-demo-data`, restored from a SQL dump that is
pinned to one commit and one SHA-256 checksum. `netbox.seed --dataset demo` downloads the
dump into the `.netbox/` directory, which Git ignores. It stops before it touches the database
if the checksum does not match.

Run these commands from the repository root:

1. Load the `demo` dataset. The task prints the NetBox URL, `http://localhost:8082`, and the
   development token.

   ```bash
   uv run invoke netbox.seed --dataset demo
   ```

2. Start a fresh development stack. The package names the stored credentials `netbox-token`
   and `infrahub-token`. Once the Sync API runs, `dev.infrahub` stores both through it:
   `infrahub-token` with the stack's Infrahub admin token, and `netbox-token` with the local
   NetBox's development token, because the local NetBox runs. To store another value, export
   `INFRAHUB_SYNC_DEV_NETBOX_TOKEN` or `INFRAHUB_SYNC_DEV_INFRAHUB_TOKEN` before the task; only
   the tasks read these two variables, and no Sync service receives them. `dev.infrahub` also
   connects the worker to NetBox's network.

   ```bash
   uv run invoke dev.destroy
   uv run invoke dev.infrahub
   ```

3. Load the schema library into the development stack's Infrahub. The example maps onto the 16 schemas
   of the `infrahub/traditional-infrastructure-sot` Marketplace collection.
   `tests/data/nightly_schema/` contains a snapshot of that collection, and the nightly
   workflow loads the same snapshot. The token is the development admin token that
   `development/docker-compose.infrahub.yml` defaults to.

   ```bash
   export INFRAHUB_ADDRESS="http://127.0.0.1:8000"
   export INFRAHUB_API_TOKEN="06438eb2-8019-4776-878c-0941b1f1d1ec"
   uv run infrahubctl schema load tests/data/nightly_schema --wait 120
   ```

   To check the example against the current Marketplace version instead, download the
   collection and load that copy:

   ```bash
   uv run infrahubctl marketplace get infrahub/traditional-infrastructure-sot --collection --output-dir .netbox/schemas
   uv run infrahubctl schema load .netbox/schemas --wait 120
   ```

   `marketplace get` waits five seconds for each Marketplace response and has no timeout
   option. When the Marketplace answers more slowly, the command fails with
   `Marketplace request failed: ReadTimeout` and writes no files. Repeated attempts can fail
   the same way. In that case, load the snapshot. If the Marketplace version differs from the
   snapshot, record the difference in the pull request.

4. Write the local package and register it. The shipped package names the public NetBox
   demo and an Infrahub on port 8000. `netbox.demo-package --dev-stack` writes
   `.netbox/from-netbox.local.yml`, a copy that points at the addresses the worker container
   reaches: NetBox at `http://netbox:8080` and Infrahub at `http://infrahub-server:8000`. The
   mapping and the stored credential names stay the same. Pass `--infrahub-url` to use another
   Infrahub address.

   ```bash
   uv run invoke netbox.demo-package --dev-stack
   export INFRAHUB_SYNC_API_URL="http://127.0.0.1:8001"
   export INFRAHUB_SYNC_API_TOKEN="infrahub-sync-dev-token"
   uv run infrahub-sync configs register .netbox/from-netbox.local.yml --reason "register the local NetBox demo import"
   ```

5. Create the branch, then run `plan` and `sync` with the `config_id` and `registry_version`
   from the registration.

   ```bash
   uv run infrahubctl branch create netbox-import
   uv run infrahub-sync plan --config-id <config-id> --version <version> --branch netbox-import --reason "review the local NetBox demo import"
   uv run infrahub-sync sync --config-id <config-id> --version <version> --branch netbox-import --reason "import the local NetBox demo data"
   ```

On the pinned dataset and the current example mapping, the plan has 1,687 operations, all
creates. It holds no delete for the nodes that Infrahub creates itself, such as the built-in
`default` IP namespace. A second plan on the same data holds 0 operations. After the sync,
the object count of each kind on the `netbox-import` branch equals that kind's planned
operations, except `IpamNamespace`: the branch also holds the `default` namespace, so its count
is one more than the planned creates. `INFRAHUB_CREATED_NODES` in
`.github/scripts/nightly_e2e.py` records that difference. A different count means that the mapping, the adapter, or the pinned data
changed. Explain that change in the pull request.

When you finish, remove both stacks and their data volumes:

```bash
uv run invoke dev.destroy
uv run invoke netbox.destroy
```

##### The `v2-gate` suite

The `v2-gate` suite checks that a v2 configuration converted by `configs convert` plans no
change against the data v2 wrote. It is a suite of `.github/scripts/nightly_e2e.py`, not a
pytest test, and the nightly end-to-end workflow runs it after the `from-netbox` check.

The suite sets up the same services as the `from-netbox` check, then runs these steps:

1. It removes the development stack, loads the pinned `demo` dataset into the local NetBox,
   starts the development stack and loads the schema snapshot from `tests/data/nightly_schema/`.
2. It creates the `v2-gate` branch in Infrahub.
3. It installs `infrahub-sync==2.0.1` from PyPI in its own environment with `uvx`, together
   with `pynetbox==7.8.0`, and runs v2 `generate` and `sync` with
   `tests/data/v2_examples/netbox_to_infrahub/config.yml` on the `v2-gate` branch. v2 receives
   only `PATH`, `HOME`, `TMPDIR` and its NetBox and Infrahub variables.
   The configuration is the NetBox example of the `2.0.2` tag, because the `2.0.1` example maps
   kinds that the loaded schema does not have.
4. It converts the same `config.yml` with `configs convert --live-schema --yes`, using the host
   addresses of NetBox and Infrahub. The conversion reads the NetBox declaration from the stack's
   Sync API, which registered the NetBox adapter file of the image. It then sets the package's addresses to the ones the Sync
   worker reaches on the stack's networks (`http://netbox:8080` and
   `http://infrahub-server:8000`). It registers the package and runs `plan` on the `v2-gate`
   branch. NetBox does not change between the v2 sync and the plan.
5. When the plan holds updates, it reads each updated node on the `v2-gate` branch by its kind
   and the destination ID that `runs plan --detail` prints, to get the values v2 wrote.
6. It compares the plan with `tests/data/v2_gate/expected_deletes.yml` and
   `tests/data/v2_gate/expected_left_out.yml`, and writes
   `.dev/nightly-e2e/gate-result.json`.

The suite passes only when all of these hold:

- The plan holds no creates and no updates.
- Every record left out because of a problem, and every problem, is on the reviewed list
  `tests/data/v2_gate/expected_left_out.yml`. An entry matches on its list (`left_out` or
  `problem`), its type, its kind and its identity.
- Every record left out because it depends on another record depends on an accepted record,
  directly or through other dependent records.
- Every delete is on `tests/data/v2_gate/expected_deletes.yml`, matched on its kind and its
  identity, or is of a kind that has an accepted record left out.
- The plan detail lists as many operations as the `operations:` total in the plan summary.
- The plan computed deletes: the summary shows `delete_operations_computed: true`.

The suite reads the two lists with `runs plan <run-id> --left-out` and `--problems`.

The reviewed lists hold the records that the destination schema cannot represent. On the pinned
`demo` dataset, Infrahub identifies racks, VLANs and devices by fewer fields than NetBox, so
NetBox records that differ only in their site, rack or VLAN group map to one Infrahub node.
v2 wrote such records into one node. Those Infrahub nodes then match no source record, which
is why the plan records deletes of their kinds. Apply never executes a delete.

`gate-result.json` records the v2 version, the Infrahub version, the dataset commit and
SHA-256, the counts, the accepted entries, and each unexpected entry with its kind and identity.
For an update, the entry gives each field that differs with `v2`, the current value of that
field on the `v2-gate` branch, which is the value v2 wrote, next to `v3`, the value V3 would
write. When the suite cannot read the node or the field, `v2` holds `<not read>`. Treat every
unexpected entry as a defect in V3 or in the conversion.

Add an entry to either list, with its reason, only in a pull request where a reviewer accepts
the reason. List only records that the destination schema cannot represent: the records that
depend on them, and the deletes of their kinds, are accepted without entries. Review both lists
when the pinned `demo` dataset, the NetBox example in `tests/data/v2_examples/` or the way a plan
reports records left out and problems changes. A failure of this suite fails the nightly job.

Run it from the repository root, with Docker running and no other development stack or NetBox
in use, because the suite resets both:

```bash
uv run python .github/scripts/nightly_e2e.py suite v2-gate
```

In the nightly workflow, the result is uploaded as the `nightly-e2e-v2-gate-result` artifact.
When you finish a local run, remove both stacks as for the `from-netbox` check.

##### The saved-plan write-surface qualifications

Three live qualifications exercise the saved-plan write surface end to end.

`tests/integration/test_saved_plan_apply_integration.py` runs the full
NetBox → Infrahub path through the Sync API on a **keyed slice**: `BuiltinTag`, `LocationSite`,
`LocationRack`, `OrganizationManufacturer`, `DcimPlatform` and `DcimDeviceType`
are seeded, and `DcimDevice` is the kind under test. Every one declares
`human_friendly_id: ['name__value']`, so every planned write renders a key. It
needs the pinned schema library loaded, a NetBox carrying the deterministic
dataset (sites `site-a`/`site-b`/`site-c`, devices `dev-01`…`dev-40`, tags
`tag-01`…`tag-10`), and the Sync API variables and `NETBOX_URL` / `NETBOX_TOKEN` alongside the
Infrahub variables — see [Saved-plan apply](#integration) above for
provisioning. **Three tests must pass**: the apply commits every create and update and applies
no delete, a new plan after the apply holds no create and no update, and the peer sets at the
destination match the plan.

Since the source adapters left the Sync package, the plan and the apply run in the worker, not
in the test process. Three checks that patched code in the test process are therefore gone: that
an apply calls no extraction, that a crash injected before or after one write leaves the
destination convergent, and the record of the query that the peer resolver sends. The
ambiguous-peer check, which could not run on a keyed slice, is gone too.

**It needs a fresh disposable Infrahub for each run.** The suite writes and does
not clean up: it perturbs the destination with a per-run canary and then asserts
the derived plan carries the create, update and delete those perturbations imply.
A second run against the same instance sees the first run's canary and fails in
setup. Reset between runs.

Three further qualifications need no source system, only `INFRAHUB_ADDRESS` and
`INFRAHUB_API_TOKEN`:

- `tests/integration/test_infrahub_replace_set_shrink_integration.py` — keyed
  planned writes, applied and re-applied with the same result;
- `tests/integration/test_infrahub_keyed_write_integration.py` — a kind whose
  human-friendly ID crosses a relationship, created and then re-applied to prove it
  converges rather than duplicating; an update keyed by its recorded id, renaming in
  place; and a recorded id the destination cannot find, refused with nothing written;
- `tests/integration/test_infrahub_lineage_integration.py` — an import account that holds
  only its documented permissions: the values and edges it creates have it as source, the
  nodes have it as `created_by`, an apply with another account's token is refused with
  nothing written, and a removed permission is recorded as a missing permission. It also
  names a group, an account and a repository as `source`, and checks the one permission
  each lookup needs. Its `INFRAHUB_API_TOKEN` must be able to manage accounts and
  permissions, such as the initial admin token, and anonymous access should be off. It
  creates accounts, roles, groups, repositories and permissions, which Infrahub keeps on
  every branch, and deletes them after each test. Two parts are opt-in and skip without
  their setting:
    - `INFRAHUB_SYNC_LINEAGE_REPOSITORY_LOCATION` runs the repository tests. Infrahub clones
  a repository when it is created, so the setting must be a Git location that the
  Infrahub server and its task workers can clone. For a local Compose project, copy a
  bare repository into those containers with `docker cp` and use its `file://` path, such
  as `file:///tmp/lineage-repo.git`.
    - `INFRAHUB_SYNC_LINEAGE_WRITE_DEFAULT_BRANCH=1` runs the default-branch test, which
  plans and applies on `main` with the permission set for the default branch. It loads
  the throwaway schema on `main` and leaves it there; it deletes the nodes it writes on
  `main`. Set it only for a disposable Infrahub, never for a shared one.

  Each runs on a branch the test creates and deletes, except the default-branch test.

The interface kinds are covered there: they are written like any other kind now, and
what the test pins is that the destination converges them.

#### Nightly end-to-end report

`.github/workflows/workflow-nightly-e2e.yml` runs the integration tests, the
development stack's smoke tests, saved-plan live tests, `from-netbox` check, and `v2-gate` suite
against disposable services. A scheduler outside GitHub can dispatch it each night. To dispatch one run
manually, use a full commit SHA already merged into `feature/v3-develop`:

```bash
gh workflow run workflow-nightly-e2e.yml --ref feature/v3-develop -f sha=<full-40-character-sha>
```

The NetBox suites load the bundled `traditional-infrastructure-sot` schema snapshot from
`tests/data/nightly_schema/` and verify its content digest. Review the schema and expected
demo counts before updating the snapshot and digest.

The requested commit must contain `.github/scripts/nightly_e2e.py` and this
workflow. An older commit cannot run these suites, even if the dispatch uses
the current workflow file.

The workflow checks out that exact commit and refuses one that is not an ancestor
of the current `feature/v3-develop` head. In the GitHub Actions run, open the job
summary for pass, fail, and skip counts and duration by suite. Download the
`nightly-e2e-junit` artifact for individual test results. A failed suite also
uploads its container logs in
`nightly-e2e-failed-container-logs`. The workflow reports failures but is not a
required pull-request check and does not publish a release candidate.

#### Smoke

```bash
uv run invoke dev.infrahub
uv run invoke dev.smoke
```

`dev.smoke` seeds the smoke dataset and then runs `pytest -m smoke tests/dev_stack/smoke -q`
against the running stack. It writes: the seed creates a device on `main` and forks the
`preview-smoke` branch, and the suite drives real plan and apply runs against that branch.
Every test in it skips rather than fails when the stack is not reachable. Every test also
skips when the container that publishes the Sync API port belongs to another Compose project than
the one `dev.smoke` names, and `dev.smoke` then stops before it seeds, so neither writes to another
stack. A stack started from another checkout with the default project name (`infrahub-sync-dev`)
passes that check.

The suite runs in a single process by design. Its modules share one Infrahub branch and one
Prefect deployment, and a collection hook orders them against each other; a distributed run
would split that ordering across workers.

**Two modules under `tests/dev_stack/smoke/` are not part of that tier.** They carry no `smoke`
marker, so they already run in the ordinary unit gate, and they need no stack:

| Module | What it covers |
|---|---|
| `test_evidence.py` | The two helpers the live qualification rows capture evidence with, plus a read of [Contributing](../../contributing.mdx) that holds the documented setup command to the pinned package manager |
| `test_smoke_request_shapes.py` | That the smoke suite's request bodies are the ones the shipped API accepts |

Directory is not marker: do not assume a module under `tests/dev_stack/smoke/` is opt-in. If you
touch Contributing or the smoke suite, run the unmarked set directly as a fast pre-check:

```bash
uv run pytest -q -m "not smoke" tests/dev_stack/smoke
```

[Local development stack](../../development-stack.mdx) is the full procedure for the stack
itself.

#### The package index of the development stack

Use the package index of the development stack to try adapter features on a live stack before
any adapter package is published to PyPI: an install from an adapter source or a source archive,
and the build of an adapter that extends a maintained one.

```bash
uv run invoke dev.demo
```

`dev.demo` runs `uv run invoke adapters.publish-local`, which builds the wheel of each project
under `adapters/` into `development/package-index/` with its index pages (PEP 503) and creates the
development certificate authority when it is missing. It then starts the `demo` preset, which
selects the Compose profile `package-index`, and sets
`INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS=https://package-index/simple/` on the build worker.
`dev.preview` also runs `adapters.publish-local` and sets that worker value.

`adapters.publish-local` names each project it skipped and the reason. A project it skipped is
not in the index, so a build that needs that package fails in the download step. Read the
output before you treat a failed build as a defect of the adapter.

To lock a project against the index from your computer, add
`https://localhost:8443/simple/` as an index of the project and set `SSL_CERT_FILE` to
`development/package-index/ca.pem` before `uv lock`. The procedure, and the additional index
that `ipfabricsync` needs, are in
[Use the package index of the stack](../../development-stack.mdx#use-the-package-index-of-the-stack).

The tests of the task and the profile are offline and run in the unit tier:
`tests/tasks/test_adapters_publish_local.py` builds stand-in wheels and checks the index, the
SHA-256 of each link, a second run and the certificates; `tests/compose/test_package_index_profile.py`
reads the Compose file. Neither starts the service.

#### Image smoke

```bash
docker build -f development/Dockerfile -t infrahub-sync:smoke .
INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync VERSION=smoke uv run pytest -m docker tests/image/test_image_artifact.py tests/image/test_no_vendor_client.py tests/image/test_build_proxy.py
```

This is what the image check runs on a pull request, once per platform, on a native
`linux/amd64` and a native `linux/arm64` runner. It checks that the CLI answers `--help`, that
the API answers `GET /api/version`, that the image holds the built web interface, that the image carries its OCI labels, and that the Python environment of the image holds no maintained source adapter and no vendor client of one, outside the adapter files, except `prometheus-client`, which Prefect requires. The revision label
case compares the label to the commit checked out, so a local build without labels fails that
case. Pass the same `--label` values CI passes to reproduce it in full.

The tests skip when `INFRAHUB_SYNC_DOCKER_IMAGE` or `VERSION` is unset, so confirm they ran before treating a
green result as evidence.

#### Compose (opt-in)

```bash
docker build -f development/Dockerfile -t infrahub-sync:compose-test .
INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync VERSION=compose-test uv run pytest -m compose tests/compose
```

The Compose suite brings up the root `docker-compose.yml` through a Docker daemon, against the
image you built, and tears it down. The nightly workflow runs the same command; no pull request
job runs it. Run it by hand when a change touches the Compose deployment. It keeps the
ordinary Docker and platform skips, so confirm what ran before claiming it passed.

The suite gives `sync-api` a test value of `INFRAHUB_SYNC_ENCRYPTION_KEY`, and gives `sync-api`
and `sync-worker` a test value of `INFRAHUB_SYNC_WORKER_TOKEN`. The root file sets
`INFRAHUB_SYNC_API_URL` of the worker itself. No service receives an
`INFRAHUB_SYNC_CREDENTIAL_*` variable. A test that runs a package creates the stored credentials
that the package names through the Sync API, with `create_credentials_through_api` in
`tests/helpers/stored_credentials.py` and the token of `admin`.

The nightly workflow runs the Compose suite once on `linux/amd64` (`ubuntu-22.04`) and once on
`linux/arm64` (`ubuntu-24.04-arm`) by default, each in its own job. To find out how often the
suite fails at random, dispatch the workflow with a repeat count: `compose_repeat` (1 to 20)
runs the suite that many times on each architecture, and `compose_architectures` (`both`,
`amd64` or `arm64`) chooses where. Each run is its own job on a new runner, and one failed run
does not stop the others:

```bash
gh workflow run workflow-nightly-e2e.yml --ref feature/v3-develop \
  -f sha=<full-40-character-sha> -f compose_repeat=10 -f compose_architectures=both
```

Whether the suite passes 10 runs in a row on each architecture is not known yet; issue #420
tracks that measurement.

The suite includes `tests/compose/test_testcontainers_fixture.py`, which needs the
`testcontainers` extra described below. Install it before you run the suite:
`uv sync --extra dev --extra prefect --extra service --extra testcontainers`.

#### End-to-end tests with `infrahub_sync.testcontainers` (experimental)

`infrahub_sync.testcontainers` is experimental: its fixture names and settings can change in
any release. It gives a test class a running Infrahub and a running Sync deployment, so a
test can register a configuration package, plan it and apply it against a real Infrahub.

Install the `testcontainers` extra, on Python 3.11 or later:

```bash
pip install "infrahub-sync[testcontainers]"
```

A test class inherits `TestInfrahubSyncDocker`. For each class, it starts Infrahub through
`infrahub-testcontainers`, then the Sync deployment from the root `docker-compose.yml` that
the package ships. It connects `sync-worker` to the Infrahub network, so a package reaches
Infrahub at `http://infrahub-server:8000`. After the class, it stops both deployments and
removes their volumes. When a test of the class fails, it reports the Sync services' logs
as a warning.

```python
from pathlib import Path

import httpx
import pytest

from infrahub_sync.testcontainers import TestInfrahubSyncDocker


class TestMyPackage(TestInfrahubSyncDocker):
    @pytest.fixture(scope="class")
    @classmethod
    def infrahub_sync_compose_files(cls) -> list[Path]:
        # Optional: extra Compose files for the Sync deployment, passed with `-f`
        # after the root file, in order. The default is an empty list.
        return [Path(__file__).parent / "sync.override.yml"]

    def test_the_api_answers(self, sync_api_url: str, sync_api_token: str) -> None:
        headers = {"Authorization": f"Bearer {sync_api_token}"}
        assert httpx.get(f"{sync_api_url}/configs", headers=headers).status_code == 200
```

The class adds these fixtures to the ones `TestInfrahubDocker` provides, such as
`infrahub_port`:

- `infrahub_sync_image`: the Sync image that every Sync service runs.
- `infrahub_sync_compose_files`: the extra Compose files for the Sync deployment.
- `infrahub_sync_compose`: the Sync deployment, written to disk and not started.
- `infrahub_sync_app`: the started Sync deployment.
- `sync_api_url`: the Sync API address on `127.0.0.1`, at the port Docker published.
- `sync_api_token`: the API token that the test deployment's `cli` service presents
  (`INFRAHUB_SYNC_API_TOKEN`); by default, the token of the `admin` account.

Two variables select the Sync image, the same two the root file reads:

- `INFRAHUB_SYNC_DOCKER_IMAGE` sets the repository. The default is
  `registry.opsmill.io/opsmill/infrahub-sync`.
- `VERSION` sets the tag. The default is the installed `infrahub-sync` version.

To test the image built from your checkout, build it and name it with both variables:

```bash
docker build -f development/Dockerfile -t infrahub-sync:my-test .
INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync VERSION=my-test uv run pytest -m compose tests/compose/test_testcontainers_fixture.py
```

Each other variable the root file reads takes its value from the environment of the test
process when it is set there, and a test value otherwise. Export a variable before the class
starts to change it. For example, `INFRAHUB_SYNC_API_PORT` defaults to `0`, so Docker
publishes the Sync API on a free loopback port; export a port number to choose the port
yourself. The test values are not real credentials. They include a fixed
`INFRAHUB_SYNC_ENCRYPTION_KEY` and a fixed `INFRAHUB_SYNC_WORKER_TOKEN`
(`infrahub_sync/testcontainers/helpers.py`). A test creates the stored credentials that its
package names through the Sync API before it registers the package.

The Infrahub version comes from `infrahub-testcontainers`: by default it is the version of
the installed `infrahub-testcontainers` package. The `testcontainers` extra requires
`infrahub-testcontainers` 1.11.9 or later, and `uv.lock` pins 1.11.9, so the fixture runs
Infrahub 1.11.9. Set `INFRAHUB_TESTING_IMAGE_VER` to run another Infrahub version.

### `tests.check-310`

```bash
uv run invoke tests.check-310
```

This reproduces the three CI legs your active environment cannot reach:

1. `ty` with the Python 3.10 exclusions — `--exclude infrahub_sync/service --exclude tests/service
   --exclude infrahub_sync/testcontainers --exclude tests/testcontainers`;
2. the unit tests on Python 3.10 with the `dev` and `prefect` extras;
3. the unit tests on Python 3.10 with the `dev` extra alone, which is the base install that
   has no service dependencies.

It builds its environments under `.dev/check-310-venv` and leaves your active `.venv`
alone, and it stops at the first failing leg.

**When Python 3.10 is not installed, the task checks nothing and exits zero.** Its output
says that it skipped and names each leg it did not check. Install an interpreter with
`uv python install 3.10` and re-run before treating the task as evidence.

### Related

- [Testing](testing.md) — what makes a test worth having.
- [Quality gates](../knowledge/quality-gates.md) — what `invoke lint` and `invoke format` run.
- [Testing adapters](testing-adapters.md) — the coverage an adapter must ship.
- [Testing an adapter](../guides/testing-an-adapter.md) — how to write and run those tests.
- [Repository tour](../knowledge/repository-tour.md) — which part of the tree each suite covers.
