# 74. A large relationship update is written as a delta

**Status**: Accepted; amended by [ADR 0075](0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md) and
[ADR 0078](0078-an-import-writes-the-relationship-form-that-the-server-takes.md)
**Date**: 2026-12-10
**Source**: measurements of the planned-write path against a simulated GraphQL server, and the live test
`tests/integration/test_infrahub_large_relationship_integration.py` against the local development
Infrahub. Partly amends [ADR 0012](0012-the-convergent-upsert-is-the-replace-set-write.md).

## Context

[ADR 0012](0012-the-convergent-upsert-is-the-replace-set-write.md) writes a planned operation with one
mutation, the convergent upsert, which carries every cardinality-many relationship as the plan's full
peer list. For a group of 11,000 members, an update that replaces 100 members therefore sends all
11,000 peers again, and before this change it also resolved each of them with one query.

Two changes made in the same piece of work already reduce the queries:

- the resolver resolves peers in batches when a kind has 10 or more peers to find;
- an update whose relationship has 10 or more peers to find, or whose import names an owner, reads
  the node's current peers once and resolves each planned peer that is already a current peer from
  that read.

After that read, the adapter knows the node's current peers, so it can send only what changes.

## Decision

An update whose node's current peers were read writes each cardinality-many relationship as a delta,
after the upsert, which leaves that relationship out:

- `RelationshipRemove` removes the current peers the plan does not list;
- `RelationshipAdd` adds the planned peers the node does not hold, each edge with the source, owner
  and protection the upsert would have sent for it;
- each mutation carries at most one page of peers (`pagination_size`).

Every other write keeps the upsert of ADR 0012: a create, an update whose current peers were not
read, and a relationship with an edge allocated from a resource pool.

## Consequences

- **Same result.** The relationship ends with exactly the planned peers, and an empty planned list
  still removes every peer. The live test checks the final peer set and the source of each edge.
- **Fewer bytes.** Measured on Infrahub 1.12.5, a group update that replaces 100 of 11,000 members
  takes 5 requests. Before the batching and the read, it took 11,001 requests. The peers the
  node keeps are no longer sent.
- **Several mutations per operation.** A failure after the upsert can leave part of the delta
  unwritten. Applying the plan again reads the current peers again and writes what is missing.
  The apply already records a failed operation as one that may have partly written.
- **Events.** According to the Infrahub source, `RelationshipAdd` and `RelationshipRemove` on the
  `members` relationship of a group emit group member events instead of a node update event for the
  group. On another relationship they emit a node update event for the node and for each peer. This
  was not observed on a live server.
- **Permissions.** According to the Infrahub source, these mutations need the UPDATE permission on
  the node's kind and on the kind of each peer they name.
- **Concurrent changes.** A peer added in Infrahub between the read and the delta stays, where the
  upsert would have removed it. The read happens in the same operation, just before the write.

## Amendment, 2026-12-15: the delta follows an Update

[ADR 0075](0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md) replaces the upsert with
`<Kind>Create` and `<Kind>Update`. The delta of this record now follows the operation's `<Kind>Update`, which
leaves the relationship out, and is sent by the worker thread of its group after the group's answer confirmed
that `Update`, also when another operation of the same group was refused. An update with a relationship of 10
or more peers to resolve is a group of its own. The delta mutations are sent one page at a time, as before,
through the same request path as a group. An operation counts as applied only when every delta mutation was
answered without an error. The body above is unchanged; where it describes the upsert of an update, read `<Kind>Update`. A create is
sent as `<Kind>Create` (ADR 0075) with its relationships in full and is never followed by a delta; a create
that a resume sends as `<Kind>Update` with the id of a node it found is an update here.

## Amendment, 2026-12-31: an owner no longer causes a delta

[ADR 0078](0078-an-import-writes-the-relationship-form-that-the-server-takes.md) removes the owner from every update. An
update therefore reads the node's current peers, and writes a delta, only when its relationships have 10 or more peers to
find. An import that names an owner now sends the full peer list of a smaller relationship in its `<Kind>Update`.
`RelationshipAdd` carries the source and the protection of each edge, and no owner. The two delta mutations have the same
form on Infrahub 1.12 and 1.13. The body above is unchanged; where it says that an import that names an owner reads the
current peers, or that the delta sends an owner, this amendment takes precedence.
