# Implementation plan: grouped, parallel writes of the V3 apply

**Branch** `039-v3-grouped-writes`, cut from `origin/feature/v3-develop` at `d014c3420`.
[Specification](spec.md) · [Research](research.md) · [Data model](data-model.md) ·
[Contracts](contracts/) · [Acceptance guide](quickstart.md) · [Baseline](measurements/baseline-tier-m.json) ·
[Profile](measurements/v3-apply-profile.md)

## Summary

The V3 apply sends each create and update of a saved plan as one upsert, one request after the other, and
waits about 24 ms for each answer (profile). The plan replaces that loop, for a destination that offers the
capability, with groups of up to `write_batch_size` operations, each group one GraphQL request of aliased
`<Kind>Create` and `<Kind>Update` mutations, with up to `write_concurrency` groups in flight. The product
owner's decision of 2026-12-14 removes the upsert from the apply, so the plan also replaces what the upsert
gave the resume: a resume checks each create against Infrahub before it sends it.

The work, in order:

0. **A baseline at the base commit** (R12). The `cold` and `changed` scenarios, three repetitions each, at
   `d014c3420`, before any code change.
1. **Live checks first** (R1). Integration tests on the development Infrahub decide the update path
   and the failure parsing: `<Kind>Update` and a peer list, `<Kind>Update` with a stale id, a request whose
   second mutation fails (with the `data` of the others), and 5 groups of creates sent at the same time.
   They run on 1.11.9 and 1.12.5 before the update path is written.
2. **Create and Update in the one-at-a-time path** (R2, R3). `apply_planned_operation` sends
   `<Kind>Create` or `<Kind>Update` instead of the upsert, with the same rendered input and checks. The live
   shrink test and the keyed-write test move to `Update`.
3. **Prepared writes and groups in the adapter** (R4, R5). The adapter splits `apply_planned_operation` into
   a preparation (checks, peer resolution, render) and a send of a group (one aliased raw request, its
   answer with `data` and `errors`, its own resend of a shed HTTP 429, the ADR 0074 deltas).
4. **The grouped loop in the engine** (R6, R7, R8). A new module `infrahub_sync/potenda/grouped_apply.py`
   forms groups, checks the write lock and the progress before each group, keeps up to
   `write_concurrency` groups in flight and within the distance limit, reports `committed` in stored order,
   sets the stop signal and waits for the running groups on a failure or an interrupt, and builds the apply
   record. Every grouped destination goes through it, at every setting (critique E1).
5. **Apply record, failure record and uncertain window** (R9). New record fields, the service's failure
   record, the CLI text and the client model; the uncertain window ends at the last operation sent.
6. **Resume existence check** (R10). In a resume, each group of creates is preceded by a read of their keys
   and of the `source` of the found nodes' key values; a found node is updated only when it holds the run's
   source.
7. **Settings** (R11). `write_batch_size`, `write_concurrency` and the four `rate_limit_*` settings.
8. **Benchmark runner** (R12) installs the NetBox adapter; the tier M measurements of the success criteria,
   and a profile of the `changed` apply before and after (critique P4).
9. **Documents** (R13): a new ADR that supersedes ADR 0012 and amends ADR 0027 and ADR 0074, the knowledge
   files, the adapter documentation and a news fragment.

## Technical context

- Python 3.11 to 3.13; Infrahub SDK 1.24.0 (`uv.lock`), its synchronous client, its public renderers
  `infrahub_sdk.graphql.renderers` (`render_input_block`, `render_query_block`,
  `render_variables_to_string`), and its private calls `_generate_input_data`, `_generate_mutation_query`,
  `_post`, `_graphql_url` and `_request_headers` (R4); `concurrent.futures.ThreadPoolExecutor` and
  `threading.Event` from the standard library.
- Code:
    - `infrahub_sync/adapters/infrahub.py`: `apply_planned_operation`, `_planned_write_node`,
      `_write_relationship_delta`, `infrahub_sdk_config`, `_page_read_config`, `read_planned_nodes`;
    - `infrahub_sync/adapters/infrahub.adapter.json` and `infrahub_sync/configuration/capabilities.py`:
      the settings;
    - `infrahub_sync/plan/write_surface.py`: the optional capability;
    - `infrahub_sync/potenda/__init__.py` (`apply_plan`) and a new `infrahub_sync/potenda/grouped_apply.py`;
    - `infrahub_sync/plan/models.py` (`ApplyRecord`), `infrahub_sync/service/failure_cause.py`,
      `infrahub_sync/service/flow.py`, `infrahub_sync/service/resume_view.py`,
      `infrahub_sync/service/apply_progress.py`, `infrahub_sync/cli.py`, `infrahub_sync/client/models.py`;
    - `tasks/bench.py`.
- Tests: `tests/adapters/` (render, answer parsing, settings), `tests/potenda/` (grouping, order, failure,
  progress), `tests/service/` (failure record, uncertain window), `tests/integration/` (the live checks),
  `tests/tasks/` or the existing bench tests (runner install step).
- No new dependency. No plan format change, no Sync API route change, no database migration: the progress
  document is JSON and gains one optional key (data-model.md).
- Scale: tier M `cold` 10,213 creates, about 511 requests at 20 per request; tier L about 88,000 operations
  (ADR 0027), about 4,400 requests.

## Constitution check

| Principle | Before design | After design |
| --- | --- | --- |
| I, read-only by default | The apply writes the reviewed plan, under its checksum. | Unchanged: the same operations, the same checksum, the same approvals. Whether grouped writes are on by default is left to the product owner (spec, "Decisions left open"), because principle I asks new mutating behavior to ship behind a flag. Until the product owner answers, the defaults are 1 and 1 (`DEFAULT_WRITE_BATCH_SIZE`, `DEFAULT_WRITE_CONCURRENCY`) and the benchmark sets 20 and 5 explicitly (critique X1). The move from the upsert to `Create` and `Update` is the product owner's decision of 2026-12-14 and applies at every setting, with no setting that returns to the upsert (independent review X1). This plan reads it as outside "new mutating behavior" in the sense of principle I, because it writes the same operations of the same reviewed plan and adds no new kind of write. It changes how a write fails: a repeated create fails where the upsert converged, which the resume's existence check covers (R10). Grouping, which changes the load on Infrahub, stays behind its settings with a default of 1 and 1. This reading needs the product owner's confirmation, asked in the pull request description; the new ADR (T039) records the reading and the answer. What follows if the product owner does not confirm it is not decided. |
| II, idempotency and safety | The resume repeats writes because each is an upsert. | `Create` is not repeatable, so a resume checks each create first, and updates a found node only when it holds the run's source (R10). A partly failed group is named in the record, operation by operation (R9). Only an HTTP 429 with Infrahub's shed marker is sent again (R8). After an interrupt, a defect or a lost lock, no worker thread sends a new request, and the apply waits for the running groups before the write lock is released (R8). A create of an existing node in a first apply now fails and stops the apply: it is surfaced, not converged. |
| III, adapter symmetry | Only Infrahub writes a saved plan in groups. | The capability is optional; Peering Manager and every destination without it keep `apply_planned_operation` (R7). The grouping and order rules live in the engine, not in the adapter. |
| IV, type safety | — | New protocol, dataclasses and settings typed; no `ty` override; no broad `except Exception` (the worker thread catches `infrahub_sdk.exceptions.Error` and `httpx` errors, and a defect propagates). |
| V, tests | — | Each step starts with failing tests; the live checks of R1 are opt-in integration tests; the full unit tier runs at the checkpoints. |
| VI, secrets | — | Failure messages carry Infrahub's error message per alias, never the variables of the request (which hold values). |
| VII, simplicity | — | One new engine module and one optional protocol with two real callers (the grouped Infrahub path and the one-at-a-time fallback). The aliased request reuses the SDK's public renderers. The SDK's private `_generate_input_data` is already called today; `_generate_mutation_query`, `_post`, `_graphql_url` and `_request_headers` are added, and a test pins their names (R4). |

Re-checked after the design: no violation needs the complexity table.

## Project structure

### Documentation (this feature)

```text
dev/specs/039-v3-grouped-writes/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── grouped-write-surface.md
│   ├── apply-record.md
│   └── infrahub-write-settings.md
├── measurements/
│   ├── v3-apply-profile.md        # figures of the abandoned Rust comparison prototype
│   ├── baseline-tier-m.json       # extract of that prototype's netbox-tiers.json
│   └── baseline-d014c3420.json    # to be measured by T001 at the base commit
├── checklists/requirements.md
└── tasks.md
```

### Source code

```text
infrahub_sync/
├── plan/write_surface.py          # GroupedWriteDestination (optional capability)
├── plan/models.py                 # ApplyRecord: failed_operations, unconfirmed_operations, last_sent_position
├── potenda/__init__.py            # apply_plan chooses the grouped loop when the destination offers it
├── potenda/grouped_apply.py       # new: groups, barriers, in-flight window, ordered commits
├── adapters/infrahub.py           # prepare_planned_write, send_planned_group, existing_create_ids, settings
├── adapters/infrahub.adapter.json # allowed settings
├── configuration/capabilities.py  # setting validation
├── service/apply_progress.py      # progress document: group_span
├── service/resume_view.py         # uncertain window to the last operation sent
├── service/failure_cause.py, service/flow.py, cli.py, client/models.py   # new record fields
tasks/bench.py                     # install the NetBox adapter after the stack starts
tests/integration/test_infrahub_grouped_write_integration.py   # new live checks (R1)
```

## How the measurement is repeated

The success criteria are measured with the benchmark runner, three repetitions per scenario, on the machine
of the baseline (macOS on Apple Silicon, Docker with 9 CPUs), Infrahub 1.11.9 as `tasks/bench.py` pins it.
Until the runner change of R12 lands, the runner needs a wrapper that installs the NetBox adapter; after
it, `uv run invoke bench.run --line v3 --tier M --scenario cold --repetitions 3` and the same with
`--scenario changed` give the records. The CPU of SC-006 is sampled with `docker stats --no-stream` every
2 seconds during the apply window, as in the profile's method. [quickstart.md](quickstart.md) lists the
steps. The results go to `measurements/` of this spec, next to the baseline.

## Critique

The critique of 2026-12-14 ([critiques/critique-2026-12-14.md](critiques/critique-2026-12-14.md)) gave
PROCEED WITH UPDATES. Applied: the grouped loop for every grouped destination (E1), the interrupt rule (E2),
the defaults 1 and 1 until the product owner answers (X1), operations with 10 or more peers sent alone (E3),
the log line (E6), the profile of the `changed` apply (P4), the reason of SC-001's target (P3), the message
of a refused existing create (P1), the owner of a resumed create (P2), the known limit of serial reads (E4)
and the tests of out-of-order completion (E5, in the tasks).

An independent review of the same day
([critiques/critique-independent-20261214.md](critiques/critique-independent-20261214.md)) also gave PROCEED
WITH UPDATES. Its findings are applied, and its "Actions taken" section lists where. The main changes:

- a stop signal that each worker thread reads before every request, and a wait for the running groups
  before the write lock is released (E3);
- the adapter's own resend of a shed HTTP 429, with a bound (E3, E6);
- the reading of principle I in row I above (X1);
- a resume that updates a found node only when it holds the run's source (P1);
- the `data` of a partly refused group read from a raw request (P2);
- the distance limit (E4), the resume key and its preparation (E1, E2), and a baseline at `d014c3420` (P5).

## Complexity tracking

None.
