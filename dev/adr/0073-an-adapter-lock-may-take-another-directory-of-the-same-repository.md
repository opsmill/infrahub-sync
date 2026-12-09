# 73. An adapter lock may take another directory of the same repository as a `directory` source

**Status**: Accepted
**Date**: 2026-12-09
**Source**: `dev/specs/001-adapters-workspace/spec.md` of `opsmill/infrahub-sync-adapters` (FR-008 to FR-011,
edge cases, Assumptions), branch `002-peeringmanager-destination` of that repository (`adapters/peeringmanager`,
`adapters/djangorestapi`, `adapters/genericrestapi` and the README section "Dependencies between adapters")

Partly amends [ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md): the stored
source of a version can hold files from outside the adapter directory, and the lock check refuses a uv workspace
member instead of accepting it. Partly amends
[ADR 0069](0069-the-infrahub-and-generic-rest-adapters-leave-the-sync-package.md): `genericrestapi` is a
`directory` source of the adapters that depend on it, not a member of a uv workspace.

## Context

Until this record, the install of an adapter refused any library of the lock that did not come from a package
index, with `adapter-source-local-path` (`infrahub_sync/adapter_files/lock.py`, `check_sources`). The Git reader
read only the adapter directory: its `pyproject.toml`, `uv.lock`, `infrahub-sync-adapter.json` and the package
that `entry` names.

The adapters repository removes its copies of the Generic REST code. `peeringmanager` depends on
`djangorestapi`, which depends on `genericrestapi`, each by a path dependency in `[tool.uv.sources]`
(`{ path = "../djangorestapi" }`). The lock of `peeringmanager` records both as
`source = { directory = "../djangorestapi" }` and `source = { directory = "../genericrestapi" }`. Each path is
written from the adapter directory, also for the dependency of `djangorestapi`. An install from such a commit
was refused.

A uv workspace member, or an editable path, is locked as an `editable` source instead (spec 001, lines 63-64,
and FR-007). The repository has no uv workspace for that reason.

## Decision

- **A `directory` source is accepted when both conditions of FR-008 hold.**
    - Its path, resolved from the adapter directory, stays inside the fetched repository. The Git reader checks
      this, because only the reader knows the adapter directory. The lock check also refuses a path that is
      not relative, or that stays inside the adapter directory, because the adapter directory holds only the
      package of the adapter.
    - It has no build step of its own: no `setup.py` at its root, and `name`, `version` and `dependencies`
      stated as static values of `[project]`. A `[build-system]` table is not read, as for the adapter itself:
      Sync runs no build backend.
- **Every other local source stays refused** (FR-009): `editable`, `virtual` and `path`, and so does every Git
  source and every address. A uv workspace member is therefore refused. The refusal keeps the code
  `adapter-source-local-path`, and its message names the library and the condition it fails. A new code would
  change the API contract, the CLI and the clients for no gain.
- **Which directories an install includes** (FR-010). A member is a package of a `directory` source that the walk
  of the lock reaches from the project, directly or through another member. The walk is the walk that selects
  the libraries to download, with the same provided libraries. A directory of the repository that the project
  does not reach is not read. The lock of a member is not read: the lock of the project records every member
  with its path from the adapter directory.
- **What a member is.** A member holds a `pyproject.toml` and an `infrahub-sync-adapter.json`, and only `entry`
  of that declaration is read, to find its one top-level package. The member does not have to be a valid
  declaration of an installed version. Its name, version and requirements must agree with the lock of the
  project. Its package follows the rules of the package of the adapter: no byte code, no startup file and no
  compiled code. It must not have the name of the package of the adapter or of another member.
- **How the stored source holds a member.** The files of a member are keyed by its path from the adapter
  directory, normalized: `../genericrestapi/pyproject.toml`, `../genericrestapi/infrahub-sync-adapter.json` and
  `../genericrestapi/infrahub_sync_genericrestapi/...`. The format of the stored source does not change. Its
  SHA-256 is the checksum of the version, so it covers every member. A change to a member under the same
  adapter version is refused with `adapter-version-exists`, and needs a new version of the adapter (FR-016).
  A source with no member packs to the same bytes as before (FR-011).
- **How a worker installs a member.** As the package of the adapter: the files of its package, and a
  `*.dist-info` that Sync writes from its `pyproject.toml`. The worker downloads no wheel for it. The stored
  libraries hold a row for each member with the requirements that the lock records, as for the project, so
  the checks of the libraries at install, at start and at each run find each member. The comparison of the
  installed wheels with the stored libraries (FR-102) leaves out the members, as it leaves out the project.
- **What changes in the product store:** nothing. No table, column or store method changes.

## Consequences

- An administrator installs `peeringmanager` or `webex` from a commit of the adapters repository where they
  depend on `genericrestapi`, with no extra step.
- The checksum of a version depends on the files of its members. The release workflow of the adapters
  repository must give an adapter a new version when the code of a member changes.
- A worker check of a stored source (`worker_install.install_version`) cannot check that a member stayed inside
  the repository, because the stored source does not record the adapter directory. The install checked it,
  and the checksum binds the stored files to that check.
- A member that is a symbolic link or a submodule is refused as "not a directory of the commit".
- A second repository (FR-012 to FR-013 of spec 001) is not covered by this record.
