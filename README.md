<!-- rumdl-disable MD041 -->
![Infrahub Logo](https://assets-global.website-files.com/657aff4a26dd8afbab24944b/657b0e0678f7fd35ce130776_Logo%20INFRAHUB.svg)
<!-- rumdl-enable MD041 -->

# Infrahub Sync

[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE.txt)

Infrahub Sync synchronizes infrastructure data between Infrahub and other systems, such
as NetBox, Nautobot, IP Fabric, and Slurp'it. You describe the source, the destination,
and the field mapping in one YAML sync configuration. The Sync service plans the
changes, you review the plan, and the service applies it.

This branch, `feature/v3-develop`, is V3, which is in testing. V3 runs as a service: a
Sync API, a worker, Prefect, PostgreSQL, and object storage. The `infrahub-sync`
command-line client sends requests to that service.

- **V3 documentation:** [feature-v3-develop.infrahub-sync.pages.dev](https://feature-v3-develop.infrahub-sync.pages.dev/),
  built from this branch.
- **OpsMill staff testing a V3 pre-release:** start at the internal
  [V3 start page](https://github.com/opsmill/infrahub-sync-process#readme).
- **V3 CLI:** install it from [PyPI](https://pypi.org/project/infrahub-sync/) at the version of
  your deployment: `uv tool install "infrahub-sync==<version>"`. Until version 3.0.0,
  PyPI holds only pre-releases of V3, which pip and uv install only when you name the version. See
  [Install the CLI](https://feature-v3-develop.infrahub-sync.pages.dev/deploy/install/install#install-the-cli).
- **V2** is the 2.x line on PyPI and on the `main` branch. Its documentation is at
  [docs.infrahub.app/sync](https://docs.infrahub.app/sync). To stay on V2, pin
  `infrahub-sync<3`.

Infrahub Sync is open source under Apache 2.0 and maintained by [OpsMill](https://opsmill.com)
as part of the [Infrahub](https://github.com/opsmill/infrahub) ecosystem.

---

## What You Can Do With It

- **Migrate from an existing source of truth, one model at a time.** Move data from
  NetBox, Nautobot, or another system into Infrahub while the existing system keeps
  running.
- **Keep Infrahub in sync with another system.** Run the same configuration again. Each
  run plans the differences between the source and Infrahub, and apply writes only those
  differences.
- **Build inventory from discovered equipment.** Read devices and addressing from a
  network discovery tool (IP Fabric, Slurp'it) into Infrahub.
- **Translate between data models.** Map fields in YAML with identifiers, references,
  static values, filters, and Jinja transforms.
- **Review changes before they are written.** `infrahub-sync plan` saves a plan, and
  `infrahub-sync apply` writes exactly the plan you reviewed, bound to its checksum.

---

## Two Ways to Run V3

- **Run from source** — to try the latest changes or use a Mac. Build and start the
  service from a checkout of `feature/v3-develop`, on any platform Docker supports,
  including Apple Silicon.
- **Run the container image** — to run a fixed version. Every release publishes a signed
  image for Linux amd64 and arm64 to `registry.opsmill.io/opsmill/infrahub-sync`, and the
  release tag's `docker-compose.yml` runs the whole service from it.

Both run the same Sync service. A source build has passed the pull request checks, but
not the release checks that each published image passes.

To run the container image, follow
[Install Infrahub Sync](https://feature-v3-develop.infrahub-sync.pages.dev/deploy/install/install).
To run from source, continue below.

---

<a id="run-it-locally-with-docker"></a>

## Run From Source

You need Docker, [uv](https://docs.astral.sh/uv/), and Python 3.11 to 3.13. The
development stack, `development/docker-compose.yml`, builds the image from your checkout, for your host's own architecture, and
runs the Sync API, the worker, PostgreSQL, object storage and Prefect. A preset adds a local
Infrahub, or a local Infrahub and NetBox:

```bash
uv sync --extra dev --extra prefect --extra service   # once
uv run invoke dev.start      # `sync` preset, or `infrahub` when a local Infrahub container exists
uv run invoke dev.infrahub   # the `infrahub` preset: adds a local Infrahub
uv run invoke dev.preview    # the `preview` preset: adds a local Infrahub, NetBox and sample data
uv run invoke dev.demo       # the `demo` preset: a local Infrahub and NetBox, ready for the NetBox demo
```

`dev.start` builds `infrahub-sync:dev` when the image is missing or its build inputs
(`development/Dockerfile`, `pyproject.toml`, `uv.lock`) changed. The stack mounts your checkout's code into
its containers, so after a code change run `uv run invoke dev.restart`.

| | |
|---|---|
| **Sync API** | `http://127.0.0.1:8001` — bearer token `infrahub-sync-dev-token` |
| **Prefect UI** | `http://127.0.0.1:4230` |
| **Infrahub** (`infrahub` and `preview` presets) | `http://127.0.0.1:8000` |
| **PostgreSQL** | `127.0.0.1:5440` |

```bash
curl -sf http://127.0.0.1:8001/api/version
curl -sf http://127.0.0.1:8001/api/health
```

The `sync` preset starts with no source and no destination, and `infrahub` adds an empty local
Infrahub as a destination. `preview` starts the local NetBox as a source and loads the smoke
dataset into the local Infrahub. To continue to a first sync from a
local NetBox into the stack's Infrahub, follow
[Run from source](https://feature-v3-develop.infrahub-sync.pages.dev/development-stack#run-from-source)
in the documentation. In short:

- With a local Infrahub, the worker reaches it at `http://infrahub-server:8000`. With the `sync`
  preset, it reaches an Infrahub on your machine at `http://host.docker.internal:8000`. To use an
  Infrahub started from Infrahub's own Compose file instead, run
  `export INFRAHUB_SYNC_DEV_INFRAHUB_NETWORK=infrahub_default` before `uv run invoke dev.start`.
  The later `dev.start` and `dev.restart` commands then keep the worker on that network.
- `uv run invoke netbox.seed --dataset demo` starts a local NetBox with the official demo
  data. The worker joins NetBox's network and reaches it at `http://netbox:8080`.
- `uv run invoke dev.start` stores the two credentials that the shipped examples name,
  `infrahub-token` and `netbox-token`, in the stack's Sync API. By default it uses the admin
  token of the stack's own Infrahub and, while the local NetBox runs, its development token. To
  store another value, for example the token of your own Infrahub, export
  `INFRAHUB_SYNC_DEV_INFRAHUB_TOKEN` or `INFRAHUB_SYNC_DEV_NETBOX_TOKEN`, then run
  `uv run invoke dev.start` again.

When you are finished, run `uv run invoke dev.destroy` to stop the stack and delete its data.

This build keeps its own BuildKit cache, so the first build starts with an empty cache.

---

## Example: NetBox → Infrahub

The repository includes a NetBox sync configuration at
`examples/netbox_to_infrahub/sync-configuration.yml`. This example registers it with a deployed Sync
service; edit the sync configuration's URLs for your NetBox and Infrahub first. For the local NetBox and
Infrahub above, run `uv run invoke netbox.demo-configuration --dev-stack` instead, then follow
[Run a first sync](https://feature-v3-develop.infrahub-sync.pages.dev/development-stack#run-a-first-sync).
Register the sync configuration once, then address the immutable configuration version returned by the
service:

```bash
export INFRAHUB_SYNC_API_URL=https://sync.example.com
export INFRAHUB_SYNC_API_TOKEN=<token>

# An administrator creates the two stored credentials that the sync configuration names.
# Each command asks for the token and does not echo it.
uv run infrahub-sync credentials create netbox-token
uv run infrahub-sync credentials create infrahub-token

uv run infrahub-sync configs register examples/netbox_to_infrahub/sync-configuration.yml \
  --reason "register NetBox import"
uv run infrahub-sync plan --config-id <config-id> --version <version> \
  --branch netbox-import --reason "review NetBox import"
uv run infrahub-sync runs plan <run-id> --detail
uv run infrahub-sync apply <run-id> --expected-checksum <checksum> \
  --branch netbox-import --reason "apply reviewed NetBox import"
```

The worker uses the source and destination URLs in the registered sync configuration. Environment
variables such as `NETBOX_URL` or `INFRAHUB_ADDRESS` do not change them. The tokens are stored
credentials: the Sync API stores each value encrypted, and the worker gets the values of a run
from the Sync API, not from its environment. Read the
[example prerequisites](examples/netbox_to_infrahub/README.md) before you register it.

For a complete walkthrough, see the
[NetBox-to-Infrahub tutorial](https://feature-v3-develop.infrahub-sync.pages.dev/tutorials/netbox-demo-to-infrahub).

---

## Operations

**Scheduling.** There is no built-in schedule. Start each run with the CLI or the Sync API,
for example from cron or a CI job. The service keeps a durable record of each run, so a
caller can use `--no-wait`, disconnect, and read the same run later.

**Observability.** Sync runs write lifecycle and adapter logs through Python logging.
Public Python API lifecycle records include structured attributes such as the run
identifier, operation, stage, and outcome. Forward these records to the logging system
your scheduler or runtime uses.

**Failure handling.** After a failed write, inspect the run record and the destination,
then create a fresh plan. A failed operation can have written part of its change, unless
the run records that it wrote nothing. See
[Create, review and apply a plan](https://feature-v3-develop.infrahub-sync.pages.dev/plan-and-apply/create-review-apply) for
recovery.

**Deletes.** A plan records the destination objects that have no match in the source.
Apply never executes those deletes.

---

## What's Included

### Pre-configured adapters

| Adapter | Direction supported |
|---|---|
| Infrahub | source or destination |
| NetBox | NetBox → Infrahub |
| Nautobot | Nautobot → Infrahub |
| IP Fabric | IP Fabric → Infrahub |
| Cisco ACI | Cisco ACI → Infrahub |
| Peering Manager | Peering Manager → Infrahub |
| Prometheus | Prometheus → Infrahub |
| Slurp'it | Slurp'it → Infrahub |
| Webex | Webex → Infrahub |
| Generic REST API | external system → Infrahub |

The Sync image carries no adapter. An Adapter Manager or an administrator installs each adapter version from a Git
repository, and each sync worker installs the vendor SDK that the version locks.

### Choosing your adapter

- If your source is in the table above, use that adapter.
- If your source has a REST API but no dedicated adapter (ServiceNow, Infoblox, internal
  IPAM, and others), start with the Generic REST API adapter. The `examples/` directory
  includes Generic REST API configurations for LibreNMS, Observium, Device42, and PeeringDB.
- A sync configuration can use the built-in `infrahub` adapter. Every other source, the Generic REST API
  adapter and a custom adapter included, needs an active version in the Sync API. The maintained
  source adapters live in `opsmill/infrahub-sync-adapters` and are installed from Git. See the
  [local adapters guide](https://feature-v3-develop.infrahub-sync.pages.dev/automate/build-an-adapter)
  and the template at `examples/custom_adapter/`.

### Components

- **Sync service.** The Sync API registers sync configurations, admits runs, and keeps
  run records, saved plans, and artifacts. The worker reads the source and destination and
  writes the reviewed plan.
- **Declarative YAML configuration.** Per-field mapping with 14 filter operations
  (including `regex` and `is_ip_within`), per-field transforms, custom Jinja filters, and
  cross-reference resolution. When `order` is omitted, the write order comes from the
  mapping's references.
- **Typer-based CLI.** Register and inspect sync configurations, create plan or sync
  runs, review saved plans, and apply a reviewed checksum through the Sync API.
- **Custom CA certificates.** Trust an internal CA for the CLI's connection to the Sync API. A
  Compose worker cannot trust a custom CA yet; see the custom certificates guide.

### Execution surfaces

| Surface | Use it for | Runtime requirements |
|---|---|---|
| CLI | Configuration registration, plan review, run admission, and reviewed-plan apply | Base installation and Sync API access |
| Python client | Typed access to every shipped Sync API resource | Base installation and Sync API access |
| Sync HTTP API | Authenticated remote runs, durable records and artifacts, reviewed apply, idempotency, and cancellation | `service` extra, Prefect, a work pool, a worker, and shared durable storage |

See the [Python API](https://feature-v3-develop.infrahub-sync.pages.dev/reference/python-api) and
[Sync HTTP API](https://feature-v3-develop.infrahub-sync.pages.dev/reference/sync-http-api) references
for their contracts and setup. The direct Prefect deployment is retired in 3.0 and refuses every
request; see Prefect remote run. For a live plan and apply from a checkout, follow
[Run a first sync](https://feature-v3-develop.infrahub-sync.pages.dev/development-stack#run-a-first-sync),
which imports the NetBox demo data into a local Infrahub.

---

## Going Deeper

| | |
|---|---|
| **Install and run** | [Install Infrahub Sync](https://feature-v3-develop.infrahub-sync.pages.dev/deploy/install/install) · [Create a sync project](https://feature-v3-develop.infrahub-sync.pages.dev/mapping/write-a-configuration) · [Create, review and apply a plan](https://feature-v3-develop.infrahub-sync.pages.dev/plan-and-apply/create-review-apply) |
| **Full documentation** | [Infrahub Sync V3 docs](https://feature-v3-develop.infrahub-sync.pages.dev/) |
| **All adapters** | [Choose an adapter](https://feature-v3-develop.infrahub-sync.pages.dev/integrations/overview) |
| **Configuration reference** | [Sync configuration reference](https://feature-v3-develop.infrahub-sync.pages.dev/reference/config) · [CLI reference](https://feature-v3-develop.infrahub-sync.pages.dev/reference/cli) |
| **Custom CA certificates** | [Custom certificates guide](https://feature-v3-develop.infrahub-sync.pages.dev/deploy/install/private-ca) |
| **Contribute** | [Contributing guide](https://feature-v3-develop.infrahub-sync.pages.dev/contributing) — development environment, tests, code standards · [Local development stack](https://feature-v3-develop.infrahub-sync.pages.dev/development-stack) — both local stacks |

---

## Questions or Contributing?

- **Report a bug or request a feature** — [GitHub Issues](https://github.com/opsmill/infrahub-sync/issues)
- **Discuss with the community** — [discord.gg/opsmill](https://discord.gg/opsmill)
- **Contribute code or docs** — see the [Contributing guide](https://feature-v3-develop.infrahub-sync.pages.dev/contributing)

---

## About Infrahub

[Infrahub](https://github.com/opsmill/infrahub) is an open source infrastructure data management and automation platform (Apache 2.0), developed by [OpsMill](https://opsmill.com). Infrastructure teams use it as a schema-driven source of truth with built-in version control and native integrations with Git, Ansible, and Terraform.
