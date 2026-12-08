---
title: "Adding an adapter"
---

## Adding an adapter

> Part of: Develop > Guides | Related: [Adapter anatomy](../knowledge/adapter-anatomy.md), [Writing an adapter](../guidelines/writing-an-adapter.md), [Repository tour](../knowledge/repository-tour.md)

The procedure for connecting a new source system to Sync. This is the canonical procedure;
`AGENTS.md` links here. It was written from the code of specification 031 (registered adapters)
on 2026-11-26. The flow from build to plan in a development deployment was not run for this page.

A new source adapter is a project of its own under `adapters/<name>/`. The command
`infrahub-sync adapters build` turns the project into an adapter file: one zip archive that holds the
adapter code, its declaration and the libraries that Sync does not provide. An administrator
installs a version through the Sync API, and a run loads the active version of the adapter that its
configuration names
([ADR 0058](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0058-a-maintained-adapter-is-a-registered-file.md)).
[`adapters/README.md`](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/adapters/README.md)
is the recipe for the files of a project. This guide is the procedure around it.

### What a deployment runs

The following rules apply to an adapter project. Sync provides `infrahub` and `genericrestapi`
directly, so those two adapters need no installed version.

- **A run loads the project’s installed adapter file.** The worker reads the adapter file of the active
  version of the adapter, verifies its size and SHA-256, unpacks it and imports the two classes
  that the declaration names. It does not load an adapter from a file path, from the plugin loader,
  from an entry point or from a package installed next to Sync
  ([ADR 0061](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0061-only-registered-code-runs-in-a-run.md)).
- **A package names an adapter that has an active version.** Registration and validation of a
  package whose source names an adapter with no active version give the finding
  `missing-adapter`. The source adapter is chosen by `source.name` only: a package that sets
  `source.adapter` is refused with the finding `adapter-override-not-supported`, and a package that
  sets `destination.adapter` is refused when it is read.
- **A run loads the active version of its adapter.** A configuration names an adapter, not an adapter
  version. A run of a configuration whose adapter has no active version is refused before any read
  with `adapter-not-installed`.
- **An adapter file is a source adapter.** Its declaration states the role `source` only, and Sync
  refuses a file that states `destination`. The Infrahub adapter is the only destination. It is part
  of the Sync package, in `infrahub_sync/adapters/`, and has no adapter version.

This guide is for an adapter that OpsMill maintains in this repository. An author outside OpsMill
follows the public guide [Write an adapter](../../adapters/authoring-adapters.mdx): the same project
files, installed from a project directory or a Git repository under a name that is not reserved.
[Local adapters](../../adapters/local-adapters.mdx) describes what a developer can still run from a
file path, and [Manage adapter versions](../../adapters/managing-adapters.mdx) the commands of an
administrator.

### When to add an adapter

Add one when you need to read from a system that has no adapter yet. The maintained source adapters
are the projects `aci`, `ipfabricsync`, `msgraphsync`, `nautobot`, `netbox`, `peeringmanager`,
`prometheus`, `slurpitsync` and `webex` under `adapters/`, and `genericrestapi`, which is part of the
Sync package (`infrahub_sync/adapters/genericrestapi.py`).

Before writing one, check whether you can avoid it:

- If the system has a REST API, a configuration of the `genericrestapi` adapter can be enough. When
  it is not, subclass `GenericrestapiAdapter` of `infrahub_sync.adapters.genericrestapi`, which Sync
  provides, as `adapters/peeringmanager/` does.
- If an adapter already covers the system, you may only need a new configuration.

### Prerequisites

- A working development environment: `uv sync --extra dev --extra prefect --extra service`, with
  Python 3.11 to 3.13. See [Contributing](../../contributing.mdx).
- The program `uv` on the path. `adapters build` runs it.
- An understanding of [adapter anatomy](../knowledge/adapter-anatomy.md) and
  [schema mapping](../knowledge/schema-mapping.md).
- Read access to the source system.
- The destination schema: the Infrahub node kinds you will map to.

### Steps

#### Step 1: Create the adapter project

Follow the recipe in `adapters/README.md`. A project holds:

```text
adapters/<name>/
├── pyproject.toml               # distribution infrahub-sync-<name>, with its own version
├── uv.lock                      # its own lock: the versions that the adapter file carries; the root lock does not name the project
├── infrahub-sync-adapter.json   # the source of the declaration of the adapter file
├── infrahub_sync_<name>/        # the adapter's package
├── tests/                       # the unit tests of the adapter; no __init__.py
└── changelog/                   # the news fragments of the adapter
```

The project depends on `infrahub-sync` with the range of Sync versions it supports, and on the vendor
client of the source system. A project is not a member of a uv workspace.

Commit the `uv.lock` of the project. The adapter file carries the libraries that the lock records,
at the versions of the lock. Run `uv lock` in the project directory after each change of its
`dependencies`: `adapters build` refuses a project with no lock, and a lock that does not agree with
`pyproject.toml`.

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
credentials read through `select_runtime_credential`, never from a value written in a package.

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

Models inherit `create`, `update` and `delete` from DiffSync. V3 does not call these methods. An
adapter file is a source adapter, so it implements no write. The writes of a run go through the
planned-write surface of the Infrahub destination (`PlannedWriteDestination` in
`infrahub_sync/plan/write_surface.py`); [Planned writes and apply](../knowledge/planned-write-and-apply.md)
describes it.

#### Step 5: Write the declaration

`infrahub-sync-adapter.json` in the root of the project is the source of the declaration of the
adapter file. Sync reads it as data and never imports the adapter to learn its facts. Validation of
a package uses the declaration of the active version of the adapter that its source names. The contract of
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
  "credential_environment_hints": ["NETBOX_ADDRESS", "NETBOX_TOKEN"],
  "request_error_modules": ["pynetbox."]
}
```

- `name` is the name that a package states in `source.name`. It is lowercase and is matched
  exactly.
- `version` equals the version in `pyproject.toml`, and `sync_versions` equals the range of
  `infrahub-sync` in `pyproject.toml`.
- Leave out `python_tag` and `platform`. The build derives both.
- `allowed_settings` is the closed set of settings that a package may state. Registration refuses
  any other setting.
- `credential_setting_paths` names the settings that hold a credential. A package names a stored
  credential with `credential: <name>` and holds no value at these paths.
- `credential_fields` says which field of a stored credential (`token`, `username` or `password`)
  fills which setting: `fixed` for an adapter that always needs the same fields, `by_setting` for an
  adapter whose fields depend on a setting such as `auth_method`. Each key of a map is one setting
  name, with no dot.
- `incremental_extraction` is `true` only when the adapter implements the cursor methods of
  Step 6.
- `rules` names checks that Sync applies to a package. Format 1 knows
  `relative-mapping-endpoints`, which the generic REST and Peering Manager adapters state.
- `entry` names the adapter class and the model class, as `module:Class`, inside the file.
- `credential_environment_hints` are the variable names that a message shows when a credential is
  missing. `request_error_modules` are the module name prefixes that mark an error as a request
  error of the vendor client.

The parser refuses an unknown field and a declaration that breaks a rule, and names the field.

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

#### Step 8: Add the project to the checks of the repository root

- Add the project name to the matrix of the job `adapters` in `.github/workflows/workflow-tests.yml`.
  `tests/test_workflow_contracts.py` fails while a directory under `adapters/` with a
  `pyproject.toml` is not in the matrix.
- Add `tests/adapters_parity/test_<name>_project.py`. The job `adapters` runs
  `pytest -m network` on that module for each project. The modules of the maintained adapters build
  the file, check it, load its classes in a new process, and assert the plan rows and the plan
  fingerprint ([ADR 0007](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0007-canonical-plan-fingerprint-as-equivalence-oracle.md))
  from recorded source data. The shared parts are in `tests/adapters_parity/harness.py`.
- The name of the project becomes a reserved name once an image carries it: the image build writes
  it into `/opt/infrahub-sync/image_adapters.json`, and an install from a prebuilt file refuses it
  with `adapter-name-reserved` unless the account that installs it adds `--allow-reserved-name`. No list of names in
  the Sync package needs a change.

#### Step 9: Build the adapter file

Build the file from the root environment, as the job `adapters` does:

```bash
uv run infrahub-sync adapters build adapters/<name> --output /tmp/adapter-files
```

The command runs the one build code of a worker on your computer (FR-081): the image stage, the job
`adapters` and a build job of the Sync API run the same code. It reads the project as a source
archive: `pyproject.toml`, `uv.lock`, the declaration and the package that `entry` names. No code of
the project runs, and no build backend runs. `uv` installs the wheels that the lock records, each
checked against its SHA-256, for the target of `--platform` and `--python-tag` (the processor type of
your computer and the Python of the Sync image by default), and leaves out the libraries that Sync
provides. A new Python process with no network and an empty environment then writes the file. The
command imports nothing, so it runs no load check (FR-046): the tests of the project import the
adapter, and the first import from the file is in a run. It applies the checks of an install that
need no Sync API, then prints the path of the file and its SHA-256. When a step fails, the command
prints the code and writes no file. The codes are in
[Files that Sync refuses at registration](../../adapters/managing-adapters.mdx#files-that-sync-refuses-at-registration).

The download step reads the public Python Package Index, or the index of `--index`, and each index of
`--additional-index` in its order. A project cannot name an index. The job `adapters` and the image
stage pass `https://jawah.github.io/urllib3.future/isolation/simple/` as an additional index, because
the lock of `ipfabricsync` takes `urllib3-future` from it:

```bash
uv run infrahub-sync adapters build adapters/ipfabricsync --platform linux_x86_64 \
  --additional-index https://jawah.github.io/urllib3.future/isolation/simple/ --output /tmp/adapter-files
```

Each refusal names the cause and what to do:

- **The project has no `uv.lock` (`adapter-source-lock-missing`), or the lock does not agree with
  `pyproject.toml` (`adapter-source-lock-unreadable`).** Run `uv lock` in the project directory.
- **The lock takes a carried library from a directory, a Git repository or an address
  (`adapter-source-local-path`).** Publish that library to a package index and require it with a
  version range. Only the path to Sync is accepted. The option `local-projects` is removed.
- **`pyproject.toml` states `installer-arguments` (`adapter-source-installer-arguments`).** Remove
  the key, and name the index with `--additional-index`, or, for a build job, as an additional index of
  `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` on the build worker.
- **`pyproject.toml` lists `version` or `dependencies` in `dynamic`, or the package of the adapter
  holds compiled code (`adapter-source-invalid`, `adapter-source-compiled-code`).** State both as
  static values; an adapter whose own package holds compiled code is not supported in 3.0.
- **The lock records a library with no wheel for the target, or with no SHA-256
  (`adapter-library-no-wheel`, `adapter-library-no-hash`).** The file carries wheels only, and the
  build compiles no source distribution. Choose a version of the library that has such a wheel, then
  run `uv lock`. The same code names a library that no index of the command holds.
- **A carried library does not accept the version of a library that Sync provides**
  (`adapter-library-version`). The lock was written for another version of that library. Run
  `uv lock --upgrade-package '<name>==<version that Sync provides>'` in the project directory.
- **A wheel of a package index does not have the SHA-256 that the lock records
  (`adapter-library-hash-mismatch`).** The command installs no such wheel. Check the index.

The command leaves out every dependency group of the project, and it downloads the libraries of the
lock at each run: its installer does not use the cache of `uv` of your account.

#### Step 10: Add an example

Put a directory under `examples/<system>_to_infrahub/` with a `config.yml` and a `package.yml`.
A registered package is the envelope, with the configuration nested under `configuration:`. It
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
[Configuration package](../../configuration-package.mdx) for the envelope. A product test parses
every `examples/*/package.yml` and asserts that its `configuration` block equals the sibling
`config.yml`, and that the path of the `package.yml` appears in `README.md`, in a page of
`docs/docs/` or in a Markdown file of `examples/` (`tests/cli/test_parity_and_closure.py`). The
documentation page of Step 11 is the place for it.

#### Step 11: Add a documentation page

Create a page under `docs/docs/adapters/` with the overview, the settings, the fields of the stored
credential, an example configuration and the common errors. State that a run needs an installed
version of the adapter. Add the page to `docs/sidebars.ts`, and lint it:

```bash
uv run rumdl check docs/docs/adapters/
```

#### Step 12: Add the news fragments

Add one fragment under `adapters/<name>/changelog/` and one under `changelog/`; see
[Changelog](../../contributing.mdx). A project has no towncrier configuration yet: task T089 of
specification 031 adds one to each project, as part of the release of one adapter.

### Run the adapter in a development deployment

The name of a maintained adapter is reserved, so you do not install a file that you built by hand
under it. `--allow-reserved-name` would accept it, but the option is for the files of an adapter release
at a site with no network. The development image builds the adapter file of
each project under `adapters/` from the source of the checkout, with a development version such as
`1.0.0.dev0+g5c67bcf5`, and the bootstrap job adds these files when the deployment starts.

Run the local gates first:

```bash
uv run invoke format
uv run invoke lint
uv run invoke tests.tests-unit
```

Then follow [Test an adapter in a development deployment](../../adapters/local-adapters.mdx#test-an-adapter-in-a-development-deployment)
and the [Local development stack](../../development-stack.mdx) page: build the development image
with `uv run invoke dev.build`, start a stack that has a destination Infrahub, create the stored
credential that the package names, register the package with `infrahub-sync configs register`, and
create a plan with `infrahub-sync plan`. These steps were not run for this page.

- `infrahub-sync adapters list --name <name>` shows the version that the start added, its origin
  `image` and whether it supports the running Sync version.
- A configuration that names the adapter runs with its active version.
- `infrahub-sync runs show RUN_ID` shows the adapter name, version and checksum that the run loaded.
  When the run cannot load the adapter, it ends with the failure type `adapter_unavailable` and a
  cause code; see
  [When a run cannot load its adapter](../../adapters/managing-adapters.mdx#when-a-run-cannot-load-its-adapter).
- After you change the adapter, build the image again and start the stack. The changed source gives a
  new development version, which the start adds as a kept version. Make it active with
  `infrahub-sync adapters activate <name> <version> --reason "<reason>"`.

`configs register`, `plan` and `runs plan` write nothing to the destination. Run `sync` or `apply`
only after a person reviewed the plan, and only against a known-safe target. [Run a sync](../../running-a-sync.mdx)
covers wait, idempotency, delete and failure behavior.

### How an adapter file reaches a deployment

- **In the Sync image.** The build of the image builds the adapter file of each project under
  `adapters/` and writes the name, the version and the SHA-256 of each file into
  `/opt/infrahub-sync/image_adapters.json`, outside the Sync package. A start installs or adds only
  the files that this list names, with the origin `image`.
- **As a release of the adapter alone.** The release workflow of one adapter creates the tag
  `adapters/<name>/<version>`, publishes the package `infrahub-sync-<name>` to PyPI, and attaches the
  prebuilt adapter files to a GitHub release at the tag; [RELEASING.md](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/RELEASING.md)
  describes it. An administrator installs that version from an adapter source of the OpsMill
  repository at the tag. A site with no network installs the attached file with
  `adapters install --file FILE --allow-reserved-name`, because the name of the adapter is reserved;
  see [Reserved adapter names](../../adapters/managing-adapters.mdx#reserved-adapter-names).
- **From a source of the author.** An adapter of an author outside OpsMill is built by a worker of the
  deployment from a project directory or a Git repository; see
  [Write an adapter](../../adapters/authoring-adapters.mdx).

### Quality checklist

- [ ] The project follows `adapters/README.md`: `pyproject.toml` with `hatchling` pinned to one version in `[build-system]`, its own `uv.lock` that agrees with `pyproject.toml`, the package `infrahub_sync_<name>`, `infrahub-sync-adapter.json` and `tests/`.
- [ ] The adapter inherits `DiffSyncMixin` / `DiffSyncModelMixin`, mixin first, with a `type`.
- [ ] The adapter implements `list_records` and `record_to_data`, and keeps the base-class `model_loader`; `record_to_data` sets `local_id` and resolves references with `peer_unique_id` or `peer_unique_ids`.
- [ ] The declaration states the role `source`, the settings the adapter reads, its credential settings and the stored fields that fill them; `version` and `sync_versions` agree with `pyproject.toml`.
- [ ] Credentials read through `select_runtime_credential`; no secrets logged or committed.
- [ ] The project's tests, Ruff and ty pass from the project directory.
- [ ] The project is in the matrix of the job `adapters`, it has `tests/adapters_parity/test_<name>_project.py`.
- [ ] `infrahub-sync adapters build` writes the file and prints its SHA-256.
- [ ] `uv run invoke format`, `uv run invoke lint` and `uv run invoke tests.tests-unit` pass at the repository root.
- [ ] `configs register` and `plan` succeed for the example in a development deployment, and the plan reviews as expected against a known destination state.
- [ ] Example added under `examples/` with both `config.yml` and `package.yml`.
- [ ] Documentation page added under `docs/docs/adapters/` and listed in `docs/sidebars.ts`.
- [ ] News fragments added under `adapters/<name>/changelog/` and `changelog/`.

### Related resources

- [Adapter anatomy](../knowledge/adapter-anatomy.md): the classes and the contract.
- [Writing an adapter](../guidelines/writing-an-adapter.md): the rules.
- [Testing an adapter](testing-an-adapter.md): the tests to add.
- [Testing tiers](../guidelines/testing-tiers.md): which suite proves what.
- [Manage adapter versions](../../adapters/managing-adapters.mdx): install, activate and remove adapter versions.
- [Write an adapter](../../adapters/authoring-adapters.mdx): the public guide for authors outside OpsMill.
- [Repository tour](../knowledge/repository-tour.md): where each of these modules lives.
