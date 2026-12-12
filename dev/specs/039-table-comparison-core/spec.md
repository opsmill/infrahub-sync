# Plan a sync of a large inventory with less worker memory and less client time

**Feature branch** `claude/wonderful-feynman-6b2c55`
**Created** 2026-12-12
**Status** Draft
**Based on** commit `d014c34` (`perf(infrahub): faster large-group apply and changed-node reads (#484)`).
**Input** "A Rust core for Infrahub Sync that reads Infrahub and compares both sides as tables,
replacing diffsync. Source adapters stay in Python. The Infrahub read uses a new Rust client
written by OpsMill. NetBox and Nautobot may later be read in Rust through third-party crates,
subject to an evaluation in progress. Plans, checksums, verify, apply and resume keep their
current behaviour."

## Summary

A team plans a sync of 100,000 nodes or more into Infrahub. During the plan, the sync worker
holds every node of the Infrahub side as an Infrahub SDK node object, and every record of both
sides as a diffsync model. It then compares the two sides with diffsync.

Measured on 2026-12-12, on synthetic data and with no server
([measurements/README.md](measurements/README.md)), for 100,000 nodes on one side:

- the SDK node objects hold 828 MB and take 7.3 s to build;
- the diffsync models hold 206 MB more, for each side;
- the comparison takes 3.4 s;
- the same records hold 18.5 MB as an Arrow table, and compare in 0.07 to 0.2 s.

No plan of 1,000,000 nodes was run. From the figures above, the node objects of one side and
the models of both sides of such a plan would need about 12.7 GB (1,000,000 × (8.48 + 2 × 2.11)
KB); this is an extrapolation.

What is needed: the worker keeps each side of a plan as one table for each kind, reads the
Infrahub side into that table without building one SDK node object for each node, and compares
the two tables in a Rust library that the worker loads (the "Rust core" in this spec). The plan
that the team reviews does not change: same operations, same problems, same checksum. Source
adapters stay in Python and keep `list_records` and `record_to_data`; they change only the two
base classes they inherit, because diffsync is removed. Apply, verify and resume are not
changed.

What this does not change: the time Infrahub and the source system take to answer. In the
repository's benchmark, a read of 11,120 nodes from a local Infrahub takes 6.3 s
([038 timing](../038-infrahub-incremental-read/timing/README.md)), most of it spent waiting for
Infrahub. This spec reduces the worker's own time and memory, not the server's time.

Decided (2026-12-12, product owner):

- diffsync is replaced for the comparison;
- if Infrahub is read in Rust, OpsMill writes the client; the third-party `infrahub` crate is not
  used;
- the third-party Rust libraries for NetBox and Nautobot are evaluated;
- the Rust client for Infrahub is written in this repository for now, and will move to a
  repository of its own;
- diffsync is removed as fast as possible;
- US1 ships first and alone, then US2.

Not decided by this spec (see "Decisions left open"):

- whether the NetBox and Nautobot reads move to the Rust core. The evaluation of the `netbox`
  and `nautobot` crates advises against using them
  ([evaluation](evaluations/netbox-nautobot-crates/README.md)); the product owner has not read
  it yet;
- when the Rust client for Infrahub moves to its own repository, and whether the Python SDK
  uses it afterwards.

## User scenarios and testing

### US1 — A plan compares both sides as tables and proposes the same changes (P1)

A team plans a sync of a large inventory. The worker compares the source records and the
destination records of each kind as two tables. The team reviews a plan with the same
operations and the same problems as before this spec.

**Why this priority**: the comparison and the diffsync models are on the path of every plan, for
every adapter. This story removes them without any change to how Infrahub is read.

**Independent test**: before the comparison changes, record the plan that the current engine
saves for each input of the existing plan tests. Then run the same inputs through the table
comparison and compare each plan with its recorded plan.

**Acceptance scenarios**:

1. **Given** a source and a destination with the same records, **when** the team plans, **then**
   the plan holds no operation.
2. **Given** a record in the source that the destination does not hold, **when** the team plans,
   **then** the plan holds one `create` for it, unless `SKIP_UNMATCHED_SRC` is set.
3. **Given** a record whose attribute or peer differs between the two sides, **when** the team
   plans, **then** the plan holds one `update` with the same old and new values as today.
4. **Given** a record that only the destination holds, **when** the team plans, **then** the plan
   records it as today and no `sync` or `apply` deletes it.
5. **Given** any input of the existing plan tests, **when** the team plans it, **then** the plan
   has the same checksum as the plan recorded from the current engine.

### US2 — The Infrahub side is read into a table, without one object for each node (P1)

A team plans a sync into an Infrahub that holds 100,000 nodes of the mapped kinds. The worker
reads each kind from Infrahub into the kind's table. It builds no SDK node object for a node
it only compares.

**Why this priority**: the SDK node objects are the largest share of the worker's memory and
client time in the measurements (828 MB and 7.3 s for 100,000 nodes).

**Independent test**: with a simulated Infrahub that answers at once, plan 100,000 nodes and
record the peak memory and the client time of the read; compare the table of each kind with the
records the current read produces for the same responses.

**Acceptance scenarios**:

1. **Given** a kind with mapped attributes and peers, **when** the worker reads it, **then** the
   table holds, for each node, the same identity, node id, attribute values and peer identities
   as the current read produces.
2. **Given** `pagination_size` and `max_concurrent_execution` in the Infrahub settings, **when**
   the worker reads a kind, **then** it requests pages of that size and at most that many at a
   time.
3. **Given** an Infrahub that refuses the token, does not answer in time or returns a GraphQL
   error, **when** the worker reads, **then** the run fails with the same failure cause as today,
   and no token appears in a log or in the failure record.
4. **Given** two nodes of a kind with the same mapped identity, **when** the worker reads the
   kind, **then** the plan reports the destination identity ambiguity as today.
5. **Given** a built-in kind, **when** the worker reads it, **then** the plan still shows who
   last changed each value it updates.

### US3 — An adapter changes only its base classes, and a saved plan keeps working (P1)

An adapter author maintains a Python adapter. A team saved a plan before the upgrade. After the
upgrade, the author changes the two base classes that the adapter inherits and nothing else,
an Adapter Manager installs that version, and a plan with it runs. The saved plan can be
verified, applied and resumed.

**Why this priority**: the ten maintained adapters and every custom adapter are Python projects
written against the current contract, and diffsync is removed. A plan saved for review must stay
usable.

**Independent test**: change the base classes of each maintained adapter and of
`examples/custom_adapter`, and nothing else, and run their unit tests against the new engine;
verify and apply a plan recorded from the current engine.

**Acceptance scenarios**:

1. **Given** an adapter that implements `list_records` and `record_to_data` and inherits the
   base classes that the Sync package provides, **when** a team plans with it, **then** the plan
   is the same as the plan recorded from the current engine.
2. **Given** a source record with a value of the wrong type, a failing transform, a duplicate
   identity or a missing required peer, **when** a team plans, **then** the plan lists the same
   problem, for the same record, as today.
3. **Given** a plan saved by the current engine, **when** a team runs `verify`, `apply` or
   `runs resume` after the upgrade, **then** each command behaves as before the upgrade.
4. **Given** a configuration package that sets `diffsync_flags`, **when** it is registered and
   planned, **then** each flag name accepted today is accepted and has the same effect.
5. **Given** an installed adapter version that still imports diffsync, **when** a team plans
   with it after diffsync is removed, **then** the run is refused before any read, with a message
   that names the adapter version and says which version to install.

### US4 — An operator installs or upgrades Sync without a compiler (P2)

An operator pulls the published image, or a user installs the CLI from published packages.
Neither needs a Rust compiler. A developer who works from a checkout of this repository does.

**Why this priority**: the Rust core adds a compiled part to a Python package. Without a
prebuilt form, every installation would have to build it.

**Independent test**: install on each supported platform and Python version from the published
packages, on a machine with no Rust compiler, and run a plan.

**Acceptance scenarios**:

1. **Given** the published image for linux/amd64 or linux/arm64, **when** the worker starts,
   **then** it loads the Rust core and can plan.
2. **Given** a machine with no Rust compiler, **when** a user installs the CLI from published
   packages, **then** the installation succeeds and every CLI command works.
3. **Given** a platform for which no prebuilt Rust core exists, **when** the worker starts,
   **then** it stops with a message that names the platform and the missing part. It does not
   start and fail later, during a plan.

### US5 — A maintainer measures the memory and client time of a plan (P2)

A maintainer runs one command that plans a data set of a chosen size against a simulated server
and records the peak memory and the client time of each part of the plan.

**Why this priority**: the targets of this spec are figures. Without a repeatable measurement,
nobody can check them or notice a later regression.

**Independent test**: run the command at 100,000 nodes on each side and read the recorded
figures.

**Acceptance scenarios**:

1. **Given** a size and a share of changed nodes, **when** the maintainer runs the benchmark,
   **then** it records the peak memory, the time of the read on each side, of the comparison and
   of saving the plan, and the number of operations.
2. **Given** the current engine before this change, **when** the maintainer runs the same
   benchmark, **then** the figures are recorded in this spec folder as the baseline.

### US6 — NetBox and Nautobot are read by the Rust core (P3, not decided)

A team plans from a NetBox or a Nautobot that holds several hundred thousand records. The Rust
core reads the source records, without `pynetbox` or `pynautobot`.

**Why this priority**: this story is not part of the first delivery; see "Decisions left open".
The [evaluation](evaluations/netbox-nautobot-crates/README.md) of 2026-12-12 found:

- Against a simulated server, `pynetbox` takes 33 s of client time to read 100,000 devices
  and `pynautobot` 48 s. Plain HTTP with JSON decoding takes 3.7 s in Python and 2.5 to 3 s in
  Rust. So most of the gain is available in the Python adapters, without Rust.
- The evaluation advises against the `netbox` and `nautobot` crates. Their typed read fails a
  whole page when one record does not match the one server version each crate is compiled for
  (NetBox 4.7.4, Nautobot 3.2.8). Their generic read adds little over a plain HTTP client.
- No measurement against a real NetBox or Nautobot exists.

**Independent test**: not defined. If the product owner keeps this story, the test reads a
NetBox benchmark tier ([benchmark tiers](../../guides/netbox-benchmark-tiers.md)) through the
Rust core and through the Python adapter and compares the two record tables.

### Edge cases

- A kind with no record on one side, or on both sides.
- A record whose attribute is absent on one side and null on the other.
- An attribute that holds a list, a number, a boolean, a date and time, an IP address or
  prefix, or a JSON value.
- A relationship of cardinality many is compared as today, as an ordered list of peer
  identities. The Infrahub read sorts the list; a source adapter decides the order of its own.
- A reference to a record of the same kind, and records that refer to each other in a cycle.
- A comparison element with child elements: plan derivation refuses it today
  (`_refuse_child_elements` in `infrahub_sync/plan/derive.py`); no generated model declares
  children.
- A group with 11,000 members or more: the plan's read receives the members inside the group's
  page, as today. The delta write of
  [ADR 0074](../../adr/0074-a-large-relationship-update-is-written-as-a-delta.md) belongs to
  the apply and is not changed.
- A kind that the table read cannot serve, for example a generic kind or a kind whose identity
  includes a peer that is not loaded: the kind reads through the SDK as today (FR-007).
- A kind read warm (spec 038): the table is rebuilt from the previous run's snapshot, then the
  changed records are applied.
- The worker is stopped during a read: no partial table is saved as a snapshot.

## Requirements

| ID | Required behavior |
| --- | --- |
| FR-001 | For each mapped kind, a plan compares the source records and the destination records as two tables, keyed by the record's unique identity. The comparison no longer calls diffsync (`diff_from` in `Potenda.diff`). |
| FR-002 | For the same source records, destination records and configuration, the plan has the same operations in the same order, the same problems and the same checksum as the plan of the current engine. Before the comparison changes, the plan of the current engine is recorded for every input of the existing plan tests; the tests compare with these recorded plans, so they do not need diffsync. For the NetBox benchmark tiers S and M, the benchmark records the operations digest and the counts of problems, left-out records and kept records of the current engine: the checksum itself cannot be compared between two benchmark runs, because each run rebuilds Infrahub and the checksum covers the destination node ids. |
| FR-003 | `diffsync_flags` keeps its key name. Every flag name accepted today (`CONTINUE_ON_FAILURE`, `SKIP_UNMATCHED_SRC`, `SKIP_UNMATCHED_DST`, `LOG_UNCHANGED_RECORDS`) is accepted and has the same effect on the plan; any other name is refused as today. `SKIP_UNMATCHED_DST` stays always in effect (`resolve_effective_diffsync_flags`). The Sync package defines the four names itself and no longer reads them from diffsync. |
| FR-004 | The Sync package provides the two base classes that an adapter inherits, in place of `diffsync.Adapter` and `diffsync.DiffSyncModel`. An adapter that implements the current contract (`list_records`, `record_to_data`, and the optional methods of `DiffSyncMixin` in [adapter anatomy](../../knowledge/adapter-anatomy.md)) changes only the base classes it inherits. The base class collects the data that `record_to_data` returns into the kind's table; the adapter does not build the table itself. |
| FR-005 | Filters and transforms run on source records as today. A record that cannot be admitted is recorded in `load_report` with the same problem type and the same source record ID as today: a failing transform, a value of the wrong type, a duplicate identity, and a required peer that is excluded, not loaded or not found. |
| FR-006 | References between records resolve as today, including a reference to a record of the same kind and records that refer to each other in a cycle (`peer_not_found_in_source` with `in_cycle`). |
| FR-007 | A full read of an Infrahub kind fills the kind's table without building one SDK node object for each node. It sends Infrahub the same query as today (`_read_model_nodes`: the mapped fields only), and resolves each peer to the peer's unique identity as today. A kind that this read cannot serve reads through the SDK as today: a kind read with metadata (a built-in kind), a generic kind, and a kind for which a peer's identity cannot be resolved from the loaded tables or from one read of the missing peers. |
| FR-008 | The Infrahub read honours the settings the SDK receives today. From the configuration package: address, token, branch, `verify_ssl`, `pagination_size` and `max_concurrent_execution` (`infrahub_sdk_config`). Fixed: a timeout of 60 s for each request. From the `INFRAHUB_*` variables of the worker: proxy, CA file, retry and rate-limit settings. A variable that the read cannot honour is refused when the run starts, with a message that names it. |
| FR-009 | A failed Infrahub read gives the same failure type as today (`infrahub_sync/service/failure_cause.py`): `token_rejected` for HTTP 401, `permission_missing` for HTTP 403 or a GraphQL permission denial, `tls_certificate_rejected`, `system_timeout`, `system_unreachable`, and `internal_error` for any other GraphQL error, a 404, an exhausted rate limit or an answer that is not JSON. No token, password or header value appears in a log, an error message or a failure record ([secret redaction](../../guidelines/secret-redaction.md)). |
| FR-010 | The destination read still records a destination identity ambiguity, still records the built-in nodes, and the plan still reads who last changed each updated value after the comparison (`read_last_changes`). |
| FR-011 | The snapshot of each kind and side and the saved plan keep their file formats. A plan saved by the current engine can be verified, applied and resumed after the upgrade. |
| FR-012 | `apply`, `verify` and `runs resume` are not changed by this spec. The apply stage replays the saved plan without loading either side, and the write of each operation still goes through `apply_planned_operation`. |
| FR-013 | The plan step still reports its parts (`comparing`, `checking`, `saving`) to the plan step observer, and each side's read still reports its progress (`SideReadObserver`). |
| FR-014 | The engine's warm path (spec 038) works on tables: a kind read warm is rebuilt from the previous run's snapshot, and the changed records, renamed records and removed records are applied to the table with the same results as today. |
| FR-015 | The published image for linux/amd64 and linux/arm64 holds the Rust core. The Rust core is published as prebuilt packages for Python 3.11 and later on Linux (x86-64 and arm64) and macOS (x86-64 and arm64). No installation from published packages needs a Rust compiler. A developer who works from a checkout of this repository needs the Rust toolchain. |
| FR-016 | A benchmark, run with one command and outside CI, plans a data set of a chosen size against a simulated server. It records the peak memory of the worker process, the time of each side's read, of the comparison and of saving the plan, and the number of operations. Its results for the current engine are recorded in this spec folder before the engine changes. |
| FR-017 | The Rust code has a format check, a lint check and unit tests, and `uv run invoke lint` and CI run them. |
| FR-018 | A worker that cannot load the Rust core stops at start with a message that names the platform and the missing part. The service does not fall back to the current comparison without saying so. |
| FR-019 | diffsync is removed from the dependencies of the Sync package and from its provided libraries (`infrahub_sync/provided_libraries.json`) in the release that ships US1, if each of the ten maintained adapters has a version that does not import it by then; otherwise in the first release in which they do. No test and no development tool of the Sync package needs diffsync after that release. |
| FR-020 | After diffsync is removed, a run whose adapter version imports diffsync is refused before any read. The message names the adapter and its version and says to install a version that inherits the base classes of the Sync package. An install of such a version is refused with the same explanation. |
| FR-021 | The documentation for adapter authors ([adapter anatomy](../../knowledge/adapter-anatomy.md), [adding an adapter](../../guides/adding-an-adapter.md), `docs/docs/adapters/authoring-adapters.mdx`) and `examples/custom_adapter` show the new base classes, and the release notes state the change of imports that an adapter needs. |
| FR-022 | The Rust client for Infrahub is a package of its own inside this repository: it does not depend on the rest of the Sync package, so it can move to a repository of its own without a change to its code. |
| FR-023 | The run's log states, in one structured line for each Infrahub kind and side, whether the kind was read into its table directly or through the SDK, and why it was read through the SDK. |
| FR-024 | The CLI works without the Rust core. An installation of the CLI from published packages does not install it, and no CLI command loads it. |

## Decisions made

On 2026-12-12 the product owner decided:

- **diffsync is replaced.** The comparison moves to tables in a Rust core.
- **The Rust client for Infrahub is written by OpsMill.** The `infrahub` crate published by a
  third party is not used.
- **The NetBox and Nautobot crates are evaluated.** The evaluation covers the `netbox`,
  `netbox-openapi`, `nautobot` and `nautobot-openapi` crates. Its report is
  [evaluations/netbox-nautobot-crates/README.md](evaluations/netbox-nautobot-crates/README.md).
- **The Rust client for Infrahub is written in this repository for now.** It will move to a
  repository of its own (FR-022). No date is set.
- **diffsync is removed as fast as possible** (FR-019, FR-020).
- **Order of delivery.** US1 first, then US2. US1 ships alone.

The product owner left the next item to the author of this spec ("whatever is best"):

- **One engine.** The service runs the table comparison only, with no setting to go back to
  diffsync. The plans of the current engine are recorded before the change and are the
  reference for FR-002. A second engine kept for comparison would keep diffsync installed,
  which the decision above excludes.

The items below are defaults chosen while drafting. The product owner has not confirmed them.

- **Source adapters stay in Python.** The ten maintained adapters and custom adapters keep
  `list_records` and `record_to_data`.
- **The apply path keeps the Python SDK.** Writes are not moved to the Rust core.
- **The configuration key keeps the name `diffsync_flags`** after diffsync is removed, so that
  registered configuration packages stay valid.
- **A kind that the table read cannot serve reads through the SDK** (FR-007). The SDK read is
  not removed.
- **A developer who works from a checkout needs the Rust toolchain** (FR-015). The Rust core is
  built from the checkout, so a change to the Rust code and to the Python code that uses it is
  one pull request.

## Decisions left open

- **NetBox and Nautobot in the Rust core (US6).** Not decided. The evaluation advises against
  the third-party crates and shows that plain HTTP in the Python adapters removes most of the
  client time. Three choices are open: read with plain HTTP in the Python adapters (a change in
  `opsmill/infrahub-sync-adapters`, outside this spec), read in the Rust core with a plain HTTP
  client, or change nothing.
- **When the Rust client for Infrahub moves to its own repository.** Not decided. The product
  owner said the Python SDK would use the same library; no owner or date is known.
- **Which release removes diffsync.** It depends on when each of the ten maintained adapters
  publishes a version that does not import it (FR-019). That date is not known.

## Key entities

- **Record table.** The records of one kind on one side of a plan: for each record, its unique
  identity, the ID of the record in its system (`local_id`), its attribute values and the
  identities of its peers.
- **Comparison result.** For each kind, the records to create, the records to update with their
  old and new values, and the records that only the destination holds. Plan derivation reads it
  in place of the diffsync result.
- **Rust core.** The Rust library that the sync worker loads. It holds the comparison and the
  Infrahub read.
- **Snapshot** and **saved plan.** Not changed
  ([plan artifact](../../knowledge/plan-artifact.md),
  [incremental sync and cache](../../knowledge/incremental-and-cache.md)).

## Success criteria

The figures below are targets set by this spec from the measurements of 2026-12-12. The
benchmark of FR-016 records the baseline that they are checked against.

- **SC-001** For a plan of 100,000 nodes on each side with 1 % changed, the peak memory of the
  worker is at most one quarter of the peak memory the benchmark records for the current engine.
- **SC-002** For the same plan against a simulated server, the read of the Infrahub side and
  the comparison together take at most one fifth of the time the benchmark records for the
  current engine (about 13 s in the measurements of 2026-12-12).
- **SC-003** Every input of the existing plan tests gives a plan with the same checksum as the
  plan recorded from the current engine. The NetBox benchmark tiers S and M
  ([benchmark tiers](../../guides/netbox-benchmark-tiers.md)) give the same operations digest
  and the same counts of problems, left-out records and kept records as the current engine.
- **SC-004** The unit tests of the ten maintained adapters and of `examples/custom_adapter` pass
  after a change of their base classes and of nothing else.
- **SC-008** In the release that removes diffsync, no file of the Sync package, of its tests or
  of `examples/` imports diffsync, and diffsync is absent from the installed environment.
- **SC-005** A plan of 1,000,000 nodes on each side, with a test source adapter that returns its
  records in pages, completes on a worker limited to 4 GB of memory.
- **SC-006** A plan saved before the upgrade is verified and applied after the upgrade in 100 %
  of the tests that FR-011 adds.
- **SC-007** An installation from published packages succeeds on a machine with no Rust
  compiler, for each platform and Python version of FR-015.
- **SC-009** In the benchmark of FR-016, every kind of the data set is read into its table
  directly, and the log line of FR-023 says so.

## Assumptions

- The measurements used synthetic nodes with 8 attributes and one relationship, on one machine,
  with no server. Real kinds, relationships of cardinality many and source records were not
  measured ([measurements/README.md](measurements/README.md), "What this does not cover").
- The plan checksum covers the plan's manifest and the bytes of `operations.jsonl`, and each
  snapshot has a digest of its rows in order (`infrahub_sync/plan/checksum.py`). So the same
  checksum needs the same operations in the same order, and the same snapshot rows in the same
  order. The plan phase checks which of these the comparison and the tables must reproduce.
- `record_to_data` already returns the data of a record as a dictionary, and the base class
  builds the diffsync model (`load_record` in `infrahub_sync/__init__.py`). So the table can be
  filled with no change to an adapter beyond its base classes. Adapters that read the diffsync
  store directly, or raise or catch diffsync exceptions, are not known: the adapters repository
  was not read for this spec. The plan phase lists them.
- diffsync is named in 26 files of `infrahub_sync/`, among them the Infrahub adapter, the
  runtime models, the configuration models and plan derivation, and in 106 files of `tests/` and
  `examples/` (counted on 2026-12-12, without regard to letter case).
  [research.md](research.md) lists each use.
- The Infrahub adapter still lives in `infrahub_sync/adapters/infrahub.py`. If it moves to
  `opsmill/infrahub-sync-adapters` first
  ([ADR 0069](../../adr/0069-the-infrahub-and-generic-rest-adapters-leave-the-sync-package.md)),
  the read of US2 goes there.
- A source adapter's client library may hold every raw record in memory. This spec does not
  reduce that memory; SC-005 uses a test adapter for this reason.
- Adding Rust to the repository adds a toolchain to CI and to releases. The cost in build time
  is not measured.

## Out of scope

- Writing to Infrahub faster. `apply` sends one write for each operation, in order; this spec
  does not change it.
- Turning on reads of changed nodes only (spec 038, US5).
- Rewriting the Infrahub Python SDK, or making it use the Rust client.
- Rewriting a source adapter in Rust. US6 is recorded but not planned.
- A change to the plan's file format, to the Sync API or to the web interface.
- The reading of last changes for all members of a large group, which the
  [038 timing notes](../038-infrahub-incremental-read/timing/README.md) name as the next place
  to reduce.
