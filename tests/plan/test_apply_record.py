"""The apply record of a grouped apply: refused, unconfirmed and last-sent operations (spec 039, T005).

contracts/apply-record.md and data-model.md, "ApplyRecord": three new fields, the derived failing
operation and partial-write marker, and three summary keys that are always present.
"""

from __future__ import annotations

import json

import pytest

from infrahub_sync.plan.models import ApplyRecord, FailedOperation


def _refused(operation_id: str, *, wrote: bool | None = None) -> FailedOperation:
    return FailedOperation(
        operation_id=operation_id,
        wrote=wrote,
        message="A node with that name already exists.",
        action="create",
        kind="DcimDevice",
        identity={"name": "edge-01"},
    )


def test_a_record_without_failures_renders_the_new_keys_empty() -> None:
    keys = ApplyRecord(applied_operations=("op_a",)).as_summary_keys()

    assert keys["failed_operations"] == []
    assert keys["unconfirmed_operations"] == []
    assert keys["last_sent_position"] is None
    assert keys["transient_resends"] == 0


def test_the_resends_after_a_transient_database_error_are_a_summary_key() -> None:
    """The product owner's decision of 2026-12-15: each resend of a write is counted in the record."""
    keys = ApplyRecord(applied_operations=("op_a",), transient_resends=2).as_summary_keys()

    assert keys["transient_resends"] == 2


def test_a_negative_count_of_resends_is_refused() -> None:
    with pytest.raises(ValueError, match="transient_resends"):
        ApplyRecord(transient_resends=-1)


def test_the_new_summary_keys_hold_every_field_of_a_refused_operation() -> None:
    record = ApplyRecord(
        applied_operations=("op_a", "op_d"),
        failed_operations=(_refused("op_b"),),
        unconfirmed_operations=("op_c",),
        failed_operation="op_b",
        last_sent_position=4219,
    )

    keys = record.as_summary_keys()

    assert keys["failed_operations"] == [
        {
            "operation_id": "op_b",
            "action": "create",
            "kind": "DcimDevice",
            "identity": {"name": "edge-01"},
            "wrote": None,
            "sent": True,
            "message": "A node with that name already exists.",
        }
    ]
    assert keys["unconfirmed_operations"] == ["op_c"]
    assert keys["last_sent_position"] == 4219


def test_the_summary_keys_survive_a_json_round_trip() -> None:
    """The run summary and the failure record are stored as JSON, so every value is a plain JSON type."""
    record = ApplyRecord(
        failed_operations=(_refused("op_b", wrote=False),),
        unconfirmed_operations=("op_c", "op_d"),
        failed_operation="op_b",
        last_sent_position=7,
    )

    keys = record.as_summary_keys()

    assert json.loads(json.dumps(keys)) == keys


@pytest.mark.parametrize(
    ("failed", "unconfirmed", "expected", "expected_wrote"),
    [
        pytest.param((_refused("op_b", wrote=False),), (), "op_b", False, id="refused-proven"),
        pytest.param((_refused("op_b"),), (), "op_b", None, id="refused-not-proven"),
        pytest.param((), ("op_c", "op_d"), "op_c", None, id="unconfirmed"),
    ],
)
def test_the_failing_operation_is_derived_from_a_single_list(
    failed: tuple[FailedOperation, ...],
    unconfirmed: tuple[str, ...],
    expected: str,
    *,
    expected_wrote: bool | None,
) -> None:
    record = ApplyRecord(failed_operations=failed, unconfirmed_operations=unconfirmed)

    assert record.failed_operation == expected
    assert record.failed_operation_wrote is expected_wrote


def test_the_wrote_value_of_a_named_failing_operation_comes_from_its_list() -> None:
    """With both lists set, the engine names the first in plan order; the record reads its `wrote`."""
    named_refused = ApplyRecord(
        failed_operations=(_refused("op_c", wrote=False),),
        unconfirmed_operations=("op_d",),
        failed_operation="op_c",
    )
    named_unconfirmed = ApplyRecord(
        failed_operations=(_refused("op_d", wrote=False),),
        unconfirmed_operations=("op_c",),
        failed_operation="op_c",
    )

    assert named_refused.failed_operation_wrote is False
    assert named_unconfirmed.failed_operation_wrote is None


def test_both_lists_without_a_named_failing_operation_are_refused() -> None:
    """The record holds no positions, so it cannot order the two lists against each other."""
    with pytest.raises(ValueError, match="failed_operation"):
        ApplyRecord(failed_operations=(_refused("op_b"),), unconfirmed_operations=("op_c",))


def test_a_named_failing_operation_outside_both_lists_is_refused() -> None:
    with pytest.raises(ValueError, match="op_z"):
        ApplyRecord(failed_operations=(_refused("op_b"),), failed_operation="op_z")


def test_a_failing_wrote_value_that_contradicts_its_list_is_refused() -> None:
    with pytest.raises(ValueError, match="failed_operation_wrote"):
        ApplyRecord(
            failed_operations=(_refused("op_b"),),
            failed_operation="op_b",
            failed_operation_wrote=False,
        )


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        pytest.param(ApplyRecord(applied_operations=("op_a",)), False, id="nothing-failed"),
        pytest.param(
            ApplyRecord(failed_operations=(_refused("op_b", wrote=False),)),
            False,
            id="refused-proven-not-written",
        ),
        pytest.param(ApplyRecord(failed_operations=(_refused("op_b"),)), True, id="refused-not-proven"),
        pytest.param(ApplyRecord(unconfirmed_operations=("op_c",)), True, id="unconfirmed"),
        pytest.param(
            ApplyRecord(
                failed_operations=(_refused("op_b", wrote=False), _refused("op_e")),
                unconfirmed_operations=(),
            ),
            True,
            id="a-later-refusal-not-proven",
        ),
        pytest.param(
            ApplyRecord(
                failed_operations=(_refused("op_b", wrote=False),),
                unconfirmed_operations=("op_c",),
                failed_operation="op_b",
            ),
            True,
            id="first-proven-but-another-unconfirmed",
        ),
        pytest.param(ApplyRecord(failed_operation="op_b"), True, id="one-at-a-time-unknown"),
        pytest.param(
            ApplyRecord(failed_operation="op_b", failed_operation_wrote=False), False, id="one-at-a-time-proven"
        ),
    ],
)
def test_may_have_partially_written(record: ApplyRecord, *, expected: bool) -> None:
    assert record.may_have_partially_written is expected


def test_a_refused_operation_never_claims_it_wrote() -> None:
    """`wrote` is `False` (proven) or `None` (not known); `True` is never set (data-model.md)."""
    with pytest.raises(ValueError, match="wrote"):
        _refused("op_b", wrote=True)


def test_an_operation_not_sent_never_claims_it_may_have_written() -> None:
    with pytest.raises(ValueError, match="sent"):
        FailedOperation(
            operation_id="op_b", wrote=None, message="Not sent.", action="create", kind="K", identity={}, sent=False
        )


def test_an_operation_not_sent_is_marked_in_the_summary() -> None:
    not_sent = FailedOperation(
        operation_id="op_b", wrote=False, message="Not sent.", action="create", kind="K", identity={}, sent=False
    )

    assert not_sent.as_summary()["sent"] is False
    assert _refused("op_c", wrote=None).as_summary()["sent"] is True


def test_a_negative_last_sent_position_is_refused() -> None:
    with pytest.raises(ValueError, match="last_sent_position"):
        ApplyRecord(last_sent_position=-1)


def test_the_one_at_a_time_record_is_unchanged() -> None:
    """A record built as the current loop builds it keeps its failing operation and marker."""
    record = ApplyRecord(applied_operations=("op_a",), failed_operation="op_b", failed_operation_wrote=False)

    assert record.failed_operation == "op_b"
    assert record.failed_operation_wrote is False
    assert record.failed_operations == ()
    assert record.unconfirmed_operations == ()
    assert record.last_sent_position is None
