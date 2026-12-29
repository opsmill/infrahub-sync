"""The owner of a schedule and the start of the API process (spec 021, scenarios 14 and 15, research R8).

The owner is an account of the product store. A test disables it to make the owner unable to act.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("prefect")
pytest.importorskip("fastapi")

from infrahub_sync.product_store import ProductStoreProviderError
from infrahub_sync.service import schedules
from infrahub_sync.service.auth import Principal, StoreAccountResolver
from tests.service.accounts import IDLE_SECONDS
from tests.service.schedule_fixtures import ADMIN_TOKEN, ScheduleApi, restarted, schedule_api, started

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.product_store import ScheduleRecord

# Whether the owner's account is enabled when the API process starts again.
WITH_OWNER = True
WITHOUT_OWNER = False


@pytest.fixture(name="api")
def _api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ScheduleApi:
    return schedule_api(monkeypatch, tmp_path)


def _restart(
    api: ScheduleApi,
    _monkeypatch: pytest.MonkeyPatch,
    owner_enabled: bool,  # noqa: FBT001
    *,
    matched: bool = True,
) -> ScheduleApi:
    """Enable or disable the owner's account, start a new API process and run the step of its start.

    With ``matched`` false, the step runs once and may fail.
    """
    owner = api.projection.lookup_account(api.account_id("owner"))
    assert owner is not None
    if owner.disabled == owner_enabled:
        (api.enable if owner_enabled else api.disable)("owner")
    again = restarted(api)
    with started(again.client, again.schedules, matched=matched):
        pass
    return again


def test_a_start_of_the_api_stops_a_schedule_whose_owner_is_gone(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule_id = api.create()["schedule_id"]
    assert api.orchestration.by_slug(schedule_id).active is True

    again = _restart(api, monkeypatch, WITHOUT_OWNER)

    stored = again.stored(schedule_id)
    assert (stored.state, stored.state_reason, stored.owner) == (
        "stopped",
        "owner-not-found",
        again.account_id("owner"),
    )
    assert again.orchestration.by_slug(schedule_id).active is False
    assert stored.prefect_synced is True
    stopped = [
        event for event in again.projection.audit_events() if event.event_type == "infrahub_sync.schedule.stopped"
    ]
    assert len(stopped) == 1
    event = stopped[0]
    assert (event.actor, event.operation, event.outcome, event.reason) == (
        again.account_id("owner"),
        "schedule-start",
        "owner-not-found",
        None,
    )
    assert ("schedule", schedule_id) in {(resource.kind, resource.id) for resource in event.related}
    assert event.details is None


def test_the_stopped_schedule_shows_its_reason_and_no_next_start(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule_id = api.create()["schedule_id"]

    again = _restart(api, monkeypatch, WITHOUT_OWNER)
    response = again.client.get(f"/schedules/{schedule_id}", headers={"Authorization": f"Bearer {ADMIN_TOKEN}"})

    body = response.json()
    assert (body["state"], body["state_reason"], body["next_start_at"]) == ("stopped", "owner-not-found", None)


def test_a_second_start_writes_no_second_event(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch) -> None:
    api.create()

    again = _restart(api, monkeypatch, WITHOUT_OWNER)
    again = _restart(again, monkeypatch, WITHOUT_OWNER)

    assert again.event_types().count("infrahub_sync.schedule.stopped") == 1


def test_a_start_leaves_a_schedule_whose_owner_exists_and_a_paused_schedule(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = api.create()["schedule_id"]

    again = _restart(api, monkeypatch, WITH_OWNER)

    assert again.stored(kept).state == "active"
    assert again.post(kept, "pause").status_code == 200
    again = _restart(again, monkeypatch, WITHOUT_OWNER)
    assert again.stored(kept).state == "paused"
    assert "infrahub_sync.schedule.stopped" not in again.event_types()


def test_a_resume_is_refused_while_the_owner_is_gone(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch) -> None:
    schedule_id = api.create()["schedule_id"]
    again = _restart(api, monkeypatch, WITHOUT_OWNER)

    response = again.post(schedule_id, "resume", ADMIN_TOKEN)

    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "schedule-stopped"
    assert "owner-not-found" in error["message"]
    assert again.stored(schedule_id).state == "stopped"
    assert again.orchestration.by_slug(schedule_id).active is False
    refused = again.projection.audit_events()[-1]
    assert (refused.event_type, refused.outcome) == ("infrahub_sync.schedule.refused", "refused-schedule-stopped")


def test_a_resume_of_a_paused_schedule_whose_owner_is_gone_stops_it(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-013: a resume succeeds only when no reason to stop holds, also for a paused schedule."""
    schedule_id = api.create()["schedule_id"]
    assert api.post(schedule_id, "pause").status_code == 200
    again = _restart(api, monkeypatch, WITHOUT_OWNER)
    assert again.stored(schedule_id).state == "paused"

    response = again.post(schedule_id, "resume", ADMIN_TOKEN)

    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "schedule-stopped"
    assert "owner-not-found" in error["message"]
    assert "enable the account" in error["message"]
    stored = again.stored(schedule_id)
    assert (stored.state, stored.state_reason, stored.owner) == (
        "stopped",
        "owner-not-found",
        again.account_id("owner"),
    )
    assert again.orchestration.by_slug(schedule_id).active is False
    stopped = [
        event for event in again.projection.audit_events() if event.event_type == "infrahub_sync.schedule.stopped"
    ]
    assert [(event.actor, event.operation, event.outcome, event.reason) for event in stopped] == [
        (again.account_id("admin"), "schedule-resume", "owner-not-found", None)
    ]
    assert ("schedule", schedule_id) in {(resource.kind, resource.id) for resource in stopped[0].related}
    refused = again.projection.audit_events()[-1]
    assert (refused.event_type, refused.outcome) == ("infrahub_sync.schedule.refused", "refused-schedule-stopped")


def test_a_second_resume_of_the_stopped_schedule_writes_no_second_stop(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule_id = api.create()["schedule_id"]
    assert api.post(schedule_id, "pause").status_code == 200
    again = _restart(api, monkeypatch, WITHOUT_OWNER)
    assert again.post(schedule_id, "resume", ADMIN_TOKEN).status_code == 409

    response = again.post(schedule_id, "resume", ADMIN_TOKEN)

    assert response.status_code == 409, response.text
    assert again.event_types().count("infrahub_sync.schedule.stopped") == 1
    assert again.stored(schedule_id).state == "stopped"


def test_a_resume_that_stops_a_paused_schedule_saves_the_stop_in_one_write(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A schedule must never be left active with no reason when the second of two writes fails."""
    schedule_id = api.create()["schedule_id"]
    assert api.post(schedule_id, "pause").status_code == 200
    again = _restart(api, monkeypatch, WITHOUT_OWNER)
    writes: list[tuple[str, str | None, int]] = []
    update = again.projection.update_schedule

    def recorded(schedule: ScheduleRecord, **settings: Any) -> ScheduleRecord:  # noqa: ANN401 - passes them on.
        writes.append((schedule.state, schedule.state_reason, len(settings.get("events", ()))))
        return update(schedule, **settings)

    monkeypatch.setattr(again.projection, "update_schedule", recorded)

    response = again.post(schedule_id, "resume", ADMIN_TOKEN)

    assert response.status_code == 409, response.text
    assert writes == [("stopped", "owner-not-found", 1)]


def _store_fails(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, times: int) -> list[int]:
    """Make the list of schedules fail ``times`` times with a store error, then work; return the calls."""
    calls: list[int] = []
    real = api.projection.list_schedules

    def flaky(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - passes the page through.
        calls.append(len(calls))
        if len(calls) <= times:
            raise ProductStoreProviderError
        return real(*args, **kwargs)

    monkeypatch.setattr(api.projection, "list_schedules", flaky)
    monkeypatch.setattr(schedules, "_STOP_RETRY_SECONDS", 0)
    return calls


def test_a_start_retries_the_stop_step_after_a_store_error(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch) -> None:
    schedule_id = api.create()["schedule_id"]
    api.disable("owner")
    calls = _store_fails(api, monkeypatch, 2)

    again = _restart(api, monkeypatch, WITHOUT_OWNER)

    # Two attempts failed, and the third stopped the schedule.
    assert len(calls) > 2
    stored = again.stored(schedule_id)
    assert (stored.state, stored.state_reason) == ("stopped", "owner-not-found")
    assert again.orchestration.by_slug(schedule_id).active is False


def test_a_start_whose_stop_step_keeps_failing_logs_a_warning(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    schedule_id = api.create()["schedule_id"]
    api.disable("owner")
    calls = _store_fails(api, monkeypatch, 100)

    with caplog.at_level(logging.WARNING, logger=schedules.__name__):
        again = _restart(api, monkeypatch, WITHOUT_OWNER, matched=False)

    # The match with Prefect is skipped, so Prefect does not turn on a schedule that should be stopped.
    assert len(calls) == schedules._STOP_ATTEMPTS
    assert again.stored(schedule_id).state == "active"
    failed = [record for record in caplog.records if record.getMessage().startswith("schedules.stop_failed")]
    assert [record.levelno for record in failed] == [logging.WARNING]
    assert "error_class=ProductStoreProviderError" in failed[0].getMessage()


def test_a_resume_of_a_paused_schedule_whose_owner_exists_makes_it_active(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule_id = api.create()["schedule_id"]
    assert api.post(schedule_id, "pause").status_code == 200
    again = _restart(api, monkeypatch, WITH_OWNER)

    response = again.post(schedule_id, "resume")

    assert response.status_code == 200, response.text
    assert (response.json()["state"], response.json()["state_reason"]) == ("active", None)
    assert "infrahub_sync.schedule.stopped" not in again.event_types()


def test_a_resume_succeeds_when_the_owner_exists_again(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch) -> None:
    schedule_id = api.create()["schedule_id"]
    again = _restart(api, monkeypatch, WITHOUT_OWNER)

    again = _restart(again, monkeypatch, WITH_OWNER)
    assert again.stored(schedule_id).state == "stopped"
    response = again.post(schedule_id, "resume")

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["state"], body["state_reason"], body["owner"]) == ("active", None, "owner")
    assert body["next_start_at"] is not None
    assert again.orchestration.by_slug(schedule_id).active is True


def test_a_resume_after_repeated_failures_always_succeeds_and_clears_the_count(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    schedule_id = api.create()["schedule_id"]
    stored = api.stored(schedule_id)
    # The worker stops a schedule with the end of its fifth failed run, and no method of the
    # service sets the count, so the row is written as the store writes it then.
    with sqlite3.connect(tmp_path.resolve() / "product-records.sqlite3") as connection:
        connection.execute(
            "UPDATE schedules SET state = 'stopped', state_reason = 'repeated-failures', "
            "consecutive_failures = 5, prefect_synced = 0 WHERE schedule_id = ?",
            (schedule_id,),
        )
        connection.commit()
    assert api.stored(schedule_id).consecutive_failures == 5
    again = _restart(api, monkeypatch, WITH_OWNER)
    assert again.orchestration.by_slug(schedule_id).active is False
    assert again.stored(schedule_id).prefect_synced is True

    response = again.post(schedule_id, "resume")

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["state"], body["state_reason"], body["consecutive_failures"]) == ("active", None, 0)
    assert again.orchestration.by_slug(schedule_id).active is True
    assert again.stored(schedule_id).created_at == stored.created_at


def test_the_owner_lookup_returns_an_enabled_account_only(api: ScheduleApi) -> None:
    """The check of the owner reads the account in the store; it never reads a token."""
    resolver = StoreAccountResolver(api.projection, idle_seconds=IDLE_SECONDS)
    owner_id = api.account_id("owner")

    principal = resolver.principal_of(owner_id)

    assert principal == Principal(
        actor=owner_id,
        administrator=False,
        name="owner",
    )
    assert resolver.principal_of("acct_" + "0" * 32) is None
    assert resolver.principal_of("owner") is None
    api.disable("owner")
    assert resolver.principal_of(owner_id) is None
