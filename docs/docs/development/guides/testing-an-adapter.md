---
title: "Testing an adapter"
---

## Testing an adapter

> Part of: Develop > Guides | Related: [Testing adapters](../guidelines/testing-adapters.md), [Testing tiers](../guidelines/testing-tiers.md), [Adding an adapter](adding-an-adapter.md), [Write an adapter](../../adapters/authoring-adapters.mdx)

Step-by-step guide for writing and running the tests of a source adapter. It covers the mechanics:
mocking, fixtures and commands. [Testing adapters](../guidelines/testing-adapters.md) defines what
coverage is required.

A source adapter is a project under `adapters/<name>/`, so its tests are in two places:

- The unit tests of the adapter are in `adapters/<name>/tests/` and run in the environment of the
  project, with its own lock and its vendor client.
- The test of the adapter file is `tests/adapters_parity/test_<name>_project.py` at the repository
  root. It builds the file and checks the plan that the file gives.

The Infrahub adapter is part of the Sync package. Its tests stay in `tests/adapters/`. An adapter
written outside OpsMill keeps its tests in its own project;
[Write an adapter](../../adapters/authoring-adapters.mdx) describes such a project.

### When to test

Every new or changed adapter needs tests before it is merged. Write them alongside the
adapter (the step "Write the tests of the project" of [Adding an adapter](adding-an-adapter.md)),
not afterward. The tests mock the upstream system rather than calling it.

### Prerequisites

- The project installed: `uv sync --locked` in `adapters/<name>/`.
- The adapter under test, with its `list_records`, `record_to_data` and any incremental methods.
- Familiarity with `unittest.mock` and pytest fixtures.
- The existing tests as templates: `adapters/netbox/tests/test_netbox_incremental.py` and
  `tests/test_diffsync_mixin_contract.py`.

### Steps

#### Step 1: Create the test module

Add `adapters/<name>/tests/test_<name>_*.py`, for example `test_mysystem_incremental.py` for the
cursor methods and `test_mysystem_loader.py` for conversion. The `tests/` directory of a project has
no `__init__.py`, so pytest imports each module by its plain name, and a test imports a helper of the
same directory by its plain name, for example the helper `peer_order.py`.

Do not import `tests` or `development` from a project test. The editable install of Sync makes the
packages of the repository root importable in the environment of a project, and an installed Sync
does not have them.

#### Step 2: Build a fake client

The vendor client is a dependency of the project, so it is installed and the adapter module imports
it as it is. Replace the method that creates the client with one that returns a `MagicMock`, and feed
the mock sample records shaped like the real API response:

```python
from unittest.mock import MagicMock

import pytest

from infrahub_sync import SyncAdapter, SyncConfig


@pytest.fixture(autouse=True)
def _stubbed_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "infrahub_sync_mysystem.adapter.MysystemAdapter._create_client",
        lambda _self, _adapter: MagicMock(),
    )


def make_adapter(config: SyncConfig):
    from infrahub_sync_mysystem.adapter import MysystemAdapter

    return MysystemAdapter(target="source", adapter=config.source, config=config)
```

Keep the sample records and a minimal `SyncConfig` (with a `schema_mapping`) in fixtures so
several tests share them. `adapters/netbox/tests/test_netbox_incremental.py` shows the concrete
construction for a real adapter.

#### Step 3: Test the conversion path

Drive the base-class `model_loader` with the fake records, so the test runs the same read loop
as a plan, and assert the resulting models. Check that fields map to the right names, that
`local_id` and `identifiers` are set, and that `reference` fields resolve to peer `unique_id`s:

```python
def test_loader_maps_fields(adapter, device_model):
    adapter.client.get.return_value = [{"id": 1, "name": "rtr1", "device_type": "qfx"}]
    adapter.model_loader("InfraDevice", device_model)
    obj = adapter.get(device_model, "rtr1")
    assert obj.type == "qfx"
    assert obj.local_id == "1"
```

Add cases for filters (kept and dropped) and transforms (native-typed output). Add a case for a
record the read cannot build, such as a reference to a peer the source does not return, and assert
the entry in `adapter.load_report` and that the read continued with the next record.

#### Step 4: Test the incremental contract

If the adapter declares cursor support, assert each method:

```python
from infrahub_sync.cache.cursors import CursorState, CursorTier

def test_cursor_tier(adapter):
    assert adapter.cursor_tier_for("InfraDevice") == CursorTier.TIMESTAMP
    assert adapter.cursor_tier_for("Unmapped") == CursorTier.NONE

def test_list_changed_since_uses_change_filter(adapter):
    cursor = CursorState(tier=CursorTier.TIMESTAMP, value="2024-01-01T00:00:00Z")
    list(adapter.list_changed_since("InfraDevice", cursor))
    # assert the client was queried with the change filter, e.g. last_updated__gte
    # and that each yielded row is model data, as record_to_data returns it
```

Also assert that declaring a non-`NONE` tier without implementing `list_changed_since` raises
`NotImplementedError`. The mixin defaults are covered in `tests/test_diffsync_mixin_contract.py` at
the repository root.

#### Step 5: Test the edge cases

Cover empty result sets, pagination, and that authentication failures (401 / 403), timeouts,
and unknown model names raise clear errors rather than passing silently.

#### Step 6: Run the tests of the project

From the project directory:

```bash
uv run --locked pytest tests/test_mysystem_loader.py   # the module you are writing
uv run --locked pytest                                 # every test of the project
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

The job `adapters` of `.github/workflows/workflow-tests.yml` runs `uv sync --locked` and
`uv run --locked pytest` in each project, with Python 3.13. The unit tier of the repository root,
`uv run invoke tests.tests-unit`, does not collect the tests of a project.

#### Step 7: Write the test of the adapter file

Add `tests/adapters_parity/test_<name>_project.py`, with the shared parts of
`tests/adapters_parity/harness.py`. Copy the module of a maintained adapter whose vendor client
works the same way, and change the names, the recorded responses of the source and the
configuration. The module has two groups of tests:

- Tests with no marker read files of the repository only and run in the unit tier, for example the
  facts of the declaration and the range of the vendor client in `pyproject.toml`.
- Tests with the marker `network` build the adapter file, so the installer reads the package index
  for the vendor client. They check the file, load its classes in a new process, and assert the plan
  rows, the plan problems and the plan fingerprint
  ([ADR 0007](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0007-canonical-plan-fingerprint-as-equivalence-oracle.md))
  from recorded source data.

`answer_requests` of the harness replaces the transport of `requests`, so the vendor client runs
unchanged and receives the recorded JSON response of each URL path. It answers `GET` requests only,
through `requests` only. An adapter whose client uses `httpx` needs another function of the same
kind.

Run the module from the root environment:

```bash
uv run pytest -m "not network" tests/adapters_parity/test_mysystem_project.py   # the tests with no marker
uv run pytest -m network tests/adapters_parity/test_mysystem_project.py         # the tests that build the file
```

The job `adapters` runs the tests marked `network` for each project. The unit tier leaves them out,
so run them locally before each change of a project. On a computer that is not Linux x86_64 or
aarch64 with Python 3.13, the tests that load compiled code from the file are skipped.

### Integration tests

Tests that talk to a live system go under `tests/integration/` at the repository root, marked so
they are opt-in:

```python
import pytest

@pytest.mark.integration
def test_live_load(): ...
```

Run them explicitly and only when credentials are available:

```bash
uv run invoke tests.tests-integration
```

[Testing tiers](../guidelines/testing-tiers.md) covers what the integration tier needs before it
proves anything.

### Verification

- `uv run --locked pytest` passes in the project directory, with no live system and no credentials.
- The tests marked `network` of `tests/adapters_parity/test_<name>_project.py` pass.
- `uv run ruff check .` and `uv run ty check` are clean in the project directory.

### Quality checklist

- [ ] Upstream client mocked; no network in the unit tests of the project.
- [ ] Conversion covered: field mapping, `local_id`, identifiers, references (single and list).
- [ ] Filters and transforms covered.
- [ ] Cursor methods covered (tier, change filter, existing ids) if the adapter is incremental.
- [ ] Edge cases covered: empty, pagination, 401/403, timeout, unknown model.
- [ ] The test of the adapter file asserts the plan from recorded source data.
- [ ] Live tests marked `@pytest.mark.integration` under `tests/integration/`.

### Related resources

- [Testing adapters](../guidelines/testing-adapters.md): the required coverage and conventions.
- [Testing tiers](../guidelines/testing-tiers.md): which command runs which suite.
- [Adding an adapter](adding-an-adapter.md): where testing fits in the full procedure.
- [Incremental sync and cache](../knowledge/incremental-and-cache.md): the behavior to test.
