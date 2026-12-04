"""Resume an interrupted apply through the Sync API, the worker and the engine (spec 016 T022).

User story 1, acceptance scenarios 1 to 4:

1. an apply of a 10,000-operation plan, whose marker was saved at 6,000 committed operations and
   whose worker stopped after 6,200, is verified and resumed; the resume writes operations
   6,001 to 10,000 in a new execution on the same run, and the run ends applied with every
   operation written;
2. the run shows its progress marker and, per kind, the committed, uncertain and not reached
   operations;
3. a resume with another checksum is refused, and the error shows both checksums;
4. a resume records the actor, the time and the optional reason.

Each refusal of contracts/http-api.md is checked, and every request, accepted or refused, is
recorded in the run's audit history with operation `resume`. Positions are indexes in the
saved plan's stored order: position 5,999 is the 6,000th operation.
"""

# ruff: noqa: F811 - every API test takes the `service_api` fixture imported from `test_http_api`.

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, NoReturn, cast

import pytest

pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")
pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from infrahub_sync.account_roles import Role
from infrahub_sync.execution import RunResult
from infrahub_sync.plan.errors import OperationApplyFailedError, StaleDestinationIdError
from infrahub_sync.plan.models import ApplyRecord
from infrahub_sync.potenda import Potenda
from infrahub_sync.potenda.apply_progress import ApplyProgressLostError
from infrahub_sync.product_store import (
    ApplyProgress,
    AutomaticResume,
    AutomaticResumeState,
    ExecutionFinishWriteback,
    ExecutionMergeWriteback,
    LookupResult,
    MutationReceipt,
    PrefectExecutionLink,
    ProductProjection,
    ProductRun,
    local_product_projection,
)
from infrahub_sync.product_store.claim_proof import ReleaseClaim, current_claim_proof, verifier
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.app import create_app
from infrahub_sync.service.apply_progress import StoreApplyProgressObserver
from infrahub_sync.service.events import RUN_AUTOMATIC_RESUME_NOT_STARTED
from infrahub_sync.service.flow import resume_start_after, service_sync_run
from infrahub_sync.service.liveness import automatic_check_key, automatic_resume_key
from infrahub_sync.service.models import PlanOperationResource, PlanResource, PlanSummaryResource
from infrahub_sync.service.resume_view import apply_progress_view, run_resumes, uncertain_window
from infrahub_sync.service.service import (
    PLAN_ARTIFACT_ID,
    RunService,
    _PlanLayoutCache,  # noqa: PLC2701  # the cache under test
)
from infrahub_sync.service.settings import REQUIRE_APPROVAL_ENV
from tests.configuration.validation_packages import DESTINATION_CREDENTIAL, SOURCE_CREDENTIAL, package
from tests.helpers.stored_credentials import create_stored_credential_names
from tests.helpers.write_account import write_account
from tests.plan.artifact_fixtures import CONFIG_VERSION, operation_record, write_artifact
from tests.service.accounts import account_identifier, seed_accounts
from tests.service.execution_fixtures import bind_granting_guard
from tests.service.test_http_api import (
    _PLAN_WORKER_ID,
    ADMIN_TOKEN,
    OTHER_TOKEN,
    OWNER_TOKEN,
    _create,
    _FakeOrchestration,
    _registered_package,
    _settle_open_executions,
    service_api,  # noqa: F401 - the fixture is used by name.
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from httpx import Response

    from infrahub_sync.plan.models import PlannedOperation

_API = tuple["TestClient", ProductProjection, _FakeOrchestration]
_CHECKSUM = "c" * 64
_OTHER_CHECKSUM = "d" * 64
_TOTAL = 10_000
# Positions 0 to 6,499 are `BuiltinTag`, 6,500 to 9,999 `BuiltinStatus`: no kind boundary
# between the saved marker and the operation the worker stopped at.
_FIRST_KIND_COUNT = 6_500
# The 6,000th operation: the last one the saved marker names.
_MARKER = 5_999
# The worker stopped while dispatching the 6,201st operation.
_STOPPED_AT = 6_200
_WORKER_ID = "0f6f2d7e-3b7a-4c1e-9d55-6a1e2b3c4d5e"


def _kind(index: int) -> str:
    return "BuiltinTag" if index < _FIRST_KIND_COUNT else "BuiltinStatus"


def _operation_id(index: int) -> str:
    return f"op_{index:016x}"


def _plan_operations() -> list[tuple[str, str, str]]:
    return [(_operation_id(index), _kind(index), "create") for index in range(_TOTAL)]


# --- the Sync API ------------------------------------------------------------------------


def _publish_plan(projection: ProductProjection, run_id: str, *, total: int, left_out: int = 0) -> None:
    """Publish a review document of `total` operations over two kinds, as the plan worker does."""
    by_kind = {_kind(index): 0 for index in range(total)}
    for index in range(total):
        by_kind[_kind(index)] += 1
    plan = PlanResource(
        run_id=run_id,
        checksum=_CHECKSUM,
        checksum_ok=True,
        verification_notes=(),
        summary=PlanSummaryResource(
            by_action={"create": total},
            by_kind=by_kind,
            total=total,
            delete_operations_computed=True,
            deletes_not_executed=0,
            left_out=left_out,
            left_out_with_problem=min(left_out, 1),
            left_out_dependent=max(left_out - 1, 0),
            left_out_by_kind={"BuiltinTag": left_out} if left_out else {},
            problems=min(left_out, 1),
            problems_by_type={"wrong_value_type": 1} if left_out else {},
        ),
        operations=tuple(
            PlanOperationResource(
                operation_id=_operation_id(index),
                action="create",
                kind=_kind(index),
                identity={"name": f"node-{index}"},
                tier=0,
                payload={"name": f"node-{index}"},
                relationships=(),
            )
            for index in range(total)
        ),
    )
    projection.publish_artifact(
        run_id,
        artifact_id=PLAN_ARTIFACT_ID,
        kind="saved-plan-review",
        media_type="application/json",
        data=plan.model_dump_json().encode(),
    )


def _headers(key: str, token: str = OWNER_TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": key}


def _latest_flow_run_id(projection: ProductProjection, run_id: str) -> str:
    run = projection.lookup_run(run_id).value
    assert run is not None
    return run.prefect_executions[-1].flow_run_id


def _interrupted_run(  # noqa: PLR0913  # pylint: disable=too-many-arguments
    api: _API,
    *,
    total: int = _TOTAL,
    marker: int | None = _MARKER,
    left_out: int = 0,
    approve: bool = False,
    automatic_resume: bool = False,
) -> str:
    """A planned run whose apply saved `marker` and was then interrupted by the liveness monitor.

    With `automatic_resume`, the interruption inserts an automatic resume record that waits for
    the check, as the liveness reconciler does when the setting is on (spec 030).
    """
    client, projection, _orchestration = api
    run_id = _create(client).json()["run"]["run_id"]
    _publish_plan(projection, run_id, total=total, left_out=left_out)
    if approve:
        _finish_planned(projection, run_id)
    _settle_open_executions(projection, run_id)
    if approve:
        approved = client.post(
            f"/runs/{run_id}/approve", headers=_headers("approve-key"), json={"expected_checksum": _CHECKSUM}
        )
        assert approved.status_code == 200, approved.json()
    applied = client.post(
        f"/runs/{run_id}/apply",
        headers=_headers("apply-key"),
        json={"expected_checksum": _CHECKSUM, "confirm_writes": True, "confirm_left_out": bool(left_out)},
    )
    assert applied.status_code == 202, applied.json()
    flow_run_id = _latest_flow_run_id(projection, run_id)
    assert projection.claim_execution(run_id, flow_run_id, worker_id=_WORKER_ID)
    if marker is not None:
        assert (
            projection.record_apply_progress(
                run_id,
                flow_run_id,
                ApplyProgress(
                    position=marker,
                    operation_id=_operation_id(marker),
                    total=total,
                    saved_at=datetime(2026, 11, 12, 10, 15, tzinfo=timezone.utc),
                ),
            )
            == "saved"
        )
    now = datetime.now(timezone.utc)
    record = (
        AutomaticResume(
            run_id=run_id,
            interrupted_flow_run_id=flow_run_id,
            cause="rule-8",
            state="waiting-check",
            decided_at=now,
            updated_at=now,
        )
        if automatic_resume
        else None
    )
    assert projection.interrupt_execution(run_id, flow_run_id, automatic_resume=record)
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.reconciliation_required is True
    return run_id


def _finish_planned(projection: ProductProjection, run_id: str) -> None:
    """Finish the plan stage with phase `planned`, as its worker does, so the run can be approved."""
    flow_run_id = _latest_flow_run_id(projection, run_id)
    assert projection.claim_execution(run_id, flow_run_id, worker_id=_PLAN_WORKER_ID)
    assert projection.commit_claimed_execution(
        run_id,
        flow_run_id,
        worker_id=_PLAN_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=ExecutionFinishWriteback(
            phase="planned",
            outcome="planned",
            finished_at=datetime.now(timezone.utc),
            summary={"sync_name": "registered-inventory"},
            results={"plan": {"outcome": "planned"}},
        ),
    )


def _verified(api: _API, run_id: str) -> None:
    """Run `verify` on the run and finish it as its worker does when every check passed."""
    client, projection, _orchestration = api
    response = client.post(f"/runs/{run_id}/verify", headers=_headers(f"verify-{run_id}"), json={})
    assert response.status_code == 202, response.json()
    _settle_open_executions(projection, run_id)


def _resume(
    client: TestClient, run_id: str, key: str = "resume-key", token: str = OWNER_TOKEN, **body: object
) -> Response:
    request = {"expected_checksum": _CHECKSUM, "confirm_writes": True, **body}
    return client.post(f"/runs/{run_id}/resume", headers=_headers(key, token), json=request)


def _error_code(response: Response) -> str:
    return response.json()["error"]["code"]


def _resume_outcomes(projection: ProductProjection, run_id: str) -> list[str]:
    return [event.outcome for event in projection.audit_events(run_id) if event.operation == "resume"]


def _resume_submissions(orchestration: _FakeOrchestration) -> list[dict[str, object]]:
    return [parameters for parameters, _key in orchestration.submissions if parameters["stage"] == "resume"]


def test_an_interrupted_run_shows_its_marker_and_each_kinds_counts(service_api: _API) -> None:
    """Scenario 2: the progress marker and, per kind, committed, uncertain and not reached."""
    client, _projection, _orchestration = service_api
    run_id = _interrupted_run(service_api)

    body = client.get(f"/runs/{run_id}", headers={"Authorization": f"Bearer {OWNER_TOKEN}"}).json()

    progress = body["apply_progress"]
    assert progress["position"] == _MARKER
    assert progress["saved_at"].startswith("2026-11-12T10:15:00")
    assert progress["resumable"] is True
    assert progress["verify_required"] is True
    # Liveness ended the execution, so its worker recorded nothing about its last save attempt:
    # every operation after the marker is uncertain (research R11).
    assert progress["by_kind"] == [
        {"kind": "BuiltinTag", "committed": 6000, "uncertain": 500, "not_reached": 0},
        {"kind": "BuiltinStatus", "committed": 0, "uncertain": 3500, "not_reached": 0},
    ]
    assert body["resumes"] == []

    _verified(service_api, run_id)
    after = client.get(f"/runs/{run_id}", headers={"Authorization": f"Bearer {OWNER_TOKEN}"}).json()
    assert after["apply_progress"]["verify_required"] is False
    assert after["apply_progress"]["resumable"] is True


def test_a_run_that_never_started_a_write_has_no_progress_view(service_api: _API) -> None:
    client, projection, _orchestration = service_api
    run_id = _create(client).json()["run"]["run_id"]
    _publish_plan(projection, run_id, total=3)
    _settle_open_executions(projection, run_id)

    body = client.get(f"/runs/{run_id}", headers={"Authorization": f"Bearer {OWNER_TOKEN}"}).json()

    assert body["apply_progress"] is None
    assert body["resumes"] == []


@pytest.mark.parametrize("reason", ["resume after the worker restart", None], ids=["with-reason", "without-reason"])
def test_an_accepted_resume_adds_an_execution_and_records_actor_time_and_reason(
    service_api: _API, reason: str | None
) -> None:
    """Scenario 4, and FR-009: a new `resume` execution on the same run, starting after the marker."""
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)
    _verified(service_api, run_id)
    before = datetime.now(timezone.utc)

    response = _resume(client, run_id, reason=reason) if reason is not None else _resume(client, run_id)

    assert response.status_code == 202, response.json()
    body = response.json()
    assert body["run"]["run_id"] == run_id
    assert [entry["purpose"] for entry in body["orchestration"]] == ["plan", "apply", "verify", "resume"]
    assert body["apply_progress"]["position"] == _MARKER
    [resume] = body["resumes"]
    assert resume["actor"] == "owner"
    assert resume["reason"] == reason
    assert resume["start_after"] == _MARKER
    assert resume["outcome"] is None
    assert datetime.fromisoformat(resume["requested_at"]) >= before - timedelta(seconds=1)
    [parameters] = _resume_submissions(orchestration)
    assert parameters["run_id"] == run_id
    assert parameters["expected_checksum"] == _CHECKSUM
    assert parameters["confirm_writes"] is True
    assert "confirm_left_out" not in parameters
    assert _resume_outcomes(projection, run_id) == ["accepted"]
    events = [event for event in projection.audit_events(run_id) if event.operation == "resume"]
    assert [event.reason for event in events] == [reason]
    # The same run: no run was created by the resume.
    assert projection.lookup_run(run_id).value is not None


def test_a_resume_with_another_checksum_is_refused_and_names_both_checksums(service_api: _API) -> None:
    """Scenario 3."""
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)
    _verified(service_api, run_id)

    response = _resume(client, run_id, expected_checksum=_OTHER_CHECKSUM)

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "checksum-conflict"
    assert _OTHER_CHECKSUM in error["message"]
    assert _CHECKSUM in error["message"]
    assert _resume_submissions(orchestration) == []
    assert _resume_outcomes(projection, run_id) == ["refused-checksum"]


def test_a_resume_without_a_passed_verify_is_refused_with_verify_required(service_api: _API) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)

    response = _resume(client, run_id)

    assert response.status_code == 409
    assert _error_code(response) == "verify-required"
    assert _resume_submissions(orchestration) == []
    assert _resume_outcomes(projection, run_id) == ["refused-verify-required"]
    # Replaying the key replays the refusal, and records the replay.
    replay = _resume(client, run_id)
    assert replay.status_code == 409
    assert replay.json() == response.json()
    assert _resume_outcomes(projection, run_id) == ["refused-verify-required", "refused-verify-required"]


def test_a_resume_of_a_run_that_was_never_interrupted_is_refused_with_run_not_resumable(service_api: _API) -> None:
    client, projection, _orchestration = service_api
    run_id = _create(client).json()["run"]["run_id"]
    _publish_plan(projection, run_id, total=3)
    _settle_open_executions(projection, run_id)

    response = _resume(client, run_id)

    assert response.status_code == 409
    assert _error_code(response) == "run-not-resumable"
    assert "no interrupted write" in response.json()["error"]["message"]
    assert _resume_outcomes(projection, run_id) == ["refused-run-not-resumable"]


def test_a_resume_of_a_cancelled_run_is_refused_with_run_not_resumable(service_api: _API) -> None:
    client, projection, orchestration = service_api
    version = client.app.state.run_binding
    run_id = "20261112T0900-0badc0de"
    projection.create_run(
        ProductRun(
            run_id=run_id,
            operation="plan",
            configuration_reference=f"{version.config_id}@{version.registry_version}",
            config_id=version.config_id,
            registry_version=version.registry_version,
            package_checksum=version.package_checksum,
            actor=account_identifier(projection, "owner"),
            started_at=datetime.now(timezone.utc),
            phase="cancelled",
        )
    )

    response = _resume(client, run_id)

    assert response.status_code == 409
    assert _error_code(response) == "run-not-resumable"
    assert "cancelled" in response.json()["error"]["message"]
    assert _resume_submissions(orchestration) == []


def test_a_second_resume_while_the_first_is_unfinished_is_refused_with_run_execution_conflict(
    service_api: _API,
) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)
    _verified(service_api, run_id)
    assert _resume(client, run_id, key="resume-1").status_code == 202

    response = _resume(client, run_id, key="resume-2")

    assert response.status_code == 409
    assert _error_code(response) == "run-execution-conflict"
    assert len(_resume_submissions(orchestration)) == 1
    assert _resume_outcomes(projection, run_id) == ["accepted", "refused-run-execution-conflict"]


def test_replaying_the_same_key_returns_the_accepted_resume_and_submits_once(service_api: _API) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)
    _verified(service_api, run_id)

    first = _resume(client, run_id, reason="resume")
    second = _resume(client, run_id, reason="resume")

    assert (first.status_code, second.status_code) == (202, 202)
    assert second.json() == first.json()
    assert len(_resume_submissions(orchestration)) == 1
    assert _resume_outcomes(projection, run_id) == ["accepted", "replayed"]


def test_a_resume_without_confirm_writes_is_refused(service_api: _API) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)
    _verified(service_api, run_id)

    response = _resume(client, run_id, confirm_writes=False)

    assert response.status_code == 409
    assert _error_code(response) == "confirmation-required"
    assert _resume_submissions(orchestration) == []
    assert _resume_outcomes(projection, run_id) == ["refused-confirmation"]


def test_a_resume_of_a_plan_that_leaves_out_records_needs_the_confirmation(service_api: _API) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api, total=20, marker=9, left_out=4)
    _verified(service_api, run_id)

    refused = _resume(client, run_id, key="resume-unconfirmed")
    accepted = _resume(client, run_id, key="resume-confirmed", confirm_left_out=True)

    assert refused.status_code == 409
    assert _error_code(refused) == "left-out-confirmation-required"
    assert refused.json()["error"]["left_out"] == 4
    assert accepted.status_code == 202, accepted.json()
    [parameters] = _resume_submissions(orchestration)
    assert parameters["confirm_left_out"] is True
    assert _resume_outcomes(projection, run_id) == ["refused-left-out-not-confirmed", "accepted"]


def test_a_site_that_requires_approval_refuses_a_resume_of_a_run_with_no_approval(
    service_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)
    _verified(service_api, run_id)
    monkeypatch.setenv(REQUIRE_APPROVAL_ENV, "true")

    response = _resume(client, run_id)

    assert response.status_code == 409
    assert _error_code(response) == "approval-required"
    assert _resume_submissions(orchestration) == []
    assert _resume_outcomes(projection, run_id) == ["refused-approval-required"]


def test_a_site_that_requires_approval_refuses_a_resume_of_another_checksum_than_the_approved_one(
    service_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, projection, _orchestration = service_api
    run_id = _interrupted_run(service_api, approve=True)
    _verified(service_api, run_id)
    monkeypatch.setenv(REQUIRE_APPROVAL_ENV, "true")

    # The approval check comes before the checksum check, as for `apply`.
    refused = _resume(client, run_id, key="resume-other", expected_checksum=_OTHER_CHECKSUM)
    accepted = _resume(client, run_id, key="resume-approved")

    assert refused.status_code == 409
    assert _error_code(refused) == "approval-checksum-mismatch"
    assert accepted.status_code == 202, accepted.json()
    assert _resume_outcomes(projection, run_id) == ["refused-approval-required", "accepted"]


def _approve(client: TestClient, run_id: str, key: str = "approve-after-interruption", **body: object) -> Response:
    request = {"expected_checksum": _CHECKSUM, **body}
    return client.post(f"/runs/{run_id}/approve", headers=_headers(key), json=request)


@pytest.mark.parametrize("operation", ["apply", "sync"])
def test_an_interrupted_run_that_was_never_approved_is_approved_and_then_resumed(
    service_api: _API, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """Spec 016 FR-019: the approval-required refusal names `approve`, and `approve` accepts the run."""
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api) if operation == "apply" else _interrupted_sync_run(service_api)
    _verified(service_api, run_id)
    monkeypatch.setenv(REQUIRE_APPROVAL_ENV, "true")

    refused = _resume(client, run_id, key="resume-unapproved")
    approved = _approve(client, run_id)
    accepted = _resume(client, run_id, key="resume-approved")

    assert refused.status_code == 409
    assert _error_code(refused) == "approval-required"
    assert f"infrahub-sync approve {run_id} --expected-checksum {_CHECKSUM}" in refused.json()["error"]["message"]
    assert approved.status_code == 200, approved.json()
    assert approved.json()["run"]["approval"]["plan_checksum"] == _CHECKSUM
    assert approved.json()["run"]["phase"] == "interrupted"
    assert accepted.status_code == 202, accepted.json()
    assert len(_resume_submissions(orchestration)) == 1
    assert _resume_outcomes(projection, run_id) == ["refused-approval-required", "accepted"]


def test_an_approval_of_an_interrupted_run_needs_the_checksum_of_its_saved_plan(service_api: _API) -> None:
    client, projection, _orchestration = service_api
    run_id = _interrupted_run(service_api)

    response = _approve(client, run_id, expected_checksum=_OTHER_CHECKSUM)

    assert response.status_code == 409
    assert _error_code(response) == "checksum-mismatch"
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.approval is None


def test_an_approval_recorded_before_the_interruption_stays_valid_for_the_resume(
    service_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second approval is refused with the existing one, which still admits the resume."""
    client, projection, _orchestration = service_api
    run_id = _interrupted_run(service_api, approve=True)
    _verified(service_api, run_id)
    monkeypatch.setenv(REQUIRE_APPROVAL_ENV, "true")

    again = _approve(client, run_id)
    accepted = _resume(client, run_id)

    assert again.status_code == 409
    assert _error_code(again) == "already-approved"
    assert again.json()["error"]["details"]["approval"]["plan_checksum"] == _CHECKSUM
    assert accepted.status_code == 202, accepted.json()
    assert _resume_outcomes(projection, run_id) == ["accepted"]


def test_an_interrupted_run_is_not_approvable_while_its_verify_runs(service_api: _API) -> None:
    client, projection, _orchestration = service_api
    run_id = _interrupted_run(service_api)
    verify = client.post(f"/runs/{run_id}/verify", headers=_headers("verify-running"), json={})
    assert verify.status_code == 202, verify.json()

    response = _approve(client, run_id)

    assert response.status_code == 409
    assert _error_code(response) == "run-not-approvable"
    assert "a verify execution is in progress" in response.json()["error"]["message"]
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.approval is None


def test_a_resumed_run_that_ended_applied_is_not_approvable(service_api: _API) -> None:
    """Approval accepts only a planned or a resumable run; an applied run is neither."""
    client, projection, _orchestration = service_api
    run_id = _create(client).json()["run"]["run_id"]
    _publish_plan(projection, run_id, total=_TOTAL)
    _finish_planned(projection, run_id)
    applied = client.post(
        f"/runs/{run_id}/apply",
        headers=_headers("apply-to-end"),
        json={"expected_checksum": _CHECKSUM, "confirm_writes": True},
    )
    assert applied.status_code == 202, applied.json()
    flow_run_id = _latest_flow_run_id(projection, run_id)
    assert projection.claim_execution(run_id, flow_run_id, worker_id=_WORKER_ID)
    assert projection.commit_claimed_execution(
        run_id,
        flow_run_id,
        worker_id=_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=ExecutionFinishWriteback(
            phase="applied",
            outcome="applied",
            finished_at=datetime.now(timezone.utc),
            summary={"sync_name": "registered-inventory"},
            results={},
        ),
    )

    response = _approve(client, run_id)

    assert response.status_code == 409
    assert _error_code(response) == "run-not-approvable"
    assert "'applied'" in response.json()["error"]["message"]


def test_viewer_cannot_resume_and_administrator_can(service_api: _API) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)
    _verified(service_api, run_id)

    forbidden = _resume(client, run_id, key="other-key", token=OTHER_TOKEN)
    accepted = _resume(client, run_id, key="admin-key", token=ADMIN_TOKEN)

    assert forbidden.status_code == 403
    assert _error_code(forbidden) == "forbidden"
    assert accepted.status_code == 202, accepted.json()
    assert accepted.json()["resumes"][0]["actor"] == "admin"
    assert len(_resume_submissions(orchestration)) == 1
    assert _resume_outcomes(projection, run_id) == ["refused-authorization", "accepted"]


# --- an interrupted `sync` run (user story 3, FR-017) ----------------------------------------


def _sync_run(api: _API) -> tuple[str, str]:
    """A confirmed `sync` run whose worker has claimed its one execution, of purpose `sync`."""
    client, projection, _orchestration = api
    version = client.app.state.run_binding
    created = client.post(
        "/runs",
        headers=_headers("sync-key"),
        json={
            "operation": "sync",
            "config_id": version.config_id,
            "registry_version": version.registry_version,
            "confirm_writes": True,
            "reason": "unattended sync",
        },
    )
    assert created.status_code == 202, created.json()
    run_id = created.json()["run"]["run_id"]
    flow_run_id = _latest_flow_run_id(projection, run_id)
    assert projection.claim_execution(run_id, flow_run_id, worker_id=_WORKER_ID)
    return run_id, flow_run_id


def _interrupted_sync_run(api: _API) -> str:
    """A `sync` run that saved its plan, saved a marker in its apply part, and was then interrupted."""
    _client, projection, _orchestration = api
    run_id, flow_run_id = _sync_run(api)
    # The `sync` stage publishes its plan, with its checksum, before its apply part (research R9).
    _publish_plan(projection, run_id, total=_TOTAL)
    assert (
        projection.record_apply_progress(
            run_id,
            flow_run_id,
            ApplyProgress(
                position=_MARKER,
                operation_id=_operation_id(_MARKER),
                total=_TOTAL,
                saved_at=datetime(2026, 11, 12, 10, 15, tzinfo=timezone.utc),
            ),
        )
        == "saved"
    )
    assert projection.interrupt_execution(run_id, flow_run_id)
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.reconciliation_required is True
    return run_id


def test_an_interrupted_sync_run_resumes_from_its_marker_with_the_checksum_of_its_saved_plan(
    service_api: _API,
) -> None:
    """Scenario 1 of user story 3: the same resume as an apply, and no new plan stage."""
    client, projection, orchestration = service_api
    run_id = _interrupted_sync_run(service_api)
    _verified(service_api, run_id)

    response = _resume(client, run_id, reason="resume the unattended sync")

    assert response.status_code == 202, response.json()
    body = response.json()
    assert [entry["purpose"] for entry in body["orchestration"]] == ["sync", "verify", "resume"]
    assert body["apply_progress"]["position"] == _MARKER
    [resume] = body["resumes"]
    assert (resume["start_after"], resume["reason"]) == (_MARKER, "resume the unattended sync")
    [parameters] = _resume_submissions(orchestration)
    assert parameters["expected_checksum"] == _CHECKSUM
    assert parameters["confirm_writes"] is True
    # Only the `sync`, its `verify` and the resume were submitted: no plan stage.
    assert [submitted["stage"] for submitted, _key in orchestration.submissions] == ["sync", "verify", "resume"]
    assert _resume_outcomes(projection, run_id) == ["accepted"]


def test_a_sync_run_resume_with_another_checksum_than_its_saved_plans_is_refused(service_api: _API) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_sync_run(service_api)
    _verified(service_api, run_id)

    response = _resume(client, run_id, expected_checksum=_OTHER_CHECKSUM)

    assert response.status_code == 409
    assert _error_code(response) == "checksum-conflict"
    assert _resume_submissions(orchestration) == []
    assert _resume_outcomes(projection, run_id) == ["refused-checksum"]


def test_a_sync_run_that_failed_in_its_plan_part_is_refused_with_run_not_resumable(service_api: _API) -> None:
    """A `sync` that stopped before any write never requires reconciliation, and saved no plan."""
    client, projection, orchestration = service_api
    run_id, flow_run_id = _sync_run(service_api)
    # What the worker records for a failure before any dispatch: `failed`, not `ambiguous`.
    assert projection.commit_claimed_execution(
        run_id,
        flow_run_id,
        worker_id=_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="failed",
        terminal_outcome="failed",
        writeback=ExecutionFinishWriteback(
            phase="sync-failed",
            outcome="failed",
            finished_at=datetime.now(timezone.utc),
            summary={"failed_stage": "sync"},
            results={"sync_failure": {"error_type": "AdapterLoadError"}},
        ),
    )
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.reconciliation_required is False

    response = _resume(client, run_id)

    assert response.status_code == 409, response.json()
    assert _error_code(response) == "run-not-resumable"
    assert _resume_submissions(orchestration) == []
    assert _resume_outcomes(projection, run_id) == ["refused-run-not-resumable"]


def _sync_run_killed_while_planning(api: _API) -> str:
    """A `sync` run whose worker liveness ended before the worker saved a plan."""
    _client, projection, _orchestration = api
    run_id, flow_run_id = _sync_run(api)
    assert projection.interrupt_execution(run_id, flow_run_id)
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    # Liveness cannot tell the plan part from the apply part, and a worker it ended can still
    # publish its plan and write afterwards, so the flag stays set (research R14).
    assert stored.reconciliation_required is True
    return run_id


def test_a_sync_run_killed_before_it_saved_a_plan_is_not_resumable(service_api: _API) -> None:
    """The progress view of a `sync` killed in its plan part says it is not resumable."""
    client, _projection, _orchestration = service_api
    run_id = _sync_run_killed_while_planning(service_api)

    body = client.get(f"/runs/{run_id}", headers={"Authorization": f"Bearer {OWNER_TOKEN}"}).json()

    progress = body["apply_progress"]
    assert progress["resumable"] is False
    assert progress["verify_required"] is False
    assert progress["by_kind"] == []


def test_a_resume_of_a_sync_run_killed_before_it_saved_a_plan_is_refused_and_recorded(service_api: _API) -> None:
    client, projection, orchestration = service_api
    run_id = _sync_run_killed_while_planning(service_api)

    response = _resume(client, run_id)

    assert response.status_code == 409, response.json()
    assert _error_code(response) == "run-not-resumable"
    message = response.json()["error"]["message"]
    assert "saved no plan" in message
    assert "`plan` or `sync`" in message
    assert _resume_submissions(orchestration) == []
    assert _resume_outcomes(projection, run_id) == ["refused-run-not-resumable"]


def test_a_verify_of_a_sync_run_killed_before_it_saved_a_plan_is_refused_with_run_execution_conflict(
    service_api: _API,
) -> None:
    client, projection, orchestration = service_api
    run_id = _sync_run_killed_while_planning(service_api)

    response = client.post(f"/runs/{run_id}/verify", headers=_headers("verify-no-plan"), json={})

    assert response.status_code == 409, response.json()
    assert _error_code(response) == "run-execution-conflict"
    assert [submitted["stage"] for submitted, _key in orchestration.submissions] == ["sync"]
    outcomes = [event.outcome for event in projection.audit_events(run_id) if event.operation == "verify"]
    assert outcomes == ["refused-run-execution-conflict"]


def test_reading_a_run_twice_reads_its_saved_plan_once(service_api: _API, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every `--wait` poll reads the run; the plan's layout is read once per run and plan (research R14)."""
    client, projection, _orchestration = service_api
    # The `sync` run was created before its plan existed, so no response has read the plan yet.
    run_id = _interrupted_sync_run(service_api)
    reads: list[str] = []
    lookup = projection.lookup_artifact

    def counting_lookup(read_run_id: str, artifact_id: str) -> object:
        reads.append(artifact_id)
        return lookup(read_run_id, artifact_id)

    monkeypatch.setattr(projection, "lookup_artifact", counting_lookup)
    headers = {"Authorization": f"Bearer {OWNER_TOKEN}"}

    first = client.get(f"/runs/{run_id}", headers=headers).json()
    second = client.get(f"/runs/{run_id}", headers=headers).json()

    assert reads.count(PLAN_ARTIFACT_ID) == 1
    assert second["apply_progress"] == first["apply_progress"]
    assert first["apply_progress"]["by_kind"][0]["committed"] == _MARKER + 1


def test_a_plan_that_cannot_be_read_is_logged_with_its_error_class_only(
    service_api: _API, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    client, projection, _orchestration = service_api
    run_id = _interrupted_sync_run(service_api)
    monkeypatch.setattr(projection, "lookup_artifact", lambda *_args: LookupResult(None, "provider-unavailable"))

    with caplog.at_level(logging.WARNING, logger="infrahub_sync.service.service"):
        body = client.get(f"/runs/{run_id}", headers={"Authorization": f"Bearer {OWNER_TOKEN}"}).json()

    assert body["apply_progress"]["by_kind"] == []
    [record] = [record for record in caplog.records if run_id in record.getMessage()]
    assert "ServiceAPIError" in record.getMessage()
    assert "cannot be retrieved" not in record.getMessage()


def test_a_verify_of_a_sync_stopped_after_its_plan_still_reads_the_plan_first(
    service_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A `sync` that gave back its write admission is not resumable, but its `verify` still checks the plan."""
    client, projection, orchestration = service_api
    run_id, flow_run_id = _sync_run(service_api)
    _publish_plan(projection, run_id, total=3, left_out=1)
    # What the worker records when the `sync` stops for its left-out records (spec 007 FR-012).
    assert projection.commit_claimed_execution(
        run_id,
        flow_run_id,
        worker_id=_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=ExecutionFinishWriteback(
            phase="planned",
            outcome="planned",
            finished_at=datetime.now(timezone.utc),
            summary={"sync_name": "registered-inventory"},
            results={"sync": {"outcome": "planned"}},
            release_write_admission=True,
        ),
    )
    monkeypatch.setattr(projection, "lookup_artifact", lambda *_args: LookupResult(None, "provider-unavailable"))

    response = client.post(f"/runs/{run_id}/verify", headers=_headers("verify-stopped-sync"), json={})

    assert response.status_code == 503, response.json()
    assert _error_code(response) == "plan-unavailable"
    assert [submitted["stage"] for submitted, _key in orchestration.submissions] == ["sync"]


def test_a_resume_whose_plan_cannot_be_read_is_refused_and_recorded(
    service_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)
    _verified(service_api, run_id)
    monkeypatch.setattr(projection, "lookup_artifact", lambda *_args: LookupResult(None, "provider-unavailable"))

    response = _resume(client, run_id)

    assert response.status_code == 503, response.json()
    assert _error_code(response) == "plan-unavailable"
    assert _resume_submissions(orchestration) == []
    assert _resume_outcomes(projection, run_id) == ["refused-plan-unavailable"]


def test_the_plan_layout_cache_drops_the_least_recently_read_run_and_skips_a_plan_over_its_bound() -> None:
    cache = _PlanLayoutCache(max_operations=4)
    first = (("op-1", "BuiltinTag", "create"), ("op-2", "BuiltinTag", "create"))
    second = (("op-3", "BuiltinTag", "create"), ("op-4", "BuiltinTag", "update"))
    third = (("op-5", "BuiltinStatus", "delete"), ("op-6", "BuiltinStatus", "create"))
    cache.put(("run-1", "a"), first)
    cache.put(("run-2", "b"), second)
    assert cache.get(("run-1", "a")) == first

    cache.put(("run-3", "c"), third)

    assert cache.get(("run-2", "b")) is None
    assert cache.get(("run-1", "a")) == first
    assert cache.get(("run-3", "c")) == third
    cache.put(("run-4", "d"), first + second + third)
    assert cache.get(("run-4", "d")) is None
    assert cache.get(("run-1", "a")) == first


# --- the uncertain window (critique E3) -----------------------------------------------------


@pytest.mark.parametrize(
    ("position", "failed_index", "last_save_failed", "expected"),
    [
        # The failing operation is known: through it.
        (5_999, 6_200, False, range(6_000, 6_201)),
        # Unknown, and the last save succeeded: the next 500.
        (5_999, None, False, range(6_000, 6_500)),
        # Unknown, and the last save failed: every remaining operation.
        (5_999, None, True, range(6_000, 10_000)),
        # Nothing saved: from the first operation.
        (None, None, False, range(500)),
        # Near the end of the plan the window stops at the last operation.
        (9_800, None, False, range(9_801, 10_000)),
    ],
    ids=["failing-operation-known", "last-save-succeeded", "last-save-failed", "nothing-saved", "near-the-end"],
)
def test_the_uncertain_window(
    position: int | None,
    failed_index: int | None,
    last_save_failed: bool,  # noqa: FBT001 - a parametrized case, not a flag
    expected: range,
) -> None:
    writes = [True] * _TOTAL
    assert uncertain_window(position, writes, failed_index=failed_index, last_save_failed=last_save_failed) == expected


@pytest.mark.parametrize(
    ("writes", "expected"),
    [
        # Every second operation is a recorded delete, which is never dispatched, so 500 commits
        # span 999 positions after the marker (review item 4).
        ([True, False] * 1_000, range(10, 1_009)),
        # Recorded deletes after the 500th commit are not part of the window.
        ([True] * 510 + [False] * 10, range(10, 510)),
        # Fewer than 500 commits remain: the window runs to the end of the plan.
        ([True] * 20 + [False] * 5, range(10, 25)),
    ],
    ids=["interleaved-deletes", "deletes-after-the-500th-commit", "few-commits-left"],
)
def test_the_window_after_a_successful_save_counts_500_commits_not_positions(
    writes: list[bool], expected: range
) -> None:
    assert uncertain_window(9, writes, failed_index=None, last_save_failed=False) == expected


# --- the worker and the engine ----------------------------------------------------------------


def _receipt(projection: ProductProjection, run_id: str, name: str, operation: str) -> MutationReceipt:
    now = datetime.now(timezone.utc)
    return MutationReceipt(
        receipt_id=f"m-{name}",
        actor=write_account(projection),
        key_digest=sha256(f"{name}:{run_id}".encode()).hexdigest(),
        operation=operation,
        target_run_id=run_id,
        request_fingerprint=sha256(f"{operation}:{name}".encode()).hexdigest(),
        reason=None,
        resource_id=run_id,
        run_id=run_id,
        prefect_key=sha256(f"prefect:{name}".encode()).hexdigest(),
        created_at=now,
        updated_at=now,
    )


def _start(
    projection: ProductProjection, run_id: str, receipt: MutationReceipt, purpose: str, *, claim: bool = True
) -> str:
    """Append, answer and claim the receipt's execution, as the Sync API and the worker do."""
    flow_run_id = f"flow-{receipt.receipt_id}"
    projection.add_prefect_execution(
        run_id,
        PrefectExecutionLink(flow_run_id=flow_run_id, purpose=purpose, attempt=1),
        receipt_id=receipt.receipt_id,
        allocate_attempt=True,
    )
    projection.complete_mutation(
        receipt.receipt_id, response_status=202, response_body={"accepted": True}, flow_run_id=flow_run_id
    )
    if claim:
        assert projection.claim_execution(run_id, flow_run_id, worker_id=_WORKER_ID)
    return flow_run_id


def _store_run(tmp_path: Path, run_id: str) -> ProductProjection:
    projection = local_product_projection(tmp_path / "store")
    version = projection.create_configuration(package())
    projection.create_run(
        ProductRun(
            run_id=run_id,
            operation="plan",
            configuration_reference=f"{version.config_id}@{version.registry_version}",
            config_id=version.config_id,
            registry_version=version.registry_version,
            package_checksum=version.package_checksum,
            actor="owner",
            started_at=datetime.now(timezone.utc),
            phase="accepted",
            summary={"sync_name": "inventory"},
        )
    )
    # The plan stage publishes its review document before any write.
    _publish_plan(projection, run_id, total=3)
    return projection


def _admit_apply(projection: ProductProjection, run_id: str, purpose: str = "apply") -> str:
    """Admit and claim the run's write execution: an `apply`, or a `sync` (user story 3)."""
    reserved, _created = projection.reserve_mutation(_receipt(projection, run_id, purpose, purpose), admit_write=True)
    assert reserved.state == "reserved"
    return _start(projection, run_id, reserved, purpose)


def _pass_verify(projection: ProductProjection, run_id: str) -> None:
    reserved, _created = projection.reserve_mutation(_receipt(projection, run_id, "verify", "verify"))
    assert reserved.state == "reserved"
    flow_run_id = _start(projection, run_id, reserved, "verify")
    assert projection.commit_claimed_execution(
        run_id,
        flow_run_id,
        worker_id=_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=ExecutionMergeWriteback(results={"verification": {"outcome": "verified"}}),
    )


def _admit_resume(projection: ProductProjection, run_id: str, name: str = "resume", *, claim: bool = True) -> str:
    reserved, _created = projection.reserve_resume(run_id, _receipt(projection, run_id, name, "resume"))
    assert reserved.state == "reserved", reserved.response_body
    return _start(projection, run_id, reserved, "resume", claim=claim)


class _KillableDestination:
    """A destination that writes each operation, and whose worker is stopped at one position.

    `written` holds every dispatch, so a repeated write shows twice. At `stop_at` the liveness
    monitor ends the execution first, then the worker stops: the late marker save is refused.
    """

    def __init__(self, *, stop_at: int | None = None, on_stop: Callable[[], None] | None = None) -> None:
        self.written: list[str] = []
        self._stop_at = stop_at
        self._on_stop = on_stop

    def new_peer_resolver(self) -> object:  # noqa: PLR6301
        return object()

    def apply_planned_operation(self, *, operation: PlannedOperation, peers: object) -> str:
        del peers
        # The plan holds no delete, so the number of dispatches so far is the operation's position.
        if len(self.written) == self._stop_at:
            assert self._on_stop is not None
            self._on_stop()
            raise KeyboardInterrupt
        self.written.append(operation.operation_id)
        return "node"


class _Ownership:
    def before_operation(self) -> None:
        pass

    def after_final_operation(self) -> None:
        pass


def _write_plan(run_directory: Path, run_id: str) -> list[str]:
    records = [operation_record(kind=_kind(index), identity={"name": f"node-{index}"}) for index in range(_TOTAL)]
    write_artifact(run_directory, records, run_id=run_id, source_snapshot=[])
    return [str(record["operation_id"]) for record in records]


def _engine(run_directory: Path, run_id: str, destination: object) -> Potenda:
    return Potenda(
        source=SimpleNamespace(top_level=[]),  # ty: ignore[invalid-argument-type]
        destination=destination,  # ty: ignore[invalid-argument-type]
        config=None,  # ty: ignore[invalid-argument-type]
        top_level=["BuiltinTag"],
        run_dir=run_directory,
        run_id=run_id,
    )


def test_an_interrupted_apply_resumes_after_its_marker_and_the_run_ends_applied(tmp_path: Path) -> None:  # noqa: PLR0914 - one scenario, end to end
    """Scenario 1, against the store and the engine with a fake destination.

    The apply saves its marker every 500 commits, so the last saved position is 5,999. The
    worker stops at 6,200: operations 6,000 to 6,199 are written but not saved. The resume
    starts after 5,999, so it writes 6,000 to 9,999 once more or for the first time, and the
    destination ends with every operation of the plan.
    """
    run_id = "20261112T1000-aa11bb22"
    run_directory = tmp_path / "plan" / run_id
    run_directory.mkdir(parents=True)
    plan_ids = _write_plan(run_directory, run_id)
    projection = _store_run(tmp_path, run_id)
    apply_flow_run_id = _admit_apply(projection, run_id)

    def stop_worker() -> None:
        assert projection.interrupt_execution(run_id, apply_flow_run_id)

    first = _KillableDestination(stop_at=_STOPPED_AT, on_stop=stop_worker)
    with pytest.raises(KeyboardInterrupt):
        _engine(run_directory, run_id, first).apply_plan(
            config_version=CONFIG_VERSION,
            ownership=_Ownership(),
            progress=StoreApplyProgressObserver(projection, run_id, apply_flow_run_id, total=_TOTAL, clock=lambda: 0.0),
        )
    assert len(first.written) == _STOPPED_AT
    interrupted = projection.lookup_run(run_id).value
    assert interrupted is not None
    assert interrupted.reconciliation_required is True
    assert interrupted.prefect_executions[-1].apply_progress is not None
    assert interrupted.prefect_executions[-1].apply_progress.position == _MARKER
    operations = [(operation_id, _kind(index), "create") for index, operation_id in enumerate(plan_ids)]
    view = apply_progress_view(interrupted, operations)
    assert view is not None
    # The worker was stopped without recording how its apply ended, so its last save is not
    # known to have succeeded: every operation after the marker is uncertain (research R11).
    assert [(entry.kind, entry.committed, entry.uncertain, entry.not_reached) for entry in view.by_kind] == [
        ("BuiltinTag", 6000, 500, 0),
        ("BuiltinStatus", 0, 3500, 0),
    ]

    _pass_verify(projection, run_id)
    resume_flow_run_id = _admit_resume(projection, run_id)
    start_after = resume_start_after(projection, run_id)
    assert start_after == _MARKER
    second = _KillableDestination()
    engine = _engine(run_directory, run_id, second)
    record = engine.apply_plan(
        config_version=CONFIG_VERSION,
        ownership=_Ownership(),
        progress=StoreApplyProgressObserver(
            projection, run_id, resume_flow_run_id, total=_TOTAL, start_after=start_after, clock=lambda: 0.0
        ),
        start_after=start_after,
    )
    assert projection.commit_claimed_execution(
        run_id,
        resume_flow_run_id,
        worker_id=_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=ExecutionFinishWriteback(
            phase="applied", outcome="applied", finished_at=datetime.now(timezone.utc), summary={}, results={}
        ),
    )

    # The resume wrote operations 6,001 to 10,000 (positions 6,000 to 9,999) and nothing before.
    assert second.written == plan_ids[_MARKER + 1 :]
    assert record.applied_operations == tuple(plan_ids[_MARKER + 1 :])
    # The run's counts cover the whole plan: the operations before the marker were written by the
    # interrupted apply (research R6).
    assert engine.last_applied_plan_action_counts == {"create": _TOTAL, "update": 0, "delete": 0}
    assert record.operations_written == _TOTAL
    # Every operation of the plan reached the destination; 6,000 to 6,199 were written twice.
    assert set(first.written) | set(second.written) == set(plan_ids)
    applied = projection.lookup_run(run_id).value
    assert applied is not None
    assert (applied.phase, applied.reconciliation_required) == ("applied", False)
    assert [link.purpose for link in applied.prefect_executions] == ["apply", "verify", "resume"]
    resume_marker = applied.prefect_executions[-1].apply_progress
    assert resume_marker is not None
    assert (resume_marker.start_after, resume_marker.position) == (_MARKER, _TOTAL - 1)
    # The resume's own entry keeps its own count: positions 6,000 to 9,999, from its last marker.
    [resume_entry] = run_resumes(applied, lambda _link: None, operations)
    assert (resume_entry.start_after, resume_entry.operations_written) == (_MARKER, _TOTAL - _MARKER - 1)
    # No count without the plan; and a resume that succeeded wrote its whole tail, even when its
    # last marker save failed (FR-003).
    unsaved = applied.model_copy(
        update={
            "prefect_executions": (
                *applied.prefect_executions[:-1],
                applied.prefect_executions[-1].model_copy(update={"apply_progress": None}),
            )
        }
    )
    assert (
        run_resumes(applied, lambda _link: None)[0].operations_written,
        run_resumes(unsaved, lambda _link: None, operations)[0].operations_written,
    ) == (None, _TOTAL - _MARKER - 1)
    final_view = apply_progress_view(applied, operations)
    assert final_view is not None
    assert final_view.resumable is False
    assert [(entry.committed, entry.uncertain, entry.not_reached) for entry in final_view.by_kind] == [
        (6500, 0, 0),
        (3500, 0, 0),
    ]


class _StopAtOperation:
    """A destination that writes every operation up to `stop_at`, and is stopped at that operation."""

    def __init__(self, stop_at: str | None = None) -> None:
        self.written: list[str] = []
        self._stop_at = stop_at

    def new_peer_resolver(self) -> object:  # noqa: PLR6301
        return object()

    def apply_planned_operation(self, *, operation: PlannedOperation, peers: object) -> str:
        del peers
        if operation.operation_id == self._stop_at:
            raise KeyboardInterrupt
        self.written.append(operation.operation_id)
        return "node"


def _plan_with_deletes(run_directory: Path, run_id: str) -> list[tuple[str, str]]:
    """Ten operations; positions 1 and 7 are recorded deletes, so a resume after 4 starts past one of them."""
    records = [
        operation_record(action="delete" if index in {1, 7} else "create", identity={"name": f"node-{index}"})
        for index in range(10)
    ]
    write_artifact(run_directory, records, run_id=run_id, source_snapshot=[])
    return [(str(record["operation_id"]), str(record["action"])) for record in records]


def test_a_resume_counts_every_operation_the_run_wrote_not_only_its_own(tmp_path: Path) -> None:
    """The record and the counts of a resume describe the whole run (spec 016 FR-016, research R6).

    The resume starts after position 4. Positions 0, 2, 3 and 4 are creates an earlier execution
    committed; position 1 is a recorded delete, which is never written, so it is not counted.
    """
    run_id = "20261113T0900-cc33dd44"
    run_directory = tmp_path / "plan" / run_id
    run_directory.mkdir(parents=True)
    plan = _plan_with_deletes(run_directory, run_id)
    ids = [operation_id for operation_id, _action in plan]

    engine = _engine(run_directory, run_id, _StopAtOperation())
    record = engine.apply_plan(config_version=CONFIG_VERSION, ownership=_Ownership(), start_after=4)

    # This execution's own record still lists only what it dispatched or recorded.
    assert record.applied_operations == (ids[5], ids[6], ids[8], ids[9])
    assert record.skipped_delete_operations == (ids[7],)
    # Four creates committed before the resume, four by it: the run wrote 8 of its 10 operations.
    assert record.operations_written == 8
    # The run's summary is the whole plan's, as for an apply that was never interrupted.
    assert engine.last_applied_plan_action_counts == {"create": 8, "update": 0, "delete": 2}


def test_a_stopped_resume_counts_the_operations_written_before_it(tmp_path: Path) -> None:
    run_id = "20261113T0930-ee55ff66"
    run_directory = tmp_path / "plan" / run_id
    run_directory.mkdir(parents=True)
    ids = [operation_id for operation_id, _action in _plan_with_deletes(run_directory, run_id)]

    with pytest.raises(KeyboardInterrupt) as stopped:
        _engine(run_directory, run_id, _StopAtOperation(stop_at=ids[6])).apply_plan(
            config_version=CONFIG_VERSION, ownership=_Ownership(), start_after=4
        )

    record = stopped.value.apply_record  # ty: ignore[unresolved-attribute]
    assert isinstance(record, ApplyRecord)
    assert record.applied_operations == (ids[5],)
    assert record.failed_operation == ids[6]
    # Positions 0, 2, 3 and 4 before the resume, and position 5 by it; the delete at 1 is not a write.
    assert (record.operations_written, record.operations_total) == (5, 10)


def test_a_first_apply_counts_only_what_it_wrote(tmp_path: Path) -> None:
    run_id = "20261113T1000-aa66bb77"
    run_directory = tmp_path / "plan" / run_id
    run_directory.mkdir(parents=True)
    ids = [operation_id for operation_id, _action in _plan_with_deletes(run_directory, run_id)]

    with pytest.raises(KeyboardInterrupt) as stopped:
        _engine(run_directory, run_id, _StopAtOperation(stop_at=ids[3])).apply_plan(
            config_version=CONFIG_VERSION, ownership=_Ownership()
        )

    record = stopped.value.apply_record  # ty: ignore[unresolved-attribute]
    assert record.applied_operations == (ids[0], ids[2])
    assert record.operations_written == 2


def test_a_destination_not_found_on_an_id_keyed_update_stops_the_resume_and_names_the_operation(
    tmp_path: Path,
) -> None:
    """The node an update names was removed meanwhile: the resume stops at that operation."""
    run_id = "20261112T1100-cc33dd44"
    run_directory = tmp_path / run_id
    run_directory.mkdir()
    records = [
        operation_record(identity={"name": "alpha"}),
        operation_record(action="update", identity={"name": "bravo"}),
        operation_record(identity={"name": "charlie"}),
    ]
    write_artifact(run_directory, records, run_id=run_id, source_snapshot=[])
    bravo = str(records[1]["operation_id"])

    class _Removed:
        def new_peer_resolver(self) -> object:  # noqa: PLR6301
            return object()

        def apply_planned_operation(self, *, operation: PlannedOperation, peers: object) -> NoReturn:  # noqa: PLR6301
            del peers
            msg = "node not found"
            assert operation.operation_id == bravo
            raise StaleDestinationIdError(msg)

    with pytest.raises(OperationApplyFailedError) as raised:
        _engine(run_directory, run_id, _Removed()).apply_plan(
            config_version=CONFIG_VERSION, ownership=_Ownership(), start_after=0
        )

    assert bravo in str(raised.value)
    assert raised.value.apply_record.failed_operation == bravo
    assert raised.value.apply_record.failed_operation_wrote is False
    assert raised.value.apply_record.applied_operations == ()


# --- the `resume` stage of the service worker -----------------------------------------------


def _instance(
    configuration: Any,  # noqa: ANN401
    *,
    directory: str,
    resolve_source_credentials: bool = True,
    **_declarations: object,
) -> SimpleNamespace:
    del directory
    # A resume never reads the source, so it never resolves a source credential (FR-010).
    assert resolve_source_credentials is False
    return SimpleNamespace(name=configuration.configuration.name)


@pytest.fixture(params=["apply", "sync"], ids=["interrupted-apply", "interrupted-sync"])
def resume_worker(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[ProductProjection, str, str]:
    """A verified run whose `apply` or `sync` was interrupted, and whose admitted resume this worker has claimed.

    A `sync` run's resume is the same stage with the plan the `sync` saved (FR-017, research R9).
    """
    run_id = "20261112T1200-ee55ff66"
    projection = _store_run(tmp_path, run_id)
    apply_flow_run_id = _admit_apply(projection, run_id, request.param)
    assert (
        projection.record_apply_progress(
            run_id,
            apply_flow_run_id,
            ApplyProgress(
                position=_MARKER, operation_id=_operation_id(_MARKER), total=_TOTAL, saved_at=datetime.now(timezone.utc)
            ),
        )
        == "saved"
    )
    assert projection.interrupt_execution(run_id, apply_flow_run_id)
    _pass_verify(projection, run_id)
    resume_flow_run_id = _admit_resume(projection, run_id, claim=False)
    monkeypatch.setattr(service_flow, "_runtime", lambda: projection)
    monkeypatch.setenv("PREFECT__WORKER_ID", _WORKER_ID)
    monkeypatch.setattr(service_flow, "_prefect_flow_run_id", lambda: resume_flow_run_id)
    monkeypatch.setattr(service_flow, "_require_current_worker_identity", lambda *_args: None)
    bind_granting_guard(monkeypatch, service_flow)
    monkeypatch.setattr(service_flow, "_run_logger", lambda: (logging.getLogger("test-resume"), False))
    monkeypatch.setattr(service_flow, "resolve_runtime_instance", _instance)
    monkeypatch.setattr(service_flow, "collect_secret_values", lambda _instance=None: ())
    monkeypatch.setattr(service_flow, "build_runtime_model_plan", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(service_flow, "rehydrate_plan_checkpoint", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(service_flow, "publish_final_checkpoint", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        service_flow, "_verify_registered_apply", lambda **_kwargs: SimpleNamespace(operations_count=_TOTAL)
    )
    monkeypatch.setattr(service_flow, "_require_planned_schema", lambda **_kwargs: None)
    monkeypatch.setattr(service_flow, "_baseline_writeback", lambda _manifest: None)

    def no_plan_stage(*_args: object, **_kwargs: object) -> NoReturn:
        pytest.fail("a resume ran the plan stage")

    monkeypatch.setattr(service_flow, "_plan", no_plan_stage)
    return projection, run_id, resume_flow_run_id


def _run_resume(projection: ProductProjection, run_id: str) -> object:
    binding = projection.lookup_run(run_id).value
    assert binding is not None
    assert binding.configuration_binding is not None
    return service_sync_run.fn(
        run_id, "resume", *binding.configuration_binding, expected_checksum=_CHECKSUM, confirm_writes=True
    )


def test_the_resume_stage_applies_from_the_runs_position_and_settles_the_run(
    resume_worker: tuple[ProductProjection, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-010, FR-015, FR-016: the saved plan from the marker, its own marker, and the run applied."""
    projection, run_id, resume_flow_run_id = resume_worker
    calls: list[dict[str, Any]] = []

    def apply(instance: object, **kwargs: Any) -> RunResult:  # noqa: ANN401
        del instance
        proof = current_claim_proof()
        assert proof is not None
        claim = ReleaseClaim(run_id, _WORKER_ID, verifier(proof), resume_flow_run_id)
        assert projection.authorize_credential_release(claim)
        calls.append(kwargs)
        return RunResult(
            sync_name="inventory",
            operation="apply",
            run_id=run_id,
            status="applied",
            changed=True,
            # The engine reports the whole plan's counts for a resume (research R6).
            summary={"create": _TOTAL, "update": 0, "delete": 0},
            artifact_path=str(Path(__file__).parent / run_id),
        )

    monkeypatch.setattr(service_flow, "execute_run", apply)

    result = _run_resume(projection, run_id)

    [call] = calls
    assert call["operation"] == "apply"
    assert call["expected_checksum"] == _CHECKSUM
    assert call["_start_after"] == _MARKER
    observer = call["_apply_progress"]
    assert isinstance(observer, StoreApplyProgressObserver)
    assert observer._start_after == _MARKER
    assert isinstance(result, dict)
    stage = cast("dict[str, Any]", result)
    assert (stage["operation"], stage["outcome"], stage["start_after"]) == ("resume", "applied", _MARKER)
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert (stored.phase, stored.outcome, stored.reconciliation_required) == ("applied", "applied", False)
    link = stored.prefect_executions[-1]
    assert (link.flow_run_id, link.terminal_state, link.terminal_outcome) == (
        resume_flow_run_id,
        "completed",
        "succeeded",
    )
    assert stored.summary["create"] == _TOTAL
    assert [event.event_type for event in projection.audit_events(run_id) if event.operation == "resume"] == [
        "infrahub_sync.run.resumed"
    ]


def test_progress_lost_during_a_resume_takes_the_adr_0010_exit_and_keeps_the_run_resumable(
    resume_worker: tuple[ProductProjection, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`ApplyProgressLostError` after a dispatch ends the resume interrupted, never succeeded."""
    projection, run_id, resume_flow_run_id = resume_worker
    partial = ApplyRecord(applied_operations=(_operation_id(_MARKER + 1),), operations_total=_TOTAL)

    def lose_progress(_instance: object, **kwargs: Any) -> NoReturn:  # noqa: ANN401
        kwargs["ownership"].before_operation()
        msg = "the progress of the apply could not be saved"
        raise ApplyProgressLostError(msg, apply_record=partial)

    monkeypatch.setattr(service_flow, "execute_run", lose_progress)

    # The flow raises the sanitized copy of a failure it records without a known cause.
    with pytest.raises(RuntimeError, match="ApplyProgressLostError"):
        _run_resume(projection, run_id)

    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert (stored.phase, stored.outcome, stored.reconciliation_required) == ("resume-interrupted", "ambiguous", True)
    assert stored.results["resume_failure"]["error_type"] == "ApplyProgressLostError"
    # The record names the execution that wrote it, so a later execution's view can tell (review item 2).
    assert stored.results["resume_failure"]["flow_run_id"] == resume_flow_run_id
    assert stored.prefect_executions[-1].terminal_state == "interrupted"
    # The resume saved no marker of its own, so its last save is not known to have succeeded:
    # every operation after the run's position is uncertain (critique E3).
    view = apply_progress_view(stored, _plan_operations())
    assert view is not None
    assert (view.position, view.resumable, view.verify_required) == (_MARKER, True, True)
    assert [(entry.kind, entry.committed, entry.uncertain, entry.not_reached) for entry in view.by_kind] == [
        ("BuiltinTag", 6000, 500, 0),
        ("BuiltinStatus", 0, 3500, 0),
    ]


def test_a_failed_resume_names_the_operation_and_the_window_ends_with_it(
    resume_worker: tuple[ProductProjection, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A destination "not found" stops the resume; the record names the operation it stopped at."""
    projection, run_id, _resume_flow_run_id = resume_worker
    failed = _operation_id(6_100)
    partial = ApplyRecord(
        applied_operations=tuple(_operation_id(index) for index in range(_MARKER + 1, 6_100)),
        failed_operation=failed,
        # What the engine records for a destination "not found": this operation wrote nothing.
        failed_operation_wrote=False,
        operations_total=_TOTAL,
        # The 6,000 creates before the marker and the 100 this resume wrote (research R6).
        operations_written=6_100,
        failed_operation_detail={"action": "update", "kind": "BuiltinTag", "identity": {"name": "node-6100"}},
    )

    def not_found(_instance: object, **kwargs: Any) -> NoReturn:  # noqa: ANN401
        kwargs["ownership"].before_operation()
        msg = f"Applying operation {failed!r} failed"
        raise OperationApplyFailedError(msg, apply_record=partial, next_action=StaleDestinationIdError.next_action)

    monkeypatch.setattr(service_flow, "execute_run", not_found)

    with pytest.raises(RuntimeError, match="OperationApplyFailedError"):
        _run_resume(projection, run_id)

    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.results["resume_failure"]["failed_operation"] == failed
    assert stored.results["resume_failure"]["operations_written"] == 6_100
    # The failing operation wrote nothing, so the resume failed rather than ended ambiguous; the
    # run's earlier write is still uncertain, so it still requires reconciliation and a new
    # `verify` before the next resume.
    assert (stored.phase, stored.outcome, stored.reconciliation_required) == ("resume-failed", "failed", True)
    assert stored.prefect_executions[-1].terminal_state == "failed"
    view = apply_progress_view(stored, _plan_operations())
    assert view is not None
    assert (view.resumable, view.verify_required) == (True, True)
    # Uncertain: after the run's position, through the failing operation (6,000 to 6,100).
    assert [(entry.kind, entry.committed, entry.uncertain, entry.not_reached) for entry in view.by_kind] == [
        ("BuiltinTag", 6000, 101, 399),
        ("BuiltinStatus", 0, 0, 3500),
    ]


# --- a person takes over a waiting automatic resume (spec 030, FR-019) ------------------------

_TakeOverAPI = tuple["TestClient", ProductProjection, _FakeOrchestration, RunService]


@pytest.fixture
def takeover_api(tmp_path: Path) -> _TakeOverAPI:
    """The API of `service_api`, with its `RunService`, which submits the automatic steps."""
    projection = local_product_projection(tmp_path.resolve())
    resolver = seed_accounts(
        projection,
        {
            "owner": {
                "token": OWNER_TOKEN,
                "roles": (Role.PLANNER, Role.APPROVER, Role.APPLIER),
            },
            "admin": {"token": ADMIN_TOKEN, "administrator": True},
        },
        environment_token=True,
    ).resolver
    orchestration = _FakeOrchestration()
    create_stored_credential_names(projection, SOURCE_CREDENTIAL, DESTINATION_CREDENTIAL)
    version = projection.create_configuration(_registered_package())
    service = RunService(projection, orchestration, secrets=resolver.secret_values)
    client = TestClient(create_app(service, resolver))
    client.app.state.run_binding = version
    return client, projection, orchestration, service


def _automatic_row(projection: ProductProjection, run_id: str) -> AutomaticResume:
    (row,) = projection.automatic_resumes_of(run_id)
    return row


def _move_row(projection: ProductProjection, run_id: str, to_state: AutomaticResumeState, **fields: Any) -> None:  # noqa: ANN401 - the movable fields of the store.
    row = _automatic_row(projection, run_id)
    assert projection.move_automatic_resume(
        run_id,
        row.interrupted_flow_run_id,
        from_state=row.state,
        to_state=to_state,
        updated_at=datetime.now(timezone.utc),
        **fields,
    )


def _run_with_row(api: _TakeOverAPI, state: str) -> str:
    """An interrupted run whose automatic resume record is in `state`, reached as the reconciler reaches it."""
    _client, projection, _orchestration, service = api
    run_id = _interrupted_run(api[:3], automatic_resume=True)
    if state == "waiting-check":
        return run_id
    check = asyncio.run(service.submit_check(run_id, automatic_check_key(_automatic_row(projection, run_id))))
    assert check.flow_run_id is not None
    _move_row(projection, run_id, "checking", check_flow_run_id=check.flow_run_id)
    if state == "checking":
        return run_id
    _settle_open_executions(projection, run_id)
    _move_row(projection, run_id, "waiting-resume", operations_not_checked=0)
    if state == "waiting-resume":
        return run_id
    resume = asyncio.run(service.submit_resume(run_id, automatic_resume_key(_automatic_row(projection, run_id))))
    assert resume.flow_run_id is not None
    _move_row(
        projection, run_id, "resuming", decision="resume", start_after=_MARKER, resume_flow_run_id=resume.flow_run_id
    )
    assert state == "resuming"
    return run_id


def _person_request(client: TestClient, run_id: str, operation: str) -> Response:
    if operation == "verify":
        return client.post(f"/runs/{run_id}/verify", headers=_headers("person-verify"), json={})
    return _resume(client, run_id, key="person-resume")


@pytest.mark.parametrize(
    ("state", "operation", "status"),
    [
        ("waiting-check", "verify", 202),
        ("waiting-resume", "verify", 202),
        ("waiting-resume", "resume", 202),
    ],
)
def test_a_person_takes_over_a_record_that_waits_for_a_live_worker(
    takeover_api: _TakeOverAPI, state: str, operation: str, status: int
) -> None:
    """FR-019: the record ends `person-took-over` with one event, and the request proceeds as today."""
    client, projection, orchestration, service = takeover_api
    run_id = _run_with_row(takeover_api, state)
    submissions = len(orchestration.submissions)

    response = _person_request(client, run_id, operation)

    assert response.status_code == status, response.json()
    assert len(orchestration.submissions) == submissions + 1
    row = _automatic_row(projection, run_id)
    assert (row.state, row.decision, row.reason) == ("ended", "no-resume", "person-took-over")
    [event] = [event for event in projection.audit_events(run_id) if event.operation == "automatic-resume"]
    assert (event.event_type, event.actor) == (
        RUN_AUTOMATIC_RESUME_NOT_STARTED,
        account_identifier(projection, "owner"),
    )
    assert event.details is not None
    assert event.details.model_dump(exclude_none=True) == {"cause": "rule-8", "reason": "person-took-over"}
    # The reserved actor no longer acts on the run: the record waits for nothing.
    later = asyncio.run(service.submit_check(run_id, "automatic-check:after-take-over"))
    assert later.refusal == "forbidden"


def test_a_person_resume_before_any_check_is_refused_as_today_and_leaves_the_record_waiting(
    takeover_api: _TakeOverAPI,
) -> None:
    """A `runs resume` with no `verify` after the interruption still needs one (spec 016, FR-012).

    The refused request does not take over, so Sync still checks and resumes the run.
    """
    client, projection, orchestration, _service = takeover_api
    run_id = _run_with_row(takeover_api, "waiting-check")

    response = _person_request(client, run_id, "resume")

    assert response.status_code == 409
    assert _error_code(response) == "verify-required"
    assert _resume_submissions(orchestration) == []
    row = _automatic_row(projection, run_id)
    assert (row.state, row.reason) == ("waiting-check", None)


@pytest.mark.parametrize(
    ("state", "operation", "code"),
    [
        ("checking", "verify", "run-execution-conflict"),
        ("checking", "resume", "run-not-resumable"),
        ("resuming", "verify", "run-execution-conflict"),
        ("resuming", "resume", "run-execution-conflict"),
    ],
)
def test_a_person_is_refused_while_the_automatic_check_or_resume_runs(
    takeover_api: _TakeOverAPI, state: str, operation: str, code: str
) -> None:
    """FR-019: refused as any request on a run with an unfinished execution; the record does not move."""
    client, projection, orchestration, _service = takeover_api
    run_id = _run_with_row(takeover_api, state)
    submissions = len(orchestration.submissions)

    response = _person_request(client, run_id, operation)

    assert response.status_code == 409
    assert _error_code(response) == code
    assert len(orchestration.submissions) == submissions
    assert _automatic_row(projection, run_id).state == state
    assert [
        event for event in projection.audit_events(run_id) if event.event_type == RUN_AUTOMATIC_RESUME_NOT_STARTED
    ] == []
