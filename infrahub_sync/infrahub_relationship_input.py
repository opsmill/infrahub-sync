"""The two forms in which Infrahub takes the relationships of a create or an update.

Infrahub 1.12 takes the peer of a relationship itself: `site: {id}` for a relationship of
cardinality one, and `tags: [{id}]` for a relationship of cardinality many. Infrahub 1.13 takes an
object that holds the peers, `site: {peer: {id}}` and `tags: {peers: [{id}]}`, and refuses the
earlier form. No input is valid in both, so a caller asks the server first
(`takes_relationship_objects`). The inputs of `RelationshipAdd` and `RelationshipRemove` are the
same in both versions.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub_sdk import InfrahubClientSync
    from infrahub_sdk.schema import MainSchemaTypesAPI

_PROBED_TYPE = "CoreStandardGroupCreateInput"
_PROBED_FIELD = "members"

# Every Infrahub server has this core kind and this relationship of cardinality many, on each branch.
RELATIONSHIP_INPUT_QUERY = (
    f'query RELATIONSHIP_INPUT {{ relationship_input: __type(name: "{_PROBED_TYPE}") '
    "{ inputFields { name type { kind ofType { kind } } } } }"
)


class RelationshipInputUnreadableError(RuntimeError):
    """The answer of Infrahub does not say in which form it takes a relationship.

    `message` (also the exception text) names the GraphQL type and field that were read, and holds
    no text from Infrahub. `next_action` is what an operator does about it.
    """

    def __init__(self) -> None:
        self.message = (
            "Infrahub did not say in which form it takes the peers of a relationship: its GraphQL schema has no "
            f"field `{_PROBED_FIELD}` in the type `{_PROBED_TYPE}`, or the field is neither a list nor an input "
            "object. Infrahub Sync cannot write relationships without this answer."
        )
        self.next_action = (
            "Check that the destination `url` points to an Infrahub server of a version that Infrahub Sync supports, "
            "then start the run again."
        )
        super().__init__(self.message)


def takes_relationship_objects(client: InfrahubClientSync) -> bool:
    """Ask Infrahub whether it takes each relationship of a create or an update as an object with its peers.

    Sends one query to the client's default branch. An error of the request propagates.

    Raises:
        RelationshipInputUnreadableError: the answer names neither of the two forms.
    """
    answer = client.execute_graphql(query=RELATIONSHIP_INPUT_QUERY)
    kind = _probed_field_kind(answer)
    if kind == "INPUT_OBJECT":
        return True
    if kind == "LIST":
        return False
    raise RelationshipInputUnreadableError


def relationship_objects(data: Mapping[str, Any], node_schema: MainSchemaTypesAPI) -> dict[str, Any]:
    """Return a rendered create or update input with each of its relationships in the form of Infrahub 1.13.

    `data` holds the relationships in the form of Infrahub 1.12 and is not changed. The value of a
    relationship becomes `{"peer": value}` or `{"peers": value}` by its cardinality, so `None`
    becomes `{"peer": None}` and an empty list becomes `{"peers": []}`. Every relationship of the
    kind is covered, the profile and group relationships included. Attributes, `id` and `hfid`
    keep their value.
    """
    peers_key = {
        relationship.name: "peers" if relationship.cardinality == "many" else "peer"
        for relationship in node_schema.relationships
    }
    return {name: {peers_key[name]: value} if name in peers_key else value for name, value in data.items()}


def owners_of_written_fields(
    data: Mapping[str, Any], node_schema: MainSchemaTypesAPI, *, owner_id: str, without_owners: Collection[str] = ()
) -> dict[str, Any]:
    """Return a create input whose owner is in the form of Infrahub 1.13: `owners` on each field it writes.

    `data` is the result of `relationship_objects` for a create rendered with the owner
    `owner_id`, as Infrahub 1.12 takes it: `owner` on an attribute, `_relation__owner` on each peer.
    Infrahub 1.13 deprecates the first and refuses the second. An attribute gets `owners` when it
    was rendered with `owner`, so a null attribute gets none in both versions. A relationship gets
    `owners` also when it has no peer, except the ones that `without_owners` names.
    """
    owners = [{"id": owner_id}]
    attributes = set(node_schema.attribute_names)
    relationships = set(node_schema.relationship_names)
    converted: dict[str, Any] = {}
    for name, value in data.items():
        if name in relationships:
            converted[name] = {key: _without_link_owner(peers) for key, peers in value.items()}
            if name not in without_owners:
                converted[name]["owners"] = owners
        elif name in attributes and "owner" in value:
            converted[name] = {**{key: item for key, item in value.items() if key != "owner"}, "owners": owners}
        else:
            converted[name] = value
    return converted


def _without_link_owner(peers: Any) -> Any:  # the value of `peer` or `peers`
    if isinstance(peers, list):
        return [_without_link_owner(peer) for peer in peers]
    if isinstance(peers, Mapping):
        return {key: value for key, value in peers.items() if key != "_relation__owner"}
    return peers


def _probed_field_kind(answer: Mapping[str, Any] | None) -> str | None:
    """The GraphQL kind of the probed field without its non-null wrapper, or `None` when the answer has none."""
    probed_type = answer.get("relationship_input") if isinstance(answer, Mapping) else None
    fields = probed_type.get("inputFields") if isinstance(probed_type, Mapping) else None
    for field in fields if isinstance(fields, list) else ():
        if isinstance(field, Mapping) and field.get("name") == _PROBED_FIELD:
            field_type = field.get("type")
            if isinstance(field_type, Mapping) and field_type.get("kind") == "NON_NULL":
                field_type = field_type.get("ofType")
            return field_type.get("kind") if isinstance(field_type, Mapping) else None
    return None
