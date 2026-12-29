# 72. Destination adapters read their schema through a class method

**Status**: Accepted. The destination check as a worker job was accepted on 2026-12-08, with the product owner's
amendment of constitution principle VI to version 4.1.0. Amends
[ADR 0057](0057-the-sync-api-stores-credentials-and-releases-them-to-the-worker-account.md). Amended by
[ADR 0076](0076-an-account-can-have-five-destination-checks-that-have-not-ended.md), which is proposed and limits the
destination checks of one account.
**Date**: 2026-12-08, amended 2026-12-16 (see [Amendment, 2026-12-16](#amendment-2026-12-16-the-sync-configuration-names-and-adr-0054))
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

### The destination check as a worker job

The product owner decided on 2026-12-08 that every destination, Infrahub included, runs this check as a worker job:
"everybody in the worker or in the API, but not mixed". The Sync image carries no vendor client (spec 031 FR-004),
so only a sync worker can run the schema read of an adapter. The Sync API no longer reads a destination schema.

- The product store holds a table of destination check jobs (`infrahub_sync/product_store/destination_checks.py`).
  A row holds the account that started the check, the package of an unregistered package or the configuration
  version, the stored credential that the destination names, the branch, the page of findings that the request
  asked for, the state (`queued`, `running`, `done`, `failed`), the claim (worker, flow run, verifier of the proof,
  expiry) and the result or the failure type. A row that ended more than seven days ago is removed when a new row
  is written: the product store removes no run record, so the jobs have their own retention.
- When destination checks are requested (`branch`, or `destination=true` for any destination), the two routes
  `POST /configs/validate` and `POST /configs/{config_id}/versions/{registry_version}/validate` run the checks
  that read no destination, write the row, submit a flow run of the stage `destination-check` to the work pool,
  and answer `202` with the job. `GET /configs/checks/{check_id}` returns the state and, when the job is done,
  the answer that the route gave before checks became jobs. Starting a check needs permission to manage
  configurations; only the account that started it, or an administrator, reads it.
- A new check of the same account for the same configuration version, or the same unregistered package, replaces
  the earlier check that is queued or running: that check ends as `failed` with the failure `replaced`, so a worker
  can no longer claim it, receive its credential or record its result. A row that ended, or that no worker
  claimed, more than seven days ago is removed with its package.
- A sync worker claims the row with a fresh proof; the store keeps only its verifier, and the claim expires after
  ten minutes. The worker loads the destination adapter: the Infrahub module of Sync for Infrahub, until it moves,
  and for any other destination the active version of the installed adapter, through the loader of spec 031
  T281 with no run, installed from its stored source when the worker does not hold it. It asks
  `POST /worker/destination-checks/{check_id}/credentials` for the destination credential, runs the checks that
  the Sync API ran before, and records the result.

Constitution principle VI is amended to version 4.1.0 with the text of research R8, in the wording that the product
owner decided on 2026-12-08: "or to a sync worker that holds an active claim of a destination check job that an
account holding manage-configurations started; the release is bound to the proof of that claim and is limited to
the credential that the destination of the checked package names." The
release checks, in the transaction that records its event, that the job runs for the worker and flow run that
ask, that the proof matches the verifier, that the claim has not expired, and that the account that started the
check is active and still holds `manage-configurations` (an administrator, or an account with the Configuration
Manager role). The event
`credential.released` names the worker, the account that started the check, the credential and its revision,
and has no run.

The answer `202` on the two existing routes is a breaking change of the HTTP API: an older command line that sends
`branch` receives a body with no destination findings and ignores `check_id`.

## Consequences

- An adapter author writes the schema read as a method of the adapter class, and states one yes/no field in the
  declaration. Registration and the configuration check read that field without importing the adapter.
- A configuration whose destination is an installed adapter that states the role `destination` can be registered
  and checked, and `infrahub-sync configs convert` converts a v2 configuration with such a destination.
- A run loads the installed destination adapter version through the adapter loader of spec 031 T281 and passes it
  to `build_runtime_model_plan` as `registered_destination` (spec 036 T029). The check that delays a scheduled
  start and the destination check job load the active version with no run (T030, T032). This branch is stacked on
  the branch of T281.
- The write surface is not yet typed with the Protocol. `infrahub_sync/plan/write_surface.py` still imports the
  resolver class of the Infrahub adapter, because the Infrahub adapter types its `peers` parameter with its own
  class, and that file is in `infrahub_sync/adapters/`. The Infrahub module adopts the Protocol when it moves out of
  Sync.
- `isinstance` against the Protocol checks that the members exist, not their signatures, as ADR 0002 states for the
  write surface. `ty` checks the signatures where a resolver is typed as one.
- A site with no live sync worker can no longer check a configuration against its destination: the check stays
  queued, and the page and the command line say that no worker has taken it.
- The Sync API process holds no destination token for a schema read. The token reaches only the sync worker that
  holds the claim of the job.

## Alternatives Considered

- **`format_version: 2` for the declaration** (R1). Rejected: no field changes meaning, and every installed
  declaration would need a migration.
- **Name the field `destination_schema`, as in the design's example** (R1). Rejected: the name reads as a schema,
  not as a yes/no fact.
- **An instance method for the schema read** (R2). Rejected: the read happens before the adapter is built.
- **A function named in the declaration** (R2). Rejected by the user (design decision 7).
- **Add `destination_schema_read: true` to the Infrahub declaration in the Sync package** (R4). Rejected: design
  decision 6 forbids edits to `infrahub_sync/adapters/`. The Infrahub move adds the field.
- **A run record for each destination check** (R8). Rejected: the check would appear in the run list and history,
  and a run without a plan has no stage to hold.
- **A PostgreSQL `LISTEN`/`NOTIFY` channel that workers claim, as for pre-heat** (R8). Rejected: pre-heat has no
  result to return and needs no credential.
- **Keep the Infrahub check synchronous and queue only the other destinations** (R8). Rejected by the product owner
  on 2026-12-08: every destination runs in the worker, not mixed.

## Amendment, 2026-12-16: the sync configuration names and ADR 0054

The file that this record calls a package is now called a sync configuration. The class method that
Sync calls is `read_destination_schema(sync_configuration, branch)`: its first parameter is the parsed
sync configuration (`infrahub_sync/runtime_schema/worker.py`, `dev/guides/adding-an-adapter.md`).

The destination check as a worker job also changes [ADR 0054](0054-a-package-can-be-validated-before-it-is-registered.md). With a branch or `destination=true`,
`POST /configs/validate` runs the checks that read no destination, queues a destination check job for a
sync worker and answers `202` with the job (`check_configuration` in `infrahub_sync/service/config_routes.py`).
Without them, the route answers with the findings, as ADR 0054 describes. The body above is unchanged.
