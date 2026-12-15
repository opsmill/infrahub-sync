"""Local, disposable NetBox with two datasets: `seed` and the official NetBox `demo` data.

`invoke netbox.start` starts a disposable local NetBox instance and prints its URL and
development token. `invoke netbox.seed` resets the database, loads a named dataset, and
prints the URL and token banner for both datasets; `seed` also reports its loaded tier:

- `seed` (the default) is the deterministic dataset
  `tests/integration/test_saved_plan_apply_integration.py` requires.
- `demo` is the official NetBox demo data, which the `from-netbox` example check runs
  against. The SQL dump is downloaded at a pinned commit, checked against a pinned SHA-256,
  and restored in place of the whole database. It is never committed.

`invoke netbox.demo-sync_configuration` writes a copy of the shipped `from-netbox` sync configuration that
points at this local NetBox and a local Infrahub. `invoke netbox.destroy` removes the
containers and their volumes.

NetBox publishes its port on the host's loopback address only. A container cannot reach
that address, so the local development stack's worker
(`development/docker-compose.yml`, `invoke dev.start`) joins NetBox's own Compose network
instead and reads NetBox at `WORKER_NETBOX_URL`. These tasks connect the worker when NetBox becomes ready and disconnect it before NetBox's
network is removed; `invoke dev.start` connects a recreated worker again.

Configuration ships in `development/netbox/netbox.env` (no secrets -- local-only
defaults); personal overrides belong in the gitignored
`development/netbox/netbox.local.env`. Downloaded and generated files live in the
gitignored `.netbox/` directory at the repository root.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import shlex
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from invoke import Context, task

from development.netbox.datasets.tier_data import validate_tier
from infrahub_sync.demo import sync_configuration as demo_configuration_rewrite
from infrahub_sync.demo.errors import DemoConfigurationError

from .utils import ESCAPED_REPO_PATH

if TYPE_CHECKING:
    import httpx

NAMESPACE = "INFRAHUB-SYNC-NETBOX"
REPO_ROOT = Path(__file__).parent.parent.resolve()
DEV_DIR = REPO_ROOT / "development" / "netbox"
ENV_FILE = DEV_DIR / "netbox.env"
LOCAL_ENV_FILE = DEV_DIR / "netbox.local.env"
COMPOSE_FILE = DEV_DIR / "docker-compose.netbox.yml"
DATASETS_DIR = DEV_DIR / "datasets"
STATE_DIR = REPO_ROOT / ".netbox"

# One seeder script per API-seeded dataset name. The `demo` dataset is not seeded through
# the API: it restores a SQL dump in place of the whole database (see `restore_demo_database`).
DATASETS: dict[str, Path] = {
    "seed": DATASETS_DIR / "seed_netbox.py",
}
DEFAULT_DATASET = "seed"
DEMO_DATASET = "demo"
DATASET_NAMES = sorted([*DATASETS, DEMO_DATASET])

# The official NetBox demo data (netbox-community/netbox-demo-data, MIT license), pinned to
# one commit and one checksum. The dump matches the NetBox v4.7 image in
# `docker-compose.netbox.yml`; change the commit, file, checksum, and image together.
DEMO_SQL_COMMIT = "faeae5904a29ce6ad519a3de270ca218a7b050f9"
DEMO_SQL_URL = (
    f"https://raw.githubusercontent.com/netbox-community/netbox-demo-data/{DEMO_SQL_COMMIT}/sql/netbox-demo-v4.7.sql"
)
DEMO_SQL_SHA256 = "e9846c189c4c5055abfe52d2ca0b55ff089d815c9b0c20614faba94b9c8f5180"
DEMO_SQL_FILE = STATE_DIR / "netbox-demo-v4.7.sql"
# pg_dump empties `search_path` for the whole restore, but prints the demo's trigger
# conditions (`old.path IS DISTINCT FROM new.path` on `public.ltree`) without qualifying the
# operator, so PostgreSQL cannot resolve them and the restore stops. The restored copy keeps
# `public` on the path instead; every object in the dump is already schema-qualified.
DEMO_SQL_SEARCH_PATH_LINE = "SELECT pg_catalog.set_config('search_path', '', false);"
DEMO_SQL_RESTORE_SEARCH_PATH_LINE = "SELECT pg_catalog.set_config('search_path', 'public', false);"
DEMO_SQL_RESTORE_FILE = STATE_DIR / "netbox-demo-v4.7.restore.sql"

# The dump contains the demo's own `admin` user, so the image's superuser bootstrap skips it
# and creates no API token. This runs inside the NetBox container after the restore and
# gives that user the development password and token from `netbox.env`, which the
# container already receives as its `SUPERUSER_*` settings.
DEMO_ADMIN_SETUP_SCRIPT = """\
from os import environ

from users.choices import TokenVersionChoices
from users.models import Token, User

user = User.objects.get(username=environ["SUPERUSER_NAME"])
user.set_password(environ["SUPERUSER_PASSWORD"])
user.save()
Token.objects.create(
    user=user,
    token=environ["SUPERUSER_API_TOKEN"],
    key=environ["SUPERUSER_API_KEY"],
    version=TokenVersionChoices.V2,
)
print(f"Development API token created for {user.username!r}")
"""

# The shipped `from-netbox` sync configuration names the public NetBox demo and a default Infrahub.
# `netbox.demo-sync_configuration` replaces exactly these two lines and leaves the rest byte for byte;
# the rewrite lives in `infrahub_sync.demo.sync_configuration`, shared with `infrahub-sync demo prepare netbox`.
SHIPPED_CONFIGURATION = REPO_ROOT / "examples" / "netbox_to_infrahub" / "sync-configuration.yml"
LOCAL_CONFIGURATION = STATE_DIR / "from-netbox.local.yml"
SHIPPED_NETBOX_URL = demo_configuration_rewrite.SHIPPED_NETBOX_URL
SHIPPED_INFRAHUB_URL = demo_configuration_rewrite.SHIPPED_INFRAHUB_URL
# The local development stack (`development/docker-compose.yml`) and its one service
# that reads a source. Its project name is fixed by the file's top-level `name:`.
DEV_STACK_PROJECT = "infrahub-sync-dev"
DEV_STACK_WORKER_SERVICE = "sync-worker"
# The address the dev stack's worker uses for NetBox once it has joined NetBox's network:
# the NetBox Compose service name and its container port, not the host port.
WORKER_NETBOX_URL = "http://netbox:8080"
# The address the dev stack's worker uses for a local Infrahub started from Infrahub's own
# Compose file, once it has joined that project's network: the service name and its port.
WORKER_INFRAHUB_URL = "http://infrahub-server:8000"
# NetBox's first migration run took roughly 16 minutes on the reference machine, right at
# the previous 960s ceiling -- this leaves real headroom instead of racing it.
WAIT_TIMEOUT_SECONDS = 1800

_REQUIRED_ENV_KEYS = (
    "COMPOSE_PROJECT_NAME",
    "NETBOX_PORT",
    "NETBOX_DB_PASSWORD",
    "NETBOX_SECRET_KEY",
    "NETBOX_TOKEN_PEPPER",
    "NETBOX_ADMIN_PASSWORD",
    "NETBOX_TOKEN_KEY",
    "NETBOX_TOKEN",
)


class NetboxError(RuntimeError):
    """Raised when the local NetBox environment cannot reach a required state."""


def load_netbox_env() -> dict[str, str]:
    """Read settings from `netbox.env`, then `netbox.local.env` overrides."""
    values: dict[str, str] = {}
    for env_file in (ENV_FILE, LOCAL_ENV_FILE):
        if not env_file.exists():
            continue
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    missing = set(_REQUIRED_ENV_KEYS) - values.keys()
    if missing:
        msg = f"{ENV_FILE} is missing required keys: {sorted(missing)}"
        raise NetboxError(msg)
    return values


def netbox_url(values: dict[str, str]) -> str:
    """The local NetBox base URL for the configured host port."""
    return f"http://localhost:{values['NETBOX_PORT']}"


def netbox_token(values: dict[str, str]) -> str:
    """The client-facing v2 API token, NetBox's `nbt_<key>.<token>` shape.

    Built from `NETBOX_TOKEN_KEY` (the token's public key component) and `NETBOX_TOKEN`
    (its plaintext secret), the two halves the container's superuser bootstrap accepts
    (`SUPERUSER_API_KEY` / `SUPERUSER_API_TOKEN`).
    """
    return f"nbt_{values['NETBOX_TOKEN_KEY']}.{values['NETBOX_TOKEN']}"


def dataset_script(dataset: str) -> Path:
    """The seeder script for a dataset name, or a clear error for an unknown one."""
    try:
        return DATASETS[dataset]
    except KeyError:
        msg = f"unknown dataset {dataset!r}; expected one of {DATASET_NAMES}"
        raise NetboxError(msg) from None


def _compose(context: Context, arguments: str, values: dict[str, str]) -> None:
    command = (
        f"docker compose --project-name {shlex.quote(values['COMPOSE_PROJECT_NAME'])} "
        f"--env-file {shlex.quote(str(ENV_FILE))} -f {shlex.quote(str(COMPOSE_FILE))} {arguments}"
    )
    with context.cd(ESCAPED_REPO_PATH):
        context.run(command, env=values, pty=False)


def netbox_network(values: dict[str, str]) -> str:
    """The name of the default network Compose creates for this NetBox project."""
    return f"{values['COMPOSE_PROJECT_NAME']}_default"


def _docker_output(context: Context, arguments: str) -> str | None:
    """Run a read-only Docker command quietly; return its output, or None if it failed."""
    result = context.run(f"docker {arguments}", hide=True, warn=True, pty=False)
    if result is None or not result.ok:
        return None
    return result.stdout.strip()


def dev_worker_containers(context: Context, project: str = DEV_STACK_PROJECT) -> list[str]:
    """Return worker container IDs in the selected project, running or stopped."""
    output = _docker_output(
        context,
        f"ps --all --quiet --filter {shlex.quote('label=com.docker.compose.project=' + project)} "
        f"--filter label=com.docker.compose.service={DEV_STACK_WORKER_SERVICE}",
    )
    return output.split() if output else []


def _attached_networks(context: Context, container: str) -> set[str]:
    output = _docker_output(
        context,
        "inspect --format "
        + shlex.quote("{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}")
        + f" {shlex.quote(container)}",
    )
    return set(output.split()) if output else set()


def connect_dev_worker(context: Context, network: str, project: str = DEV_STACK_PROJECT) -> bool:
    """Connect the selected project's worker to a Docker network, when both exist.

    Safe to repeat: a worker that is already connected is left as it is. Returns whether
    a worker is connected when this returns. Does nothing when the network or the worker
    does not exist, so neither stack depends on the other being started.
    """
    if _docker_output(context, f"network inspect --format '{{{{.Name}}}}' {shlex.quote(network)}") is None:
        return False
    containers = dev_worker_containers(context, project=project)
    for container in containers:
        if network in _attached_networks(context, container):
            continue
        context.run(f"docker network connect {shlex.quote(network)} {shlex.quote(container)}", pty=False)
    return bool(containers)


def attach_dev_worker(context: Context, values: dict[str, str], project: str = DEV_STACK_PROJECT) -> bool:
    """Connect the selected project's worker to NetBox's network, when both exist."""
    network = netbox_network(values)
    connected = connect_dev_worker(context, network, project=project)
    if connected:
        print(f" - [{NAMESPACE}] The dev stack's worker is on {network}; it reads NetBox at {WORKER_NETBOX_URL}")
    return connected


def detach_dev_worker(context: Context, values: dict[str, str]) -> None:
    """Disconnect attached Sync workers from every project before NetBox's network is removed.

    Docker refuses to remove a network that still has a connected container, so this runs
    before every `down`.
    """
    network = netbox_network(values)
    output = _docker_output(
        context,
        f"ps --all --quiet --filter {shlex.quote('network=' + network)} "
        f"--filter label=com.docker.compose.service={DEV_STACK_WORKER_SERVICE}",
    )
    for container in output.split() if output else []:
        if network in _attached_networks(context, container):
            context.run(f"docker network disconnect {shlex.quote(network)} {shlex.quote(container)}", pty=False)


_SERVER_ERROR_FLOOR = 500


def _wait_for_http(url: str, description: str, timeout: int = WAIT_TIMEOUT_SECONDS) -> None:
    import httpx  # noqa: PLC0415 -- lazy so importing the tasks package never requires httpx

    print(f" - [{NAMESPACE}] Waiting for {description} at {url}")
    deadline = time.monotonic() + timeout
    last_error = "no attempt made"
    while time.monotonic() < deadline:
        try:
            response: httpx.Response = httpx.get(url, timeout=5)
        except httpx.HTTPError as exc:
            last_error = str(exc)
        else:
            if response.status_code < _SERVER_ERROR_FLOOR:
                return
            last_error = f"HTTP {response.status_code}"
        time.sleep(3)
    msg = f"{description} did not become ready within {timeout}s (last: {last_error})"
    raise NetboxError(msg)


def reset_database(context: Context, values: dict[str, str]) -> None:
    """Empty NetBox by recreating its containers from a fresh volume.

    `docker compose down --volumes` drops the Postgres data volume; the following `up`
    recreates NetBox against an empty database. Every seeder script under `DATASETS`
    asserts emptiness before writing, so a dataset load always starts from nothing —
    this is what makes loading a dataset safe to repeat.
    """
    print(f" - [{NAMESPACE}] Resetting the local NetBox database")
    detach_dev_worker(context, values)
    # The data goes, so its record goes first: a load that fails next leaves no stale record.
    (STATE_DIR / "tier.json").unlink(missing_ok=True)
    _compose(context, "down --volumes", values)
    _compose(context, f"up --detach --wait --wait-timeout {WAIT_TIMEOUT_SECONDS}", values)
    _wait_for_http(f"{netbox_url(values)}/api/", "NetBox")


def sha256_of(path: Path) -> str:
    """The hex SHA-256 of a file, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sha256(path: Path, expected: str, description: str) -> None:
    """Refuse a file whose SHA-256 is not the pinned one."""
    actual = sha256_of(path)
    if actual != expected:
        msg = f"{description} has SHA-256 {actual}, expected {expected}; refusing to restore it"
        raise NetboxError(msg)


def _download(url: str, target: Path) -> None:
    import httpx  # noqa: PLC0415 -- lazy so importing the tasks package never requires httpx

    print(f" - [{NAMESPACE}] Downloading {url}")
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            with target.open("wb") as handle:
                for chunk in response.iter_bytes():
                    handle.write(chunk)
    except httpx.HTTPError as exc:
        msg = f"could not download {url}: {exc}"
        raise NetboxError(msg) from exc


def fetch_demo_sql(
    destination: Path = DEMO_SQL_FILE, url: str = DEMO_SQL_URL, expected_sha256: str = DEMO_SQL_SHA256
) -> Path:
    """Return the pinned demo SQL dump, downloading it once, and refuse any other content.

    A download is written beside the destination and moved into place only after its
    checksum matches, so an interrupted or altered download never becomes the cached copy.
    A cached copy is checked again on every use; if it no longer matches, this refuses
    rather than silently downloading over it.
    """
    if destination.exists():
        verify_sha256(destination, expected_sha256, f"{destination} (delete it to download the pinned copy again)")
        print(f" - [{NAMESPACE}] Using the verified demo SQL at {destination}")
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(f"{destination.name}.partial")
    try:
        _download(url, partial)
        verify_sha256(partial, expected_sha256, f"the download from {url}")
    except NetboxError:
        partial.unlink(missing_ok=True)
        raise
    partial.replace(destination)
    print(f" - [{NAMESPACE}] Verified SHA-256 {expected_sha256}")
    return destination


def prepare_restore_sql(sql_file: Path, destination: Path = DEMO_SQL_RESTORE_FILE) -> Path:
    """Write the copy of the verified dump that is actually restored.

    The only change is the `search_path` line described at `DEMO_SQL_SEARCH_PATH_LINE`. It
    must appear exactly once; the dump is pinned, so anything else means the wrong file.
    """
    text = sql_file.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    matches = [index for index, line in enumerate(lines) if line.rstrip("\n") == DEMO_SQL_SEARCH_PATH_LINE]
    if len(matches) != 1:
        msg = f"{sql_file} must contain {DEMO_SQL_SEARCH_PATH_LINE!r} exactly once, found {len(matches)}"
        raise NetboxError(msg)
    lines[matches[0]] = f"{DEMO_SQL_RESTORE_SEARCH_PATH_LINE}\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("".join(lines), encoding="utf-8")
    return destination


def restore_demo_database(context: Context, values: dict[str, str], sql_file: Path) -> None:
    """Replace the NetBox database with the demo dump, then give it the development token.

    The volume is dropped and only PostgreSQL and Valkey start, so NetBox never migrates
    an empty database first. The dump assigns its schema to a `postgres` role, which this
    image does not have, so an empty role of that name is created before the restore. The
    restore runs in one transaction and stops at the first error. NetBox then starts
    against the restored data and applies only migrations newer than the dump. The
    restored copy of the dump is deleted once the restore finishes or fails.
    """
    restore_file = prepare_restore_sql(sql_file)
    print(f" - [{NAMESPACE}] Resetting the local NetBox database")
    detach_dev_worker(context, values)
    (STATE_DIR / "tier.json").unlink(missing_ok=True)
    _compose(context, "down --volumes", values)
    _compose(context, f"up --detach --wait --wait-timeout {WAIT_TIMEOUT_SECONDS} netbox-database netbox-redis", values)
    psql = "exec -T netbox-database psql --quiet --username netbox --dbname netbox"
    _compose(context, f"{psql} --command {shlex.quote('CREATE ROLE postgres NOLOGIN')}", values)
    print(f" - [{NAMESPACE}] Restoring {sql_file}")
    try:
        _compose(
            context,
            f"{psql} --set ON_ERROR_STOP=1 --single-transaction --output /dev/null < {shlex.quote(str(restore_file))}",
            values,
        )
    finally:
        # The copy is regenerated from the verified dump on every restore; keep only the dump.
        restore_file.unlink(missing_ok=True)
    _compose(context, f"up --detach --wait --wait-timeout {WAIT_TIMEOUT_SECONDS}", values)
    _compose(
        context,
        "exec -T netbox /opt/netbox/netbox/manage.py shell --no-startup --no-imports "
        f"--command {shlex.quote(DEMO_ADMIN_SETUP_SCRIPT)}",
        values,
    )
    _wait_for_http(f"{netbox_url(values)}/api/", "NetBox")


def host_infrahub_url() -> str:
    """Return the URL the host reaches the development stack's Infrahub at.

    Read from the development Compose configuration, so `INFRAHUB_PORT` and
    `INFRAHUB_BIND_ADDRESS` apply.

    Raises:
        NetboxError: when `INFRAHUB_SYNC_DEV_INFRAHUB_NETWORK` selects an Infrahub on
            another Docker network, whose address on this host is not known.
    """
    from . import dev  # noqa: PLC0415 -- dev imports this module at load time

    try:
        settings = dev.dev_settings()
    except dev.DevStackError as exc:
        raise NetboxError(str(exc)) from None
    if settings.infrahub is None and settings.infrahub_network:
        msg = (
            f"{dev.INFRAHUB_NETWORK_VARIABLE} names {settings.infrahub_network}, whose address on this host "
            "is not known; pass --infrahub-url"
        )
        raise NetboxError(msg)
    if settings.infrahub is None:
        msg = (
            f"the development stack runs the {settings.preset.name!r} preset, without a local Infrahub; "
            "pass --infrahub-url, or start it with `uv run invoke dev.start --preset infrahub`"
        )
        raise NetboxError(msg)
    return settings.infrahub.url


def local_configuration_text(shipped: str, netbox: str, infrahub: str) -> str:
    """The shipped sync configuration text with its NetBox and Infrahub URLs replaced.

    Each shipped URL must appear exactly once as a `url:` setting; anything else means the
    shipped sync configuration changed shape, and a guessed replacement could point the copy at the
    public demo.
    """
    try:
        return demo_configuration_rewrite.local_configuration_text(
            shipped, netbox, infrahub, source=str(SHIPPED_CONFIGURATION)
        )
    except DemoConfigurationError as error:
        raise NetboxError(str(error)) from error


def _ready(context: Context, values: dict[str, str], project: str = DEV_STACK_PROJECT) -> None:
    """Connect the worker of the dev stack's project, if it exists, then print the URL and token banner."""
    worker_attached = attach_dev_worker(context, values, project)
    print(f" - [{NAMESPACE}] NetBox ready")
    print(f"     URL:   {netbox_url(values)}")
    if worker_attached:
        print(f"     URL from the dev stack's worker: {WORKER_NETBOX_URL}")
    print(f"     Token: {netbox_token(values)}")


def _start_netbox(context: Context, values: dict[str, str], project: str = DEV_STACK_PROJECT) -> None:
    _compose(context, f"up --detach --wait --wait-timeout {WAIT_TIMEOUT_SECONDS}", values)
    _wait_for_http(f"{netbox_url(values)}/api/", "NetBox")
    _ready(context, values, project)


def netbox_state(context: Context, values: dict[str, str]) -> Literal["absent", "stopped", "running"]:
    """Report whether the local NetBox runs, exists without running, or does not exist.

    NetBox exists when its project has a container, running or stopped, or a data volume:
    stopped containers and a `docker compose down` without `--volumes` both keep its data.

    Raises:
        NetboxError: when Docker does not answer, so a caller never mistakes an unreadable
            state for an absent NetBox and replaces its data.
    """
    label = shlex.quote(f"label=com.docker.compose.project={values['COMPOSE_PROJECT_NAME']}")
    running = _docker_output(context, f"ps --quiet --filter {label} --filter label=com.docker.compose.service=netbox")
    containers = _docker_output(context, f"ps --all --quiet --filter {label}")
    volumes = _docker_output(context, f"volume ls --quiet --filter {label}")
    if running is None or containers is None or volumes is None:
        msg = "Docker did not answer; cannot tell whether the local NetBox exists"
        raise NetboxError(msg)
    if running:
        return "running"
    if containers or volumes:
        return "stopped"
    return "absent"


def ensure_netbox(context: Context, values: dict[str, str], project: str = DEV_STACK_PROJECT) -> None:
    """Make the local NetBox run for the development stack, without replacing data it holds.

    A running NetBox is left as it is. A stopped NetBox, or one whose data volume remains,
    is started with its data. Only a NetBox that does not exist at all gets the `demo`
    dataset, the same restore `netbox.seed --dataset demo` runs: there is nothing to lose,
    and NetBox starts against the restored data instead of migrating an empty database. When
    that restore fails, the NetBox it created is removed with its volumes, so the next start
    restores again instead of starting a partial database.

    `project` names the development stack whose worker joins NetBox's network. The caller
    passes its resolved project, so a stack started under another project name never
    attaches the worker of the default `infrahub-sync-dev` project.
    """
    state = netbox_state(context, values)
    if state == "running":
        print(f" - [{NAMESPACE}] NetBox already runs; its data is kept")
        _ready(context, values, project)
        return
    if state == "stopped":
        print(f" - [{NAMESPACE}] Starting the existing local NetBox; its data is kept")
        _start_netbox(context, values, project)
        return
    print(f" - [{NAMESPACE}] No local NetBox exists; creating one with the {DEMO_DATASET!r} dataset")
    sql_file = fetch_demo_sql()
    restored = False
    try:
        restore_demo_database(context, values, sql_file)
        restored = True
    finally:
        if not restored:
            # The restore created this NetBox and failed partway. Its data volume would make the
            # next start read NetBox as stopped and start it on a partial database, so remove it.
            print(f" - [{NAMESPACE}] The restore failed; removing the partial local NetBox")
            _compose(context, "down --volumes", values)
    _ready(context, values, project)


@task(name="start")
def start(context: Context) -> None:
    """Bring up the disposable local NetBox, then print its URL and development token."""
    _start_netbox(context, load_netbox_env())


@task
def seed(context: Context, dataset: str = DEFAULT_DATASET, tier: str = "S") -> None:
    """Reset and load `seed` at tier S/M/L (default S), or the pinned `demo` dataset."""
    validate_tier(tier)
    if dataset == DEMO_DATASET and tier != "S":
        msg = "--tier applies only to the seed dataset"
        raise NetboxError(msg)
    if dataset == DEMO_DATASET:
        values = load_netbox_env()
        # Verified before anything is reset: a refused download leaves NetBox as it was.
        sql_file = fetch_demo_sql()
        restore_demo_database(context, values, sql_file)
        _ready(context, values)
        return
    script = dataset_script(dataset)
    values = load_netbox_env()
    reset_database(context, values)
    print(f" - [{NAMESPACE}] Loading the {dataset!r} dataset from {script}")
    with context.cd(ESCAPED_REPO_PATH):
        context.run(
            f"uv run python {shlex.quote(str(script))} --tier {shlex.quote(tier)}",
            env={"NETBOX_URL": netbox_url(values), "NETBOX_API_TOKEN": netbox_token(values)},
            pty=False,
        )
    record_tier(tier)
    _ready(context, values)
    print(f" - [{NAMESPACE}] NetBox tier {tier} ready")


@task(name="demo-configuration")
def demo_configuration(_context: Context, infrahub_url: str = "", dev_stack: bool = False) -> None:  # noqa: FBT001, FBT002 -- Invoke boolean flag idiom
    """Write a copy of the `from-netbox` sync configuration for this NetBox and a local Infrahub.

    The copy keeps the shipped mapping and credential references and changes only the two
    URLs. Without `--dev-stack`, the URLs are the host addresses of this NetBox and of the
    development stack's Infrahub (`host_infrahub_url`). `--dev-stack` writes the addresses
    the development stack's worker uses instead: NetBox and Infrahub on the Compose
    networks the worker joins at `invoke dev.start`. `--infrahub-url` replaces the Infrahub address in either case.
    """
    values = load_netbox_env()
    source = WORKER_NETBOX_URL if dev_stack else netbox_url(values)
    destination = infrahub_url
    if not destination:
        destination = WORKER_INFRAHUB_URL if dev_stack else host_infrahub_url()
    text = local_configuration_text(SHIPPED_CONFIGURATION.read_text(encoding="utf-8"), source, destination)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    LOCAL_CONFIGURATION.write_text(text, encoding="utf-8")
    print(f" - [{NAMESPACE}] Wrote {LOCAL_CONFIGURATION}")
    print(f"     NetBox:   {source}")
    print(f"     Infrahub: {destination}")


@task(name="destroy")
def destroy(context: Context) -> None:
    """Stop the local NetBox and remove its containers, its data volumes and the record of its dataset."""
    values = load_netbox_env()
    detach_dev_worker(context, values)
    _compose(context, "down --volumes", values)
    (STATE_DIR / "tier.json").unlink(missing_ok=True)
    print(f" - [{NAMESPACE}] Local NetBox stopped and data volumes removed")


def recorded_dataset() -> str | None:
    """Name the dataset this checkout last loaded into the local NetBox, when it can tell.

    Only a `seed` load leaves a record (`.netbox/tier.json`, which a `demo` restore and
    `netbox.destroy` remove), so the answer is the `seed` dataset and its tier, with the note
    that `netbox.change` changed it when the record says so, or None. None does not mean the
    `demo` dataset: another checkout, or a change made in NetBox, leaves no record here.
    """
    try:
        state = json.loads((STATE_DIR / "tier.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or not isinstance(tier := state.get("tier"), str):
        return None
    dataset = f"the {DEFAULT_DATASET!r} dataset at tier {tier}"
    phase = state.get("phase")
    if phase == "seeded":
        return dataset
    return f"{dataset}, changed by `netbox.change`" if phase == "changed" else None


def netbox_image() -> str:
    """Read the full pinned NetBox image reference without loading credentials."""
    import yaml  # noqa: PLC0415 -- keep task imports lightweight

    return yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))["services"]["netbox"]["image"]


def tier_paths(tier: str) -> tuple[Path, Path]:
    """Return the ignored compressed dump and metadata paths for one valid tier."""
    validate_tier(tier)
    sql = STATE_DIR / "dumps" / f"netbox-tier-{tier}.sql.gz"
    return sql, sql.with_suffix(".json")


def record_tier(tier: str, phase: str = "seeded") -> None:
    """Record the last successfully loaded tier for dump validation."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "tier.json").write_text(
        json.dumps({"tier": tier, "image": netbox_image(), "phase": phase}), encoding="utf-8"
    )


def verify_tier_dump(tier: str) -> Path:
    """Reject missing, mismatched or corrupted dumps before any database reset."""
    sql, metadata = tier_paths(tier)
    if not sql.is_file() or not metadata.is_file():
        msg = f"missing tier {tier} dump or metadata; run netbox.dump --tier {tier}"
        raise NetboxError(msg)
    try:
        info = json.loads(metadata.read_text(encoding="utf-8"))
        if info["format_version"] != 1 or info["tier"] != tier or info["image"] != netbox_image():
            msg = "dump tier or NetBox image differs; seed and dump the tier again"
            raise NetboxError(msg)
        verify_sha256(sql, info["sha256"], "tier dump")
    except (KeyError, TypeError, json.JSONDecodeError):
        msg = "invalid tier dump metadata; seed and dump the tier again"
        raise NetboxError(msg) from None
    return sql


@task
def dump(context: Context, tier: str = "S") -> None:
    """Save the seeded tier database as ignored SQL gzip plus image and checksum metadata."""
    sql, metadata = tier_paths(tier)
    state_file = STATE_DIR / "tier.json"
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        msg = "seed or restore a tier before dumping it"
        raise NetboxError(msg) from None
    if state != {"tier": tier, "image": netbox_image(), "phase": "seeded"}:
        msg = "requested tier differs from the seeded database, or changes were applied"
        raise NetboxError(msg)
    values = load_netbox_env()
    with context.cd(ESCAPED_REPO_PATH):
        context.run(
            f"uv run python {shlex.quote(str(DATASETS['seed']))} --tier {tier} --verify-only",
            env={"NETBOX_URL": netbox_url(values), "NETBOX_API_TOKEN": netbox_token(values)},
            pty=False,
        )
    sql.parent.mkdir(parents=True, exist_ok=True)
    raw = sql.with_suffix(".partial.sql")
    partial = sql.with_suffix(".partial.gz")
    try:
        _compose(
            context,
            f"exec -T netbox-database pg_dump --username netbox --dbname netbox --no-owner --no-privileges > {shlex.quote(str(raw))}",
            values,
        )
        with raw.open("rb") as source, gzip.open(partial, "wb") as destination:
            shutil.copyfileobj(source, destination)
        partial.replace(sql)
        metadata.write_text(
            json.dumps({"format_version": 1, "tier": tier, "image": netbox_image(), "sha256": sha256_of(sql)}),
            encoding="utf-8",
        )
    finally:
        raw.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
    print(f" - [{NAMESPACE}] Saved tier {tier} to {sql}")


TIER_ADMIN_SETUP_SCRIPT = DEMO_ADMIN_SETUP_SCRIPT.replace(
    'user = User.objects.get(username=environ["SUPERUSER_NAME"])',
    'user, _ = User.objects.get_or_create(username=environ["SUPERUSER_NAME"], defaults={"is_superuser": True, "is_staff": True})',
).replace(
    "Token.objects.create(",
    'Token.objects.filter(user=user, key=environ["SUPERUSER_API_KEY"]).delete()\nToken.objects.create(',
)


@task
def restore(context: Context, tier: str = "S") -> None:
    """Replace the whole local database with a verified tier and reapply development auth."""
    sql = verify_tier_dump(tier)
    values = load_netbox_env()
    raw = sql.with_suffix(".restore.sql")
    try:
        # Fully decompress before reset, so a broken archive leaves the current database alone.
        with gzip.open(sql, "rb") as source, raw.open("wb") as destination:
            shutil.copyfileobj(source, destination)
        # NetBox's ltree trigger comparisons require public on the restore search path.
        prepare_restore_sql(raw, destination=raw)
        detach_dev_worker(context, values)
        (STATE_DIR / "tier.json").unlink(missing_ok=True)
        _compose(context, "down --volumes", values)
        up_command = f"up --detach --wait --wait-timeout {WAIT_TIMEOUT_SECONDS}"
        _compose(context, f"{up_command} netbox-database netbox-redis", values)
        _compose(
            context,
            "exec -T netbox-database psql --quiet --username netbox --dbname netbox "
            f"--set ON_ERROR_STOP=1 --single-transaction --output /dev/null < {shlex.quote(str(raw))}",
            values,
        )
        _compose(context, up_command, values)
        _compose(
            context,
            "exec -T netbox /opt/netbox/netbox/manage.py shell --no-startup --no-imports "
            f"--command {shlex.quote(TIER_ADMIN_SETUP_SCRIPT)}",
            values,
        )
        _wait_for_http(f"{netbox_url(values)}/api/", "NetBox")
        attach_dev_worker(context, values)
        record_tier(tier)
    finally:
        raw.unlink(missing_ok=True)
    print(f" - [{NAMESPACE}] Restored tier {tier}")


@task
def change(context: Context, tier: str = "S", *, force: bool = False) -> None:
    """Apply the fixed 1% mutation and write .netbox/changes/<tier>.expected.json."""
    validate_tier(tier)
    values = load_netbox_env()
    script = DATASETS_DIR / "change_netbox.py"
    with context.cd(ESCAPED_REPO_PATH):
        context.run(
            f"uv run python {shlex.quote(str(script))} --tier {tier}" + (" --force" if force else ""),
            env={"NETBOX_URL": netbox_url(values), "NETBOX_API_TOKEN": netbox_token(values)},
            pty=False,
        )
    record_tier(tier, phase="changed")
