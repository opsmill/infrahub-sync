"""Properties of the root `docker-compose.yml`, read from Compose's own model.

Almost every assertion below reads `docker compose config` output, so it
describes what Compose will run rather than what the file appears to say:
interpolation, extension merging, and defaulting have already happened. A
property that would survive an edit to the YAML but change what runs is not a
property this suite can be fooled by.

The exceptions read the file's text on purpose: the image reference form and the
default of each credential are properties of how the file is written, which
interpolation erases before a model exists.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import pytest

from tests.compose.conftest import (
    ADAPTER_UNPACK_OPTIONS,
    ADAPTER_UNPACK_ROOT,
    ADAPTER_UNPACK_SETTING,
    ADAPTER_VOLUME,
    COMPOSE_FILE,
    CONTRACT_ENVIRONMENT,
    SCRATCH_OPTIONS,
    SYNC_SCRATCH_ROOTS,
    SYNC_SERVICES,
    compose,
    resolve,
    resolve_privately,
    service,
)
from tests.compose.stacks import image_references
from tests.docker_image import DEFAULT_IMAGE_REPOSITORY, IMAGE_REPOSITORY_ENV, IMAGE_VERSION_ENV

if TYPE_CHECKING:
    from collections.abc import Mapping

# An immutable reference is one of exactly two forms: the local Docker image ID,
# which is the OCI configuration digest a build recorded, or a published
# repository pinned to a manifest digest. A tag matches neither.
IMMUTABLE_REFERENCE = re.compile(r"^(?:sha256:[0-9a-f]{64}|[^\s]+@sha256:[0-9a-f]{64})$")
# Every Sync service, the opt-in CLI included, and the one image reference form
# they all use: the registry repository and the release version, each overridable.
ALL_SYNC_SERVICES = ("sync-api", "sync-worker", "cli")
SYNC_IMAGE_FORM = re.compile(
    r'^\s*image:\s*"\$\{INFRAHUB_SYNC_DOCKER_IMAGE:-registry\.opsmill\.io/opsmill/infrahub-sync\}'
    r':\$\{VERSION:-(?P<version>[0-9][0-9A-Za-z.+-]*)\}"\s*$'
)
# The credentials that the published API port accepts, or that protect the
# stored credentials (ADR 0059, amendment of 2026-12-16). Each has one fixed,
# public default that the Sync API accepts, so a trial starts with no `.env`; the
# documentation tells an operator to replace them.
ACCOUNT_CREDENTIALS = {
    "INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD": "infrahub-sync-admin",
    "INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN": "infrahub-sync-admin-token",
    # The `cli` service presents the token of `admin`, so it authenticates with no `.env`.
    "INFRAHUB_SYNC_API_TOKEN": "infrahub-sync-admin-token",
    "INFRAHUB_SYNC_ENCRYPTION_KEY": "aW5mcmFodWItc3luYy1wdWJsaWMtZGVmYXVsdC1rZXk=",
    "INFRAHUB_SYNC_WORKER_TOKEN": "infrahub-sync-worker-token",
}
# The credentials only the file's own services use between themselves, none of
# which publishes a port. Each has one fixed, non-empty default.
DEFAULTED_CREDENTIALS = {
    "INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD": "infrahub-sync-postgres-admin",
    "INFRAHUB_SYNC_PRODUCT_PASSWORD": "infrahub-sync-product",
    "INFRAHUB_SYNC_PREFECT_PASSWORD": "infrahub-sync-prefect",
    "INFRAHUB_SYNC_S3_ACCESS_KEY": "infrahub-sync",
    "INFRAHUB_SYNC_S3_SECRET_KEY": "infrahub-sync-object-store",
    "INFRAHUB_SYNC_PREFECT_AUTH_STRING": "infrahub-sync-prefect-api",
}
# The database bootstrap script: a top-level `configs` entry, mounted where the
# job's entrypoint runs it.
BOOTSTRAP_CONFIG = "db-bootstrap-script"
BOOTSTRAP_TARGET = "/usr/local/bin/databases.sh"
TAGGED_INDEX_REFERENCE = re.compile(r"^(?:[^\s/@]+/)*[^/\s@:]+:[^/\s@:]+@sha256:[0-9a-f]{64}$")
SILO_IMAGE = (
    "pgsty/silo:RELEASE.2026-10-18T00-00-00Z@sha256:2636fc4155d9a7e41ff58cdb65ddd13ba9304e67184e13c25bc5cb34016269d7"
)
DEVELOPMENT_COMPOSE = Path(__file__).resolve().parents[2] / "development"
DESTINATION_COMPOSE = DEVELOPMENT_COMPOSE / "docker-compose.infrahub.yml"
# Every service of the destination file is under this profile, so a resolution names it.
INFRAHUB_PROFILE = ("--profile", "infrahub")

# The two durable volumes and the services allowed to mount them. The short-lived
# owner repair shares the object store's volume before the server starts.
PERSISTENT_VOLUMES = {"postgres-data", "object-store-data"}
PERSISTENT_SERVICES = {"postgres", "object-store-init", "object-store"}

# Spec 015 FR-011: the one shared, read-only mount -- the operator's CA directory -- on the
# two services that make outgoing TLS connections. Unset, its source is an empty named
# volume that nothing writes.
CA_TARGET = "/etc/infrahub-sync/ca"
CA_VOLUME = "sync-ca-certificates"
CA_SERVICES = {"sync-api", "sync-worker"}


def writable_mounts(definition: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every mount of one resolved service that its container can write to."""
    return [mount for mount in definition.get("volumes") or [] if not mount.get("read_only")]


def is_ca_mount(mount: Mapping[str, Any]) -> bool:
    return mount.get("target") == CA_TARGET and mount.get("read_only") is True


def is_adapter_volume(mount: Mapping[str, Any]) -> bool:
    """Whether a mount is the disk volume of the installed adapter versions of the sync worker (T256)."""
    return (
        mount.get("type") == "volume"
        and mount.get("source") == ADAPTER_VOLUME
        and mount.get("target") == ADAPTER_UNPACK_ROOT
        and not mount.get("read_only")
    )


def _state_mounts(name: str, definition: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The mounts of a service other than the CA mount and, for the sync worker, its adapter volume."""
    return [
        mount
        for mount in definition.get("volumes") or []
        if not is_ca_mount(mount) and not (name == "sync-worker" and is_adapter_volume(mount))
    ]


# The test-only override, and the host route it adds -- in the form Compose
# resolves it to, since the file writes `name:value` and the model renders
# `name=value`. One service reaches the declared destination: the worker that
# runs against it. The API resolves runs out of PostgreSQL and dispatches through
# Prefect, and its setup reaches no destination at all.
FIXTURE_OVERRIDE = Path(__file__).resolve().parent / "fixture-override.yaml"
HOST_ROUTE = "host.docker.internal=host-gateway"
ROUTED_SERVICES = {"sync-worker"}

# Stored credentials (spec 027, contracts/environment.md). The Sync API stores every source
# and destination credential, encrypted with the key that only it holds. A worker reads the
# values a run names from the Sync API, at the address below, with the token of the `worker`
# account, which the API and the worker share. No service is given a credential in a variable
# with the removed prefix.
REMOVED_CREDENTIAL_PREFIX = "INFRAHUB_SYNC_CREDENTIAL_"
ENCRYPTION_KEY = "INFRAHUB_SYNC_ENCRYPTION_KEY"
ENCRYPTION_KEY_RECEIVERS = {"sync-api"}
WORKER_TOKEN = "INFRAHUB_SYNC_WORKER_TOKEN"  # noqa: S105 -- a setting name, not a value
WORKER_TOKEN_RECEIVERS = {"sync-api", "sync-worker"}
WORKER_API_URL = "INFRAHUB_SYNC_API_URL"
WORKER_API_ADDRESS = "http://sync-api:8000"
ADMIN_TOKEN = "INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN"  # noqa: S105 -- a setting name, not a value

# The opt-in client, and the profile that is the only way to resolve it.
CLI_SERVICE = "cli"
# The API client credential, and the only service allowed to hold one. It
# authenticates a caller *to* this deployment, so a worker or a job holding it
# would be a service carrying a credential for the service that dispatches it.
CLIENT_CREDENTIAL = "INFRAHUB_SYNC_API_TOKEN"
CLIENT_CREDENTIAL_RECEIVERS = {CLI_SERVICE}

# The Prefect API credential: the operator setting `init` generates, the server
# setting that turns authentication on, and the client setting every Prefect
# caller presents. The API applies the deployment, submits runs and observes
# them, and the worker polls for them; nothing else calls Prefect.
PREFECT_CREDENTIAL_SETTING = "INFRAHUB_SYNC_PREFECT_AUTH_STRING"
PREFECT_SERVER_CREDENTIAL = "PREFECT_SERVER_API_AUTH_STRING"
PREFECT_CLIENT_CREDENTIAL = "PREFECT_API_AUTH_STRING"
PREFECT_CREDENTIAL_RECEIVERS = {"sync-api", "sync-worker"}

# The Prefect server runs from the Sync image, so it is a Sync-image service:
# it shares the reference the other Sync services use and is exempt from the
# digest rule for third-party images.
PREFECT_SERVER = "prefect-server"
SYNC_IMAGE_SERVICES = (PREFECT_SERVER, *ALL_SYNC_SERVICES)
PREFECT_SERVER_COMMAND = [
    "uvicorn",
    "--host",
    "0.0.0.0",  # noqa: S104 -- the container's own interface; the root file publishes no Prefect port
    "--port",
    "4200",
    "--factory",
    "infrahub_sync.service.prefect_server:create_prefect_app",
]
PREFECT_HEALTH_URL = "http://127.0.0.1:4200/api/health"
# Every setting that reaches or opens the Prefect API: its address and the
# credential on both sides of it.
PREFECT_API_SETTINGS = (
    "PREFECT_API_URL",
    PREFECT_CLIENT_CREDENTIAL,
    PREFECT_SERVER_CREDENTIAL,
    PREFECT_CREDENTIAL_SETTING,
)
# The Prefect database password, and the two services allowed to hold it:
# the server that connects with it and the job that creates the role.
PREFECT_DATABASE_CREDENTIAL = "INFRAHUB_SYNC_PREFECT_PASSWORD"
PREFECT_DATABASE_URL = "PREFECT_SERVER_DATABASE_CONNECTION_URL"
PREFECT_DATABASE_PASSWORD_RECEIVERS = {PREFECT_SERVER, "db-bootstrap"}
# PostgreSQL, the object store, and the Sync image.
ROOT_IMAGE_COUNT = 3
# The documented override snippet that turns the Prefect UI on, and the Sync
# scratch tmpfs its UI files must go to.
PREFECT_UI_SNIPPET = Path(__file__).resolve().parents[2] / "docs" / "docs" / "snippets" / "prefect-ui.override.yml"
SYNC_SCRATCH_ROOT = "/tmp/infrahub-sync"  # noqa: S108 -- the image's own fixed scratch root, not a shared /tmp path


def services(model: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return dict(model["services"])


def published(definition: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [dict(entry) for entry in definition.get("ports") or []]


# ---------------------------------------------------------------------------
# Filesystem isolation
# ---------------------------------------------------------------------------


def test_the_api_and_the_worker_share_no_mount_source(model: dict[str, Any]) -> None:
    """A shared source is a channel run state could cross without the object store.

    The deployment's whole isolation claim is that a submitter and the worker that
    serves it have no filesystem in common, so the intersection is the thing to
    assert — not that each one's list happens to look right today.
    """
    api = {str(mount["source"]) for mount in writable_mounts(service(model, "sync-api"))}
    worker = {str(mount["source"]) for mount in writable_mounts(service(model, "sync-worker"))}

    assert api & worker == set(), f"sync-api and sync-worker both mount {sorted(api & worker)}"


@pytest.mark.parametrize("name", SYNC_SERVICES)
def test_a_sync_service_mounts_nothing_at_all(model: dict[str, Any], name: str) -> None:
    """Not even a private mount: a writable path that survives its container is state.

    Disjoint mounts would still leave each side a place to keep a cache or a run
    directory across a restart, which is the second half of what the object-store
    transport exists to replace.
    """
    definition = service(model, name)
    # The volume of the installed adapter versions holds no state of a run: a worker installs
    # them again from the product store when the volume is empty (spec 031, T256).
    mounts = _state_mounts(name, definition)

    assert mounts == [], f"{name} mounts {mounts}"


@pytest.mark.parametrize("name", SYNC_SERVICES)
def test_a_sync_service_runs_read_only_over_the_image_declared_scratch(model: dict[str, Any], name: str) -> None:
    """The declared roots are tmpfs, handed to the runtime user, and nothing else is writable.

    A tmpfs mount takes its own ownership, so without the options a container
    running as 10001 finds a root-owned directory and fails on its first write.
    The Sync API has one more tmpfs, for the Infrahub adapter that it installs (FR-030a, FR-092,
    T224), after the three roots and with the same owner. The worker installs its adapter versions
    on a disk volume instead (T256).
    """
    definition = service(model, name)
    expected = [f"{root}:{SCRATCH_OPTIONS}" for root in SYNC_SCRATCH_ROOTS]
    if name == "sync-api":
        expected.append(f"{ADAPTER_UNPACK_ROOT}:{ADAPTER_UNPACK_OPTIONS}")

    assert definition.get("read_only") is True, f"{name} does not run on a read-only root filesystem"
    assert definition.get("tmpfs") == expected, f"{name} declares scratch {definition.get('tmpfs')}"


# The services that install adapter versions on an exec mount: each sync worker, and the Sync API
# for the Infrahub adapter (spec 031, FR-030a, FR-092, T224).
ADAPTER_INSTALL_SERVICES = ("sync-api", "sync-worker")


def _tmpfs_options(entry: str) -> list[str]:
    """Return the options of one short-form tmpfs entry, `path:option,option`."""
    _, _, options = entry.partition(":")
    return options.split(",") if options else []


def test_only_the_worker_and_the_sync_api_have_a_mount_that_allows_loading_compiled_code(
    cli_model: dict[str, Any],
) -> None:
    """An adapter whose libraries carry compiled code loads only from a mount without `noexec` (FR-030a).

    Docker mounts a tmpfs `noexec` unless an option says otherwise, and a named volume without it.
    The Sync API has an `exec` tmpfs for the Infrahub adapter that it installs (T224, FR-092); the
    worker has the disk volume of its installed versions (T256). Only the worker has the setting that
    points the install there; the Sync API gets it when it installs the Infrahub adapter (plan.md,
    step 32). A run refuses a directory on a `noexec` mount with `adapter-unpack-dir-noexec`.
    """
    with_exec = {
        name
        for name, definition in services(cli_model).items()
        if any("exec" in _tmpfs_options(entry) for entry in definition.get("tmpfs") or [])
    }
    with_volume = {
        name
        for name, definition in services(cli_model).items()
        if any(is_adapter_volume(mount) for mount in definition.get("volumes") or [])
    }
    with_setting = holders_of(cli_model, ADAPTER_UNPACK_SETTING)

    assert with_exec == {"sync-api"}, f"services with an exec tmpfs: {sorted(with_exec)}"
    assert with_volume == {"sync-worker"}, f"services with the adapter volume: {sorted(with_volume)}"
    assert with_setting == {"sync-worker"}, f"services given {ADAPTER_UNPACK_SETTING}: {sorted(with_setting)}"
    # A named volume of the local driver with no options mounts without `noexec`.
    assert (cli_model.get("volumes") or {}).get(ADAPTER_VOLUME, {}).get("driver_opts") in (None, {})


def test_the_sync_api_of_the_development_stack_has_the_exec_mount_and_the_worker_the_volume(
    development_model: dict[str, Any],
) -> None:
    """The development Sync API keeps its exec tmpfs (T224); the development worker has the volume (T256)."""
    entries = [
        entry for entry in service(development_model, "sync-api").get("tmpfs") or [] if "exec" in _tmpfs_options(entry)
    ]
    worker = service(development_model, "sync-worker")

    assert entries == [f"{ADAPTER_UNPACK_ROOT}:{ADAPTER_UNPACK_OPTIONS}"], (
        f"sync-api has the exec tmpfs mounts {entries}"
    )
    assert [mount for mount in worker.get("volumes") or [] if is_adapter_volume(mount)], "no adapter volume"
    assert not [entry for entry in worker.get("tmpfs") or [] if "exec" in _tmpfs_options(entry)]
    assert worker["environment"][ADAPTER_UNPACK_SETTING] == ADAPTER_UNPACK_ROOT


def test_the_worker_installs_adapter_versions_on_its_disk_volume(model: dict[str, Any]) -> None:
    """The setting names the volume, which holds the installed directories (T256).

    The tmpfs of 512 MiB is replaced: a restart that keeps the volume finds its versions ready.
    """
    definition = service(model, "sync-worker")
    volumes = [mount for mount in definition.get("volumes") or [] if is_adapter_volume(mount)]

    assert len(volumes) == 1, f"the worker has the adapter volumes {volumes}"
    assert definition["environment"][ADAPTER_UNPACK_SETTING] == volumes[0]["target"]
    assert volumes[0]["target"] not in SYNC_SCRATCH_ROOTS
    assert not [entry for entry in definition.get("tmpfs") or [] if entry.startswith(f"{ADAPTER_UNPACK_ROOT}:")]


def test_only_postgresql_and_the_object_store_keep_a_named_volume(model: dict[str, Any]) -> None:
    """The one-shot owner repair shares only the object store's durable volume."""
    declared = set(model.get("volumes") or {})
    holders = {
        name
        for name, definition in services(model).items()
        if any(mount.get("type") == "volume" for mount in writable_mounts(definition))
    }

    assert declared == PERSISTENT_VOLUMES | {CA_VOLUME, ADAPTER_VOLUME}, (
        f"the file declares the volumes {sorted(declared)}"
    )
    # The sync worker holds the volume of its installed adapter versions, which holds no state of a run (T256).
    assert holders == PERSISTENT_SERVICES | {"sync-worker"}, f"named volumes are held by {sorted(holders)}"


def test_prefect_keeps_no_state_of_its_own(model: dict[str, Any]) -> None:
    """Its records live in PostgreSQL, so a replacement container resumes from them.

    The server runs from the Sync image, whose Prefect home is a tmpfs scratch
    root. Prefect defaults to a SQLite file under that home: left that way the
    server would hold deployment and work-pool state no other service could see,
    and every restart would lose it. So it mounts nothing and connects to
    PostgreSQL, like the other Sync-image services keep no state of their own.
    """
    definition = service(model, PREFECT_SERVER)
    connection = definition["environment"]["PREFECT_SERVER_DATABASE_CONNECTION_URL"]

    assert definition.get("volumes") in (None, []), f"prefect-server mounts {definition.get('volumes')}"
    assert connection.startswith("postgresql"), f"prefect-server is configured on {connection.split(':', 1)[0]}"


def test_the_worker_is_given_no_configuration_directory(model: dict[str, Any]) -> None:
    """A registered run reads its declared configuration from PostgreSQL.

    Naming a directory here would be the start of a worker-side configuration
    surface: something an operator would have to keep in step with the registry,
    and something a run could come to depend on.
    """
    definition = service(model, "sync-worker")

    assert "INFRAHUB_SYNC_CONFIG_DIRECTORY" not in definition["environment"]


def test_no_service_mounts_a_host_path(cli_model: dict[str, Any]) -> None:
    """One self-contained file: nothing it runs reads a path beside it on the host.

    An equality over every service, the opt-in CLI included, so a bind mount
    added to any of them fails here. A named volume or a tmpfs is not a host path.
    """
    binds = sorted(
        f"{name}: {mount.get('source')}"
        for name, definition in services(cli_model).items()
        for mount in definition.get("volumes") or []
        if mount.get("type") == "bind"
    )

    assert binds == [], f"these services mount a host path: {binds}"


def test_a_named_ca_directory_is_the_only_host_path_and_is_read_only(contract_environment: dict[str, str]) -> None:
    """Spec 015: with INFRAHUB_SYNC_CA_CERTIFICATES set, the CA directory is bound read-only, and nothing else."""
    resolved = resolve({**contract_environment, "INFRAHUB_SYNC_CA_CERTIFICATES": "/srv/infrahub-sync/ca"})
    binds = {
        name: (mount.get("source"), mount.get("target"), mount.get("read_only"))
        for name, definition in services(resolved).items()
        for mount in definition.get("volumes") or []
        if mount.get("type") == "bind"
    }

    assert binds == dict.fromkeys(CA_SERVICES, ("/srv/infrahub-sync/ca", CA_TARGET, True))


def test_the_ca_mount_and_setting_reach_only_the_tls_clients(model: dict[str, Any]) -> None:
    """FR-011: sync-api and sync-worker, and no other service."""
    mounted = {
        name for name, definition in services(model).items() if any(map(is_ca_mount, definition.get("volumes") or []))
    }
    configured = {
        name
        for name, definition in services(model).items()
        if (definition.get("environment") or {}).get("INFRAHUB_SYNC_CA_DIRECTORY") == CA_TARGET
    }

    assert mounted == CA_SERVICES
    assert configured == CA_SERVICES


def test_the_bootstrap_script_comes_from_an_inline_config(model: dict[str, Any]) -> None:
    """The database bootstrap is carried by the file itself, not by a script beside it."""
    bootstrap = service(model, "db-bootstrap")
    mounted = {(entry["source"], entry["target"]) for entry in bootstrap.get("configs") or []}
    declared = (model.get("configs") or {}).get(BOOTSTRAP_CONFIG) or {}

    assert mounted == {(BOOTSTRAP_CONFIG, BOOTSTRAP_TARGET)}, mounted
    assert "content" in declared, f"{BOOTSTRAP_CONFIG} is not inline content: {sorted(declared)}"
    assert "file" not in declared, f"{BOOTSTRAP_CONFIG} reads a file from the host"
    assert bootstrap["entrypoint"] == ["/bin/sh", BOOTSTRAP_TARGET], bootstrap["entrypoint"]


def test_the_bootstrap_script_binds_every_value_as_a_variable(model: dict[str, Any]) -> None:
    """Compose renders the content once, so a value interpolated into it would be baked in.

    Every shell `$` is escaped in the file, so the rendered script still reads
    each setting from the container's environment at run time, and each one
    crosses into SQL as a bound `psql` variable rather than as text.
    """
    content = model["configs"][BOOTSTRAP_CONFIG]["content"]

    for setting in ("ROLE", "PASSWORD", "DATABASE"):
        for owner in ("PRODUCT", "PREFECT"):
            name = f"INFRAHUB_SYNC_{owner}_{setting}"
            # `config` prints the content with its `$$` escapes kept; Compose
            # renders each as one `$` when it creates the config.
            reference = re.compile(r'"\$?\$\{' + name + r'\}"')
            assert reference.search(content), f"the bootstrap script does not read {name} at run time"
    assert CONTRACT_ENVIRONMENT["INFRAHUB_SYNC_PRODUCT_PASSWORD"] not in content, "a password was baked in"
    assert content.count("\\gexec") == 4, "every role and database creation is a guarded statement"


# The package index settings of each sync worker and of the Sync API (spec 031, T228, T239a), and the
# file that the optional netrc secret is mounted at.
RUNTIME_NETRC_SECRET = "runtime-netrc"  # noqa: S105 - the name of a Compose secret, not a value
RUNTIME_NETRC_TARGET = f"/run/secrets/{RUNTIME_NETRC_SECRET}"
RUNTIME_INDEX_SETTINGS = ("INFRAHUB_SYNC_RUNTIME_INDEX_URL", "INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS")
PROXY_SETTINGS = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy")


def _secret_users(resolved: Mapping[str, Any]) -> dict[str, set[str]]:
    """Return, for each secret of the file, the services that mount it."""
    users: dict[str, set[str]] = {}
    for name, definition in services(resolved).items():
        for entry in definition.get("secrets") or []:
            users.setdefault(entry["source"], set()).add(name)
    return users


# The build worker is removed (spec 031, T248): no service, work pool, setting or secret of it stays.
BUILD_WORKER_TEXTS = ("sync-build-worker", "INFRAHUB_SYNC_BUILD_", "BUILD_WORK_POOL", "build-netrc", "--role")
SHIPPED_COMPOSE_FILES = (
    COMPOSE_FILE,
    DEVELOPMENT_COMPOSE / "docker-compose.yml",
    COMPOSE_FILE.parent / "infrahub_sync" / "testcontainers" / "docker-compose.yml",
)


def test_the_only_secret_of_the_operator_file_is_the_runtime_netrc(cli_model: dict[str, Any]) -> None:
    """The netrc secret of a build went with the build worker (T248)."""
    assert set(cli_model.get("secrets") or {}) == {RUNTIME_NETRC_SECRET}


@pytest.mark.parametrize("path", SHIPPED_COMPOSE_FILES, ids=["operator", "development", "testcontainers"])
def test_no_compose_file_names_the_build_worker_its_pool_or_its_settings(path: Path) -> None:
    """T246: no `sync-build-worker`, no build pool and no build setting in any Compose file."""
    text = path.read_text(encoding="utf-8")

    assert [name for name in BUILD_WORKER_TEXTS if name in text] == []


@pytest.mark.parametrize("which", ["operator", "development"])
def test_the_runtime_netrc_secret_is_mounted_on_the_sync_worker_and_the_sync_api_only(
    cli_model: dict[str, Any], development_model: dict[str, Any], which: str
) -> None:
    """T239a: the optional netrc file of the package indexes is a secret of these two services (FR-068)."""
    resolved = cli_model if which == "operator" else development_model

    assert _secret_users(resolved)[RUNTIME_NETRC_SECRET] == set(ADAPTER_INSTALL_SERVICES)
    for name in ADAPTER_INSTALL_SERVICES:
        environment = service(resolved, name).get("environment") or {}
        assert environment.get("INFRAHUB_SYNC_RUNTIME_NETRC_FILE") == RUNTIME_NETRC_TARGET, name


@pytest.mark.parametrize("which", ["operator", "development"])
@pytest.mark.parametrize("name", ADAPTER_INSTALL_SERVICES)
def test_the_sync_worker_and_the_sync_api_have_the_package_index_settings_and_the_proxy(
    cli_model: dict[str, Any], development_model: dict[str, Any], which: str, name: str
) -> None:
    """T239a: both services read the indexes, the netrc file and the proxy from their environment (FR-068, FR-073a)."""
    resolved = cli_model if which == "operator" else development_model
    environment = service(resolved, name).get("environment") or {}

    missing = [setting for setting in (*RUNTIME_INDEX_SETTINGS, *PROXY_SETTINGS) if setting not in environment]
    assert missing == [], f"{name} is not given {missing}"


# The hosts that `sync-api` and `sync-worker` reach inside the Compose network, and loopback. Compose
# appends them to the operator's own NO_PROXY, so a host proxy never carries a call between containers.
INTERNAL_NO_PROXY = "sync-api,prefect-server,object-store,postgres,localhost,127.0.0.1"


@pytest.mark.parametrize("path", SHIPPED_COMPOSE_FILES, ids=["operator", "development", "testcontainers"])
@pytest.mark.parametrize(
    ("operator_values", "expected"),
    [
        ({"NO_PROXY": "", "no_proxy": ""}, {"NO_PROXY": INTERNAL_NO_PROXY, "no_proxy": INTERNAL_NO_PROXY}),
        (
            {"NO_PROXY": "corp.example", "no_proxy": ""},
            {"NO_PROXY": f"corp.example,{INTERNAL_NO_PROXY}", "no_proxy": f"corp.example,{INTERNAL_NO_PROXY}"},
        ),
        (
            {"NO_PROXY": "corp.example", "no_proxy": "lower.example"},
            {"NO_PROXY": f"corp.example,{INTERNAL_NO_PROXY}", "no_proxy": f"lower.example,{INTERNAL_NO_PROXY}"},
        ),
    ],
    ids=["empty", "upper-case", "both-forms"],
)
def test_no_proxy_keeps_the_operator_entries_and_adds_the_internal_services(
    compose_version: str,
    path: Path,
    operator_values: dict[str, str],
    expected: dict[str, str],
) -> None:
    """The internal service names follow the operator's own entries, with no empty entry."""
    del compose_version
    # The development file puts its Sync services under the `sync` profile; the other files ignore it.
    result = compose(
        ["--profile", "sync", "config", "--format", "json"],
        environment={**CONTRACT_ENVIRONMENT, **operator_values},
        files=(path,),
    )
    assert result.returncode == 0, result.stderr
    resolved = json.loads(result.stdout)

    for name in ADAPTER_INSTALL_SERVICES:
        environment = service(resolved, name).get("environment") or {}
        assert {setting: environment.get(setting) for setting in expected} == expected, name


def test_the_runtime_index_settings_are_read_from_their_own_variables() -> None:
    """T239: the runtime index is a setting of its own, no longer mapped onto the build settings."""
    for path in (COMPOSE_FILE, DEVELOPMENT_COMPOSE / "docker-compose.yml"):
        text = path.read_text(encoding="utf-8")
        assert 'INFRAHUB_SYNC_RUNTIME_INDEX_URL: "${INFRAHUB_SYNC_BUILD_INDEX_URL' not in text, path
        assert "${INFRAHUB_SYNC_RUNTIME_INDEX_URL:-}" in text, path
        assert "${INFRAHUB_SYNC_RUNTIME_NETRC_SECRET_FILE:-/dev/null}" in text, path


# ---------------------------------------------------------------------------
# Defaulted credentials
# ---------------------------------------------------------------------------


def credential_references(name: str) -> list[str]:
    """Return the modifier of every `${NAME...}` interpolation of one variable in the file.

    `$${NAME}` is an escaped, literal `$` for the shell inside the bootstrap
    script, read at run time from the container: not an interpolation.
    """
    pattern = r"(?<!\$)\$\{" + name + r"(?![A-Z0-9_])([^}]*)\}"
    return re.findall(pattern, COMPOSE_FILE.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("name", "default"), sorted(DEFAULTED_CREDENTIALS.items()))
def test_every_reference_to_an_internal_credential_carries_the_same_default(name: str, default: str) -> None:
    """Read from the text: one default per credential, so both ends of a connection agree.

    A server and its client given different defaults would start and then fail to
    authenticate, so every reference to one credential carries the same value.
    """
    references = credential_references(name)

    assert references, f"the file never references {name}"
    assert set(references) == {f":-{default}"}, f"{name} is referenced with {sorted(set(references))}"


@pytest.mark.parametrize(("name", "default"), sorted(ACCOUNT_CREDENTIALS.items()))
def test_every_reference_to_an_account_credential_carries_the_same_public_default(name: str, default: str) -> None:
    """Read from the text: one default per credential, so the API and the worker agree on it.

    The value is fixed and public, which is why the documentation tells an operator to replace it.
    """
    references = credential_references(name)

    assert references, f"the file never references {name}"
    assert set(references) == {f":-{default}"}, f"{name} is referenced with {sorted(set(references))}"


def test_with_no_setting_the_file_resolves_to_values_the_sync_services_accept(compose_version: str) -> None:
    """A trial starts with no `.env`: Compose resolves the file, and each service's checks pass.

    The values are read from the resolved model, so a default that Compose renders differently
    from the text, or that a setting check refuses, fails here before any container starts.
    """
    del compose_version
    settings = pytest.importorskip("infrahub_sync.service.settings", reason="needs the `service` extra")
    result = compose(["--profile", "cli", "config", "--format", "json"], environment={})
    assert result.returncode == 0, "docker compose config refused the file with no setting"
    resolved = json.loads(result.unredacted_stdout())
    api = service(resolved, "sync-api")["environment"]
    worker = service(resolved, "sync-worker")["environment"]
    cli = service(resolved, CLI_SERVICE)["environment"]

    admin = settings.admin_account_settings(api)
    stored = settings.credential_settings(api)
    worker_settings = settings.worker_settings(worker)

    expected_password = ACCOUNT_CREDENTIALS["INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD"]
    expected_token = ACCOUNT_CREDENTIALS["INFRAHUB_SYNC_WORKER_TOKEN"]
    assert admin.password == expected_password, "the admin password is not the default of the file"
    assert admin.token == ACCOUNT_CREDENTIALS["INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN"], "the admin token is not the default"
    assert cli[CLIENT_CREDENTIAL] == admin.token, "the cli service does not present the default admin token"
    assert len(stored.encryption_key) == settings.ENCRYPTION_KEY_BYTES
    same_token = worker_settings.token == stored.worker_token == expected_token
    assert same_token, "the worker token is not the default of the file on both services"


# ---------------------------------------------------------------------------
# Publication
# ---------------------------------------------------------------------------


def test_only_the_api_publishes_a_host_port(model: dict[str, Any]) -> None:
    """One host port: Prefect, PostgreSQL, the object store, the worker, and every job stay private.

    The Prefect port opens only through the documented override snippet, which
    this default resolve does not include.
    """
    publishers = {name for name, definition in services(model).items() if published(definition)}

    assert publishers == {"sync-api"}, f"host ports are published by {sorted(publishers)}"


def test_every_published_address_is_loopback(model: dict[str, Any]) -> None:
    """The supported topology is one host; external exposure is a separate decision.

    Asserting over every publication rather than the two known ones is what makes
    a third surface added later fail here instead of reaching the network.
    """
    addresses = {
        (name, entry.get("host_ip")) for name, definition in services(model).items() for entry in published(definition)
    }
    external = sorted(name for name, host_ip in addresses if host_ip != "127.0.0.1")

    assert external == [], f"{external} publish to an address other than loopback"


def test_the_api_publishes_on_host_port_8001_by_default(model: dict[str, Any]) -> None:
    """Host port 8000 is Infrahub's, so the Sync API takes 8001 and both run on one machine.

    Inside the container the API still listens on 8000; only the host side moves.
    """
    ports = [(str(entry.get("published")), entry.get("target")) for entry in published(service(model, "sync-api"))]

    assert ports == [("8001", 8000)]


def test_prefect_telemetry_is_off(model: dict[str, Any]) -> None:
    """An optional call home is not something a deployment should have to discover."""
    assert service(model, "prefect-server")["environment"]["PREFECT_SERVER_ANALYTICS_ENABLED"] == "false"


# ---------------------------------------------------------------------------
# The Prefect API credential
# ---------------------------------------------------------------------------


def test_the_prefect_server_requires_the_generated_credential(
    compose_version: str, contract_environment: dict[str, str]
) -> None:
    """A caller that can create a deployment in the pool decides what the worker runs.

    So the server is never started without authentication: the credential is the
    operator's generated setting, and nothing else can stand in for it. Read from
    raw output and compared privately, because the credential is redacted by name.
    """
    del compose_version
    environment = service(resolve_privately(contract_environment), "prefect-server")["environment"]

    requires_it = environment.get(PREFECT_SERVER_CREDENTIAL) == contract_environment[PREFECT_CREDENTIAL_SETTING]
    assert requires_it, f"prefect-server does not require {PREFECT_CREDENTIAL_SETTING}"


def test_every_prefect_client_presents_that_credential_and_nothing_else_holds_it(
    compose_version: str, contract_environment: dict[str, str]
) -> None:
    """The three Sync processes that call Prefect carry it; the CLI and the jobs do not."""
    del compose_version
    resolved = resolve_privately(contract_environment)
    holders = {
        name
        for name, definition in services(resolved).items()
        if PREFECT_CLIENT_CREDENTIAL in (definition.get("environment") or {})
    }

    assert holders == PREFECT_CREDENTIAL_RECEIVERS, f"{PREFECT_CLIENT_CREDENTIAL} is given to {sorted(holders)}"
    for name in sorted(holders):
        presented = service(resolved, name)["environment"][PREFECT_CLIENT_CREDENTIAL]
        same = presented == contract_environment[PREFECT_CREDENTIAL_SETTING]
        assert same, f"{name} presents another credential"


def test_the_cli_service_is_not_given_the_prefect_credential(cli_model: dict[str, Any]) -> None:
    """The operator's client reaches the Sync API alone, so it has no Prefect access to hold."""
    environment = service(cli_model, CLI_SERVICE).get("environment") or {}

    assert PREFECT_CLIENT_CREDENTIAL not in environment


@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_an_unset_or_empty_prefect_credential_resolves_to_its_default(
    compose_version: str, contract_environment: dict[str, str], value: str | None
) -> None:
    """An empty credential would start an unauthenticated server, so `:-` replaces it too.

    The server and every client then hold the same non-empty default. Read from raw
    output and compared privately, because the credential is redacted by name.
    """
    del compose_version
    environment = {key: item for key, item in contract_environment.items() if key != PREFECT_CREDENTIAL_SETTING}
    if value is not None:
        environment[PREFECT_CREDENTIAL_SETTING] = value
    resolved = resolve_privately(environment)
    default = DEFAULTED_CREDENTIALS[PREFECT_CREDENTIAL_SETTING]

    assert default, f"{PREFECT_CREDENTIAL_SETTING} has an empty default"
    server_has_it = service(resolved, PREFECT_SERVER)["environment"][PREFECT_SERVER_CREDENTIAL] == default
    assert server_has_it, f"prefect-server does not fall back to the default {PREFECT_CREDENTIAL_SETTING}"
    for name in sorted(PREFECT_CREDENTIAL_RECEIVERS):
        same = service(resolved, name)["environment"][PREFECT_CLIENT_CREDENTIAL] == default
        assert same, f"{name} does not present the default {PREFECT_CREDENTIAL_SETTING}"


# ---------------------------------------------------------------------------
# The Prefect server runs from the Sync image
# ---------------------------------------------------------------------------


def sync_image_services(resolved: Mapping[str, Any]) -> set[str]:
    """The services that run the image `sync-api` runs."""
    reference = service(resolved, "sync-api")["image"]
    return {name for name, definition in services(resolved).items() if definition.get("image") == reference}


def test_the_prefect_server_runs_the_image_the_sync_services_run(model: dict[str, Any]) -> None:
    """One image reference, so the server and its clients always run the same Prefect version."""
    images = {name: service(model, name)["image"] for name in (PREFECT_SERVER, "sync-api", "sync-worker")}

    assert len(set(images.values())) == 1, f"the Prefect server and the Sync services run different images: {images}"


def test_nothing_outside_the_sync_image_reaches_the_prefect_api(
    cli_model: dict[str, Any], contract_environment: dict[str, str]
) -> None:
    """Only processes of the Sync image hold the Prefect API address or its credential.

    Two equalities over every service: by setting name, the opt-in CLI included,
    and by the credential's value, read from raw output and compared privately
    because the credential is redacted by name.
    """
    outside = set(services(cli_model)) - sync_image_services(cli_model)
    by_name = sorted(
        f"{name}: {setting}"
        for name in outside
        for setting in PREFECT_API_SETTINGS
        if setting in (service(cli_model, name).get("environment") or {})
    )
    resolved = resolve_privately(contract_environment)
    credential = contract_environment[PREFECT_CREDENTIAL_SETTING]
    by_value = sorted(
        name
        for name in set(services(resolved)) - sync_image_services(resolved)
        if any(credential in str(value) for value in (service(resolved, name).get("environment") or {}).values())
    )

    assert by_name == [], f"services outside the Sync image hold Prefect API settings: {by_name}"
    assert by_value == [], f"services outside the Sync image hold the Prefect API credential: {by_value}"


def test_the_prefect_server_starts_the_sync_configuration_factory(model: dict[str, Any]) -> None:
    """uvicorn serves the server application the Sync package builds, not the `prefect` CLI."""
    assert service(model, PREFECT_SERVER)["command"] == PREFECT_SERVER_COMMAND


def test_the_prefect_server_health_check_calls_the_api_with_httpx(model: dict[str, Any]) -> None:
    """The check uses the image's own Python and `httpx`, on the loopback address."""
    test = service(model, PREFECT_SERVER)["healthcheck"]["test"]

    assert test[:3] == ["CMD", "python", "-c"], test
    assert len(test) == 4, test
    assert "import httpx" in test[3], test
    assert PREFECT_HEALTH_URL in test[3], test


def test_the_prefect_database_password_reaches_only_the_server_and_the_role_bootstrap(
    cli_model: dict[str, Any], contract_environment: dict[str, str]
) -> None:
    """The server connects with it and `db-bootstrap` creates the role with it; nothing else holds it.

    An equality over every service, by setting name and by value, read from raw
    output and compared privately because the password is redacted by name. The
    CLI reaches the Sync API alone, so it holds no Prefect setting at all.
    """
    resolved = resolve_privately(contract_environment)
    password = contract_environment[PREFECT_DATABASE_CREDENTIAL]
    holders = {
        name
        for name, definition in services(resolved).items()
        if PREFECT_DATABASE_CREDENTIAL in (environment := definition.get("environment") or {})
        or PREFECT_DATABASE_URL in environment
        or any(password in str(value) for value in environment.values())
    }
    cli_settings = sorted(
        setting
        for setting in service(cli_model, CLI_SERVICE).get("environment") or {}
        if setting.startswith(("PREFECT_", "INFRAHUB_SYNC_PREFECT_"))
    )

    assert holders == PREFECT_DATABASE_PASSWORD_RECEIVERS, f"the Prefect database password reaches {sorted(holders)}"
    assert cli_settings == [], f"the CLI service holds Prefect settings: {cli_settings}"


def test_the_prefect_ui_is_off_by_default(model: dict[str, Any]) -> None:
    """The UI turns on only through the documented override snippet."""
    assert service(model, PREFECT_SERVER)["environment"].get("PREFECT_UI_ENABLED") == "false"


def test_the_prefect_ui_api_address_is_loopback(model: dict[str, Any]) -> None:
    """Set even with the UI off, so the override snippet only has to turn the UI on."""
    address = service(model, PREFECT_SERVER)["environment"].get("PREFECT_SERVER_UI_API_URL")

    assert address, "prefect-server does not set PREFECT_SERVER_UI_API_URL"
    assert urlsplit(address).hostname == "127.0.0.1", f"the Prefect UI calls the API on {address}"


def test_the_prefect_ui_api_address_stays_loopback_with_another_bind_address(
    contract_environment: dict[str, str],
) -> None:
    """The snippet publishes the Prefect port on 127.0.0.1 only, so the UI must call the API there."""
    environment = {**contract_environment, "INFRAHUB_SYNC_BIND_ADDRESS": "0.0.0.0"}  # noqa: S104
    address = service(resolve(environment), PREFECT_SERVER)["environment"]["PREFECT_SERVER_UI_API_URL"]

    assert urlsplit(address).hostname == "127.0.0.1", f"the Prefect UI calls the API on {address}"


def test_the_prefect_ui_snippet_turns_the_ui_on_and_publishes_it_on_loopback_only(
    contract_environment: dict[str, str],
) -> None:
    """The documented override snippet opens the UI on one loopback port, and changes nothing else.

    The UI files go to the Sync scratch tmpfs, because the server's root
    filesystem is read-only. The comparison with the default resolve proves the
    snippet adds no other service publication.
    """
    overridden = resolve(contract_environment, files=(COMPOSE_FILE, PREFECT_UI_SNIPPET))
    definition = service(overridden, PREFECT_SERVER)
    environment = definition["environment"]
    ports = published(definition)

    assert environment.get("PREFECT_UI_ENABLED") == "true"
    static = environment.get("PREFECT_UI_STATIC_DIRECTORY", "")
    assert static.startswith(f"{SYNC_SCRATCH_ROOT}/"), f"the Prefect UI files go to {static!r}"
    assert len(ports) == 1, f"prefect-server publishes {ports}"
    assert ports[0].get("host_ip") == "127.0.0.1", f"prefect-server publishes on {ports[0].get('host_ip')}"
    assert str(ports[0].get("target")) == "4200"
    assert str(ports[0].get("published")) == "4200"
    others = {name for name, entry in services(overridden).items() if published(entry)} - {PREFECT_SERVER}
    assert others == {"sync-api"}, f"with the snippet, host ports are also published by {sorted(others)}"


def test_the_prefect_ui_snippet_publishes_the_configured_port(contract_environment: dict[str, str]) -> None:
    """`INFRAHUB_SYNC_PREFECT_PORT` takes effect through the snippet, as the release notes say."""
    environment = {**contract_environment, "INFRAHUB_SYNC_PREFECT_PORT": "4299"}
    overridden = resolve(environment, files=(COMPOSE_FILE, PREFECT_UI_SNIPPET))
    ports = published(service(overridden, PREFECT_SERVER))

    assert [str(entry.get("published")) for entry in ports] == ["4299"]
    address = service(overridden, PREFECT_SERVER)["environment"]["PREFECT_SERVER_UI_API_URL"]
    assert urlsplit(address).port == 4299, f"the Prefect UI calls the API on {address}"


def test_the_prefect_server_runs_read_only_over_the_sync_scratch(model: dict[str, Any]) -> None:
    """The same tmpfs roots as every Sync-image service, and nothing else writable."""
    definition = service(model, PREFECT_SERVER)
    expected = [f"{root}:{SCRATCH_OPTIONS}" for root in SYNC_SCRATCH_ROOTS]

    assert definition.get("read_only") is True, "prefect-server does not run on a read-only root filesystem"
    assert definition.get("tmpfs") == expected, f"prefect-server declares scratch {definition.get('tmpfs')}"


def test_the_root_file_names_three_images(cli_model: dict[str, Any]) -> None:
    """PostgreSQL, Silo and Sync: a deployment pulls three images, the opt-in CLI included."""
    images = image_references(cli_model)

    assert len(images) == ROOT_IMAGE_COUNT, f"the root file names {len(images)} images: {images}"


# ---------------------------------------------------------------------------
# Immutable image identity
# ---------------------------------------------------------------------------


def test_object_store_uses_the_pinned_silo_release_and_migrates_existing_data(model: dict[str, Any]) -> None:
    """Ownership repair completes before the server starts without root privileges."""
    init = service(model, "object-store-init")
    object_store = service(model, "object-store")

    assert init["image"] == SILO_IMAGE
    assert init["user"] == "0"
    assert init["entrypoint"] == ["/bin/sh", "-ec"]
    assert 'if [ "$$(stat -c %u:%g /data)" != "65532:65532" ]; then' in init["command"][0]
    assert "chown -R 65532:65532 /data" in init["command"][0]
    assert init["restart"] == "no"
    assert init["network_mode"] == "none"
    assert init["read_only"] is True
    assert init["cap_drop"] == ["ALL"]
    assert init["cap_add"] == ["CHOWN"]
    assert {mount["source"] for mount in init["volumes"]} == {"object-store-data"}
    assert object_store["image"] == SILO_IMAGE
    assert object_store["user"] == "65532:65532"
    assert object_store["command"] == ["server", "/data"]
    assert object_store["depends_on"]["object-store-init"]["condition"] == "service_completed_successfully"


def test_every_image_other_than_sync_is_named_by_digest(cli_model: dict[str, Any]) -> None:
    """A tag can be re-pointed; a digest names one artifact for good.

    One assertion over every service, so a service added later is covered by
    having been added rather than by somebody remembering to extend a list. The
    Sync image is the one deliberate exception: it is selected by release tag,
    and every service that runs it, `prefect-server` included, is exempt.
    """
    mutable = sorted(
        f"{name}: {definition['image']}"
        for name, definition in services(cli_model).items()
        if name not in SYNC_IMAGE_SERVICES and not IMMUTABLE_REFERENCE.fullmatch(str(definition["image"]))
    )

    assert mutable == [], f"these services are not pinned to a digest: {mutable}"


def sync_image_lines() -> dict[str, str]:
    """The raw `image:` line of each Sync service, read from the file's text."""
    found: dict[str, str] = {}
    current = ""
    for line in COMPOSE_FILE.read_text(encoding="utf-8").splitlines():
        heading = re.fullmatch(r"  ([a-z][a-z0-9-]*):\s*", line)
        if heading:
            current = heading.group(1)
        elif current in SYNC_IMAGE_SERVICES and line.lstrip().startswith("image:"):
            found[current] = line
    return found


def pinned_versions() -> dict[str, str]:
    """The default `VERSION` each Sync service's image line names, for lines of the right form."""
    return {
        name: match.group("version")
        for name, line in sync_image_lines().items()
        if (match := SYNC_IMAGE_FORM.match(line))
    }


def test_every_sync_service_names_the_registry_image_and_the_release_version() -> None:
    """`${INFRAHUB_SYNC_DOCKER_IMAGE:-registry.opsmill.io/opsmill/infrahub-sync}:${VERSION:-X}`, verbatim.

    Read from the text, because the model only shows what the defaults resolved
    to. Every Sync-image service carries the same reference, so one `VERSION`
    moves all five together.
    """
    lines = sync_image_lines()
    versions = pinned_versions()

    assert set(lines) == set(SYNC_IMAGE_SERVICES), f"Sync services with an image line: {sorted(lines)}"
    assert set(versions) == set(SYNC_IMAGE_SERVICES), (
        f"services off the reference form: {sorted(set(lines) - set(versions))}"
    )
    assert len(set(versions.values())) == 1, f"the Sync services name different versions: {versions}"


def test_the_sync_image_defaults_to_the_registry_at_the_pinned_version(cli_model: dict[str, Any]) -> None:
    """With nothing set, every Sync service resolves to one registry image."""
    (pinned,) = set(pinned_versions().values())
    expected = f"{DEFAULT_IMAGE_REPOSITORY}:{pinned}"

    resolved = {name: service(cli_model, name)["image"] for name in SYNC_IMAGE_SERVICES}

    assert set(resolved.values()) == {expected}, resolved


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        pytest.param({IMAGE_VERSION_ENV: "9.9.9"}, f"{DEFAULT_IMAGE_REPOSITORY}:9.9.9", id="version"),
        pytest.param(
            {IMAGE_REPOSITORY_ENV: "infrahub-sync", IMAGE_VERSION_ENV: "compose-test"},
            "infrahub-sync:compose-test",
            id="repository-and-version",
        ),
    ],
)
def test_the_operator_selects_another_sync_image_with_two_settings(
    compose_version: str, contract_environment: dict[str, str], overrides: dict[str, str], expected: str
) -> None:
    """`VERSION` and `INFRAHUB_SYNC_DOCKER_IMAGE` move every Sync service, and nothing else."""
    del compose_version
    result = compose(
        ["--profile", "cli", "config", "--format", "json"], environment={**contract_environment, **overrides}
    )
    assert result.returncode == 0, result.stderr
    resolved = services(json.loads(result.stdout))

    assert {resolved[name]["image"] for name in SYNC_IMAGE_SERVICES} == {expected}
    assert all(
        IMMUTABLE_REFERENCE.fullmatch(str(definition["image"]))
        for name, definition in resolved.items()
        if name not in SYNC_IMAGE_SERVICES
    )


def test_destination_default_images_are_tagged_indexes(compose_version: str) -> None:
    """Compose's resolved defaults must retain readable tags and immutable digests."""
    del compose_version
    result = compose(
        [*INFRAHUB_PROFILE, "config", "--format", "json"], files=(DESTINATION_COMPOSE,), inherit_environment=False
    )
    assert result.returncode == 0, result.stderr
    configured = json.loads(result.stdout)
    mutable = sorted(
        f"{name}: {definition['image']}"
        for name, definition in services(configured).items()
        if not TAGGED_INDEX_REFERENCE.fullmatch(str(definition["image"]))
    )
    assert mutable == [], f"destination images lack tag and digest: {mutable}"


def test_tagged_index_reference_requires_a_tag_after_the_last_slash() -> None:
    """A registry port cannot masquerade as an image tag."""
    digest = "sha256:" + "a" * 64
    assert TAGGED_INDEX_REFERENCE.fullmatch(f"registry:5000/image:tag@{digest}")
    assert not TAGGED_INDEX_REFERENCE.fullmatch(f"registry:5000/image@{digest}")


def test_image_overrides_keep_their_matching_digests(compose_version: str) -> None:
    """A custom Infrahub tag can be paired with its own index digest."""
    del compose_version
    infrahub_digest = "@sha256:" + "a" * 64
    result = compose(
        [*INFRAHUB_PROFILE, "config", "--format", "json"],
        files=(DESTINATION_COMPOSE,),
        inherit_environment=False,
        environment={
            "MESSAGE_QUEUE_DOCKER_IMAGE": "example.invalid/rabbitmq:custom",
            "INFRAHUB_DOCKER_IMAGE": "example.invalid/infrahub",
            "VERSION": "custom",
            "INFRAHUB_DOCKER_IMAGE_DIGEST": infrahub_digest,
        },
    )
    assert result.returncode == 0, result.stderr
    configured = services(json.loads(result.stdout))
    assert configured["message-queue"]["image"] == "example.invalid/rabbitmq:custom"
    for name in ("task-manager", "infrahub-server", "task-worker"):
        assert configured[name]["image"] == f"example.invalid/infrahub:custom{infrahub_digest}"


def test_local_image_override_can_drop_the_digest(compose_version: str) -> None:
    """An empty digest keeps the preexisting local image override usable."""
    del compose_version
    result = compose(
        [*INFRAHUB_PROFILE, "config", "--format", "json"],
        files=(DESTINATION_COMPOSE,),
        inherit_environment=False,
        environment={
            "INFRAHUB_DOCKER_IMAGE": "local-infrahub",
            "VERSION": "custom",
            "INFRAHUB_DOCKER_IMAGE_DIGEST": "",
        },
    )
    assert result.returncode == 0, result.stderr
    configured = services(json.loads(result.stdout))
    for name in ("task-manager", "infrahub-server", "task-worker"):
        assert configured[name]["image"] == "local-infrahub:custom"


@pytest.mark.parametrize("digest_override", [{}, {"INFRAHUB_DOCKER_IMAGE_DIGEST": ""}])
def test_direct_compose_local_image_override_drops_the_digest(
    compose_version: str, digest_override: dict[str, str]
) -> None:
    """An image-name override cannot retain the shipped digest without an env file."""
    del compose_version
    result = compose(
        [*INFRAHUB_PROFILE, "config", "--format", "json"],
        files=(DESTINATION_COMPOSE,),
        inherit_environment=False,
        environment={"INFRAHUB_DOCKER_IMAGE": "local-infrahub", **digest_override},
    )
    assert result.returncode == 0, result.stderr
    configured = services(json.loads(result.stdout))
    for name in ("task-manager", "infrahub-server", "task-worker"):
        assert configured[name]["image"] == "local-infrahub:1.12.5"


def test_direct_compose_digest_override_replaces_the_shipped_digest(compose_version: str) -> None:
    """A digest-only override must resolve to one valid image reference."""
    del compose_version
    digest = "@sha256:" + "a" * 64
    result = compose(
        [*INFRAHUB_PROFILE, "config", "--format", "json"],
        files=(DESTINATION_COMPOSE,),
        inherit_environment=False,
        environment={"INFRAHUB_DOCKER_IMAGE_DIGEST": digest},
    )
    assert result.returncode == 0, result.stderr
    configured = services(json.loads(result.stdout))
    expected = f"registry.opsmill.io/opsmill/infrahub:1.12.5{digest}"
    for name in ("task-manager", "infrahub-server", "task-worker"):
        assert configured[name]["image"] == expected
        assert TAGGED_INDEX_REFERENCE.fullmatch(configured[name]["image"])


def test_standalone_version_override_drops_the_shipped_digest(compose_version: str) -> None:
    """Direct Compose use must not pair a new tag with the shipped digest."""
    del compose_version
    result = compose(
        [*INFRAHUB_PROFILE, "config", "--format", "json"],
        files=(DESTINATION_COMPOSE,),
        inherit_environment=False,
        environment={"VERSION": "custom"},
    )
    assert result.returncode == 0, result.stderr
    configured = services(json.loads(result.stdout))
    for name in ("task-manager", "infrahub-server", "task-worker"):
        assert configured[name]["image"] == "registry.opsmill.io/opsmill/infrahub:custom"


# ---------------------------------------------------------------------------
# No filesystem input at all
# ---------------------------------------------------------------------------


def test_no_sync_service_takes_a_filesystem_input(model: dict[str, Any]) -> None:
    """A start needs no configuration file, so no service is given one.

    An equality over every Sync service, not the absence of one known mount: a
    configuration handed back to any of them would restore a startup that decides
    what the deployment runs before the operator has registered anything.
    """
    readers = {
        name: mounts
        for name, definition in services(model).items()
        if name.startswith("sync-") and (mounts := _state_mounts(name, definition))
    }

    assert readers == {}, f"Sync services taking a filesystem input: {sorted(readers)}"


def test_the_file_interpolates_no_declared_configuration_setting(model: dict[str, Any]) -> None:
    """The setting is gone from the shipped startup, not merely unused by it."""
    interpolated = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", COMPOSE_FILE.read_text(encoding="utf-8")))
    resolved = {name for definition in services(model).values() for name in (definition.get("environment") or {})}

    assert "INFRAHUB_SYNC_BOOTSTRAP_CONFIGURATION" not in interpolated
    assert "INFRAHUB_SYNC_BOOTSTRAP_CONFIGURATION" not in resolved


# ---------------------------------------------------------------------------
# Stored credentials (spec 027, contracts/environment.md, FR-024)
# ---------------------------------------------------------------------------


def holders_of(resolved: Mapping[str, Any], setting: str) -> set[str]:
    """Return the services whose environment names `setting`."""
    return {name for name, definition in services(resolved).items() if setting in (definition.get("environment") or {})}


def test_only_the_api_is_given_the_encryption_key(cli_model: dict[str, Any]) -> None:
    """A worker that held the key could decrypt every stored credential, not only those of its run."""
    holders = holders_of(cli_model, ENCRYPTION_KEY)

    assert holders == ENCRYPTION_KEY_RECEIVERS, f"{ENCRYPTION_KEY} is given to {sorted(holders)}"


def test_only_the_api_and_the_worker_are_given_the_worker_token(cli_model: dict[str, Any]) -> None:
    """The API applies the token of the `worker` account; the worker sends it. No job and no client holds it."""
    holders = holders_of(cli_model, WORKER_TOKEN)

    assert holders == WORKER_TOKEN_RECEIVERS, f"{WORKER_TOKEN} is given to {sorted(holders)}"


def test_the_api_and_the_worker_are_given_the_same_worker_token(
    compose_version: str, contract_environment: dict[str, str]
) -> None:
    """Read from raw output and compared privately: a failure names the setting, never the value."""
    del compose_version
    resolved = resolve_privately(contract_environment)

    given = {name: service(resolved, name)["environment"][WORKER_TOKEN] for name in sorted(WORKER_TOKEN_RECEIVERS)}

    same = all(value == contract_environment[WORKER_TOKEN] for value in given.values())
    assert same, f"{WORKER_TOKEN} does not reach both services with the value of the operator"


def test_the_worker_reaches_the_sync_api_by_its_service_name(model: dict[str, Any]) -> None:
    """The worker reads the values of stored credentials from the API of its own deployment."""
    environment = services(model)["sync-worker"]["environment"]

    assert environment[WORKER_API_URL] == WORKER_API_ADDRESS


def test_no_service_is_given_a_credential_variable(cli_model: dict[str, Any]) -> None:
    """Every `INFRAHUB_SYNC_CREDENTIAL_*` variable is removed, on every service."""
    held = sorted(
        f"{name}: {setting}"
        for name, definition in services(cli_model).items()
        for setting in (definition.get("environment") or {})
        if setting.startswith(REMOVED_CREDENTIAL_PREFIX)
    )

    assert held == []


@pytest.mark.parametrize(
    "path", [COMPOSE_FILE, DEVELOPMENT_COMPOSE / "docker-compose.yml"], ids=["operator", "development"]
)
def test_the_file_names_no_credential_variable(path: Path) -> None:
    """Read from the text: no comment and no setting keeps a name with the removed prefix."""
    lines = [
        number
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if REMOVED_CREDENTIAL_PREFIX in line
    ]

    assert lines == [], f"{path.name} names {REMOVED_CREDENTIAL_PREFIX}* on lines {lines}"


@pytest.mark.parametrize(
    "path", [COMPOSE_FILE, DEVELOPMENT_COMPOSE / "docker-compose.yml"], ids=["operator", "development"]
)
@pytest.mark.parametrize("variable", ["INFRAHUB_SYNC_SOURCE_BUILDS", "INFRAHUB_SYNC_PREBUILT_INSTALLS"])
def test_the_file_sets_no_setting_of_a_prebuilt_or_uploaded_install(path: Path, variable: str) -> None:
    """T217: the install of a prebuilt file and prebuilt-only mode are removed (FR-063, FR-068a removed)."""
    lines = [
        number for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1) if variable in line
    ]

    assert lines == [], f"{path.name} names {variable} on lines {lines}"


def test_the_api_accepts_the_stored_credential_settings_it_is_given(
    compose_version: str, contract_environment: dict[str, str]
) -> None:
    """The resolved `sync-api` environment passes the start-up check of the key and the worker token.

    The check refuses a key that is not 32 bytes of base64 and a worker token equal to the
    token of `admin`. Its refusal names the variable and holds no value.
    """
    del compose_version
    settings = pytest.importorskip("infrahub_sync.service.settings", reason="needs the `service` extra")
    resolved = resolve_privately({**contract_environment, ADMIN_TOKEN: "contract-admin-account-token"})

    accepted = settings.credential_settings(service(resolved, "sync-api")["environment"])

    assert len(accepted.encryption_key) == settings.ENCRYPTION_KEY_BYTES


def test_the_worker_accepts_the_stored_credential_settings_it_is_given(
    compose_version: str, contract_environment: dict[str, str]
) -> None:
    """The resolved `sync-worker` environment passes the worker's own check of the address and the token."""
    del compose_version
    settings = pytest.importorskip("infrahub_sync.service.settings", reason="needs the `service` extra")
    resolved = resolve_privately(contract_environment)

    accepted = settings.worker_settings(service(resolved, "sync-worker")["environment"])

    assert accepted.api_url == WORKER_API_ADDRESS


# ---------------------------------------------------------------------------
# The Sync API sets up its own deployment (spec 041)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", SHIPPED_COMPOSE_FILES, ids=["operator", "development", "testcontainers"])
def test_no_compose_file_names_the_removed_setup_service(path: Path) -> None:
    """Spec 041, FR-001: the Sync API runs the setup, so no file defines or names `sync-bootstrap`."""
    assert "sync-bootstrap" not in path.read_text(encoding="utf-8")


def _waits_for(model: Mapping[str, Any], name: str) -> dict[str, tuple[str, bool]]:
    """The condition of each dependency of one service, and whether the dependency has to exist."""
    depends = service(model, name)["depends_on"]
    return {dependency: (entry["condition"], entry["required"]) for dependency, entry in depends.items()}


def test_the_sync_api_waits_for_the_services_that_its_setup_uses(model: dict[str, Any]) -> None:
    """Spec 041, FR-017: the setup needs the databases, the Prefect server, and the bundled store when it runs."""
    assert _waits_for(model, "sync-api") == {
        "db-bootstrap": ("service_completed_successfully", True),
        "object-store": ("service_healthy", False),
        "prefect-server": ("service_healthy", True),
    }


@pytest.mark.parametrize("which", ["operator", "development"])
def test_the_sync_worker_waits_for_a_healthy_sync_api(
    model: dict[str, Any], development_model: dict[str, Any], which: str
) -> None:
    """Spec 041, FR-016: the Sync API is healthy after the setup, which creates the work pool of the worker.

    The worker does not create its own pool, so a worker that starts first would restart until the pool exists.
    """
    resolved = model if which == "operator" else development_model

    assert _waits_for(resolved, "sync-worker") == {"sync-api": ("service_healthy", True)}


@pytest.mark.parametrize("which", ["operator", "development"])
def test_the_health_check_of_the_sync_api_leaves_time_for_the_setup(
    model: dict[str, Any], development_model: dict[str, Any], which: str
) -> None:
    """Spec 041, FR-010: a start period of 20 s and 30 checks of 5 s, so 170 s for a start that runs the setup."""
    resolved = model if which == "operator" else development_model
    check = service(resolved, "sync-api")["healthcheck"]

    assert (check["start_period"], check["interval"], check["retries"]) == ("20s", "5s", 30)


def test_the_host_route_is_test_only_and_reaches_exactly_the_destination_consumer(
    model: dict[str, Any], contract_environment: dict[str, str]
) -> None:
    """The shipped file grants it to nobody; the override grants it to the worker alone.

    Both halves are equalities over every service, so a route added to the
    shipped file fails, and adding a service to the override or dropping one
    from it fails too.
    """

    def routed(resolved: Mapping[str, Any]) -> set[str]:
        return {
            name
            for name, definition in services(resolved).items()
            if HOST_ROUTE in (definition.get("extra_hosts") or [])
        }

    assert routed(model) == set(), f"the shipped file routes {sorted(routed(model))} to the host"
    overridden = resolve(contract_environment, files=(COMPOSE_FILE, FIXTURE_OVERRIDE))
    assert routed(overridden) == ROUTED_SERVICES, f"the override routes {sorted(routed(overridden))}"


# ---------------------------------------------------------------------------
# The containerized CLI
# ---------------------------------------------------------------------------


def test_the_cli_service_exists_only_when_its_profile_is_named(
    model: dict[str, Any], cli_model: dict[str, Any]
) -> None:
    """An ordinary start creates no CLI container; naming the profile is what does."""
    assert CLI_SERVICE not in services(model), "the CLI service is part of an ordinary start"
    assert CLI_SERVICE in services(cli_model), "the CLI profile resolves no CLI service"


def test_the_cli_service_is_given_exactly_the_two_settings_it_needs(cli_model: dict[str, Any]) -> None:
    """It talks to the Sync API, so an equality here is what keeps every other credential out.

    A storage, Prefect, source or destination value added to this service would
    fail here even though the CLI kept working.
    """
    environment = service(cli_model, CLI_SERVICE)["environment"]

    assert set(environment) == {"INFRAHUB_SYNC_API_URL", "INFRAHUB_SYNC_API_TOKEN"}, sorted(environment)
    assert environment["INFRAHUB_SYNC_API_URL"] == "http://sync-api:8000"


def test_the_client_credential_is_held_by_the_cli_service_alone(cli_model: dict[str, Any]) -> None:
    """An equality over every service, so a token added to the worker or a job fails here.

    Closing the CLI service's own environment says what it holds; this says that
    nothing else holds the same credential.
    """
    holders = {
        name
        for name, definition in services(cli_model).items()
        if CLIENT_CREDENTIAL in (definition.get("environment") or {})
    }

    assert holders == CLIENT_CREDENTIAL_RECEIVERS, f"{CLIENT_CREDENTIAL} is given to {sorted(holders)}"


def test_the_cli_service_reaches_no_host_and_keeps_nothing(cli_model: dict[str, Any]) -> None:
    """No published port, no dependency startup, no volume, and no Docker socket."""
    definition = service(cli_model, CLI_SERVICE)

    assert published(definition) == [], f"the CLI service publishes {published(definition)}"
    assert definition.get("depends_on") in (None, {}), f"the CLI service waits for {definition.get('depends_on')}"
    assert definition.get("volumes") in (None, []), f"the CLI service mounts {definition.get('volumes')}"
    assert definition.get("restart") == "no"
    assert "/var/run/docker.sock" not in str(definition)


def test_the_cli_service_runs_the_cli_in_the_image_the_deployment_runs(cli_model: dict[str, Any]) -> None:
    """Same image reference, the CLI as its entrypoint behind Docker's init, and the image's own user."""
    definition = service(cli_model, CLI_SERVICE)
    api = service(cli_model, "sync-api")
    expected = [f"{root}:{SCRATCH_OPTIONS}" for root in SYNC_SCRATCH_ROOTS]

    assert definition["image"] == api["image"]
    assert definition["entrypoint"] == ["infrahub-sync"]
    # The entrypoint replaces the image's tini; Docker's init works with images built before tini.
    assert definition.get("init") is True
    assert definition.get("read_only") is True
    assert definition.get("tmpfs") == expected
    # Nothing overrides the user, so the container runs as the image's non-root one.
    assert "user" not in definition, f"the CLI service overrides the image user with {definition.get('user')}"


# ---------------------------------------------------------------------------
# The team's own S3-compatible store (spec 015, FR-001, FR-002)
# ---------------------------------------------------------------------------

STORE_SERVICES = ("sync-api", "sync-worker")
BUNDLED_STORE_SERVICES = ("object-store-init", "object-store")
LEAVE_OUT_SETTING = "INFRAHUB_SYNC_BUNDLED_OBJECT_STORE"
EXTERNAL_STORE = {
    "INFRAHUB_SYNC_S3_ENDPOINT_URL": "https://s3.example.test",
    "INFRAHUB_SYNC_S3_ADDRESSING_STYLE": "virtual",
    LEAVE_OUT_SETTING: "0",
}


@pytest.mark.parametrize("name", STORE_SERVICES)
def test_the_store_settings_default_to_the_bundled_store(model: dict[str, Any], name: str) -> None:
    environment = services(model)[name]["environment"]

    assert environment["INFRAHUB_SYNC_S3_ENDPOINT_URL"] == "http://object-store:9000"
    assert environment["INFRAHUB_SYNC_S3_ADDRESSING_STYLE"] == "path"


@pytest.mark.parametrize("name", STORE_SERVICES)
def test_the_store_settings_come_from_the_environment(contract_environment: dict[str, str], name: str) -> None:
    environment = services(resolve({**contract_environment, **EXTERNAL_STORE}))[name]["environment"]

    assert environment["INFRAHUB_SYNC_S3_ENDPOINT_URL"] == "https://s3.example.test"
    assert environment["INFRAHUB_SYNC_S3_ADDRESSING_STYLE"] == "virtual"


@pytest.mark.parametrize("name", BUNDLED_STORE_SERVICES)
def test_the_bundled_store_runs_by_default(model: dict[str, Any], name: str) -> None:
    assert services(model)[name].get("scale", 1) == 1


@pytest.mark.parametrize("name", BUNDLED_STORE_SERVICES)
def test_the_bundled_store_can_be_left_out(contract_environment: dict[str, str], name: str) -> None:
    resolved = services(resolve({**contract_environment, **EXTERNAL_STORE}))

    assert resolved[name].get("scale") == 0


def test_the_sync_api_does_not_require_a_left_out_bundled_store(contract_environment: dict[str, str]) -> None:
    """Every Sync service still resolves, and the Sync API waits for the store only when it runs."""
    resolved = services(resolve({**contract_environment, **EXTERNAL_STORE}))
    dependency = resolved["sync-api"]["depends_on"]["object-store"]

    assert dependency["condition"] == "service_healthy"
    assert dependency["required"] is False
    assert set(STORE_SERVICES) <= set(resolved)


REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Image pins of the development stack (spec 015 FR-023, FR-024)
# ---------------------------------------------------------------------------

DEVELOPMENT_FILE = DEVELOPMENT_COMPOSE / "docker-compose.yml"
DEVELOPMENT_SYNC_IMAGE = "infrahub-sync:dev"


def test_every_development_image_other_than_the_checkout_build_is_named_by_digest(compose_version: str) -> None:
    """The development stack builds the Sync image from the checkout; every other image is pinned.

    The root file's own case covers the packaged copy, which is byte-identical to it.
    """
    del compose_version
    result = compose(
        ["--profile", "sync", "--profile", "infrahub", "config", "--format", "json"],
        files=(DEVELOPMENT_FILE,),
        inherit_environment=False,
    )
    assert result.returncode == 0, result.stderr
    mutable = sorted(
        f"{name}: {definition['image']}"
        for name, definition in services(json.loads(result.stdout)).items()
        if definition["image"] != DEVELOPMENT_SYNC_IMAGE and not IMMUTABLE_REFERENCE.fullmatch(str(definition["image"]))
    )

    assert mutable == [], f"these development services are not pinned to a digest: {mutable}"


# ---------------------------------------------------------------------------
# Stored credentials in the development stack (spec 027, contracts/environment.md)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def development_model(compose_version: str) -> dict[str, Any]:
    """The development file resolved with no shell value, so every setting is its fixed development value.

    Read from raw output: the values are public development values of the file itself.
    """
    del compose_version
    result = compose(
        ["--profile", "sync", "config", "--format", "json"], files=(DEVELOPMENT_FILE,), inherit_environment=False
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.unredacted_stdout())


def test_the_development_stack_gives_the_key_to_the_api_alone(development_model: dict[str, Any]) -> None:
    holders = holders_of(development_model, ENCRYPTION_KEY)

    assert holders == ENCRYPTION_KEY_RECEIVERS, f"{ENCRYPTION_KEY} is given to {sorted(holders)}"


def test_the_development_stack_gives_the_worker_token_to_the_api_and_the_worker(
    development_model: dict[str, Any],
) -> None:
    holders = holders_of(development_model, WORKER_TOKEN)

    assert holders == WORKER_TOKEN_RECEIVERS, f"{WORKER_TOKEN} is given to {sorted(holders)}"
    given = {services(development_model)[name]["environment"][WORKER_TOKEN] for name in WORKER_TOKEN_RECEIVERS}
    assert len(given) == 1, f"{WORKER_TOKEN} differs between the API and the worker"


def test_the_development_api_starts_with_a_key_and_a_worker_token_it_accepts(
    development_model: dict[str, Any],
) -> None:
    """A clean checkout stores credentials: `dev.start` no longer meets `credential-key-not-configured`."""
    settings = pytest.importorskip("infrahub_sync.service.settings", reason="needs the `service` extra")

    accepted = settings.credential_settings(services(development_model)["sync-api"]["environment"])

    assert len(accepted.encryption_key) == settings.ENCRYPTION_KEY_BYTES


def test_the_development_worker_reaches_the_sync_api_with_settings_it_accepts(
    development_model: dict[str, Any],
) -> None:
    settings = pytest.importorskip("infrahub_sync.service.settings", reason="needs the `service` extra")

    accepted = settings.worker_settings(services(development_model)["sync-worker"]["environment"])

    assert accepted.api_url == WORKER_API_ADDRESS
