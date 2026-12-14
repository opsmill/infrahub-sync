# Research: read only the changed nodes of an Infrahub destination

All line numbers refer to branch `038-infrahub-incremental-read` at `5e0aeda3d`.

## Where the engine decides today

- `Potenda.load_one_side` (`infrahub_sync/potenda/__init__.py:719-818`) captures safe cursors
  before any query (`capture_safe_cursors`, 740), finds the previous successful run
  (`previous_successful_run_dir`, `incremental.py:33-54`), and checks the schema sub-hash
  (`should_use_incremental`, `incremental.py:57-102`). A kind of side B then reads warm only when
  its snapshot exists, the saved cursor is safe and of the kind's tier, the kind has a new safe
  cursor, and the snapshot carries `local_id` (780-803).
- A warm kind is rebuilt with `hydrate_from_parquet`, which calls `adapter.add` without indexing
  (760-762), then `apply_changed_rows` (`cache/incremental.py:248-260`) merges the changed rows by
  DiffSync unique id. Nothing is removed.
- Deletes are computed only when both sides read every kind in full
  (`deletes_computed`, `potenda/__init__.py:1160`).
- No product code sets `full_extract=False` (`execution.py:1223`, `1341`) or calls
  `persist_cursors_for_run` (`potenda/__init__.py:1667`). Only tests reach the warm path:
  `tests/cache/test_incremental_engine.py`, `test_safe_watermarks.py`,
  `test_destination_local_id_snapshot.py`, `test_detached_store_delta.py`.

## R1 — The service keeps full reads and saves no cursor (FR-002, FR-003)

- **Decision**: no change to `service/flow.py` or `execution.py` in this spec. FR-003 moves to US5.
- **Rationale**: the service's `_plan` (`service/flow.py:438-461`) runs `execute_run` in a fresh
  scratch folder that is removed at the end of each stage (`service/scratch.py:48-61`). Its plan
  checkpoint keeps only the plan (`service/checkpoints.py:84-101`). A saved cursor would be
  deleted with its folder, so saving it has no effect. Keeping snapshots and cursors between
  service plans needs new storage, and enabling warm reads needs the delete decisions; both are
  US5.
- **Alternatives**: save cursors in the scratch folder (no effect); add durable storage now
  (premature before the Infrahub answer and the delete decisions).

## R2 — The metadata gate keeps NONE only for built-in kinds (FR-004, FR-005)

- **Decision**: `InfrahubAdapter.cursor_tier_for` returns `NONE` when `_reads_metadata(kind)` is
  true or the kind is not in the schema, and `TIMESTAMP` otherwise. `list_changed_since` no
  longer asks for metadata and no longer records last changes: a warm kind is never a built-in
  kind, and `read_last_changes` reads the last changes after the comparison, by
  `destination_id`, which comes from the hydrated `local_id` (`plan/derive.py:514-525`).
- **Rationale**: commit `6d37e277a` moved the metadata read after the comparison. The only reason
  left for a full read is `_record_builtin_node`, which needs every node of a built-in kind.
- **Change in tests**: `test_with_metadata_the_destination_is_loaded_in_full` and
  `test_the_incremental_read_asks_for_metadata_when_metadata_is_read`
  (`tests/adapters/test_infrahub_metadata_read.py:601`, `616`) change their expected result.

## R3 — The changed-node read uses the full read's selection and paging (FR-013)

- **Decision**: `list_changed_since` reads through the same helpers as `model_loader`: the field
  selection (`_field_selection`), the paged read (`_read_all`) with the
  `node_metadata__updated_at__after` filter added, and `_load_missing_peers`, which reads peers
  absent from the store in pages of ids.
- **Rationale**: today it calls `client.filters(..., prefetch_relationships=True)` with no
  selection and no paging (`infrahub.py:1452-1475`), so a changed group reads every member's
  fields, the cost the large-group commits removed from the full read.
- **Alternatives**: keep the separate read (re-introduces one large request per changed group).

## R4 — Renamed nodes and identity collisions are found in `apply_changed_rows` (FR-006, FR-009)

- **Decision**: on side B, `apply_changed_rows` first builds a map from `local_id` to unique id
  of the hydrated records of the kind, and updates it after each merged row. For each changed
  row:
  - if another record holds the row's `local_id` under another unique id, that record is
    removed (a rename), and the kind is recorded as changed in identity (R12);
  - if a record holds the row's unique id with another `local_id`, the kind has an identity
    collision: the function raises `WarmReadCollision`, and `load_one_side` discards the kind's
    records with a side-B helper modelled on `discard_kind` (`warm_read.py:103`), and reads it in
    full, which records the ambiguity through `_store_node`. The SDK store is not touched: the
    full read stores its nodes again.
- **Rationale**: the check is generic (it needs only `local_id`), sits where the rows are merged,
  and reuses the full read's ambiguity detection instead of duplicating it. A node deleted and
  created again with the same identity is a collision here, because the id-only read of R5 runs
  after the merge; the kind then reads in full, which is correct and rare.
- **Alternatives**: record the ambiguity from the warm read (duplicates `_store_node` logic);
  index `local_id` during hydration through `_index` (changes the hydration of every adapter).

## R5 — Deleted nodes are dropped after an id-only read (FR-007)

- **Decision**: a new optional adapter method, `list_existing_local_ids(model_name) -> Iterable[str]`,
  returns the destination node id of every node of a kind. Its default on `DiffSyncMixin` raises
  `NotImplementedError`, like `list_changed_since`; `implements_list_existing_local_ids()`
  answers whether an adapter overrides it, as `implements_list_changed_records()` does. On side
  B, a kind reads warm only when the adapter implements it; otherwise it reads in full with the
  reason `no id-only read`. After `apply_changed_rows`, the engine reads the ids and removes
  every record of the kind whose `local_id` is not among them, and records the kind as changed
  in identity when it removed any (R12).
- **Safeguard**: when the read fails, or returns no id while the snapshot holds records of the
  kind, the engine discards the kind's records and reads it in full (reason `id-only read
  failed`). Tests cover several pages, an empty page and a refused query (403).
- **Order**: the id-only read runs after the changed-node read. A node deleted in between is
  dropped; a node created in between is absent from both reads and is picked up by the next
  plan, as with any change after the cursor.
- **Infrahub**: the query asks for `id` only, in pages of the size `_read_all` uses, with no
  relationship and no attribute. `list_existing_ids` is not reused: it selects identifier and
  attribute fields and returns unique ids (`infrahub.py:1477-1495`).
- **Rationale**: correctness without a full read; the cost is one id per node, measured under
  SC-002.
- **Alternatives**: rely on a periodic full read (stale records in between); reuse
  `list_existing_ids` (reads values and returns the wrong id).
- **Revision (2026-12-11)**: the Infrahub id-only read pages by offset. A node deleted between
  two pages moves the later nodes one place back, so one existing id is not returned and its
  record would be removed. A first fix passed every page the same `at`, a time taken on the host
  running the sync. It was removed: the host's time is not a time of the Infrahub server, and
  with a host clock behind the server, a node created or changed just before the read is missing
  from the read and its record is removed. Instead, a new optional adapter method,
  `confirm_missing_local_ids(model_name, local_ids) -> set[str]`, receives the ids of the stored
  records that the id-only read did not return and returns those whose node does not exist now.
  The engine removes only those records. The default on `DiffSyncMixin` returns every given id.
  The Infrahub adapter reads the given ids again with the kind's `ids` filter, asking for `id`
  only, in pages of `client.pagination_size`. A failed confirmation read sends the kind to a
  full read (reason `id-only read failed`).

## R6 — An ambiguity mark in the destination snapshot (FR-009)

- **Decision**: `_write_side_snapshot` writes, on side B, the Parquet metadata key
  `infrahub_sync.destination_identity` with `unique` or `ambiguous`, taken from the kinds named
  by `destination_identity_ambiguities`. A kind whose snapshot has no key or `ambiguous` reads in
  full, with that reason.
- **Rationale**: a full read keeps one record for two nodes of one identity, so a snapshot of it
  hides the second node. The pattern follows `infrahub_sync.source_read`
  (`incremental.py:182-198`). A snapshot from an earlier build has no key and reads in full
  once.

## R7 — One log line per kind and side (FR-010)

- **Decision**: `load_one_side` logs, at `info`, one line per kind and side with structlog keys:
  `logger.info("Kind read", side=..., kind=..., mode="warm"|"full", reason=...)`. The reasons are
  the constants listed in `data-model.md` ("Decision per kind and side"), the same strings in the
  code, the tests and the knowledge file. The side-wide full-read branch
  (`potenda/__init__.py:750-755`) has no loop over kinds; it logs one line for each kind of
  `adapter.top_level` with the side-wide reason before it calls `adapter.load()`. The existing
  `%`-style messages stay.

## R12 — Kinds that reference a renamed or dropped node read in full (FR-014)

- **Decision**: `load_one_side` keeps, for side B, the set of kinds in which the warm read
  renamed or dropped a record. After all kinds are read, every kind whose mapping references one
  of them as a peer (the `reference` of its mapping fields, as `referenced_kinds` uses on the
  source side) and that read warm is discarded and read in full (reason `peer changed identity`).
  The loop repeats until no new kind is added, because a full read cannot rename records.
- **Rationale**: records hold a peer as its unique id (`infrahub.py:1874-1920`). A record taken
  from the snapshot keeps the old unique id of a renamed or deleted peer, which can be part of
  its own identity. Reading those kinds in full is simple and rare.
- **Alternatives**: rewrite peer references in the hydrated records (duplicates the full read's
  peer conversion).

## R13 — Request counts and test sizes (FR-013, SC-002)

- The test of FR-013 counts the requests for a changed node with N peers absent from the store
  (N = 1, 100, 1,000): one node page, then one request per page of peer ids.
- The SC-002 test is parametrized: 200 devices in the unit tier, 11,000 opt-in
  (`-m integration`), so the parallel unit tier keeps its time limit.
- A boundary test checks that a node stamped exactly at the cursor value is not returned (the
  `__after` filter is exclusive), and that one stamped after it is.

## R8 — Tests use a test Infrahub adapter and a filtering fake client (FR-012)

- **Decision**: a test module holds `WarmDestination(InfrahubAdapter)`, whose
  `safe_cursor_before_load` returns `CursorState(TIMESTAMP, value, safe=True)`, and a fake SDK
  client derived from `MetadataClient` (`tests/adapters/test_infrahub_metadata_read.py:208`)
  that honours the timestamp filter, `ids`, and the id-only query, and counts nodes returned
  with values. Two plans run through `Potenda` with `force_full_extract=False` and a temporary
  cache root.
- **Rationale**: no Infrahub server provides a safe bound; the engine already accepts a stub
  hook (`tests/cache/test_safe_watermarks.py`).

## R9 — Apply after a warm plan (FR-008)

- **Decision**: test only. The apply's `PeerResolver` (`infrahub.py:553-660`) reads neither
  `client.store` nor the DiffSync store; it queries Infrahub with `populate_store=False`. A test
  applies a warm plan and a full plan with the same operations through `RecordingClient`
  (`tests/adapters/test_infrahub_planned_write.py:293`) and compares the recorded writes.

## R10 — The request to the Infrahub team (FR-011)

- **Decision**: `infrahub-request.md` in the spec folder states the guarantee needed (FR-011),
  why the alternatives fail, how the adapter would use the answer, whether Infrahub can list
  nodes deleted since a bound, and which relationship changes move `updated_at`. It is drafted
  in the first step, so the product owner can send it before the rest of the work; the results
  of FR-015 are added when the integration test runs.

## R11 — Documentation and changelog

- `dev/knowledge/incremental-and-cache.md`: the metadata reason, the id-only read, the ambiguity
  mark, the service's scratch folder, and the new log line.
- No user-visible change (no flag, no configuration key), so no `docs/` page. One fragment:
  `changelog/+infrahub-warm-read.housekeeping.md`.
