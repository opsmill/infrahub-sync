# Adapter projects

Each directory here is one standalone Python project for one maintained source adapter: `aci`,
`ipfabricsync`, `msgraphsync`, `nautobot`, `netbox`, `peeringmanager`, `prometheus`, `slurpitsync`
and `webex`. The generic REST API adapter, `genericrestapi`, is part of the Sync package
(`infrahub_sync/adapters/genericrestapi.py`). The command `infrahub-sync adapters build` turns a
project into an adapter file with the one build code of a worker, which an administrator installs
through the Sync API. A run loads the
registered adapter version that its configuration uses. The specification is
`dev/specs/031-registered-adapters/`, and the decision is
`dev/adr/0058-a-maintained-adapter-is-a-registered-file.md`.

This page is the recipe for the files of a project. The procedure around it (the example, the
documentation page, and the plan in a development deployment) is
`docs/docs/development/guides/adding-an-adapter.md`.

The Infrahub adapter is not a project here. It is part of the Sync package, in
`infrahub_sync/adapters/`, and it is the only destination.

## Layout of a project

```text
adapters/<name>/
├── pyproject.toml               # distribution infrahub-sync-<name>, with its own version
├── uv.lock                      # its own lock: the versions that the adapter file carries; the root lock does not name the project
├── infrahub-sync-adapter.json   # the source of the declaration of the adapter file
├── infrahub_sync_<name>/
│   ├── __init__.py              # exports the adapter class and the model class
│   └── adapter.py               # the adapter code
├── tests/                       # the unit tests of the adapter; no __init__.py
└── changelog/                   # the news fragments of the adapter
```

A project is not a member of a uv workspace. The root `pyproject.toml` and the root `uv.lock` do not
name it.

## Recipe: add the project of a new adapter

The example is `mysystem`. Run each command from the repository root unless the step says otherwise.

### 1. Write `pyproject.toml`

Copy `adapters/netbox/pyproject.toml` and change these values:

- `name` to `infrahub-sync-mysystem`, and `version` to `1.0.0`.
- `dependencies`: keep `infrahub-sync>=3.0.0a1,<4`, or the range of Sync versions that the adapter
  supports. Replace `pynetbox` with the vendor client of the source system and its range.
- `[tool.hatch.build.targets.wheel]`: `packages = ["infrahub_sync_mysystem"]`.
- `[tool.ruff.lint.isort]`: `known-first-party = ["infrahub_sync", "infrahub_sync_mysystem"]`.
- `[tool.ty.src]` and the first key of `[tool.ruff.lint.extend-per-file-ignores]`: the package name.

Keep the other tables as they are. What each one is for:

| Table | Purpose |
|---|---|
| `[tool.uv.sources]` | The lock, development and tests take Sync from the repository root, in editable mode. Only `uv` reads this table. |
| `[dependency-groups]` | `pytest`, `ruff` and `ty` for the project. The versions of `ruff` and `ty` are those of the root `dev` extra. |
| `[tool.pytest.ini_options]` | Without it, pytest takes the configuration of the root `pyproject.toml` and fails on its `addopts`. |
| `[tool.ruff]` with `extend` | The project uses the rules of the root. The root patterns `infrahub_sync/**.py` and `tests/**.py` do not match the paths of a project, so the project repeats the exceptions that its code needs. |
| `[tool.ty.*]` | The root type check leaves `adapters/` out. The project checks itself. |
| `[build-system]` | `hatchling` at one exact version (`hatchling==1.33.0`), for `uv sync` in the project and for `invoke adapters.publish-local`. The build of the adapter file runs no build backend: it copies the package that `entry` names. |
| `[project]` | `name`, `version` and `dependencies` as static values. The build refuses a value listed in `dynamic`, because only a build backend could compute it. |

A project states no `[tool.infrahub-sync.adapter-build]` table. The build refuses `installer-arguments`
(`adapter-source-installer-arguments`), and `local-projects` is removed (spec 031, T148, T174).

Points that differ between projects:

- **Ruff exceptions.** The code of the maintained projects was copied from the Sync package, so their
  adapter packages keep four exceptions of `infrahub_sync/**.py`: `ANN002`, `ANN003`, `ANN401` and
  `PLR6301`. The `tests/**.py` key repeats the exceptions of the root tests, and adds `INP001`
  because the tests are no package. State only the exceptions that the code of the project needs.
- **A project with no tests.** `[tool.ty.src] include` names the package only, with no `tests` path.
  Before the first test, add `pytest` to the `dev` group and the table `[tool.pytest.ini_options]`.
- **A project built on the generic REST API adapter.** `peeringmanager` and `webex` subclass
  `GenericrestapiAdapter` and `GenericrestapiModel` of `infrahub_sync.adapters.genericrestapi`, which
  is part of the Sync package (spec 031, FR-076). They require `infrahub-sync` alone, and their files
  do not carry the generic REST API adapter. A project that requires another adapter project takes it
  as a library from a package index; the build refuses a local path dependency
  (`adapter-source-local-path`).
- **A library on another package index.** The lock records the version and the SHA-256 of each
  library. A project cannot name an index for the build (FR-066): the caller names it. `adapters build`
  takes `--index` and `--additional-index`; a build job takes the main index and the additional indexes
  of the package index setting. The download step uses the index that the lock names for a library
  when the caller names that index; otherwise the main index, then each additional index in its order.
    - `ipfabricsync` is the example. PyPI holds `urllib3-future` only in a form that the file refuses.
      `[tool.uv.sources]` takes it from the index of its project, where the version `+isolation` is,
      and the lock records that version. CI, the image stage and `invoke adapters.build-all` pass
      `https://jawah.github.io/urllib3.future/isolation/simple/` as an additional index (FR-082).
    - An index that the project states cannot give the build another file: the installer takes the
      version of the lock only, and refuses a wheel whose SHA-256 the lock does not record.

### 2. Write the adapter code

Write the adapter class and the model class in `adapters/mysystem/infrahub_sync_mysystem/adapter.py`,
and export both from `__init__.py`, as `adapters/netbox/infrahub_sync_netbox/__init__.py` does.

- Import the vendor client at the top of the module. It is a dependency of the project.
- Import the shared helpers of the Sync package by their full name:
  `infrahub_sync.adapters.utils`, `infrahub_sync.adapters.references`,
  `infrahub_sync.adapters.rest_api_client` and `infrahub_sync.adapters.endpoint_records`.
- Read each credential through `infrahub_sync.configuration.credentials.select_runtime_credential`.

`docs/docs/development/guidelines/writing-an-adapter.md` holds the rules for the code.

### 3. Write `infrahub-sync-adapter.json`

Copy `adapters/netbox/infrahub-sync-adapter.json` and change:

- `name`: the name that a configuration package states in `source.name`.
- `version`: equal to the version in `pyproject.toml`.
- `sync_versions`: equal to the range of `infrahub-sync` in `pyproject.toml`.
- `allowed_settings`, `credential_setting_paths`, `credential_fields`, `incremental_extraction` and
  `rules`: the facts of the adapter.
- `entry.adapter` and `entry.model`: `infrahub_sync_mysystem.adapter:<Class>`.
- `credential_environment_hints` and `request_error_modules`: the variables that the adapter reads
  outside a registered run, and the module prefixes of the vendor client's errors.

Leave out `python_tag` and `platform`. The build derives both. The format is in
`dev/specs/031-registered-adapters/contracts/adapter-file.md`.

### 4. Lock and install

```bash
uv lock --directory adapters/mysystem
uv sync --directory adapters/mysystem
git status --short uv.lock        # the root lock must not change
```

Commit `adapters/mysystem/uv.lock`. The build of the adapter file installs the versions that it
records, each from a wheel with the SHA-256 that it records, and refuses a project with no lock.

- Run `uv lock` again after each change of `dependencies` or `[tool.uv.sources]`. The build refuses a
  lock that does not agree with `pyproject.toml`.
- `uv lock` keeps the versions that the lock already holds. `uv lock --upgrade-package <name>` takes a
  new version of one library, and `uv lock --upgrade` of all.
- The lock also records a version of each library that Sync provides, because the project requires
  `infrahub-sync`. The file does not carry these libraries, and that version may differ from the one
  that Sync provides. When a carried library does not accept the version that Sync provides, the
  build is refused with `adapter-library-version`, and prints the command to run:
  `uv lock --upgrade-package '<name>==<version that Sync provides>'`.

### 5. Write the unit tests

Write the tests under `adapters/mysystem/tests/`.

- The directory has no `__init__.py`, so pytest imports each test module by its plain name. Import a
  helper of the same directory by its plain name (`from peer_order import ...`).
- A project holds the tests of its own adapter. A case or a helper that applies to several adapters
  is written in each project: `peer_order.py` is in the `tests/` directory of `nautobot` and `netbox`.
- Do not import `tests` or `development`. The editable install of Sync makes the packages of the
  repository root importable in the environment of a project, and an installed Sync does not have
  them.

Then run the checks of the project, from the project directory:

```bash
cd adapters/mysystem
uv sync --locked
uv run --locked pytest
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

The CI job `adapters` of `.github/workflows/workflow-tests.yml` runs `uv sync --locked` and
`uv run --locked pytest` in each project, with Python 3.13. It skips pytest, with a notice, for a
project that has no `tests/` directory.

The matrix of the job lists each project by name. Add the new project to the matrix:
`tests/test_workflow_contracts.py` fails while a directory under `adapters/` with a `pyproject.toml`
is not in the matrix.

### 6. Write the test of the adapter file

Add `tests/adapters_parity/test_mysystem_project.py`. The shared parts are in
`tests/adapters_parity/harness.py`. Copy the module of a project whose vendor client works the same
way, and change the names, the recorded responses of the source and the configuration. The module has
two groups of tests:

- Tests with no marker read files of the repository only and run in the unit tier: the facts of the
  declaration, and the range of the vendor client in `pyproject.toml`.
- Tests with the marker `network` build the adapter file, so the installer reads the package index
  for the libraries of the lock. They check the file, load its classes in a new process, and assert the plan
  rows, the plan problems and the plan fingerprint (ADR 0007) from recorded source data. The unit tier
  leaves them out; the CI job `adapters` runs them for each project, from the root environment.

```bash
uv run pytest -m "not network" tests/adapters_parity/test_mysystem_project.py   # the tests with no marker
uv run pytest -m network tests/adapters_parity/test_mysystem_project.py         # the tests that build the file
```

How the recorded data works: `answer_requests` replaces the transport of `requests`, so the vendor
client runs unchanged and receives the recorded JSON response of each URL path. It answers `GET`
requests only, through `requests` only. An adapter whose client uses `httpx` needs another function of
the same kind in the harness.

How many files a module builds:

- Most modules build one file. For a project with no vendor client (`aci`, `peeringmanager`,
  `webex`), that file holds the adapter alone.
- A module whose vendor client Sync provides builds two. `prometheus` is the case: Prefect requires
  `prometheus-client`, so Sync provides it and the file of today does not carry it. The second file is
  built for a Sync that does not provide the client (`provided_without`), and carries it.

### 7. The name of the adapter is reserved

No list of names in the Sync package needs a change. Once the Sync image carries the adapter, the image
build writes its name into `/opt/infrahub-sync/image_adapters.json`, and an install from a prebuilt
file refuses that name with `adapter-name-reserved` (FR-020 of the specification), unless the
administrator adds `--allow-reserved-name` to `adapters install --file`. That option is for the files
that an adapter release attaches, at a site with no network; the history entry records it. Sync verifies
no signature of an adapter file.

### 8. Build the file and check the root

The CI job `adapters` runs the build from the root environment, with Python 3.13 and the extras `dev`,
`prefect` and `service`, after the tests of the project, which import the adapter. The build imports
nothing and runs no load check (FR-046); the job requires the file that the command names, with the
SHA-256 that it prints.

```bash
uv sync --python 3.13 --locked --extra dev --extra prefect --extra service
uv run infrahub-sync adapters build adapters/mysystem --output /tmp/adapter-files \
  --additional-index https://jawah.github.io/urllib3.future/isolation/simple/
uv run invoke format
uv run invoke lint
uv run ruff check .
uv run pytest --collect-only -q      # collects nothing from adapters/
uv run invoke tests.tests-unit
```

The build of the Sync image copies `adapters/` and builds the adapter file of each directory of it
that holds a `pyproject.toml` (`infrahub_sync/adapter_files/image.py`), and writes the file into
`image_adapters.json`. The next development image therefore carries the file of the new adapter, and
bootstrap registers it.

### 9. Add the news fragments

Add one fragment under `adapters/mysystem/changelog/` and one under `changelog/`. A project has no
towncrier configuration yet: task T089 of the specification adds one to each project, as part of the
release of one adapter.

## Decisions

- **How a project states Sync.** `dependencies` lists `infrahub-sync` with the range that `sync_versions`
  states. The build installs neither Sync nor what Sync requires: the Sync release that runs the file
  provides both. The `METADATA` of the adapter in the file keeps the line
  `Requires-Dist: infrahub-sync>=3.0.0a1,<4`, as `pyproject.toml` states it.
- **How development gets Sync.** `[tool.uv.sources]` points at `../..` in editable mode. The path is in
  `uv.lock` of the project, and in no member of the adapter file. The test of the adapter file asserts
  that. The build reads the lock as data and never follows that path, so Sync is not built or
  installed by the build.
- **Which libraries the file carries.** The libraries that `uv.lock` records for the requirements of the
  project, at the versions of the lock, without the libraries that Sync provides and without what only
  those require (product owner decision, 2026-11-28). The version of the vendor client in the file is
  the one of the lock for the Python version of the Sync image: the lock of `netbox` has `pynetbox`
  7.8.0 for Python 3.11 and 7.9.0 for Python 3.12 and later, and the file for the image (Python 3.13)
  carries 7.9.0. `dev/specs/031-registered-adapters/contracts/cli.md` states the rule in full.
- **Tests are no package.** `adapters/<name>/tests/` has no `__init__.py`, so pytest imports each test
  module by its plain name.
- **One lint configuration.** A project extends the Ruff configuration of the root. The root runs Ruff
  on `adapters/` too (`uv run ruff check .`).
- **Root checks that leave `adapters/` out.**
    - ty: `[tool.ty.src] exclude` of the root names `adapters/**`.
    - pytest: `testpaths` of the root is `tests`, so the root collects no test of a project.
    - Pylint: the root runs Pylint on `infrahub_sync/` only.
    - yamllint: `.yamllint.yml` ignores `/adapters/*/.venv`.
- **The marker `network`.** A test that builds the adapter file of a project carries it.
  `invoke tests.tests-unit` leaves these tests out, because the unit tier needs no network.

## Pitfalls

- **A lock that does not agree with the project stops the build.** The build of the adapter file, the
  build of the Sync image and the CI job `adapters` all refuse it. Three changes make a lock out of
  date: a change of `dependencies` or `[tool.uv.sources]` of the project, and a change of the version
  or the requirements of Sync in the root `pyproject.toml`. After the third, run `uv run invoke adapters.lock`, which runs `uv lock` in each
  project.
- **A new version on the package index does not reach the file.** The file carries the version of the
  lock until someone runs `uv lock --upgrade-package <name>` in the project and commits the lock.
- **`uv lock` can choose a library that does not accept the version that Sync provides.** The lock of a
  project is resolved on its own, so it can record a newer version of a provided library than the root
  `uv.lock`, and a carried library that requires that newer version. The build then refuses the file
  with `adapter-library-version` and prints the command that writes the lock for the version that Sync
  provides. `msgraphsync` met this with `opentelemetry-sdk`, which requires one exact version of
  `opentelemetry-api`. `invoke adapters.lock` does not prevent it.
- **The build reads only the files of a source archive.** `pyproject.toml`, `uv.lock`, the
  declaration and the regular files of the package that `entry` names. A symbolic link, byte code, the
  tests and the virtual environment of the project are not read.
- **A dependency group never reaches the file,** also a group that `[tool.uv] default-groups` names. A
  library that the adapter imports belongs in `dependencies`.
- **The build downloads the libraries of the lock at each run.** The download step uses a cache of its
  own, in the temporary directory of the build, and never the cache of `uv` of the user.
- **The download step reads no `[tool.uv]` table, no `uv.toml` and no environment variable of `uv`.**
  `uv lock` reads them. To name a package index for the build, use `--index` and `--additional-index`
  of `adapters build`, or the package index setting for a build job. For a site with no network, build
  the file on a computer with network and install it as a prebuilt file.
- **A change of `uv.lock` at the root can make a library provided or not provided.** Run
  `uv run invoke adapters.provided-libraries` to write `infrahub_sync/provided_libraries.json` again;
  `tests/test_provided_libraries.py` fails until then. A Sync release that changes a provided library
  can make a registered adapter version unusable: Sync reports it at each start and refuses its runs,
  and a move to another version repairs it (ADR 0061).
- **The tests with the marker `network` run only in the CI job `adapters`.** The unit tier leaves them
  out, so `invoke tests.tests-unit` does not run them. Run them locally before each change of a project.
  On a computer that is not Linux x86_64 or aarch64 with Python 3.13, the tests that load compiled code
  from the file (`ipfabricsync`) are skipped.
- **A project environment under `adapters/<name>/.venv`.** It is ignored by git. A root tool that walks
  the tree must leave it out, as `.yamllint.yml` does.
- **`pytest.importorskip` on the vendor client.** Some test modules copied from the Sync package still
  call it. In the environment of the project the client is installed, so the call does not skip.

## What differs for each adapter

| Adapter | Vendor client in the file | Shared helpers of the Sync package | Built on `genericrestapi` of the Sync package |
|---|---|---|---|
| `aci` | None (`requests`, `urllib3`, provided by Sync) | `references`, `utils` | No |
| `ipfabricsync` | `ipfabric`, with compiled code and a `urllib3-future` without the module `urllib3` (research R23) | `utils` | No |
| `msgraphsync` | `msgraph-sdk`, `azure-identity`, with compiled code; research R23 on the namespace `opentelemetry` | `utils` | No |
| `nautobot` | `pynautobot` | `endpoint_records`, `references`, `utils` | No |
| `netbox` | `pynetbox` | `endpoint_records`, `references`, `utils` | No |
| `peeringmanager` | None | `genericrestapi` | Yes |
| `prometheus` | None today: Prefect requires `prometheus-client`, so Sync provides it | None | No |
| `slurpitsync` | `slurpit-sdk` and `python-toon` | `utils` | No |
| `webex` | None (`requests`, `pydantic`, provided by Sync) | `genericrestapi`, `rest_api_client`, `utils` | Yes |

`msgraphsync` and `webex` never had a declaration in the Sync package. Their projects take credentials
from the settings that Sync releases for a registered run.
