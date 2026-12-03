# Quickstart: validating registered adapters

These scenarios prove the feature end to end. Shapes and codes are in [contracts/](./contracts/), tables in
[data-model.md](./data-model.md). Revised on 2026-11-30 for one active version of each adapter, the install from a
source, the activation and the adapter sources ([spec.md](./spec.md), the two sessions of 2026-11-30). The
scenarios of the move and of the signature are removed.

## Prerequisites

- The development profile: `uv sync --extra dev --extra prefect --extra service`.
- The development stack of ADR 0029, started from an image built from this branch.
- Outbound network access of the stack closed for scenarios 1, 3 (step 6) and 7.
- A test adapter project, `tests/fixtures/adapter_projects/sample`, in two versions, as directories and as files
  built with `infrahub-sync adapters build`.
- A test package index in a directory that holds the wheels of the locks of the test projects, named in
  `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` on the build worker, for scenario 4.
- The test project `tests/fixtures/adapter_projects/marker`, whose build backend and modules write a marker file
  when they run.

## 1. A new deployment has the maintained adapters (US2, SC-003, SC-007)

1. Start the stack on an empty database and an empty bucket.
2. `infrahub-sync adapters list`.
   Expected: nine adapters, each with one active version and the origin `from the Sync image`. `genericrestapi`
   and `infrahub` are not listed: they are part of Sync.
3. Register `examples/netbox_to_infrahub/package.yml` and run `infrahub-sync plan`.
   Expected: a plan; `runs show` prints the adapter name, version and checksum.
4. In the image, list the installed distributions, or run
   `uv run pytest -m docker tests/image/test_no_vendor_client.py` against the image.
   Expected: no `pynetbox`, `pynautobot`, `ipfabric`, `slurpit-sdk`, `msgraph-sdk`, `msgraph-core`,
   `microsoft-kiota-abstractions` or `azure-identity`. `prometheus-client` is installed: Prefect, a
   dependency of Sync, requires it (product owner decision of 2026-11-26, T075). `git` and `uv` are on the path
   at the versions that the Dockerfile fixes (FR-079).

## 2. Plans are identical before and after (SC-002)

1. Run `uv run pytest tests/adapters_parity -q`.
   Expected: for each maintained adapter with recorded data, the plan fingerprint equals the fingerprint
   recorded from `feature/v3-develop` before this change. The IP Fabric and Slurp'it cases load the adapter
   from its file and build a plan.
2. Run `uv run pytest tests/configuration/test_declaration_parity.py -q`.
   Expected: the findings of validation from the declarations equal the findings recorded from the fixed
   table (FR-012).

## 3. An adapter fix without a Sync release (US1, SC-001, SC-004, SC-011)

1. Note the digest of the running image.
2. `infrahub-sync adapters install --file sample-1.0.0-py3-any.adapter.zip --reason "quickstart"` (with `--yes`
   without a terminal).
   Expected: 1.0.0 is active.
3. Register 3 configurations that name `sample`, one of them with a setting that version 1.1.0 no longer allows.
   Register a second version of the first configuration, and a schedule that names its first version.
4. `infrahub-sync adapters install --file sample-1.1.0-py3-any.adapter.zip --reason "quickstart" --check`.
   Expected: the warning lists the one configuration that is not valid, with its finding; `adapters show sample`
   still prints 1.0.0 as active.
5. The same command without `--check`.
   Expected: 1.1.0 is active, the warning lists the same configuration, and `adapters history sample` shows the
   install with the account and the reason.
6. Start a plan of a valid configuration, of the configuration that is not valid, and let the schedule start.
   Expected: `runs show` prints 1.1.0 for the first and for the scheduled run; the second is refused with
   `adapter-version-not-validated` before any read, and its hint names `configs version` and `schedules change`.
7. Close the outbound network of the stack, then `infrahub-sync adapters activate sample 1.0.0 --reason
   "quickstart"`, and start a plan.
   Expected: 1.0.0 is active; the history shows the activation with the account; `runs show` prints 1.0.0.
8. Compare the digest of the image.
   Expected: unchanged; no service restarted.

## 4. An install from a source (US3, SC-010, SC-012, SC-013)

1. `infrahub-sync adapters install tests/fixtures/adapter_projects/sample --reason "quickstart"`.
   Expected: a build job goes from `waiting` to `building` to `built`, the version is active, and the next plan
   loads it.
2. The same with a copy of the project without `uv.lock`.
   Expected: exit 1 with `the project has no uv.lock`; no request is sent.
3. The same with a project whose lock takes a library from a local path.
   Expected: refused with `adapter-source-local-path`, naming the library and the package index.
4. Install `tests/fixtures/adapter_projects/marker`.
   Expected: the build job ends; no marker file exists in the worker container or in the build directories.
5. `infrahub-sync adapters sources create test --address <HTTPS address of a test repository> --token-stdin`,
   then `adapters install --source test --ref <tag> --directory <path> --reason "quickstart"`.
   Expected: the history records the adapter source, the tag, the directory and the commit SHA. Search the logs
   of the Sync API and of the worker, the run records and the history for the token: no match.
6. `infrahub-sync adapters install --source test --ref <tag> --check`.
   Expected: no build; the warning and `libraries not checked`; `adapters build-status` shows a job marked as a
   check; no version, file or history entry is stored (FR-055).
7. Set `INFRAHUB_SYNC_SOURCE_BUILDS=false` on the Sync API and restart it. Install a directory, then run
   the same command with `--check`, and try an adapter source with and without `--check`.
   Expected: all are refused with `adapter-source-builds-disabled`; no archive or build job is stored.
   A prebuilt file still checks and installs. Restore `true` before the next scenario.
8. Install the directory of an adapter whose name is `netbox`; then from an adapter source of a fork at a commit;
   then from an adapter source of `https://github.com/opsmill/infrahub-sync` at a commit identifier that is not a
   tag.
   Expected: each is refused with `adapter-name-reserved`. From the OpsMill repository at a release tag of the NetBox
   adapter, the install is accepted and the history records the commit of the tag (FR-020).
9. With the build worker configured for PyPI alone, start a plan of a configuration that names `ipfabricsync`.
   Expected: the version of the image loads and the plan is built. Then install `ipfabricsync` from an adapter source
   of the OpsMill repository at its release tag: the build job ends `failed` with `adapter-library-no-wheel` for
   `urllib3-future`. Add `https://jawah.github.io/urllib3.future/isolation/simple/` to
   `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` on the build worker, restart it, and install again.
   Expected: the build succeeds, and the Sync API stores no index password (FR-082).
10. Stop the worker while a build job is `building`.
   Expected: the build job ends `failed` with `adapter-build-worker-lost`; no other worker takes it.
11. Put the build worker behind a local HTTP proxy that accepts `CONNECT`, with a test CA for the
    HTTPS index and Git repository. Set `HTTPS_PROXY` and `INFRAHUB_SYNC_CA_DIRECTORY` on the build
    worker, then install from the repository. Repeat with the repository host in `NO_PROXY`.
    Expected: `uv` and `git` reach the index and repository through the proxy and trust the CA;
    `NO_PROXY` bypasses the proxy for that host. Proxy credentials appear in no log or failure.

## 5. Removal and kept files (US4)

1. `infrahub-sync adapters remove sample <active version> --reason "quickstart"` (with `--yes` without a
   terminal).
   Expected: refused with `adapter-version-active`; the message names `adapters activate` and the install.
2. Remove a kept version that is not active.
   Expected: removed; `adapters activate` of it is refused with `adapter-version-not-kept`; the history entries stay;
   `runs show` of an earlier run of it still prints its version and checksum.
3. Install a version as an administrator. Keep it active while starting Sync against the same database with
   six successive images, each carrying a newer version of that adapter in its image list. Check the kept
   versions after the sixth start.
   Expected: the five most recent and the active version are kept; the oldest other files are removed.
4. Remove a version with origin `image`, restart the stack, and list the versions.
   Expected: the version is `removed` and was not added again.

## 6. Refusals (US5, SC-005, SC-006, SC-016)

1. Run `uv run pytest tests/service/test_adapter_install.py -q`.
   Expected: one refusal for each code of [contracts/adapter-file.md](./contracts/adapter-file.md), and nothing
   stored for any of them.
2. Change one byte of the stored object of the active version, then start a plan.
   Expected: the stage fails with `adapter-checksum-mismatch` before any read; the read counters of the run are
   empty.
3. Register a package that sets `source.adapter`.
   Expected: the finding `adapter-override-not-supported`, visible in the answer.
4. Copy an adapter file that the list of the image does not name into `/opt/infrahub-sync/adapters/` of a derived
   image, and start the stack.
   Expected: `adapters list` does not show it.
5. Start the stack on a database of the release before this one, with one configuration and one schedule.
   Expected: the start installs and activates the image's versions, records each in the history as an action of
   the start, and logs the configurations that are not valid; a plan of a valid configuration is built.
6. Let the schedule of a configuration that is not valid start more times than the number of failed runs that
   stops a schedule (spec 021, FR-032).
   Expected: each run is refused with `adapter-version-not-validated`; the schedule is not stopped;
   `schedules show` prints `refused_for_adapter` with the configuration.
7. Stop a schedule, then install another version.
   Expected: the schedule stays stopped (FR-041a).
8. On the release Compose file, register a configuration whose source names `msgraphsync`, and start a plan.
   Expected: the adapter loads from `/var/lib/infrahub-sync-unpack`; no refusal for the mount.
9. In an override file, set `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` on the worker to a directory below
   `/tmp/infrahub-sync`, a mount with the option `noexec`, and start a plan.
   Expected: the run is refused with `adapter-unpack-dir-noexec` before the unpack; the worker log line names
   `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` (FR-030a).
10. `curl` `GET /api/health` without sign-in.
    Expected: the `adapters` check shows its status and counts, and no adapter name, version or cause code.

## 7. Loading time (SC-008)

1. Restart the worker, start a plan, and read the line `adapter loaded for the run` in the worker log. It
   holds the time to read, hash, unpack and import the file (FR-030b).
   Expected: less than 5 seconds.
2. Start a second plan of the same configuration.
   Expected: less than 1 second.
3. Repeat with the largest maintained adapter file, `msgraphsync`, on the release Compose file, and record
   the four times in `quickstart-results.md`.

## 8. Releasing one adapter (US6, SC-009)

1. Run the adapter release workflow for `netbox` on a test tag.
   Expected: a release tag of this repository, a test publication of `infrahub-sync-netbox` by the mechanism that
   publishes `infrahub-sync`, and a GitHub release at the tag with the prebuilt adapter file attached; the version in
   the root `pyproject.toml` and in the other adapter projects is unchanged.
2. On a computer with network, run `infrahub-sync adapters build adapters/netbox`, then install the file at a
   stack with no outbound network, first with `adapters install --file FILE --reason "quickstart" --yes`, then with
   `--allow-reserved-name` added.
   Expected: the file is built with the build code of the worker (no build backend runs, no load check). Without the
   option, the install exits 1 with `adapter-name-reserved`, and the message names `netbox` and
   `--allow-reserved-name`; nothing is stored. With the option, the install succeeds and the command prints the
   warning that `netbox` is reserved and that the origin of the file is taken on trust; `adapters history netbox`
   shows the source `file under a reserved name`, and the event `adapter.installed` holds
   `reserved_name_override: true` (FR-020, decision of 2026-12-01). The same file named `infrahub` or
   `genericrestapi` is refused with the option too.
3. Open the assets of a Sync release.
   Expected: `provided_libraries.json` is attached, and the release notes name the maintained adapter versions of
   the image and the earlier versions that it no longer runs.

## 9. A local package index in the development stack (FR-083)

1. `uv run invoke dev.demo`.
   Expected: the `package-index` service runs; `development/package-index/simple/index.html` lists
   `infrahub-sync-netbox` and each other maintained adapter package; the build worker has
   `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS=https://package-index/simple/`.
2. Run `uv run invoke dev.demo` again.
   Expected: the same wheels have the same SHA-256, and the worker still has one additional index.
3. Lock a test project `netbox-acme`, whose adapter subclasses the classes of `infrahub-sync-netbox`, against the
   local index from the computer: `SSL_CERT_FILE=development/package-index/ca.pem uv lock --index
   https://localhost:8443/simple/`. Then run `infrahub-sync adapters install DIRECTORY --reason "quickstart"`.
   Expected: the lock records `infrahub-sync-netbox` with the SHA-256 of the local wheel; the build job finds that
   the main index does not hold the locked file and takes it from the additional index
   `https://package-index/simple/`; `netbox-acme` becomes active, and no request for `infrahub-sync-netbox` leaves
   the computer.
4. `uv run invoke dev.destroy`.
   Expected: the `package-index` service is removed with the other services.

## Worker credential and isolation tests

The deployment keeps the Python adapter and model in the same interpreter as the worker stage.
The constructor and release tests cover the credential checks that Sync enforces. The four import
cases record the operating-system isolation limit accepted in [spec 032](../032-isolate-adapter-runtime/spec.md).

- **Destination credential during planning.** The destination receives its synthetic credential. The registered
  source must receive a configuration that omits that value. See `test_registered_source_constructor_excludes_destination_credential`
  in [the adapter loading tests](../../../tests/service/test_flow_adapter_loading.py).
- **Deployment credentials during import.** Each case sets one worker environment variable and checks whether
  its name is visible when Python imports the registered source. The cases cover PostgreSQL, S3, Prefect and the
  Sync worker token. See `test_registered_source_import_excludes_deployment_credential` in
  [the adapter loading tests](../../../tests/service/test_flow_adapter_loading.py).
- **Authority to release credentials.** Presenting only the shared worker bearer and the identifiers of a
  claimed execution or build job must result in an authorization refusal without a credential or release event.
  See `test_run_credential_release_requires_execution_bound_authority` in
  [the run release tests](../../../tests/service/test_worker_credentials_route.py) and
  `test_build_credential_release_requires_job_bound_authority` in
  [the build release tests](../../../tests/service/test_adapter_build_release.py).

Run the seven cases offline. Expect three passes and four strict expected failures.

```bash
uv run pytest -rx \
  tests/service/test_flow_adapter_loading.py::test_registered_source_constructor_excludes_destination_credential \
  tests/service/test_flow_adapter_loading.py::test_registered_source_import_excludes_deployment_credential \
  tests/service/test_worker_credentials_route.py::test_run_credential_release_requires_execution_bound_authority \
  tests/service/test_adapter_build_release.py::test_build_credential_release_requires_job_bound_authority
```

The release suites also exercise the claiming worker, retries, cancellation, different jobs, and
a proof presented to the wrong worker route. An unexpected pass in any import case fails the suite.

## Checks before a pull request

```bash
uv run invoke format
uv run invoke lint
uv run ruff check .
uv run invoke tests.tests-unit
uv run infrahub-sync --help
uv run infrahub-sync adapters --help
```
