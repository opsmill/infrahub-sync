---
title: "Incremental sync and cache"
---

## Incremental sync and cache

> Part of: Develop > Knowledge | Related: [Adapter anatomy](adapter-anatomy.md), [Sync architecture](sync-architecture.md)

A full sync extracts every object from both sides on every run. For large systems that is
slow and wasteful, so infrahub-sync can run *incrementally*: extract only what changed since
the last run, and reuse a cached diff plan. Incremental support is opt-in per adapter and
per model — an adapter that does nothing still works, and always does a full extract.

### Cursor tiers

`cursor_tier_for(model_name)` declares the strongest extraction strategy the source supports
for a model. It returns a `CursorTier` (an `IntEnum`, defined in
`infrahub_sync/cache/cursors.py`):

| Tier | Value | Meaning |
|------|-------|---------|
| `NONE` | 0 | The source cannot filter by change; always full extract. The default. |
| `PAGE_TOKEN` | 1 | Intended for a source that paginates with an opaque `?next=` token, so a crashed extraction could resume mid-page instead of restarting. No product adapter returns this tier yet, and no product entry point persists a cursor across a restart, so the resume behavior is not currently reachable. |
| `TIMESTAMP` | 2 | The source can filter by modification time (for example NetBox / Nautobot `last_updated__gte`). A safe bound is required before using this filter. |
| `INFRAHUB_DIFF` | 3 | Intended for the Infrahub destination's diff API to return the changed records directly. No adapter returns this tier yet; the Infrahub adapter returns `TIMESTAMP` for kinds present in its schema and `NONE` otherwise, and also `NONE` for a destination kind of built-in nodes while the plan reads metadata (see [Cursor safety and current reachability](#cursor-safety-and-current-reachability)). |

`TIMESTAMP` and `INFRAHUB_DIFF` would extract less data than `NONE` by filtering at the source
or destination — but only on the per-resource incremental branch described below, which no
current entry point reaches, so every current `plan` and `sync` run still extracts every resource in full.
`PAGE_TOKEN` is about resuming a paginated extraction, not reducing what it reads, so it does
not fit that ordering either. NetBox returns `TIMESTAMP` for mapped kinds and `NONE` otherwise;
an adapter with no incremental support inherits the `NONE` default from `DiffSyncMixin`.

### What an adapter implements

The extraction methods are layered on top of the full read, which `list_records` and
`record_to_data` provide (see [Adapter anatomy](adapter-anatomy.md)):

- `cursor_tier_for(model_name)` — declare eligibility for a model. A tier alone does not
  establish a safe cursor.
- `list_changed_records(model_name, element, cursor)` — **required for a warm read of the
  source.** Return the raw records of the mapping entry changed since `cursor`, before any
  filter, as `list_records` returns them for a full read. A `DiffSyncMixin` source adapter
  without it reads every kind in full, even with a safe cursor.
- `list_changed_since(model_name, cursor)` — **required for a warm read of the destination,
  and of a source that does not inherit `DiffSyncMixin`.** Yield the model data of the records
  changed since `cursor`: filtered, transformed and converted with `record_to_data`.
  `DiffSyncMixin` raises `NotImplementedError` for both methods until you override them.
  The Infrahub adapter implements `list_changed_since` with the same paged read and field
  selection as its full read, plus the `node_metadata__updated_at__after` filter. It asks for
  no metadata, and each row carries `local_id`, the node ID.
- `list_existing_local_ids(model_name)` — **required for a warm read of the destination.**
  Yield the destination record ID (`local_id`) of every record of the kind that exists now,
  and read nothing else: no attribute value, no relationship. The engine uses it to remove the
  records of nodes deleted since the previous plan. `DiffSyncMixin` raises
  `NotImplementedError`, and `implements_list_existing_local_ids()` tells the engine whether an
  adapter overrides it; a destination adapter without it reads every kind in full. The Infrahub
  adapter sends one GraphQL query per page that asks only for each node's `id` and the `count`
  of nodes, with the page size of its full read.
- `confirm_missing_local_ids(model_name, local_ids)` — optional. Return, among the given
  destination record IDs, those whose node does not exist now. The engine passes the IDs of the
  stored records that `list_existing_local_ids` did not return, and removes only the records of
  the IDs this method returns. The default on `DiffSyncMixin` returns every given ID, so every
  record missing from the ID read is removed. The Infrahub adapter reads the given IDs again with the kind's `ids` filter,
  asking only for each node's `id`, in pages of the page size of its full read, and returns the
  IDs it did not find.
- `list_existing_ids(model_name)` — optional. Yield the current `unique_id` strings present
  in the source. No engine path calls it today.

#### A warm source read reports the problems of a full read

For a source that inherits `DiffSyncMixin`, `Potenda._load_source_kinds` reads each kind as
follows (spec 007 research R22):

1. The kind reads warm only when the adapter implements `list_changed_records`, the previous
   run's snapshot of the kind is marked complete, and no peer kind the kind references (the
   `reference` of its mapping fields) was read with problems earlier in this read. Otherwise
   it reads in full, and the reason is logged.
2. A warm read rebuilds the kind from the snapshot (`restore_record`, which also indexes each
   record's source record ID), then passes the changed records to `load_changed_records`. Each
   changed record first replaces the stored record with the same source record ID; the
   configured filters run, and each record goes through `load_record`, as in a full read.
3. When the warm read records a load report entry or a filtered record, the kind's records
   and what its read recorded are discarded (`discard_kind`), and the kind is read in full.
   A kind whose read records an entry, or whose warm read stores a changed record under another
   identity (a rename), makes the later kinds that reference it read in full, so they resolve
   the new identity.

The source snapshot of such an adapter carries a `local_id` column (the source record ID) and
the Parquet metadata key `infrahub_sync.source_read`. Its value is `complete` when the read of
the kind recorded no load report entry and no filtered record and every row has a source
record ID, and `incomplete` otherwise. A snapshot written before this key existed has no key:
the kind reads in full once, and the next snapshot carries the key. The plan's own problems
(identities that merge in the destination, the dependency walk) are computed from the source
store at plan time, which holds the same records after a warm read as after a full read.

A source that does not inherit `DiffSyncMixin` keeps the earlier warm path
(`apply_changed_rows`, without the destination checks below) and snapshot shape: it records no
load report. Neither the Infrahub adapter nor an adapter project of
`opsmill/infrahub-sync-adapters` defines `safe_cursor_before_load` or `list_changed_records`,
so no source reads warm today.

#### A warm destination read keeps each node's identity

`Potenda._load_destination_kinds` reads each kind of the destination (side B), for any
destination adapter (spec 038). A kind reads warm only when every check below passes, in this
order; otherwise it reads in full through `model_loader`, and the reason in brackets is logged:

1. The previous run's snapshot of the kind exists (`no snapshot`).
2. The saved cursor is safe and of the tier `cursor_tier_for` returns, and a new safe cursor was
   captured for this read (`no safe cursor`, or `built-in kind` when the tier is `NONE` because
   the full read of the kind asks for metadata).
3. The snapshot carries the `local_id` column (`no local_id`).
4. The snapshot's identity mark is `unique` (`identity ambiguity`; a snapshot with no mark gives
   the same reason).
5. The adapter implements `list_existing_local_ids` (`no id-only read`).

A warm read of the kind then runs these steps:

1. The kind's records are rebuilt from the snapshot (`hydrate_from_parquet`). Each record carries
   `local_id`, the destination node ID.
2. `apply_changed_rows(..., destination=True)` merges the rows of `list_changed_since`. When a
   stored record of another `local_id` holds a row's unique ID, it raises `WarmReadCollision`
   before the store changes: two nodes hold one identity, and the kind reads in full
   (`identity collision`). When a stored record holds the row's `local_id` under another unique
   ID, the node was renamed: that record is removed, and the row is stored under its new identity.
   When a row carries no `local_id`, it raises `WarmReadNoLocalId`, and the kind reads in full
   (`no local_id`).
3. When a stored record of the kind carries no `local_id` after the merge, the kind reads in full
   (`no local_id`): the ID read cannot tell whether the record's node still exists.
4. The node IDs of the kind are read with `list_existing_local_ids`, and all of them are read
   before the step goes on. When the read raises any exception, or returns no ID while the
   snapshot held records, the kind reads in full (`id-only read failed`).
5. When the read returns an ID that no stored record carries, the kind reads in full
   (`id-only read found unknown ids`). The stored records then miss a node; without the full
   read, that node would stay missing on every later warm plan.
6. When stored records carry a `local_id` that the read did not return, those IDs go to the
   adapter's `confirm_missing_local_ids`, which returns the IDs whose node does not exist now. An
   adapter without the method is not asked, and every missing ID counts as confirmed. When the
   confirmation read raises any exception, the kind reads in full (`id-only read failed`).
7. Every record whose `local_id` is a confirmed missing ID is removed (`drop_missing_local_ids`):
   the node was deleted since the previous plan. A record without `local_id` is never removed.

The engine compares the IDs of both reads and the `local_id` of the records as text (`str`), so an
adapter may return integer IDs. The Infrahub adapter reads the IDs one page at a time, by offset.
A node deleted between two pages moves every later node one place back, so the next page starts
one node further on and one existing ID is not returned. The confirmation read finds that node,
and its record is kept. The ID read does not pass `at`: a time taken on the host running the sync
is not a time of the Infrahub server (see
[Cursor safety and current reachability](#cursor-safety-and-current-reachability)), and a node
created or changed just before the read would be missing from a read at a time behind the
server's.

Before a kind that started warm reads in full, its records and its entries in the peer index are
removed (`_discard_destination_kind`).

Every destination snapshot carries the Parquet metadata key `infrahub_sync.destination_identity`.
Its value is `ambiguous` when the read that wrote the snapshot recorded the kind in
`destination_identity_ambiguities` (two or more nodes with one mapped identity, stored as one
record), and `unique` otherwise. A warm read records no `destination_identity_ambiguities`; the
mark and the collision check send every kind where an ambiguity can exist to a full read, which
records it. A snapshot written before the mark existed has no key: the kind reads in full once,
and the next snapshot carries the key.

A record taken from a snapshot holds each peer as the peer's unique ID at the time of the
snapshot. A kind therefore counts as changed in identity when its warm read renamed or removed a
record, or when it was read in full on this warm run and either a node of its snapshot is no
longer stored under the same unique ID, or its snapshot exists and is not marked `unique`
(`_identities_moved`). The first case compares the snapshot's unique ID of each `local_id` with
the stored record. The second case covers a snapshot that holds one record for two nodes: a
rename of the node that the record hides does not show in that comparison.

After every kind is read, `_read_referrers_in_full` reads in full each warm kind whose peer kinds
include a changed kind, one kind at a time in read order (`peer changed identity`). The peer
kinds of a kind are the kinds its mapping fields name in `reference` (`referenced_kinds`), and
the kinds the adapter's `peer_kinds_of` returns. The default `peer_kinds_of` on `DiffSyncMixin`
returns the referenced kinds. The Infrahub adapter also returns the peer kind of each mapped
relationship in the destination schema, because its conversion stores the peer unique IDs of
every mapped relationship, with or without `reference`; when that peer is a generic, it also
returns each mapped kind that inherits from the generic. A kind whose full read moves its own
identities is added to the changed kinds, and the search repeats until no kind is added.

#### The `Kind read` log line

Each read logs one structured line per kind and side: `Kind read`, with the fields `side`
(`A` or `B`), `kind`, `mode` (`warm` or `full`) and `reason`. The reasons are module constants
of `infrahub_sync/potenda/__init__.py`, and no other reason is logged. A warm kind logs
`changed nodes only`. The existing `Incremental: ...` messages are still logged as well.

When the whole side reads in full, one line per kind of `adapter.top_level` is logged before
`adapter.load()`, with one of these reasons:

- `forced full read`: the run forces a full read (`force_full_extract`).
- `no previous run`: no previous successful run exists.
- `full plan due`: `incremental.full_resync_every` plans were reached since the last plan that
  read both sides in full, or a previous run does not record how it read.
- `schema changed`: the schema sub-hash differs from the previous run's, or the previous run
  recorded none.

On the destination, each kind's line is logged after `_read_referrers_in_full`, once its
decision is final:

| Reason | The kind reads in full because |
| --- | --- |
| `no snapshot` | the previous run has no snapshot of the kind |
| `no safe cursor` | the saved or the new cursor is missing, unsafe or of another tier |
| `built-in kind` | the tier is `NONE` because the full read of the kind asks for metadata |
| `no local_id` | the snapshot has no `local_id` column, or a changed node or a stored record after the merge carries no `local_id` |
| `identity ambiguity` | the snapshot is marked `ambiguous`, or carries no mark |
| `no id-only read` | the adapter does not implement `list_existing_local_ids` |
| `identity collision` | a changed node holds a unique ID that another node's record holds |
| `id-only read failed` | the ID read or the confirmation read raised an exception, or the ID read returned no ID while the snapshot held records |
| `id-only read found unknown ids` | the ID read returned an ID that no stored record carries |
| `peer changed identity` | the kind read warm, but one of its peer kinds changed in identity |

A source with the read loop (`_load_source_kinds`) logs each kind's line when it decides. It
checks the cursor first, then the adapter, then the snapshot, then the peers:

| Reason | The kind reads in full because |
| --- | --- |
| `no safe cursor` | the saved or the new cursor is missing, unsafe or of another tier |
| `no changed-record read` | the adapter does not implement `list_changed_records` |
| `no snapshot` | the snapshot is missing, written before the `infrahub_sync.source_read` key, or marked `incomplete` |
| `peer changed identity` | a peer kind it references was read with problems or renamed records, or a record that other records of its own kind reference was renamed |
| `problems in changed records` | the warm read recorded a load report entry or a filtered record |

A source without the read loop logs `no snapshot` or `no safe cursor` for a kind it reads in
full.

`CursorState` (also in `cache/cursors.py`) carries the tier and the saved value (a timestamp
or opaque watermark) from the previous run. Its `safe` flag defaults to `False`.

### Full re-extraction cadence

`IncrementalConfig.full_resync_every` (default `10`) is declared under `incremental` in
`config.yml`. Each run whose two loads succeed writes `read-modes.json` in its run folder
(`{"A": "full" | "incremental", "B": ...}`, `record_read_modes`). Before the first side
loads, `Potenda._full_plan_due` counts, once per run, the successful runs since the last run
that read both sides in full (`plans_since_full_read`, over the runs
`previous_successful_run_dir` accepts). With N of 1 or more, the plan reads both sides in full
when the count plus one reaches N, so every Nth plan is full; a value below 1 turns the count
off. A newer successful run without `read-modes.json` (an earlier build) makes the count
unknown, and the plan reads in full once. Each kind of such a plan logs the reason
`full plan due`. Unlike `force_full_extract`, a plan due to the count still captures its
cursors, so the plan after it can read warm (spec 038, FR-018). The service plans in a scratch
folder deleted after each stage, so it has no earlier run to count until US5.

### The diff plan and the cache

Potenda separates computing a diff from applying it:

- `write_plan(diff)` writes two files. `plan.parquet` is a row format kept for operators to
  query. The [saved plan artifact](plan-artifact.md) under `<run_dir>/plan/` is what apply uses.
- `apply_plan()` applies the saved plan artifact without extracting either side. It never reads
  `plan.parquet`, and it refuses a run directory that contains only that file.

This separation is what lets you review a saved plan before you apply it. Cached side
snapshots (also Parquet) and cursor state are stored in the same run directory.

The cache root defaults to `<cwd>/.infrahub-sync-cache/<sync_name>/`, with each run under its
own `<run_id>/`. Set `INFRAHUB_SYNC_CACHE_DIR` to relocate it (for example to a shared volume);
the path may not contain `..` traversal segments.

### Cursor safety and current reachability

The v3 service uses full extraction. The service's `_plan`
(`service/flow.py`) calls `execute_run` (`execution.py`) with its `full_extract=True` default.
`run_remote_request`, the entry point of the retired direct Prefect flow, uses the same default. Both reach
`_run_plan_lifecycle`, `Potenda.load_both_sides`, and `source_load` / `destination_load`.
Neither calls `Potenda.persist_cursors_for_run()`. Verify and apply do not extract data.

Each service stage also works in a private scratch folder (`stage_scratch`,
`service/scratch.py`) that is removed when the stage ends. The run directory of a service plan,
with its snapshots and cursors, is in that folder, so it is deleted after each stage. A later
service plan finds no previous run, and cannot read warm even if a cursor were saved.

No supported entry point sets `full_extract=False`. The warm path needs a caller that sets
it, retains a matching schema hash and a successful run record, and explicitly persists
cursors. This safety contract does not enable incremental extraction or add cursor
persistence to current product flows.

An adapter can opt in with `safe_cursor_before_load(model_name) -> CursorState | None`.
Potenda calls this hook for every resource before it queries the first resource on that
side. Return `CursorState(tier=..., value=..., safe=True)` only when the source guarantees
that the next changed-since query includes every change that can commit during or after
this extraction. Return `None` when that guarantee cannot be established. The cursor tier
must match `cursor_tier_for(model_name)`.

For a timestamp cursor, the guarantee must cover the source's clock, timestamp resolution,
transaction visibility and the filter's boundary semantics. A documented overlap can
establish this guarantee only if it bounds clock differences and precision. NetBox and
supported Nautobot endpoints use inclusive `last_updated__gte`; Infrahub uses
`node_metadata__updated_at__after`, which must be treated as exclusive. A source with
one-second resolution and an exclusive filter must provide a bound before the entire
start-time second, rather than rounding the start time down to that second. An HTTP Date
header or a maximum timestamp from returned rows does not establish this guarantee.

The NetBox and Nautobot adapters and the Infrahub adapter currently provide neither a safe source
watermark nor a bounded overlap. Potenda therefore extracts those resources in full,
even when a call sets `full_extract=False`. It also extracts in full if the
saved cursor is unqualified, the tier changed, or the current source cannot guarantee a
safe next bound, or the prior resource snapshot is missing. An empty source snapshot is a
valid baseline and can still use a qualified cursor. An empty destination snapshot
carries no `local_id` column, so the destination extracts that resource in full. A
missing mapped model refuses the load before any resource query; it cannot stand in
for an empty source kind.

The Infrahub adapter defines no `safe_cursor_before_load`, so every plan still reads Infrahub in
full, on both sides. The warm destination read described above is reached only by an adapter
that supplies safe cursors, such as the test adapters.

The Infrahub adapter has a second reason to read a destination kind in full, for built-in
kinds only. This reason has an effect only when a call sets `full_extract=False`, because the
current entry points already extract every resource in full. From Infrahub 1.7.0, a plan
records who last changed each value its updates change, and when. The full read does not ask
for this metadata. After the comparison, `read_destination_last_changes`
(`plan/write_surface.py`) calls `InfrahubAdapter.read_last_changes` with the plan's
operations and, from the `LastChangeCollector`, the fields each update changes. It reads the
nodes that the updates name by destination node ID, one page of IDs per request, with only the
fields the comparison found different, and with the metadata. An update that changes no field
is not read. A node taken from
the previous snapshot therefore shows its last changes as a node read in full does, and not
`not recorded`.

The full read of a destination sets `order.disable`, so Infrahub does not sort the nodes by the `order_by` of
their schema. The full read of a source keeps that order.

The full read asks for metadata only for a destination kind of built-in nodes
(`_reads_metadata`: `metadata_read` is true, the adapter is the destination, and the kind is in
`INFRAHUB_BUILTIN_NODE_KINDS`, which holds `IpamNamespace`). Only the full read of every node of
such a kind marks the nodes Infrahub created itself (`_record_builtin_node`). For those kinds
`cursor_tier_for` returns `CursorTier.NONE`, and the engine logs `built-in kind`. Every other
kind of the schema gets `TIMESTAMP`, whether or not the plan reads metadata. `metadata_read` is
false on Infrahub before 1.7.0, when the version cannot be read or parsed, and during an apply.
The metadata is kept in a map on the adapter, keyed by destination node ID and field name, and
not in the DiffSync models: a model attribute that changes whenever a person edits a value would
make every plan propose a change.

When every source resource falls back to a full load, and the destination store holds exactly
the nodes that exist now, the saved plan computes delete proposals for destination-only objects
and records `delete_operations_computed=true` (`Potenda._side_presence_complete`). The
destination store is exact when every destination resource was read in full, or when each
resource read warm also ran the id-only read, which removes the records of deleted nodes and
adds none (spec 038, FR-017). A destination resource without an id-only read is read in full.
A resource read warm whose identifiers include a relationship (a mapping field with `reference`,
or a relationship of the adapter's schema) makes the store not exact: Infrahub does not move
`updated_at` for every relationship change (FR-015). On a branch, removing a peer moves it on
neither node; on main and on a branch, renaming a peer does not move the node that holds it. So
a snapshot record can keep an old identity. The read modes of a run are written once, after both sides loaded
(`record_read_modes`), because the two loads run on two threads. If the source uses a delta for any resource, delete
proposals are not computed: a source hydrated from a prior snapshot still holds objects
deleted at the source. Apply continues to skip all delete operations and records them as
skipped; it does not delete these objects.

Forced full extraction does not request the safe-cursor hook or capture new cursors.
The next direct run therefore loads those resources in full again before it can establish
safe cursors for later incremental runs.

After a successful load, an explicit `persist_cursors_for_run()` call saves the captured
bound for each resource, including empty snapshots. The `safe-v1:` prefix in `cursors.json`
marks bounds established under this contract; older cursors require full extraction.
Parquet `_extract_ts` values remain diagnostic host timestamps and never become query
bounds. Capture failure, load failure or an interrupted snapshot write clears the candidate
cursor, so explicit persistence after an unsuccessful load cannot advance it.

Safe bounds can re-read records already in the cached snapshot. Potenda uses DiffSync's
in-memory `update_or_add_model_instance` for these rows: later yielded attributes replace
earlier values for the same identifier, without invoking destination writes. Destination
`local_id` values supplied by the delta are retained; an omitted value preserves the cached
id. Each updated object is stored again, so the update is kept by stores that return copies of
their objects. This prevents the same-identifier warm update failure for deliberate overlap reads.
On the destination, `apply_changed_rows` also matches each row's `local_id` against the stored
records: a renamed node's record under its old unique ID is removed, and a unique ID held by
another node's record stops the warm read of the kind (see
[A warm destination read keeps each node's identity](#a-warm-destination-read-keeps-each-nodes-identity)).

### The row-count baseline

A buggy source or an auth failure can return far fewer objects than reality, which would make
a later sync delete most of the destination. The durable input for detecting that is the
configuration baseline: a successful managed apply or sync records the source row counts its
plan was computed against, in the same PostgreSQL transaction that stores the run's success.
A failed or ambiguous run leaves the previous baseline standing, and a read stage never
advances it.

Nothing reads the baseline yet. There is no row-count refusal in the managed write path, no
lookup before dispatch, no operator override, and no lockout rule; adding one needs a fixed
placement, a missing-baseline rule, a failure class, and an operator contract. The
`RowcountGuardrail` comparison in `cache/guardrails.py` is that future feature's primitive
and has no caller.

### See also

- [Adapter anatomy](adapter-anatomy.md) — where these methods sit in the contract.
- [Sync architecture](sync-architecture.md) — how Potenda drives load, diff, and sync.
- [Testing an adapter](../guides/testing-an-adapter.md) — testing the incremental methods.
