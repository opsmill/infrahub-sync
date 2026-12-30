"""Bootstrap converges. Repeated, it finds what it made and changes nothing.

Compose runs `db-bootstrap` again whenever its container is gone, and an operator
repeats the setup of the Sync API with the bootstrap command. A second run that
created a second database, bucket, pool, or deployment would turn a repeat into a
slow corruption rather than a no-op.

The configuration registry is the operator's. A bootstrap registers nothing into
it, and a repeat leaves whatever an operator put there exactly as it was.

Each case reads the durable state from inside the deployment, before and after,
and compares. Reading an exit code alone would pass for a job that succeeded at
making a duplicate.

The last cases are about the bootstrap command as a repair (spec 041, User Story 4). They delete what
the setup created, so they use a deployment of their own, which needs no Infrahub: the other modules
continue to use the shared one.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import pytest

from tests.compose.conftest import PROJECT_LABEL
from tests.compose.lifecycle import (
    HELD_SCHEDULES,
    MATCHES,
    SETUP_LINES,
    api_client,
    bring_up,
    cron_in_six_months,
    docker,
    health_report,
    inspect,
    one_deployment,
    prefect_json,
    probe_json,
    register,
    run_bootstrap,
    setup_lines,
    smoke_configuration,
    start_log,
    started_at,
    store_schedule,
    wait_for,
    wait_until_healthy,
    worker_state,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from tests.compose.lifecycle import Deployment

pytestmark = pytest.mark.compose

# The loopback port of the deployment that the repair cases use.
REPAIR_API_PORT = 8084
WORK_POOL = "infrahub-sync"
# How long the worker has to repeat the sign of a lost work pool, and to be live again after the command.
# Its heartbeat has an interval of 10 s.
WORKER_SIGN_SECONDS = 120
LIVE_WORKER_SECONDS = 60

DATABASES = """
import json, os, psycopg
with psycopg.connect(os.environ["INFRAHUB_SYNC_DATABASE_URL"]) as connection:
    with connection.cursor() as cursor:
        cursor.execute("SELECT datname FROM pg_database WHERE datistemplate = false ORDER BY datname")
        databases = [row[0] for row in cursor.fetchall()]
        cursor.execute("SELECT rolname FROM pg_roles WHERE rolcanlogin ORDER BY rolname")
        roles = [row[0] for row in cursor.fetchall()]
print(json.dumps({"databases": databases, "roles": roles}))
"""

BUCKETS = """
import json, os, boto3
client = boto3.client(
    "s3",
    endpoint_url=os.environ["INFRAHUB_SYNC_S3_ENDPOINT_URL"],
    region_name=os.environ["INFRAHUB_SYNC_S3_REGION"],
)
print(json.dumps(sorted(bucket["Name"] for bucket in client.list_buckets()["Buckets"])))
"""

# The bucket as an S3 client sees it: its creation time and every key in it. A
# repeat that recreated or emptied the bucket would change one or the other.
BUCKET = """
import json, os, boto3
client = boto3.client(
    "s3",
    endpoint_url=os.environ["INFRAHUB_SYNC_S3_ENDPOINT_URL"],
    region_name=os.environ["INFRAHUB_SYNC_S3_REGION"],
)
name = os.environ["INFRAHUB_SYNC_S3_BUCKET"]
created = {bucket["Name"]: bucket["CreationDate"].isoformat() for bucket in client.list_buckets()["Buckets"]}
keys = sorted(item["Key"] for item in client.list_objects_v2(Bucket=name).get("Contents", []))
print(json.dumps({"name": name, "created": created.get(name), "keys": keys}))
"""

# The object store's data volume, created empty by this project's first start.
OBJECT_STORE_VOLUME = "object-store-data"
# The session deployment is shared with the managed-run module, which registers the
# smoke configuration under its default name; this case registers under its own.
PRESERVED_NAME = "compose-suite-preserved"

PREFECT = """
import base64, json, os, httpx
PREFECT_AUTH = {"Authorization": "Basic " + base64.b64encode(os.environ["PREFECT_API_AUTH_STRING"].encode()).decode()}
base = "http://prefect-server:4200/api"
pools = httpx.post(f"{base}/work_pools/filter", json={}, headers=PREFECT_AUTH, timeout=30).json()
deployments = httpx.post(f"{base}/deployments/filter", json={}, headers=PREFECT_AUTH, timeout=30).json()
print(json.dumps({
    "pools": sorted((pool["name"], pool["type"]) for pool in pools),
    "deployments": sorted(deployment["name"] for deployment in deployments),
    "pool_of_each_deployment": sorted(deployment["work_pool_name"] or "none" for deployment in deployments),
}))
"""

DELETE_BUCKET = """
import json, os, boto3
client = boto3.client(
    "s3",
    endpoint_url=os.environ["INFRAHUB_SYNC_S3_ENDPOINT_URL"],
    region_name=os.environ["INFRAHUB_SYNC_S3_REGION"],
)
name = os.environ["INFRAHUB_SYNC_S3_BUCKET"]
for item in client.list_objects_v2(Bucket=name).get("Contents", []):
    client.delete_object(Bucket=name, Key=item["Key"])
client.delete_bucket(Bucket=name)
print(json.dumps(name))
"""

DELETE_WORK_POOL = """
ask("DELETE", "/work_pools/" + os.environ["INFRAHUB_SYNC_SERVICE_WORK_POOL"])
print(json.dumps(os.environ["INFRAHUB_SYNC_SERVICE_WORK_POOL"]))
"""

DELETE_DEPLOYMENT = """
ask("DELETE", f"/deployments/{deployment}")
print(json.dumps(deployment))
"""

CONFIGURATIONS = """
import json
from infrahub_sync.configuration.models import parse_sync_configuration
from infrahub_sync.product_store import configs
from infrahub_sync.service.storage import service_product_projection
projection = service_product_projection()
registry = []
for summary in projection.list_configurations():
    for version in projection.list_configuration_versions(summary.config_id):
        registry.append(
            [
                parse_sync_configuration(version.declared_content).configuration.name,
                version.registry_version,
                version.configuration_checksum,
            ]
        )
print(json.dumps(sorted(registry)))
"""

AUDIT = """
import json
from infrahub_sync.service.storage import service_product_projection
events = service_product_projection().audit_events()
print(json.dumps(sorted(event.actor + "/" + event.operation for event in events)))
"""

# The adapters that a start installs from the list of maintained adapters of the Sync package
# (spec 031, T271, T273). The list names no `infrahub`, and a start installs another listed adapter
# only in place of an active version, so a new deployment gets no adapter source, no adapter and no
# pending install.
ADAPTERS = """
import json
from infrahub_sync.service.storage import service_product_projection
projection = service_product_projection()
print(json.dumps({
    "sources": sorted(source.name for source in projection.list_adapter_sources()),
    "active": sorted(version.adapter_name for version in projection.read_active_versions()),
    "pending": sorted(row.adapter_name for row in projection.read_pending_installs()),
}))
"""


@pytest.fixture(scope="module")
def destination_url() -> str:
    """The address the fixture destination answers on, as a container names it."""
    from tests.compose.conftest import FIXTURE_INFRAHUB_PORT

    return f"http://host.docker.internal:{FIXTURE_INFRAHUB_PORT}"


@pytest.fixture(scope="module")
def converged(deployment: Deployment) -> dict[str, Any]:
    """Everything durable the first bootstrap left behind."""
    return {
        "databases": probe_json(deployment, DATABASES),
        "buckets": probe_json(deployment, BUCKETS),
        "prefect": probe_json(deployment, PREFECT),
        "configurations": probe_json(deployment, CONFIGURATIONS),
        "audit": probe_json(deployment, AUDIT),
        "adapters": probe_json(deployment, ADAPTERS),
    }


def test_the_first_bootstrap_created_the_two_databases_and_their_owner_roles(
    converged: dict[str, Any],
) -> None:
    """Separate owners and separate databases, so neither service can reach the other's."""
    state = converged["databases"]
    assert {"infrahub_sync", "prefect"} <= set(state["databases"]), state
    assert {"infrahub_sync", "prefect"} <= set(state["roles"]), state


def test_the_first_bootstrap_created_the_bucket_the_pool_and_the_deployment(
    converged: dict[str, Any],
) -> None:
    """The artifact transport, the pool the worker joins, and the flow it runs."""
    assert converged["buckets"] == ["infrahub-sync"], converged["buckets"]
    assert converged["prefect"]["pools"] == [["infrahub-sync", "process"]], converged["prefect"]
    assert converged["prefect"]["deployments"] == ["run"], converged["prefect"]


def test_the_first_bootstrap_registered_no_configuration_and_recorded_no_event(
    converged: dict[str, Any],
) -> None:
    """A started deployment holds an empty registry until an operator fills it."""
    assert converged["configurations"] == [], converged["configurations"]
    assert [event for event in converged["audit"] if "configs.register" in event] == [], converged["audit"]


def test_a_start_of_a_new_deployment_installs_no_listed_adapter(
    converged: dict[str, Any],
) -> None:
    """Decision of T266: with no active version and no listed `infrahub`, neither bootstrap nor the Sync API installs anything."""
    assert converged["adapters"] == {"sources": [], "active": [], "pending": []}, converged["adapters"]


def test_the_database_bootstrap_repeats_without_changing_anything(
    deployment: Deployment, converged: dict[str, Any]
) -> None:
    """It runs again on every restart, so a second run has to be a no-op."""
    repeated = run_bootstrap(deployment, "db-bootstrap")

    assert repeated.returncode == 0, repeated.output
    assert probe_json(deployment, DATABASES) == converged["databases"]


def test_the_bootstrap_command_repeats_without_duplicating_any_durable_object(
    deployment: Deployment, converged: dict[str, Any]
) -> None:
    """Bucket, pool, and deployment converge rather than accumulate."""
    repeated = run_bootstrap(deployment)

    assert repeated.returncode == 0, repeated.output
    assert probe_json(deployment, BUCKETS) == converged["buckets"]
    assert probe_json(deployment, PREFECT) == converged["prefect"]


def test_on_an_empty_silo_volume_the_bootstrap_creates_the_bucket_and_a_repeat_keeps_it(
    deployment: Deployment,
) -> None:
    """The bucket exists after the first bootstrap, and a second one succeeds and leaves it as it was.

    The volume belongs to this deployment's own project, so the object store
    started on an empty volume. Only the outcome is checked: which S3 calls the
    bootstrap makes to reach it is not part of this contract.
    """
    volume = f"{deployment.project}_{OBJECT_STORE_VOLUME}"
    owner = docker(["volume", "inspect", "--format", f'{{{{index .Labels "{PROJECT_LABEL}"}}}}', volume])
    assert owner.returncode == 0, owner.output
    assert owner.stdout.strip() == deployment.project, owner.output

    first = probe_json(deployment, BUCKET)
    repeated = run_bootstrap(deployment)

    assert first["created"] is not None, f"the bucket {first['name']} does not exist after the first bootstrap"
    assert repeated.returncode == 0, repeated.output
    assert probe_json(deployment, BUCKET) == first


def test_a_repeated_bootstrap_leaves_an_explicitly_registered_configuration_alone(
    deployment: Deployment, canaries: dict[str, str], destination_url: str
) -> None:
    """The registry the operator filled is the state a repeat must not touch.

    Registered through the API first, because an empty registry is preserved by a
    bootstrap that wipes one as readily as by one that writes nothing.
    """
    with api_client(deployment, canaries["principal"]) as client:
        _config_id, registry_version = register(
            client,
            smoke_configuration(destination_url, PRESERVED_NAME),
            "compose suite: a configuration a repeated bootstrap must preserve",
        )
    registered = probe_json(deployment, CONFIGURATIONS)
    audited = probe_json(deployment, AUDIT)

    repeated = run_bootstrap(deployment)

    assert repeated.returncode == 0, repeated.output
    assert probe_json(deployment, CONFIGURATIONS) == registered
    assert probe_json(deployment, AUDIT) == audited
    assert [entry[1] for entry in registered if entry[0] == PRESERVED_NAME] == [registry_version]


# ---------------------------------------------------------------------------
# The bootstrap command as a repair (spec 041, User Story 4)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def started(
    sync_image: str, canaries: dict[str, str], tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Deployment]:
    """One deployment with every service, whose bucket, work pool and Prefect database a test can delete."""
    with one_deployment(sync_image, canaries, tmp_path_factory.mktemp("repair"), REPAIR_API_PORT) as deployment:
        bring_up(deployment)
        wait_for("the deployment reporting a live worker", lambda: worker_state(deployment) in {"ready", "busy"})
        yield deployment


def process(deployment: Deployment, service: str) -> tuple[str, str, bool]:
    """Return the container of a service, when its process started, and whether that process still runs."""
    container = deployment.container(service)
    state = inspect(container)["State"]
    return container, state["StartedAt"], state["Running"]


def created_by_the_setup(deployment: Deployment) -> dict[str, Any]:
    """Return what a setup creates outside the product database: buckets, work pools and Prefect deployments."""
    return {"buckets": probe_json(deployment, BUCKETS), **probe_json(deployment, PREFECT)}


def delete_bucket(deployment: Deployment) -> None:
    """Delete the bucket and every object in it."""
    probe_json(deployment, DELETE_BUCKET)


def delete_work_pool(deployment: Deployment) -> None:
    """Delete the work pool, and wait until the worker process that used it has ended.

    That process ends at its next heartbeat, and Docker starts another one, which keeps running. The
    wait keeps this restart out of the `docker compose up -d --wait` that follows.
    """
    worker = deployment.container("sync-worker")
    ends = inspect(worker)["RestartCount"]
    prefect_json(deployment, DELETE_WORK_POOL)
    wait_for(
        "the worker process ending without its work pool",
        lambda: inspect(worker)["RestartCount"] > ends,
        timeout=WORKER_SIGN_SECONDS,
    )


def delete_prefect_deployment(deployment: Deployment) -> None:
    """Delete the Prefect deployment that every run starts from."""
    prefect_json(deployment, DELETE_DEPLOYMENT)


def test_the_command_runs_the_whole_setup_beside_the_running_services(started: Deployment) -> None:
    """User Story 4, scenario 2: with nothing missing, the setup and the schedule match complete, and no service restarts."""
    before = {service: process(started, service) for service in ("sync-api", "sync-worker")}
    assert all(running for _container, _start, running in before.values()), before

    completed = run_bootstrap(started)

    assert completed.returncode == 0, completed.output
    assert setup_lines(completed.output) == list(SETUP_LINES), completed.output
    assert "schedules handed to the task manager" in completed.output
    assert {service: process(started, service) for service in before} == before


@pytest.mark.parametrize(
    ("missing", "delete"),
    [
        pytest.param({"buckets": []}, delete_bucket, id="bucket"),
        # Prefect keeps the deployment of a deleted work pool, without a pool, and no worker then receives its runs.
        pytest.param({"pools": [], "pool_of_each_deployment": ["none"]}, delete_work_pool, id="work-pool"),
        pytest.param(
            {"deployments": [], "pool_of_each_deployment": []}, delete_prefect_deployment, id="prefect-deployment"
        ),
    ],
)
def test_only_the_command_creates_a_deleted_object_again(
    started: Deployment, missing: dict[str, list[str]], delete: Callable[[Deployment], None]
) -> None:
    """User Story 4, scenario 1: the record still matches, so neither a restart nor `up -d --wait` creates it."""
    complete = created_by_the_setup(started)
    delete(started)
    damaged = complete | missing
    assert created_by_the_setup(started) == damaged

    restarted = started.compose(["restart", "sync-api"])
    assert restarted.returncode == 0, restarted.stderr
    bring_up(started)

    log = start_log(started.container("sync-api"))
    assert MATCHES in log, log
    assert setup_lines(log) == [], log
    assert created_by_the_setup(started) == damaged

    repaired = run_bootstrap(started)

    assert repaired.returncode == 0, repaired.output
    assert created_by_the_setup(started) == complete


def lose_the_prefect_database(deployment: Deployment) -> None:
    """Delete the Prefect database, and start Prefect on a new, empty one."""
    assert deployment.compose(["stop", "prefect-server"]).returncode == 0
    drop = ["psql", "--username", "postgres", "--command", "DROP DATABASE prefect WITH (FORCE)"]
    dropped = deployment.compose(["exec", "-T", "postgres", *drop])
    assert dropped.returncode == 0, dropped.output
    created = run_bootstrap(deployment, "db-bootstrap")
    assert created.returncode == 0, created.output
    assert deployment.compose(["start", "prefect-server"]).returncode == 0
    wait_until_healthy(deployment.container("prefect-server"))


def test_the_command_repairs_a_deployment_that_lost_its_prefect_database(
    started: Deployment, capsys: pytest.CaptureFixture[str]
) -> None:
    """User Story 4, scenario 5: the two signs of the loss show, and the command restores each stored schedule once.

    The Sync API runs during the whole test, and the test restarts neither the Sync API nor the worker.
    Prefect names each schedule by the identifier of the stored one.
    """
    complete = created_by_the_setup(started)
    stored = [store_schedule(started, f"kept-{number}", cron_in_six_months()) for number in range(3)]
    expected = sorted([schedule_id, True] for schedule_id in stored)
    assert prefect_json(started, HELD_SCHEDULES) == expected
    sync_api = process(started, "sync-api")
    worker = started.container("sync-worker")
    ends_before = inspect(worker)["RestartCount"]

    lose_the_prefect_database(started)

    assert created_by_the_setup(started) == complete | {"pools": [], "deployments": [], "pool_of_each_deployment": []}
    sign = f"Work pool '{WORK_POOL}' not found!"
    since = ["logs", "--since", started_at(started.container("prefect-server")), worker]
    # A worker process logs the sign twice when it starts, so the third one comes from a later heartbeat.
    wait_for(
        f"the worker repeating `{sign}`", lambda: docker(since).output.count(sign) >= 3, timeout=WORKER_SIGN_SECONDS
    )
    report = health_report(started.api)
    assert report["status"] == "unhealthy", report
    assert report["workers"]["state"] == "unknown", report
    # Every dependency answers, so the state of the workers comes from the missing work pool.
    assert {entry["status"] for entry in report["dependencies"]} == {"up"}, report

    repaired = run_bootstrap(started)
    ended = time.monotonic()

    assert repaired.returncode == 0, repaired.output
    assert created_by_the_setup(started) == complete
    assert prefect_json(started, HELD_SCHEDULES) == expected
    wait_for(
        "the health report listing a live worker again",
        lambda: health_report(started.api)["workers"]["live_workers"],
        timeout=LIVE_WORKER_SECONDS,
    )
    seconds = time.monotonic() - ended
    assert health_report(started.api)["status"] == "healthy"
    assert process(started, "sync-api") == sync_api
    assert started.container("sync-worker") == worker
    with capsys.disabled():
        print(  # noqa: T201 - the measured recovery of the worker
            f"\nlost Prefect database: a worker was live at most {seconds:.0f} s after the command, and the worker "
            f"process ended {inspect(worker)['RestartCount'] - ends_before} time(s) by itself"
        )
