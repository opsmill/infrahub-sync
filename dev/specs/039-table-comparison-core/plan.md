# Implementation plan: plan a sync of a large inventory with less worker memory and less client time

**Branch** `claude/wonderful-feynman-6b2c55`, cut from `d014c34`.
[Specification](spec.md) · [Research](research.md) · [Data model](data-model.md) ·
Contracts: [adapter base classes](contracts/record-adapter.md),
[Rust core](contracts/rust-core.md), [Infrahub client](contracts/infrahub-client.md) ·
[Acceptance guide](quickstart.md) · [Measurements](measurements/README.md) ·
[Crate evaluation](evaluations/netbox-nautobot-crates/README.md).

## Summary

During a plan, the sync worker holds every Infrahub node as an SDK node object and every record
of both sides as a diffsync model, and compares the two sides with diffsync. For 100,000 nodes
on one side this costs 828 MB and 7.3 s for the node objects, 206 MB for each side's models and
3.4 s for the comparison.

The plan replaces this in two deliveries. The saved plan does not change in either.

**Delivery 1 (US1, US3, US4, US5): the table comparison.**

1. **Reference plans** (R8): record the current engine's plans and the benchmark baseline
   before anything changes.
2. **Build** (R14, R18): a Cargo workspace under `rust/`, a second distribution
   `infrahub-sync-core` built with maturin, the uv workspace, the toolchain in CI and in the
   image.
3. **Record store** (R1, R2): each side's records in typed tables inside the Rust core, read
   back as model instances built on demand.
4. **Base classes** (R3, R6): `RecordAdapter` and `RecordModel` replace the diffsync classes in
   the Sync package, its tests and `examples/`.
5. **Comparison** (R4, R5): `diff_from` compares two stores in the Rust core and returns the
   changed records.
6. **Snapshots and the warm path** (R7, R9, R19).
7. **Start check, documentation, changelog** (R15).

**Delivery 2 (US2): the Infrahub read.**

1. **Rust client** (R10): the `infrahub-client` crate.
2. **Table read** (R11, R12, R13): eligible kinds are read into their table directly; the others
   read through the SDK.
3. **Benchmark** at 100,000 and 1,000,000 nodes against the targets.

**Removal of diffsync** (R16, FR-019, FR-020) is a third step. It ships with delivery 1 if each
of the ten maintained adapters has a version on the new base classes by then, and otherwise in
the first release in which they do. Until then diffsync stays installed and the old mixin names
are aliases.

US6 has no task (R20).

## Technical context

- **Languages**: Python 3.11 to 3.13; Rust, stable toolchain pinned in
  `rust/rust-toolchain.toml` (1.91 or later, which the libraries below need).
- **New Rust dependencies**: PyO3 0.30 (stable ABI for Python 3.11), `arrow-array`,
  `arrow-schema` and `arrow-select` 60, `pyo3-arrow` 0.21 for the export to `pyarrow`,
  `reqwest` 0.13 with `rustls`, `tokio`, `serde` and `serde_json`. The prototype built with
  these versions.
- **New Python build dependency**: maturin 1.16 or later, for the `infrahub-sync-core`
  distribution only. `infrahub-sync` keeps `hatchling` and stays pure Python.
- **Removed dependency**: `diffsync`, in the removal step.
- **Storage**: no change to the product store. Snapshots stay Parquet; the plan's files keep
  their formats.
- **Tests**: `pytest` for the Python side, including the reference plans; `cargo test` for the
  two crates; one opt-in benchmark outside CI.
- **Platforms**: the image on linux/amd64 and linux/arm64; wheels of the Rust core for Linux
  x86-64 and arm64 and macOS x86-64 and arm64.
- **Targets**: SC-001 (a quarter of today's peak memory at 100,000 nodes on each side), SC-002
  (a fifth of today's read and comparison time), SC-005 (1,000,000 nodes on each side within
  4 GB). They are reached after delivery 2 (research, "What Rust is needed for").
- **No change** to the CLI, the Sync API, the web interface, the configuration keys or the
  apply path.

## Constitution check

| Principle | Before design | After design |
| --- | --- | --- |
| I, read-only by default | A plan only reads. | Unchanged. `apply`, `verify` and `runs resume` are not touched. The Rust client sends only the count query and the page queries of a read. |
| II, idempotency and safety | The plan's bytes must not change, or a re-plan of an unchanged source would differ. | R8 records reference plans first; every later plan is compared with them, checksum included. The Rust client handles 401, 403, timeouts, empty pages and HTTP 429 with the SDK's rules (R10, R13). A kind the table read cannot serve reads through the SDK (R12). |
| III, adapter symmetry | Every adapter inherits diffsync classes. | The contract's methods do not change; the two base classes do (R3). The Infrahub adapter stays in `infrahub_sync/adapters/`; if it moves first, the table read of delivery 2 goes with it. The comparison still runs in the engine. |
| IV, type safety | — | The Rust core ships type stubs, so `ty` checks its callers. New Python code is typed; errors are specific classes (R13). No `ty` override. |
| V, tests | Tests first for each step. | Reference plans before the change; unit tests of the store, the comparison and the client's error cases (401, 403, timeout, empty page, 429); the unit tier at each checkpoint. |
| VI, secrets | The Rust client holds the Infrahub token. | The token is passed in memory, sent only as the `X-INFRAHUB-KEY` header, and left out of every error text and log line; a test checks each error class ([secret redaction](../../guidelines/secret-redaction.md)). |
| VII, simplicity | A second language, a second distribution and six new libraries. | Justified below. The SDK keeps query rendering, the schema and writes, so the Rust client has one job. |

Gate: passes, with the additions listed under "Complexity tracking".

## Project structure and delivery

Documentation in `dev/specs/039-table-comparison-core/`: `spec.md`, `research.md`,
`data-model.md`, `contracts/`, `quickstart.md`, `measurements/`, `evaluations/`, `tasks.md`.

Source changes:

```text
rust/                                  # new Cargo workspace
├─ Cargo.toml, Cargo.lock, rust-toolchain.toml
├─ infrahub-client/                    # delivery 2: library crate, no Python (R10)
│  └─ src/{lib,config,client,pages,decode,retry,error}.rs
└─ infrahub-sync-core/                 # the Python extension (R14)
   ├─ pyproject.toml                   # maturin; distribution infrahub-sync-core
   ├─ python/infrahub_sync_core/       # __init__.pyi, py.typed
   └─ src/{lib,store,compare,export,read,error}.rs
infrahub_sync/
├─ __init__.py                         # RecordAdapter, RecordModel, flags enum, aliases;
│                                      #   no import of the Rust core at import time
├─ records.py                          # new: the two base classes and the store's Python face
├─ comparison.py                       # new: Comparison and its elements (R4)
├─ warm_read.py, cache/incremental.py  # store add, update, remove (R9)
├─ cache/parquet_io.py                 # snapshot written in batches (R7)
├─ potenda/__init__.py                 # diff, snapshots, _diff_to_rows, log line
├─ plan/derive.py, plan/problems.py    # exception names only
├─ adapters/infrahub.py                # base classes; delivery 2: the table read (R11, R12)
├─ adapters/infrahub_table_read.py     # new, delivery 2
├─ infrahub_errors.py, service/failure_cause.py   # read error classes (R13)
├─ runtime_schema/models.py, worker.py, generator/ # RecordModel as the base
├─ utils.py, plugin_loader.py, execution.py        # store assembly, required bases, log level
├─ configuration/models.py             # flags enum (R6)
├─ service/worker.py, service/serve.py # start check (R15)
├─ service/adapter_source_install.py, adapter_files/loading.py, libraries.py,
│  service/adapter_health.py           # removal step: refusal of diffsync (R16); SYNC_MODULES
└─ provided_libraries.json             # regenerated
tests/
├─ data/reference_plans/               # recorded from the current engine (R8)
├─ plan/test_reference_plans.py        # every recorded plan, checksum included
├─ records/                            # store, record instances, comparison, snapshots
├─ adapters/test_infrahub_table_read*.py   # delivery 2
├─ service/, adapter_files/            # start check, refusal of diffsync
└─ (existing tests and fixtures that inherit diffsync classes move to the new base classes)
development/
├─ Dockerfile                          # Rust build stage
└─ bench/simulated_infrahub.py, plan_memory.py     # FR-016
tasks/                                 # format, lint, tests.tests-rust, bench.plan-memory, dev
.github/                               # workflows, file-filters.yml, dependabot.yml
pyproject.toml, uv.lock                # uv workspace, extras
examples/                              # custom adapter and generated models on the new bases
docs/docs/, dev/knowledge/, dev/guides/, dev/adr/  # see "Documentation" below
changelog/                             # one fragment for each delivery
```

Order of steps. Each step starts with its tests, then `uv run invoke format`, its own tests,
`uv run ruff check .`, and one commit with explicit paths.

**Delivery 1**

1. Reference plans and the benchmark baseline, on the current engine (R8, R17). Nothing else
   changes in this step.
2. Build: the Cargo workspace with an empty extension, the uv workspace, the `invoke` tasks, CI,
   the image, the registered files (R14, R18). The first check is the list under "To verify
   first" in R14.
3. The record store in the Rust core, with its type stubs and unit tests (R1).
4. `RecordModel`, `RecordAdapter`, the exceptions and the flags enum, with the old mixin names
   as aliases (R2, R3, R6). The engine, the Infrahub adapter, the runtime models and the
   generator move to them. Tests and fixtures move with them.
5. The comparison in the Rust core and `Comparison` in Python (R4, R5). `Potenda.diff` and
   `_diff_to_rows` read it (R19).
6. Snapshots in batches (R7) and the warm path on the store (R9).
7. The start check (R15).
8. Documentation and the changelog fragment.
9. Checkpoint: `uv run invoke lint`, `uv run ty check .`, `uv run ruff check .`, the Rust gates,
   the unit tier, the reference plans, the benchmark at 100,000 nodes.

**Delivery 2**

10. The `infrahub-client` crate with its tests against a local test server: settings, headers,
    paging, concurrency, retry, HTTP 429, every error class (R10).
11. The binding and the read error classes, with the failure types (R13).
12. The table read in the Infrahub adapter: eligibility, the query from the SDK, peers, IP
    values, fallback, the log line (R11, R12).
13. The benchmark at 100,000 and 1,000,000 nodes; the results against SC-001, SC-002, SC-005
    and SC-009 are saved in this spec folder.
14. Documentation, the changelog fragment, checkpoint as in step 9.

**Removal of diffsync**

15. The refusal at install and at run, with its finding and cause (R16).
16. Remove the aliases, the dependency and the provided library; regenerate
    `provided_libraries.json`; check SC-008.

Documentation to update: `dev/knowledge/adapter-anatomy.md`, `sync-architecture.md`,
`repository-tour.md`, `incremental-and-cache.md` and `quality-gates.md`;
`dev/guides/adding-an-adapter.md`; `docs/docs/adapters/authoring-adapters.mdx`,
`docs/docs/installation.mdx` and the development stack page (the toolchain); `AGENTS.md`
(setup, tech stack, the Rust gates); an ADR for the Rust core and one for the removal of
diffsync.

Commits end with the attribution lines the session provides. Nothing is merged and no pull
request is opened without the user asking.

## Complexity tracking

| Addition | Why it is needed now | Simpler alternative rejected |
| --- | --- | --- |
| A second language (Rust) and a compiled extension | The product owner decided on a Rust core on 2026-12-12. Delivery 2 needs page decoding on several threads without Python's lock, and SC-005 needs the tables' memory. | Python only: a dictionary store and comparison reach delivery 1's share of the targets, but hold 3.5 times the memory of a table and cannot decode pages in parallel. |
| A second distribution, `infrahub-sync-core`, and a uv workspace | The CLI is installed from PyPI on any platform and must stay pure Python (FR-024). The module must be top-level, or the development stack's mount hides it. | One distribution with the compiled module inside `infrahub_sync/`: every CLI installation then needs a wheel for its platform or a compiler. |
| The Rust toolchain for developers and CI | One pull request can change the Rust code and its Python caller, and CI tests them together. | Lock a published wheel of the core: a checkout needs no toolchain, but one change needs two releases, and a checkout ahead of the locked core fails. |
| A Rust client for Infrahub beside the Python SDK | The SDK builds one object for each node; that is the largest cost measured. The product owner decided OpsMill writes this client. | A read through `execute_graphql` in Python that skips node objects: removes most of the time, keeps Python dictionaries for every page and decodes on one thread. Review this choice if delivery 2 slips: it would bring most of SC-002 earlier. |
| Two read paths in the Infrahub adapter (table and SDK) | Built-in kinds, generic kinds and peers with indirect identities need the SDK's fallbacks (R12). | Reimplement every fallback in the table read: a second copy of rules that few kinds use. |
| Old mixin names kept as aliases for one release | Installed adapters keep running until each maintained adapter has a version on the new base classes (FR-019). | Remove at once: every installed adapter version fails at import on upgrade. |
