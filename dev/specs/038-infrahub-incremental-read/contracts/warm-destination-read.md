# Contract: the warm read of a destination adapter

Internal contract between the sync engine (`Potenda`) and a destination adapter. It adds one
optional method and changes what the Infrahub adapter answers. No CLI, API or configuration
change.

## `list_existing_local_ids(model_name: str) -> Iterable[str]` (new, optional)

- Returns the destination record id (`local_id`) of every record of `model_name` that exists now
  in the destination.
- Reads ids only: no attribute value, no relationship.
- The default on `DiffSyncMixin` raises `NotImplementedError`, like `list_changed_since`.
  `implements_list_existing_local_ids()` tells the engine whether an adapter overrides it; a
  destination kind of an adapter that does not reads in full with the reason `no id-only read`.
- A failed query, or no id while the snapshot held records, makes the engine read the kind in
  full (reason `id-only read failed`).
- `list_existing_ids` (unique ids, identifier and attribute fields, no caller) stays as it is;
  this spec neither uses nor removes it.
- Infrahub: one GraphQL query per page asking for `id` only, with the page size of `_read_all`.

## `cursor_tier_for(model_name: str) -> CursorTier` (Infrahub, changed)

| Kind | Before | After |
| --- | --- | --- |
| In the schema, built-in node kind read with metadata (`_reads_metadata`) | `NONE` | `NONE` |
| In the schema, any other kind, metadata read | `NONE` | `TIMESTAMP` |
| In the schema, metadata not read | `TIMESTAMP` | `TIMESTAMP` |
| Not in the schema | `NONE` | `NONE` |

## `list_changed_since(model_name, cursor) -> Iterator[dict]` (Infrahub, changed)

- Yields the model data of the nodes whose `updated_at` is after `cursor.value`, with the same
  field selection and the same paged reads (nodes, then peers absent from the store, by pages of
  ids) as the full read of `model_name`.
- Does not ask for metadata and records no last change.
- Each yielded row carries `local_id`.

## `safe_cursor_before_load(model_name) -> CursorState | None` (Infrahub)

- Not defined by the product Infrahub adapter in this spec, so no safe cursor exists and every
  plan reads in full. A test checks that it stays undefined (FR-016). US5 defines it once
  Infrahub provides the query of FR-011.

## `apply_changed_rows(adapter, resource, model_cls, cursor)` (engine, changed)

- Side B: removes a record that holds a changed row's `local_id` under another unique id.
- Side B: raises `WarmReadCollision(resource, unique_id)` when a stored record holds a changed
  row's unique id with another `local_id`. `load_one_side` catches it, discards the kind's
  records and reads the kind in full.
- A source that does not inherit `DiffSyncMixin` keeps today's behaviour.
