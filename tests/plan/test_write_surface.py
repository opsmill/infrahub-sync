"""The grouped write surface of a destination and its types (spec 039, T006).

contracts/grouped-write-surface.md and data-model.md, "In memory, during one apply".
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.plan.models import PlannedOperation
from infrahub_sync.plan.write_surface import (
    ExistingNode,
    GroupedWriteDestination,
    GroupOutcome,
    PlannedWriteDestination,
    PreparedWrite,
    Refusal,
    WriteGroupLimits,
)

if TYPE_CHECKING:
    import threading
    from collections.abc import Mapping, Sequence

    from infrahub_sync.plan.peer_resolver import PeerResolver


def _operation() -> PlannedOperation:
    return PlannedOperation(
        operation_id="op_f8e4d81543a0968a",
        action="create",
        kind="DcimDevice",
        identity={"name": "edge-01"},
        tier=0,
        payload={"name": "edge-01"},
    )


class _OneAtATime:
    """A destination with the planned-write surface only."""

    def new_peer_resolver(self) -> PeerResolver:
        raise NotImplementedError

    def apply_planned_operation(self, *, operation: PlannedOperation, peers: PeerResolver) -> str:  # noqa: PLR6301
        del operation, peers
        return "node-1"


class _Grouped(_OneAtATime):
    """A destination with the grouped capability as well."""

    def write_group_limits(self) -> WriteGroupLimits:  # noqa: PLR6301
        return WriteGroupLimits(batch_size=20, concurrency=5)

    def prepare_planned_write(  # noqa: PLR6301
        self, *, operation: PlannedOperation, position: int, peers: PeerResolver, existing_id: str | None
    ) -> PreparedWrite:
        del peers
        return PreparedWrite(
            position=position,
            operation=operation,
            mutation="DcimDeviceCreate",
            input_data={"data": {}},
            query={"ok": None, "object": {"id": None}},
            known_id=existing_id,
        )

    def send_planned_group(self, writes: Sequence[PreparedWrite], stop: threading.Event) -> GroupOutcome:  # noqa: PLR6301
        del stop
        return GroupOutcome(confirmed={write.position: "node-1" for write in writes})

    def existing_create_ids(  # noqa: PLR6301
        self, operations: Sequence[PlannedOperation], peers: PeerResolver
    ) -> Mapping[str, ExistingNode]:
        del peers
        return {operation.operation_id: ExistingNode.none for operation in operations}


def test_a_destination_with_the_four_members_has_the_grouped_capability() -> None:
    assert isinstance(_Grouped(), GroupedWriteDestination)
    assert isinstance(_Grouped(), PlannedWriteDestination)


def test_a_destination_with_only_the_planned_write_surface_has_not() -> None:
    assert isinstance(_OneAtATime(), PlannedWriteDestination)
    assert not isinstance(_OneAtATime(), GroupedWriteDestination)


@pytest.mark.parametrize(
    ("batch_size", "concurrency"),
    [(0, 1), (1, 0), (-1, 5), (True, 1), (1, True)],
)
def test_write_group_limits_are_at_least_one(batch_size: int, concurrency: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        WriteGroupLimits(batch_size=batch_size, concurrency=concurrency)


def test_write_group_limits_hold_their_values() -> None:
    limits = WriteGroupLimits(batch_size=1, concurrency=1)

    assert (limits.batch_size, limits.concurrency) == (1, 1)


def test_a_prepared_write_holds_every_field_of_the_data_model() -> None:
    operation = _operation()

    write = PreparedWrite(
        position=3,
        operation=operation,
        mutation="DcimDeviceCreate",
        input_data={"data": {"name": {"value": "edge-01"}}},
        query={"ok": None, "object": {"id": None}},
    )

    assert write.position == 3
    assert write.operation is operation
    assert write.mutation == "DcimDeviceCreate"
    assert write.deltas == ()
    assert write.alone is False
    assert write.known_id is None


def test_a_refusal_never_claims_it_wrote() -> None:
    assert Refusal(message="refused", wrote=False).wrote is False
    assert Refusal(message="refused", wrote=None).wrote is None
    with pytest.raises(ValueError, match="wrote"):
        Refusal(message="refused", wrote=True)


def test_a_refusal_not_sent_never_claims_it_may_have_written() -> None:
    """A write the apply did not send because it stopped wrote nothing; it is not Infrahub's refusal."""
    assert Refusal(message="refused", wrote=None).sent is True
    assert Refusal(message="not sent", wrote=False, sent=False).sent is False
    with pytest.raises(ValueError, match="sent"):
        Refusal(message="not sent", wrote=None, sent=False)


def test_a_group_outcome_names_each_position_once() -> None:
    outcome = GroupOutcome(
        confirmed={0: "node-0"},
        refused={1: Refusal(message="refused", wrote=None)},
        unconfirmed={2: "timeout"},
    )

    assert outcome.confirmed == {0: "node-0"}
    assert outcome.refused[1].message == "refused"
    assert outcome.unconfirmed == {2: "timeout"}
    assert GroupOutcome() == GroupOutcome(confirmed={}, refused={}, unconfirmed={})
    with pytest.raises(ValueError, match="1"):
        GroupOutcome(confirmed={1: "node-1"}, unconfirmed={1: "timeout"})


def test_the_five_values_of_an_existing_node() -> None:
    assert ExistingNode.none.state == "none"
    assert ExistingNode.unfilterable.state == "unfilterable"
    assert ExistingNode.one("node-1") == ExistingNode(state="one", node_id="node-1")
    assert ExistingNode.not_imported("node-2").node_id == "node-2"
    assert ExistingNode.not_imported("node-2").state == "not_imported"
    assert ExistingNode.several(3) == ExistingNode(state="several", count=3)


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({"state": "one"}, id="one-without-id"),
        pytest.param({"state": "not_imported"}, id="not-imported-without-id"),
        pytest.param({"state": "several", "count": 1}, id="several-of-one"),
        pytest.param({"state": "none", "node_id": "node-1"}, id="none-with-id"),
        pytest.param({"state": "unfilterable", "count": 2}, id="unfilterable-with-count"),
    ],
)
def test_an_existing_node_value_that_contradicts_its_state_is_refused(arguments: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="ExistingNode"):
        ExistingNode(**arguments)
