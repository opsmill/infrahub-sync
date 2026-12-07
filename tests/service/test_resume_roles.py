"""Automatic recovery follows the last admitted writer through every new stage."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.service.accounts import account_identifier
from tests.service.schedule_fixtures import WORKER_ID
from tests.service.test_automatic_resume import (
    _interrupted_with_record,
    _passed_check,
    _record,
    _step,
    step_api,
)
from tests.service.test_http_api import ADMIN_TOKEN
from tests.service.test_resume_run import _CHECKSUM, _headers

if TYPE_CHECKING:
    from tests.service.test_automatic_resume import _StepAPI

__all__ = ["step_api"]


@pytest.mark.parametrize("after_check", [False, True])
def test_a_disabled_writer_stops_automatic_continuation(step_api: _StepAPI, *, after_check: bool) -> None:
    _, projection, orchestration, _ = step_api
    run_id = _interrupted_with_record(step_api)
    if after_check:
        assert _passed_check(step_api, run_id).state == "waiting-resume"
    assert projection.disable_account(account_identifier(projection, "owner"))
    _step(step_api)
    assert _record(step_api, run_id).reason_detail == {"code": "write-permission-lost"}
    assert not orchestration.stage_submissions("resume")
    assert len(orchestration.stage_submissions("verify")) == int(after_check)


def test_missing_historical_writer_blocks_automatic_verify(step_api: _StepAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    _, projection, orchestration, _ = step_api
    run_id = _interrupted_with_record(step_api)
    monkeypatch.setattr(projection, "last_write_actor", lambda _run_id: None)
    _step(step_api)
    assert _record(step_api, run_id).reason_detail == {"code": "write-permission-lost"}
    assert not orchestration.stage_submissions("verify")


def test_automatic_recovery_uses_the_writer_instead_of_the_account_that_planned(step_api: _StepAPI) -> None:
    _, projection, orchestration, _ = step_api
    run_id = _interrupted_with_record(step_api, writer_token=ADMIN_TOKEN)
    assert projection.disable_account(account_identifier(projection, "owner"))
    assert _passed_check(step_api, run_id).state == "waiting-resume"
    _step(step_api)
    assert len(orchestration.stage_submissions("resume")) == 1


def test_another_account_can_resume_after_the_automatic_attempt_is_refused(step_api: _StepAPI) -> None:
    client, projection, _, _ = step_api
    run_id = _interrupted_with_record(step_api)
    assert _passed_check(step_api, run_id).state == "waiting-resume"
    assert projection.disable_account(account_identifier(projection, "owner"))
    _step(step_api)
    answer = client.post(
        f"/runs/{run_id}/resume",
        headers=_headers("manual-takeover", ADMIN_TOKEN),
        json={"expected_checksum": _CHECKSUM, "confirm_writes": True},
    )
    assert answer.status_code == 202


@pytest.mark.parametrize("stage", ["verify", "resume"])
def test_worker_claim_refuses_automatic_stage_after_the_writer_is_disabled(step_api: _StepAPI, stage: str) -> None:
    _, projection, _, _ = step_api
    run_id = _interrupted_with_record(step_api)
    if stage == "resume":
        _passed_check(step_api, run_id)
    _step(step_api)
    record = _record(step_api, run_id)
    flow = record.check_flow_run_id if stage == "verify" else record.resume_flow_run_id
    assert flow is not None
    assert projection.disable_account(account_identifier(projection, "owner"))
    assert not projection.claim_execution(run_id, flow, worker_id=WORKER_ID, expected_stage=stage)
    _step(step_api)
    assert _record(step_api, run_id).reason_detail == {"code": "write-permission-lost"}
    restored = projection.lookup_run(run_id).value
    assert restored is not None
    assert restored.reconciliation_required
    assert restored.phase == "interrupted"
