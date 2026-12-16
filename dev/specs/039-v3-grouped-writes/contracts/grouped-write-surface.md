# Contract: the grouped write surface of a destination

`infrahub_sync/plan/write_surface.py` gains an optional protocol. `PlannedWriteDestination` is unchanged.

```python
@runtime_checkable
class GroupedWriteDestination(Protocol):
    def write_group_limits(self) -> WriteGroupLimits: ...
    def prepare_planned_write(
        self, *, operation: PlannedOperation, position: int, peers: PeerResolver, existing_id: str | None
    ) -> PreparedWrite: ...
    def send_planned_group(self, writes: Sequence[PreparedWrite], stop: threading.Event) -> GroupOutcome: ...
    def existing_create_ids(
        self, operations: Sequence[PlannedOperation], peers: PeerResolver
    ) -> Mapping[str, ExistingNode]: ...
```

## Rules

- `prepare_planned_write` runs on the dispatching thread. It performs every check
  `apply_planned_operation` performs before a write and raises the same errors, each proven not written. It
  resolves the operation's peers. It sends no mutation; for an update that reads its current peers (ADR 0074),
  it sends that read.
- `existing_id`: `None` in a first apply. In a resume, the id `existing_create_ids` found for a create whose
  node this import wrote; the create is then prepared as an update with that id: `<Kind>Update`, the owner
  only on the edges it adds, and the current-peer read and delta of ADR 0074.
- `send_planned_group` may run on a worker thread. It sends one request with one aliased mutation per write
  (`m0`, `m1`, ...), then the deltas of each confirmed `Update`, also when another alias of the group was
  refused. It reads `stop` before every request it sends (the group, each delta page, each resend after a
  shed HTTP 429 or a transient database error) and sends nothing once it is set; a wait before a resend is `stop.wait(delay)`,
  and the resend is sent only when that wait returns false. The engine's signal proves the write lock again
  when the wait ends without the signal, and returns true when the lock is lost (second code review of
  2026-12-16, research R8). A group not sent because `stop` is set is refused with `wrote = False` and
  `sent = False`. It does not touch the resolver or the progress observer, and does not call the write lock
  itself. It returns a `GroupOutcome` for every write it
  received; it raises only for a defect.
- A write with `alone = True` is always the only write of its group.
- `GroupOutcome.errors` holds, for each refused or unconfirmed write, the exception the one-at-a-time
  write raised for it. The engine reads it only to describe the failure and to chain it as the cause of
  `OperationApplyFailedError`, so the summary, the uniqueness remedy and the cause chain stay those of the
  one-at-a-time loop (research R9).
- `existing_create_ids` returns, for each create operation id, `ExistingNode.none`, `ExistingNode.one(id, key=...)`,
  `ExistingNode.not_imported(id, key=...)`, `ExistingNode.several(count, key=...)`,
  `ExistingNode.unfilterable` or `ExistingNode.unfilterable_on(component)` (data-model.md). `key`, optional,
  is the key the check filtered on; `component`, set only by `unfilterable_on`, is the component of the key that
  cannot be read. The engine's refusals name them; neither is part of the value's equality. It sends one read per kind, on the first key the create coverage check finds complete,
  with the properties of the key's values, and compares their `source` with the run's source (research R10).
  The engine calls it only when `apply_plan(..., resume=True)`.

## The peer reads of several operations (follow-up of 2026-12-15, research R15)

A second optional protocol, `PeerReadingDestination`, in the same module:

```python
@runtime_checkable
class PeerReadingDestination(Protocol):
    def read_planned_peers(
        self,
        operations: Sequence[PlannedOperation],
        peers: PeerResolver,
        *,
        unanswered: Callable[[str, Mapping[str, Any]], bool],
    ) -> int: ...
```

- The engine calls it on the dispatching thread, before it prepares an operation whose peers were not read yet,
  with the creates and updates from that operation until a change of tier or `batch_size * concurrency`
  operations. It asks again from the first operation the answer did not cover.
- `unanswered(peer_kind, identity)` is true when an operation of the plan that writes that peer has no answer
  yet; such a peer is not read, so it is resolved after that answer (research R6).
- The destination sends no mutation. It memoizes in the resolver only the peers it matched to exactly one
  node; `prepare_planned_write` resolves every other peer alone, with the same errors as before.
- The Infrahub adapter covers the operations up to the first one with at least `_LARGE_RELATIONSHIP_PEERS`
  peers to resolve, so that operation is still counted, read and sent alone by its own preparation
  (research R5), and reads each kind with at least two peers to resolve through `PeerResolver.prime`.

## The request

```graphql
mutation ($v1: ..., $v2: ...) {
    m0: DcimDeviceCreate(data: {...}) { ok object { id } }
    m1: InterfacePhysicalUpdate(data: {id: "...", ...}) { ok object { id } }
}
```

- Sent as a raw request through a second SDK client whose `rate_limit_retry_enabled` and `retry_on_failure`
  are false: `_post(url=_graphql_url(branch_name=default_branch), payload={"query": ..., "variables": ...},
  headers=_request_headers(tracker="mutation-planned-group"))`, which returns the `httpx.Response` (research
  R4). `execute_graphql` is not used, because it drops `data` when the answer holds `errors`.
- HTTP 429 with `X-Infrahub-Admission: shed`: sent again after `Retry-After` (at most
  `rate_limit_backoff_max`), at most `rate_limit_max_retries` times; when the resends are used up, or the
  stop signal ends the wait, every write of the group is refused with `wrote = False`; when the stop signal
  ended the wait, also with `sent = False`, because Infrahub did not refuse it. HTTP 429 without that header:
  every write is unconfirmed.
- A JSON answer: each alias whose `data["m<i>"]["object"]["id"]` is set confirms its write, whether or not
  the answer holds errors. Each error whose `path[0]` is an alias of the group refuses that write. An alias
  with neither is unconfirmed, and an error that names no alias makes every write without an id unconfirmed.
- HTTP 401 or 403 with Infrahub's envelope of an error raised before the query ran (`data` null, each error
  with a string `extensions.code` and `extensions.http_status` equal to the status): every write of the group
  is refused with `wrote = False` and Infrahub's message; its error is the SDK's `AuthenticationError`
  (research R4, "An HTTP 401 or 403 of a group request"). HTTP 401 or 403 without that envelope: every write
  is unconfirmed.
- A body that is not JSON, a timeout, a lost connection, or any other `infrahub_sdk.exceptions.Error`: every
  write of the group is unconfirmed.
- A `NODE_NOT_FOUND` with `http_status` 404 and `data.identifier` equal to the write's `known_id`, in the
  error whose `path[0]` is the alias of an `Update`: `StaleDestinationIdError`, `wrote = False`, subject to
  research R1. Only that error is read, never the class of an exception or the other errors of the answer.
  A `NODE_NOT_FOUND` that names another id, such as a peer of the input, or no id, is Infrahub's refusal
  with `wrote = None`.
- A write whose alias, in an HTTP 200 answer, has one error, with `extensions.code` `UNDEFINED_ERROR` and a message that is exactly
  that of a Neo4j transient error class (research R1, today only `Neo.TransientError.Transaction.Outdated`),
  and whose `PreparedWrite.transient_resend` is true, is sent again alone, as alias `m0` of a request of
  its own, at most 3 times, after `stop.wait` of 0.25 s to 0.5 s, 0.5 s to 1 s, then 1 s to 2 s (spec D15,
  2026-12-15). Each resend is read as a group of one. `GroupOutcome.resends` counts a resend that Infrahub
  answered, not one whose transport failed or that was answered only with a shed HTTP 429. A write still
  refused keeps the refusal of its last answer, with `wrote = None`; a resend that fails in transport leaves
  the write unconfirmed; the stop signal ends the resends and the last refusal stands. The deltas of a
  confirmed `Update` follow its confirmed resend. An error in a whole-request answer that names no alias is
  never a reason to resend.

## Engine use (`infrahub_sync/potenda/grouped_apply.py`)

`Potenda.apply_plan` calls `apply_in_groups(...)` whenever `isinstance(destination,
GroupedWriteDestination)` holds, at every limit; with limits 1 and 1 each group holds one operation. The
current loop runs only for a destination without the capability. Both return the same `ApplyRecord` type and
raise the same errors.

The engine owns the stop signal. It sets it on an interrupt, a defect or a lost write lock, not on an
operational failure of a group or `should_stop()` (research R8), and returns or raises only after every
running group returned (spec FR-011a). The signal it passes proves the write lock at the end of every
`stop.wait(delay)` that the signal did not end, under the same lock as the proof before each group, so a
resend never goes out after the lock is lost. A loss found there sets the signal, and the engine raises the
error of that proof after the running groups returned, with the record. It submits no
group past the distance limit of spec FR-004.
