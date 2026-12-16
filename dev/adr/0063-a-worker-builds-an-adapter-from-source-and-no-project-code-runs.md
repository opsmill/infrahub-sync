# 63. A worker builds an adapter from its source, and no code of the project runs during the build

**Status**: Accepted; partly superseded on 2026-12-07 by [ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md); the rule that no code of the project runs stays; amended by [ADR 0066](0066-built-in-roles-grant-the-operations-of-an-account.md)
**Date**: 2026-11-30, implementation notes 2026-12-01, amended 2026-12-07 (see [Amendment, 2026-12-07](#amendment-2026-12-07-an-adapter-manager-installs-from-source))
**Source**: `dev/specs/031-registered-adapters/spec.md` (Clarifications of 2026-11-30, five sessions;
FR-045, FR-046, FR-049a, FR-060 to FR-082), `dev/specs/031-registered-adapters/research.md` (R17, R25),
`dev/specs/031-registered-adapters/contracts/adapter-file.md` ("The source archive", "The build"),
`dev/specs/031-registered-adapters/contracts/http-api.md`

## Context

Before this record an adapter file was built on the computer of an author, or in the build of the Sync image,
with `infrahub-sync adapters build`. That command installs the libraries of the project's `uv.lock` with `uv`,
and builds the wheel of the project with the build backend that its `pyproject.toml` names. Both are acceptable
on the computer of an author, who runs code of the project anyway. A review of that build found what makes it
unfit for a deployment:

- A project can name any address as a package index (`installer-arguments`), and the installer sends requests
  there.
- The whole environment of the process reaches `uv` and each build backend. In a deployment that environment
  holds settings and may hold secrets.
- A build backend is code of the project, and it runs as the user of the build. `uv export --locked` can run a
  build backend before it refuses a lock.
- A time limit ends the `uv` process only, not a process that a build backend started.

A deployment needs to build an adapter from its source, so that an administrator can install a fix or a new
adapter with one command and without building files by hand.

## Decision

- **The Sync API stores a source and never builds.** A source is a source archive that the CLI packs from an
  adapter project (`pyproject.toml`, `uv.lock`, the declaration and the package of the adapter), or an adapter
  source at a tag or a commit, with an optional directory. An adapter source is a Git repository that an
  administrator records with a name, an HTTPS address and an optional access token. A project without `uv.lock`
  is refused, and so is a lock that takes a library that the file would carry from a local path: the refusal names
  the dependency and says to publish it to the package index.
- **A worker builds the source as a build job.** The job has the states `waiting`, `building`, `built` and
  `failed`. After a build, the worker installs the file with the checks and the validation of any install.
  `infrahub-sync adapters install` waits for the job and prints its result.
- **No code of the project runs during a build.** The worker reads `pyproject.toml`, `uv.lock` and the
  declaration as data. A download step installs each library of the lock from a wheel with `uv`, checked against
  the SHA-256 that the lock records; installing a wheel runs no code. A build process then copies the libraries
  and the package of the adapter into the file. No build backend runs, no `uv export`, `uv build` or `uv lock`
  runs, and nothing is imported. A library that the package index holds only as a source
  distribution is refused. An adapter whose own package holds compiled code is not supported in 3.0.
- **The first import is in a run.** The build has no load check. A run loads the file through the checks that a
  run already applies.
- **The deployment names the package index.** It is a setting of the Sync API that an administrator changes:
  a main index and a list of additional indexes, each an address with an optional user name and password. The
  default is the public Python Package Index with no additional index. The operator sets the additional indexes;
  the SHA-256 values of `uv.lock` bind every file, so an additional index cannot provide another file. A project
  cannot add an index or a file location: `installer-arguments` is refused, and the `[tool.uv]` tables and
  `uv.toml` are not read. The value `none` refuses every source build and names the prebuilt file. For each
  library, the download step reads the index that the lock names for it when that address is the main index or
  an additional index of the setting; otherwise the main index, and when the main index does not hold the locked
  file, each additional index in its order. It does not rely on the order in which `uv` reads indexes.
- **Only the worker's steps reach the network.** The read of the repository and the download step reach the
  address of the adapter source and the package index with the file addresses that it returns. The build process
  receives no address, no credential and an empty environment, and its time limit ends every process that it
  started. Sync does not limit the network of the computer: limiting the network of the deployment is the job of
  the operator.
- **Access values are not stored credentials.** The token of an adapter source and the password of the package
  index setting are encrypted with the key of stored credentials, released only to the `worker` account, only for a
  build job in progress, and only for the address stored with them. They never appear in a response, CLI output,
  web page, log or record. Stored credentials stay for the sources and destinations of a sync. SSH is not
  supported.
- **The runtime image holds `git` and `uv`** at fixed versions. No Git library is a Python dependency.
- **A build job whose worker disappears ends `failed`** with its own cause code. No other worker takes it, and
  a job that no worker takes ends `failed` too. The administrator sends the install again.
- **One build code.** The build code of the worker is the only code that builds an adapter file. The build job
  of the worker, the stage of the image build that builds the maintained adapters, CI and
  `infrahub-sync adapters build` call it. `adapters build` runs it on a computer with network to make a prebuilt
  adapter file for a site with none; a prebuilt file goes through the same install, validation and history.
- **Each adapter release is distributed twice.** Its package is published to PyPI as `infrahub-sync-<name>`, by
  the mechanism that publishes `infrahub-sync` from a tag, for authors who extend it; and a GitHub release at its
  release tag carries the prebuilt adapter file, for sites with no network.

## Consequences

- A fix or a new adapter reaches a deployment from its source with one command, and the history records the
  source, with the commit SHA of a Git reference.
- A test project whose build backend and modules write a marker file leaves no marker after a build.
- Sync has one build path. The earlier path of `adapters build` through `uv export`, `uv build` and the build
  backend, its load check and the option `local-projects` are removed. The maintained adapters in the image are
  built the same way as an adapter that an administrator installs.
- An adapter project that needs compiled code of its own cannot be built, and is not supported in 3.0.
- A project must state its `version` and its `dependencies` as static values, because only a build backend
  could compute a dynamic one.
- A source build needs a worker that reaches the package index. A site with no network installs prebuilt files.
- Principle VI of the constitution allows a release of a stored credential only for a run in progress. It gets a
  third exception for the access values of adapter sources and of the package index setting, in the same change
  as the first code that releases one.
- An adapter project whose lock takes a library from another package index is built only when the caller names
  that index as an additional index. The image stage and CI do so for `ipfabricsync`, with the `urllib3-future`
  isolation index; a deployment runs the version of the image with no change and adds the index only to build that
  adapter from source.
- An adapter that extends another adapter requires it as a published package from the package index, not as a
  local project. The maintained adapters are published to PyPI for this, and the generic REST API adapter, which
  two maintained adapters build on, is part of the Sync package.

## How the decision is carried out

These points were settled while the decision was built, on 2026-12-01.

- **How a worker takes a build job.** The Sync API starts a flow run of the service deployment, as it starts a
  run, with the identifier of the build job as its only parameter and an idempotency key derived from the job.
  The admission rule of the worker reads the deployment, its entrypoint, its pull steps and the job settings of
  the work pool, and never the parameters of a flow run, so it admits the flow run with no change. No loop that
  takes `waiting` jobs exists.
    - When the orchestrator does not confirm the flow run, the Sync API answers `503 orchestration-unavailable`
      and ends the job `failed` with `adapter-build-not-taken`. A request sent again makes a new job.
    - A `waiting` job that no worker takes within three time limits of a build
      (`INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS`) ends `failed` with `adapter-build-not-taken`.
    - A `building` job whose deadline (the time of the take plus one time limit) passed by a grace period ends
      `failed` with `adapter-build-worker-lost`, also when the work pool gives no detail of its workers. The
      worker renews the deadline when it starts the install, so a slow install does not end the job as lost.
- **The flags of `uv`.** The `uv` of the image, 0.9.7, has no `uv pip download`. The download step runs
  `uv pip install --target` into a new directory, with `--no-config`, `--no-deps`, `--only-binary :all:`,
  `--require-hashes` with one `--hash=sha256:` for each wheel of the lock that the target can load,
  `--no-compile-bytecode`, and the target as `--python-version` and
  `--python-platform <machine>-manylinux_<major>_<minor>`, the C library of the image.
    - Each run of `uv` names one index only, as `--default-index build=<address>`, so `uv` reads no other. The
      libraries of one index are installed by one run; when the index does not hold one of them, each library of
      that run is installed by a run of its own, to learn which one the index does not hold.
    - The user name and the password of the index reach `uv` only in `UV_INDEX_BUILD_USERNAME` and
      `UV_INDEX_BUILD_PASSWORD`, which `uv` sends to the host of that index and not to the file host that its
      pages name. The environment of `uv` holds these two values and `SSL_CERT_FILE`, the bundle with the
      certificates of `INFRAHUB_SYNC_CA_CERTIFICATES`, and nothing else of the worker.
    - The output of `uv` is kept only after each user name and password in it is replaced.
    - `uv` writes the console scripts of a wheel and copies its `.pth` files; the build process removes both.
- **How `git` gets the token.** The token is the header `Authorization: Basic` of the user `x-access-token`,
  given as the setting `http.<address>.extraHeader`, which `git` applies to the requests below the stored
  address only. The setting reaches `git` through `GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_<n>` and
  `GIT_CONFIG_VALUE_<n>` in its environment, never on a command line, in the address or in a file.
    - Each `git` process gets an environment of its own, with nothing of the worker: `GIT_TERMINAL_PROMPT=0`, no
      system or global configuration, no credential helper, the `https` protocol only, no redirect, no hook and
      no submodule. `GIT_SSL_CAINFO` names the bundle with the certificates of `INFRAHUB_SYNC_CA_CERTIFICATES`.
    - The repository is bare and nothing is checked out: the files are read from its objects.
- **A tag or a commit.** A reference of 40 lower-case hexadecimal characters is a commit. Any other reference must
  be a tag of the repository, which `git ls-remote --exit-code` asks the repository; a branch is never read. A tag
  name holds only letters, digits and `._+/-`, so a name with `@` is refused. Sync records the commit that the
  tag resolves to. The reader takes `pyproject.toml`, `uv.lock`, the declaration and the package that `entry`
  names, below the directory of the request, and no other file.
- **The boundary of the build process.** The build process is a new Python process, started with `-I -B`, an
  empty environment, a new empty working directory and a process group of its own. It receives no address and
  no credential, and it replaces the creation of a socket with a refusal before it reads anything. The operating
  system does not block its network.

## Alternatives considered

**Run `adapters build` in the worker.** It runs the build backend of the project and `uv`, which read the
environment and can reach any address that the project names.

**Run `adapters build` in an isolated container.** The build backend would still run code of the project, and
the deployment would need a way to start containers.

**Build in the Sync API.** The product owner decided that the Sync API stores a source and never builds it.

**Accept prebuilt files only.** Each administrator would build files by hand, with the tools of an author.

**Keep a second build path for authors and the image.** It would keep running the build backend of the project,
and two paths would have to give the same files. The product owner chose one build path, and gave up adapters with
compiled code of their own in 3.0.

**Stored credentials for a mirror and for a repository.** A stored credential is released for a run of a
configuration, and its value goes to whatever address the configuration names. A token of a repository has to go
to one address only, so it is stored with that address.

**A Git library as a Python dependency.** The `git` program does the same work and adds no Python dependency.

## Amendment, 2026-12-07: an Adapter Manager installs from source

[ADR 0066](0066-built-in-roles-grant-the-operations-of-an-account.md) adds the Adapter Manager role. An Adapter Manager installs an adapter version from its
source, as an administrator can, and a worker builds it as this decision describes. The body above
is unchanged and records the decision as it was taken. Creating an adapter source, changing its
token and deleting it still need an administrator.

[ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md) removes the build by a worker:
the Sync API reads the adapter source during the install request. An Adapter Manager still installs from an
adapter source, and the adapter sources still need an administrator.
