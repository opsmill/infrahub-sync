"""The test destination and fake client of spec 038 behave as the later tests expect."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub_sync.adapters.infrahub import InfrahubAdapter
from infrahub_sync.cache.cursors import CursorTier, capture_safe_cursor
from tests.adapters.test_infrahub_metadata_read import LabDevice
from tests.plan.infrahub_warm_fixtures import (
    AFTER_CURSOR,
    DEVICE_KIND,
    LOAD_ORDER,
    SITE_KIND,
    TAG_KIND,
    WARM_CURSOR,
    WarmClient,
    WarmDestination,
    device_row,
    seeded_nodes,
)

if TYPE_CHECKING:
    from infrahub_sdk.node import InfrahubNodeSync
    from infrahub_sdk.node.attribute import Attribute

ID_ONLY_QUERY = """
query {
    LabDevice(offset: 0, limit: 2) {
        count
        edges {
            node {
                id
            }
        }
    }
}
"""


def _ids(nodes: list) -> list[str]:
    return [node.id for node in nodes]


def _value(node: InfrahubNodeSync, field: str) -> object:
    """The value of an attribute of a node read from the fake client."""
    return cast("Attribute", getattr(node, field)).value


def test_timestamp_bound_is_exclusive() -> None:
    """A node stamped exactly at the bound is left out; one stamped after it is returned."""
    nodes = seeded_nodes()
    nodes.change(DEVICE_KIND, "device-2", "description", "changed")
    client = WarmClient(nodes)

    changed = client.filters(kind=DEVICE_KIND, node_metadata__updated_at__after=WARM_CURSOR)

    assert nodes.updated_at(DEVICE_KIND, "device-3") == WARM_CURSOR
    assert _ids(changed) == ["device-2"]
    assert _value(changed[0], "description") == "changed"


def test_timestamp_bound_compares_times_not_text() -> None:
    """A bound written with `Z` compares as the same instant as `+00:00`."""
    client = WarmClient(seeded_nodes())

    assert client.filters(kind=DEVICE_KIND, node_metadata__updated_at__after="2026-11-01T00:00:00Z") == []
    assert _ids(client.filters(kind=DEVICE_KIND, node_metadata__updated_at__after="2026-10-31T23:59:59Z")) == [
        "device-3"
    ]


def test_ids_filter_returns_only_the_named_nodes() -> None:
    """`ids` limits the read to the named nodes and counts them as peers read."""
    client = WarmClient(seeded_nodes())

    peers = client.filters(kind=TAG_KIND, ids=["tag-2"], limit=1, populate_store=True)

    assert _ids(peers) == ["tag-2"]
    assert client.peers_read == 1
    assert client.nodes_with_values == 0
    assert client.store.get(key="tag-2", kind=TAG_KIND, raise_when_missing=False) is not None


def test_value_read_counts_nodes_with_values() -> None:
    """`all` returns every node of the kind and counts them as nodes with values."""
    client = WarmClient(seeded_nodes())

    devices = client.all(kind=DEVICE_KIND, populate_store=False)

    assert _ids(devices) == ["device-1", "device-2", "device-3"]
    assert client.nodes_with_values == 3
    assert client.peers_read == 0
    assert client.ids_returned == 0


def test_id_only_read_pages_and_counts_ids() -> None:
    """The id-only read honours offset and limit, reports the total, and counts the ids."""
    client = WarmClient(seeded_nodes())

    first = client.execute_graphql(query=ID_ONLY_QUERY)
    second = client.execute_graphql(query=ID_ONLY_QUERY.replace("offset: 0", "offset: 2"))

    assert first == {DEVICE_KIND: {"count": 3, "edges": [{"node": {"id": "device-1"}}, {"node": {"id": "device-2"}}]}}
    assert second[DEVICE_KIND]["edges"] == [{"node": {"id": "device-3"}}]
    assert client.ids_returned == 3
    assert client.nodes_with_values == 0
    assert [name for name, _ in client.calls] == ["id_only", "id_only"]


def test_id_only_read_takes_offset_and_limit_from_variables() -> None:
    """Paging arguments sent as variables are honoured as well."""
    client = WarmClient(seeded_nodes())
    query = "query ($offset: Int, $limit: Int) { LabDevice(offset: $offset, limit: $limit) { count edges { node { id } } } }"

    answer = client.execute_graphql(query=query, variables={"offset": 1, "limit": 1})

    assert answer[DEVICE_KIND]["edges"] == [{"node": {"id": "device-2"}}]


def test_id_only_read_can_fail() -> None:
    """`id_read_error` makes the id-only read raise."""
    client = WarmClient(seeded_nodes())
    client.id_read_error = GraphQLError(errors=[{"message": "boom"}])

    with pytest.raises(GraphQLError):
        client.execute_graphql(query=ID_ONLY_QUERY)


def test_rename_keeps_the_id_and_stamps_the_node() -> None:
    """A renamed node keeps its id, carries the new name, and is returned after the bound."""
    nodes = seeded_nodes()
    nodes.rename(SITE_KIND, "site-1", "lyon")
    client = WarmClient(nodes)

    changed = client.filters(kind=SITE_KIND, node_metadata__updated_at__after=WARM_CURSOR)

    assert _ids(changed) == ["site-1"]
    assert _value(changed[0], "name") == "lyon"
    assert nodes.updated_at(SITE_KIND, "site-1") == AFTER_CURSOR


def test_delete_removes_the_node_from_every_read() -> None:
    """A deleted node is in no value read and no id-only read."""
    nodes = seeded_nodes()
    nodes.delete(DEVICE_KIND, "device-2")
    client = WarmClient(nodes)

    assert _ids(client.all(kind=DEVICE_KIND)) == ["device-1", "device-3"]
    assert client.execute_graphql(query=ID_ONLY_QUERY)[DEVICE_KIND]["count"] == 2


def test_add_stamps_the_new_node_after_the_bound() -> None:
    """An added node is returned by the changed-node read and listed by the id-only read."""
    nodes = seeded_nodes()
    nodes.add(DEVICE_KIND, device_row("device-4", "edge-04", site="site-1"))
    client = WarmClient(nodes)

    changed = client.filters(kind=DEVICE_KIND, node_metadata__updated_at__after=WARM_CURSOR)

    assert _ids(changed) == ["device-4"]
    assert "device-4" in nodes.ids(DEVICE_KIND)
    with pytest.raises(ValueError, match="exists already"):
        nodes.add(DEVICE_KIND, device_row("device-4", "edge-04"))


def test_pagination_size_is_configurable() -> None:
    """The client page size can be set, for tests that page many peers."""
    client = WarmClient(seeded_nodes(), pagination_size=7)

    assert client.pagination_size == 7


def test_warm_destination_returns_a_safe_timestamp_cursor() -> None:
    """The engine accepts the cursor of `WarmDestination` as a safe bound."""
    destination = WarmDestination(WarmClient(seeded_nodes()))

    cursor = capture_safe_cursor(destination, DEVICE_KIND, CursorTier.TIMESTAMP)

    assert isinstance(destination, InfrahubAdapter)
    assert cursor is not None
    assert cursor.value == WARM_CURSOR
    assert cursor.safe is True


def test_warm_destination_loads_every_kind_in_full() -> None:
    """A full read through `model_loader` over the fake client loads the seeded nodes."""
    destination = WarmDestination(WarmClient(seeded_nodes()))
    destination.resolve_lineage()
    destination.resolve_metadata_read()
    for kind in LOAD_ORDER:
        destination.model_loader(model_name=kind, model=getattr(destination, kind))

    devices = {device.name: device for device in destination.get_all(DEVICE_KIND) if isinstance(device, LabDevice)}

    assert sorted(devices) == ["edge-01", "edge-02", "edge-03"]
    assert devices["edge-01"].site == "paris"
    assert sorted(devices["edge-01"].tags) == ["tag-1", "tag-2"]
