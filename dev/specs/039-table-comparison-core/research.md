# Research: plan a sync of a large inventory with less worker memory and less client time

All line numbers refer to commit `d014c34`. "The agents" are four read-only research agents of
the session that wrote this spec, run on 2026-12-12; each fact below that comes from them
carries the file and line they read. Library facts were read in the installed packages
(`diffsync` 2.2.3, `infrahub-sdk` 1.24.0). Measurements are in
[measurements/README.md](measurements/README.md), the crate evaluation in
[evaluations/netbox-nautobot-crates/README.md](evaluations/netbox-nautobot-crates/README.md).

## What the code does today

### diffsync in the Sync package

- 26 files of `infrahub_sync/` name diffsync, and 106 files of `tests/` and `examples/`.
- Each side of a plan has one `LocalStore`, a dictionary `kind → unique id → model instance`
  (`infrahub_sync/utils.py:263-277`). The engine needs these store operations:
  - add with duplicate detection (`infrahub_sync/__init__.py:903`);
  - get by kind and unique id (`__init__.py:1021`, `plan/derive.py:177`, `plan/problems.py:561`);
  - iterate a kind in insertion order (`get_all`, many callers);
  - remove, and update in place (`warm_read.py:95`, `cache/incremental.py:425-429`);
  - count for each kind (`potenda/__init__.py:827-828`).
- A record's unique id is its identifier values, in declared order, joined with `__`
  (`diffsync/__init__.py:324`).
- A model field has one of these types: `str`, `int`, `bool`, `list[Any]` for an attribute, and
  `str`, `str | None`, `list[str]` for a relationship
  (`infrahub_sync/runtime_schema/models.py:35-80`).
- Pydantic validates each source record in `load_record` (`__init__.py:857`), and each failure
  becomes one `load_report` reason (`__init__.py:859-888`).
- Not used anywhere in the Sync package: `sync_from`, `sync_to`, `diff_to`, the model methods
  `create`, `update` and `delete`, and `_children`.

### The comparison

- `Potenda.diff` calls `destination.diff_from(source, flags=..., callback=...)`
  (`potenda/__init__.py:1492-1496`).
- diffsync pairs records by unique id. A record of the source only is a create. A record of both
  sides is an update when any attribute held by both differs under Python `!=`, attribute by
  attribute: `1 == True` counts as equal, and list order matters (`diffsync/diff.py:236-254`).
- `SKIP_UNMATCHED_DST` is always in effect, so the comparison never holds a delete
  (`__init__.py:272`). Deletes come from `derive_deletes` (`plan/derive.py:936-947`).
- `SKIP_UNMATCHED_SRC` removes the creates. `CONTINUE_ON_FAILURE` and `LOG_UNCHANGED_RECORDS`
  have no effect: only diffsync's sync path reads them, and Sync never calls it.
- The consumers of the result read `diff.children` (kind, then name, then element) and, on an
  element, `type`, `action`, `keys`, `source_attrs`, `name`, `get_attrs_diffs()` and
  `child_diff` (`plan/derive.py:804-861`, `plan/last_changes.py:120`,
  `potenda/__init__.py:1503-1518`). Nothing else.

### What else reads the two sides

Plan derivation, `derive_deletes` and the problem pass read whole kinds through the store:
every record of a kind, lookups by identity, and each record's `get_identifiers()`,
`get_attrs()`, `get_unique_id()`, `get_shortname()` and `local_id`
(`plan/derive.py:522-525, 939-954`, `plan/problems.py:254-265, 832-837`).

### What fixes the saved plan's bytes

- Operations are sorted by `(tier, operation_id)` before they are written
  (`plan/writer.py:176-178`). The order of the comparison does not reach `operations.jsonl`.
- The checksum covers the manifest and the operations bytes (`plan/checksum.py:59-67`). The
  manifest holds a digest of each `A/<kind>.parquet`: every row's canonical JSON, in file order
  (`plan/checksum.py:70-103`). File order is the order in which records were added to the store
  (`potenda/__init__.py:1021-1038`).
- The checksum also covers the destination node id of each update, the lineage and the
  last-change file. So two plans against two different Infrahub instances never have the same
  checksum (`infrahub_sync/plan/digest.py:14-17`).
- No recorded checksum of a whole plan exists in the repository.
  `tests/data/valid_plan_bytes/` holds two plans, compared without their checksum.

### The Infrahub read

- `model_loader` (`adapters/infrahub.py:1606-1643`) reads with `client.all(parallel=True,
  populate_store=True, only=[...])`, converts each node with `infrahub_node_to_diffsync`
  (`:1959-2050`) and admits each record.
- Every value of the record comes from raw response values: the node `id` and `__typename`,
  each attribute `value`, each peer `id` and `__typename`. The SDK node object adds nothing the
  record needs.
- The request is `POST {address}/graphql/{branch}` with the same query text for every page and
  the variables `offset` and `limit` (`infrahub_sdk/client.py:2723-2727, 3310-3313`). A parallel
  read sends one count query, then every page, at most `max_concurrent_execution` at a time.
- Many-peer relationships arrive inside the node's page.
- A peer becomes a peer identity in three ways: from the SDK store when the peer's kind was read
  earlier; from `_load_missing_peers`, which reads the missing peers by id, one page of ids for
  each request (`:1705-1743`); or from one `client.get` for each peer still missing
  (`:271-275, 1845-1852`).
- Metadata is requested only for a destination `IpamNamespace`, to record the built-in nodes
  (`:2088-2096, 2187-2204`).
- `IPHost` and `IPNetwork` values pass through Python's `ipaddress` and back to text
  (`infrahub_sdk/node/attribute.py:119-125`, `adapters/infrahub.py:1994-1998`).
- The SDK opens a new connection for every request (`infrahub_sdk/client.py:4457`).
- Settings: address, token, branch, `verify_ssl`, `pagination_size` and
  `max_concurrent_execution` come from the configuration package; the timeout is fixed at 60 s;
  proxy, CA file, retry and rate-limit settings come from `INFRAHUB_*` variables of the worker
  (`adapters/infrahub.py:99-145`, `infrahub_sdk/config.py:39-152`). The token is sent in the
  header `X-INFRAHUB-KEY`.
- Failure types are decided from exception classes and from the HTTP status on the cause, never
  from text (`service/failure_cause.py`).

### Build, CI and release

- The build backend is `hatchling`; the wheel is pure Python (`pyproject.toml:146-162`). One
  `uv build` on one runner publishes it to PyPI (`workflow-publish.yml:65, 105-113`).
- CLI users install from PyPI; the Sync API and the worker run from the image.
- `infrahub_sync/__init__.py:13-14` imports diffsync when the package is imported, and the CLI
  imports the package.
- The image has no Rust stage (`development/Dockerfile`). The development stack mounts
  `infrahub_sync/` from the host over the image's copy (`development/docker-compose.yml:79-90`).
- No CI job has a Rust toolchain. CI runs each lint command itself, not `invoke lint`.
- `adapters.provided-libraries` exports the lock and installs it with `--only-binary :all:`
  (`tasks/adapters.py:52-60, 132-150`).
- No code inspects the imports of an adapter. After diffsync leaves the provided libraries, an
  adapter that names diffsync in its own dependencies would install it and run
  (`service/adapter_source_install.py:185-265`, `adapter_files/loading.py:995-1022`).

## Decisions

### R1 — The Rust core holds each side as one typed table for each kind (FR-001)

- **Decision**: a record store in the Rust core replaces the diffsync store. For each kind it
  holds one column for each model field, the unique id, `local_id`, an index from unique id to
  row and an index from `local_id` to unique id. Records are added one at a time and keep their
  insertion order.
- **Rationale**: the read loop admits records one at a time and looks up peers between two
  admissions (`__init__.py:785-802, 906-909`), so a store filled in batches would need a flush
  before each lookup. A call into the core for each record costs little: the prototype fills a
  table from dictionaries at 0.26 s for 100,000 records, in Python.
- **Alternatives**: `pyarrow` tables built in Python batches (needs the flush; the index stays
  in Python); Python dictionaries (75 MB for 100,000 records against 20 MB as a table; meets the
  target at 100,000 nodes but not SC-005).

### R2 — A stored record is returned as a model instance built on demand (FR-004, FR-005)

- **Decision**: `get`, `get_all` and `store.get` return an instance of the kind's model, built
  from the table row without validation (`model_construct`). The instance is not kept. A change
  to a stored record goes through an explicit `update`.
- **Rationale**: derivation and the problem pass (about 2,200 lines) read records through the
  model's methods. Returning the same class keeps those reads unchanged. Only the warm path
  mutates stored instances in place (`cache/incremental.py:425-429`, `warm_read.py`); it changes
  to `update`.
- **Alternatives**: rewrite derivation and the problem pass over columns (large, and it risks
  the identical plan of FR-002).

### R3 — The Sync package provides the two base classes (FR-004, FR-019)

- **Decision**: `infrahub_sync.RecordAdapter` replaces `(DiffSyncMixin, diffsync.Adapter)` and
  `infrahub_sync.RecordModel` replaces `(DiffSyncModelMixin, diffsync.DiffSyncModel)`.
  `RecordModel` is a Pydantic model with the class variables `_modelname`, `_identifiers`,
  `_attributes` and the methods the engine uses: `get_unique_id`, `create_unique_id`,
  `get_identifiers`, `get_attrs`, `get_type`, `get_shortname`. `RecordAlreadyExists` and
  `RecordNotFound` replace the two diffsync exceptions. The names `DiffSyncMixin` and
  `DiffSyncModelMixin` stay as aliases of the new classes until the release that removes
  diffsync, so an adapter can change in two steps.
- **Rationale**: these are the only diffsync symbols the engine and the adapter contract use.
- **Alternatives**: a copy of diffsync's classes under a new name (keeps unused code: the sync
  path, children, model flags).
- **To verify first**: that an unchanged adapter, whose classes are
  `(DiffSyncMixin, diffsync.Adapter)` and `(DiffSyncModelMixin, diffsync.DiffSyncModel)`, still
  loads and plans while the old names are aliases. The new classes then come first in the
  inheritance order and diffsync's classes second, and both model classes are Pydantic models.
  The unchanged copies under `tests/fixtures/maintained_adapters/netbox/` and
  `tests/fixtures/adapter_projects/sample/` are the test. If this cannot work, installed
  adapters stop at the upgrade, and the new adapter versions must be released before
  delivery 1.

### R4 — The comparison keeps its seam and its reading interface (FR-001, FR-002)

- **Decision**: `RecordAdapter.diff_from(source, flags)` stays the method that `Potenda.diff`
  calls. It asks the Rust core to compare the two stores and returns a `Comparison`: for each
  kind, the changed records only, each with `type`, `name`, `keys`, `action`, `source_attrs` and
  `get_attrs_diffs()`. `Potenda.diff` logs one line when the comparison ends, in place of the
  progress callback.
- **Rationale**: three families of tests script a comparison through their own `diff_from`
  (`tests/test_potenda_plan_artifact.py:158-345, 1689`). Keeping the seam and the interface
  leaves them valid. Unchanged records carried an element with no action; no consumer reads
  them.
- **Alternatives**: a new method name and result shape (every scripted test and every consumer
  changes).

### R5 — Values are compared by type, and list attributes are confirmed in Python (FR-002)

- **Decision**: the core compares `str`, `int`, `bool` and `list[str]` columns directly. An
  attribute of kind `List` (`list[Any]`) is stored as canonical JSON text; when two texts differ,
  Python compares the two values with `!=` before the record counts as an update.
- **Rationale**: both sides' models come from the same mapping, so a field has the same type on
  both sides and typed equality equals Python equality. `list[Any]` is the exception: `[1]`
  equals `[True]` in Python and not as JSON.
- **Known difference**: a list attribute that holds a not-a-number float is unequal to itself in
  Python and equal as text. A test pins the case; no such value is known in the test data.
- **Memory**: the prototype encodes every column of both sides before it compares, which adds
  about 1 GB at 1,000,000 records. The core compares the paired rows column by column instead,
  with no copy of the columns.

### R6 — The Sync package defines the flag names (FR-003)

- **Decision**: an enum of the four names in `infrahub_sync`, with the same integer values as
  `DiffSyncFlags`. `resolve_effective_diffsync_flags` and `configuration/models.py` use it.
- **Rationale**: the key and the names are part of registered configuration packages.

### R7 — A snapshot is written from the store in batches, with the same rows (FR-011)

- **Decision**: `_write_side_snapshot` asks the store for record batches and writes them with one
  Parquet writer. List attributes are decoded from JSON text first. The three engine columns and
  the schema metadata are added as today.
- **Rationale**: the digest covers each row's values in file order, not the file's bytes. Today
  the snapshot builds a list of every row as a dictionary, then a second list with the engine
  columns (`potenda/__init__.py:1021-1038`, `cache/parquet_io.py:147-152`); this is a memory
  peak of its own.
- **Risk**: today's column types are inferred from the values, the new ones are declared. A
  column that holds only nulls changes its Parquet type. The digest reads values, so it does not
  change; the tests of R8 check it on every recorded plan.

### R8 — Reference plans are recorded from the current engine before any change (FR-002)

- **Decision**: the first task adds a test helper that returns a plan's checksum, operations
  bytes, report bytes and snapshot digests, and records them for every scenario that reaches
  diffsync through real adapters: the fixtures of `tests/data/plan_problems/` and
  `tests/data/second_plan/` (`plan_fixture`, `tests/plan/problem_plan.py:250-429`), and the
  example configurations that the unit tier plans. The records are committed under
  `tests/data/reference_plans/`. A test compares every later plan with its record.
- **NetBox tiers**: the benchmark runner already records the operations digest and the counts of
  problems, left-out records and kept records (`tasks/bench.py:454-497`). The baseline of tiers
  S and M is run once on the current engine and its result records are saved in this spec
  folder.
- **Rationale**: no recorded checksum exists, and after R3 the current engine cannot run.

### R9 — The warm path works on the store (FR-014)

- **Decision**: `hydrate_from_parquet`, `apply_changed_rows`, `_replace_old_identity`,
  `drop_missing_local_ids` and `warm_read.py` use the store's `add`, `update` and `remove`. A
  removed row keeps its place empty and an updated row keeps its place, so the order of the
  remaining records is the order diffsync's dictionary gives today.
- **Rationale**: no product entry point reaches the warm path, but its tests must keep passing.

### R10 — The Rust client for Infrahub is a crate with no Python in it (FR-008, FR-009, FR-022)

- **Decision**: `rust/infrahub-client/` is a library crate. It holds the connection settings,
  sends a GraphQL request, runs one count query and the pages of a kind with a limit on
  concurrent requests, decodes each page into record batches from a list of columns to extract,
  and returns typed errors. It uses `reqwest` with `rustls` on `tokio`, and keeps connections
  open between requests. It depends on no other code of this repository.
- **Headers**: `content-type`, `X-INFRAHUB-KEY`, a `User-Agent` that names the client and its
  version, and any headers the caller adds. Python passes the trace headers the SDK would send.
- **Retry and rate limit**: the rules of `infrahub_sdk/retry.py` and `rate_limit.py`: retry off
  by default; when on, connection errors, timeouts and HTTP 500, 502, 503 and 504, with a
  doubling delay; HTTP 429 retried 10 times, `Retry-After` honoured up to 60 s.
- **Not in the crate**: query rendering, the schema, nodes, writes, branches. They stay in the
  Python SDK.
- **Rationale**: the product owner decided that OpsMill writes this client and that it will move
  to its own repository. A crate with one job and no dependency on Sync can move unchanged.
- **Visible change**: Infrahub's access log shows a new `User-Agent` for these requests.

### R11 — The Python SDK renders the query; the Rust client sends it (FR-007)

- **Decision**: the adapter asks the SDK for the query text of the kind, exactly as
  `client.filters` builds it, and passes the text to the Rust read with the page size and the
  concurrency.
- **Rationale**: rendering costs 0.03 ms and sends nothing. Reusing it gives the same request as
  today with no second implementation of the selection rules (`only`, `include`, generics,
  metadata).

### R12 — Which kinds the table read serves, and how peers get their identity (FR-007, FR-023)

- **Decision**: a kind is read into its table directly when all of these hold; otherwise it
  reads through the SDK as today.
  1. The read asks for no metadata (`_reads_metadata` is false).
  2. The kind's schema is a node schema that holds every requested field, so the SDK selects
     with `only` (`_field_selection`, `adapters/infrahub.py:212-220`).
  3. No peer kind of a mapped relationship is a generic.
  4. Every identifier of each peer model is an attribute, not a relationship.
- **Peers**: the page gives each peer's node id and `__typename`. The core resolves a peer id to
  the peer's unique id through the `local_id` index of the peer kind's table. Ids not found are
  read once by id, in pages, with the peer model's identifiers only, as `_load_missing_peers`
  does, and their identities are kept for the run. If an id is still not found, the kind's table
  is discarded and the kind reads through the SDK, which applies its own fallbacks.
- **Values**: `IPHost` and `IPNetwork` columns are converted by the same Python code as today,
  one column at a time, after the read. Other values are stored as received.
- **Log**: one structured line for each kind and side: `kind`, `side`, `path` (`table` or `sdk`)
  and `reason`.
- **Rationale**: the four conditions cover the kinds of the measurements and of the NetBox
  examples; the fallbacks of the SDK read (one request for each missing peer, recursive
  identities, generic lookups) stay in one place.
- **Not determined**: whether Infrahub limits a nested many-peer relationship that carries no
  `limit`. The table read sends the same query, so it receives the same peers as today.

### R13 — Read errors are Sync's own exception classes (FR-009)

- **Decision**: the Python binding raises one class for each outcome: token rejected (401),
  permission missing (403, or a GraphQL permission denial, with the server's messages),
  certificate refused, timeout, unreachable, and other. `service/failure_cause.py` and
  `infrahub_errors.py` map them to the same failure types as the SDK classes. The side read
  still wraps the error in `SideLoadError`.
- **Rationale**: the classification reads classes and a status, so a second set of classes with
  the same outcomes reproduces it. Raising the SDK's classes would need a fake `httpx` response
  as the cause.

### R14 — The Rust core is a second distribution, built from the checkout (FR-015, FR-024)

- **Decision**:
  - `rust/` holds one Cargo workspace with two crates: `infrahub-client` and
    `infrahub-sync-core`. The second is a Python extension built with PyO3 and maturin for
    Python 3.11 and later (one wheel for each platform, stable ABI). Its module is
    `infrahub_sync_core`, a top-level module with type stubs.
  - The repository becomes a uv workspace. `infrahub-sync-core` is a member, and a dependency
    of the `service` and `dev` extras only, at the same version as `infrahub-sync`.
  - The engine imports the module inside the functions that use it. Nothing imported by the CLI
    loads it.
  - Wheels are published for Linux x86-64 and arm64 (manylinux 2.28) and macOS x86-64 and
    arm64, with a source distribution. The image builds the module in a Rust stage.
- **Rationale**: a top-level module is not hidden by the development stack's mount of
  `infrahub_sync/`. An extra keeps the CLI a pure Python installation on every platform. One
  workspace keeps a change of the Rust code and of its Python caller in one pull request.
- **Cost**: a developer and every CI job that installs the `dev` or `service` extra needs the
  Rust toolchain. Measured build of the prototype: 1 min 9 s on 4 CPUs, before caching.
- **Alternatives**: publish the core first and lock it from PyPI, so that a checkout needs no
  toolchain (two releases for one change, and a checkout whose Python code is ahead of the
  locked core fails); put the module inside `infrahub_sync/` (hidden by the mount, and a file
  built on a macOS host does not load in the Linux container).
- **To verify first**: that `uv sync` rebuilds the member when a Rust file changes
  (`tool.uv.cache-keys`), and that `uv lock` and `adapters.provided-libraries` work with a
  workspace member that has no published wheel.

### R15 — The worker and the Sync API check the Rust core at start (FR-018)

- **Decision**: `service/worker.py` `main` and `service/serve.py` import the module after their
  existing start checks and stop with exit code 1 and one message on standard error when the
  import fails. The message names the platform, the Python version and the distribution to
  install.
- **Rationale**: both entry points already stop this way for a missing bootstrap record
  (`service/worker.py:563-573`). Each run is a child process of the worker with the same
  interpreter.

### R16 — An adapter version that imports diffsync is refused (FR-020)

- **Decision**: in the release that removes diffsync:
  - at install, `fetch_and_check` (`service/adapter_source_install.py:233-247`) reads the fetched
    Python files as text and refuses a version that imports `diffsync`, and a version whose
    locked libraries include `diffsync`, with a new finding;
  - at run, `_require_usable` (`adapter_files/loading.py:995-1022`) refuses a stored version
    with the same condition, with a new cause in `AdapterLoadCause` and in the health page's
    causes.
- **Rationale**: without the check, an adapter that depends on diffsync itself still runs on its
  own copy, and one that relied on Sync's copy fails at import with only an error class name.
- **Until that release**: diffsync stays a dependency and a provided library, and the aliases of
  R3 keep installed adapters running.

### R17 — One benchmark measures a plan against a simulated Infrahub (FR-016)

- **Decision**: `uv run invoke bench.plan-memory --nodes N --changed PERCENT` starts a small
  HTTP server that answers the schema request, the count query and the pages of synthetic kinds
  from memory, runs one plan through `Potenda` in a fresh process with a test source adapter
  that returns its records in pages, and appends one JSON record: peak memory of the process,
  the time of each side's read, of `comparing`, `checking` and `saving`, the number of
  operations, and the read path of each kind.
- **Baseline**: run on the current engine at 100,000 nodes before the first change; the record
  is saved in this spec folder.
- **Rationale**: the Rust read needs an HTTP endpoint; the existing timing scripts patch the
  SDK's request method, which the Rust client does not call.

### R18 — The Rust code has the same gates as the Python code (FR-017)

- **Decision**: `invoke format` runs `cargo fmt`; `invoke lint` runs `cargo fmt --check` and
  `cargo clippy` with warnings as errors; `invoke tests.tests-rust` runs `cargo test`. CI gets a
  Rust job with a cache, and the jobs that install the extras get the toolchain. The toolchain
  version is pinned in `rust/rust-toolchain.toml`. Dependabot gets a `cargo` entry.
- **Files to register**: `.github/file-filters.yml`, `.dockerignore`, `build_inputs_hash`
  (`tasks/dev.py:149-163`), `SYNC_MODULES` (`adapter_files/libraries.py:60`),
  `tests/test_task_inventory.py`, `tests/test_workflow_contracts.py`.

### R19 — `plan.parquet` keeps its rows (FR-011)

- **Decision**: `_diff_to_rows` reads the new `Comparison` and writes the same rows.
- **Rationale**: no product code reads the file, but release notes and
  `dev/knowledge/incremental-and-cache.md:252` tell operators they can query it.

### R20 — NetBox and Nautobot are not read in Rust by this plan (US6)

- **Decision**: no task. The evaluation advises against the `netbox` and `nautobot` crates, and
  shows that plain HTTP in the Python adapters removes most of the client time (3.7 s against
  33 s for 100,000 devices on a simulated server).

## What Rust is needed for, and what it is not

- US1 alone could meet its share of the targets without Rust: a Python dictionary comparison
  takes 0.2 s for 100,000 records. The product owner decided on a Rust core.
- US2 needs code that decodes pages on several threads without Python's lock, and SC-005 needs
  the tables' memory (214 MB for 1,000,000 records on one side against 750 MB as dictionaries).
- After US1 alone, the SDK node objects of the Infrahub side are still built (828 MB for 100,000
  nodes). SC-001, SC-002, SC-005 and SC-009 are met only after US2.

## Open points

- What the ten maintained adapters import from diffsync beyond the two base classes. The
  adapters repository was not read. The copy at
  `tests/fixtures/maintained_adapters/netbox/` is the only one in this repository.
- Whether the order of entries in the problem report depends on the store's iteration order.
  R1 keeps insertion order, so the question does not arise unless the order changes.
- Whether any tool outside the repository reads `plan.parquet`.
- How long CI takes with the Rust build. Only the prototype's build time is measured.
