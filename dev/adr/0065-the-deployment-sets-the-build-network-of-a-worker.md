# 65. The deployment sets the build network of a worker

**Status**: Superseded on 2026-12-07 by [ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md)
**Date**: 2026-12-02
**Source**: `dev/specs/031-registered-adapters/spec.md` (second session of 2026-12-02;
FR-049c, FR-068, FR-068c, FR-073a), [ADR 0064](0064-the-sync-api-releases-the-access-values-of-a-build-to-its-worker.md)

This record is the written proposal and migration plan for the amendment of constitution principle VI.
It partly supersedes ADR 0064. A maintainer reviews and approves the proposed amendment before merge.

## Context

The package index of a build, its user names and passwords, a proxy, and a certificate bundle describe
the host. Previously proxy variables reached neither `uv` nor `git`, so a worker behind a proxy could
not build an adapter or read a repository. The Sync API held the package index setting, including its
encrypted access values, and released them with each build job.

## Decision

A dedicated build worker runs every build job in its own work pool and runs no sync. It reads
`INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`,
`INFRAHUB_SYNC_BUILD_NETRC_FILE`, proxy variables, and certificates from its environment when it starts.
Workers that run syncs receive none of the three build settings. The build worker passes the needed
settings to `uv` and `git`, each credential only to the process that needs it, and passes nothing else
from its environment. The Sync API stores only the access tokens of adapter sources. Its
`INFRAHUB_SYNC_SOURCE_BUILDS` setting permits a deployment to refuse all source builds.

Principle VI narrows its third exception to access tokens of adapter sources. The constitution moves
from version 2.2.0 to 2.3.0, a MINOR amendment: it changes what the exception allows without removing
or redefining the principle. The package index setting exists only on this branch, so no released code
depends on the removed part of the exception.

## Migration plan

The two tables of the package index setting, its routes, commands, and events exist only on this branch;
no deployed value needs migration. An operator who set a package mirror configures the build worker
settings instead and restarts that worker.

## Consequences

Only the build worker holds package index user names and passwords, in its netrc file. Adapter code of
a sync cannot read them. A proxy or certificate change needs a worker restart rather than an image
rebuild. A deployment runs one more worker service; without a build worker, a build job ends with
`adapter-build-not-taken`. The Sync API still releases an adapter source token for a build in progress.

## Alternatives

- The Sync API package index setting of ADR 0064 was removed because its values describe the host.
- Separate environment variables for every additional index were rejected: they require numbered
  setting names, while Compose and Kubernetes secrets arrive as files.
