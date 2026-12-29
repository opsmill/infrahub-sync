# 76. An account can have five destination checks that have not ended

**Status**: Proposed. The code applies this choice, but nobody has confirmed it yet: a limit for each account, the
number five, no setting, and a replaced check that still counts.
**Date**: 2026-12-29
**Source**: [issue 419](https://github.com/opsmill/infrahub-sync/issues/419), from the review of
[pull request 409](https://github.com/opsmill/infrahub-sync/pull/409#discussion_r4552593891)

Amends [ADR 0072](0072-destination-adapters-read-their-schema-through-a-class-method.md): the Sync API can
refuse a request that starts a destination check.

## Context

A person validates a sync configuration against its destination with `POST /configs/validate` or
`POST /configs/{config_id}/versions/{registry_version}/validate`, with `branch` or `destination=true`. The Sync
API put no limit on how often one account sent these requests, or on how many of the reads ran at the same time.
Issue 419 names three options and says that none is decided: a rate limit, a limit on concurrent validations, or
restricting who can run them.

Two facts of the issue changed after the review that it reports:

- The issue describes a read inside the API request, which holds a thread of the Sync API. Since ADR 0072, the
  request queues a destination check job, and a sync worker reads the destination schema. The sync worker starts
  one process for each job.
- The issue says that every signed-in caller can start the read. A destination check now needs the permission
  `manage-configurations`, which the Configuration Manager role gives
  ([ADR 0066](0066-built-in-roles-grant-the-operations-of-an-account.md)).

A new check of the same configuration version replaces the earlier check of the same account (ADR 0072), but the
flow run of the earlier check still runs. An account that repeated one request therefore still started one process
on the sync worker for each request.

## Decision

One account can have at most five destination checks that have not ended.

- **The refusal.** The Sync API answers the next request with `429`, the code `destination-check-limit` and
  `details: {"limit": 5}`. It writes no job, submits no flow run and replaces no earlier check. It sends no
  `Retry-After` header. A validation without `branch` and without `destination=true` is never refused by this limit.
- **Which checks count.** A queued check and a running check count. A replaced check counts until its flow run asks
  for the claim or records its end, because the replacement does not stop that flow run.
- **How long a check counts.** At most ten minutes (`CHECK_CLAIM_SECONDS`) after it was queued, or after a sync worker
  claimed it. A check that no worker takes, or whose worker stops, does not refuse the account for longer.
- **Two requests at the same time.** The count and the new row are in one transaction. On PostgreSQL the
  transaction first takes an advisory lock for the account, and on SQLite the write lock of the database. Two
  requests of one account therefore cannot pass the limit together.
- **A fixed number.** The number is the constant `CHECK_ACCOUNT_LIMIT` in
  `infrahub_sync/product_store/destination_checks.py`. There is no setting. No measurement behind the number five is
  recorded.
- **No new column.** When the flow run of a replaced check ends, the store writes the time of the replacement to
  `claim_expires_at`, and the check no longer counts. An existing product database needs no change.

## Consequences

- The limit bounds how many reads one account runs at the same time, as long as each read ends within ten minutes. When
  a read lasts longer, its claim ends and the check stops counting, but nothing stops its flow run. The account can
  then start another check, so more than five of its reads can run at the same time.
- The checks of one account do not refuse the checks of another account. The total of a site is five for each account
  that can start a check, so it grows with the number of these accounts.
- Several scripts that use one account share its five checks.
- While no sync worker runs, an account can queue five more checks every ten minutes. A sync worker that starts then
  takes each one that no later check replaced, so more than five checks of one account can run after such a stop.
- `claim_expires_at` of a replaced check can be set although no worker claimed the check.
- In the web interface, a person whose check is refused cannot register the sync configuration, because **Register**
  needs a check with a result. `infrahub-sync configs register` needs no destination check.
- During an upgrade, a sync worker of an earlier version does not end the count of a replaced check, so such a check
  counts for the full ten minutes.
- When the answer of the orchestrator is lost after it accepted the flow run, and no worker has claimed the check yet,
  the check ends with `orchestration_unavailable` and does not count; its flow run then starts, gets no claim and reads
  nothing.
- The Python client and the command line of an earlier release do not accept the status `429` from the Sync API. They
  report the refusal as a protocol error.

## Alternatives considered

- **Restrict who can run a destination check.** Not chosen: a destination check already needs `manage-configurations`,
  and a permission does not limit the number of checks.
- **A rate limit.** Not chosen: it limits how often checks start, not how many reads run at the same time when a
  destination answers slowly. It would also refuse a person who runs short checks one after the other. For reads that
  last longer than ten minutes, the limit of this record also only limits how often checks start: at most five every
  ten minutes.
- **One limit for the whole site.** Not chosen: one account that repeats its requests would refuse the checks of the
  other accounts.
