"""A test destination adapter that implements the contract of a destination outside Sync (spec 036).

The contract is `dev/specs/036-write-non-infrahub-destinations/contracts/destination-adapter.md`. The
class is named for the adapter `peeringmanager`, whose project in `opsmill/infrahub-sync-adapters`
implements the same contract against a real Peering Manager. This one writes to an in-memory store
and performs no I/O, so a test can plan, apply, verify and resume against it::

    from tests.helpers.external_destination import PeeringmanagerAdapter

    destination = PeeringmanagerAdapter()
    peers = destination.new_peer_resolver()
    node_id = destination.apply_planned_operation(operation=operation, peers=peers)

A test that needs a failed write sets the HTTP status code the next writes answer with::

    destination.fail_writes_with(422)

Each write then raises `requests.HTTPError` carrying a `requests.Response` with that status code, as
the HTTP client of a real adapter does, and leaves the store unchanged. `client="httpx"` raises
`httpx.HTTPStatusError` instead, and `wrapped=True` raises the adapter's own exception
(`PeeringmanagerWriteError` or `PeeringmanagerHTTPXWriteError`, both subclasses of `PlanArtifactError`)
from that HTTP error, as an adapter that wraps the errors of its HTTP client does. `write_error` builds the same exceptions without an
adapter instance.

The declaration document of this adapter is `tests/fixtures/declarations/peeringmanager-destination.json`.
"""

from __future__ import annotations

import copy
import itertools
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import httpx
import requests

from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.plan.destination_check import DestinationNode, PlannedNodeRead
from infrahub_sync.plan.errors import PeerAmbiguousError, PeerNotFoundError, PlanArtifactError, SkippedDeleteOperation
from infrahub_sync.plan.models import DestinationBindingRecord

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub_sync.configuration import SyncConfiguration
    from infrahub_sync.plan.models import PlannedOperation, RelationshipReference

ADAPTER_NAME = "peeringmanager"
DESTINATION_URL = "https://peering-manager.invalid"

# The snapshot `read_destination_schema` returns, in the shape documented at
# `infrahub_sync/configuration/capabilities.py` (`DestinationSchemaAccessor`). Two kinds of the
# `infrahub_to_peering-manager` example: an autonomous system refers to many BGP communities.
SCHEMA_SNAPSHOT: dict[str, Any] = {
    "InfraAutonomousSystem": {
        "human_friendly_id": ["asn__value"],
        "uniqueness_constraints": [["asn__value"]],
        "attributes": {
            "asn": {"kind": "Number", "optional": False, "default_value": None, "unique": True, "read_only": False},
            "name": {"kind": "Text", "optional": False, "default_value": None, "unique": False, "read_only": False},
            "description": {
                "kind": "Text",
                "optional": True,
                "default_value": None,
                "unique": False,
                "read_only": False,
            },
        },
        "relationships": {
            "communities": {
                "peer": "InfraBGPCommunity",
                "cardinality": "many",
                "optional": True,
                "kind": "Attribute",
                "read_only": False,
            },
        },
    },
    "InfraBGPCommunity": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {
            "name": {"kind": "Text", "optional": False, "default_value": None, "unique": True, "read_only": False},
            "value": {"kind": "Text", "optional": False, "default_value": None, "unique": False, "read_only": False},
        },
        "relationships": {},
    },
}


def _identity_key(identity: Mapping[str, Any]) -> bytes:
    """One identity in the plan's canonical form, so equal identities compare equal."""
    return canonical_json_bytes(dict(identity))


def http_error(status_code: int) -> requests.HTTPError:
    """A `requests.HTTPError` carrying a response with `status_code`, as `raise_for_status` raises it."""
    response = requests.Response()
    response.status_code = status_code
    response.url = DESTINATION_URL
    return requests.HTTPError(f"{status_code} Error for url: {DESTINATION_URL}", response=response)


def httpx_error(status_code: int) -> httpx.HTTPStatusError:
    """An `httpx.HTTPStatusError` carrying a response with `status_code`, as `raise_for_status` raises it."""
    request = httpx.Request("POST", f"{DESTINATION_URL}/api/peering/autonomous-systems/")
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError(f"{status_code} Error for url: {request.url}", request=request, response=response)


class PeeringmanagerWriteError(PlanArtifactError):
    """The adapter's own exception for a failed write, raised from the `requests` error it wraps.

    A subclass of `PlanArtifactError` whose cause chain holds the HTTP error, as the destination
    adapter contract allows (spec 036, FR-018a).
    """

    next_action = "Check the destination, then plan again."


class PeeringmanagerHTTPXWriteError(PlanArtifactError):
    """The adapter's own exception for a failed write, raised from the `httpx` error it wraps."""

    next_action = "Check the destination, then plan again."


HTTPClient = Literal["requests", "httpx"]


def write_error(
    status_code: int, *, client: HTTPClient = "requests", wrapped: bool = False, text: str = "the write failed"
) -> Exception:
    """The exception a failed write raises: the HTTP client's error, or the adapter's own exception from it.

    `text` is the message of the adapter's exception, which a real adapter can fill with the
    response body or the request it sent.
    """
    inner: Exception = http_error(status_code) if client == "requests" else httpx_error(status_code)
    if not wrapped:
        return inner
    outer: Exception = PeeringmanagerWriteError(text) if client == "requests" else PeeringmanagerHTTPXWriteError(text)
    outer.__cause__ = inner
    return outer


@dataclass
class StoredNode:
    """One node of the in-memory store: its identity, its attributes and its peers' node ids."""

    kind: str
    identity: dict[str, Any]
    attributes: dict[str, Any] = field(default_factory=dict)
    peers: dict[str, frozenset[str]] = field(default_factory=dict)


class InMemoryStore:
    """The nodes the test destination holds, by node id."""

    def __init__(self) -> None:
        self.nodes: dict[str, StoredNode] = {}
        self._ids = itertools.count(1)

    def new_id(self) -> str:
        """The next node id, unique in this store."""
        return f"pm-{next(self._ids)}"

    def matching(self, kind: str, identity: Mapping[str, Any]) -> list[str]:
        """The ids of the nodes of `kind` whose identity equals `identity`."""
        key = _identity_key(identity)
        return [
            node_id for node_id, node in self.nodes.items() if node.kind == kind and _identity_key(node.identity) == key
        ]


class InMemoryPeerResolver:
    """Resolve a plan's peer identities to node ids of the in-memory store, for one apply."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store
        self._memo: dict[tuple[str, bytes], str] = {}

    def remember(self, kind: str, identity: Mapping[str, Any], node_id: str) -> None:
        """Memoize a completed write's node id."""
        self._memo[kind, _identity_key(identity)] = node_id

    def resolve(self, *, peer_kind: str, identity: Mapping[str, Any], referring_operation_id: str) -> str:
        """Resolve one peer identity to one node id.

        Raises:
            PeerNotFoundError: the identity matches no node of the store.
            PeerAmbiguousError: it matches more than one.
        """
        memoized = self._memo.get((peer_kind, _identity_key(identity)))
        if memoized is not None:
            return memoized
        matches = self._store.matching(peer_kind, identity)
        if not matches:
            msg = f"operation {referring_operation_id}: no {peer_kind} matches the planned peer"
            raise PeerNotFoundError(msg, peer_kind=peer_kind)
        if len(matches) > 1:
            msg = f"operation {referring_operation_id}: {len(matches)} {peer_kind} nodes match the planned peer"
            raise PeerAmbiguousError(msg, peer_kind=peer_kind)
        self._memo[peer_kind, _identity_key(identity)] = matches[0]
        return matches[0]


class PeeringmanagerAdapter:
    """A destination adapter named `peeringmanager` that writes to an in-memory store.

    It has no branches: `destination_binding.branch` is `None`. It writes creates and updates and
    refuses a delete, as its declaration states `destination_write_operations: ["create", "update"]`.
    """

    name: ClassVar[str] = ADAPTER_NAME

    def __init__(self, *, store: InMemoryStore | None = None, url: str = DESTINATION_URL) -> None:
        self.store = InMemoryStore() if store is None else store
        self.destination_binding = DestinationBindingRecord(url=url, branch=None)
        self.write_failure_status: int | None = None
        self.write_failure_client: HTTPClient = "requests"
        self.write_failure_wrapped = False
        self.write_attempts = 0

    @classmethod
    def read_destination_schema(cls, sync_configuration: SyncConfiguration, branch: str | None) -> Mapping[str, Any]:
        """Return the fixed schema snapshot. A destination without branches is read with `branch=None`."""
        del sync_configuration, branch
        return copy.deepcopy(SCHEMA_SNAPSHOT)

    def fail_writes_with(
        self, status_code: int | None, *, client: HTTPClient = "requests", wrapped: bool = False
    ) -> None:
        """Make every next write raise the error of `write_error` with `status_code`; `None` lets writes succeed."""
        self.write_failure_status = status_code
        self.write_failure_client = client
        self.write_failure_wrapped = wrapped

    def new_peer_resolver(self) -> InMemoryPeerResolver:
        """Build the peer resolver for one apply."""
        return InMemoryPeerResolver(self.store)

    def apply_planned_operation(self, *, operation: PlannedOperation, peers: InMemoryPeerResolver) -> str:
        """Write one planned create or update and return the node id.

        A create of a node that the store already holds updates it, so a resumed apply converges.
        An update names its node by the recorded destination id, or by its identity when the plan
        recorded none; a node that does not exist answers HTTP 404.

        Raises:
            SkippedDeleteOperation: the operation is a delete, which this destination does not write.
            requests.HTTPError: an update names no node, or a write failure was set with `fail_writes_with`
                (which can also raise `httpx.HTTPStatusError` or the adapter's own exception).
            PeerNotFoundError: a planned peer matches no node.
            PeerAmbiguousError: a planned peer matches more than one node.
        """
        if operation.action == "delete":
            raise SkippedDeleteOperation(operation.operation_id)
        self.write_attempts += 1
        if self.write_failure_status is not None:
            raise write_error(
                self.write_failure_status, client=self.write_failure_client, wrapped=self.write_failure_wrapped
            )
        resolved = {
            reference.field: self._resolve_reference(reference, peers, operation.operation_id)
            for reference in operation.relationships or ()
        }
        node_id = self._node_id_for(operation)
        if node_id is None:
            if operation.action == "update":
                raise http_error(404)
            node_id = self.store.new_id()
            self.store.nodes[node_id] = StoredNode(kind=operation.kind, identity=dict(operation.identity))
        node = self.store.nodes[node_id]
        for name, value in (operation.payload or {}).items():
            if name not in resolved:
                node.attributes[name] = value
        node.peers.update(resolved)
        peers.remember(operation.kind, operation.identity, node_id)
        return node_id

    def read_planned_nodes(self, operations: Sequence[PlannedOperation]) -> dict[str, PlannedNodeRead]:
        """Read the node of each planned create and update, keyed by operation id, and write nothing."""
        resolver = self.new_peer_resolver()
        reads: dict[str, PlannedNodeRead] = {}
        for operation in operations:
            if operation.action == "delete":
                continue
            planned_peers = {
                reference.field: self._planned_peer_ids(reference, resolver, operation.operation_id)
                for reference in operation.relationships or ()
            }
            matches = self._candidate_ids(operation)
            if len(matches) > 1:
                reads[operation.operation_id] = PlannedNodeRead(node=None, planned_peers=planned_peers, ambiguous=True)
                continue
            node = None
            if matches:
                stored = self.store.nodes[matches[0]]
                node = DestinationNode(attributes=dict(stored.attributes), peers=dict(stored.peers))
            reads[operation.operation_id] = PlannedNodeRead(node=node, planned_peers=planned_peers)
        return reads

    def _candidate_ids(self, operation: PlannedOperation) -> list[str]:
        if operation.destination_id is not None and operation.destination_id in self.store.nodes:
            return [operation.destination_id]
        return self.store.matching(operation.kind, operation.identity)

    def _node_id_for(self, operation: PlannedOperation) -> str | None:
        matches = self._candidate_ids(operation)
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def _resolve_reference(
        reference: RelationshipReference, peers: InMemoryPeerResolver, operation_id: str
    ) -> frozenset[str]:
        return frozenset(
            peers.resolve(peer_kind=reference.peer_kind, identity=identity, referring_operation_id=operation_id)
            for identity in reference.peers
        )

    @staticmethod
    def _planned_peer_ids(
        reference: RelationshipReference, resolver: InMemoryPeerResolver, operation_id: str
    ) -> frozenset[str] | None:
        try:
            return PeeringmanagerAdapter._resolve_reference(reference, resolver, operation_id)
        except (PeerNotFoundError, PeerAmbiguousError):
            return None
