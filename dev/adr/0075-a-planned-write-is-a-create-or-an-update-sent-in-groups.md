# 75. A planned write is a Create or an Update, sent in groups

**Status**: Accepted; amended by [ADR 0078](0078-an-import-writes-the-relationship-form-that-the-server-takes.md)
**Date**: 2026-12-15, amended 2026-12-23 (see [Amendment, 2026-12-23](#amendment-2026-12-23-a-small-tier-is-shared-between-the-requests))
**Source**: `dev/specs/039-v3-grouped-writes/` (spec D2, D5, D6, D9, D13, D14, D15, D16; research R1, R4, R8, R10, R11).
Supersedes [ADR 0012](0012-the-convergent-upsert-is-the-replace-set-write.md); amends
[ADR 0027](0027-an-interrupted-apply-resumes-from-its-saved-position.md) and
[ADR 0074](0074-a-large-relationship-update-is-written-as-a-delta.md).

## Context

[ADR 0012](0012-the-convergent-upsert-is-the-replace-set-write.md) writes each planned operation of a saved
plan with one mutation, the convergent upsert, sent alone. A first sync of the NetBox tier M benchmark writes
10,213 creates this way, one request at a time; its apply took a median of 262 s at commit `d014c3420`
(`dev/specs/039-v3-grouped-writes/measurements/baseline-d014c3420.json`).

The V2 adapter sends 20 nodes in one request and up to 5 requests at the same time
([opsmill/infrahub-sync#485](https://github.com/opsmill/infrahub-sync/pull/485)). Spec 039 brings that change
to the V3 apply of a saved plan. Two facts shape it:

- On 2026-12-14 the product owner decided that a planned create is sent as `<Kind>Create` and a planned update
  as `<Kind>Update`, not as an upsert (spec D2).
- A resume ([ADR 0027](0027-an-interrupted-apply-resumes-from-its-saved-position.md)) writes again the
  operations after the saved position. It was safe because each write was a convergent upsert. A
  `<Kind>Create` sent again for a node that exists is refused.

## Decision

- **One operation, one mutation.** A planned create is sent as `<Kind>Create`, a planned update as
  `<Kind>Update` with the recorded destination id. The input is the one the upsert carried, rendered from a
  node built as new, so an unmapped optional one-peer relationship does not render as `null`. No setting
  returns to the upsert.
- **Groups.** The engine (`infrahub_sync/potenda/grouped_apply.py`) walks the stored order and forms groups of
  creates and updates of one write tier. A group closes at `write_batch_size` operations, at a change of tier,
  before an operation sent alone, and before an operation whose peer the open group or a group in flight
  writes. Each group is one request with one aliased mutation for each operation (`m0`, `m1`, ...). At most
  `write_concurrency` groups are in flight. The defaults are 20 and 5, the product owner's decision of
  2026-12-15 (spec D16); `write_batch_size: 1` and `write_concurrency: 1` return to one write at a time.
- **The answer of a group.** An alias whose answer holds its node's id is applied, also when another alias of
  the same request was refused. An alias that an error names is refused. An alias with neither is not
  confirmed. The apply record names each refused and each unconfirmed operation, and the last position sent
  (`failed_operations`, `unconfirmed_operations`, `last_sent_position`).
- **A create of a node that exists stops the apply.** In a first apply, Infrahub refuses the `Create`; the
  apply stops and names the operation. A new plan records the node as an update.
- **The resume check and its lineage check** (spec D13). In a resume, the engine reads, before it prepares a
  create, whether a node already holds the create's key: the first key the create coverage check finds
  complete. Then:
    - no node: the create is sent as `<Kind>Create`;
    - one node whose key values hold the run's source: the create is sent as `<Kind>Update` with that node's
      id;
    - one node with another source, or none: the operation is refused before any write
      (`CreateNodeExistsError`);
    - several nodes, or a key that cannot be filtered: the operation is refused before any write
      (`CreateKeyAmbiguousError`, `CreateKeyUnfilterableError`).
- **HTTP 429.** The adapter sends a group again only after an HTTP 429 answer that carries the header
  `X-Infrahub-Admission: shed`, which Infrahub's admission layer writes before any handler runs. A timeout, a
  lost connection, an HTTP 5xx answer, or an HTTP 429 without that header is never sent again;
  `retry_on_failure` stays off.
- **A transient database error** (the product owner's decision of 2026-12-15, spec D15). When Infrahub refuses
  one alias with a transient database error, the adapter sends that same `<Kind>Create` or `<Kind>Update`
  again, alone, never as the upsert: at most 3 times, after a wait of at most 0.5 s, 1 s, then 2 s, and only
  while the stop signal is not set. The reason the product owner gave: each mutation runs in its own
  database transaction, which the database rolls back on that error, so the write wrote nothing. A write
  still refused after 3 resends is refused as before, with `wrote` unknown. The apply record counts the
  resends (`transient_resends`).

### Reading of constitution principle I (spec D14)

Principle I says that new mutating behavior ships behind explicit flags, never as implicit defaults. Spec
039 reads the move from the upsert to `Create` and `Update` as outside that rule: it writes the same
operations of the same reviewed plan, under the same checksum, and adds no new kind of write. It changes how
a write fails: a repeated create fails where the upsert converged, which the resume check covers. Grouping,
which changes the load on Infrahub, stays behind its two settings. Their default was 1 and 1 until the
product owner chose 20 and 5 on 2026-12-15 (spec D16).

The product owner confirmed this reading on 2026-12-15. The product owner also confirmed spec D13 on the same day: a
resume updates a found node only when this import wrote it.

## Consequences

- **Private SDK calls** (research R4). ADR 0012 removed three private calls of infrahub-sdk. A group request
  uses five: `_generate_input_data` (already called before spec 039), `_generate_mutation_query`, and, on a
  second client whose resend after HTTP 429 is off, `_post`, `_graphql_url` and `_request_headers`. The raw
  request is needed because `execute_graphql` drops the answer's `data` when it holds `errors`, and because the
  SDK's resend after HTTP 429 cannot be stopped. A unit test pins the five names and the rendered request.
- **Facts checked on a live Infrahub** (T004 of spec 039, on Infrahub 1.11.9 and 1.12.5, research R1):
    - `<Kind>Update` replaces a cardinality-many peer list, and empties it with `[]`;
    - an `Update` with an unknown id answers `NODE_NOT_FOUND` with `http_status` 404 and creates nothing;
    - in a request where one alias is refused, the other aliases keep what they wrote, and the answer holds
      `data` beside `errors`;
    - 5 groups of 20 creates of one kind, sent at the same time, 10 times: 1,000 creates confirmed and 0
      transient database errors, on both versions. This was measured on a branch, for a kind without
      relationships. Whether writes to the default branch, or of kinds with relationships, meet transient
      errors is not known. The server retries an upsert or an update after a transient database error, and a
      create only of the IPAM kinds, whose `mutate_create` has its own retry.
- **Database errors in the benchmark** (T042 of spec 039,
  `dev/specs/039-v3-grouped-writes/measurements/grouped-writes-report.md`). In 2 of 6 `cold` applies of the NetBox
  tier M benchmark at 20 and 5, on Infrahub 1.11.9 and its default branch, Infrahub refused one `Create` with an
  error of its database (HTTP status 500 for the alias; one message asks to retry the transaction), and the apply
  stopped with the verdict `ambiguous`. None of the 3 applies at 1 and 1 stopped. How often this happens at other
  settings is not known. These two stops led to the decision on transient database errors above.
- **A transient database error is known by its message** (research R1). Infrahub answers it with the code
  `UNDEFINED_ERROR`, the status 500 for the alias, and the database's message, without the Neo4j code or the
  GQL status. So the adapter sends a write again only when its alias has one such error whose message is
  exactly that of a Neo4j transient error class that a server log showed: today only
  `Neo.TransientError.Transaction.Outdated` ("The transaction read outdated data and cannot be recovered due
  to concurrent data modification. Retry the transaction."). The other stop of the benchmark answered
  "50N42: Unexpected error has occurred. See debug log for details.", the Neo4j driver's own text for an
  error without a server message, which can be a commit whose outcome is not known; it stays refused. A
  change of the message in a later Neo4j turns the resend off, and the apply stops as before.
- **Writes that are not sent again.** After the transaction of a write of a kind that inherits `CoreGroup` or
  `CoreThread`, Infrahub reads the database again for its events, and it applies profiles in a second write;
  an error then does not prove that nothing was written. Such writes, writes that set profiles and writes
  that allocate from a resource pool are not sent again. An HTTP 5xx answer to the whole request is never
  read as a transient error of one write.
- **The longest wait of a group after HTTP 429** (research R8). At most `rate_limit_max_retries` resends, each
  after a wait of at most `rate_limit_backoff_max`: at the defaults, 30 × 60 s = 1,800 s, plus the time of the
  requests. The number of resends is the setting, else the SDK's environment variable
  `INFRAHUB_RATE_LIMIT_MAX_RETRIES`, else 30. The write lock adds no bound: it is a PostgreSQL session lock
  with no time limit.
- **The wait of an interrupt** (research R8). On an interrupt, a defect or a lost write lock, the engine
  cancels the queued groups, sets a stop signal and waits for the running groups. A running group finishes
  the request it is sending and sends no other, so the wait is at most one request for each running thread,
  which the client's timeout bounds (60 s). A wait before a resend after HTTP 429 ends at once. The write lock
  is released only after that wait, so no request of the stopped execution is sent after a resume can take the
  lock.
- **The lineage check has limits** (research R10). It shows that a run with the same source wrote the node,
  not that the stopped execution did: an earlier run of the same configuration, or another configuration with
  the same source or the same import account, also matches. Whether an edit of a value in Infrahub changes its
  source is not known.
- **A first apply that meets an existing node now stops**, where the upsert converged. The operator makes a new
  plan.
- **Every destination without grouped writes** keeps the one-at-a-time loop and `apply_planned_operation`.

## Alternatives considered

**Keep the upsert for updates only.** Rejected: the product owner's decision covers both creates and updates.

**Send `Create`, and on a "node exists" refusal read the node and send `Update`.** Rejected: the refusal would
have to be recognized from the text of Infrahub's message, which differs between 1.11.9 and 1.12.5.

**In a resume, update every node the check finds, whatever its source.** Rejected: a resume would then update a
node created outside Sync, while a first apply of the same plan stops on it.

**Keep `execute_graphql` and record the other aliases of a partly refused group as not confirmed.** Rejected: a
refused alias of 20 would leave 19 written operations unconfirmed and send them to the resume check.

## Amendments made by this record

- [ADR 0012](0012-the-convergent-upsert-is-the-replace-set-write.md) is superseded: a write is no longer one
  convergent upsert. Its finding that the server replaces a peer list is kept, now proven of `<Kind>Update`.
- [ADR 0027](0027-an-interrupted-apply-resumes-from-its-saved-position.md): a resume relies on the existence
  check and its lineage check, not on the upsert.
- [ADR 0074](0074-a-large-relationship-update-is-written-as-a-delta.md): the delta follows an `Update`, not an
  upsert.

## Amendment, 2026-12-23: a small tier is shared between the requests

With few changes, most tiers hold fewer operations than one full group. A tier of 25 updates was sent as a group
of 20 and a group of 5, so three of the five requests were not used while the apply waited for the group of 20.

- A tier with fewer than `write_batch_size × write_concurrency` creates and updates now divides them between
  at most `write_concurrency` groups. The group size is the number of creates and updates of the tier divided
  by `write_concurrency`, rounded up, and at most `write_batch_size`. A larger tier keeps full groups.
- The stored order, the wait at a change of tier, the distance limit and the saved position do not change.
- A resume keeps groups of `write_batch_size` in every tier. Its check refuses a create before the group that
  holds it is sent, so smaller groups would let more writes go out before that refusal.
- A first apply can refuse an operation while it prepares it, for example when a peer is not found. In a small
  tier, the groups before that operation are now sent; before, the operation could be in the only group of the
  tier, which was not sent. The record names what was applied, as it does for a larger tier.

A simulation that runs the grouped apply against a modelled Infrahub gives 6.4 s instead of 10.0 s for the
92 changes of tier M, and no difference for its first sync (120.5 s and 120.6 s). The simulation is
not in the repository.

## Amendment, 2026-12-31: the relationships have the form that the server takes

[ADR 0078](0078-an-import-writes-the-relationship-form-that-the-server-takes.md): Infrahub 1.12 takes a relationship of a
`<Kind>Create` or a `<Kind>Update` as its peers, and Infrahub 1.13 takes it as an object that holds the peers. Infrahub
Sync asks the server which form it takes before it writes any node. For Infrahub 1.13, it changes the relationships in
the input that `_generate_input_data` rendered, after the checks that read that input. An emptied one-peer relationship is
then sent as `{peer: null}`, and an emptied peer list as `{peers: []}`.

A create that a resume sends as `<Kind>Update` carries no owner, as every other update. The body above is unchanged. The
five private SDK calls stay the same.
