# Tasks: The Sync API sets up its own deployment, without the `sync-bootstrap` container

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/start-sequence.md](contracts/start-sequence.md), [contracts/bootstrap-command.md](contracts/bootstrap-command.md), [quickstart.md](quickstart.md)

**Tests**: required. One task is one edit with its tests. Write the tests first, run them, view them fail, then write the code that makes them pass.

**Format**: `- [ ] T### [P?] [US?] Description with file path (requirement)`

- **[P]**: the task touches other files than the tasks next to it, and needs none of them.
- **[US1] to [US5]**: the user story of the specification. Tasks without a label serve several stories.

## How the work is divided

- One pull request holds all tasks. Its commits have the order of [the plan](plan.md#order-of-the-work): the Sync API (phases 1 to 5), the Compose files with the development tasks and the tests (phases 6 to 8), the documentation and the records (phases 9 and 10), and the gate (phase 11).
- Each phase is one chunk: one worker with a clean context completes it, and ends it with a commit. The phases run in order, one worker at a time.

**Pushing the branch and opening the pull request are not tasks.** Each needs the explicit approval of the user. An approval by another agent is not enough. The pull request needs exactly one release-intent label, `changes/major`, `changes/minor` or `changes/patch`, which the user chooses.

## Rules for every chunk

**Environment.** Run this once:

```bash
uv sync --extra dev --extra prefect --extra service
```

Then call every tool with `uv run --no-sync`. A plain `uv run` removes the extras, and the tests of the service then fail.

**Tests.** Run the command of the chunk, not the full unit tier. The full unit tier, `invoke format`, `invoke lint` and `ruff check .` over the whole repository run once, in the gate. A point in the list of a task is one test or one parametrized test, because the constitution asks for tests with a single purpose.

**Before the commit of a chunk:**

- run `uv run --no-sync ruff format <files>` and `uv run --no-sync ruff check <files>` on the Python files that changed;
- run `uv run --no-sync rumdl check <files>` on the Markdown and MDX files that changed, except those under `dev/specs/`, which `rumdl` does not check;
- mark the tasks of the chunk as `[X]` in this file.

**Commit.** Use `git commit -m "<subject>" -- <paths>` with explicit paths. End the message with the `Co-Authored-By` line of the agent, and without a link to the session. Do not use `git stash`: other worktrees share it.

**Docker.** Other stacks can run on the same machine:

- Before a test that starts containers, run `docker ps --format '{{.Names}} {{.Ports}}'`. The Compose suite publishes the fixed ports 8031, 8051, 8061, 8071 to 8076 and 8081, and this work adds 8077 to 8079, 8082 to 8084 and 8091. When another stack uses one of them, do not stop that stack. Report the conflict.
- Use the image `infrahub-sync:spec-041`, and never `infrahub-sync:dev`, which the development stack uses.
- Delete only containers, volumes and projects that this work created, by their name.

**The image and its settings.** The phases that run image or Compose tests build the image and export three settings. The third one keeps the project names apart from those of another run:

```bash
git submodule update --init --depth 1 frontend/vendor/infrahub
docker build -f development/Dockerfile -t infrahub-sync:spec-041 \
  --label org.opencontainers.image.version=3.0.0a8 \
  --label org.opencontainers.image.revision="$(git rev-parse HEAD)" .
export INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync VERSION=spec-041 INFRAHUB_SYNC_COMPOSE_PROJECT_PREFIX=sync-041
```

An image test compares the revision label with the last commit, so run the image tests before the next commit.

**The PostgreSQL server.** The phases that run PostgreSQL tests start a disposable server and export one setting. They delete the server at their end with `docker rm -f -v spec-041-pg`:

```bash
docker run -d --name spec-041-pg -e POSTGRES_PASSWORD=probe -e POSTGRES_DB=probe -p 127.0.0.1:55441:5432 \
  postgres:16-alpine@sha256:cf78e76683b9ca8c5733cbbdce6c9262b45b6767934dd0a95e671f9a0fc20685
until docker exec spec-041-pg pg_isready -U postgres -d probe; do sleep 2; done
export PRODUCT_STORE_TEST_POSTGRESQL_DSN="host=127.0.0.1 port=55441 user=postgres password=probe dbname=probe"
```

**A test that skips is not a test that passes.** The image, Compose and PostgreSQL tests skip when a setting is missing. Run them with `-rs`, and read the number of skipped tests.

**The package version of the branch is 3.0.0a8**, the version of the last release. A database of the released image therefore has the same version in its record and no setup hash. Do not change the version. A test that needs an earlier version writes `3.0.0a7` in the record, and one that needs a later version writes `99.0.0`.

---

# Part 1: the Sync API

## Phase 1: Store the setup hash next to the bootstrap record

**Goal**: the product store has the table `setup_hash` and the module functions of [data-model.md](data-model.md#functions-of-the-product-store). Nothing uses them yet. The method `write_bootstrap_record` of the projection stays until phase 5, because `bootstrap.py` still calls it.

**Independent test**: a database made with the schema of 3.0.0a8 is opened, gets the table, and then holds one row in each of the two tables.

- [X] T001 Add the table and its functions in `infrahub_sync/product_store/store.py`, next to `bootstrap_record` and `read_bootstrap_record`, and export them in `infrahub_sync/product_store/__init__.py`: `CREATE TABLE IF NOT EXISTS setup_hash (record_id INTEGER PRIMARY KEY CHECK (record_id = 1), inputs_sha256 TEXT NOT NULL);`, `read_setup_hash`, and the module function `write_bootstrap_record`, which commits once. Add no entry to `_COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD`. Tests in `tests/product_store/test_bootstrap_record.py`, on SQLite and PostgreSQL, and the list of exported names in `tests/product_store/test_contract.py` (FR-012):
    - `read_setup_hash` returns `None` when the table or the row does not exist;
    - `write_bootstrap_record` writes both rows, and a second write replaces the hash;
    - a write for the same version and work pool keeps `completed_at`;
    - when the second of the two statements fails, neither row changes.
- [X] T002 Test a database made by 3.0.0a8 in `tests/product_store/test_bootstrap_record.py`, on PostgreSQL. Take the schema text from the tag with `git show 3.0.0a8:infrahub_sync/product_store/store.py`, and keep it as test data in `tests/product_store/data/schema_3_0_0a8.sql`. The store opens the database, creates `setup_hash`, and `read_setup_hash` returns `None` (FR-013).
- [X] T003 Move the two read-only checks of `_initialize` in `infrahub_sync/product_store/store.py` to the module function `refuse_unusable_database(cursor, dialect)`, call it from `_initialize`, and export it. Tests in `tests/product_store/test_contract.py`: a missing column, a removed column and two configurations with one name raise the errors of today, an empty database passes, and no table or row changes (FR-011, [research R6](research.md#r6-the-failure-family-of-each-error)).

**Test command**, the second one with [the PostgreSQL server](#rules-for-every-chunk):

```bash
uv run --no-sync pytest -q tests/product_store/test_bootstrap_record.py tests/product_store/test_contract.py
uv run --no-sync pytest -q -rs -m integration tests/product_store/test_bootstrap_record.py \
  tests/product_store/test_contract.py
```

**Checkpoint**: both commands pass without a skipped test, and the work is committed.

---

## Phase 2: Match the schedules in the background until the match succeeds

**Goal**: the Sync API serves before the schedule match ends, and repeats a failed match 60 s after each attempt.

**Independent test**: with a task manager that does not answer, the application answers `/version`. When the task manager answers again, the schedules exist without a restart and without a request.

- [X] T004 [US2] Report the failure of an attempt. In `infrahub_sync/service/orchestration.py`, add `DeploymentMissingError`, a subclass of `OrchestrationUnavailableError`, which `_deployment_id` raises when Prefect answers 404. In `infrahub_sync/service/schedules.py`, `ScheduleService.start()` returns the failure of its attempt, or nothing. Do not change `match_prefect_schedules`. Tests in `tests/service/test_schedule_prefect.py` (FR-014):
    - when the step that stops the schedules of a disabled or deleted owner fails, the match is skipped and the attempt counts as failed;
    - a failure that differs from the one before is an error line when the product store failed or the error is unexpected, and a warning otherwise; the same failure again is a debug line, and one INFO line reports the success after a failure;
    - a missing Prefect deployment gives a warning that names `python -m infrahub_sync.service.bootstrap`, and a schedule that no longer exists does not.
- [X] T005 [US2] Repeat the match in the background. In `infrahub_sync/service/app.py`, `_lifespan` starts one task, next to `_adapter_start_loop`, that calls `ScheduleService.start()` and repeats it 60 s after each failed attempt until the first success. The start does not wait for it. Change only `_lifespan` and the new function, because the branch `040-prometheus-metrics` changes `create_app` (FR-010, FR-014):
    - tests in `tests/service/test_schedule_prefect.py`, with a delay of zero: the application serves while a match does not end, also when the match blocks in a Prefect call; the match is repeated after a failed read, a failed stop step and an unexpected error, and ends at the first success; the task is cancelled when the application stops;
    - one helper in `tests/service/schedule_fixtures.py` waits for the background match, with a time limit and without a fixed sleep. The tests that read the schedules after the start use it: `tests/service/test_schedule_prefect.py`, `tests/service/test_role_surface.py`, `tests/service/test_schedule_roles.py`, `tests/service/test_schedule_owner.py` and `tests/service/test_schedule_takeover.py`.

**Test command**:

```bash
uv run --no-sync pytest -q tests/service/test_schedule_prefect.py tests/service/test_role_surface.py \
  tests/service/test_schedule_roles.py tests/service/test_schedule_owner.py tests/service/test_schedule_takeover.py \
  tests/service/test_interrupted_schedules.py tests/service/test_liveness_policy.py tests/service/test_admin_account.py \
  tests/service/test_bootstrap_adapters.py tests/service/test_serve_site.py tests/service/test_web_site.py \
  tests/service/test_stored_credentials_helper.py
```

**Checkpoint**: the command passes three times in a row, because these tests now wait for a task. The work is committed.

---

## Phase 3: Compute the setup hash, compare the record, and limit each call of the setup

**Goal**: `bootstrap.py` has every part of the setup that needs no lock. `main()` still runs as today, with the new limits and the new order of the steps.

**Independent test**: the same settings give the same hash in two processes, and a Prefect server that never answers ends the bootstrap command within the limit of the step.

- [X] T006 [US3] Add `compute_setup_hash()` to `infrahub_sync/service/bootstrap.py`, with `canonical_json_bytes` of `infrahub_sync/plan/canonical.py` and the eight fields of [data-model.md](data-model.md#setup-hash). It sends no request and refuses nothing. Tests in `tests/service/test_setup_at_start.py` (new) (FR-003):
    - the hash is 64 lower-case hexadecimal characters, and is the same in another process and with another dictionary order;
    - one change of each of the eight fields changes the hash, the deployment definition included;
    - a changed credential of the object store, of PostgreSQL or of Prefect does not change it, nor does a user name or a password in `PREFECT_API_URL`, nor the idle period of a session;
    - settings of the object store or of Prefect that are not set give a hash and no error.
- [X] T007 [US1] Add the comparison of the record to `infrahub_sync/service/bootstrap.py`, with `packaging.version`, and the function that logs the refusal of a later version to `infrahub_sync/service/start_check.py`. Do not change `check_bootstrap_record`, which the worker keeps (FR-002, FR-004, FR-005, FR-016):
    - tests in `tests/service/test_setup_at_start.py`: one case for each row of [the comparison table](data-model.md#how-a-start-compares-the-record-with-itself), for the Sync API;
    - tests in `tests/service/test_start_check.py`: the refusal logs both versions, the text `the bootstrap record names` and the command `python -m infrahub_sync.service.bootstrap`; `check_bootstrap_record` accepts a record that matches with a missing hash, and writes nothing.
- [X] T008 [US1] Limit the object store requests in `infrahub_sync/service/bootstrap.py`: a botocore session that only the setup uses has 3 s to connect, 5 s to read and 3 attempts as the default of its clients, and the boto3 client is made from it. Make the session inside the code that turns an error of botocore into `object-store-setting-invalid` (FR-008, FR-011, SC-005, [research R5](research.md#r5-the-time-limits-of-the-start)):
    - test in `tests/service/test_setup_at_start.py`: the S3 client and another client of the same session, such as the one that requests temporary keys, have these limits, and the client that serves runs keeps its settings;
    - test in `tests/service/test_compose_bootstrap.py`: an `AWS_PROFILE` that does not exist ends with `object-store-setting-invalid`.
- [X] T009 [US1] Limit the three Prefect steps with one `asyncio.wait_for` each: 10 s for the work pool step, 30 s for the deployment step, and 20 s for the request to create the scheduled runs, which is new and follows the apply directly. `main(time_limit=None)` in `infrahub_sync/service/deploy.py` puts the limit around `_deploy()`, and behaves as today without the argument. The rest is in `infrahub_sync/service/bootstrap.py` (FR-008, FR-011, FR-014):
    - tests in `tests/service/test_compose_bootstrap.py`: a work pool step and a deployment step that do not end are ended at their limit, with `work-pool-unavailable` or `deployment-failed` and a line that names the step and the limit in seconds;
    - tests in `tests/service/test_schedule_bootstrap.py`: the request follows the apply directly; a request that fails or does not end is logged, and the setup continues;
    - the functions that replace `bootstrap.apply_deployment` take the new argument in these two files and in `tests/service/test_bootstrap_adapters.py`.
- [X] T010 [US1] Move the product schema before the deployment in `infrahub_sync/service/bootstrap.py`, and log the line of each step when it ends, with the texts of today. Tests in `tests/service/test_compose_bootstrap.py` (FR-011, [research R14](research.md#r14-the-order-of-the-setup-steps-and-what-a-failed-setup-repeats)):
    - the steps run in the order of [the contract](contracts/start-sequence.md#order-of-the-steps), and a failed step leaves the lines of the completed steps in the log;
    - a failure of the schema step sends no apply;
    - for each step, no line holds a credential, an address or the text of a provider.

**Test command**:

```bash
uv run --no-sync pytest -q tests/service/test_setup_at_start.py tests/service/test_start_check.py \
  tests/service/test_compose_bootstrap.py tests/service/test_schedule_bootstrap.py \
  tests/service/test_bootstrap_adapters.py tests/service/test_installed_flow_identity.py
```

**Checkpoint**: the command passes and the work is committed.

---

## Phase 4: Run the setup under one PostgreSQL lock, for the Sync API and for the command

**Goal**: `ensure_setup` and `main()` of `bootstrap.py` use one code path: read, compare, lock, read again, set up, and write the record and the hash on the session that holds the lock.

**Independent test**: two setups that start together on one empty database give one setup.

- [X] T011 [US5] Add the session of the lock to `infrahub_sync/service/bootstrap.py`, by [research R3](research.md#r3-the-lock-and-the-session-that-holds-it) and [R5](research.md#r5-the-time-limits-of-the-start): one connect function with the limits and the keepalives of the client, `statement_timeout`, `lock_timeout` and the keepalives of the server through `set_config`, the lock, one statement on the session before each step, the failure family `setup-lock-not-held`, the line when a wait starts, and the line with the time in seconds for which the lock was held. The limits are arguments whose default values are constants, so that a test can set shorter ones (FR-007, FR-008, FR-009):
    - unit tests in `tests/service/test_setup_at_start.py`: the limit of the connection, of a statement and of the wait have the values of the contract, and the wait for the lock is shorter than the limit of a statement;
    - PostgreSQL tests in `tests/product_store/test_setup_lock.py` (new), with the marker `integration`: a statement that is blocked ends at its limit; a session that PostgreSQL ends is reported as `setup-lock-not-held` at the next step; no transaction stays open on the session between two steps.
- [X] T012 [US1] Write `ensure_setup` in `infrahub_sync/service/bootstrap.py`, by steps 2 to 8 of [the start sequence](contracts/start-sequence.md#order-of-the-steps). The schema step uses the connect function of T011 for its second connection. Correct the module text, which says that a long-running service does none of this (FR-002, FR-004, FR-005, FR-007, FR-009, FR-011, FR-012, FR-018):
    - unit tests in `tests/service/test_setup_at_start.py`, with a replaced session: a match closes the connection and sends no request to the object store or to Prefect, also when the name of the store does not resolve; a later version on the first read, and on the second read, refuses to start and changes nothing; a setup without `INFRAHUB_SYNC_SERVICE_WORK_POOL` ends with `required-setting-missing`, and a match does not need the variable; a database of an earlier build ends with `product-database-from-earlier-build` before the first write to the object store or to Prefect; each failure family of [the contract](contracts/start-sequence.md#failure-families) is reported;
    - PostgreSQL tests in `tests/product_store/test_setup_lock.py`: two setups that start together give one setup, and the second process matches after its second read; with a setup that is longer than the wait, the waiting process serves when the record matches, and ends with `setup-lock-not-held` when it does not; a process that lost its session writes no record.
- [X] T013 [US4] Move `main()` of `infrahub_sync/service/bootstrap.py` to the same path, with the differences of [the command](contracts/bootstrap-command.md#behavior), and run the schedule match after the lock was released. Keep the log text `bootstrap recorded for` (FR-007, FR-009, FR-014, FR-015):
    - unit tests in `tests/service/test_schedule_bootstrap.py`: the command runs the whole setup when the record matches, and replaces a record of a later version and one that cannot be read; a wait that ends without the lock gives `setup-lock-not-held`, also when the record matches; the command makes a second attempt of a failed match, and ends with status 1, `schedules-not-matched` and a written record when both failed; with a task manager that refuses the second create of a slug, two matches at the same moment leave each schedule once, and the command returns 0;
    - PostgreSQL test in `tests/product_store/test_setup_lock.py`: the command and the setup of a Sync API that run together both complete, one after the other.

**Test command**, the second one with [the PostgreSQL server](#rules-for-every-chunk):

```bash
uv run --no-sync pytest -q tests/service/test_setup_at_start.py tests/service/test_compose_bootstrap.py \
  tests/service/test_schedule_bootstrap.py tests/service/test_bootstrap_adapters.py \
  tests/service/test_trust_store_entry_points.py
uv run --no-sync pytest -q -rs -m integration tests/product_store/test_setup_lock.py
```

**Checkpoint**: both commands pass without a skipped test, and the work is committed.

---

## Phase 5: Run the setup when the Sync API starts

**Goal**: `python -m infrahub_sync.service.serve` runs the setup when it is needed, and only then answers requests. `uvicorn --factory` and the worker keep the read-only check.

**Independent test**: a container of the real image, on a database whose record and hash match, serves without a Prefect server.

- [X] T014 [US1] In `infrahub_sync/service/serve.py`, change `build_process_service` to `build_process_service(*, start_check=check_bootstrap_record)`. `main()` passes `ensure_setup`, and handles `BootstrapError` in an `except` clause of its own. Do not change `build_service`, because the branch `040-prometheus-metrics` changes it (FR-002, FR-006, FR-011, FR-016):
    - tests in `tests/service/test_serve.py`: `main()` ends the setup before it calls `uvicorn.run`; a failed setup gives one line with its failure family and status 1, without a traceback and without a call of `uvicorn.run`; a refused setting that is validated before the start check, such as a missing encryption key, runs no setup;
    - test in `tests/service/test_start_check.py`: `build_process_service` without an argument, which `uvicorn --factory` calls, uses `check_bootstrap_record`.
- [X] T015 Delete the method `write_bootstrap_record` of the projection, of the run store and of its protocol from `infrahub_sync/product_store/store.py`, and move its other callers to the module function: `tests/product_store/test_bootstrap_record.py`, `tests/service/test_start_check.py`, `tests/service/test_bootstrap_adapters.py`, `tests/service/test_compose_bootstrap.py`, and the script `WRITE_BOOTSTRAP_RECORD` of `tests/image/conftest.py`. This script runs in the image with the environment of the container, and takes the hash from `compute_setup_hash()`. With the record alone, the container would start a setup and fail, because this suite runs no Prefect server (FR-012).

**Test command**, the second one with [the image and its settings](#rules-for-every-chunk):

```bash
uv run --no-sync pytest -q tests/service/test_serve.py tests/service/test_serve_required_settings.py \
  tests/service/test_start_check.py tests/service/test_bootstrap_adapters.py tests/service/test_compose_bootstrap.py \
  tests/service/test_trust_store_entry_points.py tests/service/test_serve_site.py \
  tests/product_store/test_bootstrap_record.py tests/product_store/test_contract.py
uv run --no-sync pytest -q -rs -m docker tests/image/test_image_artifact.py
```

**Checkpoint**: both commands pass without a skipped test, `grep -rnE "\.write_bootstrap_record\(" infrahub_sync tests` finds nothing, and the work is committed.

---

# Part 2: the Compose files, the development tasks and their tests

## Phase 6: Remove `sync-bootstrap`

**Goal**: `docker compose up -d --wait` creates no `sync-bootstrap` container, and `sync-worker` starts after `sync-api` is healthy.

**Independent test**: `docker compose config --services` of the three files does not list `sync-bootstrap`.

- [X] T016 [US1] Change the three Compose files. In `docker-compose.yml` and `development/docker-compose.yml`, delete `sync-bootstrap`, move its dependencies to `sync-api`, and make `sync-worker` wait for `sync-api` with `service_healthy`. Change only the service and `depends_on`, because the branch `040-prometheus-metrics` changes the environment of `sync-api`. Write the packaged copy `infrahub_sync/testcontainers/docker-compose.yml` with `uv run --no-sync invoke release.update-docker-compose --version 3.0.0a8`, check it with `uv run --no-sync invoke release.validate-docker-compose --version 3.0.0a8`, and do not edit it by hand (FR-001, FR-010, FR-016, FR-017, SC-001):
    - tests in `tests/compose/test_compose_contract.py`: no file defines `sync-bootstrap`; `sync-api` depends on `db-bootstrap` completed, `prefect-server` healthy, and `object-store` healthy with `required: false`; `sync-worker` depends on `sync-api` healthy; the health check of `sync-api` keeps its 20 s start period and its 30 checks of 5 s;
    - tests in `tests/dev_stack/test_profiles.py`: the development file has no `sync-bootstrap`, and `sync-api` depends on `postgres` healthy in the place of `db-bootstrap`;
    - Compose test `test_up_wait_starts_a_ready_deployment` in `tests/compose/test_lifecycle.py`: the first start returns 0, the worker runs, and `docker compose ps --all` lists no `sync-bootstrap`.
- [X] T017 Remove the name from the tasks and the package. In `tasks/dev.py`, `dev.deps` runs `run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap`, and `SYNC_SERVICES` and the docstrings lose the name. Do the same in `LOGGED_SERVICES` of `infrahub_sync/testcontainers/helpers.py` and in the module text of `infrahub_sync/service/trust_store.py`. Tests in `tests/dev_stack/test_deps_mode.py` and `tests/dev_stack/test_dev_tasks.py`: the command of `dev.deps`, and no such service in `dev.start`, `dev.restart`, `dev.deps` and `dev.api` (FR-001, FR-019).
- [X] T018 [US1] Change the Compose tests that name the service (FR-001, [research R13](research.md#r13-the-throw-away-container-of-the-compose-tests)):
    - in `tests/compose/lifecycle.py`, `PROBE_SERVICE` becomes `sync-api`, and `run_bootstrap` runs `python -m infrahub_sync.service.bootstrap` in it. A call with `db-bootstrap` keeps the command of that service;
    - `tests/compose/conftest.py`, `tests/compose/test_credential_leaks.py`, `tests/compose/test_managed_run.py`, and `STORE_SERVICES` and `bootstrap_log` in `tests/compose/test_external_store.py`, which reads the log of `sync-api`.

**Test command**, the second one with [the image and its settings](#rules-for-every-chunk). It starts an Infrahub deployment. `test_bootstrap_idempotence.py` runs before `test_managed_run.py`, as in a run of the whole directory: they share one deployment, and the first one checks that no sync configuration is registered on it:

```bash
uv run --no-sync pytest -q tests/compose tests/dev_stack tests/testcontainers
uv run --no-sync pytest -q -rs -m compose tests/compose/test_bootstrap_idempotence.py \
  tests/compose/test_configuration_free_startup.py tests/compose/test_credential_leaks.py \
  tests/compose/test_external_store.py tests/compose/test_lifecycle.py tests/compose/test_managed_run.py
```

**Checkpoint**: both commands pass, `grep -rn "sync-bootstrap" infrahub_sync tasks tests docker-compose.yml development` finds only the tests that say that the service does not exist, and the work is committed.

---

## Phase 7: Prove the start, the restart and the upgrade with the real image

**Goal**: the Compose tests of User Stories 1 to 5 that need no Infrahub, in `tests/compose/test_setup_in_compose.py` (new). One worker writes them one after the other, because they share the file. Its fixtures follow `tests/compose/test_configuration_free_startup.py`, and use the API ports 8077 to 8079. The behavior exists since phase 6, so a test that fails here shows a fault in the product or in the test.

**Independent test**: the file passes alone, on empty volumes.

- [X] T019 [US2] Test SC-002: `prefect-server` and `object-store` are stopped and `sync-api` is restarted. It becomes healthy, the log of this start holds no line of a setup step, and the record and the hash do not change. A restarted worker logs `bootstrap record matches`. After Prefect starts again, a schedule that was deleted in Prefect before the stop exists again without a request. The match is repeated 60 s after each attempt that failed, so the test waits for up to 150 s after `prefect-server` is healthy (SC-002, FR-004, FR-014, FR-016).
- [X] T020 [US5] Test SC-003, with `two_processes` in the name of the test, on an empty deployment. Start the services without `sync-api`, then two containers with `docker compose run --detach --no-deps sync-api`. Both become healthy, both answer `/api/version`, and the two logs together hold one line `bootstrap recorded for`. The line with the time of the lock shows less than 35 s (SC-003, FR-006, FR-007).
- [X] T021 [US1] Test SC-006: 10 sync configurations with one schedule each, one of them due within the next minute. Stop `sync-api`, delete five of the ten schedules in Prefect, but not the one that is due, write `3.0.0a7` in the record, and start `sync-api` early in a minute. Poll Prefect for at most 30 s after `sync-api` is healthy: the 10 schedules exist. The start that is due has its flow run. Without the deletion, the test would pass without a schedule match. A sync configuration without a stored credential, as `declared_configuration()` of `tests/compose/test_configuration_free_startup.py` returns it, is enough: a schedule needs no installed adapter. The test prints the measured time (SC-006, FR-014).
- [X] T022 [US3] Test a changed setting: another `INFRAHUB_SYNC_S3_BUCKET` in `.env` and `docker compose up -d --wait` create the bucket, and the log of `sync-api` holds one new line `bootstrap recorded for`. A changed idle period of a session runs no setup (FR-002, FR-003, User Story 3).
- [X] T023 [US4] Test a later version: with `99.0.0` in the record, the start is refused, logs both versions and the command, and changes no row. After `docker compose run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap`, `docker compose up -d --wait` returns 0 and the record names the installed version (FR-005, FR-015, User Story 4).

**Test command**, with an [image](#rules-for-every-chunk) that is built after phase 6:

```bash
uv run --no-sync pytest -q -rs -m compose tests/compose/test_setup_in_compose.py
```

**Checkpoint**: the command passes without a skipped test, no container of the project is left, and the work is committed.

---

## Phase 8: Prove the failures, the external store and the repair with the real image

**Goal**: the Compose tests of User Stories 1, 4 and 5 that use an object store with another host name or a loss of data.

**Independent test**: each stopped service gives its own failure family, and the next start is healthy.

- [X] T024 [US5] Test SC-004 in `tests/compose/test_external_store.py`, whose store has another host name than `object-store`. Stop PostgreSQL, Prefect and the store, one at a time, before a setup completed, and run a one-off container of `sync-api`. It ends in less than 170 s with a status other than 0, its log holds `product-store-unavailable`, `work-pool-unavailable` or `object-store-unavailable`, and no record exists. After the service answers, `sync-api` completes the setup and is healthy (SC-004, FR-008, FR-010, FR-011).
- [X] T025 [US1] Test SC-005 in `tests/compose/test_external_store.py`: with a wrong key, `docker compose up -d --wait` fails, and the log of `sync-api` holds `refused: object-store-access-refused` within 15 s after the start of the process, without the key. The test prints the measured time (SC-005, FR-011).
- [X] T026 [P] [US4] Extend `tests/compose/test_bootstrap_idempotence.py` (FR-015, FR-020, User Story 4, scenarios 1, 2 and 5):
    - the command runs on a deployment where nothing is missing: it returns 0, and `sync-api` and `sync-worker` do not restart;
    - after a deletion of the bucket, of the work pool and of the Prefect deployment, `docker compose up -d --wait` creates nothing, and the command creates what is missing;
    - after the loss of the Prefect database, with stored schedules and a running Sync API, the log of the worker repeats `Work pool '<name>' not found!`, and the health report answers `unhealthy` with `workers` in the state `unknown`. The command returns 0, Prefect holds each schedule once, and the health report lists a live worker again.

**Test command**, with an [image](#rules-for-every-chunk) that is built after phase 6. It starts an Infrahub deployment:

```bash
uv run --no-sync pytest -q -rs -m compose tests/compose/test_external_store.py \
  tests/compose/test_bootstrap_idempotence.py
```

**Checkpoint**: the command passes without a skipped test, and the work is committed.

---

# Part 3: the documentation and the records

[Part 3 of the plan](plan.md#part-3-the-documentation-and-the-records) lists each passage with its line. A task is complete when each passage of its files in this list is corrected.

## Phase 9: Describe the new start and the repair command to operators

**Goal**: an operator finds the new start, the logs to read, the repair command and the refusal of a later record in the documentation.

**Independent test**: an operator who reads only the documentation repairs a deployment whose Prefect database was lost.

**No page of the user documentation names an alpha release by its version number.** `tests/test_no_pinned_candidate_version.py` refuses a text such as `3.0.0a8` on every page outside the release notes. Write "the last alpha release" instead, for example on the pages that say which product databases are accepted.

- [X] T027 [US4] Change `docs/docs/deploy/troubleshoot.mdx`: the passages of the plan, and these points of FR-020. Write the tests first, in `tests/compose/test_documentation.py`: the repair command is on this page and on the upgrade page, word for word; the two signs of a lost Prefect database are on this page; and no page names `sync-bootstrap`, except the release notes of 3.0.0a8 and the passage on the removal of the leftover container. The last test passes at the end of the phase (FR-008, FR-009, FR-010, FR-014, FR-020):
    - `docker compose up -d` no longer creates missing objects again. The cases for the repair command are a lost Prefect database, and a deleted bucket, work pool or Prefect deployment, with the two signs of the first case, the same signs for a deleted work pool, and no sign in the health report for a deleted Prefect deployment;
    - after a start that failed and recovered, and after the repair command, the operator runs `docker compose up -d --wait` again;
    - each call of the setup has a time limit. A start that needs more than 170 s can still complete after Compose reported `sync-api` as unhealthy;
    - a failed setup is repeated at each restart, with its writes;
    - a changed credential does not run the setup again, and the repair command checks it;
    - `setup-lock-not-held`, the second cause of `object-store-endpoint-not-set`, and `schedules-not-matched`, which now means that the record is written;
    - the Sync API can be healthy before Prefect holds every schedule, and repeats a match that failed.
- [X] T028 [P] [US1] Change `docs/docs/deploy/install/install.mdx`: the order of the start, the setup by the Sync API, the time limits of the calls, and the settings that the setup hash covers (FR-003, FR-010, FR-020).
- [X] T029 [P] [US1] Change the five other pages of `docs/docs/deploy/install/`: `configure.mdx`, with the second cause of `object-store-endpoint-not-set`; `container-image.mdx`; `adapters.mdx`, line 463, because a database of 3.0.0a8 is accepted; `overview.mdx`; and `private-ca.mdx` (FR-013, FR-020).
- [X] T030 [P] [US4] Change `docs/docs/deploy/maintain/upgrade.mdx`: the passages of the plan, with the correction for a database of 3.0.0a8; `--remove-orphans` for the leftover container; the refusal of a later record; and the way back to an earlier version (set `VERSION`, run the repair command, then run `docker compose up -d --wait`) (FR-005, FR-013, FR-020).
- [X] T031 [P] [US2] Change the pages that name the container in another section: `docs/docs/deploy/observe/health.mdx`, whose command runs in a container of another service; `docs/docs/deploy/observe/logs.mdx`; `docs/docs/introduction/architecture.mdx`; `docs/docs/development-stack.mdx`, which says that `dev.start` refuses an earlier version after a later one, and that `dev.deps` does not; and `docs/docs/reference/service-settings.mdx`. Do not change the release notes of 3.0.0a8 (FR-005, FR-019, FR-020).

**Test command**:

```bash
uv run --no-sync pytest -q tests/compose/test_documentation.py tests/test_no_pinned_candidate_version.py \
  tests/test_development_stack_docs.py tests/test_task_names_in_docs.py tests/test_service_storage_docs.py
uv run --no-sync rumdl check docs/docs
```

**Checkpoint**: both commands pass. The tests check only a part of FR-020, so the report of the chunk names the page and the line of each point of FR-020. The work is committed.

---

## Phase 10: Correct the developer pages, the decision records and the changelog

**Goal**: no developer page and no accepted record describes the removed container as present.

**Independent test**: `grep -rn "sync-bootstrap" dev/knowledge dev/guidelines changelog` finds only the fragment that reports the removal.

- [X] T032 [P] Change the five developer pages: `service-from-source.md`, `sync-architecture.md`, `orchestration-prefect.md` and `repository-tour.md` in `dev/knowledge/`, and `dev/guidelines/secret-redaction.md` (FR-001, FR-014, FR-016, FR-019).
- [X] T033 [P] Record the decision in `dev/adr/0077-the-sync-api-sets-up-its-own-deployment-when-it-starts.md`, add it to `dev/adr/README.md`, and amend five records (decisions D-1, D-2 and D-3, [recorded decisions](spec.md#recorded-decisions-that-this-specification-changes)):
    - first check that no branch holds a record 0077: `git fetch`, then `git for-each-ref --format='%(refname)' refs/heads refs/remotes | xargs -I{} git ls-tree --name-only {} dev/adr/ | grep '/0077-'` prints nothing. Otherwise take the next free number, and change it in `plan.md`, `research.md` and this file;
    - the record states the setup at the start, the lock, the limit of each call without a limit for the whole setup, the order of the steps, the exit when a service does not answer, the refusal of a later version, the schedule match in the background, and the bootstrap command as the repair command;
    - it says which passages of spec 018 it supersedes, and that "the bootstrap job" in ADR 60 and ADR 62 now means the setup. It cites no Slack message, no Jira ticket and no Claude link;
    - the amended records are `dev/adr/0026-the-compose-deployment-takes-an-external-store-credentials-and-ca-from-env.md`, `dev/adr/0028-the-bundled-object-store-runs-from-the-silo-image.md`, `dev/adr/0029-the-development-stack-is-one-compose-file-with-profiles.md`, `dev/adr/0045-the-kubernetes-deployment-orders-its-start-with-a-hashed-job-and-a-bootstrap-record.md` and `dev/adr/0051-a-schedule-is-a-prefect-schedule-and-the-worker-admits-each-start.md`, with the passages that [the specification](spec.md#architecture-decision-records) lists. Their status gets a link to ADR 0077, and keeps the links that it has.
- [X] T034 [P] Write `changelog/+remove-sync-bootstrap.removed.md`: the Sync API sets up the deployment, `docker compose up -d` no longer creates missing objects again, an earlier version is refused, the repair command, and `--remove-orphans`. Correct the five fragments that are not released in a stable version yet (FR-020, changelog rule of AGENTS.md):
    - `changelog/+bootstrap-record.added.md`, which says that the Sync API exits when the record is missing;
    - `changelog/+upgrade-steps.changed.md` and `changelog/+compose-store-credentials-ca.added.md`, which name the container;
    - `changelog/+prefect-access-boundary.security.md`, line 3, which names the bootstrap job of the Compose deployment;
    - `changelog/+structlog-logging.changed.md`, which names the bootstrap job too. The plan does not list this one.

**Test command**:

```bash
uv run --no-sync rumdl check dev/adr dev/knowledge dev/guidelines changelog
uv run --no-sync towncrier build --draft --version 0.0.0
```

**Checkpoint**: both commands pass, the draft lists the new fragment, no file under `changelog/` was deleted, and the work is committed.

---

# The gate before the merge

## Phase 11: Check the last commit with the real image

**Goal**: each success criterion is met, and every check passes. The tasks run one after the other. A change of the code repeats the tasks that it can affect.

- [X] T035 Check conflicts, without a change of the working tree: `git fetch`, then `git merge-tree --write-tree HEAD <branch>` for the base branch `origin/feature/v3-develop` and for the local branch `040-prometheus-metrics`. Before the implementation, the second one had one conflict, in `dev/adr/README.md`. Report each conflict. When 040 is already merged into the base branch, resolve them in this branch, by [the list in the plan](plan.md#how-the-plan-limits-conflicts-with-the-branch-040-prometheus-metrics), and write the packaged Compose file again with the command of T016 (plan, conflicts).
- [X] T036 Run the checks of the whole repository once (constitution, required workflow):
    - `uv run --no-sync invoke format`, `uv run --no-sync invoke lint` and `uv run --no-sync ruff check .`, because `invoke lint` does not run Ruff on `tests/`;
    - `uv run --no-sync infrahub-sync --help`, and the same with `configs --help` and `runs --help`;
    - `uv run --no-sync invoke tests.tests-unit`;
    - `uv run --no-sync invoke tests.tests-product-store-postgresql`, with the server of [the rules](#rules-for-every-chunk) in `PRODUCT_STORE_TEST_POSTGRESQL_DSN` and in `APPLY_GUARD_TEST_POSTGRESQL_DSN`. It fails when a test skips;
    - `uv run --no-sync invoke docs.docusaurus`, after `pnpm install` in `docs/`.
- [X] T037 Build [the image and export its settings](#rules-for-every-chunk) from the last commit. Run the image tests with `uv run --no-sync pytest -q -rs -m docker tests/image/test_image_artifact.py tests/image/test_no_vendor_client.py tests/image/test_build_proxy.py`, as in [testing tiers](../../guidelines/testing-tiers.md), then the whole Compose suite once. Add `--extra testcontainers` to the `uv sync` command first. The command is `uv run --no-sync pytest -q -rsP -m compose tests/compose --compose-zero-skip`, and the option `P` shows the times that the tests print. Read these values (SC-002, SC-004, SC-005, SC-006):
    - SC-002: no line of a setup step after the restart;
    - SC-004: three failure families, no record, and three starts that complete;
    - SC-005: at most 15 s from the start of the process to the failure family;
    - SC-006: at most 30 s from healthy to 10 of 10 schedules, and the flow run of the start that was due.
- [X] T038 Repeat two tests with the same image. One failure stops the gate: find its cause, and start again from the first run (SC-001, SC-003):
    - SC-001, 10 of 10 runs: `for run in $(seq 1 10); do uv run --no-sync pytest -q -rs -m compose tests/compose/test_lifecycle.py -k test_up_wait_starts_a_ready_deployment || break; done`;
    - SC-003, 20 of 20 runs: `for run in $(seq 1 20); do uv run --no-sync pytest -q -rs -m compose tests/compose/test_setup_in_compose.py -k two_processes || break; done`.
- [X] T039 Measure the duration of the setup with the same image, in the Compose project `sync-041-measure` (`--project-name` in each command) and with `INFRAHUB_SYNC_API_PORT=8091`. Read the time of each step line from `docker compose logs --timestamps sync-api`, and the time for which the lock was held. The durations are information, and no value of them stops the merge by itself (FR-008, FR-013, [gate of the plan](plan.md#gate-before-the-merge)):
    - **One first install**: `docker compose up -d --wait` on empty volumes. Then delete this project with its volumes.
    - **One upgrade**: start the released image 3.0.0a8 with the Compose file of its tag, and without the first two settings of the image. Store 10 sync configurations with one schedule each. Then start the Compose file and the image of this branch on the same volumes. The Sync API becomes healthy, and Prefect holds the 10 schedules. `docker compose ps --all` lists the leftover `sync-bootstrap` container until `docker compose up -d --remove-orphans` deletes it. No other task starts this version on a deployment of the released image, so do not replace it with another image. When it cannot be pulled, report this to the user.
- [X] T040 Write the results of T035 to T039 to `dev/specs/041-remove-sync-bootstrap/measurements/acceptance.md`: the commit, the machine, the versions of Docker and Compose, the number of runs, the failures, and the duration of each step next to the limit of its calls. Remove the duration of the setup from "What is not known" in `plan.md`. Delete the containers, the volumes and the projects that this work created, commit, and report to the user. **Stop here.** A push and a pull request need the explicit approval of the user (SC-001 to SC-006).

**Checkpoint**: every success criterion has a result in `measurements/acceptance.md`, and every check passes.

After the merge, and only when the user asks for it, the nightly workflow can repeat the Compose suite on both architectures with its inputs `compose_repeat` and `compose_architectures`. It shows how Docker on Linux behaves, which was not measured for the plan.

---

## Dependencies

- Phases 1, 2 and 3 need nothing from each other. They run in order, because one worker runs at a time.
- Phase 4 needs phases 1 and 3. Phase 5 needs phase 4.
- Phase 6 needs phase 5. Phases 7 and 8 need phase 6.
- Phases 9 and 10 need phases 1 to 6, because they describe them. Phase 11 needs all phases.

**Where each user story is complete, and where it is proven with the real image**:

- US1: complete after phase 6, proven in phases 6, 7 and 8.
- US2: complete after phase 5, proven in phase 7.
- US3: complete after phase 5, proven in phase 7.
- US4: complete after phase 6, proven in phases 7 and 8.
- US5: complete after phase 5, proven in phases 7 and 8.

**The smallest useful part** is phases 1 to 6: the operator installs and upgrades without `sync-bootstrap`. It is not ready for a merge, because the constitution asks for the documentation in the same change.

**Tasks that can run at the same time**, inside one phase:

- Phase 8: T026, next to T024 and T025, which share one file.
- Phase 9: T028 to T031, after the tests of T027 are written.
- Phase 10: T032, T033 and T034.

## Tasks for each requirement

| Requirement | Tasks that build it or test it | Gate |
|---|---|---|
| FR-001 | T016, T017, T018, T032 | T037 |
| FR-002 | T007, T012, T014, T022 | T037 |
| FR-003 | T006, T022, T028 | T037 |
| FR-004 | T007, T012, T019 | T037 |
| FR-005 | T007, T012, T023, T030, T031 | T037 |
| FR-006 | T014, T020 | T038 |
| FR-007 | T011, T012, T013, T020 | T036, T038 |
| FR-008 | T008, T009, T011, T024, T027 | T036, T039 |
| FR-009 | T011, T012, T013, T027 | T036 |
| FR-010 | T005, T016, T024, T027, T028 | T037 |
| FR-011 | T003, T008, T009, T010, T012, T014, T024, T025 | T037 |
| FR-012 | T001, T012, T015 | T036 |
| FR-013 | T002, T029, T030 | T036, T039 |
| FR-014 | T004, T005, T009, T013, T019, T021, T027, T032 | T037 |
| FR-015 | T013, T023, T026 | T037 |
| FR-016 | T007, T014, T016, T019, T032 | T037 |
| FR-017 | T016 | T037 |
| FR-018 | T012 | T036 |
| FR-019 | T017, T031, T032 | T036 |
| FR-020 | T026, T027, T028, T029, T030, T031, T034 | T036 |
| SC-001 | T016 | T038, 10 of 10 |
| SC-002 | T019 | T037 |
| SC-003 | T020 | T038, 20 of 20 |
| SC-004 | T024 | T037 |
| SC-005 | T008, T025 | T037, 15 s |
| SC-006 | T021 | T037, 30 s |

Tasks without an FR or an SC of their own: T033 records the decisions, and T035 and T036 are checks of the gate.

## What the port to infrahub-helm has to know

No task of this list changes the infrahub-helm repository. The chart was read from a copy of its templates, and whether that copy is current was not checked.

- **The bootstrap Job can stay.** The Job and the setup by the Sync API take the same lock, so they are safe together. An image of 3.0.0a8 and `python -m infrahub_sync.service.deploy` take no lock.
- **One end-to-end test of the chart has to change.** It holds the Job and expects the Sync API to refuse. The Sync API now runs the setup itself.
- **The setup as a whole has no time limit, and the probes have one.** A start in which one service does not answer ends before 170 s. In the copy, the startup probe allows 60 failures, 5 s apart, which is 300 s. Kubernetes restarts a container whose startup probe failed, while Docker lets a slow setup continue. A setup that always needs more time than the probe allows can therefore complete only in the Job.
- **Restarts are expected.** The Sync API does not wait for PostgreSQL, Prefect or the object store. It exits, and Kubernetes starts it again. A setup that keeps failing repeats its writes at each restart.
- **The host name of the object store is not `object-store`.** A name that does not resolve is therefore reported as `object-store-unavailable`. With the search domains of Kubernetes, one lookup that gets no answer took 20 s, and one object store request 61.8 s.
- **Two pods with different settings can overlap** during a rollout. The last one to start sets up the deployment with its settings. The authors of the port choose the rollout strategy of the chart for this case.
- **`helm rollback` to an earlier Sync version** is refused by the Sync API until the bootstrap command ran for that version.
- **Two log texts stay**, because the tests of the chart read them: `bootstrap recorded for` and `the bootstrap record names`.
- **A PostgreSQL proxy that pools connections by transaction** stays unsupported. The lock belongs to a session.
