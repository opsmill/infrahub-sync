"""The destination planned-write surface, expressed as a type — see `dev/adr/0002`.

`PlannedWriteDestination` is what a destination has to offer for a saved plan to be applied
through it: the per-operation write surface, and the factory that builds the per-apply peer
resolver it is handed. The factory is a member because the engine builds the resolver
without naming a concrete adapter.

**The check is presence-only.** `isinstance` against a `runtime_checkable` Protocol verifies
member presence and never signatures, so against a duck-typed destination it is exactly as
strong as a `hasattr` gate. FR-023's refusal is presence-checking and this type does not
harden it; what it fixes is the static boundary, where `ty` verifies every call site.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Protocol, runtime_checkable

from infrahub_sync.plan.last_changes import LastChangeCollector
from infrahub_sync.plan.models import PlanLineageRecord

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable, Collection, Sequence

    from infrahub_sync.plan.last_changes import LastChange
    from infrahub_sync.plan.models import PlanManifest, PlannedOperation
    from infrahub_sync.plan.peer_resolver import PeerResolver


@runtime_checkable
class PlannedWriteDestination(Protocol):
    """A destination a saved plan can be applied through (FR-013, FR-014, FR-023, AD086).

    A destination that is not one of these is refused in the pre-write gate and named.
    The operator can review a diff or choose a destination with planned-write support.
    See the module docstring for what that refusal does and does not verify.
    """

    def new_peer_resolver(self) -> PeerResolver:
        """Build the peer resolver for one apply (FR-014).

        One resolver per apply, created at its start and discarded with it. The factory
        lives on the destination because only the destination knows what the resolver needs
        to query it with.
        """

    def apply_planned_operation(self, *, operation: PlannedOperation, peers: PeerResolver) -> str:
        """Execute one planned operation, returning the destination node id (FR-013)."""


@dataclass(frozen=True)
class WriteGroupLimits:
    """How an apply groups its writes (spec 039, data-model.md).

    `batch_size` is the number of operations in one group, and `concurrency` the number of
    groups in flight; each is at least 1. With both at 1, each group holds one operation and one
    group is in flight.
    """

    batch_size: int
    concurrency: int

    def __post_init__(self) -> None:
        """Refuse a limit below 1, or a value that is not an integer."""
        for name in ("batch_size", "concurrency"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                msg = f"WriteGroupLimits: {name} must be an integer of at least 1."
                raise ValueError(msg)


@dataclass(frozen=True)
class PreparedWrite:  # pylint: disable=too-many-instance-attributes
    """What `prepare_planned_write` returns for one operation, on the dispatching thread (spec 039).

    `position` is the operation's position in the plan's stored order and `operation` the
    operation, unchanged. `mutation` is `<Kind>Create` or `<Kind>Update`; `input_data` the SDK's
    rendered input and variables; `query` the selection of the answer (`ok`, `object { id }`).
    `deltas` are the ADR 0074 relationship deltas sent after the `Update`, or empty. `alone`
    marks an operation sent in a request of its own (file objects, pool edges, 10 or more peers
    to resolve). `known_id` is the recorded id of an update, or the id the resume check found; a
    create with a `known_id` is prepared as an update. `transient_resend` marks a write that the
    destination may send again, alone, after a transient database error proves it wrote nothing
    (the product owner's decision of 2026-12-15).
    """

    position: int
    operation: PlannedOperation
    mutation: str
    input_data: Mapping[str, Any]
    query: Mapping[str, Any]
    deltas: tuple[Any, ...] = ()
    alone: bool = False
    known_id: str | None = None
    transient_resend: bool = False


@dataclass(frozen=True)
class Refusal:
    """Infrahub's refusal of one write of a group (spec 039, data-model.md).

    `message` is Infrahub's message for the alias, never the request's variables. `wrote` is
    `False` only when it is proven that the write wrote nothing (research R1), and `None`
    otherwise; `True` is never set. `sent` is `False` for a write that the destination did not
    send, or did not send again after a shed HTTP 429, because the apply stopped: Infrahub did
    not refuse it, and it wrote nothing, so `wrote` is then `False`.
    """

    message: str
    wrote: bool | None
    sent: bool = True

    def __post_init__(self) -> None:
        """Refuse `wrote = True`, and a write not sent whose `wrote` is not `False`."""
        if self.wrote is not None and self.wrote is not False:
            msg = f"Refusal: wrote must be False or None, not {self.wrote!r}."
            raise ValueError(msg)
        if not self.sent and self.wrote is not False:
            msg = f"Refusal: a write not sent (sent=False) wrote nothing, so wrote must be False, not {self.wrote!r}."
            raise ValueError(msg)


@dataclass(frozen=True)
class GroupOutcome:
    """What `send_planned_group` returns, one entry for each prepared write of the group (spec 039).

    Each mapping is keyed by the write's plan position. `confirmed` holds the node id Infrahub
    answered for each confirmed write, deltas included, also when another alias of the group
    was refused. `refused` holds Infrahub's refusal of each alias an error's `path[0]` names, and
    also these writes:

    - each write not sent because the apply stopped before its request (`sent` is false);
    - each write of a group whose shed HTTP 429 answers used up the resends, or whose apply
      stopped during the wait before a resend;
    - each write of a group that Infrahub answered HTTP 401 or 403 with its own error envelope,
      before it ran the query;
    - a confirmed `Update` whose ADR 0074 delta then failed, which takes back its confirmation.

    `unconfirmed` holds each write whose outcome is not known, with the reason. A position is in
    at most one of the three.

    `errors` holds, for a refused or unconfirmed position, the exception the one-at-a-time write
    would have raised for it (Infrahub's `GraphQLError`, `StaleDestinationIdError`, the transport
    error of the request). The engine reads it only to describe the failure and to chain it as the
    cause, as the one-at-a-time loop does; it is not part of the outcome's equality.

    `resends` counts the writes the destination sent again, alone, after a transient database
    error (the product owner's decision of 2026-12-15); 0 when it sent none.
    """

    confirmed: Mapping[int, str] = dataclass_field(default_factory=dict)
    refused: Mapping[int, Refusal] = dataclass_field(default_factory=dict)
    unconfirmed: Mapping[int, str] = dataclass_field(default_factory=dict)
    errors: Mapping[int, BaseException] = dataclass_field(default_factory=dict, compare=False, repr=False)
    resends: int = 0

    def __post_init__(self) -> None:
        """Refuse a position named by more than one of the three mappings."""
        confirmed, refused, unconfirmed = set(self.confirmed), set(self.refused), set(self.unconfirmed)
        repeated = sorted((confirmed & refused) | (confirmed & unconfirmed) | (refused & unconfirmed))
        if repeated:
            msg = f"GroupOutcome: positions {repeated} are in more than one of confirmed, refused and unconfirmed."
            raise ValueError(msg)


ExistingNodeState = Literal["none", "one", "not_imported", "several", "unfilterable"]


@dataclass(frozen=True)
class ExistingNode:
    """What `existing_create_ids` returns for each create of a resume (spec 039, research R10).

    - `ExistingNode.none`: no node holds the key; the engine sends `<Kind>Create`.
    - `ExistingNode.one(id)`: one node holds the key, and its key values hold the run's source;
      the create is prepared as an update with that id.
    - `ExistingNode.not_imported(id)`: one node holds the key, and its key values hold another
      source or none; the engine refuses with `CreateNodeExistsError`.
    - `ExistingNode.several(count)`: several nodes hold the key; `CreateKeyAmbiguousError`.
    - `ExistingNode.unfilterable`: the key cannot be expressed as a filter, or a component has no
      value; `CreateKeyUnfilterableError`.

    `none` and `unfilterable` are values; `one`, `not_imported` and `several` are called.

    Two optional fields describe a refusal, so the engine's error names what the check read:
    `key`, the key the check filtered on (each component's value, a relationship by its peer's
    identity), and `component`, the component of an unfilterable key
    (`ExistingNode.unfilterable_on`). Neither is part of the value's equality.
    """

    state: ExistingNodeState
    node_id: str | None = None
    count: int | None = None
    key: Mapping[str, Any] | None = dataclass_field(default=None, compare=False)
    component: str | None = dataclass_field(default=None, compare=False)

    none: ClassVar[ExistingNode]
    unfilterable: ClassVar[ExistingNode]

    def __post_init__(self) -> None:
        """Refuse a node id or a count that does not match the state."""
        needs_id = self.state in ("one", "not_imported")
        valid = (
            (needs_id and bool(self.node_id) and self.count is None)
            or (self.state == "several" and self.node_id is None and isinstance(self.count, int) and self.count >= 2)
            or (self.state in ("none", "unfilterable") and self.node_id is None and self.count is None)
        ) and (self.component is None or self.state == "unfilterable")
        if not valid:
            msg = (
                f"ExistingNode: state {self.state!r} does not match node_id {self.node_id!r} and count {self.count!r}."
            )
            raise ValueError(msg)

    @classmethod
    def one(cls, node_id: str, *, key: Mapping[str, Any] | None = None) -> ExistingNode:
        """One node holds the key, and this import wrote it."""
        return cls(state="one", node_id=node_id, key=key)

    @classmethod
    def not_imported(cls, node_id: str, *, key: Mapping[str, Any] | None = None) -> ExistingNode:
        """One node holds the key, and this import did not write it."""
        return cls(state="not_imported", node_id=node_id, key=key)

    @classmethod
    def several(cls, count: int, *, key: Mapping[str, Any] | None = None) -> ExistingNode:
        """Several nodes hold the key."""
        return cls(state="several", count=count, key=key)

    @classmethod
    def unfilterable_on(cls, component: str) -> ExistingNode:
        """The key cannot be read, because of `component`: it has no value, or cannot be a filter."""
        return cls(state="unfilterable", component=component)


ExistingNode.none = ExistingNode(state="none")
ExistingNode.unfilterable = ExistingNode(state="unfilterable")


@runtime_checkable
class GroupedWriteDestination(Protocol):
    """A destination that writes a saved plan's operations in groups (spec 039, contracts/grouped-write-surface.md).

    Optional: `PlannedWriteDestination` is unchanged, and the engine applies in groups only
    through a destination that is one of these. The `isinstance` check is presence-only, like
    `PlannedWriteDestination`'s.
    """

    def write_group_limits(self) -> WriteGroupLimits:
        """The batch size and the number of groups in flight."""

    def prepare_planned_write(
        self, *, operation: PlannedOperation, position: int, peers: PeerResolver, existing_id: str | None
    ) -> PreparedWrite:
        """Check and render one operation, on the dispatching thread; send no mutation.

        Performs every check `apply_planned_operation` performs before a write and raises the
        same errors, each proven not written, and resolves the operation's peers. An update
        that reads its current peers (ADR 0074) sends that read. `existing_id` is `None` in a
        first apply; in a resume it is the id `existing_create_ids` found for a create whose
        node this import wrote, and the create is then prepared as an update with that id.
        """

    def send_planned_group(self, writes: Sequence[PreparedWrite], stop: threading.Event) -> GroupOutcome:
        """Send one request with one aliased mutation per write, then the deltas of each confirmed `Update`.

        May run on a worker thread. Reads `stop` before every request it sends and sends
        nothing once it is set. Waits before a resend with `stop.wait(delay)` and sends the resend
        only when that wait returns false: the engine's signal proves the write lock again at the
        end of the wait, and returns true when it is lost. Touches no resolver, progress observer
        or write lock itself. Returns an outcome for every write it received; raises only for a
        defect.
        """

    def existing_create_ids(
        self, operations: Sequence[PlannedOperation], peers: PeerResolver
    ) -> Mapping[str, ExistingNode]:
        """For each create operation id of a resume, whether a node already holds its key (research R10)."""


@runtime_checkable
class PeerReadingDestination(Protocol):
    """A grouped-write destination that resolves the peers of several operations at once (spec 039, research R15).

    Optional: the engine calls it only on a destination that is one of these, and a destination
    without it resolves each peer in `prepare_planned_write`, as before. The `isinstance` check is
    presence-only.
    """

    def read_planned_peers(
        self,
        operations: Sequence[PlannedOperation],
        peers: PeerResolver,
        *,
        unanswered: Callable[[str, Mapping[str, Any]], bool],
    ) -> int:
        """Fill the resolver with the peers of the leading `operations`, before the first is prepared.

        Runs on the dispatching thread and sends no mutation. Leaves out each peer for which
        `unanswered(peer_kind, identity)` is true: an operation of the plan whose answer has not
        come writes it. Memoizes only peers it matched to exactly one node, so a peer it does not
        settle is resolved by `prepare_planned_write` with the same errors as before. Returns how
        many of the leading operations it covered; the engine asks again from the first one not
        covered.
        """


@runtime_checkable
class LineageResolvingDestination(Protocol):
    """A destination that resolves the lineage it writes, before a plan reads and before an apply writes.

    Only the Infrahub destination is one; every other destination records no lineage. Like
    `PlannedWriteDestination`, the `isinstance` check is presence-only, so each value read
    through it is still checked before use. The protocol declares `resolve_lineage` alone:
    that call is what enforces the import-account comparison and the named-node checks
    (FR-012), so it must not depend on any other member being present. Keeping the lineage
    record for the manifest (`LineageRecordingDestination`) and reading last-change metadata
    (`MetadataReadingDestination`) are separate capabilities.
    """

    def resolve_lineage(self, *, saved_plan: PlanManifest | None = None) -> object:
        """Resolve and keep the lineage this run writes; raise to stop the run.

        An apply passes the saved plan's manifest, so the destination can compare the
        lineage the plan recorded with the lineage it resolves now. A plan passes none.
        """


@runtime_checkable
class LineageRecordingDestination(Protocol):
    """A destination that keeps the lineage a plan records in its manifest.

    Only the Infrahub destination is one. The `isinstance` check is presence-only, like
    `LineageResolvingDestination`'s, so the value is still checked before use.
    """

    @property
    def lineage_record(self) -> PlanLineageRecord | None:
        """The lineage a plan records in its manifest, or `None` before `resolve_lineage` runs."""


@runtime_checkable
class MetadataReadingDestination(Protocol):
    """A destination that reads who last changed each value, for the plan's last-change file (FR-007).

    Only the Infrahub destination is one; every other destination records no last changes.
    The `isinstance` check is presence-only, like `LineageResolvingDestination`'s.
    """

    @property
    def last_changes(self) -> Mapping[tuple[str, str], LastChange]:
        """Who last changed each value this plan read, keyed by (destination node id, field name)."""

    @property
    def metadata_read(self) -> bool:
        """Whether this plan's reads asked for `updated_by` and `updated_at`."""

    def resolve_metadata_read(self) -> None:
        """Decide, before either side of a plan is loaded, whether the destination's reads ask for metadata."""


@runtime_checkable
class LastChangeReadingDestination(Protocol):
    """A destination that reads the last changes of a plan's updates after the comparison (spec 007 FR-007).

    Its full read then needs no metadata. The `isinstance` check is presence-only.
    """

    def read_last_changes(
        self,
        operations: Sequence[PlannedOperation],
        changed: Mapping[str, Collection[str]] | None = None,
    ) -> None:
        """Read who last changed each field the updates of `operations` change, into `last_changes`.

        `changed` maps an update's operation id to the fields the comparison found different.
        """


def read_destination_last_changes(
    destination: object, operations: Sequence[PlannedOperation], collector: LastChangeCollector | None
) -> None:
    """Have the destination read the last changes of the plan's updates, when it reads them after the comparison.

    The destination reads only the fields the collector records for each update, not every
    field of the update's payload. Nothing is read when the plan records no last changes or
    the destination did not ask for them.
    """
    if collector is None or not collector.metadata_read or not isinstance(destination, LastChangeReadingDestination):
        return
    destination.read_last_changes(operations, collector.fields_by_operation())


@runtime_checkable
class BuiltinNodeReadingDestination(Protocol):
    """A destination that knows which of the nodes it read Infrahub created itself (spec 019 FR-001).

    Only the Infrahub destination is one. The set comes from a mark Infrahub sets on the node
    (research R2), never from a name or a list, and holds only nodes the destination read for
    this plan. A destination without the protocol has no such set, and every unmatched node
    becomes a delete, as before. The `isinstance` check is presence-only, like
    `MetadataReadingDestination`'s, so the value is checked before use.
    """

    @property
    def builtin_node_ids(self) -> frozenset[str]:
        """The destination node ids, among the nodes this plan read, that Infrahub created itself."""


def resolve_destination_lineage(destination: object, *, saved_plan: PlanManifest | None = None) -> None:
    """Resolve the destination's lineage when the destination writes lineage; otherwise do nothing.

    The engine calls this before either side of a plan is loaded and before the first write
    of an apply, so a lineage refusal stops the run before the source system is read and
    before anything is written. An apply passes `saved_plan`; a plan does not.
    """
    if not isinstance(destination, LineageResolvingDestination):
        return
    destination.resolve_lineage(saved_plan=saved_plan)


def resolve_destination_metadata_read(destination: object) -> None:
    """Let the destination decide whether its reads ask for metadata; otherwise do nothing.

    The order of this call is stated at `Potenda.load_both_sides`.
    """
    if not isinstance(destination, MetadataReadingDestination):
        return
    destination.resolve_metadata_read()


def destination_lineage_record(destination: object) -> PlanLineageRecord | None:
    """The lineage the destination resolved for this plan, for the manifest's `lineage` field.

    `None` when the destination records no lineage, so the plan is written without the field.
    """
    if not isinstance(destination, LineageRecordingDestination):
        return None
    record = destination.lineage_record
    return record if isinstance(record, PlanLineageRecord) else None


def destination_last_changes(destination: object, *, outside_sync: bool = False) -> LastChangeCollector | None:
    """A collector over the last changes the destination read for this plan (FR-007).

    A destination that keeps no last changes reads none. For a destination outside Sync
    (`outside_sync`, spec 036), the collector still records one entry for each field each update
    proposes to change, with no author and no time and `metadata_read` false: review learns the
    changed fields of an update from that file (live run of T031). Otherwise `None`, so the plan
    is written without `plan/last_changes.jsonl` and without the manifest's `last_changes` field,
    as before.
    """
    if not isinstance(destination, MetadataReadingDestination):
        return LastChangeCollector({}, metadata_read=False) if outside_sync else None
    changes = destination.last_changes
    if not isinstance(changes, Mapping):
        return None
    return LastChangeCollector(changes, metadata_read=destination.metadata_read is True)


def destination_builtin_node_ids(destination: object) -> frozenset[str]:
    """The ids of the destination nodes that Infrahub created itself, or an empty set (spec 019 FR-001).

    Empty when the destination does not implement `BuiltinNodeReadingDestination`, or when the
    value it returns is not a `set` or `frozenset`, so `derive_deletes` keeps every delete.
    From a set, only the string members are kept; any other member is dropped.
    """
    if not isinstance(destination, BuiltinNodeReadingDestination):
        return frozenset()
    ids = destination.builtin_node_ids
    if not isinstance(ids, (set, frozenset)):
        return frozenset()
    return frozenset(node_id for node_id in ids if isinstance(node_id, str))
