# Tasks: grouped, parallel writes of the V3 apply

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md),
[contracts/](contracts/), [quickstart.md](quickstart.md), [critique](critiques/critique-2026-12-14.md).

**Tests**: the constitution (principle V) requires tests with each change, so each story starts with its
failing tests. While working, run only the tests of the files touched
(`uv run --no-sync pytest <files>`); the full unit tier runs at the checkpoints of the final phase.

**Format**: `- [ ] T### [P?] [US?] Description with file path`. `[P]`: a different file and no dependency on an
unfinished task.

## Phase 1: Setup

- [ ] T001 Run `uv sync --extra dev --extra prefect --extra service` in the worktree and confirm that
  `uv.lock` pins `infrahub-sdk` 1.24.0 and that `infrahub_sdk.graphql.renderers` exports
  `render_input_block`, `render_query_block` and `render_variables_to_string` (research R4); record a
  different version in research.md R4 before continuing

## Phase 2: Foundational (blocks every story)

- [ ] T002 Write the opt-in live checks of research R1 in
  `tests/integration/test_infrahub_grouped_write_integration.py` (marker `integration`), sending raw
  GraphQL through `client.execute_graphql`:
    - `<Kind>Update` with a cardinality-many list shrinks 3 → 1 → 0 peers, read back from Infrahub;
    - `<Kind>Update` with an id that matches no node: assert and record `extensions.code` and
      `extensions.http_status`, and that no node was created;
    - one request of three aliased `<Kind>Create` mutations whose second one breaks a uniqueness
      constraint: assert which nodes exist afterwards, and that the refused one wrote nothing
- [ ] T003 Run T002 against the development Infrahub 1.11.9 and against 1.12.5 (`VERSION=1.12.5`), after
  checking which checkout started a running stack; record the three answers in research.md R1 with the
  date and versions, and state which branch of R1 applies (gate for the update part of T009, and for T013
  and T014)
- [ ] T004 [P] Add `failed_operations` (tuple of `FailedOperation`: `operation_id`, `wrote` `False` or
  `None`, `message`, `action`, `kind`, `identity`), `unconfirmed_operations` (tuple of str, plan order) and
  `last_sent_position` (int or None) to `ApplyRecord` in `infrahub_sync/plan/models.py`; derive
  `failed_operation`, `failed_operation_wrote` and `may_have_partially_written` as data-model.md states;
  add the three keys to `as_summary_keys()`, always present; tests in `tests/plan/test_apply_record.py`
- [ ] T005 [P] Add the protocol `GroupedWriteDestination` and the types `WriteGroupLimits`, `PreparedWrite`,
  `GroupOutcome`, `Refusal` and `ExistingNode` to `infrahub_sync/plan/write_surface.py` as
  contracts/grouped-write-surface.md defines them (`WriteGroupLimits`: `batch_size` and `concurrency`,
  each "At least 1"); presence test in `tests/plan/test_write_surface.py`
- [ ] T006 [P] Add `CreateKeyAmbiguousError` (naming the kind, the key and the count of nodes) and
  `CreateKeyUnfilterableError` (naming the kind and the component), both `PlanArtifactError` with
  `wrote = False`, to `infrahub_sync/plan/errors.py`, so they are in `OPERATIONAL_APPLY_FAILURES`; test in
  `tests/plan/test_errors.py`

**Checkpoint**: research R1 answered; record and protocol in place.

## Phase 3: User story 1, a first sync applies in groups (P1)

**Goal**: creates and updates go out as aliased `<Kind>Create` and `<Kind>Update` mutations in groups, in
the plan's order. **Independent test**: the tests of T007 and T008, then the `cold` benchmark (T041).

- [ ] T007 [P] [US1] Write failing adapter tests in `tests/adapters/test_infrahub_grouped_writes.py`:
    - the rendered request of one create and one update is pinned (aliases `m0`, `m1`, `<Kind>Create`,
      `<Kind>Update`, `data.id` for the update, selection `ok object { id }`);
    - an update renders no `null` for an unmapped optional one-peer relationship (FR-008);
    - an answer without errors confirms each write with its id; source, owner and protection are those the
      upsert sent (FR-010);
    - an ADR 0074 update sends its `RelationshipRemove` and `RelationshipAdd` after its confirmed `Update`;
    - operations on a kind with file objects, with a pool edge, or with 10 or more peers to resolve are
      marked `alone`; an update that reads its current peers only because an owner is set is not
- [ ] T008 [P] [US1] Write failing engine tests in `tests/plan/test_grouped_apply.py` with a destination
  double:
    - a group closes at `batch_size`, at a change of tier, before an `alone` operation, and before an
      operation whose peer the open group or a group in flight writes (self-reference: a location and its
      parent of the same kind; a reference to a generic peer kind);
    - a recorded delete is recorded as skipped and does not close a group;
    - at most `concurrency` groups are in flight;
    - groups answered in reverse order still give `committed` calls in stored order, never ahead of a commit,
      and `kind_finished` as today;
    - `ownership.before_operation()` and `should_stop()` run once per group, on the dispatching thread;
    - limits 1 and 1 give one operation per group and one group in flight
- [ ] T009 [US1] Split `apply_planned_operation` in `infrahub_sync/adapters/infrahub.py` into
  `prepare_planned_write` (every existing check, peer resolution, the current-node read of ADR 0074, the
  render from `_planned_write_node` and `_generate_input_data(exclude_hfid=True)`, the mutation name
  `<Kind>Create` or `<Kind>Update`, the `alone` flag) and keep `apply_planned_operation` as a prepare and a
  send of a group of one; no `node.save(allow_upsert=True)` remains (FR-007). The create part can start
  after T001; the update part waits for T003. Before moving operations of a kind with file object support
  off `save`, read the SDK's `save` path and record in research.md R5 whether it uploads anything for a
  planned payload
- [ ] T010 [US1] Implement `send_planned_group` in `infrahub_sync/adapters/infrahub.py`: one request with the
  public renderers of `infrahub_sdk.graphql.renderers` and `_generate_mutation_query`, sent with
  `client.execute_graphql(..., tracker="mutation-planned-group")`; read each alias's `object.id`; send the
  deltas of each confirmed `Update` with `_write_relationship_delta`; touch no resolver, store or lock
- [ ] T011 [US1] Implement `write_group_limits` in `infrahub_sync/adapters/infrahub.py` from
  `write_batch_size` and `write_concurrency`, with the constants `DEFAULT_WRITE_BATCH_SIZE = 1` and
  `DEFAULT_WRITE_CONCURRENCY = 1` until the product owner answers (T046)
- [ ] T012 [US1] Implement `apply_in_groups` in `infrahub_sync/potenda/grouped_apply.py` (research R6, R8):
  group formation and barriers, a `ThreadPoolExecutor(max_workers=concurrency)` for `send_planned_group`
  only, `peers.remember` and the progress calls on the dispatching thread, `committed` for the contiguous
  applied prefix, the completed `ApplyRecord` and the record invariant of `apply_plan`
- [ ] T013 [US1] In `infrahub_sync/potenda/__init__.py`, make `Potenda.apply_plan` call `apply_in_groups`
  whenever the destination is a `GroupedWriteDestination`, at every limit (FR-023); keep the current loop for
  other destinations; when T003 found that `Update` merges a peer list, make every update with a
  cardinality-many relationship use the ADR 0074 read and delta in `prepare_planned_write` (FR-009)
- [ ] T014 [US1] Map a `NODE_NOT_FOUND` answer to an `Update` alias to `StaleDestinationIdError` in
  `infrahub_sync/adapters/infrahub.py` (`_refuse_stale_destination_id`), with the answer T003 recorded; when
  no answer proves nothing was written, record the operation with `wrote = None`
- [ ] T015 [US1] Change `tests/integration/test_infrahub_replace_set_shrink_integration.py` and
  `tests/integration/test_infrahub_keyed_write_integration.py` to the `Create` and `Update` path, and add a
  grouped case (20 and 5) to `tests/integration/test_saved_plan_apply_integration.py`
- [ ] T016 [US1] Log one structured line at the end of a grouped apply in
  `infrahub_sync/potenda/grouped_apply.py` with the run id, groups sent, `batch_size`, `concurrency`, and the
  counts of applied, failed and unconfirmed operations, never a value (FR-024a); test with `caplog`

**Checkpoint**: a grouped apply of a plan without failure writes the same nodes as before.

## Phase 4: User story 2, a failure in a group names each operation (P1)

**Goal**: a partly failed group stops the apply with a record of each operation. **Independent test**:
T017 and T018.

- [ ] T017 [P] [US2] Write failing engine tests in `tests/plan/test_grouped_apply.py`:
    - one refused alias of 20: 1 failed, 19 unconfirmed, no new group;
    - a transport error on the second of three groups in flight: the first and third groups' confirmed
      operations applied, the second's unconfirmed;
    - a later group fails while an earlier one succeeds: `committed` stops at the first position not
      applied;
    - a lost write lock and `should_stop()` true between groups: in-flight groups awaited and recorded;
    - an interrupt (`KeyboardInterrupt`) and a defect (`TypeError`) with groups in flight: in-flight
      operations unconfirmed, `last_sent_position` set, the original exception re-raised with
      `apply_record` (FR-011a);
    - a refusal before any request keeps `wrote = False`
- [ ] T018 [P] [US2] Write failing adapter tests in `tests/adapters/test_infrahub_grouped_writes.py` for the
  answer parsing of contracts/grouped-write-surface.md: errors with `path[0]` aliases, an error that names
  no alias, a timeout, a stale-id alias, and messages that never contain the request's variables
- [ ] T019 [US2] Implement the stop rules in `infrahub_sync/potenda/grouped_apply.py`: no new group after a
  failure, wait for in-flight groups on an operational failure, `executor.shutdown(wait=False,
  cancel_futures=True)` on an interrupt or defect, `stopped(first not applied)`, and raise
  `OperationApplyFailedError` with the record, or the original exception with `apply_record` attached
- [ ] T020 [US2] Implement the parsing of a group's errors in `send_planned_group` of
  `infrahub_sync/adapters/infrahub.py` into `GroupOutcome` (`refused`, `unconfirmed`), catching only
  `infrahub_sdk.exceptions.Error` and the `httpx` transport errors; a defect propagates
- [ ] T021 [US2] In `infrahub_sync/potenda/__init__.py` (`_failure_reach_and_remedy` and the message), list the
  refused operations (first five, then a count) and say that a create refused because its node exists
  needs a new plan (FR-011)
- [ ] T022 [US2] Store `failed_operations`, `unconfirmed_operations` and `last_sent_position` in the failure
  record in `infrahub_sync/service/failure_cause.py` and `infrahub_sync/service/flow.py`, and settle a run
  with an unconfirmed operation as `interrupted`/`ambiguous`; tests in `tests/service/`
- [ ] T023 [P] [US2] Print the refused and unconfirmed counts in `infrahub_sync/cli.py` (contracts/apply-record.md,
  "CLI") and add the three optional fields with defaults to `infrahub_sync/client/models.py`; tests in
  `tests/cli/` and `tests/client/`, including a run recorded before this change

**Checkpoint**: every failure leaves a record that names each operation.

## Phase 5: User story 3, a resume creates no node twice (P1)

**Goal**: a resume checks its creates; the uncertain window covers every operation sent. **Independent
test**: T024, T025, then T030 and T043.

- [ ] T024 [P] [US3] Write failing tests in `tests/service/test_resume_run.py` (or a new
  `tests/service/test_resume_view.py`) for `uncertain_window` and `uncertain_positions`: the end at
  `last_sent_position`, the end at the failing operation for a record without it, 500 commits plus
  `group_span` after a successful save, and `_last_save_succeeded` with applied operations after the failing
  one
- [ ] T025 [P] [US3] Write failing tests in `tests/plan/test_grouped_apply.py` and
  `tests/adapters/test_infrahub_grouped_writes.py`: with `resume=True`, no node → `Create`; one node →
  `Update` with its id and the original operation id and action in the record; several →
  `CreateKeyAmbiguousError` before any write; a kind without a human-friendly ID whose covered constraint
  is (device, name) matches only the node of the resolved device; a key that cannot be filtered →
  `CreateKeyUnfilterableError`; `resume=True` with `start_after=None` still checks; a first apply sends no
  existence read
- [ ] T026 [US3] Implement `existing_create_ids` in `infrahub_sync/adapters/infrahub.py` on the key the create
  coverage check proves (research R10): human-friendly ID, or the covered uniqueness constraint with
  relationship components on `<relationship>__ids`; one read per kind of the group
- [ ] T027 [US3] Add the keyword `resume: bool = False` to `Potenda.apply_plan` in
  `infrahub_sync/potenda/__init__.py`, set it from the resume stage in `infrahub_sync/service/flow.py`, and
  call `existing_create_ids` for each group when it is true in `infrahub_sync/potenda/grouped_apply.py`;
  prepare a found create with `existing_id`
- [ ] T028 [US3] Add the optional key `group_span` (`batch_size × concurrency`, read as 1 when absent) to the
  progress document in `infrahub_sync/service/apply_progress.py` and `ApplyProgress` in
  `infrahub_sync/product_store/models.py`; set `last_sent_position` through the engine's record
- [ ] T029 [US3] Change `uncertain_window`, `uncertain_positions` and `_last_save_succeeded` in
  `infrahub_sync/service/resume_view.py` as data-model.md, "Uncertain window", states
- [ ] T030 [US3] Add a live case to `tests/integration/test_infrahub_grouped_write_integration.py`: an apply
  at 20 and 5 stopped after some groups, then resumed; assert no duplicate node and equal counts

**Checkpoint**: resume is safe at every setting.

## Phase 6: User story 4, the operator controls the load (P2)

**Goal**: settings validated and passed through; one write at a time on request. **Independent test**:
T031 and T035.

- [ ] T031 [P] [US4] Write failing tests in `tests/configuration/test_infrahub_write_settings.py` for every row
  of contracts/infrahub-write-settings.md: `write_batch_size` and `write_concurrency` refused when "below 1,
  not an integer, a boolean"; `rate_limit_max_retries` refused when "below 0, not an integer";
  `rate_limit_backoff_base` "not above 0"; `rate_limit_backoff_max` "not above 0, or below the base";
  `rate_limit_retry_enabled` "not a boolean"; each with its finding code
- [ ] T032 [US4] Add the six settings to `allowed_settings` in `infrahub_sync/adapters/infrahub.adapter.json`
  and their checks to `infrahub_sync/configuration/capabilities.py`
- [ ] T033 [US4] Pass the four `rate_limit_*` settings to the SDK `Config` in `infrahub_sdk_config` of
  `infrahub_sync/adapters/infrahub.py`, with `rate_limit_max_retries` 30 when absent, and never set
  `retry_on_failure` (FR-021); tests in `tests/adapters/`
- [ ] T034 [US4] Add a unit test with a request-counting fake client that, at limits 1 and 1, sends one
  mutation per request and the next request only after the answer (SC-005), in
  `tests/plan/test_grouped_apply.py`

## Phase 7: User story 5, a sync with few changes is not slower (P2)

**Goal**: the `changed` apply is measured and explained. **Independent test**: T040.

- [ ] T035 [US5] Profile one `changed` apply of tier M on `d014c3420` with py-spy, with the method of
  `measurements/v3-apply-profile.md`, and write `dev/specs/040-v3-grouped-writes/measurements/changed-apply-profile-before.md`
  with where its time goes

## Phase 8: User story 6, the benchmark runs from the repository (P3)

**Goal**: `uv run invoke bench.run` measures a V3 sync without a wrapper. **Independent test**: T036.

- [ ] T036 [P] [US6] Write failing tests in `tests/test_benchmark_runner.py`: for the line `v3`, the runner
  calls `dev.install_demo_adapter` after `start_sync` and before `register_config`; the options
  `--write-batch-size` and `--write-concurrency` set the destination settings of the registered package and
  are stored in the result record
- [ ] T037 [US6] Implement both in `run_cell` of `tasks/bench.py` and the record in
  `development/bench/records.py`

## Phase 9: Measurements, documents and checks

- [ ] T038 Write the new decision record in `dev/adr/` with the next free number at the time of writing
  ("A planned write is a Create or an Update, sent in groups"): the product owner's decision of 2026-12-14,
  the answers of T003, the resume check, the private SDK call `_generate_mutation_query`; mark
  `dev/adr/0012-the-convergent-upsert-is-the-replace-set-write.md` superseded and add amendments to
  `dev/adr/0027-an-interrupted-apply-resumes-from-its-saved-position.md` and
  `dev/adr/0074-a-large-relationship-update-is-written-as-a-delta.md`; add it to `dev/adr/README.md`
- [ ] T039 Update `dev/knowledge/planned-write-and-apply.md` (one operation, the grouped loop, the record, the
  window, the resume check, the existing-create refusal) and `dev/knowledge/apply-guard.md` (one check per
  group)
- [ ] T040 After T013 to T037, profile one `changed` apply with 20 and 5 and write
  `dev/specs/040-v3-grouped-writes/measurements/changed-apply-profile-after.md`; run `bench.run --line v3
  --tier M --scenario changed --repetitions 3 --write-batch-size 20 --write-concurrency 5` (SC-002, SC-003)
- [ ] T041 Run `bench.run --line v3 --tier M --scenario cold --repetitions 3 --write-batch-size 20
  --write-concurrency 5` and the `warm` scenario, with `docker stats` samples and the count of HTTP 429
  answers during the `cold` apply; write the records and a report to
  `dev/specs/040-v3-grouped-writes/measurements/` (SC-001, SC-003, SC-004, SC-006)
- [ ] T042 Run one `cold` repetition with `--write-batch-size 1 --write-concurrency 1` and count the mutation
  requests (SC-005); add it to the report of T041
- [ ] T043 Stop the worker in the middle of a grouped `cold` apply, run `verify` and `runs resume`, and add
  the outcome to the report (SC-007)
- [ ] T044 Document the settings, a section "Load on the Infrahub server" with the figures of T041 and of
  #485, how to return to one write at a time, and that a create of a node that already exists now stops the
  apply, in `docs/docs/adapters/infrahub.mdx`; run `uv run invoke docs.generate`
- [ ] T045 Add a news fragment with `uv run --extra dev towncrier create -c "..." +v3-grouped-writes.changed.md`
  under `changelog/`
- [ ] T046 Apply the product owner's answer on the default (spec, "Decisions left open"): 20 and
  `max_concurrent_execution`, or 1 and 1, in the two constants of T011, contracts/infrahub-write-settings.md
  and `docs/docs/adapters/infrahub.mdx`; without an answer, keep 1 and 1
- [ ] T047 Run `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`, `uv run ty check .`, the
  CLI checks (`uv run infrahub-sync --help`, `configs --help`, `runs --help`) and the full unit tier
  `uv run invoke tests.tests-unit` once

## Dependencies

- T001 → T002 → T003. T003 gates the update part of T009, T013 and T014 (the update path and the stale-id
  mapping).
- T004, T005, T006 run in parallel after T001 and block every story.
- US1 (T007–T016) before US2 (T017–T023): the failure handling extends the grouped loop.
- US3 (T024–T030) after US2: it reads `last_sent_position` and the failure record.
- US4 (T031–T034) after T011; independent of US2 and US3.
- US5's T035 needs only the development stack and can run first; T040 needs US1 to US4.
- US6 (T036–T037) is independent and should land before T040 to T043.
- T038 and T039 after T003 and US3; T044 after T041; T046 when the product owner answers; T047 last.

## Parallel examples

- After T001: T004, T005, T006, T035 and T036 together.
- US1: T007 and T008 together, then T009 to T011 (one file, in order), then T012.
- US2: T017 and T018 together; T023 beside T022.
- US3: T024 and T025 together.

## Implementation strategy

1. MVP: Phases 1 to 5 (T001 to T030). Grouped writes with a safe failure record and a safe resume are the
   smallest change that can ship: a grouped apply without US2 and US3 would leave partly written groups
   unnamed and a resume that fails on its own creates.
2. Then US4 (settings), US6 (runner), and the measurements of Phase 9.
3. The default stays 1 and 1 until the product owner answers (T046).
