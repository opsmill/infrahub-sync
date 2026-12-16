# Contract: write settings of the Infrahub destination

All optional, under `destination.settings` of a sync configuration. Each is added to `allowed_settings` of
`infrahub_sync/adapters/infrahub.adapter.json` and checked when the configuration is registered.

```yaml
destination:
  name: infrahub
  settings:
    max_concurrent_execution: 5   # existing: parallel reads
    write_batch_size: 20          # operations in one request; 1 sends each operation alone
    write_concurrency: 5          # requests in flight
    rate_limit_retry_enabled: true
    rate_limit_max_retries: 30
    rate_limit_backoff_base: 0.5
    rate_limit_backoff_max: 60
```

| Setting | Type | Default | Refused when | Finding |
| --- | --- | --- | --- | --- |
| `write_batch_size` | integer | 20 (product owner, 2026-12-15) | below 1, not an integer, a boolean | `invalid-write-batch-size` |
| `write_concurrency` | integer | 5 (product owner, 2026-12-15), whatever `max_concurrent_execution` is | below 1, not an integer, a boolean | `invalid-write-concurrency` |
| `rate_limit_retry_enabled` | boolean | true (SDK) | not a boolean | `invalid-rate-limit-retry-enabled` |
| `rate_limit_max_retries` | integer | the worker's `INFRAHUB_RATE_LIMIT_MAX_RETRIES`, else 30 (Sync; the SDK's is 10). The branch review of a scheduled run keeps the SDK's 10 when neither is set | below 0, not an integer | `invalid-rate-limit-max-retries` |
| `rate_limit_backoff_base` | number | 0.5 (SDK) | not above 0, not finite | `invalid-rate-limit-backoff-base` |
| `rate_limit_backoff_max` | number | 60 (SDK) | not above 0, not finite, or below the base | `invalid-rate-limit-backoff-max` |

## Behavior

- `write_batch_size: 1` and `write_concurrency: 1`: each create and update is one request, sent after the
  answer to the previous one.
- Only an HTTP 429 answer with the header `X-Infrahub-Admission: shed` is sent again, after the wait
  Infrahub gives in `Retry-After` or the backoff, at most `rate_limit_backoff_max` each time, and at most
  `rate_limit_max_retries` times. A group therefore waits at most 30 × 60 s = 1,800 s at the defaults. The
  adapter sends these resends itself, with the four `rate_limit_*` values, and stops them when the apply
  stops; the SDK's own resend is off for mutation requests and stays on for reads.
- A timeout, a lost connection, an HTTP 5xx answer, or an HTTP 429 without the shed header, to a mutation is
  never sent again (`retry_on_failure` stays off).
- One write that Infrahub refuses, inside an answer, with a transient database error is sent again alone, at
  most 3 times, after a wait of at most 2 s each (spec D15). No setting changes this.
- `rate_limit_retry_enabled: false` turns the resend off for reads and mutations: a shed HTTP 429 then stops
  the apply, with the group's operations proven not written.
- The settings are part of the configuration version. A plan applies only with the version it was made
  with, so a new value needs a new version and a new plan.
