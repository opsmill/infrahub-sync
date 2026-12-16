# Contract: the apply record, the run summary and the failure record

## Run summary keys (`ApplyRecord.as_summary_keys`)

Existing keys, unchanged in name and type: `applied_operations`, `skipped_delete_operations`,
`skipped_delete_count`, `failed_operation`, `failed_operation_wrote`, `may_have_partially_written`.

New keys, always present:

```json
{
  "failed_operations": [
    {
      "operation_id": "op-…",
      "action": "create",
      "kind": "DcimDevice",
      "identity": {"name": "edge-01"},
      "wrote": null,
      "sent": true,
      "message": "<the message of Infrahub's error for this alias>"
    }
  ],
  "unconfirmed_operations": ["op-…", "op-…"],
  "last_sent_position": 4219,
  "transient_resends": 1
}
```

- `failed_operations` and `unconfirmed_operations` are in plan order; empty lists when nothing failed.
- `last_sent_position` is `null` when the execution sent nothing.
- `transient_resends` (added on 2026-12-15, spec D15) counts the requests that sent one write again, alone,
  after Infrahub refused it with a transient database error, and that Infrahub answered: a resend whose
  transport failed, or that was answered only with a shed HTTP 429, is not counted. 0 when there were none.
- `message` is Infrahub's message for the alias, or the refusal's message. It never holds the request's
  variables.
- `sent` (added on 2026-12-16, code review) is `false` for an operation that the apply did not send, or did
  not send again after a shed HTTP 429, because it stopped (a lost write lock, an interrupt or a defect). Its
  `wrote` is then always `false`. Neither Infrahub nor a check refused it; it stays in `failed_operations`, so
  the saved position and the resume are unchanged. `true` for every other entry, and in a record written
  before this key existed.
- Infrahub's wording of a message is not part of this contract.

## Meaning, for a reader of the run

| Set | The operation is ... |
| --- | --- |
| `applied_operations` | written: Infrahub answered with its node id (and confirmed its deltas), also when another operation of its group was refused. |
| `failed_operations` with `wrote: false` | not written, proven. |
| `failed_operations` with `sent: false` | not sent because the apply stopped; not written. |
| `failed_operations` with `wrote: null` | refused by Infrahub; whether it wrote is not proven. |
| `unconfirmed_operations` | sent; outcome not known. |
| none of the above, position after `last_sent_position` | not sent. |

## Failure record of the service

The failure record of an apply, `sync` or resume execution holds the new keys beside the existing ones
(`failed_operation`, `failed_operation_wrote`, `flow_run_id`, ...). `flow.py` settles a run as
`interrupted`/`ambiguous` when `may_have_partially_written` is true, as today; it is now true also for an
unconfirmed operation.

The failure record of an apply, `sync` or resume execution also holds `carried_last_sent_position` (added on
2026-12-16, second code review): the highest plan position that an earlier write execution of the same run
sent, read from the failure records stored when this one is written, each with the position it carried
itself (`resume_view.earlier_last_sent_position`). `null` when no earlier execution named a position. The
records are stored by purpose, so a second resume replaces the first resume's record; this key keeps what the
replaced record named. It is not a key of the run summary, and a record written before it existed has none:
readers treat an absent key as `null`.

## CLI

`infrahub-sync runs show` (and the failure line of `apply` / `sync`) prints, after the existing "failed
operation" line:

```text
refused operations: 1 (first: op-… create DcimDevice name=edge-01)
operations not sent because the apply stopped: 3
operations not confirmed: 20
```

`refused operations` counts the entries of `failed_operations` whose `sent` is `true`; `operations not sent
because the apply stopped` counts the others. Each line is printed only when its count is not 0.

No new flag.

## Client model

`infrahub_sync/client/models.py` gains the four keys as optional fields with defaults (empty tuple,
`None`, 0), so a client reads a run recorded before this change. `FailedOperationResource.sent` defaults to
`true`.
