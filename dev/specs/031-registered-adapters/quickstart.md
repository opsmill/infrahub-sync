# Quickstart: validating registered adapters

These scenarios prove the feature end to end. Shapes and codes are in [contracts/](./contracts/), tables in
[data-model.md](./data-model.md). Rewritten on 2026-12-08 (T291) for the Git-only model of the sessions of
2026-12-05 and 2026-12-07 ([spec.md](./spec.md)): an administrator installs each adapter version from an adapter
source, the Sync API stores its source during the request, and each sync worker installs the version from that
stored source. There is no build job, no adapter file, no activation of an earlier version, no removal command and
no adapter in the Sync image. The scenarios of those features are removed.

The scenarios describe the code of the branch `feat/git-only-adapter-alpha` after chunk 12 of Phase 14. Where a
step depends on blocked work (the cut-over of plan step 32, T276 to T284), the step says so.

## Prerequisites

- The development profile: `uv sync --extra dev --extra prefect --extra service`.
- The development stack (`development/docker-compose.yml`), started with `uv run invoke dev.demo` from an image
  built from this branch, on an empty database, with no other stack of this repository running on the computer.
  The Sync API reaches `https://github.com/opsmill/infrahub-sync-adapters.git`; while that repository is private,
  `INFRAHUB_SYNC_DEV_ADAPTER_SOURCE_TOKEN` holds a token that reads it.
- A PostgreSQL product store for scenario 4, which uses the notification of an install.
- The test projects `tests/fixtures/adapter_projects/sample` (two versions) and `tests/fixtures/adapter_projects/marker`
  (whose build backend and modules write a marker file when they run), committed in a test repository that the stack
  reaches over HTTPS, with a tag for each version of `sample`.

## 1. A new deployment installs nothing it is not told to (US2, SC-003, SC-007, SC-020)

1. Start the stack on an empty database with `uv run invoke dev.start --preset infrahub`.
2. `infrahub-sync adapters list`.
   Expected: no adapter. The list of maintained adapters of this build is empty, so no start installs a version.
   `infrahub` is not listed: it is part of Sync, and an install named `infrahub` is refused with
   `adapter-name-reserved`.
3. `curl` `GET /api/health` with the token of an account.
   Expected: the `adapters` check reports no pending install.
4. In the image, run `uv run pytest -m docker tests/image/test_no_vendor_client.py` against the image.
   Expected: no `pynetbox`, `pynautobot`, `ipfabric`, `slurpit-sdk`, `msgraph-sdk`, `msgraph-core`,
   `microsoft-kiota-abstractions` or `azure-identity`. `prometheus-client` is installed: Prefect requires it. `git` and
   `uv` are on the path at the versions that the Dockerfile fixes (FR-079).

The install of the Infrahub adapter by bootstrap (FR-031, FR-097, SC-003 as written on 2026-12-07) waits for the
blocked cut-over (T283).

## 2. Plans are identical before and after (SC-002)

1. Run `uv run pytest tests/adapters_parity -q`.
   Expected: for each maintained adapter with recorded data, the plan fingerprint equals the fingerprint recorded from
   `feature/v3-develop` before this change.
2. Run `uv run pytest tests/configuration/test_declaration_parity.py -q`.
   Expected: the findings of validation from the declarations equal the findings recorded from the fixed table
   (FR-012).

## 3. An adapter fix without a Sync release (US1, SC-001, SC-004, SC-011)

1. Note the digest of the running image.
2. `infrahub-sync adapters sources create test --address <HTTPS address of the test repository> --token-stdin`.
3. `infrahub-sync adapters install --source test --ref <tag of sample 1.0.0> --directory <path of sample> --reason
   "quickstart"` (with `--yes` without a terminal).
   Expected: `201`; 1.0.0 is active; the history records the adapter source, its address, the tag, the directory and
   the commit.
4. Register 3 configurations that name `sample`, one of them with a setting that version 1.1.0 no longer allows.
   Register a second version of the first configuration, and a schedule that names its first version.
5. The install of the tag of 1.1.0 with `--check`.
   Expected: the warning lists the one configuration that is not valid, with its finding; `adapters show sample`
   still prints 1.0.0 as active; nothing is stored.
6. The same command without `--check`.
   Expected: 1.1.0 is active, the warning lists the same configuration, and `adapters history sample` shows the
   install with the account and the reason.
7. Start a plan of a valid configuration, of the configuration that is not valid, and let the schedule start.
   Expected: `runs show` prints 1.1.0, its commit and the checksum of its lock for the first and for the scheduled
   run; the second is refused with `adapter-version-not-validated` before any read, and its hint names
   `configs version` and `schedules change`.
8. Install the tag of 1.0.0 again.
   Expected: 1.0.0 is active again; there is no activation command.
9. Compare the digest of the image.
   Expected: unchanged; no service restarted.

## 4. The install and the sync workers (US3, SC-010, SC-012, SC-013, SC-018, SC-022)

1. Install `sample` from the adapter source as in scenario 3, with a PostgreSQL product store.
   Expected: within a minute, `adapters show sample` prints the active version as ready on each sync worker, before
   any run of it.
2. Search the logs of the Sync API and of the worker, the run records and the history for the token of the adapter
   source.
   Expected: no match.
3. Install a copy of `sample` whose lock takes a library from a local path.
   Expected: `422 adapter-source-local-path`, naming the library; nothing is stored.
4. Install `marker`.
   Expected: the version is installed; no marker file exists in the containers of the Sync API and of the worker.
5. Set `INFRAHUB_SYNC_RUNTIME_INDEX_URL` to an address that does not answer, restart the stack, and install.
   Expected: `502 adapter-package-index-unavailable`; nothing is stored. Restore the setting.
6. Install `ipfabricsync` from the Git server of the stack with no additional index.
   Expected: refused with `adapter-library-no-wheel` for `urllib3-future`. Set
   `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS=https://jawah.github.io/urllib3.future/isolation/simple/`, restart, and
   install again: the install succeeds, and the Sync API stores no index password (FR-082).
7. Delete the adapter source `test`, then start a plan of a configuration of `sample`, and add a second sync worker.
   Expected: the deletion is not refused; the plan runs; the new worker installs the version from the stored source
   and reads no Git repository; `adapters list` still shows the name and the address of the deleted adapter source.
8. Put the stack behind a local HTTP proxy that accepts `CONNECT`, with a test CA for the HTTPS index and the Git
   repository. Set `HTTPS_PROXY` on the Sync API and the worker, and the CA in `INFRAHUB_SYNC_CA_CERTIFICATES`, then
   install from the repository. Repeat with the repository host in `NO_PROXY`.
   Expected: `uv` and `git` reach the index and the repository through the proxy and trust the CA; `NO_PROXY`
   bypasses the proxy for that host. Proxy credentials appear in no log or failure.

## 5. Stored sources and installed directories (US4, SC-023)

1. Install the two versions of `sample` in turn, then the first one again, with no run in progress.
   Expected: after each install, the stored source of the previous version that no unfinished run uses is removed,
   with the event `adapter.removed` by `sync:expiry`; `adapters show sample` prints those versions as `removed`;
   `runs show` of an earlier run of a removed version still prints its version and checksum.
2. Start a long plan of version A, install version B during the plan, then let the plan end.
   Expected: the plan ends with A; the source of A stays until the next install that makes a version active.
3. On a sync worker, list `/var/lib/infrahub-sync-unpack` after the next 60-second refresh.
   Expected: only the directories of active versions and of versions that a run uses stay. The `uv` cache below it is
   not pruned.

## 6. Refusals (US5, SC-005, SC-006, SC-016)

1. Run `uv run pytest tests/service/test_adapter_install_adapter_source.py -q`.
   Expected: one refusal for each code of [contracts/http-api.md](./contracts/http-api.md), the install route, and
   nothing stored for any of them.
2. Change one byte of a file of the installed directory of the active version on a worker, then start a plan.
   Expected: the stage fails with `adapter-checksum-mismatch` before any read; the read counters of the run are
   empty.
3. Register a package that sets `source.adapter`.
   Expected: the finding `adapter-override-not-supported`, visible in the answer.
4. Start the stack on a database of 3.0.0a6 or 3.0.0a7, with one configuration and one schedule.
   Expected: the start succeeds with no migration; the list of maintained adapters is empty, so nothing is
   installed; a plan of a configuration whose adapter has no version is refused with `adapter-not-installed`.
5. Let the schedule of a configuration that is not valid start more times than the number of failed runs that stops a
   schedule (spec 021, FR-032).
   Expected: each run is refused with `adapter-version-not-validated`; the schedule is not stopped;
   `schedules show` prints `refused_for_adapter` with the configuration.
6. Stop a schedule, then install another version.
   Expected: the schedule stays stopped (FR-041a).
7. On the release Compose file, install `msgraphsync`, register a configuration that names it, and start a plan.
   Expected: the version runs from the volume `sync-worker-adapters` at `/var/lib/infrahub-sync-unpack`; no refusal
   for the mount.
8. In an override file, set `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` on the worker to a directory below
   `/tmp/infrahub-sync`, a mount with the option `noexec`, and start a plan.
   Expected: the run is refused with `adapter-unpack-dir-noexec` before any file is written; the worker log line names
   `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` (FR-030a).
9. `curl` `GET /api/health` without sign-in.
   Expected: the `adapters` check shows its status and counts, and no adapter name, version or cause code.

## 7. Loading time (SC-008)

1. Restart the worker, start a plan, and read the line of the loading step in the worker log. It holds `ready`,
   `install_seconds` when the version was not ready, and the time to check and import it (FR-030b).
2. Start a second plan of the same configuration.
   Expected: `ready` is true and the load takes less than 1 second.
3. Repeat with the largest maintained adapter, `msgraphsync`, on the release Compose file, and record the times in
   `quickstart-results.md`.

## 8. Releasing one adapter (US6, SC-009)

The release of an adapter in `opsmill/infrahub-sync-adapters` and the release list with real entries are blocked
with the cut-over (T274, T284). Until then:

1. Run `uv run pytest tests/test_maintained_adapters_release_check.py -q`.
   Expected: the check of the list passes with the shipped empty list, and refuses a list of the test whose entry
   cannot run under this release.

## 9. The NetBox adapter of the development stack (FR-083, T285, T287)

`invoke dev.demo` installs the NetBox adapter from `opsmill/infrahub-sync-adapters` at the commit that
`DEMO_ADAPTER_COMMIT` of `tasks/dev.py` pins, until that repository has release tags. The development stack runs no
Git server.

1. `uv run invoke dev.demo`.
   Expected: the task creates the adapter source `opsmill`, which names
   `https://github.com/opsmill/infrahub-sync-adapters.git`, with the token of `INFRAHUB_SYNC_DEV_ADAPTER_SOURCE_TOKEN`
   when it is set; it prints the pinned commit, installs `adapters/netbox` at that commit and prints the active
   version; it registers the `from-netbox` configuration and prints the commands of a first plan.
2. Run `uv run invoke dev.demo` again.
   Expected: the install of the active version answers `200` and changes nothing; no second adapter source.
3. Delete the adapter source `opsmill`, create it again with the address of another repository, then run
   `uv run invoke dev.demo` again.
   Expected: the task stops before the install, names both addresses and prints the command that deletes the
   adapter source.

## Worker credential and isolation tests

The deployment keeps the Python adapter and model in the same interpreter as the worker stage. The constructor and
release tests cover the credential checks that Sync enforces. The import cases record the operating-system isolation
limit accepted in [spec 032](../032-isolate-adapter-runtime/spec.md).

- **Destination credential during planning.** The destination receives its synthetic credential. The registered
  source must receive a configuration that omits that value. See
  `test_registered_source_constructor_excludes_destination_credential` in
  [the adapter loading tests](../../../tests/service/test_flow_adapter_loading.py).
- **Deployment credentials during import.** Each case sets one worker environment variable and checks whether its
  name is visible when Python imports the registered source. The cases cover PostgreSQL, S3, Prefect and the Sync
  worker token. See `test_registered_source_import_excludes_deployment_credential` in
  [the adapter loading tests](../../../tests/service/test_flow_adapter_loading.py).
- **Authority to release credentials.** Presenting only the shared worker bearer and the identifiers of a claimed
  execution must result in an authorization refusal without a credential or release event. See
  `test_run_credential_release_requires_execution_bound_authority` in
  [the run release tests](../../../tests/service/test_worker_credentials_route.py).

Run the cases offline. The import cases are strict expected failures.

```bash
uv run pytest -rx -n 0 \
  tests/service/test_flow_adapter_loading.py::test_registered_source_constructor_excludes_destination_credential \
  tests/service/test_flow_adapter_loading.py::test_registered_source_import_excludes_deployment_credential \
  tests/service/test_worker_credentials_route.py::test_run_credential_release_requires_execution_bound_authority
```

An unexpected pass in any import case fails the suite.

## Checks before a pull request

```bash
uv run invoke format
uv run invoke lint
uv run ruff check .
uv run invoke tests.tests-unit
uv run infrahub-sync --help
uv run infrahub-sync adapters --help
```
