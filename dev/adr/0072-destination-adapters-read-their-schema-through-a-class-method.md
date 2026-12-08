# 72. Destination adapters read their schema through a class method

**Status**: Accepted for the method, the declaration field, the capabilities invariant and the peer resolver
Protocol. Proposed, and waiting for the product owner, for the destination check as a worker job.
**Date**: 2026-12-08
**Source**: `dev/specs/036-write-non-infrahub-destinations/spec.md` (FR-003, FR-005, FR-006, FR-022, FR-024),
`dev/specs/036-write-non-infrahub-destinations/research.md` (R1, R2, R4, R8),
`dev/specs/036-write-non-infrahub-destinations/contracts/destination-adapter.md`,
`dev/specs/036-write-non-infrahub-destinations/contracts/destination-check-job.md`

## Context

Sync V3 writes only to Infrahub ([ADR 0014](0014-v3-writes-through-saved-plan-apply.md)). Spec 036 lets a team write
a saved plan to another tool, starting with Peering Manager, through a destination adapter that is installed from
Git and lives outside the Sync package ([ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md),
[ADR 0069](0069-the-infrahub-and-generic-rest-adapters-leave-the-sync-package.md)).

Before a plan, Sync reads the destination schema. Until this change, Sync found the schema read in a table inside
Sync, keyed by adapter name (`ADAPTER_CODE` in `infrahub_sync/configuration/capabilities.py`). Only Infrahub had an
entry, and the declared fact `destination_schema_validation` was true exactly when that entry existed. An installed
adapter cannot add an entry to a table inside Sync.

Three more facts set the limits of the decision:

- The Sync API, the registration, the install and the health check never import adapter code (spec 036, FR-011).
  They need the destination facts of an adapter from its declaration alone.
- The peer resolver that a destination hands to each `apply_planned_operation` call was a concrete class of the
  Infrahub module ([ADR 0002](0002-planned-write-destination-protocol.md)), so a second destination could not
  implement the write surface without importing the Infrahub adapter.
- This work does not edit `infrahub_sync/adapters/` (design decision 6). The Infrahub adapter keeps its current
  code until it moves out of Sync on PR #465.

## Decision

### The schema-read method

A destination adapter class provides the class method `read_destination_schema(package, branch)`. It returns the
JSON-native destination schema snapshot, in the shape of `DestinationSchemaAccessor`
(`infrahub_sync/configuration/capabilities.py`), and raises `DestinationSchemaReadError` for a read that fails.
`branch` is `None` for a destination without branches. The method reads the destination token from the context
variable that the context manager `destination_token` sets, so a caller reads the schema without building an
adapter instance. Sync does not yet offer a public function that an adapter outside Sync calls to read that token.

In a run, Sync calls this method on the destination class for a destination outside the Sync package, and refuses
the run before any read when the class has no such method (`infrahub_sync/runtime_schema/worker.py`,
`DESTINATION_SCHEMA_READ_METHOD`). For Infrahub, the read keeps coming from `ADAPTER_CODE` until the Infrahub module
moves out of Sync (FR-007).

### The declaration field

An installed declaration can state three destination facts (`infrahub_sync/adapter_files/declaration.py`):

- the role `destination`, alone or with `source`;
- `destination_write_operations`, a list of distinct items of `create`, `update` and `delete`, empty by default;
- `destination_schema_read`, a yes/no field, `false` by default.

An install refuses a declaration with the role `destination` that does not state `destination_schema_read: true`,
a declaration with `destination_schema_read: true` and no role `destination`, and a declaration that states write
operations without the role `destination`. Each refusal uses the code `adapter-declaration-invalid` and names the
field. `format_version` stays 1, and every declaration installed before this change parses to the same facts.

### The capabilities invariant

`destination_schema_validation` is `destination_schema_read or accessor is not None`. An accessor implies
validation, but validation does not imply an accessor. In a process that has not loaded the destination adapter,
such as the Sync API, the declared field sets the fact without a schema-read function. Only a process that has
loaded the adapter holds the function.

### The peer resolver Protocol

`infrahub_sync/plan/peer_resolver.py` defines `PeerResolver` as a `runtime_checkable` Protocol with
`remember(kind, identity, node_id)` and `resolve(*, peer_kind, identity, referring_operation_id)`, the signatures of
the Infrahub resolver class. A peer that cannot be resolved raises `PeerNotFoundError` or `PeerAmbiguousError` from
`infrahub_sync/plan/errors.py`.

### The destination check as a worker job (proposed)

This part is not built. It waits for the product owner's decision on an amendment of constitution Principle VI.

The proposal of research R8:

- A new table of destination check jobs in the product store, and a new stage `destination-check` of the existing
  service flow, submitted to the existing work pool.
- When destination checks are requested, the two routes `POST /configs/validate` and
  `POST /configs/{config_id}/versions/{registry_version}/validate` answer `202` with the job, and
  `GET /configs/checks/{check_id}` returns its state and result.
- A sync worker claims the job with a fresh proof, loads the destination adapter, calls `read_destination_schema`,
  and records the findings.

The job needs the stored destination credential on a sync worker. Principle VI allows the Sync API to release a
stored value only through the worker route that releases the values of a run in progress. The proposed text, added
to that rule: "or to a sync worker that holds an active claim of a destination check job that an administrator
started; the release is bound to the proof of that claim and is limited to the credential that the destination of
the checked package names." Only the product owner can approve it.

Until the job exists, the check of a configuration whose destination is an installed adapter that states
`destination_schema_read: true` reads nothing in the Sync API. It answers `destination_read: "not_read"` with no
error finding, and records the reason `worker` in its result. The check of an Infrahub destination stays
synchronous in the Sync API.

## Consequences

- An adapter author writes the schema read as a method of the adapter class, and states one yes/no field in the
  declaration. Registration and the configuration check read that field without importing the adapter.
- A configuration whose destination is an installed adapter that states the role `destination` can be registered
  and checked, and `infrahub-sync configs convert` converts a v2 configuration with such a destination.
- A run through an installed destination adapter is not possible yet. Only a test passes the destination classes
  to a run, through the parameter `registered_destination` of `build_runtime_model_plan`. A run loads an installed
  destination adapter version once the adapter loader of spec 031 T281 lands on PR #465. The check that delays a
  scheduled start also keeps its current schema read until then.
- The write surface is not yet typed with the Protocol. `infrahub_sync/plan/write_surface.py` still imports the
  resolver class of the Infrahub adapter, because the Infrahub adapter types its `peers` parameter with its own
  class, and that file is in `infrahub_sync/adapters/`. The Infrahub module adopts the Protocol when it moves out of
  Sync.
- `isinstance` against the Protocol checks that the members exist, not their signatures, as ADR 0002 states for the
  write surface. `ty` checks the signatures where a resolver is typed as one.
- If the product owner refuses the amendment of Principle VI, the check is written again as a run record for each
  check, which Principle VI already allows, and contracts/destination-check-job.md is replaced.

## Alternatives Considered

- **`format_version: 2` for the declaration** (R1). Rejected: no field changes meaning, and every installed
  declaration would need a migration.
- **Name the field `destination_schema`, as in the design's example** (R1). Rejected: the name reads as a schema,
  not as a yes/no fact.
- **An instance method for the schema read** (R2). Rejected: the read happens before the adapter is built.
- **A function named in the declaration** (R2). Rejected by the user (design decision 7).
- **Add `destination_schema_read: true` to the Infrahub declaration in the Sync package** (R4). Rejected: design
  decision 6 forbids edits to `infrahub_sync/adapters/`. The Infrahub move adds the field.
- **A run record for each destination check** (R8). Rejected for now: the check would appear in the run list and
  history, and a run without a plan has no stage to hold. It stays the fallback if the amendment is refused.
- **A PostgreSQL `LISTEN`/`NOTIFY` channel that workers claim, as for pre-heat** (R8). Rejected: pre-heat has no
  result to return and needs no credential.
- **Keep the Infrahub check synchronous and queue only the other destinations** (R8). Rejected: the design applies
  the job to every destination.
