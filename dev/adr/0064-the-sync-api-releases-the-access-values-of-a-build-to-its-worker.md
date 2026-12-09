# 64. The Sync API releases the access values of a build to its worker, and `genericrestapi` is part of the Sync package

**Status**: Accepted; partly superseded on 2026-12-02 by [ADR 0065](0065-the-deployment-sets-the-build-network-of-a-worker.md), and on 2026-12-07 by [ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md) (the release of the token to a build) and [ADR 0069](0069-the-infrahub-and-generic-rest-adapters-leave-the-sync-package.md) (the principle III part)
**Date**: 2026-12-01
**Source**: `dev/specs/031-registered-adapters/spec.md` (Clarifications of 2026-11-30, second and third
sessions; FR-022b, FR-049a, FR-049b, FR-068, FR-069, FR-072, FR-072a, FR-075, FR-076),
`dev/specs/031-registered-adapters/contracts/http-api.md` ("Adapter sources", "The package index setting",
"Worker routes"), [ADR 0063](0063-a-worker-builds-an-adapter-from-source-and-no-project-code-runs.md)

This record is the written proposal and the migration plan that the Governance section of the
constitution requires for an amendment. It amends principles VI and III in one change and sets the
constitution version to 2.2.0.

## Context

[ADR 0063](0063-a-worker-builds-an-adapter-from-source-and-no-project-code-runs.md) decided that a worker
builds an adapter from its source. A build reads two kinds of access values:

- the access token of an adapter source, a Git repository that an administrator names once with a name and an
  `https://` address;
- the user name and the password of the main index and of each additional index of the package index setting,
  from which the download step of the build takes the libraries of the project.

Principle VI said that the Sync API stores the credentials of sources and destinations, encrypted with a key
that only the Sync API holds, and releases a value only through the worker route of a run in progress. A build
job is not a run, and the access values of a build are not the credentials of a source or a destination: a
stored credential goes to the address that a configuration names, and a token of a repository has to go to the
address stored with it, and to no other. Without an exception, the Sync API could not hand a build its values,
and an administrator would have to give them to each worker as a setting.

Principle III said that the Infrahub adapter is part of the Sync package and that every maintained source
adapter lives in its own project under `adapters/<name>/`. `genericrestapi` is a base that other adapters build
on: `webex` and `peeringmanager` subclass it, and their projects take it from the project of `genericrestapi`
through a local path. A build refuses a lock that takes a library from a local path (FR-075), so these two
projects cannot be built from source while `genericrestapi` is a project of its own. Specification 031 returns
`genericrestapi` to the Sync package, next to the Infrahub adapter, as a provided library that `webex` and
`peeringmanager` import (FR-076).

## Decision

- **Principle VI gets a third exception, for the access values of builds.** The Sync API MAY store the token
  of an adapter source and the user name and the password of each index of the package index setting. The token,
  each user name and each password are encrypted with the key that encrypts stored credentials; the user name
  and the password of an index are one encrypted value. The Sync API releases the
  values only through the worker route of a build job
  (`POST /api/worker/adapter-builds/{build_job_id}/credentials`), only to the `worker` account, only while the
  job is `building` and only to a request that sends the worker identity that took it, and each value only for
  the address stored with it. Every worker shares the `worker` account and its token, so that identity is not a
  proof of which worker asks; spec 031 records this as an accepted limit (session of 2026-12-02, FR-069).
- **Each ciphertext is bound to its address.** The associated data of the encryption names the address of the
  row, and for a token the name of the adapter source, so a value copied to the row of another address does not
  decrypt. The address of an adapter source never changes; a change of the address of an index without a new
  user name and password removes both.
- **The build keeps the values away from the project.** The worker passes a value to the read of the repository
  and to the download step only, sends it to its own address only, and discards it after the build. The build
  process does not receive a value, and no value is written into the environment of the build process, an image,
  a log or a record. The download step gives the user name and the password of one index to the `uv` program of
  that step, for that index only. A token, a user name or a password appears in no other response, CLI output,
  web page, log or record; an answer says whether access values are set.
- **Stored credentials stay as they are.** They hold the credentials of the sources and destinations of a sync,
  and a run receives them through the worker route of a run, unchanged.
- **Principle III allows `genericrestapi` in the Sync package.** `genericrestapi` MAY be part of the Sync
  package, next to the Infrahub adapter, as a base that other adapters build on. Every other maintained source
  adapter keeps its own project.
- **The constitution version is 2.2.0.** The amendment adds an exception and widens a rule; it removes and
  redefines no principle, which the versioning rule of the constitution counts as a minor change.

## Migration plan

The amendment is merged in the change that adds the first code that releases such a value, the worker route
of a build job. Existing code and configuration are affected as follows:

- **The release.** The worker route of a build job and the call of the worker that uses it land with this
  amendment. Until then, the worker built with the public Python Package Index and no value, which needed no
  exception.
- **The values.** The adapter sources and the package index setting are new tables of this branch, so no
  existing value is moved. A Sync API that has no row of the setting uses the default, the public Python Package
  Index with no user name and no password.
- **The encryption key.** Changing `INFRAHUB_SYNC_ENCRYPTION_KEY` is not supported, as for stored credentials.
  After a new key, the reads still answer, the release of a value written under the earlier key is refused
  before any decryption with `adapter-access-undecryptable`, and the build job ends with the cause of the index
  or of the repository. An administrator sets each value again.
- **`genericrestapi`.** It moves from `adapters/genericrestapi/` back to `infrahub_sync/adapters/`, and
  `webex` and `peeringmanager` import it from the Sync package, in a change after this amendment (task T147 of
  specification 031). Until that change, the project of `genericrestapi` stays, and it is not in breach of the
  amended principle, which allows the Sync package but does not require it.

## Consequences

- A worker needs no setting and no secret of its own to build from a private repository or through a package
  index with a password: it asks the Sync API for the values of the job that it took.
- The key of stored credentials now also protects the access values of builds. Losing it means entering the
  stored credentials, the tokens of the adapter sources and the passwords of the setting again.
- A value goes only to the address stored with it. A project cannot redirect a token, a user name or a password, because it
  cannot name an index or an address: the build reads neither the indexes that the lock names nor `[tool.uv]`
  nor `uv.toml`.
- The release writes the event `adapter.build_access_released`, which names the build job, the adapter source
  and the addresses, and no value. Each change of an adapter source or of the setting writes its own event.
- `genericrestapi` is released with Sync, and a source that names it records and loads no adapter version
  (FR-022b).

## Alternatives considered

- **Stored credentials for the token and the password.** Rejected (decisions I and J of specification 031 are
  replaced): a stored credential goes to the address that a configuration names, and an install request would
  have to name it. The value of a repository or an index has to go to its own address only, which the stored
  row holds.
- **A setting of each worker.** Rejected: each worker would hold the values in its environment, where code of
  the worker process can read them, and an administrator would change them on every worker.
- **`genericrestapi` as a project, taken by each adapter that builds on it through a local path.** Rejected: a
  build refuses a library from a local path (FR-075), so `webex` and `peeringmanager` could not be built from
  source.
