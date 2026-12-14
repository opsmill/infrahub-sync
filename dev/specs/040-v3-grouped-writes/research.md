# Research: grouped, parallel writes of the V3 apply

Each section gives the decision, the reason and the other choices considered. "Not known" marks what the
sources do not say and what a live check of this spec settles.

## R1. Facts that a live Infrahub must settle before the update path is written

No development stack ran during the preparation of this spec, so three facts are not known:

1. Whether `<Kind>Update` replaces a cardinality-many peer list, and empties it with `[]`. ADR 0012 proved
   it of the upsert on Infrahub 1.10.6 (`tests/integration/test_infrahub_replace_set_shrink_integration.py`).
   ADR 0003, which ADR 0012 superseded, sent a targeted `<kind>Update` with the cardinality-many fields
   for the same purpose, which suggests that the team then expected `Update` to replace; no test proved it.
2. Infrahub's answer to `<Kind>Update` with an id that matches no node. The upsert answers
   `extensions.code` `NODE_NOT_FOUND` with `extensions.http_status` 404 (`_refuse_stale_destination_id`).
3. Whether Infrahub 1.11.9 keeps the mutations that succeed in a request where another mutation fails, and
   whether a refused mutation wrote nothing. #485 states the first for 1.12.5.

**What the server code shows** (read on 2026-12-14 in the Infrahub repository at `v1.12.5-55-g52a00dea28`,
`backend/infrahub/graphql/mutations/main.py`, and in infrahub-sdk 1.24.0, `infrahub_sdk/node/node.py`; not yet
proven by a live test):

- `<Kind>Update` and `<Kind>Upsert` with an `id` end in the same server code. `mutate_update` finds the node
  with `NodeManager.find_object`, which calls `get_one(id=…)` with the metadata options `LINKED_NODES` and
  `TRACKING_POOL`; `mutate_upsert` calls `get_one(id=…)` with the same options. Both then call
  `_call_mutate_update`, which reads the node a second time to compute its locks, and `mutate_update_object`.
  So an `Update` writes a cardinality-many peer list exactly as the upsert does, and fact 1 is expected to
  hold; the live test confirms it.
- A create through the upsert: the SDK sends `<Kind>Upsert` with `exclude_hfid=True`, so the payload holds
  no `hfid` key. For a kind with a human-friendly ID, or with neither a human-friendly ID nor a default
  filter, the server goes straight to `mutate_create`, the code of `<Kind>Create`. For a kind with a default
  filter and no human-friendly ID, the upsert first looks the node up by that filter, one more read than a
  `Create`. When the node exists, the create fails on the human-friendly ID constraint and the upsert reads
  the node and updates it.
- So the upsert costs no more server work than `Create` and `Update`, except one lookup for kinds with a
  default filter and no human-friendly ID. The time of the apply comes from one request for each operation,
  not from the kind of mutation.

**Decision**: a new opt-in test file `tests/integration/test_infrahub_grouped_write_integration.py` checks
the three facts, on the development Infrahub (1.11.9, the version `development/docker-compose.infrahub.yml`
and `tasks/bench.py` pin) and on 1.12.5 (`VERSION=1.12.5`). The existing shrink test and keyed-write test
are changed to send `Update`. These tests run before the update path is written (tasks, phase 2), and their
outcome is recorded in this file:

- if `Update` replaces the list: updates send the list as today (spec D4);
- if it merges: every update with a cardinality-many relationship reads the node's current peers and writes
  the delta of ADR 0074; the update then always goes through the read;
- if the stale-id answer differs: `_refuse_stale_destination_id` matches the new answer; if no answer proves
  that nothing was written, the operation is recorded as not proven;
- if a refused mutation of a group can have written: it is recorded with `wrote = None`, which is the
  default of this plan anyway (R8).

**Alternatives**: keep the upsert for updates only. Rejected: the product owner's decision covers both.

## R2. The mutation of each operation

**Decision**: a create renders `<Kind>Create`, an update `<Kind>Update`. Both take the input that
`_planned_write_node` and `node._generate_input_data(exclude_hfid=True)` produce today, from a node built as
new, so that no unmapped optional one-peer relationship renders as `null` (ADR 0012, spec D3). For an update,
the id is set on the node as today (`node.id = operation.destination_id`), which the SDK renders as
`data.id`. The selection of the answer is `ok` and `object { id }`.

In the one-at-a-time path, the adapter sends the same rendered mutation with `client.execute_graphql`, not
`node.save`, because `save` chooses the mutation from the node's state and would send an upsert or an
update of a node marked existing. The checks before the write (`UnkeyedCreateRefusedError`,
`UnaccountedIdentityComponentError`, `ReviewedPayloadFieldMissingError`, `NullRelationshipValueError`, the
emptied one-peer render check) stay, unchanged.

**Alternatives**:

- `node.save()` without `allow_upsert` for a create and `node.update()` for an update. Rejected: `update`
  renders a node marked existing, which sends `null` for unmapped optional one-peer relationships (ADR 0003,
  ADR 0012).
- A create keyed by human-friendly ID sent as `Upsert` only in a resume. Rejected: the existence check of R10
  keeps the product owner's rule in every path.

## R3. A create of a node that already exists

With `Create`, Infrahub refuses a create whose key exists. In a first apply this happens when the node was
created outside Sync after the plan, or by an earlier run that failed. **Decision**: the apply stops and
names the operation with Infrahub's message, `wrote = None` unless R1 shows a refused mutation writes
nothing; the operator makes a new plan, which records the node as an update. A resume does not hit this
case for nodes it wrote itself, because of R10. This changes the behavior described in
[planned-write-and-apply.md](../../knowledge/planned-write-and-apply.md) ("a create whose identity already
exists converges onto the existing object"), and the documentation says so (FR-022).

## R4. The aliased request

**Decision**: one request per group, built as #485's `_render_upsert_request` does:

- each operation gets the alias `m<index>`, its index in the group;
- each mutation is rendered with `render_input_block` and `render_query_block` of
  `infrahub_sdk.graphql.renderers`, from `_generate_input_data` and `_generate_mutation_query`;
- the variables of all mutations are declared once (the SDK names each with a unique identifier);
- the request is sent with `client.execute_graphql(..., branch_name=client.default_branch,
  tracker="mutation-planned-group")`.

`_generate_mutation_query` is a private SDK call, as `_generate_input_data` already is in
`apply_planned_operation`. ADR 0012 removed three private calls; this design brings back one of them. The new
ADR records it (R13). A test pins the rendered request for one create and one update, so an SDK change
that alters the render fails a unit test.

**Answer**: on success, `data["m<i>"]["object"]["id"]` is each node's id. When the answer holds errors,
SDK 1.24 raises `GraphQLError` with `errors` only (`graphql_error_from_response` in
`infrahub_sdk/exceptions/factory.py`); the response data are dropped. Each error's `path[0]` names its alias.

## R5. Operations sent alone, and the ADR 0074 delta

**Decision**:

- An operation on a kind whose schema supports file objects, or with an edge allocated from a resource pool
  (`clear_lineage_on_pool_edges` finds one), is a group of one.
- An operation with a relationship of 10 or more peers to resolve (`_LARGE_RELATIONSHIP_PEERS`, the
  threshold of ADR 0074) is a group of one, so that a large peer list cannot make a group of 20 exceed the
  SDK's 60 s timeout and leave all 20 unconfirmed (critique E3). If it is an update, its delta follows its
  `Update` in the same way as below.
- An update whose current peers are read only because an owner is set (fewer than 10 peers to resolve)
  stays in a group. Its current-node read happens in the preparation, on the dispatching thread.
- File objects: whether an operation of a saved plan can carry file content is not known. Its payload is a
  reviewed mapping of values, and #485 says that only `save` uploads a file. Before such an operation moves
  from `save` to the new mutation, a task reads the SDK's `save` path for a node with file object support and
  records whether it uploads anything for a planned payload; if it does, such operations keep a `save` of
  their own, with `Create` semantics for a create, and the update path is decided then. Its `RelationshipRemove` and
  `RelationshipAdd` mutations are sent by the worker thread of its group, after the group's answer confirmed
  its `Update`, one page per mutation as today. The operation counts as applied only when every delta
  mutation was answered without error. A failed delta mutation makes the operation failed with `wrote =
  None`.

**Alternative**: group the delta mutations too. Rejected for this spec: the `changed` scenario's figures do
not show the deltas as a cost; measured cost first.

## R6. Group formation and the order of writes

**Decision**: the engine walks the stored order and forms groups:

- a recorded delete is recorded as skipped and does not close a group;
- a group closes at `write_batch_size` operations, at a change of tier, before an operation sent alone, and
  before an operation that refers to a peer written by the open group or by a group in flight;
- at a change of tier, and before an operation whose peer is written by a group in flight, the engine waits
  until every group in flight is answered (a barrier);
- the peers of an operation are resolved when it joins a group, so the barrier must come first.

The peer check compares the reference's canonical identity (the key of `PeerResolver._key`) with the
identities of the operations in the open group and in flight. A reference to a generic kind (a peer kind
that is not a node kind of the plan) is compared on its identity alone, for every kind of the open group and
in flight, which can close a group too often but never too late. The stored order already places a peer of
another kind in an earlier tier, except in the three cases of
[planned-write-and-apply.md](../../knowledge/planned-write-and-apply.md#peer-resolution): self-references,
an optional edge dropped to break a cycle, and an explicit `order:`. Under `order:`, `tier_of` gives each
kind its own tier (`infrahub_sync/plan/derive.py`), so groups hold one kind.

**Alternatives**: a group of one kind, as #485 does. Rejected: the stored order sorts by tier, then by
operation id, a hash, so the kinds of one tier alternate and such groups would hold about one operation.

## R7. The engine boundary and other destinations

**Decision**: a new `runtime_checkable` protocol `GroupedWriteDestination` in
`infrahub_sync/plan/write_surface.py` (contracts/grouped-write-surface.md):

- `write_group_limits() -> WriteGroupLimits`: the batch size and the number of groups in flight;
- `prepare_planned_write(operation, peers, existing_id) -> PreparedWrite`: every check and the render, on
  the dispatching thread; raises the same refusals as today;
- `send_planned_group(writes) -> GroupOutcome`: one request and its deltas; safe to call from a worker
  thread; touches no resolver and no store;
- `existing_create_ids(operations, peers) -> Mapping[str, ExistingNode]`: the resume's existence read (R10).

`Potenda.apply_plan` uses `grouped_apply.apply_in_groups` whenever the destination is a
`GroupedWriteDestination`, at every limit: with limits 1 and 1 each group holds one operation and one group
is in flight, so the resume's existence check (R10) runs at every setting (critique E1). The current loop
runs unchanged only for a destination without the capability. `apply_planned_operation` of the Infrahub
adapter stays, for the protocol and for direct callers, as a prepare and a send of a group of one. Two real callers justify the protocol (constitution, principle VII): the grouped
Infrahub path, and Peering Manager (#479) and every destination without the capability.

## R8. Threads, the write lock and the progress

**Decision**:

- A `ThreadPoolExecutor(max_workers=write_concurrency)` runs `send_planned_group`. Everything else runs on the
  dispatching thread: group formation, peer resolution, the render, `ownership.before_operation()`,
  `progress.should_stop()`, `peers.remember`, the progress calls and the record.
- `ownership.before_operation()` runs once before each group is submitted. The guard holds one PostgreSQL
  session (apply-guard.md), so it must not run on a worker thread. The profile measured 2.3 s of wall time
  for 10,213 checks; at 20 per group, about 511 checks.
- When a group is answered, the engine records its outcome, calls `peers.remember` for each confirmed id,
  then reports `committed(index, operation)` for every position from the last reported one up to the first
  position not yet applied. `committed` is therefore called in stored order, never ahead of a commit.
  `kind_finished` is called as today, in stored order, as commits are reported.
- On the first failure, or when `should_stop()` returns true, or when the lock check raises, the engine
  submits no new group, waits for every group in flight, records their outcomes, calls `stopped(index)` with
  the first position not applied, and raises. The SDK client's HTTP client is shared by the threads, as
  #485's `_WriteQueue` does.

The progress observer saves after 500 commits or 30 s, as today; the number of saves does not change.

**Interrupts and defects** (critique E2): any exception on the dispatching thread that is not an operational
failure (a cancellation of the flow, `KeyboardInterrupt`, a defect in Sync) stops the loop at once. The engine
records every operation of a group in flight as unconfirmed, sets `last_sent_position`, calls
`executor.shutdown(wait=False, cancel_futures=True)` so that no queued group starts, calls `stopped`, and
re-raises the original exception with `apply_record` attached, as the current loop does. A group already in
a worker thread can still complete at Infrahub; its operations stay unconfirmed in the record, and the
uncertain window covers them because it ends at `last_sent_position`.

**Log line** (critique E6): at the end of a grouped apply, successful or not, one `structlog` line gives
the run id, the number of groups sent, `batch_size`, `concurrency`, and the counts of applied, failed and
unconfirmed operations. No value of a node, no message of Infrahub (the record holds those).

**Known limit** (critique E4): the current-node reads of ADR 0074 updates run on the dispatching thread, one
after the other, while groups wait. The profile of the `changed` apply (R12) measures whether they matter.

## R9. The apply record, the failure record and the uncertain window

**Decision**: `ApplyRecord` gains three fields (data-model.md, contracts/apply-record.md):

- `failed_operations`: each operation Infrahub refused, or a check refused, with `wrote` and the message;
- `unconfirmed_operations`: each operation sent whose outcome is not known (a group that failed as a whole,
  or a successful alias in a request with errors, spec D6);
- `last_sent_position`: the highest plan position sent to Infrahub by this execution.

`failed_operation` stays, naming the first operation of `failed_operations` or `unconfirmed_operations` in
plan order, and `failed_operation_wrote` its `wrote`. `may_have_partially_written` becomes true when any of
those operations has `wrote` other than `False`. The summary keys add `failed_operations`,
`unconfirmed_operations` and `last_sent_position`. The service's failure record
(`failure_cause.py`, `flow.py`) stores the same keys; the CLI prints the counts and the first five
operations; the client model gains the fields as optional.

The uncertain window (`resume_view.uncertain_window`) ends at `last_sent_position` when the failure record
of the latest write execution carries it, and at the failing operation otherwise (records written before
this change). When the last save is known to have succeeded and no failure record names a position, the
window runs through the 500th create or update plus `group_span` (`write_batch_size × write_concurrency`),
which the observer adds to the progress document. `_last_save_succeeded` compares the marker with the
highest applied position below the first failed or unconfirmed one, instead of `applied[-1]`.

**Alternatives**: keep one `failed_operation`. Rejected: a group can fail on several operations, and the
others in flight can be confirmed or not; the operator must read each from the run (constitution II).

## R10. The resume's existence check

**Decision**: `apply_plan` gains a keyword `resume: bool`, which the service's resume stage sets
(`infrahub_sync/service/flow.py`, where `stage == "resume"`). It is not derived from `start_after`, because
`resume_start_after` returns `None` when the stopped execution saved no position (a worker killed before
its first save after 500 commits or 30 s), and such a resume starts at the first operation. When `resume` is
true, the engine asks `existing_create_ids` for the creates of each group before it prepares them, one query
per kind of the group.

The key is the one the create coverage check proves (`writable_convergence_reason`,
`refuse_unkeyed_create_coverage`): the human-friendly ID when the kind has one, which Infrahub keeps unique;
otherwise the uniqueness constraint the create covers, with each relationship component filtered on
`<relationship>__ids` of the resolved peer. `verify`'s create key is not reused as it is: for a kind without a
human-friendly ID it leaves out a constraint component that is a relationship
([planned-write-and-apply.md](../../knowledge/planned-write-and-apply.md#the-progress-marker-and-resume)), so
one match could be another parent's node and the resume would update the wrong node. A key that cannot be
expressed as filters is refused before any write (`CreateKeyUnfilterableError`, `wrote = False`), and the
operator makes a new plan.

- No node: the create is sent as `<Kind>Create`.
- One node: the create is prepared as an update with that id (`existing_id`), and sent as `<Kind>Update`.
  Its record entry keeps its original operation id and action.
- Several nodes: the operation is refused before any write (`CreateKeyAmbiguousError`, `wrote = False`).

Every create of the resume is checked, not only those of the uncertain window: the engine does not hold the
window, and the window can run to the end of the plan after a killed worker. The cost is one read per kind
and group in a resume only. A first apply sends no read.

**Alternatives**:

- Send `Create` and, on a "node exists" refusal, read the node and send `Update`. Rejected: the refusal
  would have to be recognized from Infrahub's message text.
- Use the `verify` report. Rejected: it is stored for at most 2,000 operations and can be stale.

## R11. Settings

**Decision**:

- `write_batch_size` and `write_concurrency`: integers of at least 1, checked by
  `infrahub_positive_int_setting` in `capabilities.py` (findings `invalid-write-batch-size`,
  `invalid-write-concurrency`) and listed in `allowed_settings` of `infrahub.adapter.json`. Defaults 20 and
  `max_concurrent_execution` (5 when not set) once the product owner confirms grouped writes by default;
  1 and 1 until then (spec, decisions left open; critique X1). The defaults are two constants,
  `DEFAULT_WRITE_BATCH_SIZE` and `DEFAULT_WRITE_CONCURRENCY`, so the answer changes two lines and the
  documentation.
- `rate_limit_retry_enabled`, `rate_limit_max_retries`, `rate_limit_backoff_base`, `rate_limit_backoff_max`:
  passed by `infrahub_sdk_config` to the SDK's `Config`, which has these four fields in SDK 1.24 (defaults
  true, 10, 0.5, 60.0). Sync sets `rate_limit_max_retries` to 30 when the setting is absent, as #485 does.
- `retry_on_failure` is not set and stays at the SDK's default, false: a group of creates sent again after a
  timeout could create nodes twice.

The settings belong to the configuration version; a plan made with one version applies only with it.

## R12. The benchmark runner

**Decision**: `run_cell` of `tasks/bench.py`, for the line `v3`, calls `dev.install_demo_adapter` after
`start_sync` and before it registers the configuration, as the scratch wrapper did. `run_cell` also gains two
options, `--write-batch-size` and `--write-concurrency`, which set those destination settings in the package
it registers (`stack.package(worker=True)`) and are stored in each result record, so that a record says how
it wrote. Without the options the package is unchanged and the defaults apply. A unit test checks the
order of the calls with the runner's commands replaced. A wrapper of the runner remains needed only for the
CPU samples of SC-006, which `quickstart.md` describes as a separate command.

The `changed` apply takes about 140 ms per write before this change, for a reason not known (critique P4).
A py-spy profile of one `changed` apply, before and after the change, with the method of
[measurements/v3-apply-profile.md](measurements/v3-apply-profile.md), records where the time goes.

## R13. Documents

**Decision**:

- A new ADR, "A planned write is a Create or an Update, sent in groups", numbered when written. It
  supersedes ADR 0012, amends ADR 0027 (the resume relies on the existence check, not on the upsert) and
  ADR 0074 (the delta follows an `Update`, not an upsert).
- `dev/knowledge/planned-write-and-apply.md`: the steps of one operation, the group loop, the record, the
  window, the resume check; `dev/knowledge/apply-guard.md`: one check per group.
- `docs/docs/adapters/infrahub.mdx`: the settings, a section on the load on the Infrahub server, how to
  return to one write at a time, and the create of an existing node.
- A news fragment under `changelog/`.

## R14. What stays out

From #485: member changes without a read, the order of peers, the unmapped peer kinds and the parallel peer
reads (spec D10). Grouped writes for destinations other than Infrahub. A setting that changes the group size
of a run already planned.
