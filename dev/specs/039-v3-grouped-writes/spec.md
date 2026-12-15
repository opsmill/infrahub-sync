# Write the operations of a saved plan to Infrahub in grouped, parallel requests

**Feature branch** `039-v3-grouped-writes`
**Created** 2026-12-14
**Status** Draft
**Based on** `origin/feature/v3-develop` at `d014c3420` (#484)
**Input** Port the grouped writes of the V2 pull request
[opsmill/infrahub-sync#485](https://github.com/opsmill/infrahub-sync/pull/485) to the V3 apply, so that a
first sync into Infrahub writes many nodes per request and several requests at a time. The product owner
added on 2026-12-14 that the grouped writes send `Create` and `Update` mutations, not `Upsert`.

## Summary

An operator runs a first sync of a NetBox of about 10,000 records into an empty Infrahub. The sync takes
about 300 s, and its apply about 264 s for 10,213 creates, about 26 ms for each node
([baseline](measurements/baseline-tier-m.json)). A profile of that apply
([measurements/v3-apply-profile.md](measurements/v3-apply-profile.md)) found:

- 97.6 % of the apply's wall time is the request of each GraphQL mutation. The worker sends one mutation,
  waits for the answer, then sends the next: 10,213 mutations and 1 query.
- The worker is active for about 1.6 ms of each operation and waits for about 24 ms.
- Peer resolution, the saving of the apply's position and the write-lock check before each operation take
  0.9 % of the wall time together.
- During the apply, the Infrahub server used a median of 63 % of one CPU and its database 40 %. No container
  was saturated.

So the apply is limited by the time of each request, sent one after the other, not by the CPU of the worker
or of Infrahub. The V2 adapter solved the same problem in #485: it sends 20 nodes in one request and up to
5 requests at the same time, and its creates went from 63 to 289 nodes a second on Infrahub 1.12.5.

What is needed: the V3 apply sends the creates and updates of a saved plan in groups, several groups at the
same time, while it keeps what V3 adds and V2 did not have:

- the apply writes only the reviewed plan, identified by its checksum;
- it writes in the plan's order of write tiers, so that a node's peers exist before the node refers to them;
- it saves its position, so that an interrupted apply can resume (`runs resume` and the automatic resume);
- it checks before each write that it still holds the configuration's write lock;
- a failure carries an apply record that names the operations written.

The product owner decided that a grouped write sends `<Kind>Create` for a create and `<Kind>Update` for an
update, without the upsert. The current V3 apply writes every operation with the upsert, so this is a change
of the current V3 behavior: the resume, the replacement of a peer list and ADR 0012 depend on the upsert
today.

Decided on 2026-12-15: grouped writes are on by default, 20 writes per request and 5 requests at a time (D16). Not known yet, until the live checks of
this spec run: how `<Kind>Update` treats a peer list on Infrahub, how it answers a stale id, whether
Infrahub 1.11.9 keeps the mutations that succeed in a request where another one fails and sends their ids
beside the errors, and how often creates sent at the same time meet a transient database error, which
`<Kind>Create` does not retry on the server.

This spec reads the move from the upsert to `Create` and `Update`, which applies at every setting, as
outside constitution principle I (D14); the product owner's confirmation is pending.

## Sources

- The V2 pull request [#485](https://github.com/opsmill/infrahub-sync/pull/485), merged on 2026-12-12 into
  the branch `perf/infrahub-large-groups` of [#483](https://github.com/opsmill/infrahub-sync/pull/483), which
  is open against `main`. Its code is on the branch `perf/infrahub-grouped-writes`
  ([`infrahub_sync/adapters/infrahub.py`](https://github.com/opsmill/infrahub-sync/blob/perf/infrahub-grouped-writes/infrahub_sync/adapters/infrahub.py),
  `_WriteQueue`).
- The profile of a V3 apply, with its figures unchanged:
  [measurements/v3-apply-profile.md](measurements/v3-apply-profile.md). It was measured for an abandoned
  prototype of a Rust comparison core (not merged), in the file
  `dev/specs/039-table-comparison-core/measurements/v3-apply-profile.md` at commit `4cc8a25d1`. The branch
  of that prototype was deleted, so the commit may no longer be available on GitHub; the figures are kept in
  this spec's `measurements/`.
- The NetBox tier M figures of the V3 engine, extracted without change from the file
  `dev/specs/039-table-comparison-core/measurements/netbox-tiers.json` of the same prototype at commit
  `4cc8a25d1`, in [measurements/baseline-tier-m.json](measurements/baseline-tier-m.json).
- The V3 apply: [`dev/knowledge/planned-write-and-apply.md`](../../knowledge/planned-write-and-apply.md),
  [`dev/knowledge/apply-guard.md`](../../knowledge/apply-guard.md),
  [`infrahub_sync/potenda/__init__.py`](../../../infrahub_sync/potenda/__init__.py) (`apply_plan`),
  [`infrahub_sync/potenda/apply_progress.py`](../../../infrahub_sync/potenda/apply_progress.py),
  [`infrahub_sync/adapters/infrahub.py`](../../../infrahub_sync/adapters/infrahub.py)
  (`apply_planned_operation`, `PeerResolver`).
- The decision records [ADR 0012](../../adr/0012-the-convergent-upsert-is-the-replace-set-write.md),
  [ADR 0013](../../adr/0013-writes-are-keyed-by-recorded-id-and-complete-hfid.md),
  [ADR 0027](../../adr/0027-an-interrupted-apply-resumes-from-its-saved-position.md),
  [ADR 0056](../../adr/0056-a-lost-worker-resumes-automatically-when-the-site-allows-it.md) and
  [ADR 0074](../../adr/0074-a-large-relationship-update-is-written-as-a-delta.md).
- The [constitution](../../constitution.md), version 4.1.0.
- The reviews of this spec: [critiques/critique-2026-12-14.md](critiques/critique-2026-12-14.md) and the
  independent review [critiques/critique-independent-20261214.md](critiques/critique-independent-20261214.md).
- Infrahub's admission layer, `backend/infrahub/api/admission/middleware.py` (the `X-Infrahub-Admission: shed`
  marker), read at `infrahub-v1.11.9` and at `v1.12.5-55-g52a00dea28`, and infrahub-sdk 1.24.0 as installed
  (`infrahub_sdk/client.py`, `infrahub_sdk/rate_limit.py`).

**Infrahub versions.** The V3 figures above were measured on Infrahub 1.11.9: the profile and
`netbox-tiers.json` say so, and the benchmark runner pins 1.11.9 (`INFRAHUB_VERSION` in
[`tasks/bench.py`](../../../tasks/bench.py)). The V2 figures of #485 were measured on Infrahub 1.12.5. The
request that started this spec gave 1.12.5 for the V3 figures; the measurement files say 1.11.9.

## Clarifications

### Session 2026-12-14

- Q: Which mutation does a grouped write send? → A: the product owner, 2026-12-14: "we should not need to
  use upsert as the plan tell us if it's exists or not, so similar to rest of v3 without upsert". A create is
  sent as `<Kind>Create`, an update as `<Kind>Update` keyed by the plan's recorded destination id. The
  current V3 apply does use the upsert for every operation (`node.save(allow_upsert=True)` in
  `apply_planned_operation`, and ADR 0012), so this changes the current behavior; see D2 to D5.
- Q: Do groups mix kinds? → A: yes, within one write tier. The plan's stored order sorts by write tier, then
  by operation id, a hash, so the kinds of one tier alternate. A group of one kind would hold about one
  operation (D1).
- Q: Which of the other #485 changes come in this spec? → A: the four HTTP 429 settings come in; member
  changes without a read, the order of peers, the unmapped peer kinds and the parallel peer reads stay out
  (D9, D10).

## User scenarios and testing

### US1 — A first sync into an empty Infrahub applies about three times faster (P1)

An operator runs a first `sync` of a NetBox of about 10,000 records into an empty Infrahub. The apply sends
the plan's creates in groups of 20, up to 5 groups at the same time, and the resulting Infrahub data are the
same as with one write at a time.

**Why this priority**: the apply is 88 % of a first sync's time (264 s of about 300 s), and it is where the
request count can go down by a factor of 20.

**Independent test**: the NetBox tier M benchmark, scenario `cold`, three repetitions, against the baseline
of [measurements/baseline-tier-m.json](measurements/baseline-tier-m.json).

**Acceptance scenarios**:

1. Given an empty Infrahub and the tier M NetBox, when the operator runs a first sync with
   `write_batch_size: 20` and `write_concurrency: 5`, then the plan has the same operations digest as before this change, the apply sends about
   511 mutation requests instead of 10,213, and the run ends `applied`.
2. Given that first sync, when the operator runs a second sync with no change in NetBox, then the second
   plan has no operation.
3. Given a plan whose creates include a node and its parent of the same kind (a location and its parent
   location), and the parent comes before the child in the plan's stored order, when the apply runs, then
   the parent's create is answered before the child's create is sent.
4. Given the same plan, but the child comes before its parent in the stored order (the order sorts by write
   tier, then by operation id), when the apply runs, then it stops on the child with `PeerNotFoundError`, as
   before this change. Whether the tier M benchmark holds such a pair is not verified.

### US2 — A failure in a group stops the apply and names each operation it concerns (P1)

An operator applies a plan, and Infrahub refuses some mutations of a group. The apply sends no new group,
waits for the groups already sent, and stops with an error. The run's record lists the operations
Infrahub confirmed, the operations Infrahub refused with the message of each, and the operations whose
outcome is not known.

**Why this priority**: Infrahub saves the other mutations of the request (#485), so a group can be partly
written. The operator must be able to read from the run what reached Infrahub (constitution, principle II).

**Independent test**: unit tests against a GraphQL server double that refuses one alias of a group, and
answers a group with a transport error; one live test that refuses one mutation of a group.

**Acceptance scenarios**:

1. Given a group of 20 creates in which Infrahub refuses one, when the apply handles the answer, then the
   refused operation is listed as failed with Infrahub's message, each of the other 19 whose alias the
   answer's `data` confirms with a node id is listed as applied, and no later group is sent.
2. Given three groups in flight and a transport error on the second, when the apply stops, then the
   operations of the first and third groups that Infrahub confirmed are listed as applied, and every
   operation of the second group is listed as not confirmed.
3. Given an operation refused before any request (a peer that matches no node), when the apply stops, then
   that operation is recorded as proven not written, as today.

### US3 — An interrupted grouped apply resumes without creating a node twice (P1)

The worker of a grouped apply stops, or a group partly fails. The operator runs `verify` and `runs resume`,
or the Sync API resumes the run by itself (ADR 0056). The resume sends the remaining operations of the same
plan. A create whose node already exists in Infrahub, written by this import, is sent as an update of that
node, not as a second create. A create whose node exists but was not written by this import stops the
resume, as it stops a first apply.

**Why this priority**: with `Create`, sending a create again for a node that exists fails, where the upsert
converged. The resume of ADR 0027 depends on writes that can be repeated.

**Independent test**: unit tests of the resume after a partly failed group; the live resume test after a
stop in the middle of a grouped apply.

**Acceptance scenarios**:

1. Given an apply that stopped after Infrahub created operations past the saved position, when the
   operator resumes the run, then each create of the resume is checked against Infrahub before it is sent,
   a found node whose values hold this run's source is updated by its id, the run ends `applied`, and each
   resumed node holds the plan's values and peers.
2. Given a create whose key two Infrahub nodes hold, when the resume checks it, then the resume refuses
   that operation before any write and names the two nodes' kind and key.
3. Given a create whose key one Infrahub node holds, and that node's values hold another source than this
   run's, or none (a node created outside Sync), when the resume checks it, then the resume refuses that
   operation before any write, names the kind, the key and the node's id, and says that a new plan records
   the node as an update.
4. Given an interrupted apply, when the run reports its uncertain operations, then they include every
   operation that the stopped execution may have sent, including those after the failing operation.

### US4 — An operator controls the load on Infrahub and can return to one write at a time (P2)

An operator who shares Infrahub with other users sets the group size and the number of groups at the same
time in the destination settings, or sets both to 1 to send each operation alone, one after the other. At 1
and 1 the number and order of the requests are those before this change, but each request is a
`<Kind>Create` or a `<Kind>Update`, not an upsert, and a resume checks its creates (FR-015).

**Why this priority**: #485 measured about 4.4 CPUs on the Infrahub server at 20×16, and HTTP 429 answers.
Other users of the same Infrahub can then see slower answers.

**Independent test**: settings validation tests; a unit test that with both settings at 1 the apply sends
one mutation per request, one request at a time.

**Acceptance scenarios**:

1. Given `write_batch_size: 1` and `write_concurrency: 1`, when the apply runs, then each create and update
   is one request, and the next request is sent after the answer.
2. Given `write_batch_size: 0`, or a value that is not an integer, when the configuration is registered,
   then the registration is refused with a finding that names the setting.
3. Given an Infrahub that sheds some requests with HTTP 429 and the header `X-Infrahub-Admission: shed`,
   when the apply sends them, then each is sent again after the wait Infrahub asks for, up to
   `rate_limit_max_retries` times, and the apply ends `applied`.
4. Given an HTTP 429 answer without that header, when the apply receives it, then the group is not sent
   again, its operations are listed as not confirmed, and the apply stops.

### US5 — A sync with a few changes is not slower (P2)

An operator runs a sync after about 1 % of NetBox changed (the benchmark's `changed` scenario: 21 creates
and 71 updates). The apply is not slower than before.

**Why this priority**: most syncs after the first one are of this kind. Their apply took a median of
12.9 s for 92 writes before this change ([baseline](measurements/baseline-tier-m.json)); why it takes
140 ms per write is not known.

**Independent test**: the NetBox tier M benchmark, scenario `changed`, three repetitions.

**Acceptance scenarios**:

1. Given the tier M NetBox after the fixed 1 % changes, when the operator runs a sync, then the plan has
   the operations digest of the baseline and the apply's median time is not above the baseline's.

### US6 — The benchmark is repeated from the repository (P3)

A developer runs `uv run invoke bench.run` for the Sync line and gets a measured sync without a scratch
wrapper: the runner installs the NetBox adapter after it starts the Sync stack.

**Why this priority**: the baseline was measured with a wrapper kept outside the repository, so the
measurement of this spec cannot be repeated from the repository today.

**Independent test**: a unit test of the runner's start sequence with the installation called after the
stack starts.

### Edge cases

- An operation refers to a peer created by an operation of the same group, or of a group still in flight:
  the group closes before that operation, and the apply waits for the groups in flight before it resolves
  the operation's peers.
- A plan with an explicit `order:` has one kind for each tier: groups then hold one kind.
- An operation with a relationship of 10 or more peers to resolve is sent alone (FR-006). An update that
  reads its current peers only because an owner is set (ADR 0074) stays in a group: its `Update` goes in the
  group, and its `RelationshipAdd` and `RelationshipRemove` mutations are sent after Infrahub confirmed that
  `Update`, before the operation counts as applied.
- An operation on a node kind with file objects, or with an edge allocated from a resource pool, is sent
  alone in its own request. Whether an operation of a saved plan can carry file content is not known: its
  payload is a reviewed mapping of values, and the current apply sends it with `save`, which #485 says is the
  only call that uploads a file. A task checks it before such operations move to the new mutation.
- A recorded delete is never sent (ADR 0004); it does not close a group.
- A group whose request times out: every operation of the group is not confirmed.
- A group that waits on HTTP 429 while later groups are answered: no group is sent past the distance limit
  of FR-004, so the apply does not run further ahead of its saved position.
- The write lock is lost between two groups: no further group is sent; the groups in flight are awaited and
  recorded.
- The progress cannot be saved for 5 minutes: no further group is sent (unchanged rule).
- A create of a node that already exists in Infrahub in a first apply (created outside Sync after the plan):
  Infrahub refuses the `Create`, and the apply stops. Before this change the upsert converged onto that node.
- An update whose recorded id no longer exists in Infrahub: refused as `StaleDestinationIdError` when
  Infrahub's answer to `Update` carries the same proof as the upsert's (to be checked, FR-016).
- A plan with one operation, or none: one group, or no request.
- A resume finds the node of a create by its key, and the node's values hold this run's source: the create
  is prepared as an update (FR-015), so it sends the owner only on the edges it adds, and the node's values
  keep the owner they hold, which is the run's owner when this import created them.
- A resume finds the node of a create by its key, and the node's values hold another source or none: the
  resume refuses the operation before any write, as a first apply stops on that node.

## Requirements

### Functional requirements

Grouping and order

- **FR-001**: The apply MUST send the creates and updates of a saved plan in groups. One group is one
  GraphQL request that holds one aliased mutation for each operation of the group.
- **FR-002**: A group MUST hold only operations of one write tier, taken in the plan's stored order. It MAY
  hold several kinds. It closes when:
    - it holds `write_batch_size` operations;
    - the next operation has another write tier;
    - the next operation refers to a peer that an operation of the group, or of a group in flight, creates or
      updates;
    - the next operation must be sent alone (FR-006).
- **FR-003**: Before a new tier starts, and before an operation whose peer is written by a group in flight,
  the apply MUST wait until every group in flight is answered.
- **FR-004**: At most `write_concurrency` groups MUST be in flight at the same time. A group MUST NOT be sent
  when it would put more than `write_batch_size × write_concurrency` creates and updates between the first
  operation not yet answered and the last operation sent.
- **FR-005**: The peers of an operation MUST be resolved before its group is sent, with the resolver of the
  apply, as today.
- **FR-006**: These operations MUST be sent alone, each in its own request:
    - an operation on a kind with file objects;
    - an operation with an edge allocated from a resource pool;
    - an operation with a relationship of 10 or more peers to resolve (the threshold of ADR 0074), so that
      a large peer list cannot make a whole group exceed the request timeout;
    - with `write_batch_size: 1`, every operation.

Mutations (decision of the product owner, 2026-12-14)

- **FR-007**: A create MUST be sent as the mutation `<Kind>Create` and an update as `<Kind>Update` with the
  plan's recorded destination id. The apply MUST NOT send `<Kind>Upsert`.
- **FR-008**: An update MUST leave unchanged every field the plan does not map, as the upsert did: no
  unmapped optional one-peer relationship may be sent as `null`.
- **FR-009**: After an update, each cardinality-many relationship the plan names MUST hold exactly the
  plan's peers. If the live check of FR-016 shows that `<Kind>Update` does not replace a peer list, every
  update with a cardinality-many relationship MUST write it as a delta (ADR 0074) instead.
- **FR-010**: The source, owner and protection of each write MUST be those the upsert sends today.

Failure, record and position

- **FR-011**: When a group's answer names a refused operation, or a group fails as a whole, the apply MUST
  send no new group, wait for the groups in flight, and stop with an error that lists each refused operation
  with its kind, identity and Infrahub's message. Sync does not recognize from Infrahub's message that a
  create was refused because its node exists (research R10), so the error MUST say, for every refused
  create, that if its node already exists in Infrahub, a new plan records it as an update.
- **FR-011a**: When an interrupt or a defect reaches the dispatching thread while groups are in flight (a
  cancelled flow, a stopped worker), the engine MUST:
    - cancel the queued groups;
    - set a stop signal that each worker thread checks before every request it sends: a group's request,
      a page of its delta mutations, or a resend after HTTP 429;
    - wait for the running groups, and record their outcomes; an operation whose outcome is not known is
      not confirmed;
    - re-raise the original error with the apply record attached, as the current loop does.
  The write lock MUST be released only after that wait. The wait lasts at most one request for each running
  thread, which the SDK client's `timeout` bounds (60 s by default); a wait before a resend ends at once when
  the signal is set. The SDK's resend after HTTP 429 cannot read the signal, so it MUST be off for group
  requests, and the adapter resends them itself (FR-021).
- **FR-012**: The apply record MUST name:
    - as applied, each operation whose mutation Infrahub confirmed with the node's id, and whose delta
      mutations, if any, were all confirmed;
    - as failed, each operation that Infrahub refused, or that a check refused before any request, with
      whether it is proven not written;
    - as not confirmed, each operation sent in a request whose outcome for that operation is not known.
  The existing field `failed_operation` MUST stay, naming the first failed or not-confirmed operation in the
  plan's order.
- **FR-013**: The saved position MUST be the highest position up to which every create and update is applied.
  The progress observer MUST receive `committed` in the plan's order, on the thread that dispatches.
- **FR-014**: The uncertain operations of an interrupted run MUST include every operation the stopped
  execution may have sent: from the saved position through the last operation it sent, when the failure
  record names it; every remaining operation otherwise.
- **FR-015**: A resume MUST check each create against Infrahub before sending it. The apply knows that it
  runs as a resume from the stage, not from a saved position: a resume whose earlier execution saved no
  position starts at the first operation and still checks. The key is the first key, the human-friendly ID
  and then each uniqueness constraint, that the create's coverage check finds complete, relationship
  components included (filtered on the resolved peers' ids). The check reads the `source` of the found
  node's key values and compares it with the run's source (ADR 0031):
    - no node: send `<Kind>Create`;
    - one node whose key values hold the run's source: send `<Kind>Update` with that node's id. A create
      found by the check is prepared as an update: the owner goes only on the edges it adds, and the
      current-peer read and the delta of ADR 0074 apply;
    - one node with another source, or none: refuse the operation before any write, as proven not written,
      as a first apply stops on it; the message names the kind, the key and the node's id;
    - several nodes: refuse the operation before any write, as proven not written;
    - a key that cannot be expressed as a filter, including a key with a component that has no value: refuse
      the operation before any write, as proven not written, and name the kind; such a key never counts as
      "no node". The operator makes a new plan.
- **FR-016**: Before the design is final, live tests against the development Infrahub (1.11.9) and against
  1.12.5 MUST establish:
    - whether `<Kind>Update` replaces a cardinality-many peer list, and empties it with `[]`;
    - Infrahub's answer to `<Kind>Update` with an id that matches no node;
    - whether Infrahub keeps the mutations that succeed in a request where another mutation fails, and
      whether a refused mutation of a group wrote nothing;
    - whether the answer to such a request holds `data` with the ids of the mutations that succeeded, beside
      its `errors`, and whether each error's `path[0]` names its alias;
    - how many transient database errors 5 groups of 20 creates of one kind meet when they are sent at the
      same time: `<Kind>Create` has no database retry on the server, where the upsert had one, except the
      IPAM creates, which have one (research R1).

Write lock and progress

- **FR-017**: The write-lock check (`ownership.before_operation`) and the progress check (`should_stop`) MUST
  run on the dispatching thread before each group is sent. The check after the last operation stays.
- **FR-018**: The rules of saving the position (after 500 commits, at the first commit after 30 s, at a stop
  and at the end) MUST stay.

Settings and load

- **FR-019**: The Infrahub destination MUST accept these optional settings, each an integer of at least 1:
    - `write_batch_size`: the number of operations in a group;
    - `write_concurrency`: the number of groups in flight.
  The defaults are 20 and 5 (D16, the product owner's decision of 2026-12-15).
- **FR-020**: The Infrahub destination MUST accept the settings `rate_limit_retry_enabled` (boolean),
  `rate_limit_max_retries` (integer of at least 0, default 30), `rate_limit_backoff_base` and
  `rate_limit_backoff_max` (positive numbers). They govern the Infrahub SDK client's resend of reads, and the
  adapter's own resend of group requests (FR-021).
- **FR-021**: The apply MUST NOT send a mutation request again after a timeout, a lost connection, an HTTP
  5xx answer, or an HTTP 429 answer without the header `X-Infrahub-Admission: shed`. The one exception is
  D15: a single write that Infrahub refused, inside an answer, with a transient database error is sent
  again alone. Only an HTTP 429 answer
  with that header, which Infrahub writes before any handler runs, is sent again: at most
  `rate_limit_max_retries` times, after a wait of at most `rate_limit_backoff_max` each, so at most
  30 × 60 s = 1,800 s for one group at the defaults. When the resends are used up, the group's operations are
  refused as proven not written.
- **FR-022**: The adapter documentation MUST describe the settings, the load they put on Infrahub, how to
  return to one write at a time, the longest wait of a group after HTTP 429 (FR-021), and the change that a
  create of a node that already exists now fails.

Other destinations and engine boundary

- **FR-023**: Grouped writes MUST be an optional capability of a destination. A destination that offers it
  MUST always be applied through the grouped apply, with groups of one when both settings are 1, so that
  the resume check of FR-015 runs at every setting. A destination without it, such as the Peering Manager
  destination of #479, MUST keep the current one-at-a-time apply.
- **FR-024**: The `verify` stage, the plan format and the plan's checksum MUST NOT change.

Benchmark

- **FR-024a**: At the end of a grouped apply, one log line MUST give the number of groups sent, the two
  settings and the number of operations applied; never a value of a node.
- **FR-025**: The benchmark runner MUST install the NetBox adapter after it starts the Sync stack, so that
  `uv run invoke bench.run` measures a V3 sync without a wrapper.

### Key entities

- **Write group**: consecutive operations of one write tier sent in one request; holds for each operation
  its position, its alias in the request and its rendered mutation.
- **Apply record**: the existing `ApplyRecord`, with a list of failed operations (each with whether it is
  proven not written and the message), a list of operations not confirmed, and the position of the last
  operation sent, beside `applied_operations` and `failed_operation`.
- **Write settings**: `write_batch_size`, `write_concurrency` and the four `rate_limit_*` settings of the
  Infrahub destination.

## Decisions made

- **D1. A group holds operations of one write tier, in stored order, of one or more kinds.** The stored order
  is tier, then operation id, so a group of one kind would hold about one operation. The tier guarantees
  that a peer of another kind is written in an earlier tier, except in the three cases that
  [planned-write-and-apply.md](../../knowledge/planned-write-and-apply.md#peer-resolution) lists:
  self-references, an optional edge dropped to break a cycle, and an explicit `order:`. For those, a group
  closes before an operation whose peer is written by the group or by a group in flight (FR-002, FR-003).
- **D2. `<Kind>Create` and `<Kind>Update`, no upsert** (product owner, 2026-12-14). A create of a node that
  already exists now fails in a first apply, where the upsert converged. The run stops and names the
  operation; a new plan records the node as an update. This is accepted as the product owner's decision.
- **D3. An update is rendered as a new node with the recorded id.** ADR 0012 records that the SDK renders
  `null` for every unmapped optional one-peer relationship once a node is marked existing. The `Update`
  input therefore comes from the same render as today, with the id added (FR-008).
- **D4. The peer list of an update.** If `<Kind>Update` replaces a peer list on Infrahub 1.11.9 and 1.12.5,
  it is sent as today. If it does not, every update with a cardinality-many relationship uses the delta of
  ADR 0074. The live test of FR-016 decides, before the implementation of the update path.
- **D5. A new decision record supersedes ADR 0012 and amends ADR 0027 and ADR 0074.** ADR 0027's resume
  relies on "a convergent upsert keyed by the recorded destination ID or the complete human-friendly ID".
  The new record states the existence check of the resume (FR-015) instead. It also records that a grouped
  request uses the SDK's private render calls that ADR 0012 removed (`_generate_input_data`,
  `_generate_mutation_query`), as #485 does, and the private request calls of D6 (`_post`, `_graphql_url`,
  `_request_headers`).
- **D6. The adapter reads the `data` of a partly refused group** (independent review P2). The SDK 1.24
  `execute_graphql` raises `GraphQLError` with the errors only when a response holds errors, and drops the
  response data (#485 notes the same). Infrahub sends `data` beside `errors` (read in the server code at
  1.12.5; checked live on 1.11.9 by FR-016). So the adapter sends a group as a raw request through a second
  SDK client whose resend after HTTP 429 is off, and reads the status, the headers, `data` and `errors`
  (research R4). An alias that answered with its node's id is applied; an alias that an error names is
  refused; an alias with neither is not confirmed: a record must not claim a write it cannot show. If the
  live check finds no `data` beside `errors` on 1.11.9, the aliases without an error of such an answer are
  not confirmed, and the resume's existence check (FR-015) settles them.
- **D7. Uncertain window.** With groups in flight, writes can exist past the failing operation. The
  uncertain window runs through the last operation sent, which the failure record names (FR-014).
- **D8. Recommended defaults 20 and `max_concurrent_execution` (5).** These are the defaults of #485, and
  the reads of V3 already use `max_concurrent_execution`. They apply once the product owner confirms
  grouped writes by default. The product owner confirmed 20 and 5 on 2026-12-15 (D16). The benchmark of
  this spec records the CPU of the Infrahub server at these settings (SC-006).
- **D9. The four HTTP 429 settings come in this spec.** Parallel groups are what makes Infrahub answer
  HTTP 429 (#485 at 20×16). SDK 1.24 already has the four fields; the adapter passes them to the SDK for
  reads, applies them in its own resend of group requests, and raises the default number of retries from 10
  to 30, as #485 does. `retry_on_failure` stays off, because sending a group of creates again after a timeout
  is not safe (FR-021). The adapter resends only Infrahub's shed answer, a decision of this spec when the
  independent review was applied (its E3 asked for a resend that reads the stop signal, its E6 for the
  assumption to be restated): Infrahub's admission code says that a client may resend a request that is not
  idempotent against a 429 only if the handler never ran, which only the `X-Infrahub-Admission: shed` header
  shows. An Infrahub older than 1.11.3 sends no such header, so every HTTP 429 to a group stops the apply.
- **D10. Out of this spec, from #485:**
    - member changes without a read: a V3 plan records the planned peers, not the current peers, so the
      removals cannot be computed without the read of ADR 0074;
    - peers in another order that count as a change, and peers of an unmapped kind: these are comparison
      rules, and whether the V3 comparison already follows them is not known;
    - parallel peer reads: peer resolution took under 0.1 % of the profiled apply.
- **D11. Grouped writes are an optional capability with the one-at-a-time apply as fallback.** Two real
  callers exist: the Infrahub destination, and the destinations without the capability such as Peering
  Manager (#479). This meets the constitution's principle VII.
- **D12. The benchmark runner installs the NetBox adapter in this spec** (FR-025), so that the success
  criteria can be measured again from the repository.
- **D13. A resume updates a found node only when this import wrote it** (independent review P1, decided on
  2026-12-14 when the review was applied). A create's values carry the run's source, which is always set
  (ADR 0031). A node found by the resume check whose key values hold another source, or none, is refused
  before any write, as a first apply stops on it (D2). The check cannot tell the stopped execution from an
  earlier run, or from another configuration, with the same source (research R10). The review addressed this
  question to the product owner; the product owner's confirmation is to be asked in the pull request
  description with D14.
- **D14. The move from the upsert to `Create` and `Update` is read as outside principle I** (independent
  review X1; the product owner's confirmation is pending). The move applies at every setting, with no setting
  that returns to the upsert. It writes the same operations of the same reviewed plan, under the same
  checksum, and adds no new kind of write, so this spec reads it as outside "new mutating behavior" in the
  sense of principle I. It changes how a write fails: a repeated create fails where the upsert converged,
  which the resume's existence check covers (FR-015). Grouping, which changes the load on Infrahub, stays
  behind its settings, with a default of 1 and 1 until the product owner chose 20 and 5 on 2026-12-15
  (D16). The pull request description asks the product owner to
  confirm this reading, and the new ADR records it with the answer. What follows if the product owner does
  not confirm it is not decided.

- **D15. A write refused with a transient database error is sent again, alone** (product owner,
  2026-12-15). On the tier M benchmark at 20 and 5, Infrahub refused one `Create` of a group with
  "The transaction read outdated data and cannot be recovered due to concurrent data modification. Retry
  the transaction." (Neo4j's `Neo.TransientError.Transaction.Outdated`), and the apply stopped
  ([measurements/grouped-writes-report.md](measurements/grouped-writes-report.md)). Each mutation runs in
  its own database transaction, which the database rolls back on that error, so the write wrote nothing.
  The adapter sends that same `Create` or `Update`, never the upsert, alone, at most 3 times, after a wait
  of 0.25 s to 0.5 s, 0.5 s to 1 s, then 1 s to 2 s, and reads the stop signal before each resend. A write
  still refused is refused as before, with `wrote` unknown. The apply record counts the resends
  (`transient_resends`). Infrahub's answer names no Neo4j code: only the exact message of an error class
  that a server log tied to `Neo.TransientError.*` counts (research R1). A write of a group or thread kind,
  a write that sets profiles and a write that allocates from a resource pool are not sent again, because
  Infrahub reads or writes the database again after such a write's transaction.
- **D16. Grouped writes are on by default: 20 writes per request, 5 requests at a time** (product owner,
  2026-12-15, T047). The constitution's principle I says "New mutating behavior MUST ship behind explicit
  flags, never as implicit defaults." Grouped writes send the same reviewed operations, under the same
  checksum, with fewer requests, and write nothing the plan does not hold. `write_batch_size: 1` and
  `write_concurrency: 1` return to one write at a time. The concurrency default is 5, not the value of
  `max_concurrent_execution` that D8 named: the decision names 5.

## Decisions left open for the product owner

- **Confirmation of D13 and D14.** Both are decided in this spec and wait for the product owner's
  confirmation in the pull request description.

## Success criteria

Measured with the NetBox tier M benchmark, on the machine of the baseline (macOS on Apple Silicon, Docker
virtual machine with 9 CPUs), Infrahub 1.11.9, three repetitions of each scenario; each figure is the
median of the repetitions. The baseline is [measurements/baseline-tier-m.json](measurements/baseline-tier-m.json).

- **SC-001**: A first sync (scenario `cold`) applies its 10,213 creates in at most 90 s, against a median of
  265 s before (range 259 s to 408 s). The 7 repetitions are: 2 at `5519fff`, the engine before the
  abandoned prototype of a Rust comparison core (not merged), which the request names as the same engine
  code as `d014c3420`; 2 at `5f037c9` and 3 at `faf8a4a`, two commits of that prototype whose effect on the
  apply the source does not state. This target is a
  decision of this spec: no grouped write was measured on V3. #485 measured 63 to 289 creates a second on V2
  at 20×5, 4.6 times faster; 90 s is about 2.9 times faster than 265 s, which leaves a margin for the work
  V3 does for each operation and V2 did not (peer resolution, write-lock check, progress).
- **SC-002**: A sync after the fixed 1 % changes (scenario `changed`, 92 writes) applies in no more than the
  baseline median of 12.9 s, and a profile of that apply, before and after this change, records where its
  time goes (about 140 ms for each write before, for a reason not known).
- **SC-003**: Each scenario's plan has the baseline's operations digest:
    - `cold`: `c2b49f7265e1ac3db06493207a5097f2a339f1b9ae7a68680269930f6c13c15a`;
    - `changed`: `99a537e26e2a1b8a51b9b67d206769f5b28ff90377e3529297cd891cede07635`;
    - `warm`: the digest of an empty plan, `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`;
  and 0 problems, 0 left-out records and 0 kept records.
- **SC-004**: After each grouped `cold` and `changed` sync, the node counts of each kind in Infrahub equal
  the baseline's, and a following sync with no NetBox change plans no operation.
- **SC-005**: With `write_batch_size: 1` and `write_concurrency: 1`, the apply sends one mutation request for
  each create and update, one at a time.
- **SC-006**: The median and highest CPU of the Infrahub server and of its database during the `cold` apply,
  and the count of HTTP 429 answers, are recorded at the default settings. No threshold is set: the load at
  these settings is not known.
- **SC-007**: A resume after a stop in the middle of a grouped apply ends `applied`, with the node counts of
  SC-004, and each resumed node holds the plan's values and peers.
- **SC-008**: At `write_batch_size: 1` and `write_concurrency: 1`, the median `cold` and `changed` apply times
  are not above the baseline's (independent review P4).

SC-001, SC-002 and SC-008 compare with the baseline measured at `d014c3420` by the first task
(`measurements/baseline-d014c3420.json`, research R12) when it exists, and with
[measurements/baseline-tier-m.json](measurements/baseline-tier-m.json) otherwise; the report says which.

## Assumptions

- Infrahub applies each aliased mutation of a request on its own, and saves the ones that succeed when
  another fails. #485 states this for Infrahub 1.12.5, and the independent review read it in the server code
  at 1.11.9 and 1.12.5 (research R1); a live test checks it (FR-016).
- The Infrahub SDK's synchronous client can send requests from several threads at the same time, as #485's
  `_WriteQueue` does.
- An HTTP 429 answer with the header `X-Infrahub-Admission: shed` means that Infrahub refused the request
  before any handler ran, so sending it again is safe: Infrahub's admission code says so, at 1.11.9 and at
  1.12.5 (research R8). For an HTTP 429 without that header, for example from a proxy in front of Infrahub,
  this is not proven, so the apply does not send it again (FR-021). An HTTP 5xx answer to the whole request
  does not prove that no mutation ran either, because Infrahub's GraphQL handler can fail after the
  mutations ran; only an error that names one alias inside the answer is read for D15 (research R1).
- The benchmark machine and NetBox dumps are those of the baseline.

## Out of scope

- The changes of #485 listed in D10.
- Executing deletes (ADR 0004).
- Grouped writes for destinations other than Infrahub.
- A change of the plan format, of `verify`'s report or of the Sync API's routes.
- Changing the settings of a run already planned: the settings belong to the configuration version, so a
  new value needs a new configuration version and a new plan.
