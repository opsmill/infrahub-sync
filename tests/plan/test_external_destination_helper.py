"""The test destination adapter `peeringmanager` behaves as the spec 036 contract states."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import requests

from infrahub_sync.plan.destination_check import DestinationNodeReader, compare_planned_operation
from infrahub_sync.plan.errors import PeerNotFoundError, SkippedDeleteOperation
from infrahub_sync.plan.identity import operation_id
from infrahub_sync.plan.models import PlannedOperation, RelationshipReference
from infrahub_sync.plan.write_surface import PlannedWriteDestination
from tests.helpers.external_destination import SCHEMA_SNAPSHOT, PeeringmanagerAdapter

DECLARATION = Path(__file__).resolve().parents[1] / "fixtures" / "declarations" / "peeringmanager-destination.json"


def _operation(  # noqa: PLR0913 — one parameter per operation field the cases vary
    action: str,
    kind: str,
    identity: dict[str, Any],
    *,
    payload: dict[str, Any] | None = None,
    relationships: list[RelationshipReference] | None = None,
    destination_id: str | None = None,
) -> PlannedOperation:
    return PlannedOperation(
        operation_id=operation_id(action, kind, identity),
        action=action,  # ty: ignore[invalid-argument-type]
        kind=kind,
        identity=identity,
        tier=0,
        payload=payload if action != "delete" else None,
        relationships=relationships,
        destination_id=destination_id,
    )


def _community_create() -> PlannedOperation:
    return _operation(
        "create", "InfraBGPCommunity", {"name": "blackhole"}, payload={"name": "blackhole", "value": "65535:666"}
    )


def _system_create() -> PlannedOperation:
    return _operation(
        "create",
        "InfraAutonomousSystem",
        {"asn": 64500},
        payload={"asn": 64500, "name": "Example"},
        relationships=[
            RelationshipReference(
                field="communities",
                peer_kind="InfraBGPCommunity",
                cardinality="many",
                peers=[{"name": "blackhole"}],
            )
        ],
    )


def test_the_adapter_implements_the_planned_write_and_node_reader_surfaces() -> None:
    destination = PeeringmanagerAdapter()

    assert isinstance(destination, PlannedWriteDestination)
    assert isinstance(destination, DestinationNodeReader)
    assert destination.name == "peeringmanager"
    assert destination.destination_binding.branch is None


def test_the_schema_read_returns_the_fixed_snapshot() -> None:
    assert PeeringmanagerAdapter.read_destination_schema(None, None) == SCHEMA_SNAPSHOT  # ty: ignore[invalid-argument-type]


def test_a_create_then_an_update_write_to_the_store_and_read_back_as_matching() -> None:
    destination = PeeringmanagerAdapter()
    peers = destination.new_peer_resolver()

    community_id = destination.apply_planned_operation(operation=_community_create(), peers=peers)
    system_id = destination.apply_planned_operation(operation=_system_create(), peers=peers)
    update = _operation(
        "update",
        "InfraAutonomousSystem",
        {"asn": 64500},
        payload={"asn": 64500, "name": "Renamed"},
        destination_id=system_id,
    )
    assert destination.apply_planned_operation(operation=update, peers=peers) == system_id

    stored = destination.store.nodes[system_id]
    assert stored.attributes == {"asn": 64500, "name": "Renamed"}
    assert stored.peers == {"communities": frozenset({community_id})}
    reads = destination.read_planned_nodes([update])
    assert compare_planned_operation(update, reads[update.operation_id]) == "matches"


def test_a_peer_missing_from_the_store_is_refused() -> None:
    destination = PeeringmanagerAdapter()

    with pytest.raises(PeerNotFoundError):
        destination.apply_planned_operation(operation=_system_create(), peers=destination.new_peer_resolver())


def test_a_delete_is_not_written() -> None:
    destination = PeeringmanagerAdapter()
    delete = _operation("delete", "InfraBGPCommunity", {"name": "blackhole"})

    with pytest.raises(SkippedDeleteOperation):
        destination.apply_planned_operation(operation=delete, peers=destination.new_peer_resolver())


@pytest.mark.parametrize("status_code", [401, 404, 422, 429, 503])
def test_a_write_failure_raises_an_http_error_with_the_chosen_status_code(status_code: int) -> None:
    destination = PeeringmanagerAdapter()
    destination.fail_writes_with(status_code)

    with pytest.raises(requests.HTTPError) as raised:
        destination.apply_planned_operation(operation=_community_create(), peers=destination.new_peer_resolver())

    assert raised.value.response is not None
    assert raised.value.response.status_code == status_code
    assert destination.store.nodes == {}


def test_the_declaration_document_states_the_destination_facts() -> None:
    declaration = json.loads(DECLARATION.read_text(encoding="utf-8"))

    assert declaration["name"] == "peeringmanager"
    assert declaration["roles"] == ["source", "destination"]
    assert declaration["destination_write_operations"] == ["create", "update"]
    assert declaration["destination_schema_read"] is True
