# Stored data after the removal of plan approval

## `product_runs`

- **Removed columns**: `approved_by`, `approved_at`, `approved_checksum`, `approval_reason`. They
  leave the `CREATE TABLE` statement and every statement that reads or writes them.
- **Earlier database**: the four columns join `_COLUMNS_REMOVED_SINCE_AN_EARLIER_BUILD`. A
  database that still holds any of them is refused before any statement runs, with
  `EarlierProductDatabaseError`, whose message names `product_runs` and the columns (research
  R1). The operator creates the database again; there is no migration.

## Run record and run resource

- The run record loses its approval (`RunApproval`: who approved, when, which checksum, why).
- The run resource of the HTTP API and the client lose the `approval` field.

## Run events and mutation receipts

- The run event of an accepted approval is removed.
- Mutation receipts of the operation `approve` are no longer written. The exemption of
  `SERVICE_ANSWERED_OPERATIONS` in `MutationReceipt._require_accepted_response` is removed with
  the set.

## Enumerations

| Enumeration | Removed value | Values that stay |
| --- | --- | --- |
| `AutomaticResumeReason` | `approval-missing` | all others |
| `ScheduleStateReason` | `approval-required` | `owner-not-found`, `repeated-failures` |
| Schedule start outcome | `skipped-approval-required` | all others, including `skipped-approved-change-open` |
| Refusal codes | `approval-required`, `approval-checksum-mismatch`, `approval-required-for-sync`, `approval-required-for-schedule`, `already-approved` | all others |

## Unchanged

- The saved plan and its checksum.
- Role requests (spec 034) and their state `pending` / `approved` / `declined`.
- Branch review records and Infrahub's proposed change state `approved`.
