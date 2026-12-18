"""The adapter reads a kind's schema from its own mapping, never from the SDK's manager.

An ``InfrahubNodeSync`` built with an explicit schema — directly, or through
``from_graphql(..., schema=...)`` — never registers that schema in
``client.schema.cache``. ``SchemaManagerSync.get()`` therefore misses and issues
``GET /api/schema``. The adapter paths exercised here resolve a kind's schema from the
adapter's own loaded mapping, so they issue no request at all.

Each test drives a real SDK node and a real client whose schema cache is empty and whose
HTTP layer raises on any use, so an added schema fetch fails the test rather than passing
silently.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NoReturn, cast

import pytest
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.node import Attribute, InfrahubNodeSync
from infrahub_sdk.schema.main import (
    AttributeKind,
    AttributeSchemaAPI,
    NodeSchemaAPI,
    RelationshipCardinality,
    RelationshipSchemaAPI,
)

from infrahub_sync import (
    SchemaMappingField,
    SchemaMappingModel,
    SyncAdapter,
    SyncConfig,
)
from infrahub_sync.adapters.infrahub import InfrahubAdapter, resolve_peer_node, update_node

if TYPE_CHECKING:
    from collections.abc import MutableMapping

    from infrahub_sdk.schema import MainSchemaTypesAPI

KIND = "TestingWidget"


class _SchemaFetchAttemptedError(RuntimeError):
    """Raised in place of any HTTP call the adapter is not supposed to make."""


def _node_schema() -> NodeSchemaAPI:
    """A kind with one attribute and no relationships, built in-process."""
    return NodeSchemaAPI(
        name="Widget",
        namespace="Testing",
        attributes=[AttributeSchemaAPI(name="name", kind=AttributeKind.TEXT, optional=False)],
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> InfrahubClientSync:
    """A real client whose schema cache is empty and whose transport always fails.

    ``_get``/``_post`` are the two methods ``SchemaManagerSync._fetch`` goes through, so
    replacing them turns any schema request into a test failure rather than a real socket.
    """
    # No token: the client never reaches the network, and an unauthenticated client
    # starts with the same empty schema cache these tests depend on.
    built = InfrahubClientSync(address="http://localhost:8000", config=Config(api_token=None))

    def _refuse(*_args: object, **_kwargs: object) -> NoReturn:
        msg = "the adapter issued an HTTP request it should not need"
        raise _SchemaFetchAttemptedError(msg)

    monkeypatch.setattr(built, "_get", _refuse)
    monkeypatch.setattr(built, "_post", _refuse)
    return built


def _adapter(client: InfrahubClientSync, schema: MutableMapping[str, MainSchemaTypesAPI]) -> InfrahubAdapter:
    """An adapter holding the loaded schema mapping, bypassing the live ``__init__``."""
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    adapter.client = client
    adapter.schema = schema
    adapter.config = SyncConfig(
        name="test",
        source=SyncAdapter(name="src", adapter="x:x"),
        destination=SyncAdapter(name="dst", adapter="x:x"),
        order=[KIND],
        schema_mapping=[
            SchemaMappingModel(
                name=KIND,
                mapping=KIND,
                identifiers=["name"],
                fields=[SchemaMappingField(name="name", mapping="name")],
            ),
        ],
    )
    return adapter


def test_the_schema_manager_would_fetch_for_such_a_node(client: InfrahubClientSync) -> None:
    """The hazard this guards against: the manager misses and reaches for the network."""
    InfrahubNodeSync(client=client, schema=_node_schema(), branch="main", data={"id": "w1"})

    with pytest.raises(_SchemaFetchAttemptedError):
        client.schema.get(kind=KIND, branch="main")


def test_conversion_of_an_uncached_node_issues_no_request(client: InfrahubClientSync) -> None:
    """``infrahub_node_to_diffsync`` converts from the adapter's mapping alone."""
    schema = _node_schema()
    adapter = _adapter(client, {KIND: schema})
    node = InfrahubNodeSync(
        client=client, schema=schema, branch="main", data={"id": "w1", "name": {"value": "widget-a"}}
    )

    data = adapter.infrahub_node_to_diffsync(node=node)

    assert data == {"local_id": "w1", "name": "widget-a"}
    assert not client.schema.cache, "conversion must not populate the schema cache either"


def test_peer_resolution_of_an_uncached_store_node_issues_no_request(client: InfrahubClientSync) -> None:
    """The peer path: completeness is judged from the caller's mapping, not a fetch."""
    schema = _node_schema()
    node = InfrahubNodeSync(
        client=client, schema=schema, branch="main", data={"id": "w1", "name": {"value": "widget-a"}}
    )
    client.store.set(node=node, key="w1")

    peer_node = resolve_peer_node(
        key="w1",
        rel_schema=RelationshipSchemaAPI(name="widget", peer=KIND, cardinality=RelationshipCardinality.ONE),
        peer_schema=schema,
        store=client.store,
        client=client,
        fallback=True,
        schemas={KIND: schema},
    )

    assert peer_node is node
    assert not client.schema.cache


def test_peer_resolution_refetches_an_incomplete_store_node_of_a_mapped_kind(client: InfrahubClientSync) -> None:
    """A stored peer missing a required value, of a kind in the mapping, is re-fetched."""
    schema = _node_schema()
    node = InfrahubNodeSync(client=client, schema=schema, branch="main", data={"id": "w1"})
    client.store.set(node=node, key="w1")

    with pytest.raises(_SchemaFetchAttemptedError):
        resolve_peer_node(
            key="w1",
            rel_schema=RelationshipSchemaAPI(name="widget", peer=KIND, cardinality=RelationshipCardinality.ONE),
            peer_schema=schema,
            store=client.store,
            client=client,
            fallback=True,
            schemas={KIND: schema},
        )


def _resolve_stored_node_with_site(client: InfrahubClientSync, site: dict[str, str] | None) -> InfrahubNodeSync:
    """Store a node of a kind whose `site` relationship is required, then resolve it as a peer.

    Returns the stored node; the resolution raises `_SchemaFetchAttemptedError` if it re-fetches.
    """
    schema = _node_schema()
    schema.relationships = [
        RelationshipSchemaAPI(name="site", peer="TestingSite", cardinality=RelationshipCardinality.ONE, optional=False)
    ]
    data = {"id": "w1", "name": {"value": "widget-a"}, **({"site": site} if site else {})}
    node = InfrahubNodeSync(client=client, schema=schema, branch="main", data=data)
    client.store.set(node=node, key="w1")
    peer_node = resolve_peer_node(
        key="w1",
        rel_schema=RelationshipSchemaAPI(name="widget", peer=KIND, cardinality=RelationshipCardinality.ONE),
        peer_schema=schema,
        store=client.store,
        client=client,
        fallback=True,
        schemas={KIND: schema},
    )
    assert peer_node is node
    return node


def test_peer_resolution_refetches_a_store_node_missing_a_required_relationship(client: InfrahubClientSync) -> None:
    """A peer the SDK built through a generic lacks the concrete kind's relationships, so it is re-fetched."""
    with pytest.raises(_SchemaFetchAttemptedError):
        _resolve_stored_node_with_site(client, site=None)


def test_peer_resolution_keeps_a_store_node_with_its_required_relationship(client: InfrahubClientSync) -> None:
    """A stored peer whose required relationship holds an id is complete and is not re-fetched."""
    _resolve_stored_node_with_site(client, site={"id": "s1"})


def test_peer_resolution_keeps_an_incomplete_store_node_of_an_unmapped_kind(client: InfrahubClientSync) -> None:
    """A stored peer whose kind is absent from the mapping is returned as is, unfetched."""
    schema = _node_schema()
    node = InfrahubNodeSync(client=client, schema=schema, branch="main", data={"id": "w1"})
    client.store.set(node=node, key="w1")

    peer_node = resolve_peer_node(
        key="w1",
        rel_schema=RelationshipSchemaAPI(name="widget", peer=KIND, cardinality=RelationshipCardinality.ONE),
        peer_schema=schema,
        store=client.store,
        client=client,
        fallback=True,
        schemas={},
    )

    assert peer_node is node
    assert not client.schema.cache


def test_update_of_an_uncached_node_issues_no_request(client: InfrahubClientSync) -> None:
    """``update_node`` applies attributes using the caller's mapping, not a schema fetch."""
    schema = _node_schema()
    node = InfrahubNodeSync(
        client=client, schema=schema, branch="main", data={"id": "w1", "name": {"value": "widget-a"}}
    )

    changes = update_node(
        node=node, attrs={"name": "widget-b"}, client=client, node_schema=schema, schemas={KIND: schema}
    )

    assert not changes
    assert cast("Attribute", node.name).value == "widget-b"
    assert not client.schema.cache
