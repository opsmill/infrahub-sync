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

The operator loses one behavior: today each `docker compose up -d` runs the container again, and creates again
a bucket, a work pool or a Prefect deployment that was deleted. After this change, one documented command does
this. "What changes for operators" lists every difference.

Two decisions need the attention of the product owner: D-2, which is the opposite of what the idea brief of this
specification decided, and D-3, which they may overrule.

## Terms used in this specification

- **Setup**: the steps that create or check what a deployment needs before it serves: the object
  store checks and the bucket, the Prefect work pool, the product schema, the Prefect deployment with the
  request to create its scheduled runs, and last the bootstrap record with the setup hash.
- **Schedule match**: the step that makes the Prefect schedules match the stored schedules
  (`match_prefect_schedules`). It is not part of the setup.
- **Bootstrap command**: `python -m infrahub_sync.service.bootstrap`, which runs the setup outside the
  Sync API, and then the schedule match.
- **Failure family**: the fixed name that the setup logs for a failure, for example
  `object-store-access-refused`. It contains no credential and no text of the system that failed.
- **Sync API**: in this specification, the process that the `sync-api` service of Compose runs, as in
  spec 018 and ADR 45. The operator documentation names the running process "Sync service"
  ([documentation vocabulary](../../guidelines/documentation-vocabulary.md)).

## Decisions made before this specification

These are not open, except D-3.

- **D-1. The setup runs in `serve.main()`, before the application is built.** Compose and the Helm
  chart both start the Sync API there, with no running event loop, so the three `asyncio.run` calls of
  the bootstrap stay valid. `uvicorn --factory`, which `dev.api` uses, calls the factory inside a
  running loop and keeps the read-only start check.
- **D-3. The Sync API refuses to start when the record names a later Sync version** (FR-005). The
  cost is described under Assumptions. The product owner may overrule this decision.
- **D-4. The change is reviewed in this repository first**, and ported to the Helm chart afterwards.

## A decision taken after the critique, and opposite to the idea brief

- **D-2. The Sync API does not wait for a service that does not answer.** The idea brief decided that the Sync
  API waits inside its process until PostgreSQL, Prefect and the object store answer. After the
  [critique](critiques/critique-20261229.md) of the plan, this was reversed: the start ends with the failure family
  of the service, and the restart policy starts the process again. The reasons:
    - The critique asked whether the waits for the object store and Prefect can move to the later port to the Helm
      chart, with only the wait for PostgreSQL in this change (question P1). This decision removes all three waits.
    - Compose orders the start with `depends_on`, so the services answer before the Sync API starts
      (FR-017).
    - Today, a `sync-bootstrap` that fails already makes `docker compose up -d --wait` return 1, and
      leaves the Sync API and the worker `Created`. This was measured with two `alpine` services, in 3 of
      3 runs.
    - On Kubernetes, [ADR 45](../../adr/0045-the-kubernetes-deployment-orders-its-start-with-a-hashed-job-and-a-bootstrap-record.md)
      accepts restarts ("Restarts are expected").
    - The cost, which was the reason of the idea brief: in an experiment with a stand-in image, `docker compose up
      -d --wait` returned 1 in 5 of 10 runs when the Sync API exited twice before it recovered, and the worker
      stayed `Created`. The operator then runs the command again (FR-020).

## Clarifications

### Session 2026-12-29

The answers below were taken from the decisions above and from the code, or were decided during the
planning of this specification.

- Q: Which services does a start need when the deployment is already set up? → A: PostgreSQL only,
  because the Sync API reads the bootstrap record and the setup hash there. It needs Prefect and the
  object store only when it has to run the setup. Otherwise FR-004 and User Story 2 would not hold.
- Q: Does a start wait until PostgreSQL, Prefect or the object store answers? → A: No (D-2). It ends with
  the failure family of the service, and writes no record.
- Q: The endpoint names the bundled object store, `object-store`, and that name does not resolve. What
  does the start report? → A: `object-store-endpoint-not-set`, as today (`check_store_settings` in
  `infrahub_sync/service/bootstrap.py`). In Compose, the Sync API starts only after `object-store` is
  healthy or was left out (FR-017), so a name that does not resolve is a wrong setting. One exception: after a
  restart of the Docker host, the container `object-store` may not run yet, and the start then reports the same
  failure family although the setting is correct. For an endpoint with another host name, the start reports
  `object-store-unavailable`.
- Q: PostgreSQL answers but refuses the sign-in, or the product database does not exist. What does the
  start report? → A: `product-store-unavailable`, at once. PostgreSQL gives the same answer for a missing
  role and for a wrong password, so both have one failure family.
- Q: Does a changed credential run the setup again? → A: No. FR-003 excludes every credential from the
  hash. An operator who replaces an object store key and wants the store checked runs the bootstrap
  command.
- Q: Does the bootstrap command have the same time limits and the same lock as the Sync API? → A: Yes, for
  each call of the setup, in the same code. Neither has a limit for the whole setup. The schedule match that
  follows has no time limit of its own.
- Q: Does the schedule match take the lock? → A: No, as today for the match at the start of the Sync API and
  after a schedule request. One match at a time runs in a Sync API process, and the requests that wait for it share
  the next one. The matches of two processes can overlap.
- Q: Which command repairs a Compose deployment? → A:
  `docker compose run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap`.
- Q: How long does a start wait for the lock, and what does it report when it does not get it? → A: At
  most 35 s. The failure family is `setup-lock-not-held`. Another process can hold the lock for longer, because
  the setup as a whole has no limit. The next start then finds the record, or runs the setup (FR-009).
  [Research R5](research.md#r5-the-time-limits-of-the-start) gives every time limit.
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
   upgrades, **Then** every stored schedule has its Prefect schedule soon after the Sync API is healthy
   (SC-006), and the start that is due still has its flow run.
5. **Given** a product database of an earlier build that the new version cannot use, **When** the
   operator starts the new version, **Then** the start ends at once, and the log names
   `product-database-from-earlier-build`.
6. **Given** a Sync API that waits for the lock or runs the setup, **When** a client calls `/api/version`, **Then**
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
   store is down, **Then** it serves and performs no setup.
2. **Given** a deployment that is set up and whose services all run, **When** the Sync API restarts,
   **Then** it performs no setup, and the bootstrap record and the setup hash do not change.
3. **Given** a deployment that is set up, **When** the worker restarts, **Then** it reads the bootstrap
   record, checks the Sync version and the work pool, and performs no setup.
4. **Given** a Sync API that restarted while Prefect was down, **When** Prefect answers again, **Then** the
   Sync API matches the schedules without a restart and without a request of a user.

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

Somebody deletes the bucket or the work pool, or the Prefect database is lost. The bootstrap record and the
setup hash are in the product database and still match, so neither a restart nor `docker compose up -d`
creates the missing object again. The operator runs one documented command, which runs the setup whatever
the record says, and then the schedule match:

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
   command, **Then** the whole setup and the schedule match run and complete, and the Sync API and the
   worker continue to run.
3. **Given** a bootstrap record that names a later Sync version, **When** the operator starts the Sync
   API, **Then** it refuses to start, changes nothing in the database, and logs both versions and the
   command that sets up the deployment for this version.
4. **Given** the refusal of scenario 3, **When** the operator runs that command and starts the Sync API
   again, **Then** the record names the version of this Sync API, and the start check no longer
   refuses the start.
5. **Given** a Prefect database that was lost, stored schedules, and a Sync API that runs, **When** the
   operator runs the command, **Then** it returns 0 and every stored schedule has one Prefect schedule,
   also when the Sync API creates the same schedules at the same moment.

---

### User Story 5 - Start while a service does not answer, or several Sync API processes at once (Priority: P5)

A team runs Infrahub Sync on Kubernetes, or with services that it runs outside the deployment. No
rule orders the start, so the Sync API can start before PostgreSQL, Prefect or the object store answers.
Several Sync API processes can also start at the same time, for example during a rolling upgrade.

**Why this priority**: the Compose file orders the start of its services, so its operators need this
less often. The port to the Helm chart, which comes later, depends on it.

**Independent Test**: use an object store whose host name is not `object-store`, as on Kubernetes. Start the
Sync API with the real Sync image and with one of PostgreSQL, Prefect and that object store stopped. The
process exits with a status other than 0, and its log names the failure family of the stopped service. Start
the service. The next start of the Sync API completes the setup and becomes healthy.

**Acceptance Scenarios**:

1. **Given** a deployment that needs the setup, and one of PostgreSQL, Prefect and the object store that does
   not answer, **When** the Sync API starts, **Then** the process exits with a status other than 0 and with
   the failure family of that service, and no bootstrap record is written.
2. **Given** an empty deployment, and a setup that is shorter than the wait for the lock (35 s), **When** two
   Sync API processes start together, **Then** both serve and exactly one runs the setup.
3. **Given** the exit of scenario 1, **When** the service answers and the restart policy starts the Sync API
   again, **Then** this start completes the setup and serves.
4. **Given** a Sync API that runs a setup that is shorter than the wait for the lock, **When** the operator runs
   the bootstrap command at the same moment, **Then** the lock orders the two setups and both complete.
5. **Given** a Sync API that waits for the lock, **When** the wait ends without the lock, **Then** the
   process reads the record once more, serves when it matches, and otherwise exits with a named
   failure family. Its next start finds the record, or runs the setup.

---

### Edge Cases

- **A Sync API of an earlier version restarts during a rolling upgrade.** It refuses to start, as today.
- **Two Sync API pods of the same version with different settings overlap.** The last one to start sets up
  the deployment with its settings. This is accepted. The Helm port chooses its rollout strategy with
  it.
- **The bootstrap command and the Sync API run at the same time.** The lock orders them. When the first setup
  lasts longer than 35 s, the second process ends with `setup-lock-not-held`. Docker starts a Sync API again. An
  operator runs the command again.
- **The start is stopped in the middle of the setup.** No record is written. The next start repeats the setup,
  unless another process has written a matching record in the meantime.
- **A process loses the lock while its application of the Prefect deployment is on the way.** When the other
  process has another version or other settings, and completes its setup first, Prefect can then apply the
  definition or the work pool of the first process. The record matches the second process, so the next start
  performs no setup. The operator runs the bootstrap command. This case was read from the code, not run.
- **A setup keeps failing.** Each restart of the Sync API repeats its writes. Today they are made once, because
  `sync-bootstrap` has `restart: "no"`. The first reason of pull request #208, that a restart does not repeat the
  writes, therefore holds only for a deployment whose setup completed.
    - Each start writes an empty check object to the bucket and deletes it. When the object store refuses the
      deletion, one object stays for each start.
    - When the failure follows the application of the Prefect deployment, each start applies it again. On a
      deployment with schedules, this deletes the scheduled runs until Prefect creates them again, and a start
      that falls due in between is missed. The failures that can follow the application are `deployment-failed` in
      part, `setup-lock-not-held` and `bootstrap-record-failed`
      ([research R14](research.md#r14-the-order-of-the-setup-steps-and-what-a-failed-setup-repeats)).
- **A start needs more than 170 s.** Compose reports `sync-api` as unhealthy, while the setup continues (FR-010).
- **A setting of automatic resume or of adapter files is refused.** The Sync API stops after the setup wrote the
  record, as it stops today after `sync-bootstrap` wrote it. After the operator corrects the setting, the next
  start performs no setup.
- **The stopped `sync-bootstrap` container of an earlier version.** `docker compose up -d --wait` does
  not delete it, because the new Compose file does not define the service. The operator deletes it
  with `--remove-orphans` (FR-020). In scenario 1 of User Story 1, "no `sync-bootstrap` container
  exists" therefore means that Compose creates and runs none; the older stopped container is present
  until the operator deletes it.
- **The Docker host restarts before the setup completed.** The start order of `depends_on` is applied by
  `docker compose`, not by Docker when it restarts the containers. A Sync API that starts before the other
  containers ends with a failure family, and Docker restarts it (`restart: unless-stopped`) until a start
  completes the setup. While the container `object-store` does not run yet, the failure family can be
  `object-store-endpoint-not-set`, although the setting is correct. A deployment that is set up needs only
  PostgreSQL, as today.
- **The Prefect database is lost, and the product database is kept.** The record and the hash match, so the
  Sync API serves and performs no setup. The operator runs the bootstrap command (User Story 4). A schedule
  match finds no Prefect deployment, and its log line names the command. A match runs only when the Sync API
  starts, when a user changes a schedule, and while a paused schedule is not synced, so a Sync API that keeps
  running can log nothing about the loss. The log of the worker and the health report show it (FR-020).
- **More schedules are missing in Prefect than one attempt can create.** The schedule match has no time limit,
  and what it created stays.
- **Only a credential changed.** The hash does not change, so the start performs no setup and does not
  check the new credential. When the object store refuses the new key, the health report shows
  `object_store` as `down`.
- **Only `INFRAHUB_SYNC_BUNDLED_OBJECT_STORE` changed.** Compose does not pass this setting to the
  Sync API, and it is not an input of the hash. A start that matches does not run the check that
  refuses an endpoint and a bundled store that disagree. The next setup, or the bootstrap command,
  runs that check.
- **The bucket or the work pool was renamed.** The setup creates the new one. It deletes neither the
  earlier bucket nor the earlier work pool, and moves no file.
- **A service does not answer, or answers too slowly.** The start ends, and the restart policy starts the
  process again. The Sync API can recover alone, while a `docker compose up -d --wait` that was running
  returned 1 and left the worker `Created`. The operator runs that command again (FR-020).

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
  request, and no Prefect request other than the schedule match.
    - The requirement covers the start of the process. What the Sync API does once it serves, such as
      its health checks and the observation of runs, does not change.
- **FR-005**: When the record names a later Sync version, the Sync API refuses to start, changes
  nothing in the database, and logs both versions and the command that sets up the deployment for this
  version.
- **FR-006**: The Sync API answers no HTTP request, `/api/version` included, before the record matches.

#### One setup at a time, and the time that a start takes

- **FR-007**: One PostgreSQL lock covers every write of the setup. After it gets the lock, a process
  reads the record again and compares it by the same rules as before: it skips the setup when the record now
  matches, and refuses to start when the record now names a later version.
    - "Matches" includes the setup hash, as in FR-004.
    - The schedule match is not part of the setup, and does not take this lock.
- **FR-008**: The Sync API does not wait for PostgreSQL, Prefect or the object store (D-2). It waits only for
  the lock, for at most 35 s. Each call that it sends before the lock and while it holds the lock has a fixed time
  limit. Four cases, named below, escape these limits. The setup as a whole has no limit.
    - The limits, whose reasons are in [research R5](research.md#r5-the-time-limits-of-the-start):
        - PostgreSQL connection: 5 s;
        - PostgreSQL statement: 40 s;
        - object store request: 27 s for its three attempts, of which 5 s for each read of an answer;
        - work pool step: 10 s;
        - application of the Prefect deployment: 30 s;
        - request to create the scheduled runs: 20 s.
    - A setup can last longer than another process waits for the lock. FR-009 covers this case.
    - No limit ends these four cases, which the bootstrap of today has too
      ([research R4](research.md#r4-each-call-has-its-own-time-limit-and-nothing-ends-the-setup-as-a-whole)):
        - name resolution: the resolver gives up after 10 to 20 s for each attempt, and the call then fails with its
          failure family;
        - a PostgreSQL server that stops in the middle of a statement, on a host that still answers: the start waits
          until PostgreSQL runs again or its host closes the connection;
        - a commit that waits for a synchronous standby of an external PostgreSQL server: the limit of a statement does
          not apply to this wait;
        - an object store that sends its answer slowly: the 5 s apply to each read, and not to the whole answer. In a
          measurement, one request took 144 s.
- **FR-009**: When the wait for the lock ends without the lock, the process reads the record once more,
  serves when it matches, and otherwise exits with a named failure family.
    - The failure family is `setup-lock-not-held`. A setup that loses the lock before it wrote the record
      ends with the same family.
    - The next start finds the record of the other process, or runs the setup.
- **FR-010**: When one service does not answer, the start ends with the failure family of that service before the
  Compose health check budget of `sync-api` is used (20 s start period and 30 checks of 5 s, 170 s in total). The
  last three cases of FR-008 are exceptions.
    - A service that never answers is reported after about 103 s at most, the wait for the lock included. When name
      resolution stops during the checks of the object store, the start takes about 165 s at most. Both were calculated
      from the limits and from measured durations ([research R5](research.md#r5-the-time-limits-of-the-start)).
    - A start in which many calls are slow can last longer than 170 s. The sum of the limits is 240 s, and up to 40 s
      more for each PostgreSQL statement. It is not a maximum, because the four cases of FR-008 can add to it.
    - After 170 s, Compose reports `sync-api` as unhealthy, `docker compose up -d --wait` returns 1, and the worker
      stays `Created`. The setup continues. The log of `sync-api` holds one line for each completed step, and later
      the failure family, or the line that reports the bootstrap record.
    - In the last three cases of FR-008, the log holds the completed steps, and no failure family while the start
      waits.
    - The schedule match is not part of the start (FR-014).
    - When PostgreSQL stops answering after the setup and before the first request, no limit applies, because the
      clients that serve requests keep their settings.

#### Failures

- **FR-011**: Every error ends the start at once, with its failure family: a service that does not answer, a
  missing or refused setting, a refused key or sign-in, an unsupported object store, a work pool of another
  type, a product database of an earlier build. No message contains a credential or a provider text.
    - One error is logged and does not end the start: Prefect refuses the request to create the scheduled runs, or
      does not answer it. Prefect then creates the runs itself.
    - An endpoint that names the bundled object store, `object-store`, while that name does not resolve is
      reported as `object-store-endpoint-not-set`.
    - The Sync API validates the same settings before the start check as today: the encryption key, the worker
      token, the CA directory, the health settings, the accounts and the idle period of a session. A refused value
      leaves the deployment and the record as they were. Its message names the variable and has no failure family.
    - Other refusals come after the setup, as they come today after `sync-bootstrap`. The record is then written, and
      the next start performs no setup:
        - a refused setting of automatic resume or of adapter files;
        - the API token of `admin` or the token of `worker` is the API token of another account;
        - an account named `worker` exists that the environment does not manage.
    - When a Prefect step reaches its time limit, a line before the failure family names the step and the limit.
      For PostgreSQL and the object store, one failure family covers a service that does not answer and other errors,
      as today.
    - The product schema comes before the application of the Prefect deployment. A failure of the schema step then
      deletes no scheduled run.

#### What the setup stores

- **FR-012**: The record and the hash are written last, in one transaction. The hash is in a new
  one-row table. The store has no column migration, and a new column would refuse a 3.0.0a8 database.
- **FR-013**: A product database made by 3.0.0a8 is accepted. The absent table means "run the setup".

#### Schedules

- **FR-014**: After it applies the deployment, the setup asks Prefect at once to create the scheduled runs,
  because an apply deletes them. The Sync API then runs its schedule match in the background at every start,
  and repeats it until it succeeds. It serves before the match ends.
    - Prefect also creates the scheduled runs by itself after up to about 5 s, so a start that falls due
      between the apply and the request can be missed
      ([research R7](research.md#r7-scheduled-runs-after-an-apply)).
    - Before each match, the Sync API stops the schedules whose owner is disabled or deleted, as today at the
      start.
    - The setup of today runs the match as its last step and fails with it (`_restore_schedules` in
      `infrahub_sync/service/bootstrap.py`).

#### The bootstrap command and the worker

- **FR-015**: `python -m infrahub_sync.service.bootstrap` stays. It takes the same lock, always runs
  the whole setup, and replaces the record of any version. It is the repair command, the command to go
  back to an earlier version, and the command of the Helm Job until the port. The log texts
  `bootstrap recorded for` and `the bootstrap record names` stay, because the chart's tests read them.
    - The command uses the same lock as the Sync API, and the same time limit for each call, in one code path. The
      command as a whole has no limit, so a long setup can complete. It does not skip the setup when the record
      matches, and does not refuse a later version.
    - After it wrote the record and released the lock, the command runs the schedule match, with no time limit
      of its own. When the match fails, the command exits with status 1 and `schedules-not-matched`; the
      record is written.
    - A match that the Sync API runs at the same moment does not make the command fail.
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
    - It says that `docker compose up -d` no longer creates missing objects again, and names the cases for the
      repair command: the Prefect database was lost, or the bucket, the work pool or the Prefect deployment was
      deleted.
    - It names the two signs of a lost Prefect database: the log of `sync-worker` repeats
      `Work pool '<name>' not found!`, and `GET /api/health` answers `unhealthy` with `workers` in the state
      `unknown`. A deleted work pool gives the same signs. A deleted Prefect deployment has no sign in the
      health report.
    - It says to run `docker compose up -d --wait` again after a start that failed and recovered, and after
      the repair command, because the worker can still be `Created`.
    - To go back to an earlier version, the operator sets `VERSION`, runs the repair command, and then runs
      `docker compose up -d --wait`.
    - It says that the calls of the setup have time limits, and that a start that needs more than 170 s can still
      complete after Compose reported `sync-api` as unhealthy.
    - It says that a failed setup is repeated at each restart, with its writes.
    - It says that `object-store-endpoint-not-set` can also mean that the container `object-store` does not run
      yet, after a restart of the Docker host. The page `docs/docs/deploy/install/configure.mdx` gives a left-out
      store as the only cause.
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
  one runs the setup, in 20 of 20 runs. The setup in this test is shorter than the wait for the lock.
- **SC-004**: With the real Sync image, a Sync API whose PostgreSQL, Prefect or object store does not answer
  exits with a status other than 0 and the failure family of that service, and writes no record. After the
  service answers, the next start completes the setup. The host name of the object store in this test is not
  `object-store`.
- **SC-005**: A refused object store key is reported by its failure family within 15 seconds.
- **SC-006**: After an upgrade, every stored schedule has its Prefect schedule within 30 seconds after the
  Sync API is healthy, for a deployment with 10 stored schedules whose Prefect server answers. A scheduled
  start due within the next minute still has its flow run. When the first match fails, the next one follows
  after 60 seconds, and this criterion does not apply.

## What changes for operators

This is the complete list of what an operator can notice, compared with today.

- **One container fewer.** The setup runs in `sync-api`, and `docker compose logs sync-api` holds its lines. The
  stopped `sync-bootstrap` container of an earlier version stays until the operator deletes it. When the setup
  fails, `docker compose up -d --wait` reports that `sync-api` is unhealthy, and no longer that `sync-bootstrap`
  did not complete.
- **`docker compose up -d` no longer repairs a deployment.** Today, each call runs the bootstrap again: it creates
  a missing bucket, work pool, Prefect deployment or Prefect schedule, and checks the object store key. After
  this change it does not, because the record and the hash still match. The operator runs the repair command
  when the Prefect database was lost, or when the bucket, the work pool or the Prefect deployment was deleted.
- **A failed setup is tried again, with its writes.** Today, a failed `sync-bootstrap` stops, and the Sync API and
  the worker stay `Created`. After this change, Docker restarts `sync-api`, which can recover alone. The worker stays
  `Created` until the operator runs `docker compose up -d --wait` again. While the setup keeps failing, each start
  writes and deletes a check object in the bucket. When the failure follows the application of the Prefect
  deployment, each start also deletes the scheduled runs until Prefect creates them again, and a start that falls
  due in between is missed.
- **`object-store-endpoint-not-set` can appear with a correct setting.** After a restart of the Docker host, a Sync
  API that needs the setup can start before the container `object-store`. Docker restarts it until the container
  runs. Today, a restart of the host starts no setup.
- **An earlier version is refused.** Today, a `VERSION` that is set back replaces the record. After this change, the
  Sync API refuses to start until the operator ran the repair command. This also reaches the development
  stack, when an engineer returns to a branch with an earlier version.
- **The calls of the setup have time limits.** Today, the setup sets none of its own. FR-008 names the four cases
  that no limit ends, as today. A call that always needs more
  than its limit fails at each start, also with the repair command: for example an application of the Prefect
  deployment that takes more than 30 s, or one statement of the schema step that takes more than 40 s. The setup as a
  whole has no limit.
- **`sync-api` can be reported as unhealthy while its setup continues.** This happens when a start needs more than
  170 s. `docker compose up -d --wait` returns 1, and the Sync API can become healthy later. The operator then runs the
  command again to start the worker.
- **The Sync API can be healthy before Prefect holds every schedule.** `docker compose up -d --wait` can then
  return 0. Today, a schedule match that fails also fails the bootstrap.
- **The schedule match repairs itself.** When Prefect does not answer at the start of the Sync API, the match is
  repeated until it succeeds. Today, it runs again only at the next change of a schedule or the next restart.
- **A schedule whose owner is disabled or deleted is stopped shortly after the Sync API serves.** Today, it is stopped
  before the first request is answered. The worker checks the owner before each scheduled run, as today.
- **The repair command can exit with status 1 after it wrote the record**, when only the schedule match failed.
- **The worker starts after the Sync API is healthy.** Today, both start when `sync-bootstrap` has completed.
- **New lines in the log**:
    - the failure family `setup-lock-not-held`;
    - a line that names a Prefect step and its time limit, when the step reached the limit;
    - a line when a process starts to wait for the lock, and a line with the time for which it held the lock;
    - a line that names the repair command, when a schedule match finds no Prefect deployment;
    - a line when a schedule match succeeds after a failure.
- **Changed lines in the log**:
    - when PostgreSQL does not answer, `sync-api` logs `refused: product-store-unavailable` instead of
      `refusing to start:`;
    - each step of the setup logs its line when it ends, and the product schema comes before the deployment. Today, all
      lines are written after the last step.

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
    - the consequence "Restarts are expected" stays true while a service does not answer. The Sync API no
      longer exits because the Job has not written the record yet, so this consequence changes in part, with
      "Upgrade to another Sync version" and "Upgrade at the same version";
    - the context, and the rejected alternative of an init container, rest on the rule that a restart
      does not run the bootstrap. The rule stays for a restart whose record and hash match (FR-004).
- **ADR 26**, in part: "External object store" gives `sync-bootstrap` the optional dependency on the
  bundled store, "Bootstrap checks the store" gives it the checks, "CA certificates" gives it the
  mount, and the consequences count its S3 requests for each start. The Sync API takes these over, and
  sends the requests only when it runs the setup.
- **ADR 28**, in part: "Bucket creation stays in `sync-bootstrap`". The setup still creates the bucket
  over the S3 API, and no `mc` or `aws` container is added.
- **ADR 51**, in part:
    - "One step makes Prefect match it" says that the match step runs at the end of the bootstrap job and when
      the API process starts. The bootstrap command still runs it, after the setup. The Sync API repeats it
      after its start until it succeeds.
    - "No periodic task runs in the API process": the repeated match is a task that ends at its first success.
      The rest of the sentence stays, because two processes that run the match need no rule between them.
    - "The match step of the bootstrap job therefore repairs differences only": this step is no longer part of
      the setup. The setup asks Prefect to create the scheduled runs directly after the apply (FR-014).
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
  operator documentation says that no return to an earlier release is verified. The same refusal reaches the
  development stack: an engineer who starts a branch with a later version and then returns to an earlier branch
  gets it from `dev.start`. `dev.deps` runs the bootstrap command, so it does not refuse.
- **A lost repair.** `docker compose up -d` no longer creates missing objects again (User Story 4). There is no
  automatic repair.
- **Connection poolers.** Transaction-mode connection poolers stay unsupported
  ([apply guard](../../knowledge/apply-guard.md)).
- **The Helm chart keeps its Job** (pull request opsmill/infrahub-helm#129). The Job and the setup by
  the Sync API are safe together. The chart's end-to-end test that holds the Job and expects the Sync
  API to refuse will need a change in the port.
- **Health probes of the Helm chart.** FR-010 uses the budget of the Compose health check. Whether the
  probes of the chart allow the same time is not known, and the port checks it.
- **Durations that grow with the deployment.** Two calls can grow: the application of the Prefect deployment, with
  the number of schedules, and one statement of the schema step, with the size of the product database. The first was
  measured with 200 schedules only (2.88 s). The second was not measured on a large database.
- **The branch `040-prometheus-metrics`**, which is not merged, edits `serve.py`, `app.py` and the three
  Compose files. Conflicts are possible.

## Out of scope

- `db-bootstrap` and `object-store-init`, which use administrator credentials or root.
- Every change in the infrahub-helm repository.
- A health check that detects a missing Prefect deployment.
- An update of the job template of an existing work pool.
- An automatic repair of a bucket, a work pool or a Prefect deployment that was deleted.
- A sign-in inside `PREFECT_API_URL` that the log shows. This exists today: with `PREFECT_LOGGING_ROOT_LEVEL=INFO`,
  the HTTP client logs the complete URL. The Compose file sets no sign-in in this URL.
- A new name for the module, the record or the failure families.
