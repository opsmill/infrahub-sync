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

from infrahub_sync.account_roles import Role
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


def _roles(store: ProductProjection, actor: str, *roles: Role) -> None:
    account = store.lookup_account_by_name(actor)
    assert account is not None
    for role in set(account.roles) - set(roles):
        store.set_account_role(account.account_id, role, granted=False)
    for role in set(roles) - set(account.roles):
        store.set_account_role(account.account_id, role, granted=True)


@pytest.mark.parametrize(("operation", "role"), [("plan", Role.PLANNER), ("sync", Role.APPLIER)])
def test_create_checks_mode_before_replay(role_api: _Api, operation: str, role: Role) -> None:
    client, store, orchestration = role_api
    binding = client.app.state.run_binding
    headers = {"Authorization": f"Bearer {OTHER_TOKEN}", "Idempotency-Key": "create"}
    body = {
        "operation": operation,
        "config_id": binding.config_id,
        "registry_version": 1,
        "confirm_writes": operation == "sync",
    }
    _roles(store, "other", role)
    assert client.post("/runs", json=body, headers=headers).status_code == 202
    _roles(store, "other", Role.APPLIER if role == Role.PLANNER else Role.PLANNER)
    assert client.post("/runs", json=body, headers=headers).status_code == 403
    assert len(orchestration.submissions) == 1


@pytest.mark.parametrize("stage", ["apply", "approve", "verify", "resume", "cancel"])
def test_refusal_of_a_run_identifier_no_run_can_have_is_a_403(role_api: _Api, stage: str) -> None:
    """The refusal comes before the route validates the path, so the event leaves the value out."""
    client, store, _ = role_api
    _roles(store, "other", Role.VIEWER)
    headers = {"Authorization": f"Bearer {OTHER_TOKEN}", "Idempotency-Key": "malformed"}
    response = client.post(f"/runs/{'x' * 200}/{stage}", headers=headers, json={})
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "forbidden"
    refused = store.audit_events()[-1]
    assert (refused.run_id, refused.outcome) == (None, "refused-authorization")


@pytest.mark.parametrize(
    ("operation", "role", "status"),
    [
        ("approve", Role.APPROVER, 200),
        ("verify", Role.APPROVER, 202),
        ("verify", Role.APPLIER, 202),
        ("apply", Role.APPLIER, 202),
        ("resume", Role.APPLIER, 202),
        ("cancel-plan", Role.PLANNER, 202),
        ("withdraw", Role.PLANNER, 200),
        ("cancel-verify", Role.APPROVER, 202),
        ("cancel-verify", Role.APPLIER, 202),
        ("cancel-apply", Role.APPLIER, 202),
        ("cancel-sync", Role.APPLIER, 202),
        ("cancel-resume", Role.APPLIER, 202),
    ],
)
def test_run_operation_checks_current_role_across_accounts(
    role_api: _Api, operation: str, role: Role, status: int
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
    _roles(store, "other", Role.PLANNER if role != Role.PLANNER else Role.APPLIER)
    assert client.post(url, headers=headers, json=body).status_code == 403
    _roles(store, "other", role)
    accepted = client.post(url, headers=headers, json=body)
    assert accepted.status_code == status, accepted.text
    if operation.startswith("cancel-"):
        flow_id = accepted.json()["orchestration"][-1]["flow_run_id"]
        store.observe_prefect_execution(run_id, flow_id, state="cancelled")
        assert store.cancel_execution(run_id, flow_id)
        assert client.post(url, headers=headers, json=body).json() == accepted.json()
    _roles(store, "other", Role.VIEWER)
    assert client.post(url, headers=headers, json=body).status_code == 403


def test_planner_with_approver_can_review_own_plan(role_api: _Api) -> None:
    client, store, _orchestration = role_api
    _roles(store, "owner", Role.PLANNER)
    run_id = _create(client).json()["run"]["run_id"]
    plan = _publish_plan(store, run_id)
    _finish_planned(store, run_id)
    url = f"/runs/{run_id}/approve"
    body = {"expected_checksum": plan.checksum}
    headers = {"Authorization": f"Bearer {OWNER_TOKEN}", "Idempotency-Key": "review"}
    assert client.post(url, headers=headers, json=body).status_code == 403
    _roles(store, "owner", Role.PLANNER, Role.APPROVER)
    assert client.post(url, headers=headers, json=body).json()["run"]["approval"]["approved_by"] == "owner"


@pytest.mark.parametrize("role", [Role.VIEWER, Role.APPROVER])
def test_operator_reads_exclude_internal_artifacts(role_api: _Api, role: Role) -> None:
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
    _roles(store, "other", role)
    headers = {"Authorization": f"Bearer {OTHER_TOKEN}"}
    assert client.get(f"/runs/{run_id}/plan", headers=headers).status_code == 200
    listing = client.get(f"/runs/{run_id}/artifacts", headers=headers)
    download = client.get(f"/runs/{run_id}/artifacts/bundle", headers=headers)
    if role == Role.VIEWER:
        assert listing.status_code == 200
        assert "bundle" not in {item["artifact_id"] for item in listing.json()["artifacts"]}
        assert download.status_code == 404
    else:
        assert (listing.status_code, download.status_code) == (403, 403)


def _queued_write(api: _Api) -> tuple[str, str, str]:
    client, store, _orchestration = api
    run_id = _create(client).json()["run"]["run_id"]
    plan = _publish_plan(store, run_id)
    _settle_open_executions(store, run_id)
    _roles(store, "other", Role.APPLIER)
    response = client.post(
        f"/runs/{run_id}/apply",
        headers={"Authorization": f"Bearer {OTHER_TOKEN}", "Idempotency-Key": "hand-off"},
        json={"expected_checksum": plan.checksum, "confirm_writes": True},
    )
    assert response.status_code == 202
    return run_id, response.json()["orchestration"][-1]["flow_run_id"], account_identifier(store, "other")


def test_revoked_queued_writer_stops_before_destination_and_stays_refused(
    role_api: _Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    _client, store, _orchestration = role_api
    run_id, flow_id, actor = _queued_write(role_api)
    store.set_account_role(actor, Role.APPLIER, granted=False)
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
    store.set_account_role(actor, Role.APPLIER, granted=True)
    assert not store.claim_execution(run_id, flow_id, worker_id=_WORKER)


def test_claimed_write_keeps_its_writer_after_revocation(role_api: _Api) -> None:
    _client, store, _orchestration = role_api
    run_id, flow_id, actor = _queued_write(role_api)
    assert store.claim_execution(run_id, flow_id, worker_id=_WORKER)
    store.set_account_role(actor, Role.APPLIER, granted=False)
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


def test_claim_and_role_revocation_have_one_durable_order(role_api: _Api) -> None:
    _client, store, _orchestration = role_api
    run_id, flow_id, actor = _queued_write(role_api)
    start = Barrier(2)

    def claim() -> bool:
        start.wait(timeout=10)
        return store.claim_execution(run_id, flow_id, worker_id=_WORKER)

    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(claim)
        start.wait(timeout=10)
        assert store.set_account_role(actor, Role.APPLIER, granted=False)
        claimed = result.result(timeout=10)
    stored = store.lookup_run(run_id).value
    assert stored is not None
    link = stored.prefect_executions[-1]
    assert (link.claimed_at is not None, link.terminal_at is None) == (claimed, claimed)
    assert store.last_write_actor(run_id) == (actor if claimed else None)
    assert not store.claim_execution(run_id, flow_id, worker_id=_WORKER)
