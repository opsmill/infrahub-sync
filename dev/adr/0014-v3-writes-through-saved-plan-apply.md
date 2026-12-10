# 14. V3 writes through saved-plan apply

**Status**: Accepted
**Date**: 2026-09-28

## Context

The v3 Sync API builds a saved plan, verifies it, and applies its recorded operations. The direct
`Potenda.sync` method instead called DiffSync's `sync_from`, which dispatched to model `create` and
`update` methods. No v3 product entry point called that method. Keeping it and its Infrahub write
helpers made an unreachable path appear to be a supported way to change destination data.

## Decision

V3 destination writes execute only through saved-plan apply. The CLI `sync` command requests the
service's plan, verify, and apply lifecycle; it does not call DiffSync's `sync_from`. The direct
Prefect flow refuses a `sync` request. `Potenda.sync` and the Infrahub adapter's direct-write
helpers are removed. The load and diff paths still build the plan, and `apply_plan` still dispatches
recorded operations through `apply_planned_operation`.

## Consequences

An Infrahub destination write has a reviewed plan and the apply path's validation and record. Tests
of model `create` and `update` no longer describe v3 behavior. DiffSync still supplies those model
methods through inheritance, but v3 does not dispatch to them. The remaining adapters' legacy
write hooks are addressed separately.

## Follow-up, 2026-12-08: writes to destinations other than Infrahub

Source: `dev/specs/036-write-non-infrahub-destinations/spec.md` and
[ADR 0072](0072-destination-adapters-read-their-schema-through-a-class-method.md).

The decision above stays: every destination write goes through saved-plan apply, and the
DiffSync write path does not come back. Spec 036 lets a destination adapter installed from Git,
starting with Peering Manager, receive these writes. The adapter implements the same
`apply_planned_operation` and `new_peer_resolver` members that the Infrahub adapter implements,
and reads its schema with the class method `read_destination_schema`.

What spec 036 delivers on its branch:

- An installed declaration can state the role `destination`, `destination_write_operations`
  and `destination_schema_read`.
- Registration, the configuration check and `infrahub-sync configs convert` read the
  declaration of the active version of an installed destination adapter.
- Only an Infrahub destination has branches. For any other destination, the Sync API refuses a
  run request that names a branch and a schedule with the write target `branch-review`, with
  `destination-has-no-branches`, and the configuration check reports a declared branch with the
  finding `destination-branch-unsupported`. Branch review and proposed change review exist only
  for Infrahub.
- A failed HTTP write to such a destination is recorded as a failed operation and classified by
  its status code, with the new failure type `destination_unavailable` for 429 and 500 to 599.
- A run loads an installed destination adapter version on the sync worker (spec 031, T281).
  `plan` and `sync` load the active version and record it; `verify`, `apply` and `runs resume`
  load the version that the plan recorded. The run reads the destination schema with the class
  method `read_destination_schema` of the loaded adapter and writes through that adapter. A
  destination that names `infrahub` loads nothing and writes through the Infrahub adapter of
  Sync.
