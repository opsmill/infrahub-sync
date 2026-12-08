"""Run authorization at the HTTP and worker boundaries."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier
from typing import TYPE_CHECKING

import pytest

pytest.importorskip("prefect")
pytest.importorskip("fastapi")

from prefect.states import State

from infrahub_sync.product_store import ExecutionMergeWriteback
from infrahub_sync.service import flow as service_flow
from tests.product_store.test_contract import _projection_profile
from tests.service.accounts import account_identifier
from tests.service.test_http_api import (
    OTHER_TOKEN,
    OWNER_TOKEN,
    _create,
    _publish_plan,
    _settle_open_executions,
    build_run_api,
)
from tests.service.test_resume_run import _finish_planned, _interrupted_run, _verified

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from fastapi.testclient import TestClient

    from infrahub_sync.product_store import ProductProjection
    from tests.service.test_http_api import _FakeOrchestration

_Api = tuple["TestClient", "ProductProjection", "_FakeOrchestration"]
_WORKER = "6b1f0a2c-9d3e-4f57-8a10-2c5b7e4d9f31"


@pytest.fixture(params=["local", pytest.param("postgresql", marks=pytest.mark.integration)])
def role_api(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[_Api]:
    for store in _projection_profile(request.param, tmp_path, "delegated run authorization"):
        yield build_run_api(store)


@pytest.mark.parametrize(
    ("operation", "status"),
    [
        ("approve", 200),
        ("verify", 202),
        ("apply", 202),
        ("resume", 202),
        ("cancel-plan", 202),
        ("withdraw", 200),
        ("cancel-verify", 202),
        ("cancel-apply", 202),
        ("cancel-sync", 202),
        ("cancel-resume", 202),
    ],
)
def test_an_account_without_a_role_acts_on_the_run_of_another_account(
    role_api: _Api, operation: str, status: int
) -> None:
    client, store = role_api[:2]
    body: dict[str, object] = {}
    owner = {"Authorization": f"Bearer {OWNER_TOKEN}", "Idempotency-Key": "open-stage"}
    if operation in {"resume", "cancel-resume"}:
        run_id = _interrupted_run(role_api, total=2, marker=None)
        _verified(role_api, run_id)
        write: dict[str, object] = {"confirm_writes": True, "expected_checksum": "c" * 64}
        if operation == "cancel-resume":
            assert client.post(f"/runs/{run_id}/resume", headers=owner, json=write).status_code == 202
        else:
            body = write
    elif operation == "cancel-sync":
        response = client.post(
            "/runs",
            headers=owner,
            json={
                "operation": "sync",
                "confirm_writes": True,
                "config_id": client.app.state.run_binding.config_id,
                "registry_version": 1,
            },
        )
        assert response.status_code == 202
        run_id = response.json()["run"]["run_id"]
    else:
        run_id = _create(client).json()["run"]["run_id"]
        plan = _publish_plan(store, run_id)
        if operation != "cancel-plan":
            _finish_planned(store, run_id)
        if operation in {"approve", "apply"}:
            body = {"expected_checksum": plan.checksum}
            if operation == "apply":
                body["confirm_writes"] = True
        if operation in {"cancel-apply", "cancel-verify"}:
            stage = operation.removeprefix("cancel-")
            supplied = {"confirm_writes": True, "expected_checksum": plan.checksum} if stage == "apply" else {}
            assert client.post(f"/runs/{run_id}/{stage}", headers=owner, json=supplied).status_code == 202

    action = "cancel" if operation.startswith("cancel-") or operation == "withdraw" else operation
    url = f"/runs/{run_id}/{action}"
    headers = {"Authorization": f"Bearer {OTHER_TOKEN}", "Idempotency-Key": "act"}
    accepted = client.post(url, headers=headers, json=body)
    assert accepted.status_code == status, accepted.text
    if operation.startswith("cancel-"):
        flow_id = accepted.json()["orchestration"][-1]["flow_run_id"]
        store.observe_prefect_execution(run_id, flow_id, state="cancelled")
        assert store.cancel_execution(run_id, flow_id)
        assert client.post(url, headers=headers, json=body).json() == accepted.json()


def test_an_account_approves_its_own_plan(role_api: _Api) -> None:
    client, store, _orchestration = role_api
    run_id = _create(client).json()["run"]["run_id"]
    plan = _publish_plan(store, run_id)
    _finish_planned(store, run_id)
    url = f"/runs/{run_id}/approve"
    body = {"expected_checksum": plan.checksum}
    headers = {"Authorization": f"Bearer {OWNER_TOKEN}", "Idempotency-Key": "review"}
    assert client.post(url, headers=headers, json=body).json()["run"]["approval"]["approved_by"] == "owner"


def test_operator_reads_exclude_internal_artifacts(role_api: _Api) -> None:
    client, store, _orchestration = role_api
    run_id = _create(client).json()["run"]["run_id"]
    _publish_plan(store, run_id)
    store.publish_artifact(
        run_id,
        artifact_id="bundle",
        kind="checkpoint",
        media_type="application/octet-stream",
        data=b"private fixture",
        visibility="internal",
    )
    headers = {"Authorization": f"Bearer {OTHER_TOKEN}"}
    assert client.get(f"/runs/{run_id}/plan", headers=headers).status_code == 200
    listing = client.get(f"/runs/{run_id}/artifacts", headers=headers)
    download = client.get(f"/runs/{run_id}/artifacts/bundle", headers=headers)
    assert listing.status_code == 200
    assert "bundle" not in {item["artifact_id"] for item in listing.json()["artifacts"]}
    assert download.status_code == 404


def _queued_write(api: _Api) -> tuple[str, str, str]:
    client, store, _orchestration = api
    run_id = _create(client).json()["run"]["run_id"]
    plan = _publish_plan(store, run_id)
    _settle_open_executions(store, run_id)
    response = client.post(
        f"/runs/{run_id}/apply",
        headers={"Authorization": f"Bearer {OTHER_TOKEN}", "Idempotency-Key": "hand-off"},
        json={"expected_checksum": plan.checksum, "confirm_writes": True},
    )
    assert response.status_code == 202
    return run_id, response.json()["orchestration"][-1]["flow_run_id"], account_identifier(store, "other")


def test_a_disabled_queued_writer_stops_before_destination_and_stays_refused(
    role_api: _Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    _client, store, _orchestration = role_api
    run_id, flow_id, actor = _queued_write(role_api)
    assert store.disable_account(actor)
    monkeypatch.setattr(service_flow, "_runtime", lambda: store)
    monkeypatch.setattr(service_flow, "_prefect_flow_run_id", lambda: flow_id)
    monkeypatch.setattr(service_flow, "_require_current_worker_identity", lambda *_args: None)
    monkeypatch.setenv("PREFECT__WORKER_ID", _WORKER)
    monkeypatch.setattr(service_flow, "_execute_stage", lambda *_args, **_kwargs: pytest.fail("reached destination"))
    result = service_flow.service_sync_run.fn(run_id, "apply")
    assert isinstance(result, State)
    assert result.is_failed()
    assert "claim was refused" in (result.message or "")
    run = store.lookup_run(run_id).value
    assert run is not None
    assert run.prefect_executions[-1].claimed_at is None
    assert run.prefect_executions[-1].terminal_state == "abandoned"
    assert store.last_write_actor(run_id) is None
    assert store.enable_account(actor)
    assert not store.claim_execution(run_id, flow_id, worker_id=_WORKER)


def test_claimed_write_keeps_its_writer_after_the_account_is_disabled(role_api: _Api) -> None:
    _client, store, _orchestration = role_api
    run_id, flow_id, actor = _queued_write(role_api)
    assert store.claim_execution(run_id, flow_id, worker_id=_WORKER)
    assert store.disable_account(actor)
    assert store.last_write_actor(run_id) == actor
    assert store.commit_claimed_execution(
        run_id,
        flow_id,
        worker_id=_WORKER,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=ExecutionMergeWriteback(results={"apply": {"outcome": "applied"}}),
    )


def test_claim_and_account_disable_have_one_durable_order(role_api: _Api) -> None:
    _client, store, _orchestration = role_api
    run_id, flow_id, actor = _queued_write(role_api)
    start = Barrier(2)

    def claim() -> bool:
        start.wait(timeout=10)
        return store.claim_execution(run_id, flow_id, worker_id=_WORKER)

    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(claim)
        start.wait(timeout=10)
        assert store.disable_account(actor)
        claimed = result.result(timeout=10)
    stored = store.lookup_run(run_id).value
    assert stored is not None
    link = stored.prefect_executions[-1]
    assert (link.claimed_at is not None, link.terminal_at is None) == (claimed, claimed)
    assert store.last_write_actor(run_id) == (actor if claimed else None)
    assert not store.claim_execution(run_id, flow_id, worker_id=_WORKER)
