# Data model: plan a sync of a large inventory with less worker memory and less client time

No product store table changes. No file of the saved plan changes its format. This file
describes the data the worker holds in memory during a plan, and the two kinds of file this
spec adds for tests and measurements.

## Record table (in the Rust core, one for each kind and side)

| Column | Type | Source |
| --- | --- | --- |
| unique id | text, not null | The model's identifier values, in declared order, joined with `__`. |
| `local_id` | text, nullable | The ID of the record in its system: the Infrahub node id on an Infrahub side, the source record ID on a source side. |
| one column for each identifier and attribute of the model | see the type table below | `record_to_data`, after validation by the kind's model. |
| removed | boolean | True for a row that `remove` emptied. The row keeps its place. |

Indexes: unique id to row; `local_id` to unique id.

| Model field type | Column type | Compared as |
| --- | --- | --- |
| `str`, `str \| None` | text | text |
| `int`, `int \| None` | 64-bit integer | integer |
| `bool`, `bool \| None` | boolean | boolean |
| `list[str]`, `list[str] \| None` (many-peer relationship) | list of text | ordered list |
| `list[Any]`, `list[Any] \| None` (attribute of kind `List`) | canonical JSON text | text, then Python `!=` on the two values when the texts differ |

Rules:

- `add` refuses a second record with the unique id of a stored record (`RecordAlreadyExists`).
  The read loop decides what the refusal means, as today: the same source record ID keeps the
  first read; another one is the problem `duplicate_source_identity`; on an Infrahub destination
  it is a destination identity ambiguity.
- Records keep the order in which they were added. `update` keeps the row's place. `remove`
  leaves the place empty.
- A value that does not fit the column type is refused before it reaches the table: the kind's
  model validates each record first, and a failure is recorded as `wrong_value_type`.
- A model field that is `None` is stored as null.

## Record store (one for each side)

The record tables of one side, by kind, in the order of `top_level`. It answers: the kinds it
holds, the number of records of a kind, a record by kind and unique id, every record of a kind
in order, and the unique id for a kind and a `local_id`.

A record leaves the store as an instance of the kind's model, built from the row without
validation. The instance is a copy: changing it does not change the table.

## Comparison (the result of comparing two stores)

For each kind present in both stores, in the destination's `top_level` order, the changed
records only:

| Field of an element | Create | Update |
| --- | --- | --- |
| `type` | the kind | the kind |
| `name` | the record's short name (its unique id) | the same |
| `keys` | the source record's identifiers | the same |
| `action` | `create` | `update` |
| `source_attrs` | every attribute of the source record | every attribute of the source record |
| `get_attrs_diffs()` | `{"+": every attribute}` | `{"-": destination values, "+": source values}` for the attributes that differ |

Rules:

- A record of the source only is a create, unless `SKIP_UNMATCHED_SRC` is in effect.
- A record of the destination only gives no element: `SKIP_UNMATCHED_DST` is always in effect.
- A record of both sides is an update when at least one attribute held by both models differs.
- Two records with the same unique id and different identifier values stop the plan, as today.
- A record that does not differ gives no element.

## Infrahub page columns (delivery 2)

What the table read extracts from each node of a page, by the path of the value in the answer:

| Value | Path in `data.<Kind>.edges[]` | Goes to |
| --- | --- | --- |
| node id | `node.id` | `local_id` |
| kind of the node | `node.__typename` | checked against the kind read |
| attribute | `node.<attribute>.value` | the attribute's column |
| one peer | `node.<relationship>.node.id` and `.__typename` | resolved to the peer's unique id, then the relationship's column |
| many peers | `node.<relationship>.edges[].node.id` and `.__typename` | resolved, sorted, then the relationship's column |

A peer id is resolved through the `local_id` index of the peer kind's table on the same side.
Ids that the index does not hold are read once by id and kept for the run.

## Read error classes (delivery 2)

| Class | Raised when | Failure type |
| --- | --- | --- |
| `InfrahubReadTokenRejected` | HTTP 401 | `token_rejected` |
| `InfrahubReadPermissionMissing` | HTTP 403, or a GraphQL error whose message is a permission denial; carries the server's messages | `permission_missing` |
| `InfrahubReadCertificateRejected` | the server's certificate is refused | `tls_certificate_rejected` |
| `InfrahubReadTimeout` | no answer within the timeout | `system_timeout` |
| `InfrahubReadUnreachable` | the connection cannot be opened or is lost | `system_unreachable` |
| `InfrahubReadError` (base class) | any other GraphQL error, HTTP 404, HTTP 429 after the retries, an answer that is not JSON | `internal_error` |

No class holds the token, a header value or the request's body.

## Read path log line (delivery 2, FR-023)

One structured line for each Infrahub kind and side:

| Field | Values |
| --- | --- |
| `kind` | the kind |
| `side` | `source` or `destination` |
| `path` | `table` or `sdk` |
| `reason` | empty for `table`; for `sdk`, one of `metadata read`, `generic kind`, `field outside the schema`, `generic peer`, `peer identity through a relationship`, `peer not found` |

## Reference plan (test data, `tests/data/reference_plans/<scenario>/`)

Recorded from the current engine before the comparison changes.

| File | Content |
| --- | --- |
| `manifest.json` | the plan's manifest, with `plan_checksum`; `run_id` and `created_at` removed |
| `operations.jsonl` | the plan's operations, byte for byte |
| `report.json` | the problem report, byte for byte |
| `snapshots.json` | for each side and kind, the snapshot's digest and row count |

A scenario's name is the name of the fixture and of its case. A plan made later for the same
scenario must give the same four files.

## Benchmark record (`bench.plan-memory`, one JSON object for each run)

| Field | Content |
| --- | --- |
| `label`, `commit`, `started` | what was measured, and when |
| `nodes`, `changed_percent`, `kinds` | the data set |
| `peak_memory_mb` | peak resident memory of the plan's process |
| `source_read_s`, `destination_read_s`, `comparing_s`, `checking_s`, `saving_s` | time of each part |
| `requests`, `bytes_received` | counted by the simulated server |
| `operations` | number of operations for each action |
| `read_paths` | for each kind, `table` or `sdk` |

The baseline records of the current engine are saved in
`dev/specs/039-table-comparison-core/measurements/`.
