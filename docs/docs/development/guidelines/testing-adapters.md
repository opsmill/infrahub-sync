---
title: "Testing adapters"
---

## Testing adapters

> Part of: Develop > Guidelines | Related: [Testing an adapter](../guides/testing-an-adapter.md), [Adapter anatomy](../knowledge/adapter-anatomy.md)

Rules for what an adapter's tests must cover and how they are written. For the mechanics of
writing and running them — fixtures, mocking, commands — see
[Testing an adapter](../guides/testing-an-adapter.md).

### Mock the upstream; never require a live server

**Always stub the upstream client so the default suite runs offline:**

```python
# ✅ Good — controlled responses, deterministic, fast
api = MagicMock()
api.dcim.devices.filter.return_value = [ ... ]

# ❌ Bad — needs a real NetBox, flaky, slow, leaks credentials
api = pynetbox.api(url=os.environ["NETBOX_URL"], token=...)
```

The unit tests of an adapter must pass with no network access and no secrets. Tests that need a
live system are integration tests (see below).

### Cover the conversion path

**Always test that records become correct DiffSync models:**

- `record_to_data`, called through the base-class `model_loader`, maps fields to the right
  destination names.
- Filters keep and drop the right records.
- Transforms produce native-typed values.
- `identifiers` and `local_id` are populated, and `reference` fields resolve to peer
  `unique_id`s — including the list-reference case.
- On the source side, a record the read cannot build for a reason of the load report is
  recorded in `load_report`, and the read continues with the next record. Any other error is
  raised as `RecordLoadError` and ends the read.

### Cover the incremental contract

**Always test the cursor methods an adapter declares:**

- `cursor_tier_for` returns the expected tier for mapped kinds and `CursorTier.NONE` for
  unmapped ones.
- `list_changed_since` issues the correct change filter (for example `last_updated__gte`) and
  yields model data, as `record_to_data` returns it.
- `list_existing_ids` yields the current `unique_id`s.
- An adapter that declares a non-`NONE` tier but omits `list_changed_since` must fail — assert
  the `NotImplementedError`. `tests/test_diffsync_mixin_contract.py` covers the mixin defaults;
  per-adapter tests cover the overrides.

### Cover the error and edge cases

**Always test the failure modes a connector actually hits:**

- Empty result sets and pagination across multiple pages.
- Authentication failures (401 / 403) and timeouts surface as clear errors, not silent passes.
- Unknown model names raise rather than returning empty.

### Test a source adapter in its own project

**Always put the unit tests of a source adapter in `adapters/<name>/tests/`:**

- The tests run in the environment of the project, with its lock and its vendor client. The vendor
  client is a dependency of the project, so a test does not need to skip when it is absent. Some
  modules copied from the Sync package still call `pytest.importorskip` on the client; in the
  environment of the project that call does not skip.
- A project holds the tests of its own adapter. A case that applied to several adapters is written in
  each project; for example, the helper `peer_order.py` is in the `tests/` directory of the
  `nautobot` and `netbox` projects, and in `tests/adapters/` of the repository for the generic REST
  API adapter of the Sync package.
- Keep standalone project tests independent of the repository’s `tests` and `development`
  packages. The NetBox benchmark test (`test_netbox_benchmark_changes.py`) exercises the
  repository’s datasets and imports their helpers from `development.netbox.datasets`. Run it
  from a checkout that includes those datasets.
- The adapter file has its own test, `tests/adapters_parity/test_<name>_project.py` at the repository
  root. Its tests marked `network` build the file and check the plan rows and fingerprint against
  recorded source data. The NetBox test also checks the problems reported for a missing site and a
  missing VRF. The IP Fabric test checks the problem reported for an empty required relationship.

The Infrahub adapter is part of the Sync package, and its tests are in `tests/adapters/`.

<!-- Extracted from dev/specs/archive/001-plan-artifact-saved-apply on 2026-07-28 -->

### Never claim an unexecuted test as evidence

**Always record a run before marking a test done — a pass, or a skip whose reason is verifiable:**

A test that has never run is not evidence of anything, including of its own validity. A delivery run
closed seven `integration`-marked tasks on tests that were not merely unexecuted but **non-functional**:
the generate step was missing from the fixture, so every one of them errored in setup. Only execution
revealed that. "Authored, not satisfied" is too generous a description of that state, because it implies
the only missing ingredient is an environment.

- An `integration`-marked test is done when there is a recorded run, not when it is written.
- A precondition the environment cannot satisfy is a **skip with a reason in the message**, not an
  error. An erroring fixture reports a defect; a schema or environment that cannot establish the
  precondition is neither a defect nor an absent environment.
- If a test cannot be run at all in this repository, say what it does *not* yet bound. Do not let
  authorship stand in for coverage.

### Assert the effect that leaves the process, not the state before it

**Always pick an observable a broken implementation actually fails:**

Several assertions in this repository's history passed against implementations that did nothing. Prefer
the outermost observable you can reach offline:

- **Assert the issued call, not in-memory state.** SDK relationship editors are purely local, so
  asserting a manager's `peer_ids` passes against code that reconciles and never writes. Assert the
  rendered mutation, or the client call, instead.
- **Assert that a read happened, not that two calls were ordered.** A self-guarding `fetch()` satisfies
  "fetched before read" while reading nothing. If the property is "a destination read was issued", assert
  that.
- **Beware assertions a mock cannot fail.** A mock holds no destination state, so "two applies produce
  one object" cannot fail against one. Byte-identity of two rendered inputs is the offline-checkable
  claim; convergence itself needs the live suite.
- **Give the fixture something to catch.** An assertion that a write names no unmapped field needs a
  fixture kind that *declares* an unmapped field. Otherwise it passes against the bug it exists for.
- When an assertion depends on undocumented behaviour of a dependency pinned by a **range**, add a
  tripwire test that goes straight at the dependency with no local code involved, and fails loudly when
  the behaviour changes.

### Keep tests atomic and integration tests opt-in

**Always isolate one behavior per test and mark live tests:**

- One assertion target per test; parametrize configuration-parsing and mapping cases instead of
  looping inside a test.
- Name a unit test module `test_<adapter>_*.py`: under `adapters/<name>/tests/` for a source
  adapter, under `tests/adapters/` for the Infrahub adapter.
- Mark anything that talks to a real system `@pytest.mark.integration` and keep it under
  `tests/integration/` so the offline default, `uv run invoke tests.tests-unit`, stays offline.

### See also

- [Testing tiers](testing-tiers.md) — which command runs which suite, and what a skip means.
- [Testing an adapter](../guides/testing-an-adapter.md) — fixtures, mocking, and commands.
- [Writing an adapter](writing-an-adapter.md) — the code these tests exercise.
- [Incremental sync and cache](../knowledge/incremental-and-cache.md) — the cursor behavior to test.
