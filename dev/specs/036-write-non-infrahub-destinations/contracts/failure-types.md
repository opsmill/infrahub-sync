# Contract: failure types of a failed HTTP write

Applies when the explicit cause chain of a failed run holds `OperationApplyFailedError` and the full chain holds a
`requests.HTTPError` or an `httpx.HTTPStatusError` with a response status code. Read failures keep their current
classes.

| Status code | Failure type | Resumable | Changed |
| --- | --- | --- | --- |
| 400, 409, 422 | `destination_rejected_write` | yes, after the cause is fixed | new mapping (today only a GraphQL error) |
| 401 | `token_rejected` | yes | no |
| 403 | `permission_missing` | yes | no |
| 404 | `destination_peer_missing` | yes | new mapping |
| 500 to 599 | `destination_server_error` | yes | new type |
| timeout | `system_timeout` | yes | no |
| connection failure | `system_unreachable` | yes | no |
| any other status | `internal_error` | as today | no |

`destination_server_error` is added to `FailureType` (`infrahub_sync/client/models.py:1478`), to the HTTP API
reference (`docs/docs/reference/sync-http-api.mdx`) and to the generated frontend types.

## Message

The operator message names the HTTP status code, the exception type and the planned operation, for example:
`a destination HTTP 422 answer (HTTPError) for operation op-0007`. It never contains the response body, a request
header or a token (constitution VI).
