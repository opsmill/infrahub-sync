# Stored data: read only the changed nodes of an Infrahub destination

No product store table changes. The run directory's files change as follows.

## Destination snapshot `<run_dir>/B/<kind>.parquet`

Unchanged columns: the identifiers, the attributes, `local_id` (the Infrahub node id), and the
engine columns `_extract_ts`, `_source_id`, `_tombstone` (`cache/parquet_io.py`).

New Parquet metadata key on side B:

| Key | Values | Written when | Read when |
| --- | --- | --- | --- |
| `infrahub_sync.destination_identity` | `unique`, `ambiguous` | Every side B snapshot. `ambiguous` when the kind appears in `destination_identity_ambiguities` of this read. | The next plan decides whether the kind may read warm. A missing key or `ambiguous` means a full read. |

A snapshot written before this change has no key: the kind reads in full once, and its next
snapshot carries the key.

## Cursors `<run_dir>/cursors.json`

Unchanged (`CursorsFile`, `cache/sidecars.py:28-43`; packed value `safe-v1:<TIER>:<value>`).
For an Infrahub destination, kinds of built-in nodes never get a cursor, because their tier is
`NONE`.

## In-memory rules of a warm destination kind

1. The store is rebuilt from the snapshot; each record carries `local_id`.
2. Each changed row is merged:
   - another record with the same `local_id` and another unique id is removed (rename);
   - a record with the same unique id and another `local_id` raises `WarmReadCollision`; the
     kind's records are discarded and the kind reads in full.
3. The node ids of the kind are read (`list_existing_local_ids`). The ids of the records whose
   `local_id` is not among them go to `confirm_missing_local_ids`, and the records of the ids it
   returns are removed. A failed read of either kind, or no id while the snapshot held records,
   sends the kind to a full read.
4. A kind in which rule 2 or 3 renamed or removed a record is recorded; every kind that
   references it as a peer and read warm is then read in full, until no kind is added.
5. The kind's records equal those of a full read, except that a full read would also record a
   destination identity ambiguity, which rule 2 and the snapshot mark route to a full read.

## Decision per kind and side

| Order | Check | Reason logged when it fails |
| --- | --- | --- |
| 1 | The run does not force a full read. | `forced full read` |
| 2 | A previous successful run exists. | `no previous run` |
| 2a | Fewer than `incremental.full_resync_every` plans since the last full plan, counting this one, and every newer run records its read modes (FR-018). Applies to both sides. | `full plan due` |
| 3 | Its schema sub-hash matches. | `schema changed` |
| 4 | The kind's snapshot exists. | `no snapshot` |
| 5 | A safe saved cursor of the kind's tier, and a new safe cursor. | `no safe cursor` (`built-in kind` when the tier is `NONE` because of `_reads_metadata`) |
| 6 | Side B: the snapshot carries `local_id`. | `no local_id` |
| 7 | Side B: the snapshot's identity mark is `unique`. | `identity ambiguity` |
| 8 | Side B: the adapter implements `list_existing_local_ids`. | `no id-only read` |
| 9 | Side B: no collision while merging. | `identity collision` |
| 10 | Side B: every changed node and every stored record of the kind carries a `local_id`. | `no local_id` |
| 11 | Side B: the id-only read succeeds and returns ids when the snapshot held records, and the confirmation read of the missing ids (`confirm_missing_local_ids`) succeeds. | `id-only read failed` |
| 12 | Side B: every id the id-only read returns is the `local_id` of a stored record, compared as text. | `id-only read found unknown ids` |
| 13 | Side B: no peer kind changed identity in this read. A peer kind read in full whose snapshot is not marked `unique` counts as changed. | `peer changed identity` |

A source with the read loop (`_load_source_kinds`) checks 1 to 5 (2a included), then the checks below; it
also logs `peer changed identity` when a peer kind it references was read with problems or
renamed records, or when a record that other records of its own kind reference was renamed.

| Order | Check (side A, read loop) | Reason logged when it fails |
| --- | --- | --- |
| A1 | The source adapter implements `list_changed_records`. | `no changed-record read` |
| A2 | The warm read of the kind records no load report entry and no filtered record. | `problems in changed records` |

All pass: `mode="warm"`, reason `changed nodes only`. These strings are the only reasons; the
code, the tests and the knowledge file use them as written here (FR-010).
