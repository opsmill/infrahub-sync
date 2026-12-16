# 68. Only the last installed version is active, and a Sync release migrates the maintained adapters it pins

**Status**: Accepted; amends [ADR 0066](0066-built-in-roles-grant-the-operations-of-an-account.md)
**Date**: 2026-12-07 (decided on 2026-12-05 and 2026-12-07), amended 2026-12-08 (see [Amendment, 2026-12-08](#amendment-2026-12-08-what-the-implementation-changed)) and 2026-12-16 (see [Amendment, 2026-12-16](#amendment-2026-12-16-the-list-names-the-first-tagged-versions))
**Source**: `dev/specs/031-registered-adapters/spec.md` (Clarifications, session of 2026-12-05, decisions 7, 10
and 14; session of 2026-12-07, questions 5, 6, 10, 11, 14, 17, 18 and 21),
`dev/specs/031-registered-adapters/handoff-2026-12-05.md` ("Risks")

Supersedes record 0062 in part. Supersedes record 0061 in part: the rule "A start installs only listed files"
is replaced.

## Context

Record 0062 gave each adapter one active version. An administrator could activate any kept version, Sync kept
the files of the five most recent versions and of the active one, and a start installed the version that the
image carried when an adapter had no active version or its active version could not run.

Record 0067 removes the adapter file and the adapters of the image. Activation of a kept file, the kept files
and the start rule had nothing left to work on. A Sync release that changes a provided library can still make
an installed version unable to run.

## Decision

### What stays from record 0062

- An adapter has one active version, and every configuration whose source names it runs that version.
- An install validates the configurations of the adapter, makes the version active whatever the findings, and
  warns with each configuration that is not valid.
- A run of a configuration version that is not valid with the active version is refused before any read.
- A history row records each install.

### The active version

- The active version is the one installed most recently, even when its number is lower.
- An administrator goes back to an earlier version by installing its tag. Activation of a kept version, the
  `activate` action and `adapters activate` are removed.
- A name and version keeps one source checksum. An install of the same name and version with the same checksum
  makes it active again, and stores its source again if the source was removed. An install of the same name and
  version from a commit with another checksum is refused with `409 adapter-version-exists`.

### History and cleanup

- A history row records each install by an administrator, by bootstrap and by the migration. It gives the
  actor, the source address, the tag, the commit and the checksum. The actor is the account, or `start` for
  bootstrap and the migration. The `file` and `image` source kinds are removed.
- The rule of five kept files is removed. The expiry task (`sync:expiry`) removes the stored source of a version
  when the version is not active and no unfinished run uses it. A finished run keeps its record of the version,
  the commit and the SHA-256 of the lock, but not the code. Version rows and history rows are kept.

### The list of a release

- A data file in the Sync Python package replaces `/opt/infrahub-sync/image_adapters.json`, so Sync installed
  with `pip` carries it too. For each maintained adapter, it gives:
    - the name;
    - the repository address;
    - the directory;
    - the tag;
    - the full commit SHA.
- A start fetches by commit SHA. The tag is recorded for display only, so a tag moved to another commit does not
  change what a start installs.
- On a new deployment, bootstrap registers `opsmill/infrahub-sync-adapters` as an adapter source and installs
  the Infrahub adapter at the commit that the list names (record 0069).

### The migration at a start

- A start replaces the active version of an adapter that cannot run under the new release, with the version
  that the list names. It does so only when the active version was installed from the official repository
  address and from the directory that the list names for that adapter.
- An adapter of the same name from another repository or from a fork is never replaced. Its runs are refused
  with their cause until an administrator installs a version that can run.
- The check of a run against the running Sync refuses a version in three cases:
    - the running Sync is outside the version's `sync_versions` range;
    - a library that the adapter carries requires a library that Sync provides, at a version that the running
      Sync does not satisfy;
    - the adapter carries a library that Sync now provides.

  The check compares ranges, not exact versions. An adapter that OpsMill does not maintain is refused after a
  Sync release only in these three cases.

### When a start cannot install

- The start continues. Bootstrap logs the failure and completes, so the Sync API starts and an administrator can
  fix the proxy, the token or the network.
- The adapter list and the health page show the pending install or migration with its cause.
- The Sync API tries again at an interval, and an administrator can start the install of the listed version.
- Until the install succeeds, a run that needs the adapter is refused with its cause. Every plan and sync needs
  the Infrahub adapter, so a new deployment runs nothing until that install succeeds.

### The order of a Sync release

1. The Sync release branch fixes `infrahub_sync/provided_libraries.json`.
2. A workflow of `opsmill/infrahub-sync-adapters` locks each adapter again against those versions, runs its
   tests, and tags each adapter whose lock changed.
3. The Sync release pull request updates the list with the new tags and commits. CI checks that
   `version_causes` (`infrahub_sync/service/adapter_health.py`) gives no cause for any listed adapter under the
   libraries of the release.
4. Sync is published to PyPI and the image is built.

A release whose list fails the check cannot be published. An adapter does not need the new Sync on PyPI first:
its range admits Sync (`sync_versions`), and Sync is never installed from an adapter lock.

## Migration plan

The activation routes and command, the kept-file rule, the image list and the reserved names exist only on this
branch and are not released. They are removed with no data migration; the tables change as record 0067
describes.

## Consequences

- An administrator has one action to change the active version, the install, in both directions.
- Going back to an earlier version needs Git and the package index. Record 0062 relied on a kept file, which
  worked with no network.
- A start fetches code from the internet with no action of an administrator. The pinned commit SHA limits what
  it can fetch to the commit that the release names.
- Two deployments of the same release install the same commit of each maintained adapter.
- Each Sync release that changes a provided library needs the maintained adapters locked again and tagged
  before the release.
- An adapter that OpsMill does not maintain stays refused after such a release until an administrator installs
  a version that can run.
- Record 0062 rejected "each run uses the newest installed version, with no active version". This record keeps
  an active version: a new version reaches runs only through an install by an administrator, by bootstrap or
  by the migration.
- A start that cannot install leaves the Sync API running with the cause shown, and runs that need the adapter
  are refused.

## Alternatives considered

- **The highest version number is active.** The product owner chose the version installed most recently, so
  that an install of an earlier tag is the way back.
- **Activation of a kept version (record 0062).** Removed with the kept files: there is no file to activate.
- **Recognise a maintained adapter by its name.** With reserved names gone, a forced update could replace an
  administrator's own adapter of the same name. The migration uses the repository address and the directory.
- **A release list that names only a tag.** A Git tag can be moved to another commit. The list pins the full
  commit SHA.
- **A start that refuses to start when it cannot reach Git or the index.** The product owner chose a start that
  continues, so that an administrator can fix the proxy, the token or the network.

## Amendment, 2026-12-08: what the implementation changed

The decision stands. The implementation of spec 031 changed these facts of the record:

- **The actor of bootstrap and of the migration** is stored as `sync:bootstrap` and shown as `Sync (start)`,
  not `start`. An account can be named `start`, and the prefix `sync:` keeps the actor apart from account
  names.
- **When the expiry task runs.** It runs in the transaction of each install that makes a version active, for the
  adapter of that install. An install of the active version again and a check remove nothing. The stored source
  of a version whose last unfinished run ends after an install stays until the next such install of that
  adapter.
- **The list of the release** is `infrahub_sync/maintained_adapters.json`. It ships empty until the adapters
  are tagged in `opsmill/infrahub-sync-adapters`, so a deployment of this build installs nothing at its start.
  The image no longer holds `/opt/infrahub-sync/image_adapters.json`.
- **Where the start pass runs.** The Sync API runs it in a thread after its start, and every 300 seconds while an
  install stays pending, only when the list names an adapter. It does not run in the bootstrap job, because only
  the Sync API holds the encryption key of the tokens and the package index settings.
- **A pending install.** It is a row of `adapter_pending_installs`, removed by any install of a version of the
  adapter. A run of an adapter with no active version keeps the code `adapter-not-installed`, and its failure
  adds `pending_install` with the cause. The adapter list shows the pending install of an adapter that has a
  version; the health check counts and lists every pending install.
- **An administrator can remove a version that is not active.** The product owner kept
  `infrahub-sync adapters remove` and `DELETE /api/adapters/{name}/versions/{version}` on 2026-12-08. The removal
  refuses only the active version, with `409 adapter-version-active`. It removes the stored source, marks the
  version removed and records the account in the event `adapter.removed`. A plan that is not applied does not
  stop it: a later verify, apply or resume of that plan is refused with `409 adapter-version-removed`. A stage
  that runs at that moment finishes. The expiry task still keeps the stored sources that unfinished runs use.
- **The reason of an install, a check or a removal is optional.** The product owner decided it on 2026-12-08.
  A history row and an event of a request with no reason record no reason, and `adapters history` shows an empty
  reason. The install of a version that the list names at a start keeps a fixed reason that names the cause.
  The column `adapter_history.reason` now accepts `NULL`, with no migration, because no release has the adapter tables. A
  database created by an earlier build of this branch must be created again, or altered with
  `ALTER TABLE adapter_history ALTER COLUMN reason DROP NOT NULL`.
- **The release check** is `listed_version_causes` in `infrahub_sync/service/maintained_adapters.py`, run by
  the unit tests against the shipped list. No CI job checks the list of a release yet.

## Amendment, 2026-12-16: the list names the first tagged versions

`opsmill/infrahub-sync-adapters` now has release tags, and `infrahub_sync/maintained_adapters.json` names
ten adapters: `aci`, `djangorestapi`, `genericrestapi`, `msgraphsync`, `nautobot`, `netbox`,
`peeringmanager`, `prometheus`, `slurpitsync` and `webex`, each with its tag and commit. `ipfabricsync` is
not listed: one of its libraries comes from another package index, so the check gives
`adapter-library-no-wheel` under the default package index settings. The list names no `infrahub`, so a start
still installs nothing in a new deployment; it replaces an active version installed from the listed
repository and directory when that version cannot run under the release. The release check runs over the
real entries in the CI job `maintained-adapters` and in `uv run invoke tests.tests-maintained-adapters`
(marker `integration`); the offline unit tier checks only the shape of the list. The body above is unchanged;
where the 2026-12-08 amendment says the list ships empty and that no CI job checks it, this amendment takes precedence.
