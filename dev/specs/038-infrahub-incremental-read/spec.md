# Read only the changed nodes of an Infrahub destination on a second plan

**Feature branch** `038-infrahub-incremental-read`
**Created** 2026-12-11
**Status** Draft
**Based on** `origin/feature/v3-develop`, with four commits of the large-group work applied on top:
missing peers read in pages of ids, large relationships resolved in batches, a large relationship
update written as a delta (ADR 0074), and the last changes of a value read after the comparison
(`InfrahubAdapter.read_last_changes`, `_reads_metadata`).

## Summary

An operator plans a sync into Infrahub. Every plan reads every node of every mapped kind from
Infrahub, even when few nodes changed since the previous plan. On a large Infrahub this read
dominates the plan's time and the data received.

The engine already has a warm (incremental) read: it rebuilds a kind from the previous run's
snapshot, then reads only the nodes changed since a saved cursor
(`Potenda.load_both_sides`, `apply_changed_rows` in `infrahub_sync/cache/incremental.py`). No
product entry point reaches it, and the Infrahub adapter cannot supply what it needs:

- a safe cursor, that is a starting point that guarantees the next "changed since" query
  returns every change that commits during or after this read
  (`safe_cursor_before_load`, [dev/knowledge/incremental-and-cache.md](../../knowledge/incremental-and-cache.md),
  section "Cursor safety and current reachability");
- a cursor tier other than `NONE` while the plan reads metadata (`cursor_tier_for`).

Infrahub has no query that returns its own time. The knowledge file rejects the sync machine's
clock, the HTTP `Date` header and the latest `updated_at` among returned nodes as a safe cursor.

What is needed: every part of the warm read of an Infrahub destination is ready and tested, so
that only the safe cursor is missing. Until Infrahub provides a source for it, every plan keeps
reading in full, with the same results as today. A request goes to the Infrahub team for a
query that gives the guarantee.

Decided (2026-12-11, product owner): keep full reads now, and ask the Infrahub team for a query
that returns a safe bound. The machine clock with a margin was not chosen.

Not decided by this spec:

- whether a warm plan may omit delete proposals, and how often a full read runs to find them
  (see "Decisions left open");
- which Infrahub version will provide the safe bound, and in what form. The request has not been
  sent; the answer is not known.

## Clarifications

### Session 2026-12-11

These answers were agent defaults, checked by a reviewer model on the product owner's request.
On 2026-12-11 the product owner confirmed "most of the rest" of the recommendations and named
no exception, so they are recorded as confirmed; see "Decisions made".

- Q: How does a warm plan drop nodes deleted in Infrahub? → A: on each warm plan, read only the
  node ids of each kind read warm, and drop the stored records whose Infrahub node id
  (`local_id`) is not among them. The comparison uses the node id, so a renamed node is kept.
  This read drops stale records; with a full source read, the plan then computes delete proposals (FR-017).
- Q: What happens when a changed node's identity matches another node in the store, or the kind
  had two nodes with one identity at its last full read? → A: the plan reads that kind in full,
  so the full read reports the ambiguity. A kind whose last full read recorded an ambiguity is
  not eligible for a warm read.
- Q: Where does a run say whether each kind read warm or in full? → A: in the run's log, one
  structured line per kind and side with the reason. The saved plan gains no field.
- Q: Does the service's plan read warm, or save cursors, in this spec? → A: no. Both move to
  US5. The service plans in a scratch folder that it deletes after each stage, so saved cursors
  and snapshots would not reach its next plan. Only the tests reach the warm path before US5, so
  no adapter's plans stop proposing deletes.
- Q: Does this spec send the request to the Infrahub team? → A: no. It drafts the request in
  this folder (`infrahub-request.md`); the product owner sends it.

## User scenarios and testing

Every scenario below that reads warm needs a safe cursor. No Infrahub server can provide one
today, so the tests use a test Infrahub adapter whose `safe_cursor_before_load` returns a safe
cursor (FR-012), and they call the engine's warm path directly. US1 to US4 are therefore reached
only by the tests until US5; an operator views no change before then. US5 is the only story that
depends on the Infrahub team's answer and on the product decisions on deletes.

### US1 — A second plan reads only the changed nodes (P1)

An operator runs a plan into Infrahub, then runs a second plan after a few nodes changed in
Infrahub. The destination has a safe cursor from the first plan.

1. Given a first plan that read every kind in full and saved a safe cursor and a snapshot of
   each kind that carries `local_id` and the identity mark of FR-009, when the operator runs the second plan, the plan reads from Infrahub
   only the nodes changed since the cursor, and takes the other nodes from the snapshot.
2. Given the same two plans, the second plan proposes the same creates and updates as a plan
   that read every kind in full.
3. Given a kind whose snapshot is missing, written before snapshots carried the destination
   node id (`local_id`), or without the identity mark, the plan reads that kind in full.
4. Given a configuration change that changes the schema hash, or a first plan that did not
   succeed, the plan reads every kind in full.

### US2 — The plan shows who last changed each value it updates (P1)

From Infrahub 1.7.0, a plan shows, for each value it updates, who last changed it in Infrahub
and when. Today the adapter refuses a warm read whenever it reads this metadata, because the full
read used to carry the metadata.

1. Given a warm plan that updates a value of a node taken from the snapshot, the plan shows who
   last changed that value and when, as a full plan does. It never shows "not recorded" for a
   value whose last change Infrahub holds.
2. Given a kind of built-in Infrahub nodes (for example `IpamNamespace`), the plan reads it in
   full, because only the full read marks the nodes Infrahub created itself.
3. Given any other mapped kind, the metadata read no longer forces a full read.

### US3 — A renamed or deleted Infrahub node does not leave a stale record (P1)

A person renames a node in Infrahub (its identifying values change, its node id stays), or
deletes it, between two plans.

1. Given a renamed node, the warm plan holds one record for that node, under its new identity.
   The record under the old identity is gone, so the plan does not propose to create the old
   identity again as if it were missing, or update it.
2. Given a node deleted in Infrahub, the warm plan does not hold the node's record from the
   snapshot, because the node's id is missing from the id-only read of its kind. A plan that
   would create or update that node acts as a full plan would.
3. Given a source record that maps to the deleted node, the plan proposes the same create as a
   full plan.
4. Given a renamed or deleted node that other kinds reference as a peer (for example a device's
   site), every kind that references it reads in full in that plan, so no record keeps the
   peer's old identity.
5. Given an id-only read that returns no node id while the snapshot holds records of the kind,
   the plan reads the kind in full instead of dropping every record.

### US4 — Apply after a warm plan writes the same as after a full plan (P2)

An operator applies a plan whose destination was read warm.

1. Given a warm plan and a full plan with the same operations, applying either one sends the
   same writes to Infrahub and resolves every peer to the same node id.
2. Given an operation that names a peer taken from the snapshot, apply resolves the peer.
   It does not fail because the peer was not read in this plan.

### US5 — Turn on warm reads once Infrahub gives a safe bound (P3, depends on the Infrahub team)

The Infrahub team ships a query that gives the guarantee described in FR-011. The Infrahub
adapter uses it in `safe_cursor_before_load`.

1. Given an Infrahub version with that query, and the product decisions on deletes made, the
   service's next plan of the same configuration reads warm.
2. Given an earlier Infrahub version, or a server where the query fails, the adapter returns no
   safe cursor and the plan reads in full.
3. Given the relationship results of FR-015, a kind whose relationship changes do not move
   `updated_at` on the branch the plan reads reads in full, unless Infrahub changes that behavior
   first. On a branch of Infrahub 1.11.9 and 1.12.5, removing a peer moves `updated_at` on
   neither node, so a warm read of a branch keeps the removed peer: SC-002's "same creates and
   updates as a full plan" does not hold there for a kind with a relationship of cardinality many
   until this condition is met. On main of Infrahub 1.12.5, removing a peer moves `updated_at` on
   both nodes.

### Edge cases

- **A relationship change.** A node whose only change is a relationship (a peer added or removed)
  must be returned by the "changed since" read. The test of FR-015 made its changes on a branch
  and ran on Infrahub 1.11.9 and 1.12.5 with the same result: adding a peer and a branch merge
  move `updated_at`; removing a peer, the old peer of a changed one-peer relationship, and the
  node holding a deleted or renamed peer do not. On a branch, a removed edge also moves
  `updated_at` back in time. A second check on Infrahub 1.12.5 with built-in kinds found that on
  main every change of an edge moves `updated_at` on both ends, and only a renamed peer leaves
  the node that holds it unchanged ([infrahub-request.md](infrahub-request.md)). A renamed or
  deleted peer is covered by FR-014; a removed peer on a branch is not, hence US5's third
  condition.
- **Two nodes with one mapped identity.** A full destination read records them as a destination
  identity ambiguity (`destination_identity_ambiguities`), keeps one record, and the plan reports
  it. A warm read does not record it today, and a snapshot of that read holds only one of the
  two nodes. See FR-009.
- **A node deleted and created again with the same identity.** The new node has a new node id.
  The id-only read drops the old record, and the changed-node read adds the new one; the plan
  reads the kind in full if both are held at once (FR-009).
- **A node changed during the plan's read.** The safe cursor is taken before the first kind is
  read. A change that commits during the read is returned again by the next plan's read.
- **The first plan after an upgrade.** A snapshot written by an earlier build may lack the
  destination node id; that kind reads in full once.
- **A large group.** A warm read of a group whose members changed must not read every member one
  by one; it uses the paged peer reads of the large-group commits.

## Requirements

| ID | Required behavior |
| --- | --- |
| FR-001 | With no safe cursor, every plan into Infrahub reads every kind in full and computes delete proposals (`delete_operations_computed=true`), with the same plan as before this spec. |
| FR-002 | The engine's warm path (`full_extract=False`) reads a kind of an Infrahub destination warm when the destination returns a safe cursor, a previous successful run of the same configuration and schema hash saved a cursor, and its snapshot of the kind carries `local_id` and the identity mark `unique` (FR-009). Otherwise it reads that kind in full. The service's plan (`_plan` in `service/flow.py`) keeps `full_extract=True` until US5. |
| FR-003 | Under US5 only: after a successful plan, the service keeps each side's snapshots and safe cursors (`Potenda.persist_cursors_for_run`) where its next plan of the same configuration finds them. A failed plan keeps none. Today the service plans in a scratch folder that it deletes after each stage (`service/scratch.py`), so it has no earlier run to read; this spec does not add that storage. |
| FR-004 | `InfrahubAdapter.cursor_tier_for` returns `NONE` for a kind whose full read marks built-in nodes (`_reads_metadata`), and `TIMESTAMP` for any other kind in the schema, whether or not the plan reads metadata. Its docstring and the knowledge file describe this reason. |
| FR-005 | A warm plan shows who last changed each value it updates and when, read after the comparison (`read_last_changes`), as a full plan does. |
| FR-006 | When a changed node is read warm under a new identity with the same destination node id, the store keeps one record, under the new identity. The record that holds the same destination node id under the old identity is removed. |
| FR-007 | On each warm plan, the destination reads only the node ids of each kind read warm, and the store drops each record whose Infrahub node id (`local_id`) is not among them. This read asks for node ids only, not attribute values (`list_existing_ids` reads identifier and attribute fields today, so it does not qualify as is). It drops stale records, and lets a plan with a full source read compute delete proposals (FR-017). A record is dropped only when a second read, by id, confirms that its node does not exist (`confirm_missing_local_ids`), because an offset-paged read can skip a node when another node is deleted between two pages. Ids are compared as text. The kind reads in full when the id-only read or the confirmation read fails, when the id-only read returns no id while the snapshot holds records of the kind, when it returns an id that no record of the kind carries, or when a stored or changed record has no `local_id`. |
| FR-008 | Apply after a warm plan resolves each peer to the same Infrahub node id as after a full plan. A test applies both and compares the writes. |
| FR-009 | When a node read warm has the same mapped identity as another node in the store, the plan discards the kind's warm records and reads the kind in full, so the full read records the destination identity ambiguity. A kind whose last full read recorded an ambiguity is marked in its snapshot and is not eligible for a warm read. |
| FR-010 | The run's log states, in one structured line per kind and side, whether the kind read warm or in full, and why it read in full, for example no previous run, schema changed, no snapshot, no safe cursor, built-in kind, identity ambiguity or peer changed identity. The list of reasons is fixed in `data-model.md`. The saved plan gains no field. |
| FR-011 | A drafted request to the Infrahub team, saved as `infrahub-request.md` in this spec folder, asks for a query whose answer is a safe lower bound for `node_metadata__updated_at__after`. The bound comes from the same clock that writes `updated_at`, accounts for its resolution, accounts for the exclusive `__after` boundary, and covers a change stamped before the bound that commits after it. It also asks whether Infrahub can list the nodes of a kind deleted since a bound, and which relationship changes move `updated_at` (with the results of FR-015). It is drafted first, so the product owner can send it before the rest of the work. The request records the Infrahub versions it applies to once known. |
| FR-012 | A test Infrahub adapter returns a safe cursor, so the tests of US1 to US4 run without the Infrahub query. The product Infrahub adapter returns no safe cursor until the query of FR-011 exists. |
| FR-013 | A warm read of a changed node with many peers reads its peers in pages, as a full read does, and does not send one request per peer. A test states the number of requests for a changed node with N peers. |
| FR-014 | When a warm read renames or drops a record of a kind, every kind whose records hold that kind as a peer reads in full in the same plan, whether it was read before or after. The peer kinds come from the mapping's `reference` and, for Infrahub, from the destination schema's relationships of the mapped fields, generics included (`peer_kinds_of`). A kind read in full on a warm run counts as changed when its identities moved compared with its snapshot, or when its snapshot is not marked `unique`. |
| FR-015 | An opt-in integration test (`-m integration`, on the development stack with a local Infrahub) checks that each of these changes moves `updated_at` on the nodes whose relationship changed: a peer added, a peer removed, a one-peer relationship changed, a peer deleted, a peer renamed, a branch merged. The results go into `infrahub-request.md`. |
| FR-016 | The product `InfrahubAdapter` defines no `safe_cursor_before_load`; a test checks it, so no later change turns on warm reads without US5. The test adapter of FR-012 lives under `tests/` only. |
| FR-017 | A plan that reads the source in full computes delete proposals (`delete_operations_computed=true`) when the destination store holds exactly the nodes that exist now: every destination kind read in full, or read warm with the id-only read and the confirmation read of FR-007, and no kind read warm has a relationship among its identifiers (a relationship change does not always move `updated_at`, FR-015). A destination kind without an id-only read reads in full. A plan whose source reads any kind warm computes none. A test compares the deletes of a warm destination plan with those of a full plan. |
| FR-018 | `incremental.full_resync_every` N counts plans: each run records whether each side read in full, and when the successful runs since the last plan that read both sides in full, plus one, reach N, the plan reads both sides in full, keeping its cursors so the next plan can read warm. N of 1 makes every plan full; a value below 1 turns the count off; a newer run that does not record its read modes makes the next plan full once. Each kind logs the reason `full plan due`. The configuration keeps the key's type and default (`10`). |

## Decisions made

On 2026-12-11 the product owner confirmed "most of the rest" of the recommendations and named no
exception. Each item below is recorded as confirmed on that basis; any of them can still be
changed.

- **Delete proposals on a warm plan.** A plan that reads the source in full proposes deletes when
  the destination was read warm with the id-only read of FR-007 (FR-017).
- **How often a full plan runs.** `incremental.full_resync_every` counts plans and makes every Nth
  plan read both sides in full (FR-018).
- **How the operator learns that a plan proposed no delete.** No change: with FR-017 only a plan
  with a warm source computes no deletes, and the CLI states it (`delete_operations_computed=false`).
- **If the Infrahub team declines the request, or answers after spec 031 moves the adapter.**
  Keep full reads.
- **The agent defaults of 2026-12-11.** Confirmed: an id-only read on every warm plan, a full read
  after an identity ambiguity, one log line per kind, the service on full reads until US5, and
  the request sent by the product owner.
- **Relationship changes that do not move `updated_at`.** Wait for the Infrahub team's answer to
  [opsmill/infrahub#11988](https://github.com/opsmill/infrahub/issues/11988); if Infrahub keeps
  the behavior on branches, read the affected kinds in full when a plan reads a branch (US5,
  condition 3).

## Key entities

- **Cursor.** The starting point of the next "changed since" read of one kind on one side: a tier
  (`TIMESTAMP` for Infrahub), a value, and a `safe` flag. Saved with a successful run.
- **Snapshot.** The records of one kind as a plan read them, saved with the run, with the
  destination node id of each record (`local_id`) and, on the destination side, a mark that
  says whether the read recorded a destination identity ambiguity.
- **Last change.** Who last changed a value in Infrahub and when, read for the values a plan
  updates.
- **Safe bound request.** The request to the Infrahub team of FR-011, with its status.

## Success criteria

- **SC-001** With no safe cursor, the plans of the existing plan, apply and lineage tests are
  unchanged, and every plan computes delete proposals.
- **SC-002** With the test adapter of FR-012, a second plan of 11,000 devices after 10 changed
  devices reads with their values fewer than 1 % of the nodes that the full plan reads, and
  proposes the same creates and updates as a full plan. The test counts separately the nodes
  read with values, the peers read, and the ids of the id-only read; the last two are recorded,
  with no limit. The 11,000-device run is opt-in; the unit tier runs a small size.
- **SC-003** In the warm-read tests, a renamed node and a deleted node leave no stale record, and
  every updated value shows its last change.
- **SC-004** Applying a warm plan and a full plan with the same operations sends the same writes
  to Infrahub, in 100 % of the tests that FR-008 adds.
- **SC-005** The request of FR-011 is drafted in this spec folder, ready for the product owner to
  send.

## Assumptions

- The Infrahub adapter lives in `infrahub_sync/adapters/infrahub.py` on `feature/v3-develop`.
  Spec 031 moves it to `opsmill/infrahub-sync-adapters`; if that move lands first, the adapter
  changes of this spec go there.
- Every relationship change updates `updated_at` on the nodes whose relationship changed. Only
  adding a group member on Infrahub 1.12.5 was checked live; FR-015 checks the rest on a branch,
  and `checks/updated_at_main_and_branch.py` checks them on main and on a branch. A case that
  fails is recorded in `infrahub-request.md` and keeps the affected kinds on full reads.
- How long the full destination read takes on a real Infrahub is not measured. On a simulated
  server (which answers at once), a plan of 11,000 devices received 51.4 MB before the
  last-change commit and 8.5 MB after it.
- The apply's peer resolver queries Infrahub and does not read the loaded store
  (`PeerResolver` in `infrahub_sync/adapters/infrahub.py`), so FR-008 is expected to hold
  without a change; the test confirms it.
- The engine's warm path keeps its existing checks: a missing or incomplete snapshot, a changed
  tier, an unsafe cursor or a snapshot without `local_id` makes a kind read in full.

## Out of scope

- Infrahub as a source. The Infrahub adapter does not define `list_changed_records`, so as a
  source it reads in full (knowledge file, "A warm source read reports the problems of a full
  read").
- Any safe cursor from the sync machine's clock, the HTTP `Date` header or returned timestamps.
- Infrahub's diff API (`CursorTier.INFRAHUB_DIFF`).
- Faster writes to Infrahub during apply.
- NetBox, Nautobot and other sources' warm reads.
