# Contract: the warm read of a destination adapter

Internal contract between the sync engine (`Potenda`) and a destination adapter. It adds
optional methods and changes what the Infrahub adapter answers. No CLI, API or configuration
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
- The engine compares the returned ids and the `local_id` of the stored records as text, so an
  adapter may return integer ids.
- An id that no stored record of the kind carries after the merge makes the engine read the kind
  in full (reason `id-only read found unknown ids`). Without this rule, a node missing from the
  stored records would stay missing on every later warm plan.
- Before the id-only read, a stored record without `local_id` makes the engine read the kind in
  full (reason `no local_id`). `drop_missing_local_ids` never removes a record without
  `local_id`.
- `list_existing_ids` (unique ids, identifier and attribute fields, no caller) stays as it is;
  this spec neither uses nor removes it.
- Infrahub: one GraphQL query per page asking for `id` only, with the page size of `_read_all`.
  The pages are read by offset and pass no `at`. A node deleted between two pages moves the later
  nodes one place back, so one existing id can be missing from the read;
  `confirm_missing_local_ids` reads such ids again before a record is removed.

## `confirm_missing_local_ids(model_name: str, local_ids: Collection[str]) -> set[str]` (new, optional)

- Returns, among `local_ids`, the ids whose node does not exist now in the destination.
- The engine calls it with the ids, as text, of the stored records that `list_existing_local_ids`
  did not return, and only when there is at least one. It removes only the records whose id
  the method returns, compared as text. An id it returns that was not passed is ignored.
- The default on `DiffSyncMixin` returns every given id, so every record missing from the
  id-only read is removed. An adapter that does not define the method at all is treated the
  same way.
- A failure makes the engine read the kind in full (reason `id-only read failed`).
- Infrahub: reads the given ids with the kind's `ids` filter, asking for `id` only. The ids are
  sorted and sent in pages of `client.pagination_size`, each request with `limit` set to the
  number of ids it names. It returns the ids no page returned.

## `peer_kinds_of(model_name: str) -> set[str]` (new, optional)

- Returns the kinds whose unique ids the records of `model_name` hold as peers. When one of these
  kinds changed in identity on a warm read, the engine reads `model_name` in full (reason
  `peer changed identity`). The engine uses the union of this set and the kinds the mapping
  fields of `model_name` name in `reference`.
- The default on `DiffSyncMixin` returns the kinds named in `reference`.
- Infrahub: also returns the peer kind of each mapped relationship of `model_name` in the
  destination schema, with or without `reference`, because the conversion of a node stores the
  peer unique ids of every mapped relationship. When the peer is a generic, it also returns each
  mapped kind whose schema inherits from that generic.

## Kinds changed in identity (engine)

- A warm kind changed in identity when its warm read renamed or removed a record.
- A kind read in full on a warm run changed in identity when a node of its snapshot is no
  longer stored under the same unique id, or when its snapshot exists and is not marked
  `unique`. A snapshot not marked `unique` can hold one record for two nodes, so a rename of
  the hidden node does not show when the unique ids are compared.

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
- Side B: raises `WarmReadNoLocalId(resource, unique_id)` when a changed row carries no
  `local_id`. The engine discards the kind's records and reads the kind in full (reason
  `no local_id`).
- A source that does not inherit `DiffSyncMixin` keeps today's behaviour.
