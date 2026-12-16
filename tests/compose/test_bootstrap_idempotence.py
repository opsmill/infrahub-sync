"""Bootstrap converges. Repeated, it finds what it made and changes nothing.

`start` is safe to repeat, and Compose re-runs a completion-style job whenever
its container is gone, so every one of these jobs runs again on an ordinary
restart. A second run that created a second database, bucket, pool, or
deployment would turn restart into a slow corruption rather than a no-op.

The configuration registry is the operator's. A bootstrap registers nothing into
it, and a repeat leaves whatever an operator put there exactly as it was.

Each case reads the durable state from inside the deployment, before and after,
and compares. Reading an exit code alone would pass for a job that succeeded at
making a duplicate.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from tests.compose.conftest import PROJECT_LABEL
from tests.compose.lifecycle import api_client, docker, probe_json, register, run_bootstrap, smoke_configuration

if TYPE_CHECKING:
    from tests.compose.lifecycle import Deployment

pytestmark = pytest.mark.compose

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
}))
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


def test_the_sync_bootstrap_repeats_without_duplicating_any_durable_object(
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
