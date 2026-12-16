# 67. Adapters are installed from Git and stored in the product store, with no build worker and no adapter file

**Status**: Accepted; amended by [ADR 0073](0073-an-adapter-lock-may-take-another-directory-of-the-same-repository.md); amends [ADR 0066](0066-built-in-roles-grant-the-operations-of-an-account.md)
**Date**: 2026-12-07 (decided on 2026-12-05 and 2026-12-07), amended 2026-12-08 (see [Amendment, 2026-12-08](#amendment-2026-12-08-what-the-implementation-changed)) and 2026-12-09 (see [Amendment, 2026-12-09](#amendment-2026-12-09-a-directory-source-replaces-workspace-members))
**Source**: `dev/specs/031-registered-adapters/spec.md` (Clarifications, sessions of 2026-12-05 and 2026-12-07),
`dev/specs/031-registered-adapters/handoff-2026-12-05.md` ("Amendments of the constitution and records needed",
"Risks", "Security of the whole", "Migration"), `dev/specs/031-registered-adapters/brief-adapters-workspace.md`

Supersedes records 0058 and 0065. Supersedes record 0063 in part. Supersedes records 0061 and 0064 in part,
together with records 0069 and 0070.

This record is the written proposal and the migration plan that the Governance section of the constitution
requires for the amendment of principle VI. Record 0069 is the proposal for the amendment of principle III. Both
amendments are made in one change and set the constitution version to 3.0.0.

## Context

Records 0058, 0063, 0064 and 0065 made an adapter a registered file:

- A dedicated build worker took a build job, read the source from Git, downloaded the locked wheels and packed
  them into a zip archive, the adapter file.
- The Sync API stored the file in S3, and a run unpacked it and checked it against its SHA-256.
- The image carried a file for each maintained adapter, and a site with no network installed a prebuilt file
  that an adapter release attached.
- The package index settings and their user names and passwords were given to the build worker only, a worker
  that runs no sync. The Sync API released the token of an adapter source to the worker of a build job.

On 2026-12-04 the question was asked why `uv`, with its cache and `uv.lock`, is not enough. The product owner
decided on 2026-12-05 to remove the build worker and the adapter file, and answered the open questions of that
decision on 2026-12-07.

## Decision

- **No build worker and no build process.** The service `sync-build-worker`, its work pool, the `build` role of
  the worker, the build jobs and the build process are removed.
- **No adapter file.** No zip archive is built, stored in S3 or attached to a release. `adapters build`,
  `adapters install --file` and `--allow-reserved-name` are removed. The reserved adapter names are removed.
- **An install always names an adapter source.** An install names an adapter source, a tag or a full commit,
  and a directory. `adapters install DIRECTORY`, the upload routes and the zip panel of the web interface are
  removed. Every installed version has a commit SHA and a repository address.
- **The Sync API fetches the source once, during the install request.** No job, no claim and no worker route
  are used. Runs and pre-heat never contact Git. The token of an adapter source never leaves the Sync API.
- **The source is stored in PostgreSQL.** Each version has one row, written in the same transaction as the
  version row and the history entry. The row holds:
    - the adapter directory;
    - the root `pyproject.toml` and `uv.lock` of the workspace;
    - the workspace members that the adapter uses.

  The row holds no wheels. A size limit refuses an install whose source is too large. No adapter object is
  written to S3.
- **Each sync worker installs the locked wheels itself.** The worker reads the package index from its own
  settings (`INFRAHUB_SYNC_RUNTIME_INDEX_URL`). How a worker installs, checks and pre-heats a version is in
  record 0070.
- **`INFRAHUB_SYNC_SOURCE_BUILDS` is removed**, with the `source_builds` field of `whoami`. A site that allows
  no install gives no account the `manage-adapters` permission.
- **A deployment needs network access**, at least a proxy or a mirror of PyPI for downloads. Sync no longer
  supports a site with no network.
- **The maintained adapters are distributed from Git only**, from
  [`opsmill/infrahub-sync-adapters`](https://github.com/opsmill/infrahub-sync-adapters). They are not published
  to PyPI. That repository is one uv workspace; its design is in `brief-adapters-workspace.md` and is not part
  of this record. Each adapter is tagged on its own as `<name>/v<version>`, for example `netbox/v1.2.0`.
- **The lock check accepts workspace members inside the fetched tree.** A dependency whose source in the root
  `uv.lock` is `editable` or `virtual` is accepted only when:
    - the root `pyproject.toml` lists it as a member;
    - its path stays inside the fetched repository;
    - it has no build step of its own to run.

  The install copies those members as files. Every other path, directory, Git or URL source is still refused.
- **No code of the project runs before the first import.** This part of record 0063 stays.
  `uv pip install --only-binary :all:` installs wheels and runs no code of the project.
- **Sync removes what the new model leaves behind** on the workers and in the product store.

### Amendment of principle VI

Principle VI changes in three places:

- The exception for the access tokens of adapter sources keeps the storage rule: the token is encrypted with
  the key that encrypts stored credentials, and is stored with its address. The release rule goes. The token
  MUST NOT leave the Sync API: the Sync API uses it only in its own fetch of that address.
- The user names and passwords of package indexes move from the build worker to the sync workers. The Sync API
  also reads the package index settings, because it installs the Infrahub adapter (record 0069). The documented
  default is a public index, or a mirror or proxy that authenticates by network. The product owner decided on
  2026-12-07 that the Sync API reads the same package index settings as the sync workers: the index address,
  the additional indexes, the optional netrc file and the proxy variables. A password is possible, read
  from a netrc secret, but is not the default. The documentation states that any installed adapter can read it.
- The Security requirements no longer name the worker route of a build job.

## Migration plan

Nothing of this model is released: 3.0 is not released, and the adapter tables are new on this branch. Record
0065 used the same reasoning to remove the package index setting with no migration.

- **Product store.** The tables `adapter_versions`, `adapter_history` and `run_adapter_uses` are not on
  `feature/v3-develop`, so they are redefined. The table `build_release_claims` and the tables of build jobs go.
  The values `image` and `file`, the `activate` action and the column `reserved_name_override` go.
- **Development stacks.** The product store refuses a database that lacks a later column, so a development
  stack of this branch needs empty volumes. Its S3 objects under `adapters/` and `adapter-sources/` go with them.
- **Deployment files.** The `sync-build-worker` service and its `INFRAHUB_SYNC_BUILD_*` settings are removed.
  An operator who set a package mirror or a netrc for the build worker sets them on the sync workers instead.
  The setting name of the netrc on a sync worker is not decided in the sources.
- **Code reused from the alpha branch.** The install of locked wheels on a sync worker
  (`infrahub_sync/adapter_files/git_runtime.py`), the directory cache with leases and
  `INFRAHUB_SYNC_RUNTIME_INDEX_URL` stay. The install on the build worker, the fetch again from Git when a worker
  lacks a copy, activation, the install at the first run only and one lock for each adapter are replaced.
- **Principle VI.** The amendment is merged before or with the change that removes the worker route of a build
  job. Until then the constitution describes code that still exists on this branch.

## Consequences

- An installed version needs no build and no file, and a run never contacts Git.
- The Sync API, which holds the encryption key and every stored credential, needs outbound access to the Git
  addresses that administrators register, and needs the proxy variables. Record 0063 said that the Sync API
  stores a source and never reaches the network for a build; that part is replaced.
- A password of a package index on a sync worker can be read by adapter code, which runs as the same user.
  Record 0065 had kept those passwords on a worker that runs no sync. It can already read the worker token and
  the database address (spec 032, `tests/service/test_flow_adapter_loading.py`).
- The signed image no longer carries the adapters or their libraries, and its SBOM does not cover them. The
  documentation states this. An SBOM built from the `uv.lock` of each adapter tag is planned in a later change.
- A missing platform wheel or hash is found at install from the lock data. An index that does not hold a
  locked file, or that cannot be reached, is found only by the pre-heat or the first run.
- A site with no network can no longer use Sync.
- When `opsmill/infrahub-sync-adapters` becomes public after the tests, a deployment needs no token to install
  a maintained adapter. When that happens is not known.

## Alternatives considered

- **Keep the build worker and the adapter file (records 0063 and 0065).** Replaced by the decision of
  2026-12-05. The sources record the question that led to it, why `uv` with its cache and `uv.lock` is not
  enough, and no further comparison.
- **A sync worker fetches from Git as a job.** It keeps the Sync API with no outbound access. The product owner
  chose the Sync API, so that the fetch happens once for each version, runs and pre-heat never contact Git, and
  the token never leaves the Sync API.
- **Store the source in S3.** The product owner chose PostgreSQL, with the source row in the same transaction
  as the version row and the history entry. No other reason is recorded.
- **The alpha branch (commit `43e1c591e`).** It stored no source, and a worker that lacked a copy asked the
  Sync API to fetch from Git again. The product owner chose the decisions of 2026-12-05 over it.
- **Keep the upload of a source directory.** Removed, so that every installed version has a commit SHA and a
  repository address.

## Amendment, 2026-12-08: what the implementation changed

The decision stands. The implementation of spec 031 changed these facts of the record:

- **The `netrc` file of a sync worker and of the Sync API.** The setting is `INFRAHUB_SYNC_RUNTIME_NETRC_FILE`.
  The Compose files mount the secret `runtime-netrc` at `/run/secrets/runtime-netrc` on `sync-api` and on
  `sync-worker`. The Migration plan said that the name was not decided.
- **The install reads the package index during the request.** The Sync API reads the metadata of each locked
  wheel for both processor types, from the metadata file of the index or from the wheel itself, and writes no
  file. An install fails with `502` when the repository or the package index does not answer, and a locked
  file that the index does not hold refuses the install. The Consequences said that a missing file or an index
  that cannot be reached is found only by the pre-heat or the first run; that is no longer the case.
- **The fetch has a fixed time limit of 600 seconds**, with no setting, which the reads of the package
  index share. The CLI waits 660 seconds for the answer of the install request.
- **The size limit of a stored source** is `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES`, 16 MiB by default. A larger
  source is refused with `adapter-source-too-large` before anything is stored.
- **Deleting an adapter source is not refused.** A version installed from it keeps running from its stored
  source. An install whose adapter source is deleted during the fetch ends with `404 adapter-source-not-found`
  and stores nothing.
- **No build code is left.** The build worker, its service, its secret `build-netrc`, `adapters build`,
  `infrahub_sync/adapter_files/build.py` and the build process of `worker_build.py` are removed. The adapter
  projects left this repository with them: they are in `opsmill/infrahub-sync-adapters`.
- **A wheel link whose file name is percent-encoded** is matched to the locked wheel. A package index can write
  the `+` of a local version as `%2B` in a link, as the index of `urllib3-future` does for the IP Fabric adapter.
  A deployment names such an index with `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`, or with
  `INFRAHUB_SYNC_RUNTIME_INDEX_URL` in place of the public Python Package Index.

## Amendment, 2026-12-09: a directory source replaces workspace members

[ADR 0073](0073-an-adapter-lock-may-take-another-directory-of-the-same-repository.md) replaces the rule
"The lock check accepts workspace members inside the fetched tree". An install accepts a `directory` source of
the `uv.lock` of the adapter when its path leaves the adapter directory, stays inside the fetched repository and
names a directory of the commit, and the directory has no build step of its own. An `editable` or `virtual`
source, which a uv workspace member gets, is refused with `adapter-source-local-path`. The stored source holds
the files of each directory that the adapter reaches through its lock, and the checksum of the version covers
them. The body above is unchanged; where it describes workspace members, this amendment
takes precedence.
