---
title: "The configuration write guard"
---

## The configuration write guard

The Sync service serializes registered `apply` and `sync` writes for each configuration
with a PostgreSQL advisory lock. Both stages acquire this guard before reading the live
destination schema and hold it until their write work finishes.

Each worker stage uses a private scratch directory, so a filesystem lock in that directory
cannot exclude another worker. The guard serializes processes that use the same
configuration key in the same PostgreSQL database. It does not lock destination objects
against other configurations or external tools.

The implementation is [`service/apply_guard.py`][guard-source]; the registered callers are
in [`service/flow.py`][flow-source]. The
[execution module](execution-surface.md#the-lock-and-the-already-locked-caller) also has a
local pipeline lock for callers that share a cache root.

### Registered write stages

The service requires a configuration ID, registry version and sync configuration checksum for a write.
It checks that binding against the product run and registered sync configuration before executing the
stage. The guard key uses the configuration ID, so different versions of that configuration
contend for the same lock.

| Stage | Before acquisition | While holding the guard |
| --- | --- | --- |
| `apply` | Retrieve the retained plan into scratch; verify its configuration binding and the reviewed checksum. | Read the live destination schema, compare it with the plan's schema fingerprint, construct the destination and apply the saved operations. |
| `sync` | Validate the registered binding and write confirmation. | Read the schema, build runtime models, plan, publish the plan, verify it and apply it. |

A service `sync` calls `execute_run` separately for `plan`, `verify` and `apply`. It never
calls the refused core `operation="sync"` path. Keeping those stages under one guard prevents
another participating writer for the configuration from writing between planning and apply.
Standalone `plan` and `verify` stages do not acquire the configuration write guard.

The service connects `guard.require_ownership` to the engine through
`ProvenWriteOwnership`. The engine checks ownership immediately before each destination
operation it dispatches and once after the final operation. The engine does not dispatch delete operations; it records their identifiers as skipped.
If a proof fails, the engine raises before dispatching the next operation; earlier writes
are not rolled back.

The grouped apply of spec 039 (the Infrahub destination, at every setting) checks ownership once
before it submits each group, on the dispatching thread, and again on a worker thread before each
resend that follows a wait (after a shed HTTP 429 or a transient database error). The guard holds one
PostgreSQL session and changes its own state when a proof fails, so one lock of the engine serializes
every proof: two threads never use the session at once. The guard is released only after every worker
thread returned. When the proof before a resend fails, the resend is not sent.
When a proof fails, the engine sets its stop signal, so the running groups send no further request,
and it raises only after every running group returned. The stage leaves its guarded block only when
the apply returns or raises, so the lock is released after the running groups returned, and no
request of the execution is sent after another execution, such as a resume, can take the lock. See
[the grouped apply](planned-write-and-apply.md#the-grouped-apply). See [planned writes and apply](planned-write-and-apply.md) for the
operation records and destination methods.

After the guarded block exits successfully, the service publishes the final checkpoint
and then commits product success. A release failure therefore prevents a success result,
even if the destination operations completed. The service retains the completed or partial
`ApplyRecord` for its failure report. An uncertain write needs destination inspection;
follow the [uncertain-write procedure](../../docs/docs/history-and-recovery/recover.mdx#reconcile-a-write-with-an-unknown-outcome).

### Deployment requirements

**The guard requires a direct PostgreSQL connection or a session-mode pooler.** A
session-level advisory lock remains held across transactions until it is explicitly
released or the session ends. A transaction-level lock would end with its transaction.
These are [PostgreSQL advisory-lock semantics](https://www.postgresql.org/docs/current/explicit-locking.html#ADVISORY-LOCKS).

The service opens a dedicated guard connection using `INFRAHUB_SYNC_DATABASE_URL`.
Acquisition, ownership checks and release must use the same PostgreSQL backend session.
**Transaction-mode PgBouncer is unsupported:** it can assign different backend sessions
between transactions. The guard connection is never passed to an adapter or the product
store; destination writes use the adapter's own client.

The connection uses autocommit, so setting `lock_timeout` and holding the advisory lock
leave no transaction open during destination work. The guard does not establish
multi-host or high-availability support; see the
[qualified deployment limits](../../docs/docs/deploy/install/platforms-and-limits.mdx).

### The advisory key

Each configuration gets one signed 64-bit key: the first eight bytes of the SHA-256
digest of `infrahub-sync:apply:v1:<configuration-id>`, read in network byte order as a
signed integer. Every participating process must derive the same key.

`tests/service/test_apply_guard.py` checks literal expected values. Changing the prefix,
byte count, byte order or signed interpretation would change which writers exclude each
other; the `v1` prefix identifies this derivation.

PostgreSQL records a single-`bigint` advisory key in `pg_locks` as high and low 32-bit
halves in `classid` and `objid`, with `objsubid = 1`. The ownership query compares those
halves with the derived key.

### The deadline

The acquisition deadline defaults to 30 seconds. `hold_apply_guard` accepts values from
0.001 through 300 seconds and rejects values outside that range, including non-finite
values, before opening a connection. This limits the lock wait, not the duration of the
destination write.

`deadline_milliseconds` rounds up to an integer from 1 through 300,000. For example,
0.0015 seconds becomes 2 milliseconds. PostgreSQL interprets `lock_timeout = 0` as an
unlimited wait, so the conversion must never produce zero for an accepted deadline.

The guard sets `lock_timeout` on its session, then calls `pg_advisory_lock`. A Psycopg
failure with SQLSTATE `55P03` becomes `ApplyGuardContentionError`. Other provider `Exception`
instances during acquisition become `ApplyGuardUnavailableError`, distinguishing lock
contention from a connection or provider failure.

### Naming the run that holds the key

Before it requests the lock, a guard session of a service write sets its label
(`application_name`) to `infrahub-sync-guard:` followed by the run ID (`guard_label`). A
failure to set the label fails the acquisition as unavailable, so a labelled write never holds
the key without its label. `guard_label` sets no label when the run ID is not of the run
records' form or the label would be longer than 62 bytes, because PostgreSQL cuts
`application_name` at 63 bytes in a standard build and a cut label could name another run. A
holder without a label is reported as not known. So a run whose ID is longer than 42 characters,
or a holder on a worker that runs a release without the label (during an upgrade), is never
named.

A write that takes the lock runs the ownership query (`_OWNERSHIP`) but no holder lookup. After a
lock timeout, and before the session is closed, `_read_holder` reads the holder on the same
session:

1. It sets `statement_timeout` to 2 seconds on that session, so the read cannot extend the
   failure by more than 2 seconds.
2. It joins `pg_locks` to `pg_stat_activity` for a granted advisory lock on the same key, in the
   current database, held by another session, and reads at most two rows.
3. It returns a candidate run ID only when exactly one row comes back and the label has the
   exact prefix, at most 62 bytes and a run ID of the run records' form (`_holder_run_id`). No
   row, two rows, a rejected label or any exception gives `None`. The failure stays an
   `ApplyGuardContentionError` in every case, and its `holder_run_id` carries the candidate.

The guard also stamps `wait_started_at` on the error: the time it took immediately before it
sent the lock request. That time is never later than the real start of the wait, so a holder
whose write ended during the wait is not reported as ended.

When a service write fails with that error, `_active_write_run` in
`infrahub_sync/service/flow.py` makes one read of the run records,
`ProductProjection.write_holder_state(candidate, config_id)`. It accepts the candidate only when
it is not the failing run's own ID and the run records hold a run with that ID for the same
configuration. The same read returns `HolderState`: `writing`, true while the run has a claimed
write execution with no terminal verdict, and `write_ended_at`, the latest terminal time of its
claimed write executions. A run whose write has ended can still hold the key while its worker
keeps the session open. The run is reported as ended only when `writing` is false and
`write_ended_at` is earlier than `wait_started_at`. A holder can release the key and record its
verdict after the lock timeout and before this read; its write ended during the wait, so it is
reported as writing, and the operator is not told to stop a healthy worker. When the error has no
`wait_started_at`, the wait is taken to have started `MAX_DEADLINE_SECONDS` plus the 2-second
lookup bound before the failure is recorded, which reports fewer runs as ended.

The failure record holds the run ID as `active_run_id`, with the failure type
`write_guard_contended`, and `None` when the candidate is missing or rejected or the read fails.
Its cause and next action come from one of three templates: the run is writing, its write had
ended before the wait began (stop or restart that worker), or the run is not known. Each cause
says which run held the guard when the wait of this write ended, not for the whole wait: another
waiter can take the key between the original holder's release and the lookup.

The earlier guess from the run records, the other write of the same configuration that a worker
claimed first (`other_write_in_progress`), is removed: it could name a run that did not hold the
key.

The label is neither private nor trusted. On PostgreSQL 16 with `track_activities` on, a
session of another account that is not a superuser read the holder's label, so the label holds
only a run ID. Any session that can connect to the database can set a false label and take the
key; the check in the run records limits a false label to a real run of the same configuration.
The raw label never leaves `_holder_run_id`, and its debug line records only the outcome
(`named`, `no-row`, `several-rows`, `label-rejected` or `lookup-failed`).

### Proving ownership without reacquiring

`ApplyGuard.require_ownership` queries `pg_locks` and checks both the backend process ID
recorded at acquisition and the exact advisory key. It does not reacquire the lock.
PostgreSQL counts repeated acquisitions by the same session, so reacquiring would require
an extra unlock and could conceal a lost lock.

A changed backend, a missing lock row or a failed query retires the guard: it refuses
later use and attempts to close its session. PostgreSQL releases session locks when the
session ends. If closing fails, the guard cannot confirm release.

### Confirmed release and cleanup precedence

Leaving a successful `hold_apply_guard` block calls `ApplyGuard.release`. Callers can also
release explicitly; repeating a confirmed release does nothing.

Release succeeds only when `pg_advisory_unlock` returns true from the recorded backend
and the dedicated connection closes successfully. A false result, provider exception or
failed close retires the guard and raises `ApplyGuardReleaseError`. Catching that error
inside the block does not make its later exit successful: a retired guard refuses release.

If the block body raises, its exception takes precedence over cleanup failures. The guard
attempts to close the session, then re-raises the original exception. A cleanup-only
failure raises when there is no body exception to preserve.

### Containing every exception class

The guard accepts an injected connection, so provider calls can raise exceptions other
than `psycopg.Error`. Its exception boundaries handle them as follows:

- Provider `Exception` instances become sanitized guard failures. Only a Psycopg error
  with SQLSTATE `55P03` counts as contention during acquisition.
- A `BaseException` outside `Exception`, such as cancellation or an interrupt, propagates
  unchanged after the session is retired or discarded.
- The private `_close` helper returns a cleanup failure instead of raising it. It catches
  every exception class, including an interrupt during close, so cleanup cannot replace
  the primary failure.

### Sanitizing the whole failure graph

Guard failures use fixed messages and a rebuilt, redacted cause chain from
`sanitize_exception_chain`. The rebuilt exceptions contain the original type names and
redacted message text; they do not copy the original structured arguments or notes.
See [secret redaction](../guidelines/secret-redaction.md) for the shared collector.

The guard's `_fail` helper also clears `__context__` after raising. Suppressing context
only hides it in a rendered traceback; clearing it prevents a serializer from finding the
original provider exception through that attribute.

A keyword connection string such as `host=… password=…` is not URL-shaped.
`dsn_secret_values` extracts its password, and the service supplies it through the guard's
`secrets` argument. Values shorter than the shared `MIN_SECRET_LENGTH` are excluded to
avoid replacing unrelated diagnostic text.

### Testing it

`tests/service/test_apply_guard.py` uses a scripted session fake to exercise acquisition,
ownership, release and exception handling. The opt-in
`tests/integration/test_apply_guard_integration.py` checks the PostgreSQL behavior that the
fake assumes, using `-m integration` and `APPLY_GUARD_TEST_POSTGRESQL_DSN`. They include the
holder lookup: three sessions where the third names the holder and never the other waiter, a
holder without a label, a holder with a 63-byte label, and a holder and a waiter of two other
accounts. The "Product store on PostgreSQL" pull-request job runs them through
`invoke tests.tests-product-store-postgresql`, which fails on any skipped test.

Those integration tests terminate backends. Their connection string must identify a
disposable, single-purpose database. Changes to the guard implementation require real
PostgreSQL evidence; a skipped integration case does not verify provider behavior.

### See also

- [The shared execution surface](execution-surface.md) — operation inputs, result types and local locking.
- [Sync architecture](sync-architecture.md) — registered execution and durable records.
- [Testing](../guidelines/testing.md) — behavioral checks and test isolation.

[guard-source]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/service/apply_guard.py
[flow-source]: https://github.com/opsmill/infrahub-sync/blob/f98a845986d1f03503d321ce5561b65a3946bf74/infrahub_sync/service/flow.py#L545-L668
