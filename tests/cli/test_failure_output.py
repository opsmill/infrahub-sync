"""The cause of a failed run, as the CLI prints it (spec 007 T049, FR-015, contracts/cli.md).

`plan`, `verify`, `apply`, `sync` and `runs show` keep the lines they print today and add the
fields of the failure record between `<stage> failed:` and `hint:`. Each value goes through the
existing `_display` guard, so a control character is printed escaped.

The records are the examples of contracts/sync-api.md "Failure record". contracts/cli.md gives
the lines of a rejected write; the lines of a source failure follow the same pattern. The
contract gives no line for `record` and `field`, so they are not checked here.

The message of a failed write to a destination outside Sync (spec 036, FR-020) is checked on the
error that the apply raises, against the test destination `peeringmanager`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

import pytest
import requests

from infrahub_sync.client import ResultsResource
from infrahub_sync.plan.errors import OperationApplyFailedError, PeerNotFoundError, PlanArtifactError
from infrahub_sync.plan.reader import load_plan_artifact
from tests.cli.test_client_commands import (
    CHECKSUM,
    _invoke,
    _restore_package_logging,  # noqa: F401 - the CLI suite's autouse fixture, used by name.
    _run,
    _terminal,
    client,  # noqa: F401 - the fixture is used by name.
)
from tests.helpers.external_destination import SCHEMA_SNAPSHOT, InMemoryStore, StoredNode, write_error
from tests.plan.ownership_fixtures import granted_ownership
from tests.plan.test_external_destination_apply import _applier, _plan, _PlannedPeeringmanager

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from unittest.mock import MagicMock


_REJECTED_WRITE_CAUSE = "Infrahub rejected a write to DcimDevice attribute status (ATTRIBUTE_CONSTRAINT_VIOLATION)"
_REJECTED_WRITE_NEXT_ACTION = "Fix the cause, then create and review a new plan with `infrahub-sync plan`."
_REFUSED_CAUSE = "The source (netbox) rejected the token"
_REFUSED_NEXT_ACTION = "Check the credential that the configuration references for netbox, then plan again."


def _rejected_write(*, infrahub_message: str = "planned is not a valid value for status") -> dict[str, Any]:
    """The apply record of a rejected write: 692 of 2291 operations written."""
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
        "infrahub_message": infrahub_message,
        "cause": _REJECTED_WRITE_CAUSE,
        "next_action": _REJECTED_WRITE_NEXT_ACTION,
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


_REJECTED_WRITE_LINES = [
    "apply failed: OperationApplyFailedError",
    "failure type: destination_rejected_write (destination infrahub)",
    f"cause: {_REJECTED_WRITE_CAUSE}",
    "Infrahub message: planned is not a valid value for status",
    "written: 692 of 2291 operations",
    "failed operation: op_518aada155d790ad update DcimDevice location=r1 name=rtr1 (may have written part of its change)",
    f"hint: {_REJECTED_WRITE_NEXT_ACTION}",
]


def _token_refused(stage: str) -> dict[str, Any]:
    """The record of a source that refused the token."""
    return {
        "stage": stage,
        "outcome": "failed",
        "error_type": "RunExecutionError",
        "cause_type": "SideLoadError",
        "failure_type": "token_rejected",
        "system": {"role": "source", "adapter": "netbox"},
        "error_code": None,
        "node_kind": None,
        "attribute": None,
        "infrahub_message": None,
        "cause": _REFUSED_CAUSE,
        "next_action": _REFUSED_NEXT_ACTION,
    }


def _token_lines(stage: str) -> list[str]:
    return [
        f"{stage} failed: RunExecutionError",
        "failure type: token_rejected (source netbox)",
        f"cause: {_REFUSED_CAUSE}",
        f"hint: {_REFUSED_NEXT_ACTION}",
    ]


def _block(output: str, stage: str) -> list[str]:
    """The lines from `<stage> failed:` to the first `hint:` after it."""
    lines = output.splitlines()
    starts = [index for index, line in enumerate(lines) if line.startswith(f"{stage} failed: ")]
    assert starts, f"no `{stage} failed:` line in:\n{output}"
    start = starts[0]
    ends = [index for index, line in enumerate(lines) if index > start and line.startswith("hint: ")]
    assert ends, f"no `hint:` line after `{stage} failed:` in:\n{output}"
    return lines[start : ends[0] + 1]


_COMMANDS: dict[str, tuple[str, ...]] = {
    "plan": ("plan", "--config-id", "edge-sync", "--version", "1", "--reason", "review"),
    "sync": ("sync", "--yes", "--config-id", "edge-sync", "--version", "1", "--reason", "sync now"),
    "verify": ("verify", "service-run-1", "--reason", "recheck"),
    "apply": ("apply", "service-run-1", "--expected-checksum", CHECKSUM, "--reason", "apply reviewed plan"),
}


def _failed_command(client: MagicMock, stage: str, failure: dict[str, Any]) -> str:  # noqa: F811 - the imported fixture.
    client.wait_for_run.side_effect = _terminal(f"{stage}-failed")
    client.get_results.return_value = ResultsResource(run_id="service-run-1", results={f"{stage}_failure": failure})
    result = _invoke(client, *_COMMANDS[stage])
    assert result.exit_code == 1, result.output
    return result.output


@pytest.mark.parametrize("stage", ["plan", "sync", "verify"])
def test_a_failed_stage_prints_the_failure_type_and_system_before_the_hint(
    client: MagicMock,  # noqa: F811 - the imported fixture.
    stage: str,
) -> None:
    output = _failed_command(client, stage, _token_refused(stage))

    assert _block(output, stage) == _token_lines(stage)


def test_a_stopped_apply_prints_the_rejected_write_and_what_it_wrote(client: MagicMock) -> None:  # noqa: F811
    output = _failed_command(client, "apply", _rejected_write())

    assert _block(output, "apply") == _REJECTED_WRITE_LINES


def test_a_failed_run_shows_where_each_identity_value_starts_and_ends(client: MagicMock) -> None:  # noqa: F811
    """A source value must not be read as the marker of a partly written operation."""
    forged = "rtr1 (may have written part of its change)"
    failure = _rejected_write()
    failure["may_have_partially_written"] = False
    failure["failed_operation_detail"]["identity"] = {"location": "r1", "name": forged}
    failure["record"] = {"kind": "DcimDevice", "identity": {"name": forged}, "source_id": "7"}

    lines = _block(_failed_command(client, "apply", failure), "apply")

    assert f'record: DcimDevice name="{forged}" source ID 7' in lines
    assert f'failed operation: op_518aada155d790ad update DcimDevice location=r1 name="{forged}"' in lines


def test_runs_show_prints_the_same_lines(client: MagicMock) -> None:  # noqa: F811 - the imported fixture.
    resource = _run(operation="apply", phase="apply-interrupted", outcome="ambiguous")
    failed_run = resource.run.model_copy(update={"results": {"apply_failure": _rejected_write()}})
    client.get_run.return_value = resource.model_copy(update={"run": failed_run})

    result = _invoke(client, "runs", "show", "service-run-1")

    assert result.exit_code == 0, result.output
    assert _block(result.stdout, "apply") == _REJECTED_WRITE_LINES


def test_infrahub_message_is_printed_with_its_control_characters_made_visible(
    client: MagicMock,  # noqa: F811 - the imported fixture.
) -> None:
    output = _failed_command(client, "apply", _rejected_write(infrahub_message="planned\x1b[2J is not valid"))

    assert "\x1b" not in output
    assert "Infrahub message: planned\\x1b[2J is not valid" in _block(output, "apply")


_IXP_REFUSED_CAUSE = "The destination (peeringmanager) rejected a write to InfraIXP (HTTP 400)"
_IXP_REFUSED_NEXT_ACTION = "Correct the source data or the configuration, then plan again."


def _refused_ixp(answer: str) -> dict[str, Any]:
    """The record of the second live run of spec 036 (T031): Peering Manager refused a create."""
    return {
        "stage": "apply",
        "outcome": "ambiguous",
        "error_type": "OperationApplyFailedError",
        "cause_type": "HTTPError",
        "failure_type": "destination_rejected_write",
        "system": {"role": "destination", "adapter": "peeringmanager"},
        "error_code": None,
        "node_kind": "InfraIXP",
        "attribute": None,
        "infrahub_message": None,
        "destination_response": answer,
        "cause": _IXP_REFUSED_CAUSE,
        "next_action": _IXP_REFUSED_NEXT_ACTION,
    }


def test_a_refused_write_prints_the_answer_of_the_destination(client: MagicMock) -> None:  # noqa: F811
    answer = '{"local_autonomous_system":["This field is required."]}'

    lines = _block(_failed_command(client, "apply", _refused_ixp(answer)), "apply")

    assert lines == [
        "apply failed: OperationApplyFailedError",
        "failure type: destination_rejected_write (destination peeringmanager)",
        f"cause: {_IXP_REFUSED_CAUSE}",
        f"destination response: {answer}",
        f"hint: {_IXP_REFUSED_NEXT_ACTION}",
    ]


def test_the_answer_of_the_destination_is_printed_with_its_control_characters_made_visible(
    client: MagicMock,  # noqa: F811 - the imported fixture.
) -> None:
    output = _failed_command(client, "apply", _refused_ixp("bad\x1b[2J value"))

    assert "\x1b" not in output
    assert "destination response: bad\\x1b[2J value" in _block(output, "apply")


def test_a_read_that_failed_validation_prints_its_cause_and_field(client: MagicMock) -> None:  # noqa: F811
    """The first live run of spec 036 (T031): the cause names the kind, the field and the message."""
    cause = (
        "The destination (peeringmanager) could not be read: a record of kind InfraBGPPeerGroup failed the "
        "validation of field status: Input should be a valid string (string_type)"
    )
    next_action = (
        "Correct that InfraBGPPeerGroup data in peeringmanager, or ask an Adapter Manager to install an adapter "
        "version that reads it, then plan again."
    )
    failure = {
        "stage": "plan",
        "outcome": "failed",
        "error_type": "SideLoadError",
        "cause_type": "ValidationError",
        "failure_type": "internal_error",
        "system": {"role": "destination", "adapter": "peeringmanager"},
        "node_kind": "InfraBGPPeerGroup",
        "field": "status",
        "destination_response": None,
        "cause": cause,
        "next_action": next_action,
    }

    lines = _block(_failed_command(client, "plan", failure), "plan")

    assert lines == [
        "plan failed: SideLoadError",
        "failure type: internal_error (destination peeringmanager)",
        f"cause: {cause}",
        "field: status",
        f"hint: {next_action}",
    ]


_CONTENDED_CAUSE = (
    "Sync run service-run-0 was writing to this configuration and held its write guard when this write's "
    "wait for the guard ended, so this write did not start and changed nothing"
)
_CONTENDED_NEXT_ACTION = (
    "Check that run with `infrahub-sync runs show service-run-0` and wait for it to finish, then plan again."
)


def _contended(stage: str) -> dict[str, Any]:
    """The record of a write that could not take the configuration's write guard (INFP-647)."""
    return {
        "stage": stage,
        "outcome": "failed",
        "error_type": "ApplyGuardContentionError",
        "cause_type": "LockNotAvailable",
        "failure_type": "write_guard_contended",
        "system": None,
        "active_run_id": "service-run-0",
        "cause": _CONTENDED_CAUSE,
        "next_action": _CONTENDED_NEXT_ACTION,
    }


@pytest.mark.parametrize("stage", ["sync", "apply"])
def test_a_contended_write_prints_the_active_run_and_how_to_check_it(
    client: MagicMock,  # noqa: F811 - the imported fixture.
    stage: str,
) -> None:
    output = _failed_command(client, stage, _contended(stage))

    assert _block(output, stage) == [
        f"{stage} failed: ApplyGuardContentionError",
        "failure type: write_guard_contended",
        f"cause: {_CONTENDED_CAUSE}",
        "active run: service-run-0",
        f"hint: {_CONTENDED_NEXT_ACTION}",
    ]


_ENDED_CAUSE = (
    "Sync run service-run-0 held this configuration's write guard when this write's wait for the guard "
    "ended, although its write had ended before that wait began, so this write did not start and changed nothing"
)
_ENDED_NEXT_ACTION = (
    "The guard is released only when the worker of run service-run-0 stops. Ask the administrator of the "
    "Sync service to stop or restart that worker, then plan again."
)


@pytest.mark.parametrize("stage", ["sync", "apply"])
def test_a_contended_write_whose_holder_write_ended_prints_how_to_release_the_guard(
    client: MagicMock,  # noqa: F811 - the imported fixture.
    stage: str,
) -> None:
    """Spec 028 US3: the active run, the cause and the next action, and no wait for the run."""
    record = {**_contended(stage), "cause": _ENDED_CAUSE, "next_action": _ENDED_NEXT_ACTION}

    output = _failed_command(client, stage, record)

    block = _block(output, stage)
    assert block == [
        f"{stage} failed: ApplyGuardContentionError",
        "failure type: write_guard_contended",
        f"cause: {_ENDED_CAUSE}",
        "active run: service-run-0",
        f"hint: {_ENDED_NEXT_ACTION}",
    ]
    assert "wait for it to finish" not in output


# Spec 036 T024 (FR-020, contracts/failure-types.md "Message"): the message of a failed write to a
# destination outside Sync names the destination adapter, the HTTP status code, the exception type
# and the operation, and holds no text of an exception that Sync does not define.

_ADAPTER_CANARY = "pm-token-0b7c9e2f4a6d"
_RESPONSE_BODY = '{"asn": ["autonomous system with this ASN already exists."]}'


class _AdapterRefusalError(PlanArtifactError):
    """A refusal that an adapter outside Sync defines, whose text holds a token."""

    next_action = "Fix the destination, then plan again."


def _failed_apply(tmp_path: Path, write_failure: Callable[[], Exception]) -> tuple[str, str]:
    """Plan and apply against the test destination `peeringmanager`; return the message and the failed operation."""

    class _Failing(_PlannedPeeringmanager):
        shared_store = InMemoryStore()
        snapshot = SCHEMA_SNAPSHOT
        instances: ClassVar[list[_PlannedPeeringmanager]] = []

    # The autonomous system that the plan updates, as in `tests/plan/test_external_destination_apply.py`.
    _Failing.shared_store.nodes[_Failing.shared_store.new_id()] = StoredNode(
        kind="InfraAutonomousSystem", identity={"asn": 64501}, attributes={"asn": 64501, "name": "Old name"}
    )
    _Failing.write_failure = write_failure
    instance, run_dir = _plan(tmp_path, _Failing)
    manifest = load_plan_artifact(run_dir).manifest
    with pytest.raises(OperationApplyFailedError) as failed:
        _applier(instance, tmp_path).apply_plan(ownership=granted_ownership(), expected_checksum=manifest.plan_checksum)
    failed_operation = failed.value.apply_record.failed_operation
    assert failed_operation is not None
    return str(failed.value), failed_operation


def test_a_failed_http_write_names_the_destination_the_status_the_type_and_the_operation(tmp_path: Path) -> None:
    message, operation = _failed_apply(
        tmp_path, lambda: write_error(422, wrapped=True, text=f"token={_ADAPTER_CANARY} body={_RESPONSE_BODY}")
    )

    assert f"Applying operation {operation!r} of run" in message
    assert "peeringmanager answered HTTP 422 (PeeringmanagerWriteError)." in message
    assert message.count(operation) == 1
    assert _ADAPTER_CANARY not in message
    assert _RESPONSE_BODY not in message
    assert "already exists" not in message


@pytest.mark.parametrize("status", [401, 403, 503])
def test_a_failed_httpx_write_names_the_destination_and_not_the_address_of_the_request(
    tmp_path: Path, status: int
) -> None:
    """A 401 or 403 of `peeringmanager` is not described as Infrahub's refusal."""
    message, operation = _failed_apply(tmp_path, lambda: write_error(status, client="httpx"))

    assert f"Applying operation {operation!r} of run" in message
    assert f"peeringmanager answered HTTP {status} (HTTPStatusError)." in message
    assert message.count(operation) == 1
    assert "Infrahub" not in message
    assert "peering-manager.invalid" not in message


def test_a_sync_error_raised_by_a_destination_outside_sync_renders_only_its_type_name(tmp_path: Path) -> None:
    """A `PlanArtifactError` of Sync with no HTTP status in its cause chain: its text can hold what the destination answered."""
    message, _operation = _failed_apply(
        tmp_path, lambda: PeerNotFoundError(f"no peer for token={_ADAPTER_CANARY} body={_RESPONSE_BODY}")
    )

    assert "a destination failure (PeerNotFoundError)" in message
    assert _ADAPTER_CANARY not in message
    assert _RESPONSE_BODY not in message


@pytest.mark.parametrize(
    ("write_failure", "type_name"),
    [
        pytest.param(lambda: requests.ReadTimeout(f"timed out, token={_ADAPTER_CANARY}"), "ReadTimeout", id="timeout"),
        pytest.param(
            lambda: _AdapterRefusalError(f"refused: token={_ADAPTER_CANARY}"), "_AdapterRefusalError", id="refusal"
        ),
    ],
)
def test_an_exception_that_sync_does_not_define_renders_only_its_type_name(
    tmp_path: Path, write_failure: Callable[[], Exception], type_name: str
) -> None:
    message, _operation = _failed_apply(tmp_path, write_failure)

    assert f"a destination failure ({type_name})" in message
    assert _ADAPTER_CANARY not in message
