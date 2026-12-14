"""The last changes a destination reads after the comparison reach the plan's records.

The Infrahub destination reads no metadata with its full read: once the updates are known,
`read_last_changes` reads the fields they change. The collector therefore resolves its records
when they are read, not when each update is added.
"""

from __future__ import annotations

from typing import Any

from infrahub_sync.plan.identity import canonical_identity, operation_id
from infrahub_sync.plan.last_changes import NOT_RECORDED, LastChange, LastChangeCollector
from infrahub_sync.plan.models import PlannedOperation, RecordedAccountRecord
from infrahub_sync.plan.write_surface import read_destination_last_changes

KIND = "LabDevice"
ALICE = RecordedAccountRecord(id="account-alice", display_label="Alice")
CHANGE = LastChange(updated_by=ALICE, updated_at="2026-10-04T08:00:00+00:00")


def _update(node_id: str) -> PlannedOperation:
    identity = canonical_identity({"name": node_id}, kind=KIND)
    return PlannedOperation(
        operation_id=operation_id("update", KIND, identity),
        action="update",
        kind=KIND,
        identity=identity,
        tier=0,
        payload={"name": node_id, "description": "new"},
        destination_id=node_id,
    )


class AfterComparison:
    """A destination that fills its last changes only when asked, after the comparison."""

    def __init__(self) -> None:
        self.last_changes: dict[tuple[str, str], LastChange] = {}
        self.metadata_read = True
        self.asked: list[list[str]] = []
        self.changed: list[Any] = []

    def resolve_metadata_read(self) -> None:
        """Nothing to decide in this stand-in."""

    def read_last_changes(self, operations: Any, changed: Any = None) -> None:  # noqa: ANN401
        self.asked.append([operation.operation_id for operation in operations])
        self.changed.append(changed)
        for operation in operations:
            self.last_changes[operation.destination_id, "description"] = CHANGE


def test_records_added_before_the_read_show_the_values_read_after_it() -> None:
    destination = AfterComparison()
    collector = LastChangeCollector(destination.last_changes, metadata_read=True)
    update = _update("device-1")
    collector.add(update, fields=[("description", "attribute")])
    assert collector.records[0].updated_by is None, "nothing was read yet"

    read_destination_last_changes(destination, [update], collector)

    assert destination.asked == [[update.operation_id]]
    # Only the changed field, not the identity field `name` the payload also carries.
    assert destination.changed == [{update.operation_id: {"description"}}]
    (record,) = collector.records
    assert (record.updated_by, record.updated_at) == (CHANGE.updated_by, CHANGE.updated_at)


def test_nothing_is_read_without_metadata_or_without_a_collector() -> None:
    destination = AfterComparison()
    update = _update("device-1")

    read_destination_last_changes(destination, [update], LastChangeCollector({}, metadata_read=False))
    read_destination_last_changes(destination, [update], None)

    assert destination.asked == []


def test_a_field_the_destination_read_nothing_for_is_not_recorded() -> None:
    collector = LastChangeCollector({}, metadata_read=True)
    collector.add(_update("device-2"), fields=[("description", "attribute")])

    (record,) = collector.records
    assert (record.updated_by, record.updated_at) == (NOT_RECORDED.updated_by, NOT_RECORDED.updated_at)
