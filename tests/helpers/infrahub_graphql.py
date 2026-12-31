"""An offline Infrahub that accepts only the GraphQL requests that its version accepts.

A recording fake accepts any mutation text, so it cannot show that a server refuses a mutation
that Infrahub Sync renders. `InfrahubGraphQLServer` validates and executes each request with
graphql-core against the GraphQL schema of Infrahub 1.12 or 1.13, reduced to what the writes of one
test kind use, and refuses the relationship inputs that the resolvers of 1.13 refuse.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeAlias

import httpx
from graphql import GraphQLError, build_schema, graphql_sync
from infrahub_sdk.schema.main import (
    AttributeKind,
    AttributeSchemaAPI,
    NodeSchemaAPI,
    RelationshipCardinality,
    RelationshipKind,
    RelationshipSchemaAPI,
)

from infrahub_sync.infrahub_relationship_input import RELATIONSHIP_INPUT_QUERY

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo, GraphQLSchema

InfrahubVersion: TypeAlias = Literal["1.12", "1.13"]

_SCHEMA_DIRECTORY = Path(__file__).parents[1] / "fixtures" / "infrahub_graphql"
# The input fields that have the default `null` in the schema of both versions.
_NULL_DEFAULTS = ("from_pool", "hfid")


def _relationship(
    name: str, peer: str, cardinality: RelationshipCardinality, kind: RelationshipKind
) -> RelationshipSchemaAPI:
    return RelationshipSchemaAPI(
        id=f"router-{name}", name=name, peer=peer, cardinality=cardinality, kind=kind, optional=True
    )


ROUTER_KIND = "TestRouter"
# The kind that the reduced GraphQL schemas write, as the REST schema of Infrahub describes it.
ROUTER_SCHEMA = NodeSchemaAPI(
    id="router-schema",
    name="Router",
    namespace="Test",
    human_friendly_id=["name__value"],
    attributes=[
        AttributeSchemaAPI(id="router-name", name="name", kind=AttributeKind.TEXT, optional=False, unique=True),
        AttributeSchemaAPI(id="router-description", name="description", kind=AttributeKind.TEXT, optional=True),
    ],
    relationships=[
        _relationship("site", "TestSite", RelationshipCardinality.ONE, RelationshipKind.ATTRIBUTE),
        _relationship("tags", "TestTag", RelationshipCardinality.MANY, RelationshipKind.GENERIC),
        _relationship("member_of_groups", "CoreGroup", RelationshipCardinality.MANY, RelationshipKind.GROUP),
        _relationship("profiles", "CoreProfile", RelationshipCardinality.MANY, RelationshipKind.PROFILE),
    ],
)


@lru_cache
def infrahub_graphql_schema(version: InfrahubVersion) -> GraphQLSchema:
    """The reduced schema of one Infrahub version, built once for each test process."""
    file_name = f"infrahub_{version.replace('.', '_')}.graphql"
    return build_schema((_SCHEMA_DIRECTORY / file_name).read_text(encoding="utf-8"))


def relationship_input_answer(version: InfrahubVersion) -> dict[str, Any]:
    """What `execute_graphql` returns from one Infrahub version for the question about its relationship form."""
    result = graphql_sync(infrahub_graphql_schema(version), RELATIONSHIP_INPUT_QUERY)
    assert result.errors is None, result.errors
    assert result.data is not None
    return result.data


class InfrahubGraphQLServer:
    """Answers GraphQL requests as one Infrahub version does, and records what each accepted mutation wrote.

    `queries` holds the text of every request. `written` holds the name and the `data` of each
    mutation that the version accepted, in order, without the input fields left at their default.
    """

    def __init__(self, version: InfrahubVersion, *, account_id: str) -> None:
        self.version = version
        self.account_id = account_id
        self.queries: list[str] = []
        self.written: list[tuple[str, dict[str, Any]]] = []

    def answer(self, query: str, variables: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """The JSON body of the answer: a refused document gives `data: null` and errors without a path."""
        self.queries.append(query)
        root = {
            "AccountProfile": {"id": self.account_id, "name": {"value": "import-account"}},
            "RelationshipAdd": self._write,
            "RelationshipRemove": self._write,
            "TestRouterCreate": self._write_node,
            "TestRouterUpdate": self._write_node,
        }
        result = graphql_sync(
            infrahub_graphql_schema(self.version), query, root_value=root, variable_values=dict(variables or {})
        )
        body: dict[str, Any] = {"data": result.data}
        if result.errors:
            body["errors"] = [error.formatted for error in result.errors]
        return body

    def request(
        self, url: str, method: object, headers: object, timeout: object, payload: dict[str, Any] | None = None
    ) -> httpx.Response:
        """Answer one HTTP request of an SDK client, given to it as `Config(sync_requester=...)`."""
        del method, headers, timeout
        assert payload is not None, f"only a GraphQL request is answered, not {url!r}"
        body = self.answer(payload["query"], payload.get("variables"))
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    def _write_node(self, info: GraphQLResolveInfo, data: dict[str, Any]) -> dict[str, Any]:
        if self.version == "1.13":
            _refuse_as_infrahub_1_13(data)
        answer = self._write(info, data)
        return {**answer, "object": {"id": data.get("id") or f"new-node-{len(self.written)}"}}

    def _write(self, info: GraphQLResolveInfo, data: dict[str, Any]) -> dict[str, Any]:
        self.written.append((info.field_name, _without_null_defaults(data)))
        return {"ok": True}


def _refuse_as_infrahub_1_13(data: Mapping[str, Any]) -> None:
    """Refuse what the resolver of a create and an update refuses and the GraphQL schema of 1.13 accepts."""
    for name in ROUTER_SCHEMA.relationship_names:
        if name not in data:
            continue
        value = data[name]
        if value is None:
            msg = f"A relationship input cannot be null. To remove peers, use `peer: null` or `peers: []` at {name}"
            raise GraphQLError(msg)
        if "peers" in value and value["peers"] is None:
            msg = f"`peers` cannot be null. To remove all peers, use `peers: []` at {name}.peers"
            raise GraphQLError(msg)
        for peer in value.get("peers") or [value.get("peer")]:
            if peer is not None and peer.get("_relation__owner") is not None:
                msg = f"Links have no owners. Use `owners` on the relationship input at {name}"
                raise GraphQLError(msg)


def _without_null_defaults(value: Any) -> Any:  # noqa: ANN401
    if isinstance(value, Mapping):
        return {
            key: _without_null_defaults(item)
            for key, item in value.items()
            if not (key in _NULL_DEFAULTS and item is None)
        }
    if isinstance(value, list):
        return [_without_null_defaults(item) for item in value]
    return value
