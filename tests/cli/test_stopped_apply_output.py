"""What the CLI prints for a stopped apply and for a second apply of its plan (spec 007 T059).

FR-021: `runs show` prints how many operations the stopped apply wrote out of the total, and the
operation that failed with its action, kind and identity (contracts/cli.md "Cause of a failed or
stopped run").

FR-023: a second apply on that run is refused by the Sync API with the existing
`run-execution-conflict` code (spec decision 4). The CLI keeps the lines it prints for any API
refusal and adds the next step: `verify` and `runs resume` for a run that can be resumed (spec
016), otherwise create and review a new plan.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.client import APIError
from tests.cli.test_client_commands import (
    CHECKSUM,
    _invoke,
    _restore_package_logging,  # noqa: F401 - the CLI suite's autouse fixture, used by name.
    _run,
    client,  # noqa: F401 - the fixture is used by name.
)

if TYPE_CHECKING:
    from unittest.mock import MagicMock

_RUN_ID = "service-run-1"


def _stopped_apply_failure() -> dict[str, Any]:
    """The apply record of an apply that wrote 692 of 2291 operations and stopped at the next one."""
    return {
        "stage": "apply",
        "outcome": "ambiguous",
        "error_type": "OperationApplyFailedError",
        "cause_type": "GraphQLError",
        "failure_type": "destination_rejected_write",
        "system": {"role": "destination", "adapter": "infrahub"},
        "error_code": "ATTRIBUTE_CONSTRAINT_VIOLATION",
        "node_kind": "DcimDevice",
        "attribute": "status",
        "infrahub_message": "planned is not a valid value for status",
        "cause": "Infrahub rejected a write to DcimDevice attribute status (ATTRIBUTE_CONSTRAINT_VIOLATION)",
        "next_action": "Fix the cause, then create and review a new plan with `infrahub-sync plan`.",
        "applied_operations": [f"op_{index:016x}" for index in range(692)],
        "failed_operation": "op_518aada155d790ad",
        "failed_operation_wrote": None,
        "may_have_partially_written": True,
        "operations_total": 2291,
        "failed_operation_detail": {
            "action": "update",
            "kind": "DcimDevice",
            "identity": {"location": "r1", "name": "rtr1"},
        },
    }


def test_runs_show_prints_what_the_stopped_apply_wrote_and_the_failed_operation(client: MagicMock) -> None:  # noqa: F811
    resource = _run(operation="apply", phase="apply-interrupted", outcome="ambiguous")
    stopped = resource.run.model_copy(update={"results": {"apply_failure": _stopped_apply_failure()}})
    client.get_run.return_value = resource.model_copy(update={"run": stopped})

    result = _invoke(client, "runs", "show", _RUN_ID)

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert "written: 692 of 2291 operations" in lines
    assert (
        "failed operation: op_518aada155d790ad update DcimDevice location=r1 name=rtr1 "
        "(may have written part of its change)"
    ) in lines


def _grouped_apply_failure() -> dict[str, Any]:
    """The record of a grouped apply (spec 039) with two refused operations and twenty not confirmed."""
    failure = _stopped_apply_failure()
    failure["failed_operations"] = [
        {
            "operation_id": "op_518aada155d790ad",
            "action": "create",
            "kind": "DcimDevice",
            "identity": {"name": "edge-01"},
            "wrote": None,
            "message": "Violates uniqueness constraint 'name'",
        },
        {
            "operation_id": "op_0000000000000002",
            "action": "create",
            "kind": "DcimDevice",
            "identity": {"name": "edge-02"},
            "wrote": None,
            "message": "Refused",
        },
    ]
    failure["unconfirmed_operations"] = [f"op_{index:016x}" for index in range(1000, 1020)]
    failure["last_sent_position"] = 731
    return failure


def test_runs_show_prints_the_refused_and_unconfirmed_counts_of_a_grouped_apply(client: MagicMock) -> None:  # noqa: F811
    """Spec 039, contracts/apply-record.md "CLI": after the failed operation line."""
    resource = _run(operation="apply", phase="apply-interrupted", outcome="ambiguous")
    stopped = resource.run.model_copy(update={"results": {"apply_failure": _grouped_apply_failure()}})
    client.get_run.return_value = resource.model_copy(update={"run": stopped})

    result = _invoke(client, "runs", "show", _RUN_ID)

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    failed = next(index for index, line in enumerate(lines) if line.startswith("failed operation: "))
    assert lines[failed + 1] == "refused operations: 2 (first: op_518aada155d790ad create DcimDevice name=edge-01)"
    assert lines[failed + 2] == "operations not confirmed: 20"


def test_runs_show_counts_the_operations_not_sent_because_the_apply_stopped_apart(client: MagicMock) -> None:  # noqa: F811
    """An operation the apply did not send because it stopped is not one Infrahub refused."""
    failure = _grouped_apply_failure()
    failure["failed_operations"].append(
        {
            "operation_id": "op_0000000000000003",
            "action": "create",
            "kind": "DcimDevice",
            "identity": {"name": "edge-03"},
            "wrote": False,
            "sent": False,
            "message": "Not sent: the apply stopped before this request.",
        }
    )
    resource = _run(operation="apply", phase="apply-interrupted", outcome="ambiguous")
    stopped = resource.run.model_copy(update={"results": {"apply_failure": failure}})
    client.get_run.return_value = resource.model_copy(update={"run": stopped})

    result = _invoke(client, "runs", "show", _RUN_ID)

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    failed = next(index for index, line in enumerate(lines) if line.startswith("failed operation: "))
    assert lines[failed + 1] == "refused operations: 2 (first: op_518aada155d790ad create DcimDevice name=edge-01)"
    assert lines[failed + 2] == "operations not sent because the apply stopped: 1"
    assert lines[failed + 3] == "operations not confirmed: 20"


def test_runs_show_prints_no_count_for_a_run_recorded_before_grouped_writes(client: MagicMock) -> None:  # noqa: F811
    resource = _run(operation="apply", phase="apply-interrupted", outcome="ambiguous")
    stopped = resource.run.model_copy(update={"results": {"apply_failure": _stopped_apply_failure()}})
    client.get_run.return_value = resource.model_copy(update={"run": stopped})

    result = _invoke(client, "runs", "show", _RUN_ID)

    assert result.exit_code == 0, result.output
    assert "refused operations" not in result.stdout
    assert "operations not confirmed" not in result.stdout


def test_a_second_apply_prints_the_conflict_refusal_and_the_next_step(client: MagicMock) -> None:  # noqa: F811
    client.apply.side_effect = APIError(409, "run-execution-conflict", run_id=_RUN_ID)

    result = _invoke(client, "apply", _RUN_ID, "--expected-checksum", CHECKSUM, "--reason", "apply again")

    assert result.exit_code == 1, result.output
    lines = result.output.splitlines()
    # The lines printed today for an API refusal stay.
    assert "error: api" in lines
    assert "status: 409" in lines
    assert "code: run-execution-conflict" in lines
    # FR-023: the next step.
    hints = [line for line in lines if line.startswith("hint: ")]
    assert len(hints) == 1, result.output
    assert "create and review a new plan" in hints[0]
    assert "`infrahub-sync plan`" in hints[0]
    # Spec 016: a run that can be resumed continues with `verify`, then `runs resume`.
    assert (
        "When it prints `resumable: yes`, run `infrahub-sync verify RUN_ID`, then `infrahub-sync runs resume RUN_ID"
        in hints[0]
    )
    client.wait_for_run.assert_not_called()


@pytest.mark.parametrize(
    ("command", "arguments"),
    [
        ("apply", ("apply", _RUN_ID, "--expected-checksum", CHECKSUM)),
        ("verify", ("verify", _RUN_ID)),
        ("resume", ("runs", "resume", _RUN_ID, "--expected-checksum", CHECKSUM)),
    ],
)
def test_a_plan_whose_adapter_version_was_removed_prints_the_refusal_and_says_to_make_a_new_plan(
    client: MagicMock,  # noqa: F811
    command: str,
    arguments: tuple[str, ...],
) -> None:
    """Decision of 2026-12-08: an administrator removed the adapter version that the plan was made with."""
    getattr(client, command).side_effect = APIError(409, "adapter-version-removed", run_id=_RUN_ID)

    result = _invoke(client, *arguments)

    assert result.exit_code == 1, result.output
    lines = result.output.splitlines()
    assert "code: adapter-version-removed" in lines
    hints = [line for line in lines if line.startswith("hint: ")]
    assert len(hints) == 1, result.output
    assert "new plan" in hints[0]
    assert "`infrahub-sync plan`" in hints[0]
    client.wait_for_run.assert_not_called()
