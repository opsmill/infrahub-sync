# 78. An import writes relationships in the form that the Infrahub server takes, and sets an owner only at a create

**Status**: Accepted. The owner rule is a decision of the product owner, who asked to align Infrahub Sync 3.0 with the
ownership model of Infrahub 1.13.
**Date**: 2026-12-31
**Source**: [issue 509](https://github.com/opsmill/infrahub-sync/issues/509),
[opsmill/infrahub#12121](https://github.com/opsmill/infrahub/pull/12121),
[opsmill/infrahub-sdk-python#1621](https://github.com/opsmill/infrahub-sdk-python/pull/1621) and
[opsmill/infrahub-sdk-python#1638](https://github.com/opsmill/infrahub-sdk-python/pull/1638)

Amends:

- [ADR 0031](0031-an-import-writes-as-the-account-of-its-token.md): an update no longer sets the owner on the
  relationship edges it adds, and a repository can no longer be an owner. This also changes FR-002, FR-003 and D-7 of
  `dev/specs/archive/009-import-lineage/spec.md`. Its D-8, that an import never changes an existing owner, stays.
- [ADR 0074](0074-a-large-relationship-update-is-written-as-a-delta.md): an owner no longer makes an update read the
  node's current peers.
- [ADR 0075](0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md): Infrahub Sync changes the form of the
  relationships that the SDK renders before it sends a `<Kind>Create` or a `<Kind>Update`.

## Context

A team imports data into Infrahub 1.12 today and upgrades to the next Infrahub release, 1.13, later. Infrahub 1.13 is
not released, and its release date is not known. The statements about 1.13 in this record describe the `develop` branch
of Infrahub at commit `b9e59fce`.

Infrahub 1.13 takes each relationship of a create or an update as an object
([opsmill/infrahub#12121](https://github.com/opsmill/infrahub/pull/12121)):

| Relationship | Infrahub 1.12 | Infrahub 1.13 |
|---|---|---|
| To one peer | `site: {id: "..."}` | `site: {peer: {id: "..."}}` |
| To one peer, emptied | `site: null` | `site: {peer: null}` |
| To several peers | `tags: [{id: "..."}]` | `tags: {peers: [{id: "..."}]}` |

Each version refuses the form of the other. `RelationshipAdd` and `RelationshipRemove` do not change.

Before this decision, an import to Infrahub 1.13 behaved as follows:

- The plan passed every check. The apply then stopped at its first request that held a relationship. The groups written
  before that request stayed written, and the message did not name the cause.
- A scheduled run with branch review wrote its data and opened its Proposed Change. It did not close the Proposed Change
  of the earlier run, because the comment it writes on that Proposed Change names it in the earlier form.
- An import with an owner sent the owner on each peer. Infrahub 1.13 refuses that in a create or an update. In
  `RelationshipAdd` it accepts the owner and does not store it.

The ownership model also changes. In Infrahub 1.12, each relationship edge has an owner of its own. In Infrahub 1.13, an
owner belongs to an attribute or to a whole relationship of a node, not to one peer. A relationship without owners of its
own takes the owners of its node. [ADR 0031](0031-an-import-writes-as-the-account-of-its-token.md) set the owner on the
edges that an update adds, and left the owner of the other edges unchanged. Infrahub 1.13 cannot store that. In a test on
its code, an update that sent an owner for a relationship replaced the owners of the whole relationship.

The SDK has the new form only on its `infrahub-develop` branch. Which SDK release will contain it is not known.

## Decision

### Infrahub Sync asks the server and changes the relationship form itself

- **One question in each plan and each apply.** Infrahub Sync asks the server which form it takes at the start of a plan
  and at the start of an apply, before it writes any node. The question reads the type of one relationship in the GraphQL
  schema of the server. It does not read or compare version numbers.
- **No node is written without an answer.** When the answer cannot be read, or does not say which form the server takes,
  the plan or the apply is refused before it writes any node.
- **The change is made after the checks.** The SDK renders each create and each update as before, and the checks before
  the write read that rendered input. Infrahub Sync then puts the peers of each relationship under `peer` or `peers` when
  the server takes objects. On Infrahub 1.12 the input is sent unchanged.
- **The comment on an earlier Proposed Change follows the same question.** When the earlier Proposed Change is open, a
  scheduled run asks the server before it writes the comment, and names the Proposed Change in the form that the server
  takes. Without an answer, the run writes neither the comment nor the closed state, and records that the close failed.
- **The required range of the SDK does not change.**

### The owner of an import

The rule is the same on Infrahub 1.12 and 1.13:

- **A create sets the owner.** When the sync configuration names an owner, a create sets it on each attribute and on each
  relationship that it writes. It sends no owner for an attribute that it writes with a null value, on either version. On
  Infrahub 1.13 the owner is set once for the whole relationship. On Infrahub 1.12 it is set on each edge of the
  relationship.
- **An update sends no owner.** The owner of an attribute, and of an edge that stays, does not change, also when there is
  none. When an update adds a peer, or replaces the peer of a relationship to one peer, the owners of the relationship
  apply to the new peer on Infrahub 1.13. On Infrahub 1.12 the new edge has no owner.
- **An owner is an account or an account group.** The kind of an `owner` is `CoreAccount` or `CoreAccountGroup`. Infrahub
  Sync refuses `CoreRepository` and `CoreReadOnlyRepository` as an owner, on both versions. A repository can still be a
  `source`.
- **`source` and `protect` do not change.** Both are still sent for each attribute and each relationship edge.

## Consequences

- A team can upgrade Infrahub from 1.12 to 1.13 and keep its sync configurations, except those that name a repository as
  the owner.
- A team that names a repository as the owner registers a new version of its sync configuration, with an account or an
  account group, before its next plan. This applies on Infrahub 1.12 too, where Infrahub accepts a repository as an owner.
- On Infrahub 1.12, a peer that an update adds no longer gets the configured owner. When an update replaces the peer of a
  relationship to one peer, the old edge ends with its owner, also an owner that a person set, and the new edge has none.
  A team that wants an owner on the new edge sets it in Infrahub. Both cases were measured on Infrahub 1.12.7, where the
  edges that stayed kept their owners. On `develop`, the owners of the relationship applied to the new peer.
- A scheduled run with branch review creates its branch before the plan asks for the form or checks the `owner` setting.
  When one of these refusals stops the run, the branch stays in Infrahub without imported data. The next run of the
  schedule that writes changes and opens its Proposed Change deletes it. A run that ends with `no-change` does not.
- Values and relationships written before this decision keep the owner they have.
- The upgrade of Infrahub to 1.13 removes the owners of relationship edges and the repositories that own an attribute,
  according to the [upgrade note in the Infrahub repository](https://github.com/opsmill/infrahub/blob/develop/dev/specs/infp-753-rbac-owners-option-e/upgrade-note.md).
  An import does not set these owners again, because an update sends no owner.
- An update reads the node's current peers only when its relationships have 10 or more peers to find. An import that
  names an owner therefore sends one read less for each other update that writes a relationship, and it sends the full
  peer list of a small relationship instead of a delta.
- Infrahub Sync keeps two forms of the relationship input and of the comment until it stops supporting Infrahub 1.12.
  When that happens is not decided.
- `_generate_input_data` of the SDK stays one of the private SDK calls that
  [ADR 0075](0075-a-planned-write-is-a-create-or-an-update-sent-in-groups.md) lists.

## Alternatives considered

### For the relationship form

- **Call the converter of the SDK, `_generate_mutation_input`.** Rejected:
    - it exists only in an SDK version that is not released, so an import to Infrahub 1.13 would need that version;
    - it asks the server at the first relationship that the apply renders. In a test with 45 creates before that
      relationship, the 45 nodes were already written when the question failed;
    - it is a private method, so its name and its behavior can change in any SDK release.
- **Require the SDK version that has the converter.** Rejected: that version is not released. PyPI refuses a package that
  depends on a Git commit, so no release of Infrahub Sync could be published with this requirement. It would also not
  remove the change of the owner, because that converter keeps the owner on each peer.
- **Support Infrahub 1.13 only.** Rejected: Infrahub 1.13 is not released, so no team could use Infrahub Sync 3.0 with a
  released Infrahub. Infrahub Sync would still have to ask the server, to refuse Infrahub 1.12 before the first write.
- **Compare the version number of the server.** Rejected: Infrahub 1.13 is not released, so the first version number that
  takes the new form is not known. The GraphQL schema of the server gives the answer for a development build too.

### For the owner

- **Set the owner once on the node, at the create.** Every attribute and relationship of the node would take it on
  Infrahub 1.13, and a person could change it in one place. Rejected: the owner of an attribute would no longer be
  returned by the deprecated `owner` field, which returns only an owner that the attribute has itself. Infrahub 1.12 has
  no owner on a node, so the rule would differ between the versions.
- **Set the owner again at each update.** Rejected: Infrahub replaces the list of owners when an owner is sent, so each
  sync would replace the owners that a person set.
- **At an update, set the owner only on a relationship that has no peer and no owner of its own.** Rejected: on Infrahub
  1.13 the relationship would stop taking the owners of its node, so a team that owns the node would no longer own that
  relationship.
- **Keep the rule of ADR 0031 on Infrahub 1.12 only.** Rejected: the same sync configuration would set different owners on
  the two versions.
