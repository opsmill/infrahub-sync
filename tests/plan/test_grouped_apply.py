"""The grouped apply of a saved plan, with a destination double (spec 039, T009, T014, T017).

The double prepares and answers each write without a server: `prepare_planned_write` resolves
every peer through a resolver that knows only the nodes remembered so far, so an operation
prepared before its peer's group was answered fails, and `send_planned_group` confirms each write
with an id unless the case holds its group back with a gate. A gate is a `threading.Event` with a
timeout, so a case never waits forever; a correct engine reaches the timeout only in the cases
that prove it waited.
"""

from __future__ import annotations

import asyncio
import gc
import logging
import threading
import weakref
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.plan.errors import (
    CreateKeyAmbiguousError,
    CreateKeyUnfilterableError,
    CreateNodeExistsError,
    OperationApplyFailedError,
    PeerNotFoundError,
    StaleDestinationIdError,
    WriteRequestShedError,
)
from infrahub_sync.plan.identity import canonical_identity, operation_id
from infrahub_sync.plan.models import ApplyRecord, FailedOperation, PlannedOperation, RelationshipReference
from infrahub_sync.plan.write_surface import (
    ExistingNode,
    GroupedWriteDestination,
    GroupOutcome,
    PreparedWrite,
    Refusal,
    WriteGroupLimits,
)
from infrahub_sync.potenda import (
    OPERATIONAL_APPLY_FAILURES,
    Potenda,
    _grouped_failure_text,  # noqa: PLC2701  # the failure text under test
)
from infrahub_sync.potenda.apply_progress import ApplyProgressLostError
from infrahub_sync.potenda.grouped_apply import ApplyHooks, apply_in_groups
from tests.adapters.test_infrahub_grouped_writes import (
    MutationTransport,
    _alone_refused,  # the answer of a transient database error
    _shed,  # the answer of a shed HTTP 429
    adapter_with,
    site_create,
)
from tests.plan.artifact_fixtures import CONFIG_VERSION, operation_record, write_artifact
from tests.plan.ownership_fixtures import granted_ownership

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

RUN_ID = "20261215T0900-4c1ab390"
LOCATION = "LocationSite"
DEVICE = "DcimDevice"
GENERIC = "LocationGeneric"
# Long enough for a worker thread to start on a loaded machine; reached only when the engine waits.
GATE_TIMEOUT = 1.0


def _key(kind: str, identity: Mapping[str, Any]) -> tuple[str, bytes]:
    return (kind, canonical_json_bytes(canonical_identity(identity)))


class _Resolver:
    """Resolves only the peers remembered so far, or known before the apply."""

    def __init__(self, known: Mapping[tuple[str, bytes], str] | None = None) -> None:
        self.memo: dict[tuple[str, bytes], str] = dict(known or {})
        self.threads: set[int] = set()

    def remember(self, kind: str, identity: Mapping[str, Any], node_id: str) -> None:
        self.threads.add(threading.get_ident())
        self.memo[_key(kind, identity)] = node_id
        # A peer of a generic kind is found by its identity in any kind.
        self.memo[_key(GENERIC, identity)] = node_id

    def resolve(self, *, peer_kind: str, identity: Mapping[str, Any], referring_operation_id: str) -> str:
        found = self.memo.get(_key(peer_kind, identity))
        if found is None:
            msg = f"Operation {referring_operation_id!r}: no {peer_kind} matches {dict(identity)!r}."
            raise PeerNotFoundError(msg, peer_kind=peer_kind)
        return found


class _Destination:  # pylint: disable=too-many-instance-attributes  # one record per observed fact
    """A grouped-write destination double that records what it prepared and sent, and when."""

    def __init__(  # noqa: PLR0913  # one keyword per behaviour a case varies
        self,
        *,
        batch_size: int = 20,
        concurrency: int = 5,
        alone: Sequence[int] = (),
        hold: Mapping[int, threading.Event] | None = None,
        on_send: Callable[[_Destination, tuple[int, ...]], None] | None = None,
        raise_at: Mapping[int, BaseException] | None = None,
        prepare_waits: Mapping[int, threading.Event] | None = None,
        on_answer: Callable[[tuple[int, ...]], None] | None = None,
        refuse: Mapping[int, Exception] | None = None,
        on_prepare: Callable[[int], None] | None = None,
        answer: Callable[[tuple[int, ...], threading.Event], GroupOutcome | None] | None = None,
        existing: Mapping[str, ExistingNode] | None = None,
    ) -> None:
        self.limits = WriteGroupLimits(batch_size=batch_size, concurrency=concurrency)
        self.alone = frozenset(alone)
        # A group whose first position is a key here waits for the event before it answers.
        self.hold = dict(hold or {})
        self.on_send = on_send
        # The preparation of the operation at a position raises the exception given for it.
        self.raise_at = dict(raise_at or {})
        # The preparation of the operation at a position waits for the event given for it.
        self.prepare_waits = dict(prepare_waits or {})
        self.on_answer = on_answer
        # The write at a position is refused by the destination, with the error given for it.
        self.refuse = dict(refuse or {})
        self.on_prepare = on_prepare
        # Answers a group in place of the default answer, with the stop signal the engine passed;
        # `None` keeps the default answer.
        self.answer = answer
        # Whether the stop signal was set when each group answered, by its positions.
        self.stop_at_answer: dict[tuple[int, ...], bool] = {}
        self.lock = threading.Lock()
        self.groups: list[tuple[int, ...]] = []
        self.answered: set[int] = set()
        self.answer_order: list[tuple[int, ...]] = []
        self.active = 0
        self.max_active = 0
        self.prepare_threads: set[int] = set()
        self.violations: list[str] = []
        # The resume's existence check: what it answers for each create's operation id (no node
        # when absent), each read's operation ids, and the `existing_id` each preparation received.
        self.existing = dict(existing or {})
        self.existence_reads: list[tuple[str, ...]] = []
        self.prepared_existing: dict[int, str | None] = {}

    def new_peer_resolver(self) -> _Resolver:  # noqa: PLR6301
        return _Resolver()

    def apply_planned_operation(self, *, operation: PlannedOperation, peers: Any) -> str:  # noqa: ANN401, PLR6301
        del peers
        msg = f"The grouped apply must not call apply_planned_operation ({operation.operation_id})."
        raise AssertionError(msg)

    def write_group_limits(self) -> WriteGroupLimits:
        return self.limits

    def prepare_planned_write(
        self, *, operation: PlannedOperation, position: int, peers: _Resolver, existing_id: str | None
    ) -> PreparedWrite:
        self.prepare_threads.add(threading.get_ident())
        self.prepared_existing[position] = existing_id
        if self.on_prepare is not None:
            self.on_prepare(position)
        if position in self.prepare_waits:
            self.prepare_waits[position].wait(GATE_TIMEOUT)
        if position in self.raise_at:
            raise self.raise_at[position]
        for reference in operation.relationships or ():
            for peer in reference.peers:
                peers.resolve(
                    peer_kind=reference.peer_kind, identity=peer, referring_operation_id=operation.operation_id
                )
        return PreparedWrite(
            position=position,
            operation=operation,
            mutation=f"{operation.kind}{'Update' if operation.action == 'update' else 'Create'}",
            input_data={},
            query={},
            alone=position in self.alone,
            known_id=existing_id or operation.destination_id,
        )

    def send_planned_group(self, writes: Sequence[PreparedWrite], stop: threading.Event) -> GroupOutcome:
        positions = tuple(write.position for write in writes)
        with self.lock:
            self.groups.append(positions)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        if self.on_send is not None:
            self.on_send(self, positions)
        gate = self.hold.get(positions[0])
        if gate is not None:
            gate.wait(GATE_TIMEOUT)
        answered = None if self.answer is None else self.answer(positions, stop)
        with self.lock:
            self.active -= 1
            self.answered.update(positions)
            self.answer_order.append(positions)
            self.stop_at_answer[positions] = stop.is_set()
        if self.on_answer is not None:
            self.on_answer(positions)
        if answered is not None:
            return answered
        refused = [position for position in positions if position in self.refuse]
        return GroupOutcome(
            confirmed={position: f"node-{position}" for position in positions if position not in self.refuse},
            refused={position: Refusal(message="Refused by the double.", wrote=None) for position in refused},
            errors={position: self.refuse[position] for position in refused},
        )

    def existing_create_ids(
        self, operations: Sequence[PlannedOperation], peers: _Resolver
    ) -> Mapping[str, ExistingNode]:
        # Each create's peers must be resolvable when it is checked, as the adapter resolves them.
        for operation in operations:
            for reference in operation.relationships or ():
                for peer in reference.peers:
                    peers.resolve(
                        peer_kind=reference.peer_kind, identity=peer, referring_operation_id=operation.operation_id
                    )
        self.existence_reads.append(tuple(operation.operation_id for operation in operations))
        return {
            operation.operation_id: self.existing.get(operation.operation_id, ExistingNode.none)
            for operation in operations
        }


class _LockLostError(RuntimeError):
    """The failure the write-lock double raises when its hold is gone."""


class _Ownership:
    """A write-lock double that counts its proofs and the threads they ran on; it can lose its hold."""

    def __init__(self, *, lose_at: int | None = None) -> None:
        self.proofs = 0
        self.threads: set[int] = set()
        self.lose_at = lose_at

    def before_operation(self) -> None:
        self.proofs += 1
        self.threads.add(threading.get_ident())
        if self.lose_at is not None and self.proofs >= self.lose_at:
            raise _LockLostError

    def after_final_operation(self) -> None:
        self.threads.add(threading.get_ident())


class _Progress:
    """A progress observer double that records its calls, and checks that no commit runs ahead."""

    def __init__(
        self,
        destination: _Destination,
        *,
        stop_at: int | None = None,
        on_should_stop: Callable[[int], None] | None = None,
    ) -> None:
        self.destination = destination
        self.stop_at = stop_at
        self.on_should_stop = on_should_stop
        self.calls: list[tuple[str, int]] = []
        self.should_stop_calls = 0
        self.threads: set[int] = set()

    def committed(self, index: int, operation: PlannedOperation) -> None:
        del operation
        self.threads.add(threading.get_ident())
        if index not in self.destination.answered:
            self.destination.violations.append(f"committed {index} before its answer")
        self.calls.append(("committed", index))

    def kind_finished(self, index: int) -> None:
        self.threads.add(threading.get_ident())
        self.calls.append(("kind_finished", index))

    def stopped(self, index: int) -> None:
        self.calls.append(("stopped", index))

    def should_stop(self) -> bool:
        self.threads.add(threading.get_ident())
        self.should_stop_calls += 1
        if self.on_should_stop is not None:
            self.on_should_stop(self.should_stop_calls)
        return self.stop_at is not None and self.should_stop_calls >= self.stop_at


def _operation(
    name: str,
    *,
    kind: str = LOCATION,
    tier: int = 0,
    action: str = "create",
    parent: tuple[str, str] | None = None,
) -> PlannedOperation:
    """One operation; `parent` is the (peer kind, name) of a cardinality-one reference."""
    identity = {"name": name}
    relationships = None
    if parent is not None:
        peer_kind, peer_name = parent
        relationships = [
            RelationshipReference(field="parent", peer_kind=peer_kind, cardinality="one", peers=[{"name": peer_name}])
        ]
    return PlannedOperation(
        operation_id=operation_id(action, kind, identity),
        action=action,  # ty: ignore[invalid-argument-type]
        kind=kind,
        identity=identity,
        tier=tier,
        payload=None if action == "delete" else dict(identity),
        relationships=relationships,
        destination_id="18d52a8a-7e7d-9bf5-3967-c51149d169da" if action == "update" else None,
    )


def _creates(count: int, *, kind: str = LOCATION, tier: int = 0) -> list[PlannedOperation]:
    return [_operation(f"{kind}-{index}", kind=kind, tier=tier) for index in range(count)]


def _report(progress: _Progress | None, call: Callable[[Any], object]) -> bool:
    return False if progress is None else bool(call(progress))


def _describe(exc: Exception | None, record: ApplyRecord) -> tuple[str, str, str | None]:
    del exc, record
    return "a refusal", "it wrote nothing", None


def _hooks(progress: _Progress | None) -> ApplyHooks:
    return ApplyHooks(
        operational=OPERATIONAL_APPLY_FAILURES,
        report=partial(_report, progress),
        summarize=lambda exc: type(exc).__name__,
        describe=_describe,
    )


def _apply(  # noqa: PLR0913  # one keyword per input a case varies
    destination: _Destination,
    operations: Sequence[PlannedOperation],
    *,
    progress: _Progress | None = None,
    ownership: _Ownership | None = None,
    peers: _Resolver | None = None,
    first: int = 0,
    written_before: int = 0,
    resume: bool = False,
) -> ApplyRecord:
    return apply_in_groups(
        destination=destination,  # ty: ignore[invalid-argument-type]
        operations=operations,
        first=first,
        peers=peers or _Resolver(),
        ownership=ownership or _Ownership(),
        run_id=RUN_ID,
        written_before=written_before,
        hooks=_hooks(progress),
        resume=resume,
    )


def test_the_destination_double_is_a_grouped_write_destination() -> None:
    assert isinstance(_Destination(), GroupedWriteDestination)


def test_a_group_closes_at_the_batch_size() -> None:
    destination = _Destination(batch_size=2, concurrency=1)

    record = _apply(destination, _creates(5))

    assert destination.groups == [(0, 1), (2, 3), (4,)]
    assert len(record.applied_operations) == 5
    assert record.last_sent_position == 4


def test_a_group_closes_at_a_change_of_tier_and_the_next_tier_waits_for_every_group() -> None:
    held = threading.Event()

    def next_tier_sent(double: _Destination, positions: tuple[int, ...]) -> None:
        if positions[0] >= 3 and not {0, 1, 2} <= double.answered:
            double.violations.append("the next tier was sent before the first tier was answered")
            held.set()

    # Three creates for two requests: the group size is 2, so the change of tier closes the group of 1.
    operations = [*_creates(3, tier=0), *_creates(2, kind=DEVICE, tier=1)]
    destination = _Destination(batch_size=10, concurrency=2, hold={0: held}, on_send=next_tier_sent)

    _apply(destination, operations)

    assert sorted(destination.groups) == [(0, 1), (2,), (3,), (4,)]
    assert destination.violations == []


@pytest.mark.parametrize(
    ("writes", "sizes"),
    [
        pytest.param(1, [1], id="one-write"),
        pytest.param(3, [1, 1, 1], id="fewer-writes-than-requests"),
        pytest.param(12, [3, 3, 3, 3], id="share-rounded-up"),
        pytest.param(25, [5, 5, 5, 5, 5], id="an-equal-share-for-each-request"),
        pytest.param(50, [10, 10, 10, 10, 10], id="exactly-fills-every-request"),
        pytest.param(51, [10, 10, 10, 10, 10, 1], id="a-larger-tier-keeps-full-groups"),
    ],
)
def test_a_small_tier_is_shared_between_the_requests(writes: int, sizes: list[int]) -> None:
    destination = _Destination(batch_size=10, concurrency=5)

    record = _apply(destination, _creates(writes))

    assert [len(group) for group in sorted(destination.groups)] == sizes
    assert len(record.applied_operations) == writes


def test_the_groups_of_a_small_tier_are_in_flight_at_the_same_time() -> None:
    every_group_sent = threading.Event()

    def sent(double: _Destination, _positions: tuple[int, ...]) -> None:
        if len(double.groups) == 5:
            every_group_sent.set()

    # Each group answers only once the five groups are sent, or after the gate's timeout.
    gates = dict.fromkeys((0, 2, 4, 6, 8), every_group_sent)
    destination = _Destination(batch_size=20, concurrency=5, hold=gates, on_send=sent)

    _apply(destination, _creates(10))

    assert destination.max_active == 5


def test_each_tier_has_its_own_group_size_and_a_delete_does_not_count() -> None:
    operations = [
        *_creates(20, tier=0),
        *[_operation(f"gone-{index}", tier=1, action="delete") for index in range(8)],
        *_creates(4, kind=DEVICE, tier=1),
    ]
    destination = _Destination(batch_size=5, concurrency=2)

    _apply(destination, operations)

    assert [len(group) for group in sorted(destination.groups)] == [5, 5, 5, 5, 2, 2]


def test_an_apply_from_a_later_position_shares_only_the_writes_left() -> None:
    destination = _Destination(batch_size=10, concurrency=2)

    _apply(destination, _creates(30), first=24, written_before=24)

    assert sorted(destination.groups) == [(24, 25, 26), (27, 28, 29)]


def test_a_resume_keeps_full_groups_in_a_small_tier() -> None:
    destination = _Destination(batch_size=10, concurrency=5)

    _apply(destination, _creates(8), resume=True)

    assert destination.groups == [tuple(range(8))]


def test_a_group_closes_before_an_operation_sent_alone() -> None:
    destination = _Destination(batch_size=10, concurrency=1, alone=[2])

    _apply(destination, _creates(4))

    assert destination.groups == [(0, 1), (2,), (3,)]


def test_a_group_closes_before_an_operation_whose_parent_of_the_same_kind_the_open_group_writes() -> None:
    operations = [
        _operation("site-a"),
        _operation("parent"),
        _operation("child", parent=(LOCATION, "parent")),
        _operation("site-b"),
    ]
    destination = _Destination(batch_size=10, concurrency=1)

    record = _apply(destination, operations)

    # The child is prepared only after the parent's group was answered and remembered.
    assert destination.groups == [(0, 1), (2, 3)]
    assert record.failed_operation is None


def test_a_group_closes_before_an_operation_whose_peer_a_group_in_flight_writes() -> None:
    operations = [_operation("parent"), _operation("child", parent=(LOCATION, "parent"))]
    child_prepared = threading.Event()
    # The parent's group answers only once the child is prepared, or after the gate's timeout.
    destination = _Destination(
        batch_size=1,
        concurrency=5,
        hold={0: child_prepared},
        on_prepare=lambda position: child_prepared.set() if position == 1 else None,
    )

    record = _apply(destination, operations)

    assert destination.groups == [(0,), (1,)]
    assert len(record.applied_operations) == 2


def test_a_reference_to_a_generic_peer_kind_closes_the_group_on_the_identity_alone() -> None:
    operations = [_operation("parent"), _operation("child", kind=DEVICE, parent=(GENERIC, "parent"))]
    destination = _Destination(batch_size=10, concurrency=5)

    record = _apply(destination, operations)

    assert destination.groups == [(0,), (1,)]
    assert len(record.applied_operations) == 2


def test_a_child_before_its_parent_in_the_stored_order_stops_with_peer_not_found_as_before() -> None:
    operations = [_operation("child", parent=(LOCATION, "parent")), _operation("parent")]
    destination = _Destination(batch_size=10, concurrency=5)

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(destination, operations)

    assert isinstance(raised.value.__cause__, PeerNotFoundError)
    record = raised.value.apply_record
    assert record.failed_operation == operations[0].operation_id
    assert record.failed_operation_wrote is False
    assert record.applied_operations == ()
    assert record.last_sent_position is None
    assert destination.groups == []


def test_a_file_object_refusal_of_the_preparation_propagates_unchanged_with_the_record() -> None:
    """Research R5: the `ValueError` that `save` raised for a kind with file objects is still a defect."""
    operations = _creates(3)
    refusal = ValueError("Cannot create LocationSite without file content.")
    second_group_sent = threading.Event()
    destination = _Destination(
        batch_size=1,
        concurrency=1,
        raise_at={2: refusal},
        # The refusal comes once the group of position 1 is running, so that group is not cancelled.
        prepare_waits={2: second_group_sent},
        on_send=lambda _double, positions: second_group_sent.set() if positions == (1,) else None,
    )

    with pytest.raises(ValueError, match="without file content") as raised:
        _apply(destination, operations)

    assert raised.value is refusal
    record = raised.value.apply_record  # ty: ignore[unresolved-attribute]
    assert destination.groups == [(0,), (1,)]
    assert record.applied_operations == (operations[0].operation_id, operations[1].operation_id)
    assert record.last_sent_position == 1
    assert record.failed_operation == operations[2].operation_id
    assert record.failed_operation_wrote is None


def test_a_refused_write_stops_the_apply_with_the_error_of_its_answer_as_the_cause() -> None:
    """The exception the group's answer gives for a refused write describes the failure and is its cause."""
    error = GraphQLError(errors=[{"message": "Refused by the double.", "path": ["m0"]}])
    described: list[Exception | None] = []

    def describe(exc: Exception | None, record: ApplyRecord) -> tuple[str, str, str | None]:
        del record
        described.append(exc)
        return "a refusal", "it may have written", None

    operations = _creates(3)
    destination = _Destination(batch_size=1, concurrency=1, refuse={1: error})
    hooks = ApplyHooks(
        operational=OPERATIONAL_APPLY_FAILURES,
        report=partial(_report, None),
        summarize=lambda exc: type(exc).__name__,
        describe=describe,
    )

    with pytest.raises(OperationApplyFailedError) as raised:
        apply_in_groups(
            destination=destination,  # ty: ignore[invalid-argument-type]
            operations=operations,
            first=0,
            peers=_Resolver(),
            ownership=_Ownership(),
            run_id=RUN_ID,
            written_before=0,
            hooks=hooks,
        )

    assert raised.value.__cause__ is error
    assert described == [error]
    record = raised.value.apply_record
    assert record.failed_operation == operations[1].operation_id
    assert record.failed_operations[0].message == "Refused by the double."
    assert record.applied_operations == (operations[0].operation_id,)
    assert destination.groups == [(0,), (1,)]


def test_should_stop_before_the_second_group_stops_with_the_record_and_sends_nothing_more() -> None:
    operations = _creates(3)
    destination = _Destination(batch_size=1, concurrency=1)
    progress = _Progress(destination, stop_at=2)

    with pytest.raises(ApplyProgressLostError) as raised:
        _apply(destination, operations, progress=progress)

    record = raised.value.apply_record
    assert destination.groups == [(0,)]
    assert record.applied_operations == (operations[0].operation_id,)
    assert record.last_sent_position == 0
    assert record.failed_operation is None
    assert progress.calls == [("committed", 0), ("stopped", 1)]


def test_a_lost_write_lock_before_the_second_group_is_raised_unchanged_with_the_record() -> None:
    operations = _creates(3)
    destination = _Destination(batch_size=1, concurrency=1)
    progress = _Progress(destination)

    with pytest.raises(_LockLostError) as raised:
        _apply(destination, operations, progress=progress, ownership=_Ownership(lose_at=2))

    record = raised.value.apply_record  # ty: ignore[unresolved-attribute]
    assert destination.groups == [(0,)]
    assert record.applied_operations == (operations[0].operation_id,)
    assert record.failed_operation is None
    assert progress.calls[-1] == ("stopped", 1)


def test_a_resume_prepares_nothing_before_first_and_counts_the_writes_before_it() -> None:
    operations = _creates(4)
    destination = _Destination(batch_size=2, concurrency=1)
    progress = _Progress(destination)

    record = _apply(destination, operations, progress=progress, first=2, written_before=2)

    assert destination.groups == [(2, 3)]
    assert record.applied_operations == (operations[2].operation_id, operations[3].operation_id)
    assert record.operations_written == 4
    assert [call for call in progress.calls if call[0] == "committed"] == [("committed", 2), ("committed", 3)]


def test_a_recorded_delete_is_skipped_and_does_not_close_a_group() -> None:
    operations = [_operation("a"), _operation("b", action="delete"), _operation("c")]
    destination = _Destination(batch_size=2, concurrency=1)

    record = _apply(destination, operations)

    assert destination.groups == [(0, 2)]
    assert record.skipped_delete_operations == (operations[1].operation_id,)
    assert record.applied_operations == (operations[0].operation_id, operations[2].operation_id)


def test_at_most_concurrency_groups_are_in_flight() -> None:
    destination = _Destination(batch_size=1, concurrency=2)

    record = _apply(destination, _creates(12))

    assert destination.max_active <= 2
    assert len(record.applied_operations) == 12


def test_a_slow_first_group_holds_the_distance_between_its_first_operation_and_the_last_one_sent() -> None:
    held = threading.Event()

    def too_far(double: _Destination, positions: tuple[int, ...]) -> None:
        # batch 2 x concurrency 3 = 6: positions 0 to 5 may be out; position 6 only after 0 and 1.
        if positions[-1] >= 6 and not {0, 1} <= double.answered:
            double.violations.append(f"group {positions} sent while the first group was not answered")
            held.set()

    destination = _Destination(batch_size=2, concurrency=3, hold={0: held}, on_send=too_far)

    record = _apply(destination, _creates(10))

    assert destination.violations == []
    assert len(record.applied_operations) == 10


def test_groups_answered_in_reverse_order_report_commits_in_stored_order() -> None:
    second_answered, third_answered = threading.Event(), threading.Event()
    answered = {(1,): second_answered, (2,): third_answered}

    operations = [_operation("a"), _operation("b"), _operation("c", kind=DEVICE)]
    destination = _Destination(
        batch_size=1,
        concurrency=3,
        # The first group answers after the second, and the second after the third.
        hold={0: second_answered, 1: third_answered},
        on_answer=lambda positions: answered[positions].set() if positions in answered else None,
    )
    progress = _Progress(destination)

    _apply(destination, operations, progress=progress)

    assert destination.answer_order == [(2,), (1,), (0,)]
    assert progress.calls == [
        ("committed", 0),
        ("committed", 1),
        ("kind_finished", 1),
        ("committed", 2),
        ("kind_finished", 2),
    ]
    assert destination.violations == []


def test_the_write_lock_and_progress_checks_run_once_per_group_on_the_dispatching_thread() -> None:
    destination = _Destination(batch_size=2, concurrency=2)
    progress = _Progress(destination)
    ownership = _Ownership()
    peers = _Resolver()

    _apply(destination, _creates(5), progress=progress, ownership=ownership, peers=peers)

    dispatching = {threading.get_ident()}
    assert len(destination.groups) == 3
    assert ownership.proofs == 3
    assert progress.should_stop_calls == 3
    assert ownership.threads == dispatching
    assert progress.threads == dispatching
    assert peers.threads == dispatching
    assert destination.prepare_threads == dispatching


def test_limits_one_and_one_send_one_operation_per_group_and_one_group_in_flight() -> None:
    destination = _Destination(batch_size=1, concurrency=1)

    record = _apply(destination, _creates(4))

    assert destination.groups == [(0,), (1,), (2,), (3,)]
    assert destination.max_active == 1
    assert record.last_sent_position == 3


class _CountingTransport(MutationTransport):
    """The client of mutation requests of the Infrahub adapter, counting each request and the requests in flight.

    It records the number of mutations of each request, and every request sent while an earlier
    one has no answer yet. Each answer takes a short time, so a second request in flight would
    overlap it.
    """

    def __init__(self) -> None:
        super().__init__()
        self.lock = threading.Lock()
        self.in_flight = 0
        self.mutation_counts: list[int] = []
        self.sent_before_an_answer = 0

    def _post(self, url: str, payload: dict[str, Any], *args: Any, **kwargs: Any) -> httpx.Response:  # noqa: ANN401
        with self.lock:
            if self.in_flight:
                self.sent_before_an_answer += 1
            self.in_flight += 1
            self.mutation_counts.append(payload["query"].count("Create("))
        try:
            threading.Event().wait(0.02)
            return super()._post(url, payload, *args, **kwargs)
        finally:
            with self.lock:
                self.in_flight -= 1


def _counted_apply(*, batch_size: int, concurrency: int, count: int) -> tuple[_CountingTransport, ApplyRecord]:
    """Apply `count` creates through the Infrahub adapter, whose mutation requests the transport counts."""
    transport = _CountingTransport()
    adapter, _, peers = adapter_with(transport=transport)
    adapter.write_settings = {"write_batch_size": batch_size, "write_concurrency": concurrency}
    operations = [site_create(f"site-{index}") for index in range(count)]
    record = apply_in_groups(
        destination=adapter,
        operations=operations,
        first=0,
        peers=peers,
        ownership=_Ownership(),
        run_id=RUN_ID,
        written_before=0,
        hooks=_hooks(None),
        resume=False,
    )
    return transport, record


@pytest.mark.parametrize(
    ("first_answer", "request_count"),
    [(_shed("0"), 1), (_alone_refused(), 1)],
    ids=["shed-http-429", "transient-database-error"],
)
def test_a_write_lock_lost_before_a_delayed_resend_sends_nothing_more_and_is_raised(
    first_answer: Any,  # noqa: ANN401
    request_count: int,
) -> None:
    """The lock is proven again after each wait before a resend; on loss nothing is sent and the loss is raised."""
    transport = MutationTransport(first_answer)
    adapter, _, peers = adapter_with(transport=transport)
    adapter.write_settings = {"write_batch_size": 1, "write_concurrency": 1}
    ownership = _Ownership(lose_at=2)

    with pytest.raises(_LockLostError) as raised:
        apply_in_groups(
            destination=adapter,
            operations=[site_create("site-0")],
            first=0,
            peers=peers,
            ownership=ownership,
            run_id=RUN_ID,
            written_before=0,
            hooks=_hooks(None),
            resume=False,
        )

    assert len(transport.requests) == request_count
    assert ownership.proofs == 2
    record = raised.value.apply_record  # ty: ignore[unresolved-attribute]
    assert record.applied_operations == ()
    assert record.last_sent_position == 0


def test_a_write_lock_lost_before_a_shed_resend_records_the_write_as_not_sent() -> None:
    transport = MutationTransport(_shed("0"))
    adapter, _, peers = adapter_with(transport=transport)
    adapter.write_settings = {"write_batch_size": 1, "write_concurrency": 1}

    with pytest.raises(_LockLostError) as raised:
        apply_in_groups(
            destination=adapter,
            operations=[site_create("site-0")],
            first=0,
            peers=peers,
            ownership=_Ownership(lose_at=2),
            run_id=RUN_ID,
            written_before=0,
            hooks=_hooks(None),
            resume=False,
        )

    [failed] = raised.value.apply_record.failed_operations  # ty: ignore[unresolved-attribute]
    assert failed.wrote is False
    assert failed.sent is False


def test_limits_one_and_one_send_each_mutation_alone_and_the_next_request_after_the_answer() -> None:
    """SC-005: at `write_batch_size: 1` and `write_concurrency: 1`, the Infrahub adapter writes one at a time."""
    transport, record = _counted_apply(batch_size=1, concurrency=1, count=6)

    assert transport.mutation_counts == [1] * 6
    assert transport.sent_before_an_answer == 0
    assert len(record.applied_operations) == 6


def test_the_request_counter_sees_grouped_requests_at_other_limits() -> None:
    """The counter of SC-005 detects a group of several mutations in one request."""
    transport, record = _counted_apply(batch_size=2, concurrency=1, count=6)

    assert transport.mutation_counts == [2, 2, 2]
    assert len(record.applied_operations) == 6


def test_the_end_of_a_grouped_apply_logs_its_counts_and_no_value(caplog: pytest.LogCaptureFixture) -> None:
    destination = _Destination(batch_size=2, concurrency=3)

    with caplog.at_level(logging.INFO, logger="infrahub_sync.potenda.grouped_apply"):
        _apply(destination, _creates(5))

    lines = [record.getMessage() for record in caplog.records if record.name == "infrahub_sync.potenda.grouped_apply"]
    assert len(lines) == 1
    line = lines[0]
    assert line.startswith("Grouped apply finished")
    for part in (
        f"run_id={RUN_ID}",
        "groups_sent=3",
        "batch_size=2",
        "concurrency=3",
        "applied=5",
        "failed=0",
        "unconfirmed=0",
    ):
        assert part in line
    assert "LocationSite-" not in line


def test_a_failed_grouped_apply_logs_its_counts_too(caplog: pytest.LogCaptureFixture) -> None:
    operations = [_operation("child", parent=(LOCATION, "parent"))]

    with (
        caplog.at_level(logging.INFO, logger="infrahub_sync.potenda.grouped_apply"),
        pytest.raises(OperationApplyFailedError),
    ):
        _apply(_Destination(), operations)

    lines = [record.getMessage() for record in caplog.records if record.name == "infrahub_sync.potenda.grouped_apply"]
    assert len(lines) == 1
    assert "groups_sent=0" in lines[0]
    assert "failed=1" in lines[0]


def _resent(counts: Mapping[int, int]) -> Callable[[tuple[int, ...], threading.Event], GroupOutcome]:
    """Answer each group as confirmed, with the resends given for the group that starts at a position."""

    def answer(positions: tuple[int, ...], stop: threading.Event) -> GroupOutcome:
        del stop
        return GroupOutcome(
            confirmed={position: f"node-{position}" for position in positions}, resends=counts.get(positions[0], 0)
        )

    return answer


def test_the_resends_after_a_transient_database_error_are_counted_in_the_record_and_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The product owner's decision of 2026-12-15: the record and the end line count every resend."""
    destination = _Destination(batch_size=2, concurrency=1, answer=_resent({0: 1, 4: 2}))

    with caplog.at_level(logging.INFO, logger="infrahub_sync.potenda.grouped_apply"):
        record = _apply(destination, _creates(6))

    assert record.transient_resends == 3
    assert record.as_summary_keys()["transient_resends"] == 3
    lines = [entry.getMessage() for entry in caplog.records if entry.name == "infrahub_sync.potenda.grouped_apply"]
    assert "transient_resends=3" in lines[0]


def test_the_record_of_a_failed_grouped_apply_counts_the_resends_too() -> None:
    def answer(positions: tuple[int, ...], stop: threading.Event) -> GroupOutcome:
        del stop
        if positions[0] == 0:
            return GroupOutcome(
                confirmed={0: "node-0"}, refused={1: Refusal(message="Refused.", wrote=None)}, resends=3
            )
        return GroupOutcome(confirmed={position: f"node-{position}" for position in positions})

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(_Destination(batch_size=2, concurrency=1, answer=answer), _creates(2))

    assert raised.value.apply_record.transient_resends == 3


# A failure in a group (T018, spec FR-011, FR-011a, research R8) -------------------------------------


def _wait_for_stop(
    on_stop: Callable[[tuple[int, ...]], GroupOutcome | None] | None = None,
) -> Callable[[tuple[int, ...], threading.Event], GroupOutcome | None]:
    """An answer that waits for the stop signal, as a group waiting before a resend or a delta page does."""

    def answer(positions: tuple[int, ...], stop: threading.Event) -> GroupOutcome | None:
        if positions != (0,):
            return None
        stopped = stop.wait(GATE_TIMEOUT)
        return on_stop(positions) if stopped and on_stop is not None else None

    return answer


def _queueing_executor(queued: int) -> type[ThreadPoolExecutor]:
    """An executor that leaves the group starting at `queued` pending, as a group queued behind busy threads."""

    class _Queueing(ThreadPoolExecutor):
        def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:  # noqa: ANN401
            if args and args[0][0].position == queued:
                return Future()
            return super().submit(fn, *args, **kwargs)

    return _Queueing


class _InlineExecutor(ThreadPoolExecutor):
    """An executor that answers each group before `submit` returns, as a fast destination can."""

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:  # noqa: ANN401, PLR6301
        future: Future[Any] = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # given to the future
            future.set_exception(exc)
        return future


def test_a_refusal_already_answered_stops_the_next_group_from_being_submitted(monkeypatch: pytest.MonkeyPatch) -> None:
    """The open group is refused before the operation sent alone is submitted, so that operation is not sent."""
    from infrahub_sync.potenda import grouped_apply

    monkeypatch.setattr(grouped_apply, "ThreadPoolExecutor", _InlineExecutor)
    operations = _creates(2)
    error = GraphQLError(errors=[{"message": "Refused by the double.", "path": ["m0"]}])
    destination = _Destination(batch_size=20, concurrency=2, alone=(1,), refuse={0: error})

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(destination, operations)

    assert destination.groups == [(0,)]
    assert raised.value.apply_record.last_sent_position == 0


class _WeaklyHeldDestination(_Destination):
    """A destination double that keeps only a weak reference to each write it prepares."""

    def __init__(self, **kwargs: Any) -> None:  # noqa: ANN401
        super().__init__(**kwargs)
        self.prepared: dict[int, weakref.ref[PreparedWrite]] = {}

    def prepare_planned_write(
        self, *, operation: PlannedOperation, position: int, peers: _Resolver, existing_id: str | None
    ) -> PreparedWrite:
        write = super().prepare_planned_write(
            operation=operation, position=position, peers=peers, existing_id=existing_id
        )
        self.prepared[position] = weakref.ref(write)
        return write


def test_the_rendered_writes_of_an_answered_group_are_released_during_the_apply() -> None:
    """Only the highest position sent and the number of groups are kept once a group is answered."""
    released: dict[int, bool] = {}

    def check_earlier_groups(double: _Destination, positions: tuple[int, ...]) -> None:
        if positions == (2,):
            gc.collect()
            prepared = cast("_WeaklyHeldDestination", double).prepared
            released.update({position: prepared[position]() is None for position in (0, 1)})

    destination = _WeaklyHeldDestination(batch_size=1, concurrency=1, on_send=check_earlier_groups)

    record = _apply(destination, _creates(3))

    assert released == {0: True, 1: True}
    assert record.last_sent_position == 2


def test_one_refused_alias_of_twenty_applies_the_other_nineteen_and_sends_no_new_group() -> None:
    """Spec US2, scenario 1."""
    operations = _creates(25)
    error = GraphQLError(errors=[{"message": "Refused by the double.", "path": ["m7"]}])
    destination = _Destination(batch_size=20, concurrency=1, refuse={7: error})

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(destination, operations)

    record = raised.value.apply_record
    assert destination.groups == [tuple(range(20))]
    assert len(record.applied_operations) == 19
    assert operations[7].operation_id not in record.applied_operations
    assert [failed.operation_id for failed in record.failed_operations] == [operations[7].operation_id]
    assert record.failed_operations[0].message == "Refused by the double."
    assert record.unconfirmed_operations == ()
    assert record.last_sent_position == 19


def test_a_transport_error_on_the_second_of_three_groups_leaves_only_that_group_unconfirmed() -> None:
    """Spec US2, scenario 2: the first and third groups' confirmed operations are applied."""
    third_sent = threading.Event()

    def transport_error(positions: tuple[int, ...], stop: threading.Event) -> GroupOutcome | None:
        del stop
        if positions != (1,):
            return None
        return GroupOutcome(unconfirmed={1: "The request failed: ConnectError."}, errors={1: httpx.ConnectError("x")})

    operations = _creates(3)
    destination = _Destination(
        batch_size=1,
        concurrency=3,
        hold={1: third_sent},
        on_send=lambda _double, positions: third_sent.set() if positions == (2,) else None,
        answer=transport_error,
    )

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(destination, operations)

    record = raised.value.apply_record
    # Three groups are in flight together, so the order in which the threads record their send is not fixed.
    assert sorted(destination.groups) == [(0,), (1,), (2,)]
    assert record.applied_operations == (operations[0].operation_id, operations[2].operation_id)
    assert record.unconfirmed_operations == (operations[1].operation_id,)
    assert record.failed_operation == operations[1].operation_id
    assert record.failed_operation_wrote is None
    assert record.may_have_partially_written is True
    assert record.last_sent_position == 2
    assert isinstance(raised.value.__cause__, httpx.ConnectError)


def test_a_refused_first_group_answered_after_a_later_applied_one_commits_nothing() -> None:
    """`committed` stops at the first position not applied, even when a later group is applied."""
    second_answered = threading.Event()
    operations = _creates(2)
    destination = _Destination(
        batch_size=1,
        concurrency=2,
        hold={0: second_answered},
        on_answer=lambda positions: second_answered.set() if positions == (1,) else None,
        refuse={0: GraphQLError(errors=[{"message": "Refused", "path": ["m0"]}])},
    )
    progress = _Progress(destination)

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(destination, operations, progress=progress)

    assert raised.value.apply_record.applied_operations == (operations[1].operation_id,)
    assert progress.calls == [("stopped", 0)]


def test_a_later_group_that_fails_stops_the_commits_at_its_position() -> None:
    operations = _creates(3)
    destination = _Destination(
        batch_size=1, concurrency=1, refuse={2: GraphQLError(errors=[{"message": "Refused", "path": ["m0"]}])}
    )
    progress = _Progress(destination)

    with pytest.raises(OperationApplyFailedError):
        _apply(destination, operations, progress=progress)

    assert progress.calls == [("committed", 0), ("committed", 1), ("stopped", 2)]


def test_a_lost_write_lock_sets_the_stop_signal_and_waits_for_the_group_in_flight() -> None:
    """Research R8: another execution may hold the lock, so the running group is told to stop, then awaited."""
    operations = _creates(3)
    destination = _Destination(batch_size=1, concurrency=2, answer=_wait_for_stop())

    with pytest.raises(_LockLostError) as raised:
        _apply(destination, operations, ownership=_Ownership(lose_at=2))

    record = raised.value.apply_record  # ty: ignore[unresolved-attribute]
    assert destination.groups == [(0,)]
    assert destination.stop_at_answer == {(0,): True}
    assert record.applied_operations == (operations[0].operation_id,)
    assert record.last_sent_position == 0


def test_should_stop_lets_the_group_in_flight_finish_without_the_stop_signal() -> None:
    """Research R8: the lock is still held, so the running group finishes its resends and delta pages."""
    released = threading.Event()
    operations = _creates(3)
    destination = _Destination(batch_size=1, concurrency=2, hold={0: released})
    progress = _Progress(destination, stop_at=2, on_should_stop=lambda calls: released.set() if calls == 2 else None)

    with pytest.raises(ApplyProgressLostError) as raised:
        _apply(destination, operations, progress=progress)

    assert destination.groups == [(0,)]
    assert destination.stop_at_answer == {(0,): False}
    assert raised.value.apply_record.applied_operations == (operations[0].operation_id,)


def test_a_refused_alias_in_another_group_lets_the_group_in_flight_finish_without_the_stop_signal() -> None:
    second_answered = threading.Event()
    operations = _creates(3)
    destination = _Destination(
        batch_size=1,
        concurrency=2,
        hold={0: second_answered},
        on_answer=lambda positions: second_answered.set() if positions == (1,) else None,
        refuse={1: GraphQLError(errors=[{"message": "Refused", "path": ["m0"]}])},
    )

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(destination, operations)

    record = raised.value.apply_record
    assert destination.groups == [(0,), (1,)]
    assert destination.stop_at_answer == {(0,): False, (1,): False}
    assert record.applied_operations == (operations[0].operation_id,)
    assert [failed.operation_id for failed in record.failed_operations] == [operations[1].operation_id]


@pytest.mark.parametrize("raised_exception", [KeyboardInterrupt(), TypeError("a defect")], ids=["interrupt", "defect"])
def test_an_interrupt_or_a_defect_cancels_the_queued_group_and_stops_the_running_one_before_it_raises(
    monkeypatch: pytest.MonkeyPatch, raised_exception: BaseException
) -> None:
    """Spec FR-011a: queued groups cancelled, the stop signal set before the wait, the error re-raised after it."""
    from infrahub_sync.potenda import grouped_apply

    monkeypatch.setattr(grouped_apply, "ThreadPoolExecutor", _queueing_executor(queued=1))
    operations = _creates(4)
    destination = _Destination(batch_size=1, concurrency=3, answer=_wait_for_stop(), raise_at={2: raised_exception})

    with pytest.raises(type(raised_exception)) as raised:
        _apply(destination, operations)

    assert raised.value is raised_exception
    record = raised.value.apply_record  # ty: ignore[unresolved-attribute]
    # The running group saw the stop signal and returned before the error was raised.
    assert destination.groups == [(0,)]
    assert destination.stop_at_answer == {(0,): True}
    assert record.applied_operations == (operations[0].operation_id,)
    # The queued group was cancelled, so it was never sent and is not counted as sent.
    assert record.last_sent_position == 0
    assert operations[1].operation_id not in record.unconfirmed_operations
    assert record.failed_operation == operations[2].operation_id
    assert type(raised_exception).__name__ in record.failed_operations[0].message


def test_an_interrupt_while_a_group_waits_to_resend_after_http_429_refuses_it_as_not_written() -> None:
    """Research R8: the wait ends on the signal, nothing is sent again, and only shed answers were received."""
    operations = _creates(3)

    def refused_unsent(positions: tuple[int, ...]) -> GroupOutcome:
        return GroupOutcome(
            refused={
                position: Refusal(message="Not sent again: the apply stopped.", wrote=False, sent=False)
                for position in positions
            }
        )

    destination = _Destination(
        batch_size=1, concurrency=2, answer=_wait_for_stop(refused_unsent), raise_at={1: KeyboardInterrupt()}
    )

    with pytest.raises(KeyboardInterrupt) as raised:
        _apply(destination, operations)

    record = raised.value.apply_record  # ty: ignore[unresolved-attribute]
    assert destination.stop_at_answer == {(0,): True}
    assert record.failed_operation == operations[0].operation_id
    assert record.failed_operation_wrote is False
    assert record.failed_operations[0].sent is False
    assert record.as_summary_keys()["failed_operations"][0]["sent"] is False
    assert record.applied_operations == ()
    assert record.unconfirmed_operations == ()


def test_a_worker_defect_while_the_apply_stops_is_logged_and_the_first_error_is_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A group that raises while the engine waits for the running groups is logged, not dropped (FR-011a)."""
    operations = _creates(3)
    secret = "token-in-the-request"  # noqa: S105  # a test value

    def defect(positions: tuple[int, ...], stop: threading.Event) -> GroupOutcome | None:
        if positions != (0,):
            return None
        stop.wait(GATE_TIMEOUT)
        raise ValueError(secret)

    interrupt = KeyboardInterrupt()
    destination = _Destination(batch_size=1, concurrency=2, answer=defect, raise_at={1: interrupt})

    with (
        caplog.at_level(logging.WARNING, logger="infrahub_sync.potenda.grouped_apply"),
        pytest.raises(KeyboardInterrupt) as raised,
    ):
        _apply(destination, operations)

    assert raised.value is interrupt
    assert destination.stop_at_answer == {}, "The group raised after the stop signal, before it answered."
    record = raised.value.apply_record  # ty: ignore[unresolved-attribute]
    assert record.unconfirmed_operations == (operations[0].operation_id,)
    lines = [
        entry.getMessage()
        for entry in caplog.records
        if entry.name == "infrahub_sync.potenda.grouped_apply" and entry.levelno >= logging.WARNING
    ]
    assert len(lines) == 1
    for part in ("ValueError", f"run_id={RUN_ID}", "first_position=0", "last_position=0"):
        assert part in lines[0]
    assert secret not in lines[0]


@pytest.mark.parametrize(
    "worker_exception", [asyncio.CancelledError(), KeyboardInterrupt()], ids=["cancelled", "interrupt"]
)
def test_a_worker_base_exception_while_the_apply_stops_keeps_the_first_error_the_record_and_the_stop_report(
    caplog: pytest.LogCaptureFixture, worker_exception: BaseException
) -> None:
    """An exception outside `Exception` from a running group is logged; the original error is still raised."""
    operations = _creates(3)

    def cancelled(positions: tuple[int, ...], stop: threading.Event) -> GroupOutcome | None:
        if positions != (0,):
            return None
        stop.wait(GATE_TIMEOUT)
        raise worker_exception

    original = TypeError("a defect")
    destination = _Destination(batch_size=1, concurrency=2, answer=cancelled, raise_at={1: original})
    progress = _Progress(destination)

    with (
        caplog.at_level(logging.WARNING, logger="infrahub_sync.potenda.grouped_apply"),
        pytest.raises(TypeError) as raised,
    ):
        _apply(destination, operations, progress=progress)

    assert raised.value is original
    record = raised.value.apply_record  # ty: ignore[unresolved-attribute]
    assert record.unconfirmed_operations == (operations[0].operation_id,)
    assert record.failed_operation == operations[0].operation_id
    assert ("stopped", 0) in progress.calls
    assert any(type(worker_exception).__name__ in entry.getMessage() for entry in caplog.records)


def test_an_interrupt_while_an_update_has_delta_pages_left_leaves_it_unconfirmed() -> None:
    operations = _creates(3)

    def cut_short(positions: tuple[int, ...]) -> GroupOutcome:
        return GroupOutcome(unconfirmed=dict.fromkeys(positions, "The apply stopped before every delta page."))

    destination = _Destination(
        batch_size=1, concurrency=2, answer=_wait_for_stop(cut_short), raise_at={1: KeyboardInterrupt()}
    )

    with pytest.raises(KeyboardInterrupt) as raised:
        _apply(destination, operations)

    record = raised.value.apply_record  # ty: ignore[unresolved-attribute]
    assert record.unconfirmed_operations == (operations[0].operation_id,)
    assert record.may_have_partially_written is True


def test_a_refusal_before_any_request_keeps_wrote_false_beside_a_group_in_flight() -> None:
    """Spec US2, scenario 3."""
    operations = _creates(3)
    refusal = PeerNotFoundError("Operation 'x': no peer matches.", peer_kind=LOCATION)
    destination = _Destination(batch_size=1, concurrency=2, raise_at={1: refusal})

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(destination, operations)

    record = raised.value.apply_record
    assert record.failed_operation == operations[1].operation_id
    assert record.failed_operation_wrote is False
    assert record.failed_operations[0].wrote is False
    assert record.applied_operations == (operations[0].operation_id,)
    assert raised.value.__cause__ is refusal


def _read_failure() -> GraphQLError:
    return GraphQLError(errors=[{"message": "The read of the peers failed."}])


@pytest.mark.parametrize("stage", ["preparation", "existence-read"])
def test_an_sdk_error_while_preparing_is_recorded_as_not_written(stage: str) -> None:
    """Preparing an operation sends no mutation, so an error of its reads proves it wrote nothing."""
    operations = _creates(3)
    error = _read_failure()
    destination = _Destination(batch_size=1, concurrency=1, raise_at={1: error} if stage == "preparation" else None)
    if stage == "existence-read":

        def failing_read(window: Sequence[PlannedOperation], peers: _Resolver) -> Mapping[str, ExistingNode]:
            del peers
            if any(operation.operation_id == operations[1].operation_id for operation in window):
                raise error
            return {operation.operation_id: ExistingNode.none for operation in window}

        destination.existing_create_ids = failing_read  # ty: ignore[invalid-assignment]

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(destination, operations, resume=stage == "existence-read")

    record = raised.value.apply_record
    assert raised.value.__cause__ is error
    assert record.failed_operation == operations[1].operation_id
    assert record.failed_operation_wrote is False
    assert record.may_have_partially_written is False
    assert record.applied_operations == (operations[0].operation_id,)
    _summary, reach, next_action = _grouped_failure_text(error, record, destination=None)
    assert reach.startswith("this operation wrote nothing")
    assert next_action == OperationApplyFailedError.NOT_WRITTEN_NEXT_ACTION


def test_a_failed_preparation_names_the_first_operation_not_applied_and_the_prepared_ones_not_sent() -> None:
    """The operations prepared into the open group are dropped unsent when a later preparation fails."""
    operations = _creates(3)
    destination = _Destination(batch_size=10, concurrency=1, raise_at={2: _read_failure()})

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(destination, operations)

    assert destination.groups == []
    record = raised.value.apply_record
    assert record.applied_operations == ()
    assert record.failed_operation == operations[2].operation_id
    message = str(raised.value)
    assert "The 0 operation(s) applied before it stay written" in message
    assert "2 operation(s) prepared before it were not sent" in message
    assert f"the first operation not applied is {operations[0].operation_id!r}" in message


# The failure's message and next action (T022, spec FR-011) -----------------------------------------


def _failed(operation: PlannedOperation, *, wrote: bool | None, message: str = "Refused") -> FailedOperation:
    return FailedOperation(
        operation_id=operation.operation_id,
        wrote=wrote,
        message=message,
        action=operation.action,
        kind=operation.kind,
        identity=dict(operation.identity),
    )


def test_a_refused_create_says_that_a_new_plan_records_an_existing_node_as_an_update() -> None:
    create = _operation("edge-01", kind=DEVICE)
    record = ApplyRecord(failed_operations=(_failed(create, wrote=None, message="Violates uniqueness constraint 'x'"),))

    summary, reach, next_action = _grouped_failure_text(None, record, destination=None)

    assert summary == "a refusal by the destination"
    assert f"{create.operation_id} create {DEVICE} name=edge-01" in reach
    assert "Violates uniqueness constraint 'x'" in reach
    assert "if its node already exists in Infrahub, a new plan records it as an update" in reach
    assert "converges" not in reach
    assert next_action is not None
    assert "converges" not in next_action


def test_the_refused_operations_are_listed_five_then_counted() -> None:
    creates = _creates(7)
    record = ApplyRecord(failed_operations=tuple(_failed(operation, wrote=None) for operation in creates))

    _summary, reach, _next_action = _grouped_failure_text(None, record, destination=None)

    for operation in creates[:5]:
        assert operation.operation_id in reach
    for operation in creates[5:]:
        assert operation.operation_id not in reach
    assert "and 2 more" in reach


def test_the_operations_not_sent_because_the_apply_stopped_are_not_counted_as_refused() -> None:
    creates = _creates(3)
    not_sent = tuple(
        FailedOperation(
            operation_id=operation.operation_id,
            wrote=False,
            message="Not sent: the apply stopped before this request.",
            action=operation.action,
            kind=operation.kind,
            identity=dict(operation.identity),
            sent=False,
        )
        for operation in creates[1:]
    )
    record = ApplyRecord(failed_operations=(_failed(creates[0], wrote=None), *not_sent))

    _summary, reach, _next_action = _grouped_failure_text(None, record, destination=None)

    assert "1 operation(s) were refused" in reach
    assert "2 operation(s) were not sent because the apply stopped" in reach
    assert creates[1].operation_id not in reach


def test_a_first_operation_proven_not_written_beside_an_unconfirmed_one_is_not_reported_as_harmless() -> None:
    """The record names the first operation, which wrote nothing, but a later one may have written."""
    first, second = _creates(2)
    refusal = PeerNotFoundError("Operation 'x': no peer matches.", peer_kind=LOCATION)
    record = ApplyRecord(
        failed_operation=first.operation_id,
        failed_operations=(_failed(first, wrote=False),),
        unconfirmed_operations=(second.operation_id,),
    )

    _summary, reach, next_action = _grouped_failure_text(refusal, record, destination=None)

    assert record.failed_operation_wrote is False
    assert "otherwise as it was" not in reach
    assert "not confirmed" in reach
    assert next_action != OperationApplyFailedError.NOT_WRITTEN_NEXT_ACTION
    assert next_action is not None
    assert "converges" not in next_action


@pytest.mark.parametrize(
    "error",
    [
        StaleDestinationIdError("The id matches no node."),
        CreateKeyAmbiguousError(kind=DEVICE, key={"name": "edge-01"}, count=2),
        CreateKeyUnfilterableError(kind=DEVICE, component="site"),
        CreateNodeExistsError(kind=DEVICE, key={"name": "edge-01"}, node_id="node-1"),
        WriteRequestShedError("Not sent again: Infrahub answered HTTP 429 under load."),
    ],
    ids=["stale-id", "key-ambiguous", "key-unfilterable", "node-exists", "shed"],
)
def test_a_refusal_with_its_own_remedy_keeps_it(error: Exception) -> None:
    operation = _operation("edge-01", kind=DEVICE)
    record = ApplyRecord(failed_operations=(_failed(operation, wrote=False),))

    _summary, reach, next_action = _grouped_failure_text(error, record, destination=None)

    assert next_action == error.next_action  # ty: ignore[unresolved-attribute]
    assert "wrote nothing" in reach


def test_an_unconfirmed_operation_is_not_told_to_re_apply_the_same_plan() -> None:
    operation = _operation("edge-01", kind=DEVICE)
    record = ApplyRecord(unconfirmed_operations=(operation.operation_id,))

    summary, reach, next_action = _grouped_failure_text(None, record, destination=None)

    assert summary == "a write whose outcome the destination did not confirm"
    assert "converges" not in reach
    assert next_action is not None
    assert "new plan" in next_action
    assert "converges" not in next_action


# Through `Potenda.apply_plan` (T014) -----------------------------------------------------------


def _potenda(run_directory: Path, destination: object) -> Potenda:
    return Potenda(
        source=SimpleNamespace(top_level=[]),  # ty: ignore[invalid-argument-type]
        destination=destination,  # ty: ignore[invalid-argument-type]
        config=None,  # ty: ignore[invalid-argument-type]
        top_level=["BuiltinTag"],
        run_dir=run_directory,
        run_id=RUN_ID,
    )


def _artifact(tmp_path: Path) -> tuple[Path, list[str]]:
    directory = tmp_path / RUN_ID
    directory.mkdir(parents=True)
    records = [
        operation_record(identity={"name": "alpha"}),
        operation_record(action="delete", identity={"name": "bravo"}),
        operation_record(action="update", identity={"name": "charlie"}),
        operation_record(identity={"name": "delta"}),
    ]
    write_artifact(directory, records, run_id=RUN_ID, source_snapshot=[])
    return directory, [str(record["operation_id"]) for record in records]


@pytest.mark.parametrize(("batch_size", "concurrency", "groups"), [(1, 1, 3), (20, 1, 1), (20, 5, 3)])
def test_apply_plan_applies_a_grouped_destination_in_groups_at_every_limit(
    tmp_path: Path, batch_size: int, concurrency: int, groups: int
) -> None:
    directory, (alpha, bravo, charlie, delta) = _artifact(tmp_path)
    destination = _Destination(batch_size=batch_size, concurrency=concurrency)

    record = _potenda(directory, destination).apply_plan(config_version=CONFIG_VERSION, ownership=granted_ownership())

    assert len(destination.groups) == groups
    assert record.applied_operations == (alpha, charlie, delta)
    assert record.skipped_delete_operations == (bravo,)
    assert record.last_sent_position == 3
    assert record.failed_operation is None


def test_apply_plan_keeps_the_one_at_a_time_loop_for_a_destination_without_grouped_writes(tmp_path: Path) -> None:
    directory, (alpha, _bravo, charlie, delta) = _artifact(tmp_path)
    dispatched: list[str] = []

    class _OneAtATime:
        def new_peer_resolver(self) -> _Resolver:  # noqa: PLR6301
            return _Resolver()

        def apply_planned_operation(self, *, operation: PlannedOperation, peers: Any) -> str:  # noqa: ANN401, PLR6301
            del peers
            dispatched.append(operation.operation_id)
            return "node"

    record = _potenda(directory, _OneAtATime()).apply_plan(config_version=CONFIG_VERSION, ownership=granted_ownership())

    assert dispatched == [alpha, charlie, delta]
    assert record.applied_operations == (alpha, charlie, delta)
    assert record.last_sent_position is None


# --- the resume's existence check (T026, T028, research R10) ---------------------------------


def _ids(operations: Sequence[PlannedOperation]) -> tuple[str, ...]:
    return tuple(operation.operation_id for operation in operations)


def test_a_first_apply_sends_no_existence_read() -> None:
    destination = _Destination()

    _apply(destination, _creates(3))

    assert destination.existence_reads == []
    assert set(destination.prepared_existing.values()) == {None}


@pytest.mark.parametrize("first", [0, 2], ids=["no-saved-position", "after-a-saved-position"])
def test_a_resume_checks_its_creates_and_sends_create_for_those_without_a_node(first: int) -> None:
    """FR-015: the resume is told by the stage, so a resume from the first operation checks too."""
    operations = _creates(5)
    destination = _Destination()

    record = _apply(destination, operations, resume=True, first=first, written_before=first)

    assert destination.existence_reads == [_ids(operations[first:])]
    assert all(destination.prepared_existing[index] is None for index in range(first, 5))
    assert record.applied_operations == _ids(operations[first:])


def test_a_found_node_this_import_wrote_is_prepared_as_an_update_with_its_id() -> None:
    operations = _creates(2)
    destination = _Destination(existing={operations[1].operation_id: ExistingNode.one("found-node-1")})

    record = _apply(destination, operations, resume=True)

    assert destination.prepared_existing == {0: None, 1: "found-node-1"}
    assert record.applied_operations == _ids(operations), "The record keeps the create's operation id."
    assert record.failed_operation is None


_KEY = {"name": "LocationSite-1"}


@pytest.mark.parametrize(
    ("existing", "error_type", "named"),
    [
        (
            ExistingNode.not_imported("other-node-1", key=_KEY),
            CreateNodeExistsError,
            ["other-node-1", "LocationSite-1"],
        ),
        (ExistingNode.several(2, key=_KEY), CreateKeyAmbiguousError, ["2 nodes", "LocationSite-1"]),
        (ExistingNode.unfilterable_on("name__value"), CreateKeyUnfilterableError, ["name__value"]),
        (ExistingNode.unfilterable, CreateKeyUnfilterableError, []),
    ],
    ids=["not-imported", "several", "unfilterable-component", "unfilterable"],
)
def test_a_found_node_the_resume_cannot_update_is_refused_before_any_write(
    existing: ExistingNode, error_type: type[Exception], named: list[str]
) -> None:
    """Spec D13: refused with `wrote = False`; the open group is not sent either."""
    operations = _creates(3)
    destination = _Destination(existing={operations[1].operation_id: existing})

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(destination, operations, resume=True)

    assert destination.groups == [], "Nothing was sent."
    assert 1 not in destination.prepared_existing, "The refused create was never prepared."
    record = raised.value.apply_record
    [failed] = record.failed_operations
    assert (failed.operation_id, failed.wrote, failed.action) == (operations[1].operation_id, False, "create")
    assert record.may_have_partially_written is False
    cause = raised.value.__cause__
    assert isinstance(cause, error_type)
    assert LOCATION in str(cause)
    for text in named:
        assert text in str(cause)


def test_the_check_reads_once_per_group_not_once_per_create() -> None:
    destination = _Destination(batch_size=20, concurrency=5)

    _apply(destination, _creates(40), resume=True)

    assert [len(read) for read in destination.existence_reads] == [20, 20]


def test_the_check_skips_updates() -> None:
    operations = [_operation("a"), _operation("b", action="update"), _operation("c")]
    destination = _Destination()

    _apply(destination, operations, resume=True)

    assert destination.existence_reads == [(operations[0].operation_id, operations[2].operation_id)]


def test_a_create_whose_parent_the_same_group_writes_is_checked_after_the_parent_is_answered() -> None:
    """The check resolves a create's peers, so it stops where the walk closes a group (research R6)."""
    parent = _operation("site-1")
    child = _operation("device-1", kind=DEVICE, parent=(LOCATION, "site-1"))
    destination = _Destination()

    record = _apply(destination, [parent, child], resume=True)

    assert destination.existence_reads == [(parent.operation_id,), (child.operation_id,)]
    assert record.failed_operation is None


def test_a_change_of_tier_ends_the_checked_window() -> None:
    operations = [*_creates(2), *_creates(2, kind=DEVICE, tier=1)]
    destination = _Destination()

    _apply(destination, operations, resume=True)

    assert destination.existence_reads == [_ids(operations[:2]), _ids(operations[2:])]


def test_the_group_span_reaches_an_observer_that_records_it() -> None:
    """T029: the progress document holds `batch_size x concurrency` of the apply that saved it."""

    class _SpanProgress(_Progress):
        def __init__(self, destination: _Destination) -> None:
            super().__init__(destination)
            self.spans: list[int] = []

        def uses_group_span(self, span: int) -> None:
            self.spans.append(span)

    destination = _Destination(batch_size=20, concurrency=5)
    progress = _SpanProgress(destination)

    _apply(destination, _creates(3), progress=progress)

    assert progress.spans == [100]


@pytest.mark.parametrize(("resume", "reads"), [(True, 1), (False, 0)], ids=["resume", "first-apply"])
def test_apply_plan_passes_resume_to_the_grouped_apply(tmp_path: Path, resume: bool, reads: int) -> None:  # noqa: FBT001
    directory, (alpha, _bravo, _charlie, delta) = _artifact(tmp_path)
    destination = _Destination()

    _potenda(directory, destination).apply_plan(
        config_version=CONFIG_VERSION, ownership=granted_ownership(), resume=resume
    )

    assert len(destination.existence_reads) == reads
    if resume:
        assert destination.existence_reads == [(alpha, delta)]
