"""Drivers for the Docker-backed Compose deployment suites.

Everything here talks to a real daemon. The helpers exist so the tests read as
statements about the deployment rather than as Compose invocations, and so one
session-scoped stack can be shared by every case that needs one.
"""

from __future__ import annotations

import base64
import json
import re
import secrets
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest

from tasks.smoke_dataset import SHARED_DEVICE_NAME, SMOKE_BRANCH, SMOKE_KIND
from tests.compose.conftest import COMPOSE_FILE, PROJECT_PREFIX, compose, start_command
from tests.compose.redaction import SECRETS, Captured, capture
from tests.helpers.stored_credentials import create_credentials_through_api

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

FIXTURE_OVERRIDE = Path(__file__).resolve().parent / "fixture-override.yaml"

# Every published surface the suite drives is on loopback, and the API port
# below is deliberately not the file's own default: a developer's stack must be
# able to keep running while this suite has one of its own. The root file
# publishes no Prefect port; the Prefect port only sets the address the Prefect
# UI would call, which the override snippet publishes.
API_PORT = 8061
PREFECT_PORT = 4261

# The deployment's own PostgreSQL image, reused as a probe so no fourth external
# image has to be pinned for a two-command question.
GATEWAY_PROBE_IMAGE = "postgres:16-alpine@sha256:cf78e76683b9ca8c5733cbbdce6c9262b45b6767934dd0a95e671f9a0fc20685"

# The declared readiness bound. Compose is given it as `--wait-timeout`, so it is
# Compose that decides a deployment did not come up; the subprocess cushion below
# only lets that decision be reported and the process reaped.
READY_TIMEOUT_SECONDS = 420
PROCESS_CUSHION_SECONDS = 60
RUN_TIMEOUT_SECONDS = 300
POLL_SECONDS = 3


# One throwaway value per session, planted in every credential the deployment
# resolves. Nothing the operator can see may carry it.
def canary(kind: str) -> str:
    """Return a throwaway secret whose appearance anywhere is a leak."""
    value = f"canary-{kind}-{secrets.token_hex(12)}"
    SECRETS.register(value)
    return value


def encryption_key() -> str:
    """Return a throwaway key of stored credentials: 32 random bytes as base64 text.

    `canary()` cannot make one, because the Sync API refuses a key that is not 32 bytes of
    base64. The value is registered like a canary, so its appearance anywhere is a leak.
    """
    value = base64.b64encode(secrets.token_bytes(32)).decode()
    SECRETS.register(value)
    return value


def docker(argv: Sequence[str], *, timeout: int = 300) -> Captured:
    """Run one fixed-argv Docker command and return its redacted result.

    `docker inspect` prints every environment entry a container was given, so
    this is as much a credential-bearing stream as Compose's own.
    """
    return capture(["docker", *argv], timeout=timeout)


def daemon_available() -> bool:
    """Report whether a Docker daemon answers at all."""
    return docker(["info", "--format", "{{.ServerVersion}}"], timeout=60).returncode == 0


def inspect(reference: str, kind: str = "container") -> dict[str, Any]:
    """Return one Docker object's inspection document."""
    result = docker([kind, "inspect", reference])
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)[0]


class Deployment:
    """One Compose project of the operator file, driven the way an operator would.

    Every command is `docker compose --project-name <project> --env-file <its
    .env> -f docker-compose.yml [-f override] ...`: the file an operator fetches,
    and the `.env` an operator writes beside it.
    """

    def __init__(  # noqa: PLR0913 -- a deployment is named by every one of these independently
        self,
        *,
        instance: str,
        environment_file: Path,
        overrides: Sequence[Path] = (),
        compose_file: Path = COMPOSE_FILE,
        destination: str = "",
        api_port: int = API_PORT,
        prefect_port: int = PREFECT_PORT,
    ) -> None:
        self.instance = instance
        self.project = f"{PROJECT_PREFIX}-{instance}"
        # The address its declared configuration names.
        self.destination = destination
        # Each deployment publishes the API on its own loopback port, so more
        # than one can be up at a time and no probe can reach the wrong one. The
        # Prefect port is not published; it only names the UI's API address.
        self.api_port = api_port
        self.prefect_port = prefect_port
        self.environment_file = environment_file
        self._files = (compose_file, *overrides)

    def compose(self, argv: Sequence[str], *, timeout: int = 900) -> Captured:
        """Run one Compose command against this deployment."""
        return compose(
            argv,
            project=self.project,
            files=self._files,
            env_files=(self.environment_file,),
            timeout=timeout,
        )

    def setting(self, name: str) -> str:
        """Read one setting out of this deployment's `.env`."""
        for line in self.environment_file.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1]
        return ""

    def store_credentials(self, credentials: Mapping[str, Mapping[str, str]]) -> None:
        """Store credentials in this deployment's Sync API, as its `admin` account.

        `credentials` maps each name to its fields. Every value is registered at the redaction
        boundary first. A name that exists gets a new revision, so a call can be repeated.
        The Sync API must run: call this after `up`, and before a sync configuration that names one of
        the credentials is registered.
        """
        SECRETS.register(*(value for fields in credentials.values() for value in fields.values() if value))
        create_credentials_through_api(self.api, self.setting("INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN"), credentials)

    def store_destination_token(self, token: str) -> None:
        """Store `token` as the credential the smoke sync configuration names for both of its blocks."""
        self.store_credentials({SMOKE_CREDENTIAL: {"token": token}})

    def up(self, *services: str) -> Captured:
        """Start the named services, or all of them, and wait for their health gates.

        Compose is given the readiness bound. A subprocess timeout that expired
        first would kill Compose mid-start and leave the deployment in whatever
        state it had reached, which is a different answer than "not ready".
        """
        return self.compose(
            start_command(services, bound=READY_TIMEOUT_SECONDS),
            timeout=READY_TIMEOUT_SECONDS + PROCESS_CUSHION_SECONDS,
        )

    def container(self, service: str) -> str:
        """Return the one container identifier of a service, failing when it has none."""
        result = self.compose(["ps", "--all", "--quiet", service])
        assert result.returncode == 0, result.stderr
        identifiers = result.stdout.split()
        assert len(identifiers) == 1, f"{service} resolves to {identifiers}"
        return identifiers[0]

    def containers(self) -> dict[str, str]:
        """Return every container this project holds, keyed by its service name."""
        result = self.compose(["ps", "--all", "--quiet"])
        assert result.returncode == 0, result.stderr
        found = {}
        for identifier in result.stdout.split():
            labels = inspect(identifier)["Config"]["Labels"]
            found[labels["com.docker.compose.service"]] = identifier
        return found

    def logs(self, *services: str, tail: int = 200) -> Captured:
        """Return bounded log output for the named services.

        A `Captured`, not a string: a caller that renders it gets the redacted
        streams, and a sweep that searches it has to ask for the raw text.
        """
        return self.compose(["logs", "--no-color", "--tail", str(tail), *services])

    def down(self, *, volumes: bool = False) -> Captured:
        """Remove this deployment, and its data when asked."""
        argv = ["down", "--remove-orphans"]
        if volumes:
            argv.append("--volumes")
        return self.compose(argv)

    def status(self) -> str:
        """Return READY, DEGRADED or STOPPED, the way the removed `status` command decided it.

        The same three questions, asked with plain Compose and Docker commands:
        whether any container of the project runs (`docker compose ps`); whether
        the three dependencies with real probes report healthy; and whether the
        Sync API reports a live worker, asked over the deployment's own network.
        Container state alone never makes a deployment READY.
        """
        running = self.compose(["ps", "--quiet"])
        assert running.returncode == 0, running.stderr
        if not running.stdout.split():
            return "STOPPED"
        for dependency in STATUS_DEPENDENCIES:
            identifiers = self.compose(["ps", "--all", "--quiet", dependency]).stdout.split()
            if not identifiers:
                return "DEGRADED"
            health = docker(["inspect", "--format", "{{.State.Health.Status}}", identifiers[0]])
            if health.stdout.strip() != "healthy":
                return "DEGRADED"
        asked = self.compose(["run", "--rm", "--no-deps", "-T", "--quiet-pull", PROBE_SERVICE, "python", "-c", STATUS])
        answer = [line.strip() for line in asked.stdout.splitlines() if line.strip()]
        return "READY" if asked.returncode == 0 and answer and answer[-1] in {"ready", "busy"} else "DEGRADED"

    @property
    def api(self) -> str:
        return f"http://127.0.0.1:{self.api_port}"


# The dependencies whose health is an answer from the service -- a PostgreSQL
# readiness check and two HTTP endpoints -- rather than the fact a container is up.
STATUS_DEPENDENCIES = ("postgres", "object-store", "prefect-server")
# The worker state read from the Sync API's health report, asked from inside the deployment so
# the answer does not depend on how the host maps container ports onto loopback. The report
# answers 200 or 503; both carry the `workers` section. The four names are `worker_state_of`'s.
STATUS = (
    "import httpx; w = httpx.get('http://sync-api:8000/api/health', timeout=5).json()['workers']; "
    "print('unavailable' if w['state'] == 'unknown' else 'no-live-worker' if w['live_workers'] == 0 "
    "else 'busy' if w['queue_depth'] else 'ready')"
)


def wait_for(description: str, probe: Callable[[], object], *, timeout: int = READY_TIMEOUT_SECONDS) -> object:
    """Poll one probe until it returns a truthy value, or fail naming what it last said."""
    deadline = time.monotonic() + timeout
    last: object = "no attempt made"
    while time.monotonic() < deadline:
        try:
            answer = probe()
        except (httpx.HTTPError, AssertionError, OSError) as exc:
            last = f"{type(exc).__name__}: {exc}"
        else:
            if answer:
                return answer
            last = answer
        time.sleep(POLL_SECONDS)
    pytest.fail(f"{description} did not happen within {timeout}s (last: {last})")
    return None


def api_client(deployment: Deployment, token: str) -> httpx.Client:
    """An authenticated client for the deployment's published Sync API."""
    return httpx.Client(
        base_url=f"{deployment.api}/api",
        headers={"Authorization": f"Bearer {token}"},
        timeout=60,
    )


def idempotency(prefix: str) -> dict[str, str]:
    """A fresh mutation key, so a repeat never replays an earlier response."""
    return {"Idempotency-Key": f"{prefix}-{secrets.token_hex(8)}"}


def worker_state_of(report: Mapping[str, Any]) -> str:
    """Name the worker state of one `GET /api/health` report from its `workers` section alone.

    `unavailable` when the work pool could not be read, `no-live-worker` when no worker is live,
    `busy` when runs wait in the queue, and `ready` otherwise.
    """
    workers = report["workers"]
    if workers["state"] == "unknown":
        return "unavailable"
    if workers["live_workers"] == 0:
        return "no-live-worker"
    return "busy" if workers["queue_depth"] else "ready"


def health_report(base_url: str) -> dict[str, Any]:
    """Read the unauthenticated health report, which answers 200 or 503 with the same shape."""
    response = httpx.get(f"{base_url}/api/health", timeout=30)
    if response.status_code not in {200, 503}:
        response.raise_for_status()
    return cast("dict[str, Any]", response.json())


def worker_state(deployment: Deployment) -> str:
    """Return the worker state the unauthenticated health report gives."""
    return worker_state_of(health_report(deployment.api))


def register(client: httpx.Client, sync_configuration: Mapping[str, Any], reason: str) -> tuple[str, int]:
    """Register one declared sync configuration and return the version it created."""
    response = client.post(
        "/configs",
        headers=idempotency("compose-register"),
        json={"configuration": dict(sync_configuration), "reason": reason},
    )
    assert response.status_code == 201, response.text
    version = response.json()["version"]
    return version["config_id"], version["registry_version"]


def await_phase(client: httpx.Client, run_id: str, phase: str, *, timeout: int = RUN_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Poll one durable run until it reaches a phase, failing loudly when it fails.

    The phase each poll read is kept. A run that never arrives is diagnosed by
    what it was instead, and `wait_for` reports the probe's own answer -- which
    for an unmatched phase is the `None` that means "not yet", carrying nothing.
    """
    observed: list[str] = []

    def probe() -> dict[str, Any] | None:
        response = client.get(f"/runs/{run_id}")
        assert response.status_code == 200, response.text
        payload = response.json()
        current = payload["run"]["phase"]
        observed.append(current)
        if "failed" in current:
            pytest.fail(f"run {run_id} failed while waiting for {phase!r}: {payload['run']}")
        return payload if current == phase else None

    try:
        return cast("dict[str, Any]", wait_for(f"run {run_id} reaching {phase!r}", probe, timeout=timeout))
    except pytest.fail.Exception:
        # Both outcomes arrive here: `wait_for` catches transport and assertion
        # errors, not what `pytest.fail` raises, so the probe's own failure
        # passes straight through. That one already carries the run payload,
        # which is the best evidence a failure produces, so only a run that never
        # arrived is described by the phase it last held.
        if observed and "failed" in observed[-1]:
            raise
        last = observed[-1] if observed else "no phase read"
        pytest.fail(
            f"run {run_id} reaching {phase!r} did not happen within {timeout}s "
            f"(last observed phase: {last!r}, polls: {len(observed)})"
        )


# What a failed run needs answered, and nothing else. Every part comes back from
# `Deployment.logs`, which is `--tail`-bounded and redacted at capture, so the
# artifact is built from output that already passed the boundary.
DIAGNOSTIC_SERVICES = ("sync-api", "sync-worker")
DIAGNOSTIC_TAIL = 200


def diagnostic_report(deployment: Deployment) -> str:
    """Return a bounded, redacted account of what the deployment's services said."""
    sections = [f"instance {deployment.instance}", f"project {deployment.project}"]
    sections.extend(
        f"--- {service} (last {DIAGNOSTIC_TAIL} lines) ---\n{deployment.logs(service, tail=DIAGNOSTIC_TAIL).output}"
        for service in DIAGNOSTIC_SERVICES
    )
    return "\n\n".join(sections)


def write_diagnostic(deployment: Deployment, destination: Path, *, named: Mapping[str, str]) -> str:
    """Write the diagnostic report, or withhold it, and return what happened.

    The sweep reads the bytes that would be retained rather than the parts they
    were assembled from: redacting each part and trusting the whole is how a
    concatenation boundary leaks. A registered value in those bytes withholds the
    file entirely -- an artifact nobody has is a result, and one that has left is
    not recoverable.
    """
    report = diagnostic_report(deployment)
    names = SECRETS.leaked(report, named)
    registered = any(value in report for value in SECRETS.values())
    if names or registered:
        found = ", ".join(names) if names else "a registered value this sweep cannot name"
        return f"diagnostic withheld: its bytes carry {found}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(report, encoding="utf-8")
    return f"diagnostic written to {destination}"


def operator_environment(  # noqa: PLR0913 -- every input of one `.env` varies independently
    directory: Path,
    *,
    image: str,
    canaries: Mapping[str, str],
    api_port: int = API_PORT,
    prefect_port: int = PREFECT_PORT,
    access_key: str = "compose-suite-access-key",
) -> Path:
    """Write the `.env` one deployment runs on, and return it.

    The shape the operator documentation asks for: every credential with a public default, the
    image under test as `INFRAHUB_SYNC_DOCKER_IMAGE` and `VERSION`, and the
    API token of the `admin` account a second time as `INFRAHUB_SYNC_API_TOKEN`,
    which is what the `cli` service presents to the API. The passwords are the session's
    canaries, so their appearance anywhere an operator can see is a leak.

    It holds no source or destination credential: the Sync API stores them, encrypted with
    `INFRAHUB_SYNC_ENCRYPTION_KEY`, and the worker reads them with `INFRAHUB_SYNC_WORKER_TOKEN`.
    A test stores one with `Deployment.store_credentials` once the Sync API runs.

    The S3 access key is a fixed name unless a caller passes one: the external store
    tests start their own store with the same constant.
    """
    repository, _, version = image.rpartition(":")
    values = {
        "INFRAHUB_SYNC_DOCKER_IMAGE": repository,
        "VERSION": version,
        "INFRAHUB_SYNC_API_PORT": str(api_port),
        "INFRAHUB_SYNC_PREFECT_PORT": str(prefect_port),
        "INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD": canaries["administrator"],
        "INFRAHUB_SYNC_PRODUCT_PASSWORD": canaries["product"],
        "INFRAHUB_SYNC_PREFECT_PASSWORD": canaries["prefect"],
        "INFRAHUB_SYNC_PREFECT_AUTH_STRING": canaries["prefect_auth"],
        "INFRAHUB_SYNC_S3_ACCESS_KEY": access_key,
        "INFRAHUB_SYNC_S3_SECRET_KEY": canaries["object_store"],
        "INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD": canaries["admin_account"],
        "INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN": canaries["principal"],
        "INFRAHUB_SYNC_API_TOKEN": canaries["principal"],
        "INFRAHUB_SYNC_ENCRYPTION_KEY": canaries["encryption_key"],
        "INFRAHUB_SYNC_WORKER_TOKEN": canaries["worker"],
    }
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ".env"
    path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")
    path.chmod(0o600)
    return path


# The one-off command form every durable-state probe uses. It runs in the Sync
# image, on the deployment's own network, so a probe reaches PostgreSQL, the
# object store, Prefect, and the API exactly the way the deployment's own
# processes do -- and needs no published port to do it. `docker compose run`
# publishes none, so the probe runs beside the Sync API of the deployment.
PROBE_SERVICE = "sync-api"


def probe_json(deployment: Deployment, script: str) -> Any:  # noqa: ANN401 -- it returns whatever the probe printed
    """Run one Python snippet inside the deployment and return the JSON it printed."""
    result = deployment.compose(
        ["run", "--rm", "--no-deps", "-T", "--quiet-pull", PROBE_SERVICE, "python", "-c", script]
    )
    assert result.returncode == 0, result.output
    payload = [line for line in result.stdout.splitlines() if line.strip()]
    assert payload, result.output
    return json.loads(payload[-1])


def run_bootstrap(deployment: Deployment, service: str = PROBE_SERVICE) -> Captured:
    """Run one bootstrap again against the state a previous run left.

    By default it is the bootstrap command, the way an operator runs it: in a one-off container of the
    Sync API, without starting another service. `db-bootstrap` runs its own command.
    """
    if service != PROBE_SERVICE:
        return deployment.compose(["run", "--rm", "-T", "--quiet-pull", service])
    command = ["python", "-m", "infrahub_sync.service.bootstrap"]
    return deployment.compose(["run", "--rm", "--no-deps", "-T", "--quiet-pull", service, *command])


def container_reachable_host() -> str:
    """Return an address a container reaches this host by, without a shipped route.

    The operator file carries no host route on purpose: a real deployment's destination
    is an external system it reaches by ordinary DNS. A test host is external in
    the same sense, but how a container names it differs — Docker Desktop
    resolves `host.docker.internal` on its own, and on Linux the address is the
    default gateway of the container's own network.
    """
    resolved = docker(
        ["run", "--rm", "--entrypoint", "getent", GATEWAY_PROBE_IMAGE, "hosts", "host.docker.internal"],
        timeout=120,
    )
    if resolved.returncode == 0 and resolved.stdout.split():
        return "host.docker.internal"
    route = docker(["run", "--rm", "--entrypoint", "ip", GATEWAY_PROBE_IMAGE, "route"], timeout=120)
    assert route.returncode == 0, route.stderr
    for line in route.stdout.splitlines():
        fields = line.split()
        if fields[:1] == ["default"] and len(fields) >= 3:
            return fields[2]
    pytest.fail(f"no container-reachable host address could be determined: {route.stdout}")
    return ""


# The fields the smoke sync configuration maps. Both sides are the built-in
# `infrahub` adapter, so the registered worker resolves them through the
# installed loader with nothing generated and nothing on a filesystem.
SMOKE_FIELDS = ("name", "type")
# The stored credential both blocks of the smoke sync configuration name.
SMOKE_CREDENTIAL = "infrahub-token"
# The name of the smoke configuration. A deployment refuses a second configuration with the
# name of another (`409 configuration-name-in-use`), so each case that registers on a
# deployment that another case registered on already passes a name of its own.
SMOKE_NAME = "compose-suite-registered"


def smoke_configuration(destination_url: str, name: str = SMOKE_NAME) -> dict[str, Any]:
    """The declared sync configuration this suite registers, under the configuration name ``name``.

    Infrahub to Infrahub against the fixture's own instance: `main` as the
    source, the disposable smoke branch as the destination. Both blocks name the
    stored credential `infrahub-token`, which `Deployment.store_destination_token`
    creates before the sync configuration is registered, so the sync configuration holds no value.
    """
    return {
        "format_version": 1,
        "configuration": {
            "name": name,
            "source": {
                "name": "infrahub",
                "credential": SMOKE_CREDENTIAL,
                "settings": {"url": destination_url, "branch": "main"},
            },
            "destination": {
                "name": "infrahub",
                "credential": SMOKE_CREDENTIAL,
                "settings": {"url": destination_url, "branch": SMOKE_BRANCH},
            },
            "schema_mapping": [
                {
                    "name": SMOKE_KIND,
                    "mapping": SMOKE_KIND,
                    "identifiers": ["name"],
                    "fields": [{"name": name, "mapping": name} for name in SMOKE_FIELDS],
                }
            ],
        },
    }


def plant_pending_update(infrahub_fixture: Mapping[str, str]) -> str:
    """Give the destination exactly one real difference to plan, and return its value.

    The fixture seeds the shared device onto `main` before the smoke branch forks,
    so both branches hold it and a plan taken now would be empty. Empty is the
    trap: a plan with no operation still reaches `planned`, and every signal a
    weaker assertion could rest on stays green while the source was never read.

    The value is fresh on every run because a fixed one converges — the first
    apply writes it to the destination, and the next run's plan is empty again.
    """
    from infrahub_sdk import InfrahubClientSync

    value = f"compose-suite-{uuid.uuid4().hex[:12]}"
    client = InfrahubClientSync(address=infrahub_fixture["address"], config={"api_token": infrahub_fixture["token"]})
    device = client.get(kind=SMOKE_KIND, branch="main", name__value=SHARED_DEVICE_NAME)
    device.type.value = value  # ty: ignore[invalid-assignment]  # the SDK types this node union-wide
    device.save()
    return value


# The durable state a restart must carry across, read from inside the deployment
# so each answer comes from the store that holds it rather than from a cache the
# lifecycle command happens to have.
DURABLE_STATE = """
import base64, json, os, boto3, httpx, psycopg
from infrahub_sync.product_store import configs
from infrahub_sync.service.storage import service_product_projection
projection = service_product_projection()
versions = []
for summary in projection.list_configurations():
    for version in projection.list_configuration_versions(summary.config_id):
        versions.append([summary.config_id, version.registry_version, version.configuration_checksum])
with psycopg.connect(os.environ["INFRAHUB_SYNC_DATABASE_URL"]) as connection:
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM product_runs")
        runs = cursor.fetchone()[0]
client = boto3.client(
    "s3",
    endpoint_url=os.environ["INFRAHUB_SYNC_S3_ENDPOINT_URL"],
    region_name=os.environ["INFRAHUB_SYNC_S3_REGION"],
)
listing = client.list_objects_v2(Bucket=os.environ["INFRAHUB_SYNC_S3_BUCKET"])
PREFECT_AUTH = {"Authorization": "Basic " + base64.b64encode(os.environ["PREFECT_API_AUTH_STRING"].encode()).decode()}
deployments = httpx.post(
    "http://prefect-server:4200/api/deployments/filter", json={}, headers=PREFECT_AUTH, timeout=30
).json()
print(json.dumps({
    "configuration_versions": sorted(versions),
    "runs": runs,
    "objects": sorted(item["Key"] for item in listing.get("Contents", [])),
    "deployments": sorted((entry["id"], entry["name"]) for entry in deployments),
}))
"""

WORKERS = """
import base64, json, os, httpx
PREFECT_AUTH = {"Authorization": "Basic " + base64.b64encode(os.environ["PREFECT_API_AUTH_STRING"].encode()).decode()}
pool = "infrahub-sync"
records = httpx.post(
    f"http://prefect-server:4200/api/work_pools/{pool}/workers/filter", json={}, headers=PREFECT_AUTH, timeout=30
).json()
print(json.dumps(sorted((record["name"], record["status"]) for record in records)))
"""


def online_worker_names(deployment: Deployment) -> list[str]:
    """Return the names Prefect currently reports as online in the pool."""
    return [name for name, status in probe_json(deployment, WORKERS) if status == "ONLINE"]


def await_verification(client: httpx.Client, run_id: str, *, timeout: int = RUN_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Poll until the read-only verification has been recorded against a run.

    Verification writes nothing and advances no phase -- it is a second opinion
    on a retained plan, not a state change -- so what proves it happened is the
    result it merges into the run's own record.
    """

    def probe() -> dict[str, Any] | None:
        response = client.get(f"/runs/{run_id}/results")
        assert response.status_code == 200, response.text
        return response.json()["results"].get("verification")

    return cast("dict[str, Any]", wait_for(f"run {run_id} recording its verification", probe, timeout=timeout))


# ---------------------------------------------------------------------------
# The setup that the Sync API runs, and what it creates in Prefect (spec 041)
# ---------------------------------------------------------------------------

# The Prefect port is not published; it only names the address of the Prefect UI.
PREFECT_PORT_OFFSET = 3800

# The time that the Compose health check gives `sync-api` before it reports it as unhealthy.
HEALTH_CHECK_SECONDS = 170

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

# What every script for Prefect starts with. `held()` returns the Prefect schedules of the service deployment.
PREFECT_CLIENT = """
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


def probe_with(deployment: Deployment, script: str, **given: object) -> Any:  # noqa: ANN401 -- see probe_json
    """Run one script inside the deployment; the script reads its values from the mapping `given`."""
    return probe_json(deployment, f"import json\ngiven = json.loads({json.dumps(given)!r})\n{script}")


def prefect_json(deployment: Deployment, script: str, **given: object) -> Any:  # noqa: ANN401 -- see probe_json
    """Run one script against the Prefect server of the deployment."""
    return probe_with(deployment, PREFECT_CLIENT + script, **given)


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
    # Imported here: that module imports this one.
    from tests.compose.test_configuration_free_startup import declared_configuration

    declared = declared_configuration()
    declared["configuration"]["name"] = name
    with api_client(deployment, deployment.setting("INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN")) as client:
        config_id, registry_version = register(client, declared, "compose suite: a configuration with one schedule")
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
