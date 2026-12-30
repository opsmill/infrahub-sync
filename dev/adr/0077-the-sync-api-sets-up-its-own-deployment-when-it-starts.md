# 77. The Sync API sets up its own deployment when it starts

**Status**: Accepted
**Date**: 2026-12-30
**Source**: `dev/specs/041-remove-sync-bootstrap/spec.md` (decisions D-1 to D-3, FR-001 to FR-019),
`dev/specs/041-remove-sync-bootstrap/research.md` (R1 to R10, R14),
`dev/specs/041-remove-sync-bootstrap/contracts/start-sequence.md`,
`dev/specs/041-remove-sync-bootstrap/contracts/bootstrap-command.md`

Supersedes FR-007, FR-007b and FR-008 of `dev/specs/018-helm-chart-kubernetes/spec.md` in part. Amends
[ADR 0026](0026-the-compose-deployment-takes-an-external-store-credentials-and-ca-from-env.md),
[ADR 0028](0028-the-bundled-object-store-runs-from-the-silo-image.md),
[ADR 0029](0029-the-development-stack-is-one-compose-file-with-profiles.md),
[ADR 0045](0045-the-kubernetes-deployment-orders-its-start-with-a-hashed-job-and-a-bootstrap-record.md) and
[ADR 0051](0051-a-schedule-is-a-prefect-schedule-and-the-worker-admits-each-start.md). The last section
names each passage.

## Context

Up to 3.0.0a8, an operator who installed or upgraded Infrahub Sync with Docker Compose ran a one-off
container, `sync-bootstrap`, before the Sync API and the worker. It ran
`python -m infrahub_sync.service.bootstrap`, which created the bucket, the Prefect work pool, the Prefect
deployment and the product schema, matched the Prefect schedules with the stored ones, and wrote the
bootstrap record. The container existed for two reasons:

- a restart of the Sync API or of the worker must not repeat these writes;
- the Sync API and the worker must not create the same objects at the same time.

When it started, the Sync API already created the product schema under a PostgreSQL lock and matched the
schedules. The operator had one more container to wait for and to read logs from. The bootstrap record
([ADR 0045](0045-the-kubernetes-deployment-orders-its-start-with-a-hashed-job-and-a-bootstrap-record.md))
tells a process whether the deployment is set up, so a restart can leave the writes out without a
separate container.

This record uses three terms:

- the **setup**: the steps that create or check what a deployment needs before it serves;
- the **schedule match**: the step that makes the Prefect schedules match the stored schedules
  (`match_prefect_schedules`), which is not part of the setup;
- the **bootstrap command**: `python -m infrahub_sync.service.bootstrap`.

## Decision

- **The Sync API runs the setup.** `python -m infrahub_sync.service.serve` calls `ensure_setup`
  (`service/bootstrap.py`) after it validated its settings, and before it opens the product database for
  its own use and answers a request. No Compose file defines `sync-bootstrap`. In Compose, `sync-api`
  takes over the dependencies of that service, and `sync-worker` starts when `sync-api` is healthy.
- **Two processes keep the read-only check of the record.** The worker, and a Sync API that an ASGI server
  starts with `uvicorn --factory`, as `dev.api` does, call `check_bootstrap_record`. It compares the Sync
  version and the work pool, ignores the setup hash and writes nothing. `uvicorn --factory` calls the
  factory in a running event loop, in which the setup cannot start the event loops of its Prefect steps.
  `dev.api` also reaches the object store and Prefect at other addresses than the container in which
  `dev.deps` ran the setup, so its hash would always differ.
- **A start runs the setup only when it is needed**: the bootstrap record is missing, names an earlier Sync
  version or names another work pool, or the setup hash is missing or different. Otherwise the start sends no
  request to the object store, and only the schedule match to Prefect.
- **The setup hash covers the settings of the setup, and no credential.** `compute_setup_hash` gives the
  SHA-256 of the endpoint, bucket, key prefix, region and addressing style of the object store, the Prefect
  API URL, the work pool, and the definition of the Prefect deployment.
    - Each value is the one that takes effect, after the defaults. A work pool name that is not set counts as
      `default`, the work pool of a Sync API without this setting. The setup itself refuses a missing name.
    - A user name and a password are removed from the Prefect API URL. In the object store endpoint, a fixed
      mark replaces them, so that this endpoint has another hash than the same one without them. The setup
      then runs, and refuses the endpoint.
    - The hash is the one row of its own table, `setup_hash`.
- **A later version is refused.** When the record names a later Sync version, the Sync API changes nothing,
  logs both versions and the bootstrap command, and exits.
- **One PostgreSQL lock orders the setups.** One PostgreSQL session reads the record, takes a session-level
  advisory lock, reads the record again, and writes the record and the hash in one transaction.
    - After it got the lock, a process compares the record again by the same rules. It runs no setup when the
      record now matches.
    - Before each step, the process runs one statement on this session. A process that lost the session ends
      with `setup-lock-not-held`, and cannot write the record.
    - The session is idle during each step, so it turns off the limit of the server for idle sessions
      (`idle_session_timeout`).
    - A process waits up to 35 seconds for the lock. It then reads the record once more, serves when the record
      matches, and otherwise ends with `setup-lock-not-held`. It ends with this name also when the record now
      names a later version; its next start reports that version.
    - The key of the lock holds `coalesce(current_schema(), '')`. PostgreSQL takes no lock for a key that is
      NULL, and reports no error, so without `coalesce` a session with no current schema would run the setup
      without a lock.
- **Each call has a time limit, and the setup as a whole has none.** The limits are constants of
  `service/bootstrap.py`, and
  [Time limits of the setup](../../docs/docs/deploy/install/install.mdx#time-limits-of-the-setup) lists them. A
  long setup can complete, because a process that waits for the lock ends its own start and not the setup of
  the other process.
- **The order of the steps**: the object store checks and the bucket, the work pool, the product schema, the
  Prefect deployment, the request to Prefect to create the scheduled runs, and last the record with the hash.
    - The object store comes first, so a refused key leaves Prefect and the product database as they were.
    - The product schema comes before the deployment. An apply of the deployment deletes its scheduled runs,
      and a failure of the schema step now comes before that.
    - The request for the scheduled runs directly follows the apply. A failure of this request is logged and
      does not end the setup, because Prefect then creates the runs itself.
- **The start ends when a service does not answer.** The Sync API does not wait for PostgreSQL, Prefect or the
  object store. It logs `refused: <failure name>`, exits with status 1 and writes no record. The restart policy
  of the root `docker-compose.yml`, or Kubernetes, starts it again. `development/docker-compose.yml` has no
  restart policy for `sync-api`, so the container stays stopped there.
- **The schedule match runs in the background.** The Sync API serves without waiting for it, and repeats it 60
  seconds after each failure until the first attempt that succeeds (`_schedule_match_loop` in
  `service/app.py`). It does not take the lock of the setup. A match of another process, such as the bootstrap
  command, can still overlap.
    - One match at a time runs in a Sync API process. The requests that arrive during a match wait for its end
      and share the next match, so at most one match runs and one waits, whatever the number of requests.
    - A match has no time limit. While Prefect accepts connections and does not answer, a request waits for the
      rest of the match that runs and for the next one, which can take minutes.
- **The bootstrap command is the repair command.** It runs the same setup, with the same lock and the same
  limits, whatever the record holds, and replaces a record of any version. After it released the lock, it runs
  the schedule match itself. It makes a second attempt when the first one fails, because a match of the Sync API
  at the same moment can create a schedule first, and Prefect then refuses the second create.

## Consequences

- An operator reads the lines of the setup in the log of `sync-api`, and has one container fewer.
  [Failures of the setup at the start of the Sync API](../../docs/docs/deploy/troubleshoot.mdx#failures-of-the-setup-at-the-start-of-the-sync-api)
  gives the action for each failure name.
- `docker compose up -d` no longer creates a deleted bucket, work pool or Prefect deployment again, because the
  record still matches. The operator runs the
  [repair command](../../docs/docs/deploy/troubleshoot.mdx#create-missing-objects-again).
- When a service answers late, `docker compose up -d --wait` can return 1 although `sync-api` recovers by itself,
  and the worker stays created but not started. The operator runs the command again.
- Docker restarts a Sync API whose setup keeps failing, and
  [each start repeats some writes](../../docs/docs/deploy/troubleshoot.mdx#writes-that-a-failed-setup-repeats).
  `sync-bootstrap` was not restarted, so it made them once for each `docker compose up`.
- An operator who sets `VERSION` back runs the bootstrap command first
  ([Return to an earlier release](../../docs/docs/deploy/maintain/upgrade.mdx#return-to-an-earlier-release)). The
  same refusal reaches an engineer who checks out an earlier Sync version than the one that set up the
  development stack. `dev.deps` runs the bootstrap command, so it does not refuse.
- A process that is killed during a step writes no record. PostgreSQL releases the lock when it ends the session
  of that process, and the next start runs the setup again.
- The setup hash does not cover everything that a setup depends on. A changed credential, a region that comes only
  from `AWS_REGION` or an AWS profile, and another Prefect version at the same Sync version start no setup.
- A change of the parameters of the service flow at the same Sync version, in a source checkout, starts no setup
  either, and needs none. The definition that the setup sends to Prefect declares no parameter schema, and the
  validation of Prefect accepts a parameter that the schema does not list.
- In one case, the record can match a deployment that is not the one it describes: a process loses the lock while
  its apply is on the way, and another process with another version or other settings completes its setup before
  Prefect applies the first one. The bootstrap command corrects it. This was read from the code, not run.
- `python -m infrahub_sync.service.deploy` and the `sync-bootstrap` of 3.0.0a8 take no lock, so the setup cannot
  order them.
- The lock belongs to a session, so a transaction-mode connection pooler stays unsupported, as for
  [the configuration write guard](../knowledge/apply-guard.md#deployment-requirements).
- The setup hash adds no column to a table of 3.0.0a8, so it is no reason for the product store to refuse such a
  database. The setup creates the table `setup_hash`, and a start on a database without it runs the setup.
- The import of the setup loads Prefect's `ProcessWorker`, which adds a handler to the root logger. The Sync API
  therefore prints its lines through a handler of its own, which keeps their documented format
  ([Prefect-specific traps](../knowledge/orchestration-prefect.md#prefect-specific-traps)).
- The Helm chart, which is in another repository, keeps its bootstrap Job. The Job runs the bootstrap command, which
  takes the same lock, so the Job and the Sync API can start together.

## Alternatives considered

- **The Sync API waits inside its process until PostgreSQL, Prefect and the object store answer.** Rejected:
  Compose already orders the start with `depends_on`, and elsewhere the restart policy starts the process again.
  The wait also needs a list of the errors to wait for, and delays the report of a wrong database password.
- **A time limit for the whole setup.** Rejected: the lock orders the setups without it, and it would also end a
  long setup that an operator starts with the bootstrap command.
- **A setup in `main()` before the application validates its settings.** Rejected: the setup would write before a
  refused setting ends the start.
- **A transaction-level advisory lock, as for the product schema.** Rejected: the transaction would stay open
  during the requests to the object store and to Prefect.
- **A write of the record on a connection of its own, as before.** Rejected: a process that lost the lock could
  still write the record.
- **A new column of `bootstrap_record` for the hash.** Rejected: the product store adds no column to a table that
  exists, and refuses a database whose table lacks one, so it would refuse a database of 3.0.0a8.
- **The schedule match as a step of the setup, under the lock.** Rejected: the time to create the schedules has no
  upper limit, and each match that failed would apply the deployment again at the next start.

## Passages that this record changes

In `dev/specs/018-helm-chart-kubernetes/spec.md`, this record supersedes the following passages. Two rules
stay: the setup completes before a Sync API or a worker of that version serves, and the operator performs no
manual step.

- **FR-007**, where the service bootstrap runs on install and on each upgrade that changes the image or a setting
  that it reads. A Sync API that starts through `infrahub_sync.service.serve` now runs the setup itself, when the
  record or the hash does not match.
- **FR-007b**, where a process exits when the record is missing or names another version or work pool. This rule
  stays for the worker. The Sync API runs the setup instead, and refuses only a later version. A changed setting at
  the same version, such as the bucket, is now covered by the setup hash.
- **FR-008**, where a restart does not run the bootstrap work again. A restart of the Sync API runs the setup when
  the record or the hash does not match, for example after a setup that did not complete.
- The third answer of the clarifications of 2026-11-16, and the edge cases of a pod that restarts and of an upgrade
  that starts a new pod before the bootstrap completed. They describe the same behavior.

In the decision records:

- [ADR 0026](0026-the-compose-deployment-takes-an-external-store-credentials-and-ca-from-env.md#amendment-2026-12-30-the-sync-api-runs-the-setup):
  the Sync API checks the object store, and only when it runs the setup.
- [ADR 0028](0028-the-bundled-object-store-runs-from-the-silo-image.md#amendment-2026-12-30-the-sync-api-runs-the-setup):
  the setup creates the bucket.
- [ADR 0029](0029-the-development-stack-is-one-compose-file-with-profiles.md#amendment-2026-12-30-the-sync-api-runs-the-setup):
  the development stack has no `sync-bootstrap`.
- [ADR 0045](0045-the-kubernetes-deployment-orders-its-start-with-a-hashed-job-and-a-bootstrap-record.md#amendment-2026-12-30-the-sync-api-runs-the-setup):
  the start check of the record stays for the worker, and the Sync API runs the setup.
- [ADR 0051](0051-a-schedule-is-a-prefect-schedule-and-the-worker-admits-each-start.md#amendment-2026-12-30-the-schedule-match-runs-in-the-background):
  the Sync API repeats the schedule match of its start until it succeeds.
- "The bootstrap job" in
  [ADR 0060](0060-a-configuration-uses-one-adapter-version.md),
  [ADR 0062](0062-an-adapter-has-one-active-version-with-history-and-activation.md) and
  [ADR 0068](0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md) now means the
  setup. [ADR 0061](0061-only-registered-code-runs-in-a-run.md) also names this job, for adapter files of the image,
  which the image no longer holds. No rule about adapters changes: the setup installs no adapter and chooses no
  adapter version. The Sync API installs the listed adapters in a separate step after its start.
