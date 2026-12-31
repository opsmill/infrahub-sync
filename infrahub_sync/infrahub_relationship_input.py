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

    The message names the GraphQL type and field that were read, and holds no text from Infrahub.
    """

    def __init__(self) -> None:
        super().__init__(
            "Infrahub did not say in which form it takes the peers of a relationship: its GraphQL schema has no "
            f"field `{_PROBED_FIELD}` in the type `{_PROBED_TYPE}`, or the field is neither a list nor an input "
            "object. Infrahub Sync cannot write relationships without this answer."
        )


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


def _probed_field_kind(answer: Mapping[str, Any]) -> str | None:
    """The GraphQL kind of the probed field without its non-null wrapper, or `None` when the answer has none."""
    probed_type = answer.get("relationship_input")
    fields = probed_type.get("inputFields") if isinstance(probed_type, Mapping) else None
    for field in fields if isinstance(fields, list) else ():
        if isinstance(field, Mapping) and field.get("name") == _PROBED_FIELD:
            field_type = field.get("type")
            if isinstance(field_type, Mapping) and field_type.get("kind") == "NON_NULL":
                field_type = field_type.get("ofType")
            return field_type.get("kind") if isinstance(field_type, Mapping) else None
    return None
