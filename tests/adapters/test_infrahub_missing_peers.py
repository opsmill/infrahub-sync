"""The read of the peers a destination or source read did not bring into the SDK store.

A group's members come as references. The members missing from the store are read by
kind, one page of ids per request, each request limited to its page; members of a kind
the sync does not map are not read.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from infrahub_sdk.schema import NodeSchemaAPI, RelationshipSchemaAPI

from infrahub_sync.adapters.infrahub import InfrahubAdapter

DEVICE = NodeSchemaAPI.model_validate(
    {"name": "Device", "namespace": "Infra", "attributes": [{"name": "name", "kind": "Text"}]}
)
CABLE = NodeSchemaAPI.model_validate(
    {"name": "Cable", "namespace": "Infra", "attributes": [{"name": "name", "kind": "Text"}]}
)
MEMBERS = RelationshipSchemaAPI.model_validate({"name": "members", "peer": "CoreNode", "cardinality": "many"})


def _group(references: list[tuple[str, str]]) -> Any:  # noqa: ANN401
    peers = [SimpleNamespace(id=peer_id, typename=kind) for peer_id, kind in references]
    return SimpleNamespace(members=SimpleNamespace(peers=peers))


def _adapter(stored: set[str]) -> tuple[InfrahubAdapter, MagicMock]:
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    client = MagicMock()
    client.pagination_size = 2
    client.store.get.side_effect = lambda key, **_: object() if key in stored else None
    client.filters.return_value = []
    adapter.client = client
    adapter.schema = {"InfraDevice": DEVICE, "InfraCable": CABLE}
    adapter.InfraDevice = SimpleNamespace(_identifiers=("name",))
    return adapter, client


def test_missing_members_are_read_in_pages_of_ids_and_unmapped_members_are_not_read() -> None:
    adapter, client = _adapter(stored={"d2"})
    group = _group([(f"d{i}", "InfraDevice") for i in range(6)] + [("c1", "InfraCable")])

    adapter._load_missing_peers([group], [(MEMBERS, DEVICE)])

    calls = [call.kwargs for call in client.filters.call_args_list]
    assert [call["ids"] for call in calls] == [["d0", "d1"], ["d3", "d4"], ["d5"]]
    assert [call["limit"] for call in calls] == [2, 2, 1]
    assert all(call["kind"] == "InfraDevice" and call["only"] == ["name"] for call in calls)
    assert all("parallel" not in call for call in calls)
