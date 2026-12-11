import re
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import httpx
import pytest
from diffsync import Adapter
from infrahub_sdk.exceptions import AuthenticationError

from infrahub_sync.cache.cursors import CursorTier

if TYPE_CHECKING:
    from infrahub_sync.adapters.infrahub import InfrahubAdapter
    from infrahub_sync.cache.cursors import CursorState
    from tests.plan.infrahub_warm_fixtures import WarmDestination, WarmNodes


def _make_adapter(schema_kinds: list[str]) -> "InfrahubAdapter":
    """Build an InfrahubAdapter with stubbed `schema` and `client`.

    The real ctor pulls live schema + accounts from Infrahub. Patch
    those out so the constructor can complete with an in-memory schema.
    """
    from infrahub_sync import SchemaMappingModel, SyncAdapter, SyncConfig
    from infrahub_sync.adapters.infrahub import InfrahubAdapter

    config = SyncConfig(
        name="t",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="infrahub"),
        schema_mapping=[SchemaMappingModel(name=k, mapping="anything", identifiers=["name"]) for k in schema_kinds],
    )

    fake_client = MagicMock()
    fake_client.schema.all.return_value = {k: MagicMock() for k in schema_kinds}
    fake_client.get.return_value = None
    # The SDK settings a full read sets for the length of the call.
    fake_client.pagination_size = 50
    fake_client.max_concurrent_execution = 1
    # Build an adapter, then overwrite client/schema rather than running
    # the constructor's I/O. Skip __init__ entirely.
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    # The DiffSync part only: the read loop stores each record in the adapter's store.
    Adapter.__init__(adapter)  # noqa: PLC2801 - the Infrahub constructor reads the server
    adapter.target = "test"
    adapter.config = config
    adapter.client = fake_client
    adapter.schema = {k: MagicMock() for k in schema_kinds}
    return adapter


def test_cursor_tier_is_timestamp_for_known_kinds() -> None:
    adapter = _make_adapter(["InfraDevice", "InfraInterfaceL2L3"])
    assert adapter.cursor_tier_for("InfraDevice") is CursorTier.TIMESTAMP


def test_cursor_tier_is_none_for_unknown_kinds() -> None:
    adapter = _make_adapter(["InfraDevice"])
    assert adapter.cursor_tier_for("MissingFromSchema") is CursorTier.NONE


def test_cursor_tier_is_none_for_a_builtin_kind_read_with_metadata() -> None:
    """Only the full read marks the nodes Infrahub created itself, so a built-in kind stays cold."""
    adapter = _make_adapter(["IpamNamespace", "InfraDevice"])
    adapter.target = "destination"
    adapter.metadata_read = True
    assert adapter.cursor_tier_for("IpamNamespace") is CursorTier.NONE


def test_cursor_tier_is_timestamp_for_a_mapped_kind_read_with_metadata() -> None:
    adapter = _make_adapter(["IpamNamespace", "InfraDevice"])
    adapter.target = "destination"
    adapter.metadata_read = True
    assert adapter.cursor_tier_for("InfraDevice") is CursorTier.TIMESTAMP


def test_cursor_tier_is_none_for_a_kind_not_in_the_schema_read_with_metadata() -> None:
    adapter = _make_adapter(["InfraDevice"])
    adapter.target = "destination"
    adapter.metadata_read = True
    assert adapter.cursor_tier_for("MissingFromSchema") is CursorTier.NONE


def test_the_product_adapter_defines_no_safe_cursor() -> None:
    """No Infrahub server provides a safe lower bound yet, so every plan reads in full (FR-016)."""
    from infrahub_sync.adapters.infrahub import InfrahubAdapter

    assert not hasattr(InfrahubAdapter, "safe_cursor_before_load")


def test_list_changed_since_uses_updated_at_filter(tmp_path: Path) -> None:
    """Pass the saved safe cursor unchanged to the updated-at filter of the full read's selection."""
    from infrahub_sync.cache.cursors import CursorState
    from infrahub_sync.cache.incremental import load_cursors, persist_cursors

    adapter = _make_adapter(["InfraDevice"])
    fake_node = MagicMock()
    adapter.client.filters.return_value = [fake_node]  # ty: ignore[unresolved-attribute]
    fake_model = MagicMock()
    fake_model._identifiers = ("name",)
    fake_model._attributes = ("description",)
    adapter.InfraDevice = fake_model  # ty: ignore[unresolved-attribute]

    # Stub infrahub_node_to_diffsync to bypass complex node→dict logic.
    adapter.infrahub_node_to_diffsync = MagicMock(return_value={"local_id": "1", "name": "leaf1"})  # ty: ignore[invalid-assignment]

    # This tests saved-cursor pass-through, not the server's filter semantics.
    path = tmp_path / "cursors.json"
    persist_cursors(
        path,
        side="A",
        cursors={"InfraDevice": CursorState(tier=CursorTier.TIMESTAMP, value="2026-05-17T09:59:59Z", safe=True)},
    )
    cursor = load_cursors(path, side="A")["InfraDevice"]
    assert cursor.safe
    rows = list(adapter.list_changed_since("InfraDevice", cursor))

    adapter.client.filters.assert_called_once_with(  # ty: ignore[unresolved-attribute]
        kind="InfraDevice",
        include=["name", "description"],
        populate_store=True,
        node_metadata__updated_at__after="2026-05-17T09:59:59Z",
    )
    adapter.client.all.assert_not_called()  # ty: ignore[unresolved-attribute]
    assert rows == [{"local_id": "1", "name": "leaf1"}]


def test_list_changed_since_raises_for_unknown_model() -> None:

    from infrahub_sync.cache.cursors import CursorState

    adapter = _make_adapter(["InfraDevice"])
    with pytest.raises(NotImplementedError):
        list(
            adapter.list_changed_since(
                "MissingKind", CursorState(tier=CursorTier.TIMESTAMP, value="2026-01-01T00:00:00Z")
            )
        )


def test_list_existing_ids_yields_unique_ids() -> None:
    adapter = _make_adapter(["InfraDevice"])

    # Stub two fake nodes; the adapter calls client.all → 2 nodes.
    fake_node_a = MagicMock()
    fake_node_b = MagicMock()
    adapter.client.all.return_value = [fake_node_a, fake_node_b]  # ty: ignore[unresolved-attribute]

    # Stub infrahub_node_to_diffsync to return predictable payloads
    payloads = [{"local_id": "1", "name": "leaf1"}, {"local_id": "2", "name": "leaf2"}]
    adapter.infrahub_node_to_diffsync = MagicMock(side_effect=payloads)  # ty: ignore[invalid-assignment]

    # Stub the model class so `model_cls(**payload).get_unique_id()` returns
    # the local_id (or any predictable value tied to the payload).
    fake_model = MagicMock()
    fake_model._identifiers = ("name",)

    def _make_instance(**payload: Any) -> MagicMock:  # noqa: ANN401
        instance = MagicMock()
        instance.get_unique_id.return_value = payload["local_id"]
        return instance

    fake_model.side_effect = _make_instance
    adapter.InfraDevice = fake_model  # ty: ignore[unresolved-attribute]

    ids = list(adapter.list_existing_ids("InfraDevice"))

    adapter.client.all.assert_called_once_with(  # ty: ignore[unresolved-attribute]
        kind="InfraDevice",
        include=["name"],
        populate_store=False,
    )
    assert ids == ["1", "2"]


def test_list_existing_ids_raises_for_unknown_model() -> None:

    adapter = _make_adapter(["InfraDevice"])
    with pytest.raises(NotImplementedError):
        list(adapter.list_existing_ids("MissingKind"))


def test_model_loader_requests_identifiers_and_mapped_attributes() -> None:
    adapter = _make_adapter(["InfraDevice"])
    fake_node = MagicMock()
    adapter.client.all.return_value = [fake_node]  # ty: ignore[unresolved-attribute]
    adapter.infrahub_node_to_diffsync = MagicMock(  # ty: ignore[invalid-assignment]
        return_value={"local_id": "device-id", "device": "leaf1", "name": "eth0", "description": "test"}
    )
    fake_model = MagicMock()
    fake_model._identifiers = ("device", "name")
    fake_model._attributes = ("description", "name")
    fake_item = MagicMock()
    fake_item.get_unique_id.return_value = "leaf1"
    fake_model.return_value = fake_item
    # `update_or_add_model_instance` returns the stored model and whether it was created.
    adapter.update_or_add_model_instance = MagicMock(return_value=(fake_item, True))  # ty: ignore[invalid-assignment]

    adapter.model_loader("InfraDevice", fake_model)

    adapter.client.all.assert_called_once_with(  # ty: ignore[unresolved-attribute]
        kind="InfraDevice",
        include=["device", "name", "description"],
        populate_store=True,
        include_metadata=False,
    )


def test_timestamp_source_has_no_established_safe_bound() -> None:
    """Require full extraction when Infrahub supplies no safe bound."""
    from infrahub_sync.cache.cursors import capture_safe_cursor

    adapter = _make_adapter(["InfraDevice"])
    assert capture_safe_cursor(adapter, "InfraDevice", CursorTier.TIMESTAMP) is None


# ---------------------------------------------------------------------------
# The changed-node read over the filtering fake client (spec 038 FR-013)
# ---------------------------------------------------------------------------

_SELECTION_KEYS = ("only", "include", "exclude", "prefetch_relationships")


def _warm_destination(nodes: "WarmNodes", *, page_size: int | None = None) -> "WarmDestination":
    """A destination over a new client, set up as the start of a plan sets it up."""
    from tests.plan.infrahub_warm_fixtures import WarmClient, WarmDestination

    destination = WarmDestination(WarmClient(nodes, pagination_size=page_size))
    destination.resolve_lineage()
    destination.resolve_metadata_read()
    return destination


def _reads(destination: "WarmDestination") -> list[tuple[str, dict[str, Any]]]:
    """The node reads the destination's client received: its `all` and `filters` calls."""
    client = destination.client
    return [(name, kwargs) for name, kwargs in client.calls if name in {"all", "filters"}]  # ty: ignore[unresolved-attribute]


def _warm_cursor() -> "CursorState":
    from infrahub_sync.cache.cursors import CursorState
    from tests.plan.infrahub_warm_fixtures import WARM_CURSOR

    return CursorState(tier=CursorTier.TIMESTAMP, value=WARM_CURSOR, safe=True)


def test_changed_node_read_uses_the_field_selection_of_the_full_read() -> None:
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, seeded_nodes

    nodes = seeded_nodes()
    nodes.change(DEVICE_KIND, "device-1", "description", "edge")

    # A new client for each read: the SDK store keeps every node a client read.
    full = _warm_destination(nodes)
    full.model_loader(model_name=DEVICE_KIND, model=full.LabDevice)
    ((full_name, full_kwargs),) = [read for read in _reads(full) if "ids" not in read[1]]

    warm = _warm_destination(nodes)
    list(warm.list_changed_since(DEVICE_KIND, _warm_cursor()))
    ((warm_name, warm_kwargs),) = [read for read in _reads(warm) if "ids" not in read[1]]

    # `client.all` accepts no filter, so the changed-node read goes through `client.filters`.
    assert (full_name, warm_name) == ("all", "filters")
    assert full_kwargs["kind"] == warm_kwargs["kind"] == DEVICE_KIND
    assert {key: full_kwargs.get(key) for key in _SELECTION_KEYS} == {
        key: warm_kwargs.get(key) for key in _SELECTION_KEYS
    }
    assert "only" in warm_kwargs
    assert warm_kwargs["node_metadata__updated_at__after"] == _warm_cursor().value
    assert not warm_kwargs.get("include_metadata", False)


@pytest.mark.parametrize("peer_count", [1, 100, 1_000])
def test_changed_node_read_reads_missing_peers_in_pages_of_ids(peer_count: int) -> None:
    """One node page, then one request per page of peer ids (research R13)."""
    from tests.plan.infrahub_warm_fixtures import (
        AFTER_CURSOR,
        BEFORE_CURSOR,
        DEVICE_KIND,
        TAG_KIND,
        WarmNodes,
        device_row,
        named_row,
    )

    page_size = 50
    nodes = WarmNodes()
    tags = tuple(f"tag-{index}" for index in range(peer_count))
    for tag in tags:
        nodes.add(TAG_KIND, named_row(tag, tag), at=BEFORE_CURSOR)
    # Tags only: a site would be a second peer kind and a request of its own.
    nodes.add(DEVICE_KIND, device_row("device-1", "edge-01", tags=tags, at=AFTER_CURSOR), at=AFTER_CURSOR)

    destination = _warm_destination(nodes, page_size=page_size)
    rows = list(destination.list_changed_since(DEVICE_KIND, _warm_cursor()))

    reads = _reads(destination)
    pages = -(-peer_count // page_size)
    assert len(reads) == 1 + pages
    (node_name, node_kwargs), *peer_reads = reads
    assert node_name == "filters"
    assert "ids" not in node_kwargs
    for name, kwargs in peer_reads:
        assert name == "filters"
        assert kwargs["kind"] == TAG_KIND
        assert kwargs["limit"] == len(kwargs["ids"]) <= page_size
    assert sorted(peer_id for _, kwargs in peer_reads for peer_id in kwargs["ids"]) == sorted(tags)
    assert destination.client.peers_read == peer_count  # ty: ignore[unresolved-attribute]
    assert [row["local_id"] for row in rows] == ["device-1"]
    assert sorted(rows[0]["tags"]) == sorted(tags)


def test_changed_node_read_bound_is_exclusive() -> None:
    """A node stamped exactly at the cursor is not returned; one stamped after it is."""
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, WARM_CURSOR, seeded_nodes

    nodes = seeded_nodes()
    assert nodes.updated_at(DEVICE_KIND, "device-3") == WARM_CURSOR
    nodes.change(DEVICE_KIND, "device-2", "description", "edge", at="2026-11-01T00:00:01+00:00")

    destination = _warm_destination(nodes)
    rows = list(destination.list_changed_since(DEVICE_KIND, _warm_cursor()))

    assert [row["local_id"] for row in rows] == ["device-2"]
    assert rows[0]["description"] == "edge"


# ---------------------------------------------------------------------------
# The id-only read of a destination kind (spec 038 FR-007, research R5)
# ---------------------------------------------------------------------------


def _id_queries(destination: "WarmDestination") -> list[str]:
    """Record the text of every GraphQL query the id-only read sends, and return the list."""
    client = destination.client
    queries: list[str] = []
    execute = client.execute_graphql

    def recording_execute(*args: Any, **kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
        queries.append(kwargs["query"])
        return execute(*args, **kwargs)

    client.execute_graphql = recording_execute  # ty: ignore[invalid-assignment]
    return queries


def _id_reads(destination: "WarmDestination") -> list[dict[str, Any]]:
    """The id-only reads the destination's client received: kind, offset and limit of each page."""
    return [kwargs for name, kwargs in destination.client.calls if name == "id_only"]  # ty: ignore[unresolved-attribute]


def test_existing_local_ids_query_asks_for_the_id_only() -> None:
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, seeded_nodes

    destination = _warm_destination(seeded_nodes())
    queries = _id_queries(destination)

    ids = list(destination.list_existing_local_ids(DEVICE_KIND))

    assert ids == ["device-1", "device-2", "device-3"]
    assert queries
    for query in queries:
        compact = re.sub(r"\s+", "", query)
        assert f"{DEVICE_KIND}(" in compact
        assert "edges{node{id}}" in compact
        for field in ("name", "description", "site", "tags", "display_label", "__typename"):
            assert not re.search(rf"\b{field}\b", query)
    assert _reads(destination) == []


@pytest.mark.parametrize("page_size", [1, 2, 3])
def test_existing_local_ids_reads_several_pages_with_the_page_size_of_the_full_read(page_size: int) -> None:
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, seeded_nodes

    destination = _warm_destination(seeded_nodes(), page_size=page_size)

    ids = list(destination.list_existing_local_ids(DEVICE_KIND))

    assert ids == ["device-1", "device-2", "device-3"]
    pages = _id_reads(destination)
    assert [page["offset"] for page in pages] == list(range(0, 3, page_size))
    assert all(page["kind"] == DEVICE_KIND and page["limit"] == page_size for page in pages)
    assert destination.client.ids_returned == 3  # ty: ignore[unresolved-attribute]


def test_existing_local_ids_sends_no_read_time() -> None:
    """No page names a time (`at`): the time of the sync host is not a time of the Infrahub server."""
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, seeded_nodes

    destination = _warm_destination(seeded_nodes(), page_size=1)
    client = destination.client
    sent: list[dict[str, Any]] = []
    execute = client.execute_graphql

    def recording_execute(*args: Any, **kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
        sent.append(kwargs)
        return execute(*args, **kwargs)

    client.execute_graphql = recording_execute  # ty: ignore[invalid-assignment]

    assert list(destination.list_existing_local_ids(DEVICE_KIND)) == ["device-1", "device-2", "device-3"]
    assert len(sent) == 3
    assert all(kwargs.get("at") is None for kwargs in sent)


def _id_confirmations(destination: "WarmDestination") -> list[dict[str, Any]]:
    """The confirmation reads the destination's client received: kind, ids and limit of each request."""
    return [kwargs for name, kwargs in destination.client.calls if name == "id_confirm"]  # ty: ignore[unresolved-attribute]


def test_confirm_missing_local_ids_returns_the_ids_whose_node_does_not_exist() -> None:
    """Among the given ids, the hook returns those of no node, as text, and asks for the id of each node only."""
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, seeded_nodes

    nodes = seeded_nodes()
    nodes.delete(DEVICE_KIND, "device-2")
    destination = _warm_destination(nodes)
    queries = _id_queries(destination)

    missing = destination.confirm_missing_local_ids(DEVICE_KIND, ["device-1", "device-2", "device-9"])

    assert missing == {"device-2", "device-9"}
    assert len(queries) == 1
    compact = re.sub(r"\s+", "", queries[0])
    assert f'{DEVICE_KIND}(ids:["device-1","device-2","device-9"],limit:3)' in compact
    assert "edges{node{id}}" in compact
    for field in ("name", "description", "site", "tags", "display_label", "__typename", "count", "offset"):
        assert not re.search(rf"\b{field}\b", queries[0])
    assert _reads(destination) == []
    assert _id_reads(destination) == []


@pytest.mark.parametrize(("page_size", "requests"), [(1, 5), (2, 3), (50, 1)])
def test_confirm_missing_local_ids_reads_the_ids_in_pages_of_the_page_size(page_size: int, requests: int) -> None:
    """Each request names at most one page of ids, sorted, with `limit` set to the number it names."""
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, seeded_nodes

    destination = _warm_destination(seeded_nodes(), page_size=page_size)
    asked = ["device-3", "gone-2", "device-1", "gone-1", "device-2"]

    missing = destination.confirm_missing_local_ids(DEVICE_KIND, asked)

    assert missing == {"gone-1", "gone-2"}
    confirmations = _id_confirmations(destination)
    assert len(confirmations) == requests
    assert [node_id for request in confirmations for node_id in request["ids"]] == sorted(asked)
    assert all(request["limit"] == len(request["ids"]) <= page_size for request in confirmations)


def test_confirm_missing_local_ids_of_no_id_sends_no_request() -> None:
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, seeded_nodes

    destination = _warm_destination(seeded_nodes())

    assert destination.confirm_missing_local_ids(DEVICE_KIND, []) == set()
    assert _id_confirmations(destination) == []


def test_confirm_missing_local_ids_raises_the_sdk_error_of_a_refused_query() -> None:
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, seeded_nodes

    destination = _warm_destination(seeded_nodes())
    error = AuthenticationError("forbidden")
    destination.client.id_read_error = error  # ty: ignore[unresolved-attribute]

    with pytest.raises(AuthenticationError) as raised:
        destination.confirm_missing_local_ids(DEVICE_KIND, ["device-1"])
    assert raised.value is error


def test_existing_local_ids_of_an_empty_kind_yields_nothing() -> None:
    from tests.plan.infrahub_warm_fixtures import SITE_KIND, seeded_nodes

    nodes = seeded_nodes()
    nodes.delete(SITE_KIND, "site-1")
    destination = _warm_destination(nodes)

    assert list(destination.list_existing_local_ids(SITE_KIND)) == []
    assert len(_id_reads(destination)) == 1


def test_existing_local_ids_raises_the_sdk_error_of_a_refused_query() -> None:
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, seeded_nodes

    destination = _warm_destination(seeded_nodes())
    request = httpx.Request("POST", "http://infrahub.invalid/graphql")
    response = httpx.Response(403, json={"errors": [{"message": "forbidden"}]}, request=request)
    error = AuthenticationError("forbidden")
    error.__cause__ = httpx.HTTPStatusError("forbidden", request=request, response=response)
    destination.client.id_read_error = error  # ty: ignore[unresolved-attribute]

    with pytest.raises(AuthenticationError) as raised:
        list(destination.list_existing_local_ids(DEVICE_KIND))
    assert raised.value is error


def test_existing_local_ids_is_implemented_by_the_infrahub_adapter() -> None:
    from tests.plan.infrahub_warm_fixtures import seeded_nodes

    assert _warm_destination(seeded_nodes()).implements_list_existing_local_ids() is True
    assert _make_adapter(["X"]).implements_list_existing_local_ids() is True


def test_peer_kinds_of_names_the_peer_kind_of_each_mapped_relationship_without_reference() -> None:
    """The devices map `site` and `tags` with no `reference`; their peer kinds come from the schema."""
    from tests.plan.infrahub_warm_fixtures import DEVICE_KIND, SITE_KIND, TAG_KIND, seeded_nodes

    destination = _warm_destination(seeded_nodes())
    config_fields = {
        field.name: field.reference
        for entry in destination.config.schema_mapping
        if entry.name == DEVICE_KIND
        for field in entry.fields
    }
    assert config_fields["site"] is None
    assert config_fields["tags"] is None

    assert destination.peer_kinds_of(DEVICE_KIND) == {SITE_KIND, TAG_KIND}
    assert destination.peer_kinds_of(TAG_KIND) == set()


def test_peer_kinds_of_a_generic_peer_names_every_mapped_kind_that_implements_it() -> None:
    """A relationship to a generic names the generic and each mapped kind that implements it.

    `LabColor` is listed in the generic's `used_by` without the generic in its `inherit_from`, as
    Infrahub lists every node kind in `CoreNode.used_by`; `LabTag` has both.
    """
    from infrahub_sdk.schema.main import GenericSchemaAPI, NodeSchemaAPI

    from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
    from infrahub_sync.adapters.infrahub import InfrahubAdapter

    def node(kind: str, *, inherit_from: list[str], relationships: list[dict[str, Any]]) -> NodeSchemaAPI:
        return NodeSchemaAPI(
            id=kind,
            name=kind.removeprefix("Lab"),
            namespace="Lab",
            label=kind,
            attributes=[{"name": "name", "kind": "Text"}],  # ty: ignore[invalid-argument-type]
            relationships=relationships,  # ty: ignore[invalid-argument-type]
            inherit_from=inherit_from,
        )

    labels = {"name": "labels", "peer": "LabLabel", "cardinality": "many", "kind": "Generic", "identifier": "labels"}
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    Adapter.__init__(adapter)  # noqa: PLC2801 - the Infrahub constructor reads the server
    adapter.schema = {
        "LabLabel": GenericSchemaAPI(
            id="LabLabel",
            name="Label",
            namespace="Lab",
            label="LabLabel",
            attributes=[{"name": "name", "kind": "Text"}],  # ty: ignore[invalid-argument-type]
            used_by=["LabTag", "LabColor", "LabUnmapped"],
        ),
        "LabTag": node("LabTag", inherit_from=["LabLabel"], relationships=[]),
        "LabColor": node("LabColor", inherit_from=[], relationships=[]),
        "LabUnmapped": node("LabUnmapped", inherit_from=["LabLabel"], relationships=[]),
        "LabDevice": node("LabDevice", inherit_from=[], relationships=[labels]),
    }
    adapter.config = SyncConfig(
        name="t",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="infrahub"),
        schema_mapping=[
            SchemaMappingModel(name="LabTag", mapping="tag", fields=[SchemaMappingField(name="name", mapping="n")]),
            SchemaMappingModel(name="LabColor", mapping="color", fields=[SchemaMappingField(name="name", mapping="n")]),
            SchemaMappingModel(
                name="LabDevice", mapping="device", fields=[SchemaMappingField(name="labels", mapping="labels")]
            ),
        ],
    )

    assert adapter.peer_kinds_of("LabDevice") == {"LabLabel", "LabTag", "LabColor"}


def test_existing_local_ids_raises_for_a_kind_not_in_the_schema() -> None:
    adapter = _make_adapter(["X"])
    with pytest.raises(NotImplementedError):
        list(adapter.list_existing_local_ids("Y"))
