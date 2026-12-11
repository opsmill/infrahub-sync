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
  of the hydrated records of the kind. For each changed row:
  - if another record holds the row's `local_id` under another unique id, that record is
    removed (a rename);
  - if a record holds the row's unique id with another `local_id`, the kind has an identity
    collision: the function raises `WarmReadCollision`, and `load_one_side` discards the kind's
    records and reads it in full, which records the ambiguity through `_store_node`.
- **Rationale**: the check is generic (it needs only `local_id`), sits where the rows are merged,
  and reuses the full read's ambiguity detection instead of duplicating it. A node deleted and
  created again with the same identity looks like a collision until the id-only read of R5
  drops the old record; reading in full is correct in both cases and rare.
- **Alternatives**: record the ambiguity from the warm read (duplicates `_store_node` logic);
  index `local_id` during hydration through `_index` (changes the hydration of every adapter).

## R5 — Deleted nodes are dropped after an id-only read (FR-007)

- **Decision**: a new optional adapter method, `list_existing_local_ids(model_name) -> Iterable[str]`,
  returns the destination node id of every node of a kind. On side B, a kind reads warm only when
  the adapter implements it; otherwise it reads in full with the reason "no id-only read". After
  `apply_changed_rows`, the engine reads the ids and removes every record of the kind whose
  `local_id` is not among them.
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

- **Decision**: `load_one_side` logs one line per kind with structlog keys:
  `logger.info("Destination read", side=..., kind=..., mode="warm"|"full", reason=...)`. Reasons:
  `forced full read`, `no previous run`, `schema changed`, `no snapshot`, `no safe cursor`,
  `built-in kind`, `no local_id`, `identity ambiguity`, `no id-only read`, `identity collision`.
  The existing `%`-style messages stay; the new line is added where the decision is made.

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
  why the alternatives fail, and how the adapter would use the answer. The product owner sends
  it.

## R11 — Documentation and changelog

- `dev/knowledge/incremental-and-cache.md`: the metadata reason, the id-only read, the ambiguity
  mark, the service's scratch folder, and the new log line.
- No user-visible change (no flag, no configuration key), so no `docs/` page. One fragment:
  `changelog/+infrahub-warm-read.housekeeping.md`.
