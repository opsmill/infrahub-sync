# Contract: the destination check as a worker job

Delivered in two parts (plan step 9). Part 9a ships the routes, the table, the command line and the page, and runs
only jobs whose package names no stored credential. Part 9b, blocked on the product owner's approval of the
Principle VI amendment (research R8) and on spec 031 T281, adds the claim proof, the credential release and the
load of a destination outside Sync. Until 9b, an Infrahub check that names a stored credential stays synchronous,
and a destination outside Sync answers `destination_read: "not_read"` with the reason `worker`.

The answer `202` on the existing routes is a breaking change: an older command line that sends `branch` receives
no destination findings and ignores `check_id`. A changelog fragment and the HTTP API reference say so.

## Routes

### `POST /configs/validate` and `POST /configs/{config_id}/versions/{registry_version}/validate`

Unchanged when no destination check is requested: `200` with the current body, and `destination_read:
"not_requested"`.

A destination check is requested with the query parameter `branch` (Infrahub, as today) or with the new query
parameter `destination=true` (any destination, required for a destination without branches; `branch` is refused
for such a destination with `422 destination-has-no-branches`). Then the Sync API runs the checks that read no destination, then queues a job:

```json
{
  "check_id": "chk-…",
  "state": "queued",
  "findings": [ "…findings that read no destination…" ],
  "package_checksum": "…"
}
```

Status `202`. The answer holds no credential value.

### `GET /configs/checks/{check_id}`

| `state` | Body |
| --- | --- |
| `queued` | `check_id`, `state`, `created_at`, `worker_seen: bool` (false when no live worker is in the pool) |
| `running` | as `queued`, with `claimed_at` |
| `done` | as today's `200` body of the route that queued it: findings, `destination_schema_fingerprint`, `destination_read` |
| `failed` | `failure` (a failure type) and a message with no destination text |

`404 check-not-found` for an unknown identifier. Only the account that started the check, or an administrator,
reads it.

## Worker side

- Stage `destination-check` of the service flow, with the parameter `check_id`.
- The worker claims the job with a fresh proof; the Sync API keeps only a verifier.
- The worker credential route releases the destination credential of the job's package to that claim only.
- The worker loads the destination adapter (the Infrahub module of Sync for Infrahub until it moves, the loader of
  spec 031 T281 for any other), reads the schema with `branch` (`None` for a destination without branches), runs
  `collect_destination_schema_findings`, and posts the result.

## Command line

`infrahub-sync configs validate` and `infrahub-sync configs check` gain `--destination`, the twin of the query
parameter. With `--branch` or `--destination`, the command waits for the job (default wait 120 seconds, `--wait-seconds`) and
prints the same output as today. When the wait ends first, it prints the check identifier and exits with code 2.

## Web page

`frontend/src/features/configurations/PackageReview.tsx` shows "Waiting for a sync worker" while `queued`,
"Reading the destination schema" while `running`, then the findings.
