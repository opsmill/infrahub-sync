# Implementation Plan: Maintained adapters are registered, not built into Sync

**Branch**: `031-registered-adapters` | **Date**: 2026-11-24, revised twice on 2026-11-30 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `dev/specs/031-registered-adapters/spec.md`

## Summary

The maintained source adapters leave the `infrahub_sync` package. Nine become standalone projects under
`adapters/<name>/` with their own versions; `genericrestapi` returns to the Sync package as a provided library,
next to the Infrahub adapter (FR-076). An adapter file is one zip archive with the adapter's package, a JSON
capability declaration, and the libraries that Sync does not provide. A run loads the file: the process of the run
downloads it, verifies its checksum, unpacks it (or verifies a kept unpacked copy) and appends it to its own import
path before the first adapter import.

The revision of 2026-11-30 ([spec.md](./spec.md), the two sessions of 2026-11-30) changes how a version reaches
the runs:

- Each adapter has one active version. A configuration names an adapter, and every run loads the active version.
  The per-configuration adapter version, the move and the setting of an adapter version on a new configuration
  version are removed.
- An administrator installs a version from a source archive, from an adapter source (a Git repository recorded
  with an optional token) or from a prebuilt file. The install validates the configurations that name the
  adapter, makes the version active, and warns with the configurations that are not valid. `adapters activate`
  makes any kept version active with no build. Sync keeps the files of the five most recent versions and of the
  active one, and a history of each install and activation.
- The Sync API stores a source and never builds. A worker builds it in a build job: it reads the repository with
  `git`, installs the wheels of the lock with `uv` from the main and additional indexes that its build network
  settings name, checks each SHA-256, and then a
  build process with no network copies the libraries and the adapter's package into the file. No code of the
  project runs.
- Revised on 2026-12-02 (second session of [spec.md](./spec.md)): the build network is deployment configuration.
  The worker reads the package indexes, the netrc file of their user names and passwords, the proxy and the
  certificates from its own environment, and passes them to `uv` and `git`. The Sync API gets a prebuilt-only mode
  (`INFRAHUB_SYNC_SOURCE_BUILDS=false`), and its package index setting is removed (step 22).
- A start installs and activates the version that the image carries when an adapter has none active, or when the
  active one cannot run under this release; otherwise it adds the image's version as a kept version.
- The signature is removed. The names of the adapters that the image carries are reserved.
- One build code makes every adapter file: the build job of the worker, the image build stage, CI and
  `infrahub-sync adapters build`, which makes a prebuilt file for a site with no network (fourth session of
  2026-11-30). An adapter whose own package holds compiled code is not supported in 3.0.
- OpsMill publishes the maintained adapters to PyPI as `infrahub-sync-<name>`, so that an author can extend one
  under a new name, and attaches the prebuilt file of each adapter release to a GitHub release at its tag. A public
  guide for adapter authors is written.

Decisions and their reasons are in [research.md](./research.md); R25 holds the revision, and its last section the
changes after the second session. The critique of 2026-11-24
([critiques/critique-2026-11-24.md](./critiques/critique-2026-11-24.md)) changed the design of the move, which
this revision removes.

## What stays, what is removed, what is new

Stays, as built in phases 1 to 10 of [tasks.md](./tasks.md):

- the adapter projects, the adapter file, its declaration and its checks;
- the loading step of a run (research R10), which now reads the active version, and the verified unpacked copy
  (R24);
- the cause codes of a run, the failure type `adapter_unavailable`, and the rule that no adapter refusal counts
  toward the stop of a schedule;
- the storage of files and rows (R6, R7), the validation rows and `run_adapter_uses`;
- the image stage that builds the files of the projects, the CI job `adapters`, the command `adapters build`, and
  the parity tests of plans (each now calls the one build code of FR-081);
- the retirement of the direct Prefect flow (phase 10).

Removed: the move and its route, `configuration_adapters` and its readers, the signature columns of
`adapter_versions`, `configs version --adapter-version`, `configs move-adapter`, the refusal
`adapter-version-not-recorded` and the report of configurations with no adapter version (FR-033), the registration
route, the signature with its key list, `maintained_adapters.json`, `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS`,
`adapters/release-lock.json`, `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST`, the project `adapters/genericrestapi/`, the
build path of `adapters build` through `uv export`, `uv build` and the build backend, its load check, the option
`local-projects`, and the support for adapters with compiled code of their own.

New: the active version, the install from three kinds of source, the activation, the history and the kept files,
the build job with its download step and its build process, the adapter sources, the build network settings of
the worker and prebuilt-only mode (which replace the package index setting on 2026-12-02), the release route for a
build job, the reserved names, the start rule, four cause codes of a run or a build job
(`adapter-not-installed`, `adapter-unpack-dir-error`, `adapter-declaration-unreadable`,
`adapter-build-worker-lost`), the health check without sign-in, `git` and `uv` in the runtime image, the PyPI
and GitHub release workflow of the adapters, and the author guide.

## Technical Context

**Language/Version**: Python 3.11–3.13 for the service (the Sync API, the worker and the build of a worker). The
CLI and the client also run on 3.10 until the Python 3.10 profile is removed (spec.md, session 2026-11-29). The
adapter projects declare Python 3.11 to 3.13 (FR-048a). Adapter files with compiled code are built for
CPython 3.13, the Python of the image. The build code takes a target (the processor type and the Python
version): a worker builds for its own platform and Python; `adapters build`, the image stage and the release
workflow name theirs.

**Primary Dependencies**: FastAPI, Pydantic, Typer, HTTPX, boto3, `packaging`, `cryptography` (the encryption of
stored credentials, reused for the tokens of adapter sources); `netrc` and `tomllib` of the standard library
for `uv.lock`. The runtime image gains the `git` and `uv` programs at fixed versions (FR-079); no Git library is a
Python dependency. Removed from the Sync package: `pynetbox`, `pynautobot`, and the extras `ipfabric` and
`slurpit`. `prometheus-client` stays in the Sync image, because Prefect requires it (product owner decision,
2026-11-26).

**Storage**: the product store on SQLite (tests, local) and PostgreSQL (service). The tables of this branch change
shape; `configuration_adapters` is dropped; five new tables ([data-model.md](./data-model.md); the two tables of
the package index setting are removed on 2026-12-02). The tables of the
base branch, `stored_credentials` included, stay untouched. The object store: the namespaces `adapters/` (files) and
`adapter-sources/` (source archives).

**Testing**: pytest unit tier (`uv run invoke tests.tests-unit`) for the core; one pytest run for each adapter
project with its own lock; the parity tests of [quickstart.md](./quickstart.md) scenario 2; the image tests under
`tests/image/`; the development stack for the install, the activation and the build job. A test adapter project
whose build backend and modules write a marker file proves SC-012. A test package index in a directory serves the
download step offline.

**Target Platform**: Linux server, `linux/amd64` and `linux/arm64`, for the Sync API and the worker. The CLI on any
platform; `adapters build` needs `uv`.

**Project Type**: web service with a CLI client, plus nine adapter projects in the same repository.

**Performance Goals**: loading an adapter adds less than 5 seconds to the first run on a worker and less than 1
second afterwards (SC-008). An install of a prebuilt file for 40 configurations answers in one request; a build
job is waited for by the CLI.

**Constraints**:

- The Sync API never imports or runs code from an adapter file, and never builds (FR-008, FR-062).
- No code of an adapter project runs during a build of a worker (FR-064). The build process has no network, no
  credential and an empty environment; its time limit ends its process group (FR-067a).
- The token of an adapter source goes only to the address stored with it and only to the read of the repository.
  The user name and the password of an index, from the netrc file of the worker, go only to the `uv` process that
  reads that index. Neither, nor a proxy value, goes into a log, a record or the environment of the build process
  (FR-068, FR-069, FR-072a, FR-073, FR-073a).
- The child command of the worker and its admission rule do not change. Nothing is delivered through Prefect
  (FR-029).
- `apply`, `resume` and `verify` never load a source adapter, as today.
- The API stays `v3-unstable`.
- No column is added to a table that a release or `feature/v3-develop` holds (data-model.md).
- No secret, source value or file content in an event, a log or an error
  (`docs/docs/development/guidelines/secret-redaction.md`).
- The base install stays free of the service modules.
- The vendored `opsmill_prefect_extras` stays byte-identical.
- Validation gives the same findings as today for the same package (FR-012).

**Scale/Scope of the revision**: about 20 source files changed and 10 added in the core; the removal of the move,
the per-configuration version, the signature and the `genericrestapi` project with their tests; five new tables
(seven before the removal of the package index setting on 2026-12-02);
about fifteen new routes and the removal of two; four new command groups and the removal of three; the image list,
bootstrap and the runtime image; a release workflow; about 12 documentation pages and the author guide; the
constitution (principles VI and III); two new decision records and the change of three.

## Constitution Check

| Principle | Status |
| --- | --- |
| I. Read-only and dry-run by default | Pass. No new write to a destination. An install, an activation, a removal and the changes of adapter sources change Sync's own records, need the administrator level, and are explicit commands; `--check` exists for the install and the activation. A run that is not valid with the active version is refused before any read. |
| II. Sync idempotency and safety | Pass. An install is idempotent on name, version and checksum. An activation of the active version is refused with no change. A build job that fails changes no active version. |
| III. Adapter symmetry and pattern consistency | Crossed, to be amended (FR-049b). The amended principle names the Infrahub adapter as the one adapter of the Sync package; FR-076 brings `genericrestapi` back there. Principle III is amended in the same change as principle VI, one version 2.1.0 to 2.2.0: `genericrestapi` MAY be part of the Sync package, as a base that other adapters build on (third session of 2026-11-30). *Done: record 0064, constitution 2.2.0 (chunk 9 of Phase 11).* |
| IV. Type safety and explicit contracts | Pass. The declaration, the file, the source archive and the routes have written contracts and Pydantic models. |
| V. Test discipline | Pass. One refusal test for each cause code, a test for each build job cause, the marker test of SC-012, and the tests of each adapter in its project. |
| VI. Security, secrets, and input boundaries | Crossed, to be amended (FR-049a): a third exception, version 2.2.0, for the access values of adapter sources and of the package index setting, in the same change as the first code that releases such a value (*done: record 0064, constitution 2.2.0, with the worker route of a build job*). The other answers: administrator level, no code of a project run during a build, a build process with no network and no credential, checksum verification at each run, no code run in the Sync API, archives validated before they are unpacked, values encrypted with the key of stored credentials and sent only to their stored address. Stored credentials stay for syncs only. Revised on 2026-12-02 (second session): crossed again, to be amended (FR-049c): the third exception is narrowed to the token of an adapter source, with the proposed version 2.2.1 to 2.3.0 that a maintainer confirms, in the change that removes the package index setting (step 22); the proposed text is in task T198. |
| VII. Simplicity and maintainability | Pass. One build path: the build code of the worker is the only build code, with four callers (the build job, the image stage, CI and `adapters build`). No Python dependency is added: `git` and `uv` are programs of the image. |

**Complexity Tracking**:

| Violation | Why Needed | Simpler Alternative Rejected Because |
| --- | --- | --- |
| Principle III: adapters outside `infrahub_sync/adapters/` | An adapter release must not need a Sync release (decision of the product owner) | Keeping the adapters in the package and adding a second route for others (pull request #445) leaves two routes and keeps the tie between releases |
| Principle III: `genericrestapi` back in the Sync package | A source build refuses local path dependencies (FR-075), and `webex` and `peeringmanager` are built on it | Publishing it to the package index as a library of its own; the product owner chose the Sync package |
| Nine projects with nine locks, not one workspace | Vendor clients conflict with each other and with the service profile | One lock cannot resolve `ipfabric` with the service profile |
| Principle VI: access values released to a build job | A private repository needs its token (second session of 2026-11-30). Since the second session of 2026-12-02, the user name and password of a mirror are deployment settings of the worker, not released values | No access values: a private repository could not be used for a source build |

## Project Structure

### Documentation (this feature)

```text
dev/specs/031-registered-adapters/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── adapter-file.md
│   ├── http-api.md
│   └── cli.md
├── checklists/requirements.md
└── tasks.md
```

### Source Code (repository root)

What stays, what is removed and what is new in the revision. Paths that the revision does not touch are not
listed.

```text
adapters/<name>/                           # stays; requires-python becomes >=3.11,<3.14 (FR-048a)
adapters/genericrestapi/                   # removed: back into infrahub_sync/adapters/ (FR-076)
adapters/webex/, adapters/peeringmanager/  # import genericrestapi from the Sync package
adapters/release-lock.json                 # removed (decision F)

infrahub_sync/
├── adapter_signing_keys.json              # removed (decision F)
├── maintained_adapters.json               # removed (decision F)
├── adapters/
│   ├── infrahub.py, infrahub.adapter.json # stay
│   └── genericrestapi.py, genericrestapi.adapter.json   # back (FR-076)
├── adapter_files/
│   ├── declaration.py, archive.py, libraries.py, loading.py, unpacked_copies.py   # stay
│   ├── signature.py                       # removed
│   ├── build.py                           # becomes a thin caller of the build code; the path through uv export,
│   │                                      #   uv build, the build backend, the load check and local-projects goes
│   ├── lock.py                            # new: read uv.lock as TOML, walk the requirements for the target
│   ├── source_archive.py                  # new: the rules of the source archive; the packing of the CLI
│   ├── worker_download.py                 # new: the download step (uv pip install of the locked wheels)
│   ├── worker_build.py                    # new: the build process (copy, dist-info, archive; no network)
│   ├── git_source.py                      # new: read a tree at a commit with the git program
│   └── image.py                           # writes /opt/infrahub-sync/image_adapters.json only (decision 4)
├── product_store/
│   ├── adapter_versions.py                # stays, without the signature columns
│   ├── adapter_moves.py                   # removed
│   ├── adapter_installs.py                # new: active version, install, activation, history, warning,
│   │                                      #   automatic removal
│   ├── adapter_builds.py                  # new: build jobs
│   ├── adapter_sources.py                 # new: adapter sources (encrypted token); the package index setting
│   │                                      #   is removed on 2026-12-02 (step 22)
│   └── store.py                           # new tables; configuration_adapters dropped; registration and
│                                          #   schedules validate with the active version
├── service/
│   ├── adapter_routes.py, adapter_actions.py, adapter_models.py   # install, activate, history, removal of a
│   │                                      #   kept version, build jobs, adapter sources; prebuilt-only mode
│   ├── adapter_move.py                    # removed
│   ├── adapter_build_flow.py              # new: the build job in the worker, then the install
│   ├── adapter_bootstrap.py               # the start rule (FR-032); the development list setting removed
│   ├── bootstrap.py                       # docstring: a start now activates adapter versions (decision E)
│   ├── credential_routes.py, credential_actions.py   # new release route for a build job
│   ├── flow.py                            # the loading step reads the active version
│   ├── failure_cause.py                   # repair list renamed; new cause codes
│   ├── health.py, adapter_health.py       # counts without sign-in; names with sign-in (decision 5)
│   ├── schedules.py                       # waiting_for_adapter_action
│   └── settings.py                        # the time limit and source size settings; two settings removed;
│                                          #   INFRAHUB_SYNC_SOURCE_BUILDS and the build network of the worker
├── cli_adapters.py                        # install, activate, history, build-status, sources;
│                                          #   register, move and package-index removed
└── cli.py                                 # configs version --adapter-version and configs move-adapter removed

tests/                                     # tests of the move, the per-configuration version and the signature
                                           #   removed; new tests for each part above
tests/fixtures/adapter_projects/marker/    # new: a project whose build backend and modules write a marker
development/Dockerfile                     # git and uv in the runtime stage; the list at /opt/infrahub-sync only
development/docker-compose.yml             # INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST removed; profile package-index
development/package-index/                 # new, not in Git: the wheels and the simple index of publish-local
tasks/adapters.py, tasks/dev.py            # adapters.publish-local; the package-index profile in the presets
.github/workflows/                         # tag one adapter, publish it to PyPI with the mechanism of
                                           #   infrahub-sync, attach its prebuilt file to a GitHub release; the
                                           #   CI job adapters builds with the build code
pyproject.toml                             # addopts runs only offline tests (decision 6)
AGENTS.md                                  # labels of the adapter commands (decision 7, answer 3)
docs/docs/                                 # adapters, deployment (network of a build), reference, developer
                                           #   guides, and the public author guide (FR-078)
docs/docs/development/constitution.md      # principle VI (2.2.0) and principle III (FR-049a, FR-049b)
dev/adr/                                   # 0062, 0063; 0060 superseded; 0058 and 0061 changed
```

**Structure Decision**: the core keeps its single-package layout. Everything about the file, the source and the
build is in `infrahub_sync/adapter_files/`. The build job flow is a module of `infrahub_sync/service/`, because it
runs in the worker and writes the product database.

## Delivery order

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

## Risks

- **The image and CI move to the one build code.** The files of the maintained adapters change when the image stage
  stops running the build backend: the `*.dist-info` of each adapter is written by the build code. The parity tests
  of plans (SC-002) check that the plans do not change.
- **The network boundary.** Only the download step and the read of an adapter source reach the network; Sync does
  not limit the network of the deployment, which is the job of the operator (FR-080).
- **The proxy and the `uv` version of the image.** That `uv` reads `HTTPS_PROXY`, `HTTP_PROXY` and `NO_PROXY` was
  checked in the uv 0.12.9 program, not in uv's documentation, and the image pins uv 0.9.7 (research R26). The test
  of step 22 runs the pinned `uv` and `git` through a local proxy.
- **`NO_PROXY` of the worker.** Python clients of the worker and of its runs that read the proxy variables use the
  proxy too, because a run inherits the worker's environment; which clients do is not known (the client of the
  credential route of a run sets `trust_env=False`). A `NO_PROXY` that does not name the Sync API, the object store,
  the orchestrator and the sources and destinations of syncs sends those requests through the proxy. The examples
  of FR-080 name them.
- **The tools of the runtime image.** `git` and `uv` add two programs to the image, with their own security fixes
  to follow.
- **`ipfabricsync`.** Its lock needs the `urllib3-future` isolation index for one library. The image stage and CI
  pass it as an additional index; a deployment adds it to `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` of its workers
  only to build `ipfabricsync` from source (FR-082). If that index stops serving the locked wheel, the image build fails: the SHA-256 of the lock
  binds the file, so no other file can take its place.
- **Reserved names and forks.** GitHub serves the commits of forks through the address of the parent repository,
  so a reserved name is accepted only at a release tag of the OpsMill repository, never at a commit identifier. A
  test proves that a commit identifier is refused for a reserved name. A prebuilt file under a reserved name needs
  the explicit option `allow_reserved_name`; Sync does not check where that file comes from, and the history
  entry and the event record that the administrator took its origin on trust (decision of 2026-12-01).
- **PyPI publishing.** The release workflow cannot publish until an administrator of PyPI sets up each package name.
- **Memory.** The cached archives and the unpacked copies live in memory-backed space (research R10, R24). A build
  job adds the installed wheels of one build.
- **Compiled code in scratch space.** Unchanged (research R23); the release Compose file gives the worker one mount
  that allows it.
- **The web interface.** The generated API types change. A page for adapters is not planned here.
