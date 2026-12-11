# Request to the Infrahub team: a safe lower bound for `node_metadata__updated_at__after`

**Status**: draft, not sent. The product owner sends it.
**From**: the infrahub-sync team, spec 038 ([spec.md](spec.md), FR-011).
**Infrahub versions checked**: 1.11.9 and 1.12.5 (relationship results below).

## Summary

infrahub-sync plans a sync into Infrahub by reading every node of every mapped kind, at every
plan. To read only the nodes that changed since the previous plan, it needs a starting time
(a lower bound) for the `node_metadata__updated_at__after` filter that does not miss a change.
Infrahub provides no query that gives such a bound. This request asks for one, and asks two
related questions: whether Infrahub can list the nodes of a kind deleted since a bound, and which
relationship changes move `updated_at`. Until a bound exists, every plan keeps reading every node.

## How infrahub-sync would read only the changed nodes

A plan of a sync into Infrahub reads the destination nodes of each mapped kind and compares them
with the source records. The sync engine can already read a kind in a warm way: it takes the
nodes of the previous plan from a saved snapshot, then reads from Infrahub only the nodes changed
since a saved starting point (a cursor). For Infrahub, that read uses the
`node_metadata__updated_at__after` filter with the cursor as its value.

Before a plan reads its first kind, the engine asks each adapter for the cursor of the next plan
through the adapter method `safe_cursor_before_load(model_name)`. The method returns a cursor
only when the next "changed since" read with that cursor is guaranteed to return every change
that commits during or after the current read. Otherwise it returns no cursor, and the next plan
reads the kind in full. See
[Cursor safety and current reachability](../../knowledge/incremental-and-cache.md#cursor-safety-and-current-reachability).

Today the Infrahub adapter returns no cursor, so every plan reads every node.

## The guarantee needed

We ask for a query whose answer is a value `T` such that, when a later read uses
`node_metadata__updated_at__after: T`, it returns every node whose change commits after the query
was answered. For that, the value must:

- come from the same clock that writes `updated_at`;
- account for the resolution of `updated_at`, which we do not know;
- account for the boundary of the `__after` filter. We treat it as exclusive (a node stamped
  exactly at `T` is not returned). Please confirm whether it is exclusive or inclusive;
- cover a change that is stamped with a time before `T` but commits after the query is answered,
  for example a long transaction that started before the query.

Please tell us:

1. whether Infrahub can provide such a value, and in which version;
2. what the value covers when a branch is merged into main: does a merged change get an
   `updated_at` on main at the merge, or does it keep the time of the change on the branch?
3. any limit we should know about, for example a change that does not move `updated_at`.

## Why the values available today do not give the guarantee

We searched the Infrahub repository (`backend/infrahub/graphql/queries` and `backend/infrahub/api`)
and found no GraphQL or REST query that returns the server's time. The three values infrahub-sync
could use instead do not give the guarantee:

- **The clock of the machine that runs the sync.** It is not the clock that writes `updated_at`.
  The difference between the two clocks is not known to be bounded, so a margin added to it is not known to
  be enough.
- **The HTTP `Date` header of a response.** It is not known to come from the clock that
  writes `updated_at`, and it has a resolution of one second. It also says nothing about a change
  that is stamped before it and commits after it.
- **The latest `updated_at` among the nodes a read returns.** A change stamped before that value
  but committed after the read is not returned by the next read, because the filter only
  returns nodes stamped after the cursor. When a kind has no change, the read returns no value.

The product owner decided to keep full reads until Infrahub provides a safe bound, rather than
use the machine's clock with a margin.

## Question: can Infrahub list the nodes of a kind deleted since a bound?

A warm read returns the nodes changed since the cursor. It does not return the nodes deleted
since the cursor, so the snapshot keeps them. For now, infrahub-sync plans to read only the node
ids of each kind on each warm plan and drop the stored nodes whose id is missing.

Can Infrahub list the ids of the nodes of a kind deleted since a bound, with the same guarantee
as above? If so, in which version and through which query?

## Question: which relationship changes move `updated_at`?

A node whose only change is a relationship must be returned by the "changed since" read, or the
warm plan keeps its old peers. The only live evidence so far is one check on Infrahub 1.12.5: one
`RelationshipAdd` on a `CoreStandardGroup` changed `updated_at` on both the group and the added
member.

The integration test below checked these cases on Infrahub 1.11.9 and 1.12.5:

- a peer removed from a relationship of cardinality many;
- a relationship of cardinality one changed to another peer (the node, the old peer and the new
  peer);
- a peer deleted (the node that held it);
- a peer renamed (the node that holds it);
- a relationship changed on a branch, then the branch merged into main.

Please confirm which of these changes move `updated_at`, on which nodes, and whether this is
intended to stay the same in later versions.

### Results of the integration test

The opt-in test `tests/integration/test_infrahub_updated_at_relationships.py` (FR-015) ran on
2026-12-11 against Infrahub 1.11.9 and against Infrahub 1.12.5 (the development stack of
infrahub-sync, on fresh data for each version), on test kinds
loaded on a branch, with every change made on that branch, except the merge case, which uses `BuiltinTag` and `CoreStandardGroup` on
main. Each case waits 1.1 seconds before the change, so a one-second resolution cannot hide a
move. Both versions gave the same result in every case.

| Change | Node that holds the relationship | Peer(s) |
|--------|----------------------------------|---------|
| Peer added to a relationship of cardinality many | moves | moves |
| Peer removed from a relationship of cardinality many | does not move | does not move; its `updated_at` goes back to its own last change |
| Relationship of cardinality one changed to another peer | moves | new peer moves; old peer does not move, and its `updated_at` goes back |
| Peer deleted | does not move | (deleted) |
| Peer renamed | does not move | (the peer moves) |
| Relationship added on a branch, then the branch merged into main | moves on main after a later change on main | moves |

The values that go back in time suggest that `updated_at` is the latest time among the node's
current attributes and edges: removing an edge removes its time. We did not find this in the
documentation. Please confirm whether this is intended.

### Results on main and on a branch, with built-in kinds

The test above made its four failing changes on a branch. A second check,
[`checks/updated_at_main_and_branch.py`](checks/updated_at_main_and_branch.py), made the same
changes with `CoreStandardGroup` and `BuiltinTag`, once on main and once on a new branch, on
2026-12-11 against Infrahub 1.12.5. The relationship of cardinality one is the `parent` of a
`CoreStandardGroup`.

| Change | On main | On a branch |
|--------|---------|-------------|
| Member added to a group | group and member move | group and member move |
| Member removed from a group | group and member move | group and member go back in time |
| Parent of a group changed to another group | child, old parent and new parent move | child and new parent move; old parent goes back in time |
| Member deleted | group moves | group moves |
| Member renamed | group does not move | group does not move |

On main, every change of an edge moved `updated_at` on both ends. On a branch, a removed edge
moves `updated_at` back in time. Deleting a member moved the group on the branch with built-in
kinds, but not the node that held the deleted peer in the test above, which uses test kinds and
relationships of kind `Generic`. The cause of that difference is not known. Renaming a peer did
not move the node that holds it, on main or on a branch.

For a read of the nodes changed since a cursor, this means:

- on main, only a node whose only change is the rename of a peer is not returned;
- on a branch, a node whose only change is the removal of a peer is not returned either, and
  neither is a peer that loses a relationship.

The issue [opsmill/infrahub#11988](https://github.com/opsmill/infrahub/issues/11988) asks the
Infrahub team about this behavior.

## How the adapter would use the answer

Once Infrahub provides the query, the Infrahub adapter of infrahub-sync would:

- call the query in `safe_cursor_before_load`, before the plan reads its first kind, and return its
  value as the cursor of each kind;
- return no cursor on an Infrahub version without the query or when the query fails, so the plan
  reads in full;
- read in full every kind whose relationship changes do not move `updated_at` on the branch the
  plan reads;
- use the list of deleted nodes, if Infrahub can provide it, in place of the read of every node
  id.

Two related decisions were made on 2026-12-11 ([spec.md](spec.md), FR-017 and FR-018):

- a plan that reads only the changed destination nodes still proposes deletes, when the source was
  read in full and the read of every node id kept the destination store exact;
- the configuration key `incremental.full_resync_every` makes every Nth plan read both sides in full (10 by
  default).
