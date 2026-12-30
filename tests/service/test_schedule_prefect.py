"""The Prefect schedule of each stored schedule, and the step that makes Prefect match the store (spec 021, R1, R13)."""

from __future__ import annotations

import asyncio
import logging
import socket
import threading
import time
from dataclasses import replace
from datetime import timedelta
from itertools import pairwise
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest

pytest.importorskip("prefect")
pytest.importorskip("fastapi")

import httpx
from prefect.client.orchestration import PrefectClient
from prefect.client.schemas.schedules import CronSchedule, IntervalSchedule
from prefect.exceptions import ObjectNotFound, PrefectException
from prefect.settings import PREFECT_API_REQUEST_TIMEOUT, PREFECT_CLIENT_MAX_RETRIES, temporary_settings
from structlog.testing import capture_logs

from infrahub_sync.product_store import ProductStoreProviderError
from infrahub_sync.service import app as app_module
from infrahub_sync.service import schedules, serve
from infrahub_sync.service.models import ScheduleActionRequest
from infrahub_sync.service.orchestration import (
    DeploymentSchedule,
    ObservedDeploymentSchedule,
    OrchestrationUnavailableError,
    PrefectOrchestration,
)
from infrahub_sync.service.schedules import match_prefect_schedules
from infrahub_sync.service.service import ServiceAPIError
from tests.service.schedule_fixtures import (
    MATCH_TIME_LIMIT,
    FakeOrchestration,
    ScheduleApi,
    headers,
    restarted,
    schedule_api,
    started,
    sync_configuration,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from prefect.client.schemas.actions import DeploymentScheduleCreate


PROVIDER_CANARY = "provider-endpoint-and-secret-canary"


@pytest.fixture(name="api")
def _api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ScheduleApi:
    return schedule_api(monkeypatch, tmp_path)


def _match(api: ScheduleApi) -> None:
    asyncio.run(match_prefect_schedules(api.projection, api.orchestration))


# ---------------------------------------------------------------------------
# Each request hands the right schedule to the task manager
# ---------------------------------------------------------------------------


def test_create_hands_the_cadence_the_slug_and_the_parameters_to_the_task_manager(api: ScheduleApi) -> None:
    created = api.create(cron="0 2 * * *", timezone="Europe/Paris")
    schedule_id = created["schedule_id"]

    held = api.orchestration.by_slug(schedule_id)

    assert (held.slug, held.cron, held.timezone, held.active) == (schedule_id, "0 2 * * *", "Europe/Paris", True)
    assert held.parameters == {"schedule_id": schedule_id, "stage": "sync"}
    assert api.orchestration.calls == [("create", schedule_id)]
    stored = api.stored(schedule_id)
    assert stored.prefect_synced is True
    assert stored.prefect_schedule_id == held.orchestrator_id


def test_change_pause_resume_and_delete_update_the_schedule_of_the_task_manager(api: ScheduleApi) -> None:
    schedule_id = api.create()["schedule_id"]
    first = api.orchestration.by_slug(schedule_id).orchestrator_id

    assert api.post(schedule_id, "change", cron="30 3 * * 1", timezone="UTC").status_code == 200
    held = api.orchestration.by_slug(schedule_id)
    assert (held.cron, held.timezone, held.active, held.orchestrator_id) == ("30 3 * * 1", "UTC", True, first)

    assert api.post(schedule_id, "pause").status_code == 200
    assert api.orchestration.by_slug(schedule_id).active is False
    assert api.stored(schedule_id).prefect_synced is True

    assert api.post(schedule_id, "resume").status_code == 200
    assert api.orchestration.by_slug(schedule_id).active is True

    deleted = api.post(schedule_id, "delete")
    assert deleted.status_code == 200
    assert api.orchestration.slugs() == set()
    assert deleted.json()["prefect_synced"] is True
    assert api.stored(schedule_id).prefect_schedule_id is None
    assert api.orchestration.calls == [
        ("create", schedule_id),
        ("update", schedule_id),
        ("update", schedule_id),
        ("update", schedule_id),
        ("delete", schedule_id),
    ]


def test_a_request_that_changes_nothing_writes_nothing_to_the_task_manager(api: ScheduleApi) -> None:
    schedule_id = api.create()["schedule_id"]

    assert api.post(schedule_id, "resume").status_code == 200
    assert api.client.get("/schedules", headers=headers()).status_code == 200

    assert api.orchestration.calls == [("create", schedule_id)]


# ---------------------------------------------------------------------------
# Prefect creates the flow runs at once after a change of the schedules
# ---------------------------------------------------------------------------


def test_each_request_that_changes_a_prefect_schedule_asks_prefect_to_create_the_flow_runs_now(
    api: ScheduleApi,
) -> None:
    """Prefect's scheduler loop runs once a minute; a start within that minute needs its flow run now."""
    schedule_id = api.create()["schedule_id"]
    assert api.orchestration.run_creations == 1

    for action in ("pause", "resume", "delete"):
        assert api.post(schedule_id, action).status_code == 200

    assert api.orchestration.run_creations == 4


def test_a_request_or_a_match_that_changes_no_prefect_schedule_does_not_ask_for_flow_runs(api: ScheduleApi) -> None:
    schedule_id = api.create()["schedule_id"]

    assert api.post(schedule_id, "resume").status_code == 200
    _match(api)

    assert api.orchestration.run_creations == 1


def test_a_match_that_deletes_a_prefect_schedule_of_no_stored_schedule_asks_for_flow_runs(api: ScheduleApi) -> None:
    """Prefect deletes the waiting flow runs of every schedule when one schedule is deleted."""
    api.create()
    stray = DeploymentSchedule(slug="s-" + "b" * 32, cron="* * * * *", timezone="UTC", active=True)
    api.orchestration.schedules["stray"] = replace(stray, orchestrator_id="stray")
    api.orchestration.run_creations = 0

    _match(api)

    assert api.orchestration.run_creations == 1


def test_a_failed_request_for_flow_runs_is_logged_and_the_schedule_is_created_and_synced(api: ScheduleApi) -> None:
    """Prefect's scheduler still creates the flow runs at its next loop, so the request does not fail."""
    api.orchestration.runs_unavailable = True

    with capture_logs() as logs:
        created = api.create()

    assert created["prefect_synced"] is True
    assert api.stored(created["schedule_id"]).prefect_synced is True
    assert {"event": "schedules.flow_runs_not_created", "error_class": "ReadTimeout", "log_level": "warning"} in logs


# ---------------------------------------------------------------------------
# The task manager cannot be reached
# ---------------------------------------------------------------------------


def test_a_failed_call_answers_503_and_the_schedule_is_stored_and_not_synced(api: ScheduleApi) -> None:
    api.orchestration.unavailable = True

    response = api.client.post("/schedules", json=api.body(), headers=headers())

    assert response.status_code == 503, response.text
    error = response.json()["error"]
    assert error["code"] == "orchestration-unavailable"
    assert error["mutation_id"] is not None
    listed = api.client.get("/schedules", headers=headers()).json()["items"]
    assert [(item["name"], item["state"], item["prefect_synced"]) for item in listed] == [
        ("from-netbox-nightly", "active", False)
    ]
    assert api.orchestration.slugs() == set()
    assert api.event_types() == ["infrahub_sync.schedule.created"]


def test_a_store_error_of_the_match_answers_503_with_a_message_that_names_the_product_database(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*_args: object) -> None:  # noqa: RUF029
        raise ProductStoreProviderError

    monkeypatch.setattr(schedules, "match_prefect_schedules", fail)

    response = api.client.post("/schedules", json=api.body(), headers=headers())

    assert response.status_code == 503, response.text
    error = response.json()["error"]
    assert error["code"] == "orchestration-unavailable"
    assert "product database failed" in error["message"]
    assert "task manager could not be reached" not in error["message"]


@pytest.mark.parametrize("failure", ["orchestration", "product-store"])
def test_the_answer_says_when_the_schedules_are_matched_again(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    async def fail(*_args: object) -> None:  # noqa: RUF029 - replaces a coroutine function.
        if failure == "product-store":
            raise ProductStoreProviderError
        message = "the orchestrator could not be reached"
        raise OrchestrationUnavailableError(message, error_class="ConnectError")

    monkeypatch.setattr(schedules, "match_prefect_schedules", fail)

    message = api.client.post("/schedules", json=api.body(), headers=headers()).json()["error"]["message"]

    # The liveness loop and the repeated match of the start can come earlier, so the answer names the latest moment.
    assert message.endswith("again at the latest at the next change to a schedule or at a restart of the Sync API")


def test_the_accepted_event_carries_the_time_of_the_change_it_records(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The match with Prefect takes time; the event and the record keep the time of the decision."""
    start = api.schedules._clock()
    ticks = iter(range(1000))
    monkeypatch.setattr(api.schedules, "_clock", lambda: start + timedelta(seconds=next(ticks)))

    response = api.client.post("/schedules", json=api.body(), headers=headers())

    assert response.status_code == 201, response.text
    stored = api.stored(response.json()["schedule_id"])
    (created,) = [
        event for event in api.projection.audit_events() if event.event_type == "infrahub_sync.schedule.created"
    ]
    assert created.created_at == stored.created_at


def test_the_next_schedule_request_repairs_the_schedule(api: ScheduleApi) -> None:
    api.orchestration.unavailable = True
    request_headers = headers(key="create-once")
    assert api.client.post("/schedules", json=api.body(), headers=request_headers).status_code == 503
    schedule_id = api.client.get("/schedules", headers=headers()).json()["items"][0]["schedule_id"]

    api.orchestration.unavailable = False
    again = api.client.post("/schedules", json=api.body(), headers=request_headers)

    assert again.status_code == 201, again.text
    assert again.json()["schedule_id"] == schedule_id
    assert api.orchestration.by_slug(schedule_id).active is True
    assert api.get(schedule_id)["prefect_synced"] is True
    assert len(api.client.get("/schedules", headers=headers()).json()["items"]) == 1


def test_a_request_on_another_schedule_repairs_the_first(api: ScheduleApi) -> None:
    api.orchestration.unavailable = True
    assert api.client.post("/schedules", json=api.body(), headers=headers()).status_code == 503
    first = api.client.get("/schedules", headers=headers()).json()["items"][0]["schedule_id"]
    api.orchestration.unavailable = False
    other_config = api.projection.create_configuration(sync_configuration("from-nautobot")).config_id

    api.create(name="from-nautobot-nightly", config_id=other_config)

    assert api.orchestration.by_slug(first).active is True
    assert api.get(first)["prefect_synced"] is True


@pytest.mark.parametrize("action", ["pause", "delete", "change"])
def test_a_failed_call_of_an_action_answers_503_and_a_restart_repairs_it(api: ScheduleApi, action: str) -> None:
    schedule_id = api.create()["schedule_id"]
    api.orchestration.unavailable = True

    response = api.post(schedule_id, action, **({"cron": "0 4 * * *"} if action == "change" else {}))

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "orchestration-unavailable"
    stored = api.stored(schedule_id)
    assert stored.prefect_synced is False
    assert stored.state == {"pause": "paused", "delete": "deleted", "change": "active"}[action]
    # The task manager still holds the schedule as it was before the request.
    assert api.orchestration.by_slug(schedule_id).active is True
    assert api.orchestration.by_slug(schedule_id).cron == "0 2 * * *"

    api.orchestration.unavailable = False
    again = restarted(api)
    with started(again.client, again.schedules):
        pass

    if action == "delete":
        assert again.orchestration.slugs() == set()
    else:
        held = again.orchestration.by_slug(schedule_id)
        assert (held.active, held.cron) == ((True, "0 4 * * *") if action == "change" else (False, "0 2 * * *"))
        assert again.stored(schedule_id).prefect_synced is True


def test_the_api_starts_when_the_task_manager_cannot_be_reached(api: ScheduleApi) -> None:
    schedule_id = api.create()["schedule_id"]
    assert api.post(schedule_id, "pause").status_code == 200
    api.orchestration.schedules.clear()
    api.orchestration.unavailable = True
    again = restarted(api)

    with started(again.client, again.schedules, matched=False) as client:
        response = client.get("/version")

    assert response.status_code == 200
    assert again.orchestration.slugs() == set()

    api.orchestration.unavailable = False
    again = restarted(api)
    with started(again.client, again.schedules):
        pass
    assert api.orchestration.by_slug(schedule_id).active is False


def _break_the_task_manager(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the task manager fail with an error that is not the one of a failed request."""

    async def fail() -> tuple[()]:  # noqa: RUF029 - replaces a coroutine function.
        raise RuntimeError(PROVIDER_CANARY)

    monkeypatch.setattr(api.orchestration, "read_schedules", fail)


def test_another_failure_of_the_task_manager_answers_503_and_saves_the_answer_and_the_event(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    request_headers = headers(key="create-once")
    with monkeypatch.context() as broken:
        _break_the_task_manager(api, broken)
        response = api.client.post("/schedules", json=api.body(), headers=request_headers)

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "orchestration-unavailable"
    assert PROVIDER_CANARY not in response.text
    assert api.event_types() == ["infrahub_sync.schedule.created"]

    again = api.client.post("/schedules", json=api.body(), headers=request_headers)

    assert again.status_code == 201, again.text
    assert api.orchestration.by_slug(again.json()["schedule_id"]).active is True
    assert api.event_types() == ["infrahub_sync.schedule.created", "infrahub_sync.schedule.replayed"]


def test_the_api_starts_when_the_task_manager_fails_in_another_way(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule_id = api.create()["schedule_id"]
    _break_the_task_manager(api, monkeypatch)
    again = restarted(api)

    with started(again.client, again.schedules, matched=False) as client:
        response = client.get("/version")

    assert response.status_code == 200
    assert again.stored(schedule_id).state == "active"


# ---------------------------------------------------------------------------
# The match step
# ---------------------------------------------------------------------------


def test_a_schedule_that_someone_changed_in_the_task_manager_is_put_back(api: ScheduleApi) -> None:
    schedule_id = api.create()["schedule_id"]
    held = api.orchestration.by_slug(schedule_id)
    assert held.orchestrator_id is not None
    api.orchestration.schedules[held.orchestrator_id] = replace(held, cron="*/5 * * * *", active=False)
    api.orchestration.calls.clear()

    _match(api)

    restored = api.orchestration.by_slug(schedule_id)
    assert (restored.cron, restored.timezone, restored.active) == ("0 2 * * *", "Europe/Paris", True)
    assert api.orchestration.calls == [("update", schedule_id)]


def test_a_schedule_with_other_parameters_or_another_cadence_is_put_back(api: ScheduleApi) -> None:
    schedule_id = api.create()["schedule_id"]
    held = api.orchestration.by_slug(schedule_id)
    assert held.orchestrator_id is not None
    del api.orchestration.schedules[held.orchestrator_id]
    api.orchestration.foreign.append(
        ObservedDeploymentSchedule(orchestrator_id=held.orchestrator_id, slug=schedule_id, schedule=None)
    )

    _match(api)

    api.orchestration.foreign.clear()
    assert api.orchestration.by_slug(schedule_id).orchestrator_id == held.orchestrator_id
    assert api.orchestration.calls[-1] == ("update", schedule_id)


def test_a_schedule_that_the_task_manager_lost_is_created_again(api: ScheduleApi) -> None:
    schedule_id = api.create()["schedule_id"]
    api.orchestration.schedules.clear()

    _match(api)

    assert api.orchestration.by_slug(schedule_id).active is True
    assert api.stored(schedule_id).prefect_schedule_id == api.orchestration.by_slug(schedule_id).orchestrator_id


def test_a_schedule_of_the_task_manager_that_no_stored_schedule_has_is_deleted(api: ScheduleApi) -> None:
    schedule_id = api.create()["schedule_id"]
    stale = "s-" + "f" * 32
    api.orchestration.schedules["stale-id"] = DeploymentSchedule(
        slug=stale, cron="0 1 * * *", timezone="UTC", active=True, orchestrator_id="stale-id"
    )
    duplicate = replace(api.orchestration.by_slug(schedule_id), orchestrator_id="duplicate-id")
    api.orchestration.foreign.append(
        ObservedDeploymentSchedule(orchestrator_id="duplicate-id", slug=schedule_id, schedule=duplicate)
    )

    _match(api)

    assert api.orchestration.slugs() == {schedule_id}
    assert api.orchestration.foreign == []


def test_a_schedule_that_was_stored_after_the_match_read_the_store_keeps_its_prefect_schedule(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule_id = api.create()["schedule_id"]
    api.orchestration.calls.clear()
    # The match reads the store before another request stores the schedule and hands it to the task manager.
    monkeypatch.setattr(schedules, "_all_schedules", lambda *_arguments: ())

    _match(api)

    assert api.orchestration.slugs() == {schedule_id}
    assert api.orchestration.calls == []
    assert api.stored(schedule_id).prefect_schedule_id is not None


def test_the_match_reads_every_page_of_the_stored_schedules(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch) -> None:
    created = [api.create()["schedule_id"]]
    for index in range(2):
        config_id = api.projection.create_configuration(sync_configuration(f"source-{index}")).config_id
        created.append(api.create(name=f"schedule-{index}", config_id=config_id)["schedule_id"])
    api.orchestration.calls.clear()
    monkeypatch.setattr(schedules, "_MATCH_PAGE_SIZE", 1)

    _match(api)

    assert api.orchestration.slugs() == set(created)
    assert api.orchestration.calls == []
    api.orchestration.schedules.clear()
    _match(api)
    assert api.orchestration.slugs() == set(created)


def test_a_schedule_of_the_task_manager_with_another_slug_is_left_as_it_is(api: ScheduleApi) -> None:
    api.create()
    foreign = [
        ObservedDeploymentSchedule(orchestrator_id="by-hand", slug="every-hour", schedule=None),
        ObservedDeploymentSchedule(orchestrator_id="no-slug", slug=None, schedule=None),
    ]
    api.orchestration.foreign.extend(foreign)
    api.orchestration.calls.clear()

    _match(api)

    assert api.orchestration.foreign == foreign
    assert api.orchestration.calls == []


def test_a_match_that_finds_nothing_to_do_writes_nothing(api: ScheduleApi) -> None:
    schedule_id = api.create()["schedule_id"]
    updated_at = api.stored(schedule_id).updated_at
    api.orchestration.calls.clear()

    _match(api)

    assert api.orchestration.calls == []
    assert api.stored(schedule_id).updated_at == updated_at


def test_a_match_that_fails_raises_and_marks_the_schedule_it_was_writing(api: ScheduleApi) -> None:
    schedule_id = api.create()["schedule_id"]
    api.orchestration.schedules.clear()

    async def refuse(schedule: DeploymentSchedule) -> str:  # noqa: RUF029 - replaces a coroutine function.
        del schedule
        message = "the orchestrator could not be reached"
        raise OrchestrationUnavailableError(message)

    api.orchestration.create_schedule = refuse  # ty: ignore[invalid-assignment]

    with pytest.raises(OrchestrationUnavailableError):
        _match(api)

    assert api.stored(schedule_id).prefect_synced is False


# ---------------------------------------------------------------------------
# The Prefect client calls
# ---------------------------------------------------------------------------


class _PrefectClient:
    """The schedule methods of the Prefect client, over one deployment held in memory."""

    def __init__(self) -> None:
        self.deployment_id = uuid4()
        self.names: list[str] = []
        self.schedules: dict[UUID, SimpleNamespace] = {}
        self.error: Exception | None = None
        self.requests: list[tuple[str, str, dict[str, object]]] = []

    def _fail(self) -> None:
        if self.error is not None:
            raise self.error

    async def read_deployment_by_name(self, name: str) -> SimpleNamespace:
        self._fail()
        self.names.append(name)
        return SimpleNamespace(id=self.deployment_id)

    async def read_deployment_schedules(self, deployment_id: UUID) -> list[Any]:
        assert deployment_id == self.deployment_id
        return list(self.schedules.values())

    async def create_deployment_schedules(
        self, deployment_id: UUID, schedules: list[DeploymentScheduleCreate]
    ) -> list[Any]:
        assert deployment_id == self.deployment_id
        created = []
        for schedule in schedules:
            entry = SimpleNamespace(
                id=uuid4(),
                schedule=schedule.schedule,
                active=schedule.active,
                parameters=schedule.parameters,
                slug=schedule.slug,
            )
            self.schedules[entry.id] = entry
            created.append(entry)
        return created

    async def update_deployment_schedule(  # noqa: PLR0913, PLR0917 - the signature of the Prefect client.
        self,
        deployment_id: UUID,
        schedule_id: UUID,
        active: bool | None = None,  # noqa: FBT001 - the signature of the Prefect client.
        schedule: object = None,
        max_scheduled_runs: int | None = None,
        parameters: dict[str, Any] | None = None,
        slug: str | None = None,
    ) -> None:
        assert deployment_id == self.deployment_id
        assert max_scheduled_runs is None
        if schedule_id not in self.schedules:
            raise ObjectNotFound(http_exc=RuntimeError("not found"))
        self.schedules[schedule_id] = SimpleNamespace(
            id=schedule_id, schedule=schedule, active=active, parameters=parameters, slug=slug
        )

    async def delete_deployment_schedule(self, deployment_id: UUID, schedule_id: UUID) -> None:
        assert deployment_id == self.deployment_id
        if schedule_id not in self.schedules:
            raise ObjectNotFound(http_exc=RuntimeError("not found"))
        del self.schedules[schedule_id]

    async def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        path_params: dict[str, Any] | None = None,
        **kwargs: object,
    ) -> httpx.Response:
        self._fail()
        assert params is None
        self.requests.append((method, path.format(**(path_params or {})), kwargs))
        return httpx.Response(200)


_SLUG = "s-" + "a" * 32
_WANTED = DeploymentSchedule(slug=_SLUG, cron="0 2 * * *", timezone="Europe/Paris", active=True)


def _orchestration(client: _PrefectClient) -> PrefectOrchestration:
    return PrefectOrchestration(client)  # ty: ignore[invalid-argument-type]


async def test_the_prefect_schedule_holds_the_cron_the_time_zone_the_slug_and_the_parameters() -> None:
    client = _PrefectClient()

    identifier = await _orchestration(client).create_schedule(_WANTED)

    assert client.names == ["infrahub-sync-service/run"]
    entry = client.schedules[UUID(identifier)]
    assert isinstance(entry.schedule, CronSchedule)
    assert (entry.schedule.cron, entry.schedule.timezone) == ("0 2 * * *", "Europe/Paris")
    assert (entry.active, entry.slug) == (True, _SLUG)
    assert entry.parameters == {"schedule_id": _SLUG, "stage": "sync"}


async def test_the_schedules_of_the_deployment_are_read_back_as_they_were_written() -> None:
    client = _PrefectClient()
    orchestration = _orchestration(client)
    identifier = await orchestration.create_schedule(_WANTED)

    (observed,) = await orchestration.read_schedules()

    assert observed.orchestrator_id == identifier
    assert observed.slug == _SLUG
    assert observed.schedule is not None
    assert observed.schedule.matches(_WANTED)


async def test_a_schedule_that_the_sync_api_did_not_write_matches_no_stored_schedule() -> None:
    client = _PrefectClient()
    orchestration = _orchestration(client)
    await orchestration.create_schedule(_WANTED)
    (entry,) = client.schedules.values()
    by_hand = [
        SimpleNamespace(id=uuid4(), schedule=entry.schedule, active=True, parameters={}, slug=_SLUG),
        SimpleNamespace(
            id=uuid4(), schedule=IntervalSchedule(interval=timedelta(hours=1)), active=True, parameters={}, slug=_SLUG
        ),
        SimpleNamespace(id=uuid4(), schedule=entry.schedule, active=True, parameters=entry.parameters, slug=None),
    ]
    client.schedules = {item.id: item for item in by_hand}

    observed = await orchestration.read_schedules()

    assert [item.schedule for item in observed] == [None, None, None]
    assert [item.slug for item in observed] == [_SLUG, _SLUG, None]


async def test_an_update_sets_the_cadence_the_active_flag_the_slug_and_the_parameters() -> None:
    client = _PrefectClient()
    orchestration = _orchestration(client)
    identifier = await orchestration.create_schedule(_WANTED)

    await orchestration.update_schedule(identifier, replace(_WANTED, cron="30 3 * * *", timezone="UTC", active=False))

    entry = client.schedules[UUID(identifier)]
    assert (entry.schedule.cron, entry.schedule.timezone, entry.active, entry.slug) == (
        "30 3 * * *",
        "UTC",
        False,
        _SLUG,
    )
    assert entry.parameters == {"schedule_id": _SLUG, "stage": "sync"}


async def test_a_delete_removes_the_schedule_and_a_schedule_that_is_gone_counts_as_deleted() -> None:
    client = _PrefectClient()
    orchestration = _orchestration(client)
    identifier = await orchestration.create_schedule(_WANTED)

    await orchestration.delete_schedule(identifier)
    await orchestration.delete_schedule(identifier)

    assert client.schedules == {}


async def test_the_flow_runs_are_created_by_prefect_from_the_current_time() -> None:
    """No start time is sent: Prefect creates the flow runs from now, as its scheduler loop does."""
    client = _PrefectClient()

    await _orchestration(client).create_scheduled_runs()

    assert client.requests == [("POST", f"/deployments/{client.deployment_id}/schedule", {"json": {}})]


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused http://prefect.internal:4200"),
        TimeoutError(),
        ObjectNotFound(http_exc=RuntimeError()),
    ],
)
async def test_a_failed_prefect_call_is_reported_without_its_address(error: Exception) -> None:
    client = _PrefectClient()
    orchestration = _orchestration(client)
    identifier = str(uuid4())
    client.error = error
    calls = (
        orchestration.read_schedules(),
        orchestration.create_schedule(_WANTED),
        orchestration.update_schedule(identifier, _WANTED),
        orchestration.delete_schedule(identifier),
        orchestration.create_scheduled_runs(),
    )

    for call in calls:
        with pytest.raises(OrchestrationUnavailableError) as raised:
            await call
        assert "prefect.internal" not in str(raised.value)
        assert raised.value.error_class == type(error).__name__
        assert raised.value.__cause__ is None


async def test_an_update_of_a_schedule_that_prefect_no_longer_holds_is_reported() -> None:
    with pytest.raises(OrchestrationUnavailableError):
        await _orchestration(_PrefectClient()).update_schedule(str(uuid4()), _WANTED)


async def test_another_prefect_error_is_reported_as_unavailable() -> None:
    client = _PrefectClient()
    client.error = PrefectException("refused http://prefect.internal:4200")

    with pytest.raises(OrchestrationUnavailableError) as raised:
        await _orchestration(client).read_schedules()

    assert raised.value.error_class == "PrefectException"
    assert "prefect.internal" not in str(raised.value)


async def test_a_cadence_that_prefect_refuses_is_reported_as_unavailable() -> None:
    """The Prefect objects are built inside the boundary, so a refused value is not an unexpected error."""
    orchestration = _orchestration(_PrefectClient())
    refused = replace(_WANTED, cron="not a cron")

    with pytest.raises(OrchestrationUnavailableError) as created:
        await orchestration.create_schedule(refused)
    with pytest.raises(OrchestrationUnavailableError) as updated:
        await orchestration.update_schedule(str(uuid4()), refused)

    assert created.value.error_class == updated.value.error_class == "ValidationError"


async def test_an_orchestrator_identifier_that_is_not_one_is_reported_as_unavailable() -> None:
    orchestration = _orchestration(_PrefectClient())

    for call in (orchestration.update_schedule("not-a-uuid", _WANTED), orchestration.delete_schedule("not-a-uuid")):
        with pytest.raises(OrchestrationUnavailableError) as raised:
            await call
        assert raised.value.error_class == "ValueError"


def test_a_failed_schedule_does_not_stop_the_match_of_the_others(api: ScheduleApi) -> None:
    first = api.create()["schedule_id"]
    other_config = api.projection.create_configuration(sync_configuration("from-nautobot")).config_id
    second = api.create(name="from-nautobot-nightly", config_id=other_config)["schedule_id"]
    api.orchestration.schedules.clear()
    create = api.orchestration.create_schedule

    async def refuse_one(schedule: DeploymentSchedule) -> str:
        # The newest schedule is matched first.
        if schedule.slug == second:
            message = "the orchestrator could not be reached"
            raise OrchestrationUnavailableError(message, error_class="ConnectError")
        return await create(schedule)

    api.orchestration.create_schedule = refuse_one  # ty: ignore[invalid-assignment]

    with pytest.raises(OrchestrationUnavailableError):
        _match(api)

    assert api.orchestration.slugs() == {first}
    assert (api.stored(first).prefect_synced, api.stored(second).prefect_synced) == (True, False)


def test_a_store_error_of_the_match_is_logged_apart_from_an_unreachable_task_manager(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.create()

    def refuse(*_args: object, **_kwargs: object) -> bool:
        raise ProductStoreProviderError

    monkeypatch.setattr(api.projection, "record_schedule_prefect_sync", refuse)
    api.orchestration.schedules.clear()

    with capture_logs() as logs:
        assert asyncio.run(api.schedules._matched()) is False

    assert [(entry["event"], entry["log_level"], entry["error_class"]) for entry in logs] == [
        # The schedule was synced, and the store cannot record that it no longer is.
        ("schedules.not_synced_unrecorded", "warning", "ProductStoreProviderError"),
        ("schedules.match_store_failed", "error", "ProductStoreProviderError"),
    ]


def test_an_unexpected_error_of_the_match_is_logged_at_error_level_with_its_class(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    _break_the_task_manager(api, monkeypatch)

    with capture_logs() as logs:
        assert asyncio.run(api.schedules._matched()) is False

    assert [(entry["event"], entry["log_level"], entry["error_class"]) for entry in logs] == [
        ("schedules.match_failed", "error", "RuntimeError")
    ]
    assert PROVIDER_CANARY not in str(logs)


# ---------------------------------------------------------------------------
# One attempt of the start of the API process, and what it logs (spec 041, FR-014)
# ---------------------------------------------------------------------------

BOOTSTRAP_COMMAND = "python -m infrahub_sync.service.bootstrap"


def _start(api: ScheduleApi) -> object:
    """Run one attempt of the start step, and return its failure, or ``None``."""
    return asyncio.run(api.schedules.start())


def _fail_the_read(api: ScheduleApi, broken: pytest.MonkeyPatch) -> None:
    """Make the task manager refuse every call, as when it cannot be reached."""
    broken.setattr(api.orchestration, "unavailable", True)


def _fail_the_stop_step(api: ScheduleApi, broken: pytest.MonkeyPatch) -> None:
    """Make the store refuse the list of the schedules, which the stop step reads first."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise ProductStoreProviderError

    broken.setattr(schedules, "_STOP_RETRY_SECONDS", 0)
    broken.setattr(api.projection, "list_schedules", refuse)


def _fail_only_the_stop_step(api: ScheduleApi, broken: pytest.MonkeyPatch) -> None:
    """Make the store refuse the account of an owner, which the stop step reads and the match does not."""

    def refuse(_account_id: str) -> None:
        raise ProductStoreProviderError

    broken.setattr(schedules, "_STOP_RETRY_SECONDS", 0)
    broken.setattr(api.schedules._resolver, "principal_of", refuse)


def _fail_the_store_in_the_match(api: ScheduleApi, broken: pytest.MonkeyPatch) -> None:
    """Make the store fail in the match itself, after the stop step."""

    async def refuse(*_args: object) -> None:  # noqa: RUF029 - replaces a coroutine function.
        raise ProductStoreProviderError

    del api
    broken.setattr(schedules, "match_prefect_schedules", refuse)


def _break_the_stop_step(api: ScheduleApi, broken: pytest.MonkeyPatch) -> None:
    """Make the stop step fail with an error that it does not expect."""

    def fail(_account_id: str) -> None:
        raise RuntimeError(PROVIDER_CANARY)

    broken.setattr(api.schedules._resolver, "principal_of", fail)


# Each failure, and the level of its line when it is new: a failure of the product store and an unexpected error
# are errors, and a task manager that cannot be reached is a warning, as for a schedule request.
_FAILURES: tuple[tuple[Callable[[ScheduleApi, pytest.MonkeyPatch], None], int], ...] = (
    (_fail_the_read, logging.WARNING),
    (_fail_the_stop_step, logging.ERROR),
    (_fail_the_store_in_the_match, logging.ERROR),
    (_break_the_task_manager, logging.ERROR),
    (_break_the_stop_step, logging.ERROR),
)


def _logged(caplog: pytest.LogCaptureFixture) -> list[tuple[int, str]]:
    """Return the level and the text of each line of the schedule service, and forget the lines."""
    lines = [(record.levelno, record.getMessage()) for record in caplog.records if record.name == schedules.__name__]
    caplog.clear()
    return lines


def test_a_failed_stop_step_skips_the_match_and_fails_the_attempt(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A match after a failed stop step could turn on a schedule that should be stopped."""
    schedule_id = api.create()["schedule_id"]
    api.orchestration.schedules.clear()

    with monkeypatch.context() as broken:
        # Only the stop step fails: a match would succeed, and would create the schedule in Prefect.
        _fail_only_the_stop_step(api, broken)
        failure = _start(api)

    assert failure is not None
    assert api.orchestration.slugs() == set()
    assert _start(api) is None
    assert api.orchestration.slugs() == {schedule_id}


@pytest.mark.parametrize(("fail", "level_of_a_new_failure"), _FAILURES)
def test_a_repeated_failure_of_the_start_is_a_debug_line_and_the_success_after_it_an_info_line(
    api: ScheduleApi,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    fail: Callable[[ScheduleApi, pytest.MonkeyPatch], None],
    level_of_a_new_failure: int,
) -> None:
    api.create()
    caplog.set_level(logging.DEBUG, logger=schedules.__name__)
    caplog.clear()

    with monkeypatch.context() as broken:
        fail(api, broken)
        assert _start(api) is not None
        first = _logged(caplog)
        assert _start(api) is not None
        second = _logged(caplog)
    assert _start(api) is None
    success = _logged(caplog)
    assert _start(api) is None

    *retries, (level, _text) = first
    assert level == level_of_a_new_failure
    # The stop step tries a failed store again before the attempt fails.
    assert all(retry == logging.WARNING and "stop_retried" in text for retry, text in retries)
    assert {level for level, _text in second} == {logging.DEBUG}
    assert [text for _level, text in second] == [text for _level, text in first]
    assert [level for level, _text in success] == [logging.INFO]
    assert _logged(caplog) == []
    assert PROVIDER_CANARY not in str((first, second, success))


def test_a_failure_of_the_start_that_differs_from_the_one_before_is_not_a_debug_line(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    api.create()
    caplog.set_level(logging.DEBUG, logger=schedules.__name__)
    caplog.clear()

    for fail in (_fail_the_read, _break_the_task_manager, _fail_the_read):
        with monkeypatch.context() as broken:
            fail(api, broken)
            assert _start(api) is not None

    assert _logged(caplog) == [
        (logging.WARNING, "schedules.match_failed step=start error_class=ConnectError"),
        (logging.ERROR, "schedules.match_failed step=start error_class=RuntimeError"),
        (logging.WARNING, "schedules.match_failed step=start error_class=ConnectError"),
    ]


def test_a_missing_prefect_deployment_is_a_warning_that_names_the_bootstrap_command(
    api: ScheduleApi, caplog: pytest.LogCaptureFixture
) -> None:
    client = _PrefectClient()
    client.error = ObjectNotFound(http_exc=RuntimeError("not found"))
    again = restarted(replace(api, orchestration=_orchestration(client)))

    assert _start(again) is not None

    ((level, text),) = _logged(caplog)
    assert level == logging.WARNING
    assert BOOTSTRAP_COMMAND in text


def test_a_schedule_that_prefect_no_longer_holds_is_a_warning_without_the_bootstrap_command(
    api: ScheduleApi, caplog: pytest.LogCaptureFixture
) -> None:
    """Prefect answers 404 as for a missing deployment, but a setup of the deployment would not help."""
    slug = api.create()["schedule_id"]
    client = _PrefectClient()
    gone = SimpleNamespace(id=uuid4(), schedule=None, active=True, parameters={}, slug=slug)

    async def read(_deployment_id: UUID) -> list[Any]:  # noqa: RUF029 - replaces a coroutine function.
        return [gone]

    client.read_deployment_schedules = read  # ty: ignore[invalid-assignment]
    again = restarted(replace(api, orchestration=_orchestration(client)))
    caplog.clear()

    assert _start(again) is not None

    ((level, text),) = _logged(caplog)
    assert level == logging.WARNING
    assert "error_class=ObjectNotFound" in text
    assert BOOTSTRAP_COMMAND not in text


def test_a_request_that_finds_no_prefect_deployment_answers_503(api: ScheduleApi) -> None:
    client = _PrefectClient()
    client.error = ObjectNotFound(http_exc=RuntimeError("not found"))
    again = restarted(replace(api, orchestration=_orchestration(client)))

    response = again.client.post("/schedules", json=again.body(), headers=headers())

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "orchestration-unavailable"


# ---------------------------------------------------------------------------
# One match at a time in a process (spec 041, FR-014)
# ---------------------------------------------------------------------------


class _EmptyPrefect(FakeOrchestration):
    """Prefect after it lost its schedules: another match can run after each read, and a slug is created once."""

    async def read_schedules(self) -> tuple[ObservedDeploymentSchedule, ...]:
        held = await super().read_schedules()
        await asyncio.sleep(0)
        return held

    async def create_schedule(self, schedule: DeploymentSchedule) -> str:
        if schedule.slug in self.slugs():
            message = "the orchestrator refused the schedule"
            raise OrchestrationUnavailableError(message, error_class="PrefectHTTPStatusError")
        return await super().create_schedule(schedule)


def _hold_the_first_match(monkeypatch: pytest.MonkeyPatch) -> tuple[asyncio.Event, asyncio.Event]:
    """Make the first match wait; return the event that it sets when it runs, and the one that lets it go on."""
    match = schedules.match_prefect_schedules
    runs, goes_on = asyncio.Event(), asyncio.Event()

    async def held(*arguments: Any) -> None:  # noqa: ANN401 - the arguments of the replaced function.
        if not runs.is_set():
            runs.set()
            await goes_on.wait()
        await match(*arguments)

    monkeypatch.setattr(schedules, "match_prefect_schedules", held)
    return runs, goes_on


async def test_a_request_during_the_match_of_the_start_succeeds_and_the_schedule_stays_synced(
    api: ScheduleApi,
) -> None:
    """Without an order, both matches read an empty Prefect, and the refused create marks the schedule not synced."""
    schedule_id = api.create()["schedule_id"]
    again = restarted(replace(api, orchestration=_EmptyPrefect()))
    owner = again.schedules._resolver.principal_of(again.account_id("owner"))
    assert owner is not None

    failure, (status, body) = await asyncio.gather(
        again.schedules.start(),
        again.schedules.resume(schedule_id, ScheduleActionRequest(), owner, "resume-once"),
    )

    assert failure is None
    assert (status, body["prefect_synced"]) == (200, True)
    assert again.stored(schedule_id).prefect_synced is True
    assert again.orchestration.calls == [("create", schedule_id)]


async def test_a_match_that_waits_runs_when_the_running_match_is_cancelled(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The application cancels the match of its start when it stops, and a request can wait for that match."""
    schedule_id = api.create()["schedule_id"]
    again = restarted(replace(api, orchestration=_EmptyPrefect()))
    runs, _goes_on = _hold_the_first_match(monkeypatch)
    running = asyncio.create_task(again.schedules.start())
    await asyncio.wait_for(runs.wait(), MATCH_TIME_LIMIT)
    waiting = asyncio.create_task(again.schedules._matched())
    await asyncio.sleep(0)

    running.cancel()

    assert await asyncio.wait_for(waiting, MATCH_TIME_LIMIT) is True
    assert running.cancelled()
    assert again.orchestration.slugs() == {schedule_id}


async def test_a_match_that_is_cancelled_while_it_waits_does_not_stop_the_next_match(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.create()
    again = restarted(replace(api, orchestration=_EmptyPrefect()))
    runs, goes_on = _hold_the_first_match(monkeypatch)
    running = asyncio.create_task(again.schedules.start())
    await asyncio.wait_for(runs.wait(), MATCH_TIME_LIMIT)
    waiting = asyncio.create_task(again.schedules._matched())
    await asyncio.sleep(0)

    waiting.cancel()
    await asyncio.wait({waiting})
    goes_on.set()

    assert waiting.cancelled()
    assert await asyncio.wait_for(running, MATCH_TIME_LIMIT) is None
    assert await asyncio.wait_for(again.schedules._matched(), MATCH_TIME_LIMIT) is True


class _Matches:
    """Count the matches, and hold those of the given numbers at their end, until the test lets each one go on.

    A held match has read the store and Prefect and has recorded its schedules, so it contains no change
    that is stored while it is held.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, held: tuple[int, ...] = ()) -> None:
        self.number = 0
        self._match = schedules.match_prefect_schedules
        self._gates = {number: (asyncio.Event(), asyncio.Event()) for number in held}
        monkeypatch.setattr(schedules, "match_prefect_schedules", self._counted)

    async def _counted(self, *arguments: Any) -> None:  # noqa: ANN401 - the arguments of the replaced function.
        self.number += 1
        gate = self._gates.get(self.number)
        await self._match(*arguments)
        if gate is not None:
            reached, goes_on = gate
            reached.set()
            await goes_on.wait()

    async def reached(self, number: int) -> None:
        """Wait until the match of this number is held."""
        await asyncio.wait_for(self._gates[number][0].wait(), MATCH_TIME_LIMIT)

    def release(self, number: int) -> None:
        self._gates[number][1].set()


def _several_schedules(api: ScheduleApi, number: int) -> list[str]:
    """Create active schedules, each one of a configuration of its own, and return their identifiers."""
    return [
        api.create(
            name=f"nightly-{name}",
            config_id=api.projection.create_configuration(sync_configuration(f"from-netbox-{name}")).config_id,
        )["schedule_id"]
        for name in range(number)
    ]


async def _pauses(api: ScheduleApi, schedule_ids: list[str]) -> list[asyncio.Task[tuple[int, dict[str, Any]]]]:
    """Send one pause request for each schedule; each one has stored its change and asked for a match on return."""
    owner = api.schedules._resolver.principal_of(api.account_id("owner"))
    assert owner is not None
    requests = [
        asyncio.create_task(api.schedules.pause(schedule_id, ScheduleActionRequest(), owner, f"pause-{schedule_id}"))
        for schedule_id in schedule_ids
    ]
    await asyncio.sleep(0)
    assert {api.stored(schedule_id).state for schedule_id in schedule_ids} == {"paused"}
    return requests


async def test_requests_that_arrive_during_a_match_share_the_next_one(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule_ids = _several_schedules(api, 5)
    matches = _Matches(monkeypatch, held=(1,))
    running = asyncio.create_task(api.schedules.start())
    await matches.reached(1)
    requests = await _pauses(api, schedule_ids)

    matches.release(1)
    answers = await asyncio.wait_for(asyncio.gather(*requests), MATCH_TIME_LIMIT)

    assert await running is None
    assert [(status, body["schedule_id"], body["state"], body["prefect_synced"]) for status, body in answers] == [
        (200, schedule_id, "paused", True) for schedule_id in schedule_ids
    ]
    assert [api.stored(schedule_id).prefect_synced for schedule_id in schedule_ids] == [True] * 5
    assert [api.orchestration.by_slug(schedule_id).active for schedule_id in schedule_ids] == [False] * 5
    assert matches.number == 2


async def test_a_request_that_arrives_during_a_shared_match_gets_the_match_after_it(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The match that runs has read the store before the change, whoever it runs for."""
    schedule_ids = _several_schedules(api, 6)
    matches = _Matches(monkeypatch, held=(1, 2))
    first = await _pauses(api, schedule_ids[:1])
    await matches.reached(1)
    second = await _pauses(api, schedule_ids[1:3])
    matches.release(1)
    await matches.reached(2)
    third = await _pauses(api, schedule_ids[3:])

    matches.release(2)
    answers = await asyncio.wait_for(asyncio.gather(*first, *second, *third), MATCH_TIME_LIMIT)

    assert [(status, body["prefect_synced"]) for status, body in answers] == [(200, True)] * 6
    assert [api.orchestration.by_slug(schedule_id).active for schedule_id in schedule_ids] == [False] * 6
    assert matches.number == 3


async def test_a_change_that_is_stored_during_a_match_is_in_prefect_when_the_request_is_answered(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The match that runs does not contain the change, so it is not the match of the request."""
    schedule_ids = _several_schedules(api, 1)
    matches = _Matches(monkeypatch, held=(1,))
    running = asyncio.create_task(api.schedules._matched())
    await matches.reached(1)
    (request,) = await _pauses(api, schedule_ids)
    assert api.orchestration.by_slug(schedule_ids[0]).active is True

    matches.release(1)
    status, body = await asyncio.wait_for(request, MATCH_TIME_LIMIT)

    assert (status, body["prefect_synced"]) == (200, True)
    assert api.orchestration.by_slug(schedule_ids[0]).active is False
    assert await running is True
    assert matches.number == 2


async def test_each_caller_that_waited_reports_the_failure_of_the_shared_match(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The requests, the liveness loop and the start each write their own line, and each request answers 503."""
    schedule_ids = _several_schedules(api, 3)
    matches = _Matches(monkeypatch, held=(1,))
    running = asyncio.create_task(api.schedules._matched())
    await matches.reached(1)
    requests = await _pauses(api, schedule_ids)
    liveness_loop = asyncio.create_task(api.schedules.match_paused_schedules())
    start = asyncio.create_task(api.schedules.start())
    await asyncio.sleep(0)
    caplog.clear()

    api.orchestration.unavailable = True
    matches.release(1)
    answers = await asyncio.wait_for(asyncio.gather(*requests, return_exceptions=True), MATCH_TIME_LIMIT)
    await asyncio.wait_for(liveness_loop, MATCH_TIME_LIMIT)
    failure = await asyncio.wait_for(start, MATCH_TIME_LIMIT)

    assert await running is True
    refusals = [answer for answer in answers if isinstance(answer, ServiceAPIError)]
    assert [(refusal.status, refusal.code) for refusal in refusals] == [(503, "orchestration-unavailable")] * 3
    assert len({refusal.mutation_id for refusal in refusals}) == 3
    assert failure is not None
    assert [api.stored(schedule_id).prefect_synced for schedule_id in schedule_ids] == [False] * 3
    failed = "schedules.match_failed step={} error_class=ConnectError"
    assert _logged(caplog) == [
        (logging.WARNING, failed.format(step)) for step in ("request", "request", "request", "worker-pause", "start")
    ]
    assert matches.number == 2


async def test_the_callers_that_share_a_match_do_not_report_the_failure_of_the_match_before_it(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule_ids = _several_schedules(api, 2)
    api.orchestration.unavailable = True
    assert await api.schedules._matched() is False
    api.orchestration.unavailable = False
    matches = _Matches(monkeypatch, held=(1,))
    running = asyncio.create_task(api.schedules._matched())
    await matches.reached(1)
    requests = await _pauses(api, schedule_ids)

    matches.release(1)
    answers = await asyncio.wait_for(asyncio.gather(*requests, return_exceptions=True), MATCH_TIME_LIMIT)

    assert [answer if isinstance(answer, BaseException) else answer[0] for answer in answers] == [200, 200]
    assert [api.stored(schedule_id).prefect_synced for schedule_id in schedule_ids] == [True, True]
    assert await running is True
    # The match that was held, and the one that both requests share.
    assert matches.number == 2


async def test_a_shared_match_that_is_cancelled_is_the_match_of_no_caller(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule_ids = _several_schedules(api, 2)
    matches = _Matches(monkeypatch, held=(1, 2))
    running = asyncio.create_task(api.schedules._matched())
    await matches.reached(1)
    shared, waiting = await _pauses(api, schedule_ids)
    matches.release(1)
    await matches.reached(2)
    api.orchestration.schedules.clear()

    shared.cancel()
    status, body = await asyncio.wait_for(waiting, MATCH_TIME_LIMIT)

    assert shared.cancelled()
    assert await running is True
    assert (status, body["prefect_synced"]) == (200, True)
    assert api.orchestration.slugs() == set(schedule_ids)
    assert matches.number == 3


@pytest.mark.timeout(60)
async def test_the_number_of_requests_does_not_lengthen_the_wait_while_prefect_does_not_answer(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prefect accepts each connection and never answers, so each match lasts until the limit of its client."""
    schedule_ids = _several_schedules(api, 6)
    matches = _Matches(monkeypatch)
    with (
        socket.create_server(("127.0.0.1", 0), backlog=128) as prefect,
        temporary_settings({PREFECT_API_REQUEST_TIMEOUT: 0.2, PREFECT_CLIENT_MAX_RETRIES: 0}),
    ):
        address = f"http://127.0.0.1:{prefect.getsockname()[1]}/api"
        monkeypatch.setattr(serve, "get_client", lambda: PrefectClient(address))
        again = restarted(replace(api, orchestration=serve._ClientPerCallOrchestration()))
        requests = await _pauses(again, schedule_ids)

        answers = await asyncio.gather(*requests, return_exceptions=True)

    refusals = [answer for answer in answers if isinstance(answer, ServiceAPIError)]
    assert [refusal.code for refusal in refusals] == ["orchestration-unavailable"] * 6
    # The match of the first request, and one match for the five requests that waited for its end.
    assert matches.number == 2


@pytest.mark.parametrize("step", ["stop step", "match"])
async def test_another_task_runs_between_two_schedules_of_the_start(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    """The store calls block the event loop, so without a pause a start with many schedules blocks every request."""
    for number in range(3):
        config_id = api.projection.create_configuration(sync_configuration(f"from-netbox-{number}")).config_id
        api.create(name=f"nightly-{number}", config_id=config_id)
    order: list[str] = []
    # The store call that the step makes for each schedule: the account of its owner, or the schedule itself.
    holder: Any = api.schedules._resolver if step == "stop step" else api.projection
    name = "principal_of" if step == "stop step" else "lookup_schedule"
    read = getattr(holder, name)

    def observed(identifier: str) -> object:
        order.append("schedule")
        return read(identifier)

    async def serve() -> None:
        while True:
            order.append("other task")
            await asyncio.sleep(0)

    monkeypatch.setattr(holder, name, observed)
    api.orchestration.calls.clear()
    other_task = asyncio.create_task(serve())

    failure = await api.schedules.start()

    other_task.cancel()
    assert failure is None
    assert api.orchestration.calls == []
    assert order.count("schedule") == 3
    assert ("schedule", "schedule") not in pairwise(order)


# ---------------------------------------------------------------------------
# The application repeats the attempt in the background (spec 041, FR-010 and FR-014)
# ---------------------------------------------------------------------------


@pytest.mark.timeout(60)
def test_the_application_serves_while_a_match_does_not_end(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch) -> None:
    waiting = threading.Event()

    async def never_end(*_args: object) -> None:
        waiting.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(schedules, "match_prefect_schedules", never_end)

    with restarted(api).client as client:
        assert waiting.wait(MATCH_TIME_LIMIT)
        assert client.get("/version").status_code == 200


@pytest.mark.timeout(60)
def test_the_application_serves_and_stops_while_a_prefect_call_of_the_match_gets_no_answer(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The call uses the Prefect client of a served process, which waits 60 s for an answer."""
    with socket.create_server(("127.0.0.1", 0)) as prefect:
        prefect.settimeout(MATCH_TIME_LIMIT)
        address = f"http://127.0.0.1:{prefect.getsockname()[1]}/api"
        monkeypatch.setattr(serve, "get_client", lambda: PrefectClient(address))
        again = restarted(replace(api, orchestration=serve._ClientPerCallOrchestration()))

        with again.client as client:
            connection, _peer = prefect.accept()
            connection.settimeout(MATCH_TIME_LIMIT)
            assert b"/deployments/name/infrahub-sync-service/run" in connection.recv(4096)
            assert client.get("/version").status_code == 200
            stopping = time.monotonic()
        stopped_after = time.monotonic() - stopping
        connection.close()

    assert stopped_after < MATCH_TIME_LIMIT


@pytest.mark.parametrize("fail", [_fail_the_read, _fail_the_stop_step, _break_the_stop_step])
def test_the_application_repeats_a_failed_match_without_a_restart_and_without_a_request(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, fail: Callable[[ScheduleApi, pytest.MonkeyPatch], None]
) -> None:
    schedule_id = api.create()["schedule_id"]
    api.orchestration.schedules.clear()
    again = restarted(api)
    attempt = again.schedules.start
    failures: list[object] = []

    async def fail_twice() -> object:
        if len(failures) == 2:
            return await attempt()
        with monkeypatch.context() as broken:
            fail(again, broken)
            failures.append(await attempt())
        return failures[-1]

    monkeypatch.setattr(app_module, "SCHEDULE_MATCH_RETRY_SECONDS", 0)
    monkeypatch.setattr(again.schedules, "start", fail_twice)

    with started(again.client, again.schedules):
        assert again.orchestration.slugs() == {schedule_id}

    assert len(failures) == 2
    assert None not in failures


class _Attempts:
    """Stand in for the schedule service: each attempt returns or raises the next of the given results."""

    def __init__(self, *results: object) -> None:
        self._results = list(results)

    async def start(self) -> object:
        result = self._results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture(name="waits")
def _waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record each wait of the background match instead of waiting."""
    waits: list[float] = []

    async def no_wait(seconds: float) -> None:  # noqa: RUF029 - replaces the sleep of the loop.
        waits.append(seconds)

    monkeypatch.setattr(app_module, "sleep", no_wait)
    return waits


async def test_the_background_match_waits_60_seconds_after_each_failure_and_ends_at_the_first_success(
    waits: list[float],
) -> None:
    await app_module._schedule_match_loop(_Attempts("failed", "failed", None, "not reached"))  # ty: ignore[invalid-argument-type]

    assert waits == [60, 60]


async def test_an_error_that_leaves_an_attempt_is_logged_by_its_class_and_the_match_is_repeated(
    waits: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    await app_module._schedule_match_loop(_Attempts(RuntimeError(PROVIDER_CANARY), None))  # ty: ignore[invalid-argument-type]

    assert waits == [60]
    (record,) = [record for record in caplog.records if record.name == app_module.__name__]
    assert record.levelno == logging.ERROR
    assert "RuntimeError" in record.getMessage()
    assert PROVIDER_CANARY not in caplog.text


@pytest.mark.parametrize("moment", ["during a match", "between two attempts"])
async def test_the_background_match_is_cancelled_when_the_application_stops(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    waiting = asyncio.Event()

    async def never_end(*_args: object) -> None:
        waiting.set()
        await asyncio.Event().wait()

    if moment == "during a match":
        monkeypatch.setattr(schedules, "match_prefect_schedules", never_end)
    else:
        api.orchestration.unavailable = True
        monkeypatch.setattr(app_module, "sleep", never_end)
    application = restarted(api).app
    others = asyncio.all_tasks()

    async with application.router.lifespan_context(application):
        (task,) = asyncio.all_tasks() - others
        await asyncio.wait_for(waiting.wait(), MATCH_TIME_LIMIT)

    assert task.cancelled()
