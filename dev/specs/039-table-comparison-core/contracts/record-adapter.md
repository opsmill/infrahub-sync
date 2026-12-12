# Contract: the adapter base classes

For adapter authors and for the engine. It replaces the parts of
[adapter anatomy](../../../knowledge/adapter-anatomy.md) that name diffsync.

## What an adapter changes

```python
# Before
from diffsync import Adapter, DiffSyncModel
from infrahub_sync import DiffSyncMixin, DiffSyncModelMixin

class MyAdapter(DiffSyncMixin, Adapter): ...
class MyModel(DiffSyncModelMixin, DiffSyncModel): ...

# After
from infrahub_sync import RecordAdapter, RecordModel

class MyAdapter(RecordAdapter): ...
class MyModel(RecordModel): ...
```

Nothing else changes in an adapter that uses only the contract below.

## `RecordModel`

A Pydantic model. The generated and run-time models of each kind inherit it.

| Member | Kind | Meaning |
| --- | --- | --- |
| `_modelname` | class variable | the kind |
| `_identifiers` | class variable | the identifier field names, in order |
| `_attributes` | class variable | the other compared field names |
| `local_id` | field, `str \| None` | the ID of the record in its system |
| `local_data` | field, `Any \| None` | unchanged |
| `get_type()` | class method | the kind |
| `get_identifiers()` | method | identifier names to values |
| `get_attrs()` | method | attribute names to values |
| `create_unique_id(**identifiers)` | class method | the identifier values joined with `__` |
| `get_unique_id()` | method | the unique id; raises `ValueError` when an identifier is `None` |
| `get_shortname()` | method | the unique id |
| `apply_filter`, `apply_transform` and the other helpers of `DiffSyncModelMixin` | unchanged | unchanged |

A subclass whose `_identifiers` or `_attributes` name a field that does not exist, or name the
same field twice, is refused when the class is created.

Not provided: `create`, `update`, `delete`, `_children`, `model_flags`, the `adapter` field. No
code of the Sync package uses them.

## `RecordAdapter`

Every method of `DiffSyncMixin` in adapter anatomy keeps its name, arguments and meaning:
`load`, `list_records`, `record_to_data`, `record_source_id`, `model_loader`, `load_record`,
`load_report`, `cursor_tier_for`, `list_changed_since`, `list_changed_records`,
`list_existing_ids`, `apply_planned_operation`, `new_peer_resolver`, and the others listed
there.

The store, which diffsync's `Adapter` provided:

| Member | Meaning | Error |
| --- | --- | --- |
| `top_level` | the kinds, in read order | |
| `add(record)` | store a record | `RecordAlreadyExists` when the unique id is stored |
| `get(kind_or_model, unique_id)` | the stored record | `RecordNotFound` |
| `get_or_none(kind_or_model, unique_id)` | the stored record or `None` | |
| `get_all(kind_or_model)` | every record of the kind, in the order added | |
| `update(record)` | replace the stored record with the same unique id, in place | `RecordNotFound` |
| `remove(record)` | remove the stored record | `RecordNotFound` |
| `count(kind_or_model=None)` | the number of records | |
| `get_all_model_names()` | the kinds that hold a record | |
| `store.get(model=, identifier=)`, `store.get_all(model=)` | as `get` and `get_all` | `RecordNotFound` |
| `diff_from(source, flags=)` | the `Comparison` of this adapter, as destination, with `source` | |

A record returned by the store is a copy. To change a stored record, change the copy and pass
it to `update`.

## Exceptions

| New | Replaces |
| --- | --- |
| `infrahub_sync.RecordAlreadyExists` | `diffsync.exceptions.ObjectAlreadyExists` |
| `infrahub_sync.RecordNotFound` | `diffsync.exceptions.ObjectNotFound` |

## Flags

`diffsync_flags` keeps its name and its four names. `infrahub_sync.ComparisonFlags` defines
them: `CONTINUE_ON_FAILURE`, `SKIP_UNMATCHED_SRC`, `SKIP_UNMATCHED_DST`,
`LOG_UNCHANGED_RECORDS`.

## The transition

Until the release that removes diffsync:

- `DiffSyncMixin` and `DiffSyncModelMixin` are other names of `RecordAdapter` and `RecordModel`;
- diffsync stays installed, so an adapter written against the "Before" form still loads.

In the release that removes diffsync:

- the two old names are removed;
- an adapter version that imports diffsync is refused at install and at run, with a message
  that names the adapter and its version and says to install a version that inherits
  `RecordAdapter` and `RecordModel`.
