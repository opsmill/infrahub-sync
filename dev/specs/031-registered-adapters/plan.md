# Implementation Plan: Maintained adapters are registered, not built into Sync

**Branch**: `feat/git-only-adapter-alpha` (specification `031-registered-adapters`)

**Date**: 2026-11-24, revised twice on 2026-11-30 and on 2026-12-07

**Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `dev/specs/031-registered-adapters/spec.md`

*Revised on 2026-12-07 for the Git-only model.* The sources of this revision, in order of authority:

1. [spec.md](./spec.md): the sessions of 2026-12-05 and 2026-12-07 under Clarifications, the requirements FR-001 to
   FR-100 and the Open Questions.
2. [requirements-map-2026-12-07.md](./requirements-map-2026-12-07.md).
3. Decision records 0067 to 0070 in `dev/adr/`, and principles III and VI of
   `docs/docs/development/constitution.md`, version 3.0.0.
4. [handoff-2026-12-05.md](./handoff-2026-12-05.md). Its line references point at commit `7a12c78`. Each reference
   that this plan reuses was checked again at the head of `feat/git-only-adapter-alpha` on 2026-12-07; the
   references that no longer hold are listed under "Handoff references that no longer hold".
5. [brief-adapters-workspace.md](./brief-adapters-workspace.md). That work is outside this plan.

File references below are to the head of `feat/git-only-adapter-alpha` on 2026-12-07 unless stated otherwise. The
decisions and their reasons are in [research.md](./research.md), R27 to R32. The earlier plan of 2026-11-30 and
2026-12-02 is kept at the end, under "Earlier delivery order, steps 11 to 22", because
[tasks.md](./tasks.md) and [research.md](./research.md) cite its step numbers.

## Summary

An administrator installs an adapter version from Git, and each sync worker installs the locked libraries of that
version itself. There is no build worker and no adapter file.

- **Install.** An install names an adapter source (a Git repository with an optional token), a tag or a full
  commit, and a directory. The Sync API fetches the source during the install request, checks it as data, and
  stores it in PostgreSQL in the same transaction as the version row and the history entry (FR-062, FR-091). The
  version installed most recently is the active version (FR-051). No object is written to S3.
- **Install on a worker.** Each sync worker builds the directory of a version in a scratch location: it reads the
  stored source, checks its SHA-256, installs the wheels of the lock with `uv --require-hashes` from the package
  index of the deployment, writes the digest of the directory to a manifest, and publishes both by atomic rename on
  a disk volume (FR-030a, FR-030c, FR-065). Runs and the pre-heat never contact Git (FR-030).
- **Pre-heat.** The install transaction sends a PostgreSQL notification. Each sync worker listens and installs every
  active version before a run needs it. A run whose version is not ready installs it itself (FR-094). Each worker
  records the versions it has ready (FR-095).
- **Run.** Before the import, a run checks the range of Sync versions and the libraries of the version (FR-027),
  computes the digest of the directory again and compares it with the manifest (FR-030c).
- **Start.** On a new deployment, bootstrap registers `opsmill/infrahub-sync-adapters` and installs the Infrahub
  adapter at the commit that the list of the release names (FR-031, FR-032a). A start replaces an official adapter
  that cannot run under the new release (FR-032). A start that cannot reach Git or the index continues and tries
  again (FR-097).
- **Sync package.** The Infrahub module and `genericrestapi` leave the Sync package; the package and the image
  carry no adapter (FR-002, FR-076, principle III). On 2026-12-08 `genericrestapi` has left, and the Infrahub
  module stays until T282.
- **Cleanup.** The expiry task removes the stored source of a version that is not active and that no unfinished run
  uses (FR-096). The pre-heat removes installed directories of versions that are no longer active and not leased
  (FR-030c).

The implementation reuses three parts of the alpha commit `43e1c591e`: the install of locked wheels on a sync
worker (`infrahub_sync/adapter_files/git_runtime.py`), the directory cache with leases
(`acquire_git_directory`, `infrahub_sync/adapter_files/unpacked_copies.py:220`), and the index setting of sync
workers (`INFRAHUB_SYNC_RUNTIME_INDEX_URL`). It replaces the rest of that commit (spec.md, session 2026-12-07,
first answer).

The uv workspace of `opsmill/infrahub-sync-adapters`, `genericrestapi` as a member and the member rule of
`infrahub_sync/adapter_files/lock.py` are in [brief-adapters-workspace.md](./brief-adapters-workspace.md). This plan
depends on that work and does not plan it.

## Status on 2026-12-08

Pull request #465 carries all the work of this phase, as the product owner chose on 2026-12-08:

- Steps 23 to 31 and 33 are done, except the tasks that [tasks.md](./tasks.md) leaves open.
- Step 32 is done in part. The adapter projects under `adapters/`, their release, their parity tests, the CI job
  `adapters` and the build code left this repository; the projects are in `opsmill/infrahub-sync-adapters` (branch
  `001-adapters-workspace`, no tags yet). `genericrestapi` left the Sync package, and `SYNC_ADAPTER_NAMES` holds only
  `infrahub`.
- The Infrahub adapter stays in `infrahub_sync/adapters/infrahub.py`. T282, which moves it, is open. T276 to T278,
  T280, T281 and T283 are blocked until the interface of the Infrahub module is decided.
- The product owner restored `adapters remove` for a version that is not active (step 30), and made the reason of an
  install, a check or a removal optional.
- An install matches a wheel link whose file name is percent-encoded (`%2B` for the `+` of a local version).

## What stays, what is removed, what is new

Stays from the earlier steps of [tasks.md](./tasks.md):

- the declaration and its checks (FR-007 to FR-012), the lock reader and the library checks
  (`infrahub_sync/adapter_files/lock.py`, `libraries.py`);
- one active version for each adapter, the validation and warning of an install, and the history (record 0062 in
  the parts that record 0068 keeps);
- the loading step of a run in `flow.py` and its cause codes, the failure type `adapter_unavailable`, and the rule
  that no adapter refusal counts toward the stop of a schedule;
- adapter sources and their encrypted tokens (`infrahub_sync/service/adapter_access_*.py`);
- the `git` reader (`infrahub_sync/adapter_files/git_source.py`, `git_references.py`), the download step
  (`worker_download.py`), the process group and the proxy settings (`process_group.py`, `build_network.py`);
- `git` and `uv` in the runtime image (FR-079);
- the health check without sign-in.

Removed (FR-099, and what the code at the head of the branch adds to that list):

- the service `sync-build-worker`, its work pool, the `build` role of the worker, the build jobs, the build process
  and the worker route that released the token of an adapter source to a build;
- the route that a run of the alpha calls to have the Sync API fetch its source again,
  `POST /worker/runs/{run_id}/adapter-source` (`infrahub_sync/service/credential_routes.py:197`,
  `credential_actions.py:635`, `credential_client.py:299`), because a run must not cause a fetch from Git (FR-030);
- the adapter file, the install of a prebuilt file, `--allow-reserved-name`, `adapters build`, the source archive
  upload and `adapters install DIRECTORY`;
- activation, `adapters activate` and the five kept files;
- the reserved names, the start rule of record 0062, the image list `/opt/infrahub-sync/image_adapters.json` and the
  build settings of the package index;
- `INFRAHUB_SYNC_SOURCE_BUILDS` with `source_builds`, and `INFRAHUB_SYNC_PREBUILT_INSTALLS` with
  `prebuilt_installs` (`docker-compose.yml:290-291`, `infrahub_sync/client/models.py:875-876`). The sources do not
  name `INFRAHUB_SYNC_PREBUILT_INSTALLS`; it goes because the prebuilt install it controls goes;
- the `.zip` panel and the build job panel of the web interface;
- the adapter projects under `adapters/` in this repository and their release workflow, because the maintained
  adapters live in `opsmill/infrahub-sync-adapters` (principle III, decision 5).

New:

- the fetch by the Sync API during the install request, and the stored source in PostgreSQL (FR-062, FR-091);
- the manifest next to each installed directory (FR-030c);
- the disk volume of installed directories and the `uv` cache (FR-030a);
- the pre-heat on `LISTEN`/`NOTIFY`, and the readiness of each worker (FR-094, FR-095);
- the removal of stored sources by the expiry task (FR-096);
- the release list in the Sync package, bootstrap of the official adapter source and the Infrahub adapter, the
  migration at a start, the pending install with retries (FR-031, FR-032, FR-032a, FR-097);
- the CI check of the release list (FR-098);
- the Infrahub adapter loaded from its installed version, in the sync worker and in the Sync API, and at the version
  that a plan recorded for verify, apply and resume (FR-026, FR-092, FR-093).

## Technical Context

**Language/Version**: Python 3.11 to 3.13 for the Sync API and the sync worker; the CLI and the client also run on
3.10 while that profile exists. Adapter code runs in the interpreter of Sync, CPython 3.13 in the image. Each worker
installs the wheels that the lock records for its own processor type, `linux/amd64` or `linux/arm64`, so the
installed directory of one version differs between the two (research R28).

**Primary Dependencies**: FastAPI, Pydantic, Typer, HTTPX, `packaging`, `cryptography` (the encryption of the tokens
of adapter sources), `tomllib` and `netrc` of the standard library. `psycopg` is already a dependency of the service
(`infrahub_sync/service/apply_guard.py:33`, `health.py:35`); the pre-heat uses it to listen for notifications, so no
Python dependency is added. The runtime image holds `git` and `uv` at fixed versions (FR-079); `uv` is pinned at
0.9.7 (`development/Dockerfile:36`).

**Storage**:

- PostgreSQL in the service and SQLite in tests and local use. [data-model.md](./data-model.md) gives the tables
  of the Git-only model. A new table holds one stored source for each version (FR-091); its name is not known.
  `adapter_versions`, `adapter_history` and `run_adapter_uses` change shape; the tables of build jobs and
  `build_release_claims` go. These tables are new on this branch, so they are redefined with no migration (record
  0067, "Migration plan").
- Where a deployment with a SQLite product store keeps the stored source is not stated in the sources (spec.md, Open
  Questions). The plan keeps it in the same table of the SQLite store, which needs a decision of the product owner.
- No object is written to S3. The objects that this branch wrote under `adapters/` and `adapter-sources/` go with
  the volumes of a development stack (record 0067).
- Where each worker records its readiness (FR-095) is not decided; [data-model.md](./data-model.md) names no table.
  The plan proposes a table of the product store.
- On each sync worker: one disk volume that holds the installed directories, their manifests and the `uv` cache.

**Testing**: the unit tier (`uv run invoke tests.tests-unit`); integration tests against PostgreSQL for the
notification, the reconnection and the stored source; the marker test of SC-012 against the install on a worker;
the proxy test of FR-073a for `uv` and `git`; tests against a local Git repository with one lock for each project
until the workspace exists (spec.md, Dependencies); the development stack.

**Target Platform**: Linux, `linux/amd64` and `linux/arm64`, for the Sync API and the sync worker. The CLI on any
platform.

**Project Type**: web service with a CLI client and a web interface.

**Performance Goals**: loading a version that the pre-heat installed adds less than 1 second to a run (SC-008). The
time that an install by a run adds and the time of the digest of the whole directory (FR-027) were measured on
2026-12-07 (research R34): for `msgraphsync` on native linux/arm64, a first install through a proxy took 5.7 s to
6.1 s, an install with the `uv` cache kept 2.5 s, and the digest 0.6 s with a warm page cache and up to 1.3 s with
the page cache cleared. The import time was not measured. The earlier model measured 0.37 s for its check of the
unpacked copy and 0.13 s for the import of `msgraphsync` (quickstart-results.md, scenario 6). Whether SC-008 holds
is measured in step 26.

**Constraints**:

- The token of an adapter source never leaves the Sync API, which uses it only in its own fetch during an install
  (FR-069, principle VI).
- No code of the adapter project or of a library runs during the fetch, the install on a worker or in the Sync API,
  or the pre-heat (FR-064). `uv pip install --only-binary :all:` installs wheels and runs no code.
- Each `uv` and `git` process starts with an environment built for it (FR-073, FR-073a).
- A run and the pre-heat never contact Git (FR-030).
- The adapter is not delivered through Prefect, and the child command of the worker does not change (FR-029).
- No secret, source content or file name in an event, a log or an error
  (`docs/docs/development/guidelines/secret-redaction.md`).
- The base install stays free of the service modules; the vendored `opsmill_prefect_extras` stays byte-identical.
- The API stays `v3-unstable`.

**Scale/Scope**: the handoff counts, at `7a12c78`, 2,611 lines of build code to remove, 3,336 lines of install,
check, bootstrap, removal, health, route and model code to reduce, and 25,218 lines of adapter projects under
`adapters/` ("Changes in `opsmill/infrahub-sync` by area"). The new code is the stored source, the manifest, the
pre-heat, the readiness, the release list with bootstrap and migration, and the Infrahub adapter loaded from Git.

## Constitution Check

Against the constitution 3.0.0, amended on 2026-12-07 (records 0067 and 0069).

| Principle | Status |
| --- | --- |
| I. Read-only and dry-run by default | Pass. An install, bootstrap, the migration and the expiry task change Sync's own records and write nothing to a source or a destination. An install needs `manage-adapters`. Bootstrap and the migration act with no administrator, as the product owner decided (FR-031, FR-032). Whether `adapters install --check` stays is not known (FR-055). |
| II. Sync idempotency and safety | Pass. An install of the same name, version and checksum makes the version active again and changes nothing else (FR-014). The install on a worker writes to a scratch location and publishes by atomic rename, so a stopped install leaves no directory that a run imports. The pre-heat can run again with the same result. |
| III. Adapter symmetry and pattern consistency | Pass with the transition rule of the amended principle. The Infrahub adapter and `genericrestapi` stay in `infrahub_sync/adapters/` until step 32 moves them; the amended text allows that. The projects under `adapters/` of this repository are copies that `opsmill/infrahub-sync-adapters` replaces (handoff, "Changes by area"); step 32 removes them. *Status on 2026-12-08:* `adapters/` and `genericrestapi` are removed from this repository; the Infrahub adapter stays until T282. |
| IV. Type safety and explicit contracts | Pass. The stored source, the manifest, the release list and the notification carry typed models. The contracts of the HTTP API, the CLI, the web interface and the release list were revised on 2026-12-07 (`contracts/`). |
| V. Test discipline | Pass. Each new path gets unit tests; the notification and the reconnection need PostgreSQL and are integration tests, marked opt-in. |
| VI. Security, secrets, and input boundaries | Crossed at the head of the branch, until steps 26 and 27. The amended principle says that the token of an adapter source MUST NOT leave the Sync API. Two routes break it today: the release of the token to a build job (`credential_routes.py:213`) and the fetch for a run (`credential_routes.py:197`), which uses the token outside an install. Record 0067 accepts that the amendment is merged before the code that removes the build route. Step 26 removes the fetch for a run and step 27 removes the build route. A password of a package index on a sync worker or on the Sync API is readable by adapter code; the amended principle allows it when the documentation states it (FR-068, FR-080). |
| VII. Simplicity and maintainability | Pass. The change removes the build worker, the adapter file and the image adapters. The pre-heat uses `psycopg`, which the service already has. |

**Complexity Tracking**:

| Choice | Why needed | Simpler alternative rejected because |
| --- | --- | --- |
| The Sync API imports the installed Infrahub adapter for branch review | The whole Infrahub module leaves the Sync package "for now" (spec.md, session 2026-12-07) | Moving only part of the module was not chosen; whether part returns later is not known (record 0069) |
| One `LISTEN` connection on each sync worker | The product owner asked for a message rather than polling (FR-094) | A timer on each worker was rejected by the product owner (research R29) |
| A digest of the directory on each run | A run must find a partial, stopped or damaged directory on any processor type (FR-030c) | One digest in PostgreSQL fails between amd64 and arm64 (research R28) |

## Project Structure

### Documentation (this feature)

```text
dev/specs/031-registered-adapters/
├── plan.md                              # this file, revised on 2026-12-07
├── research.md                          # R27 to R32 added on 2026-12-07
├── spec.md
├── requirements-map-2026-12-07.md
├── handoff-2026-12-05.md
├── brief-adapters-workspace.md          # outside this plan
├── data-model.md                        # revised on 2026-12-07 (commit 3a1fafe61)
├── contracts/                           # revised on 2026-12-07 (commit 3a1fafe61)
│   └── maintained-adapters-list.md      # new: the release list of FR-032a
├── quickstart.md                        # not revised on 2026-12-07
└── tasks.md                             # not revised on 2026-12-07; steps 23 to 33 need a phase
```

### Source code (repository root)

What changes, by what happens to each file. A line count is of the whole file at `7a12c78`, from the handoff.
Paths that the revision does not touch are not listed.

**Removed**:

```text
infrahub_sync/adapter_files/build.py               # move PUBLIC_PACKAGE_INDEX first: settings.py:71 imports it
infrahub_sync/adapter_files/image.py
infrahub_sync/service/adapter_build_flow.py        # its call of prepare_directory (line 679) moves to step 26
infrahub_sync/service/git_adapter_runtime.py       # replaced in step 26; see "Kept and changed"
infrahub_sync/product_store/adapter_builds.py
adapters/                                          # nine projects; opsmill/infrahub-sync-adapters holds them
.github/workflows/trigger-adapter-release.yml      # 270 lines
frontend/src/features/adapters/BuildPanel.tsx, ZipParts.tsx
frontend/src/domain/adapter-zip.ts, adapter-zip.test.ts
tests/compose/test_build_worker.py, tests/service/test_build_worker_routing.py,
tests/product_store/test_adapter_builds.py, tests/image/test_image_adapter_files.py
```

The other tests of `tests/image/`, `tests/adapter_files/` and `tests/service/test_adapter*` change with the code
they test (handoff, "Changes by area").

**Reduced**:

```text
infrahub_sync/adapter_files/
├── archive.py            # keep what git_runtime.py imports: ArchiveView, ArchiveLimits, DIST_INFO_SUFFIX,
│                         #   AdapterFileError, carried_distribution, check_member_names; the zip code goes
├── source_archive.py     # keep AdapterSource and check_source, which git_runtime.py and the fetch use; the
│                         #   packing and the upload of a source archive go
├── worker_build.py       # keep _adapter_members (line 327) and runtime_members (line 358), moved next to the
│                         #   download step; the build process goes
├── loading.py            # keep the Git path (_git_directory, line 530); the file path goes: _verified_file,
│                         #   _unpacked, _read_cached, _write_cached, _evict, _private_unpack, _copy_for_run
├── unpacked_copies.py    # keep lock, private directories and acquire_git_directory; the copy check of an
│                         #   adapter file goes (make_copy, copy_mismatch and the functions they use)
└── names.py, declaration.py   # the names of image adapters go; SYNC_ADAPTER_NAMES (declaration.py:41) goes
                               #   when the Infrahub adapter leaves (step 32)
infrahub_sync/service/
├── adapter_actions.py, adapter_routes.py, adapter_models.py   # prebuilt and upload installs, activation,
│                                                              #   build jobs, source_builds, prebuilt_installs
├── adapter_checks.py     # the reserved names and OPSMILL_REPOSITORY (line 54) go
├── adapter_bootstrap.py  # the start rule of record 0062 goes; replaced in step 31
├── adapter_health.py     # newer image versions (line 80) go; readiness and pending installs are added
├── adapter_removal.py    # `adapters remove`: removal by an administrator (restored on 2026-12-08)
├── credential_routes.py, credential_actions.py, credential_client.py   # the build route (line 213), the
│                                                              #   run fetch route (line 197) and their clients
├── worker.py             # the roles and build_settings_refusal (line 548) go
├── orchestration.py, deploy.py, bootstrap.py   # the build work pool goes
├── settings.py           # the build settings go; the runtime index settings, the netrc file, the size limit
│                         #   of a stored source and the time limit of an install on a worker are read here
├── events.py, failure_cause.py   # build events and build causes go; the repair list stops naming activation
infrahub_sync/product_store/
├── adapter_installs.py   # activation and kept files go; expire_versions (line 642) becomes the removal of
│                         #   stored sources (step 30)
├── adapter_versions.py, run_adapter_uses.py, store.py   # tables redefined: no `image` origin, no
│                         #   `activate` action, no `file` or `image` source kind, no reserved_name_override;
│                         #   a run records the commit SHA and the SHA-256 of the lock (FR-023)
infrahub_sync/cli_adapters.py, cli.py, client/      # build, activate, build-status, install --file,
                                                    #   install DIRECTORY, source_builds
frontend/src/api/actions.ts, queries.ts, types.generated.ts
development/Dockerfile                              # the empty image list (lines 177-178) goes
docker-compose.yml, development/docker-compose.yml, infrahub_sync/testcontainers/docker-compose.yml
tasks/adapters.py, tasks/dev.py                     # lock, build-all, publish-local; provided-libraries stays
.github/workflows/workflow-publish.yml, workflow-tests.yml, ci-docker-image.yml, trigger-release.yml,
trigger-push-stable.yml, update-infrahub-sdk.yml    # the parts that name adapters/ or run adapters.lock
```

**Kept and changed** (the code reused from the alpha commit):

- `prepare_directory` (`infrahub_sync/adapter_files/git_runtime.py:87`) stays as the install of a version: it
  downloads the locked wheels with `download_libraries`, copies the files of the adapter, writes the declaration and
  computes `directory_digest` (line 53). Three things change:
    - Its input comes from the stored source in PostgreSQL, checked against its SHA-256, in place of the files that
      `read_run_git_source` asked the Sync API to fetch again (`git_adapter_runtime.py:36`).
    - Its digest goes into a manifest next to the directory. In the alpha, `_git_directory`
      (`infrahub_sync/adapter_files/loading.py:530`) compares the digest with `version.sha256`, which the build
      worker computed on its own processor type and stored in PostgreSQL (line 537). That comparison is removed.
    - It writes `python_tag` and `platform` of the worker into the declaration of the directory (line 130). These
      describe one worker, so they no longer go into the version row.
- `acquire_git_directory` (`unpacked_copies.py:220`) keeps the lock that makes one directory, the shared lease of a
  running stage and the atomic rename. It changes in two ways:
    - Its `verify` reads the manifest in place of a digest of the version row.
    - The eviction by size (`_evict_copies`, line 320) is replaced by the rule of FR-030c: remove only versions
      that are no longer active and that no stage leases. Whether a size limit stays is not known.
- The name of a directory: the alpha names it by the digest of the version row (`loading.py:560`). The plan
  proposes the adapter name, the version and the checksum of the stored source, which are the same on every
  processor type. The handoff proposed the set of wheel hashes of one adapter instead ("Run"), to avoid a new
  download when the shared lock changes; with the `uv` cache on the same volume, a wheel already in the cache is
  not downloaded again. Not decided.
- `INFRAHUB_SYNC_RUNTIME_INDEX_URL` stays. The alpha maps it onto the build setting names
  (`git_adapter_runtime.py:47-52`); the plan reads it with its own setting. `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`
  exists in the alpha; whether it is the name of the additional indexes is not known (FR-068). *Decided on
  2026-12-07 (T228) and in use on 2026-12-08: it is the name.*
- `download_libraries` (`worker_download.py`) keeps `--require-hashes` and `--only-binary :all:`, and uses the
  `uv` cache on the volume of installed directories (`cache_directory`, line 283). In the alpha that cache is
  `/var/lib/infrahub-sync/adapters/uv` (`loading.py:165`, `git_adapter_runtime.py:63`), on a scratch mount other
  than the directories.

**Moved** (step 32, after the adapters repository holds the projects):

- `infrahub_sync/adapters/` leaves the Sync package for `opsmill/infrahub-sync-adapters`: the Infrahub module and
  `genericrestapi`. Four uses then load the installed Infrahub adapter (record 0069):
    - `PeerResolver` in `infrahub_sync/plan/write_surface.py:23`;
    - `infrahub_sdk_config` and `resolved_endpoint` in `infrahub_sync/service/branch_review.py:38`;
    - `InfrahubAdapter` in `infrahub_sync/potenda/__init__.py:269`;
    - the destination module in `infrahub_sync/runtime_schema/worker.py:71`.
- The readers that skip the adapters of the Sync package change with it: `loading.py:435`,
  `infrahub_sync/configuration/capabilities.py:809` and `infrahub_sync/plugin_loader.py`.

**Added** (module names are proposals of this plan):

```text
infrahub_sync/<release list>                       # FR-032a; its file name and format are not known
                                                   #   (contracts/maintained-adapters-list.md)
infrahub_sync/product_store/adapter_sources_stored.py   # statements of the stored source row (FR-091)
infrahub_sync/adapter_files/manifest.py            # write, publish and read the manifest (FR-030c)
infrahub_sync/service/adapter_preheat.py           # the LISTEN connection, the read of active versions and
                                                   #   the pre-heat in a thread (FR-094)
tests/fixtures/adapter_projects/marker/            # stays; its test runs against the install on a worker
```

**Structure decision**: the install on a worker and its manifest stay in `infrahub_sync/adapter_files/`, which
holds no service code. The pre-heat is a module of `infrahub_sync/service/`, because it runs in the worker process
and reads the product store.

## Order of implementation

The steps continue the numbering of the earlier plan, whose steps 11 to 22 [tasks.md](./tasks.md) cites. The
order proposed in the handoff ("Next steps", point 4) and again on 2026-12-07 put the removal of the build worker
first. The code shows one dependency that changes it:

- At the head of the branch, an install from an adapter source is a build job: `adapter_build_flow.py:679` calls
  `prepare_directory` on the build worker, and line 447 records the version as `git-directory`.
- A run checks its directory against the digest that this build job stored (`loading.py:537`), and names the
  directory by it (`loading.py:560`).

Removing the build worker first leaves no way to install an adapter until the fetch by the Sync API and the
manifest exist. The plan therefore adds the fetch, the stored source and the manifest before it removes the build
worker. The removals that do not depend on them come first. Each step leaves the branch working.

23. **Remove activation and the kept files.** The activation route (`adapter_routes.py:334`), `adapters activate`,
    the `activate` action, the five kept files and the automatic removal of kept files; the active version is the
    version installed most recently, and an install of the same name, version and checksum makes it active again
    (FR-014, FR-017, FR-051, FR-056, FR-058). The repair list of `failure_cause.py` and `adapter_health.py:13-14`
    stop naming an activation.
24. **Remove prebuilt and uploaded installs and the reserved names.** `POST /adapters/install/file`,
    `POST /adapters/install/source`, `adapters install --file`, `adapters install DIRECTORY`,
    `--allow-reserved-name`, `reserved_name_override`, the reserved names (`adapter_checks.py:54`),
    `INFRAHUB_SYNC_SOURCE_BUILDS`, `INFRAHUB_SYNC_PREBUILT_INSTALLS`, `source_builds` and `prebuilt_installs`, and
    the `.zip` panel of the web interface (FR-060, FR-063, FR-068a, FR-068b, FR-085, FR-086, FR-089, FR-090a,
    FR-099). After this step, an install names an adapter source only and still runs as a build job.
25. **Remove what is left of the image adapters.** The image stage of adapter files is already gone: the alpha
    removed it, and the runtime stage writes an empty list (`development/Dockerfile:177-178`). What remains is the
    list file, `infrahub_sync/adapter_files/image.py`, the start rule of record 0062
    (`adapter_bootstrap.py:272`), the `image` origin, the report of newer image versions,
    `tests/image/test_image_adapter_files.py`, and the Sync image in the side column of the Adapters page (FR-032,
    FR-034, FR-084, FR-099). The Infrahub adapter is still part of the Sync package, so a new deployment still
    runs plans.
26. **Add the fetch by the Sync API, the stored source and the install on a worker with the local manifest.** One
    step, because the run check of the alpha depends on the digest that the build job computes:
    - The install request fetches the tree at the commit with the `git` reader, checks the declaration, the lock and
      the libraries as data (FR-015, FR-075), and stores the source row, the version row and the history entry in
      one transaction (FR-062, FR-091). No job and no claim.
    - The install names an adapter source, a tag or a full commit, and a directory (FR-061). No code of the
      project runs during the fetch or the install (FR-064, FR-067).
    - The library ranges (decided by the product owner on 2026-12-07, research R33). During the install request,
      the Sync API reads the metadata of each locked wheel from the index: the PEP 658 metadata file, or the wheel
      itself when a mirror does not serve that file. It checks a metadata file against the hash that the index gives
      for that file, and a downloaded wheel against the hash of the lock. It stores the requirements of each library
      with its version for the checks of FR-015 and FR-027, and keeps no wheel. Step 28 adds the check of the stored
      requirements on each worker.
      This also checks that every locked file exists for both processor types, so an install needs the index to be
      reachable. The Sync API therefore reads the package index settings from this step, not from step 32.
    - The size limit of a stored source (FR-091). The alpha has `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES` with a
      default of 16 MiB for a source archive (`source_archive.py:99`); the name and the default are not decided.
    - The settings: each sync worker reads the index address (`INFRAHUB_SYNC_RUNTIME_INDEX_URL`), the additional
      indexes, the optional netrc file and the proxy variables from its own environment, and the Sync API reads the
      proxy variables and the certificates for `git` (FR-065, FR-066, FR-068, FR-073, FR-073a). The names of the
      setting of the additional indexes and of the netrc setting are not known. These settings replace the build
      settings that step 27 removes.
    - The worker reads the stored source from the product store, checks its SHA-256, runs `prepare_directory`,
      writes the manifest and publishes by atomic rename (FR-030c). A run compares the digest with the manifest
      before the import (FR-027).
    - The run check refuses a version in four cases (decided on 2026-12-07): the running Sync is outside its
      `sync_versions` range; a carried library requires a provided library at a version that Sync does not satisfy;
      the adapter carries a library that Sync provides; and `adapter-library-missing`, a carried library requires a
      library that Sync does not provide and the adapter does not carry (`libraries.py:562-567`, research R33).
    - The Sync API keeps the installed Infrahub adapter on a disk volume of its own that allows execution, of the
      same kind as the volume of `sync-worker` (default, to confirm during implementation). The volume is added in
      this step; the Sync API installs the Infrahub adapter there from step 32.
    - The run fetch route of the alpha and its client go (`credential_routes.py:197`, `credential_actions.py:635`,
      `credential_client.py:299`), so a run never causes a fetch from Git (FR-030).
    - A run records the commit SHA and the SHA-256 of the lock (FR-023).
    - The tables change as record 0067 describes; a development stack needs empty volumes.

    Until the workspace exists, the step is tested with one lock for each project (spec.md, Dependencies).
27. **Remove the build worker.** It has no caller after step 26. The service `sync-build-worker`
    (`docker-compose.yml:413`, `development/docker-compose.yml:382`), its work pool, `--role build`, the build jobs
    and their tables, `build_release_claims`, the build process, the build settings, the build events,
    `GET /adapter-builds/{id}`, `adapters build-status`, the build job panel, and the route that released the token
    to a build job (`credential_routes.py:213`, `credential_client.py:247`). `adapters build`
    goes with `build.py`. After this step the token of an adapter source never leaves the Sync API (FR-069,
    principle VI). Covers FR-045, FR-046, FR-068c, FR-074, FR-081, FR-088.
28. **Add the pre-heat and the readiness.** The install transaction sends `NOTIFY`. Each sync worker keeps one
    `LISTEN` connection, in a thread or a child process as the handoff proposed, and reads all active versions at its
    start and after each reconnection; with SQLite, at its start only (FR-094). The pre-heat runs outside the event
    loop of the worker: `uv` runs through `run_in_process_group` (`process_group.py:68`), which waits without giving
    control back, and the alive file of `run_with_alive_file` (`worker.py:626`) must keep its timer (handoff,
    "Pre-heat"). Each worker records the versions it has ready and its last error; the health page and `adapters show`
    give the count of workers (FR-016, FR-034a, FR-095). The disk volume replaces the tmpfs of 512 MiB
    (`docker-compose.yml:385`), with the `uv` cache on the same volume (FR-030a). When a worker installs a version,
    by pre-heat or for a run, it reads the `METADATA` of the installed wheels, which match the hashes of the lock,
    and compares the requirements with the requirements that the Sync API stored. A difference refuses the version
    on that worker and is reported as a pre-heat error is (decided on 2026-12-07, research R33).
29. **Add the eviction on the workers.** The pre-heat removes installed directories of versions that are no longer
    active and not leased, and the directories that a stopped install left (`sweep_private_directories`,
    `unpacked_copies.py:147`). It never removes an active version (FR-030c). Whether the `uv` cache is pruned is not
    decided; the handoff proposed to prune what no active version uses ("Cleanup").
30. **Add the removal of stored sources.** The expiry task removes the stored source of a version that is not
    active and that no unfinished run uses, and keeps version rows, history rows and the run's record of the
    version, the commit and the lock SHA-256 (FR-096). At the head of the branch, `sync:expiry` is the actor of
    removals inside an install transaction (`expire_versions`, `adapter_installs.py:642`), not a task that runs on
    its own. A version whose last unfinished run ends after the install needs a later trigger. The plan proposes
    the reconcile loop of the Sync API (`infrahub_sync/service/app.py:535-564`); the sources do not name one.
31. **Add bootstrap of the official source, the release list and the migration.** The release list in the Sync
    package (FR-032a). On a new deployment, bootstrap registers `opsmill/infrahub-sync-adapters` (FR-031). At each
    start, the migration installs the listed version of an official adapter whose active version cannot run, and never
    replaces an adapter from another address or directory (FR-032, SC-023). A start that cannot reach Git or the index
    logs, completes, shows the pending install with its cause, and tries again at an interval that is not decided
    (FR-097). The CI check of the release list with `version_causes` (FR-098, SC-021). On the Adapters page, "Add the
    OpsMill repository" saves `opsmill/infrahub-sync-adapters` (FR-087). While the repository is private, bootstrap
    and its tests need a stored token (spec.md, Open Questions). The install of the Infrahub adapter at bootstrap is
    tested in step 32, because that adapter does not exist in the adapters repository yet. Bootstrap installs it on
    the disk volume of the Sync API that step 26 adds (default, to confirm during implementation).
32. **Move the Infrahub module and `genericrestapi` out, and remove the adapter projects of this repository.**
    Depends on `opsmill/infrahub-sync-adapters` holding the Infrahub project and `genericrestapi` as a member, and on
    the member rule of `lock.py` (brief). Then:
    - bootstrap installs the Infrahub adapter at the listed commit, and every plan and sync is refused until that
      install succeeds (FR-031, FR-097);
    - the four uses load the installed Infrahub adapter; the Sync API installs and pre-heats it for branch review,
      with the same package index settings as the sync workers (FR-002, FR-026, FR-068, FR-092). The Sync API
      keeps its installed directory on its own disk volume with execution allowed (default, to confirm during
      implementation). FR-030a names the volume of the sync worker only, and at the head of the branch only the worker
      has a mount that allows loading compiled code (`docker-compose.yml:373-376`);
    - verify, apply and resume load the version that the plan recorded, and apply is refused with a message that
      asks for a new plan when that version cannot run (FR-093);
    - `SYNC_ADAPTER_NAMES` and the skip of the Sync package adapters go; `infrahub_sync/adapters/` is emptied
      (FR-076, SC-007);
    - `adapters/`, `trigger-adapter-release.yml`, the adapter part of `workflow-publish.yml` and the CI job `adapters`,
      and the invoke tasks `adapters.lock`, `adapters.build-all` and `adapters.publish-local` go. The parity tests of
      SC-002 then run against the projects of the adapters repository; how is not decided.

    *Status on 2026-12-08:* the last item is done, and `genericrestapi` left the Sync package (T284, T282 in part).
    The parity tests move to `opsmill/infrahub-sync-adapters` (T279); that repository does not hold them yet. The
    Infrahub module and the four uses stay as they are: T276 to T278, T280, T281 and T283 are blocked, and T282 is
    open.
33. **Update the documentation and the development stack.** The adapter pages, the deployment pages (the egress of
    the Sync API, the index settings, the netrc file and who can read it, the volume, the SBOM that does not cover
    adapters, the known risk of FR-092), the CLI and HTTP references, `AGENTS.md`, and the author guide (FR-078,
    FR-080). In the release Compose file and the development stack, `sync-api` gets a disk volume of its own that
    allows execution, for its installed Infrahub adapter, of the same kind as the volume of `sync-worker` (default,
    to confirm during implementation). The development stack loses `sync-build-worker`, `package-index`,
    `package-index-server` and the secret `build-netrc` (`development/docker-compose.yml:382`, `:427`, `:457` and
    `:485`). What `invoke dev.demo` and `infrahub-sync demo prepare netbox` install is not decided (FR-083, spec.md,
    Open Questions). *Status on 2026-12-08:* the stack has no Git server; `invoke dev.demo` installs `adapters/netbox`
    of `opsmill/infrahub-sync-adapters` at a pinned commit (T285).

### Requirements without a step of their own

- FR-030b (the log line of loading) changes with step 26.
- FR-057 (the history) changes with steps 23, 26 and 31.
- FR-072 (deletion of an adapter source): whether a deletion is refused while an active version or the release list
  names the source is not known.
- FR-100 (the amendments of principles III and VI) is done: constitution 3.0.0, records 0067 and 0069.
- FR-047, FR-048a and step 2 of FR-098 are work in `opsmill/infrahub-sync-adapters`.

## Risks of the handoff, and how the plan treats each

From [handoff-2026-12-05.md](./handoff-2026-12-05.md), "Risks".

- **Index passwords on sync workers.** Adapter code runs in the process that holds the database address, the S3
  secret, the Prefect authentication string, the worker token and the released credentials (`flow.py:1211` and
  `:1228-1232`; the strict expected failures of `tests/service/test_flow_adapter_loading.py:275-280`). Treatment:
  the documented default is an index or proxy with no password, and the documentation states that any installed
  adapter can read the netrc file (FR-068, FR-080, principle VI). Isolation stays deferred to the runner of spec 032.
  The Sync API now reads the same file (FR-092), so an installed Infrahub adapter can read it there too.
- **No trusted reference for the installed files.** Treatment: the local manifest (FR-030c, research R28). It finds
  a partial, stopped or damaged directory. It does not protect against an installed adapter that rewrites both the
  directory and the manifest; record 0070 states that this is narrower than the check of record 0061. What a run
  does after it finds a difference is not known.
- **Adapters after a Sync upgrade.** Treatment: the release list, the migration at a start and the four steps of a
  release with the CI check (steps 31 and 32, FR-032, FR-098). Two limits stay: each release that changes a
  provided library needs the maintained adapters locked again and tagged first, and an adapter that OpsMill does not
  maintain stays refused until an administrator installs a version that can run.
- **Errors found by `uv` instead of the install.** Treatment: the pre-heat finds an index that lacks a locked file
  or cannot be reached before a run does, and the readiness shows it (FR-095). Since the decision of 2026-12-07
  (research R33), the install also checks that every locked file exists for both processor types.
- **Runs depend on the index.** Treatment: the pre-heat, and the disk volume that keeps installed directories
  across a restart (FR-030a, FR-094, research R30). A worker with a new volume still needs the index before its
  first run.
- **One workspace lock for every maintained adapter.** Outside this plan (brief). The trial of 2026-12-07 resolved
  one lock for ten projects without the provided libraries held at their versions (research R32). Step 26 is tested
  with one lock for each project. The member rule of `lock.py` (`lock.py:71`, `:419-438`) is a dependency of step 32.
- **One checksum for each name and version.** Decided: an install of the same name and version with another
  checksum is refused with `409 adapter-version-exists` (FR-014). Treatment: no change to the rule of
  `adapter_versions.py`.
- **Libraries stay shared with Sync.** Unchanged: adapters run in the interpreter of Sync, so the library check stays
  (research R31). One environment for each adapter needs the deferred runner of spec 032.

### Risks found in this revision

- **The ranges of carried libraries at install.** The run check reads `version.libraries`, which `stored_libraries`
  (`infrahub_sync/adapter_files/libraries.py:408`) builds from the `Requires-Dist` of installed wheels, and
  `uv.lock` records no ranges. Decided on 2026-12-07: the Sync API reads the wheel metadata from the index during the
  install (step 26, research R33). An install now fails when the index cannot be reached.
- **A fourth library cause.** `adapter-library-missing` (`libraries.py:67`) stays a cause of refusal, the fourth
  case beside the three of FR-015 and FR-027 (decided on 2026-12-07, research R33). The spec names three cases.
- **The Sync API reaches the network.** The service that holds the encryption key and every stored credential
  fetches from addresses that administrators register, and from the package index for the Infrahub adapter (record
  0067, FR-092). The operator documentation describes the egress (FR-080).
- **The Sync API imports the installed Infrahub adapter** for branch review. Accepted by the product owner as a
  known risk, for now (FR-092, record 0069).
- **The installed Infrahub adapter in the Sync API.** The default is a disk volume of its own that allows
  execution, of the same kind as the volume of `sync-worker` (default, to confirm during implementation; steps 26,
  31 and 33).
- **The digest on each run.** For `msgraphsync` it takes 0.6 s with a warm page cache and up to 1.3 s with the page
  cache cleared (R34). Step 26 measures the digest and the import together against SC-008.
- **The alpha deployments.** What a deployment of 3.0.0a6, or of 3.0.0a7 if it is published, does at its first start
  with this release is not known (spec.md, Open Questions). *Decided on 2026-12-07 (T268), not confirmed by the
  product owner, and recorded on 2026-12-07 (chunk 11):* no migration code. 3.0.0a6 and 3.0.0a7 (published from
  `a14806269` with no tag) create the same 24 tables and no adapter table. A test opens a database of that shape with
  this build, on SQLite and on the PostgreSQL emulator, and installs an adapter version into it with its adapter
  source, its receipt and its event (`tests/product_store/test_adapter_start.py`): the start adds the adapter tables
  and replaces the check of the receipts by its name, as for any earlier build. The remaining risks:
    - the configurations and schedules of such a database name adapters that it does not have, so each run is
      refused with `adapter-not-installed` until an administrator installs the adapters;
    - a real PostgreSQL server was not used: the test reads statements of the PostgreSQL store of 3.0.0a6 on the
      emulator, which records the name of each check and does not enforce it.
- **`ipfabricsync`.** Its lock takes `urllib3-future` from its own index. How a sync worker reads that index is not
  known (FR-066, FR-082).

## Spike of 2026-12-07

Done on 2026-12-07 (T213, research R34). The time of a first install of `msgraphsync` through a proxy (handoff,
"Next steps", point 5; spec.md, Open Questions). It gives the time that an install by a run adds, which SC-008 leaves open, and the time a new worker
needs before it is ready. The handoff's other unknown, one workspace lock that covers `ipfabricsync`, belongs to the
brief; the trial of 2026-12-07 is in research R32.

## Handoff references that no longer hold

Checked at the head of `feat/git-only-adapter-alpha` on 2026-12-07, for the sections "Pre-heat", "Cleanup",
"Changes in `opsmill/infrahub-sync` by area", "Other surfaces", "Risks" and "Next steps" of the handoff:

- `development/Dockerfile`, stage `adapter-files` and its `COPY` lines 235 and 237: gone. The alpha removed the stage;
  the runtime stage writes an empty `image_adapters.json` (lines 177-178).
- `worker_download.py:306`, "a new cache for each build": the alpha added an optional kept cache, `cache_directory`
  (line 283, used at lines 307-308).
- `unpacked_copies.py:266`, `_evict_copies`: now line 320. `unpacked_copies.py:63-89`, the `flock` locks: now
  lines 65-92.
- `flow.py:1196-1211`, the stored declaration of a run: now the loading at line 1211 and `_declarations_of_run` at
  line 1227. `flow.py:1196` and `:1217`, the released credentials in the same process: now lines 1211 and 1228-1232.
- `store.py:9725`, `put_source_archive`: now line 9738. `store.py:9767`, `read_adapter_file` (section "Run"): now
  line 9780.
- `docker-compose.yml:380`, the tmpfs of 512 MiB: now line 385. `docker-compose.yml:288`,
  `INFRAHUB_SYNC_SOURCE_BUILDS`: now line 291, after `INFRAHUB_SYNC_PREBUILT_INSTALLS` at line 290.
  `docker-compose.yml:353-358`, the proxy variables of `sync-worker`: now lines 362-367.
- `credential_routes.py:177-217`, the worker route of a build job: that route now starts at line 213. Line 177 is
  the route of the credentials of a run, and line 197 is the run fetch route that the alpha added.
- `credential_client.py:246`: `release_build_access` is now at line 247.
- `declaration.py:42`, `SYNC_ADAPTER_NAMES` (section "Facts about the adapters repository"): now line 41, and the set
  holds only `infrahub`.
- `docs/docs/development/constitution.md:75-78` and "around line 157": these lines now hold the amended text of
  principles III and VI.
- `tests/service/test_flow_adapter_loading.py`, "the test at line 279": the decorator is at lines 275-279 and the
  test at line 280.

The other references of those sections hold at the head of the branch, some shifted by one or two lines:
`worker.py:83`, `:548` and `:626`; `process_group.py:68`; `worker_build.py:327`; `adapter_checks.py:54`;
`adapter_health.py:13-14` and `:87`; `adapter_bootstrap.py:272`; `lock.py:71` and `:419-436`;
`adapter_versions.py:8-13`; `adapter_routes.py:194-351`; `run_adapter_uses.py:7-9`; `worker_download.py:49-50`;
`git_source.py:57,59`; `settings.py:71-72`; the table lines of `store.py` (347-358, 366-369, 371-382, 421); and the
web interface lines `actions.ts:347,357,382` and `queries.ts:557`.

## Earlier delivery order, steps 11 to 22

*Kept on 2026-12-07 for the references of [tasks.md](./tasks.md) and [research.md](./research.md). Steps 23 to
33 replace the parts of it that the Git-only model removes. The text below is the plan of 2026-11-30 and
2026-12-02.*

Steps 1 to 10 of the earlier plan are done (tasks.md, phases 1 to 10), except the release of a signed file, which
decision F cancels. The revision is delivered in the same branch and pull request (decision G), in this order.
Each step leaves the branch working.

11. **One active version.** The tables of data-model.md for versions, the active version and the history; the
    install of a prebuilt file, the activation, the history, the removal of a kept version and the automatic
    removal. The loading step reads the active version; registration and schedules validate with it. Then the
    removal: the move, `configuration_adapters`, `configs version --adapter-version`, `configs move-adapter`,
    `adapter-version-not-recorded`, FR-033 and the code that only they use. Covers FR-013 to FR-017, FR-021 to
    FR-026c, FR-041a to FR-044, FR-051 to FR-059.
12. **The start rule and the reserved names.** Bootstrap installs, activates or adds the image's files (FR-032,
    FR-032a), reads only `/opt/infrahub-sync/image_adapters.json`, and the development list setting is removed.
    The reserved names for a prebuilt file (FR-020); step 17 applies them to a source archive and step 18 to an
    adapter source, where only a release tag of the OpsMill repository is accepted. A prebuilt file under a name
    of the image is accepted only with the option `allow_reserved_name` (`--allow-reserved-name`), recorded as
    `reserved_name_override` in the history entry and the event, with a warning; `infrahub` and `genericrestapi`
    stay refused (decision of 2026-12-01, T181). The health check and the log lines at start (FR-034, FR-034a).
13. **The signature is removed**, with its columns, key list, setting, header, codes, tests and documentation
    (decision F; T087 to T093 are cancelled).
14. **The cause codes of decision 3** (FR-030d to FR-030f), and the repair list renamed (decision 2).
15. **`genericrestapi` back into the Sync package** (FR-076). It comes after the amendment of step 18, which
    changes principle III and principle VI in one version (FR-049a, FR-049b), so this step runs after step 18.
16. **The runtime image gets `git` and `uv`** at fixed versions (FR-079).
17. **The source archive and the build job.** The source archive rules and the packing of the CLI, the build job
    table, `POST /api/adapters/install/source`, the build job flow with the download step and the build process,
    the refusal of local path dependencies, the lost worker, `adapters install DIRECTORY` and
    `adapters build-status`. The marker test of SC-012. Public package indexes only. Then the other callers of the
    one build code: `adapters build` becomes a thin caller and loses its own path, the image stage and the CI job
    `adapters` call it, and `local-projects` goes. The image stage and CI pass the `urllib3-future` isolation index
    as an additional index, so they build `ipfabricsync` too, and `adapters/ipfabricsync/pyproject.toml` loses its
    `installer-arguments`. Covers FR-045, FR-046, FR-060, FR-062 to FR-067b, FR-073 to FR-075, FR-081, FR-082.
18. **The package index setting and adapter sources.** The amendment of principles VI and III to 2.2.0 (FR-049a,
    FR-049b) in the same change as the release route for a build job; the package index setting with its additional
    indexes (FR-068; *replaced by step 22*); the adapter sources and their
    commands (FR-072, FR-072a); the read of a repository with `git` and the install from an adapter source, with
    the rule of a reserved name and `--check` as a job marked as a check (FR-020, FR-055, FR-061, FR-069).
18a. **A package index in the development stack** (FR-083, sixth session of 2026-11-30), right after the build in
    the worker (step 17) and the package index setting (step 18). A Compose profile `package-index` in
    `development/docker-compose.yml`, like the `infrahub` profile, with one service, `package-index`, that serves
    the folder `development/package-index/` (not in Git) as a static simple index over HTTPS on the network of the
    stack, and on `127.0.0.1:${PACKAGE_INDEX_PORT:-8443}` for the computer, so that an author can lock a project
    against `https://localhost:8443/simple/` with `SSL_CERT_FILE` set to the development certificate authority
    bundle. The service is the `nginx` image, named by its digest as the other images of the file, serving files that
    the task writes; it needs no new dependency of the Sync package. Its certificate is signed by a development
    certificate authority that `invoke adapters.publish-local` creates once (with `cryptography`, already in the
    development profile), for the names `package-index` and `localhost`, and puts into the certificate authority
    mount of the Sync services (`INFRAHUB_SYNC_CA_CERTIFICATES`), so that the address keeps the HTTPS rule of FR-068;
    the download step trusts that mount in every deployment (FR-073). `invoke adapters.publish-local` builds the wheels of the maintained adapter packages with `uv build
    --wheel` and a fixed `SOURCE_DATE_EPOCH`, so that the same source gives the same bytes and a lock made against
    the local index stays valid; it writes `simple/index.html` and one page for each package with the SHA-256 of
    each file. These wheels are the PyPI packages of FR-077, not adapter files, so this build does not cross FR-081.
    `tasks/dev.py` gains the profile in `ALL_PROFILES` and a flag of the `preview` and `demo` presets; `dev.demo`
    and `dev.preview` run `adapters.publish-local`, and `dev.demo` adds `https://package-index/simple/` as an
    additional index through the Sync API when it is missing. *Changed by step 22: both presets set
    `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` of the worker instead.*
19. **Release of the adapters.** The workflow that creates a release tag of one adapter in the OpsMill repository,
    publishes its package to PyPI with the mechanism that publishes `infrahub-sync` from a tag, and creates a GitHub
    release at the tag with the prebuilt adapter files attached, built with the one build code for each processor
    type of the image and with the `urllib3-future` isolation index (FR-081, FR-082); the adapter packages are also published with the
    release of the image (FR-047, FR-077). An administrator
    installs the fixed version from an adapter source of the OpsMill repository at that tag (FR-020). It needs the
    PyPI publishing set up for each package name.
20. **The decisions of 2026-11-29 that are not done.** The Python versions of the projects and
    `invoke adapters.lock` (decision 8), the guard of a bare `pytest` and of the smoke tests (decision 6), and the
    labels of `AGENTS.md` (decision 7, answer 3 of the second session, answer 4 of the third).
21. **Documentation and records.** The adapter pages, the deployment pages with the network of a build (FR-080),
    the reference, the developer guides, the public author guide (FR-078), the upgrade notes, the release notes
    rule of decision K, and the decision records.
22. **Source builds as deployment configuration** (second session of 2026-12-02, Phase 13 of
    [tasks.md](./tasks.md)). It replaces the package index setting of step 18 and the Sync API call of step 18a:
    - **The worker settings.** `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` and
      `INFRAHUB_SYNC_BUILD_NETRC_FILE`, read and checked when the worker starts, next to the other build settings
      of `worker_build_environment` (`infrahub_sync/service/adapter_build_flow.py`). A refused value ends each job
      with `adapter-build-worker-settings-invalid` (FR-068).
    - **The environments of `uv` and `git`.** `uv_environment` (`infrahub_sync/adapter_files/worker_download.py`)
      and `git_environment` (`infrahub_sync/adapter_files/git_source.py`) add the proxy variables that the caller's
      environment sets, with the bundle they already pass; the netrc entry of the host of one index goes to the
      `uv` process of that index only; the redaction covers the proxy values. A test runs both programs through a
      local proxy (FR-073, FR-073a).
    - **Prebuilt-only mode.** `INFRAHUB_SYNC_SOURCE_BUILDS` in `infrahub_sync/service/settings.py`, checked with the
      other settings at start; the refusal of the two install routes from a source, a check included; the refusal
      of the release route for every job; `source_builds` in `GET /api/me`; the CLI refusal before an upload and
      `whoami` (FR-055, FR-068a, FR-068b).
    - **The removal** of the package index setting: its routes, commands, store code, two tables, events, resource
      kinds and the index fields of the release, with the amendment of principle VI (proposed 2.3.0) in the same change
      (FR-049c, FR-069, FR-072a).
    - **The dedicated build worker** (decided by the product owner later on 2026-12-02, FR-068c). Build jobs become
      flow runs of a second deployment of the service flow, bound to the work pool of
      `INFRAHUB_SYNC_BUILD_WORK_POOL`, which bootstrap creates (`orchestration.py`, `deploy.py`, `bootstrap.py`).
      The worker command takes `--role sync` or `--role build`, and each role admits only its own deployment
      (`worker.py`); a `sync` worker with a build setting refuses to start. The liveness reconciler reads the build
      pool for build jobs. The operator Compose file, the development stack and the Kubernetes documentation get a
      build worker service; the chart of `opsmill/infrahub-helm` follows in that repository. With no build worker,
      a build job ends `adapter-build-not-taken`, as today.
    - **The development stack**: the `preview` and `demo` presets set `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` of the
      build worker (FR-083).
    - **The Adapters page** in prebuilt-only mode (FR-090a).
    - **The documentation**: the Compose and Kubernetes examples of FR-080, the user pages, the CLI reference and
      `AGENTS.md`.

No open question of spec.md blocks a step after the fifth session of 2026-11-30. The question that the second
session of 2026-12-02 opened (whether adapter code of a run may read the build network values) is answered in the
same session: a dedicated build worker holds them.
