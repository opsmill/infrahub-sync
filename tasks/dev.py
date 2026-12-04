"""The local development stack: build the image from the working tree, and run it.

This is "Run from source". Nothing here is pinned, released, or reproducible: the
operator deployment (the root `docker-compose.yml`) pulls a released image from the
OpsMill registry. These tasks drive `development/docker-compose.yml`, build whatever the
working tree holds, for the host's own architecture, start it, and remove it again.

The `dev` namespace (`dev.build`, `dev.start`, `dev.restart`, `dev.stop`, `dev.destroy`,
`dev.status`, `dev.logs`, `dev.seed`, `dev.smoke`) runs one of four presets:

- `sync`, the default: the core services and the Sync services (`sync` profile). The
  worker syncs into an Infrahub that runs elsewhere, by default one on this host at
  `http://host.docker.internal:8000` (`INFRAHUB_SYNC_DEV_INFRAHUB_URL` changes it).
- `infrahub`: `sync` plus a local Infrahub (`infrahub` profile).
- `preview`: `infrahub` plus the local NetBox from the `netbox` tasks, the package index of
  this computer (`package-index` profile), and the smoke dataset seeded into the local
  Infrahub: one command from a fresh clone to a stack to try.
- `demo`: `infrahub` plus the local NetBox and the package index, and nothing written into
  Infrahub. `dev.demo` starts it, then loads the NetBox demo's schema and registers its
  configuration with `infrahub-sync demo prepare netbox`, run on the host. The build
  worker reads the local package index as an additional index.

A preset with the package index runs `adapters.publish-local` before it starts the
containers: it builds the adapter packages under `adapters/` into `development/package-index/`
and creates the development certificate authority. Once that folder holds the authority, and
the shell does not set INFRAHUB_SYNC_CA_CERTIFICATES, every Compose command of these tasks
sets it to `development/package-index/ca-certificates/`, so the Sync services of every preset
trust the package index and a restart keeps the same mount.

`dev.start --preset NAME` and `dev.deps --preset NAME` select one, `dev.infrahub` and
`dev.preview` are `dev.start` with that preset, and `INFRAHUB_SYNC_DEV_PRESET` selects one
for every task. Without either, a task follows the stack's containers (`running_preset()`):
an `infrahub-server` container means `infrahub`, read from the running containers, or from
every container when none runs, so a bare `dev.start` after `dev.stop` starts the same
services again. The containers never select `preview` or `demo`. While the
local NetBox runs, the stored `netbox-token` credential defaults to its token whatever the preset.
With `--infrahub-network NAME`, or `INFRAHUB_SYNC_DEV_INFRAHUB_NETWORK`, the preset is
`sync` and the worker joins that network.

`dev.deps` starts the dependencies selected by the preset. Run `dev.api` and `dev.worker` on
the host, and `dev.build-worker` for source builds. Each runs in the foreground against
the containers' loopback publications. No task writes a PID file or keeps a
process in the background. `dev.smoke` notices this mode from the running containers
(the Prefect server runs, no `sync-api` container does) and first checks both host
processes through the Sync API's `GET /api/health`.

`dev.frontend` runs the web interface's development server on the host, in the
foreground, against the Sync API of either mode.

The image tag is `infrahub-sync:dev` unless `SYNC_IMAGE` names another one.

Every setting the tasks print or use comes from `dev_settings()`, which asks Compose to
resolve the development file (`docker compose config --format json`), so a shell
variable that changes the stack changes the tasks too.

`build_inputs_hash()` and `rebuild_decision()` tell whether `infrahub-sync:dev` still
matches the checkout: the image carries the hash of the files that shape it as a label,
and a change to the Python source alone never changes that hash, because the stack mounts
the source over the installed copy. A change to the web interface's build inputs under
`frontend/`, or to an adapter project under `adapters/`, changes it, because the image
carries the built web interface and the built adapter files. After a change there,
`dev.start` or `dev.build` rebuilds the image; `dev.restart` does not.

To use an Infrahub started from Infrahub's own Compose file (`docker compose -p infrahub`),
run `dev.start --infrahub-network infrahub_default`: the stack runs the Sync services only and
the worker joins that network, and NetBox's when the local NetBox runs.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import shlex
import sys
import tempfile
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit, urlunsplit

from invoke import Collection, Context, task

from .adapters import CA_CERTIFICATES_VARIABLE, development_ca_directory
from .adapters import publish_local as publish_local_task
from .netbox import (
    DEMO_DATASET,
    DEV_STACK_PROJECT,
    WORKER_INFRAHUB_URL,
    WORKER_NETBOX_URL,
    NetboxError,
    attach_dev_worker,
    connect_dev_worker,
    ensure_netbox,
    load_netbox_env,
    netbox_state,
    netbox_token,
    recorded_dataset,
)
from .smoke_dataset import load_smoke_dataset
from .utils import ESCAPED_REPO_PATH, REPO_BASE, escape_path

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from infrahub_sync.client import SyncClient

NAMESPACE = "INFRAHUB-SYNC-DEV"

API_URL = "http://127.0.0.1:8001"
# The development stack's Compose file, relative to the repository root.
DEV_COMPOSE_FILE = "development/docker-compose.yml"
# The `.env` file that Compose reads from the project directory of the development file.
DEV_ENV_FILE = REPO_BASE / "development" / ".env"
# The Infrahub services' own file, which the development file includes.
INFRAHUB_COMPOSE_FILE = REPO_BASE / "development" / "docker-compose.infrahub.yml"
# The default profile of the Compose commands, which the benchmark runner's start and build
# use: the Sync services. The core services (PostgreSQL, the object store, the Prefect
# server) have no profile and always start.
START_PROFILES = ("sync",)
# The profiles of a preset with a local Infrahub.
INFRAHUB_PROFILES = ("sync", "infrahub")
# The profile of the package index of this computer (spec 031, FR-083).
PACKAGE_INDEX_PROFILE = "package-index"
# Every profile of the development file, so `dev.destroy` removes every service it started.
ALL_PROFILES = (*INFRAHUB_PROFILES, PACKAGE_INDEX_PROFILE)
# The services `dev.restart` recreates so they import the mounted source again.
SYNC_SERVICES = ("sync-bootstrap", "sync-api", "sync-worker", "sync-build-worker")
# The API token of the dev stack's `admin` account, the value docker-compose.yml defaults to.
API_TOKEN = "infrahub-sync-dev-token"  # noqa: S105 -- a local-only development credential
ADMIN_PASSWORD = "infrahub-sync-dev-password"  # noqa: S105 -- the public default of development/docker-compose.yml
WAIT_TIMEOUT_SECONDS = 420
INFRAHUB_NETWORK_VARIABLE = "INFRAHUB_SYNC_DEV_INFRAHUB_NETWORK"
INFRAHUB_URL_VARIABLE = "INFRAHUB_SYNC_DEV_INFRAHUB_URL"
DEFAULT_INFRAHUB_NETWORK = "infrahub_default"
# Where the worker reaches Infrahub with the `sync` preset and no network: an Infrahub that
# publishes port 8000 on this host. The worker's `host.docker.internal` route is in the file.
HOST_INFRAHUB_URL = "http://host.docker.internal:8000"
PRESET_VARIABLE = "INFRAHUB_SYNC_DEV_PRESET"
# The stored credentials the shipped examples name (`credential: <name>` in each block). The
# tasks store them through the Sync API after the stack starts (`store_development_credentials`).
INFRAHUB_CREDENTIAL = "infrahub-token"
NETBOX_CREDENTIAL = "netbox-token"
# The shell variable whose value, when set, is stored as `infrahub-token`. Only the tasks
# read it: no Compose file passes a source or destination credential to a Sync service.
INFRAHUB_CREDENTIAL_VARIABLE = "INFRAHUB_SYNC_DEV_INFRAHUB_TOKEN"
# The same for `netbox-token`.
NETBOX_CREDENTIAL_VARIABLE = "INFRAHUB_SYNC_DEV_NETBOX_TOKEN"
# The variable that gives a `sync-worker` the address of the Sync API it reads credential values from.
WORKER_API_URL_VARIABLE = "INFRAHUB_SYNC_API_URL"
# The variable that gives the Sync API the key it encrypts stored credentials with.
ENCRYPTION_KEY_VARIABLE = "INFRAHUB_SYNC_ENCRYPTION_KEY"
# The Sync API's refusal of a credential change while it has no encryption key.
KEY_NOT_CONFIGURED_CODE = "credential-key-not-configured"
CREDENTIAL_EXISTS_CODE = "credential-exists"
# The variable of the Sync API that holds the API token of its `admin` account.
ADMIN_TOKEN_VARIABLE = "INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN"  # noqa: S105 -- the name of a variable
DEV_IMAGE = "infrahub-sync:dev"
BUILD_INPUTS_LABEL = "org.opsmill.infrahub-sync.build-inputs"
# The files whose bytes decide whether the image must be rebuilt, in hashing order.
BUILD_INPUT_FILES = ("development/Dockerfile", "pyproject.toml", "uv.lock")
# The web interface's build inputs: the paths the Dockerfile's `web` stage copies, in
# hashing order. A directory contributes every file under it, and a missing path, such
# as the submodule in a checkout that did not fetch it, contributes nothing.
BUILD_INPUT_FRONTEND_PATHS = (
    "frontend/.npmrc",
    "frontend/package.json",
    "frontend/pnpm-lock.yaml",
    "frontend/pnpm-workspace.yaml",
    "frontend/index.html",
    "frontend/vite.config.ts",
    "frontend/tsconfig.json",
    "frontend/tsr.config.json",
    "frontend/src",
    "frontend/vendor/infrahub/frontend/packages/ui",
)
# The adapter projects, which the Dockerfile's `adapter-files` stage builds into the adapter
# files of the image. A change to a project must rebuild the image, because the stack registers
# the adapter files that the image holds. Hashed like the paths above, but only what
# `.dockerignore` lets into the build context of each project `adapters/<project>/`: the three
# files below, and each entry whose name starts with the package prefix and does not end with a
# skipped suffix. `uv.lock` is one of the three: the adapter build installs the versions that
# the lock of the project records.
BUILD_INPUT_ADAPTER_PATHS = ("adapters",)
BUILD_INPUT_ADAPTER_PROJECT_FILES = ("pyproject.toml", "uv.lock", "infrahub-sync-adapter.json")
BUILD_INPUT_ADAPTER_PACKAGE_PREFIX = "infrahub_sync_"
BUILD_INPUT_ADAPTER_SKIPPED_SUFFIXES = (".egg-info",)
# Directories that a local install or build creates and the image build never copies.
BUILD_INPUT_SKIPPED_DIRECTORIES = frozenset(
    {"node_modules", "dist", "__pycache__", ".venv", ".pytest_cache", ".ruff_cache"}
)
# Files `.dockerignore` keeps out of the build context: hashing them would ask for a rebuild
# that changes nothing in the image, for example after Finder writes a `.DS_Store`.
BUILD_INPUT_SKIPPED_FILES = frozenset({".DS_Store"})
BUILD_INPUT_SKIPPED_SUFFIXES = (".pyc",)
# The service whose build produces `infrahub-sync:dev`; every Sync-image service uses it.
BUILD_SERVICE = "prefect-server"
# What `docker image inspect` prints for a label the image does not carry.
_NO_LABEL_VALUES = frozenset({"", "<no value>"})
# The bind addresses whose publication the host reaches at 127.0.0.1: the wildcards and
# the IPv4 loopback names. Not `is_loopback()`: a publication bound to 127.0.0.2 is
# loopback but is not reached at 127.0.0.1, and one bound to `::1` listens on IPv6 only,
# so it is reached at `[::1]`.
_REACHED_AT_127_0_0_1 = frozenset({"", "127.0.0.1", "localhost", "0.0.0.0", "::"})  # noqa: S104
# The variable that moves Infrahub's publication off loopback, and the one that sets its
# initial admin token. `docker-compose.infrahub.yml` falls back to the token below, which
# is published in this repository and so protects nothing on an address other hosts reach.
INFRAHUB_BIND_VARIABLE = "INFRAHUB_BIND_ADDRESS"
INFRAHUB_ADMIN_TOKEN_VARIABLE = "INFRAHUB_INITIAL_ADMIN_TOKEN"  # noqa: S105 -- a variable name
PUBLIC_INFRAHUB_ADMIN_TOKEN = "06438eb2-8019-4776-878c-0941b1f1d1ec"  # noqa: S105 -- the public development default

# What `dev.smoke` sets so the smoke suite reads the development stack's settings.
SMOKE_STACK_VARIABLE = "INFRAHUB_SYNC_SMOKE_STACK"
SMOKE_COMMAND = "uv run pytest -m smoke tests/dev_stack/smoke -q"
# The label that Compose puts on each container of a project, with the name of the project.
COMPOSE_PROJECT_LABEL = "com.docker.compose.project"
# The value `dev.smoke` sets in dependencies mode, where the worker runs on the host and a
# package therefore names Infrahub by its host publication.
DEPS_SMOKE_STACK = "dev-deps"
# The profiles `dev.deps` selects: the core services, which have none, and Infrahub.
DEPS_PROFILES = ("infrahub",)
# Where `dev.api` listens: loopback only, like every publication of the stack.
HOST_PROCESS_ADDRESS = "127.0.0.1"
# The factory that refuses a start without the encryption key or the worker token, as `main` does.
API_FACTORY = "infrahub_sync.service.serve:build_process_service"
DATABASE_URL_VARIABLE = "INFRAHUB_SYNC_DATABASE_URL"
S3_ENDPOINT_VARIABLE = "INFRAHUB_SYNC_S3_ENDPOINT_URL"
# The bundled store's service, the host name its endpoint names inside the stack.
BUNDLED_STORE_SERVICE = "object-store"
BUNDLED_STORE_VARIABLE = "INFRAHUB_SYNC_BUNDLED_OBJECT_STORE"
# Where each process reads CA certificates; in the containers, the CA mount's path.
CA_DIRECTORY_VARIABLE = "INFRAHUB_SYNC_CA_DIRECTORY"
# The web interface: its directory, the submodule that holds `@infrahub/ui`, the variables
# its development server reads (the same names as the CLI's) and the address it serves.
FRONTEND_DIRECTORY = "frontend"
FRONTEND_SUBMODULE = "frontend/vendor/infrahub"
FRONTEND_UI_PACKAGE = "frontend/vendor/infrahub/frontend/packages/ui"
FRONTEND_URL_VARIABLE = "INFRAHUB_SYNC_API_URL"
FRONTEND_URL = "http://localhost:3000"
# `dev.demo`: the command it runs on the host, the variables that command reads, and the
# branch its printed next commands create.
DEMO_PREPARE_COMMAND = "uv run infrahub-sync demo prepare netbox"
INFRAHUB_TOKEN_VARIABLE = "INFRAHUB_API_TOKEN"  # noqa: S105 -- a variable name
SYNC_URL_VARIABLE = "INFRAHUB_SYNC_API_URL"
SYNC_TOKEN_VARIABLE = "INFRAHUB_SYNC_API_TOKEN"  # noqa: S105 -- a variable name
DEMO_BRANCH = "netbox-demo-1"
# The package index of the stack, as the build worker reaches it on the stack's network.
DEMO_PACKAGE_INDEX = "https://package-index/simple/"


class DevStackError(RuntimeError):
    """Raised when the development stack's settings cannot be read or do not allow a task."""


@dataclass(frozen=True)
class Preset:
    """What one preset of the development stack runs besides the core and Sync services."""

    name: str
    summary: str
    # The stack's own Infrahub, the `infrahub` profile.
    local_infrahub: bool
    # The local NetBox from the `netbox` tasks.
    netbox: bool = False
    # The smoke dataset, loaded into the local Infrahub once the stack runs.
    smoke_dataset: bool = False
    # The package index of this computer, the `package-index` profile; `adapters.publish-local` runs first.
    package_index: bool = False

    @property
    def profiles(self) -> tuple[str, ...]:
        """The profiles `dev.start` selects."""
        profiles = INFRAHUB_PROFILES if self.local_infrahub else START_PROFILES
        return (*profiles, PACKAGE_INDEX_PROFILE) if self.package_index else profiles

    @property
    def deps_profiles(self) -> tuple[str, ...]:
        """Start the preset dependencies, including its local index when selected."""
        profiles = DEPS_PROFILES if self.local_infrahub else ()
        return (*profiles, PACKAGE_INDEX_PROFILE) if self.package_index else profiles


PRESETS: dict[str, Preset] = {
    preset.name: preset
    for preset in (
        Preset("sync", "PostgreSQL, the object store, Prefect and the Sync services", local_infrahub=False),
        Preset("infrahub", "the `sync` preset and a local Infrahub", local_infrahub=True),
        Preset(
            "preview",
            "the `infrahub` preset, the local NetBox, the package index and the smoke dataset in Infrahub",
            local_infrahub=True,
            netbox=True,
            smoke_dataset=True,
            package_index=True,
        ),
        Preset(
            "demo",
            "the `infrahub` preset, the local NetBox with the `demo` dataset and the package index, "
            "ready for the NetBox demo",
            local_infrahub=True,
            netbox=True,
            package_index=True,
        ),
    )
}
DEFAULT_PRESET = "sync"
PRESET_HELP = "The preset: " + ", ".join(f"{name} ({preset.summary})" for name, preset in PRESETS.items())


def preset_named(name: str) -> Preset:
    """Return the preset of that name.

    Raises:
        DevStackError: when no preset has that name.
    """
    try:
        return PRESETS[name]
    except KeyError:
        msg = f"unknown preset {name!r}; expected one of {', '.join(PRESETS)}"
        raise DevStackError(msg) from None


@dataclass(frozen=True)
class Publication:
    """One host publication of a service: the bind address and the host port."""

    host_ip: str
    port: str

    @property
    def address(self) -> str:
        """The `host:port` the host reaches the publication at.

        Loopback also answers a wildcard publication, so only another address, such as
        the Docker bridge gateway on Linux, replaces `127.0.0.1`.
        """
        address = self.host_ip.strip()
        if address in _REACHED_AT_127_0_0_1:
            host = "127.0.0.1"
        elif ":" in address:
            host = f"[{address}]"
        else:
            host = address
        return f"{host}:{self.port}"

    @property
    def url(self) -> str:
        """The HTTP URL the host reaches the publication at."""
        return f"http://{self.address}"


@dataclass(frozen=True)
class DevSettings:
    """The development stack's resolved settings, as `docker compose config` reports them."""

    project: str
    sync_api: Publication
    prefect: Publication
    # None when the stack runs no Infrahub of its own: the `sync` preset, with or without
    # an Infrahub network (`--infrahub-network`).
    infrahub: Publication | None
    infrahub_admin_token: str
    # The Infrahub URL the worker uses, the one a package names.
    worker_infrahub_url: str
    infrahub_network: str
    # The API token of the `admin` account, as the Sync API receives it.
    admin_token: str
    work_pool: str
    # The image every Sync-image service runs, `SYNC_IMAGE` or `infrahub-sync:dev`.
    image: str = DEV_IMAGE
    # The publications the host processes of `dev.api` and `dev.worker` use; None when
    # the file does not publish them. The object store's is also None when
    # INFRAHUB_SYNC_BUNDLED_OBJECT_STORE=0 leaves the bundled store out.
    postgres: Publication | None = None
    object_store: Publication | None = None
    # The resolved environments of the `sync-api` and `sync-worker` containers, which
    # `host_environment()` moves onto the loopback publications.
    api_environment: Mapping[str, str] = field(default_factory=dict)
    worker_environment: Mapping[str, str] = field(default_factory=dict)
    build_environment: Mapping[str, str] = field(default_factory=dict)
    build_netrc: str = "/dev/null"
    package_index_publication: Publication | None = None
    # The host directories bound into each container, by container path.
    api_binds: Mapping[str, str] = field(default_factory=dict)
    worker_binds: Mapping[str, str] = field(default_factory=dict)
    build_binds: Mapping[str, str] = field(default_factory=dict)
    # The preset the settings were resolved for; `infrahub` is None unless it runs a local Infrahub.
    preset: Preset = PRESETS["infrahub"]
    # Whether the local NetBox runs, read by `dev_settings()`; the `preview` and `demo` presets imply it.
    local_netbox: bool = False

    @property
    def netbox_credential(self) -> bool:
        """Whether the stored `netbox-token` credential defaults to the local NetBox's token."""
        return self.preset.netbox or self.local_netbox

    @property
    def sync_api_url(self) -> str:
        """The Sync API's URL on the host."""
        return self.sync_api.url

    @property
    def prefect_url(self) -> str:
        """The Prefect server's URL on the host."""
        return self.prefect.url

    @property
    def infrahub_url(self) -> str:
        """The Infrahub URL on the host; with an attached network, the worker's URL."""
        return self.infrahub.url if self.infrahub is not None else self.worker_infrahub_url

    @property
    def profiles(self) -> tuple[str, ...]:
        """The profiles `dev.start` selects: `infrahub` only with a preset that runs a local Infrahub."""
        return self.preset.profiles


def selected_infrahub_network(option: str = "") -> str:
    """Return the Infrahub network the stack attaches to: the option, the variable, or none."""
    return option or os.environ.get(INFRAHUB_NETWORK_VARIABLE, "")


def _publication(services: Mapping[str, Any], name: str, target: int) -> Publication:
    """Return the host publication of one service's container port."""
    try:
        ports = services[name].get("ports") or []
    except KeyError:
        msg = f"{DEV_COMPOSE_FILE} has no {name} service"
        raise DevStackError(msg) from None
    for port in ports:
        if int(port.get("target", 0)) == target and port.get("published"):
            return Publication(host_ip=str(port.get("host_ip", "")), port=str(port["published"]))
    msg = f"{name} does not publish port {target} in {DEV_COMPOSE_FILE}"
    raise DevStackError(msg)


def _optional_publication(services: Mapping[str, Any], name: str, target: int) -> Publication | None:
    """Return the host publication of one service's container port, or None without one."""
    try:
        return _publication(services, name, target)
    except DevStackError:
        return None


def _environment(services: Mapping[str, Any], name: str) -> dict[str, str]:
    """Return one service's resolved environment; a variable without a value is left out."""
    environment = (services.get(name) or {}).get("environment") or {}
    return {key: str(value) for key, value in environment.items() if value is not None}


def _binds(services: Mapping[str, Any], name: str) -> dict[str, str]:
    """Return one service's bind mounts as container path to host path; Compose makes the host path absolute."""
    volumes = (services.get(name) or {}).get("volumes") or []
    return {
        str(volume["target"]): str(volume["source"])
        for volume in volumes
        if isinstance(volume, dict) and volume.get("type") == "bind" and volume.get("source") and volume.get("target")
    }


def _bundled_store_publication(services: Mapping[str, Any]) -> Publication | None:
    """Return the bundled store's publication, or None when the file or a `scale` of 0 leaves it out.

    With INFRAHUB_SYNC_BUNDLED_OBJECT_STORE=0, Compose keeps `object-store` and its port in
    the resolved model and creates no container, so its port names nothing.
    """
    if int((services.get(BUNDLED_STORE_SERVICE) or {}).get("scale", 1)) == 0:
        return None
    return _optional_publication(services, BUNDLED_STORE_SERVICE, 9000)


def infrahub_server(services: Mapping[str, Any]) -> tuple[Publication, str]:
    """Return the host publication of `infrahub-server`'s port 8000 and its initial admin token."""
    publication = _publication(services, "infrahub-server", 8000)
    token = str((services["infrahub-server"].get("environment") or {}).get(INFRAHUB_ADMIN_TOKEN_VARIABLE, ""))
    return publication, token


def is_loopback(host_ip: str) -> bool:
    """Report whether a publication's bind address reaches this host only.

    `localhost`, `::1` and every 127.0.0.0/8 address are loopback. An empty address, which
    Docker publishes on every interface, and a wildcard such as `0.0.0.0` are not.
    """
    address = host_ip.strip().strip("[]")
    if address.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def require_private_infrahub(publication: Publication | None, token: str) -> None:
    """Refuse an Infrahub published beyond loopback that keeps the public development admin token.

    Compose cannot make `INFRAHUB_INITIAL_ADMIN_TOKEN` required only when
    `INFRAHUB_BIND_ADDRESS` names another address, so the tasks that start Infrahub check
    the resolved publication and token here. The message never names the token.

    Raises:
        DevStackError: when Infrahub is published on a non-loopback address and its initial
            admin token is empty or the public development default.
    """
    if publication is None or is_loopback(publication.host_ip):
        return
    if token.strip() and token != PUBLIC_INFRAHUB_ADMIN_TOKEN:
        return
    where = publication.host_ip.strip() or "every address"
    msg = (
        f"{INFRAHUB_BIND_VARIABLE} publishes Infrahub on {where}, but its initial admin token is the public "
        f"development default; export {INFRAHUB_ADMIN_TOKEN_VARIABLE} with a token of your own and use the same "
        f"value as INFRAHUB_API_TOKEN, or unset {INFRAHUB_BIND_VARIABLE} to publish Infrahub on 127.0.0.1 only. "
        "Infrahub applies the token only when it first initialises its database, so a stack that has already "
        "started keeps the public default: remove it with `uv run invoke dev.destroy` before you start it "
        "with a new token"
    )
    raise DevStackError(msg)


def parse_dev_settings(
    resolved: Mapping[str, Any], *, infrahub_network: str = "", preset: Preset | None = None
) -> DevSettings:
    """Build the settings from the output of `docker compose config --format json`.

    Without a preset, the resolved file decides: `infrahub-server` in it, and no Infrahub
    network, means the `infrahub` preset; anything else, `sync`.
    """
    services = resolved.get("services") or {}
    sync_api_environment = (services.get("sync-api") or {}).get("environment") or {}
    if preset is None:
        local = not infrahub_network and "infrahub-server" in services
        preset = PRESETS["infrahub"] if local else PRESETS[DEFAULT_PRESET]
    if preset.local_infrahub:
        infrahub, token = infrahub_server(services)
        worker_url = WORKER_INFRAHUB_URL
    else:
        infrahub = None
        token = os.environ.get(INFRAHUB_CREDENTIAL_VARIABLE, "")
        default_url = WORKER_INFRAHUB_URL if infrahub_network else HOST_INFRAHUB_URL
        worker_url = os.environ.get(INFRAHUB_URL_VARIABLE) or default_url
    return DevSettings(
        project=str(resolved.get("name") or DEV_STACK_PROJECT),
        sync_api=_publication(services, "sync-api", 8000),
        prefect=_publication(services, "prefect-server", 4200),
        infrahub=infrahub,
        infrahub_admin_token=token,
        worker_infrahub_url=worker_url,
        infrahub_network=infrahub_network,
        admin_token=str(sync_api_environment.get(ADMIN_TOKEN_VARIABLE, "")),
        work_pool=str(sync_api_environment.get("INFRAHUB_SYNC_SERVICE_WORK_POOL", "")),
        image=str((services.get(BUILD_SERVICE) or {}).get("image") or DEV_IMAGE),
        postgres=_optional_publication(services, "postgres", 5432),
        object_store=_bundled_store_publication(services),
        api_environment=_environment(services, "sync-api"),
        worker_environment=_environment(services, "sync-worker"),
        build_environment=_environment(services, "sync-build-worker"),
        build_netrc=(resolved.get("secrets") or {}).get("build-netrc", {}).get("file", "/dev/null"),
        package_index_publication=_optional_publication(services, "package-index", 443),
        api_binds=_binds(services, "sync-api"),
        worker_binds=_binds(services, "sync-worker"),
        build_binds=_binds(services, "sync-build-worker"),
        preset=preset,
    )


def _stack_services(context: Context, *, all_states: bool) -> set[str]:
    """Return the stack's services with a running container, or with any container.

    Raises:
        DevStackError: when Compose does not answer, so an unreadable state never passes
            for a stack without Infrahub.
    """
    states = "--all" if all_states else "--status running"
    command = f"{_compose_command('', ALL_PROFILES)} ps --services {states}"
    with context.cd(ESCAPED_REPO_PATH):
        result = context.run(command, hide=True, warn=True, pty=False)
    if result is None or not result.ok:
        msg = (
            f"`{command}` failed, so the preset the stack runs is not known; "
            f"name one with --preset or {PRESET_VARIABLE}"
        )
        raise DevStackError(msg)
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def running_preset(context: Context) -> Preset:
    """The preset the stack's containers show: `infrahub` or the default.

    While a container of the stack runs, a running `infrahub-server` means `infrahub`.
    When none runs, an `infrahub-server` container that still exists means `infrahub`, so
    a bare `dev.start` after `dev.stop` starts the stopped Infrahub again with its data.
    The containers never select `preview`: it writes to Infrahub, so only `--preset` or
    INFRAHUB_SYNC_DEV_PRESET selects it.
    """
    services = _stack_services(context, all_states=False) or _stack_services(context, all_states=True)
    return PRESETS["infrahub"] if "infrahub-server" in services else PRESETS[DEFAULT_PRESET]


def select_preset(context: Context, option: str = "", *, infrahub_network: str = "") -> Preset:
    """Return the preset a task runs: the option, `INFRAHUB_SYNC_DEV_PRESET`, the running containers.

    An Infrahub network means the `sync` preset, whatever the containers show.

    Raises:
        DevStackError: when the name is not a preset, or names a preset with a local
            Infrahub together with an Infrahub network.
    """
    name = option or os.environ.get(PRESET_VARIABLE, "")
    if name:
        preset = preset_named(name)
        if infrahub_network and preset.local_infrahub:
            msg = (
                f"the {preset.name!r} preset runs a local Infrahub, and {INFRAHUB_NETWORK_VARIABLE} or "
                f"--infrahub-network names {infrahub_network}; use one or the other"
            )
            raise DevStackError(msg)
        return preset
    if infrahub_network:
        return PRESETS[DEFAULT_PRESET]
    return running_preset(context)


def dev_settings(context: Context | None = None, *, infrahub_network: str = "", preset: str = "") -> DevSettings:
    """Resolve the development file with Compose and return the settings the tasks use.

    The preset comes from `select_preset()`. With a local Infrahub, Compose resolves the
    `sync` and `infrahub` profiles; otherwise `sync` only, and the Infrahub URL comes from
    `INFRAHUB_SYNC_DEV_INFRAHUB_URL`: by default `http://infrahub-server:8000` on an
    Infrahub network (the argument, else `INFRAHUB_SYNC_DEV_INFRAHUB_NETWORK`), and
    `http://host.docker.internal:8000` without one.
    """
    runner = context or Context()
    network = selected_infrahub_network(infrahub_network)
    selected = select_preset(runner, preset, infrahub_network=network)
    resolved = resolved_compose(runner, ComposeTarget(profiles=selected.profiles))
    settings = parse_dev_settings(resolved, infrahub_network=network, preset=selected)
    if selected.netbox:
        return settings
    # The NetBox check only decides a credential default, so a failed check does not stop
    # tasks that never use NetBox; the tasks then store no NetBox credential by default.
    try:
        netbox_running = netbox_state(runner, load_netbox_env()) == "running"
    except NetboxError as exc:
        print(f" - [{NAMESPACE}] {exc}; no NetBox credential is stored by default")
        netbox_running = False
    return replace(settings, local_netbox=netbox_running)


def stack_project(context: Context) -> str:
    """The stack's Compose project name, read without asking which preset runs.

    For the tasks that act on every container whatever the preset (`dev.stop`,
    `dev.destroy`, `dev.logs`), so a Docker probe never stands in their way.
    """
    return _stack_identity(context)[0]


def _stack_identity(context: Context) -> tuple[str, str]:
    """The stack's Compose project name and image, from the file alone."""
    resolved = resolved_compose(context, ComposeTarget(profiles=START_PROFILES))
    services = resolved.get("services") or {}
    image = str((services.get(BUILD_SERVICE) or {}).get("image") or DEV_IMAGE)
    return str(resolved.get("name") or DEV_STACK_PROJECT), image


def resolved_compose(context: Context | None = None, target: ComposeTarget | None = None) -> dict[str, Any]:
    """Return `docker compose config --format json` for the development file, as one target resolves it."""
    runner = context or Context()
    target = target or ComposeTarget()
    command = f"{_compose_command(target.project, target.profiles)} config --format json"
    options: dict[str, Any] = {"hide": True, "warn": True, "pty": False}
    environment = _compose_environment(runner, target)
    if environment:
        options["env"] = environment
    with runner.cd(ESCAPED_REPO_PATH):
        result = runner.run(command, **options)
    if result is None or not result.ok:
        detail = (result.stderr or "").strip() if result is not None else "no result"
        msg = f"`{command}` failed: {detail}"
        raise DevStackError(msg)
    try:
        resolved = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        msg = f"`{command}` printed no JSON: {exc}"
        raise DevStackError(msg) from None
    return resolved


def adapter_build_input(relative: Path) -> bool:
    """Whether a file of an adapter directory, by its path relative to `adapters/`, reaches the build context."""
    parts = relative.parts
    if len(parts) < 2:  # noqa: PLR2004 -- `<project>/<entry>`
        return False
    entry = parts[1]
    if len(parts) == 2 and entry in BUILD_INPUT_ADAPTER_PROJECT_FILES:  # noqa: PLR2004 -- `<project>/<file>`
        return True
    return entry.startswith(BUILD_INPUT_ADAPTER_PACKAGE_PREFIX) and not entry.endswith(
        BUILD_INPUT_ADAPTER_SKIPPED_SUFFIXES
    )


def _tree_build_inputs(root: Path) -> list[Path]:
    """Return the files of `BUILD_INPUT_FRONTEND_PATHS` and `BUILD_INPUT_ADAPTER_PATHS` that exist, in hashing order.

    A directory's files are sorted by relative path, without what `.dockerignore` excludes:
    the directories of `BUILD_INPUT_SKIPPED_DIRECTORIES`, `.DS_Store` and `*.pyc` files, and,
    in an adapter directory, every file that `adapter_build_input` leaves out.
    """
    files: list[Path] = []
    for name in (*BUILD_INPUT_FRONTEND_PATHS, *BUILD_INPUT_ADAPTER_PATHS):
        path = root / name
        adapters = name in BUILD_INPUT_ADAPTER_PATHS
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            found = (
                candidate
                for candidate in path.rglob("*")
                if candidate.is_file()
                and candidate.name not in BUILD_INPUT_SKIPPED_FILES
                and not candidate.name.endswith(BUILD_INPUT_SKIPPED_SUFFIXES)
                and not BUILD_INPUT_SKIPPED_DIRECTORIES.intersection(candidate.relative_to(path).parts)
                and (not adapters or adapter_build_input(candidate.relative_to(path)))
            )
            files.extend(sorted(found, key=lambda candidate: candidate.relative_to(root).as_posix()))
    return files


def build_inputs_hash(root: Path = REPO_BASE) -> str:
    """Return the SHA-256 of the image's build inputs.

    The hash covers the bytes of `development/Dockerfile`, `pyproject.toml` and `uv.lock`, in
    that order, then, for every file of the web interface's build inputs and of the adapter
    projects, its relative path and its bytes. A checkout without the frontend submodule
    or without an adapter project still yields a hash.
    """
    # The demo assets are not hashed on purpose: the dev stack mounts the source tree, and
    # `dev.demo` runs `demo prepare netbox` on the host.
    digest = hashlib.sha256()
    for name in BUILD_INPUT_FILES:
        digest.update((root / name).read_bytes())
    for path in _tree_build_inputs(root):
        content = path.read_bytes()
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(str(len(content)).encode())
        digest.update(b"\0")
        digest.update(content)
    return digest.hexdigest()


def image_build_inputs(context: Context, image: str = DEV_IMAGE) -> str | None:
    """Return the image's build-inputs label: None when the image is missing, "" when unlabelled."""
    label_format = shlex.quote(f'{{{{ index .Config.Labels "{BUILD_INPUTS_LABEL}" }}}}')
    result = context.run(
        f"docker image inspect --format {label_format} {shlex.quote(image)}", hide=True, warn=True, pty=False
    )
    if result is None or not result.ok:
        return None
    value = result.stdout.strip()
    return "" if value in _NO_LABEL_VALUES else value


def rebuild_decision(context: Context, image: str = DEV_IMAGE, root: Path = REPO_BASE) -> Literal["build", "start"]:
    """Return "build" when the image is missing, unlabelled or built from other inputs, else "start"."""
    label = image_build_inputs(context, image)
    if not label or label != build_inputs_hash(root):
        return "build"
    return "start"


def infrahub_network() -> str:
    """The Compose network of the local Infrahub that `_start` connects the worker to."""
    return os.environ.get(INFRAHUB_NETWORK_VARIABLE) or DEFAULT_INFRAHUB_NETWORK


def attach_dev_worker_to_infrahub(context: Context, project: str = DEV_STACK_PROJECT) -> bool:
    """Connect the selected project's worker to the local Infrahub's network, when both exist."""
    network = infrahub_network()
    connected = connect_dev_worker(context, network, project=project)
    if connected:
        print(f" - [{NAMESPACE}] The worker is on {network}; it reaches Infrahub at {WORKER_INFRAHUB_URL}")
    return connected


def _compose_command(project: str = "", profiles: Sequence[str] = START_PROFILES) -> str:
    """Return the Compose command for the development file, with its profiles and project."""
    command = "docker compose"
    for profile in profiles:
        command += f" --profile {shlex.quote(profile)}"
    if project:
        command += f" --project-name {shlex.quote(project)}"
    return f"{command} -f {shlex.quote(DEV_COMPOSE_FILE)}"


@dataclass(frozen=True)
class ComposeTarget:
    """The Compose project and profiles one command runs against, and the shell values it adds."""

    project: str = ""
    profiles: Sequence[str] = START_PROFILES
    env: Mapping[str, str] | None = None


def _env_file_sets(variable: str, env_file: Path) -> bool:
    """Whether the `.env` file that Compose reads beside the development file sets `variable`."""
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for line in lines:
        name, separator, _ = line.strip().removeprefix("export ").partition("=")
        if separator and name.strip() == variable:
            return True
    return False


def ca_certificates_environment(env_file: Path | None = None) -> dict[str, str]:
    """INFRAHUB_SYNC_CA_CERTIFICATES for a Compose command: the development authority's folder, or nothing.

    The folder is set when `adapters.publish-local` has written the development certificate
    authority, and neither the shell nor `development/.env` sets the variable, so the Sync
    services trust the package index of the stack (FR-073, FR-083). A folder the developer
    names is kept as it is: a value in the environment of the command would win over the file.
    """
    if os.environ.get(CA_CERTIFICATES_VARIABLE) or _env_file_sets(CA_CERTIFICATES_VARIABLE, env_file or DEV_ENV_FILE):
        return {}
    directory = development_ca_directory()
    return {} if directory is None else {CA_CERTIFICATES_VARIABLE: str(directory)}


def _compose_environment(context: Context, target: ComposeTarget) -> dict[str, str] | None:
    """The `env` of one Compose command, or None to leave the caller's `config.run.env` in place.

    `target.env` alone is passed as it is. With the development authority's folder, the values
    are added to `config.run.env`, which an `env` argument would otherwise replace.
    """
    authority = ca_certificates_environment()
    build_index = (
        {"INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS": DEMO_PACKAGE_INDEX} if PACKAGE_INDEX_PROFILE in target.profiles else {}
    )
    additions = {**authority, **build_index, **dict(target.env or {})}
    if not additions:
        return None
    return {**dict(context.config.run.env or {}), **additions}


def compose(context: Context, arguments: str, target: ComposeTarget | None = None, *, pty: bool = False) -> None:
    """Run one Compose command against the development file from the repository root.

    `target.env` is passed only when it holds values, so a caller's `config.run.env` (the
    benchmark runner sets one) is not replaced by an empty mapping.
    """
    target = target or ComposeTarget()
    command = f"{_compose_command(target.project, target.profiles)} {arguments}"
    environment = _compose_environment(context, target)
    with context.cd(ESCAPED_REPO_PATH):
        if environment:
            context.run(command, env=environment, pty=pty)
        else:
            context.run(command, pty=pty)


def _build(context: Context, *, no_cache: bool = False, project: str = "") -> None:
    """Build `infrahub-sync:dev` with the build-inputs label; the benchmark runner pins the project."""
    arguments = f"build --build-arg BUILD_INPUTS={build_inputs_hash()}"
    if no_cache:
        arguments += " --no-cache"
    compose(context, f"{arguments} {BUILD_SERVICE}", ComposeTarget(project=project), pty=True)


def _start(context: Context, *, project: str = "", attach_infrahub: bool = True) -> None:
    """Start the Sync services and reattach the worker; the benchmark runner pins the project."""
    compose(
        context, f"up --detach --wait --wait-timeout {WAIT_TIMEOUT_SECONDS}", ComposeTarget(project=project), pty=True
    )
    # `up` recreates the worker whenever its settings change, which drops a network it
    # was connected to afterwards. Reconnect it to local NetBox and, unless the caller
    # connects its own destination network (the benchmark runner does), Infrahub.
    selected_project = project or DEV_STACK_PROJECT
    attach_dev_worker(context, load_netbox_env(), project=selected_project)
    if attach_infrahub:
        attach_dev_worker_to_infrahub(context, project=selected_project)


def _destroy(context: Context, *, project: str = "") -> None:
    """Remove the stack and its volumes; the benchmark runner pins the project."""
    compose(context, "down --volumes --remove-orphans", ComposeTarget(project=project, profiles=ALL_PROFILES), pty=True)


def development_credentials(settings: DevSettings) -> dict[str, str]:
    """The token of each stored credential the shipped examples name, by credential name.

    A value the shell exports in INFRAHUB_SYNC_DEV_INFRAHUB_TOKEN or INFRAHUB_SYNC_DEV_NETBOX_TOKEN
    wins. Without one, `infrahub-token` is the initial admin token of the stack's own
    Infrahub, and `netbox-token` is the local NetBox's development token with the `preview`
    and `demo` presets or while the local NetBox runs. A credential with no value is left out.
    """
    infrahub = os.environ.get(INFRAHUB_CREDENTIAL_VARIABLE) or settings.infrahub_admin_token
    netbox = os.environ.get(NETBOX_CREDENTIAL_VARIABLE, "")
    if not netbox and settings.netbox_credential:
        netbox = netbox_token(load_netbox_env())
    values = {INFRAHUB_CREDENTIAL: infrahub, NETBOX_CREDENTIAL: netbox}
    return {name: value for name, value in values.items() if value}


def _open_client(service_url: str, token: str) -> SyncClient:
    """Open the shared Sync API client; imported here so the tasks package loads without it."""
    from infrahub_sync.client import SyncClient  # noqa: PLC0415 -- lazy, as the other HTTP imports of this module

    return SyncClient(service_url, token)


def store_development_credentials(service_url: str, admin_token: str, values: Mapping[str, str]) -> None:
    """Store each development credential in the Sync API, as the `admin` account.

    A credential that does not exist is created; one that exists gets the value again, so the
    step can run on every start. The values go to the Sync API in a request body only: no
    value is printed, logged, written to a file or passed on a command line.

    A Sync API without an encryption key stores no credential. That case is printed and does
    not stop the task, because the stack still serves every request that needs no stored
    credential.

    Raises:
        DevStackError: the Sync API has no API token for `admin`, cannot be reached, or
            refuses a credential for another reason. The message names the credential and
            the refusal code, never a value.
    """
    from infrahub_sync.client import APIError, SyncClientError  # noqa: PLC0415 -- lazy, see `_open_client`

    if not values:
        print(f" - [{NAMESPACE}] No development credential to store: the stack has no token for Infrahub or NetBox")
        return
    names = ", ".join(values)
    if not admin_token:
        msg = f"the Sync API has no {ADMIN_TOKEN_VARIABLE}, so the tasks cannot store the credentials {names}"
        raise DevStackError(msg)
    current = ""
    try:
        with _open_client(service_url, admin_token) as client:
            for current, token in values.items():
                _store_credential(client, current, token)
    except APIError as exc:
        if exc.code == KEY_NOT_CONFIGURED_CODE:
            print(
                f" - [{NAMESPACE}] The Sync API has no {ENCRYPTION_KEY_VARIABLE}, so it stores no credential; "
                f"not stored: {names}. A package that names one of them cannot run"
            )
            return
        msg = f"the Sync API refused the stored credential {current} ({exc.status} {exc.code})"
        raise DevStackError(msg) from exc
    except SyncClientError as exc:
        msg = f"the stored credentials {names} could not be sent to the Sync API at {service_url}: {type(exc).__name__}"
        raise DevStackError(msg) from exc
    print(f" - [{NAMESPACE}] Stored the credentials the shipped examples name: {names}")


def _store_credential(client: SyncClient, name: str, token: str) -> None:
    """Create one stored credential, or replace its value when it exists."""
    from infrahub_sync.client import APIError  # noqa: PLC0415 -- lazy, see `_open_client`

    try:
        client.create_credential(name, token=token, description="Development stack: stored by `invoke dev.start`")
    except APIError as exc:
        if exc.code != CREDENTIAL_EXISTS_CODE:
            raise
        client.set_credential_value(name, token=token)


def _store_stack_credentials(settings: DevSettings) -> None:
    """Store the development credentials in the stack's Sync API, once its containers run."""
    store_development_credentials(settings.sync_api_url, settings.admin_token, development_credentials(settings))


def _attach_worker(context: Context, settings: DevSettings) -> None:
    """Connect the worker to NetBox's network and, in network mode, to the named Infrahub network."""
    attach_dev_worker(context, load_netbox_env(), project=settings.project)
    if not settings.infrahub_network:
        return
    if connect_dev_worker(context, settings.infrahub_network, project=settings.project):
        print(
            f" - [{NAMESPACE}] The worker is on {settings.infrahub_network}; "
            f"it reaches Infrahub at {settings.worker_infrahub_url}"
        )
    else:
        print(
            f" - [{NAMESPACE}] Network {settings.infrahub_network} does not exist or the worker is missing; "
            "the worker cannot reach that Infrahub"
        )


def bearer_label(admin_token: str) -> str:
    """Return what the URLs print for the Sync API's bearer token.

    The default token of `admin` is a public development value, so it is printed when the
    token equals it exactly. A token set through ADMIN_ACCOUNT_TOKEN is the developer's own:
    it is named by the variable, never printed.
    """
    if admin_token == API_TOKEN:
        return API_TOKEN
    return "from ADMIN_ACCOUNT_TOKEN"


def _print_urls(settings: DevSettings, *, host_worker: bool = False) -> None:
    bearer = bearer_label(settings.admin_token)
    print(f" - [{NAMESPACE}] Project     {settings.project}")
    print(f" - [{NAMESPACE}] Preset      {settings.preset.name}: {settings.preset.summary}")
    print(f" - [{NAMESPACE}] Sync API    {settings.sync_api_url}  (bearer {bearer})")
    print(f" - [{NAMESPACE}] Prefect UI  {settings.prefect_url}")
    if settings.infrahub is not None and host_worker:
        print(f" - [{NAMESPACE}] Infrahub    {settings.infrahub_url}  (also for a package the host worker runs)")
    elif settings.infrahub is not None:
        print(f" - [{NAMESPACE}] Infrahub    {settings.infrahub_url}  (worker: {settings.worker_infrahub_url})")
    elif settings.infrahub_network:
        print(f" - [{NAMESPACE}] Infrahub    {settings.worker_infrahub_url} on {settings.infrahub_network}")
    elif host_worker:
        print(f" - [{NAMESPACE}] Infrahub    not part of this stack; the host worker uses the URL a package names")
    else:
        print(
            f" - [{NAMESPACE}] Infrahub    {settings.worker_infrahub_url}  "
            f"(not part of this stack; {INFRAHUB_URL_VARIABLE} changes it)"
        )


def _infrahub_reachable(address: str) -> bool:
    """Report whether Infrahub answers at all; a stopped stack lets the suite report itself."""
    import httpx  # noqa: PLC0415 -- lazy so importing the tasks package never requires the service extras

    try:
        httpx.get(f"{address}/api/config", timeout=5)
    except httpx.HTTPError:
        return False
    return True


def _start_settings(context: Context, network: str = "", preset: str = "") -> DevSettings:
    """The settings of a task that starts a preset, refused when it would expose Infrahub."""
    settings = dev_settings(context, infrahub_network=network, preset=preset)
    require_private_infrahub(settings.infrahub, settings.infrahub_admin_token)
    return settings


def _seed_settings(context: Context) -> DevSettings:
    settings = dev_settings(context)
    if settings.infrahub is None and settings.infrahub_network:
        msg = (
            f"dev.seed and dev.smoke write to the stack's own Infrahub; {INFRAHUB_NETWORK_VARIABLE} "
            f"names {settings.infrahub_network}, whose address on this host is not known"
        )
        raise DevStackError(msg)
    if settings.infrahub is None:
        msg = (
            "dev.seed and dev.smoke write to the stack's own Infrahub, and no local Infrahub runs "
            f"(preset {settings.preset.name!r}); start one with `uv run invoke dev.start --preset infrahub`"
        )
        raise DevStackError(msg)
    return settings


def _start_netbox(context: Context, settings: DevSettings) -> None:
    """Make the local NetBox run when the preset includes it, before the worker is created."""
    if settings.preset.netbox:
        ensure_netbox(context, load_netbox_env(), settings.project)


def _publish_local(context: Context) -> None:
    """Run `adapters.publish-local`: the wheels, the simple index and the certificates of the package index."""
    publish_local_task(context)


def _publish_package_index(context: Context, settings: DevSettings) -> None:
    """Write the package index before the containers start, when the preset includes it: `preview` and `demo`.

    The `package-index` service refuses to start without the folder, and the Sync services
    trust the development certificate authority only once it exists.
    """
    if settings.preset.package_index:
        print(f" - [{NAMESPACE}] Building the adapter packages into the package index (adapters.publish-local)")
        _publish_local(context)


def _seed_preview(context: Context, settings: DevSettings) -> None:
    """Load the smoke dataset into the local Infrahub when the preset includes it: `preview`, never `demo`."""
    if settings.preset.smoke_dataset and settings.infrahub is not None:
        load_smoke_dataset(context, settings.infrahub_url, settings.infrahub_admin_token)


def _report_left_running(context: Context, settings: DevSettings) -> None:
    """Name the local Infrahub when it still runs from an earlier, larger preset.

    `up` starts the preset's services and leaves every other container as it is, so a
    move to a lighter preset does not stop Infrahub.
    """
    if settings.infrahub is not None or "infrahub-server" not in _running_services(context, settings.project):
        return
    print(
        f" - [{NAMESPACE}] The local Infrahub from an earlier preset still runs; the {settings.preset.name!r} "
        "preset does not use it. `uv run invoke dev.stop` stops every container of the stack"
    )


def _rebuild_when_stale(context: Context, settings: DevSettings) -> None:
    """Build the stack's image when it is missing or was built from other build inputs."""
    if rebuild_decision(context, settings.image) == "build":
        print(f" - [{NAMESPACE}] {settings.image} is missing or was built from other build inputs; building it")
        _build(context, project=settings.project)


def _on_loopback(url: str, publication: Publication) -> str:
    """Return `url` with its host and port replaced by the publication's, keeping its credentials."""
    parts = urlsplit(url)
    userinfo = parts.netloc.rpartition("@")[0]
    netloc = f"{userinfo}@{publication.address}" if userinfo else publication.address
    return urlunsplit(parts._replace(netloc=netloc))


def host_object_store_url(settings: DevSettings, endpoint: str) -> str:
    """The object store endpoint a host process uses, from the endpoint its container gets.

    An endpoint that names the bundled store's service moves onto the store's loopback
    publication; any other endpoint is an external store and is kept as it is. An endpoint
    the URL parser refuses is kept too, so `sync-bootstrap` reports it by name.

    Raises:
        DevStackError: when the endpoint names the bundled store but the file leaves the
            store out, for example with INFRAHUB_SYNC_BUNDLED_OBJECT_STORE=0. The message
            never prints the endpoint, which can carry a user name and password.
    """
    try:
        host = urlsplit(endpoint).hostname
    except ValueError:
        return endpoint
    if host != BUNDLED_STORE_SERVICE:
        return endpoint
    if settings.object_store is None:
        msg = (
            f"{S3_ENDPOINT_VARIABLE} names the bundled store, but {DEV_COMPOSE_FILE} leaves the "
            f"{BUNDLED_STORE_SERVICE} service out or does not publish it; set {S3_ENDPOINT_VARIABLE} to the "
            f"external store, or unset {BUNDLED_STORE_VARIABLE} to run the bundled store"
        )
        raise DevStackError(msg)
    return _on_loopback(endpoint, settings.object_store)


def host_environment(
    settings: DevSettings, service: Literal["sync-api", "sync-worker", "sync-build-worker"]
) -> dict[str, str]:
    """Use the corresponding container environment for a host API or worker process.

    The settings are the ones the selected Compose service would get, so a
    shell variable that changes the containers changes the host processes too. Only the
    addresses and paths differ: PostgreSQL, the bundled object store and the Prefect
    server are reached on their loopback publications instead of their service names, an
    external object store is reached at its own endpoint, and the CA directory is the
    host directory INFRAHUB_SYNC_CA_CERTIFICATES names. A variable resolved to an empty
    value is left out, so the shell's own value, if any, applies.
    """
    if settings.postgres is None:
        msg = f"{DEV_COMPOSE_FILE} must publish postgres for the host processes"
        raise DevStackError(msg)
    source, binds = {
        "sync-api": (settings.api_environment, settings.api_binds),
        "sync-worker": (settings.worker_environment, settings.worker_binds),
        "sync-build-worker": (settings.build_environment, settings.build_binds),
    }[service]
    environment = {key: value for key, value in source.items() if value}
    if DATABASE_URL_VARIABLE not in environment:
        msg = f"{service} has no {DATABASE_URL_VARIABLE} in {DEV_COMPOSE_FILE}"
        raise DevStackError(msg)
    environment[DATABASE_URL_VARIABLE] = _on_loopback(environment[DATABASE_URL_VARIABLE], settings.postgres)
    if S3_ENDPOINT_VARIABLE in environment:
        environment[S3_ENDPOINT_VARIABLE] = host_object_store_url(settings, environment[S3_ENDPOINT_VARIABLE])
    # The container path exists only in the container. A bind mount there carries the
    # host directory of INFRAHUB_SYNC_CA_CERTIFICATES; without one, the mount is the
    # empty named volume and the host processes trust no extra certificate.
    ca_directory = environment.pop(CA_DIRECTORY_VARIABLE, "")
    if ca_directory in binds:
        environment[CA_DIRECTORY_VARIABLE] = binds[ca_directory]
    environment["PREFECT_API_URL"] = f"{settings.prefect_url}/api"
    if service == "sync-api":
        environment["INFRAHUB_SYNC_SERVICE_HOST"] = HOST_PROCESS_ADDRESS
    else:
        # The container reaches the Sync API by its service name; the host process reaches the
        # loopback publication, where `dev.api` or the `sync-api` container listens.
        environment[WORKER_API_URL_VARIABLE] = settings.sync_api_url
    if service == "sync-build-worker":
        environment["INFRAHUB_SYNC_BUILD_NETRC_FILE"] = settings.build_netrc
        index = settings.package_index_publication
        if index is not None:
            variable = "INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS"
            environment[variable] = " ".join(
                f"https://localhost:{index.port}/simple/" if url == DEMO_PACKAGE_INDEX else url
                for url in environment.get(variable, "").split()
            )
    elif service == "sync-worker":
        # Invoke inherits the launching shell, which can also configure the build worker.
        for key in (
            "INFRAHUB_SYNC_BUILD_NETRC_FILE",
            "INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS",
            "INFRAHUB_SYNC_BUILD_INDEX_URL",
        ):
            if key in os.environ:
                environment[key] = ""
    return environment


def api_command(settings: DevSettings) -> str:
    """The Sync API on the host, on loopback and on the port the `sync-api` container publishes."""
    return (
        f"{shlex.quote(sys.executable)} -m uvicorn --factory {API_FACTORY} "
        f"--host {HOST_PROCESS_ADDRESS} --port {shlex.quote(settings.sync_api.port)}"
    )


def worker_command(settings: DevSettings) -> str:
    """The Sync worker on the host, polling the stack's work pool."""
    return f"{shlex.quote(sys.executable)} -m infrahub_sync.service.worker --pool {shlex.quote(settings.work_pool)}"


def _running_services(context: Context, project: str = "") -> set[str]:
    """Return the stack's services that have a running container; no project means the file's own."""
    command = f"{_compose_command(project, ALL_PROFILES)} ps --services --status running"
    with context.cd(ESCAPED_REPO_PATH):
        result = context.run(command, hide=True, warn=True, pty=False)
    if result is None or not result.ok:
        return set()
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def in_dependencies_mode(context: Context, settings: DevSettings) -> bool:
    """Report whether the stack runs as `dev.deps` left it: core services up, no Sync API container.

    Read from Docker, not from a file the tasks write, so it holds however the stack
    was started. A stack that is not running at all is not in dependencies mode; the
    smoke suite then reports the stack's state itself.
    """
    running = _running_services(context, settings.project)
    return BUILD_SERVICE in running and "sync-api" not in running


def check_host_processes(settings: DevSettings) -> None:
    """Fail naming the missing host process, from the Sync API's `GET /api/health` alone.

    The health report answers 200 when every component is up and 503 when one is down; both
    carry the report, and only its `workers` section matters here. No answer, or an answer that
    is not a report, names `dev.api`. A report whose work pool could not be read, or that counts
    no live worker, names `dev.worker`. The Sync API reads the workers from Prefect itself, so
    this check never calls the Prefect API.
    """
    import httpx  # noqa: PLC0415 -- lazy so importing the tasks package never requires the service extras

    health_url = f"{settings.sync_api_url}/api/health"
    not_answering = f"The Sync API does not answer at {health_url}; start it with `uv run invoke dev.api`"
    try:
        response = httpx.get(health_url, timeout=10)
        body = response.json()
    except (httpx.HTTPError, ValueError):
        raise DevStackError(not_answering) from None
    if not isinstance(body, dict):
        raise DevStackError(not_answering)
    workers = body.get("workers")
    if (
        response.status_code not in {200, 503}
        or body.get("status") not in {"healthy", "unhealthy"}
        or not isinstance(workers, dict)
        or workers.get("state") not in {"known", "unknown"}
    ):
        raise DevStackError(not_answering)
    if workers["state"] == "unknown" or workers.get("live_workers") == 0:
        msg = (
            f"The Sync API reports no live worker (workers {workers['state']}, "
            f"live workers {workers.get('live_workers')}); start it with `uv run invoke dev.worker`"
        )
        raise DevStackError(msg)


def api_port_projects(context: Context, settings: DevSettings) -> list[str] | None:
    """Return the Compose project of each container that publishes the Sync API port on the host.

    A container that no Compose project started gives an empty name. The list is empty when no
    container publishes the port, as in dependencies mode, where `dev.api` listens on the host.
    `None` means that Docker did not list the containers.

    The `publish` filter of `docker ps` matches the port inside the container, not the host port,
    so the command lists every running container with its publications and the host side is read
    here.
    """
    port = int(settings.sync_api.port)
    row_format = shlex.quote(f'{{{{.Label "{COMPOSE_PROJECT_LABEL}"}}}}\t{{{{.Ports}}}}')
    result = context.run(f"docker ps --format {row_format}", hide=True, warn=True, pty=False)
    if result is None or not result.ok:
        return None
    projects = []
    for row in result.stdout.splitlines():
        project, _, ports = row.partition("\t")
        if publishes_host_port(ports, port):
            projects.append(project.strip())
    return projects


# One publication in the `Ports` column of `docker ps`: `0.0.0.0:8001->8000/tcp`,
# `[::]:8001->8000/tcp`, or a range such as `127.0.0.1:7000-7001->7000-7001/tcp`.
_HOST_PUBLICATION = re.compile(r":(?P<first>\d+)(?:-(?P<last>\d+))?->")


def publishes_host_port(ports: str, port: int) -> bool:
    """Return whether the `Ports` column of `docker ps` publishes `port` on the host."""
    for match in _HOST_PUBLICATION.finditer(ports):
        first = int(match["first"])
        last = int(match["last"] or first)
        if first <= port <= last:
            return True
    return False


def smoke_stack_mismatch(context: Context, settings: DevSettings) -> str | None:
    """Return why the smoke suite must not run against the Sync API port, or `None` when it may.

    The smoke suite writes to the stack that answers at the Sync API port. It runs only when no
    container publishes that port (dependencies mode) or when each container that does belongs to
    `settings.project`, the Compose project that `dev.smoke` names (spec 031, FR-070). When Docker
    does not list the containers, the owner of the port is not known, and the suite does not run.
    """
    port = settings.sync_api.port
    projects = api_port_projects(context, settings)
    if projects is None:
        return f"Docker did not list the containers, so the Compose project that publishes port {port} is not known"
    others = sorted({project or "(no Compose project)" for project in projects if project != settings.project})
    if not others:
        return None
    return (
        f"the container that publishes port {port} belongs to the Compose project {', '.join(others)}, "
        f"not to {settings.project}, which `invoke dev.smoke` names"
    )


# ----- The `dev` namespace -----------------------------------------------------------------


@task(name="build")
def dev_build(context: Context, no_cache: bool = False) -> None:  # noqa: FBT001, FBT002 -- Invoke boolean flag idiom
    """Build infrahub-sync:dev from the working tree, labelled with its build inputs."""
    settings = dev_settings(context)
    _build(context, no_cache=no_cache, project=settings.project)
    print(f" - [{NAMESPACE}] Built {settings.image}; start it with `uv run invoke dev.start`")


_START_HELP = {
    "preset": PRESET_HELP + f". Default: {PRESET_VARIABLE}, else what runs, else {DEFAULT_PRESET}",
    "infrahub-network": "Use the Infrahub on this Docker network; the preset is then `sync`",
}


def _start_stack(context: Context, *, preset: str = "", infrahub_network: str = "") -> None:
    """Start one preset in containers: what `dev.start`, `dev.infrahub` and `dev.preview` run."""
    _run_stack(context, _start_settings(context, infrahub_network, preset))


def _run_stack(context: Context, settings: DevSettings) -> None:
    """Start the containers of resolved settings, store the development credentials, seed, print the URLs.

    The credentials are stored through the Sync API once `up --wait` reports it healthy. The
    smoke dataset is loaded only when the preset has it.
    """
    _rebuild_when_stale(context, settings)
    _start_netbox(context, settings)
    _publish_package_index(context, settings)
    compose(
        context,
        f"up --detach --wait --wait-timeout {WAIT_TIMEOUT_SECONDS}",
        ComposeTarget(project=settings.project, profiles=settings.profiles),
        pty=True,
    )
    _attach_worker(context, settings)
    _store_stack_credentials(settings)
    _report_left_running(context, settings)
    _seed_preview(context, settings)
    _print_urls(settings)
    print(f" - [{NAMESPACE}] After a Python change: `uv run invoke dev.restart`")
    print(f" - [{NAMESPACE}] After a web interface change: `uv run invoke dev.start`")


@task(name="start", help=_START_HELP)
def dev_start(context: Context, preset: str = "", infrahub_network: str = "") -> None:
    """Start the core and Sync services, and the preset's Infrahub and NetBox; rebuild the image when needed.

    The preset is --preset, else INFRAHUB_SYNC_DEV_PRESET, else the one the running
    containers show, else `sync`. With --infrahub-network NAME (or
    INFRAHUB_SYNC_DEV_INFRAHUB_NETWORK), the preset is `sync` and the worker joins NAME.
    When the local NetBox runs, the worker also joins NetBox's network. Refuses to start
    when INFRAHUB_BIND_ADDRESS publishes Infrahub beyond loopback and
    INFRAHUB_INITIAL_ADMIN_TOKEN keeps the public default.
    """
    _start_stack(context, preset=preset, infrahub_network=infrahub_network)


@task(name="infrahub")
def dev_infrahub(context: Context) -> None:
    """Start the `infrahub` preset: the Sync services and a local Infrahub (`dev.start --preset infrahub`)."""
    _start_stack(context, preset="infrahub")


@task(name="preview")
def dev_preview(context: Context) -> None:
    """Start the `preview` preset: a local Infrahub, the local NetBox, the package index and the smoke dataset.

    The same as `dev.start --preset preview`. Runs `adapters.publish-local` first. A NetBox that
    does not exist yet gets the `demo` dataset; an existing NetBox keeps its data. The smoke
    dataset is written to the local Infrahub, as `dev.seed` does.
    """
    _start_stack(context, preset="preview")


@task(name="restart")
def dev_restart(context: Context) -> None:
    """Recreate the Sync containers so they import the mounted source again; no rebuild."""
    settings = dev_settings(context)
    services = " ".join(SYNC_SERVICES)
    compose(
        context,
        f"up --detach --wait --wait-timeout {WAIT_TIMEOUT_SECONDS} --force-recreate --no-deps {services}",
        ComposeTarget(project=settings.project, profiles=settings.profiles),
        pty=True,
    )
    _attach_worker(context, settings)
    print(f" - [{NAMESPACE}] Recreated {services}")


@task(name="stop")
def dev_stop(context: Context) -> None:
    """Stop the containers and keep their volumes."""
    compose(context, "stop", ComposeTarget(project=stack_project(context), profiles=ALL_PROFILES), pty=True)
    print(f" - [{NAMESPACE}] Stopped; `uv run invoke dev.start` starts it again with its data")


@task(name="destroy")
def dev_destroy(context: Context) -> None:
    """Remove the containers and their volumes; keep the image.

    Destructive by design: the Postgres databases, the object store's buckets and the
    Infrahub data go with it, which is what makes the next `dev.start` a first start again.
    """
    project, image = _stack_identity(context)
    _destroy(context, project=project)
    print(f" - [{NAMESPACE}] Removed the stack and its data; {image} is kept")


@task(name="status")
def dev_status(context: Context) -> None:
    """Show the containers, their health and the URLs."""
    settings = dev_settings(context)
    compose(context, "ps --all", ComposeTarget(project=settings.project, profiles=ALL_PROFILES))
    _print_urls(settings)


@task(name="logs", help={"name": "The Compose service", "lines": "How many lines from the end"})
def dev_logs(context: Context, name: str = "sync-api", lines: int = 50) -> None:
    """Show the last lines of one service's logs."""
    compose(
        context,
        f"logs --no-color --tail {int(lines)} {shlex.quote(name)}",
        ComposeTarget(project=stack_project(context), profiles=ALL_PROFILES),
    )


@task(name="seed")
def dev_seed(context: Context) -> None:
    """Load the smoke dataset into the stack's Infrahub: schema, shared device, smoke branch."""
    settings = _seed_settings(context)
    load_smoke_dataset(context, settings.infrahub_url, settings.infrahub_admin_token)


@task(name="smoke")
def dev_smoke(context: Context) -> None:
    """Seed the smoke dataset, then run the smoke suite against the running stack."""
    settings = _seed_settings(context)
    # The seed and the suite write; neither may reach a stack of another Compose project.
    mismatch = smoke_stack_mismatch(context, settings)
    if mismatch is not None:
        msg = f"{mismatch}; the smoke dataset and the smoke suite write only to the stack that dev.smoke names"
        raise DevStackError(msg)
    stack = "dev"
    if in_dependencies_mode(context, settings):
        print(
            f" - [{NAMESPACE}] No Sync containers run; checking dev.api and dev.worker through {settings.sync_api_url}/api/health"
        )
        check_host_processes(settings)
        stack = DEPS_SMOKE_STACK
    if _infrahub_reachable(settings.infrahub_url):
        print(f" - [{NAMESPACE}] The smoke suite writes, so it seeds first")
        load_smoke_dataset(context, settings.infrahub_url, settings.infrahub_admin_token)
    else:
        print(f" - [{NAMESPACE}] Infrahub is not reachable; the smoke suite will report the stack's state")
    print(f" - [{NAMESPACE}] Running the smoke suite against {settings.project}")
    with context.cd(ESCAPED_REPO_PATH):
        # Single-process deliberately: the suite's modules share one Infrahub branch and
        # one Prefect deployment, and its collection hook orders them against each other.
        context.run(SMOKE_COMMAND, env={SMOKE_STACK_VARIABLE: stack})


@task(name="deps", help=_START_HELP)
def dev_deps(context: Context, preset: str = "", infrahub_network: str = "") -> None:
    """Start the core services, and the preset's Infrahub and NetBox, for a Sync API and worker run on the host.

    Rebuilds the image when its inputs changed, starts the containers, converges the
    database, the bucket, the work pools and their deployments with a one-off `sync-bootstrap`
    container, prints the URLs and returns. Run `dev.api` and `dev.worker` in separate
    terminals. For source builds, also run `dev.build-worker` with the same preset. The preset is chosen as `dev.start` chooses it. Without a local
    Infrahub (the `sync` preset, or --infrahub-network NAME), the host worker reaches the
    Infrahub at INFRAHUB_SYNC_DEV_INFRAHUB_URL, which must be an address the host can
    resolve. Refuses to start when INFRAHUB_BIND_ADDRESS publishes Infrahub beyond
    loopback and INFRAHUB_INITIAL_ADMIN_TOKEN keeps the public default.
    """
    settings = _start_settings(context, infrahub_network, preset)
    # Refuses the bundled store's endpoint without the bundled store before anything starts.
    object_store = host_object_store_url(settings, settings.worker_environment.get(S3_ENDPOINT_VARIABLE, ""))
    _rebuild_when_stale(context, settings)
    _start_netbox(context, settings)
    _publish_package_index(context, settings)
    profiles = settings.preset.deps_profiles
    compose(
        context,
        f"up --detach --wait --wait-timeout {WAIT_TIMEOUT_SECONDS}",
        ComposeTarget(project=settings.project, profiles=profiles),
        pty=True,
    )
    compose(
        context,
        "run --rm --no-deps sync-bootstrap",
        ComposeTarget(project=settings.project, profiles=profiles),
        pty=True,
    )
    _report_left_running(context, settings)
    _seed_preview(context, settings)
    _print_urls(settings, host_worker=True)
    print(f" - [{NAMESPACE}] PostgreSQL  {_publication_address(settings.postgres)}")
    print(f" - [{NAMESPACE}] Object store {object_store or 'not set'}")
    print(f" - [{NAMESPACE}] Next: run `uv run invoke dev.api` and `uv run invoke dev.worker` in separate terminals")
    print(
        f" - [{NAMESPACE}] For source builds, also run `uv run invoke dev.build-worker --preset {settings.preset.name}`"
    )
    print(
        f" - [{NAMESPACE}] No Sync API runs yet, so no credential is stored; once `dev.api` runs, create the "
        f"credentials a package names with `uv run infrahub-sync credentials create`, for example {INFRAHUB_CREDENTIAL}"
    )


@task(name="api")
def dev_api(context: Context) -> None:
    """Run the Sync API on the host, in the foreground, against the `dev.deps` containers."""
    settings = dev_settings(context)
    environment = host_environment(settings, "sync-api")
    print(f" - [{NAMESPACE}] Sync API on {settings.sync_api_url}; Ctrl-C stops it")
    with context.cd(ESCAPED_REPO_PATH):
        context.run(api_command(settings), env=environment, pty=True)


@task(name="worker")
def dev_worker(context: Context) -> None:
    """Run the Sync worker on the host, in the foreground, against the `dev.deps` containers."""
    settings = dev_settings(context)
    environment = host_environment(settings, "sync-worker")
    print(f" - [{NAMESPACE}] Worker on work pool {settings.work_pool}; Ctrl-C stops it")
    with context.cd(ESCAPED_REPO_PATH):
        context.run(worker_command(settings), env=environment, pty=True)


@task(name="build-worker")
def dev_build_worker(context: Context, preset: str = "") -> None:
    """Run the dedicated adapter build worker on the host against the dev.deps services."""
    settings = dev_settings(context, preset=preset)
    environment = host_environment(settings, "sync-build-worker")
    pool = environment["INFRAHUB_SYNC_BUILD_WORK_POOL"]
    command = f"{shlex.quote(sys.executable)} -m infrahub_sync.service.worker --pool {shlex.quote(pool)} --role build"
    # Each worker writes its own heartbeat file under TMPDIR.
    with tempfile.TemporaryDirectory(prefix="infrahub-sync-build-") as directory, context.cd(ESCAPED_REPO_PATH):
        context.run(command, env={**environment, "TMPDIR": directory}, pty=True)


def _frontend_submodule_present() -> bool:
    return (REPO_BASE / FRONTEND_UI_PACKAGE / "package.json").is_file()


def _fetch_frontend_submodule(context: Context) -> None:
    """Fetch the `frontend/vendor/infrahub` submodule when it is missing; the image build needs it too."""
    if not _frontend_submodule_present():
        with context.cd(ESCAPED_REPO_PATH):
            context.run(f"git submodule update --init {FRONTEND_SUBMODULE}", pty=True)


@task(name="frontend")
def dev_frontend(context: Context) -> None:
    """Run the web interface's development server on the host, against the stack's Sync API.

    Fetches the `frontend/vendor/infrahub` submodule when it is missing (a checkout it
    already holds is left as it is), installs the locked dependencies, then runs `pnpm dev`
    in the foreground. The server forwards `/api` to the Sync API unchanged and adds no
    token: the person signs in on the page with an account name and a password. The task prints
    how to sign in as `admin`: the variable that holds the password and its public default, never
    a password or a token the developer set.
    """
    settings = dev_settings(context)
    environment = {FRONTEND_URL_VARIABLE: settings.sync_api_url}
    _fetch_frontend_submodule(context)
    with context.cd(escape_path(REPO_BASE / FRONTEND_DIRECTORY)):
        context.run("pnpm install --frozen-lockfile", pty=True)
        print(f" - [{NAMESPACE}] Web interface on {FRONTEND_URL}, Sync API {settings.sync_api_url}; Ctrl-C stops it")
        print(
            f" - [{NAMESPACE}] Sign in on the page as admin, with the password in ADMIN_ACCOUNT_PASSWORD"
            f" (by default {ADMIN_PASSWORD})"
        )
        context.run("pnpm dev", env=environment, pty=True)


def _demo_environment(settings: DevSettings) -> dict[str, str]:
    """The variables `infrahub-sync demo prepare netbox` reads, for the stack's Infrahub and Sync API.

    The Sync token is the development token when the `admin` account still has it. With a
    token set through ADMIN_ACCOUNT_TOKEN, the command inherits INFRAHUB_SYNC_API_TOKEN from
    the shell, so the token never passes through this task.

    Raises:
        DevStackError: when the Sync API does not accept the development token and the
            shell does not set INFRAHUB_SYNC_API_TOKEN.
    """
    environment = {
        INFRAHUB_TOKEN_VARIABLE: settings.infrahub_admin_token,
        SYNC_URL_VARIABLE: settings.sync_api_url,
    }
    if bearer_label(settings.admin_token) == API_TOKEN:
        environment[SYNC_TOKEN_VARIABLE] = API_TOKEN
    elif not os.environ.get(SYNC_TOKEN_VARIABLE):
        msg = (
            f"the `admin` account's API token comes from ADMIN_ACCOUNT_TOKEN; set {SYNC_TOKEN_VARIABLE} "
            "to that token, or to another API token, before `uv run invoke dev.demo`"
        )
        raise DevStackError(msg)
    return environment


def _admin_token_label(token: str) -> str:
    """The Infrahub admin token as `dev.demo` prints it: the public development default, or the variable."""
    return token if token == PUBLIC_INFRAHUB_ADMIN_TOKEN else f"<from {INFRAHUB_ADMIN_TOKEN_VARIABLE}>"


def _report_demo_netbox(found: str) -> None:
    """Say which data the local NetBox holds: the `demo` dataset when it was new, else what is known."""
    if found == "absent":
        print(f" - [{NAMESPACE}] NetBox was new: loaded the {DEMO_DATASET!r} dataset")
        return
    dataset = recorded_dataset()
    held = f"it holds {dataset}, loaded from this checkout" if dataset else "the dataset it holds is not known"
    print(f" - [{NAMESPACE}] The local NetBox already existed and keeps its data; {held}")
    print(
        f" - [{NAMESPACE}] To load the {DEMO_DATASET!r} dataset: `uv run invoke netbox.seed --dataset {DEMO_DATASET}`"
    )


# How many lines of `demo prepare netbox` output a failure to read its result shows.
DEMO_OUTPUT_LINES = 4


def _prepare_demo(context: Context, settings: DevSettings, environment: Mapping[str, str]) -> dict[str, Any]:
    """Run `infrahub-sync demo prepare netbox --json` on the host and return the object it prints.

    Raises:
        DevStackError: when the command fails or prints no configuration ID and version.
    """
    command = " ".join(
        [
            DEMO_PREPARE_COMMAND,
            f"--netbox-url {shlex.quote(WORKER_NETBOX_URL)}",
            f"--infrahub-url {shlex.quote(WORKER_INFRAHUB_URL)}",
            f"--infrahub-address {shlex.quote(settings.infrahub_url)}",
            f"--branch {shlex.quote(DEMO_BRANCH)}",
            "--json",
        ]
    )
    print(f" - [{NAMESPACE}] Loading the demo schema, creating {DEMO_BRANCH} and registering the NetBox configuration")
    with context.cd(ESCAPED_REPO_PATH):
        result = context.run(command, env=dict(environment), hide="out", warn=True, pty=False)
    if result is None or not result.ok:
        msg = "`infrahub-sync demo prepare netbox` failed; its error is printed above"
        raise DevStackError(msg)
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    try:
        prepared = json.loads(lines[-1]) if lines else None
    except ValueError:
        prepared = None
    if not isinstance(prepared, dict) or "config_id" not in prepared or "version" not in prepared:
        msg = "`infrahub-sync demo prepare netbox --json` printed no configuration ID and version"
        if lines:
            # Standard output holds the result and any notes, never a token: tokens reach the
            # command through the environment, and its errors go to standard error.
            last_lines = "\n".join(f"   {line}" for line in lines[-DEMO_OUTPUT_LINES:])
            msg = f"{msg}; its last lines:\n{last_lines}"
        raise DevStackError(msg)
    return prepared


def _print_demo_next_steps(settings: DevSettings, prepared: Mapping[str, Any]) -> None:
    sync_token = bearer_label(settings.admin_token)
    if sync_token != API_TOKEN:
        sync_token = f"<{sync_token}>"
    config_id = shlex.quote(str(prepared["config_id"]))
    version = shlex.quote(str(prepared["version"]))
    print(f" - [{NAMESPACE}] schema: {prepared.get('schema', 'unknown')}")
    print(f" - [{NAMESPACE}] configuration: {prepared.get('configuration', 'unknown')}")
    print(f" - [{NAMESPACE}] branch: {prepared.get('branch_state', 'unknown')} {DEMO_BRANCH}")
    print(f" - [{NAMESPACE}] Configuration  {prepared['config_id']}, version {prepared['version']}")
    print(
        f" - [{NAMESPACE}] Web interface  {settings.sync_api_url}  (sign in as admin, with the password in "
        f"ADMIN_ACCOUNT_PASSWORD, by default {ADMIN_PASSWORD})"
    )
    print(f" - [{NAMESPACE}] Sync API       {settings.sync_api_url}")
    print(f" - [{NAMESPACE}] Next, a first plan on the {DEMO_BRANCH} branch:")
    print(
        f"     export INFRAHUB_ADDRESS={settings.infrahub_url} "
        f"{INFRAHUB_TOKEN_VARIABLE}={_admin_token_label(settings.infrahub_admin_token)}"
    )
    print(f"     export {SYNC_URL_VARIABLE}={settings.sync_api_url} {SYNC_TOKEN_VARIABLE}={sync_token}")
    print(
        f"     uv run infrahub-sync plan --config-id {config_id} --version {version} "
        f'--branch {DEMO_BRANCH} --reason "demo"'
    )


@task(name="demo")
def dev_demo(context: Context) -> None:
    """Start the `demo` preset and prepare it for the NetBox demo; then print the first plan's commands.

    Starts the core and Sync services, a local Infrahub, the local NetBox and the package index,
    after `adapters.publish-local`. A NetBox that does not exist yet gets the `demo` dataset; an
    existing NetBox keeps its data, and the task prints the command that reloads the `demo`
    dataset. The build worker reads https://package-index/simple/ as an additional index. Then
    runs `infrahub-sync demo prepare` on the
    host, from this checkout: it loads the demo schema into the local Infrahub and registers the
    NetBox configuration with the addresses the worker uses. The tokens pass in that command's
    environment, never as arguments. Running it again changes nothing and says so. It never
    plans, applies or approves.
    """
    settings = _start_settings(context, "", "demo")
    environment = _demo_environment(settings)
    found = netbox_state(context, load_netbox_env())
    _fetch_frontend_submodule(context)
    _run_stack(context, settings)
    _report_demo_netbox(found)
    prepared = _prepare_demo(context, settings, environment)
    _print_demo_next_steps(settings, prepared)


def _publication_address(publication: Publication | None) -> str:
    return publication.address if publication is not None else "not published"


ns = Collection(
    "dev",
    dev_build,
    dev_start,
    dev_infrahub,
    dev_preview,
    dev_restart,
    dev_stop,
    dev_destroy,
    dev_status,
    dev_logs,
    dev_seed,
    dev_smoke,
    dev_deps,
    dev_api,
    dev_worker,
    dev_build_worker,
    dev_frontend,
    dev_demo,
)
