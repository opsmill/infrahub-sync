# Contract: the Rust core as a Python module

Module `infrahub_sync_core`, from the distribution `infrahub-sync-core`. Only the Sync package
calls it. Adapters do not.

## Packaging

| Item | Value |
| --- | --- |
| Source | `rust/infrahub-sync-core/` |
| Build | maturin; stable ABI for Python 3.11 and later; one wheel for each platform |
| Platforms | Linux x86-64 and arm64 (manylinux 2.28), macOS x86-64 and arm64; a source distribution |
| Version | the version of `infrahub-sync` |
| Installed by | the `service` and `dev` extras of `infrahub-sync` |
| Not installed by | `infrahub-sync` with no extra (the CLI) |
| Type stubs | `infrahub_sync_core/__init__.pyi` and `py.typed`, in the wheel |

The Sync package imports the module inside the functions that use it, never at the import of
`infrahub_sync` or of the CLI.

## `RecordStore`

```python
class RecordStore:
    def __init__(self, kinds: Sequence[KindSchema]) -> None: ...
    def add(self, kind: str, unique_id: str, local_id: str | None, values: Sequence[object]) -> None: ...
    def update(self, kind: str, unique_id: str, local_id: str | None, values: Sequence[object]) -> None: ...
    def remove(self, kind: str, unique_id: str) -> None: ...
    def row(self, kind: str, unique_id: str) -> tuple[str | None, tuple[object, ...]] | None: ...
    def rows(self, kind: str, start: int, limit: int) -> list[tuple[str, str | None, tuple[object, ...]]]: ...
    def unique_id_for_local_id(self, kind: str, local_id: str) -> str | None: ...
    def count(self, kind: str) -> int: ...
    def kinds(self) -> list[str]: ...
    def export(self, kind: str, batch_size: int) -> Iterator[object]: ...  # Arrow record batches
```

`KindSchema` names a kind, its columns in order and each column's type: `text`, `integer`,
`boolean`, `text_list` or `json`.

| Call | Behaviour |
| --- | --- |
| `add` | Appends a row. Raises `DuplicateRecord` when the unique id is stored. Raises `ValueError` when a value does not fit its column. |
| `update` | Replaces the row in place. Raises `MissingRecord`. |
| `remove` | Empties the row. Raises `MissingRecord`. |
| `row` | `(local_id, values)` or `None`. |
| `rows` | Up to `limit` rows from position `start`, in the order added, skipping removed rows. |
| `export` | Record batches for the snapshot, in the order added, skipping removed rows. Each batch implements the Arrow C data interface, so `pyarrow` reads it without a copy. |

Values cross the boundary as `str`, `int`, `bool`, `list[str]`, `None`; a `json` column takes
and returns text.

## `compare`

```python
def compare(
    source: RecordStore,
    destination: RecordStore,
    kinds: Sequence[str],
    skip_unmatched_source: bool,
) -> dict[str, KindComparison]: ...

class KindComparison:
    creates: list[str]                               # unique ids, source only
    updates: list[tuple[str, list[str]]]             # unique id, names of the columns that differ
    json_candidates: list[tuple[str, list[str]]]     # unique id, json columns whose text differs
```

- The comparison releases Python's lock while it runs.
- `updates` holds the differences of `text`, `integer`, `boolean` and `text_list` columns.
  `json_candidates` holds the `json` columns whose text differs; Python confirms each with `!=`
  on the decoded values and adds the column to the record's update when they differ.
- A record of the destination only is not returned.
- The order of `creates` and `updates` is the order of the source store.
- `compare` raises `IdentityMismatch` when two records have the same unique id and different
  identifier values.

## `read_infrahub_kind` (delivery 2)

```python
def read_infrahub_kind(
    store: RecordStore,
    kind: str,
    settings: ClientSettings,
    query: str,
    count_query: str,
    columns: Sequence[PageColumn],
    peer_kinds: Mapping[str, str],
) -> ReadReport: ...
```

- Sends `count_query`, then `query` for each page (the client contract), with Python's lock
  released.
- Fills the kind's table in page order. A peer id is replaced by the peer's unique id through
  the `local_id` index of the peer kind's table in `store`.
- Returns a `ReadReport`: the number of nodes, of requests and of bytes received; the peer ids
  it could not resolve, by kind; and the unique ids that two nodes share.
- When peers are unresolved, the kind's table is left empty and the caller decides: read the
  missing peers and call again, or read the kind through the SDK.
- Raises the client's errors as the Python classes of the data model.

## Errors

| Python exception | Raised by |
| --- | --- |
| `DuplicateRecord`, `MissingRecord`, `IdentityMismatch` | the store and the comparison |
| `InfrahubReadError` and its subclasses | `read_infrahub_kind` |
| `ValueError` | a value that does not fit its column; an unknown kind or column |

## Version check

`infrahub_sync_core.__version__` equals the version of `infrahub-sync`. The worker and the Sync
API compare the two at start and stop with a message when they differ or when the module does
not load.
