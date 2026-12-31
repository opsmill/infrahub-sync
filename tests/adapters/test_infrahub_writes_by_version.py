"""Infrahub 1.12 and Infrahub 1.13 each accept every mutation that the destination sends.

The requests of a real `InfrahubClientSync` go to an `InfrahubGraphQLServer`, which validates them
against the GraphQL schema of its version. The assertions read what the server accepted, so a
mutation in the form of the other version fails the test.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar
from unittest.mock import patch

import pytest
from diffsync import Adapter, DiffSyncModel
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.node import InfrahubNodeSync, RelatedNodeSync
from infrahub_sdk.schema import BranchSchema, MainSchemaTypesAPI, NodeSchemaAPI

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters import infrahub as infrahub_adapter
from infrahub_sync.adapters.infrahub import InfrahubAdapter, InfrahubModel
from infrahub_sync.adapters.infrahub_relationship_input import RelationshipInputUnreadableError
from tests.helpers.infrahub_graphql import InfrahubGraphQLServer, InfrahubVersion

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from infrahub_sdk.node import InfrahubNode

SITE = NodeSchemaAPI.model_validate(
    {"name": "Site", "namespace": "Test", "attributes": [{"name": "name", "kind": "Text"}]}
)
TAG = NodeSchemaAPI.model_validate(
    {"name": "Tag", "namespace": "Test", "attributes": [{"name": "name", "kind": "Text"}]}
)
POOL = NodeSchemaAPI.model_validate({"name": "SitePool", "namespace": "Test", "inherit_from": ["CoreResourcePool"]})
_RELATIONSHIPS = [
    {"name": "site", "peer": "TestSite", "cardinality": "one", "optional": True},
    {"name": "tags", "peer": "TestTag", "cardinality": "many", "optional": True},
]
ROUTER = NodeSchemaAPI.model_validate(
    {
        "name": "Router",
        "namespace": "Test",
        "attributes": [{"name": "name", "kind": "Text"}, {"name": "description", "kind": "Text", "optional": True}],
        "relationships": _RELATIONSHIPS,
    }
)
DOCUMENT = NodeSchemaAPI.model_validate(
    {
        "name": "Document",
        "namespace": "Test",
        "inherit_from": ["CoreFileObject"],
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": _RELATIONSHIPS,
    }
)
SCHEMAS: dict[str, MainSchemaTypesAPI] = {schema.kind: schema for schema in (SITE, TAG, POOL, ROUTER, DOCUMENT)}

SOURCE = "source-account"
OWNER = "owner-group"
# What an attribute and a peer of the test nodes hold beside their value when a source and an owner are set.
PROTECTED = {"is_protected": True, "source": SOURCE}
LINK = {"_relation__is_protected": True, "_relation__source": SOURCE}
OWNERS = {"owners": [{"id": OWNER}]}


class TestSite(InfrahubModel):
    """DiffSync model of a site."""

    __test__ = False
    _modelname = "TestSite"
    _identifiers = ("name",)
    _attributes = ()

    name: str


class TestTag(TestSite):
    """DiffSync model of a tag."""

    _modelname = "TestTag"


class TestRouter(TestSite):
    """DiffSync model of a router, with a peer and with several peers."""

    _modelname = "TestRouter"
    _attributes: ClassVar[tuple[str, ...]] = ("description", "site", "tags")

    description: str | None = None
    site: str | None = None
    tags: list[str] | None = None


class TestDocument(TestSite):
    """DiffSync model of a file object."""

    _modelname = "TestDocument"
    _attributes: ClassVar[tuple[str, ...]] = ("site", "tags")

    site: str | None = None
    tags: list[str] | None = None


MODELS = (TestSite, TestTag, TestRouter, TestDocument)


class _MemoryRouter(DiffSyncModel):
    """The router of a system that is not Infrahub."""

    _modelname = "TestRouter"
    _identifiers = ("name",)
    _attributes = ("description", "site", "tags")

    name: str
    description: str | None = None
    site: str | None = None
    tags: list[str] | None = None


class _Memory(Adapter):
    """The other side of a sync, held in memory."""

    TestRouter = _MemoryRouter
    top_level: ClassVar[list[str]] = ["TestRouter"]


def _adapter(server: InfrahubGraphQLServer, *, grouped: bool = True, lineage: bool = False) -> InfrahubAdapter:
    """Build a destination on a real SDK client. It holds two sites and three tags, with the id `id-<name>`."""
    client = InfrahubClientSync(config=Config(address="http://infrahub.invalid", default_branch="main"))
    client.schema.set_cache(BranchSchema(hash="test", nodes=SCHEMAS), branch="main")
    client.execute_graphql = server.execute_graphql  # ty: ignore[invalid-assignment]
    client._execute_graphql_with_file = server.execute_graphql_with_file  # ty: ignore[invalid-assignment]
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    Adapter.__init__(adapter)  # noqa: PLC2801  # pylint: disable=non-parent-init-called
    adapter.target = "destination"
    adapter.config = SyncConfig(
        name="t",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="infrahub"),
        schema_mapping=[
            SchemaMappingModel(
                name=model._modelname,
                mapping=model._modelname,
                identifiers=["name"],
                fields=[SchemaMappingField(name=name, mapping=name) for name in ("name", *model._attributes)],
            )
            for model in MODELS
        ],
    )
    adapter.client = client
    adapter.schema = dict(SCHEMAS)
    adapter.source_node = client.create(kind="TestTag", data={"id": SOURCE, "name": "source"}) if lineage else None
    adapter.owner_node = client.create(kind="TestTag", data={"id": OWNER, "name": "owner"}) if lineage else None
    adapter.top_level = ["TestRouter"]  # ty: ignore[invalid-attribute-access]
    adapter.write_batch_size, adapter.write_concurrency = (20, 2) if grouped else (1, 1)
    for model in MODELS:
        setattr(adapter, model._modelname, model)
    for model, names in ((TestSite, ("site-a", "site-b")), (TestTag, ("tag-a", "tag-b", "tag-c"))):
        for name in names:
            peer = model(name=name)
            peer.local_id = f"id-{name}"
            adapter.add(peer)
    return adapter


def _stored(adapter: InfrahubAdapter, model: TestSite) -> Any:  # noqa: ANN401
    """Add a node that Infrahub holds with the id `id-<name>` to the loaded records."""
    model.local_id = f"id-{model.name}"
    adapter.add(model)
    return model


def _peers(version: InfrahubVersion, *names: str, link: Mapping[str, Any] | None = None, owned: bool = False) -> Any:  # noqa: ANN401
    """Return the input of a relationship of cardinality many as one version takes it."""
    peers = [{"id": f"id-{name}", **(link or {})} for name in names]
    if version == "1.13":
        return {"peers": peers, **(OWNERS if owned else {})}
    return [{**peer, "_relation__owner": OWNER} for peer in peers] if owned else peers


def _peer(version: InfrahubVersion, name: str, link: Mapping[str, Any] | None = None, *, owned: bool = False) -> Any:  # noqa: ANN401
    """Return the input of a relationship of cardinality one as one version takes it."""
    if version == "1.13":
        peer = {"id": f"id-{name}", **(link or {})}
        return {"peer": peer, **(OWNERS if owned else {})}
    return _peers(version, name, link=link, owned=owned)[0]


def _value(version: InfrahubVersion, value: str, **properties: Any) -> dict[str, Any]:  # noqa: ANN401
    """Return the input of an attribute with an owner as one version takes it."""
    return {"value": value, **properties, **(OWNERS if version == "1.13" else {"owner": OWNER})}


@pytest.fixture(params=["1.12", "1.13"])
def version(request: pytest.FixtureRequest) -> InfrahubVersion:
    return request.param


@pytest.fixture(params=[True, False], ids=["grouped", "one-by-one"])
def grouped(request: pytest.FixtureRequest) -> bool:
    return request.param


def test_a_create_without_a_source_or_an_owner(version: InfrahubVersion, *, grouped: bool) -> None:
    server = InfrahubGraphQLServer(version)
    adapter = _adapter(server, grouped=grouped)

    model = TestRouter.create(adapter, {"name": "r1"}, {"site": "site-a", "tags": ["tag-a", "tag-b"]})
    adapter.flush_writes()

    link = {"_relation__is_protected": True}
    assert server.written == [
        (
            "TestRouterUpsert",
            {
                "name": {"value": "r1", "is_protected": True},
                "site": _peer(version, "site-a", link),
                "tags": _peers(version, "tag-a", "tag-b", link=link),
            },
        )
    ]
    assert model is not None
    assert model.local_id == "new-r1"


def test_a_create_with_a_source_and_an_owner(version: InfrahubVersion, *, grouped: bool) -> None:
    server = InfrahubGraphQLServer(version)
    adapter = _adapter(server, grouped=grouped, lineage=True)

    # The description is sent as a GraphQL variable, because it holds quotation marks.
    TestRouter.create(
        adapter, {"name": "r1"}, {"description": 'the "first"', "site": "site-a", "tags": ["tag-a", "tag-b"]}
    )
    adapter.flush_writes()

    assert server.written == [
        (
            "TestRouterUpsert",
            {
                "name": _value(version, "r1", **PROTECTED),
                "description": _value(version, 'the "first"', **PROTECTED),
                "site": _peer(version, "site-a", LINK, owned=True),
                "tags": _peers(version, "tag-a", "tag-b", link=LINK, owned=True),
            },
        )
    ]


def test_a_create_without_peers_sets_no_owner_on_the_relationship(version: InfrahubVersion, *, grouped: bool) -> None:
    server = InfrahubGraphQLServer(version)
    adapter = _adapter(server, grouped=grouped, lineage=True)

    TestRouter.create(adapter, {"name": "r1"}, {"site": None, "tags": []})
    adapter.flush_writes()

    assert server.written == [
        ("TestRouterUpsert", {"name": _value(version, "r1", **PROTECTED), "tags": _peers(version)})
    ]


def test_an_update_of_a_peer_and_of_an_attribute(version: InfrahubVersion, *, grouped: bool) -> None:
    server = InfrahubGraphQLServer(version)
    adapter = _adapter(server, grouped=grouped, lineage=True)
    router = _stored(adapter, TestRouter(name="r1", site="site-a"))

    router.update({"site": "site-b", "description": "new"})
    adapter.flush_writes()

    assert server.written == [
        (
            "TestRouterUpsert",
            {
                "id": "id-r1",
                "description": _value(version, "new", source=SOURCE),
                "site": _peer(version, "site-b", {"_relation__source": SOURCE}, owned=True),
            },
        )
    ]


def test_an_update_of_the_peers_sends_the_same_requests_to_both_versions(
    version: InfrahubVersion, *, grouped: bool
) -> None:
    server = InfrahubGraphQLServer(version)
    adapter = _adapter(server, grouped=grouped, lineage=True)
    router = _stored(adapter, TestRouter(name="r1", tags=["tag-a", "tag-b"]))

    router.update({"tags": ["tag-b", "tag-c"]})
    adapter.flush_writes()

    link = {"_relation__source": SOURCE, "_relation__owner": OWNER}
    assert server.written == [
        ("RelationshipAdd", {"id": "id-r1", "name": "tags", "nodes": [{"id": "id-tag-c", **link}]}),
        ("RelationshipRemove", {"id": "id-r1", "name": "tags", "nodes": [{"id": "id-tag-a"}]}),
    ]


def test_an_update_that_empties_a_relationship_sends_no_empty_input(version: InfrahubVersion) -> None:
    """The last peers are removed with their ids, and a peer of cardinality one is not removed."""
    server = InfrahubGraphQLServer(version)
    adapter = _adapter(server)
    router = _stored(adapter, TestRouter(name="r1", site="site-a", tags=["tag-a"]))

    router.update({"site": None, "tags": []})
    adapter.flush_writes()

    assert server.written == [
        ("RelationshipRemove", {"id": "id-r1", "name": "tags", "nodes": [{"id": "id-tag-a"}]}),
        ("TestRouterUpsert", {"id": "id-r1"}),
    ]


def test_an_update_of_a_node_that_is_read_first(version: InfrahubVersion, *, grouped: bool) -> None:
    """The node comes with its relationships, which are sent back with it and have no owner in the input."""
    server = InfrahubGraphQLServer(version)
    adapter = _adapter(server, grouped=grouped, lineage=True)
    router = TestRouter(name="r1", description="old")
    adapter.add(router)
    data = {"id": "id-r1", "name": "r1", "site": {"id": "id-site-a"}, "tags": [{"id": "id-tag-a"}]}
    node = InfrahubNodeSync(client=adapter.client, schema=ROUTER, data=data)

    with patch.object(adapter.client, "get", return_value=node):
        router.update({"description": "new"})
        adapter.flush_writes()

    assert server.written == [
        (
            "TestRouterUpsert",
            {
                "id": "id-r1",
                "name": {"value": "r1"},
                "description": _value(version, "new", source=SOURCE),
                "site": _peer(version, "site-a"),
                "tags": _peers(version, "tag-a"),
            },
        )
    ]


def test_an_update_with_a_peer_from_a_resource_pool(
    version: InfrahubVersion, monkeypatch: pytest.MonkeyPatch, *, grouped: bool
) -> None:
    server = InfrahubGraphQLServer(version)
    adapter = _adapter(server, grouped=grouped, lineage=True)
    router = _stored(adapter, TestRouter(name="r1"))
    pool = InfrahubNodeSync(client=adapter.client, schema=POOL, data={"id": "pool-1"})
    monkeypatch.setattr(infrahub_adapter, "resolve_peer_node", lambda **_kwargs: pool)
    # The node that the pool gave is read after the mutation.
    monkeypatch.setattr(RelatedNodeSync, "fetch", lambda *_args, **_kwargs: None)

    router.update({"site": "the pool"})
    adapter.flush_writes()

    allocation = {"from_pool": {"id": "pool-1"}}
    expected = {"peer": allocation} if version == "1.13" else allocation
    assert server.written == [("TestRouterUpsert", {"id": "id-r1", "site": expected})]


def _with_content(build: Callable[..., InfrahubNode], content: bytes) -> Callable[..., Any]:
    def _build(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        node = build(*args, **kwargs)
        node.upload_from_bytes(content, name="document.txt")
        return node

    return _build


def test_a_create_of_a_file_object_keeps_its_file(version: InfrahubVersion, *, grouped: bool) -> None:
    """`save` renders and sends the mutation of a file object, also when the other writes are grouped."""
    server = InfrahubGraphQLServer(version)
    adapter = _adapter(server, grouped=grouped, lineage=True)

    with patch.object(adapter.client, "create", _with_content(adapter.client.create, b"content")):
        TestDocument.create(adapter, {"name": 'd "1"'}, {"site": "site-a", "tags": ["tag-a"]})
        adapter.flush_writes()

    assert server.uploads == [b"content"]
    assert "file: $file" in server.mutations[0]
    assert server.written == [
        (
            "TestDocumentUpsert",
            {
                "name": _value(version, 'd "1"', **PROTECTED),
                "site": _peer(version, "site-a", LINK, owned=True),
                "tags": _peers(version, "tag-a", link=LINK, owned=True),
            },
        )
    ]


def test_an_update_of_a_file_object_keeps_its_file(version: InfrahubVersion, *, grouped: bool) -> None:
    server = InfrahubGraphQLServer(version)
    adapter = _adapter(server, grouped=grouped)
    document = _stored(adapter, TestDocument(name="d1", site="site-a"))

    with patch.object(infrahub_adapter, "InfrahubNodeSync", _with_content(InfrahubNodeSync, b"new")):  # ty: ignore[invalid-argument-type]
        document.update({"site": "site-b"})
        adapter.flush_writes()

    assert server.uploads == [b"new"]
    assert server.written == [("TestDocumentUpsert", {"id": "id-d1", "site": _peer(version, "site-b")})]


def _source() -> _Memory:
    source = _Memory()
    for index in range(5):
        source.add(_MemoryRouter(name=f"r{index}", site="site-a", tags=["tag-a"]))
    return source


def _destination(server: InfrahubGraphQLServer, *, grouped: bool) -> InfrahubAdapter:
    """Return a destination that holds the routers `r0` and `r1` at another site."""
    adapter = _adapter(server, grouped=grouped)
    for index in range(2):
        _stored(adapter, TestRouter(name=f"r{index}", site="site-b", tags=["tag-a"]))
    return adapter


def test_infrahub_is_asked_once_for_all_the_syncs_of_an_adapter(version: InfrahubVersion, *, grouped: bool) -> None:
    server = InfrahubGraphQLServer(version)
    adapter = _destination(server, grouped=grouped)
    source = _source()

    adapter.sync_from(source)
    source.add(_MemoryRouter(name="r5", site="site-a"))
    adapter.sync_from(source)

    assert len(server.written) == 6
    assert server.questions == 1
    # The question comes before every other request.
    assert "RELATIONSHIP_INPUT" in server.requests[0][0]


def test_a_diff_asks_nothing(version: InfrahubVersion) -> None:
    server = InfrahubGraphQLServer(version)

    assert _destination(server, grouped=True).diff_from(_source()).has_diffs()

    assert server.requests == []


def test_a_sync_from_infrahub_asks_nothing(version: InfrahubVersion) -> None:
    server = InfrahubGraphQLServer(version)
    destination = _source()

    destination.sync_from(_destination(server, grouped=True))

    assert [router.get_attrs()["site"] for router in destination.get_all("TestRouter")] == ["site-b", "site-b"]
    assert server.requests == []


@pytest.mark.parametrize("stored", [0, 5], ids=["create", "update"])
def test_an_unreadable_answer_stops_the_sync_before_a_write(
    monkeypatch: pytest.MonkeyPatch, stored: int, *, grouped: bool
) -> None:
    server = InfrahubGraphQLServer("1.13")
    adapter = _adapter(server, grouped=grouped, lineage=True)
    for index in range(stored):
        _stored(adapter, TestRouter(name=f"r{index}", site="site-b", tags=["tag-b"]))
    requests: list[str] = []

    def _answer(query: str, **_: Any) -> dict[str, Any]:  # noqa: ANN401
        requests.append(query)
        return {"relationship_input": None}

    monkeypatch.setattr(adapter.client, "execute_graphql", _answer)

    with pytest.raises(RelationshipInputUnreadableError, match="stopped before it created or updated a node"):
        adapter.sync_from(_source())

    assert len(requests) == 1
    assert "RELATIONSHIP_INPUT" in requests[0]
