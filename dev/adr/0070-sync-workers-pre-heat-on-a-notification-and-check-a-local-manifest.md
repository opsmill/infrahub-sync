# 70. Sync workers pre-heat on a PostgreSQL notification, and check their installed directories against a local manifest

**Status**: Accepted
**Date**: 2026-12-07 (decided on 2026-12-05 and 2026-12-07), amended 2026-12-08 (see [Amendment, 2026-12-08](#amendment-2026-12-08-what-the-implementation-changed))
**Source**: `dev/specs/031-registered-adapters/spec.md` (Clarifications, session of 2026-12-05, decisions 11 and
12; session of 2026-12-07, questions 4, 13 and 16), `dev/specs/031-registered-adapters/handoff-2026-12-05.md`
("Risks", "Security of the whole")

Supersedes record 0061 in part: the check of the stored file, the unpack directory and the kept unpacked copy
compared with the file are replaced.

## Context

Record 0061 had each run read the adapter file, check its size and SHA-256 against the record, and unpack it.
A kept unpacked copy was compared with the file before each use, because the code of a run runs as the same
user as the worker and can write the copy. The unpack directory was a memory-backed mount of 512 MiB.

Record 0067 removes the file. A sync worker now installs the locked wheels of a version from the package index
into a directory of its own, so there is no archive to compare with. A run that installs its version when it
starts waits for the download, and fails when the index cannot be reached.

## Decision

### Pre-heat

- Each sync worker installs every active version before a run needs it. A run still installs its version
  itself when pre-heat has not finished.
- The install transaction sends a PostgreSQL notification (`NOTIFY`). Each sync worker keeps one connection that
  listens (`LISTEN`), and pre-heats when a notification arrives.
- At its start and after each reconnection, a worker reads all active versions, so a notification sent while it
  was disconnected is not lost.
- Several Sync API replicas work, and no new service is needed.
- With a SQLite product store, a worker reads the active versions at its start only.
- Pre-heat removes only versions that are no longer active and that no running stage leases. It never removes
  an active version.

### Readiness

Each worker records the versions that it has ready and the last pre-heat error. The health page and
`adapters show` give, for each version, the number of workers that have it ready.

### Storage on the worker

- The installed directories and the `uv` cache are kept on one disk volume that allows the execution of
  compiled libraries: a named volume in Compose, and an `emptyDir` or a persistent volume in Kubernetes. They
  replace the memory-backed mount of 512 MiB.
- Because the two share one file system, `uv` links files instead of copying them.
- A restart that keeps the volume finds its versions ready.

### The manifest

- The worker builds the directory in a scratch location from verified inputs:
    - the stored source is checked against its SHA-256 in PostgreSQL;
    - `uv --require-hashes` checks each wheel against the lock.
- The worker computes the digest of the directory, writes it to a manifest next to the directory, and publishes
  both by atomic rename.
- Each run computes the digest of the directory again and compares it with the manifest before the import.

## Migration plan

The unpack directory, its setting and the memory-backed mount of the worker exist only on this branch and are
not released. The Compose file replaces the mount with the volume above. A development
stack of this branch needs empty volumes, as record 0067 describes.

## Consequences

- After a restart, a version is ready before the first run when the volume was kept or pre-heat finished.
  Otherwise the run waits for the download, or fails when the index or the proxy cannot be reached.
- The check works on any processor type. The single digest in PostgreSQL that the alpha branch used did not,
  because amd64 and arm64 install different wheels.
- The check finds a partial, stopped or damaged directory.
- The check does not protect against an installed adapter that rewrites both the directory and the manifest.
  Such an adapter already holds the credentials of the worker, as before this change. Record 0061 compared the
  copy with a file that the run had just verified against the database, so this protection is narrower than
  before.
- A worker keeps one database connection open for notifications.
- An administrator can see on the health page and in `adapters show` how many workers have a version ready.

## Alternatives considered

- **Workers poll the product store at an interval.** The product owner rejected it: "the api should send a
  message to the worker rather than having the worker polling all the time".
- **One digest of the directory stored in PostgreSQL (the alpha branch).** It fails across processor types.
- **Keep the wheel files and check each one against the hash of the lock before each install.** Proposed in
  `handoff-2026-12-05.md` as one option. The product owner chose the manifest; no other reason is recorded.
- **Keep the memory-backed mount.** The sources record the question of how the pre-heat of every active version
  fits in it, and the choice of a disk volume. No size measurement is recorded.

## Amendment, 2026-12-08: what the implementation changed

The decision stands. The implementation of spec 031 changed these facts of the record:

- **One volume for the sync workers of a host.** The Compose files mount one named volume,
  `sync-worker-adapters`, at `/var/lib/infrahub-sync-unpack` on every `sync-worker` replica. An install builds
  in a scratch directory of its own and publishes by rename under a lock file. Leases are `flock` locks, which
  hold across containers that share a volume on one host. They do not hold across hosts on a network file
  system.
- **`sync-api` keeps a memory-backed mount**, `/var/lib/infrahub-sync-unpack` with execution allowed and
  512 MiB. Only the sync workers have the disk volume.
- **The `uv` cache is never pruned.** `uv cache prune` kept a wheel whose install target was deleted, so no
  pruning was written. The cache, `<unpack directory>/uv`, grows with each new library version.
- **Removal of installed versions.** The pre-heat removes the directories of versions that are not active and
  that no stage leases, after each pass and at each refresh every 60 seconds. An install removes only what a
  stopped install left. `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` limits the size of one version and no longer
  the total of the directories. A process with no pre-heat, such as the Sync API, removes no installed
  directory.
- **Readiness.** The pre-heat writes `adapter_worker_readiness` after each pass and every 60 seconds. A version
  counts as ready when its directory and its manifest exist; readiness computes no digest. `adapters list` and
  `adapters show` print `ready on <n> workers`. The Sync API writes no readiness row yet.
- **SQLite.** With a SQLite product store, a worker installs the active versions at its start only. Its refresh
  removes a version that is no longer active, so a run installs the new active version itself.
- **The comparison of installed libraries.** After an install, the worker compares the installed libraries
  with the libraries stored with the version. A difference is `adapter-library-metadata-mismatch`: a run fails,
  and the pre-heat records it as the last error of the worker.
