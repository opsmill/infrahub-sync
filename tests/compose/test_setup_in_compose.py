"""The setup that the Sync API runs when it starts, with the real image (spec 041).

The Sync API sets up its own deployment. These tests start real deployments of the root
`docker-compose.yml` and check when a start runs the setup, and when it does not: after a restart
while Prefect is stopped, after a changed setting, on the record of an earlier and of a later version,
and when two processes start together. They use no Infrahub, no source and no destination.

The tests of the first deployment share it, and each one leaves it set up, with every service
running. The test of the two processes and the test of the upgrade each have a deployment of their own.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from tests.compose.lifecycle import (
    Deployment,
    api_client,
    docker,
    idempotency,
    inspect,
    operator_environment,
    probe_json,
    register,
    run_bootstrap,
    wait_for,
    worker_state,
)
from tests.compose.test_configuration_free_startup import declared_configuration

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.compose

# The loopback ports of the three deployments of this module.
API_PORT = 8077
TWO_PROCESSES_API_PORT = 8078
UPGRADE_API_PORT = 8079
# The Prefect port is not published; it only names the address of the Prefect UI.
PREFECT_PORT_OFFSET = 3800

# The time that the Compose health check gives `sync-api` before it reports it as unhealthy.
HEALTH_CHECK_SECONDS = 170
# SC-002: one failed match waits 60 s for the next one, and Prefect can answer late to the first of them.
MATCH_AFTER_PREFECT_SECONDS = 150
# SC-006: how soon after `sync-api` is healthy every stored schedule has its Prefect schedule.
MATCH_AFTER_UPGRADE_SECONDS = 30
# FR-008: how long a process waits for the setup lock.
LOCK_WAIT_SECONDS = 35
# How late in a minute a start can be, so that its setup ends before the next minute begins.
EARLY_IN_A_MINUTE_SECONDS = 10

EARLIER_VERSION = "3.0.0a7"
LATER_VERSION = "99.0.0"
SCHEDULES = 10
DELETED_SCHEDULES = 5
EVERY_MINUTE = "* * * * *"

RECORDED = "bootstrap recorded for"
MATCHES = "bootstrap record matches"
# One pattern for each line that a setup logs, in the order of its steps.
SETUP_LINES = (
    r"bucket (?:created|present)",
    r"object store refuses a second create-only write",
    r"work pool (?:created|present)",
    r"product schema converged",
    r"deployment applied",
    r"scheduled runs requested",
    RECORDED,
    r"the setup lock was held for",
)
BOOTSTRAP_COMMAND = "python -m infrahub_sync.service.bootstrap"

# The record and the hash. `xmin` is the transaction that wrote the row, so a write of the same values shows too.
SETUP_STATE = """
import json, os, psycopg
with psycopg.connect(os.environ["INFRAHUB_SYNC_DATABASE_URL"]) as connection:
    record = connection.execute(
        "SELECT sync_version, work_pool, completed_at, xmin::text FROM bootstrap_record"
    ).fetchall()
    setup_hash = connection.execute("SELECT inputs_sha256, xmin::text FROM setup_hash").fetchall()
print(json.dumps({"record": record, "setup_hash": setup_hash}))
"""

# Every table of the product database, with the number of its rows and a digest of them.
EVERY_ROW = """
import json, os, psycopg
from psycopg import sql
with psycopg.connect(os.environ["INFRAHUB_SYNC_DATABASE_URL"]) as connection:
    tables = [name for (name,) in connection.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() ORDER BY table_name"
    )]
    digests = {}
    for table in tables:
        query = sql.SQL(
            "SELECT count(*), md5(string_agg(t.xmin::text || t::text, '|' ORDER BY t::text)) FROM {} AS t"
        ).format(sql.Identifier(table))
        digests[table] = connection.execute(query).fetchone()
print(json.dumps(digests))
"""

INSTALLED_VERSION = """
import json
from infrahub_sync.service.compatibility import installed_server_version
print(json.dumps(installed_server_version()))
"""

BUCKETS = """
import json, os, boto3
client = boto3.client(
    "s3", endpoint_url=os.environ["INFRAHUB_SYNC_S3_ENDPOINT_URL"], region_name=os.environ["INFRAHUB_SYNC_S3_REGION"]
)
print(json.dumps(sorted(bucket["Name"] for bucket in client.list_buckets()["Buckets"])))
"""

SET_RECORDED_VERSION = """
import json, os, psycopg
with psycopg.connect(os.environ["INFRAHUB_SYNC_DATABASE_URL"]) as connection:
    updated = connection.execute("UPDATE bootstrap_record SET sync_version = %s", (given["version"],)).rowcount
print(json.dumps(updated))
"""

# What every script for Prefect starts with. `held()` returns the Prefect schedules of the service deployment.
PREFECT = """
import base64, datetime, json, os, time, httpx
credential = base64.b64encode(os.environ["PREFECT_API_AUTH_STRING"].encode()).decode()
client = httpx.Client(
    base_url="http://prefect-server:4200/api", headers={"Authorization": "Basic " + credential}, timeout=30
)
def ask(method, path, body=None):
    answer = client.request(method, path, json=body)
    answer.raise_for_status()
    return answer.json() if answer.content else None
deployment = ask("GET", "/deployments/name/infrahub-sync-service/run")["id"]
def held():
    return ask("GET", f"/deployments/{deployment}/schedules")
"""

HELD_SCHEDULES = """
print(json.dumps(sorted([schedule["slug"], schedule["active"]] for schedule in held())))
"""

DELETE_SCHEDULES = """
for schedule in held():
    if schedule["slug"] in given["slugs"]:
        ask("DELETE", f"/deployments/{deployment}/schedules/{schedule['id']}")
print(json.dumps(sorted(schedule["slug"] for schedule in held())))
"""

# The poll runs inside the deployment, because each one-off container takes about 2 s to start. The times
# of `created` come from the clock that Docker also uses for the time of a health check.
AWAIT_SCHEDULES = """
while True:
    schedules = held()
    late = time.time() >= given["until"]
    if len(schedules) >= given["count"] or late:
        break
    time.sleep(0.5)
print(json.dumps({
    "schedules": sorted([schedule["slug"], schedule["active"]] for schedule in schedules),
    "last_created": max(
        (datetime.datetime.fromisoformat(schedule["created"]).timestamp() for schedule in schedules), default=None
    ),
}))
"""

# Read once the start is due, so that no later step can still delete its flow run.
DUE_FLOW_RUNS = """
time.sleep(max(0.0, given["due"] + 2 - time.time()))
due = datetime.datetime.fromtimestamp(given["due"], datetime.UTC).isoformat()
runs = ask("POST", "/flow_runs/filter", {
    "deployments": {"id": {"any_": [deployment]}},
    "flow_runs": {"expected_start_time": {"after_": due, "before_": due}},
})
print(json.dumps([
    [run["parameters"].get("schedule_id"), run["state_type"], run["created"]] for run in runs
]))
"""


def probe_with(deployment: Deployment, script: str, **given: object) -> Any:  # noqa: ANN401 -- see probe_json
    """Run one script inside the deployment; the script reads its values from the mapping `given`."""
    return probe_json(deployment, f"import json\ngiven = json.loads({json.dumps(given)!r})\n{script}")


def prefect_json(deployment: Deployment, script: str, **given: object) -> Any:  # noqa: ANN401 -- see probe_json
    """Run one script against the Prefect server of the deployment."""
    return probe_with(deployment, PREFECT + script, **given)


def set_recorded_version(deployment: Deployment, version: str) -> None:
    """Replace the Sync version in the bootstrap record, as a setup of that version would leave it."""
    written = probe_with(deployment, SET_RECORDED_VERSION, version=version)
    assert written == 1, f"the deployment held {written} bootstrap records"


def set_setting(deployment: Deployment, name: str, value: str) -> None:
    """Change one setting in the `.env` of the deployment, as an operator does."""
    path = deployment.environment_file
    kept = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith(f"{name}=")]
    path.write_text("".join(f"{line}\n" for line in [*kept, f"{name}={value}"]), encoding="utf-8")


def moment(timestamp: str) -> datetime:
    """Return one time that Docker reports, which has nanoseconds and an offset or `Z`."""
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", timestamp))


def started_at(container: str) -> str:
    """Return when the current process of the container started, as Docker writes it."""
    return str(inspect(container)["State"]["StartedAt"])


def start_log(container: str) -> str:
    """Return the whole log of the last start of a container, without the lines of the starts before it."""
    result = docker(["logs", "--since", started_at(container), container])
    assert result.returncode == 0, result.stderr
    return result.output


def setup_lines(log: str) -> list[str]:
    """Return the pattern of each line of a setup that the log holds."""
    return [pattern for pattern in SETUP_LINES if re.search(pattern, log)]


def wait_until_healthy(container: str) -> None:
    """Return once Docker reports the container as healthy, within the time of the Compose health check."""

    def healthy() -> bool:
        return inspect(container)["State"]["Health"]["Status"] == "healthy"

    try:
        wait_for("the container reporting healthy", healthy, timeout=HEALTH_CHECK_SECONDS)
    except pytest.fail.Exception as error:
        pytest.fail(f"{error}\n{start_log(container)[-3000:]}")


def healthy_since(container: str) -> datetime:
    """Return when the first health check of the last start succeeded.

    Docker keeps the last five checks, and a new start does not delete those of the start before it.
    """
    state = inspect(container)["State"]
    start = moment(state["StartedAt"])
    checks = [check for check in state["Health"]["Log"] if check["ExitCode"] == 0]
    return min(ended for ended in (moment(check["End"]) for check in checks) if ended > start)


def bring_up(deployment: Deployment, *services: str) -> None:
    """Run `docker compose up -d --wait`, and report the log of the Sync API when it fails."""
    launched = deployment.up(*services)
    if launched.returncode != 0:
        pytest.fail(f"{launched.stderr[-1500:]}\n{deployment.logs('sync-api').output[-4000:]}")


def cron_in_six_months() -> str:
    """Return a cadence with one start each year, about six months from today, so none falls due in a test."""
    return f"0 0 1 {(datetime.now(UTC).month + 5) % 12 + 1} *"


def store_schedule(deployment: Deployment, name: str, cron: str) -> str:
    """Register a sync configuration with the given name, give it one schedule, and return the schedule identifier.

    The schedule starts a `plan`, and no worker can run it: the addresses of the configuration resolve to nothing.
    """
    declared = declared_configuration()
    declared["configuration"]["name"] = name
    with api_client(deployment, deployment.setting("INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN")) as client:
        config_id, registry_version = register(client, declared, "setup test: a configuration with one schedule")
        created = client.post(
            "/schedules",
            headers=idempotency("compose-schedule"),
            json={
                "name": name,
                "config_id": config_id,
                "registry_version": registry_version,
                "operation": "plan",
                "cron": cron,
            },
        )
    assert created.status_code == 201, created.text
    return str(created.json()["schedule_id"])


@contextmanager
def one_deployment(image: str, canaries: dict[str, str], directory: Path, api_port: int) -> Iterator[Deployment]:
    """A fresh project of the operator file, removed with its data at the end. Nothing is started yet."""
    prefect_port = api_port - PREFECT_PORT_OFFSET
    deployment = Deployment(
        instance=f"setup{uuid.uuid4().hex[:12]}",
        environment_file=operator_environment(
            directory, image=image, canaries=canaries, api_port=api_port, prefect_port=prefect_port
        ),
        api_port=api_port,
        prefect_port=prefect_port,
    )
    try:
        yield deployment
    finally:
        deployment.down(volumes=True)


@pytest.fixture(scope="module")
def started(
    sync_image: str, canaries: dict[str, str], tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Deployment]:
    """One deployment with every service, which the Sync API set up when it started."""
    with one_deployment(sync_image, canaries, tmp_path_factory.mktemp("setup"), API_PORT) as deployment:
        bring_up(deployment)
        wait_for("the deployment reporting a live worker", lambda: worker_state(deployment) in {"ready", "busy"})
        yield deployment


@pytest.fixture
def without_sync_api(sync_image: str, canaries: dict[str, str], tmp_path: Path) -> Iterator[Deployment]:
    """One empty deployment whose Sync API never started: PostgreSQL, Prefect and the object store run."""
    with one_deployment(sync_image, canaries, tmp_path, TWO_PROCESSES_API_PORT) as deployment:
        bring_up(deployment, "prefect-server", "object-store")
        yield deployment


@pytest.fixture
def without_worker(sync_image: str, canaries: dict[str, str], tmp_path: Path) -> Iterator[Deployment]:
    """One deployment that is set up and has no worker, so no flow run of a schedule starts and changes its state."""
    with one_deployment(sync_image, canaries, tmp_path, UPGRADE_API_PORT) as deployment:
        bring_up(deployment, "sync-api")
        yield deployment


# ---------------------------------------------------------------------------
# A restart of a deployment that is set up (User Story 2)
# ---------------------------------------------------------------------------


def test_a_restart_without_prefect_and_the_object_store_runs_no_setup(started: Deployment) -> None:
    """SC-002: the restarted Sync API becomes healthy, logs no line of a setup and writes nothing about it.

    The bootstrap command runs first, and its log holds every line of a setup. This shows that the
    patterns find the lines that the restart must not log.
    """
    assert setup_lines(run_bootstrap(started).output) == list(SETUP_LINES)
    before = probe_json(started, SETUP_STATE)
    container = started.container("sync-api")
    try:
        stopped = started.compose(["stop", "prefect-server", "object-store"])
        assert stopped.returncode == 0, stopped.stderr

        restarted = started.compose(["restart", "sync-api"])

        assert restarted.returncode == 0, restarted.stderr
        wait_until_healthy(container)
        log = start_log(container)
        assert MATCHES in log, log
        assert setup_lines(log) == [], log
        assert probe_json(started, SETUP_STATE) == before
    finally:
        started.up()


def test_a_schedule_that_prefect_lost_exists_again_after_prefect_returns(started: Deployment) -> None:
    """User Story 2, scenario 4: the Sync API repeats its schedule match until Prefect answers, without a request.

    The schedule is deleted in Prefect before the stop, so only a schedule match can create it again.
    """
    schedule_id = store_schedule(started, f"lost-{uuid.uuid4().hex[:8]}", cron_in_six_months())
    container = started.container("sync-api")
    try:
        assert schedule_id not in prefect_json(started, DELETE_SCHEDULES, slugs=[schedule_id])
        assert started.compose(["stop", "prefect-server"]).returncode == 0
        assert started.compose(["restart", "sync-api"]).returncode == 0
        wait_until_healthy(container)
        start = started_at(container)

        assert started.compose(["start", "prefect-server"]).returncode == 0
        wait_until_healthy(started.container("prefect-server"))

        wait_for(
            "Prefect holding the lost schedule again",
            lambda: [schedule_id, True] in prefect_json(started, HELD_SCHEDULES),
            timeout=MATCH_AFTER_PREFECT_SECONDS,
        )
        assert started_at(container) == start, "the Sync API restarted, so a new start matched the schedules"
    finally:
        started.up()


def test_a_restarted_worker_checks_the_record_and_runs_no_setup(started: Deployment) -> None:
    """FR-016: the worker compares the Sync version and the work pool with the record, and sets up nothing."""
    before = probe_json(started, SETUP_STATE)
    container = started.container("sync-worker")

    restarted = started.compose(["restart", "sync-worker"])

    assert restarted.returncode == 0, restarted.stderr
    wait_for(
        "the restarted worker confirming the record",
        lambda: MATCHES in start_log(container),
        timeout=HEALTH_CHECK_SECONDS,
    )
    wait_until_healthy(container)
    assert setup_lines(start_log(container)) == []
    assert probe_json(started, SETUP_STATE) == before


# ---------------------------------------------------------------------------
# A changed setting at the same version (User Story 3)
# ---------------------------------------------------------------------------


def test_another_idle_period_of_a_session_runs_no_setup(started: Deployment) -> None:
    """User Story 3, scenario 2: the setting reaches a new container, and its start finds that the record matches."""
    before = started.container("sync-api")
    set_setting(started, "INFRAHUB_SYNC_SESSION_IDLE_SECONDS", "3600")

    bring_up(started)

    container = started.container("sync-api")
    assert container != before, "Compose kept the container, so no start read the new setting"
    assert "INFRAHUB_SYNC_SESSION_IDLE_SECONDS=3600" in inspect(container)["Config"]["Env"]
    log = start_log(container)
    assert MATCHES in log, log
    assert setup_lines(log) == [], log


def test_another_bucket_runs_the_setup_once(started: Deployment) -> None:
    """User Story 3, scenario 1: `up -d --wait` creates the bucket, and the log holds one line of a new record."""
    bucket = f"moved-{uuid.uuid4().hex[:8]}"
    assert bucket not in probe_json(started, BUCKETS)
    before = started.container("sync-api")
    set_setting(started, "INFRAHUB_SYNC_S3_BUCKET", bucket)

    bring_up(started)

    container = started.container("sync-api")
    assert container != before, "Compose kept the container, so no start read the new setting"
    log = start_log(container)
    assert log.count(RECORDED) == 1, log
    assert bucket in probe_json(started, BUCKETS)


# ---------------------------------------------------------------------------
# The record of a later version (User Story 4)
# ---------------------------------------------------------------------------


def test_a_later_version_is_refused_until_the_bootstrap_command_ran(started: Deployment) -> None:
    """User Story 4, scenarios 3 and 4: the start changes nothing, and the command that it logs sets up the deployment.

    The worker is stopped as well, so that no other process writes to the product database.
    """
    installed = probe_json(started, INSTALLED_VERSION)
    container = started.container("sync-api")
    assert started.compose(["stop", "sync-worker", "sync-api"]).returncode == 0
    set_recorded_version(started, LATER_VERSION)
    before = probe_json(started, EVERY_ROW)
    assert before["bootstrap_record"][0] == 1, before

    assert started.compose(["start", "sync-api"]).returncode == 0

    # Docker starts a refused process again, so a second start shows that the first one ended.
    wait_for("the refused start ending", lambda: inspect(container)["RestartCount"] >= 1, timeout=HEALTH_CHECK_SECONDS)
    assert started.compose(["stop", "sync-api"]).returncode == 0
    log = started.logs("sync-api", tail=1000).output
    refusals = [line for line in log.splitlines() if f"names Sync version {LATER_VERSION}" in line]
    assert refusals, log[-3000:]
    assert f"version {installed}" in refusals[-1]
    assert BOOTSTRAP_COMMAND in refusals[-1]
    assert probe_json(started, EVERY_ROW) == before

    repaired = run_bootstrap(started)
    assert repaired.returncode == 0, repaired.output
    bring_up(started)
    assert probe_json(started, SETUP_STATE)["record"][0][0] == installed


# ---------------------------------------------------------------------------
# Two processes that start together (User Story 5)
# ---------------------------------------------------------------------------


def test_two_processes_that_start_together_run_one_setup(
    without_sync_api: Deployment, capsys: pytest.CaptureFixture[str]
) -> None:
    """SC-003: both Sync API processes serve, and exactly one of them set up the empty deployment.

    `docker compose run` publishes no port, so each process answers inside its own container.
    """

    def launch(_number: int) -> str:
        launched = without_sync_api.compose(["run", "--detach", "--no-deps", "--quiet-pull", "sync-api"])
        assert launched.returncode == 0, launched.stderr
        return launched.stdout.split()[-1]

    ask_version = (
        "import httpx; print(httpx.get('http://127.0.0.1:8000/api/version', timeout=5, trust_env=False).status_code)"
    )
    with ThreadPoolExecutor(max_workers=2) as together:
        containers = list(together.map(launch, range(2)))
    try:
        for container in containers:
            wait_until_healthy(container)
        answers = [docker(["exec", container, "python", "-c", ask_version]).stdout.strip() for container in containers]
        logs = [start_log(container) for container in containers]
        starts = [moment(started_at(container)) for container in containers]
    finally:
        docker(["rm", "--force", "--volumes", *containers])

    both = "\n--- the other process ---\n".join(logs)
    assert answers == ["200", "200"], both
    assert both.count(RECORDED) == 1, both
    held = re.search(r"the setup lock was held for (\d+(?:\.\d+)?) s", both)
    assert held is not None, both
    assert float(held.group(1)) < LOCK_WAIT_SECONDS
    # The process that ran no setup served because of the record of the other one.
    assert [MATCHES in log for log in logs] == [RECORDED not in log for log in logs], both
    waited = "another process holds the setup lock" in both
    with capsys.disabled():
        print(  # noqa: T201 - the measured times of SC-003, read off the test output
            f"\ntwo processes: started {abs((starts[1] - starts[0]).total_seconds()):.3f} s apart, "
            f"lock held for {held.group(1)} s, the other process "
            f"{'waited for the lock' if waited else 'read the record after the setup'}"
        )


# ---------------------------------------------------------------------------
# An upgrade with stored schedules (User Story 1)
# ---------------------------------------------------------------------------


def early_in_a_minute() -> bool:
    """Report whether a start that begins now ends its setup before the next minute."""
    return time.time() % 60 < EARLY_IN_A_MINUTE_SECONDS


def test_an_upgrade_keeps_every_schedule_and_the_start_that_is_due(
    without_worker: Deployment, capsys: pytest.CaptureFixture[str]
) -> None:
    """SC-006: 10 Prefect schedules exist within 30 s after `sync-api` is healthy, and the next start has its flow run.

    Five of the ten are deleted in Prefect first. An apply of the deployment keeps the schedules, so without
    the deletion the test would pass without a schedule match. The start that is due keeps its Prefect
    schedule. The apply deletes its scheduled flow run, and the setup and the schedule match each request it again.
    """
    due_id = store_schedule(without_worker, "due-each-minute", EVERY_MINUTE)
    others = [
        store_schedule(without_worker, f"far-from-today-{number}", cron_in_six_months())
        for number in range(SCHEDULES - 1)
    ]
    expected = sorted([schedule_id, True] for schedule_id in [due_id, *others])
    assert prefect_json(without_worker, HELD_SCHEDULES) == expected
    container = without_worker.container("sync-api")
    assert without_worker.compose(["stop", "sync-api"]).returncode == 0
    left = prefect_json(without_worker, DELETE_SCHEDULES, slugs=others[:DELETED_SCHEDULES])
    assert left == sorted([due_id, *others[DELETED_SCHEDULES:]])
    set_recorded_version(without_worker, EARLIER_VERSION)
    wait_for("the first seconds of a minute", early_in_a_minute, timeout=90)

    assert without_worker.compose(["start", "sync-api"]).returncode == 0
    wait_until_healthy(container)

    start = moment(started_at(container))
    due = start.replace(second=0, microsecond=0) + timedelta(minutes=1)
    healthy = healthy_since(container)
    log = start_log(container)
    assert log.count(RECORDED) == 1, log
    assert healthy < due, f"this start took too long to say anything about the start that is due: {start} to {healthy}"
    matched = prefect_json(
        without_worker,
        AWAIT_SCHEDULES,
        count=SCHEDULES,
        until=healthy.timestamp() + MATCH_AFTER_UPGRADE_SECONDS,
    )
    assert matched["schedules"] == expected, start_log(container)
    seconds = matched["last_created"] - healthy.timestamp()
    assert seconds <= MATCH_AFTER_UPGRADE_SECONDS

    due_runs = prefect_json(without_worker, DUE_FLOW_RUNS, due=due.timestamp())
    assert [schedule_id for schedule_id, _state, _created in due_runs] == [due_id], due_runs
    with capsys.disabled():
        print(  # noqa: T201 - the measured times of SC-006, read off the test output
            f"\nupgrade: healthy {(healthy - start).total_seconds():.1f} s after the start, "
            f"{SCHEDULES} of {SCHEDULES} schedules existed {abs(seconds):.1f} s "
            f"{'after' if seconds > 0 else 'before'} healthy, the flow run that is due was created "
            f"{(moment(due_runs[0][2]) - start).total_seconds():.1f} s after the start"
        )
