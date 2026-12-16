"""The uncertain window of a grouped apply (spec 039, task T025, data-model.md "Uncertain window").

A grouped apply can send operations past the first one it did not apply, so the window ends at
the highest position the stopped execution sent (`last_sent_position`) when its own failure record
names it. A record written before spec 039 ends it at the failing operation. After a save known to
have succeeded, it runs through the 500th create or update plus the apply's `group_span`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from infrahub_sync.product_store import ApplyProgress, PrefectExecutionLink, ProductRun
from infrahub_sync.service.resume_view import (
    UNCERTAIN_AFTER_SUCCESSFUL_SAVE,
    _last_save_succeeded,  # noqa: PLC2701  # the rule under test
    earlier_last_sent_position,
    uncertain_positions,
    uncertain_window,
)

SAVED_AT = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)
TOTAL = 2_000
MARKER = 19


def _operation_id(index: int) -> str:
    return f"op_{index:016x}"


OPERATIONS = [(_operation_id(index), "create") for index in range(TOTAL)]


def _run(*, failure: dict[str, Any] | None, group_span: int | None = None) -> ProductRun:
    """A run whose apply saved `MARKER`, with `group_span`, and was interrupted after writing `failure`."""
    progress = ApplyProgress(
        position=MARKER,
        operation_id=_operation_id(MARKER),
        total=TOTAL,
        saved_at=SAVED_AT,
        group_span=group_span,
    )
    link = PrefectExecutionLink(
        flow_run_id="interrupted-apply",
        purpose="apply",
        attempt=1,
        terminal_at=SAVED_AT,
        terminal_state="interrupted",
        terminal_outcome="ambiguous",
        apply_progress=progress,
    )
    results = {} if failure is None else {"apply_failure": {"flow_run_id": "interrupted-apply", **failure}}
    return ProductRun(
        run_id="interrupted-run",
        operation="plan",
        configuration_reference="config@1",
        started_at=SAVED_AT,
        phase="apply-interrupted",
        reconciliation_required=True,
        results=results,
        prefect_executions=(link,),
    )


def _applied(*ranges: range) -> list[str]:
    return [_operation_id(index) for positions in ranges for index in positions]


# --- uncertain_window -------------------------------------------------------------------------


def test_the_window_ends_at_the_last_position_sent_past_the_failing_operation() -> None:
    writes = [True] * TOTAL

    window = uncertain_window(MARKER, writes, failed_index=25, last_save_failed=False, last_sent_index=99)

    assert window == range(20, 100)


def test_the_window_ends_at_the_last_position_sent_when_the_failing_operation_was_not_sent() -> None:
    """A create refused by the resume's check before any write can come after the last group sent."""
    writes = [True] * TOTAL

    window = uncertain_window(MARKER, writes, failed_index=120, last_save_failed=False, last_sent_index=99)

    assert window == range(20, 100)


def test_a_record_without_a_last_sent_position_ends_the_window_at_the_failing_operation() -> None:
    writes = [True] * TOTAL

    assert uncertain_window(MARKER, writes, failed_index=25, last_save_failed=False) == range(20, 26)


@pytest.mark.parametrize(("group_span", "end"), [(100, 20 + 500 + 100), (1, 20 + 500 + 1)], ids=["20x5", "1x1"])
def test_after_a_successful_save_the_window_holds_500_commits_plus_the_group_span(group_span: int, end: int) -> None:
    writes = [True] * TOTAL

    window = uncertain_window(MARKER, writes, failed_index=None, last_save_failed=False, group_span=group_span)

    assert window == range(20, end)
    assert len(window) == UNCERTAIN_AFTER_SUCCESSFUL_SAVE + group_span


def test_the_group_span_counts_commits_not_recorded_deletes() -> None:
    writes = [True, False] * (TOTAL // 2)

    window = uncertain_window(MARKER, writes, failed_index=None, last_save_failed=False, group_span=10)

    assert sum(writes[index] for index in window) == UNCERTAIN_AFTER_SUCCESSFUL_SAVE + 10


# --- uncertain_positions over a run -----------------------------------------------------------


def test_the_window_of_a_run_reads_the_last_sent_position_of_its_failure_record() -> None:
    failure = {
        "error_type": "OperationApplyFailedError",
        "failed_operation": _operation_id(25),
        "applied_operations": _applied(range(MARKER + 1), range(26, 60)),
        "last_sent_position": 99,
    }

    assert uncertain_positions(_run(failure=failure), OPERATIONS) == range(20, 100)


def test_a_record_that_sent_nothing_ends_the_window_at_its_failing_operation() -> None:
    """`last_sent_position` null: the apply sent nothing, or is not a grouped apply."""
    failure = {
        "error_type": "OperationApplyFailedError",
        "failed_operation": _operation_id(25),
        "applied_operations": _applied(range(MARKER + 1)),
        "last_sent_position": None,
    }

    assert uncertain_positions(_run(failure=failure), OPERATIONS) == range(20, 26)


@pytest.mark.parametrize(("group_span", "end"), [(100, 620), (None, 521)], ids=["20x5", "absent-read-as-1"])
def test_the_window_after_a_successful_save_reads_the_group_span_of_the_marker(
    group_span: int | None, end: int
) -> None:
    # A lost hold names no operation; everything applied ends at the saved position.
    failure = {"error_type": "ApplyGuardLostError", "applied_operations": _applied(range(MARKER + 1))}

    assert uncertain_positions(_run(failure=failure, group_span=group_span), OPERATIONS) == range(20, end)


# --- _last_save_succeeded ---------------------------------------------------------------------


def test_the_last_save_succeeded_when_the_marker_is_the_last_applied_position_before_the_failing_one() -> None:
    """Applied operations after the failing one belong to later groups, not to a commit after the save."""
    failure = {
        "error_type": "OperationApplyFailedError",
        "failed_operation": _operation_id(MARKER + 1),
        "failed_operations": [{"operation_id": _operation_id(MARKER + 1), "wrote": False}],
        "unconfirmed_operations": [_operation_id(MARKER + 5)],
        "applied_operations": _applied(range(MARKER + 1), range(MARKER + 2, MARKER + 5), range(MARKER + 6, 40)),
    }
    run = _run(failure=failure)

    assert _last_save_succeeded(run.prefect_executions[-1], failure, OPERATIONS) is True


def test_the_last_save_did_not_succeed_when_a_commit_followed_the_marker() -> None:
    failure = {
        "error_type": "OperationApplyFailedError",
        "failed_operation": _operation_id(30),
        "applied_operations": _applied(range(30)),
    }
    run = _run(failure=failure)

    assert _last_save_succeeded(run.prefect_executions[-1], failure, OPERATIONS) is False


def test_a_record_without_a_failing_operation_compares_the_marker_with_the_last_applied_position() -> None:
    failure = {"error_type": "ApplyGuardLostError", "applied_operations": _applied(range(MARKER + 1))}
    run = _run(failure=failure)

    assert _last_save_succeeded(run.prefect_executions[-1], failure, OPERATIONS) is True


# --- positions an earlier execution sent past the marker (second code review of 2026-12-16) ----


def _execution(flow_run_id: str, purpose: str) -> PrefectExecutionLink:
    """A write execution that saved `MARKER` and was interrupted."""
    return PrefectExecutionLink(
        flow_run_id=flow_run_id,
        purpose=purpose,
        attempt=1,
        terminal_at=SAVED_AT,
        terminal_state="interrupted",
        terminal_outcome="ambiguous",
        apply_progress=ApplyProgress(
            position=MARKER, operation_id=_operation_id(MARKER), total=TOTAL, saved_at=SAVED_AT
        ),
    )


def _sent_to(flow_run_id: str, last_sent: int, **extra: Any) -> dict[str, Any]:  # noqa: ANN401
    """The failure record of an execution that failed at position 25 after sending up to `last_sent`."""
    return {
        "flow_run_id": flow_run_id,
        "error_type": "OperationApplyFailedError",
        "failed_operation": _operation_id(25),
        "applied_operations": _applied(range(MARKER + 1)),
        "last_sent_position": last_sent,
        **extra,
    }


def _runs_of(executions: tuple[PrefectExecutionLink, ...], results: dict[str, Any]) -> ProductRun:
    return ProductRun(
        run_id="interrupted-run",
        operation="plan",
        configuration_reference="config@1",
        started_at=SAVED_AT,
        phase="resume-interrupted",
        reconciliation_required=True,
        results=results,
        prefect_executions=executions,
    )


def test_an_interrupted_resume_keeps_the_positions_the_first_apply_sent_past_the_marker() -> None:
    """The first apply sent to 99 with the marker at 19; the resume sent to 39 and failed: 20 to 99 stay uncertain."""
    run = _runs_of(
        (_execution("first-apply", "apply"), _execution("first-resume", "resume")),
        {"apply_failure": _sent_to("first-apply", 99), "resume_failure": _sent_to("first-resume", 39)},
    )

    assert uncertain_positions(run, OPERATIONS) == range(20, 100)


def test_a_second_interrupted_resume_keeps_what_the_first_resume_sent_through_its_carried_position() -> None:
    """The second resume's record replaced the first one's, so the position it carried keeps 100 to 120."""
    run = _runs_of(
        (
            _execution("first-apply", "apply"),
            _execution("first-resume", "resume"),
            _execution("second-resume", "resume"),
        ),
        {
            "apply_failure": _sent_to("first-apply", 99),
            "resume_failure": _sent_to("second-resume", 45, carried_last_sent_position=120),
        },
    )

    assert uncertain_positions(run, OPERATIONS) == range(20, 121)


def test_the_position_a_failing_execution_carries_is_the_largest_its_earlier_executions_sent() -> None:
    """What `flow.py` stores in the second resume's record, before that record replaces the first resume's."""
    run = _runs_of(
        (
            _execution("first-apply", "apply"),
            _execution("first-resume", "resume"),
            _execution("second-resume", "resume"),
        ),
        {"apply_failure": _sent_to("first-apply", 99), "resume_failure": _sent_to("first-resume", 120)},
    )

    assert earlier_last_sent_position(run, "second-resume") == 120
    assert earlier_last_sent_position(run, "first-resume") == 99
    assert earlier_last_sent_position(run, "first-apply") is None


def test_a_carried_position_the_marker_passed_does_not_widen_the_window() -> None:
    run = _runs_of(
        (_execution("first-apply", "apply"), _execution("first-resume", "resume")),
        {"apply_failure": _sent_to("first-apply", 10), "resume_failure": _sent_to("first-resume", 39)},
    )

    assert uncertain_positions(run, OPERATIONS) == range(20, 40)


def test_a_carried_position_does_not_shorten_a_window_that_runs_to_the_end_of_the_plan() -> None:
    """A latest execution that recorded no failure after a failed save leaves every remaining operation uncertain."""
    run = _runs_of(
        (_execution("first-apply", "apply"), _execution("killed-resume", "resume")),
        {"apply_failure": _sent_to("first-apply", 99)},
    )

    assert uncertain_positions(run, OPERATIONS) == range(20, TOTAL)
