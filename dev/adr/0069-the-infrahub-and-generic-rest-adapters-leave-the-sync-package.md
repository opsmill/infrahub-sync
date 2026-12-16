# 69. The Infrahub adapter and the Generic REST adapter leave the Sync package

**Status**: Accepted; amended by [ADR 0068](0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md) and [ADR 0073](0073-an-adapter-lock-may-take-another-directory-of-the-same-repository.md)
**Date**: 2026-12-07 (decided on 2026-12-05 and 2026-12-07), amended 2026-12-08 (see [Amendment, 2026-12-08](#amendment-2026-12-08-what-the-implementation-changed)), 2026-12-09 (see [Amendment, 2026-12-09](#amendment-2026-12-09-genericrestapi-is-a-directory-source-not-a-workspace-member)) and 2026-12-16 (see [Amendment, 2026-12-16](#amendment-2026-12-16-the-list-of-the-release-is-not-empty))
**Source**: `dev/specs/031-registered-adapters/spec.md` (Clarifications, session of 2026-12-05, decisions 9 and
10; session of 2026-12-07, questions 6 and 8, and the questions on the Infrahub module and on the version that
verify, apply and resume use), `dev/specs/031-registered-adapters/brief-adapters-workspace.md`

Supersedes the principle III part of record 0064. Supersedes record 0061 in part: the destination is no longer
the Infrahub adapter of the Sync package, imported by name.

This record is the written proposal and the migration plan that the Governance section of the constitution
requires for the amendment of principle III. Record 0067 is the proposal for the amendment of principle VI. Both
amendments are made in one change and set the constitution version to 3.0.0.

## Context

Principle III, as amended by records 0058 and 0064, said:

- a maintained source adapter lives in its own project under `adapters/<name>/`, which builds the adapter file
  that an administrator registers;
- the Infrahub adapter is part of the Sync package and MUST live in `infrahub_sync/adapters/`;
- `genericrestapi` MAY be part of the Sync package, as a base that other adapters build on, because a build
  refused a lock that took a library from a local path.

Record 0067 removes the adapter file, distributes the maintained adapters from
`opsmill/infrahub-sync-adapters`, makes that repository one uv workspace, and accepts workspace members inside
the fetched tree. The product owner decided on 2026-12-05 that the Sync image carries no adapter, and that the
Infrahub adapter is added "from git at bootstrap/startup". On 2026-12-07 the product owner gave that the
meaning below, in these words: "we should add the latest infrahub adapter, this way we do 2 things: add the
official adapter repo, add infrahub adapter".

## Decision

- **The Infrahub adapter leaves the Sync package.** It becomes a project of `opsmill/infrahub-sync-adapters`.
  All of its module moves, "for now". That covers four uses:
    - `PeerResolver`, used by the write surface of verify, apply and resume
      (`infrahub_sync/plan/write_surface.py`);
    - the SDK configuration and endpoint resolution, used by branch review in the Sync API
      (`infrahub_sync/service/branch_review.py`);
    - `InfrahubAdapter`, used by the Sync engine (`infrahub_sync/potenda/__init__.py`);
    - the destination module named by the runtime schema (`infrahub_sync/runtime_schema/worker.py`).
- **Bootstrap installs it.** On a new deployment, bootstrap registers `opsmill/infrahub-sync-adapters` as an
  adapter source, then installs the Infrahub adapter at the commit that the list of the release names (record
  0068). "Latest" means the latest version when the release was made, so two deployments of the same release
  run the same code.
- **The Sync API installs and pre-heats the Infrahub adapter**, as a sync worker does.
- **Verify, apply and resume use the Infrahub adapter version that the plan recorded**, so the code that writes
  is the code that planned. The expiry task keeps the source of that version while the run is unfinished. If
  that version cannot run under the current Sync, for example after an upgrade, apply is refused and a new plan
  is needed.
- **`genericrestapi` leaves the Sync package.** It becomes a member of the workspace of
  `opsmill/infrahub-sync-adapters` and an adapter that can be installed on its own. `peeringmanager` and `webex`
  depend on it as a member, and their copies of its code are removed.
- **The Sync package holds no adapter.**

### Amendment of principle III

The first three rules of principle III are replaced by two:

- A maintained adapter, the Infrahub destination adapter and `genericrestapi` included, MUST live in its own
  project in `opsmill/infrahub-sync-adapters` and is installed from Git.
- The Sync package and the Sync image MUST NOT carry an adapter.

The other rules of principle III stay: the existing adapter patterns, a `diff` pathway before `sync` is
enabled, a connection configuration schema and a sanitized example, the documentation of environment variables
and error cases, and the core sync engine for `diff`, `sync` and `apply`.

The amendment redefines a principle and removes a rule that was a MUST, which the versioning rule of the
constitution counts as a major change. Record 0058 counted its redefinition of principle III the same way.

## Migration plan

- **Order of changes.** The amendment is merged with or before the first change that moves code out of
  `infrahub_sync/adapters/`. Until the Infrahub adapter and `genericrestapi` are moved, they stay in
  `infrahub_sync/adapters/`. They are then in breach of the amended principle, and the amendment names this
  migration as the reason.
- **The Infrahub adapter.** It becomes a project of `opsmill/infrahub-sync-adapters`. The four uses above load
  it from the installed version: the Sync engine and the runtime schema on a sync worker, branch review in the
  Sync API, and the write surface of verify, apply and resume at the version that the plan recorded.
- **`genericrestapi`.** It becomes a workspace member, as `brief-adapters-workspace.md` describes, and the copies
  in `peeringmanager` and `webex` are removed.
- **Configurations.** A source or destination that names `infrahub` now names an installed adapter with a
  version. Record 0062 said that a source that names `infrahub` uses the adapter of the Sync package and has no
  version; that rule goes. Nothing of this model is released, so no stored configuration needs a change.
- **Documentation.** Guides and knowledge pages that name `infrahub_sync/adapters/` are updated in the change
  that moves each adapter.

## Consequences

- Every plan and sync needs the Infrahub adapter, so a deployment can run nothing until its install succeeds.
- Verify, apply and resume load adapter code. Before this change they loaded none.
- The Sync API imports code installed from Git, for branch review. That process holds the encryption key and
  every stored credential. The product owner accepted this on 2026-12-07 as a known risk, for now:
    - only the official Infrahub adapter, at the commit that the list of the release pins, is expected there;
    - an administrator who installs another Infrahub adapter gives it the privileges of the Sync API;
    - the decision is reviewed again when the Infrahub module is split.
- A fix of the Infrahub adapter can be released without a release of Sync, and installed by an administrator.
- A plan made before an upgrade can need a new plan when its Infrahub adapter version cannot run under the new
  Sync.
- `peeringmanager` and `webex` take the Generic REST code from one member instead of keeping copies.

## Alternatives considered

- **Keep the Infrahub adapter in the Sync package (principle III as amended by record 0058).** The product owner
  chose to install it from Git at bootstrap, which also registers the official adapter source.
- **Move only part of the Infrahub module.** The product owner chose to move all of it "for now". Whether part
  of it returns later is not known.
- **Verify, apply and resume use the active Infrahub adapter version.** A newer version could then write a plan
  that an older version made. The product owner chose the version that the plan recorded.
- **Keep `genericrestapi` in the Sync package (record 0064).** Record 0064 kept it there because a build refused
  a library from a local path. Record 0067 accepts workspace members, so that reason no longer holds.

## Amendment, 2026-12-08: what the implementation changed

The decision stands. On 2026-12-08 the move is made for `genericrestapi` only:

- `genericrestapi` left the Sync package. Its project is in `opsmill/infrahub-sync-adapters`, and a configuration
  whose source names it needs an installed version, like every other source adapter. `SYNC_ADAPTER_NAMES` holds
  only `infrahub`.
- The Infrahub module is still in `infrahub_sync/adapters/`, with the helpers that the adapter projects import,
  and the four uses import the Infrahub module of the Sync package. The Sync API neither installs nor pre-heats an Infrahub adapter, so the
  known risk of an Infrahub adapter installed from Git in the Sync API does not apply yet.
- An install of an adapter named `infrahub` is refused with `adapter-name-reserved`. When the list of the
  release names the Infrahub adapter, the start pass registers the adapter source `opsmill` and records the
  install of `infrahub` as pending.
- The list of the release ships empty (record 0068), so bootstrap installs no Infrahub adapter.

How the four uses load an installed version is not decided.

## Amendment, 2026-12-09: genericrestapi is a directory source, not a workspace member

[ADR 0073](0073-an-adapter-lock-may-take-another-directory-of-the-same-repository.md) refuses a uv workspace
member at install, so `opsmill/infrahub-sync-adapters` has no uv workspace. An adapter that depends on
`genericrestapi` takes it as a `directory` source of the same repository, which an install accepts when it has
no build step of its own. The body above is unchanged; where it describes `genericrestapi` as a workspace
member, this amendment takes precedence.

## Amendment, 2026-12-16: the list of the release is not empty

The list of the release now names ten adapters of `opsmill/infrahub-sync-adapters` ([record 0068](0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md), [amendment of
2026-12-16](0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md#amendment-2026-12-16-the-list-names-the-first-tagged-versions)). It still names no `infrahub`, so bootstrap still installs no Infrahub adapter. The body above is
unchanged; where it says the list ships empty, this amendment takes precedence.
