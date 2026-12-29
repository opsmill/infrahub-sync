"""The peer reads of a grouped apply, one read per kind for several operations (spec 039, T049, research R15).

Before T049 the grouped apply resolved each peer that the resolver had not memoized with one
query, when the operation was prepared, so a `changed` apply sent one query per peer. A
destination that offers `read_planned_peers` is now asked, before an operation whose peers were
not read yet, to read the peers of the next operations of the same tier at once; a peer that an
operation not yet answered writes is left out until that answer (research R6).
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.node import InfrahubNodeSync
from infrahub_sdk.schema.main import (
    AttributeKind,
    AttributeSchemaAPI,
    NodeSchemaAPI,
    RelationshipCardinality,
    RelationshipKind,
    RelationshipSchemaAPI,
)

from infrahub_sync.plan.errors import OperationApplyFailedError, PeerNotFoundError
from infrahub_sync.plan.models import PlannedOperation, RelationshipReference
from infrahub_sync.plan.write_surface import PeerReadingDestination
from infrahub_sync.potenda.grouped_apply import apply_in_groups
from tests.adapters.test_infrahub_grouped_writes import PORT_KIND, PORT_SCHEMA, adapter_with, site_create
from tests.adapters.test_infrahub_planned_write import (
    DEVICE_KIND,
    SERVER_KIND,
    SITE_KIND,
    TAG_KIND,
    TEAM_KIND,
    RecordingClient,
    make_operation,
)
from tests.plan.test_grouped_apply import (  # the doubles of the engine's cases
    DEVICE,
    LOCATION,
    RUN_ID,
    _apply,
    _Destination,
    _hooks,
    _key,
    _operation,
    _Ownership,
    _Resolver,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from infrahub_sync.adapters.infrahub import InfrahubAdapter, PeerResolver
    from infrahub_sync.plan.models import ApplyRecord

LINK_KIND = "TestLink"
PEERS = 12
SITE_NAME = "site-a"


def _one(rel_id: str, name: str, peer: str) -> RelationshipSchemaAPI:
    return RelationshipSchemaAPI(
        id=rel_id,
        name=name,
        peer=peer,
        cardinality=RelationshipCardinality.ONE,
        kind=RelationshipKind.ATTRIBUTE,
        optional=True,
        identifier=f"link__{name}",
    )


# One peer of each shape the resolver reads: a server (a human-friendly ID of one direct
# attribute), a device (a human-friendly ID that crosses its `site`) and a port (no
# human-friendly ID: it is found by its direct values).
LINK_SCHEMA = NodeSchemaAPI(
    id="link-schema",
    name="Link",
    namespace="Test",
    label="Link",
    default_filter="name__value",
    human_friendly_id=["name__value"],
    attributes=[AttributeSchemaAPI(id="link-name", name="name", kind=AttributeKind.TEXT, optional=False, unique=True)],
    relationships=[
        _one("link-server", "server", SERVER_KIND),
        _one("link-device", "device", DEVICE_KIND),
        _one("link-port", "port", PORT_KIND),
    ],
)


def _server(index: int) -> str:
    return f"srv-{index:02d}"


def _device(index: int) -> str:
    return f"dev-{index:02d}"


def _port(index: int) -> str:
    return f"port-{index:02d}"


class PeerDestination(RecordingClient):
    """A destination that holds `count` servers, devices and ports, and answers the resolver's reads.

    A read by one value (`<filter>__value`) answers the node that holds it, a read by several values
    (`<filter>__values`) every node that holds one of them on each filter, as Infrahub filters.
    """

    def __init__(self, count: int = PEERS) -> None:
        super().__init__()
        for kind, schema in ((LINK_KIND, LINK_SCHEMA), (PORT_KIND, PORT_SCHEMA)):
            self.live_schema.nodes[kind] = schema
        self.schema.set_cache(self.live_schema)
        self.held: dict[str, dict[str, str]] = {
            SERVER_KIND: {_server(index): f"server-id-{index}" for index in range(count)},
            DEVICE_KIND: {_device(index): f"device-id-{index}" for index in range(count)},
            PORT_KIND: {_port(index): f"port-id-{index}" for index in range(count)},
        }

    def filters(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401, ARG002
        if kwargs.get("populate_store"):
            return []
        self.events.append(("filters", kwargs))
        kind = kwargs["kind"]
        held = self.held.get(kind, {})
        names = kwargs.get("name__values", [kwargs.get("name__value")])
        if kind == DEVICE_KIND:
            sites = kwargs.get("site__name__values", [kwargs.get("site__name__value")])
            if SITE_NAME not in sites:
                return []
        nodes = []
        for name in names:
            if name not in held:
                continue
            schema = self.live_schema.nodes[kind]
            node = InfrahubNodeSync(client=self, schema=schema, data={"id": held[name], "name": {"value": name}})
            if kind == DEVICE_KIND:
                # A read with `only=["hfid"]` returns the human-friendly ID the server stores.
                node._server_hfid = [SITE_NAME, name]  # what the SDK sets from such a read
            nodes.append(node)
        return nodes


def _link(index: int, *, peer: int | None = None, action: str = "update") -> PlannedOperation:
    """A link that names server, device and port number `peer` (its own number by default)."""
    peer = index if peer is None else peer
    return make_operation(
        kind=LINK_KIND,
        action=action,
        identity={"name": f"link-{index:02d}"},
        payload={"name": f"link-{index:02d}"},
        relationships=[
            RelationshipReference(
                field="server", peer_kind=SERVER_KIND, cardinality="one", peers=[{"name": _server(peer)}]
            ),
            RelationshipReference(
                field="device",
                peer_kind=DEVICE_KIND,
                cardinality="one",
                peers=[{"name": _device(peer), "site": {"peer_kind": SITE_KIND, "identity": {"name": SITE_NAME}}}],
            ),
            RelationshipReference(
                field="port",
                peer_kind=PORT_KIND,
                cardinality="one",
                peers=[
                    {"name": _port(peer), "server": {"peer_kind": SERVER_KIND, "identity": {"name": _server(peer)}}}
                ],
            ),
        ],
    )


def _adapter(client: RecordingClient, **settings: int) -> tuple[InfrahubAdapter, Any, PeerResolver]:
    adapter, transport, peers = adapter_with(client)
    adapter.schema = {**adapter.schema, LINK_KIND: LINK_SCHEMA, PORT_KIND: PORT_SCHEMA}
    adapter.write_settings = {"write_batch_size": 20, "write_concurrency": 5, **settings}
    return adapter, transport, peers


def _apply_through(
    adapter: InfrahubAdapter, peers: PeerResolver, operations: Sequence[PlannedOperation]
) -> ApplyRecord:
    return apply_in_groups(
        destination=adapter,
        operations=operations,
        first=0,
        peers=peers,
        ownership=_Ownership(),
        run_id=RUN_ID,
        written_before=0,
        hooks=_hooks(None),
        resume=False,
    )


def _queries_by_kind(client: RecordingClient) -> dict[str, list[dict[str, Any]]]:
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for query in client.resolver_queries:
        by_kind.setdefault(query["kind"], []).append(query)
    return by_kind


# The Infrahub adapter --------------------------------------------------------------------------


def test_the_infrahub_adapter_reads_the_peers_of_several_operations() -> None:
    adapter, _, _ = _adapter(PeerDestination())

    assert isinstance(adapter, PeerReadingDestination)


def test_the_peers_of_a_changed_apply_are_read_once_per_kind_not_once_per_peer() -> None:
    """T049: 12 updates with 3 peers each sent 36 queries; they now send one query per peer kind."""
    client = PeerDestination()
    adapter, transport, peers = _adapter(client)

    record = _apply_through(adapter, peers, [_link(index) for index in range(PEERS)])

    assert len(record.applied_operations) == PEERS
    queries = _queries_by_kind(client)
    assert {kind: len(sent) for kind, sent in queries.items()} == {SERVER_KIND: 1, DEVICE_KIND: 1, PORT_KIND: 1}
    assert sorted(queries[SERVER_KIND][0]["name__values"]) == [_server(index) for index in range(PEERS)]
    assert queries[DEVICE_KIND][0]["only"] == ["hfid"]
    assert queries[DEVICE_KIND][0]["site__name__values"] == [SITE_NAME]
    assert sorted(queries[DEVICE_KIND][0]["name__values"]) == [_device(index) for index in range(PEERS)]
    assert sorted(queries[PORT_KIND][0]["name__values"]) == [_port(index) for index in range(PEERS)]
    # Each write carries the ids the reads found, in four requests of 3 updates.
    assert len(transport.requests) == 4
    variables = "".join(request["payload"]["query"] for request in transport.requests)
    for index in range(PEERS):
        assert f"server-id-{index}" in variables
        assert f"device-id-{index}" in variables
        assert f"port-id-{index}" in variables


def test_a_window_reads_at_most_batch_size_times_concurrency_operations() -> None:
    client = PeerDestination()
    adapter, _, peers = _adapter(client, write_batch_size=2, write_concurrency=3)

    _apply_through(adapter, peers, [_link(index) for index in range(PEERS)])

    server_reads = [len(query["name__values"]) for query in _queries_by_kind(client)[SERVER_KIND]]
    assert server_reads == [6, 6], "Two windows of 2 x 3 operations, one server read each."


def test_one_and_one_reads_each_peer_alone_as_before() -> None:
    """At 1 and 1 the window holds one operation, and a kind with one peer to resolve is not read in a batch."""
    client = PeerDestination()
    adapter, _, peers = _adapter(client, write_batch_size=1, write_concurrency=1)

    _apply_through(adapter, peers, [_link(index) for index in range(3)])

    assert len(client.resolver_queries) == 9
    assert all("name__value" in query for query in client.resolver_queries)


def test_a_cold_shaped_plan_whose_peers_the_plan_writes_sends_no_peer_query() -> None:
    """Every peer is created by an earlier tier, so the memo of its answer resolves it, as before."""
    client = PeerDestination(count=0)
    adapter, _, peers = _adapter(client)
    sites = [site_create(f"site-{index}") for index in range(PEERS)]
    servers = [
        make_operation(
            kind=SERVER_KIND,
            identity={"name": _server(index)},
            payload={"name": _server(index)},
            relationships=[
                RelationshipReference(
                    field="site", peer_kind=SITE_KIND, cardinality="one", peers=[{"name": f"site-{index}"}]
                )
            ],
        ).model_copy(update={"tier": 1})
        for index in range(PEERS)
    ]

    record = _apply_through(adapter, peers, [*sites, *servers])

    assert len(record.applied_operations) == 2 * PEERS
    assert client.resolver_queries == []


def test_a_peer_the_read_does_not_find_is_queried_alone_and_stops_the_apply_as_before() -> None:
    client = PeerDestination()
    del client.held[SERVER_KIND][_server(3)]
    adapter, transport, peers = _adapter(client)

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply_through(adapter, peers, [_link(index) for index in range(PEERS)])

    assert isinstance(raised.value.__cause__, PeerNotFoundError)
    record = raised.value.apply_record
    assert record.failed_operation == _link(3).operation_id
    assert record.failed_operation_wrote is False
    server_queries = _queries_by_kind(client)[SERVER_KIND]
    assert "name__values" in server_queries[0]
    assert server_queries[1:] == [{"kind": SERVER_KIND, "populate_store": False, "name__value": _server(3)}]
    assert all("link-03" not in request["payload"]["query"] for request in transport.requests)


def test_an_operation_with_ten_or_more_peers_to_resolve_is_still_sent_alone() -> None:
    """Research R5: the window ends before such an operation, so its own preparation counts its peers."""
    client = PeerDestination()
    client.held[TAG_KIND] = {f"tag-{index:02d}": f"tag-id-{index}" for index in range(PEERS)}
    adapter, transport, peers = _adapter(client)
    team = make_operation(
        kind=TEAM_KIND,
        action="update",
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[
            RelationshipReference(
                field="members",
                peer_kind=TAG_KIND,
                cardinality="many",
                peers=[{"name": f"tag-{index:02d}"} for index in range(PEERS)],
            )
        ],
    )

    record = _apply_through(adapter, peers, [_link(0), _link(1), team, _link(2)])

    assert len(record.applied_operations) == 4
    team_requests = [request for request in transport.requests if f"{TEAM_KIND}Update(" in request["payload"]["query"]]
    assert len(team_requests) == 1
    assert team_requests[0]["payload"]["query"].count("Update(") == 1, "The team update is sent alone."


# The engine ------------------------------------------------------------------------------------


class _ReadingDestination(_Destination):
    """The engine's destination double, which also records each window of peers it is asked to read."""

    def __init__(self, *, cover: int | None = None, **kwargs: Any) -> None:  # noqa: ANN401
        super().__init__(**kwargs)
        self.cover = cover
        # For each read: the operations' names, and the peers it was allowed to read.
        self.reads: list[tuple[list[str], list[str]]] = []
        self.read_threads: set[int] = set()

    def read_planned_peers(
        self,
        operations: Sequence[PlannedOperation],
        peers: _Resolver,
        *,
        unanswered: Callable[[str, Mapping[str, Any]], bool],
    ) -> int:
        del peers
        self.read_threads.add(threading.get_ident())
        allowed = [
            str(peer["name"])
            for operation in operations
            for reference in operation.relationships or ()
            for peer in reference.peers
            if not unanswered(reference.peer_kind, peer)
        ]
        self.reads.append(([str(operation.identity["name"]) for operation in operations], allowed))
        return len(operations) if self.cover is None else min(self.cover, len(operations))


def test_the_engine_asks_once_per_window_of_one_tier() -> None:
    operations = [
        _operation("site-0"),
        _operation("site-1"),
        _operation("dev-0", kind=DEVICE, tier=1, parent=(LOCATION, "site-0")),
        _operation("dev-1", kind=DEVICE, tier=1, parent=(LOCATION, "site-1")),
    ]
    destination = _ReadingDestination()

    _apply(destination, operations)

    assert destination.reads == [(["site-0", "site-1"], []), (["dev-0", "dev-1"], ["site-0", "site-1"])]
    assert destination.read_threads == destination.prepare_threads


def test_a_window_holds_at_most_batch_size_times_concurrency_operations() -> None:
    destination = _ReadingDestination(batch_size=2, concurrency=2)

    _apply(destination, [_operation(f"site-{index}") for index in range(5)])

    assert [names for names, _ in destination.reads] == [
        ["site-0", "site-1", "site-2", "site-3"],
        ["site-4"],
    ]


def test_a_peer_an_unanswered_operation_writes_is_left_out_of_the_read() -> None:
    """The site that the same tier creates is not read with the others; it is resolved after its answer."""
    operations = [
        _operation("site-0"),
        _operation("dev-0", kind=DEVICE, parent=(LOCATION, "site-0")),
        _operation("dev-1", kind=DEVICE, parent=(LOCATION, "elsewhere")),
    ]
    resolver = _Resolver(known={_key(LOCATION, {"name": "elsewhere"}): "elsewhere-id"})
    destination = _ReadingDestination()

    _apply(destination, operations, peers=resolver)

    assert destination.reads == [(["site-0", "dev-0", "dev-1"], ["elsewhere"])]


def test_the_engine_asks_again_from_the_first_operation_not_covered() -> None:
    destination = _ReadingDestination(cover=1)

    _apply(destination, [_operation(f"site-{index}") for index in range(3)])

    assert [names for names, _ in destination.reads] == [
        ["site-0", "site-1", "site-2"],
        ["site-1", "site-2"],
        ["site-2"],
    ]


def test_a_destination_without_the_read_is_applied_as_before() -> None:
    destination = _Destination()

    record = _apply(destination, [_operation(f"site-{index}") for index in range(3)])

    assert not isinstance(destination, PeerReadingDestination)
    assert len(record.applied_operations) == 3
