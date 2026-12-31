"""Destination queries for a planned write of a large cardinality-many relationship.

A relationship with many peers is resolved in batches (`PeerResolver.prime`), and an update
first reads the node's current peers and resolves each planned peer that is already one
from that read (`PeerResolver.match_current_peers`), on any kind of node, not only groups.
Small relationships keep one query per peer, and a peer a batch does not settle is still
queried alone, with the same errors as before.
"""

from __future__ import annotations

from typing import Any

import pytest
from infrahub_sdk.exceptions import GraphQLError
from infrahub_sdk.node import InfrahubNodeSync

from infrahub_sync.adapters.infrahub import PeerResolver
from infrahub_sync.plan.errors import PeerNotFoundError
from infrahub_sync.plan.models import RelationshipReference
from tests.adapters.test_infrahub_planned_write import (
    DEFAULT_DESTINATION_ID,
    GROUP_KIND,
    TAG_KIND,
    TAG_SCHEMA,
    TEAM_KIND,
    RecordingClient,
    issued_reads,
    make_adapter,
    make_operation,
    rendered_relationship_ids,
)

PEERS = 30


def _tag_id(index: int) -> str:
    return f"tag-id-{index}"


def _tag_name(index: int) -> str:
    return f"tag-{index:02d}"


class TagDestination(RecordingClient):
    """A destination holding `count` tags, answering the resolver's queries by ids, by name and by names."""

    def __init__(self, count: int = PEERS * 2) -> None:
        super().__init__()
        self.tags = {_tag_name(index): _tag_id(index) for index in range(count)}
        self.values_error: Exception | None = None

    def filters(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401, ARG002
        if kwargs.get("populate_store"):
            return []
        self.events.append(("filters", kwargs))
        if "name__values" in kwargs and self.values_error is not None:
            raise self.values_error
        if "ids" in kwargs:
            wanted = set(kwargs["ids"])
            names = [name for name, tag_id in self.tags.items() if tag_id in wanted]
        elif "name__values" in kwargs:
            names = [name for name in kwargs["name__values"] if name in self.tags]
        else:
            names = [kwargs["name__value"]] if kwargs.get("name__value") in self.tags else []
        return [
            InfrahubNodeSync(client=self, schema=TAG_SCHEMA, data={"id": self.tags[name], "name": {"value": name}})
            for name in names
        ]


def _members(indexes: range | list[int]) -> RelationshipReference:
    return RelationshipReference(
        field="members", peer_kind=TAG_KIND, cardinality="many", peers=[{"name": _tag_name(i)} for i in indexes]
    )


def _team(action: str, indexes: range | list[int]) -> Any:  # noqa: ANN401
    return make_operation(
        kind=TEAM_KIND,
        action=action,
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members(indexes)],
    )


def _apply(client: RecordingClient, operation: Any) -> None:  # noqa: ANN401
    adapter = make_adapter(client)
    adapter.apply_planned_operation(operation=operation, peers=adapter.new_peer_resolver())


def _queries(client: RecordingClient) -> list[dict[str, Any]]:
    return client.resolver_queries


def test_a_create_resolves_a_large_relationship_in_one_batch_query() -> None:
    client = TagDestination()

    _apply(client, _team("create", range(PEERS)))

    queries = _queries(client)
    assert len(queries) == 1
    assert sorted(queries[0]["name__values"]) == [_tag_name(i) for i in range(PEERS)]
    assert queries[0]["only"] == ["name"]
    assert queries[0]["limit"] == PEERS
    assert issued_reads(client) == [], "A create has no current peers to read."
    assert sorted(rendered_relationship_ids(client.mutations[0][1], "members") or []) == sorted(
        _tag_id(i) for i in range(PEERS)
    )


def test_an_update_of_a_large_relationship_queries_only_the_peers_the_node_does_not_hold() -> None:
    """`TestTeam` is not a group: matching the current peers applies to any cardinality-many relationship."""
    client = TagDestination()
    client.existing_peers[TEAM_KIND, "members"] = [_tag_id(i) for i in range(PEERS)]
    client.peer_hfids = {_tag_id(i): [_tag_name(i)] for i in range(PEERS)}
    planned = list(range(5, PEERS + 15))

    _apply(client, _team("update", planned))

    reads = issued_reads(client)
    assert len(reads) == 1
    assert reads[0]["only"] == ["members"]
    assert reads[0]["id"] == DEFAULT_DESTINATION_ID
    queries = _queries(client)
    assert len(queries) == 1, "The 15 new peers are resolved in one batch; the 25 current ones need no query."
    assert sorted(queries[0]["name__values"]) == [_tag_name(i) for i in range(PEERS, PEERS + 15)]
    # The upsert leaves `members` out; the delta removes the 5 current peers the plan drops and
    # adds the 15 new ones, and the 25 peers the node keeps are not sent.
    assert client.mutation_names == [f"{TEAM_KIND}Update", "RelationshipRemove", "RelationshipAdd"]
    assert rendered_relationship_ids(client.mutations[0][1], "members") is None
    assert sorted(rendered_relationship_ids(client.mutations[1][1], "members") or []) == sorted(
        _tag_id(i) for i in range(5)
    )
    assert sorted(rendered_relationship_ids(client.mutations[2][1], "members") or []) == sorted(
        _tag_id(i) for i in range(PEERS, PEERS + 15)
    )


def test_an_update_with_few_new_peers_resolves_them_one_by_one_after_the_read() -> None:
    client = TagDestination()
    client.existing_peers[TEAM_KIND, "members"] = [_tag_id(i) for i in range(PEERS)]
    client.peer_hfids = {_tag_id(i): [_tag_name(i)] for i in range(PEERS)}

    _apply(client, _team("update", [*range(PEERS), PEERS, PEERS + 1]))

    assert len(issued_reads(client)) == 1
    assert [query.get("name__value") for query in _queries(client)] == [_tag_name(PEERS), _tag_name(PEERS + 1)]


def test_a_current_peer_of_another_kind_or_another_name_is_not_matched() -> None:
    client = TagDestination()
    client.existing_peers[TEAM_KIND, "members"] = [_tag_id(i) for i in range(PEERS)]
    # The destination reports another human-friendly ID for these peers than the plan records.
    client.peer_hfids = {_tag_id(i): [f"other-{i}"] for i in range(PEERS)}

    _apply(client, _team("update", range(PEERS)))

    queries = _queries(client)
    assert len(queries) == 1, "Nothing matched the read, so every peer goes to the batch query."
    assert len(queries[0]["name__values"]) == PEERS


def test_a_small_relationship_reads_no_current_peers_and_queries_each_peer() -> None:
    client = TagDestination()
    client.existing_peers[TEAM_KIND, "members"] = [_tag_id(0)]

    _apply(client, _team("update", range(3)))

    assert issued_reads(client) == []
    assert [query.get("name__value") for query in _queries(client)] == [_tag_name(i) for i in range(3)]


def test_a_peer_the_batch_does_not_find_is_queried_alone_and_refused() -> None:
    client = TagDestination(count=PEERS - 1)

    with pytest.raises(PeerNotFoundError):
        _apply(client, _team("create", range(PEERS)))

    queries = _queries(client)
    assert "name__values" in queries[0]
    assert queries[1:] == [{"kind": TAG_KIND, "populate_store": False, "name__value": _tag_name(PEERS - 1)}]
    assert client.mutations == []


def test_a_batch_query_the_destination_refuses_leaves_each_peer_to_its_own_query() -> None:
    client = TagDestination()
    client.values_error = GraphQLError(errors=[{"message": "Unknown argument 'name__values'"}])

    _apply(client, _team("create", range(PEERS)))

    queries = _queries(client)
    assert len(queries) == 1 + PEERS
    assert all("name__value" in query for query in queries[1:])
    assert len(rendered_relationship_ids(client.mutations[0][1], "members") or []) == PEERS


def test_identities_that_record_a_destination_id_are_read_in_pages_of_ids() -> None:
    client = TagDestination()
    resolver = make_adapter(client).new_peer_resolver()
    assert isinstance(resolver, PeerResolver)
    identities = [{"id": _tag_id(i)} for i in range(PEERS)]

    resolver.prime(peer_kind=TAG_KIND, identities=identities)

    queries = _queries(client)
    assert len(queries) == 1
    assert sorted(queries[0]["ids"]) == sorted(_tag_id(i) for i in range(PEERS))
    assert queries[0]["limit"] == PEERS
    for identity in identities:
        assert resolver.resolve(peer_kind=TAG_KIND, identity=identity, referring_operation_id="op") == identity["id"]
    assert len(_queries(client)) == 1, "Every peer was resolved from the batch."


def test_an_empty_planned_list_removes_every_current_peer_through_the_delta() -> None:
    """The relationship ends with exactly the planned peers, as with the upsert (ADR 0012)."""
    client = TagDestination()
    client.existing_peers[GROUP_KIND, "members"] = [_tag_id(i) for i in range(PEERS)]
    client.existing_peers[GROUP_KIND, "watchers"] = [_tag_id(i) for i in range(PEERS)]
    client.peer_hfids = {_tag_id(i): [_tag_name(i)] for i in range(PEERS)}
    watchers = _members(range(PEERS)).model_copy(update={"field": "watchers"})
    operation = make_operation(
        kind=GROUP_KIND,
        action="update",
        identity={"name": "group-a"},
        payload={"name": "group-a"},
        relationships=[_members([]), watchers],
    )

    _apply(client, operation)

    assert client.mutation_names == [f"{GROUP_KIND}Update", "RelationshipRemove"]
    assert sorted(rendered_relationship_ids(client.mutations[1][1], "members") or []) == sorted(
        _tag_id(i) for i in range(PEERS)
    )


def test_the_delta_is_written_one_page_per_mutation() -> None:
    client = TagDestination(count=PEERS * 3)
    client.pagination_size = 20
    client.existing_peers[TEAM_KIND, "members"] = [_tag_id(i) for i in range(PEERS)]
    client.peer_hfids = {_tag_id(i): [_tag_name(i)] for i in range(PEERS)}

    _apply(client, _team("update", range(PEERS, PEERS * 2 + 15)))

    assert (
        client.mutation_names
        == [f"{TEAM_KIND}Update", "RelationshipRemove", "RelationshipRemove"] + ["RelationshipAdd"] * 3
    )
    added = [
        rendered_relationship_ids(query, "members") or []
        for name, query in client.mutations
        if name == "RelationshipAdd"
    ]
    assert [len(page) for page in added] == [20, 20, 5]


def test_an_update_whose_current_peers_are_not_read_keeps_the_upsert() -> None:
    client = TagDestination()

    _apply(client, _team("update", range(3)))

    assert client.mutation_names == [f"{TEAM_KIND}Update"]
    assert len(rendered_relationship_ids(client.mutations[0][1], "members") or []) == 3
