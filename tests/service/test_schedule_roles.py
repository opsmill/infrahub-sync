"""Owner checks before a scheduled start, including the release of a queued start."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.service import flow as service_flow
from tests.product_store.test_contract import _projection_profile
from tests.service import schedule_fixtures
from tests.service import test_schedule_branch_review as review
from tests.service.schedule_fixtures import OTHER_TOKEN, WORKER_ID, headers, schedule_api
from tests.service.test_schedule_admission import HOUR, T0, _runs, _schedule, _start

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from typing import Any

    from infrahub_sync.product_store import ProductProjection, ScheduledStartResult


@pytest.mark.parametrize("target", ["branch-review", "default-branch"])
@pytest.mark.parametrize("queued", [False, True])
def test_a_disabled_owner_stops_the_schedule_once_before_destination_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str, *, queued: bool
) -> None:
    api = schedule_api(monkeypatch, tmp_path)
    sid = _schedule(api, write_target=target, overlap_policy="queue")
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
    api.disable("owner")
    monkeypatch.setattr(
        "infrahub_sync.service.flow._destination_not_ready", lambda *_: pytest.fail("destination accessed")
    )
    _start(monkeypatch, api, sid, T0)
    events = api.projection.audit_events()
    assert sum(event.outcome == "skipped-owner-not-found" for event in events) == 1
    assert sum(event.outcome == "owner-not-found" for event in events) == 1
    assert api.stored(sid).state_reason == "owner-not-found"
    assert api.stored(sid).state == "stopped"
    assert api.stored(sid).waiting_start_at is None
    assert len(_runs(api, sid)) == int(queued)
    _start(monkeypatch, api, sid, T0 + HOUR)
    assert api.projection.audit_events() == events
    taken = api.post(sid, "take-over", OTHER_TOKEN).json()
    assert (taken["owner"], taken["state"]) == ("other", "active")


@pytest.mark.usefixtures("netbox_runs_without_adapter_row")
def test_a_plan_schedule_creates_only_a_read_only_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api = schedule_api(monkeypatch, tmp_path)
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
    assert api.post(sid, "change", operation="sync").status_code == 422
    assert api.post(sid, "change", operation="sync", write_target="branch-review").status_code == 200


@pytest.mark.parametrize("settings", [{"write_target": "branch-review"}, {"write_when_left_out": False}])
def test_plan_refuses_explicit_write_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: dict[str, object]
) -> None:
    api = schedule_api(monkeypatch, tmp_path)
    response = api.client.post("/schedules", headers=headers(), json=api.body(operation="plan", **settings))
    assert response.status_code == 422


@pytest.fixture(params=["local", pytest.param("postgresql", marks=pytest.mark.integration)])
def role_store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "schedule admission authority")


def test_a_disable_between_decision_and_locked_start_stops_the_schedule(
    role_store: ProductProjection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(schedule_fixtures, "local_product_projection", lambda _path: role_store)
    api = schedule_api(monkeypatch, tmp_path)
    sid = _schedule(api)
    previous = role_store.admit_scheduled_start

    def disable_before_commit(*args: Any, **kwargs: Any) -> ScheduledStartResult:  # noqa: ANN401 - forwards the store call
        monkeypatch.setattr(role_store, "admit_scheduled_start", previous)
        api.disable("owner")
        return previous(*args, **kwargs)

    monkeypatch.setattr(role_store, "admit_scheduled_start", disable_before_commit)
    _start(monkeypatch, api, sid, T0)
    assert not _runs(api, sid)
    assert api.stored(sid).state_reason == "owner-not-found"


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
