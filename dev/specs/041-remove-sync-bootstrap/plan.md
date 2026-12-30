# Implementation plan: The Sync API sets up its own deployment, without the `sync-bootstrap` container

**Branch**: `041-remove-sync-bootstrap` | **Date**: 2026-12-29 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/041-remove-sync-bootstrap/spec.md`

## Summary

An operator who installs or upgrades Infrahub Sync with Docker Compose no longer runs the one-off container
`sync-bootstrap`. The Sync API runs the setup itself when its bootstrap record or its setup hash does not match,
and runs none on an ordinary restart.

- **Place**: `serve.main()` passes a start check that runs the setup. `build_app` calls the start check after it
  validated its settings, and before it opens the product database.
- **One setup at a time**: one PostgreSQL session reads the record, holds a session-level advisory lock during
  the setup, reads the record a second time, and writes the record and the hash. A process that lost the session
  cannot write the record.
- **Time**: each call has its own time limit, apart from the four cases of FR-008, and the setup as a whole has none. A
  process waits up to 35 s for the lock.
  When the wait ends without the lock, it reads the record once more, serves when the record matches, and otherwise exits
  and starts again. A start in which one service does not answer ends before the 170 s of the Compose health check, with
  the exceptions that FR-010 names.
- **Order of the setup steps**: object store, work pool, product schema, deployment, request to create the scheduled runs,
  record with hash. The schema moves before the deployment, because an apply deletes the scheduled runs, and a failed setup
  is repeated at each restart.
- **Errors**: the Sync API does not wait for a service that does not answer. The start ends with the failure family of
  the service, and the next start completes the setup.
- **Schedules**: the Sync API matches the Prefect schedules in the background after its start, and repeats the match
  until it succeeds.
- **Repair**: `python -m infrahub_sync.service.bootstrap` stays. It always runs the setup in the same code, and then the
  schedule match. `docker compose up -d` no longer creates missing objects again.

The work is one pull request. Its commits are in this order: the Sync API, then the Compose files with the development
tasks and the tests, then the documentation and the records.

## Technical context

**Language/Version**: Python 3.11 to 3.13; the image runs 3.13

**Primary dependencies**: Prefect 3.8.6, boto3 1.43.118, psycopg 3.3.6, httpx 0.28.1, uvicorn, `packaging`. No
new dependency.

**Storage**: PostgreSQL (one new one-row table, `setup_hash`), an S3-compatible object store

**Testing**: pytest, in the tiers unit, PostgreSQL, image smoke and Compose
([testing tiers](../../guidelines/testing-tiers.md))

**Target platform**: Linux containers, with Docker Compose. The Helm chart is changed later, in its repository.

**Project type**: web service, with one command

**Performance goals**: a refused object store key is reported within 15 s (SC-005)

**Constraints**: each call before the lock and while the lock is held has a fixed time limit, apart from four cases
(FR-008); a start in which one service does not answer ends within 170 s, apart from three of these cases (FR-010); the
timeouts of the clients that serve runs do not change; the vendored `opsmill_prefect_extras` does not change

**Scale/Scope**: several Sync API processes that start together. The number of stored schedules has no upper limit
([research R8](research.md#r8-the-schedule-match-runs-in-the-background-until-it-succeeds)).

No item needs clarification.

## Constitution check

Checked against [constitution](../../constitution.md) 4.2.0, before the research and again after the design.

- **I. Read-only and dry-run by default**: not affected. The setup writes the service's own database, bucket and
  Prefect objects, never a destination.
- **II. Sync idempotency and safety**: met. Each step can be repeated, a lock orders the processes, and the
  record is written last.
- **III. Adapter symmetry**: not affected.
- **IV. Type safety and explicit contracts**: met. The two contracts give the sequence and the failure families. Broad
  `except` clauses exist in `bootstrap.py` today, to keep provider text out of the log.
- **V. Test discipline**: met. Each requirement has a test in the table below.
- **VI. Security, secrets and input boundaries**: met. The hash has no credential as an input, and the log holds
  names of families, settings and classes only.
- **VII. Simplicity and maintainability**: met. There is no new module in the product and no new dependency. The
  functions stay in `bootstrap.py`, and have two callers, the Sync API and the command.

## Project structure

### Documentation (this feature)

```text
dev/specs/041-remove-sync-bootstrap/
├── spec.md
├── plan.md                     # This file
├── research.md                 # Decisions, measurements, rejected alternatives
├── data-model.md               # Record, hash, comparison
├── contracts/
│   ├── start-sequence.md       # Order, limits, failure families
│   └── bootstrap-command.md
└── quickstart.md               # Acceptance guide
```

`tasks.md` is not part of this plan.

### Source code

In `infrahub_sync/`:

- `service/bootstrap.py`: the setup hash, the lock session, the time limit of each call, the new order of the steps, one
  log line when each step ends, `ensure_setup` for the Sync API, and `main()` on the same path, followed by the schedule
  match with a second attempt. The module text says today that a long-running service does none of this, and changes.
- `service/deploy.py`: `main(time_limit=None)`, which puts `asyncio.wait_for` around `_deploy()`. Without the argument, it
  behaves as today.
- `service/serve.py`: `build_process_service(*, start_check=check_bootstrap_record)`. `main()` passes `ensure_setup`, and
  handles `BootstrapError`.
- `service/start_check.py`: a function that logs the refusal of a later version. `check_bootstrap_record` does not
  change.
- `service/app.py`: `_lifespan` starts the task that repeats the start step of the schedules, and does not wait for it.
- `service/schedules.py`: `ScheduleService.start()` returns the failure of its attempt, or nothing, and logs a repeated
  failure at debug level. One match at a time runs in a process, and `match_prefect_schedules` lets the other tasks of
  the event loop run before each schedule ([research R8](research.md#r8-the-schedule-match-runs-in-the-background-until-it-succeeds)).
- `service/orchestration.py`: `DeploymentMissingError`, raised by `_deployment_id`.
- `product_store/store.py`: the table `setup_hash`, and the functions of
  [data-model.md](data-model.md#functions-of-the-product-store).
- `testcontainers/helpers.py` and `service/trust_store.py`: the name of the container is removed.

Outside the package:

- `docker-compose.yml`, its copy `infrahub_sync/testcontainers/docker-compose.yml`, and
  `development/docker-compose.yml`: `sync-bootstrap` is removed, and `sync-api` takes over its dependencies.
- `tasks/dev.py`: the name of the container is removed. `dev.deps` runs
  `run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap`.

## Design points that need care

1. **A start that matches checks no setup setting.** With the object store stopped, its name does not resolve, and
   the check of the bundled store would refuse the start (User Story 2). The settings of the setup are therefore
   validated after the record was read.
2. **Each call needs its own limit, because nothing ends the setup as a whole.**
    - The limits of the object store belong to the botocore session of the setup, and not to its S3 client alone. With the
      limits on the client, a request for the temporary keys of a role still waited after 40 s
      ([research R5](research.md#r5-the-time-limits-of-the-start)).
    - The settings of the PostgreSQL client that detect a lost host are needed too, because PostgreSQL itself enforces the
      limit of a statement.
    - An `AWS_PROFILE` that does not exist fails when the boto3 session is made, before the client (measured:
      `ProfileNotFound`). The session is therefore made inside the code that turns an error of botocore into
      `object-store-setting-invalid`.
3. **The setup uses its own clients.** A separate S3 client, and one connect function with the PostgreSQL limits, for the
   session of the lock and for `service_product_projection(database_connect=...)`. This function also builds an S3 client
   with the settings of today, which sends no request during the schema step. After the setup, `build_app` builds its own
   clients as today.
4. **The work pool `default`.** The comparison uses the work pool of the Sync API, whose default is `default`. The
   setup itself needs the variable to be set (FR-018).
5. **Order without dependencies.** `dev.restart` calls `up --force-recreate --no-deps` with the services by name.
   Compose still waits for `sync-api` to be healthy before it starts `sync-worker`; this was checked with two
   `alpine` services.
6. **Tests that rely on a match before the first request.** The start step of the schedules is complete today when the
   application accepts its first request. The tests that start the application with `with api.client:` and then read
   the Prefect schedules have to wait for the background task.

## Order of the work

One pull request, with its commits in the order of these three parts. The tree works after each part.

### Part 1: the Sync API

1. Product store: table, functions, and their tests on SQLite and PostgreSQL. The method
   `write_bootstrap_record` of the projection is removed, so these tests change too:
   `tests/product_store/test_bootstrap_record.py`, `tests/product_store/test_contract.py` (its list of exported
   names), `tests/service/test_start_check.py`, `tests/service/test_bootstrap_adapters.py` and
   `tests/service/test_compose_bootstrap.py`.
2. `orchestration.py`, `schedules.py` and `app.py`: the schedule match in the background.
3. `bootstrap.py` and `deploy.py`: hash, limits of the calls, lock session, new order of the steps; `main()` moves to the
   new path, and matches the schedules after the setup. The tests that replace `bootstrap.apply_deployment` change with it
   ([research R4](research.md#r4-each-call-has-its-own-time-limit-and-nothing-ends-the-setup-as-a-whole)).
4. `serve.py`: `main()` runs the setup. The fixture of `tests/image/conftest.py` writes the hash too; with the record
   alone, the container would start a setup and fail, because this suite runs no Prefect server.

### Part 2: the Compose files, the development tasks and their tests

1. The three Compose files. `sync-worker` waits for `sync-api` to be healthy.
2. `tasks/dev.py`, `infrahub_sync/testcontainers/helpers.py`, `trust_store.py`.
3. The tests that name the service: `tests/compose/` (`conftest.py`, `lifecycle.py`, `test_compose_contract.py`,
   `test_credential_leaks.py`, `test_external_store.py`, `test_lifecycle.py`, `test_managed_run.py`) and
   `tests/dev_stack/` (`test_deps_mode.py`, `test_dev_tasks.py`, `test_profiles.py`).
4. The new Compose tests. The Compose suite runs only in the nightly workflow, on merged commits, so the author runs it at
   the gate before the merge.

### Part 3: the documentation and the records

The line numbers are those of commit `55cb27102`. A sentence about the Helm chart stays correct for the bootstrap Job and
for the worker, unless this list says otherwise. A Sync API pod now runs the setup when the record is missing or names
an earlier version.

**Operator pages under `docs/docs/`.** The release notes of 3.0.0a8 describe that release and do not change.

- `deploy/install/install.mdx`:
    - line 67, the row of `sync-bootstrap` in the table of services;
    - line 105, "`sync-api` and `sync-worker` start only after `sync-bootstrap` has completed", and the record as its last
      step;
    - lines 197 to 200, "During a first install, the Sync API and the worker exit": a Sync API pod now runs the setup;
    - lines 306 to 308, "Its last step writes the bootstrap record": the schedule match now follows the record;
    - lines 309 to 316, "The Sync API and the worker read the bootstrap record", and "A restart does not run the
      bootstrap";
    - lines 318 to 332, the example of a refused start, which a Sync API now logs only for a later version, and the
      paragraph on the settings that the record does not cover, which the setup hash now covers.
- `deploy/install/configure.mdx`:
    - line 332, "Before the Sync API starts, the start-up job checks the store";
    - line 338, `object-store-endpoint-not-set`: a second cause is a container `object-store` that does not run yet, after a
      restart of the Docker host.
- `deploy/install/container-image.mdx`: line 7, "the start-up job"; line 88, "The Sync API and the worker refuse to start
  until it has run for their version"; and lines 132 to 137.
- `deploy/install/adapters.mdx`, line 463, "Infrahub Sync refuses to start on a product database that an alpha release of
  3.0 created": a database of 3.0.0a8 is accepted (FR-013).
- `deploy/install/overview.mdx`, lines 6 and 14, and `deploy/install/private-ca.mdx`, lines 3 to 81: the start-up job.
- `deploy/maintain/upgrade.mdx`:
    - lines 41 and 42, "the start-up job `sync-bootstrap` logs this message";
    - lines 49 to 52, "The start-up job writes nothing": the check for an earlier build now comes before every write
      ([research R6](research.md#r6-the-failure-family-of-each-error)), so the bucket, the work pool and the deployment
      did not change;
    - lines 54 to 58, "The databases of every 3.0 alpha release": a database of 3.0.0a8 is accepted (FR-013). This
      sentence is already incorrect today;
    - lines 153 to 155, "When the image of `sync-bootstrap` changes", and "A Sync API or worker that reads a bootstrap
      record of another version stops";
    - lines 177 to 182, "On an upgrade to another Sync version, the new Sync API pod refuses to start", and the point
      after it on another setting that changes;
    - new: `--remove-orphans` for the leftover container, the refusal of a later record, and the way back to an earlier
      version (FR-020).
- `deploy/troubleshoot.mdx`:
    - lines 62 to 84, "Failures of the start-up job", with the table of failure families: the log of `sync-api`,
      `setup-lock-not-held`, the time limits of the calls, `schedules-not-matched`, which now means that the record is
      written, and the second cause of `object-store-endpoint-not-set`;
    - line 92, `refusing to start:`: only a later version for `sync-api`, and as today for `sync-worker`;
    - lines 86 to 99, which name `sync-bootstrap`, and the open question at line 99;
    - lines 125 to 129, "A Sync API pod or a worker pod that the start check refuses";
    - new: the cases for the repair command, their signs, a start that needs more than 170 s, and a setup that is
      repeated at each restart with its writes (FR-020).
- `deploy/observe/health.mdx`, line 146, a command in a container of `sync-bootstrap`, and `deploy/observe/logs.mdx`,
  line 130.
- `introduction/architecture.mdx`, line 8, and line 33: the record is no longer written last by a job, and "The Sync API
  and the worker stop at start".
- `development-stack.mdx`, lines 207, 242 and 261 to 262: `dev.start` refuses an earlier version after a later one, and
  `dev.deps` does not.
- `reference/service-settings.mdx`, lines 26 to 174, where `sync-bootstrap` reads a setting.

**Developer pages:**

- `dev/knowledge/service-from-source.md`, lines 54 to 60 and 72 to 73: the start check and the bootstrap record;
- `dev/knowledge/sync-architecture.md`, lines 45, 154 to 163 and 225 to 226: the bootstrap jobs, the schedule match and the
  stop of the schedules of a disabled owner;
- `dev/knowledge/orchestration-prefect.md`, lines 74 and 385 to 390;
- `dev/knowledge/repository-tour.md`, line 633;
- `dev/guidelines/secret-redaction.md`, line 29.

**Decision records:** `dev/adr/0077-the-sync-api-sets-up-its-own-deployment-when-it-starts.md`, with the title "The Sync API
sets up its own deployment when it starts", and the amendments of ADR 26, ADR 28, ADR 29, ADR 45 and ADR 51
([specification](spec.md#architecture-decision-records)). The number 0076 is used by the local branch
`040-prometheus-metrics`.

**Changelog fragments** ([AGENTS.md](../../../AGENTS.md), no issue number):

- new: `changelog/+remove-sync-bootstrap.removed.md`. It says that the Sync API sets up the deployment, that `docker compose
  up -d` no longer creates missing objects again, that an earlier version is refused, and gives the repair command and
  `--remove-orphans`;
- corrected, because they are not released in a stable version yet:
    - `changelog/+bootstrap-record.added.md`, which says that the Sync API exits when the record is missing;
    - `changelog/+upgrade-steps.changed.md` and `changelog/+compose-store-credentials-ca.added.md`, which name the
      container;
    - `changelog/+prefect-access-boundary.security.md`, line 3, which names "the bootstrap job" of the Compose deployment.

## Gate before the merge

There is one gate, after part 3, with an image of the last commit.

1. **Duration of the setup**, which is not known with the real image:
    - one first install: the root Compose file on empty volumes, with `docker compose up -d --wait`;
    - one upgrade: a deployment of the released image 3.0.0a8 with 10 sync configurations and one stored schedule for
      each, then this version.

   For each, read the time of each step line from `docker compose logs --timestamps sync-api`, and the time for which the
   lock was held. Compare each step with the limit of its calls
   ([research R5](research.md#r5-the-time-limits-of-the-start)). The durations are information, and no value of them
   stops the merge by itself.
2. **The success criteria**: the whole Compose suite once, with 10 runs for SC-001 and 20 runs for SC-003
   ([quickstart.md](quickstart.md)).
3. **The other checks**: the PostgreSQL tests, the image tests, format, lint, and the build of the documentation.

The results are written to `dev/specs/041-remove-sync-bootstrap/measurements/`.

## Pull request

One pull request holds the three parts. The constitution asks for the documentation in the same change as the behavior
that a user can notice.

A reviewer can still ask for a split. The place for it is after part 1, because `sync-bootstrap` and the Sync API can exist
together: in the root and the development Compose file, both services have the same value for each of the seven settings
that are inputs of the hash (checked with `docker compose config`), so the setup runs once. The first pull request then also
needs the passages of part 3 that part 1 makes incorrect, and a changelog fragment of its own.

## How the plan limits conflicts with the branch `040-prometheus-metrics`

- `serve.py`: the branch changes `build_service`, adds a line to `build_process_service`, and extends the tuple of
  errors in `main()`. This plan does not touch `build_service`. It changes the signature of
  `build_process_service`, and adds a separate `except` clause instead of extending the tuple. A small conflict in
  these two functions is still likely.
- `app.py`: the branch changes `create_app`, from line 638 on. This plan changes `_lifespan`, lines 576 to 617.
- `store.py`: the branch adds code at other places than the bootstrap record functions. The new functions
  are placed next to `read_bootstrap_record`.
- Compose files: the branch adds one variable to the environment of `sync-api`. This plan changes `depends_on`
  only.
- `dev/adr/README.md`, `health.mdx` and `service-settings.mdx` are edited by both. The branch that merges second
  resolves these.

## Tests for each requirement

Tiers: **unit** runs offline; **PostgreSQL** runs in the pull request checks with
`invoke tests.tests-product-store-postgresql`; **image** and **Compose** need a built image, and the Compose suite
runs in the nightly workflow. New files are marked "new".

| Requirement | Test file | Tier |
|---|---|---|
| FR-001, FR-017 | `tests/compose/test_compose_contract.py`, `tests/dev_stack/test_profiles.py` | Unit |
| FR-002, FR-004, FR-005, FR-018; a later version on the second read | `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-003: same hash in another process and with another dictionary order; one change of each field; no credential | `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-006 | `tests/service/test_serve.py`: the setup ends before `uvicorn.run` is called | Unit |
| FR-007, FR-009: two setups together, the command together with the Sync API, a lost session, a wait that ends | `tests/product_store/test_setup_lock.py` (new) | PostgreSQL |
| FR-008: the limits of the PostgreSQL connections, of the statements, of the lock and of the object store session; the lock wait is shorter than the statement limit | `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-008: a work pool step and a deployment step that do not end are ended at their limit, with their family and a line that names the step; a request for the scheduled runs that does not end is logged, and the setup continues | `tests/service/test_compose_bootstrap.py`, `tests/service/test_schedule_bootstrap.py` | Unit |
| FR-008: a statement that is blocked ends at its limit | `tests/product_store/test_setup_lock.py` (new) | PostgreSQL |
| FR-009: a setup that is longer than the wait; the waiting process serves when the record matches, and ends with `setup-lock-not-held` when it does not | `tests/product_store/test_setup_lock.py` (new) | PostgreSQL |
| FR-010, FR-014: the application serves while a match does not end, also when the match blocks in a Prefect call | `tests/service/test_schedule_prefect.py` | Unit |
| FR-011: each failure family; no credential or provider text in a line, for each step | `tests/service/test_compose_bootstrap.py` (its canary tests), `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-011: a failure of the product schema step sends no apply; each step logs its line when it ends | `tests/service/test_compose_bootstrap.py` | Unit |
| FR-012 | `tests/product_store/test_bootstrap_record.py` | Unit and PostgreSQL |
| FR-013: a database made by the schema of 3.0.0a8 | `tests/product_store/test_bootstrap_record.py` | PostgreSQL |
| FR-014: the request directly after the apply, also when it fails | `tests/service/test_schedule_bootstrap.py` | Unit |
| FR-014: the match is repeated after a failed read, a failed stop step and an unexpected error, and ends at the first success; the log level; the missing deployment | `tests/service/test_schedule_prefect.py` | Unit |
| FR-015: the match runs after the lock was released; exit status 1 with a written record | `tests/service/test_schedule_bootstrap.py` | Unit |
| FR-015: two matches of missing schedules at the same moment; the command succeeds and each schedule exists once | `tests/service/test_schedule_bootstrap.py`, with a task manager that refuses the second create of a slug | Unit |
| FR-015, User Story 4, scenarios 1 and 2 | `tests/compose/test_bootstrap_idempotence.py` | Compose |
| User Story 4, scenarios 3 and 4: a later version in the record, the refusal, the command, the next start | `tests/compose/test_setup_in_compose.py` (new) | Compose |
| FR-016 | `tests/service/test_start_check.py`, `tests/compose/test_compose_contract.py` | Unit |
| FR-019 | `tests/dev_stack/test_deps_mode.py`, `tests/dev_stack/test_dev_tasks.py` | Unit |
| FR-020 | `tests/compose/test_documentation.py`: the documented repair command, and no page that names the container except the release notes and the removal of the leftover container | Unit |
| User Story 3, scenario 1: another bucket at the same version | `tests/compose/test_setup_in_compose.py` (new) | Compose |
| FR-010, SC-001 | `tests/compose/test_lifecycle.py` | Compose, 10 runs |
| SC-002, SC-006 | `tests/compose/test_setup_in_compose.py` (new) | Compose |
| SC-003 | `tests/compose/test_setup_in_compose.py` (new) | Compose, 20 runs |
| FR-010, SC-004, SC-005 | `tests/compose/test_external_store.py`, which already runs a store with another host name | Compose |

- **SC-003 runs on the real stack**, because the race was measured only with a Prefect server on SQLite. The host
  port of `sync-api` is fixed, so `--scale` cannot start two. The test starts two containers with
  `docker compose run --detach --no-deps sync-api`, waits until both are healthy, and counts the
  `bootstrap recorded for` lines. A container made by `run` keeps the health check of its service; this was
  checked with an `alpine` service.
- **SC-004**: the test stops one of the three services at a time, runs a one-off container of `sync-api`, and reads its
  exit status and its log. It then starts the service and starts `sync-api`.
- **SC-006**: before the test starts the new version, it deletes five of the ten schedules in Prefect, but not the one that
  is due. An apply keeps the schedules ([research R7](research.md#r7-scheduled-runs-after-an-apply)), so without the
  deletion the test would pass without a schedule match. It then polls the Prefect schedules for at most 30 s after
  `sync-api` is healthy. A start that falls due in the few seconds after the apply can still be missed, so the test starts
  the upgrade early in a minute.
- **The throw-away container of the Compose tests** becomes `sync-api`
  ([research R13](research.md#r13-the-throw-away-container-of-the-compose-tests)).
- [quickstart.md](quickstart.md) says how the 10 and 20 runs are repeated.

## Decisions for the product owner

- **D-2 of the specification**: the Sync API does not wait inside its process for PostgreSQL, Prefect or the object store.
  The idea brief decided the opposite, and the critique led to the change. The effect: when a service answers late,
  `docker compose up -d --wait` can return 1, and the operator runs it again.
- **D-3 of the specification**: the refusal of a later version, which the product owner may overrule.

The product owner should also know the list ["What changes for operators"](spec.md#what-changes-for-operators), above all
that `docker compose up -d` no longer creates missing objects again, and that a setup that keeps failing repeats its
writes at each restart.

## What is not known

- The duration of the whole setup with the real image, and of the requests to an object store that answers. The other steps
  were measured one by one, and the gate measures the whole.
- The duration of the apply with more than 200 schedules, and of the schema step on a large product database
  ([research R5](research.md#r5-the-time-limits-of-the-start)).
- Whether the probes of the Helm chart allow the 170 s of the Compose health check. The port checks it.
- How Compose reports a failed start with Docker on Linux.

## Complexity tracking

| Addition | Why it is needed | Simpler alternative, and why it is rejected |
|---|---|---|
| A second one-row table | FR-012 and FR-013 | A column in `bootstrap_record`: the start check of the store would refuse a 3.0.0a8 database |
| A background task that repeats the schedule match | FR-014: a match that failed at the start is repaired only by the next change or restart today | One attempt in the background: a Sync API that started while Prefect was down would keep schedules that Prefect does not hold |
| The error class `DeploymentMissingError` | It tells a missing deployment from a Prefect that does not answer | The class name of the Prefect error: a schedule that no longer exists has the same one |
