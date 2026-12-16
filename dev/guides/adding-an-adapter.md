---
title: "Adding an adapter"
---

## Adding an adapter

> Part of: Develop > Guides | Related: [Adapter anatomy](../knowledge/adapter-anatomy.md), [Writing an adapter](../guidelines/writing-an-adapter.md), [Repository tour](../knowledge/repository-tour.md)

The procedure for connecting a new source system to Sync. This is the canonical procedure;
`AGENTS.md` links here. It was written from the code of specification 031 (registered adapters)
on 2026-11-26 and revised on 2026-12-08 for the install from Git and the move of the adapter projects to
`opsmill/infrahub-sync-adapters`, and on 2026-12-08 for the destination contract of spec 036. The
flow from install to plan in a development deployment was not run for this page.

A new source adapter is a project of its own under `adapters/<name>/` of the
[`opsmill/infrahub-sync-adapters`](https://github.com/opsmill/infrahub-sync-adapters) repository. This
repository holds no adapter project. An Adapter Manager or an administrator installs a
version of it through the Sync API, from a Git repository at a tag or a commit: the Sync API reads the
project, checks it and stores its files, and each sync worker installs the version with the libraries
of its lock. A run loads the active version of the adapter that its configuration names.
This guide lists the files of a project and the steps to add one. The `README.md` of that repository
describes how one project depends on another, such as `peeringmanager` on `genericrestapi`.

### What a deployment runs

The following rules apply to an adapter project. Sync provides `infrahub` directly, so that adapter
needs no installed version.

- **A run loads the installed directory of the active version.** The worker installs the active
  version of the adapter from its stored source into a directory of its own, compares that directory
  with its manifest before each run, and imports the two classes that the declaration names. It does
  not load an adapter from a file path, from the plugin loader, from an entry point or from a package
  installed next to Sync
  ([ADR 0061](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0061-only-registered-code-runs-in-a-run.md)).
- **A sync configuration names an adapter that has an active version.** Registration and validation of a
  sync configuration whose source, or whose destination other than `infrahub`, names an adapter with no
  active version give the finding `missing-adapter`. The source adapter is chosen by `source.name` only: a sync configuration that sets
  `source.adapter` is refused with the finding `adapter-override-not-supported`, and a sync configuration that
  sets `destination.adapter` is refused when it is read.
- **A run loads the active version of its adapter.** A configuration names an adapter, not an adapter
  version. A run of a configuration whose adapter has no active version is refused before any read
  with `adapter-not-installed`.
- **An installed adapter can declare the role `destination`.** Its declaration states the role
  `source`, `destination`, or both. A destination adapter follows the contract of
  [A destination adapter](#a-destination-adapter). Registration and the configuration check
  accept a configuration whose destination is such an adapter. A `plan` and a `sync` load the
  active version of the destination adapter and record it; `verify`, `apply` and `runs resume`
  load the version that the plan recorded, also after a newer install. The Infrahub adapter is
  part of the Sync package, in `infrahub_sync/adapters/`, and has no adapter version.

This guide is for an adapter that OpsMill maintains in `opsmill/infrahub-sync-adapters`. An author outside OpsMill
follows the public guide [Build an adapter](../../docs/docs/automate/build-an-adapter.mdx): the same project
files, installed from a Git repository under a name of their own.
[Build an adapter](../../docs/docs/automate/build-an-adapter.mdx#load-an-adapter-from-a-file-path-for-development-only) describes what a developer can still run from a
file path, and [Install and manage adapters](../../docs/docs/deploy/install/adapters.mdx) the commands of an
Adapter Manager and of an administrator.

### When to add an adapter

Add one when you need to read from a system that has no adapter yet. The maintained source adapters
are the projects `aci`, `genericrestapi`, `ipfabricsync`, `msgraphsync`, `nautobot`, `netbox`,
`peeringmanager`, `prometheus`, `slurpitsync` and `webex` under `adapters/` of that repository.

Before writing one, check whether you can avoid it:

- If the system has a REST API, a configuration of the `genericrestapi` adapter can be enough. When
  it is not, subclass `GenericrestapiAdapter` of the `genericrestapi` project, as
  `adapters/peeringmanager/` does.
- If an adapter already covers the system, you may only need a new configuration.

### Prerequisites

- A working development environment: `uv sync --extra dev --extra prefect --extra service`, with
  Python 3.11 to 3.13. See [Contributing](../../docs/docs/contributing.mdx).
- The program `uv` on the path, to lock the project.
- An understanding of [adapter anatomy](../knowledge/adapter-anatomy.md) and
  [schema mapping](../knowledge/schema-mapping.md).
- Read access to the source system.
- The destination schema: the Infrahub node kinds you will map to.

### Steps

#### Step 1: Create the adapter project

In `opsmill/infrahub-sync-adapters`, create the directory `adapters/<name>/`. A project holds:

```text
adapters/<name>/
├── pyproject.toml               # distribution infrahub-sync-<name>, with its own version
├── uv.lock                      # its own lock: the versions that a worker installs; the root lock does not name the project
├── infrahub-sync-adapter.json   # the declaration of the adapter
├── infrahub_sync_<name>/        # the adapter's package
├── tests/                       # the unit tests of the adapter; no __init__.py
└── changelog/                   # the news fragments of the adapter
```

The project depends on `infrahub-sync` with the range of Sync versions it supports, and on the vendor
client of the source system. A project is not a member of a uv workspace.

Commit the `uv.lock` of the project. A sync worker installs the libraries that the lock records, at the
versions of the lock, except the libraries that Sync provides. Run `uv lock` in the project directory
after each change of its `dependencies`: an install refuses a project with no lock, and a lock that does
not agree with `pyproject.toml`.

#### Step 2: Write the adapter classes

Write the adapter class and the model class in the adapter's package, for example
`infrahub_sync_mysystem/adapter.py`, and export both from its `__init__.py`:

```python
import mysystem_client
from diffsync import Adapter, DiffSyncModel

from infrahub_sync import DiffSyncMixin, DiffSyncModelMixin, SyncAdapter, SyncConfig
from infrahub_sync.configuration.credentials import select_runtime_credential


class MysystemAdapter(DiffSyncMixin, Adapter):
    type = "MySystem"

    def __init__(self, target: str, adapter: SyncAdapter, config: SyncConfig, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.target = target
        self.config = config
        self.client = self._create_client(adapter)

    def _create_client(self, adapter: SyncAdapter) -> mysystem_client.Client:
        settings = adapter.settings or {}
        url = select_runtime_credential(settings, "url", ("MYSYSTEM_ADDRESS",))
        token = select_runtime_credential(settings, "token", ("MYSYSTEM_TOKEN",))
        return mysystem_client.Client(url, token=token)

    def list_records(self, model_name, element): ...

    def record_to_data(self, record, element, model): ...


class MysystemModel(DiffSyncModelMixin, DiffSyncModel):
    pass
```

The vendor client is a dependency of the project, so the adapter imports it at the top of the module
like any other library. An adapter imports from Sync only the public names of `infrahub_sync` and the
shared helpers that stay in the Sync package: `infrahub_sync.adapters.utils`,
`infrahub_sync.adapters.references`, `infrahub_sync.adapters.rest_api_client` and
`infrahub_sync.adapters.endpoint_records`, with `configuration.credentials`, `cache.cursors`,
`load_report` and `plan.models`. Documenting this surface for authors outside OpsMill is not part of
specification 031.

Follow [Writing an adapter](../guidelines/writing-an-adapter.md): mixin first, `structlog`, and
credentials read through `select_runtime_credential`, never from a value written in a sync configuration.

#### Step 3: Implement `list_records` and `record_to_data`

The base class owns the read loop. For each mapping entry, `model_loader` calls `list_records`,
applies the entry's filters on the source side, and passes each record to `load_record`, which
runs the entry's transforms, calls `record_to_data` and stores the model. Implement the two
methods it calls:

```python
from infrahub_sync.adapters.references import peer_unique_id, peer_unique_ids, reference_is_required
from infrahub_sync.adapters.utils import get_value

def list_records(self, model_name, element):
    return self.client.get(element.mapping)

def record_to_data(self, record, element, model):
    source_id = self.record_source_id(record)
    data = {"local_id": source_id}
    for field in element.fields:
        if field.static is not None:
            data[field.name] = field.static
        elif field.mapping and not field.reference:
            data[field.name] = get_value(record, field.mapping)
        elif field.mapping and field.reference:
            peer = get_value(record, field.mapping)
            if not peer:
                continue
            resolve = peer_unique_ids if model.is_list(field.name) else peer_unique_id
            data[field.name] = resolve(
                self,
                field.reference,
                peer,
                owner=(element.name, source_id),
                field=field.name,
                required=reference_is_required(model, field.name),
            )
    return data
```

`record_to_data` always sets `local_id` to the source record ID, and resolves each reference with
`peer_unique_id`, or `peer_unique_ids` for a list of peers. Do not filter, transform or catch
errors in either method. On the source side, `load_record` records in the adapter's
`load_report` what it finds while it builds a record, and the plan reads each entry in one of
three ways:

- A value of the wrong type, a duplicate identity, a required peer that a filter removed, a
  peer the source does not return and a failed transform are problems of the record: the plan
  lists the problem and leaves the record out. A peer the source does not return through an
  optional relationship is listed too, and the record is kept without that relationship.
- A required peer that the read could not build makes the record a dependent: the plan lists
  it as left out, naming the record it depends on, with no problem of its own.
- An optional peer that the read could not build keeps the record without that relationship,
  in the kept records, with no problem of its own.

Any other error is raised as `RecordLoadError` and fails the plan; see
[The read loop](../knowledge/adapter-anatomy.md#the-read-loop). Override `record_source_id` when
your records do not name their ID `id`. `examples/custom_adapter/custom_adapter_src/custom_adapter.py`
has a complete version, including the single and list reference cases.

#### Step 4: Keep model writes inherited

Models inherit `create`, `update` and `delete` from DiffSync. V3 does not call these methods. A
source adapter implements no write. The writes of a run go through the planned-write surface
(`PlannedWriteDestination` in `infrahub_sync/plan/write_surface.py`);
[Planned writes and apply](../knowledge/planned-write-and-apply.md) describes it. A destination
adapter implements that surface, as [A destination adapter](#a-destination-adapter) describes.

#### Step 5: Write the declaration

`infrahub-sync-adapter.json` in the root of the project is the declaration of the adapter. Sync reads it as data and never imports the adapter to learn its facts. Validation of
a sync configuration uses the declaration of the active version of the adapter that its source names. The contract of
format version 1 is in `dev/specs/031-registered-adapters/contracts/adapter-file.md`.
`adapters/netbox/infrahub-sync-adapter.json` is an example:

```json
{
  "format_version": 1,
  "name": "netbox",
  "version": "1.0.0",
  "sync_versions": ">=3.0.0a1,<4",
  "roles": ["source"],
  "allowed_settings": ["token", "url", "verify_ssl"],
  "credential_setting_paths": ["token"],
  "credential_fields": {"fixed": {"token": "token"}, "by_setting": null},
  "incremental_extraction": true,
  "rules": [],
  "entry": {
    "adapter": "infrahub_sync_netbox.adapter:NetboxAdapter",
    "model": "infrahub_sync_netbox.adapter:NetboxModel"
  },
  "request_error_modules": ["pynetbox."]
}
```

- `name` is the name that a sync configuration states in `source.name`. It is lowercase and is matched
  exactly.
- `version` equals the version in `pyproject.toml`, and `sync_versions` equals the range of
  `infrahub-sync` in `pyproject.toml`.
- Leave out `python_tag` and `platform`. Each sync worker states both for the directory it installs.
- `allowed_settings` is the closed set of settings that a sync configuration may state. Registration refuses
  any other setting.
- `credential_setting_paths` names the settings that hold a credential. A sync configuration names a stored
  credential with `credential: <name>` and holds no value at these paths.
- `credential_fields` says which field of a stored credential (`token`, `username` or `password`)
  fills which setting: `fixed` for an adapter that always needs the same fields, `by_setting` for an
  adapter whose fields depend on a setting such as `auth_method`. Each key of a map is one setting
  name, with no dot.
- `incremental_extraction` is `true` only when the adapter implements the cursor methods of
  Step 6.
- `rules` names checks that Sync applies to a sync configuration. Format 1 knows
  `relative-mapping-endpoints`, which the generic REST and Peering Manager adapters state.
- `entry` names the adapter class and the model class, as `module:Class`, inside the package of the
  adapter.
- `request_error_modules` are the module name prefixes that mark an error as a request error of
  the vendor client.

The parser refuses an unknown field and a declaration that breaks a rule, and names the field.

A destination adapter states three more fields (spec 036,
`dev/specs/036-write-non-infrahub-destinations/contracts/declaration.md`):

- `roles` holds `destination`, alone or with `source`.
- `destination_write_operations` lists the write operations the adapter supports: distinct items
  of `create`, `update` and `delete`. The default is an empty list.
- `destination_schema_read` is `true` when the adapter class provides `read_destination_schema`.
  The default is `false`.

An install refuses, with `adapter-declaration-invalid` and the name of the field:

- the role `destination` without `destination_schema_read: true`;
- `destination_schema_read: true` without the role `destination`;
- `destination_write_operations` without the role `destination`.

#### Step 6: Add incremental support (optional)

If the source can filter by change, override `cursor_tier_for` to return the right `CursorTier`
and implement `list_changed_since`, and optionally `list_existing_ids`. `list_changed_since`
yields model data, so it filters, transforms and calls `record_to_data` itself. For a warm read
of the source, also implement `list_changed_records`, which returns the raw changed records; the
engine admits them through `load_record`, so the read reports the problems of a full read. See
[incremental sync and cache](../knowledge/incremental-and-cache.md#what-an-adapter-implements). Set
`incremental_extraction` to `true` in the declaration at the same time. Skip this and the
adapter performs full extracts.

#### Step 7: Write the tests of the project

Write the unit tests under `adapters/<name>/tests/`. They run in the environment of the project,
with its vendor client. See [Testing an adapter](testing-an-adapter.md) and the rules in
[Testing adapters](../guidelines/testing-adapters.md). From the project directory:

```bash
uv sync --locked
uv run --locked pytest
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

#### Step 8: Check where the tests of the project run

- The tests of a project are in its `tests/` directory, and run from the project directory. This
  repository needs no change for a new project.
- The parity tests, which assert the plan rows and the plan fingerprint
  ([ADR 0007](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0007-canonical-plan-fingerprint-as-equivalence-oracle.md))
  from recorded source data, were removed from this repository with the adapter projects. Spec 031
  (T279) moves them to `opsmill/infrahub-sync-adapters`; when that repository holds them, and which CI
  jobs it runs on a project, is not known. Its branch `001-adapters-workspace` has only a release
  workflow.
- The name of the project is not reserved: only `infrahub` is. No list of names in the Sync package
  needs a change.

#### Step 9: Check the install of the project

An install reads the project from Git, and each sync worker installs it. To check the project as a deployment reads it, commit it, and run an install with `--check` against a development
deployment whose Sync API reaches the repository (see
[Run the adapter in a development deployment](#run-the-adapter-in-a-development-deployment)):

```bash
uv run infrahub-sync adapters install --source <adapter source> --ref <commit> --directory adapters/<name> \
  --check
```

The check reads the project as data: `pyproject.toml`, `uv.lock`, the declaration and the package that
`entry` names. No code of the project runs, and no build backend runs. It reads the metadata of each
locked wheel for both processor types of the image, `linux/amd64` and `linux/arm64`, and stores nothing.
The codes are in [What an install refuses](../../docs/docs/deploy/install/adapters.mdx#files-that-sync-refuses-at-registration).

A project cannot name an index. The lock of `ipfabricsync` takes `urllib3-future` from
`https://jawah.github.io/urllib3.future/isolation/simple/`, so a deployment that installs it sets that
address in `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS` on the Sync API and on each sync worker.

Each refusal names the cause and what to do:

- **The project has no `uv.lock` (`adapter-source-lock-missing`), or the lock does not agree with
  `pyproject.toml` (`adapter-source-lock-unreadable`).** Run `uv lock` in the project directory.
- **The lock takes a library from a local path, a Git repository or an address
  (`adapter-source-local-path`).** The message names the library and the condition it fails. A lock
  may take another directory of the same repository as a `directory` source: a path dependency that
  is not editable, outside the adapter directory and inside the repository, whose `pyproject.toml`
  states `name`, `version` and `dependencies` as static values and that has no `setup.py`. An
  `editable` source, which a uv workspace member gets, is refused. Otherwise publish that library to a
  package index and require it with a version range. The path to Sync is accepted too.
- **`pyproject.toml` states `installer-arguments` (`adapter-source-installer-arguments`).** Remove
  the key, and have the deployment add the index to `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`.
- **`pyproject.toml` lists `version` or `dependencies` in `dynamic`, or the package of the adapter
  holds compiled code (`adapter-source-invalid`, `adapter-source-compiled-code`).** State both as
  static values; an adapter whose own package holds compiled code is not supported in 3.0.
- **The lock records a library with no wheel for one of the two processor types, or with no SHA-256
  (`adapter-library-no-wheel`, `adapter-library-no-hash`).** A worker installs wheels only and compiles
  no source distribution. Choose a version of the library that has such a wheel, then run `uv lock`.
- **A library of the lock does not accept the version of a library that Sync provides**
  (`adapter-library-version`). The lock was written for another version of that library. Run
  `uv lock --upgrade-package '<name>==<version that Sync provides>'` in the project directory.
- **A wheel of a package index does not have the SHA-256 that the lock records
  (`adapter-library-hash-mismatch`), or its metadata cannot be read
  (`adapter-library-metadata-unreadable`).** Check the index.

#### Step 10: Add an example

Put a directory under `examples/<system>_to_infrahub/` with a `config.yml` and a `sync-configuration.yml`.
A registered sync configuration is the envelope, with the configuration nested under `configuration:`. It
names the adapter by `source.name` only, and names a stored credential instead of a value:

```yaml
format_version: 1
configuration:
  name: mysystem-example
  source:
    name: mysystem
    credential: mysystem-token
    settings:
      url: "https://mysystem.example.com"
  destination:
    name: infrahub
    settings:
      url: "http://localhost:8000"
  schema_mapping:
    - name: InfraDevice
      mapping: devices
      identifiers: ["name"]
      fields:
        - name: name
          mapping: name
```

Omit `order`: it is computed from `reference` edges by `infrahub_sync/dependency_graph.py`. See
[schema mapping](../knowledge/schema-mapping.md) for fields, filters and transforms, and
[Write a sync configuration](../../docs/docs/mapping/write-a-configuration.mdx) for the envelope. A product test parses
every `examples/*/sync-configuration.yml` and asserts that its `configuration` block equals the sibling
`config.yml`, and that the path of the `sync-configuration.yml` appears in `README.md`, in a page of
`docs/docs/` or in a Markdown file of `examples/` (`tests/cli/test_parity_and_closure.py`). The
documentation page of Step 11 is the place for it.

#### Step 11: Add a documentation page

Create a page under `docs/docs/integrations/` with the overview, the settings, the fields of the stored
credential, an example configuration and the common errors. State that a run needs an installed
version of the adapter. Add the page to `docs/sidebars.ts`, and lint it:

```bash
uv run rumdl check docs/docs/integrations/
```

#### Step 12: Add the news fragments

How `opsmill/infrahub-sync-adapters` records the changes of an adapter is not known: its `README.md`
does not describe news fragments. Add one under `changelog/` of this repository only when Sync itself
changes; see [Changelog](../../docs/docs/contributing.mdx).

### A destination adapter

A destination adapter receives the writes of a saved plan. The contract is
`dev/specs/036-write-non-infrahub-destinations/contracts/destination-adapter.md`, and
[ADR 0072](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0072-destination-adapters-read-their-schema-through-a-class-method.md)
records why it has this shape. The Peering Manager adapter of `opsmill/infrahub-sync-adapters`
is the first adapter written to it, in a separate specification of that repository.

The sync worker loads the installed destination adapter version of a run (spec 031, task T281):
`plan` and `sync` load the active version and record it, and `verify`, `apply` and
`runs resume` load the version that the plan recorded. The run passes the loaded classes to
`build_runtime_model_plan` through its parameter `registered_destination`
(`infrahub_sync/runtime_schema/worker.py`), which the tests of Sync also use to pass a
destination class directly.

The adapter class provides these members:

- `read_destination_schema(sync_configuration, branch)`, a class method. It returns the destination schema
  snapshot in the shape that `DestinationSchemaAccessor` documents in
  `infrahub_sync/configuration/capabilities.py`: kinds, attributes, relationships,
  `human_friendly_id` and `uniqueness_constraints`. It performs I/O only when called, and raises
  `DestinationSchemaReadError` and no other exception for a read that fails. A run refuses a
  destination class that has no such method before any read. Sync calls it inside the context
  manager `destination_token` of `infrahub_sync/configuration/capabilities.py`, which holds the
  token of the destination's stored credential in a context variable. The Infrahub read takes the
  token from that variable; Sync does not yet offer a public function that an adapter outside Sync
  calls to read it.
- `new_peer_resolver()`, which returns an object that satisfies the Protocol `PeerResolver` of
  `infrahub_sync/plan/peer_resolver.py`. The resolver raises `PeerNotFoundError` or
  `PeerAmbiguousError` from `infrahub_sync/plan/errors.py` for a peer that it cannot resolve.
- `apply_planned_operation(*, operation, peers)`, which writes one planned operation and returns
  the node id.
- The `DestinationNodeReader` methods of `infrahub_sync/plan/destination_check.py`, which
  `verify` and resume use.
- `destination_binding`, a `DestinationBindingRecord` with the destination address and
  `branch=None`. The plan records it and the plan checksum covers it.

Only the destination named `infrahub` has branches. Sync passes `branch=None` to every other
destination, refuses a run request that names a branch and a schedule with the write target
`branch-review` with `destination-has-no-branches`, and reports a declared
`destination.settings.branch` with the finding `destination-branch-unsupported`.

A failed HTTP write raises one of these errors, or a subclass of `PlanArtifactError` whose cause
chain holds one:

- the destination refused the write: `requests.HTTPError` or `httpx.HTTPStatusError`, which carry
  the response;
- the connection failed: `requests.ConnectionError` or `httpx.NetworkError`;
- the destination did not answer in time: `requests.Timeout` or `httpx.TimeoutException`.

Sync records it as a failed operation, so the run can be resumed, and classifies it by status code
([Sync HTTP API](../../docs/docs/reference/sync-http-api.mdx) lists the failure types). Any other exception
propagates as a defect. Make the adapter wait and retry a 429 answer as its `Retry-After` header
says: Sync does not retry a write.

The Sync API, the registration and the install never import the adapter. The configuration check
that reads the destination schema (`configs validate` or `configs check` with `--destination`, or the
sync configuration review step of the web interface) runs as a destination check job in a sync worker. The
worker loads the active version of the adapter with no run and calls `read_destination_schema`,
with the stored credential that the destination names, which the Sync API releases to that job only
(constitution 4.1.0, principle VI).

### Run the adapter in a development deployment

Run the local gates first:

```bash
uv run invoke format
uv run invoke lint
uv run invoke tests.tests-unit
```

Then follow [Test an adapter in a development deployment](../../docs/docs/automate/build-an-adapter.mdx#test-an-adapter-in-a-development-deployment)
and the [Local development stack](../../docs/docs/development-stack.mdx) page: start a stack that has a
destination Infrahub, record the repository that holds the project as an adapter source, install the
adapter at a commit with `infrahub-sync adapters install`, create the stored credential that the
sync configuration names, register the sync configuration with `infrahub-sync configs register`, and create a plan with
`infrahub-sync plan`. These steps were not run for this page.

- `infrahub-sync adapters list --name <name>` shows the active version, its adapter source, whether it
  supports the running Sync version, and on how many sync workers it is ready.
- A configuration that names the adapter runs with its active version.
- `infrahub-sync runs show RUN_ID` shows the adapter name, the version, the commit SHA and the SHA-256
  of the lock that the run loaded. When the run cannot load the adapter, it ends with the failure type
  `adapter_unavailable` and a cause code; see
  [When a run cannot load its adapter](../../docs/docs/deploy/install/adapters.mdx#when-a-run-cannot-load-its-adapter).
- After you change the adapter, give it a new version in `pyproject.toml` and in the declaration,
  commit it, and install the new commit. An install of the same name and version with another checksum
  is refused with `adapter-version-exists`.

`configs register`, `plan` and `runs plan` write nothing to the destination. `sync` plans and writes
in one run, so run it only against a known-safe target. Run `apply` only after a person reviewed the
plan, and only against a known-safe target. [Create, review and apply a plan](../../docs/docs/plan-and-apply/create-review-apply.mdx)
covers wait, idempotency, delete and failure behavior.

### How an adapter reaches a deployment

- **The Sync image carries no adapter** other than Infrahub, which is part of the Sync package.
- **From a Git repository.** An administrator records the repository as an adapter source, and an
  Adapter Manager or an administrator installs a version at a tag or a commit; see
  [Install and manage adapters](../../docs/docs/deploy/install/adapters.mdx#install-an-adapter-version). The same
  applies to an adapter of an author outside OpsMill; see
  [Build an adapter](../../docs/docs/automate/build-an-adapter.mdx).
- **From the list of maintained adapters of a Sync release.** The list names a tag and a commit of
  `https://github.com/opsmill/infrahub-sync-adapters` for each pinned adapter. A start of the Sync
  API installs a listed version only to replace an active version installed from that repository
  and directory that cannot run under the release; a new deployment gets no adapter from the list.
  To pin a new adapter, add its entry to `infrahub_sync/maintained_adapters.json` and run
  `uv run invoke tests.tests-maintained-adapters`.

### Quality checklist

- [ ] The project holds `pyproject.toml` with `hatchling` pinned to one version in `[build-system]`, its own `uv.lock` that agrees with `pyproject.toml`, the package `infrahub_sync_<name>`, `infrahub-sync-adapter.json` and `tests/`.
- [ ] The adapter inherits `DiffSyncMixin` / `DiffSyncModelMixin`, mixin first, with a `type`.
- [ ] The adapter implements `list_records` and `record_to_data`, and keeps the base-class `model_loader`; `record_to_data` sets `local_id` and resolves references with `peer_unique_id` or `peer_unique_ids`.
- [ ] The declaration states the role `source`, the settings the adapter reads, its credential settings and the stored fields that fill them; `version` and `sync_versions` agree with `pyproject.toml`.
- [ ] Credentials read through `select_runtime_credential`; no secrets logged or committed.
- [ ] The project's tests, Ruff and ty pass from the project directory.
- [ ] `infrahub-sync adapters install --check` against a development deployment accepts the project.
- [ ] `configs register` and `plan` succeed for the example in a development deployment, and the plan reviews as expected against a known destination state.
- [ ] Example added under `examples/` with both `config.yml` and `sync-configuration.yml`.
- [ ] Documentation page added under `docs/docs/integrations/` and listed in `docs/sidebars.ts`.
- [ ] News fragment added as `opsmill/infrahub-sync-adapters` describes.

### Related resources

- [Adapter anatomy](../knowledge/adapter-anatomy.md): the classes and the contract.
- [Writing an adapter](../guidelines/writing-an-adapter.md): the rules.
- [Testing an adapter](testing-an-adapter.md): the tests to add.
- [Testing tiers](../guidelines/testing-tiers.md): which suite proves what.
- [Install and manage adapters](../../docs/docs/deploy/install/adapters.mdx): install adapter versions and record adapter sources.
- [Build an adapter](../../docs/docs/automate/build-an-adapter.mdx): the public guide for authors outside OpsMill.
- [Repository tour](../knowledge/repository-tour.md): where each of these modules lives.
