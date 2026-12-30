# Acceptance results: the Sync API sets up its own deployment

Results of phase 11 of [tasks.md](../tasks.md) (T035 to T039), measured on 2026-12-30.

All six success criteria are met on the machine below. No test failed, and no run was repeated because of a failure. One
development task, `dev.api`, does not start on the host. The branch did not cause this
([Development tasks](#development-tasks)). Docker on Linux without a virtual machine, and Kubernetes, were not measured.

## What was measured, and where

- Commit: `0e1a0edbc`. The image, the tests and the measurements use this commit. The commits after it change only
  documentation and this specification.
- Image: `infrahub-sync:spec-041`, built from `development/Dockerfile` for linux/arm64. It holds Python 3.13.15, Prefect
  3.8.6 and psycopg 3.3.6.
- Released image: `registry.opsmill.io/opsmill/infrahub-sync:3.0.0a8`, digest `sha256:04cec1a2fc44...`, with the
  `docker-compose.yml` of the tag `3.0.0a8`.
- Machine: Apple M5 Pro, 18 cores, 48 GB of memory, macOS 26.6.2.
- Docker: Engine 29.8.2 and Compose 5.5.0 in the Linux virtual machine of OrbStack 2.2.4, with 9 processors and 23 GB of
  memory. Other containers ran on it at the same time.
- Tests on the host: Python 3.11.8.

## Success criteria

| Criterion | Limit | Result | Runs |
|---|---|---|---|
| SC-001: `docker compose up -d --wait` on an empty deployment | Returns 0 in 10 of 10 runs, the worker runs, no `sync-bootstrap` container | 10 of 10 | 10, and 1 in the Compose suite |
| SC-002: restart with Prefect and the object store stopped | Healthy, no line of a setup step | Healthy, no line, the record and the hash unchanged | 1 |
| SC-003: two processes start together on an empty deployment | Both serve and one runs the setup, in 20 of 20 runs | 20 of 20; the lock was held for 0.6 s in each run | 20, and 1 in the Compose suite |
| SC-004: one service is stopped | A status other than 0, its failure family, no record; the next start completes | Met for the three services | 1 for each service |
| SC-005: refused object store key | Failure family within 15 s | 1.0 s after the start of the process | 1 |
| SC-006: upgrade with 10 schedules, 5 of them deleted in Prefect | 10 Prefect schedules within 30 s after healthy; the start that is due has its flow run | 10 of 10 schedules existed 2.7 s before healthy; the flow run was created 1.2 s after the start | 1 |

The ends of SC-004, from the start of the process:

- PostgreSQL stopped: 1.1 s, with `product-store-unavailable`.
- Prefect stopped: 2.8 s, with `work-pool-unavailable`.
- Object store with another host name stopped: 1.9 s, with `object-store-unavailable`.

In each of the 21 runs of SC-003, the second process waited for the lock. The two processes started 0.002 s to 0.013 s
apart.

## Duration of the setup

Each value comes from one run: one first install on empty volumes, and one upgrade from 3.0.0a8 with 10 schedules. The
times are the differences between the log lines of `docker compose logs --timestamps sync-api`.

| Step | Limit of its calls | First install | Upgrade |
|---|---|---|---|
| Start of the process, to the first line of the log | None | 0.96 s | 0.95 s |
| Read of the record, lock, check of the bucket and its creation | 5 s for each PostgreSQL connection, 40 s for each statement, 35 s for the lock, 27 s for each object store request | 0.056 s | 0.046 s |
| Check of the create-only writes | 27 s for each of 3 requests | 0.011 s | 0.008 s |
| Work pool | 10 s | 0.124 s | 0.092 s |
| Product schema | 5 s for the connection, 40 s for each statement | 0.318 s | 0.054 s |
| Prefect deployment | 30 s | 0.074 s | 0.295 s |
| Request to create the scheduled runs | 20 s | 0.016 s | 0.165 s |
| Record and hash | 40 s for each statement | 0.003 s | 0.002 s |
| Time for which the lock was held | None for the whole setup | 0.6 s | 0.6 s |
| Start of the process, until the server listens | 170 s, by the Compose health check | 1.97 s | 2.03 s |
| `docker compose up -d --wait`, for all services | None | 23.9 s | 28.3 s |

`sync-api` was healthy at its first health check, about 5 s after its start, in both runs. No step used more than 2 % of
the limit of one of its calls.

## Upgrade from 3.0.0a8

The released image was started with the Compose file of its tag. Through its Sync API, these were stored: 10 sync
configurations with one daily schedule each, two accounts next to `admin` and `worker`, one credential, and one plan run.
Then `docker-compose.yml` and the image were replaced on the same volumes, and `docker compose up -d --wait` was run once.

- The command returned 0. `sync-api` ran the setup, became healthy without a restart, and the worker started.
- Prefect held the 10 schedules, each once, with the identifiers, the state and the cadence of before. The Prefect
  deployment kept its identifier, and the number of scheduled flow runs was 30 before and after.
- The answers of the Sync API for the configurations, schedules, accounts and credentials were the same before and after.
- The record names 3.0.0a8, as before, because the package version of this branch is still 3.0.0a8. The missing setup
  hash was the reason for the setup, and the hash existed afterwards. `completed_at` did not change, as
  [data-model.md](../data-model.md) says for the same version and work pool. That a setup replaces another version was
  checked in the Compose suite: with 99.0.0 in the record, the bootstrap command left the version of the image.
- `docker compose ps --all` listed the stopped `sync-bootstrap` container, and `up` named it in a warning.
  `docker compose up -d --remove-orphans` deleted this container and no other. The seven other containers kept their
  identifiers.

## Return to 3.0.0a8

The steps of "Return to an earlier release" in
[the upgrade page](../../../../docs/docs/deploy/maintain/upgrade.mdx) were run once, after the upgrade.

- The bootstrap command with the released image returned 0, and `docker compose up -d --wait` returned 0 after 23.9 s.
- The schedules, configurations, accounts and credentials were the same as before the upgrade. The table `setup_hash`
  stayed in the database, and 3.0.0a8 accepted it. The worker took a new plan run, which ended as `plan-failed`, because
  the addresses of the configuration do not resolve.
- 3.0.0a8 did not refuse to start, also not in a second return with 3.0.0a9 written in the record by hand and without the
  bootstrap command. Its Compose file runs `sync-bootstrap` at each `up`, which replaces the record. The page said that
  every earlier release refuses, and is corrected.
- A second upgrade after this return ran no setup, because the version and the hash still matched. This happens only
  while both builds have the version 3.0.0a8. A release with a later version runs the setup.
- A return between two releases that both have this change was not run, because no such releases exist. The Compose suite
  runs the refusal of a later version, the bootstrap command and the next start with this image.

## Checks of the repository

| Check | Result |
|---|---|
| `invoke format`, `invoke lint`, `ruff check .`, `ty check .` | Exit status 0; no file changed; `ty` printed 38 warnings and no error |
| `infrahub-sync --help`, `configs --help`, `runs --help` | Exit status 0 |
| `invoke tests.tests-unit` | 17626 passed, 7 skipped, 6 expected failures |
| `invoke tests.tests-product-store-postgresql` | 672 passed, none skipped, in each of 2 runs; the second run wrote a report file |
| Image tests | 58 passed, none skipped |
| Compose suite with `--compose-zero-skip` | 82 passed, none skipped, in 24 min 40 s |
| `invoke docs.docusaurus` | Exit status 0; no broken link or anchor reported |

The 7 skipped tests are in files that this branch does not change:

- 3 tests of `test_health_postgresql.py` need a PostgreSQL server. They passed in a separate run with one.
- 4 tests need something that this environment does not have: the screenshots extra, a checkout of the adapters
  repository, the README of the vendored package, and a lock that SQLite does not offer.

## Conflicts with other branches

- `origin/feature/v3-develop` at `f075ff2bb`: no conflict. This commit is an ancestor of the branch.
- `040-prometheus-metrics` at `43672904f`, which is not merged: two files conflict. The branch that merges second resolves
  them.
    - `dev/adr/README.md`: both branches add an entry at the same place.
    - `infrahub_sync/service/serve.py`: `build_process_service` and `main()`.
      [The plan](../plan.md#how-the-plan-limits-conflicts-with-the-branch-040-prometheus-metrics) named this conflict as
      likely.

## Development tasks

The tasks ran once with their existing settings (`COMPOSE_PROJECT_NAME`, `SYNC_IMAGE` and the port settings), so that no
other stack was touched.

- `dev.deps`, `dev.start --preset sync` and `dev.restart` returned 0. `dev.deps` ran the setup, and the two starts of
  `sync-api` after it found that the record matched.
- `dev.api` ended with exit status 1:
  `INFRAHUB_SYNC_RUNTIME_NETRC_FILE names a file that does not exist, cannot be read or is not a netrc file`.
    - Cause: `development/docker-compose.yml` sets this variable to a path that exists only in the container, and
      `host_environment` in `tasks/dev.py` passes it to the process on the host. Pull request
      [#463](https://github.com/opsmill/infrahub-sync/pull/463) added the variable. This branch changes neither the
      variable nor the function.
    - Without this variable, the same command started and served, and its read-only check found that the record matched.
    - `dev.worker` gets the same variable. It was not run.

## What was not measured

- Docker on Linux without a virtual machine, and an image for linux/amd64. The nightly workflow can run the Compose suite
  there after the merge.
- Kubernetes, and the probes of the Helm chart.
- The tests with Python 3.12 and 3.13 on the host. The pull request checks run them.
- The setup with more than 10 schedules or with a large product database, with the real image.
- An upgrade to a build with a later version number than 3.0.0a8.
