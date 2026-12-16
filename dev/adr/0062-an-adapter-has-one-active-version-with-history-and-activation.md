# 62. An adapter has one active version, with history and activation of kept versions

**Status**: Accepted; partly superseded on 2026-12-07 by [ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md), [ADR 0068](0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md) and [ADR 0069](0069-the-infrahub-and-generic-rest-adapters-leave-the-sync-package.md); amended by [ADR 0066](0066-built-in-roles-grant-the-operations-of-an-account.md)
**Date**: 2026-11-30, implementation notes 2026-12-01, amended 2026-12-07 (see [Amendment, 2026-12-07](#amendment-2026-12-07-an-adapter-manager-installs-and-activates-versions))
**Source**: `dev/specs/031-registered-adapters/spec.md` (Clarifications of 2026-11-30, FR-013 to FR-017,
FR-022 to FR-026c, FR-032, FR-041a to FR-044, FR-051 to FR-059), `dev/specs/031-registered-adapters/research.md`
(R25), `dev/specs/031-registered-adapters/data-model.md`, `dev/specs/031-registered-adapters/contracts/http-api.md`

Supersedes record 0060.

## Context

Record 0060 gave each configuration the adapter version that it uses, and an administrator moved
configurations to another version, one by one or for every configuration of an adapter. A move changed a
configuration only when every configuration version that could run without a person choosing it was valid
with the target. A new configuration version could name the adapter version to use, so that a package that
was valid for only one of two adapter versions could still be registered.

That model has costs that show in the work of an administrator:

- A fix of an adapter reaches the configurations only after a second action, the move, and a configuration
  that does not pass stays on the earlier version with no limit in time.
- A deployment of an earlier release has configurations with no adapter version. Their runs are refused until
  an administrator moves each one.
- Sync keeps every version that a configuration still uses, so the files of earlier versions stay in the
  object store for as long as one configuration is not moved.
- The registry, the schedules and the move each need a rule for the case where two adapter versions are in
  use for one adapter at the same time.

The product owner decided a new model on 2026-11-30.

## Decision

- **An adapter has one active version.** A configuration names an adapter through its source, and names no
  adapter version. Every run loads the version that is active when the run starts. A source that names
  `infrahub` uses the adapter of the Sync package and has no version, as before.
- **An install makes a version active for every configuration.** An administrator installs a version from a
  source archive, from an adapter source (a Git repository that an administrator records with a name, an HTTPS
  address and an optional token) at a tag or a commit, or from a prebuilt adapter file. The install validates the latest configuration
  version of each configuration whose source names the adapter, and each configuration version that a schedule
  that is not deleted names. It makes the version active whatever the findings, and its answer warns with each
  configuration that is not valid, with its findings. An install with `--check` gives the same warning and
  changes nothing.
- **A run of a configuration version that is not valid is refused.** Sync records each validation that passes.
  A run whose configuration version has no recorded validation with the active version validates it at start,
  and is refused with `adapter-version-not-validated` before any read when it has an error finding. The refusal
  writes nothing and does not count toward the stop of a schedule. A new configuration version that is valid
  with the active version repairs it.
- **An activation makes any kept version active.** `adapters activate <name> <version>` makes an earlier or a
  newer kept version active, including a version that a start added. It is validated and warned as an install is,
  it needs no build and no address outside the deployment, and the history records it with the account. There is
  no separate rollback command.
- **Sync keeps the files of the five most recent versions of each adapter, and of the active one.** The five
  versions installed or added most recently are kept, including those that a start added, and the active version
  in addition, so at most six files. Sync removes the file of an older version by itself, the oldest first. An
  administrator can remove the file of a kept version that is not active. The row of a version stays after its
  file is removed.
- **Each install and activation is recorded in a history** with the version, the checksum, the account, the
  time, the reason and the source. A history entry never changes, and it stays after the file of its version is
  removed. Each run still records the adapter name, version and checksum that it loaded.
- **A start installs the version that the image carries when it must.** When an adapter has no active version,
  or its active version cannot run under the Sync release, the start installs and activates the version of the
  image, validates and warns as an install does, and records the activation in the history. Otherwise it adds
  the version of the image as a kept version that is not active, and the adapter list and the health check say
  that a newer maintained version is available; an activation makes it active. A start never adds again a
  version that Sync already knows, so a version that an administrator removed is not added again.

## Consequences

- A fix reaches every configuration of an adapter with one action. A configuration that the fix does not accept
  is refused before any read until its package is changed, instead of running the earlier adapter version.
- An activation is the way back from a defect of a new version, and the way forward to a version that a start
  added. It works with no network because the file is kept.
- The per-configuration adapter version, the move, the setting of an adapter version on a new configuration
  version, the refusal `adapter-version-not-recorded` and the report of configurations with no adapter version
  are removed.
- The start of a deployment now decides which adapter version runs when no version can run otherwise. Record
  0060 and the bootstrap job had the rule that bootstrap never decides which package runs; this record changes
  that rule for adapter versions only.
- A removal and an install of the same file, or a removal and an activation of the same version, can no longer
  race: each locks the row of the active version of the adapter.
- A configuration version that a schedule names and that is not valid with the active version keeps its
  schedule refused until the schedule is changed to name a valid version.
- The validation rows of record 0060 stay, and so does the rule that a run reads its source only when its
  configuration version was validated with the version that it loads.

## How the decision is carried out

These points were settled while the decision was built, on 2026-12-01.

- **An install from a source ends in the worker.** A source archive or an adapter source becomes a build job
  ([ADR 0063](0063-a-worker-builds-an-adapter-from-source-and-no-project-code-runs.md)). After a build that
  passes, the worker installs the file with the same checks, validation, history entry and activation as an
  install of a prebuilt file, and only then ends the job `built`, with the answer or the refusal of the install.
  A job that ends `failed` changes no active version. `infrahub-sync adapters install` waits for the job and
  prints the result of the install; `adapters build-status` reads it later.
- **`--check` writes nothing that an install writes.** For a prebuilt file and for an activation, the check
  validates with the stored or sent declaration. For a source archive, the Sync API validates with the declaration
  only and stores nothing. For an adapter source, a worker reads the repository as a job whose record is kept,
  marked as a check; the job stores no version, no file and no history entry. Neither source check builds
  anything, so the answer says that the libraries were not checked.
- **A reserved name is installed from the OpsMill repository only.** The names of the adapters that the image
  carries, and `infrahub` and `genericrestapi`, are reserved. A name of the image is accepted only from an adapter
  source whose stored address is exactly `https://github.com/opsmill/infrahub-sync`, at a reference that the
  repository reports as a tag; any tag of that repository counts, because only OpsMill creates tags there. A
  commit identifier alone is refused, because GitHub serves the commits of a fork through the address of the
  parent repository. The history records the commit that the tag resolves to.
- **One exception: a prebuilt file with an explicit option.** A site with no network cannot read the repository, so
  it installs the prebuilt file that an adapter release attaches. A prebuilt file under a name of the image is
  accepted only when the administrator gives the option `allow_reserved_name` of the install of a prebuilt file
  (`adapters install --file FILE --allow-reserved-name`). Sync does not check where such a file comes from, so the
  administrator takes its origin on trust: the history entry and the event record `reserved_name_override`, and
  the command warns. The option keeps the name protected against an install by mistake. `infrahub` and
  `genericrestapi` stay refused with the option, and a source archive or an adapter source does not take it.
  Added on 2026-12-01.

## Alternatives considered

**Keep the adapter version of each configuration and the move (record 0060).** Rejected for the costs of the
context.

**An install that waits until every configuration is valid.** One configuration that is not valid would keep
a fix from every other configuration of the adapter.

**Each run uses the newest installed version, with no active version.** Rejected in the grilling of the brief of
specification 031: a newer version would reach runs when the file is added, with no action of an administrator.

**Keep every file for as long as a history entry names it.** The object store would grow with each install. The
product owner chose the five most recent versions and the active one.

**A rollback command that goes only to an earlier version.** A version that a start added is newer than the active
one and would need a second command; one activation covers both directions.

## Amendment, 2026-12-07: an Adapter Manager installs and activates versions

[ADR 0066](0066-built-in-roles-grant-the-operations-of-an-account.md) adds the Adapter Manager role. The body above is unchanged and records the decision as it
was taken.

- An Adapter Manager installs and activates adapter versions, as an administrator can.
- An Adapter Manager can also give the option `allow_reserved_name` when installing a prebuilt file. Where the body
  above says that the administrator takes the origin of such a file on trust, read the account that installs it.
  This is the same trust as installing and activating any other prebuilt file, and the history entry and the event
  record each override with `reserved_name_override`.
- Every account except `worker` views adapters, their versions and their history without a role.
- Removing the file of a kept version and managing adapter sources still need an administrator.

[ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md) and
[ADR 0068](0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md) remove the
prebuilt file and the activation of a kept version. With them, an Adapter Manager installs a version from an
adapter source, and removing a version that is not active needs an administrator.
