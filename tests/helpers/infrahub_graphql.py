"""An offline Infrahub that accepts only the mutations that its version accepts.

A recording fake accepts any mutation text, so it cannot show that a server refuses a mutation.
`InfrahubGraphQLServer` validates and executes each request with graphql-core against the GraphQL
schema of Infrahub 1.12 or 1.13, reduced to what the writes of two test kinds use, and refuses the
relationship inputs that the resolvers of 1.13 refuse.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from graphql import GraphQLError, build_schema, graphql_sync
from infrahub_sdk.exceptions import GraphQLError as RequestError

from infrahub_sync.adapters.infrahub_relationship_input import RELATIONSHIP_INPUT_QUERY

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo, GraphQLSchema

InfrahubVersion = Literal["1.12", "1.13"]

_SCHEMA_DIRECTORY = Path(__file__).parents[1] / "fixtures" / "infrahub_graphql"
_RELATIONSHIPS = ("member_of_groups", "site", "tags")
# The input fields that have the default `null` in the schema of both versions.
_NULL_DEFAULTS = ("from_pool", "hfid")


@lru_cache
def infrahub_graphql_schema(version: InfrahubVersion) -> GraphQLSchema:
    """Return the reduced schema of one Infrahub version, built once for each test process."""
    file_name = f"infrahub_{version.replace('.', '_')}.graphql"
    return build_schema((_SCHEMA_DIRECTORY / file_name).read_text(encoding="utf-8"))


def relationship_input_answer(version: InfrahubVersion) -> dict[str, Any]:
    """Return the answer of one Infrahub version to the question about its relationship form."""
    result = graphql_sync(infrahub_graphql_schema(version), RELATIONSHIP_INPUT_QUERY)
    assert result.errors is None, result.errors
    assert result.data is not None
    return result.data


class InfrahubGraphQLServer:
    """Take the place of the GraphQL methods of an SDK client, and answer as one Infrahub version does.

    `requests` holds each request, with its variables. `written` holds the name and the `data` of
    each mutation that the version accepted, in order, without the input fields left at their
    default. `uploads` holds the content of each file that a mutation came with.
    """

    def __init__(self, version: InfrahubVersion) -> None:
        self.version = version
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.written: list[tuple[str, dict[str, Any]]] = []
        self.uploads: list[bytes] = []

    @property
    def questions(self) -> int:
        """The number of requests that asked for the relationship form."""
        return sum(query == RELATIONSHIP_INPUT_QUERY for query, _ in self.requests)

    @property
    def mutations(self) -> list[str]:
        """The text of each mutation request."""
        return [query for query, _ in self.requests if query.lstrip().startswith("mutation")]

    def execute_graphql(self, query: str, variables: Mapping[str, Any] | None = None, **_: Any) -> dict[str, Any]:  # noqa: ANN401
        """Return the data of the answer, or raise the error that the SDK raises for a refused request."""
        self.requests.append((query, dict(variables or {})))
        root = {
            "RelationshipAdd": self._write,
            "RelationshipRemove": self._write,
            "TestDocumentUpsert": self._write_node,
            "TestRouterUpsert": self._write_node,
        }
        result = graphql_sync(
            infrahub_graphql_schema(self.version), query, root_value=root, variable_values=dict(variables or {})
        )
        if result.errors:
            raise RequestError(errors=[dict(error.formatted) for error in result.errors], query=query)
        assert result.data is not None
        return result.data

    def execute_graphql_with_file(
        self,
        query: str,
        variables: Mapping[str, Any],
        file_content: Any,  # noqa: ANN401
        **_: Any,  # noqa: ANN401
    ) -> dict[str, Any]:
        """Answer a mutation that comes with a file."""
        self.uploads.append(file_content.read())
        return self.execute_graphql(query, {**variables, "file": "the uploaded file"})

    def _write_node(self, info: GraphQLResolveInfo, data: dict[str, Any], file: str | None = None) -> dict[str, Any]:
        del file
        if self.version == "1.13":
            _refuse_as_infrahub_1_13(data)
        node_id = data.get("id") or f"new-{data['name']['value']}"
        # A peer from a resource pool: the answer names the node that the pool gave.
        return {**self._write(info, data), "object": {"id": node_id, "site": {"node": {"id": "from-the-pool"}}}}

    def _write(self, info: GraphQLResolveInfo, data: dict[str, Any]) -> dict[str, Any]:
        self.written.append((info.field_name, _without_null_defaults(data)))
        return {"ok": True}


def _refuse_as_infrahub_1_13(data: Mapping[str, Any]) -> None:
    """Refuse what the resolver of an upsert refuses and the GraphQL schema of 1.13 accepts."""
    for name in _RELATIONSHIPS:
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
