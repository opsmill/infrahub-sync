---
title: Git adapter runtime
---

This page describes the path of a source adapter from a Git repository to a run: what the Sync API
reads and stores during an install, what each sync worker installs, and what each place keeps. The
Infrahub adapter is part of the Sync package and does not take this path.
[Manage adapter versions](./managing-adapters.mdx) describes the commands.

## From an install to a run

<details>
<summary>Sequence of an install and a run, as text</summary>

```mermaid
sequenceDiagram
    actor Admin as Administrator
    participant API as Sync API
    participant Git as HTTPS Git repository
    participant Index as Package index
    participant DB as Product database
    participant Worker as Sync worker
    participant Run as Plan or sync stage
    Admin->>API: Install: adapter source, tag or commit, directory
    API->>Git: Read the project at the commit, with the token of the adapter source
    API->>Index: Read the metadata of each locked wheel, for linux/amd64 and linux/arm64
    API->>DB: Store the source, the version, the history entry, the active version
    DB-->>Worker: Notification of the install (PostgreSQL only)
    Worker->>DB: Read the stored source of each active version
    Worker->>Index: Install the locked wheels with uv, checked against the lock
    Worker->>Worker: Write the directory and its manifest, publish them by rename
    Run->>DB: Read the active version of the adapter of the configuration
    Run->>Worker: Compare the installed directory with its manifest
    Run->>Run: Import the adapter classes, record the version used
```

</details>

1. An Adapter Manager or an administrator installs a version. During the request, the Sync API reads the project from the
   repository at the tag or the commit, below the directory, with `git` and the token of the adapter
   source. It checks the files as data, reads the metadata of each locked wheel from its package
   indexes for both processor types of the image, and validates the configurations that name the
   adapter. No code of the project or of a library runs. The fetch and the reads of the package indexes
   have a time limit of 600 seconds together.
2. In one transaction, the Sync API stores the files of the project as the stored source of the version,
   with the commit SHA and the SHA-256 of the lock, makes the version active and records the history
   entry. On PostgreSQL, the transaction sends a notification on the channel `infrahub_sync_adapters`.
3. Each sync worker listens on that channel. For each active version that it has not installed, it
   reads the stored source from the product database, checks its SHA-256 against the version, installs
   the wheels of the lock with `uv`, binary wheels only and each checked against the lock, and checks
   the installed libraries against the libraries that the install request stored. It writes the
   directory of the version and its manifest, and publishes both by rename.
4. A run reads the active version of its adapter, compares the installed directory with its manifest,
   installs the version itself when the directory is missing, and imports the adapter classes. It
   records the adapter name, the version, the commit SHA and the SHA-256 of the lock.

A sync worker never reads Git, and the token of an adapter source never leaves the Sync API. A run
that starts while the worker has not installed its version yet installs it in the run.

## What each place keeps

| Place | Contents | Lifetime |
| --- | --- | --- |
| Git repository of the adapter source | The project: `pyproject.toml`, `uv.lock`, the declaration and the package of the adapter | Read during an install only. A tag that moves later changes no installed version, because Sync records the commit. |
| Product database | The adapter sources with their encrypted tokens, the versions with their stored sources, the active version of each adapter, the history, the pending installs, the readiness of each sync worker, and the adapter version that each run used | Durable. The stored source of a version that is not active and that no unfinished run uses is removed by the next install that makes another version of the adapter active. |
| Sync worker: `<INFRAHUB_SYNC_ADAPTER_UNPACK_DIR>/installed/<name>/<version>/<sha256>` | The installed directory of a version: the package of the adapter, its declaration and the libraries that Sync does not provide | Kept while the version is active or a stage uses it. The Compose files mount the named volume `sync-worker-adapters` there, so the directories survive a restart of the container. |
| Sync worker: the scratch directory of one install | The cache of `uv` of that install: the wheels it downloads, each checked against the SHA-256 that `uv.lock` records for that wheel | Removed when the install ends. No other install reads it. |
| Object store | No adapter. Plans and run artifacts only | Separate from adapter code. |

The `sha256` in the path of a directory is the checksum of the stored source of the version. Beside the
directory, the worker keeps:

- `<sha256>.manifest.json`, the digest of the directory when it was installed;
- `<sha256>.use`, which a stage that uses the directory holds a shared lock on until it ends;
- `<sha256>.make`, which a stage that installs the directory holds an exclusive lock on, so two stages
  that need it at the same time install it once.

The locks are `flock` locks. They hold across the containers that share one volume on one host, so the
replicas of `sync-worker` on one host share the volume. They do not hold across hosts on a network file
system.

## Checks before each run

Before each run that uses an installed directory, the worker computes the digest of the directory and
compares it with its manifest, because the code of the adapter runs as the same user as the worker and
could change the directory. A directory that differs is installed again when no other stage uses it,
and the run fails with `adapter-checksum-mismatch` when another stage uses it.

The worker also checks that the active version supports this Sync version and fits the libraries that
this Sync release provides, and that the directory is on a mount that allows loading compiled code when
the version holds compiled libraries.

## Readiness and removal of installed versions

The installs ahead of a run run in a thread of each sync worker. After each pass, and every 60 seconds
while it waits, the worker records the versions that it has ready, and removes the directory of each
version that is no longer active and that no running stage uses. It never removes an active version,
whatever its size. A version counts as ready when its directory and its manifest exist; the readiness
computes no digest.

With a SQLite product store there is no notification: a worker reads the active versions at its start
only, and the first run of a newer version installs it. Without `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`, a
worker keeps nothing between stages: each run installs its version into its own scratch directory.

## What changes the version that a run uses

An install accepts a tag or a full commit SHA, and Sync records the commit that it read. Pushing a new
commit or moving a tag changes nothing in the deployment. Install a new version, or install an earlier
version again, to change what later runs use. An install of an existing name and version with another
checksum is refused. Each configuration names the adapter, and one active version applies across
configurations. Verify, apply and resume of an existing plan use the saved destination plan.

A configuration package references source and destination credentials by name. The Sync API releases
the required fields for a claimed run. A Git token belongs to the adapter source and is managed
independently. Neither an installed directory nor the `uv` cache contains the stored credentials of a
configuration.

## Shared REST code

The generic REST API adapter is a project of `opsmill/infrahub-sync-adapters`, not a module of the Sync
package. The Peering Manager and Webex adapter projects subclass its classes, and their locks take it
from the sibling directory as `source = { directory = "../genericrestapi" }`.

An install accepts such a `directory` source when its path, resolved from the adapter directory, stays
inside the fetched repository and outside the adapter directory, and when the directory has no build
step of its own: no `setup.py`, and
`name`, `version` and `dependencies` stated as static values in its `pyproject.toml` (decision
record 0073 in `dev/adr/`).
The Sync API reads each directory that the adapter reaches through its lock, directly or through
another directory, from the same commit: its `pyproject.toml`, its `infrahub-sync-adapter.json` and the
package that `entry` of that declaration names. It reads no other adapter of the repository. The stored
source holds these files below their path from the adapter directory, so the checksum of the version
covers them: a change to `genericrestapi` needs a new version of each adapter that depends on it. A sync
worker installs each directory as files, as it installs the package of the adapter.

Every other local source (`editable`, `virtual`, `path`), every Git source and every address is refused
with `adapter-source-local-path`, and the message names the library and the condition it fails. A uv
workspace member is locked as an `editable` source, so it is refused.

## Earlier models

During the development of this model, a worker built an adapter file, a zip archive with the adapter
and its libraries, and stored it in the object store. No release had that model: the alpha releases
published before this change carry the source adapters as modules of the Sync package. The records [Adapter file decision](https://github.com/opsmill/infrahub-sync/blob/4cf025a19/dev/adr/0058-a-maintained-adapter-is-a-registered-file.md)
and [Worker build decision](https://github.com/opsmill/infrahub-sync/blob/4cf025a19/dev/adr/0063-a-worker-builds-an-adapter-from-source-and-no-project-code-runs.md)
describe that model.
