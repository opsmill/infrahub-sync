# Contract: the grouped write surface of a destination

`infrahub_sync/plan/write_surface.py` gains an optional protocol. `PlannedWriteDestination` is unchanged.

```python
@runtime_checkable
class GroupedWriteDestination(Protocol):
    def write_group_limits(self) -> WriteGroupLimits: ...
    def prepare_planned_write(
        self, *, operation: PlannedOperation, position: int, peers: PeerResolver, existing_id: str | None
    ) -> PreparedWrite: ...
    def send_planned_group(self, writes: Sequence[PreparedWrite]) -> GroupOutcome: ...
    def existing_create_ids(
        self, operations: Sequence[PlannedOperation], peers: PeerResolver
    ) -> Mapping[str, ExistingNode]: ...
```

## Rules

- `prepare_planned_write` runs on the dispatching thread. It performs every check
  `apply_planned_operation` performs before a write and raises the same errors, each proven not written. It
  resolves the operation's peers. It sends no mutation; for an update that reads its current peers (ADR 0074),
  it sends that read.
- `existing_id`: `None` in a first apply. In a resume, the id `existing_create_ids` found for a create; the
  create is then prepared as `<Kind>Update` with that id.
- `send_planned_group` may run on a worker thread. It sends one request with one aliased mutation per write
  (`m0`, `m1`, ...), then the deltas of each confirmed `Update`. It does not touch the resolver, the
  progress observer or the write lock. It returns a `GroupOutcome` for every write it received; it raises only
  for a defect.
- A write with `alone = True` is always the only write of its group.
- `existing_create_ids` returns, for each create operation id, `ExistingNode.none`, `ExistingNode.one(id)`,
  `ExistingNode.several(count)` or `ExistingNode.unfilterable`. It sends one read per kind, on the key the
  create coverage check proves (research R10). The engine calls it only when `apply_plan(..., resume=True)`.

## The request

```graphql
mutation ($v1: ..., $v2: ...) {
    m0: DcimDeviceCreate(data: {...}) { ok object { id } }
    m1: InterfacePhysicalUpdate(data: {id: "...", ...}) { ok object { id } }
}
```

- Sent with `client.execute_graphql(query, variables, branch_name=client.default_branch,
  tracker="mutation-planned-group")`.
- An answer without errors: each alias's `object.id` confirms its write.
- An answer with errors (`GraphQLError`): each error whose `path[0]` is an alias of the group refuses that
  write; the other writes of the group are unconfirmed. An error that names no alias makes every write of the
  group unconfirmed.
- A timeout, a lost connection, or any other `infrahub_sdk.exceptions.Error`: every write of the group is
  unconfirmed.
- A `NODE_NOT_FOUND` with `http_status` 404 on an `Update` alias: `StaleDestinationIdError`, `wrote = False`,
  subject to research R1.

## Engine use (`infrahub_sync/potenda/grouped_apply.py`)

`Potenda.apply_plan` calls `apply_in_groups(...)` whenever `isinstance(destination,
GroupedWriteDestination)` holds, at every limit; with limits 1 and 1 each group holds one operation. The
current loop runs only for a destination without the capability. Both return the same `ApplyRecord` type and
raise the same errors.
