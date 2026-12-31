---
title: "Planned writes and apply"
---

## Planned writes and apply

<!-- Extracted from dev/specs/archive/001-plan-artifact-saved-apply on 2026-07-28 -->

> Part of: Develop > Knowledge | Related: [The saved plan artifact](plan-artifact.md), [The shared execution surface](execution-surface.md), [ADR 0002](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0002-planned-write-destination-protocol.md)

V3 writes through [saved-plan apply](plan-artifact.md). The CLI `sync` command requests a plan,
verification, and apply through the Sync API. Apply walks stored operations without recomputing a diff
or extracting either side. This page describes the destination adapter surface, peer resolution without
a comparison store, relationship writes, and delete handling.

[ADR 0014](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0014-v3-writes-through-saved-plan-apply.md)
records why the direct DiffSync write path was removed.

### The write surface

A destination that a saved plan can be applied through is a `PlannedWriteDestination` — a
`runtime_checkable` `Protocol` in `infrahub_sync/plan/write_surface.py` with exactly two members:

```python
@runtime_checkable
class PlannedWriteDestination(Protocol):
    def new_peer_resolver(self) -> PeerResolver: ...
    def apply_planned_operation(
        self, *, operation: PlannedOperation, peers: PeerResolver
    ) -> str: ...
```

The resolver factory is a member because the engine has to build a resolver without naming a concrete
adapter — that narrowing is what previously forced a `cast("InfrahubAdapter", ...)` in the apply loop,
and no cast remains.

**In v1 this surface is Infrahub-only.** `PeerResolver` is the Infrahub adapter's concrete class, so
both members name an Infrahub type and a non-Infrahub destination cannot conform statically without
importing the Infrahub adapter. The protocol is the boundary the *engine* holds — it is what keeps the
apply loop free of a concrete adapter — and not yet the boundary a second destination can implement
against. An adapter-neutral resolver type is a tracked follow-up, to be settled with the first real
second implementer.

The pre-write gate is `isinstance(destination, PlannedWriteDestination)`, run inside the same gate as
the artifact verification checks rather than as a per-operation surprise. A destination that is not one
is refused **before any write** and named. The operator can review a diff without writing or
choose a destination whose adapter implements the planned-write surface.

**What that check does and does not verify.** An `isinstance` check against a `runtime_checkable`
Protocol verifies **member presence only, never signatures**, so against a duck-typed destination it is
no stronger than the `hasattr` check it replaced. What the Protocol genuinely fixes is the **static**
boundary: `ty` verifies both call sites and the resolver factory's type, and the untyped `getattr`
dispatch and the unjustified cast are gone. Making the runtime refusal real would need an explicit
opt-in from the destination — ABC inheritance or a class-level marker — and that is an open decision, not
something this surface provides. A test asserts the limit by passing the gate with a destination whose
members carry the right names and the wrong shapes.

Only the Infrahub adapter implements the surface today. It also implements the optional
`GroupedWriteDestination` of spec 039 (`write_group_limits`, `prepare_planned_write`,
`send_planned_group`, `existing_create_ids`), which the engine uses whenever a destination has it; every
other destination keeps `apply_planned_operation` and the one-at-a-time loop (see
[The grouped apply](#the-grouped-apply)).

### Applying one operation

Spec 039 ([ADR 0075](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md))
splits the write of one operation in two methods of the Infrahub adapter:

- `prepare_planned_write` runs on the dispatching thread. It runs every check below, resolves the peers
  and renders the mutation; it sends no mutation.
- `send_planned_group` sends the rendered mutations of a group in one request, possibly on a worker
  thread (see [The grouped apply](#the-grouped-apply)).

`apply_planned_operation` stays, for the protocol and for direct callers: it prepares one operation, sends
it as a group of one and returns the destination node id.

```text
1. node_schema = client.schema.get(kind=operation.kind)
2. data        = dict(operation.payload)      # mapped fields INCLUDING the identity components
3. for ref in operation.relationships:
       ids = [peers.resolve(peer_kind=ref.peer_kind, identity=p,
                            referring_operation_id=operation.operation_id)
              for p in ref.peers]
       data[ref.field] = ids[0] if ref.cardinality == "one" else ids
4a. CREATE ONLY — COVERAGE: the operation's identity names every human-friendly-ID
       component of the kind, or, for a kind declaring none, covers a uniqueness
       constraint            → UnkeyedCreateRefusedError
4b. CREATE ONLY — DIAGNOSTIC (AD051): every one of those components arrives with a
       USABLE value  → UnaccountedIdentityComponentError, naming the component
5.  node = client.create(kind=..., data=generate_payload_create(...))   # built as NEW
5b. UPDATE, or a create a resume found: node.id = the destination id   # never in `data`
6.  render <Kind>Create for a create, <Kind>Update for an update, from
       node._generate_input_data(exclude_hfid=True) and node._generate_mutation_query()
6b. INFRAHUB 1.13: put the peers of each rendered relationship under `peer` or `peers`,
       and on a create give each relationship the named owner in `owners`
7.  send it as one aliased mutation (m0, m1, ...) of its group's request   # the ONLY write,
       followed by the delta of ADR 0074 after a confirmed Update
7b. UPDATE: a NODE_NOT_FOUND + http_status 404 error for its alias → StaleDestinationIdError
8.  peers.remember(operation.kind, operation.identity, node_id)   # after the group's answer
```

Both refusals at 4 happen **before** `client.create`, so a refused operation is proven to have
attempted no destination mutation. They are different questions and stay different mechanisms:
coverage is about the plan, and AD051 is the only check that can say *which* component is missing.

Both are **creates only**. A create is matched by the destination on the human-friendly-ID
components it carries, so their completeness is a condition of the write. An update is keyed by
its recorded id — the server is told exactly which object to write — so it may omit, blank or
fail to resolve a component and still land on the object it means.

A create is sent as `<Kind>Create` and an update as `<Kind>Update`; no write is an upsert. Neither routes
through a destination load, which apply must not perform. The node is built as new for both, so the SDK
does not render `null` for an unmapped optional one-peer relationship (ADR 0012, spec 039 D3).

An update is keyed by the destination `id` recorded for it at plan time; a create carries none. The
server checks a create's human-friendly-ID components in its payload against the existing nodes and
refuses a duplicate, and a resume reads the same key before it sends a create, which is why step 4
proves they are all there. There is no step reading the SDK's private pre-save render: that gate is retired
(ADR 0013) because on newer SDK versions it reported an `hfid` the issued mutation did not carry.

**A create whose node already exists stops the apply.** Before spec 039 the upsert converged such a
create onto the existing node. Now Infrahub refuses the `<Kind>Create` (HTTP status 422, with the code
`UNDEFINED_ERROR` on Infrahub 1.11.9 and `UNIQUENESS_VIOLATION` on 1.12.5), the apply stops and names the
operation with Infrahub's message, and the operator makes a new plan, which records the node as an
update. This happens in a first apply when the node was created outside Sync after the plan, or by an
earlier run that failed. A resume checks each create before it writes it (see
[The resume's existence check](#the-resumes-existence-check)).

An update whose target was deleted out-of-band **no longer materializes as a create**. It carries that
object's recorded id, the destination answers `NODE_NOT_FOUND` with `extensions.http_status` 404 and
creates nothing, and the apply raises `StaleDestinationIdError` asking for a fresh `plan`. Both halves
of that signature are required, in one error: the code alone does not prove the id path ran, and the
refusal claims the write never happened.

#### A create is keyed by the destination kind's human-friendly ID

This is the single most misread part of the path, so it is worth stating plainly: what keys a **create**
is the **destination schema's** `human_friendly_id`, not the source configuration's
`identifiers`. An update is keyed by the destination `id` recorded for it and is not subject to this
section. No `hfid` key is rendered on the wire for either: the SDK sets `data["id"]` when the node
carries one, and the server checks a create's uniqueness on the components in `data` (ADR 0013,
ADR 0075).

The two are not the same question and do not have the same answer. On the example NetBox configuration,
**ten** mapping entries carry a reference inside their `identifiers` — a configuration-side figure — while
the number of destination kinds whose *write key* crosses a relationship is **five**
(`InterfacePhysical`, `InterfaceVirtual`, `InterfaceLag`, `IpamPrefix`, `IpamIPAddress`). A magnitude for
a keying risk read off the configuration instead of the destination schema was wrong by a factor of two,
was cited by four decisions, and survived three rounds of critique before live data exposed it. When you
need to know how a kind is keyed, read the destination schema.

Two checks protect a create's key, and they check different things:

- **Step 4a is coverage**, read from the operation's `identity` alone: every component's mapping field
  must be named there, or — for a kind declaring no human-friendly ID — the identity must cover a
  declared uniqueness constraint. It is a question about the plan, and it is answered before any value
  is examined.
- **Step 4b is the diagnostic (AD051).** A direct component (`<attr>` or `<attr>__value`) must be
  present in `data` with a **usable** value: absent, empty and whitespace-only all key nothing, while
  `0` and `False` are values the destination matches on perfectly well. A relationship-crossing
  component (`<rel>__<attr>__value`) must have `<rel>` present in `data` **and** `<attr>` supplied,
  usably, by the operation's nested `{peer_kind, identity}` for `<rel>`. An unaccounted-for component
  raises, naming the kind and the component. "Resolves against the create data" is not implementable:
  by this step a relationship-crossing component's slot in `data` holds a resolved node-id string, and
  no attribute can be read out of a node id — which is why the value comes from the peer identity.
- **There used to be a third check, on the SDK's private pre-save render.** It is gone
  ([ADR 0013](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0013-writes-are-keyed-by-recorded-id-and-complete-hfid.md)). On infrahub-sdk
  1.23.2 that render reports an `hfid` the issued mutation does not carry, so it passed writes that
  were unkeyed on the wire, and it refused relationship-crossing kinds the server converges. No
  product code checks a write against that render. The write path still renders each mutation
  through two private SDK methods, `_generate_input_data(exclude_hfid=True)` and
  `_generate_mutation_query()` (step 6).

#### How each action is keyed

The two actions are keyed differently, and the asymmetry is the point: an update can be keyed by
something the plan recorded, and a create cannot.

**An update carries the destination `id`** recorded for it at plan time (plan format 3). Apply sets it
on the node before the render; the SDK writes `data["id"] = self.id` when the node carries one, so the
`<Kind>Update` names that exact object. The id is never put into the `data` mapping handed to `client.create`, where it
would render as the attribute-shaped `id: {}` and key nothing. An id the destination cannot find comes
back as `NODE_NOT_FOUND` / `extensions.http_status` 404 with nothing written, raised as
`StaleDestinationIdError` and recorded as not-written.

Because an id keys anything, kinds with no human-friendly ID are fully supported for updates, and a
rename that changes the destination's human-friendly ID still updates the object it means.

**A create has no id**, so the server matches it on the human-friendly-ID components its payload
carries. A payload missing one component does **not** match: the server answers `ok: true` and creates
a second object, which nothing downstream can detect. Planning therefore proves the key rather than
warning about it, and refuses with `UnkeyedCreateRefusedError` when it cannot:

- every component's mapping field must be named by the operation's `identity` — a component resolvable
  from the payload but absent from identity still refuses, because identity is what the plan proves the
  write on and what a reviewer reads;
- each covered component must carry a usable value, proven through the peer's own identity where the
  component crosses a relationship;
- a kind declaring **no** human-friendly ID is allowed only where a declared uniqueness constraint is
  fully covered by the identity — the destination refuses the duplicate there (transport 200,
  `extensions.http_status` 422) — and refused otherwise, because it would duplicate on every write.

The selected key must also be writable. A read-only, server-allocated attribute such as
`rule_id` cannot recreate the source value during a create, even when it appears in the
human-friendly ID. Validation names the unusable components before extraction, and the
destination checks again before mutation. Map and select every component of an independent
writable uniqueness constraint to use a computed or read-only display ID safely. Registered
apply compares the bound schema fingerprint, including attribute writability, before writing.
This changes the fingerprint for existing saved plans, so review and save a new plan after
upgrading before you apply it.

The fingerprint also covers the choices of each mapped Dropdown attribute, because the plan
checks each mapped Dropdown value against them. A change to the choices in Infrahub after the
plan makes apply refuse with `PlanSchemaChangedError`, and the team plans again.

Several creates sharing a destination human-friendly ID, a unique attribute (including an
inherited one), or a uniqueness constraint form an identity group. Since spec 007 the plan does
not refuse the group: the problem pass records one `destination_identity_collision` problem and
leaves every record of the group out of the plan (ADR 0020). The write surface still refuses
such creates as `DestinationIdentityCollisionError`, naming the colliding rule. Applying those creates could converge distinct source
objects onto one destination object. A unique attribute inherited from the same generic also
refuses matching creates of different kinds. Updates are excluded, since each is keyed by its
recorded destination id. The saved-plan apply gate checks these create-versus-create rules
before its first write.

Planning also compares each create's human-friendly ID against every loaded source record
of that kind. This includes unchanged records restored from the previous run's cache and
records represented by updates. When a distinct source identity projects onto the same
destination match key as a create, including paths through nested peer identities, the plan
records an `identities_merge_in_destination` problem and leaves those records out.
Alternative uniqueness constraints do not replace the
human-friendly ID used to match a create. An update-only plan continues to use recorded
destination ids.

A source record with no value for a match component cannot prove a collision; planning
warns and skips that record in the population comparison. An unchanged record whose
identity peer cannot be resolved in the source store also warns and is skipped.
Planned operations still require resolved peers. The separate checks for an
under-keyed create still apply. Infrahub creates require the cached destination schema,
and identity checks run even when no plan artifact directory was supplied. A call
that plans for Infrahub must supply the parsed configuration; otherwise planning
raises `PlanVerificationError`. Other destinations skip artifact derivation when no
artifact directory or run id is supplied. The product run factory supplies all three.

The write surface repeats the under-keyed-create checks before `client.create`.
Apply also repeats the create-versus-create collision checks, but it does not load the
source population or repeat the create-versus-update comparison. Those comparisons run
only during planning; a hand-built artifact does not receive them at apply time.

The population comparison adds work proportional to the loaded records of each kind
that has a create and a human-friendly ID. It resolves each record's identity and stores
its projected match key for comparison, so its time and temporary memory grow with the
population being checked.

Explicit `hfid` rendering is deliberately **not** reintroduced: the render uses
`_generate_input_data(exclude_hfid=True)`, as the upsert did, and the server checks a create's
uniqueness on its complete components anyway, so rendering it would assert a key the wire does not carry.

The guarantee is stated per operation: a create refused by either check is refused while it is
prepared, before its group is sent, so it makes zero mutation calls. No group is sent after it; the
groups already in flight finish. Operations applied before it stay written, the
apply record reports them, and the refused operation is recorded as having written nothing rather than
as a possible partial write.

#### Source, owner and protection of a write

Before the first write, the engine calls `InfrahubAdapter.resolve_lineage(saved_plan=manifest)`.
It reads the import account, which is the account that owns the API token, and looks up the node
that each `source` and `owner` setting names. It refuses the apply before it writes any node when:

- the saved plan records no import account (`PlanLineageMissingError`);
- the import account differs from the one the plan recorded (`ImportAccountMismatchError`, which
  names both accounts);
- a named node does not exist (`NamedLineageNodeNotFoundError`);
- the server does not say in which form it takes a relationship (`RelationshipInputUnreadableError`, see
  [The form of a relationship](#the-form-of-a-relationship)).

A setting that breaks a rule, such as a repository as the owner, is refused earlier, when the destination
adapter is built (`InfrahubLineageSettingsError`). The run records it as `lineage_refused`, with its cause
and next action, as the first three refusals of this list.

A planned write attempted before this call is refused (`LineageNotResolvedError`), so no value is
written without a source.

Each write then carries these properties on every attribute and relationship edge:

| Property | Create | Update |
|---|---|---|
| `source` | The import account, or the named source | The same |
| `owner` | The named owner, when the sync configuration names one | Not sent |
| `is_protected` | `true` when `protect` is on; otherwise the key is not sent | The same |

An update sends no owner, so the owner of an attribute, and of an edge that stays, never changes,
including an empty one. For a peer that an update adds, or that replaces the peer of a one-peer
relationship, the owners of the relationship apply on Infrahub 1.13, where an owner belongs to a whole
relationship. On Infrahub 1.12 its edge has no owner. A create that a resume sends as
`<Kind>Update` is an update here.

`clear_lineage_on_pool_edges` then removes all three properties from an edge whose input carries
`from_pool`, so a resource pool stays the source of an edge it allocates. No current write path
allocates from a pool.

[ADR 0031](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0031-an-import-writes-as-the-account-of-its-token.md)
records why, and [ADR 0078](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0078-an-import-writes-the-relationship-form-that-the-server-takes.md)
why an update sends no owner.

#### The form of a relationship

Infrahub 1.12 and the next release, 1.13, take the relationships of a `<Kind>Create` and a
`<Kind>Update` in different forms, and each refuses the form of the other:

| Relationship | Infrahub 1.12 | Infrahub 1.13 |
|---|---|---|
| Cardinality one | `site: {id: "..."}` | `site: {peer: {id: "..."}, owners: [...]}` |
| Cardinality one, emptied by an update | `site: null` | `site: {peer: null}` |
| Cardinality many | `tags: [{id: "..."}]` | `tags: {peers: [{id: "..."}], owners: [...]}` |

`owners` is sent only by a create, and only when the sync configuration names an owner.
`RelationshipAdd` and `RelationshipRemove` have the same form on both versions.

`infrahub_sync/infrahub_relationship_input.py` holds the question and the change of the form.

- **The question.** The last read of `resolve_lineage` calls `takes_relationship_objects`, once at the
  start of a plan and once at the start of an apply. It sends one introspection query for the type of
  `members` in `CoreStandardGroupCreateInput`: an input object means the 1.13 form, and a list the 1.12
  form. Any other answer raises `RelationshipInputUnreadableError`, and an error of the request
  propagates. Both stop the plan or the apply before it writes any node. For the unreadable answer, the run
  records the failure type `destination_schema_unavailable`, the message of the error as the cause, and
  its next action (`infrahub_sync/service/failure_cause.py`).
- **The answer.** `ResolvedLineage.relationship_objects` holds it for the plan or the apply that asked.
  No plan records it, because a team can upgrade the server between the plan and the apply.
- **The change.** The SDK renders the 1.12 form. The checks that read the rendered input, such as the
  check of an emptied one-peer relationship, therefore read that form on both versions. As its last step,
  `prepare_planned_write` calls `relationship_objects`, which puts the peers of each relationship under
  `peer` or `peers`.
- **The owner of a create for 1.13.** `owners_of_written_fields` replaces `owner` by `owners` on each
  attribute, removes the owner from each peer, and sets `owners` on each relationship. An attribute whose
  value is null gets no owner on either version. A relationship with a peer from a resource pool gets none.

`close_proposed_change` (`infrahub_sync/service/branch_review.py`) asks the same question before a
scheduled run with branch review writes the comment on an earlier Proposed Change that is open. When the
answer cannot be read, it writes neither the comment nor the closed state and raises
`ProposedChangeCloseFailedError`.

### Peer resolution

An apply cannot use the comparison store — that is exactly the dependency a saved-plan apply cannot
satisfy — so peers are resolved through a `PeerResolver` the destination builds for one apply.

```python
class PeerResolver:
    def resolve(self, *, peer_kind: str, identity: dict[str, Any],
                referring_operation_id: str) -> str: ...
    def remember(self, kind: str, identity: dict[str, Any], node_id: str) -> None: ...
```

| Property | Rule |
|---|---|
| Lifetime | One apply. Created at its start, discarded with it, never persisted |
| Key | `(kind, canonical_identity(identity))` — the same canonical form the operation identifier hashes |
| Population | From each completed create/update, so an operation's own result resolves later operations that refer to it |
| Miss | Queries the destination and memoizes the **successful** result |
| Negative caching | **Never.** A failed lookup is not cached, so a later reference re-attempts resolution |
| Comparison store | Never read, neither `client.store` nor the DiffSync store |

`resolve` is the one declared entry point; there is no `resolve_one` / `resolve_many`. The
cardinality distinction is the **caller's** to make from `ref.cardinality`, because the resolver maps one
peer identity to one destination id and knows nothing about the shape of the field it is resolving for.
Passing `referring_operation_id` on every call is what lets a miss name the referring operation.

The destination query is built from the destination schema's own `human_friendly_id` component paths,
which the adapter already caches wholesale:

| HFID component path | Value taken from | Filter kwarg |
|---|---|---|
| `<attr>__value` | the peer identity's scalar under `<attr>` | `<attr>__value=<v>` |
| `<rel>__<attr>__value` | the nested `{peer_kind, identity}` the peer identity records under `<rel>`, read at `identity[<attr>]` | `<rel>__<attr>__value=<v>` |

The result count drives three arms: exactly one returns the node id and memoizes; **zero** raises
`PeerNotFoundError`; **more than one** raises `PeerAmbiguousError`. Both name the peer kind, the peer
identity, the referring operation and the operator's next action, and both fail the run. Neither is ever
a silent skip — a dropped relationship makes the applied set differ from the reviewed set exactly as a
dropped operation does, and unlike a skipped delete it is not a designed limitation. For a
kind whose HFID does not cover its plan identity, the documented fallback is to resolve the reference
component's own peer first and filter on `<rel>__ids`.

These two refusals belong to **this resolver only**. Destination loading resolves peer nodes
from the SDK store. If the store misses or holds an incomplete node, it can call `client.get`
to fetch the peer.

Dependency-tier ordering guarantees a peer is written before anything referring to it, but only for
references the dependency graph carries. Three cases it cannot express — a self-reference, a reference
reachable only through an optional edge dropped to break a cycle, and any reference under an explicit
`order:`, which yields no tiers at all — may leave a peer unresolved at apply, where the zero-match arm
governs. The qualification is safe precisely because the miss is loud.

### Cardinality-one nulls

A create omits a null optional cardinality-one relationship, so the node is created without a
peer. On an update, plan format 5 records an emptied relationship as a one-peer reference with no
peer when the destination node holds a peer, the source holds none, the destination schema does
not require the field, and no configured filter removed the source's peer
([The saved plan artifact](plan-artifact.md#an-emptied-one-peer-relationship)). Planned apply writes
it as `<field>: null` (Infrahub 1.12) or `<field>: {peer: null}` (Infrahub 1.13) in the one
`<Kind>Update` of the operation, and no warning is logged. A plan of format 4 cannot record an emptied
relationship, so applying it leaves that relationship as it is.

A null mandatory cardinality-one relationship is never meaningful. Planned apply refuses it with
`NullRelationshipValueError` before SDK rendering or any destination mutation, rather than allowing the
SDK to turn Python `None` into a relationship id.

### Cardinality-many is an enforced replace-set

The destination ends holding exactly the peers the plan names. The `<Kind>Update` of step 7 is what
does it (the live test of spec 039, T004, proved on Infrahub 1.11.9 and 1.12.5 that it replaces a list, as
ADR 0012 proved of the upsert): it carries each cardinality-many relationship as the plan's resolved peer list. An update whose current peers were read leaves those relationships out of its
`Update`, except one with an edge allocated from a resource pool, and writes them as the delta of
ADR 0074 after it.

**Surplus-peer removal is the server's replace semantics, not something the client can express one
peer at a time.** The SDK renders the **complete** reduced peer list the plan names — `[{id: …}, …]` —
and that list *is* the replacement signal: the destination removes every peer absent from it. What
never reaches the wire is an explicit per-peer removal directive, so an omitted peer means "remove
this one", never "leave this one alone" — an adapter that treats peer omission as irrelevant keeps
surplus peers silently. A fetch-and-reconcile round trip before the write would therefore decide
nothing: if the destination's `Update` mutation replaces the list, the written list is the new set with
or without it; if it merged, no in-process reconciliation could remove a peer either. The semantics
are pinned by a live shrink test rather than hedged in code.

See [ADR 0012](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0012-the-convergent-upsert-is-the-replace-set-write.md), superseded by ADR 0075, for why the second,
targeted relationship write this path used to make was deleted; it carries the link to the record
of the forms that came before it. An update whose current peers were read writes the delta of ADR 0074
instead, after its `Update`.

`peers: []` under `cardinality: "many"` means "empty the set", and the `Update` carries `[]` for it, or
`{peers: []}` for Infrahub 1.13. The observable throughout is the **issued destination write carrying
the plan's peer list** — not the manager's in-memory state and not a mocked adapter call.

### The apply loop

The order of the first four steps is load-bearing: **require `plan/`, read once, verify those bytes,
then parse them.**

```text
1. require_plan_directory(run_dir) — settled FIRST, so a run in the pre-existing row format
   keeps FR-019's own verdict instead of arriving as an unparseable manifest
2. read the artifact's bytes ONCE. Verification, the parse and the loop all consume that one
   RawPlanArtifact; a second read is what let files replaced mid-apply execute unverified
   (DBR-006, DBA-004)
3. verify THOSE bytes + isinstance(destination, PlannedWriteDestination) → refuse before any write
4. parse them; classify v1 / torn / unrecognized version.
   An action outside ACTIONS is refused HERE, before any write → run state failed
4b. refuse a format the current version cannot APPLY → PlanFormatApplyUnsupportedError.
   AFTER the parse, so a torn format-2 artifact still reports as torn rather than merely
   old; BEFORE the resolver and the loop, so nothing is dispatched. A format-2 update
   records no destination id and so cannot be keyed; the plan stays readable and
   reviewable, and the message asks for a fresh `plan`
5. peers = destination.new_peer_resolver()
6. applied: list[str] = []   ;   skipped_deletes: list[str] = []      # both ORDERED
7. for operation in stored order:
       delete            → record the identifier and continue, never dispatched
       peer/destination failure → attach the PARTIAL record — including this operation's id
                                  under failed_operation — to the error, name the next
                                  action, STOP
       otherwise         → applied.append(operation.operation_id)
8. AFTER the loop, on a COMPLETED apply, check the knowability invariant
9. if skipped_deletes: one warning naming the count
10. RETURN the record; apply_plan writes no run file
```

**Verification precedes the parse**, and not the other way round, because FR-009 requires the
format-version gate's message to state that the remaining four checks were not evaluated, and requires a
tear co-occurring with a `config_version` or `source_snapshot` mismatch to report every failure rather
than only the tear. Parsing first raises the parser's single-condition refusal, and neither obligation
can then be met. The parse still runs **before the loop**, so an unrecognized `action` is refused before
any destination write (FR-017, AD055).

Stored order is executed exactly. `applied` is an ordered sequence, so "the last operation reported as
applied" is its final element rather than a separate field. An empty plan applies as a successful no-op —
but verification still runs first.

**One writer owns the run file.** `apply_plan` returns its record and writes nothing; the CLI merges it
into `run_file.summary` and saves. `RunFile.save()` writes the whole payload with no merge, and the CLI
builds its instance with an empty summary and saves after the apply returns, so two writers means the
engine's keys are deleted. A mid-apply rejection carries its **partial** record on the raised error so
the CLI can merge it before recording `failed`. That partial record is best-effort and explicitly not
required to survive abnormal process termination.

The merged summary keys are `applied_operations`, `skipped_delete_operations`,
`skipped_delete_count`, `failed_operation`, `failed_operation_wrote`,
`may_have_partially_written`, and, since spec 039, `failed_operations`, `unconfirmed_operations` and
`last_sent_position`. All nine are always written: "nothing was applied" and "nothing failed"
have to be readable from the run rather than inferred from an absent key.

The loop above is the one-at-a-time loop, which a destination without grouped writes uses. The
Infrahub destination is applied by the grouped loop (see [The grouped apply](#the-grouped-apply)), at
every setting. A destination rejection or transport failure stops the apply. What was written stays
written; there is no rollback.

**And the failing operation may itself have written part of its change — unless it is proven not to
have.** An operation is one destination mutation, and one mutation can still commit remotely before
its response, or the transport carrying it, fails; that leaves the destination changed by an
operation in neither `applied_operations` nor `skipped_delete_operations`. The record names it under
`failed_operation` and reports `may_have_partially_written`, and the engine's error message says the
same in words. The marker is deliberately "may": the engine learns that the call raised, never how
far it got, and a marker that understated the writes would be the one an operator could not recover
from by reading the run. Applying the same plan again does not recover it since spec 039: a create that
was written is refused as a create of an existing node. The operator inspects the destination and makes a
new plan, or resumes the run, whose existence check covers the creates (see
[The resume's existence check](#the-resumes-existence-check)). The engine's message never advises applying
the same plan again.

`failed_operation_wrote` is the exception, and it carries exactly one claim: `None` means the reach
is unknown — what every failure meant before it existed — and `False` means the operation is **proven**
to have written nothing. Only these may claim it:

- Any failure while the operation is prepared, before its group's request: preparation only reads,
  so it attempted no mutation at all. Examples are `UnkeyedCreateRefusedError`,
  `UnaccountedIdentityComponentError`, `NullRelationshipValueError`, `PeerNotFoundError`,
  `PeerAmbiguousError`, and the refusals of the resume's existence check, `CreateNodeExistsError`,
  `CreateKeyAmbiguousError` and `CreateKeyUnfilterableError`.
- `StaleDestinationIdError` carries the destination's own not-found for an `<Kind>Update` by id, a
  path that creates nothing.
- `WriteRequestShedError`: Infrahub answered every send of the group with a shed HTTP 429, which it
  writes before any handler runs. A shed answer to an ADR 0074 delta sent after a confirmed `Update`
  does not claim it: the node was written, so `wrote` is `None`.
- An HTTP 401 or 403 that Infrahub answered with its own error envelope, before it ran the query.
- A write not sent because the apply stopped (`sent = False`).

`True` is never set: an operation that failed *after* dispatching is precisely the case that cannot be known.

`may_have_partially_written` is then `failed_operation is not None and failed_operation_wrote is not
False`, or, with groups, any refused operation whose `wrote` is not `False` or any unconfirmed
operation. The engine's message drops the partial-write sentence for a proven-not-written refusal, and the
service boundary settles such a run as `failed` rather than `interrupted`/`ambiguous`, so it does not
set `reconciliation_required`. The claim is scoped to the **failing operation** and says nothing
about the plan: operations applied before it stay written and are listed in `applied_operations`,
and the apply stops there, so the destination is not as the plan describes it. What goes away is
the *uncertainty* — reporting an operation that provably did nothing as possibly partial was
sending operators to reconcile it (S6).

`may_have_partially_written` is derived from the two stored fields rather than stored beside them, as
`skipped_delete_count` is derived from `skipped_delete_operations`: on the record that is the only
account of what an apply did, a second source of truth is a state that can contradict itself. The
service boundary resolves the record once, from the failure it is describing, and reads its verdict and
its evidence from that same record for the same reason.

#### The grouped apply

`Potenda.apply_plan` calls `apply_in_groups` (`infrahub_sync/potenda/grouped_apply.py`) whenever the
destination is a `GroupedWriteDestination` (`infrahub_sync/plan/write_surface.py`), at every setting.
Its limits are the destination settings `write_batch_size` and `write_concurrency`, 20 and 5 by default, the
product owner's decision of 2026-12-15 ([ADR 0075](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md)).
At 1 and 1 each group holds one operation and the next request is sent after the previous answer.

**Forming groups.** The engine walks the stored order on the dispatching thread:

- a recorded delete is recorded as skipped and does not close a group;
- a group closes at the group size of its tier, at a change of tier, before an operation sent alone,
  and before an operation that refers to a peer that the open group or a group in flight writes;
- the group size is `write_batch_size`. In a tier with fewer than `write_batch_size × write_concurrency`
  creates and updates, it is their number divided by `write_concurrency`, rounded up, so that the tier uses
  more of the request places: 25 updates are sent as 5 requests of 5, not as one of 20 and one of 5, and
  6 updates as 3 requests of 2. A resume keeps `write_batch_size` in every tier: its check refuses a create
  before the group that holds it is sent, so smaller groups would let more writes go out before that refusal;
- at a change of tier, and before an operation whose peer a group in flight writes, the engine waits until
  every group in flight is answered, because an operation's peers are resolved when it joins a group;
- an operation with a relationship of 10 or more peers to resolve is sent alone;
- a group is not submitted while `write_concurrency` groups are in flight, nor when it would put more than
  `write_batch_size × write_concurrency` creates and updates between the first operation not yet answered
  and the last operation sent.

**Threads.** Only `send_planned_group` runs on the worker threads (a `ThreadPoolExecutor` of
`write_concurrency` threads). Everything else runs on the dispatching thread: the preparation with its peer
reads, `ownership.before_operation()` and `should_stop()` once before each group, `peers.remember`, the
progress calls and the record. `committed` is reported for the contiguous prefix of applied positions, in
stored order, so a saved position never runs ahead of a commit.

**One request for each group.** `send_planned_group` sends one request with one aliased mutation for each
operation (`m0`, `m1`, ...), as a raw request through a second SDK client whose resend after HTTP 429 is
off. It reads the answer's `data` and `errors` together:

- an alias whose `data` holds its node's id is applied, also when another alias was refused;
- an alias that an error names (`path[0]`) is refused, with Infrahub's message;
- an alias with neither is not confirmed. A timeout, a lost connection, a body that is not JSON, or an
  HTTP 429 without the header `X-Infrahub-Admission: shed` leaves every write of the group not confirmed.

Then it sends the ADR 0074 delta of each confirmed `Update`, one page per request.

**HTTP 429.** Only an answer with `X-Infrahub-Admission: shed` is sent again: Infrahub writes it before any
handler runs. The wait is the answer's `Retry-After`, at most `rate_limit_backoff_max`, or the backoff from
`rate_limit_backoff_base`; at most `rate_limit_max_retries` resends (the setting, else
`INFRAHUB_RATE_LIMIT_MAX_RETRIES`, else 30). A group can therefore wait 30 × 60 s = 1,800 s at the defaults.
When the resends are used up, the group is refused with `wrote = False` (`WriteRequestShedError`). A
mutation is never sent again after any other failure, except the next case.

**A transient database error** (the product owner's decision of 2026-12-15, ADR 0075). An alias refused with
exactly one error whose code is `UNDEFINED_ERROR` and whose message is that of a Neo4j transient error class
(`_TRANSIENT_DATABASE_MESSAGES` in `infrahub_sync/adapters/infrahub.py`; today only
`Neo.TransientError.Transaction.Outdated`) is sent again alone, as the same `<Kind>Create` or `<Kind>Update`,
at most 3 times (`TRANSIENT_RESEND_LIMIT`), after a `stop.wait` of up to 0.5 s, 1 s, then 2 s. Infrahub's
answer carries no Neo4j code, so the message is the only sign of the class. The write's transaction was rolled
back, so it wrote nothing. A write of a kind that inherits `CoreGroup` or `CoreThread`, one that sets
`profiles` and one with a pool edge are not sent again (`PreparedWrite.transient_resend` is false), because
Infrahub reads or writes the database again after their transaction. A write still refused keeps `wrote =
None`; the record and the end line count the resends (`transient_resends`). An error of a whole-request HTTP
5xx answer names no alias and is never read as one.

**The stop signal.** After an operational failure of a group, or when `should_stop()` is true, the engine
submits no new group and lets the groups in flight finish, with their resends and delta pages. On a lost
write lock, an interrupt or a defect, it cancels the queued groups and sets the stop signal, a
`threading.Event` that each worker thread reads before every request it sends; a wait before a resend is
`stop.wait(delay)`. A group whose request the signal held back is refused with `wrote = False`, and an
`Update` whose delta pages it cut short is not confirmed. In every case the engine returns or raises only
after every running group returned, so the write lock is released only after the last request of the
execution was answered or timed out. When the stop signal is set, that wait is at most one request, 60 s, for
each running thread. After an operational failure or `should_stop()`, the signal is not set, so the running
groups finish their resends and delta pages, which can last up to the 1,800 s of a group after HTTP 429.

**The record.** `failed_operations` lists each refused operation with `wrote` and Infrahub's message;
`unconfirmed_operations` each operation sent whose outcome is not known; `last_sent_position` the highest
plan position sent. `failed_operation` names the first of these in plan order. At the end, successful or
not, one log line gives the run id, the number of groups, the limits and the counts of applied, failed and
unconfirmed operations, never a value or a message of Infrahub.

#### The pre-write gate

Steps 3 to 4b of the list above, the check of every planned Infrahub field and the resolution of the
import account are one method, `Potenda.check_plan`. `apply_plan` reads the plan once, calls the
gate and then runs the loop on the parsed plan the gate returned. The gate proves no write
ownership and calls no write method of the destination, so the service's `verify` stage calls the
same gate to report whether the plan would apply now.
[ADR 0036](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0036-verify-runs-every-pre-write-check-of-apply-through-one-shared-gate.md)
records why.

- `check_plan` returns a `PlanCheck`: the parsed plan and the names of the checks that passed. The
  names come from `PreWriteCheck` in `infrahub_sync/plan/models.py`, which also fixes the order in
  which they are reported.
- A check that does not apply to the destination is left out of the result, not reported as
  passed: `planned_fields` outside Infrahub, and `lineage` for a destination that records none.
- `expected_checksum=None` skips only the comparison with the operator's checksum. `verify` passes
  none; `apply` passes the checksum of the request.
- `PlanApplier.check_plan` in `infrahub_sync/utils.py` checks the destination URL and branch the
  plan recorded, then calls the engine's gate.
- `apply_plan` checks the confirmation of left-out records after the gate, so `verify` does not
  run that check.

To add a pre-write check, add it to the gate and to `PreWriteCheck`. Both `verify` and `apply` then
run it.

#### The operational exception boundary

Only an **operational** failure is reported as a destination refusal. `OPERATIONAL_APPLY_FAILURES`
in `infrahub_sync/potenda/__init__.py` is the list, and it has three members: the `PlanArtifactError`
taxonomy the write surface raises deliberately (a peer matching nothing or many, an unaccounted
identity component, a create that cannot be proven keyed, a stale recorded id),
`SkippedDeleteOperation`, and `infrahub_sdk.exceptions.Error`
— the destination library's own base, and therefore its transport, authentication, GraphQL and
object-validation rejections.

For a destination other than Infrahub, `_operational_apply_failures` adds
`EXTERNAL_DESTINATION_HTTP_FAILURES`: the errors of a write that the destination refused
(`requests.HTTPError`, `httpx.HTTPStatusError`), of a connection that failed
(`requests.ConnectionError`, `httpx.NetworkError`) and of a destination that did not answer in time
(`requests.Timeout`, `httpx.TimeoutException`). An error of a request that could not be sent, such
as an invalid address, a missing scheme, an invalid header or a body that is not JSON, is a defect
for every destination. A run with no configured destination name writes to Infrahub.

Anything else is a **defect**: a `TypeError` from the adapter's own schema-type guard, an
`AttributeError` or `KeyError` after an SDK shape change, a stray `AssertionError`. Wrapping one in
`OperationApplyFailedError` tells the operator to repair a destination that is working and re-plan a
plan that is fine, and hides the traceback that is the only diagnosis of the real fault — so it
propagates **unchanged**, with the partial record attached as an `apply_record` attribute. The CLI's
generic arm persists that record, logs one line saying this is a defect rather than a refusal, and
re-raises so the traceback still reaches the operator. Its interrupt arm records the same way and
logs nothing: an interrupt is neither a defect nor a refusal.

The boundary is deliberately narrow rather than generous. For the Infrahub destination, an `httpx`
error the SDK failed to translate escapes as a defect instead of being wrapped on suspicion, because a defect labelled as a
destination refusal is the more expensive mistake — the run records what was written either way.

### The progress marker and resume

An apply that the service runs saves a **progress marker**: the position, in the plan's stored order,
of the last operation it committed. A resume applies the rest of the same saved plan on the same run,
starting after that position. [ADR 0027](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0027-an-interrupted-apply-resumes-from-its-saved-position.md)
records why; it partly supersedes ADR 0010's "an uncertain run is terminal". The progress marker is
not the `may_have_partially_written` flag above: that flag describes the failing operation, and the
progress marker describes every operation before it.

The engine stays free of the store. `Potenda.apply_plan` takes two optional keywords:

- `progress: ApplyProgressObserver | None` (`infrahub_sync/potenda/apply_progress.py`). The engine
  calls `committed(index, operation)` only after the destination call for that operation returned and
  the identifier was appended to `applied`, so a reported position is never ahead of a commit. It
  calls `kind_finished(index)` when the next operation's kind differs and after the last operation.
  The stored order sorts by tier and then by operation ID, a hash, so the kinds of one tier
  interleave and a change of kind can follow nearly every operation. It calls `stopped(index)` when the apply stops at an operation without recording it as applied. Before
  each dispatch, next to `ownership.before_operation()`, it calls `should_stop()`; when that returns
  true it raises `ApplyProgressLostError` with the partial record. An exception raised by the
  observer never changes the result of the apply: the engine logs its error class and continues, and a
  `should_stop()` that raises counts as "do not stop".
- `start_after: int | None`. Operations at an index up to and including `start_after` are not
  dispatched and are not listed as applied by this execution. Every check that runs before the
  first write still runs on the whole plan. The engine's action counts, which become the run's
  summary when the write succeeds, are the whole plan's. `ApplyRecord.operations_written` counts
  the creates and updates at or before `start_after`, plus the ones this execution applied, so the
  "written N of M" line describes the whole run. Each entry of `RunResource.resumes` keeps its own
  `operations_written`: through the end of the plan for a resume that succeeded, through its own
  last marker otherwise.

A call of `execute_run` that passes neither behaves as before; no route of a deployment makes one since the direct Prefect flow was retired.

The service worker passes `StoreApplyProgressObserver` (`infrahub_sync/service/apply_progress.py`)
from its apply, `sync` and resume stages. It saves through `record_apply_progress` after 500
commits, at the first commit after 30 seconds, when the apply stops (`stopped`), and after the
plan's last operation (`kind_finished` with the last index). It ignores every other
`kind_finished`: because kinds interleave, saving there would update the execution's row about
once per commit. The
document is stored in `prefect_executions.apply_progress` (`position`, `operation_id`, `total`,
`start_after`, `saved_at`), and the update applies only `WHERE terminal_at IS NULL`, so a worker
that keeps running after the liveness monitor ended its execution changes nothing. A failed save is
logged as a warning with the run ID and the error class, and writing continues. `should_stop()`
turns true 5 minutes after the first failed save since the last successful one, so a quiet period
between scheduled saves is never counted.

When `record_apply_progress` answers `ended`, because the liveness monitor ended the execution
while the worker kept writing, the answer is final: the observer tries no further save,
`should_stop()` returns true at once, and the engine raises `ApplyProgressLostError` before its
next dispatch. A save that raises, or that names an unknown execution, keeps the 5-minute rule.

A run is **resumable** when `reconciliation_required` is set, the run is not cancelled, none of
its executions is unfinished, and its `plan-review` document is published
(`run_is_resumable` in `infrahub_sync/service/resume_view.py`, `_plan_published` in the store). A
`sync` whose worker was killed while it was still planning requires reconciliation but published
no plan, so it is not resumable.

The column stays set for such a run: ending the execution does not stop the worker, which can
still publish its plan and write afterwards, so the absence of a plan does not prove that
nothing will be written. The rule is checked when a request arrives, so the run becomes resumable
once its plan is published. Until then `runs resume` answers `409 run-not-resumable`, `verify`
answers `409 run-execution-conflict`, each before reading the plan. Both refusals are recorded in
the audit history.

On a resumable run:

- `_reserve_existing` admits a `verify`, the one exception to the refusal of every stage on a run
  that holds a `write_admissions` row. After the pre-write checks pass, the `verify` stage computes
  the uncertain window (`uncertain_positions`), which starts after the position:
    - through the last position sent (`last_sent_position`), when the failure record of the latest
      write execution holds it as a number, and through the failing operation when the record names
      only that (a record written before spec 039, or a grouped apply that sent nothing). The worker
      stores the execution's `flow_run_id` in its failure record; results are merged across
      executions, so a record without it, or naming another execution, is not used.
    - through the 500th create or update plus `group_span` (`write_batch_size × write_concurrency`,
      which each saved marker carries; a marker without it counts as 1), with the recorded deletes
      between them, when the last save attempt is known to have succeeded: the execution still runs, or it ended with a failure record
      of its own that is not `ApplyProgressLostError` and whose last applied operation is the one the
      marker names. A recorded delete is never dispatched, so it is not a commit.
    - every remaining operation otherwise, including a killed worker and an execution that liveness
      ended first: no stored data tells a worker whose saves failed from one whose saves succeeded.
    - In every case, the window never ends before the highest position an earlier write execution of
      the run sent: the largest of `carried_last_sent_position` in the latest record and the positions
      the earlier records still stored name (`earlier_last_sent_position`). A write execution's failure
      record carries that position because a later execution of the same purpose replaces its record.

  The progress view computes the window only when `reconciliation_required` is set, so a first
  apply or `sync` that still runs has no uncertain operations. Its `by_kind` counts are over plan positions, so recorded deletes are counted as
  committed, uncertain or not reached by their position; the `verify` report lists only creates and
  updates. `verify` reads the nodes through `DestinationNodeReader.read_planned_nodes`
  (one query per kind in the Infrahub adapter) and stores `results.verification.operations`, with
  `matches`, `differs` or `missing` for each operation and never a value. A create is matched on
  its human-friendly ID components, or, for a kind with none, on the identity's direct values that
  are not null. When more than one destination node has the key, the create is reported as
  `differs`, never `matches`. For a kind with a human-friendly ID, an attribute component is
  filtered with `<attribute>__values` and a relationship component with `<relationship>__ids`, on
  the IDs the plan's peers resolve to; the destination combines the filters with AND. For a kind
  with none, creates are grouped by the set of attributes in their key, with one query for each
  set. A kind with no human-friendly ID is not keyed on its uniqueness constraints, so a
  constraint that includes a relationship, such as (device, name), is not part of the key: when
  two destination nodes differ only on that relationship, a create with the key they share is
  reported as `differs`. The relationship filters are covered by unit tests against the
  in-memory client only. Above 2,000 operations it
  stores `operations_truncated`. A read that fails with a destination library error, an HTTP
  error or an operating-system error fails the `verify` with `DestinationReadError` and a fixed
  message; the original error stays the cause, so the failure record classifies it by its class
  (`infrahub_sync/service/flow.py`). A `ValueError`, `KeyError` or `AttributeError` raised while
  the nodes are read is a defect in Sync or in the shape of the data, not an unreachable
  destination: it is not mapped, the `verify` fails, and its failure record names the error class
  only, never the message.
- `reserve_resume` admits a resume in one transaction on the run's locked row, when the latest
  `verify` execution comes after the latest write execution and succeeded and no earlier resume is
  unfinished. It writes a `resume_admissions` row (`run_id`, `resume_number`, `receipt_id`); the
  run's `write_admissions` row is kept, so every reader of that table keeps its meaning.
- The `resume` flow purpose reads the run's saved plan and never runs the plan stage, for an apply
  run and for a `sync` run. Its `start_after` is the highest saved position over all the run's write
  executions, so a resume that saved nothing before it stopped does not move the run back.
- When a resume execution ends `succeeded`, `_terminalize_execution` clears
  `reconciliation_required` and sets the phase `applied` in the same transaction. A resume that ends
  interrupted keeps the run resumable and makes a new `verify` necessary.

#### The resume's existence check

Before spec 039, repeating the operations between the saved position and the point of failure was safe
because each create and update was a convergent upsert. A `<Kind>Create` sent again for a node that
exists is refused, so a resume checks each create first
([ADR 0075](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md),
which amends ADR 0027). An update is keyed by its recorded id and is sent again as `<Kind>Update`.

The resume stage of `infrahub_sync/service/flow.py` passes `resume=True` through `execute_run`,
`_run_apply_lifecycle`, the plan applier's `apply_plan` and `Potenda.apply_plan`. It is not derived from
`start_after`, which is `None` when the stopped execution saved no position. Automatic resume submits the
same stage. With `resume=True` the engine asks `existing_create_ids` about the creates that can join the
next group, before it prepares them: one `client.filters` read for each kind and key shape, with
`property=True`. Every create of the resume is checked, not only those of the uncertain window; a first
apply sends no such read.

The key is the first key that the create coverage check finds complete (`first_complete_key` in
`infrahub_sync/plan/keying.py`): the human-friendly ID, then each uniqueness constraint. A relationship
component is filtered on `<relationship>__ids` of its resolved peer. `verify`'s create key is not reused,
because it leaves out a constraint component that is a relationship.

The answer decides the write, by the **lineage check** of the found node: a create of the plan writes the
run's source on every value and edge it sends (ADR 0031), so the read compares the `source` of the key's
attribute values with the source the apply resolved.

| Found | Write |
| --- | --- |
| No node | `<Kind>Create` |
| One node whose key values hold the run's source | `<Kind>Update` with that node's id and no owner, and the current-peer read and delta of ADR 0074 as for an update. The record keeps the action `create` |
| One node with another source, or none | Refused before any write: `CreateNodeExistsError`, `wrote = False`. The message says the node exists and was not written by this import, and that a new plan records it as an update |
| Several nodes | Refused before any write: `CreateKeyAmbiguousError`, `wrote = False` |
| A key component without a value, or whose peer resolves to no node | Refused before any write: `CreateKeyUnfilterableError`, `wrote = False`. Never read as "no node" |

The lineage check shows that a run with the same source wrote the node, not that the stopped execution
did: an earlier run of the same configuration, or another configuration with the same source or the same
import account, also matches. Whether an edit of a value in Infrahub changes its source is not known. A
destination whose writes are not safe to repeat and that has no such check must not be resumed this way.

The progress view's per-kind counts need each operation's kind and action. A client that waits
for a run (`--wait`) reads `GET /runs/{run_id}` repeatedly, and a tier L plan holds about 88,000
operations, so the Sync API does not parse the plan on every request. `_PlanLayoutCache` in
`infrahub_sync/service/service.py` keeps each plan's `(operation_id, kind, action)` entries, in
stored order, keyed by the run ID and the plan artifact's digest:

- A published plan never changes, so an entry is never stale, and each API process fills its own
  cache with the same entries. Several API processes need no shared state and no invalidation.
- A plan whose reference has passed its `expires_at` bypasses the cache, with the rule the
  artifact store applies, so every process stops reporting per-kind counts at the same time.
- A failed read, an expired plan included, is not cached. It is logged as a warning with the run
  ID, the error class and the error code, never the message.
- The cache holds at most 200,000 operations over all runs (`PLAN_LAYOUT_CACHE_OPERATIONS`), and
  drops the least recently read run first. A larger plan is not cached. About 200 bytes per
  operation (an estimate, not measured) keeps it under about 40 MB per API process.

Storing the layout in the store when the write starts was rejected: it needs a column migration
on both database backends and a write from the worker, for data the published plan already
holds.

<!-- Extracted from dev/specs/archive/016-resume-interrupted-apply on 2026-11-14 -->

### Automatic resume

When a site sets `INFRAHUB_SYNC_AUTOMATIC_RESUME` to a true value (unset means off), Infrahub
Sync checks and resumes an interrupted write by itself when the worker that ran it disappeared.
[ADR 0056](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0056-a-lost-worker-resumes-automatically-when-the-site-allows-it.md)
records why, and [ADR 0071](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0071-plan-approval-is-removed.md)
removed the approval it first required. The code is `step_automatic_resumes` and
`decide_automatic_resume` in `infrahub_sync/service/liveness.py`, the record `AutomaticResume`
in `infrahub_sync/product_store/models.py`, and the take-over by a person in
`infrahub_sync/service/service.py`.

**When a record is written.** The liveness reconciler of the Sync API writes one record in the
table `automatic_resumes` (key: `run_id`, `interrupted_flow_run_id`) when it ends a write
execution (`apply`, `sync` or `resume`) under one of two rules, and the setting is on:

- `rule-6`: Prefect reports the flow run as `crashed`. Any other end state that Prefect
  reports (`failed`, `cancelled`, `completed`) writes no record.
- `rule-8`: the work pool no longer shows the claiming worker as live (`worker_is_live`, see
  [Deployment health](deployment-health.md#workers-and-the-shared-liveness-rule)).

The record starts as `waiting-check`, or ends at once as `no-resume` with the first reason that
applies, in this order:

1. `not-resumable`: the run has no saved plan, is cancelled, or is a scheduled run with branch
   review.
2. `no-progress`: the interrupted write was itself an automatic resume, and the run's progress
   marker did not pass the position it started after.
3. `limit-reached`: the run already received three automatic resumes
   (`AUTOMATIC_RESUME_LIMIT`). A submitted resume counts even when no worker picked it up.

**The states.** Each loop of the reconciler moves every open record one step:

| State | What moves it |
|-------|---------------|
| `waiting-check` | When the work pool has a live worker, Sync submits a `verify` and moves to `checking`. |
| `checking` | When the `verify` ends: `waiting-resume` if no operation `differs`; otherwise `ended` as `check-found-differs`, or `check-failed` when the `verify` failed or its report cannot decide. |
| `waiting-resume` | When the work pool has a live worker, Sync submits `runs resume` and moves to `resuming`, with the decision `resume` and the marker the resume starts after. |
| `resuming` | When the resume ends: `ended`. A resume that is interrupted again gets a record of its own. |

A `verify` report cannot decide when another `verify` wrote it (`report-not-of-this-check`) or
when it compared nothing with the destination (`destination-not-compared`). An execution that
a worker never claimed (`abandoned`) ends the record as `not-picked-up` while the account that
sent the interrupted write can still resume it, and as `refused` with the code
`writer-not-found` otherwise. The record also keeps `operations_not_checked`, the operations the
`verify` left out because of its limit on checked operations.

**Exactly once.** Sync submits the check and the resume through `RunService.verify_run` and
`resume_run`, like a person, with fixed idempotency keys:
`automatic-check:<run ID>:<interrupted flow run ID>` and
`automatic-resume:<run ID>:<interrupted flow run ID>`. The submission comes first and the
compare-and-set of the state second. A restart, or a second Sync API process, between the two
repeats the submission with the same key, and the receipt replays the same flow run. A refusal
with a `5xx` status or the code `orchestration-unavailable` leaves the record waiting for the
next loop; any other refusal ends it as `refused`, with the refusal code in `reason_detail`.

**The actor and the events.** The submissions use the reserved actor `sync:automatic-resume`,
which is not an account; answers show it as `Sync (automatic resume)`. The move to `resuming`
writes the run event `automatic_resume_started`, and every end without a resume writes
`automatic_resume_not_started`, each in the transaction of the move, so only the process that
moved the record writes the event. `reason_detail` holds codes and counts only, never a value
read from the source or the destination.

**A person acts while a record waits.** A person's `verify` or `runs resume` on a run whose
record is `waiting-check` or `waiting-resume` ends the record as `no-resume`,
`person-took-over`, once the person's receipt is reserved, and then proceeds as usual. A request
that is refused leaves the record waiting. While Sync's own submission of the waiting step has a
receipt but the record has not moved yet, and while the record is `checking` or `resuming`, the
person's request is refused with `409 run-execution-conflict`.

<!-- Extracted from dev/specs/archive/030-automatic-resume on 2026-12-15 -->

### Deletes are recorded, never executed

Deletes are derived by set difference and recorded as first-class operations. V3 apply does not
execute them. An apply over a delete-bearing plan completes
**`applied`**, with `summary["skipped_delete_count"]`, `summary["skipped_delete_operations"]` in stored
order, and one warning naming the count. `applied_operations ∪ skipped_delete_operations` equals the
plan's full identifier set on any completed apply, which is what keeps the applied set knowable against
the reviewed set as a recorded value rather than an inference.

No `diffsync_flags` value changes this. `resolve_effective_diffsync_flags` in
`infrahub_sync/__init__.py` always adds `SKIP_UNMATCHED_DST`, so the comparison never turns a
destination-only object into a delete. The plan derives deletes separately, in `derive_deletes`
(`infrahub_sync/plan/derive.py`), and only when the destination side was extracted in full; the
manifest records that choice as `delete_operations_computed`. Every current entry point extracts
in full, so a delete-bearing plan is the **ordinary** case, not an exception. See
[ADR 0004](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0004-deletes-are-recorded-but-never-executed.md).

### A note on logging

Sync modules on this path create their loggers with `structlog.get_logger(__name__)`. The Microsoft
Graph adapter in `adapters/msgraphsync/infrahub_sync_msgraphsync/adapter.py` of
`opsmill/infrahub-sync-adapters` wraps a standard
`logging` logger with `structlog.wrap_logger`.
`infrahub_sync/log.py` delivers each event through the standard
library's `logging`, so the warning levels described above are `logging` levels, and a handler or
`caplog` receives each line with its message text.

### See also

- [The saved plan artifact](plan-artifact.md) — the format this path consumes.
- [ADR 0002](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0002-planned-write-destination-protocol.md) — the write-surface boundary.
- [ADR 0075](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md) — a planned
  write is a `Create` or an `Update`, sent in groups, and the resume's existence check.
- [ADR 0012](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0012-the-convergent-upsert-is-the-replace-set-write.md) — superseded by 0075:
  one upsert was the whole write, and what pinned its replace semantics.
- [ADR 0004](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0004-deletes-are-recorded-but-never-executed.md) — the delete contract.
- [The shared execution surface](execution-surface.md) — how plan and apply enter the engine.
