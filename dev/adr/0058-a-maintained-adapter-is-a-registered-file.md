# 58. A maintained source adapter is a registered file, built from its own project

**Status**: Superseded on 2026-12-07 by [ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md) and [ADR 0069](0069-the-infrahub-and-generic-rest-adapters-leave-the-sync-package.md)
**Date**: 2026-11-25
**Source**: `dev/specs/031-registered-adapters/spec.md` (FR-024, FR-033, FR-049),
`dev/specs/031-registered-adapters/plan.md` (Constitution Check, Delivery order),
`dev/specs/031-registered-adapters/research.md` (R11, R14, R16, R21)

This record is the written proposal and the migration plan that the Governance section of the
constitution requires for an amendment. It amends principle III and sets the constitution version
to 2.0.0.

## Context

Principle III of the constitution said that a new adapter MUST live in
`infrahub_sync/adapters/<name>.py`. Every adapter was therefore part of the Sync package:

- A correction in one adapter needed a release of Sync, and a deployment had to upgrade Sync to
  receive it.
- The client library of each source system was a dependency of the Sync package. Two client
  libraries that need different versions of a shared library could not be installed together.
- A run loaded the adapter module that was installed in the worker image. Nothing recorded which
  adapter code a run used.

Specification 031 delivers each maintained source adapter as an adapter file: one archive that
holds the adapter, its declaration and the libraries it carries. An administrator registers an
adapter file with the Sync API, and a run loads the registered version that its configuration
uses. An adapter file is built from a project of its own, so the rule of principle III about the
place of an adapter no longer describes the repository.

## Decision

- **Principle III is amended.** A maintained source adapter MUST live in its own project under
  `adapters/<name>/`, which builds the adapter file that an administrator registers. The Infrahub
  adapter is part of the Sync package and MUST live in `infrahub_sync/adapters/`. A new source
  adapter starts in `adapters/<name>/`.
- **The other rules of principle III stay.** Each adapter still provides a `diff` pathway before
  `sync` is enabled, ships a connection configuration schema and a sanitized example, documents
  its environment variables and its error cases, has a page under `docs/docs/adapters/`, and
  sends `diff`, `sync` and `apply` through the core sync engine.
- **The constitution version is 2.0.0.** The amendment redefines a principle, which the
  versioning rule of the constitution counts as a major change.

## Migration plan

The amendment is merged before the first adapter moves. The principle is worded so that it is
true at each step:

1. **Before any adapter moves.** Each maintained source adapter stays in
   `infrahub_sync/adapters/<name>.py`. A source whose adapter has no registered version is
   validated with the declaration of the Sync package, and its run loads the module of the Sync
   package, as before. No registration is refused for it.
2. **One change for each adapter.** Each change moves one adapter to `adapters/<name>/` with its
   tests, its example and its documentation page, and adds its adapter file to the image. An
   adapter that has no example or no page receives both in that change.
3. **After the last adapter moves.** The module resolution for the adapters of the Sync package
   and the dependency groups of the client libraries are removed. From then on a source adapter
   is loaded only from a registered adapter file.

A configuration names its adapter through its source. Since record 0062, every run of it loads the active version
of that adapter, and the first start of a release installs and activates the version that the image carries when
an adapter has no active version.

Existing code and configuration are affected as follows:

- **Adapters under `infrahub_sync/adapters/`.** They are not in breach of the amended principle
  until their move, because the principle names that place for an adapter that is not moved yet.
- **Packages that set `source.adapter`.** Registration refuses such a package with the finding
  `adapter-override-not-supported`, because a package can no longer name the code of its adapter.
  A stored configuration version that sets it stays readable, and an administrator registers a new
  configuration version without the setting.
- **Guides and knowledge pages that name `infrahub_sync/adapters/<name>.py`.** They are updated in
  the change that moves the first adapter and in the documentation step of specification 031.

## Consequences

- An adapter can be released without a release of Sync, and a deployment can register a new
  adapter version without an upgrade of Sync.
- The Sync package loses the client libraries of the source systems as dependencies once the last
  adapter is moved.
- Each run can record the adapter name, version and checksum that it loaded.
- The repository holds one project for each maintained source adapter, each with its own
  dependency lock. A change that touches several adapters touches several projects.
- Until the last adapter is moved, the repository holds adapters in two places, and a reviewer
  has to know which rule applies to which adapter.

## Alternatives considered

**Keep every adapter in the Sync package and add a second route for other adapters.** Two routes
would stay in the code, and a correction of a maintained adapter would still need a release of
Sync.

**Leave principle III as it was and record an exception for specification 031.** Each adapter
project would then break a principle for as long as it exists. The constitution says that it
governs where a document conflicts with it, so the principle has to state the rule that the
repository follows.

**Amend the principle after the last adapter is moved.** Every change that moves an adapter would
be reviewed against a principle that forbids it.
