"""The grouped apply of a saved plan (spec 039, research R6, R8, contracts/grouped-write-surface.md).

`Potenda.apply_plan` calls `apply_in_groups` whenever its destination is a
`GroupedWriteDestination`, at every limit. The engine walks the plan's stored order on the
dispatching thread and forms groups of creates and updates:

- a recorded delete is recorded as skipped and does not close a group;
- a group closes at the group size of its tier, at a change of tier, before an operation sent
  alone, and before an operation whose peer the open group or a group in flight writes. The group
  size is `batch_size`, or less in a tier too small to fill `concurrency` groups: its creates and
  updates are then shared equally between `concurrency` groups, so they are sent at the same time.
  A resume keeps `batch_size` in every tier, so it checks as many creates as before its first write;
- at a change of tier, and before an operation whose peer is written by a group in flight, the
  engine waits until every group in flight is answered (a barrier), because the operation's peers
  are resolved when it joins a group.

Only `send_planned_group` runs on the worker threads, and the proof of the write lock that the
stop signal runs at the end of a wait before a resend (`_StopSignal`). Everything else runs on the
dispatching thread: the preparation, `ownership.before_operation()` and `should_stop()` once before
each group is submitted, `peers.remember` and the progress calls. `committed` is reported for the contiguous
prefix of applied positions, in stored order, so a saved position never runs ahead of a commit.

On a destination that reads the peers of several operations at once (`PeerReadingDestination`,
research R15), the engine asks it, before it prepares an operation whose peers were not read yet,
to read the peers of the creates and updates from that operation until a change of tier or
`batch_size * concurrency` operations. A peer that an operation of the plan writes is left out
until that operation is answered, so it is still resolved after the answer.

A group is not submitted while `concurrency` groups are in flight, nor when it would put more than
`batch_size * concurrency` creates and updates between the first operation not yet answered and
the last operation sent (spec FR-004).

A resume (`resume=True`, research R10) asks the destination, before it prepares a create, whether
a node already holds the create's key (`existing_create_ids`). It asks for the creates the walk
can put in the same group: from that create, in stored order, until a change of tier, an
operation whose peer the open group, a group in flight or an earlier operation of the window
writes, or `batch_size` operations. A create whose node this import wrote is prepared as an
update with that node's id; any other answer but "no node" refuses the create before any write.

The stop rules (spec FR-011, FR-011a, research R8): after a failure or when `should_stop()` is
true, no new group is submitted and the groups in flight finish without the stop signal. On a lost
write lock, an interrupt or a defect, the queued groups are cancelled, the stop signal is set, and
the running groups are awaited. The engine returns or raises only after every running group
returned, so the caller releases the write lock only after that wait.
"""

from __future__ import annotations

import math
import threading
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from functools import partial
from operator import methodcaller
from typing import TYPE_CHECKING, Literal

import structlog

from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.plan.errors import (
    CreateKeyAmbiguousError,
    CreateKeyUnfilterableError,
    CreateNodeExistsError,
    OperationApplyFailedError,
)
from infrahub_sync.plan.identity import canonical_identity
from infrahub_sync.plan.models import ApplyRecord, FailedOperation
from infrahub_sync.plan.write_surface import ExistingNode, PeerReadingDestination
from infrahub_sync.potenda.apply_progress import ApplyProgressLostError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from infrahub_sync.plan.models import PlannedOperation
    from infrahub_sync.plan.ownership import WriteOwnership
    from infrahub_sync.plan.peer_resolver import PeerResolver
    from infrahub_sync.plan.write_surface import GroupedWriteDestination, GroupOutcome, PreparedWrite
    from infrahub_sync.potenda.apply_progress import ApplyProgressObserver

logger = structlog.get_logger(__name__)

# Why the walk stopped before the end of the plan, when it stopped without an exception.
_StopReason = Literal["failure", "progress"]

# The message of a defect or an interrupt in a failed operation of the record: its class only,
# because its text can hold a request or an answer.
_DEFECT_MESSAGE = "The apply stopped on {name} while preparing this operation; nothing was sent for it."


@dataclass(frozen=True)
class ApplyHooks:
    """What the grouped apply borrows from `Potenda.apply_plan`, so the two report failures alike.

    `operational` is the tuple of exceptions that are a failed operation for the destination
    (`OPERATIONAL_APPLY_FAILURES`, widened for a destination outside Sync). `report` makes one call
    on the progress observer and returns its answer, never raising. `summarize` renders an
    operational failure without untrusted server text, for the record's message. `describe`
    returns, for the failed operation the record names and its exception (raised by its
    preparation or given by its group's answer, `None` when there is none), the summary of the
    failure, how far the operation got, and the next action.
    """

    operational: tuple[type[Exception], ...]
    report: Callable[[Callable[[ApplyProgressObserver], object]], bool]
    summarize: Callable[[Exception], str]
    describe: Callable[[Exception | None, ApplyRecord], tuple[str, str, str | None]]


@dataclass(frozen=True)
class _Group:
    """One group submitted to a worker thread: its writes, and the identities they write."""

    writes: tuple[PreparedWrite, ...]
    written: frozenset[tuple[str, bytes]]

    @property
    def first(self) -> int:
        return self.writes[0].position

    @property
    def last(self) -> int:
        return self.writes[-1].position


def _identity_key(identity: Mapping[str, object]) -> bytes:
    """The canonical encoding of an identity, as the peer resolver keys its memo."""
    return canonical_json_bytes(canonical_identity(identity))


def _written_keys(writes: Sequence[PreparedWrite]) -> frozenset[tuple[str, bytes]]:
    return frozenset((write.operation.kind, _identity_key(write.operation.identity)) for write in writes)


def _tell_group_span(span: int, observer: object) -> None:
    """Give the group span to an observer that records it (`uses_group_span`); others are not asked."""
    record = getattr(observer, "uses_group_span", None)
    if callable(record):
        record(span)


def _existing_id(operation: PlannedOperation, existing: ExistingNode) -> str | None:
    """The id a resume prepares a create with, or the refusal of spec D13 for a node it cannot update."""
    key = dict(existing.key) if existing.key is not None else dict(operation.identity)
    if existing.state == "none":
        return None
    if existing.state == "one" and existing.node_id:
        return existing.node_id
    if existing.state == "not_imported" and existing.node_id:
        raise CreateNodeExistsError(kind=operation.kind, key=key, node_id=existing.node_id)
    if existing.state == "several" and existing.count is not None:
        raise CreateKeyAmbiguousError(kind=operation.kind, key=key, count=existing.count)
    raise CreateKeyUnfilterableError(
        kind=operation.kind, component=existing.component or "(not named by the destination)"
    )


class _StopSignal(threading.Event):
    """The stop signal of a grouped apply, which also proves the write lock before each delayed resend.

    A destination waits with `stop.wait(delay)` before it sends a request again (after a shed
    HTTP 429, or after a transient database error). When that wait ends without the signal,
    `prove` checks the write lock before the resend goes out; when the lock is lost, `prove` sets
    the signal and the wait returns true, so the destination sends nothing more.
    """

    def __init__(self, prove: Callable[[], bool]) -> None:
        super().__init__()
        self._prove = prove

    def wait(self, timeout: float | None = None) -> bool:
        if super().wait(timeout):
            return True
        return not self._prove()


def _wrote(exc: BaseException) -> bool | None:
    """`False` when the exception proves its operation wrote nothing, `None` otherwise."""
    return False if getattr(exc, "wrote", None) is False else None


class _GroupedApply:  # pylint: disable=too-many-instance-attributes  # the state of one apply
    """The state of one grouped apply; see the module docstring."""

    def __init__(  # pylint: disable=too-many-arguments  # one keyword per input of the apply
        self,
        *,
        destination: GroupedWriteDestination,
        operations: Sequence[PlannedOperation],
        first: int,
        peers: PeerResolver,
        ownership: WriteOwnership,
        run_id: str,
        written_before: int,
        hooks: ApplyHooks,
        resume: bool,
    ) -> None:
        self.destination = destination
        self.resume = resume
        # The resume's answer for each create checked so far, by operation id.
        self.existing: dict[str, ExistingNode] = {}
        self.operations = operations
        self.first = first
        self.peers = peers
        self.ownership = ownership
        self.run_id = run_id
        self.written_before = written_before
        self.hooks = hooks
        self.limits = destination.write_group_limits()
        # Every proof of the write lock runs under this lock: the dispatching thread proves it before
        # each group, a worker thread before each delayed resend, and the guard holds one session.
        self.proof_lock = threading.Lock()
        # The error of the first proof that failed on a worker thread, raised on the dispatching thread.
        self.lost: Exception | None = None
        self.stop = _StopSignal(self._still_owned)
        self.plan_kinds = frozenset(operation.kind for operation in operations)
        # The number of creates and updates before each position, for the distance limit.
        self.writes_before = [0]
        for operation in operations:
            self.writes_before.append(self.writes_before[-1] + (operation.action != "delete"))
        self.tier_writes = Counter(operation.tier for operation in operations[first:] if operation.action != "delete")
        self.applied: dict[int, str] = {}
        self.failed: dict[int, FailedOperation] = {}
        self.unconfirmed: dict[int, str] = {}
        # The exception of each failed or unconfirmed operation, raised by its preparation or given
        # by its group's answer, for the message and the cause of the failure.
        self.errors: dict[int, Exception] = {}
        self.skipped_deletes: list[str] = []
        # The writes the destination sent again after a transient database error, in every group.
        self.resends = 0
        self.in_flight: dict[Future[GroupOutcome], _Group] = {}
        # What the record and the end log need of the groups sent; an answered group's writes are not kept.
        self.groups_sent = 0
        self.last_sent: int | None = None
        self.walked = first
        self.cursor = first
        self.executor: ThreadPoolExecutor | None = None
        # The peer reads of several operations at once (research R15), on a destination that offers
        # them: the first position whose peers were not read yet, and the positions that write each
        # identity, so a peer whose writer has not been answered is left out of the read.
        self.read_peers = destination.read_planned_peers if isinstance(destination, PeerReadingDestination) else None
        self.peers_read_until = first
        self.writers: dict[tuple[str, bytes], list[int]] = {}
        self.identity_writers: dict[bytes, list[int]] = {}
        for position in range(first, len(operations)):
            operation = operations[position]
            if operation.action != "delete":
                key = _identity_key(operation.identity)
                self.writers.setdefault((operation.kind, key), []).append(position)
                self.identity_writers.setdefault(key, []).append(position)

    @property
    def failure(self) -> bool:
        return bool(self.failed or self.unconfirmed)

    # The walk -------------------------------------------------------------------------------

    def run(self) -> ApplyRecord:
        """Apply the plan from `first`; return the record of a completed apply, or raise."""
        executor = ThreadPoolExecutor(
            max_workers=self.limits.concurrency, thread_name_prefix="infrahub-sync-apply-group"
        )
        self.executor = executor
        # Saved with each position, so the uncertain window covers what was sent past it (T029).
        self.hooks.report(partial(_tell_group_span, self.limits.batch_size * self.limits.concurrency))
        try:
            try:
                reason = self._walk()
                # Every group in flight finishes, without the stop signal (research R8).
                self._drain()
                # A worker thread found the write lock lost before a resend.
                self._raise_if_lost()
            except BaseException as exc:
                # A lost write lock, an interrupt or a defect (spec FR-011a).
                self._abort()
                record = self._record()
                self._report_stopped()
                # The suppression is not masking a defect: no annotation can declare an
                # attribute on an exception type this module does not own.
                exc.apply_record = record  # ty: ignore[unresolved-attribute]
                raise
            record = self._record()
            if self.failure:
                self._report_stopped()
                raise self._operation_failed(record)
            if reason == "progress":
                self._report_stopped()
                raise self._progress_lost(record)
            return record
        finally:
            executor.shutdown(wait=True, cancel_futures=True)
            self._log_end()

    def _walk(self) -> _StopReason | None:
        """Form and submit the groups in stored order; return why the walk stopped early, or `None`."""
        open_writes: list[PreparedWrite] = []
        tier: int | None = None
        for index in range(self.first, len(self.operations)):
            operation = self.operations[index]
            if operation.action == "delete":
                self.skipped_deletes.append(operation.operation_id)
                self.walked = index + 1
                self._advance()
                continue
            self._harvest_done()
            if self.failure:
                return "failure"
            peer_keys = self._peer_keys(operation)
            in_open = self._writes_a_peer(_written_keys(open_writes), peer_keys)
            in_flight = any(self._writes_a_peer(group.written, peer_keys) for group in self.in_flight.values())
            if (tier is not None and operation.tier != tier) or in_open or in_flight:
                reason = self._submit(open_writes)
                open_writes = []
                if reason is not None:
                    return reason
                self._barrier()
                if self.failure:
                    return "failure"
            tier = operation.tier
            write = self._prepare(index, operation, open_writes)
            self.walked = index + 1
            if write is None:
                return "failure"
            if write.alone:
                reason = self._submit(open_writes) or self._submit([write])
                open_writes = []
            else:
                open_writes.append(write)
                reason = None
                if len(open_writes) >= self._group_size(operation.tier):
                    reason = self._submit(open_writes)
                    open_writes = []
            if reason is not None:
                return reason
        return self._submit(open_writes)

    def _group_size(self, tier: int) -> int:
        """The number of writes at which a group of `tier` closes: an equal share of a small tier.

        A resume keeps full groups: the check of a create refuses the whole open group unsent.
        """
        if self.resume:
            return self.limits.batch_size
        share = math.ceil(self.tier_writes[tier] / self.limits.concurrency)
        return min(self.limits.batch_size, share)

    def _prepare(
        self, index: int, operation: PlannedOperation, open_writes: Sequence[PreparedWrite]
    ) -> PreparedWrite | None:
        """Prepare one operation; record a refusal before any request and return `None` for it."""
        try:
            if self.read_peers is not None and index >= self.peers_read_until:
                self._read_peers(index)
            existing_id = None
            if self.resume and operation.action == "create":
                if operation.operation_id not in self.existing:
                    self._check_existing(index, open_writes)
                existing_id = _existing_id(operation, self.existing[operation.operation_id])
            return self.destination.prepare_planned_write(
                operation=operation, position=index, peers=self.peers, existing_id=existing_id
            )
        except self.hooks.operational as exc:
            # The preparation sends no mutation: its peer reads, the current-node read and the
            # resume's existence read only read. So the operation wrote nothing, whatever failed.
            self.failed[index] = self._failed(operation, wrote=False, message=self.hooks.summarize(exc))
            self.errors[index] = exc
            return None
        except BaseException as exc:
            # An interrupt or a defect: named on the record as the old loop names it, then raised.
            message = _DEFECT_MESSAGE.format(name=type(exc).__name__)
            self.failed[index] = self._failed(operation, wrote=_wrote(exc), message=message)
            raise

    def _read_peers(self, index: int) -> None:
        """Ask the destination to read the peers of the operations from `index` at once (research R15).

        The window holds the creates and updates from `index`, in stored order, until a change of
        tier or `batch_size * concurrency` operations, the most the distance limit lets the walk
        send before it waits. A peer that an operation not yet answered writes is left out, so it
        is still resolved after that operation's answer (research R6).
        """
        operations = self.operations
        tier = operations[index].tier
        limit = self.limits.batch_size * self.limits.concurrency
        window: list[int] = []
        for position in range(index, len(operations)):
            operation = operations[position]
            if operation.action == "delete":
                continue
            if operation.tier != tier or len(window) >= limit:
                break
            window.append(position)
        read_peers = self.read_peers
        if read_peers is None:  # pragma: no cover - the caller checks it
            return
        covered = read_peers([operations[position] for position in window], self.peers, unanswered=self._unanswered)
        self.peers_read_until = window[covered - 1] + 1 if covered > 0 else index + 1

    def _unanswered(self, peer_kind: str, identity: Mapping[str, object]) -> bool:
        """Whether an operation of the plan that writes this peer has not been answered yet.

        A peer of a kind of the plan is compared on its kind and identity; a peer of another kind,
        such as a generic, on its identity alone, as `_peer_keys` compares it.
        """
        key = _identity_key(identity)
        positions = (
            self.writers.get((peer_kind, key), ())
            if peer_kind in self.plan_kinds
            else self.identity_writers.get(key, ())
        )
        return any(position not in self.applied for position in positions)

    def _check_existing(self, index: int, open_writes: Sequence[PreparedWrite]) -> None:
        """Ask the destination about the creates from `index` that the walk can put in one group (R10).

        The window stops where the walk would close the group before an operation: a change of
        tier, a peer written by the open group, a group in flight or an earlier operation of the
        window, or `batch_size` operations. Each create of the window is then prepared with its
        peers resolvable. A create the answer leaves out is refused as unfilterable.
        """
        operations = self.operations
        tier = operations[index].tier
        written = set(_written_keys(open_writes))
        for group in self.in_flight.values():
            written.update(group.written)
        count = len(open_writes)
        window: list[PlannedOperation] = []
        for position in range(index, len(operations)):
            operation = operations[position]
            if operation.action == "delete":
                continue
            if position != index and (
                operation.tier != tier
                or count >= self.limits.batch_size
                or self._writes_a_peer(frozenset(written), self._peer_keys(operation))
            ):
                break
            if operation.action == "create" and operation.operation_id not in self.existing:
                window.append(operation)
            written.add((operation.kind, _identity_key(operation.identity)))
            count += 1
        answer = self.destination.existing_create_ids(window, self.peers)
        for operation in window:
            self.existing[operation.operation_id] = answer.get(operation.operation_id, ExistingNode.unfilterable)

    def _submit(self, writes: Sequence[PreparedWrite]) -> _StopReason | None:
        """Submit one group once a place is free and the distance limit allows it; checks first."""
        if not writes:
            return None
        # A refusal answered since the walk last looked stops the dispatch before this group.
        self._harvest_done()
        while self.in_flight and (len(self.in_flight) >= self.limits.concurrency or self._too_far(writes[-1].position)):
            self._wait_one()
            if self.failure:
                return "failure"
        if self.failure:
            return "failure"
        # Asked before the write-lock proof, so the proof stays immediately before the dispatch
        # it authorizes, as in the one-at-a-time loop.
        if self.hooks.report(methodcaller("should_stop")):
            return "progress"
        self._prove()
        group = _Group(writes=tuple(writes), written=_written_keys(writes))
        executor = self.executor
        if executor is None:  # pragma: no cover - `run` sets it before the walk
            msg = "The grouped apply submitted a group before its executor was created."
            raise RuntimeError(msg)
        future = executor.submit(self.destination.send_planned_group, group.writes, self.stop)
        self.in_flight[future] = group
        return None

    def _raise_if_lost(self) -> None:
        """Raise the error of a proof of the write lock that failed on a worker thread, if one did."""
        if self.lost is not None:
            raise self.lost

    def _prove(self) -> None:
        """Prove the write lock, under the lock that serializes every proof; raise a loss seen by a worker."""
        with self.proof_lock:
            if self.lost is not None:
                raise self.lost
            self.ownership.before_operation()

    def _still_owned(self) -> bool:
        """Before a delayed resend, on a worker thread: whether the write lock is still held.

        On a loss, the error is kept for the dispatching thread, the stop signal is set and the
        resend is not sent.
        """
        if self.stop.is_set():
            return False
        try:
            self._prove()
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # raised on the dispatching thread
            with self.proof_lock:
                if self.lost is None:
                    self.lost = exc
            # The class only: the text of the error can hold a request or an answer.
            logger.warning(
                "The write lock was lost before a resend; nothing more is sent",
                run_id=self.run_id,
                error_type=type(exc).__name__,
            )
            self.stop.set()
            return False
        return True

    def _too_far(self, last: int) -> bool:
        """Whether a group ending at `last` would exceed the distance limit of spec FR-004."""
        oldest = min(group.first for group in self.in_flight.values())
        distance = self.writes_before[last + 1] - self.writes_before[oldest]
        return distance > self.limits.batch_size * self.limits.concurrency

    def _peer_keys(self, operation: PlannedOperation) -> tuple[set[tuple[str, bytes]], set[bytes]]:
        """The peers the operation refers to: by kind for a kind of the plan, by identity alone otherwise."""
        by_kind: set[tuple[str, bytes]] = set()
        generic: set[bytes] = set()
        for reference in operation.relationships or ():
            for peer in reference.peers:
                key = _identity_key(peer)
                if reference.peer_kind in self.plan_kinds:
                    by_kind.add((reference.peer_kind, key))
                else:
                    # A generic peer kind can be any node kind: compared on the identity alone,
                    # which can close a group too often but never too late (research R6).
                    generic.add(key)
        return by_kind, generic

    @staticmethod
    def _writes_a_peer(
        written: frozenset[tuple[str, bytes]], peer_keys: tuple[set[tuple[str, bytes]], set[bytes]]
    ) -> bool:
        by_kind, generic = peer_keys
        if by_kind & written:
            return True
        return bool(generic) and any(key in generic for _, key in written)

    # Answers ----------------------------------------------------------------------------------

    def _harvest_done(self) -> None:
        for future in sorted(
            (future for future in self.in_flight if future.done()), key=lambda f: self.in_flight[f].first
        ):
            self._harvest(future)

    def _wait_one(self) -> None:
        done, _ = wait(self.in_flight, return_when=FIRST_COMPLETED)
        for future in sorted(done, key=lambda f: self.in_flight[f].first):
            self._harvest(future)

    def _barrier(self) -> None:
        """Wait until every group in flight is answered (research R6)."""
        while self.in_flight:
            self._wait_one()

    def _drain(self) -> None:
        """Wait for every group in flight, without the stop signal."""
        self._barrier()

    def _abort(self) -> None:
        """Cancel the queued groups, set the stop signal, then wait for the running groups (FR-011a).

        The error that started the stop is the one raised. A running group whose worker thread
        raises meanwhile is left unconfirmed by `_harvest`; its error is logged with its class and
        positions, and the wait goes on, so the write lock is released only after every running
        group returned. A worker can raise any exception, one outside `Exception` included (a
        defect of the destination, `asyncio.CancelledError`, `KeyboardInterrupt`), so no narrower
        class can be listed here: the caller still records the apply, reports the stop and raises
        the original error.
        """
        for future in list(self.in_flight):
            if future.cancel():
                # Never sent, so not counted as sent.
                self.in_flight.pop(future)
        self.stop.set()
        while self.in_flight:
            done, _ = wait(self.in_flight, return_when=FIRST_COMPLETED)
            for future in sorted(done, key=lambda f: self.in_flight[f].first):
                group = self.in_flight[future]
                try:
                    self._harvest(future)
                except BaseException as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # logged; the first error is raised
                    # The class only: the text of a worker's error can hold a request or an answer.
                    logger.warning(
                        "A group raised while the grouped apply was stopping; it is recorded as not confirmed",
                        run_id=self.run_id,
                        error_type=type(exc).__name__,
                        first_position=group.first,
                        last_position=group.last,
                    )

    def _harvest(self, future: Future[GroupOutcome]) -> None:
        """Record the answer of one group; a defect of its worker thread leaves it unconfirmed and is raised."""
        group = self.in_flight.pop(future)
        self.groups_sent += 1
        self.last_sent = group.last if self.last_sent is None else max(self.last_sent, group.last)
        try:
            outcome = future.result()
        except BaseException:
            for write in group.writes:
                self.unconfirmed[write.position] = write.operation.operation_id
            raise
        self.resends += outcome.resends
        for write in group.writes:
            position, operation = write.position, write.operation
            node_id = outcome.confirmed.get(position)
            refusal = outcome.refused.get(position)
            if node_id is not None:
                self.applied[position] = operation.operation_id
                self.peers.remember(operation.kind, operation.identity, node_id)
            else:
                if refusal is not None:
                    self.failed[position] = self._failed(
                        operation, wrote=refusal.wrote, message=refusal.message, sent=refusal.sent
                    )
                else:
                    self.unconfirmed[position] = operation.operation_id
                # The exception the one-at-a-time write would have raised: it describes the failure
                # and is chained as its cause, as in that loop.
                error = outcome.errors.get(position)
                if isinstance(error, Exception):
                    self.errors[position] = error
        self._advance()

    def _advance(self) -> None:
        """Report `committed` and `kind_finished` for the contiguous prefix of applied positions."""
        operations = self.operations
        while self.cursor < self.walked:
            index = self.cursor
            operation = operations[index]
            if operation.action != "delete":
                if index not in self.applied:
                    return
                self.hooks.report(methodcaller("committed", index, operation))
            if index + 1 == len(operations) or operations[index + 1].kind != operation.kind:
                self.hooks.report(methodcaller("kind_finished", index))
            self.cursor += 1

    # The record -------------------------------------------------------------------------------

    def _failed(
        self, operation: PlannedOperation, *, wrote: bool | None, message: str, sent: bool = True
    ) -> FailedOperation:
        return FailedOperation(
            operation_id=operation.operation_id,
            wrote=wrote,
            message=message,
            action=operation.action,
            kind=operation.kind,
            identity=dict(operation.identity),
            sent=sent,
        )

    def _first_not_applied(self) -> int:
        for index in range(self.cursor, len(self.operations)):
            if self.operations[index].action != "delete" and index not in self.applied:
                return index
        return min(self.cursor, len(self.operations) - 1)

    def _named_position(self) -> int | None:
        positions = sorted(self.failed.keys() | self.unconfirmed.keys())
        return positions[0] if positions else None

    def _record(self) -> ApplyRecord:
        named = self._named_position()
        named_operation = None if named is None else self.operations[named]
        return ApplyRecord(
            applied_operations=tuple(self.applied[index] for index in sorted(self.applied)),
            skipped_delete_operations=tuple(self.skipped_deletes),
            failed_operation=None if named_operation is None else named_operation.operation_id,
            operations_total=len(self.operations),
            operations_written=self.written_before + len(self.applied),
            failed_operation_detail=None
            if named_operation is None
            else {
                "action": named_operation.action,
                "kind": named_operation.kind,
                "identity": dict(named_operation.identity),
            },
            failed_operations=tuple(self.failed[index] for index in sorted(self.failed)),
            unconfirmed_operations=tuple(self.unconfirmed[index] for index in sorted(self.unconfirmed)),
            last_sent_position=self.last_sent,
            transient_resends=self.resends,
        )

    def _report_stopped(self) -> None:
        self.hooks.report(methodcaller("stopped", self._first_not_applied()))

    def _operation_failed(self, record: ApplyRecord) -> OperationApplyFailedError:
        named = self._named_position()
        if named is None:  # pragma: no cover - called only when an operation failed
            msg = "The grouped apply reported a failure without a failed operation."
            raise RuntimeError(msg)
        exc = self.errors.get(named)
        summary, reach, next_action = self.hooks.describe(exc, record)
        before = sum(1 for index in self.applied if index < named)
        after = len(self.applied) - before
        also = f" {after} operation(s) after it were applied too, and stay written;" if after else ""
        msg = (
            f"Applying operation {self.operations[named].operation_id!r} of run {self.run_id!r} to the destination "
            f"failed with {summary}. The {before} operation(s) applied before it stay written,{also} and {reach}."
        )
        # The operations prepared into the open group when the preparation of the named one failed
        # were never sent; every group sent is answered by now, so no other operation before it is
        # neither applied nor recorded.
        unsent = [
            index
            for index in range(self.first, named)
            if self.operations[index].action != "delete"
            and index not in self.applied
            and index not in self.failed
            and index not in self.unconfirmed
        ]
        if unsent:
            msg += (
                f" The {len(unsent)} operation(s) prepared before it were not sent; the first operation not "
                f"applied is {self.operations[unsent[0]].operation_id!r}."
            )
        error = OperationApplyFailedError(msg, apply_record=record, next_action=next_action)
        error.__cause__ = exc
        return error

    def _progress_lost(self, record: ApplyRecord) -> ApplyProgressLostError:
        stopped_at = self.operations[self._first_not_applied()]
        msg = (
            f"The apply of run {self.run_id!r} stopped before operation {stopped_at.operation_id!r} "
            f"because its progress could not be saved. The {len(self.applied)} operation(s) applied "
            "before it stay written, and the operation it stopped at was not written."
        )
        return ApplyProgressLostError(msg, apply_record=record)

    def _log_end(self) -> None:
        """One line at the end of a grouped apply, successful or not, with counts only (spec FR-024a)."""
        logger.info(
            "Grouped apply finished",
            run_id=self.run_id,
            groups_sent=self.groups_sent,
            batch_size=self.limits.batch_size,
            concurrency=self.limits.concurrency,
            applied=len(self.applied),
            failed=len(self.failed),
            unconfirmed=len(self.unconfirmed),
            transient_resends=self.resends,
        )


def apply_in_groups(  # pylint: disable=too-many-arguments  # one keyword per input of the apply
    *,
    destination: GroupedWriteDestination,
    operations: Sequence[PlannedOperation],
    first: int,
    peers: PeerResolver,
    ownership: WriteOwnership,
    run_id: str,
    written_before: int,
    hooks: ApplyHooks,
    resume: bool = False,
) -> ApplyRecord:
    """Apply the operations of a saved plan from position `first`, in groups (spec 039).

    `resume` is true for the service's resume stage: each create is then checked against the
    destination before it is prepared (research R10).

    Returns the record of a completed apply: every create and update after `first` applied, every
    recorded delete skipped, and `last_sent_position`. `ownership.after_final_operation()`, the
    record invariant and the warning about skipped deletes stay with the caller.

    Raises:
        OperationApplyFailedError: an operation was refused, before any request or by the
            destination, or a group's outcome is not known; carries the record.
        ApplyProgressLostError: `should_stop()` returned true before a group was submitted.
        BaseException: a lost write lock, an interrupt or a defect, unchanged, with the record
            attached as `apply_record`, after every running group returned.
    """
    return _GroupedApply(
        destination=destination,
        operations=operations,
        first=first,
        peers=peers,
        ownership=ownership,
        run_id=run_id,
        written_before=written_before,
        hooks=hooks,
        resume=resume,
    ).run()
