# Data model: grouped, parallel writes of the V3 apply

Nothing in the saved plan, its format or its checksum changes. The values below live in memory during one
apply, in the run's summary and failure record, and in the progress document.

## In memory, during one apply

### WriteGroupLimits

| Field | Type | Rule |
| --- | --- | --- |
| `batch_size` | int | At least 1. From `write_batch_size`, default 20. |
| `concurrency` | int | At least 1. From `write_concurrency`, default `max_concurrent_execution` (5). |

With both at 1, each group holds one operation and one group is in flight; the grouped loop still runs,
so a resume checks its creates.

### PreparedWrite

What `prepare_planned_write` returns for one operation, on the dispatching thread.

| Field | Type | Meaning |
| --- | --- | --- |
| `position` | int | The operation's position in the plan's stored order. |
| `operation` | PlannedOperation | The operation, unchanged. |
| `mutation` | str | `<Kind>Create` or `<Kind>Update`. |
| `input_data` | dict | The SDK's rendered input and variables. |
| `query` | dict | The selection of the answer: `ok`, `object { id }`. |
| `deltas` | tuple | The ADR 0074 relationship deltas to send after the `Update`, or empty. |
| `alone` | bool | The operation is sent in a request of its own (file objects, pool edges, 10 or more peers to resolve). |
| `known_id` | str or None | The recorded id of an update, or the id found by the resume check. |

### GroupOutcome

What `send_planned_group` returns, one entry for each prepared write of the group.

| Field | Type | Meaning |
| --- | --- | --- |
| `confirmed` | Mapping[position, str] | The node id Infrahub answered for each confirmed write, deltas included. |
| `refused` | Mapping[position, Refusal] | Infrahub's message for each refused alias, and `wrote` (`False` only when proven, see research R1). |
| `unconfirmed` | Mapping[position, str] | The writes whose outcome is not known, with the reason (transport failure, timeout, error that names no alias, success in a request with errors). |

A defect (an error that is neither an `infrahub_sdk.exceptions.Error` nor an HTTP or transport error)
propagates to the dispatching thread unchanged, as today.

### Group state transitions

```text
open --(full, tier change, alone, peer in flight)--> submitted --(answer)--> answered
answered: each position goes to applied, failed or unconfirmed
applied positions --(contiguous from the last reported)--> committed(index) reported in stored order
any failed or unconfirmed position --> no new submit; wait for in-flight; stopped(first not applied); raise
```

## ApplyRecord (`infrahub_sync/plan/models.py`)

Existing fields stay. New fields:

| Field | Type | Rule |
| --- | --- | --- |
| `failed_operations` | tuple[FailedOperation, ...] | In plan order. Each operation Infrahub or a check refused. |
| `unconfirmed_operations` | tuple[str, ...] | In plan order. Each operation sent whose outcome is not known. |
| `last_sent_position` | int or None | The highest plan position this execution sent. `None` when it sent nothing. |

`FailedOperation`: `operation_id`, `wrote` (`False` or `None`), `message` (Infrahub's message, or the
refusal's), `action`, `kind`, `identity`.

Derived values:

- `failed_operation`: the first operation, in plan order, of `failed_operations` and
  `unconfirmed_operations`. For the one-at-a-time loop it is the same as today.
- `failed_operation_wrote`: that operation's `wrote` (`None` for an unconfirmed one).
- `may_have_partially_written`: true when any failed operation has `wrote` other than `False`, or any
  operation is unconfirmed.
- `applied_operations`: every confirmed operation, in plan order. With groups, it can hold operations after
  `failed_operation`.

Invariant on a completed apply: unchanged (`applied ∪ skipped deletes` equals the plan's operations after
`start_after`).

## Run summary and failure record

`as_summary_keys()` adds `failed_operations` (list of objects with the fields above, `identity` included),
`unconfirmed_operations` and `last_sent_position`. The failure record of the service stores the same keys.
Each key is always present, as today. A record written before this change has none of them; readers treat
an absent key as an empty list or `None`.

## Progress document (`prefect_executions.apply_progress`)

Existing keys: `position`, `operation_id`, `total`, `start_after`, `saved_at`. New optional key:

| Key | Type | Meaning |
| --- | --- | --- |
| `group_span` | int | `batch_size × concurrency` of the apply that saved it: how many operations past `position` it could have sent. Absent for a one-at-a-time apply and for documents saved before this change (read as 1). |

The column is JSON, so no migration.

## Uncertain window (`infrahub_sync/service/resume_view.py`)

- Start: after the highest saved position, as today.
- End, in order of preference:
    1. `last_sent_position` of the latest write execution's own failure record;
    2. the failing operation of that record (records written before this change);
    3. when the last save is known to have succeeded: the 500th create or update after the start, plus
       `group_span` more;
    4. otherwise every remaining operation.

## Settings of the Infrahub destination

See [contracts/infrahub-write-settings.md](contracts/infrahub-write-settings.md).
