"""The bootstrap command gives the deployment its Prefect schedules again (spec 021, research R13).

The command applies the deployment with a definition that holds no schedule, and that removes the
Prefect schedules of the deployment. It asks Prefect for the scheduled runs directly after the
apply (spec 041, FR-014). After it wrote the bootstrap record and released the lock of the setup,
it creates the Prefect schedule of every stored schedule again (FR-015).
"""

from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from contextlib import asynccontextmanager, closing
from typing import TYPE_CHECKING

import pytest

pytest.importorskip("prefect")
pytest.importorskip("fastapi")
pytest.importorskip("opsmill_prefect_extras")

from prefect.settings import PREFECT_API_URL, temporary_settings

from infrahub_sync.product_store import local_product_projection
from infrahub_sync.service import bootstrap
from infrahub_sync.service.compatibility import installed_server_version
from infrahub_sync.service.orchestration import OrchestrationUnavailableError
from infrahub_sync.service.schedules import match_prefect_schedules
from tests.service.schedule_fixtures import ScheduleApi, schedule_api, sync_configuration
from tests.service.setup_database import PREFECT_URL, SetupDatabase, replace_setup_database

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator
    from pathlib import Path

    from infrahub_sync.service.orchestration import DeploymentSchedule, ObservedDeploymentSchedule

PROVIDER_CANARY = "provider-endpoint-and-secret-canary"


class _Bucket:
    """An S3 client that the replaced store checks never call."""


def _bootstrap(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace every provider of the bootstrap command; the fake deployment apply removes the Prefect schedules."""
    steps: list[str] = []
    client = object()
    request_runs = api.orchestration.create_scheduled_runs
    read_schedules = api.orchestration.read_schedules

    async def create_scheduled_runs() -> None:
        steps.append("scheduled runs")
        await request_runs()

    async def match() -> object:
        steps.append("match")
        return await read_schedules()

    def apply_deployment(**_limit: float) -> int:
        api.orchestration.schedules.clear()
        steps.append("deployment")
        return 0

    async def converge_pool(*_names: str) -> bool:  # noqa: RUF029 - replaces a coroutine function.
        return False

    @asynccontextmanager
    async def get_client() -> AsyncIterator[object]:  # noqa: RUF029 - replaces Prefect's client context.
        steps.append("client")
        try:
            yield client
        finally:
            steps.append("client closed")

    def orchestration(received: object) -> object:
        assert received is client
        return api.orchestration

    monkeypatch.setattr(bootstrap, "_s3_client", lambda _arguments: _Bucket())
    monkeypatch.setattr(bootstrap, "converge_bucket", lambda *_arguments: False)
    monkeypatch.setattr(bootstrap, "check_store_settings", lambda *_arguments, **_settings: None)
    monkeypatch.setattr(bootstrap, "check_create_only", lambda *_arguments: None)
    monkeypatch.setattr(bootstrap, "_required", lambda _name: "present")
    monkeypatch.setattr(bootstrap, "_converge_pool", converge_pool)
    monkeypatch.setattr(bootstrap, "apply_deployment", apply_deployment)
    monkeypatch.setattr(bootstrap, "service_product_projection", lambda **_connect: api.projection)
    monkeypatch.setattr(bootstrap, "get_client", get_client)
    monkeypatch.setattr(bootstrap, "PrefectOrchestration", orchestration)
    monkeypatch.setattr(api.orchestration, "create_scheduled_runs", create_scheduled_runs)
    monkeypatch.setattr(api.orchestration, "read_schedules", match)
    return steps


@pytest.fixture(name="api")
def _api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ScheduleApi:
    return schedule_api(monkeypatch, tmp_path)


@pytest.fixture(name="database", autouse=True)
def _database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[SetupDatabase]:
    """The settings that a setup requires, and its sessions on the product database of `api`."""
    with temporary_settings({PREFECT_API_URL: PREFECT_URL}):
        yield replace_setup_database(monkeypatch, tmp_path / "product-records.sqlite3")


def test_after_the_bootstrap_job_every_stored_schedule_has_its_prefect_schedule_again(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    active = api.create()
    other_config = api.projection.create_configuration(sync_configuration("from-nautobot")).config_id
    paused = api.create(name="from-nautobot-nightly", config_id=other_config, cron="15 4 * * *", timezone="UTC")
    assert api.post(paused["schedule_id"], "pause").status_code == 200
    third_config = api.projection.create_configuration(sync_configuration("from-peeringmanager")).config_id
    deleted = api.create(name="from-peeringmanager-nightly", config_id=third_config)
    assert api.post(deleted["schedule_id"], "delete").status_code == 200
    before = {slug: api.orchestration.by_slug(slug) for slug in api.orchestration.slugs()}
    assert set(before) == {active["schedule_id"], paused["schedule_id"]}
    steps = _bootstrap(api, monkeypatch)

    result = bootstrap.main()

    assert result == 0
    assert steps.index("match") > steps.index("deployment")
    assert api.orchestration.slugs() == {active["schedule_id"], paused["schedule_id"]}
    for slug, earlier in before.items():
        held = api.orchestration.by_slug(slug)
        assert held.matches(earlier)
        assert held.parameters == {"schedule_id": slug, "stage": "sync"}
        stored = api.stored(slug)
        assert (stored.prefect_synced, stored.prefect_schedule_id) == (True, held.orchestrator_id)
    assert api.orchestration.by_slug(active["schedule_id"]).active is True
    assert api.orchestration.by_slug(paused["schedule_id"]).active is False


def test_the_scheduled_runs_are_requested_directly_after_the_apply(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The apply deletes the scheduled runs, so a start that falls due before this request is missed (FR-014)."""
    steps = _bootstrap(api, monkeypatch)

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0

    assert steps == ["deployment", "client", "scheduled runs", "client closed", "client", "match", "client closed"]
    assert "scheduled runs requested from the task manager" in caplog.text


def test_a_refused_request_for_the_scheduled_runs_is_logged_and_the_setup_continues(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Prefect creates the scheduled runs itself a few seconds later, so the setup does not end here."""
    _bootstrap(api, monkeypatch)
    api.orchestration.runs_unavailable = True

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0

    assert "the request to create the scheduled runs failed (ReadTimeout)" in caplog.text
    assert "scheduled runs requested from the task manager" not in caplog.text
    assert "bootstrap recorded for" in caplog.text


def test_a_failed_client_of_the_request_for_the_scheduled_runs_is_logged_by_its_class(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The text of a provider error can hold an address or a credential."""
    _bootstrap(api, monkeypatch)
    working_client = bootstrap.get_client
    failures = [RuntimeError(PROVIDER_CANARY)]

    def get_client() -> object:
        if failures:
            raise failures.pop()
        return working_client()

    monkeypatch.setattr(bootstrap, "get_client", get_client)

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0

    assert "the request to create the scheduled runs failed (RuntimeError)" in caplog.text
    assert "bootstrap recorded for" in caplog.text
    assert PROVIDER_CANARY not in caplog.text


def test_a_request_for_the_scheduled_runs_that_does_not_end_is_ended_at_its_limit(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    steps = _bootstrap(api, monkeypatch)
    monkeypatch.setattr(bootstrap, "SCHEDULED_RUNS_LIMIT", 0.05)

    async def never_answers() -> None:
        steps.append("scheduled runs")
        await asyncio.Event().wait()

    monkeypatch.setattr(api.orchestration, "create_scheduled_runs", never_answers)
    started = time.monotonic()

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0

    assert time.monotonic() - started < 5
    assert "the request to create the scheduled runs did not end within its limit of 0.05 s" in caplog.text
    assert "bootstrap recorded for" in caplog.text
    assert steps[:4] == ["deployment", "client", "scheduled runs", "client closed"]


def test_the_bootstrap_job_stops_no_schedule_and_writes_no_event(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the API process stops a schedule, even one whose owner's account is disabled."""
    schedule_id = api.create()["schedule_id"]
    api.disable("owner")
    events = len(api.projection.audit_events())
    _bootstrap(api, monkeypatch)

    assert bootstrap.main() == 0

    assert api.stored(schedule_id).state == "active"
    assert len(api.projection.audit_events()) == events


def test_a_repeated_bootstrap_job_leaves_one_prefect_schedule_for_each_schedule(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule_id = api.create()["schedule_id"]
    _bootstrap(api, monkeypatch)

    assert bootstrap.main() == 0
    assert bootstrap.main() == 0

    assert [schedule.slug for schedule in api.orchestration.schedules.values()] == [schedule_id]


def test_a_failed_match_is_reported_with_its_own_failure_code(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    api.create()
    _bootstrap(api, monkeypatch)

    async def refuse() -> tuple[()]:  # noqa: RUF029 - replaces a coroutine function.
        raise OrchestrationUnavailableError(PROVIDER_CANARY)

    monkeypatch.setattr(api.orchestration, "read_schedules", refuse)

    with caplog.at_level("ERROR"):
        result = bootstrap.main()

    assert result == 1
    assert "refused: schedules-not-matched" in caplog.text
    assert PROVIDER_CANARY not in caplog.text


def test_a_provider_failure_of_the_match_stays_behind_its_failure_code(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _bootstrap(api, monkeypatch)

    @asynccontextmanager
    async def get_client() -> AsyncIterator[object]:  # noqa: RUF029 - replaces Prefect's client context.
        raise RuntimeError(PROVIDER_CANARY)
        yield  # pylint: disable=unreachable

    monkeypatch.setattr(bootstrap, "get_client", get_client)

    with caplog.at_level("ERROR"):
        result = bootstrap.main()

    assert result == 1
    assert "refused: schedules-not-matched" in caplog.text
    assert PROVIDER_CANARY not in caplog.text


def test_a_failed_match_names_the_class_of_its_failure(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    api.create()
    _bootstrap(api, monkeypatch)

    async def refuse() -> tuple[()]:  # noqa: RUF029 - replaces a coroutine function.
        raise OrchestrationUnavailableError(PROVIDER_CANARY, error_class="ConnectError")

    monkeypatch.setattr(api.orchestration, "read_schedules", refuse)

    with caplog.at_level("ERROR"):
        assert bootstrap.main() == 1

    assert "schedules-not-matched: OrchestrationUnavailableError" in caplog.text
    assert PROVIDER_CANARY not in caplog.text


def test_a_product_database_of_an_earlier_build_is_reported_with_its_own_failure_code(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The message says that the database must be replaced; it was hidden behind product-store-unavailable."""
    steps = _bootstrap(api, monkeypatch)
    earlier = tmp_path / "earlier"
    earlier.mkdir()
    with sqlite3.connect(earlier / "product-records.sqlite3") as connection:
        connection.execute("CREATE TABLE product_runs (run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL)")
        connection.commit()
    # The real store raises the refusal; the bootstrap command receives it as it does from PostgreSQL.
    monkeypatch.setattr(bootstrap, "service_product_projection", lambda **_connect: local_product_projection(earlier))

    with caplog.at_level("ERROR"):
        result = bootstrap.main()

    assert result == 1
    assert "refused: product-database-from-earlier-build" in caplog.text
    assert "product-store-unavailable" not in caplog.text
    assert "created by an earlier build" in caplog.text
    assert "Replace it with a new, empty database" in caplog.text
    assert "table 'product_runs' lacks trigger_type, schedule_id, scheduled_start_at" in caplog.text
    # The schema step comes before the apply, which deletes the scheduled runs of the deployment.
    assert steps == []


def test_configurations_that_share_a_name_are_reported_with_the_names_and_what_to_do(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An earlier build let configurations share a name; start-up names them and changes nothing."""
    steps = _bootstrap(api, monkeypatch)
    earlier = tmp_path / "earlier"
    earlier.mkdir()
    local_product_projection(earlier)
    with sqlite3.connect(earlier / "product-records.sqlite3") as connection:
        connection.execute("DROP INDEX configurations_name_unique")
        for config_id in ("config-a", "config-b"):
            connection.execute(
                "INSERT INTO configurations (config_id, created_at, name) VALUES (?, ?, 'from-netbox')",
                (config_id, "2026-11-20T00:00:00+00:00"),
            )
        connection.commit()
    monkeypatch.setattr(bootstrap, "service_product_projection", lambda **_connect: local_product_projection(earlier))

    with caplog.at_level("ERROR"):
        result = bootstrap.main()

    assert result == 1
    assert "refused: product-database-from-earlier-build" in caplog.text
    assert "'from-netbox' (config-a, config-b)" in caplog.text
    assert "register a new version with another name" in caplog.text
    # The schema step comes before the apply, which deletes the scheduled runs of the deployment.
    assert steps == []


def test_another_product_store_failure_keeps_the_product_store_failure_code(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _bootstrap(api, monkeypatch)

    def fail(**_connect: object) -> object:
        raise RuntimeError(PROVIDER_CANARY)

    monkeypatch.setattr(bootstrap, "service_product_projection", fail)

    with caplog.at_level("ERROR"):
        result = bootstrap.main()

    assert result == 1
    assert "refused: product-store-unavailable" in caplog.text
    assert PROVIDER_CANARY not in caplog.text


# ---------------------------------------------------------------------------
# What the command does differently from a start of the Sync API (spec 041, FR-015)
# ---------------------------------------------------------------------------


def _change_the_record(database: SetupDatabase, column: str, value: str) -> None:
    with closing(sqlite3.connect(database.path)) as connection:
        connection.execute(f"UPDATE bootstrap_record SET {column} = ?", (value,))  # noqa: S608 - a fixed column name.
        connection.commit()


def test_the_command_runs_the_whole_setup_when_the_record_matches(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, database: SetupDatabase
) -> None:
    """The record cannot show that somebody deleted the bucket, the work pool or the Prefect deployment."""
    steps = _bootstrap(api, monkeypatch)
    assert bootstrap.main() == 0
    stored = database.stored()
    first = list(steps)
    steps.clear()

    assert bootstrap.main() == 0

    assert steps == first
    assert database.stored() == stored


@pytest.mark.parametrize(
    ("column", "value"),
    [("sync_version", "99.0.0"), ("sync_version", "not a version"), ("completed_at", "not a time")],
    ids=["later-version", "no-version", "no-time"],
)
def test_the_command_replaces_a_record_that_a_start_refuses(
    column: str, value: str, api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, database: SetupDatabase
) -> None:
    """The command sets up the version that is installed, also after the operator went back to it."""
    steps = _bootstrap(api, monkeypatch)
    assert bootstrap.main() == 0
    _change_the_record(database, column, value)
    steps.clear()

    assert bootstrap.main() == 0

    assert "deployment" in steps
    stored = database.stored()
    assert stored is not None
    assert stored[:2] == (installed_server_version(), "present")


def test_the_command_ends_when_its_wait_ends_without_the_lock_although_the_record_matches(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, database: SetupDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    """The setup that the operator asked for did not run."""
    steps = _bootstrap(api, monkeypatch)
    assert bootstrap.main() == 0
    steps.clear()
    database.other_process = lambda: False

    with caplog.at_level("ERROR"):
        assert bootstrap.main() == 1

    assert "refused: setup-lock-not-held" in caplog.text
    assert steps == []


def test_the_command_matches_the_schedules_after_it_released_the_lock(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, database: SetupDatabase
) -> None:
    """The time to create the schedules has no upper limit, so the match takes no lock."""
    steps = _bootstrap(api, monkeypatch)
    database.events = steps

    assert bootstrap.main() == 0

    assert steps.index("locked") < steps.index("deployment") < steps.index("closed") < steps.index("match")


def test_the_command_tries_a_failed_match_a_second_time(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    schedule_id = api.create()["schedule_id"]
    steps = _bootstrap(api, monkeypatch)
    read = api.orchestration.read_schedules
    failures = [OrchestrationUnavailableError(PROVIDER_CANARY)]

    async def fail_once() -> tuple[ObservedDeploymentSchedule, ...]:
        held = await read()
        if failures:
            raise failures.pop()
        return held

    monkeypatch.setattr(api.orchestration, "read_schedules", fail_once)

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0

    assert steps.count("match") == 2
    assert steps.count("deployment") == 1
    assert api.orchestration.slugs() == {schedule_id}
    assert "refused:" not in caplog.text
    assert PROVIDER_CANARY not in caplog.text


def test_the_command_ends_with_status_1_and_a_written_record_when_both_attempts_fail(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, database: SetupDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    api.create()
    steps = _bootstrap(api, monkeypatch)
    api.orchestration.unavailable = True

    with caplog.at_level("ERROR"):
        assert bootstrap.main() == 1

    assert steps.count("match") == 2
    assert "refused: schedules-not-matched" in caplog.text
    assert database.stored() is not None


def test_two_matches_at_the_same_moment_leave_each_schedule_once(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prefect refuses a second schedule with the same slug, so one of the two matches fails, or both."""
    expected = {api.create()["schedule_id"]}
    for name in ("from-nautobot", "from-peeringmanager"):
        config_id = api.projection.create_configuration(sync_configuration(name)).config_id
        expected.add(api.create(name=f"{name}-nightly", config_id=config_id)["schedule_id"])
    _bootstrap(api, monkeypatch)
    read, create = api.orchestration.read_schedules, api.orchestration.create_schedule
    # Both matches read the empty deployment before one of them creates a schedule.
    both_read = threading.Barrier(2, timeout=10)
    creates = threading.Lock()
    reads: list[None] = []
    refused: list[str] = []

    def match_of_the_sync_api() -> None:
        try:
            asyncio.run(match_prefect_schedules(api.projection, api.orchestration))
        except OrchestrationUnavailableError:
            # The Sync API repeats its match later.
            refused.append("sync-api")

    other = threading.Thread(target=match_of_the_sync_api)

    async def read_together() -> tuple[ObservedDeploymentSchedule, ...]:
        held = await read()
        reads.append(None)
        if len(reads) == 1:
            other.start()
        if len(reads) <= 2:
            both_read.wait()
        return held

    async def create_once(schedule: DeploymentSchedule) -> str:
        with creates:
            if schedule.slug in api.orchestration.slugs():
                refused.append(schedule.slug)
                message = "the slug is taken"
                raise OrchestrationUnavailableError(message, error_class="PrefectHTTPStatusError")
            return await create(schedule)

    monkeypatch.setattr(api.orchestration, "read_schedules", read_together)
    monkeypatch.setattr(api.orchestration, "create_schedule", create_once)

    result = bootstrap.main()
    other.join(10)

    assert result == 0
    assert refused
    assert sorted(schedule.slug for schedule in api.orchestration.schedules.values()) == sorted(expected)
