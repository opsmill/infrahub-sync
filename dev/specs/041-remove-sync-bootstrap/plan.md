# Implementation plan: The Sync API sets up its own deployment, without the `sync-bootstrap` container

**Branch**: `041-remove-sync-bootstrap` | **Date**: 2026-12-29 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/041-remove-sync-bootstrap/spec.md`

## Summary

An operator who installs or upgrades Infrahub Sync with Docker Compose no longer runs the one-off container
`sync-bootstrap`. The Sync API runs the setup itself when its bootstrap record or its setup hash does not match,
and runs none on an ordinary restart.

- **Place**: `serve.main()` passes a start check that runs the setup. `build_app` calls the start check before it opens
  the product database. The settings that `create_app` validates today are validated earlier, so a refused setting stops
  the process before the setup writes. Three refusals that need the product database still come after it (FR-011).
- **One setup at a time**: one PostgreSQL session reads the record, holds a session-level advisory lock during
  the setup, reads the record a second time, and writes the record and the hash. A process that lost the session
  cannot write the record.
- **Time**: a process holds the lock for at most 30 s, and another process waits 35 s for it. The longest start is
  105 s, and the Compose health check allows 170 s.
- **Errors**: the Sync API does not wait for a service that does not answer. The start ends with the failure family of
  the service, and the next start completes the setup.
- **Schedules**: the Sync API matches the Prefect schedules in the background after its start, and repeats the match
  until it succeeds.
- **Repair**: `python -m infrahub_sync.service.bootstrap` stays. It always runs the setup in the same code, and then the
  schedule match. `docker compose up -d` no longer creates missing objects again.

The work is divided into two pull requests. The first changes the Sync API while `sync-bootstrap` still exists.
The second removes `sync-bootstrap` from the Compose files, the development tasks, the tests and the
documentation.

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

**Constraints**: the whole start ends within 170 s (FR-010); the lock is held for less time than another process
waits for it (FR-008); the timeouts of the clients that serve runs do not change; the vendored
`opsmill_prefect_extras` does not change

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

- `service/bootstrap.py`: the setup hash, the lock session, the deadlines and their timer, `ensure_setup` for the
  Sync API, and `main()` on the same path, followed by the schedule match with a second attempt. The module text
  says today that a long-running service does none of this, and changes.
- `service/serve.py`: `build_process_service(*, start_check=check_bootstrap_record)`, which also calls
  `validate_settings()` and `process_adapter_settings()`, and raises their errors as `ServiceSettingsError`. `main()`
  passes `ensure_setup`, and handles `BootstrapError` and `ServiceSettingsError`.
- `service/start_check.py`: a function that logs the refusal of a later version. `check_bootstrap_record` does not
  change.
- `service/app.py`: `_lifespan` starts the task that repeats the start step of the schedules, and does not wait for it.
- `service/schedules.py`: `ScheduleService.start()` returns the failure of its attempt, or nothing, and logs a repeated
  failure at debug level. `match_prefect_schedules` does not change.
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
2. **The timer ends the process.** `os._exit(1)` is the only mechanism found that stops a blocked name resolution, and
   it also limits the Prefect client ([research R4](research.md#r4-a-timer-ends-the-process-because-no-client-limits-name-resolution-or-a-slow-server)).
   Each phase stops its timer when it ends. A timer that keeps running would end a healthy Sync API after 20 to 40 s, so
   a unit test shows that none runs when the setup function returns. Unit tests replace the function that ends the
   process, and one test starts a real process.
3. **The setup uses its own clients.** A separate S3 client, and a product store connection with a connect and a
   statement time limit, given to `service_product_projection(database_connect=...)`. After the setup,
   `build_app` builds its own clients as today.
4. **The work pool `default`.** The comparison uses the work pool of the Sync API, whose default is `default`. The
   setup itself needs the variable to be set (FR-018).
5. **The hash agrees between services.** In the root and the development Compose file, `sync-bootstrap` and
   `sync-api` have the same value for each of the seven settings that are inputs of the hash, checked with
   `docker compose config`. While both exist, the setup therefore runs once.
6. **Order without dependencies.** `dev.restart` calls `up --force-recreate --no-deps` with the services by name.
   Compose still waits for `sync-api` to be healthy before it starts `sync-worker`; this was checked with two
   `alpine` services.
7. **Tests that rely on a match before the first request.** The start step of the schedules is complete today when the
   application accepts its first request. The tests that start the application with `with api.client:` and then read
   the Prefect schedules have to wait for the background task.

## Order of the work

The tree works after each phase.

### Phase 1: the Sync API runs the setup, and `sync-bootstrap` still exists

1. Product store: table, functions, and their tests on SQLite and PostgreSQL. The method
   `write_bootstrap_record` of the projection is removed, so these tests change too:
   `tests/product_store/test_bootstrap_record.py`, `tests/product_store/test_contract.py` (its list of exported
   names), `tests/service/test_start_check.py`, `tests/service/test_bootstrap_adapters.py` and
   `tests/service/test_compose_bootstrap.py`.
2. `orchestration.py`, `schedules.py` and `app.py`: the schedule match in the background.
3. `bootstrap.py`: hash, deadlines, lock session; `main()` moves to the new path, and matches the schedules after the
   setup.
4. `serve.py`: the settings that are validated earlier, and `main()` runs the setup. The fixture of
   `tests/image/conftest.py` writes the hash too; with the record alone, the container would start a setup and fail,
   because this suite runs no Prefect server.
5. One Compose test of the new path: it deletes the row of the hash and restarts `sync-api`. The Sync API then runs
   the setup itself, with real services. The Compose suite runs only in the nightly workflow, on merged commits, so
   the author runs this test before the merge.
6. ADR 0077, and the amendments of ADR 45 and ADR 51.
7. Pages that would be incorrect after this phase. Each sentence stays correct for the worker, unless the list says
   otherwise. The line numbers are those of commit `55cb27102`:
    - `docs/docs/deploy/install/install.mdx`:
        - line 105, "The last step of `sync-bootstrap` records": the record is no longer the last step, and `sync-api`
          no longer always stops when the record is missing or names another version;
        - lines 197 to 200, "During a first install, the Sync API and the worker exit": a Sync API pod now runs the
          setup when the record is missing;
        - lines 306 to 308, "Its last step writes the bootstrap record": the schedule match now follows the record;
        - lines 309 to 316, "The Sync API and the worker read the bootstrap record", and "A restart does not run the
          bootstrap";
        - lines 318 to 332, the example of a refused start, which a Sync API now logs only for a later version, and the
          paragraph on the settings that the record does not cover, which the setup hash now covers;
    - `docs/docs/deploy/maintain/upgrade.mdx`:
        - lines 49 to 52, "The start-up job writes nothing": the check for an earlier build now comes before every write
          ([research R6](research.md#r6-the-failure-family-of-each-error)), so the bucket, the work pool and the
          deployment did not change;
        - lines 54 to 58, "The databases of every 3.0 alpha release": a database of 3.0.0a8 is accepted (FR-013). This
          sentence is already incorrect today;
        - lines 154 and 155, "A Sync API or worker that reads a bootstrap record of another version stops";
        - lines 177 to 182, "On an upgrade to another Sync version, the new Sync API pod refuses to start", and the point
          after it on another setting that changes;
    - `docs/docs/deploy/troubleshoot.mdx`:
        - line 92, `refusing to start:`: the same for `sync-api`, and not for `sync-worker`;
        - the table of failure families: `setup-lock-not-held`, the time limits, and `schedules-not-matched`, which now
          means that the record is written;
        - lines 125 to 129, "A Sync API pod or a worker pod that the start check refuses";
    - `docs/docs/deploy/install/container-image.mdx`, line 88: "The Sync API and the worker refuse to start until it has
      run for their version";
    - `docs/docs/introduction/architecture.mdx`, line 33: the record is no longer written last, and "The Sync API and the
      worker stop at start";
    - `docs/docs/deploy/install/adapters.mdx`, line 463, "Infrahub Sync refuses to start on a product database that an
      alpha release of 3.0 created": the same correction as lines 54 to 58 of the upgrade page;
    - `dev/knowledge/service-from-source.md`, lines 54 to 60 and 72 to 73, and `dev/knowledge/sync-architecture.md`,
      lines 154 to 163 and 225 to 226, which describe the same start and the same schedule match to developers.
8. The measurement of the setup with the real image (next section).

After this phase, `sync-bootstrap` writes the record and the hash in a Compose deployment, and the Sync API finds
that both match.

### Phase 2: the Compose files, the development tasks and their tests

1. The three Compose files. `sync-worker` waits for `sync-api` to be healthy.
2. `tasks/dev.py`, `infrahub_sync/testcontainers/helpers.py`, `trust_store.py`.
3. The tests that name the service: `tests/compose/` (`conftest.py`, `lifecycle.py`, `test_compose_contract.py`,
   `test_credential_leaks.py`, `test_external_store.py`, `test_lifecycle.py`, `test_managed_run.py`) and
   `tests/dev_stack/` (`test_deps_mode.py`, `test_dev_tasks.py`, `test_profiles.py`).
4. The new Compose tests.

### Phase 3: documentation

1. Operator pages under `docs/docs/`: `deploy/install/` (`configure`, `container-image`, `install`, `overview`, `private-ca`),
   `deploy/maintain/upgrade`, `deploy/observe/` (`health`, `logs`), `deploy/troubleshoot`, `development-stack`,
   `introduction/architecture`, `reference/service-settings`. The release notes of 3.0.0a8 describe that release
   and do not change.
2. Developer pages: `dev/knowledge/` (`orchestration-prefect.md`, `repository-tour.md`,
   `service-from-source.md`, `sync-architecture.md`) and `dev/guidelines/secret-redaction.md`.
3. The amendments of ADR 26, ADR 28 and ADR 29.
4. The changelog fragments.

## Measurement before the merge of pull request 1

The duration of the whole setup with the real image is not known. The setup must stay below its limit of 30 s, so it is
measured through the `sync-bootstrap` container, which still exists after phase 1:

- build the image of the branch, and start the root Compose file on empty volumes, 5 times;
- read the time for which the lock was held from the log of `sync-bootstrap`;
- repeat it with `docker compose run --rm --no-deps sync-bootstrap` on the running deployment, 5 times, and with 200
  stored schedules once;
- write the results to `dev/specs/041-remove-sync-bootstrap/measurements/`.

When the longest duration is above 10 s, the limits are changed before the merge. The start has a margin of 65 s for
this ([research R5](research.md#r5-the-time-limits-of-the-start)).

## Pull requests

**Recommendation**: two pull requests, cut after phase 1.

- **Pull request 1** holds phase 1. It changes the start of the Sync API, the lock and the database, which is the part
  with the most risk. In Compose, the operator still runs the same containers, and `docker compose up -d` still runs
  the bootstrap again. They can notice these differences:
    - `sync-bootstrap` has time limits, can report `setup-lock-not-held`, and has written the record when it reports
      `schedules-not-matched`;
    - the Sync API repeats a schedule match that failed;
    - the Sync API can be healthy before Prefect holds every schedule;
    - a schedule whose owner is disabled or deleted is stopped shortly after the Sync API serves, and no longer before
      its first request;
    - `sync-api` logs `refused: product-store-unavailable` instead of `refusing to start:` when PostgreSQL does not
      answer;
    - a refused setting of adapter files or of automatic resume gives a message instead of a traceback.
- **Pull request 2** holds phases 2 and 3. The two stay together, because the constitution asks for the
  documentation in the same change as the behavior that a user can notice.

One pull request would mix a review of concurrency with changes in about 35 files that name the service.

**Changelog fragments** ([AGENTS.md](../../../AGENTS.md), no issue number):

- Pull request 1: `changelog/+sync-api-setup.added.md`. It also corrects `changelog/+bootstrap-record.added.md`, which
  is not released in a stable version yet and says that the Sync API exits when the record is missing.
- Pull request 2: `changelog/+remove-sync-bootstrap.removed.md`. It also corrects two fragments that are not
  released in a stable version yet and name the container: `changelog/+upgrade-steps.changed.md` and
  `changelog/+compose-store-credentials-ca.added.md`.

**Decision record**:
`dev/adr/0077-the-sync-api-sets-up-its-own-deployment-when-it-starts.md`, with the title "The Sync API sets up its
own deployment when it starts". The number 0076 is used by the local branch `040-prometheus-metrics`.

## How the plan limits conflicts with the branch `040-prometheus-metrics`

- `serve.py`: the branch changes `build_service`, adds a line to `build_process_service`, and extends the tuple of
  errors in `main()`. This plan does not touch `build_service`. It changes the signature of
  `build_process_service`, and adds separate `except` clauses instead of extending the tuple. A small conflict in these two functions is still likely.
- `app.py`: the branch changes `create_app`, from line 638 on. This plan changes `_lifespan`, lines 576 to 617.
- `store.py`: the branch adds code at other places than the bootstrap record functions. The new functions
  are placed next to `read_bootstrap_record`.
- Compose files: the branch adds one variable to the environment of `sync-api`. This plan changes `depends_on`
  only.
- `dev/adr/README.md`, `health.mdx`, `service-settings.mdx` and `tests/service/test_serve_required_settings.py` are edited
  by both. The branch that merges second resolves these.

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
| FR-008: the second read of the record is delayed, and the process still ends within the limit that started with the lock | `tests/product_store/test_setup_lock.py` (new) | PostgreSQL |
| FR-008: a real process reaches its limit; its last lines and exit status are read, and another session gets the lock | `tests/product_store/test_setup_lock.py` (new) | PostgreSQL |
| FR-010: the sum of the constants is below 170 s, and the setup limit is below the lock wait | `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-008, FR-010: no timer runs when the setup function returns, for a match on the first read, a match after the lock, a match after a wait that ended, and a completed setup | `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-010, FR-014: the application serves while a match does not end, also when the match blocks in a Prefect call | `tests/service/test_schedule_prefect.py` | Unit |
| FR-011: each failure family; no credential or provider text in a line, for each step and each limit | `tests/service/test_compose_bootstrap.py` (its canary tests), `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-011: a refused setting of automatic resume or of adapter files ends the start before the setup | `tests/service/test_serve_required_settings.py` | Unit |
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
| SC-001 | `tests/compose/test_lifecycle.py` | Compose, 10 runs |
| The setup by the Sync API with real services (pull request 1): the row of the hash is deleted, and `sync-api` is restarted | `tests/compose/test_setup_in_compose.py` (new) | Compose |
| SC-002, SC-006 | `tests/compose/test_setup_in_compose.py` (new) | Compose |
| SC-003 | `tests/compose/test_setup_in_compose.py` (new) | Compose, 20 runs |
| SC-004, SC-005 | `tests/compose/test_external_store.py`, which already runs a store with another host name | Compose |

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

## Decision for the product owner

**D-3 of the specification**: the refusal of a later version, which the specification already marks as a decision that
the product owner may overrule. The product owner should also know the list
["What changes for operators"](spec.md#what-changes-for-operators), above all that `docker compose up -d` no longer
creates missing objects again.

## What is not known

- The duration of the whole setup with the real image. The steps were measured one by one, and pull request 1 measures
  the whole.
- The duration of the schema step on a large product database
  ([research R5](research.md#r5-the-time-limits-of-the-start)).
- Whether the probes of the Helm chart allow a start of 105 s. The port checks it.
- How Compose reports a failed start with Docker on Linux.

## Complexity tracking

| Addition | Why it is needed | Simpler alternative, and why it is rejected |
|---|---|---|
| A timer that ends the process | No client limits name resolution, and the lock must be held for less time than another process waits | Client time limits only: a resolver that does not answer blocked each call for 10 to 20 s |
| A second one-row table | FR-012 and FR-013 | A column in `bootstrap_record`: the start check of the store would refuse a 3.0.0a8 database |
| A background task that repeats the schedule match | FR-014: a match that failed at the start is repaired only by the next change or restart today | One attempt in the background: a Sync API that started while Prefect was down would keep schedules that Prefect does not hold |
| Two error classes, `ServiceSettingsError` and `DeploymentMissingError` | The first lets `main()` report a refused setting without catching every `ValueError`; the second tells a missing deployment from a Prefect that does not answer | The class name of the Prefect error: a schedule that no longer exists has the same one |
