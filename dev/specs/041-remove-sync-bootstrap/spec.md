# Feature Specification: The Sync API sets up its own deployment, without the `sync-bootstrap` container

**Feature Branch**: `041-remove-sync-bootstrap`

**Created**: 2026-12-29

**Status**: Draft

**Based on**: `feature/v3-develop`

**Input**: "The Sync API sets up its own deployment, without the `sync-bootstrap` container."

Sources:

- Pull request [#208](https://github.com/opsmill/infrahub-sync/pull/208), which added
  `infrahub_sync/service/bootstrap.py`, and the reasons written in that file.
- The root [`docker-compose.yml`](../../../docker-compose.yml): the supported deployment on one host.
- [Spec 018](../018-helm-chart-kubernetes/spec.md) and the records
  [ADR 26](../../adr/0026-the-compose-deployment-takes-an-external-store-credentials-and-ca-from-env.md),
  [ADR 28](../../adr/0028-the-bundled-object-store-runs-from-the-silo-image.md),
  [ADR 29](../../adr/0029-the-development-stack-is-one-compose-file-with-profiles.md),
  [ADR 45](../../adr/0045-the-kubernetes-deployment-orders-its-start-with-a-hashed-job-and-a-bootstrap-record.md),
  [ADR 51](../../adr/0051-a-schedule-is-a-prefect-schedule-and-the-worker-admits-each-start.md),
  [ADR 60](../../adr/0060-a-configuration-uses-one-adapter-version.md) and
  [ADR 62](../../adr/0062-an-adapter-has-one-active-version-with-history-and-activation.md), which
  name the bootstrap.
- Pull request [opsmill/infrahub-helm#129](https://github.com/opsmill/infrahub-helm/pull/129), the
  Helm chart, in which a reviewer asked for the removal of the matching bootstrap Job.

## Summary

An operator who installs or upgrades Infrahub Sync 3.0 with Docker Compose runs a one-off container,
`sync-bootstrap` (`python -m infrahub_sync.service.bootstrap`), before the Sync API and the worker.
It was added for two reasons: a restart of the Sync API or of the worker must not repeat writes, and
the Sync API and the worker must not create the same objects at the same time.

The Sync API already does most of the setup when it starts: it creates the product schema under a
PostgreSQL lock, applies the `admin` and `worker` accounts, matches the Prefect schedules and
installs the listed adapters. Only these steps remain in the container alone:

- the object store checks and the creation of the bucket;
- the creation of the Prefect work pool;
- the application of the Prefect deployment;
- the write of the bootstrap record.

What is needed: the Sync API does these steps itself when it starts and the deployment needs them,
and does none of them on an ordinary restart. The operator then has one fewer container to run, to
wait for and to read logs from. A failure of the setup is reported by the Sync API, the service the
operator already watches.

The change is reviewed in this repository first. The Helm chart is changed afterwards, in its own
repository.

The [plan](plan.md) decides the time limit of each wait and of the lock, and the failure family of a start
that did not get the lock. The plan also lists two decisions for the product owner: what happens when more
than about 40 Prefect schedules are missing, and D-3 below.

## Terms used in this specification

- **Setup**: the steps that create or check what a deployment needs before it serves: the object
  store checks and the bucket, the Prefect work pool, the Prefect deployment, the product schema, the
  schedule match, and last the bootstrap record with the setup hash.
- **Bootstrap command**: `python -m infrahub_sync.service.bootstrap`, which runs the setup outside the
  Sync API.
- **Failure family**: the fixed name that the setup logs for a failure, for example
  `object-store-access-refused`. It contains no credential and no text of the system that failed.
- **Sync API**: in this specification, the process that the `sync-api` service of Compose runs, as in
  spec 018 and ADR 45. The operator documentation names the running process "Sync service"
  ([documentation vocabulary](../../guidelines/documentation-vocabulary.md)).

## Decisions made before this specification

These are not open.

- **D-1. The setup runs in `serve.main()`, before the application is built.** Compose and the Helm
  chart both start the Sync API there, with no running event loop, so the three `asyncio.run` calls of
  the bootstrap stay valid. `uvicorn --factory`, which `dev.api` uses, calls the factory inside a
  running loop and keeps the read-only start check.
- **D-2. The Sync API waits inside its process instead of exiting.** In an experiment with a stand-in
  image, `docker compose up -d --wait` failed in 5 of 10 runs when the Sync API exited twice before it
  recovered, and the worker stayed `Created`. The wait inside the process was measured in one run
  only, so SC-001 and SC-004 repeat it with the real image.
- **D-3. The Sync API refuses to start when the record names a later Sync version** (FR-005). The
  cost is described under Assumptions. The product owner may overrule this decision.
- **D-4. The change is reviewed in this repository first**, and ported to the Helm chart afterwards.

## Clarifications

### Session 2026-12-29

The answers below were taken from the decisions above and from the code, or were decided during the
planning of this specification.

- Q: Which services does a start wait for when the deployment is already set up? → A: PostgreSQL only,
  because the Sync API reads the bootstrap record and the setup hash there. It waits for Prefect and
  the object store only when it has to run the setup. Otherwise FR-004 and User Story 2 would not
  hold.
- Q: The endpoint names the bundled object store, `object-store`, and that name does not resolve. Does
  the start wait? → A: No. The start ends at once with `object-store-endpoint-not-set`, as today
  (`check_store_settings` in `infrahub_sync/service/bootstrap.py`). In Compose, the Sync API starts only
  after `object-store` is healthy or was left out (FR-017), so a name that does not resolve is a wrong
  setting. On Kubernetes, and with an object store outside the deployment, the endpoint has another host
  name. The Sync API waits when it cannot resolve that name or cannot reach that host.
- Q: PostgreSQL answers but refuses the sign-in, or the product database does not exist. Does the
  start end at once? → A: No. Another job creates the role and the database
  (`db-bootstrap` in Compose, the `ensure-databases` step of the chart), and PostgreSQL gives the same
  answer for a missing role and for a wrong password. The Sync API waits until the time limit, then
  reports `product-store-unavailable`. The cost: a wrong database password is reported at the end of
  the wait, not at once.
- Q: Does a changed credential run the setup again? → A: No. FR-003 excludes every credential from the
  hash. An operator who replaces an object store key and wants the store checked runs the bootstrap
  command.
- Q: Does the bootstrap command wait for PostgreSQL, Prefect and the object store too? → A: Yes. It uses
  the same waits, the same time limits and the same lock as the Sync API, in the same code.
- Q: Does the schedule match of a start that needs no setup take the lock? → A: No. It takes no lock, as
  today.
- Q: Which command repairs a Compose deployment? → A:
  `docker compose run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap`.
- Q: How long does a start wait for the lock, and what does it report when it does not get it? → A: At
  most 35 s, while another process holds the lock for at most 30 s. The failure family is
  `setup-lock-not-held`. [Research R5](research.md#r5-the-time-limit-of-each-call-and-of-each-phase) gives
  every time limit.
- Q: From which moment are the 15 seconds of SC-005 counted? → A: From the start of the Sync API
  process that runs the setup, with PostgreSQL, Prefect and the object store answering.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Install or upgrade Infrahub Sync with Docker Compose (Priority: P1)

An operator installs Infrahub Sync on one host, or moves an installation to a new release. They run
one command and wait for it to return. The Sync API sets up the deployment and becomes healthy, and
then the worker starts. When the setup fails, the operator reads the reason in the log of the Sync
API.

**Why this priority**: every operator of the Compose deployment does this. If it does not work, no
sync can run.

**Independent Test**: with the real Sync image, run `docker compose up -d --wait` on empty volumes.
The command returns 0, the Sync API is healthy, the worker runs, and `docker compose ps --all` lists
no `sync-bootstrap` container. Then, on empty volumes again, turn the bundled object store off and set
a wrong key for an object store outside the deployment: the command fails and the log of `sync-api`
names the failure family.

**Acceptance Scenarios**:

1. **Given** an empty deployment, or one set up by an earlier version, **When** the operator runs
   `docker compose up -d --wait`, **Then** the Sync API sets up the deployment and becomes healthy,
   the worker starts, the command returns 0, and no `sync-bootstrap` container exists.
2. **Given** a wrong object store key and a deployment that needs the setup, **When** the operator runs
   the same command, **Then** the command fails and `docker compose logs sync-api` names the failure
   family, without a credential.
3. **Given** a product database made by 3.0.0a8, **When** the operator starts the new version,
   **Then** the Sync API accepts the database and runs the setup.
4. **Given** stored schedules, one of which is due within the next minute, **When** the operator
   upgrades, **Then** every stored schedule has its Prefect schedule and the start that is due still
   has its flow run.
5. **Given** a product database of an earlier build that the new version cannot use, **When** the
   operator starts the new version, **Then** the start ends at once, and the log names
   `product-database-from-earlier-build`.
6. **Given** a Sync API that waits or runs the setup, **When** a client calls `/api/version`, **Then**
   it gets no HTTP answer until the bootstrap record matches.

---

### User Story 2 - Restart the Sync API while Prefect or the object store is down (Priority: P2)

A host restarts, or Docker restarts the Sync API, while Prefect or the object store is not available.
The operator still needs the web interface and the Sync API, to view what is wrong and to read past
syncs.

**Why this priority**: a restart must not depend on more services than today. The setup would
otherwise make each restart need Prefect and the object store.

**Independent Test**: on a deployment that is set up, stop `prefect-server` and `object-store`, then
restart `sync-api`. The Sync API becomes healthy, and its log contains no line of a setup step.

**Acceptance Scenarios**:

1. **Given** a deployment that is set up, **When** the Sync API restarts while Prefect or the object
   store is down, **Then** it starts as it does today and performs no setup.
2. **Given** a deployment that is set up and whose services all run, **When** the Sync API restarts,
   **Then** it performs no setup, and the bootstrap record and the setup hash do not change.
3. **Given** a deployment that is set up, **When** the worker restarts, **Then** it reads the bootstrap
   record, checks the Sync version and the work pool, and performs no setup.

---

### User Story 3 - Change a setting of the object store or of Prefect at the same version (Priority: P3)

An operator moves the files of Infrahub Sync to another bucket, to another endpoint, or renames the
work pool. They change `.env` and run the same command as for an install.

**Why this priority**: the need is less frequent than an install or a restart. Without it, the Sync
API would serve with a bucket or a work pool that does not exist.

**Independent Test**: on a deployment that is set up, set `INFRAHUB_SYNC_S3_BUCKET` to a name that does
not exist in the store and run `docker compose up -d --wait`. The bucket exists afterwards and the
Sync API is healthy.

**Acceptance Scenarios**:

1. **Given** a deployment that is set up, **When** the operator changes the bucket, the endpoint or the
   work pool in `.env` and runs `docker compose up -d --wait`, **Then** the Sync API runs the setup
   again.
2. **Given** a deployment that is set up, **When** the operator changes a setting that is not an input
   of the setup, for example the idle period of a session, **Then** the Sync API starts with the new
   value and performs no setup.
3. **Given** a source checkout whose Prefect deployment definition changed while its version did not,
   **When** the engineer starts the development stack again, **Then** the Sync API runs the setup and
   Prefect holds the new definition.

---

### User Story 4 - Repair a deployment, or go back to an earlier version, with one command (Priority: P4)

Somebody deletes the bucket, the work pool or the Prefect deployment. The bootstrap record and the
setup hash still match, so a restart does not create the missing object again. The operator runs one
documented command, which runs the setup whatever the record says:

```bash
docker compose run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap
```

The same command sets up a deployment whose record names a later version.

**Why this priority**: the case is rare, and it needs a person. Without the command, the operator
could only repair the deployment by a change of settings or a fresh installation.

**Independent Test**: on a deployment that is set up, delete the Prefect deployment, then run the
documented command. The Prefect deployment exists again, and the command returns 0.

**Acceptance Scenarios**:

1. **Given** a bucket, a work pool or a Prefect deployment that was deleted, **When** the operator runs
   one documented command, **Then** the setup runs again and creates what is missing.
2. **Given** a deployment that is set up and where nothing is missing, **When** the operator runs the
   command, **Then** the whole setup runs and completes, and the Sync API and the worker continue to
   run.
3. **Given** a bootstrap record that names a later Sync version, **When** the operator starts the Sync
   API, **Then** it refuses to start, changes nothing in the database, and logs both versions and the
   command that sets up the deployment for this version.
4. **Given** the refusal of scenario 3, **When** the operator runs that command and starts the Sync API
   again, **Then** the record names the version of this Sync API, and the start check no longer
   refuses the start.

---

### User Story 5 - Start before PostgreSQL, Prefect and the object store are ready (Priority: P5)

A team runs Infrahub Sync on Kubernetes, or with services that it runs outside the deployment. No
rule orders the start, so the Sync API can start first. Several Sync API processes can also start at
the same time, for example during a rolling upgrade.

**Why this priority**: the Compose file orders the start of its services, so its operators do not need
this. The port to the Helm chart, which comes later, depends on it.

**Independent Test**: use an object store whose host name is not `object-store`, as on Kubernetes.
Start the Sync API with the real Sync image, with PostgreSQL, Prefect and that object store stopped.
Start them within the time limit. The Sync API becomes healthy, and its container did not restart.

**Acceptance Scenarios**:

1. **Given** a Sync API that starts before PostgreSQL, Prefect and the object store answer, and an
   object store endpoint that does not name `object-store`, **When** they answer within the time
   limit, **Then** the same process completes the setup and serves, without an exit.
2. **Given** an empty deployment, **When** two Sync API processes start together, **Then** both serve
   and exactly one runs the setup.
3. **Given** a Sync API that waits, **When** one of the services does not answer before the time limit,
   **Then** the process exits with the failure family of that service, and no bootstrap record is
   written.
4. **Given** a Sync API that runs the setup, **When** the operator runs the bootstrap command at the
   same moment, **Then** the lock orders them and both complete.
5. **Given** a Sync API that waits for the lock, **When** the wait ends without the lock, **Then** the
   process reads the record once more, serves when it matches, and otherwise exits with a named
   failure family.

---

### Edge Cases

- **A Sync API of an earlier version restarts during a rolling upgrade.** It refuses to start, as today.
- **Two Sync API pods of the same version with different settings overlap.** The last one to start sets up
  the deployment with its settings. This is accepted. The Helm port chooses its rollout strategy with
  it.
- **The bootstrap command and the Sync API run at the same time.** The lock orders them.
- **The start is stopped in the middle of the setup.** No record is written, and the next start
  repeats the setup.
- **The stopped `sync-bootstrap` container of an earlier version.** `docker compose up -d --wait` does
  not delete it, because the new Compose file does not define the service. The operator deletes it
  with `--remove-orphans` (FR-020). In scenario 1 of User Story 1, "no `sync-bootstrap` container
  exists" therefore means that Compose creates and runs none; the older stopped container is present
  until the operator deletes it.
- **The Docker host restarts before the setup completed, and the endpoint names `object-store`.** The
  start order of `depends_on` is applied by `docker compose`, not by Docker when it restarts the
  containers. A Sync API that starts before the container of the bundled object store cannot resolve its
  name, and ends at once with `object-store-endpoint-not-set`. Docker restarts it
  (`restart: unless-stopped`), and a later start completes the setup. A deployment that is set up is not
  affected, because its start does not run this check (FR-004).
- **Only a credential changed.** The hash does not change, so the start performs no setup and does not
  check the new credential. When the object store refuses the new key, the health report shows
  `object_store` as `down`.
- **Only `INFRAHUB_SYNC_BUNDLED_OBJECT_STORE` changed.** Compose does not pass this setting to the
  Sync API, and it is not an input of the hash. A start that matches does not run the check that
  refuses an endpoint and a bundled store that disagree. The next setup, or the bootstrap command,
  runs that check.
- **The bucket or the work pool was renamed.** The setup creates the new one. It deletes neither the
  earlier bucket nor the earlier work pool, and moves no file.
- **A service answers after the time limit.** The process has exited. Compose restarts it
  (`restart: unless-stopped`), and Kubernetes restarts the pod; the new process starts the waits
  again. In that case, `docker compose up -d --wait` can fail although the Sync API recovers (D-2).

## Requirements *(mandatory)*

### Functional Requirements

In each requirement, the sub-bullets add precision or name the place in the code. They do not change
the requirement.

#### The Compose files

- **FR-001**: No Compose file defines `sync-bootstrap`: the root `docker-compose.yml`, its byte-equal
  copy `infrahub_sync/testcontainers/docker-compose.yml`, and `development/docker-compose.yml`.

#### When the setup runs

- **FR-002**: At start, the Sync API runs the setup when one of these is true:
    - there is no bootstrap record;
    - the record names an earlier Sync version;
    - the record names another work pool;
    - the setup hash is absent or different.
- **FR-003**: The setup hash covers the non-secret inputs of the setup: S3 endpoint, bucket, key
  prefix, region, addressing style, Prefect API URL, work pool, and the definition of the Prefect
  deployment. The definition is included because a source checkout reports the same version after its
  code changed. No credential is hashed or stored.
- **FR-004**: When the record and the hash match, the start performs no setup: no object store
  request, and no Prefect request other than the schedule match that exists today.
    - The requirement covers the start of the process. What the Sync API does once it serves, such as
      its health checks and the observation of runs, does not change.
- **FR-005**: When the record names a later Sync version, the Sync API refuses to start, changes
  nothing in the database, and logs both versions and the command that sets up the deployment for this
  version.
- **FR-006**: The Sync API answers no HTTP request, `/api/version` included, before the record matches.

#### One setup at a time, and the time that a start takes

- **FR-007**: One PostgreSQL lock covers every write of the setup, the schedule match included. After
  it gets the lock, a process reads the record again and skips the setup when the record now matches.
    - "Matches" includes the setup hash, as in FR-004.
    - The schedule match of a start that needs no setup is not part of the setup. It takes no lock, as
      today.
- **FR-008**: The Sync API waits for PostgreSQL, Prefect and the object store before it takes the lock.
  The lock is held only for the setup steps. Every call has an explicit time limit, so the time the
  lock is held stays below the time another process waits for it.
    - The wait for Prefect and the object store applies only to a start that has to run the setup
      (FR-004).
- **FR-009**: When the wait for the lock ends without the lock, the process reads the record once more,
  serves when it matches, and otherwise exits with a named failure family.
    - The failure family is `setup-lock-not-held`. A setup that loses the lock before it wrote the record
      ends with the same family.
- **FR-010**: The whole start, waits included, ends before the Compose health check budget of
  `sync-api` (20 s start period and 30 checks of 5 s, 170 s in total).

#### Failures

- **FR-011**: An error that a wait cannot correct ends the start at once with its failure family: a
  missing or refused setting, a refused key, an unsupported object store, a work pool of another type,
  a product database of an earlier build. No message contains a credential or a provider text.
    - An endpoint that names the bundled object store, `object-store`, while that name does not resolve
      is a refused setting: the start ends at once with `object-store-endpoint-not-set`. An endpoint with
      another host name that does not resolve or does not answer is an error that a wait can correct.
    - A PostgreSQL server that refuses the sign-in is an error that a wait can correct.
      "Clarifications" gives the reasons.
    - A start that ends because a wait reached its time limit also logs a failure family.

#### What the setup stores

- **FR-012**: The record and the hash are written last, in one transaction. The hash is in a new
  one-row table. The store has no column migration, and a new column would refuse a 3.0.0a8 database.
- **FR-013**: A product database made by 3.0.0a8 is accepted. The absent table means "run the setup".

#### Schedules

- **FR-014**: After it applies the deployment, the setup asks Prefect to create the scheduled runs
  again, whether or not the schedule match changed something. An apply deletes them today. Prefect
  creates them again by itself after up to about 5 s, so a start that falls due in those seconds can be
  missed ([research R7](research.md#r7-scheduled-runs-after-an-apply)).
    - Today the schedule match asks for them only when it changed a Prefect schedule
      (`match_prefect_schedules` in `infrahub_sync/service/schedules.py`).

#### The bootstrap command and the worker

- **FR-015**: `python -m infrahub_sync.service.bootstrap` stays. It takes the same lock, always runs
  the whole setup, and replaces the record of any version. It is the repair command, the command to go
  back to an earlier version, and the command of the Helm Job until the port. The log texts
  `bootstrap recorded for` and `the bootstrap record names` stay, because the chart's tests read them.
    - The command uses the same waits, time limits and lock as the Sync API, in one code path. The only
      difference is that it does not skip the setup when the record matches, and does not refuse a later
      version.
    - The first text is logged by `bootstrap.py`, the second by `start_check.py`.
- **FR-016**: The worker keeps its start check, on the version and the work pool only. In Compose it
  starts after `sync-api` is healthy.

#### Dependencies and settings in Compose

- **FR-017**: In Compose, `sync-api` takes over the three dependencies of `sync-bootstrap`:
  `db-bootstrap` completed, `prefect-server` healthy, and `object-store` healthy with
  `required: false`.
    - `development/docker-compose.yml` has no `db-bootstrap` service. There, the first of the three
      dependencies of `sync-bootstrap` is `postgres` healthy, and `sync-api` takes over that one.
- **FR-018**: The setup requires `INFRAHUB_SYNC_SERVICE_WORK_POOL`. The `default` value of the Sync API
  is not used for a setup.

#### The development stack

- **FR-019**: `dev.start`, `dev.restart`, `dev.deps` and `dev.api` keep working. `dev.deps` runs the
  module in a one-off container of another service.

#### Operator documentation

- **FR-020**: The operator documentation describes the new start, the repair command, the logs to read,
  the refusal of a later record, and the removal of the leftover container with `--remove-orphans`.
    - The repair command on Compose is
      `docker compose run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap`.
    - It also states that a changed credential does not run the setup again, and what to run to check
      one.
    - The health page runs a command in a container of `sync-bootstrap`
      (`docs/docs/deploy/observe/health.mdx`). It names another service.
    - The upgrade page (`docs/docs/deploy/maintain/upgrade.mdx`) was written before 3.0.0a8. It says that
      the databases of every 3.0 alpha release have plan approval columns and are refused. A database
      made by 3.0.0a8 does not have these columns and is accepted (FR-013), so the page changes.

### Key Entities

- **Bootstrap record**: the row of the product database that names the Sync version and the work pool
  for which the deployment was set up. It exists today. The Sync API and the worker read it when they
  start.
- **Setup hash**: a new row, in its own table, that identifies the non-secret inputs of the last
  completed setup. Only the Sync API and the bootstrap command use it.
- **Setup lock**: the PostgreSQL lock that lets one process at a time write the setup of one product
  database.
- **Failure family**: the fixed name of a failure of the setup. The existing names do not change.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: With the real Sync image, `docker compose up -d --wait` on an empty deployment returns 0
  in 10 of 10 runs, with the worker running and no `sync-bootstrap` container.
- **SC-002**: With Prefect and the object store stopped, a restarted Sync API that is already set up
  becomes healthy, and no setup step runs.
- **SC-003**: When two Sync API processes start together on an empty deployment, both serve and exactly
  one runs the setup, in 20 of 20 runs.
- **SC-004**: With the real Sync image, and an object store whose host name is not `object-store`, a Sync
  API started before PostgreSQL, Prefect and that object store becomes healthy without a process exit
  when they answer within the time limit.
- **SC-005**: A refused object store key is reported by its failure family within 15 seconds.
- **SC-006**: After an upgrade, every stored schedule has its Prefect schedule, and a scheduled start
  due within the next minute still has its flow run.

## Recorded decisions that this specification changes

A new record in `dev/adr/` states the decision of this specification. It supersedes the passages below
and leaves the rest of each source in force.

### Spec 018

- **FR-007**, in part. It says that the service bootstrap runs on install and on each upgrade that
  changes the image or a setting that the bootstrap reads. A Sync API that starts through
  `serve.main()` now runs the setup itself, under the conditions of FR-002, in Compose and in the chart.
  Two rules stay: the setup completes before a Sync API or a worker of
  that version serves, and the operator performs no manual step.
- **FR-007b**, in part. It says that a process exits when the record is missing or names another
  version or another work pool, in every deployment of 3.x. The Sync API now runs the setup when the
  record is missing or names an earlier version or another work pool, and refuses a later version. The
  rule stays for the worker. FR-007b also says that the record does not cover another setting, such as
  the bucket, at the same version. The setup hash now covers it.
- **FR-008**, in part. It says that a restart of the Sync API, the worker or the Prefect server does
  not run the bootstrap work again. A restart of the Sync API now runs the setup when a condition of
  FR-002 is true, for example after a setup that did not complete, and performs none when the record
  and the hash match.
- The third answer of its clarifications of 2026-11-16, and its edge cases about a pod that restarts
  and about an upgrade that starts a new pod early, describe the same behavior and change with it.

### Architecture decision records

- **ADR 45**, in part: under "Decision", the point "Bootstrap record and start check" for the Sync API,
  and the paragraph after the list, which says that the record covers no setting other than the version
  and the work pool. The start check of the worker stays. The bootstrap Job and its hashed name stay
  until the Helm port. Two other parts of the record change with this point:
    - the consequences "Restarts are expected", "Upgrade to another Sync version" and "Upgrade at the
      same version" describe a Sync API that exits, or starts too early, until the Job completes;
    - the context, and the rejected alternative of an init container, rest on the rule that a restart
      does not run the bootstrap. The rule stays for a restart whose record and hash match (FR-004).
- **ADR 26**, in part: "External object store" gives `sync-bootstrap` the optional dependency on the
  bundled store, "Bootstrap checks the store" gives it the checks, "CA certificates" gives it the
  mount, and the consequences count its S3 requests for each start. The Sync API takes these over, and
  sends the requests only when it runs the setup.
- **ADR 28**, in part: "Bucket creation stays in `sync-bootstrap`". The setup still creates the bucket
  over the S3 API, and no `mc` or `aws` container is added.
- **ADR 51**, in part: the match step runs "at the end of the bootstrap job", and "the match step of the
  bootstrap job therefore repairs differences only". The step is now part of the setup, and the setup
  then always asks Prefect to create the scheduled runs (FR-014).
- **ADR 60** says that the bootstrap job attaches no adapter version to a configuration, but ADR 62
  already supersedes the whole record. This specification changes no rule about adapters: the setup
  installs no adapter and chooses no adapter version, and the Sync API still installs the listed
  adapters in a separate step after its start
  ([ADR 68](../../adr/0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md)).
  The new record needs only to say that "the bootstrap job" in ADR 60 and ADR 62 now means the setup.
- **ADR 29**, in part: it lists `sync-bootstrap` among the services with the `sync` profile of the
  development stack.

## Changes that need a maintainer's attention in review

- The product database gets one new table.
- Three Compose files change.
- The recorded decisions of the previous section are superseded or amended, and one new record is
  added.
- There is no new dependency, no change of the HTTP API, and no change of sign-in or roles.

## Measured facts

These were measured or read before this specification, at commit `5b9dbdcbc`. The plan can rely on
them.

- `apply_deployments` sends only reads when nothing differs and the deployment has no schedule. With
  one schedule or more, it sends an update on every apply, and that update deletes the scheduled flow
  runs.
- When two processes create the deployment, both succeed, and the later create deletes every schedule.
- `create_work_pool` answers 409 to the second caller. `converge_work_pool` reports that answer as
  `work-pool-unavailable`, although the pool exists.
- The S3 client, as configured, waits 60 s to connect and 60 s to read, with 5 attempts. The Prefect
  client can retry for minutes against a server that accepts connections and never answers.
- The code has no generic helper for a session-level lock. `infrahub_sync/service/apply_guard.py`
  holds one for configurations.
- `read_bootstrap_record` returns `None` when the table does not exist.
- `installed_server_version()` always returns a valid PEP 440 version or raises an error. `packaging`
  is already a dependency.

## Assumptions

- **Cost of FR-005.** Today, a Compose `VERSION` set back, or a `helm rollback`, runs the bootstrap
  again and replaces the record. With this change, the Sync API refuses and names the command. The
  operator documentation says that no return to an earlier release is verified.
- **Connection poolers.** Transaction-mode connection poolers stay unsupported
  ([apply guard](../../knowledge/apply-guard.md)).
- **The Helm chart keeps its Job** (pull request opsmill/infrahub-helm#129). The Job and the setup by
  the Sync API are safe together. The chart's end-to-end test that holds the Job and expects the Sync
  API to refuse will need a change in the port.
- **Health probes of the Helm chart.** FR-010 uses the budget of the Compose health check. Whether the
  probes of the chart allow the same time is not known, and the port checks it.
- **The branch `040-prometheus-metrics`**, which is not merged, edits `serve.py`, `app.py` and the three
  Compose files. Conflicts are possible.

## Out of scope

- `db-bootstrap` and `object-store-init`, which use administrator credentials or root.
- Every change in the infrahub-helm repository.
- A health check that detects a missing Prefect deployment.
- An update of the job template of an existing work pool.
- A new name for the module, the record or the failure families.
