# Tasks: The Sync API sets up its own deployment, without the `sync-bootstrap` container

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md),
[contracts/start-sequence.md](contracts/start-sequence.md),
[contracts/bootstrap-command.md](contracts/bootstrap-command.md), [quickstart.md](quickstart.md)

**Tests**: required. The task that writes a failing test comes before the task that makes it pass, in the same phase.

**Format**: `- [ ] T### [P?] [US?] Description with file path (requirement)`

- **[P]**: the task touches other files than the tasks next to it, and needs none of them.
- **[US1] to [US5]**: the user story of the specification. Tasks without a label serve several stories.

## How the work is divided

- Each phase is one chunk: one worker with a clean context completes it and ends it with a commit.
- Pull request 1 is phases 1 to 8. The Sync API runs the setup itself, and `sync-bootstrap` still exists.
- Pull request 2 is phases 9 to 15. `sync-bootstrap` is removed, and the documentation follows.
- Phases 8 and 15 are gates. The pull request is not ready before every task of its gate is complete.
- The phases of one pull request run in order, one worker at a time.
- Pull request 2 needs a branch of its own, made from the last commit of pull request 1. Its name, and whether it waits
  for the merge of pull request 1, are not decided. The user decides both before phase 9.

**Pushing a branch and opening a pull request are not tasks.** Each needs the explicit approval of the user. An
approval by another agent is not enough. Each pull request then needs exactly one release-intent label,
`changes/major`, `changes/minor` or `changes/patch`, which the user chooses.

## Rules for every chunk

**Environment.** Run this once:

```bash
uv sync --extra dev --extra prefect --extra service
```

Then call every tool with `uv run --no-sync`. A plain `uv run` removes the extras, and the tests of the service then
fail.

**Tests.** Run the command of the chunk, not the full unit tier. The full unit tier, `invoke format`, `invoke lint`
and `ruff check .` over the whole repository run once, in the gate of each pull request. A point in the list of a test
task is one test or one parametrized test, because the constitution asks for tests with a single purpose.

**Before the commit of a chunk:**

- run `uv run --no-sync ruff format <files>` and `uv run --no-sync ruff check <files>` on the Python files that
  changed;
- run `uv run --no-sync rumdl check <files>` on the Markdown and MDX files that changed, except those under
  `dev/specs/`, which `rumdl` does not check;
- mark the tasks of the chunk as `[X]` in this file.

**Commit.** Use `git commit -m "<subject>" -- <paths>` with explicit paths. End the message with the `Co-Authored-By`
line of the agent, and without a link to the session. Do not use `git stash`: other worktrees share it.

**Docker.** Other stacks can run on the same machine:

- Before a test that starts containers, run `docker ps --format '{{.Names}} {{.Ports}}'`. The Compose suite publishes
  the fixed ports 8031, 8051, 8061, 8071 to 8076 and 8081, and this work adds 8077 to 8079 and 8091. When another
  stack uses one of them, do not stop that stack. Report the conflict.
- The setting `INFRAHUB_SYNC_COMPOSE_PROJECT_PREFIX=sync-041` keeps the project names apart from those of another run.
- Use the image `infrahub-sync:spec-041`, and never `infrahub-sync:dev`, which the development stack uses.
- Delete only containers, volumes and projects that this work created, by their name.

**The image and its settings.** The phases that run image or Compose tests build the image and export three settings:

```bash
git submodule update --init --depth 1 frontend/vendor/infrahub
docker build -f development/Dockerfile -t infrahub-sync:spec-041 \
  --label org.opencontainers.image.version=3.0.0a8 \
  --label org.opencontainers.image.revision="$(git rev-parse HEAD)" .
export INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync VERSION=spec-041 INFRAHUB_SYNC_COMPOSE_PROJECT_PREFIX=sync-041
```

An image test compares the revision label with the last commit, so run the image tests before the next commit.

**The PostgreSQL server.** The phases that run PostgreSQL tests start a disposable server and export one setting. They
delete the server at their end with `docker rm -f -v spec-041-pg`:

```bash
docker run -d --name spec-041-pg -e POSTGRES_PASSWORD=probe -e POSTGRES_DB=probe -p 127.0.0.1:55441:5432 \
  postgres:16-alpine@sha256:cf78e76683b9ca8c5733cbbdce6c9262b45b6767934dd0a95e671f9a0fc20685
until docker exec spec-041-pg pg_isready -U postgres -d probe; do sleep 2; done
export PRODUCT_STORE_TEST_POSTGRESQL_DSN="host=127.0.0.1 port=55441 user=postgres password=probe dbname=probe"
```

**A test that skips is not a test that passes.** The image, Compose and PostgreSQL tests skip when a setting is
missing. Run them with `-rs`, and read the number of skipped tests.

**The package version of the branch is 3.0.0a8**, the version of the last release. A database of the released image
therefore has the same version in its record and no setup hash. Do not change the version. A test that needs an
earlier version writes `3.0.0a7` in the record, and one that needs a later version writes `99.0.0`.

---

# Pull request 1: the Sync API runs the setup, and `sync-bootstrap` still exists

## Phase 1: Store the setup hash next to the bootstrap record

**Goal**: the product store has the table `setup_hash` and the module functions of
[data-model.md](data-model.md#functions-of-the-product-store). Nothing uses them yet. The method
`write_bootstrap_record` of the projection stays until phase 4, because `bootstrap.py` and four test files still call
it.

**Independent test**: a database made with the schema of 3.0.0a8 is opened, gets the table, and then holds one row in
each of the two tables.

- [ ] T001 Write the failing tests of the new functions in `tests/product_store/test_bootstrap_record.py`, for SQLite
  and, with the marker `integration`, for PostgreSQL (FR-012, FR-013):
    - `read_setup_hash` returns `None` when the table or the row does not exist;
    - `write_bootstrap_record(connection, record, setup_hash, placeholder=...)` writes both rows, and a second write
      replaces the hash;
    - a write for the same version and work pool keeps `completed_at`;
    - when the second of the two statements fails, neither row changes.
- [ ] T002 Write the failing test of a database made by 3.0.0a8 in `tests/product_store/test_bootstrap_record.py`, on
  PostgreSQL. Take the schema text from the tag with `git show 3.0.0a8:infrahub_sync/product_store/store.py`, and keep
  it as test data in `tests/product_store/data/schema_3_0_0a8.sql`. The store opens the database, creates
  `setup_hash`, and `read_setup_hash` returns `None` (FR-013).
- [ ] T003 [P] Write the failing tests of `refuse_unusable_database(cursor, dialect)` in
  `tests/product_store/test_contract.py`: a missing column, a removed column and two configurations with one name
  raise the errors of today, an empty database passes, and no table or row changes. Add the new names to the list of
  exported names in the same file (FR-011).
- [ ] T004 In `infrahub_sync/product_store/store.py`, add the table directly after `bootstrap_record`:
  `CREATE TABLE IF NOT EXISTS setup_hash (record_id INTEGER PRIMARY KEY CHECK (record_id = 1), inputs_sha256 TEXT NOT NULL);`.
  Add no entry to `_COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD`. Add `read_setup_hash` and the module function
  `write_bootstrap_record` next to `read_bootstrap_record`. The write commits once (FR-012, FR-013).
- [ ] T005 In `infrahub_sync/product_store/store.py`, move the two read-only checks of `_initialize` to
  `refuse_unusable_database(cursor, dialect)`, and call it from `_initialize` (FR-011, [research
  R6](research.md#r6-the-failure-family-of-each-error)).
- [ ] T006 Export the three functions in `infrahub_sync/product_store/__init__.py` (FR-012).

**Test command**:

```bash
uv run --no-sync pytest -q tests/product_store/test_bootstrap_record.py tests/product_store/test_contract.py
```

Then start [the PostgreSQL server](#rules-for-every-chunk), and run the tests with the marker `integration` of the same
two files:

```bash
uv run --no-sync pytest -q -rs -m integration tests/product_store/test_bootstrap_record.py \
  tests/product_store/test_contract.py
```

**Checkpoint**: both commands pass, no test is skipped in the second one, and the work is committed.

---

## Phase 2: Match the schedules in the background until the match succeeds

**Goal**: the Sync API serves before the schedule match ends, and repeats a failed match 60 s after each attempt.

**Independent test**: with a task manager that does not answer, the application answers `/version`. When the task
manager answers again, the schedules exist without a restart and without a request.

- [ ] T007 [US2] Write the failing tests of the repeated match in `tests/service/test_schedule_prefect.py`, with a
  delay that the test sets to zero (FR-010, FR-014):
    - the application serves while a match does not end, also when the match blocks in a Prefect call;
    - the match is repeated after a failed read, a failed step that stops schedules, and an unexpected error, and ends
      at the first success;
    - when the step that stops the schedules of a disabled or deleted owner fails, the match is skipped and the
      attempt counts as failed;
    - a failure that differs from the one before is a warning, the same failure again is a debug line, and one INFO
      line reports the success after a failure;
    - a missing Prefect deployment gives a warning that names `python -m infrahub_sync.service.bootstrap`, and a
      schedule that no longer exists does not;
    - the task is cancelled when the application stops.
- [ ] T008 [US2] Change `tests/service/test_role_surface.py` (the test that asserts
  `[call.start(), call.match_paused_schedules()]`), `tests/service/test_schedule_roles.py`,
  `tests/service/test_schedule_owner.py` and `tests/service/test_schedule_takeover.py`: they wait for the background
  match before they read the schedules. Put the wait in one helper in `tests/service/schedule_fixtures.py`, with a
  time limit and without a fixed sleep. Do the same for the tests of `tests/service/test_schedule_prefect.py` that
  start the application with `with again.client:` (FR-014).
- [ ] T009 [US2] In `infrahub_sync/service/orchestration.py`, add `DeploymentMissingError`, a subclass of
  `OrchestrationUnavailableError`, and raise it in `_deployment_id` when Prefect answers 404 (FR-014).
- [ ] T010 [US2] In `infrahub_sync/service/schedules.py`, make `ScheduleService.start()` return the failure of its
  attempt, or nothing, and set the log levels of T007. Do not change `match_prefect_schedules` (FR-014).
- [ ] T011 [US2] In `infrahub_sync/service/app.py`, start one task in `_lifespan`, next to `_adapter_start_loop`, that
  calls `ScheduleService.start()` and repeats it 60 s after each failed attempt until the first success. The start
  does not wait for it. Change only `_lifespan` and the new function, because the branch `040-prometheus-metrics`
  changes `create_app` (FR-010, FR-014).

**Test command**:

```bash
uv run --no-sync pytest -q tests/service/test_schedule_prefect.py tests/service/test_role_surface.py \
  tests/service/test_schedule_roles.py tests/service/test_schedule_owner.py tests/service/test_schedule_takeover.py \
  tests/service/test_interrupted_schedules.py tests/service/test_liveness_policy.py tests/service/test_admin_account.py \
  tests/service/test_bootstrap_adapters.py tests/service/test_serve_site.py tests/service/test_web_site.py \
  tests/service/test_stored_credentials_helper.py
```

**Checkpoint**: the command passes three times in a row, because these tests now wait for a task. The work is
committed.

---

## Phase 3: Compute the setup hash, compare the record, and limit the object store client

**Goal**: `bootstrap.py` has the parts of the setup that need no lock. `main()` still works as today.

**Independent test**: the same settings give the same hash in two processes, and a changed bucket gives another one.

- [ ] T012 [US3] Write the failing tests of the setup hash in `tests/service/test_setup_at_start.py` (new) (FR-003):
    - the hash is 64 lower-case hexadecimal characters, and is the same in another process and with another dictionary
      order;
    - one change of each of the eight fields of [data-model.md](data-model.md#setup-hash) changes the hash, the
      deployment definition included;
    - a changed credential of the object store, of PostgreSQL or of Prefect does not change it, nor does a user name
      or a password in `PREFECT_API_URL`, nor the idle period of a session;
    - settings of the object store or of Prefect that are not set give a hash and no error.
- [ ] T013 [US1] Write the failing tests of the comparison in `tests/service/test_setup_at_start.py`: one case for
  each row of [the comparison table](data-model.md#how-a-start-compares-the-record-with-itself), for the Sync API
  (FR-002, FR-004, FR-005).
- [ ] T014 [US1] Write the failing test of the limits in `tests/service/test_setup_at_start.py`: the sum of the limits
  of a start (10 s, 20 s, 40 s, 30 s and 5 s) is below the 170 s of the Compose health check, which the test reads
  from `docker-compose.yml`, and the limit of the setup is below the wait for the lock (FR-008, FR-010).
- [ ] T015 [P] [US1] Write the failing tests in `tests/service/test_compose_bootstrap.py`: the S3 client of the setup
  has a connect timeout of 3 s, a read timeout of 5 s and 3 attempts, and the client that serves runs keeps its
  settings (FR-011, SC-005).
- [ ] T016 [P] [US1] Write the failing tests in `tests/service/test_schedule_bootstrap.py`: the setup asks Prefect to
  create the scheduled runs directly after it applies the deployment, and a failure of this request is logged and does
  not end the setup (FR-014).
- [ ] T017 [US1] In `infrahub_sync/service/bootstrap.py`, add `compute_setup_hash()`, the comparison with
  `packaging.version`, and the constants of the limits with the names of the parts of [research
  R5](research.md#r5-the-time-limits-of-the-start). `compute_setup_hash()` sends no request and refuses nothing. Use
  `canonical_json_bytes` of `infrahub_sync/plan/canonical.py` (FR-002, FR-003, FR-005, FR-010).
- [ ] T018 [US1] In `infrahub_sync/service/bootstrap.py`, give the S3 client of the setup its own limits, and request
  the scheduled runs after `apply_deployment()` (FR-011, FR-014, SC-005).

**Test command**:

```bash
uv run --no-sync pytest -q tests/service/test_setup_at_start.py tests/service/test_compose_bootstrap.py \
  tests/service/test_schedule_bootstrap.py
```

**Checkpoint**: the command passes and the work is committed.

---

## Phase 4: Run the setup under one PostgreSQL lock, for the Sync API and for the command

**Goal**: `ensure_setup` and `main()` of `bootstrap.py` use one code path: read, compare, lock, read again, set up,
write the record and the hash on the session that holds the lock. The time limits of the whole process follow in phase
5.

**Independent test**: two setups that start together on one empty database give one setup.

- [ ] T019 [P] [US1] Write the failing tests of `ensure_setup` in `tests/service/test_setup_at_start.py`. One module
  function opens the session of the lock, so that a unit test can replace it (FR-002, FR-004, FR-005, FR-009, FR-018):
    - a match closes the connection and sends no request to the object store or to Prefect, also when the name of the
      store does not resolve;
    - a later version on the first read, and on the second read, refuses to start and changes nothing;
    - a setup without `INFRAHUB_SYNC_SERVICE_WORK_POOL` ends with `required-setting-missing`, and a match does not
      need the variable;
    - a database of an earlier build ends with `product-database-from-earlier-build` before the first write to the
      object store or to Prefect;
    - a wait that ends without the lock serves when the record matches, and otherwise ends with `setup-lock-not-held`.
- [ ] T020 [P] [US5] Write the failing tests of the lock in `tests/product_store/test_setup_lock.py` (new), with the
  marker `integration`, on PostgreSQL. The tests set short limits, because the wait of 35 s would make each case slow
  (FR-007, FR-009, FR-015):
    - two setups that start together give one setup, and the second process matches after its second read;
    - the bootstrap command and the setup of a Sync API that run together both complete, one after the other;
    - a session that PostgreSQL ends during the setup writes no record, and the process ends with
      `setup-lock-not-held`;
    - a wait that ends without the lock reads the record once more;
    - no transaction stays open on the session of the lock between two steps.
- [ ] T021 [P] [US4] Write the failing tests of the command in `tests/service/test_schedule_bootstrap.py` (FR-014,
  FR-015):
    - the command runs the whole setup when the record matches, and replaces a record of a later version and one that
      cannot be read;
    - the schedule match runs after the lock was released;
    - the command makes a second attempt of a failed match, and ends with status 1 and `schedules-not-matched` when
      both failed, with a written record;
    - with a task manager that refuses the second create of a slug, two matches of missing schedules at the same
      moment leave each schedule once, and the command returns 0.
- [ ] T022 [P] [US1] Change the tests that call the method `write_bootstrap_record` of the projection to the module
  function, or to the new path: `tests/service/test_compose_bootstrap.py`, `tests/service/test_bootstrap_adapters.py`,
  `tests/service/test_start_check.py` and `tests/product_store/test_bootstrap_record.py`. Keep one test for each
  failure family of [the contract](contracts/start-sequence.md#failure-families) (FR-011, FR-012).
- [ ] T023 [US1] Write the failing test in `tests/service/test_start_check.py`: the refusal of a later version logs
  both versions, the text `the bootstrap record names` and the command `python -m infrahub_sync.service.bootstrap`.
  The tests of `check_bootstrap_record` do not change, because the worker keeps it (FR-005, FR-016).
- [ ] T024 [US1] In `infrahub_sync/service/start_check.py`, add the function that logs the refusal of a later version.
  Do not change `check_bootstrap_record` (FR-005, FR-016).
- [ ] T025 [US5] In `infrahub_sync/service/bootstrap.py`, add the session of the lock: `connect_timeout=5`,
  `tcp_user_timeout=10000`, and `statement_timeout`, `lock_timeout` and the TCP keepalives through `set_config`, with
  the values of [research R3 and R5](research.md#r5-the-time-limits-of-the-start). Add the failure family
  `setup-lock-not-held`, the line when a wait starts, and the line with the time in seconds for which the lock was
  held. The limits are arguments whose default values are the constants of T017, so that a test can set shorter ones
  (FR-007, FR-009).
- [ ] T026 [US1] In `infrahub_sync/service/bootstrap.py`, write `ensure_setup` and move `main()` to the same path, by
  steps 2 to 8 of [the start sequence](contracts/start-sequence.md#order-of-the-steps) and the differences of [the
  command](contracts/bootstrap-command.md#behavior). Correct the module text, which says that a long-running service
  does none of this. Keep the log text `bootstrap recorded for` (FR-002, FR-004, FR-005, FR-009, FR-015, FR-018).
- [ ] T027 [US1] Delete the method `write_bootstrap_record` of the projection, of the run store and of its protocol
  from `infrahub_sync/product_store/store.py`. Change `tests/image/conftest.py`, whose script `WRITE_BOOTSTRAP_RECORD`
  calls it, to the module function. The script runs in the image with the environment of the container, and takes the
  hash from `compute_setup_hash()`. With the record alone, the container would start a setup in phase 6 and fail,
  because this suite runs no Prefect server. Phase 6 builds the image and runs this suite (FR-012).

**Test command**:

```bash
uv run --no-sync pytest -q tests/service/test_setup_at_start.py tests/service/test_compose_bootstrap.py \
  tests/service/test_schedule_bootstrap.py tests/service/test_bootstrap_adapters.py tests/service/test_start_check.py \
  tests/service/test_trust_store_entry_points.py tests/product_store/test_bootstrap_record.py \
  tests/product_store/test_contract.py
```

Then start [the PostgreSQL server](#rules-for-every-chunk), and run:

```bash
uv run --no-sync pytest -q -rs -m integration tests/product_store/test_setup_lock.py \
  tests/product_store/test_bootstrap_record.py
```

**Checkpoint**: both commands pass without a skipped test,
`grep -rnE "\.write_bootstrap_record\(" infrahub_sync tests` finds nothing, and the work is committed.

---

## Phase 5: End a start that reaches a time limit

**Goal**: each phase of a start has a timer that ends the process, and no timer runs after the setup.

**Independent test**: a real process whose setup does not end stops at its limit with exit status 1, and another
session gets the lock.

- [ ] T028 [P] [US1] Write the failing tests of the timers in `tests/service/test_setup_at_start.py`, with a replaced
  function in the place of the one that ends the process (FR-008, FR-010, FR-011):
    - each phase logs the name of its step and its limit in seconds, then `refused: <failure family of the step>`, and
      ends with status 1;
    - no timer runs when the setup function returns: after a match on the first read, a match after the lock, a match
      after a wait that ended without the lock, and a completed setup;
    - no timer runs after an error of a step.
- [ ] T029 [P] [US1] Write the failing canary tests in `tests/service/test_compose_bootstrap.py`: for each step and
  each limit, no line holds a credential, an address or the text of a provider (FR-011).
- [ ] T030 [P] [US5] Write the failing tests in `tests/product_store/test_setup_lock.py`, on PostgreSQL (FR-008):
    - the second read of the record is delayed, and the process still ends within the limit that started when it got
      the lock;
    - a real process reaches a limit that the test sets to a few seconds: the test reads its last lines and its exit
      status 1, no record exists, and another session gets the lock.
- [ ] T031 [US1] In `infrahub_sync/service/bootstrap.py`, add the timer of [research
  R4](research.md#r4-a-timer-ends-the-process-because-no-client-limits-name-resolution-or-a-slow-server), a daemon
  `threading.Timer` that calls `os._exit(1)`, for the three phases of [the
  contract](contracts/start-sequence.md#time-limits). Each phase stops its timer on every way out (FR-008, FR-010,
  FR-011).

**Test command**:

```bash
uv run --no-sync pytest -q tests/service/test_setup_at_start.py tests/service/test_compose_bootstrap.py
```

Then start [the PostgreSQL server](#rules-for-every-chunk), and run:

```bash
uv run --no-sync pytest -q -rs -m integration tests/product_store/test_setup_lock.py
```

**Checkpoint**: both commands pass without a skipped test and the work is committed.

---

## Phase 6: Run the setup when the Sync API starts

**Goal**: `python -m infrahub_sync.service.serve` validates its own settings, runs the setup when it is needed, and
only then answers requests. `uvicorn --factory` and the worker keep the read-only check.

**Independent test**: the row of the setup hash is deleted from a running Compose deployment, and a restart of
`sync-api` runs the setup.

- [ ] T032 [P] [US1] Write the failing tests in `tests/service/test_serve.py` (FR-006, FR-011):
    - `main()` runs the setup before it calls `uvicorn.run`;
    - a failed setup ends with status 1, and `uvicorn.run` is not called;
    - a `BootstrapError` gives one line with its failure family, and no traceback;
    - a refusal that needs the product database, such as a token of `admin` that is the API token of another account,
      comes after the setup and ends with status 1.
- [ ] T033 [P] [US1] Write the failing tests in `tests/service/test_serve_required_settings.py`: a refused setting of
  automatic resume, of adapter files or of package indexes ends the start before the setup, with a message that names
  the variable and without a traceback (FR-011).
- [ ] T034 [P] [US2] Check in `tests/service/test_start_check.py` that `uvicorn --factory` and the worker still call
  `check_bootstrap_record`, ignore the setup hash and write nothing. Add the case of a record that matches with a
  missing hash (FR-016, FR-019).
- [ ] T035 [US1] In `infrahub_sync/service/serve.py`, add `ServiceSettingsError`, change `build_process_service` to
  `build_process_service(*, start_check=check_bootstrap_record)`, and call `validate_settings()` and
  `process_adapter_settings()` in it. `main()` passes `ensure_setup`, and handles `BootstrapError` and
  `ServiceSettingsError` in `except` clauses of their own. Do not change `build_service`, because the branch
  `040-prometheus-metrics` changes it (FR-002, FR-006, FR-011).
- [ ] T036 [US1] Write `tests/compose/test_setup_in_compose.py` (new) with a fixture of its own, as in
  `tests/compose/test_configuration_free_startup.py`: a new project, API port 8077, and no Infrahub. Its first test
  deletes the row of `setup_hash`, restarts `sync-api`, and finds `bootstrap recorded for` in the log of this start
  and the row in the database. A second restart logs no line of a setup step (FR-002, FR-004, quickstart part 3).

**Test command**:

```bash
uv run --no-sync pytest -q tests/service/test_serve.py tests/service/test_serve_required_settings.py \
  tests/service/test_start_check.py tests/service/test_trust_store_entry_points.py tests/service/test_serve_site.py
```

Then build [the image and export its settings](#rules-for-every-chunk), and run the tests that need it:

```bash
uv run --no-sync pytest -q -rs -m docker tests/image/test_image_artifact.py
uv run --no-sync pytest -q -rs -m compose tests/compose/test_setup_in_compose.py
```

**Checkpoint**: the commands pass without a skipped test, no container of the project `sync-041` is left, and the
work is committed.

---

## Phase 7: Record the decision, and correct the pages that pull request 1 changes

**Goal**: no page or record is incorrect when pull request 1 is merged alone. `sync-bootstrap` still exists, so these
pages still name it.

**Independent test**: a reader compares each passage of [the list in the
plan](plan.md#phase-1-the-sync-api-runs-the-setup-and-sync-bootstrap-still-exists) with the two contracts and finds no
difference.

- [ ] T037 Check that the number 0077 is free: run `git fetch`, then the command below, which reads the last commit of
  each branch and must print nothing. Do not search with `git log --all`: a commit of an earlier numbering added a
  record 0077 that no branch holds today. When the number is used, take the next free one, and change it in `plan.md`,
  `research.md` and this file (recorded decision, [research R12](research.md#r12-the-number-of-the-decision-record)).

  ```bash
  git for-each-ref --format='%(refname)' refs/heads refs/remotes \
    | xargs -I{} git ls-tree --name-only {} dev/adr/ | grep '/0077-'
  ```

- [ ] T038 Write `dev/adr/0077-the-sync-api-sets-up-its-own-deployment-when-it-starts.md`, and add it to
  `dev/adr/README.md` (decisions D-1, D-2 and D-3, [recorded
  decisions](spec.md#recorded-decisions-that-this-specification-changes)):
    - it states the setup at the start, the lock, the time limits, the refusal of a later version, the schedule match
      in the background, and the bootstrap command as the repair command;
    - it says which passages of spec 018 it supersedes: FR-007, FR-007b and FR-008 in part, the third clarification
      answer of 2026-11-16, and the edge cases about a pod that restarts and about an upgrade that starts a new pod
      early;
    - it says that "the bootstrap job" in ADR 60 and ADR 62 now means the setup;
    - it cites no Slack message, no Jira ticket and no Claude link.
- [ ] T039 [P] Amend
  `dev/adr/0045-the-kubernetes-deployment-orders-its-start-with-a-hashed-job-and-a-bootstrap-record.md` and
  `dev/adr/0051-a-schedule-is-a-prefect-schedule-and-the-worker-admits-each-start.md` with the passages that [the
  specification](spec.md#architecture-decision-records) lists, and set their status to "Accepted; amended by ADR 0077"
  with a link (recorded decision).
- [ ] T040 [P] Correct `docs/docs/deploy/install/install.mdx`, `docs/docs/deploy/install/container-image.mdx` (line
  88) and `docs/docs/deploy/install/adapters.mdx` (line 463), at the passages of step 7 of phase 1 of the plan
  (FR-013, FR-020).
- [ ] T041 [P] Correct `docs/docs/deploy/maintain/upgrade.mdx` at the four passages of the plan. A database of 3.0.0a8
  is accepted. The databases of the earlier 3.0 alpha releases are refused as today (FR-013, FR-020).
- [ ] T042 [P] Correct `docs/docs/deploy/troubleshoot.mdx` (line 92, the table of failure families, and lines 125 to
  129) and `docs/docs/introduction/architecture.mdx` (line 33). The table gets `setup-lock-not-held` and the time
  limits, and `schedules-not-matched` says that the record is written. The page also says that the Sync API can be
  healthy before Prefect holds every schedule, and that it repeats a match that failed (FR-009, FR-010, FR-014,
  FR-020).
- [ ] T043 [P] Correct `dev/knowledge/service-from-source.md` and `dev/knowledge/sync-architecture.md` at the passages
  of the plan (FR-014, FR-016).
- [ ] T044 [P] Write `changelog/+sync-api-setup.added.md`, and correct `changelog/+bootstrap-record.added.md`, which
  says that the Sync API exits when the record is missing. The fragment names the six differences that the plan lists
  for pull request 1 (constitution, changelog rule).

**Test command**:

```bash
uv run --no-sync pytest -q tests/compose/test_documentation.py
uv run --no-sync rumdl check docs/docs/deploy docs/docs/introduction dev/adr dev/knowledge changelog
```

**Checkpoint**: both commands pass and the work is committed.

---

## Phase 8: Gate of pull request 1

**Goal**: the duration of the setup is known, the limits allow for it, and all checks pass. The tasks run one after
the other.

- [ ] T045 Build [the image and export its settings](#rules-for-every-chunk), from the last commit. Without
  `INFRAHUB_SYNC_DOCKER_IMAGE` and `VERSION`, the Compose file would start the released image. Measure the setup through
  the `sync-bootstrap` container, with `--project-name sync-041-measure` in each command and
  `INFRAHUB_SYNC_API_PORT=8091`. Read the line that gives the time for which the lock was held (FR-008, FR-010,
  [measurement in the plan](plan.md#measurement-before-the-merge-of-pull-request-1)):
    - **First install**: `docker compose up -d --wait` on empty volumes, 5 times, with `down --volumes` of this
      project between two runs.
    - **Repeat on a running deployment**: `docker compose run --rm --no-deps sync-bootstrap`, 5 times. Keep the output
      of the command, because `--rm` deletes the container with its log.
    - **Upgrade with stored schedules**: start the released image 3.0.0a8 with the Compose file of its tag and without
      the two settings, and store 10 schedules. Then start the Compose file and the image of the branch on the same
      volumes. Do this 3 times. One sync configuration takes one schedule, so 10 schedules need 10 sync
      configurations. When the released image cannot be pulled, use the image of the branch, delete the row of the
      hash, write `3.0.0a7` in the record, and say so with the figures.
    - **Upgrade with 200 stored schedules**: once.
- [ ] T046 Write the lines, the commands, the machine and the versions of Docker and Compose to
  `dev/specs/041-remove-sync-bootstrap/measurements/setup-duration.md`. Write the shortest and the longest duration of
  each series in R5 of `research.md`, next to the limit of 30 s, and remove the duration of the setup from "What is
  not known" in `plan.md` (FR-010).
- [ ] T047 Compare the longest duration of all series with the limit of 30 s. **The margin is too small when the
  longest duration is above 10 s**, a third of the limit (FR-008, FR-010):
    - At 10 s or less, change nothing.
    - Above 10 s, the new limit of the setup is three times the longest duration, rounded up to the next 5 s. The wait
      for the lock is 5 s longer than the setup, and its phase is 10 s longer. With a setup limit of L seconds, the
      longest start is 45 + 2 x L seconds, which must stay below 170 s. L is therefore 60 s at most.
    - When L would be above 60 s, stop and report to the user. The Compose health check would have to change, which
      the specification does not allow.
    - A changed limit is written in the constants of `infrahub_sync/service/bootstrap.py` and their test, in
      `spec.md`, `plan.md`, R5 of `research.md`, `contracts/start-sequence.md` and part 5 of `quickstart.md`, in ADR
      0077, in `docs/docs/deploy/troubleshoot.mdx` and `docs/docs/deploy/maintain/upgrade.mdx`, in the changelog
      fragment of T044, and in the last section of this file. Then repeat the tests of phases 3 to 6.
- [ ] T048 With the image of T045, run `tests/image/test_image_artifact.py`, then the whole Compose suite once, because
  this pull request changes the start of each Compose test and no pull request check runs them. Add
  `--extra testcontainers` to the `uv sync` command first. The suite starts Infrahub deployments (FR-002, FR-004,
  FR-015): `uv run --no-sync pytest -q -rs -m compose tests/compose --compose-zero-skip`.
- [ ] T049 Run the PostgreSQL task against a disposable server, with both settings:
  `PRODUCT_STORE_TEST_POSTGRESQL_DSN` and `APPLY_GUARD_TEST_POSTGRESQL_DSN`. It fails when a test skips (FR-007,
  FR-008, FR-009, FR-012, FR-013): `uv run --no-sync invoke tests.tests-product-store-postgresql`.
- [ ] T050 Check conflicts, without a change of the working tree: `git fetch`, then
  `git merge-tree --write-tree HEAD <branch>` for the base branch `origin/feature/v3-develop` and for the local branch
  `040-prometheus-metrics`. On 2026-12-29, the second one had one conflict, in `dev/adr/README.md`. Report each
  conflict. When 040 is already merged into the base branch, resolve them in this branch, by [the list in the
  plan](plan.md#how-the-plan-limits-conflicts-with-the-branch-040-prometheus-metrics).
- [ ] T051 Run the checks of the whole repository once, in this order: `uv run --no-sync invoke format`,
  `uv run --no-sync invoke lint`, `uv run --no-sync ruff check .`, `uv run --no-sync infrahub-sync --help`, the same
  with `configs --help` and `runs --help`, and `uv run --no-sync invoke tests.tests-unit`. `invoke lint` does not run
  Ruff on `tests/`, so `ruff check .` is a check of its own (constitution, required workflow).
- [ ] T052 Delete the containers, the volumes and the projects that this work created, commit, and report the figures
  of T046 and the result of T047 to the user. **Stop here.** A push and a pull request need the explicit approval of
  the user, and so does the start of phase 9 when the user wants to merge pull request 1 first.

**Checkpoint**: the longest duration is at most a third of the limit of the setup, and every check passes.

---

# Pull request 2: `sync-bootstrap` is removed

## Phase 9: Call the setup through `sync-api` in the tests and the development tasks

**Goal**: no test and no task runs a one-off container of `sync-bootstrap`. The service still exists, so the tree
works.

**Independent test**: `dev.deps` prints and runs a command that names `sync-api`.

- [ ] T053 Change the expected command in `tests/dev_stack/test_deps_mode.py`:
  `run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap` (FR-019). The test fails.
- [ ] T054 Change `dev.deps` in `tasks/dev.py` to this command, and its docstring (FR-019).
- [ ] T055 In `tests/compose/lifecycle.py`, change `PROBE_SERVICE` to `sync-api`, and make `run_bootstrap` run
  `python -m infrahub_sync.service.bootstrap` in it. A call with `db-bootstrap` keeps the command of that service.
  Check the callers in `tests/compose/test_bootstrap_idempotence.py` and
  `tests/compose/test_configuration_free_startup.py` ([research
  R13](research.md#r13-the-throw-away-container-of-the-compose-tests)).

**Test command**:

```bash
uv run --no-sync pytest -q tests/dev_stack/test_deps_mode.py
uv run --no-sync pytest -q -rs -m compose tests/compose/test_configuration_free_startup.py
```

The second command needs [the image and its settings](#rules-for-every-chunk).

**Checkpoint**: both commands pass and the work is committed.

---

## Phase 10: Remove `sync-bootstrap` from the Compose files

**Goal**: `docker compose up -d --wait` creates no `sync-bootstrap` container, and `sync-worker` starts after
`sync-api` is healthy.

**Independent test**: `docker compose config --services` of the three files does not list `sync-bootstrap`.

- [ ] T056 [P] [US1] Write the failing tests in `tests/compose/test_compose_contract.py` (FR-001, FR-016, FR-017):
    - no file defines `sync-bootstrap`;
    - `sync-api` depends on `db-bootstrap` completed, `prefect-server` healthy, and `object-store` healthy with
      `required: false`;
    - `sync-worker` depends on `sync-api` healthy;
    - the health check of `sync-api` keeps its 20 s start period and its 30 checks of 5 s.
- [ ] T057 [P] [US1] Write the failing tests in `tests/dev_stack/test_profiles.py`,
  `tests/dev_stack/test_deps_mode.py`, `tests/dev_stack/test_dev_tasks.py` and `tests/compose/test_lifecycle.py`
  (FR-001, FR-017, FR-019, SC-001):
    - the development file has no `sync-bootstrap`, and `sync-api` depends on `postgres` healthy in the place of
      `db-bootstrap`;
    - `dev.start`, `dev.restart`, `dev.deps` and `dev.api` name no such service;
    - in `test_up_wait_starts_a_ready_deployment` of `test_lifecycle.py`, the first start returns 0, the worker runs,
      and `docker compose ps --all` lists no `sync-bootstrap`.
- [ ] T058 [US1] In `docker-compose.yml` and `development/docker-compose.yml`, delete `sync-bootstrap`, move its
  dependencies to `sync-api`, and make `sync-worker` wait for `sync-api` with `service_healthy`. Change only the
  service and `depends_on`, because the branch `040-prometheus-metrics` changes the environment of `sync-api` (FR-001,
  FR-016, FR-017).
- [ ] T059 [US1] Write the packaged copy `infrahub_sync/testcontainers/docker-compose.yml` with
  `uv run --no-sync invoke release.update-docker-compose --version 3.0.0a8`, and check it with
  `uv run --no-sync invoke release.validate-docker-compose --version 3.0.0a8`. Do not edit the copy by hand (FR-001).
- [ ] T060 [US1] Remove the name from `SYNC_SERVICES` in `tasks/dev.py`, `LOGGED_SERVICES` in
  `infrahub_sync/testcontainers/helpers.py`, and the module text of `infrahub_sync/service/trust_store.py` (FR-001,
  FR-019).
- [ ] T061 [US1] Change the Compose tests that name the service: `tests/compose/conftest.py`,
  `tests/compose/test_credential_leaks.py`, `tests/compose/test_lifecycle.py`, `tests/compose/test_managed_run.py`,
  and `STORE_SERVICES` and `bootstrap_log` in `tests/compose/test_external_store.py`, which reads the log of
  `sync-api` (FR-001, SC-001).

**Test command**:

```bash
uv run --no-sync pytest -q tests/compose tests/dev_stack
uv run --no-sync pytest -q -rs -m compose tests/compose/test_lifecycle.py tests/compose/test_managed_run.py \
  tests/compose/test_credential_leaks.py tests/compose/test_external_store.py \
  tests/compose/test_bootstrap_idempotence.py
```

The second command needs a new [image and its settings](#rules-for-every-chunk). It starts an Infrahub deployment.

**Checkpoint**: both commands pass,
`grep -rn "sync-bootstrap" infrahub_sync tasks tests docker-compose.yml development` finds only the tests that say
that the service does not exist, and the work is committed.

---

## Phase 11: Prove the start, the restart and the upgrade with the real image

**Goal**: the Compose tests of User Stories 1 to 4 that need no Infrahub, in `tests/compose/test_setup_in_compose.py`.
One worker writes them one after the other, because they share the file. The behavior exists since phase 6, so a test
that fails here shows a fault in the product or in the test.

**Independent test**: the file passes alone, on empty volumes.

- [ ] T062 [US2] Test SC-002: `prefect-server` and `object-store` are stopped and `sync-api` is restarted. It becomes
  healthy, the log of this start holds no line of a setup step, and the record and the hash do not change. A restarted
  worker logs `bootstrap record matches`. After Prefect starts again, a schedule that was deleted in Prefect before the
  stop exists again without a request. The match is repeated every 60 s, so the test waits for up to 150 s after
  `prefect-server` is healthy (SC-002, FR-004, FR-014, FR-016).
- [ ] T063 [US5] Test SC-003, with `two_processes` in the name of the test, on an empty deployment. Start the services
  without `sync-api`, then two containers with `docker compose run --detach --no-deps sync-api`. Both become healthy,
  both answer `/api/version`, and the two logs together hold one line `bootstrap recorded for` (SC-003, FR-006,
  FR-007).
- [ ] T064 [US1] Test SC-006: 10 sync configurations with one schedule each, one of them due within the next minute.
  Stop `sync-api`, delete five of the ten schedules in Prefect, but not the one that is due, write `3.0.0a7` in the
  record, and start `sync-api` early in a minute. Poll Prefect for at most 30 s after `sync-api` is healthy: the 10
  schedules exist. The start that is due has its flow run. Without the deletion, the test would pass without a
  schedule match. A sync configuration without a stored credential, as `declared_configuration()` of
  `tests/compose/test_configuration_free_startup.py` returns it, is enough: a schedule needs no installed adapter. The
  test prints the measured time (SC-006, FR-014).
- [ ] T065 [US3] Test a changed setting: another `INFRAHUB_SYNC_S3_BUCKET` in `.env` and `docker compose up -d --wait`
  create the bucket and run the setup, and a changed idle period of a session runs none (FR-002, FR-003, User Story
  3).
- [ ] T066 [US4] Test a later version: with `99.0.0` in the record, the start is refused, logs both versions and the
  command, and changes no row. After
  `docker compose run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap`,
  `docker compose up -d --wait` returns 0 and the record names the installed version (FR-005, FR-015, User Story 4).

**Test command**:

```bash
uv run --no-sync pytest -q -rs -m compose tests/compose/test_setup_in_compose.py
```

It needs an image that is built after phase 10, and [its settings](#rules-for-every-chunk). Use the API ports 8077 to
8079 only.

**Checkpoint**: the command passes, no container of the project is left, and the work is committed.

---

## Phase 12: Prove the failures, the external store and the repair with the real image

**Goal**: the Compose tests of User Stories 4 and 5 that use an object store with another host name or a loss of data.

**Independent test**: each stopped service gives its own failure family, and the next start is healthy.

- [ ] T067 [US5] Test SC-004 in `tests/compose/test_external_store.py`, whose store has another host name than
  `object-store`. Stop PostgreSQL, Prefect and the store, one at a time, before the setup completed, and run a one-off
  container of `sync-api`. Its exit status is not 0, its log holds `product-store-unavailable`,
  `work-pool-unavailable` or `object-store-unavailable`, and no record exists. After the service answers, `sync-api`
  completes the setup and is healthy (SC-004, FR-008, FR-011).
- [ ] T068 [US1] Test SC-005 in `tests/compose/test_external_store.py`: with a wrong key,
  `docker compose up -d --wait` fails, and the log of `sync-api` holds `refused: object-store-access-refused` within
  15 s after the start of the process, without the key. The test prints the measured time (SC-005, FR-011).
- [ ] T069 [P] [US4] Extend `tests/compose/test_bootstrap_idempotence.py` (FR-015, User Story 4, scenarios 1, 2 and
  5):
    - the command runs on a deployment where nothing is missing: it returns 0, and `sync-api` and `sync-worker` do not
      restart;
    - after a deletion of the bucket, of the work pool and of the Prefect deployment, `docker compose up -d --wait`
      creates nothing, and the command creates what is missing;
    - after the loss of the Prefect database, with stored schedules and a running Sync API, the log of the worker
      repeats `Work pool '<name>' not found!`, and the health report answers `unhealthy` with `workers` in the state
      `unknown`. The command returns 0, Prefect holds each schedule once, and the health report lists a live worker
      again.

**Test command**:

```bash
uv run --no-sync pytest -q -rs -m compose tests/compose/test_external_store.py tests/compose/test_bootstrap_idempotence.py
```

It needs an image that is built after phase 10, and [its settings](#rules-for-every-chunk). It starts an Infrahub
deployment.

**Checkpoint**: the command passes and the work is committed.

---

## Phase 13: Describe the new start and the repair command to operators

**Goal**: an operator finds the new start, the logs to read, the repair command and the refusal of a later record in
the documentation.

**Independent test**: an operator who reads only the documentation repairs a deployment whose Prefect database was
lost.

- [ ] T070 [US4] Write the failing tests in `tests/compose/test_documentation.py` (FR-020):
    - the repair command is present, word for word, on the upgrade page and on the troubleshooting page;
    - no page names `sync-bootstrap`, except the release notes of 3.0.0a8 and the passage on the removal of the
      leftover container;
    - the two signs of a lost Prefect database are on the troubleshooting page.
- [ ] T071 [P] [US1] Change `configure.mdx`, `container-image.mdx`, `install.mdx`, `overview.mdx` and `private-ca.mdx`
  in `docs/docs/deploy/install/`. State the order of the start, the time limit of the setup, and that the operator
  runs `docker compose up -d --wait` again after a start that failed and recovered (FR-020).
- [ ] T072 [P] [US4] Change `docs/docs/deploy/maintain/upgrade.mdx`: `--remove-orphans` for the leftover container,
  the refusal of a later record, and the way back to an earlier version (set `VERSION`, run the repair command, then
  run `docker compose up -d --wait`) (FR-005, FR-020).
- [ ] T073 [P] [US4] Change `docs/docs/deploy/troubleshoot.mdx` (FR-020):
    - `docker compose up -d` no longer creates missing objects again;
    - the four cases for the repair command: a lost Prefect database, and a deleted bucket, work pool or Prefect
      deployment;
    - the two signs of the first case, and no sign in the health report for a deleted Prefect deployment;
    - a changed credential does not run the setup again, and the repair command checks it;
    - the logs of `sync-api` replace those of `sync-bootstrap`.
- [ ] T074 [P] [US2] Change `docs/docs/deploy/observe/health.mdx`, which runs a command in a container of
  `sync-bootstrap`, and `docs/docs/deploy/observe/logs.mdx` (FR-020).
- [ ] T075 [P] [US1] Change `docs/docs/development-stack.mdx`, `docs/docs/introduction/architecture.mdx` and
  `docs/docs/reference/service-settings.mdx`. The page of the development stack says that `dev.start` refuses an
  earlier version after a later one, and that `dev.deps` does not. Do not change the release notes of 3.0.0a8 (FR-005,
  FR-019, FR-020).

**Test command**:

```bash
uv run --no-sync pytest -q tests/compose/test_documentation.py
uv run --no-sync rumdl check docs/docs
```

**Checkpoint**: both commands pass and the work is committed.

---

## Phase 14: Correct the developer pages, the amended records and the changelog

**Goal**: no developer page and no accepted record describes the removed container as present.

**Independent test**: `grep -rn "sync-bootstrap" dev/knowledge dev/guidelines changelog` finds only the fragment that
reports the removal.

- [ ] T076 [P] Change `orchestration-prefect.md`, `repository-tour.md`, `service-from-source.md` and
  `sync-architecture.md` in `dev/knowledge/`, and `dev/guidelines/secret-redaction.md` (FR-001, FR-019).
- [ ] T077 [P] Amend these three records with the passages that
  [the specification](spec.md#architecture-decision-records) lists, and add a link to ADR 0077 in their status. The
  first and the third already have a status that names another record: keep it (recorded decision):
    - `dev/adr/0026-the-compose-deployment-takes-an-external-store-credentials-and-ca-from-env.md`;
    - `dev/adr/0028-the-bundled-object-store-runs-from-the-silo-image.md`;
    - `dev/adr/0029-the-development-stack-is-one-compose-file-with-profiles.md`.
- [ ] T078 [P] Write `changelog/+remove-sync-bootstrap.removed.md`, and correct `changelog/+upgrade-steps.changed.md`
  and `changelog/+compose-store-credentials-ca.added.md`, which name the container. The new fragment says that
  `docker compose up -d` no longer creates missing objects again, and gives the repair command and `--remove-orphans`
  (FR-020, changelog rule).

**Test command**:

```bash
uv run --no-sync rumdl check dev/adr dev/knowledge dev/guidelines changelog
uv run --no-sync towncrier build --draft --version 0.0.0
```

**Checkpoint**: both commands pass, the draft lists the new fragment, no file under `changelog/` was deleted, and the
work is committed.

---

## Phase 15: Gate of pull request 2

**Goal**: each success criterion is met with the real image. The tasks run one after the other, with the image built
from the last commit and [its settings](#rules-for-every-chunk).

- [ ] T079 Build the image, add `--extra testcontainers` to the `uv sync` command, and run the whole Compose suite
  once: `uv run --no-sync pytest -q -rsP -m compose tests/compose --compose-zero-skip`. The option `P` shows the times
  that the tests print (SC-001 to SC-006).
- [ ] T080 [US1] Run `test_up_wait_starts_a_ready_deployment` of `tests/compose/test_lifecycle.py` 10 times. The gate is
  10 of 10. One failure stops the gate: find its cause, and start again from the first run (SC-001).

  ```bash
  for run in $(seq 1 10); do
    uv run --no-sync pytest -q -rs -m compose tests/compose/test_lifecycle.py \
      -k test_up_wait_starts_a_ready_deployment || break
  done
  ```

- [ ] T081 [US5] Run the test `two_processes` in `tests/compose/test_setup_in_compose.py` 20 times, with the loop of
  [quickstart part 3](quickstart.md#3-the-deployment-with-the-real-image) and the image tag of this work. The gate is
  20 of 20, with the same rule (SC-003).
- [ ] T082 Read these values from the run of T079 (SC-002, SC-004, SC-005, SC-006):
    - SC-002: no line of a setup step after the restart;
    - SC-004: three failure families, no record, and three starts that complete;
    - SC-005: at most 15 s from the start of the process to the failure family;
    - SC-006: at most 30 s from healthy to 10 of 10 schedules, and the flow run of the start that was due.
- [ ] T083 [US4] Follow [quickstart part 4](quickstart.md#4-repair-after-the-loss-of-the-prefect-database) by hand,
  with the text of the documentation pages and not of this file, in a Compose project of its own with
  `INFRAHUB_SYNC_API_PORT=8091` (FR-015, FR-020).
- [ ] T084 Write the results of T079 to T083 to `dev/specs/041-remove-sync-bootstrap/measurements/acceptance.md`: the
  commit, the machine, the number of runs, the failures and the durations (SC-001 to SC-006).
- [ ] T085 Repeat the conflict check of T050 for the base branch and for `040-prometheus-metrics`. The Compose files,
  `health.mdx`, `service-settings.mdx` and `dev/adr/README.md` are the likely places. The packaged copy of the Compose
  file is written again with the command of T059, and never merged by hand (plan, conflicts).
- [ ] T086 Run the checks of T051 once, then the PostgreSQL task of T049, `tests/image/test_image_artifact.py`, and
  `uv run --no-sync invoke docs.docusaurus` after `pnpm install` in `docs/` (constitution, required workflow).
- [ ] T087 Delete the containers, the volumes and the projects that this work created, commit, and report the results
  to the user. **Stop here.** A push and a pull request need the explicit approval of the user.

**Checkpoint**: every success criterion has a result in `measurements/acceptance.md`, and every check passes.

After the merge, and only when the user asks for it, the nightly workflow can repeat the Compose suite on both
architectures with its inputs `compose_repeat` and `compose_architectures`. It shows how Docker on Linux behaves,
which was not measured for the plan.

---

## Dependencies

- Phase 1 comes first. Phase 2 needs nothing from it, but runs after it, because one worker runs at a time.
- Phase 3 needs nothing from phases 1 and 2.
- Phase 4 needs phases 1, 2 (`DeploymentMissingError`) and 3. Phase 5 needs phase 4. Phase 6 needs phases 4 and 5.
- Phase 7 needs phases 2 to 6, because it describes them. Phase 8 needs all of them.
- Phase 9 needs phase 6. Phase 10 needs phase 9. Phases 11 and 12 need phase 10.
- Phases 13 and 14 need phase 10. Phase 15 needs phases 9 to 14.

**Order of the user stories**:

- US1 is complete after phase 10. Its criteria SC-005 and SC-006 are proven in phases 12 and 11.
- US2 is complete after phase 6, and proven in phase 11.
- US3 is complete after phase 6, and proven in phase 11.
- US4 is complete after phase 4, and proven in phases 11 and 12.
- US5 is complete after phase 6, and proven in phases 4, 5, 11 and 12.

**The smallest useful part** is pull request 1. The Sync API then sets up a deployment without help, while each
operator still runs the same containers. Pull request 2 gives the result that User Story 1 describes.

**Tasks that can run at the same time**, inside one phase:

- Phase 3: T015 and T016. T012, T013 and T014 share one file and run one after the other.
- Phase 4: T019, T020, T021 and T022. T023 follows T022, because both change `tests/service/test_start_check.py`.
- Phase 5: T028, T029 and T030.
- Phase 6: T032, T033 and T034.
- Phase 7: T039 to T044, after T038.
- Phase 10: T056 and T057.
- Phase 12: T069, next to T067 and T068, which share one file.
- Phase 13: T071 to T075, after T070.
- Phase 14: T076, T077 and T078.

## Tasks for each requirement

| Requirement | Tasks that build it or test it | Gate |
|---|---|---|
| FR-001 | T056 to T061, T076 | T079 |
| FR-002 | T013, T017, T019, T026, T035, T036, T065 | T048 |
| FR-003 | T012, T017, T065 | T079 |
| FR-004 | T013, T019, T026, T036, T062 | T048, T082 |
| FR-005 | T013, T017, T019, T023, T024, T026, T066, T072, T075 | T079 |
| FR-006 | T032, T035, T063 | T081 |
| FR-007 | T020, T025, T063 | T049, T081 |
| FR-008 | T014, T028, T030, T031, T067 | T045, T047, T049 |
| FR-009 | T019, T020, T025, T026, T042 | T049 |
| FR-010 | T007, T011, T014, T017, T028, T031, T042 | T045, T046, T047 |
| FR-011 | T003, T005, T015, T018, T022, T028, T029, T031, T032, T033, T035, T067, T068 | T082 |
| FR-012 | T001, T004, T006, T022, T027 | T049 |
| FR-013 | T001, T002, T004, T040, T041 | T045, T049 |
| FR-014 | T007 to T011, T016, T018, T021, T042, T043, T062, T064 | T082 |
| FR-015 | T020, T021, T026, T066, T069 | T048, T083 |
| FR-016 | T023, T024, T034, T043, T056, T058, T062 | T079 |
| FR-017 | T056, T057, T058 | T079 |
| FR-018 | T019, T026 | T051 |
| FR-019 | T034, T053, T054, T057, T060, T075, T076 | T086 |
| FR-020 | T040, T041, T042, T070 to T075, T078 | T083 |
| SC-001 | T057, T061 | T080, 10 of 10 |
| SC-002 | T062 | T082 |
| SC-003 | T063 | T081, 20 of 20 |
| SC-004 | T067 | T082 |
| SC-005 | T015, T018, T068 | T082, 15 s |
| SC-006 | T064 | T082, 30 s |

Tasks that serve no FR or SC of their own:

- T037, T038, T039 and T077 record the decisions.
- T044 is the changelog fragment of pull request 1.
- T055 follows [research R13](research.md#r13-the-throw-away-container-of-the-compose-tests).
- T050, T051, T052, T085, T086 and T087 belong to the gates.

## What the port to infrahub-helm has to know

No task of this list changes the infrahub-helm repository. The chart was read from a copy of its templates, and
whether that copy is current was not checked.

- **The bootstrap Job can stay.** The Job and the setup by the Sync API take the same lock, so they are safe together.
  An image of 3.0.0a8 and `python -m infrahub_sync.service.deploy` take no lock.
- **One end-to-end test of the chart has to change.** It holds the Job and expects the Sync API to refuse. The Sync
  API now runs the setup itself.
- **The probes must allow the longest start**, 105 s with the limits of the plan, or the value that T047 sets. In the
  copy, the startup probe allows 60 failures, 5 s apart, which is 300 s.
- **Restarts are expected.** The Sync API does not wait for PostgreSQL, Prefect or the object store. It exits, and
  Kubernetes starts it again.
- **The host name of the object store is not `object-store`.** A name that does not resolve is therefore reported as
  `object-store-unavailable`.
- **Two pods with different settings can overlap** during a rollout. The last one to start sets up the deployment with
  its settings. The authors of the port choose the rollout strategy of the chart for this case.
- **`helm rollback` to an earlier Sync version** is refused by the Sync API until the bootstrap command ran for that
  version.
- **Two log texts stay**, because the tests of the chart read them: `bootstrap recorded for` and
  `the bootstrap record names`.
- **A PostgreSQL proxy that pools connections by transaction** stays unsupported. The lock belongs to a session.
