# Contract: the destination check as a worker job

Every destination, Infrahub included, runs the configuration check that reads the destination schema as a job of a
sync worker. The Sync API never reads a destination schema itself (product owner, 2026-12-08). The release of the
destination credential to the job is allowed by constitution 4.1.0, Principle VI (research R8).

The answer `202` on the existing routes is a breaking change: an older command line that sends `branch` receives
no destination findings and ignores `check_id`. A changelog fragment and the HTTP API reference say so.

## Routes

### `POST /configs/validate` and `POST /configs/{config_id}/versions/{registry_version}/validate`

Unchanged when no destination check is requested: `200` with the current body, and `destination_read:
"not_requested"` on the first route.

A destination check is requested with the query parameter `branch` (Infrahub) or with the query parameter
`destination=true` (any destination, required for a destination without branches). `destination` accepts `true`
and `false`; any other value is `422 request-invalid`. `branch` for a destination without branches is
`422 destination-has-no-branches`. Starting a destination check needs the permission to manage configurations
(an administrator, or the Configuration Manager role) on both routes; the first route already required it.

The Sync API runs the checks that read no destination, with every refusal of a registration, writes the job and
submits a flow run of the stage `destination-check` with the check identifier as its idempotency key:

```json
{
  "check_id": "chk-…",
  "state": "queued",
  "package_checksum": "…",
  "findings": [ "…findings that read no destination…" ],
  "offset": 0,
  "limit": 256,
  "total_findings": 0,
  "next_offset": null
}
```

Status `202` (`DestinationCheckQueuedResource`). The answer holds no credential value. When the orchestrator does
not accept the flow run, the job is failed with `orchestration_unavailable` and the answer is
`503 orchestration-unavailable`, with `details.check_id`.

Added on 2026-12-29 for [issue 419](https://github.com/opsmill/infrahub-sync/issues/419): one account can have at most five
destination checks that have not ended. The answer to the next one is `429 destination-check-limit`, with
`details: {"limit": 5}`. No job is written, no flow run is submitted and no earlier job is replaced. See
[ADR 0076](../../../adr/0076-an-account-can-have-five-destination-checks-that-have-not-ended.md).

### `GET /configs/checks/{check_id}`

`DestinationCheckResource`:

| `state` | Fields |
| --- | --- |
| `queued` | `check_id`, `state`, `created_at`, `worker_seen: bool` (false when no sync worker reported readiness in the last 180 seconds) |
| `running` | as `queued` without `worker_seen`, with `claimed_at` |
| `done` | `check_id`, `state`, `created_at`, `claimed_at`, `ended_at`, and the body of the `200` answer of the route that queued it: `package_check` (`PackageCheckResource`) for `POST /configs/validate`, `version_check` (`ValidationReportResource`) for the version route |
| `failed` | `failure` (one of `replaced`, `adapter_unavailable`, `credential_unavailable`, `check_expired`, `orchestration_unavailable`, `internal_error`) and a `message` with no destination text |

The findings of a `done` job are paged as the request that queued it asked, unless the query parameters `offset`
or `limit` are given. A `running` job whose claim expired is failed with `check_expired` when it is read.

`404 check-not-found` for an unknown identifier, and for an account that may not read the job: only the account
that started the check, or an administrator, reads it.

### `POST /worker/destination-checks/{check_id}/credentials`

For the `worker` account only, with the header `X-Sync-Claim-Proof` and the body `{"flow_run_id": "…"}`. The answer
`{"check_id": "…", "blocks": {"destination": {"name", "revision", "fields"}}}` holds at most the stored credential
that the destination of the checked package names, with the fields its adapter needs; `blocks` is empty when the
destination names none. The Sync API answers only when, in one transaction:

- the job runs for the worker and the flow run of the request;
- the proof matches the verifier of the claim, and the claim has not expired (ten minutes after the claim);
- the account that started the check is active and still holds `manage-configurations` (constitution 4.1.0: "an
  account holding manage-configurations").

Otherwise `403 claim-proof-refused`. `404 check-not-found` for an unknown job. The credential refusals of the run
route apply (`422 credential-not-found`, `422 credential-field-missing`, `500 credential-undecryptable`,
`503 credential-key-not-configured`). An accepted release writes one `credential.released` event with no run,
naming the worker, the account that started the check, the credential and its revision; it takes no
`Idempotency-Key` and writes no receipt.

## Worker side

- Stage `destination-check` of the service flow, with the parameter `check_id` and no run.
- The worker claims the job with a fresh proof; the store keeps only its verifier and the expiry.
- The worker loads the destination adapter: the Infrahub module of Sync for Infrahub until it moves, and for any
  other destination the active version of the installed adapter through the loader of spec 031 T281 with no run
  (`run_id=None`), installed from its stored source when the worker does not hold it.
- It asks the worker route above for the destination credential when the destination names one. A credential that
  cannot serve the destination becomes the finding `destination-schema-read-failed` with the read result
  `credentials`, as before; a refused claim or an unreachable Sync API fails the job with `credential_unavailable`.
- It runs the checks of `configs.check_package` or `configs.validate` with the destination checks, so the findings
  equal those that the synchronous check gave, redacts them with the redaction registry of the flow run, and records
  the result. An adapter that cannot be loaded fails the job with `adapter_unavailable`; any other error with
  `internal_error`, with the class of the error in the log and never its text.

## Replacement and retention

When a person starts a destination check while an earlier `queued` or `running` job of the same person exists for
the same configuration version (or, for `POST /configs/validate`, the same package checksum), the earlier job ends
as `failed` with the failure `replaced`. A worker can no longer claim it, its credential release is refused with
`403 claim-proof-refused`, and its result is not recorded (decided by the product owner on 2026-12-08).

The replacement does not stop the flow run of the earlier job, so a replaced job counts towards the limit of the account
until that flow run ends. The store then sets `claim_expires_at` to the time of the replacement, also when no worker
claimed the job ([ADR 0076](../../../adr/0076-an-account-can-have-five-destination-checks-that-have-not-ended.md)).

A job that ended, or that no worker claimed, more than seven days ago is removed with its package when a new job is
written. The product store removes no run record, so the jobs have their own retention. A job holds the package of
an unregistered package only until it ends.

## Command line

`infrahub-sync configs validate` and `infrahub-sync configs check` gain `--destination`, which sets the query
parameter. With `--branch` or `--destination`, the command waits for the job (default wait 120 seconds,
`--wait-seconds`) and prints the same output as before. `configs check` reads the later pages of the same job. When
the wait ends first, the command prints the check identifier, its state and `worker_seen`, and exits with code 2. A
failed job prints its failure type and message, and exits 1.

## Web page

`frontend/src/features/configurations/PackageReview.tsx` shows "Waiting for a sync worker" while `queued` (with
"No sync worker has taken the check yet." when `worker_seen` is false), "Reading the destination schema" while
`running`, then the findings, or the message of a failed job.
