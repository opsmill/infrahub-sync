# Contract: failure types of a failed HTTP write

Applies when the explicit cause chain of a failed run holds `OperationApplyFailedError` and the full cause chain
holds a `requests.HTTPError` or an `httpx.HTTPStatusError` with a response status code, at any depth (an adapter may
wrap it in its own exception). Read failures keep their current classes.

| Status code | Failure type | Next action names a resume (`_RESUMABLE_TYPES`) | Changed |
| --- | --- | --- | --- |
| 401 | `token_rejected` | yes | no |
| 403 | `permission_missing` | yes | no |
| 404 | `destination_peer_missing` | no: plan again | new mapping |
| 429, 500 to 599 | `destination_unavailable` | yes | new type |
| every other 4xx (400, 409, 422 and the rest) | `destination_rejected_write` | no: plan again | new mapping (today only a GraphQL error) |
| timeout | `system_timeout` | yes | no |
| connection failure | `system_unreachable` | yes | no |

No status from 400 to 599 on a failed write gives `internal_error`.

The adapter waits and retries a 429 as its `Retry-After` header says (adapters specification); Sync classifies the
answer that is left when the adapter gives up. Sync itself does not retry a write.

`destination_unavailable` is added to `FailureType` (`infrahub_sync/client/models.py:1478`), `_DESTINATION_TYPES`
and `_RESUMABLE_TYPES` (`infrahub_sync/service/failure_cause.py:507`), the HTTP API reference
(`docs/docs/reference/sync-http-api.mdx`) and the generated frontend types.

## Destination named in the record

The failure record names the destination adapter of the configuration. Today `failure_record` defaults it to
`APPLY_DESTINATION_ADAPTER = "infrahub"` (`infrahub_sync/service/failure_cause.py:82`), and the rejected-write text
says "Infrahub rejected a write" (`infrahub_sync/service/failure_cause.py:439`). The flow passes the configuration's
destination name, and the text names it.

## Message

The operator message names the planned operation, the destination adapter, the HTTP status code and the exception
type, for example: `Applying operation 'op-0007' of run 'r1' to the destination failed with peeringmanager answered
HTTP 422 (HTTPError).` It never contains the response body, a request header, a token, or `str()` of an exception
that a destination other than Infrahub raises, even when Sync defines its class (constitution VI).

## Body of the answer (added after T031)

The live run of T031 showed that the status code alone does not say what to correct: Peering Manager answered a
create with `400 {"local_autonomous_system":["This field is required."]}`, and neither the run record nor the worker
log held that answer ([quickstart-results.md](../quickstart-results.md), second run, step 6). The failure record of
a failed write to a destination other than Infrahub, answered with a status other than 401 or 403, now holds
`destination_response`: the start of the body of the answer, read from the typed response of the HTTP error, at most 1,000 characters. The worker replaces the run's
credential values in it, raw and in the forms JSON writes them, removes control characters, and logs the same text.
The record never holds the address, the request or a header. The operator message above is unchanged. See the
amendment of 2026-12-09 to
[ADR 0021](../../../adr/0021-a-failure-record-holds-a-structured-cause.md).
