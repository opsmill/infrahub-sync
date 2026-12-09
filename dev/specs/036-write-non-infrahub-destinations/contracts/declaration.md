# Contract: destination facts of an installed declaration

Changes to the declaration format of `dev/specs/031-registered-adapters/contracts/adapter-file.md`. `format_version`
stays 1.

## Fields

| Field | Default | Accepted values |
| --- | --- | --- |
| `roles` | required | `["source"]`, `["destination"]`, `["source", "destination"]` |
| `destination_write_operations` | `[]` | distinct items of `create`, `update`, `delete` |
| `destination_schema_read` | `false` | `true`, `false` |

## Install refusals

The first three are refused with the existing code `adapter-declaration-invalid` and the field name:

| Declaration | Field | Message |
| --- | --- | --- |
| role `destination` and `destination_schema_read` not `true` | `destination_schema_read` | must be true for an adapter with the role destination |
| `destination_schema_read: true` without the role `destination` | `destination_schema_read` | can be true only with the role destination |
| write operations without the role `destination` | `destination_write_operations` | can be stated only with the role destination |
| name `infrahub` | `name` | unchanged: refused with `adapter-name-reserved` (`infrahub_sync/service/adapter_checks.py:46`, spec 031 T276) |

## Registration and configuration check

| Situation | Finding |
| --- | --- |
| Destination adapter with no active version | `missing-adapter` at `/configuration/destination` |
| Destination adapter whose declaration has no role `destination` | the existing role finding (`infrahub_sync/configuration/validation.py:464`) |
| Requested write operation not declared | the existing unsupported write finding |
| `destination.settings.branch` set for a destination without branches | new: `destination-branch-unsupported` at `/configuration/destination/settings/branch` |

## Schedules

| Situation | Answer |
| --- | --- |
| Write target `branch-review` for a destination without branches | `422`, code `destination-has-no-branches` |
