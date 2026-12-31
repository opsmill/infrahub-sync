"""The two forms in which Infrahub takes the relationships of a create, an update or an upsert.

Infrahub 1.12 takes the peer itself: `site: {id}`, and `tags: [{id}]` for a relationship of
cardinality many. Infrahub 1.13 takes an object that holds the peers: `site: {peer: {id}}` and
`tags: {peers: [{id}]}`. It also takes the owners of an attribute or of a whole relationship as
`owners: [{id}]`, and refuses an owner on one peer. No relationship input is valid in both versions,
so the server is asked which form it takes. infrahub-sdk 1.24 renders the form of Infrahub 1.12 only.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClientSync
    from infrahub_sdk.node import InfrahubNodeSync
    from infrahub_sdk.schema import MainSchemaTypesAPI

_PROBED_TYPE = "CoreStandardGroupCreateInput"
_PROBED_FIELD = "members"
_LINK_OWNER = "_relation__owner"

# Every Infrahub server has this core kind and this relationship of cardinality many, on each branch.
RELATIONSHIP_INPUT_QUERY = (
    f'query RELATIONSHIP_INPUT {{ relationship_input: __type(name: "{_PROBED_TYPE}") '
    "{ inputFields { name type { kind ofType { kind } } } } }"
)


class RelationshipInputUnreadableError(RuntimeError):
    """Raised when the answer of Infrahub does not say in which form it takes a relationship."""

    def __init__(self) -> None:
        super().__init__(
            "Infrahub did not say in which form it takes the peers of a relationship: its GraphQL schema has no "
            f"field `{_PROBED_FIELD}` in the type `{_PROBED_TYPE}`, or the field is neither a list nor an input "
            "object. The sync stopped before it created or updated a node. Check that the `url` of the destination "
            "points to an Infrahub server."
        )


def takes_relationship_objects(client: InfrahubClientSync) -> bool:
    """Ask Infrahub, in one query, whether it takes a relationship as an object that holds its peers.

    Raises:
        RelationshipInputUnreadableError: The answer names neither of the two forms.
    """
    kind = _probed_field_kind(client.execute_graphql(query=RELATIONSHIP_INPUT_QUERY))
    if kind not in {"INPUT_OBJECT", "LIST"}:
        raise RelationshipInputUnreadableError
    return kind == "INPUT_OBJECT"


def _probed_field_kind(answer: Any) -> str | None:  # the answer is read without trusting its shape
    """Return the GraphQL kind of the probed field without its non-null wrapper, or None when there is none."""
    probed_type = answer.get("relationship_input") if isinstance(answer, Mapping) else None
    fields = probed_type.get("inputFields") if isinstance(probed_type, Mapping) else None
    for field in fields if isinstance(fields, list) else ():
        if isinstance(field, Mapping) and field.get("name") == _PROBED_FIELD:
            field_type = field.get("type")
            if isinstance(field_type, Mapping) and field_type.get("kind") == "NON_NULL":
                field_type = field_type.get("ofType")
            return field_type.get("kind") if isinstance(field_type, Mapping) else None
    return None


def relationship_objects(data: Mapping[str, Any], node_schema: MainSchemaTypesAPI) -> dict[str, Any]:
    """Convert the input `data` of a mutation from the form of Infrahub 1.12 to the form of Infrahub 1.13.

    A relationship becomes `{"peer": value}` or `{"peers": value}` by its cardinality, also when
    its value is None or an empty list. The owners that its peers name move to `owners` of the
    relationship, and `owner` of an attribute becomes its `owners`. A field without an owner gets
    none. Every other value is kept, and `data` is not changed.
    """
    cardinalities = {relationship.name: relationship.cardinality for relationship in node_schema.relationships}
    attributes = set(node_schema.attribute_names)
    converted: dict[str, Any] = {}
    for name, value in data.items():
        if name in cardinalities:
            converted[name] = _relationship_object(value, "peers" if cardinalities[name] == "many" else "peer")
        elif name in attributes and value.get("owner"):
            kept = {key: item for key, item in value.items() if key != "owner"}
            converted[name] = {**kept, "owners": [{"id": value["owner"]}]}
        else:
            converted[name] = value
    return converted


def _relationship_object(value: Any, peers_key: str) -> dict[str, Any]:  # one peer, a list or None
    many = isinstance(value, list)
    peers = value if many else [value] if value else []
    # A dict keeps one entry for each owner, in the order of the peers.
    owners = dict.fromkeys(peer[_LINK_OWNER] for peer in peers if peer.get(_LINK_OWNER))
    kept = [{key: item for key, item in peer.items() if key != _LINK_OWNER} for peer in peers]
    converted: dict[str, Any] = {peers_key: kept if many else next(iter(kept), None)}
    if owners:
        converted["owners"] = [{"id": owner} for owner in owners]
    return converted


def render_relationship_objects(node: InfrahubNodeSync) -> None:
    """Make every mutation of `node` hold its relationships and its owners in the form of Infrahub 1.13.

    The SDK renders the mutation of a file object while it saves the node, so the input of every
    mutation can be changed only where the node renders it.
    """
    render = node._generate_input_data

    def render_objects(**kwargs: Any) -> dict[str, dict]:
        rendered = render(**kwargs)
        # The variables and the file of a mutation are named beside its `data`, and stay as they are.
        arguments = rendered["data"]
        return {**rendered, "data": {**arguments, "data": relationship_objects(arguments["data"], node._schema)}}

    node._generate_input_data = render_objects  # ty: ignore[invalid-assignment]  # it passes every argument on
