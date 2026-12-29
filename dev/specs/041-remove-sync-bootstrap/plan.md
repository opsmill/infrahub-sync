# Implementation plan: The Sync API sets up its own deployment, without the `sync-bootstrap` container

**Branch**: `041-remove-sync-bootstrap` | **Date**: 2026-12-29 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/041-remove-sync-bootstrap/spec.md`

## Summary

An operator who installs or upgrades Infrahub Sync with Docker Compose no longer runs the one-off container
`sync-bootstrap`. The Sync API runs the setup itself when its bootstrap record or its setup hash does not match,
and runs none on an ordinary restart.

- **Place**: `serve.main()` passes a start check that runs the setup. `build_app` already calls the start check
  after it validated every setting and before it opens the product database.
- **One setup at a time**: one PostgreSQL session holds a session-level advisory lock during the setup, reads
  the record a second time, and writes the record and the hash. A process that lost the session cannot write the record.
- **Time**: the waits end after 60 s, the lock phase after 40 s, the setup after 30 s. The longest start is
  155 s, and the Compose health check allows 170 s.
- **Errors**: the start waits only for errors that a wait can correct, and only before it takes the lock.
- **Repair**: `python -m infrahub_sync.service.bootstrap` stays, uses the same code, and always runs the setup.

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

**Scale/Scope**: several Sync API processes that start together; about 40 missing Prefect schedules in one setup
([research R5](research.md#r5-the-time-limit-of-each-call-and-of-each-phase))

No item needs clarification.

## Constitution check

Checked against [constitution](../../constitution.md) 4.2.0, before the research and again after the design.

- **I. Read-only and dry-run by default**: not affected. The setup writes the service's own database, bucket and
  Prefect objects, never a destination.
- **II. Sync idempotency and safety**: met. Each step can be repeated, a lock orders the processes, and the
  record is written last.
- **III. Adapter symmetry**: not affected.
- **IV. Type safety and explicit contracts**: met. The two contracts give the sequence and the error table. Broad
  `except` clauses exist in `bootstrap.py` today, to keep provider text out of the log; the changed code adds
  a class or a status where the error table needs one.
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
│   ├── start-sequence.md       # Order, limits, error table
│   └── bootstrap-command.md
└── quickstart.md               # Acceptance guide
```

`tasks.md` is not part of this plan.

### Source code

In `infrahub_sync/`:

- `service/bootstrap.py`: the setup hash, the waits, the lock session, the deadlines, `ensure_setup` for the Sync
  API, and `main()` on the same path. The module text says today that a long-running service does none of this,
  and changes.
- `service/serve.py`: `build_process_service(*, start_check=check_bootstrap_record)`. `main()` passes
  `ensure_setup` and handles `BootstrapError`.
- `service/start_check.py`: a function that logs the refusal of a later version. `check_bootstrap_record` does not
  change.
- `service/schedules.py`: the keyword `create_runs` of `match_prefect_schedules`.
- `service/app.py`: `_lifespan` waits for the schedule match for at most 10 s, and the match then continues
  ([research R8](research.md#r8-the-schedule-match-of-an-ordinary-start-no-longer-delays-the-start)).
- `service/deploy.py`: its coroutine becomes a public function, so that the setup can run it with a time limit.
  `main()` stays.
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
   validated after the record was read. When PostgreSQL does not answer, a wrong setup setting is reported after
   that wait.
2. **The timer ends the process.** `os._exit(1)` is the only mechanism found that stops a blocked name resolution
   ([research R4](research.md#r4-no-client-setting-limits-name-resolution-so-a-timer-ends-the-process)). The
   timer is stopped at the end of each phase, and tests replace the function that ends the process.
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

## Order of the work

The tree works after each phase.

### Phase 1: the Sync API runs the setup, and `sync-bootstrap` still exists

1. Product store: table, functions, and their tests on SQLite and PostgreSQL. The method
   `write_bootstrap_record` of the projection is removed, so these tests change too:
   `tests/product_store/test_bootstrap_record.py`, `tests/product_store/test_contract.py` (its list of exported
   names), `tests/service/test_start_check.py`, `tests/service/test_bootstrap_adapters.py` and
   `tests/service/test_compose_bootstrap.py`.
2. `bootstrap.py`: hash, error table, waits, deadlines, lock session; `main()` moves to the new path.
3. `schedules.py`, `app.py`, `deploy.py`.
4. `serve.py`: `main()` runs the setup. The fixture of `tests/image/conftest.py` writes the hash too; with the
   record alone, the container would start a setup and wait for a Prefect server that this suite does not run.
5. ADR 0077, and the amendments of ADR 45 and ADR 51.
6. The operator page `docs/docs/deploy/troubleshoot.mdx`: the family `setup-lock-not-held`, and the time limits.
   `python -m infrahub_sync.service.bootstrap`, which `sync-bootstrap` runs, already has them after this phase.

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

1. Operator pages under `docs/docs/`: `deploy/install/` (`configure`, `install`, `overview`, `private-ca`),
   `deploy/maintain/upgrade`, `deploy/observe/` (`health`, `logs`), `deploy/troubleshoot`, `development-stack`,
   `introduction/architecture`, `reference/service-settings`. The release notes of 3.0.0a8 describe that release
   and do not change.
2. Developer pages: `dev/knowledge/` (`orchestration-prefect.md`, `repository-tour.md`,
   `service-from-source.md`, `sync-architecture.md`) and `dev/guidelines/secret-redaction.md`.
3. The amendments of ADR 26, ADR 28 and ADR 29.
4. The changelog fragments.

## Pull requests

**Recommendation**: two pull requests, cut after phase 1.

- **Pull request 1** holds phase 1. It changes the start of the Sync API, the lock and the database, which is the
  part with the most risk. In Compose, the operator still runs the same containers. What they can notice is that
  `sync-bootstrap` now waits for the services, has time limits, and can report `setup-lock-not-held`.
- **Pull request 2** holds phases 2 and 3. The two stay together, because the constitution asks for the
  documentation in the same change as the behavior that a user can notice.

One pull request would mix a review of concurrency with changes in about 35 files that name the service.

**Changelog fragments** ([AGENTS.md](../../../AGENTS.md), no issue number):

- Pull request 1: `changelog/+sync-api-setup.added.md`.
- Pull request 2: `changelog/+remove-sync-bootstrap.removed.md`. It also corrects two fragments that are not
  released in a stable version yet and name the container: `changelog/+upgrade-steps.changed.md` and
  `changelog/+compose-store-credentials-ca.added.md`.

**Decision record**:
`dev/adr/0077-the-sync-api-sets-up-its-own-deployment-when-it-starts.md`, with the title "The Sync API sets up its
own deployment when it starts". The number 0076 is used by the local branch `040-prometheus-metrics`.

## How the plan limits conflicts with the branch `040-prometheus-metrics`

- `serve.py`: the branch changes `build_service`, adds a line to `build_process_service`, and extends the tuple of
  errors in `main()`. This plan does not touch `build_service`. It changes the signature of
  `build_process_service`, and adds a separate `except BootstrapError` clause instead of extending the tuple. A
  small conflict in these two functions is still likely.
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
| FR-002, FR-004, FR-005, FR-018 | `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-003: same hash in another process and with another dictionary order; one change of each field; no credential | `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-006 | `tests/service/test_serve.py`: the setup ends before `uvicorn.run` is called | Unit |
| FR-007, FR-009: two setups together, a lost session, a wait that ends | `tests/product_store/test_setup_lock.py` (new) | PostgreSQL |
| FR-008, FR-010: the sum of the constants is below 170 s, and the hold is below the lock wait; a timer that expires in each phase | `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-010: a schedule match that does not end does not hold the start | `tests/service/test_schedule_bootstrap.py` | Unit |
| FR-011: each row of the error table | `tests/service/test_compose_bootstrap.py`, `tests/service/test_setup_at_start.py` (new) | Unit |
| FR-012 | `tests/product_store/test_bootstrap_record.py` | Unit and PostgreSQL |
| FR-013: a database made by the schema of 3.0.0a8 | `tests/product_store/test_bootstrap_record.py` | PostgreSQL |
| FR-014 | `tests/service/test_schedule_prefect.py`, `tests/service/test_schedule_bootstrap.py` | Unit |
| FR-015 | `tests/service/test_compose_bootstrap.py`, `tests/compose/test_bootstrap_idempotence.py` | Unit, Compose |
| FR-016 | `tests/service/test_start_check.py`, `tests/compose/test_compose_contract.py` | Unit |
| FR-019 | `tests/dev_stack/test_deps_mode.py`, `tests/dev_stack/test_dev_tasks.py` | Unit |
| FR-020 | `tests/compose/test_documentation.py`: the documented repair command, and no page that names the container except the release notes and the removal of the leftover container | Unit |
| SC-001 | `tests/compose/test_lifecycle.py` | Compose, 10 runs |
| SC-002, SC-006 | `tests/compose/test_setup_in_compose.py` (new) | Compose |
| SC-003 | `tests/compose/test_setup_in_compose.py` (new) | Compose, 20 runs |
| SC-004, SC-005 | `tests/compose/test_external_store.py`, which already runs a store with another host name | Compose |

- **SC-003 runs on the real stack**, because the race was measured only with a Prefect server on SQLite. The host
  port of `sync-api` is fixed, so `--scale` cannot start two. The test starts two containers with
  `docker compose run --detach --no-deps sync-api`, waits until both are healthy, and counts the
  `bootstrap recorded for` lines. A container made by `run` keeps the health check of its service; this was
  checked with an `alpine` service.
- **SC-006**: a start that falls due in the few seconds after the apply can still be missed, so the test starts
  the upgrade early in a minute.
- **The throw-away container of the Compose tests** becomes `sync-api`
  ([research R13](research.md#r13-the-throw-away-container-of-the-compose-tests)).
- [quickstart.md](quickstart.md) says how the 10 and 20 runs are repeated.

## Decisions for the product owner

1. **A deployment that lost its Prefect database and has more than about 40 stored schedules.** One setup creates
   a Prefect schedule in 0.66 s, and has 30 s. Above that number, the Sync API creates the others over several
   restarts, and `docker compose up -d --wait` can fail in between. Today the bootstrap job has no time limit and
   creates them all. The plan accepts this. The alternative is to let the start serve before all schedules exist,
   which changes the rule that the setup completes first.
2. **D-3 of the specification**: the refusal of a later version, which the specification already marks as a
   decision that the product owner may overrule.

## What is not known

- Whether the probes of the Helm chart allow a start of 155 s. The port checks it.
- The duration of the whole setup with the real image. The steps were measured one by one.
- Which status the bundled object store answers while it starts. In Compose, the Sync API starts after it is
  healthy.

## Complexity tracking

| Addition | Why it is needed | Simpler alternative, and why it is rejected |
|---|---|---|
| A timer that ends the process | No client limits name resolution, and the lock must be held for less time than another process waits | Client time limits only: a resolver that does not answer blocked each call for 10 to 20 s |
| A second one-row table | FR-012 and FR-013 | A column in `bootstrap_record`: the start check of the store would refuse a 3.0.0a8 database |
