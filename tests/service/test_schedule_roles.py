"""Role checks before a scheduled start, including the release of a queued start."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.account_roles import Role
from infrahub_sync.service import flow as service_flow
from tests.product_store.test_contract import _projection_profile
from tests.service import schedule_fixtures
from tests.service import test_schedule_branch_review as review
from tests.service.schedule_fixtures import OTHER_TOKEN, WORKER_ID, headers, package, schedule_api
from tests.service.test_run_roles import _roles
from tests.service.test_schedule_admission import HOUR, T0, _runs, _schedule, _start

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from typing import Any

    from infrahub_sync.product_store import ProductProjection, ScheduledStartResult


@pytest.mark.parametrize("target", ["branch-review", "default-branch"])
@pytest.mark.parametrize("queued", [False, True])
def test_revoked_writer_pauses_once_before_destination_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str, *, queued: bool
) -> None:
    api = schedule_api(monkeypatch, tmp_path)
    sid = _schedule(api, write_target=target, overlap_policy="queue")
    _roles(api.projection, "other", Role.APPLIER)
    asyncio.run(api.schedules.start())
    assert api.orchestration.by_slug(sid).active
    if queued:
        api.scheduled_run(sid, T0 - HOUR)
        from infrahub_sync.service import schedule_admission

        answer = schedule_admission.admit_scheduled_start(
            api.projection,
            schedule_id=sid,
            scheduled_start_at=T0,
            flow_run_id="queued",
            worker_id=WORKER_ID,
            now=T0,
            receipt_age_limit=HOUR,
        )
        assert answer.cause == "queued"
    _roles(api.projection, "owner", Role.PLANNER)
    monkeypatch.setattr(
        "infrahub_sync.service.flow._destination_not_ready", lambda *_: pytest.fail("destination accessed")
    )
    _start(monkeypatch, api, sid, T0)
    events = api.projection.audit_events()
    assert sum(event.outcome == "skipped-permission-lost" for event in events) == 1
    assert sum(event.outcome == "permission-lost" for event in events) == 1
    assert api.stored(sid).state_reason == "permission-lost"
    assert api.stored(sid).state == "paused"
    assert api.stored(sid).waiting_start_at is None
    assert len(_runs(api, sid)) == int(queued)
    assert api.orchestration.by_slug(sid).active
    _start(monkeypatch, api, sid, T0 + HOUR)
    assert api.projection.audit_events() == events
    asyncio.run(api.schedules.match_paused_schedules())
    assert not api.orchestration.by_slug(sid).active
    assert api.post(sid, "resume", OTHER_TOKEN).json()["owner"] == "other"
    assert api.orchestration.by_slug(sid).active


@pytest.mark.usefixtures("netbox_runs_without_adapter_row")
def test_planner_creates_only_a_read_only_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api = schedule_api(monkeypatch, tmp_path)
    _roles(api.projection, "owner", Role.PLANNER)
    item = api.create(operation="plan", cron="0 * * * *", timezone="UTC")
    assert item["write_target"] is None
    sid = item["schedule_id"]
    publish = service_flow._publish_plan
    fake = review.bind_fake_infrahub(monkeypatch, api)
    monkeypatch.setattr(service_flow, "_publish_plan", publish)
    monkeypatch.setattr(review, "SCHEDULE_ID", sid)
    review._start(monkeypatch, api, T0)
    assert fake.branches == {"main"}
    assert not fake.proposed_changes
    assert not fake.requests
    assert not fake.confirm_left_out
    assert "plan" in fake.events
    (run,) = _runs(api, sid)
    assert run.operation == "plan"
    stored = api.projection.lookup_run(run.run_id).value
    assert stored is not None
    assert [link.purpose for link in stored.prefect_executions] == ["plan"]
    assert stored.phase == "planned"
    assert api.client.get(f"/runs/{run.run_id}/plan", headers=headers()).status_code == 200
    assert api.projection.schedule_branches(sid) == ()
    assert api.post(sid, "change", operation="sync", write_target="branch-review").status_code == 403
    _roles(api.projection, "owner", Role.PLANNER, Role.APPLIER)
    assert api.post(sid, "change", operation="sync").status_code == 422
    assert api.post(sid, "change", operation="sync", write_target="branch-review").status_code == 200
    _roles(api.projection, "owner", Role.PLANNER)
    assert api.client.get("/schedules", headers=headers()).json()["items"] == []
    assert api.client.get(f"/schedules/{sid}", headers=headers()).status_code == 403


@pytest.mark.parametrize("settings", [{"write_target": "branch-review"}, {"write_when_left_out": False}])
def test_plan_refuses_explicit_write_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: dict[str, object]
) -> None:
    api = schedule_api(monkeypatch, tmp_path)
    response = api.client.post("/schedules", headers=headers(), json=api.body(operation="plan", **settings))
    assert response.status_code == 422


def test_pagination_applies_schedule_visibility_before_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = schedule_api(monkeypatch, tmp_path)
    for index, operation in enumerate(("plan", "sync", "plan", "sync")):
        name = f"config-{index}"
        config = api.projection.create_configuration(package(name))
        api.create(name=name, config_id=config.config_id, operation=operation)
    _roles(api.projection, "owner", Role.PLANNER)
    first = api.client.get("/schedules", params={"limit": 1}, headers=headers()).json()
    assert [item["name"] for item in first["items"]] == ["config-2"]
    second = api.client.get("/schedules", params={"cursor": first["next_cursor"], "limit": 1}, headers=headers()).json()
    assert [item["name"] for item in second["items"]] == ["config-0"]
    assert second["next_cursor"] is None
    assert api.client.get("/schedules?operation=sync", headers=headers()).status_code == 403
    _roles(api.projection, "owner", Role.VIEWER)
    page = api.client.get("/schedules?operation=sync", headers=headers()).json()
    assert [item["name"] for item in page["items"]] == ["config-3", "config-1"]


@pytest.fixture(params=["local", pytest.param("postgresql", marks=pytest.mark.integration)])
def role_store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "schedule admission authority")


def test_revocation_between_decision_and_locked_start_pauses_the_schedule(
    role_store: ProductProjection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(schedule_fixtures, "local_product_projection", lambda _path: role_store)
    api = schedule_api(monkeypatch, tmp_path)
    sid = _schedule(api)
    previous = role_store.admit_scheduled_start

    def revoke_before_commit(*args: Any, **kwargs: Any) -> ScheduledStartResult:  # noqa: ANN401 - forwards the store call
        monkeypatch.setattr(role_store, "admit_scheduled_start", previous)
        _roles(role_store, "owner", Role.PLANNER)
        return previous(*args, **kwargs)

    monkeypatch.setattr(role_store, "admit_scheduled_start", revoke_before_commit)
    _start(monkeypatch, api, sid, T0)
    assert not _runs(api, sid)
    assert api.stored(sid).state_reason == "permission-lost"


def test_events_list_a_change_from_plan_to_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The change event of a plan schedule turned into a write schedule names a write target that had no value."""
    api = schedule_api(monkeypatch, tmp_path)
    schedule_id = api.create(operation="plan")["schedule_id"]
    changed = api.post(schedule_id, "change", operation="sync", write_target="branch-review", reason="Start writing")
    assert changed.status_code == 200, changed.text

    response = api.client.get(
        "/events", params={"related": f"schedule:{schedule_id}"}, headers=headers(schedule_fixtures.ADMIN_TOKEN)
    )

    assert response.status_code == 200, response.text
    changes = next(item for item in response.json()["items"] if item["event_type"].endswith("changed"))["details"][
        "changes"
    ]
    target = next(change for change in changes if change["field"] == "write_target")
    assert target["before"] is None
    assert target["after"] == "branch-review"


@pytest.mark.parametrize(
    ("roles", "hidden"),
    [((Role.PLANNER,), "sync"), ((Role.APPLIER,), None), ((Role.VIEWER,), None), ((Role.PLANNER, Role.APPLIER), None)],
)
def test_configuration_list_names_the_operation_of_a_schedule_the_account_cannot_view(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, roles: tuple[Role, ...], hidden: str | None
) -> None:
    api = schedule_api(monkeypatch, tmp_path)
    created = api.create(token=schedule_fixtures.ADMIN_TOKEN, write_target="branch-review")
    _roles(api.projection, "other", *roles)

    response = api.client.get("/schedules", params={"config_id": api.config_id}, headers=headers(OTHER_TOKEN))

    assert response.status_code == 200, response.text
    page = response.json()
    assert page["hidden_operation"] == hidden
    assert [item["schedule_id"] for item in page["items"]] == ([] if hidden else [created["schedule_id"]])
    assert created["name"] not in response.text if hidden else True


def test_an_operation_filter_or_a_later_page_names_no_hidden_schedule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = schedule_api(monkeypatch, tmp_path)
    api.create(token=schedule_fixtures.ADMIN_TOKEN, write_target="branch-review")
    _roles(api.projection, "other", Role.PLANNER)

    response = api.client.get(
        "/schedules", params={"config_id": api.config_id, "operation": "plan"}, headers=headers(OTHER_TOKEN)
    )

    assert response.status_code == 200, response.text
    assert response.json()["hidden_operation"] is None
