# Tasks: grouped, parallel writes of the V3 apply

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md),
[contracts/](contracts/), [quickstart.md](quickstart.md), [critique](critiques/critique-2026-12-14.md),
[independent review](critiques/critique-independent-20261214.md).

**Tests**: the constitution (principle V) requires tests with each change, so each story starts with its
failing tests. While working, run only the tests of the files touched
(`uv run --no-sync pytest <files>`); the full unit tier runs at the checkpoints of the final phase.

**Format**: `- [ ] T### [P?] [US?] Description with file path`. `[P]`: a different file and no dependency on an
unfinished task.

## Phase 0: Baseline at the base commit

- [X] T001 Before any code change, measure the NetBox tier M benchmark at `d014c3420` (research R12,
  independent review P5):
    - in a temporary worktree at `d014c3420` whose only change is the adapter install step of `tasks/bench.py`
      (`dev.install_demo_adapter` after `start_sync`, the step that T038 adds), after checking which checkout
      started a running stack;
    - run `bench.run --line v3 --tier M --scenario cold --repetitions 3` and the same with
      `--scenario changed`, without the write options;
    - write the records to `dev/specs/039-v3-grouped-writes/measurements/baseline-d014c3420.json`, with the
      diff of the install step beside them, and the medians of `apply_seconds` against
      `measurements/baseline-tier-m.json`
    - result, on 2026-12-14 (macOS, Docker, Infrahub 1.11.9): `apply_seconds` median 262.2 s for `cold`
      (265.1 s in `baseline-tier-m.json`) and 12.9 s for `changed` (12.8 s); the digests and counts of the
      earlier tier M runs; the diff is `measurements/baseline-d014c3420-install-step.diff`

## Phase 1: Setup

- [X] T002 Run `uv sync --extra dev --extra prefect --extra service` in the worktree and confirm:
    - `uv.lock` pins `infrahub-sdk` 1.24.0;
    - `infrahub_sdk.graphql.renderers` exports `render_input_block`, `render_query_block` and
      `render_variables_to_string`;
    - `InfrahubClientSync` has `_post`, `_graphql_url` and `_request_headers` with the signatures research R4
      uses, and the SDK's `Config` accepts a copy with `rate_limit_retry_enabled` and `retry_on_failure`
      false;
  record a different version or signature in research.md R4 before continuing

## Phase 2: Foundational (blocks every story)

- [X] T003 Write the opt-in live checks of research R1 in
  `tests/integration/test_infrahub_grouped_write_integration.py` (marker `integration`), sending raw
  GraphQL through the raw request of research R4:
    - `<Kind>Update` with a cardinality-many list shrinks 3 → 1 → 0 peers, read back from Infrahub;
    - `<Kind>Update` with an id that matches no node: assert and record `extensions.code` and
      `extensions.http_status`, and that no node was created;
    - one request of three aliased `<Kind>Create` mutations whose second one breaks a uniqueness
      constraint: assert which nodes exist afterwards, that the refused one wrote nothing, that the answer
      holds `data` with the ids of the first and third aliases beside `errors`, that the error's `path[0]` is
      `m1`, and that the mutations ran in the order of the request;
    - 5 groups of 20 creates of one kind sent at the same time, 10 times: count and record the transient
      database errors (independent review E5)
- [X] T004 Run T003 against the development Infrahub 1.11.9 and against 1.12.5 (`VERSION=1.12.5`), after
  checking which checkout started a running stack; record the answers in research.md R1 with the date and
  versions, and state which branch of R1 applies (gate for the update part of T010, and for T014 and T015)
- [X] T005 [P] Add `failed_operations` (tuple of `FailedOperation`: `operation_id`, `wrote` `False` or
  `None`, `message`, `action`, `kind`, `identity`), `unconfirmed_operations` (tuple of str, plan order) and
  `last_sent_position` (int or None) to `ApplyRecord` in `infrahub_sync/plan/models.py`; derive
  `failed_operation`, `failed_operation_wrote` and `may_have_partially_written` as data-model.md states;
  add the three keys to `as_summary_keys()`, always present; tests in `tests/plan/test_apply_record.py`
- [X] T006 [P] Add the protocol `GroupedWriteDestination` and the types `WriteGroupLimits`, `PreparedWrite`,
  `GroupOutcome`, `Refusal` and `ExistingNode` (with `not_imported`) to `infrahub_sync/plan/write_surface.py`
  as contracts/grouped-write-surface.md and data-model.md define them (`WriteGroupLimits`: `batch_size` and
  `concurrency`, each "At least 1"; `send_planned_group` takes the stop signal); presence test in
  `tests/plan/test_write_surface.py`
- [X] T007 [P] Add to `infrahub_sync/plan/errors.py`, each a `PlanArtifactError` with `wrote = False`, so they
  are in `OPERATIONAL_APPLY_FAILURES`:
    - `CreateKeyAmbiguousError`, naming the kind, the key and the count of nodes;
    - `CreateKeyUnfilterableError`, naming the kind and the component;
    - `CreateNodeExistsError`, naming the kind, the key and the node's id, and saying that the node exists in
      Infrahub, was not written by this import, and that a new plan records it as an update (spec D13);
  test in `tests/plan/test_errors.py`

**Checkpoint**: baseline measured; research R1 answered; record and protocol in place.

## Phase 3: User story 1, a first sync applies in groups (P1)

**Goal**: creates and updates go out as aliased `<Kind>Create` and `<Kind>Update` mutations in groups, in
the plan's order. **Independent test**: the tests of T008 and T009, then the `cold` benchmark (T042).

- [X] T008 [P] [US1] Write failing adapter tests in `tests/adapters/test_infrahub_grouped_writes.py`:
    - the rendered request of one create and one update is pinned (aliases `m0`, `m1`, `<Kind>Create`,
      `<Kind>Update`, `data.id` for the update, selection `ok object { id }`);
    - the names of the private SDK calls of research R4 are pinned;
    - an update renders no `null` for an unmapped optional one-peer relationship (FR-008);
    - an answer without errors confirms each write with its id; source, owner and protection are those the
      upsert sent (FR-010);
    - an ADR 0074 update sends its `RelationshipRemove` and `RelationshipAdd` after its confirmed `Update`,
      through the raw request;
    - operations on a kind with file objects, with a pool edge, or with 10 or more peers to resolve are
      marked `alone`; an update that reads its current peers only because an owner is set is not
- [X] T009 [P] [US1] Write failing engine tests in `tests/plan/test_grouped_apply.py` with a destination
  double:
    - a group closes at `batch_size`, at a change of tier, before an `alone` operation, and before an
      operation whose peer the open group or a group in flight writes (self-reference: a location and its
      parent of the same kind, the parent first in the stored order; a reference to a generic peer kind);
    - the child of the same pair first in the stored order: the apply stops with `PeerNotFoundError`, as
      before this change (spec US1, scenario 4);
    - a recorded delete is recorded as skipped and does not close a group;
    - at most `concurrency` groups are in flight;
    - the first group does not answer while later groups do: the engine sends nothing that would put more
      than `batch_size × concurrency` creates and updates between the first operation not yet answered and
      the last operation sent (FR-004);
    - groups answered in reverse order still give `committed` calls in stored order, never ahead of a commit,
      and `kind_finished` as today;
    - `ownership.before_operation()` and `should_stop()` run once per group, on the dispatching thread;
    - limits 1 and 1 give one operation per group and one group in flight
- [X] T010 [US1] Split `apply_planned_operation` in `infrahub_sync/adapters/infrahub.py` into
  `prepare_planned_write` (every existing check, peer resolution, the current-node read of ADR 0074, the
  render from `_planned_write_node` and `_generate_input_data(exclude_hfid=True)`, the mutation name
  `<Kind>Create` or `<Kind>Update`, the `alone` flag) and keep `apply_planned_operation` as a prepare and a
  send of a group of one; no `node.save(allow_upsert=True)` remains (FR-007). A create with `existing_id` is
  prepared as an update: owner on added edges only, current-peer read and delta (FR-015). The create part can
  start after T002; the update part waits for T004. Before moving operations of a kind with file object
  support off `save`, read the SDK's `save` path and record in research.md R5 whether it uploads anything for
  a planned payload
- [X] T011 [US1] Implement `send_planned_group` in `infrahub_sync/adapters/infrahub.py` (research R4, R5, R8):
    - one request rendered with the public renderers of `infrahub_sdk.graphql.renderers` and
      `_generate_mutation_query`, sent through the raw request of a second SDK client whose
      `rate_limit_retry_enabled` and `retry_on_failure` are false, with `tracker="mutation-planned-group"`;
    - read `data` and `errors`: each alias's `object.id` confirms its write, also beside errors;
    - send the deltas of each confirmed `Update` with `_write_relationship_delta`, through the same raw
      request;
    - read the stop signal before every request it sends;
    - touch no resolver, store or lock
- [X] T012 [US1] Implement `write_group_limits` in `infrahub_sync/adapters/infrahub.py` from
  `write_batch_size` and `write_concurrency`, with the constants `DEFAULT_WRITE_BATCH_SIZE = 1` and
  `DEFAULT_WRITE_CONCURRENCY = 1` until the product owner answers (T047)
- [X] T013 [US1] Implement `apply_in_groups` in `infrahub_sync/potenda/grouped_apply.py` (research R6, R8):
  group formation and barriers, the distance limit of FR-004, a `ThreadPoolExecutor(max_workers=concurrency)`
  for `send_planned_group` only, the stop signal (`threading.Event`), `peers.remember` and the progress
  calls on the dispatching thread, `committed` for the contiguous applied prefix, the completed
  `ApplyRecord` and the record invariant of `apply_plan`
- [X] T014 [US1] In `infrahub_sync/potenda/__init__.py`, make `Potenda.apply_plan` call `apply_in_groups`
  whenever the destination is a `GroupedWriteDestination`, at every limit (FR-023); keep the current loop for
  other destinations; when T004 found that `Update` merges a peer list, make every update with a
  cardinality-many relationship use the ADR 0074 read and delta in `prepare_planned_write` (FR-009)
- [X] T015 [US1] Map a `NODE_NOT_FOUND` answer to an `Update` alias to `StaleDestinationIdError` in
  `infrahub_sync/adapters/infrahub.py`, with the answer T004 recorded: match `NODE_NOT_FOUND` and HTTP status
  404 only in the error whose `path[0]` is the alias of an `Update`, never through the class of an exception
  or the other errors of the answer (`_refuse_stale_destination_id` reads every error today); when no answer
  proves nothing was written, record the operation with `wrote = None`. Test that an `Update` is sent only
  with the id the plan recorded or the resume found (research R1, `find_object` falls back to the default
  filter for an id that is not a UUID)
- [X] T016 [US1] Change `tests/integration/test_infrahub_replace_set_shrink_integration.py` and
  `tests/integration/test_infrahub_keyed_write_integration.py` to the `Create` and `Update` path, and add a
  grouped case (20 and 5) to `tests/integration/test_saved_plan_apply_integration.py`
- [X] T017 [US1] Log one structured line at the end of a grouped apply in
  `infrahub_sync/potenda/grouped_apply.py` with the run id, groups sent, `batch_size`, `concurrency`, and the
  counts of applied, failed and unconfirmed operations, never a value (FR-024a); test with `caplog`

**Checkpoint**: a grouped apply of a plan without failure writes the same nodes as before.

## Phase 4: User story 2, a failure in a group names each operation (P1)

**Goal**: a partly failed group stops the apply with a record of each operation. **Independent test**:
T018 and T019.

- [X] T018 [P] [US2] Write failing engine tests in `tests/plan/test_grouped_apply.py`:
    - one refused alias of 20, the answer's `data` holding the other 19 ids: 1 failed, 19 applied, no new
      group;
    - a transport error on the second of three groups in flight: the first and third groups' confirmed
      operations applied, the second's unconfirmed;
    - a later group fails while an earlier one succeeds: `committed` stops at the first position not
      applied;
    - a lost write lock between groups: the stop signal is set, in-flight groups awaited and recorded;
    - `should_stop()` true, and a refused alias in another group: the stop signal is not set, and the running
      groups finish their resends and delta pages before they are recorded;
    - an interrupt (`KeyboardInterrupt`) and a defect (`TypeError`) with groups in flight: queued groups
      cancelled, the stop signal set before the wait, the original exception re-raised with `apply_record`
      only after every running group returned, `last_sent_position` set (FR-011a);
    - an interrupt while a group waits before a resend after HTTP 429: the wait ends, the thread sends no
      resend, and the group's operations are refused with `wrote = False`;
    - an interrupt while an `Update` has delta pages left: no page is sent after the signal, and the
      operation is unconfirmed;
    - a refusal before any request keeps `wrote = False`
- [X] T019 [P] [US2] Write failing adapter tests in `tests/adapters/test_infrahub_grouped_writes.py` for the
  answer parsing of contracts/grouped-write-surface.md:
    - errors with `path[0]` aliases beside `data` with the ids of the other aliases;
    - an error that names no alias, an alias with `null` and no error, a body that is not JSON, a timeout;
    - a stale-id error on an `Update` alias, and a `NODE_NOT_FOUND` error on another alias of the same group
      that must not mark the `Update` stale (independent review E7);
    - an HTTP 429 with `X-Infrahub-Admission: shed` sent again after `Retry-After`, at most
      `rate_limit_max_retries` times, then refused with `wrote = False`; each wait at most
      `rate_limit_backoff_max`;
    - an HTTP 429 without the header: not sent again, every write unconfirmed;
    - the stop signal set during the wait before a resend: no resend, every write refused with `wrote = False`;
    - messages that never contain the request's variables
- [X] T020 [US2] Implement the stop rules in `infrahub_sync/potenda/grouped_apply.py` (research R8, FR-011a):
    - no new group after a failure, a lost lock or `should_stop()`;
    - on an operational failure or `should_stop()`, wait for the groups in flight without the stop signal;
    - on a lost lock, set the stop signal, then wait for the groups in flight;
    - on an interrupt or a defect, cancel the queued groups, set the stop signal, wait for the running groups
      (`executor.shutdown(wait=True)`), record their outcomes;
    - `stopped(first not applied)`, then raise `OperationApplyFailedError` with the record, or the original
      exception with `apply_record` attached
- [X] T021 [US2] Implement the parsing of a group's answer and the resend after a shed HTTP 429 in
  `send_planned_group` of `infrahub_sync/adapters/infrahub.py` into `GroupOutcome` (`confirmed`, `refused`,
  `unconfirmed`), catching only `infrahub_sdk.exceptions.Error`, the `httpx` transport errors and the JSON
  decoding error of a body that is not JSON; a defect propagates
- [X] T022 [US2] In `infrahub_sync/potenda/__init__.py` (`_failure_reach_and_remedy` and the message), list the
  refused operations (first five, then a count) and say, for a refused create, that if its node already
  exists in Infrahub, a new plan records it as an update (FR-011)
- [X] T023 [US2] Store `failed_operations`, `unconfirmed_operations` and `last_sent_position` in the failure
  record in `infrahub_sync/service/failure_cause.py` and `infrahub_sync/service/flow.py`, and settle a run
  with an unconfirmed operation as `interrupted`/`ambiguous`; tests in `tests/service/`
- [X] T024 [P] [US2] Print the refused and unconfirmed counts in `infrahub_sync/cli.py` (contracts/apply-record.md,
  "CLI") and add the three optional fields with defaults to `infrahub_sync/client/models.py`; tests in
  `tests/cli/` and `tests/client/`, including a run recorded before this change

**Checkpoint**: every failure leaves a record that names each operation.

## Phase 5: User story 3, a resume creates no node twice (P1)

**Goal**: a resume checks its creates; the uncertain window covers every operation sent. **Independent
test**: T025, T026, then T031 and T044.

- [X] T025 [P] [US3] Write failing tests in `tests/service/test_resume_run.py` (or a new
  `tests/service/test_resume_view.py`) for `uncertain_window` and `uncertain_positions`: the end at
  `last_sent_position`, the end at the failing operation for a record without it, 500 commits plus
  `group_span` after a successful save, `group_span` 1 at limits 1 and 1, and `_last_save_succeeded` with
  applied operations after the failing one
- [X] T026 [P] [US3] Write failing tests in `tests/plan/test_grouped_apply.py` and
  `tests/adapters/test_infrahub_grouped_writes.py` with `resume=True`:
    - no node → `Create`;
    - one node whose key values hold the run's source → `Update` with its id, the original operation id and
      action in the record, the owner only on the edges it adds, and the current-peer read and delta of
      ADR 0074 (independent review E2);
    - one node whose key values hold another source, or none → `CreateNodeExistsError` before any write,
      `wrote = False`, with the kind, the key and the node's id in the message (spec D13);
    - several nodes → `CreateKeyAmbiguousError` before any write;
    - a kind without a human-friendly ID whose covered constraint is (device, name) matches only the node of
      the resolved device;
    - a kind whose human-friendly ID holds a value the server allocates is keyed on the constraint its create
      covers (independent review E1);
    - a key that cannot be filtered, and a key with a component without a value → `CreateKeyUnfilterableError`,
      never `Create`;
    - `resume=True` with `start_after=None` still checks; a first apply sends no existence read
- [X] T027 [US3] Implement `existing_create_ids` in `infrahub_sync/adapters/infrahub.py` (research R10): the
  first key that the create coverage check finds complete, read with `_create_filters` and matched with
  `_node_create_key`, one read per kind of the group, with the properties of the key's values
  (`property=True`); compare their `source` with `lineage.source.id`; a key without a value is
  `unfilterable`, never "no node". Check whether `property=True` returns the source of a relationship edge,
  for a key with no attribute, and record the answer in research.md R10
- [X] T028 [US3] Pass `resume` from the resume stage to the engine, and test it:
    - add the keyword `resume: bool = False` to `Potenda.apply_plan` in `infrahub_sync/potenda/__init__.py`;
    - set it in the resume stage of `infrahub_sync/service/flow.py`, and pass it through `execute_run` and
      `_execute_apply_operation` in `infrahub_sync/execution.py` and the plan applier's `apply_plan` in
      `infrahub_sync/utils.py` (independent review E10);
    - call `existing_create_ids` for each group when it is true in `infrahub_sync/potenda/grouped_apply.py`,
      and prepare a found create with `existing_id`;
    - a test in `tests/service/` that the resume stage reaches `Potenda.apply_plan` with `resume=True`
- [X] T029 [US3] Add the optional key `group_span` (`batch_size × concurrency`, read as 1 when absent) to the
  progress document in `infrahub_sync/service/apply_progress.py` and `ApplyProgress` in
  `infrahub_sync/product_store/models.py`; set `last_sent_position` through the engine's record
- [X] T030 [US3] Change `uncertain_window`, `uncertain_positions` and `_last_save_succeeded` in
  `infrahub_sync/service/resume_view.py` as data-model.md, "Uncertain window", states
- [X] T031 [US3] Add a live case to `tests/integration/test_infrahub_grouped_write_integration.py`: an apply
  at 20 and 5 stopped after some groups, then resumed; assert that the run ends `applied`, that each resumed
  node holds the plan's values and peers, and that the node counts are equal (independent review E9)

**Checkpoint**: resume is safe at every setting.

## Phase 6: User story 4, the operator controls the load (P2)

**Goal**: settings validated and passed through; one write at a time on request. **Independent test**:
T032 and T035.

- [X] T032 [P] [US4] Write failing tests in `tests/configuration/test_infrahub_write_settings.py` for every row
  of contracts/infrahub-write-settings.md: `write_batch_size` and `write_concurrency` refused when "below 1,
  not an integer, a boolean"; `rate_limit_max_retries` refused when "below 0, not an integer";
  `rate_limit_backoff_base` "not above 0"; `rate_limit_backoff_max` "not above 0, or below the base";
  `rate_limit_retry_enabled` "not a boolean"; each with its finding code
- [X] T033 [US4] Add the six settings to `allowed_settings` in `infrahub_sync/adapters/infrahub.adapter.json`
  and their checks to `infrahub_sync/configuration/capabilities.py`
- [X] T034 [US4] Pass the four `rate_limit_*` settings to the SDK `Config` in `infrahub_sdk_config` of
  `infrahub_sync/adapters/infrahub.py`, with `rate_limit_max_retries` 30 when absent, and to the adapter's own
  resend of group requests; never set `retry_on_failure` (FR-021); tests in `tests/adapters/`
- [X] T035 [US4] Add a unit test with a request-counting fake client that, at limits 1 and 1, sends one
  mutation per request and the next request only after the answer (SC-005), in
  `tests/plan/test_grouped_apply.py`

## Phase 7: User story 5, a sync with few changes is not slower (P2)

**Goal**: the `changed` apply is measured and explained. **Independent test**: T041.

- [X] T036 [US5] Profile one `changed` apply of tier M on `d014c3420` with py-spy, with the method of
  `measurements/v3-apply-profile.md`, and write `dev/specs/039-v3-grouped-writes/measurements/changed-apply-profile-before.md`
  with where its time goes

## Phase 8: User story 6, the benchmark runs from the repository (P3)

**Goal**: `uv run invoke bench.run` measures a V3 sync without a wrapper. **Independent test**: T037.

- [X] T037 [P] [US6] Write failing tests in `tests/test_benchmark_runner.py`: for the line `v3`, the runner
  calls `dev.install_demo_adapter` after `start_sync` and before `register_config`; the options
  `--write-batch-size` and `--write-concurrency` set the destination settings of the registered sync configuration and
  are stored in the result record
- [X] T038 [US6] Implement both in `run_cell` of `tasks/bench.py` and the record in
  `development/bench/records.py`; the install step is the one T001 used at `d014c3420`

## Phase 9: Measurements, documents and checks

- [X] T039 Write the new decision record in `dev/adr/` with the next free number at the time of writing
  ("A planned write is a Create or an Update, sent in groups"):
    - the product owner's decision of 2026-12-14, and the reading of constitution principle I of plan.md's
      constitution check, row I, with the product owner's answer to the question asked in the pull request
      description (independent review X1);
    - the answers of T004, including the count of transient database errors (independent review E5);
    - the resume check and its lineage check (spec D13);
    - the private SDK calls of research R4;
    - the longest wait of a group after HTTP 429 and the wait of an interrupt (research R8);
  mark `dev/adr/0012-the-convergent-upsert-is-the-replace-set-write.md` superseded and add amendments to
  `dev/adr/0027-an-interrupted-apply-resumes-from-its-saved-position.md` and
  `dev/adr/0074-a-large-relationship-update-is-written-as-a-delta.md`; add it to `dev/adr/README.md`
- [X] T040 Update `dev/knowledge/planned-write-and-apply.md` (one operation, the grouped loop, the stop
  signal, the record, the window, the resume check and its lineage check, the existing-create refusal) and
  `dev/knowledge/apply-guard.md` (one check per group; the lock released after the running groups returned)
- [X] T041 After T014 to T038, profile one `changed` apply with 20 and 5 and write
  `dev/specs/039-v3-grouped-writes/measurements/changed-apply-profile-after.md`; run `bench.run --line v3
  --tier M --scenario changed --repetitions 3 --write-batch-size 20 --write-concurrency 5` (SC-002, SC-003)
- [X] T042 Run `bench.run --line v3 --tier M --scenario cold --repetitions 3 --write-batch-size 20
  --write-concurrency 5` and the `warm` scenario, with `docker stats` samples and the count of HTTP 429
  answers during the `cold` apply; write the records and a report to
  `dev/specs/039-v3-grouped-writes/measurements/`, naming the baseline it compares with (SC-001, SC-003,
  SC-004, SC-006)
- [X] T043 Run three `cold` and three `changed` repetitions with `--write-batch-size 1 --write-concurrency 1`,
  count the mutation requests of one `cold` repetition (SC-005), compare the median apply times with the
  baseline (SC-008), and add both to the report of T042
- [X] T044 Stop the worker in the middle of a grouped `cold` apply, run `verify` and `runs resume`, and add
  the outcome to the report (SC-007)
- [X] T045 Document in `docs/docs/integrations/infrahub.mdx`, then run `uv run invoke docs.generate`:
    - the settings;
    - a section "Load on the Infrahub server" with the figures of T042 and of #485;
    - how to return to one write at a time;
    - the longest wait of a group after HTTP 429, and that only Infrahub's shed answer is sent again;
    - that a create of a node that already exists now stops the apply, and that a resume refuses a found node
      that this import did not write
- [X] T046 Add a news fragment with `uv run --extra dev towncrier create -c "..." +v3-grouped-writes.changed.md`
  under `changelog/`
- [X] T047 Apply the product owner's answer on the default (spec, "Decisions left open"): 20 and
  `max_concurrent_execution`, or 1 and 1, in the two constants of T012, contracts/infrahub-write-settings.md
  and `docs/docs/integrations/infrahub.mdx`; without an answer, keep 1 and 1
- [X] T048 Run `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`, `uv run ty check .`, the
  CLI checks (`uv run infrahub-sync --help`, `configs --help`, `runs --help`) and the full unit tier
  `uv run invoke tests.tests-unit` once

## Phase 10: Follow-ups of 2026-12-15

The product owner asked for two follow-ups on 2026-12-15, after T048. Research R15 records the findings.

- [X] T049 Read the peers of the operations of a grouped apply once per kind, not once per peer (research
  R15): a request-counting test in `tests/plan/test_grouped_apply_peer_reads.py` first, then
  `PeerReadingDestination` in `infrahub_sync/plan/write_surface.py`, the window of
  `infrahub_sync/potenda/grouped_apply.py` and `InfrahubAdapter.read_planned_peers` with the wider
  `PeerResolver.prime` in `infrahub_sync/adapters/infrahub.py`; the peer-resolution tests of `tests/plan` and
  `tests/adapters` still pass
- [X] T050 Measure three `changed` repetitions of tier M at the defaults (20 and 5) after T049, against SC-002
  (12.93 s), with the T001 digest, and record them in `measurements/grouped-writes-report.md`
- [X] T051 Measure `cold` at `bb32e7eb9` and at `02c032ee4` one after the other on the same machine, three
  repetitions each, with `--write-batch-size 20 --write-concurrency 5`, from scratch worktrees; bisect and fix
  the cause if the gap is real, or record the figures that show it is not; report SC-001 against 90 s

## Dependencies

- T001 first, before any code change; it needs only the development stack and the benchmark dumps.
- T002 → T003 → T004. T004 gates the update part of T010, T014 and T015 (the update path and the stale-id
  mapping).
- T005, T006, T007 run in parallel after T002 and block every story.
- US1 (T008–T017) before US2 (T018–T024): the failure handling extends the grouped loop.
- US3 (T025–T031) after US2: it reads `last_sent_position` and the failure record.
- US4 (T032–T035) after T012; independent of US2 and US3.
- US5's T036 needs only the development stack and can run early, on `d014c3420`; T041 needs US1 to US4.
- US6 (T037–T038) is independent and should land before T041 to T044.
- T039 and T040 after T004 and US3; T045 after T042; T047 when the product owner answers; T048 last.

## Parallel examples

- After T002: T005, T006, T007, T036 and T037 together.
- US1: T008 and T009 together, then T010 to T012 (one file, in order), then T013.
- US2: T018 and T019 together; T024 beside T023.
- US3: T025 and T026 together.

## Implementation strategy

1. Baseline first (T001), then Phases 1 to 5 (T002 to T031). Grouped writes with a safe failure
   record and a safe resume are the smallest change that can ship: a grouped apply without US2 and US3 would
   leave partly written groups unnamed and a resume that fails on its own creates.
2. Then US4 (settings), US6 (runner), and the measurements of Phase 9.
3. The default stays 1 and 1 until the product owner answers (T047).
