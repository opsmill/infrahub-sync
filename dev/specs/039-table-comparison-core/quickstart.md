# Acceptance guide: plan a sync of a large inventory with less worker memory and less client time

Run from the repository root. No scenario below writes to a live system: the unit tests are
offline, and the benchmark plans against a server it starts itself on the local machine.

## Prerequisites

```bash
# The Rust toolchain, at the version in rust/rust-toolchain.toml (rustup installs it on first use).
cargo --version
uv sync --extra dev --extra prefect --extra service
```

`uv sync` builds the Rust core from the checkout.

## Delivery 1: the table comparison

| Scenario | Command | Expected |
| --- | --- | --- |
| Every recorded plan is unchanged (US1, FR-002, SC-003) | `uv run pytest -q tests/plan/test_reference_plans.py` | Every scenario gives the recorded manifest with its checksum, operations, report and snapshot digests. |
| Store and record instances (FR-001, FR-004) | `uv run pytest -q tests/records` | Add, duplicate, get, order, update in place, remove, count; a returned record is a copy. |
| Comparison rules (US1, FR-003) | `uv run pytest -q tests/records -k comparison` | Create, update, no element for a destination-only record, `SKIP_UNMATCHED_SRC`, a list attribute confirmed in Python, an identity mismatch. |
| Problems of a source read (US3, FR-005, FR-006) | `uv run pytest -q tests/test_load_record.py tests/plan/test_problem_pass.py` | The same problem types and source record IDs as before. |
| A saved plan still verifies and applies (US3, FR-011, SC-006) | `uv run pytest -q tests/plan -k "verify or apply"` | Pass, including the plans under `tests/data/valid_plan_bytes/`. |
| The warm path (FR-014) | `uv run pytest -q tests/cache` | Pass. |
| An unchanged adapter during the transition (FR-019) | `uv run pytest -q tests/adapter_files tests/runtime_schema -k "netbox or sample"` | The fixture adapters, which still inherit diffsync classes, load and plan. |
| Start check (US4, FR-018) | `uv run pytest -q tests/service -k core_start_check` | With the module made unavailable, the worker and the Sync API stop with exit code 1 and a message that names the platform. |
| The CLI without the Rust core (FR-024) | `uv run pytest -q tests -k cli_without_core` | `--help`, `configs --help` and `runs --help` succeed in an environment where the module cannot be imported. |
| Rust gates (FR-017) | `uv run invoke tests.tests-rust` | `cargo test` passes for both crates. |
| Memory and time at 100,000 nodes (US5, FR-016) | `uv run invoke bench.plan-memory --nodes 100000 --changed 1` | One record appended to `.bench/plan-memory.jsonl`; compare with the baseline in `measurements/`. |
| Image (US4, FR-015) | `uv run invoke dev.build` then `uv run invoke dev.smoke` | The image builds on the local platform and the smoke suite passes. Run the smoke suite only on a stack this checkout started. |

## Delivery 2: the Infrahub read

| Scenario | Command | Expected |
| --- | --- | --- |
| The client crate (FR-008, FR-009, FR-022) | `cargo test --manifest-path rust/Cargo.toml -p infrahub-client` | Settings, headers, paging, concurrency, retries and every error pass; no error text holds the token. |
| The crate stands alone (FR-022) | `cargo tree --manifest-path rust/Cargo.toml -p infrahub-client` | No crate of this repository in the tree. |
| Table read equals SDK read (US2, FR-007, FR-010) | `uv run pytest -q tests/adapters -k table_read` | For the same answers, the table read and the SDK read store the same records; an identity ambiguity is recorded; a kind that is not eligible reads through the SDK. |
| Failure types (FR-009) | `uv run pytest -q tests/service -k "failure and infrahub_read"` | 401, 403, certificate, timeout, unreachable and other give the failure types of the data model. |
| Read path log line (FR-023) | `uv run pytest -q tests/adapters -k read_path_log` | One line for each kind and side, with `path` and `reason`. |
| Targets (SC-001, SC-002, SC-009) | `uv run invoke bench.plan-memory --nodes 100000 --changed 1` | Peak memory at most a quarter of the baseline; read and comparison at most a fifth; every kind on the `table` path. |
| One million nodes (SC-005) | `uv run invoke bench.plan-memory --nodes 1000000 --changed 1 --memory-limit-mb 4096` | The plan completes within the limit. |
| NetBox tiers S and M (SC-003) | the benchmark runner of [the runner guide](../../guides/netbox-benchmark-runner.md), tiers S and M | The operations digest and the counts of problems, left-out records and kept records equal the baseline. This run needs a local NetBox and rebuilds a local Infrahub; run it only on a machine set up for the benchmark. |

## Removal of diffsync

| Scenario | Command | Expected |
| --- | --- | --- |
| An adapter that imports diffsync is refused (FR-020) | `uv run pytest -q tests/adapter_files tests/service -k diffsync_refused` | Refused at install and at run, with the adapter, its version and the action to take. |
| No diffsync left (SC-008) | `uv run pytest -q tests/test_no_diffsync.py` | No file of `infrahub_sync/`, `tests/` or `examples/` imports diffsync, and the module is not installed. |

## Checkpoint

```bash
uv run invoke format
uv run invoke lint
uv run ruff check .
uv run ty check .
uv run invoke tests.tests-rust
uv run invoke tests.tests-unit
uv run infrahub-sync --help
uv run infrahub-sync configs --help
uv run infrahub-sync runs --help
```
