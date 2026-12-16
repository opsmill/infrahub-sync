# Data model: grouped, parallel writes of the V3 apply

Nothing in the saved plan, its format or its checksum changes. The values below live in memory during one
apply, in the run's summary and failure record, and in the progress document.

## In memory, during one apply

### WriteGroupLimits

| Field | Type | Rule |
| --- | --- | --- |
| `batch_size` | int | At least 1. From `write_batch_size`, default 20 (spec D16, 2026-12-15). |
| `concurrency` | int | At least 1. From `write_concurrency`, default 5 (spec D16, 2026-12-15). |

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
| `known_id` | str or None | The recorded id of an update, or the id found by the resume check. A create with a `known_id` is prepared as an update (owner on added edges only, ADR 0074 read and delta). |
| `transient_resend` | bool | The write may be sent again, alone, after a transient database error (spec D15). False for a kind that inherits `CoreGroup` or `CoreThread`, a write that sets `profiles`, and a write with a pool edge (research R1). |

### GroupOutcome

What `send_planned_group` returns, one entry for each prepared write of the group. The adapter reads the
raw answer: its status, its headers, `data` and `errors` (research R4).

| Field | Type | Meaning |
| --- | --- | --- |
| `confirmed` | Mapping[position, str] | The node id Infrahub answered in `data` for each confirmed write, deltas included, also when another alias of the group was refused. |
| `refused` | Mapping[position, Refusal] | Infrahub's message for each alias an error's `path[0]` names, and `wrote` (`False` only when proven, see research R1). A group whose resends after a shed HTTP 429 are used up, whose wait before a resend ended on the stop signal, or whose request was not sent because the stop signal was set, is refused with `wrote = False`. `Refusal.sent` is `False` for the last two, which Infrahub did not refuse (code review of 2026-12-16); `sent = False` requires `wrote = False`. |
| `unconfirmed` | Mapping[position, str] | The writes whose outcome is not known, with the reason: transport failure, timeout, a body that is not JSON, an HTTP 429 without the shed marker, an alias that the answer neither confirms nor refuses, an error that names no alias, delta pages cut short by the stop signal. |
| `errors` | Mapping[position, exception] | For a refused or unconfirmed write, the exception the one-at-a-time write raised for it. The engine reads it only to describe the failure and to chain it as the cause. Not part of the outcome's equality (research R9, finding during implementation). |
| `resends` | int | The requests that sent one write again, alone, after a transient database error (spec D15), and that Infrahub answered (not shed with HTTP 429, and not failed in transport); 0 when none. A write confirmed by a resend is in `confirmed`; one still refused after 3 resends is in `refused` with `wrote = None`; one whose resend failed in transport is in `unconfirmed`. |

A defect (an error that is neither an `infrahub_sdk.exceptions.Error` nor an HTTP or transport error)
propagates to the dispatching thread unchanged, as today.

### ExistingNode

What `existing_create_ids` returns for each create of a resume (research R10).

| Value | Meaning | What the engine does |
| --- | --- | --- |
| `none` | No node holds the key. | Sends `<Kind>Create`. |
| `one(id)` | One node holds the key, and its key values hold the run's source. | Prepares the create as an update with `known_id = id`. |
| `not_imported(id)` | One node holds the key, and its key values hold another source or none. | Refuses: `CreateNodeExistsError`, `wrote = False`. |
| `several(count)` | Several nodes hold the key. | Refuses: `CreateKeyAmbiguousError`, `wrote = False`. |
| `unfilterable` | The key cannot be expressed as a filter, or a component has no value. | Refuses: `CreateKeyUnfilterableError`, `wrote = False`. |
| `unfilterable_on(component)` | As `unfilterable`, and names the component of the key that cannot be read. | Refuses: `CreateKeyUnfilterableError` naming `component`, `wrote = False`. |

Two optional fields describe what the check read, so that the refusal names it. Neither is part of the
value's equality: `ExistingNode.one("id-1", key=...) == ExistingNode.one("id-1")`.

| Field | Type | Set by | Use |
| --- | --- | --- | --- |
| `key` | Mapping[str, Any] or None | `one(id, key=...)`, `not_imported(id, key=...)`, `several(count, key=...)` | The key the check filtered on: each component's value, a relationship by its peer's identity. `CreateNodeExistsError` and `CreateKeyAmbiguousError` name it; without it they name the operation's identity. |
| `component` | str or None | `unfilterable_on(component)` | The component that has no value or cannot be a filter. Allowed only with the state `unfilterable`; any other state with a `component` is refused when the value is built. `CreateKeyUnfilterableError` names it; without it, the error says the destination named no component. |

### Group state transitions

```text
open --(full, tier change, alone, peer in flight)--> waits while the distance limit is reached --> submitted --(answer)--> answered
answered: each position goes to applied, failed or unconfirmed
applied positions --(contiguous from the last reported)--> committed(index) reported in stored order
any failed or unconfirmed position, or should_stop() --> no new submit; wait for in-flight; stopped(first not applied); raise
lost write lock --> no new submit; stop signal set; wait for in-flight; stopped(first not applied); raise
interrupt or defect --> cancel queued; stop signal set; wait for running; stopped(first not applied); re-raise
```

The distance limit (spec FR-004): a group is not submitted when it would put more than
`batch_size × concurrency` creates and updates between the first operation not yet answered and the last
operation sent.

## ApplyRecord (`infrahub_sync/plan/models.py`)

Existing fields stay. New fields:

| Field | Type | Rule |
| --- | --- | --- |
| `failed_operations` | tuple[FailedOperation, ...] | In plan order. Each operation Infrahub or a check refused, and each operation not sent because the apply stopped (`sent = False`). |
| `unconfirmed_operations` | tuple[str, ...] | In plan order. Each operation sent whose outcome is not known. |
| `last_sent_position` | int or None | The highest plan position this execution sent. `None` when it sent nothing. |
| `transient_resends` | int | At least 0. The resends of single writes after a transient database error, in every group of this execution (spec D15, 2026-12-15). |

`FailedOperation`: `operation_id`, `wrote` (`False` or `None`), `message` (Infrahub's message, or the
refusal's), `action`, `kind`, `identity`, and `sent` (`True` by default; `False`, with `wrote = False`, for
an operation not sent, or not sent again after a shed HTTP 429, because the apply stopped).

Derived values:

- `failed_operation`: the first operation, in plan order, of `failed_operations` and
  `unconfirmed_operations`. For the one-at-a-time loop it is the same as today.
- `failed_operation_wrote`: that operation's `wrote` (`None` for an unconfirmed one).
- `may_have_partially_written`: true when any failed operation has `wrote` other than `False`, or any
  operation is unconfirmed.
- `applied_operations`: every confirmed operation, in plan order. With groups, it can hold operations after
  `failed_operation`, including the other operations of a partly refused group whose alias answered with a
  node id (research R4).

Invariant on a completed apply: unchanged (`applied ∪ skipped deletes` equals the plan's operations after
`start_after`).

## Run summary and failure record

`as_summary_keys()` adds `failed_operations` (list of objects with the fields above, `identity` included),
`unconfirmed_operations`, `last_sent_position` and, since 2026-12-15, `transient_resends`. The failure record of the service stores the same keys,
and, since the second code review of 2026-12-16, `carried_last_sent_position` (contracts/apply-record.md).
Each key is always present, as today. A record written before this change has none of them; readers treat
an absent key as an empty list or `None`.

## Progress document (`prefect_executions.apply_progress`)

Existing keys: `position`, `operation_id`, `total`, `start_after`, `saved_at`. New optional key:

| Key | Type | Meaning |
| --- | --- | --- |
| `group_span` | int | `batch_size × concurrency` of the apply that saved it: how many operations past `position` it could have sent (the distance limit bounds it). The grouped loop always writes it, so at 1 and 1 it is 1. Absent for a destination without the grouped capability and for documents saved before this change (read as 1). |

The column is JSON, so no migration.

## Uncertain window (`infrahub_sync/service/resume_view.py`)

- Start: after the highest saved position, as today.
- End, in order of preference:
    1. `last_sent_position` of the latest write execution's own failure record;
    2. the failing operation of that record (records written before this change);
    3. when the last save is known to have succeeded: the 500th create or update after the start, plus
       `group_span` more; the distance limit of the grouped loop makes this a bound (independent review E4);
    4. otherwise every remaining operation.
- The end is never before the highest position an earlier write execution of the run sent (second code review
  of 2026-12-16): the largest of `carried_last_sent_position` in the latest record and the
  `last_sent_position` and `carried_last_sent_position` of every earlier record still stored. Those
  operations may have been written while no commit marker passed them. A position at or before the marker
  changes nothing, because the window starts after the marker. For example: a first apply sent up to position
  99 and saved the marker at 19; a resume sent up to 39 and failed; the window is 20 to 99.

## Settings of the Infrahub destination

See [contracts/infrahub-write-settings.md](contracts/infrahub-write-settings.md).
