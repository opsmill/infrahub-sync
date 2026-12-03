# 60. A configuration uses one adapter version, and a move changes it

**Status**: Superseded by 0062
**Date**: 2026-11-26
**Source**: `dev/specs/031-registered-adapters/spec.md` (Clarifications of 2026-11-24, FR-022 to
FR-022b, FR-026 to FR-026c, FR-033, FR-035 to FR-041a, FR-043), `dev/specs/031-registered-adapters/research.md`
(R11, R12, R13, R14), `dev/specs/031-registered-adapters/data-model.md`,
`dev/specs/031-registered-adapters/contracts/http-api.md`

## Context

Record 0058 makes each maintained source adapter a registered file, with versions that an
administrator registers through the Sync API. Several versions of one adapter can then be registered
at the same time, and Sync has to know which one a run loads.

The brief of specification 031 said that a configuration version records the adapter version it was
validated with. The first design of the plan wrote the adapter version into the package of a new
configuration version. The critique of that design found two defects:

- The registry has a unique index on the configuration and the checksum of the package, and returns the
  existing configuration version for a known checksum. A move back to an adapter version used before
  builds content that the registry already holds, so the registry returns the earlier configuration
  version and the latest one stays as it was.
- A package registered again without the field would take the newest adapter version, which changes
  the adapter of a configuration without an action of the administrator.

A schedule names one configuration version. With the adapter version inside the configuration version,
every schedule would have to be changed after a move.

The product owner did not decide where the adapter version is held during the grilling of the brief.
The decision below was taken during the specification and after the critique, from the code.

## Decision

- **The configuration holds the adapter version it uses.** A table `configuration_adapters` holds, for
  each configuration and role, the adapter version in use. A move changes this row. It creates no
  configuration version and changes no schedule.
- **Sync records each validation.** A table `configuration_version_adapters` holds each pair of a
  configuration version and an adapter version that validation accepted. "Validated" means the findings
  that registration computes from the package and the declaration, and the check that each stored
  credential the package names fits the credential settings of the declaration. It does not include the
  read of the destination schema.
- **A run uses what was validated.** The process of a run reads the adapter version of its
  configuration when the run starts, and loads it only when its configuration version was validated
  with that adapter version. When no such validation is recorded, the run validates its configuration
  version first, records the validation when there is no error finding, and is refused before any read
  otherwise.
- **A new configuration uses the newest version.** When a configuration is first registered, Sync uses
  the newest registered version of its adapter that supports the running Sync version. A later
  configuration version is validated with the adapter version in use and does not change it, unless the
  request names another registered adapter version. Sync then validates the new version with that
  adapter version and, when it passes, registers it and changes the adapter version of the
  configuration in one transaction.
- **A move validates what can run without a person choosing it.** For each configuration, the move
  validates the latest configuration version and each configuration version that a schedule that is not
  deleted names, against the declaration of the target. The configuration moves only when none of these
  has an error finding. Each configuration moves in its own transaction, with its own event, so an
  interrupted move leaves each configuration moved or not moved, and the same move started again moves
  the rest. A dry run reports the same result and changes nothing.
- **Creating or changing a schedule validates its configuration version** with the adapter version of
  the configuration, and is refused when there is an error finding.
- **No adapter version is chosen for an existing configuration.** A configuration registered before
  this change has no row. Its runs are refused before any read with `adapter-version-not-recorded`, and
  a move accepts it. Each start of the Sync API reports such configurations. The bootstrap job does not
  attach a version, because its rule is that nothing in bootstrap decides which package runs, and the
  product store does not upgrade a database in place.
- **A version in use cannot be removed.** A removal is refused while a configuration uses the version,
  and the refusal names those configurations and their schedules that are not deleted. A configuration
  cannot be deleted, so a configuration that nobody runs any more is moved first.
- **The Infrahub adapter has no version.** A source or a destination that names `infrahub` uses the
  adapter of the Sync package, and no adapter version is recorded or loaded for it.

## Consequences

- A move back to an earlier adapter version is one changed row, under the same validation as any move.
- A schedule follows a move with no change, because it names a configuration version and the adapter
  version is read at run start.
- A run that waits to start while its configuration moves uses the adapter version that the
  configuration uses when the run starts, never a mix.
- An earlier configuration version that a person starts by hand after a move, or that a schedule is
  changed to name, has no recorded validation with the new adapter version. Its run or the schedule
  change validates it. Without this rule such a run could not start and no command could repair it.
- A package that is valid for only one of two adapter versions is registered with the adapter version
  named in the same request. Without that, the new configuration version would be validated with the
  version in use and the move would validate the latest version against the target, and each would
  block the other.
- A deployment of an alpha release needs one action of the administrator after the upgrade: a move of
  each configuration. Until then its runs are refused.
- The adapter version of a configuration is not part of the immutable configuration version. The rule
  "a run uses exactly what was validated" is kept by the validation rows, not by one record that never
  changes.
- The service validates a new configuration version before the registry stores it, on another
  connection. The store method compares the adapter version that the service validated with under the
  lock of the row, and answers `409 config-adapter-changed` when a move changed it in between.

## Alternatives considered

**The adapter version in the package of a new configuration version.** The first design. Rejected for
the two defects of the context.

**A new configuration version for each move, with the unique index widened.** It changes an index of an
existing table, and every schedule would still have to be changed after a move.

**Each run uses the newest registered version.** Rejected in the grilling of the brief: a newer adapter
version reaches configurations only through an explicit move.

**The bootstrap job attaches the newest version to existing configurations.** It would let bootstrap
decide which code a configuration runs, which its own rule forbids.
