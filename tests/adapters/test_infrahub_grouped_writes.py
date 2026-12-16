"""The grouped write surface of the Infrahub destination (spec 039, tasks T008 and T015).

`prepare_planned_write` checks and renders one operation as `<Kind>Create` or `<Kind>Update`;
`send_planned_group` sends the mutations of a group as aliases `m0`, `m1`, ... in one raw request
of a second SDK client, reads `data` and `errors` of the answer, and sends the ADR 0074 deltas of
each confirmed `Update` through the same raw request (research R2, R4, R5).

The client of mutation requests is replaced by `MutationTransport`, which records each request
and answers with the bodies a case gives it, so the rendered request and the reading of the
answer are both decidable offline.
"""

from __future__ import annotations

import inspect
import threading
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import httpx
import pytest
from infrahub_sdk import InfrahubClientSync
from infrahub_sdk.exceptions import AuthenticationError, GraphQLError, ServerNotResponsiveError
from infrahub_sdk.graphql import renderers
from infrahub_sdk.node import InfrahubNodeSync
from infrahub_sdk.schema import NodeSchemaAPI
from infrahub_sdk.schema.main import (
    AttributeKind,
    AttributeSchemaAPI,
    BranchSchema,
    RelationshipCardinality,
    RelationshipKind,
    RelationshipSchemaAPI,
)

from infrahub_sync.adapters.infrahub import (
    DEFAULT_WRITE_BATCH_SIZE,
    DEFAULT_WRITE_CONCURRENCY,
    InfrahubAdapter,
    PeerResolver,
)
from infrahub_sync.infrahub_errors import MAX_REJECTED_WRITE_MESSAGE, classify_infrahub_error
from infrahub_sync.plan.errors import StaleDestinationIdError
from infrahub_sync.plan.write_surface import (
    ExistingNode,
    GroupedWriteDestination,
    PreparedWrite,
    Refusal,
    WriteGroupLimits,
)
from tests.adapters.test_infrahub_large_relationships import TagDestination
from tests.adapters.test_infrahub_planned_write import (
    DEFAULT_DESTINATION_ID,
    IMPORT_ACCOUNT_ID,
    SERVER_KIND,
    SITE_KIND,
    SITE_SCHEMA,
    TAG_KIND,
    TEAM_KIND,
    RecordingClient,
    make_adapter,
    make_operation,
    rendered_relationship_ids,
)

if TYPE_CHECKING:
    from infrahub_sync.plan.models import PlannedOperation

OWNER_ID = "owner-group-1"
LONG_TOKEN = "a-long-api-token-value-0123456789"  # noqa: S105  # a test value


class MutationTransport:
    """The client of mutation requests: records each raw request and answers with the next body.

    Each answer is a JSON body (a mapping), a raw `httpx.Response`, or an exception raised as
    `_post` raises a transport failure. When the answers run out, every alias of the request is confirmed.
    """

    default_branch = "main"

    def __init__(self, *answers: Any) -> None:  # noqa: ANN401
        self.answers = list(answers)
        self.requests: list[dict[str, Any]] = []

    def _graphql_url(self, branch_name: str | None = None, at: str | None = None) -> str:  # noqa: PLR6301
        del at
        return f"http://infrahub.test/graphql/{branch_name}"

    def _request_headers(self, tracker: str | None = None, priority: object = None) -> dict[str, Any]:  # noqa: PLR6301
        del priority
        return {"X-Infrahub-Tracker": tracker}

    def _post(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, Any] | None = None,
        timeout: int | None = None,
        retry_state: object = None,
    ) -> httpx.Response:
        del timeout, retry_state
        self.requests.append({"url": url, "payload": payload, "headers": headers})
        answer = self.answers.pop(0) if self.answers else None
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        if answer is None:
            aliases = [line.split(":")[0].strip() for line in payload["query"].splitlines() if line.startswith("    m")]
            answer = (
                {"data": {alias: {"ok": True, "object": {"id": f"id-{alias}"}} for alias in aliases}}
                if aliases
                else {"data": {"RelationshipAdd": {"ok": True}, "RelationshipRemove": {"ok": True}}}
            )
        return httpx.Response(200, json=answer, request=httpx.Request("POST", url))

    @property
    def queries(self) -> list[str]:
        """The query text of each request, in the order it was sent."""
        return [request["payload"]["query"] for request in self.requests]


def adapter_with(
    client: RecordingClient | None = None,
    transport: MutationTransport | None = None,
    *,
    owner: str | None = None,
    protect: bool = False,
    source: str = IMPORT_ACCOUNT_ID,
) -> tuple[InfrahubAdapter, MutationTransport, PeerResolver]:
    """An adapter whose reads go to a recording client and whose mutation requests go to `transport`."""
    client = client or RecordingClient()
    adapter = make_adapter(client, source=source, owner=owner, protect=protect)
    transport = transport or MutationTransport()
    adapter._group_client = transport  # ty: ignore[invalid-assignment]
    return adapter, transport, PeerResolver(adapter)


def site_create(name: str = "site-a") -> PlannedOperation:
    return make_operation(kind=SITE_KIND, identity={"name": name}, payload={"name": name})


def site_update(name: str = "site-b") -> PlannedOperation:
    return make_operation(
        kind=SITE_KIND, action="update", identity={"name": name}, payload={"name": name, "description": "core"}
    )


def prepare(
    adapter: InfrahubAdapter,
    operation: PlannedOperation,
    peers: PeerResolver,
    position: int = 0,
    *,
    existing_id: str | None = None,
) -> PreparedWrite:
    return adapter.prepare_planned_write(operation=operation, position=position, peers=peers, existing_id=existing_id)


PINNED_REQUEST = """mutation {
    m0: TestSiteCreate(
        data: {
            name: {
                value: "site-a"
                source: "import-account-1"
            }
        }
    ){
        ok
        object {
            id
        }
    }
    m1: TestSiteUpdate(
        data: {
            name: {
                value: "site-b"
                source: "import-account-1"
            }
            description: {
                value: "core"
                source: "import-account-1"
            }
            id: "18d52a8a-7e7d-9bf5-3967-c51149d169da"
        }
    ){
        ok
        object {
            id
        }
    }
}
"""


# ---------------------------------------------------------------------------------------
# The request (T008)
# ---------------------------------------------------------------------------------------


def test_the_rendered_request_of_one_create_and_one_update_is_pinned() -> None:
    """Aliases `m0` and `m1`, `<Kind>Create` and `<Kind>Update`, `data.id` for the update, `ok object { id }`."""
    adapter, transport, peers = adapter_with()
    writes = [prepare(adapter, site_create(), peers, 4), prepare(adapter, site_update(), peers, 7)]

    outcome = adapter.send_planned_group(writes, threading.Event())

    assert [write.mutation for write in writes] == [f"{SITE_KIND}Create", f"{SITE_KIND}Update"]
    assert len(transport.requests) == 1, "One request for the group."
    request = transport.requests[0]
    assert request["payload"]["query"] == PINNED_REQUEST
    assert "variables" not in request["payload"], "No SDK variable in this input, so none is sent."
    assert request["headers"] == {"X-Infrahub-Tracker": "mutation-planned-group"}
    assert request["url"] == "http://infrahub.test/graphql/main"
    assert outcome.confirmed == {4: "id-m0", 7: "id-m1"}


def test_the_private_sdk_calls_of_the_raw_request_keep_their_names_and_parameters() -> None:
    """Research R4: an SDK change to one of these names or signatures fails here, not in production."""
    assert list(inspect.signature(InfrahubClientSync._post).parameters) == [
        "self",
        "url",
        "payload",
        "headers",
        "timeout",
        "retry_state",
    ]
    assert list(inspect.signature(InfrahubClientSync._graphql_url).parameters)[:2] == ["self", "branch_name"]
    assert list(inspect.signature(InfrahubClientSync._request_headers).parameters)[:2] == ["self", "tracker"]
    assert "exclude_hfid" in inspect.signature(InfrahubNodeSync._generate_input_data).parameters
    assert list(inspect.signature(InfrahubNodeSync._generate_mutation_query).parameters) == ["self"]
    for name in ("render_input_block", "render_query_block", "render_variables_to_string"):
        assert callable(getattr(renderers, name))


def test_the_client_of_mutation_requests_has_the_sdk_resends_off() -> None:
    """Research R4 and R11: no SDK resend after HTTP 429 or a timeout for a mutation; reads keep theirs."""
    client = RecordingClient()
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    adapter.client = client

    mutation_client = adapter._mutation_client()

    assert mutation_client is not client
    assert mutation_client.config.rate_limit_retry_enabled is False
    assert mutation_client.config.retry_on_failure is False
    assert mutation_client.config.address == client.config.address
    assert client.config.rate_limit_retry_enabled is True, "The adapter's own client keeps its resends."
    assert adapter._mutation_client() is mutation_client, "One client, built once."


def test_an_update_renders_no_null_for_an_unmapped_optional_one_peer_relationship() -> None:
    """FR-008: `TestTeam.owner` is mapped by no operation, and the `Update` does not name it."""
    client = RecordingClient()
    adapter, transport, peers = adapter_with(client)
    peers.remember(TAG_KIND, {"name": "tag-b"}, "tag-id-2")
    operation = make_operation(
        kind=TEAM_KIND,
        action="update",
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[
            _members(["tag-b"]),
        ],
    )

    adapter.send_planned_group([prepare(adapter, operation, peers)], threading.Event())

    query = transport.queries[0]
    assert f"m0: {TEAM_KIND}Update(" in query
    assert "owner" not in query, query
    assert rendered_relationship_ids(query, "members") == ["tag-id-2"]


def test_an_answer_without_errors_confirms_each_write_with_its_id_and_the_lineage_of_the_upsert() -> None:
    """FR-010: the source, owner and protection are the ones the upsert sent: owner on a create's values only."""
    answer = {
        "data": {
            "m0": {"ok": True, "object": {"id": "created-1"}},
            "m1": {"ok": True, "object": {"id": DEFAULT_DESTINATION_ID}},
        }
    }
    adapter, transport, peers = adapter_with(
        transport=MutationTransport(answer), source=IMPORT_ACCOUNT_ID, owner=OWNER_ID, protect=True
    )
    writes = [prepare(adapter, site_create(), peers, 0), prepare(adapter, site_update(), peers, 1)]

    outcome = adapter.send_planned_group(writes, threading.Event())

    assert outcome.confirmed == {0: "created-1", 1: DEFAULT_DESTINATION_ID}
    assert outcome.refused == {}
    assert outcome.unconfirmed == {}
    create, update = transport.queries[0].split("m1:")
    assert create.count(f'source: "{IMPORT_ACCOUNT_ID}"') == 1
    assert create.count(f'owner: "{OWNER_ID}"') == 1
    assert create.count("is_protected: true") == 1
    assert update.count(f'source: "{IMPORT_ACCOUNT_ID}"') == 2
    assert update.count("owner:") == 0, "An update sends the owner on no attribute (FR-002)."
    assert update.count("is_protected: true") == 2


def _members(names: list[str]) -> Any:  # noqa: ANN401
    from infrahub_sync.plan.models import RelationshipReference

    return RelationshipReference(
        field="members", peer_kind=TAG_KIND, cardinality="many", peers=[{"name": name} for name in names]
    )


def test_an_adr_0074_update_sends_its_deltas_after_its_confirmed_update_through_the_raw_request() -> None:
    """Research R5: the current peers were read for the owner, so `members` is a delta after the `Update`."""
    client = RecordingClient()
    client.existing_peers[TEAM_KIND, "members"] = ["tag-id-1", "tag-id-2"]
    adapter, transport, peers = adapter_with(client, owner=OWNER_ID)
    peers.remember(TAG_KIND, {"name": "tag-b"}, "tag-id-2")
    peers.remember(TAG_KIND, {"name": "tag-c"}, "tag-id-3")
    operation = make_operation(
        kind=TEAM_KIND,
        action="update",
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members(["tag-b", "tag-c"])],
    )
    write = prepare(adapter, operation, peers, 3)

    outcome = adapter.send_planned_group([write], threading.Event())

    assert [delta.field for delta in write.deltas] == ["members"]
    assert not write.alone, "Peers read only because an owner is set: the update stays in a group."
    assert len(transport.requests) == 3
    assert f"m0: {TEAM_KIND}Update(" in transport.queries[0]
    assert rendered_relationship_ids(transport.queries[0], "members") is None, "The `Update` leaves `members` out."
    assert "RelationshipRemove(" in transport.queries[1]
    assert transport.requests[1]["payload"]["variables"]["data"]["nodes"] == [{"id": "tag-id-1"}]
    assert "RelationshipAdd(" in transport.queries[2]
    added = transport.requests[2]["payload"]["variables"]["data"]["nodes"]
    assert [edge["id"] for edge in added] == ["tag-id-3"]
    assert added[0]["_relation__owner"] == OWNER_ID
    assert all(request["headers"]["X-Infrahub-Tracker"].startswith("mutation-") for request in transport.requests)
    assert outcome.confirmed == {3: "id-m0"}


def test_a_failed_delta_takes_back_the_confirmation_and_records_the_operation_as_maybe_written() -> None:
    """Research R5: a delta answered with an error makes the operation failed with `wrote = None`."""
    client = RecordingClient()
    client.existing_peers[TEAM_KIND, "members"] = ["tag-id-1"]
    refused_delta = {"data": None, "errors": [{"message": "Relationship refused"}]}
    adapter, transport, peers = adapter_with(client, MutationTransport(None, refused_delta), owner=OWNER_ID)
    peers.remember(TAG_KIND, {"name": "tag-c"}, "tag-id-3")
    operation = make_operation(
        kind=TEAM_KIND,
        action="update",
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members(["tag-c"])],
    )

    outcome = adapter.send_planned_group([prepare(adapter, operation, peers, 5)], threading.Event())

    assert outcome.confirmed == {}
    assert outcome.refused[5].wrote is None
    assert "Relationship refused" in outcome.refused[5].message
    assert len(transport.requests) == 2, "No delta page after the failed one."


class Sdk123GraphQLError(GraphQLError):
    """`GraphQLError` with the signature of infrahub-sdk 1.23.x, which takes no `message` argument."""

    def __init__(self, errors: list[dict[str, Any]], query: str | None = None, variables: dict | None = None) -> None:
        super().__init__(errors=errors, query=query, variables=variables)


@pytest.mark.parametrize(
    ("delta_answer", "expected"),
    [
        pytest.param([], "The answer to a mutation request is not a JSON object.", id="answer-not-an-object"),
        pytest.param(
            {"data": {"RelationshipRemove": {"ok": False}}},
            "The destination did not answer RelationshipRemove of 'members' with ok.",
            id="page-not-ok",
        ),
    ],
)
def test_a_delta_answer_the_adapter_cannot_confirm_is_refused_on_infrahub_sdk_1_23(
    delta_answer: Any,  # noqa: ANN401
    expected: str,
) -> None:
    """The adapter builds these errors with the arguments that infrahub-sdk 1.23.x accepts, so no `TypeError`."""
    client = RecordingClient()
    client.existing_peers[TEAM_KIND, "members"] = ["tag-id-1"]
    adapter, _transport, peers = adapter_with(client, MutationTransport(None, delta_answer), owner=OWNER_ID)
    peers.remember(TAG_KIND, {"name": "tag-c"}, "tag-id-3")
    operation = make_operation(
        kind=TEAM_KIND,
        action="update",
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members(["tag-c"])],
    )

    with patch("infrahub_sync.adapters.infrahub.GraphQLError", Sdk123GraphQLError):
        outcome = adapter.send_planned_group([prepare(adapter, operation, peers, 5)], threading.Event())

    assert outcome.confirmed == {}
    assert outcome.refused[5].wrote is None
    assert expected in outcome.refused[5].message


def test_the_stop_signal_sends_no_request() -> None:
    """Research R8: a set stop signal is read before the request, and the group is refused unsent."""
    adapter, transport, peers = adapter_with()
    stop = threading.Event()
    stop.set()

    outcome = adapter.send_planned_group([prepare(adapter, site_create(), peers, 2)], stop)

    assert transport.requests == []
    assert outcome.refused == {
        2: Refusal(message="Not sent: the apply stopped before this request.", wrote=False, sent=False)
    }


# ---------------------------------------------------------------------------------------
# Operations sent alone (T008, research R5)
# ---------------------------------------------------------------------------------------


def test_an_operation_with_ten_or_more_peers_to_resolve_is_sent_alone() -> None:
    client = TagDestination()
    adapter, _transport, peers = adapter_with(client)
    operation = make_operation(
        kind=TEAM_KIND,
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members([f"tag-{index:02d}" for index in range(10)])],
    )

    assert prepare(adapter, operation, peers).alone


def test_an_operation_with_nine_peers_to_resolve_is_not_sent_alone() -> None:
    client = TagDestination()
    adapter, _transport, peers = adapter_with(client)
    operation = make_operation(
        kind=TEAM_KIND,
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members([f"tag-{index:02d}" for index in range(9)])],
    )

    assert not prepare(adapter, operation, peers).alone


@pytest.mark.parametrize("action", ["create", "update"])
def test_an_operation_of_a_kind_with_file_objects_is_refused_before_any_request_as_before(action: str) -> None:
    """Research R5: `save` refused every planned write of such a kind on the client; the refusal stays."""
    file_schema = SITE_SCHEMA.model_copy(update={"inherit_from": ["CoreFileObject"]})
    client = RecordingClient()
    client.live_schema = BranchSchema(hash="file", nodes={SITE_KIND: file_schema})
    client.schema.set_cache(client.live_schema)
    adapter, transport, peers = adapter_with(client)
    adapter.schema = {SITE_KIND: file_schema}
    operation = site_create() if action == "create" else site_update()

    with pytest.raises(ValueError, match=rf"^Cannot create {SITE_KIND} without file content") as raised:
        adapter.apply_planned_operation(operation=operation, peers=peers)

    assert str(raised.value) == (
        f"Cannot create {SITE_KIND} without file content. Use upload_from_path() or upload_from_bytes() to "
        "provide file content before saving."
    )
    assert transport.requests == []


def test_the_infrahub_adapter_is_a_grouped_write_destination() -> None:
    """Spec 039 FR-023: the engine applies the Infrahub destination in groups."""
    assert isinstance(InfrahubAdapter.__new__(InfrahubAdapter), GroupedWriteDestination)


def test_an_operation_with_a_pool_edge_is_sent_alone() -> None:
    client = RecordingClient()
    adapter, _transport, peers = adapter_with(client)
    peers.remember(TAG_KIND, {"name": "tag-b"}, "tag-id-2")
    real = client.schema.generate_payload_create

    def allocate_from_a_pool(**kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
        payload = real(**kwargs)
        payload["members"][0]["from_pool"] = {"id": "pool-1"}
        return payload

    operation = make_operation(
        kind=TEAM_KIND, identity={"name": "team-a"}, payload={"name": "team-a"}, relationships=[_members(["tag-b"])]
    )
    with patch.object(client.schema, "generate_payload_create", allocate_from_a_pool):
        write = prepare(adapter, operation, peers)

    assert write.alone


def test_an_ordinary_create_is_not_sent_alone() -> None:
    adapter, _transport, peers = adapter_with()

    assert not prepare(adapter, site_create(), peers).alone


# ---------------------------------------------------------------------------------------
# The write limits (T012)
# ---------------------------------------------------------------------------------------


def test_the_write_limits_default_to_twenty_writes_and_five_requests_at_a_time() -> None:
    """T047, the product owner's decision of 2026-12-15: 20 writes per request, 5 requests at a time."""
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)

    assert adapter.write_group_limits() == WriteGroupLimits(batch_size=20, concurrency=5)
    assert (DEFAULT_WRITE_BATCH_SIZE, DEFAULT_WRITE_CONCURRENCY) == (20, 5)


def test_the_write_limits_are_read_from_the_settings() -> None:
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    adapter.write_settings = {"write_batch_size": 1, "write_concurrency": 1}

    assert adapter.write_group_limits() == WriteGroupLimits(batch_size=1, concurrency=1)


@pytest.mark.parametrize("value", [0, -1, True, "20"])
def test_a_write_limit_that_is_not_an_integer_of_at_least_one_is_refused(value: object) -> None:
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    adapter.write_settings = {"write_batch_size": value, "write_concurrency": None}

    with pytest.raises(ValueError, match="write_batch_size"):
        adapter.write_group_limits()


# ---------------------------------------------------------------------------------------
# A stale destination id, and the id an Update is sent with (T015)
# ---------------------------------------------------------------------------------------


def _not_found(alias: str, identifier: str = DEFAULT_DESTINATION_ID, kind: str = SITE_KIND) -> dict[str, Any]:
    """Infrahub's error for a node id that matches no node, with the payload of its catalogue (both versions)."""
    return {
        "message": f"Unable to find the node {identifier} / {kind} in the database.",
        "path": [alias],
        "extensions": {
            "code": "NODE_NOT_FOUND",
            "http_status": 404,
            "data": {"node_kind": kind, "identifier": identifier},
        },
    }


@pytest.mark.parametrize(
    "error",
    [
        _not_found("m0", identifier="0f8d1b6e-peer-id-of-the-input", kind=TEAM_KIND),
        {
            "message": f"Unable to find the node {DEFAULT_DESTINATION_ID} / {SITE_KIND} in the database.",
            "path": ["m0"],
            "extensions": {"code": "NODE_NOT_FOUND", "http_status": 404},
        },
    ],
    ids=["a-peer-id-of-the-input", "no-identifier"],
)
def test_node_not_found_that_does_not_name_the_update_id_is_infrahubs_refusal(error: dict[str, Any]) -> None:
    """A peer of the input that matches no node is answered with the same code and status, naming the peer."""
    answer = {"data": {"m0": None}, "errors": [error]}
    adapter, _transport, peers = adapter_with(transport=MutationTransport(answer))

    outcome = adapter.send_planned_group([prepare(adapter, site_update(), peers, 0)], threading.Event())

    assert outcome.refused == {0: Refusal(message=error["message"], wrote=None)}
    assert not isinstance(outcome.errors[0], StaleDestinationIdError)
    assert isinstance(outcome.errors[0], GraphQLError)


def test_node_not_found_on_the_update_alias_is_a_stale_id_proven_not_written() -> None:
    answer = {"data": {"m0": {"ok": True, "object": {"id": "created-1"}}, "m1": None}, "errors": [_not_found("m1")]}
    adapter, _transport, peers = adapter_with(transport=MutationTransport(answer))
    writes = [prepare(adapter, site_create(), peers, 0), prepare(adapter, site_update(), peers, 1)]

    outcome = adapter.send_planned_group(writes, threading.Event())

    assert outcome.confirmed == {0: "created-1"}
    assert outcome.refused[1].wrote is False
    assert DEFAULT_DESTINATION_ID in outcome.refused[1].message
    assert "created nothing" in outcome.refused[1].message


def test_node_not_found_on_another_alias_does_not_mark_the_update_stale() -> None:
    """Critique E7: only the error whose `path[0]` is the alias of the `Update` is read for it."""
    other_error = {"message": "Something else", "path": ["m1"], "extensions": {"code": "UNDEFINED_ERROR"}}
    answer = {"data": {"m0": None, "m1": None}, "errors": [_not_found("m0"), other_error]}
    adapter, _transport, peers = adapter_with(transport=MutationTransport(answer))
    writes = [prepare(adapter, site_create(), peers, 0), prepare(adapter, site_update(), peers, 1)]

    outcome = adapter.send_planned_group(writes, threading.Event())

    assert outcome.refused[0].wrote is None, "A refused create keeps `wrote = None`, whatever its code."
    assert outcome.refused[1] == Refusal(message="Something else", wrote=None)


def test_apply_planned_operation_raises_the_stale_id_refusal_for_its_update() -> None:
    answer = {"data": {"m0": None}, "errors": [_not_found("m0")]}
    adapter, _transport, peers = adapter_with(transport=MutationTransport(answer))

    with pytest.raises(StaleDestinationIdError, match="matches no node") as raised:
        adapter.apply_planned_operation(operation=site_update(), peers=peers)

    assert isinstance(raised.value.__cause__, GraphQLError)


def test_a_create_answered_not_found_is_infrahubs_refusal_not_a_stale_id() -> None:
    answer = {"data": {"m0": None}, "errors": [_not_found("m0")]}
    adapter, _transport, peers = adapter_with(transport=MutationTransport(answer))

    with pytest.raises(GraphQLError) as raised:
        adapter.apply_planned_operation(operation=site_create(), peers=peers)

    assert not isinstance(raised.value, StaleDestinationIdError)


@pytest.mark.parametrize("recorded_id", [DEFAULT_DESTINATION_ID, "not-a-uuid"])
def test_an_update_is_sent_with_exactly_the_id_the_plan_recorded(recorded_id: str) -> None:
    """Research R1: `find_object` falls back to the default filter for an id that is not a UUID, so the id is sent as recorded."""
    adapter, _transport, peers = adapter_with()
    operation = site_update().model_copy(update={"destination_id": recorded_id})

    write = prepare(adapter, operation, peers)

    assert write.mutation == f"{SITE_KIND}Update"
    assert write.known_id == recorded_id
    assert write.input_data["data"]["data"]["id"] == recorded_id


def test_a_create_the_resume_found_is_sent_as_an_update_with_the_found_id() -> None:
    """FR-015: a create with `existing_id` is an `Update` by that id; its operation keeps the action `create`."""
    adapter, _transport, peers = adapter_with()

    write = prepare(adapter, site_create(), peers, existing_id="found-node-1")

    assert write.mutation == f"{SITE_KIND}Update"
    assert write.known_id == "found-node-1"
    assert write.input_data["data"]["data"]["id"] == "found-node-1"
    assert write.operation.action == "create"


def test_a_create_renders_no_id() -> None:
    adapter, _transport, peers = adapter_with()

    write = prepare(adapter, site_create(), peers)

    assert write.mutation == f"{SITE_KIND}Create"
    assert write.known_id is None
    assert "id" not in write.input_data["data"]["data"]


# ---------------------------------------------------------------------------------------
# The message of a refusal
# ---------------------------------------------------------------------------------------


def test_a_refusal_message_holds_no_token_and_is_capped() -> None:
    """`dev/guidelines/secret-redaction.md`: Infrahub's message is redacted, then capped."""
    message = f"Refused {LONG_TOKEN} " + "x" * 5000
    answer = {"data": {"m0": None}, "errors": [{"message": message, "path": ["m0"]}]}
    client = RecordingClient()
    client.config.api_token = LONG_TOKEN
    adapter, _transport, peers = adapter_with(client, MutationTransport(answer))

    outcome = adapter.send_planned_group([prepare(adapter, site_create(), peers)], threading.Event())

    refusal = outcome.refused[0]
    assert LONG_TOKEN not in refusal.message
    assert refusal.message.startswith("Refused ***")
    assert len(refusal.message) <= MAX_REJECTED_WRITE_MESSAGE


def test_a_transport_failure_leaves_every_write_unconfirmed() -> None:
    adapter, _transport, peers = adapter_with(transport=MutationTransport(httpx.ConnectError("refused")))
    writes = [prepare(adapter, site_create(), peers, 0), prepare(adapter, site_update(), peers, 1)]

    outcome = adapter.send_planned_group(writes, threading.Event())

    assert set(outcome.unconfirmed) == {0, 1}
    assert outcome.confirmed == {}
    assert outcome.refused == {}


def test_a_403_answer_keeps_the_status_on_the_cause_so_a_missing_permission_is_not_a_refused_token() -> None:
    """Live finding of T016: the error of a 403 answer is raised from its `HTTPStatusError`, as `execute_graphql` does."""
    permission = "You do not have the following permission: object:*:TestSite:create:allow_all"
    forbidden = httpx.Response(
        403, json={"errors": [{"message": permission}]}, request=httpx.Request("POST", "http://infrahub.test/graphql")
    )
    adapter, _transport, peers = adapter_with(transport=MutationTransport(forbidden))
    write = prepare(adapter, site_create(), peers, 0)

    outcome = adapter.send_planned_group([write], threading.Event())

    assert set(outcome.unconfirmed) == {0}
    error = outcome.errors[0]
    assert isinstance(error, AuthenticationError)
    assert isinstance(error.__cause__, httpx.HTTPStatusError)
    classification = classify_infrahub_error(error)
    assert classification is not None
    assert classification.problem == "missing_permission"


def _infrahub_refusal(status: int, code: str, message: str) -> httpx.Response:
    """Infrahub's own answer to a request refused before its execution: its catalogue envelope (research R4)."""
    body = {
        "data": None,
        "errors": [{"message": message, "extensions": {"code": code, "http_status": status, "data": {}}}],
    }
    return httpx.Response(status, json=body, request=httpx.Request("POST", "http://infrahub.test/graphql"))


@pytest.mark.parametrize(
    ("status", "code", "problem"),
    [(403, "PERMISSION_DENIED", "missing_permission"), (401, "AUTHENTICATION_REQUIRED", None)],
    ids=["403", "401"],
)
def test_infrahubs_own_401_or_403_refuses_every_write_of_the_group_as_not_written(
    status: int, code: str, problem: str | None
) -> None:
    """Infrahub answers 401 and 403 before it runs any mutation of the request, with its catalogue envelope."""
    message = "The requested operation was not authorized"
    adapter, transport, peers = adapter_with(transport=MutationTransport(_infrahub_refusal(status, code, message)))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(2)]

    outcome = adapter.send_planned_group(writes, threading.Event())

    assert len(transport.requests) == 1
    assert outcome.unconfirmed == {}
    assert set(outcome.refused) == {0, 1}
    assert all(refusal.wrote is False for refusal in outcome.refused.values())
    assert message in outcome.refused[0].message
    assert f"HTTP {status}" in outcome.refused[0].message
    error = outcome.errors[0]
    assert isinstance(error, AuthenticationError)
    assert isinstance(error.__cause__, httpx.HTTPStatusError)
    if problem is not None:
        classification = classify_infrahub_error(error)
        assert classification is not None
        assert classification.problem == problem


@pytest.mark.parametrize(
    "body",
    [
        {
            "data": None,
            "errors": [{"message": "Forbidden", "extensions": {"code": "PERMISSION_DENIED", "http_status": 500}}],
        },
        {
            "data": {"m0": None},
            "errors": [{"message": "Forbidden", "extensions": {"code": "PERMISSION_DENIED", "http_status": 403}}],
        },
        {"data": None, "errors": [{"message": "Forbidden", "extensions": {"http_status": 403}}]},
        {"data": None, "errors": []},
        ["Forbidden"],
    ],
    ids=["other-status", "data-beside", "no-code", "no-error", "not-an-object"],
)
def test_a_403_without_infrahubs_envelope_leaves_the_group_unconfirmed(body: object) -> None:
    """A proxy in front of Infrahub can answer 403 too; only Infrahub's envelope proves no mutation ran."""
    forbidden = httpx.Response(403, json=body, request=httpx.Request("POST", "http://infrahub.test/graphql"))
    adapter, _transport, peers = adapter_with(transport=MutationTransport(forbidden))

    outcome = adapter.send_planned_group([prepare(adapter, site_create(), peers, 0)], threading.Event())

    assert set(outcome.unconfirmed) == {0}
    assert outcome.refused == {}


def test_a_refusal_is_raised_as_a_graphql_error_with_an_sdk_without_the_error_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """infrahub-sdk 1.23 and older have no `graphql_error_from_response`; the module still imports and raises."""
    from infrahub_sdk import exceptions as sdk_exceptions

    monkeypatch.delattr(sdk_exceptions, "graphql_error_from_response")
    answer = {"data": {"m0": None}, "errors": [{"message": "Refused", "path": ["m0"]}]}
    adapter, _transport, peers = adapter_with(transport=MutationTransport(answer))

    with pytest.raises(GraphQLError, match="Refused"):
        adapter.apply_planned_operation(operation=site_create(), peers=peers)


# ---------------------------------------------------------------------------------------
# The reading of a group's answer (T019, contracts/grouped-write-surface.md)
# ---------------------------------------------------------------------------------------


def _answer(
    status: int, *, body: object = None, headers: dict[str, str] | None = None, text: str | None = None
) -> httpx.Response:
    request = httpx.Request("POST", "http://infrahub.test/graphql/main")
    if text is not None:
        return httpx.Response(status, text=text, headers=headers, request=request)
    return httpx.Response(
        status, json=body if body is not None else {"errors": [{"message": "busy"}]}, headers=headers, request=request
    )


def _shed(retry_after: str | None = "0") -> httpx.Response:
    headers = {"X-Infrahub-Admission": "shed"}
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return _answer(429, headers=headers)


class RecordingStop(threading.Event):
    """A stop signal that records each wait before a resend and returns at once, set or not."""

    def __init__(self, *, set_on_wait: bool = False) -> None:
        super().__init__()
        self.waits: list[float | None] = []
        self.set_on_wait = set_on_wait

    def wait(self, timeout: float | None = None) -> bool:
        self.waits.append(timeout)
        if self.set_on_wait:
            self.set()
        return self.is_set()


def test_refused_aliases_beside_the_ids_of_the_other_aliases() -> None:
    answer = {
        "data": {
            "m0": {"ok": True, "object": {"id": "id-0"}},
            "m1": None,
            "m2": {"ok": True, "object": {"id": "id-2"}},
        },
        "errors": [{"message": "Refused one", "path": ["m1", "object"]}],
    }
    adapter, _transport, peers = adapter_with(transport=MutationTransport(answer))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(3)]

    outcome = adapter.send_planned_group(writes, threading.Event())

    assert outcome.confirmed == {0: "id-0", 2: "id-2"}
    assert outcome.refused == {1: Refusal(message="Refused one", wrote=None)}
    assert outcome.unconfirmed == {}


def test_an_error_that_names_no_alias_leaves_every_write_without_an_id_unconfirmed() -> None:
    answer = {"data": {"m0": {"ok": True, "object": {"id": "id-0"}}, "m1": None}, "errors": [{"message": "Somewhere"}]}
    adapter, _transport, peers = adapter_with(transport=MutationTransport(answer))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(2)]

    outcome = adapter.send_planned_group(writes, threading.Event())

    assert outcome.confirmed == {0: "id-0"}
    assert set(outcome.unconfirmed) == {1}
    assert outcome.refused == {}


def test_an_alias_answered_null_without_an_error_is_unconfirmed() -> None:
    answer = {"data": {"m0": None}}
    adapter, _transport, peers = adapter_with(transport=MutationTransport(answer))

    outcome = adapter.send_planned_group([prepare(adapter, site_create(), peers, 0)], threading.Event())

    assert set(outcome.unconfirmed) == {0}
    assert outcome.refused == {}


@pytest.mark.parametrize(
    "failure",
    [
        _answer(200, text="<html>Bad gateway</html>"),
        _answer(502, text="Bad gateway"),
        httpx.ReadTimeout("timed out"),
        ServerNotResponsiveError(url="http://infrahub.test/graphql/main", timeout=60),
    ],
    ids=["not-json", "http-5xx-not-json", "httpx-timeout", "sdk-timeout"],
)
def test_a_group_whose_answer_cannot_be_read_is_unconfirmed_and_not_sent_again(failure: Any) -> None:  # noqa: ANN401
    """FR-021: a timeout, a lost connection or a body that is not JSON is never sent again."""
    adapter, transport, peers = adapter_with(transport=MutationTransport(failure))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(2)]

    outcome = adapter.send_planned_group(writes, threading.Event())

    assert set(outcome.unconfirmed) == {0, 1}
    assert outcome.confirmed == {}
    assert len(transport.requests) == 1


def test_a_shed_http_429_is_sent_again_after_retry_after() -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(_shed("0"), _shed("0")))
    stop = RecordingStop()

    outcome = adapter.send_planned_group([prepare(adapter, site_create(), peers, 0)], stop)

    assert outcome.confirmed == {0: "id-m0"}
    assert len(transport.requests) == 3
    assert stop.waits == [0.0, 0.0]


def test_a_shed_http_429_waits_at_most_rate_limit_backoff_max() -> None:
    adapter, _transport, peers = adapter_with(transport=MutationTransport(_shed("120"), _shed(None)))
    adapter.write_settings = {"rate_limit_backoff_max": 7.5, "rate_limit_backoff_base": 0.5}
    stop = RecordingStop()

    adapter.send_planned_group([prepare(adapter, site_create(), peers, 0)], stop)

    assert stop.waits[0] == pytest.approx(7.5), "Retry-After of 120 s is clamped to the maximum."
    assert stop.waits[1] is not None
    assert 0 <= stop.waits[1] <= 7.5, "Without Retry-After, the jittered backoff stays within the maximum."


def test_shed_http_429_answers_past_rate_limit_max_retries_refuse_the_group_as_not_written() -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(*(_shed("0") for _ in range(5))))
    adapter.write_settings = {"rate_limit_max_retries": 2}
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(2)]

    outcome = adapter.send_planned_group(writes, RecordingStop())

    assert len(transport.requests) == 3, "Two resends after the first request."
    assert set(outcome.refused) == {0, 1}
    assert all(refusal.wrote is False for refusal in outcome.refused.values())
    assert all(refusal.sent for refusal in outcome.refused.values()), "Infrahub refused them under load."
    assert outcome.confirmed == {}
    assert outcome.unconfirmed == {}


def test_the_default_resend_budget_is_thirty() -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(*(_shed("0") for _ in range(40))))

    outcome = adapter.send_planned_group([prepare(adapter, site_create(), peers, 0)], RecordingStop())

    assert len(transport.requests) == 31
    assert outcome.refused[0].wrote is False


@pytest.mark.parametrize("settings", [{"rate_limit_retry_enabled": False}, {"rate_limit_max_retries": 0}])
def test_a_shed_http_429_without_resends_refuses_the_group_at_once(settings: dict[str, Any]) -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(_shed("0")))
    adapter.write_settings = settings

    outcome = adapter.send_planned_group([prepare(adapter, site_create(), peers, 0)], RecordingStop())

    assert len(transport.requests) == 1
    assert outcome.refused[0].wrote is False


def test_an_http_429_without_the_shed_header_is_not_sent_again_and_leaves_every_write_unconfirmed() -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(_answer(429, headers={"Retry-After": "0"})))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(2)]

    outcome = adapter.send_planned_group(writes, RecordingStop())

    assert len(transport.requests) == 1
    assert set(outcome.unconfirmed) == {0, 1}
    assert outcome.refused == {}


def test_the_stop_signal_during_the_wait_before_a_resend_sends_nothing_more() -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(_shed("30")))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(2)]
    stop = RecordingStop(set_on_wait=True)

    outcome = adapter.send_planned_group(writes, stop)

    assert len(transport.requests) == 1
    assert stop.waits == [30.0]
    assert set(outcome.refused) == {0, 1}
    assert all(refusal.wrote is False for refusal in outcome.refused.values())
    assert not any(refusal.sent for refusal in outcome.refused.values()), "Not sent again because the apply stopped."


def test_a_shed_http_429_on_a_delta_page_is_sent_again() -> None:
    """Research R8: each delta page is a mutation request too, and a shed answer to it is sent again."""
    client = RecordingClient()
    client.existing_peers[TEAM_KIND, "members"] = ["tag-id-1"]
    adapter, transport, peers = adapter_with(client, MutationTransport(None, _shed("0")), owner=OWNER_ID)
    peers.remember(TAG_KIND, {"name": "tag-c"}, "tag-id-3")
    operation = make_operation(
        kind=TEAM_KIND,
        action="update",
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members(["tag-c"])],
    )

    outcome = adapter.send_planned_group([prepare(adapter, operation, peers, 5)], RecordingStop())

    assert outcome.confirmed == {5: "id-m0"}
    queries = transport.queries
    assert "RelationshipRemove(" in queries[1]
    assert "RelationshipRemove(" in queries[2], "The shed page is sent again."
    assert "RelationshipAdd(" in queries[3]


def test_the_stop_signal_during_the_wait_before_a_delta_resend_leaves_the_update_unconfirmed() -> None:
    client = RecordingClient()
    client.existing_peers[TEAM_KIND, "members"] = ["tag-id-1"]
    adapter, transport, peers = adapter_with(client, MutationTransport(None, _shed("5")), owner=OWNER_ID)
    peers.remember(TAG_KIND, {"name": "tag-c"}, "tag-id-3")
    operation = make_operation(
        kind=TEAM_KIND,
        action="update",
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members(["tag-c"])],
    )

    outcome = adapter.send_planned_group([prepare(adapter, operation, peers, 5)], RecordingStop(set_on_wait=True))

    assert set(outcome.unconfirmed) == {5}
    assert len(transport.requests) == 2


def test_the_messages_of_an_answer_never_hold_the_requests_variables() -> None:
    """A delta page carries variables; Infrahub's error and every message stay free of them."""
    client = RecordingClient()
    client.existing_peers[TEAM_KIND, "members"] = ["tag-id-1"]
    refused_delta = {"data": None, "errors": [{"message": "Relationship refused"}]}
    adapter, transport, peers = adapter_with(client, MutationTransport(None, refused_delta), owner=OWNER_ID)
    peers.remember(TAG_KIND, {"name": "tag-c"}, "tag-id-3")
    operation = make_operation(
        kind=TEAM_KIND,
        action="update",
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members(["tag-c"])],
    )

    outcome = adapter.send_planned_group([prepare(adapter, operation, peers, 5)], RecordingStop())

    assert transport.requests[1]["payload"]["variables"]["data"]["nodes"] == [{"id": "tag-id-1"}]
    message = outcome.refused[5].message
    assert "tag-id-1" not in message
    assert OWNER_ID not in message
    assert "variables" not in message


def test_the_messages_of_a_refused_group_never_hold_the_requests_variables() -> None:
    answer = {"data": {"m0": None}, "errors": [{"message": "Refused", "path": ["m0"]}]}
    adapter, transport, peers = adapter_with(transport=MutationTransport(answer, _shed("0")))
    write = prepare(adapter, site_create("secret-site-name"), peers, 0)

    refused = adapter.send_planned_group([write], RecordingStop())
    adapter.write_settings = {"rate_limit_max_retries": 0}
    shed = adapter.send_planned_group([write], RecordingStop())

    for outcome in (refused, shed):
        for refusal in outcome.refused.values():
            assert "secret-site-name" not in refusal.message
    assert len(transport.requests) == 2


@pytest.mark.parametrize("retry_after", ["9" * 400, "soon", "-5"])
def test_a_retry_after_that_is_not_a_wait_falls_back_to_the_backoff(retry_after: str) -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(_shed(retry_after)))
    adapter.write_settings = {"rate_limit_backoff_max": 2.0}
    stop = RecordingStop()

    outcome = adapter.send_planned_group([prepare(adapter, site_create(), peers, 0)], stop)

    assert outcome.confirmed == {0: "id-m0"}
    assert len(transport.requests) == 2
    assert stop.waits[0] is not None
    assert 0 <= stop.waits[0] <= 2.0


# ---------------------------------------------------------------------------------------
# The resume's existence check (T026, research R10)
# ---------------------------------------------------------------------------------------

OTHER_SOURCE = "another-account-1"
PORT_KIND = "TestPort"
TICKET_KIND = "TestTicket"

# No human-friendly ID: a port is keyed on the uniqueness constraint (server, name), and a
# relationship component of it is filtered on the resolved peer's id.
PORT_SCHEMA = NodeSchemaAPI(
    id="port-schema",
    name="Port",
    namespace="Test",
    label="Port",
    default_filter="name__value",
    uniqueness_constraints=[["server", "name__value"]],
    attributes=[AttributeSchemaAPI(id="port-name", name="name", kind=AttributeKind.TEXT, optional=False)],
    relationships=[
        RelationshipSchemaAPI(
            id="port-server",
            name="server",
            peer=SERVER_KIND,
            cardinality=RelationshipCardinality.ONE,
            kind=RelationshipKind.ATTRIBUTE,
            optional=False,
            identifier="port__server",
        )
    ],
)

# A human-friendly ID on a value the server allocates (`number` is read only): a ticket is
# created through its uniqueness constraint on `name`, so the resume is keyed on `name`.
TICKET_SCHEMA = NodeSchemaAPI(
    id="ticket-schema",
    name="Ticket",
    namespace="Test",
    label="Ticket",
    default_filter="name__value",
    human_friendly_id=["number__value"],
    uniqueness_constraints=[["name__value"]],
    attributes=[
        AttributeSchemaAPI(id="ticket-number", name="number", kind=AttributeKind.NUMBER, read_only=True),
        AttributeSchemaAPI(id="ticket-name", name="name", kind=AttributeKind.TEXT, optional=False, unique=True),
    ],
    relationships=[],
)


class ExistingNodesClient(RecordingClient):
    """A recording client whose existence reads are answered by kind, and counted."""

    def __init__(self) -> None:
        super().__init__()
        for kind, schema in ((PORT_KIND, PORT_SCHEMA), (TICKET_KIND, TICKET_SCHEMA)):
            self.live_schema.nodes[kind] = schema
        self.schema.set_cache(self.live_schema)
        self.nodes_by_kind: dict[str, list[InfrahubNodeSync]] = {}
        self.existence_reads: list[dict[str, Any]] = []

    def filters(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        if kwargs.get("property"):
            self.existence_reads.append(kwargs)
            return list(self.nodes_by_kind.get(kwargs["kind"], []))
        return super().filters(*args, **kwargs)

    def node(self, kind: str, node_id: str, **values: Any) -> InfrahubNodeSync:  # noqa: ANN401
        """A node as a read with `property=True` returns it; each value is (value, source id or None)."""
        schema = self.live_schema.nodes[kind]
        relationships = {relationship.name for relationship in schema.relationships}
        data: dict[str, Any] = {"id": node_id}
        for name, (value, source) in values.items():
            source_data = None if source is None else {"id": source, "display_label": None, "__typename": "CoreAccount"}
            if name in relationships:
                data[name] = {"node": {"id": value, "__typename": SERVER_KIND}, "properties": {"source": source_data}}
            else:
                data[name] = {"value": value, "source": source_data}
        return InfrahubNodeSync(client=self, schema=schema, data=data)


def existence_adapter() -> tuple[InfrahubAdapter, ExistingNodesClient, PeerResolver]:
    client = ExistingNodesClient()
    adapter, _transport, peers = adapter_with(client)
    adapter.schema = {**adapter.schema, PORT_KIND: PORT_SCHEMA, TICKET_KIND: TICKET_SCHEMA}
    return adapter, client, peers


def port_create(name: str, server: str = "srv-1") -> PlannedOperation:
    from infrahub_sync.plan.models import RelationshipReference

    return make_operation(
        kind=PORT_KIND,
        identity={"name": name, "server": {"peer_kind": SERVER_KIND, "identity": {"name": server}}},
        payload={"name": name},
        relationships=[
            RelationshipReference(field="server", peer_kind=SERVER_KIND, cardinality="one", peers=[{"name": server}])
        ],
    )


def test_no_node_holding_the_key_is_none() -> None:
    adapter, _client, peers = existence_adapter()
    operation = site_create("site-a")

    found = adapter.existing_create_ids([operation], peers)

    assert found == {operation.operation_id: ExistingNode.none}


def test_one_node_whose_key_values_hold_the_runs_source_is_one_with_its_id() -> None:
    adapter, client, peers = existence_adapter()
    client.nodes_by_kind[SITE_KIND] = [client.node(SITE_KIND, "site-node-1", name=("site-a", IMPORT_ACCOUNT_ID))]
    operation = site_create("site-a")

    found = adapter.existing_create_ids([operation], peers)

    assert found == {operation.operation_id: ExistingNode.one("site-node-1")}
    [read] = client.existence_reads
    assert read["kind"] == SITE_KIND
    assert read["name__values"] == ["site-a"]
    assert read["populate_store"] is False


@pytest.mark.parametrize("source", [OTHER_SOURCE, None], ids=["another-source", "no-source"])
def test_one_node_whose_key_values_hold_another_source_or_none_is_not_imported(source: str | None) -> None:
    """Spec D13: a node this import did not write is refused, never updated."""
    adapter, client, peers = existence_adapter()
    client.nodes_by_kind[SITE_KIND] = [client.node(SITE_KIND, "site-node-1", name=("site-a", source))]
    operation = site_create("site-a")

    found = adapter.existing_create_ids([operation], peers)[operation.operation_id]

    assert found == ExistingNode.not_imported("site-node-1")
    assert found.key == {"name": "site-a"}


def test_several_nodes_holding_the_key_are_several() -> None:
    adapter, client, peers = existence_adapter()
    client.nodes_by_kind[SITE_KIND] = [
        client.node(SITE_KIND, "site-node-1", name=("site-a", IMPORT_ACCOUNT_ID)),
        client.node(SITE_KIND, "site-node-2", name=("site-a", IMPORT_ACCOUNT_ID)),
    ]
    operation = site_create("site-a")

    found = adapter.existing_create_ids([operation], peers)

    assert found == {operation.operation_id: ExistingNode.several(2)}


def test_a_constraint_with_a_relationship_matches_only_the_node_of_the_resolved_peer() -> None:
    """Independent review E1: the key holds the server, so a port of another server is not this create's node."""
    adapter, client, peers = existence_adapter()
    peers.remember(SERVER_KIND, {"name": "srv-1"}, "server-1")
    client.nodes_by_kind[PORT_KIND] = [
        client.node(PORT_KIND, "port-of-server-2", name=("eth0", IMPORT_ACCOUNT_ID), server=("server-2", None)),
        client.node(PORT_KIND, "port-of-server-1", name=("eth0", IMPORT_ACCOUNT_ID), server=("server-1", None)),
    ]
    operation = port_create("eth0")

    found = adapter.existing_create_ids([operation], peers)

    assert found == {operation.operation_id: ExistingNode.one("port-of-server-1")}
    [read] = client.existence_reads
    assert read["server__ids"] == ["server-1"]
    assert read["name__values"] == ["eth0"]


def test_a_kind_whose_human_friendly_id_the_server_allocates_is_keyed_on_the_constraint_its_create_covers() -> None:
    """Independent review E1: `number` is allocated by the server, so the key is `name`."""
    adapter, client, peers = existence_adapter()
    client.nodes_by_kind[TICKET_KIND] = [client.node(TICKET_KIND, "ticket-1", name=("t-1", IMPORT_ACCOUNT_ID))]
    operation = make_operation(kind=TICKET_KIND, identity={"name": "t-1"}, payload={"name": "t-1"})

    found = adapter.existing_create_ids([operation], peers)

    assert found == {operation.operation_id: ExistingNode.one("ticket-1")}
    [read] = client.existence_reads
    assert "name__values" in read
    assert not any(name.startswith("number") for name in read)


VLAN_KIND = "TestVlan"
# A key of a number and a text: the number matches by numeric value, the text by its exact characters.
VLAN_SCHEMA = NodeSchemaAPI(
    id="vlan-schema",
    name="Vlan",
    namespace="Test",
    label="Vlan",
    default_filter="vlan_id__value",
    human_friendly_id=["vlan_id__value", "code__value"],
    attributes=[
        AttributeSchemaAPI(id="vlan-id", name="vlan_id", kind=AttributeKind.NUMBER, optional=False),
        AttributeSchemaAPI(id="vlan-code", name="code", kind=AttributeKind.TEXT, optional=False),
    ],
    relationships=[],
)


@pytest.mark.parametrize(
    ("planned", "read", "found"),
    [
        ((42.0, "a"), (42, "a"), "one"),
        ((42, "a"), (42.0, "a"), "one"),
        ((42, "042"), (42, "42"), "none"),
        ((42, "a"), (43, "a"), "none"),
    ],
    ids=["planned-float-read-int", "planned-int-read-float", "text-keeps-its-characters", "another-number"],
)
def test_a_number_component_matches_by_numeric_value_and_a_text_component_by_its_characters(
    planned: tuple[Any, str], read: tuple[Any, str], found: str
) -> None:
    adapter, client, peers = existence_adapter()
    client.live_schema.nodes[VLAN_KIND] = VLAN_SCHEMA
    client.schema.set_cache(client.live_schema)
    adapter.schema = {**adapter.schema, VLAN_KIND: VLAN_SCHEMA}
    client.nodes_by_kind[VLAN_KIND] = [
        client.node(VLAN_KIND, "vlan-1", vlan_id=(read[0], IMPORT_ACCOUNT_ID), code=(read[1], IMPORT_ACCOUNT_ID))
    ]
    identity = {"vlan_id": planned[0], "code": planned[1]}
    operation = make_operation(kind=VLAN_KIND, identity=identity, payload=identity)

    answer = adapter.existing_create_ids([operation], peers)[operation.operation_id]

    assert answer.state == found


def test_a_key_whose_peer_resolves_to_no_node_is_unfilterable_and_never_none() -> None:
    adapter, client, peers = existence_adapter()
    operation = port_create("eth0", server="srv-missing")

    found = adapter.existing_create_ids([operation], peers)[operation.operation_id]

    assert found.state == "unfilterable"
    assert found.component == "server"
    assert client.existence_reads == [], "Nothing filterable is left, so nothing is read."


def test_a_key_component_without_a_value_is_unfilterable_and_never_none() -> None:
    adapter, client, peers = existence_adapter()
    operation = make_operation(kind=SITE_KIND, identity={"name": "  "}, payload={"name": "  "})

    found = adapter.existing_create_ids([operation], peers)[operation.operation_id]

    assert found.state == "unfilterable"
    assert found.component == "name__value"
    assert client.existence_reads == []


def test_a_kind_the_destination_does_not_declare_is_unfilterable() -> None:
    adapter, _client, peers = existence_adapter()
    operation = make_operation(kind="TestUnknown", identity={"name": "x"}, payload={"name": "x"})

    found = adapter.existing_create_ids([operation], peers)[operation.operation_id]

    assert found.state == "unfilterable"


def test_the_creates_of_one_kind_are_read_in_one_query_not_one_per_create() -> None:
    adapter, client, peers = existence_adapter()
    operations = [site_create(f"site-{index}") for index in range(20)]
    client.nodes_by_kind[SITE_KIND] = [client.node(SITE_KIND, "site-node-7", name=("site-7", IMPORT_ACCOUNT_ID))]

    found = adapter.existing_create_ids(operations, peers)

    assert len(client.existence_reads) == 1
    assert sorted(client.existence_reads[0]["name__values"]) == sorted(f"site-{index}" for index in range(20))
    assert found[operations[7].operation_id] == ExistingNode.one("site-node-7")
    assert all(
        found[operation.operation_id] == ExistingNode.none for operation in operations if operation is not operations[7]
    )


def test_the_read_asks_for_the_key_values_only_and_their_properties() -> None:
    adapter, client, peers = existence_adapter()
    adapter.existing_create_ids([site_create("site-a")], peers)

    [read] = client.existence_reads
    assert read["property"] is True
    assert set(read["exclude"]) == {"description", "comment"}


def test_a_found_create_with_an_owner_puts_it_only_on_the_edges_it_adds_and_sends_the_adr_0074_delta() -> None:
    """Independent review E2: a found create is prepared as an update, with the current-peer read and delta."""
    client = RecordingClient()
    client.existing_peers[TEAM_KIND, "members"] = ["tag-id-1", "tag-id-2"]
    adapter, transport, peers = adapter_with(client, owner=OWNER_ID)
    peers.remember(TAG_KIND, {"name": "tag-b"}, "tag-id-2")
    peers.remember(TAG_KIND, {"name": "tag-c"}, "tag-id-3")
    operation = make_operation(
        kind=TEAM_KIND,
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members(["tag-b", "tag-c"])],
    )

    write = prepare(adapter, operation, peers, 3, existing_id="found-team-1")
    outcome = adapter.send_planned_group([write], threading.Event())

    assert write.operation.action == "create"
    assert any(event == "get" for event, _ in client.events), "The node's current peers are read."
    assert f"m0: {TEAM_KIND}Update(" in transport.queries[0]
    assert "owner:" not in transport.queries[0], "No owner on the values of a found create."
    added = transport.requests[-1]["payload"]["variables"]["data"]["nodes"]
    assert [edge["id"] for edge in added] == ["tag-id-3"]
    assert added[0]["_relation__owner"] == OWNER_ID
    assert outcome.confirmed == {3: "id-m0"}


# ---------------------------------------------------------------------------------------
# The resend of one write after a transient database error (product owner, 2026-12-15)
# ---------------------------------------------------------------------------------------

# The message Infrahub answers for an alias whose mutation raised Neo4j's
# `Neo.TransientError.Transaction.Outdated`: the driver's `message` of the error, which graphql-core
# puts in the GraphQL error, with `UNDEFINED_ERROR` and the status 500 of Infrahub's catalogue.
OUTDATED = (
    "The transaction read outdated data and cannot be recovered due to concurrent data modification. "
    "Retry the transaction."
)
# The message of a driver error that carries no server message (`neo4j.exceptions.DriverError`),
# such as a lost session or a commit whose outcome is not known: not a transient error class.
UNKNOWN_DRIVER_ERROR = "50N42: Unexpected error has occurred. See debug log for details."


def _database_error(alias: str, message: str = OUTDATED, *, code: str = "UNDEFINED_ERROR") -> dict[str, Any]:
    """An answer whose alias `alias` is refused with `message`, the other aliases of `m0` to `m2` confirmed."""
    return {
        "data": {
            name: None if name == alias else {"ok": True, "object": {"id": f"id-{name}"}} for name in ("m0", "m1", "m2")
        },
        "errors": [
            {
                "message": message,
                "locations": [{"line": 12, "column": 5}],
                "path": [alias],
                "extensions": {"code": code, "http_status": 500, "data": {}},
            }
        ],
    }


def _alone_refused(message: str = OUTDATED) -> dict[str, Any]:
    """The answer to a write resent alone, refused with `message`."""
    return {
        "data": {"m0": None},
        "errors": [{"message": message, "path": ["m0"], "extensions": {"code": "UNDEFINED_ERROR", "http_status": 500}}],
    }


def test_a_write_refused_with_a_transient_database_error_is_sent_again_alone_and_confirmed() -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(_database_error("m1")))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(3)]
    stop = RecordingStop()

    outcome = adapter.send_planned_group(writes, stop)

    assert outcome.confirmed == {0: "id-m0", 1: "id-m0", 2: "id-m2"}
    assert outcome.refused == {}
    assert outcome.unconfirmed == {}
    assert outcome.resends == 1
    assert len(transport.requests) == 2
    resent = transport.queries[1]
    assert f"m0: {SITE_KIND}Create(" in resent
    assert "m1:" not in resent, "The write is sent again alone."
    assert transport.requests[1]["headers"] == {"X-Infrahub-Tracker": "mutation-planned-group"}
    assert '"site-1"' in resent
    assert len(stop.waits) == 1
    assert stop.waits[0] is not None
    assert 0 < stop.waits[0] <= 2.0


def test_an_update_refused_with_a_transient_database_error_is_sent_again_as_an_update_with_its_id() -> None:
    answer = {
        "data": {"m0": None},
        "errors": [{"message": OUTDATED, "path": ["m0"], "extensions": {"code": "UNDEFINED_ERROR"}}],
    }
    adapter, transport, peers = adapter_with(transport=MutationTransport(answer))

    outcome = adapter.send_planned_group([prepare(adapter, site_update(), peers, 4)], RecordingStop())

    assert outcome.confirmed == {4: "id-m0"}
    assert outcome.resends == 1
    assert f"m0: {SITE_KIND}Update(" in transport.queries[1]
    assert DEFAULT_DESTINATION_ID in transport.queries[1]


def test_a_write_still_refused_after_three_resends_is_refused_as_before() -> None:
    adapter, transport, peers = adapter_with(
        transport=MutationTransport(_database_error("m0"), *(_alone_refused() for _ in range(5)))
    )
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(3)]
    stop = RecordingStop()

    outcome = adapter.send_planned_group(writes, stop)

    assert len(transport.requests) == 4, "The group, then three resends of the refused write."
    assert outcome.resends == 3
    assert outcome.refused == {0: Refusal(message=OUTDATED, wrote=None)}
    assert outcome.confirmed == {1: "id-m1", 2: "id-m2"}
    assert isinstance(outcome.errors[0], GraphQLError)
    assert len(stop.waits) == 3
    assert all(wait is not None and 0 < wait <= 2.0 for wait in stop.waits)


@pytest.mark.parametrize(
    ("message", "code"),
    [
        (UNKNOWN_DRIVER_ERROR, "UNDEFINED_ERROR"),
        ("A node with that name already exists.", "UNIQUENESS_VIOLATION"),
        ("Something else went wrong. Retry the transaction.", "UNDEFINED_ERROR"),
        (OUTDATED, "UNIQUENESS_VIOLATION"),
    ],
    ids=["unknown-driver-error", "uniqueness", "same-last-sentence", "transient-text-with-another-code"],
)
def test_a_refusal_that_names_no_transient_database_error_is_not_sent_again(message: str, code: str) -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(_database_error("m1", message, code=code)))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(3)]

    outcome = adapter.send_planned_group(writes, RecordingStop())

    assert len(transport.requests) == 1
    assert outcome.resends == 0
    assert outcome.refused == {1: Refusal(message=message, wrote=None)}


def test_two_errors_on_one_alias_are_not_a_transient_refusal() -> None:
    answer = _database_error("m0")
    answer["errors"].append({"message": "A second error.", "path": ["m0", "object"]})
    adapter, transport, peers = adapter_with(transport=MutationTransport(answer))

    outcome = adapter.send_planned_group([prepare(adapter, site_create(), peers, 0)], RecordingStop())

    assert len(transport.requests) == 1
    assert outcome.resends == 0
    assert set(outcome.refused) == {0}


def test_a_whole_request_answered_http_500_is_not_sent_again_and_stays_unconfirmed() -> None:
    """An error outside the aliases names no write, so it proves nothing about what was written."""
    body = {"data": None, "errors": [{"message": OUTDATED, "extensions": {"code": "UNDEFINED_ERROR"}}]}
    adapter, transport, peers = adapter_with(transport=MutationTransport(_answer(500, body=body)))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(2)]

    outcome = adapter.send_planned_group(writes, RecordingStop())

    assert len(transport.requests) == 1
    assert outcome.resends == 0
    assert set(outcome.unconfirmed) == {0, 1}


def test_the_stop_signal_before_a_transient_resend_sends_nothing_more_and_keeps_the_refusal() -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(_database_error("m1")))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(3)]
    stop = RecordingStop(set_on_wait=True)

    outcome = adapter.send_planned_group(writes, stop)

    assert len(transport.requests) == 1
    assert outcome.resends == 0
    assert outcome.refused == {1: Refusal(message=OUTDATED, wrote=None)}
    assert outcome.confirmed == {0: "id-m0", 2: "id-m2"}


def test_a_transient_resend_that_fails_in_transport_leaves_the_write_unconfirmed() -> None:
    adapter, transport, peers = adapter_with(
        transport=MutationTransport(_database_error("m1"), httpx.ReadTimeout("timed out"))
    )
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(3)]

    outcome = adapter.send_planned_group(writes, RecordingStop())

    assert len(transport.requests) == 2
    assert outcome.resends == 0, "A resend whose transport failed got no answer, so it is not counted."
    assert set(outcome.unconfirmed) == {1}
    assert 1 not in outcome.refused
    assert outcome.confirmed == {0: "id-m0", 2: "id-m2"}


def test_a_transient_resend_answered_only_with_a_shed_http_429_is_not_counted() -> None:
    adapter, transport, peers = adapter_with(transport=MutationTransport(_database_error("m1"), _shed("0")))
    adapter.write_settings = {"rate_limit_max_retries": 0}
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(3)]

    outcome = adapter.send_planned_group(writes, RecordingStop())

    assert len(transport.requests) == 2
    assert outcome.resends == 0, "Infrahub shed the resend before any handler ran, so it is not counted."
    assert outcome.refused == {1: Refusal(message=OUTDATED, wrote=None)}


def test_a_transient_resend_answered_with_an_http_error_status_is_counted() -> None:
    """An answer that is not shed counts, whatever its status: the resend reached Infrahub."""
    adapter, _transport, peers = adapter_with(
        transport=MutationTransport(_database_error("m1"), _answer(502, text="Bad gateway"))
    )
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(3)]

    outcome = adapter.send_planned_group(writes, RecordingStop())

    assert outcome.resends == 1
    assert set(outcome.unconfirmed) == {1}


def test_a_transient_resend_refused_otherwise_is_refused_with_its_new_message() -> None:
    adapter, transport, peers = adapter_with(
        transport=MutationTransport(_database_error("m1"), _alone_refused("A node with that name already exists."))
    )
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(3)]

    outcome = adapter.send_planned_group(writes, RecordingStop())

    assert len(transport.requests) == 2
    assert outcome.refused == {1: Refusal(message="A node with that name already exists.", wrote=None)}


def test_a_confirmed_update_resent_after_a_transient_error_sends_its_deltas_once() -> None:
    client = RecordingClient()
    client.existing_peers[TEAM_KIND, "members"] = ["tag-id-1", "tag-id-2"]
    answer = {
        "data": {"m0": None},
        "errors": [{"message": OUTDATED, "path": ["m0"], "extensions": {"code": "UNDEFINED_ERROR"}}],
    }
    adapter, transport, peers = adapter_with(client, MutationTransport(answer), owner=OWNER_ID)
    peers.remember(TAG_KIND, {"name": "tag-b"}, "tag-id-2")
    peers.remember(TAG_KIND, {"name": "tag-c"}, "tag-id-3")
    operation = make_operation(
        kind=TEAM_KIND,
        action="update",
        identity={"name": "team-a"},
        payload={"name": "team-a"},
        relationships=[_members(["tag-b", "tag-c"])],
    )
    write = prepare(adapter, operation, peers, 0)
    assert [delta.field for delta in write.deltas] == ["members"]

    outcome = adapter.send_planned_group([write], RecordingStop())

    assert outcome.confirmed == {0: "id-m0"}
    assert len(transport.requests) == 4, "The update, its resend, then one remove and one add."
    assert [f"m0: {TEAM_KIND}Update(" in query for query in transport.queries[:2]] == [True, True]
    assert "RelationshipRemove(" in transport.queries[2]
    assert "RelationshipAdd(" in transport.queries[3]


def _kind_like(schema: NodeSchemaAPI, *, name: str, **update: Any) -> NodeSchemaAPI:  # noqa: ANN401
    return schema.model_copy(update={"id": f"{name.lower()}-schema", "name": name, **update})


@pytest.mark.parametrize("inherit_from", [["CoreGroup"], ["CoreThread"]], ids=["group-kind", "thread-kind"])
def test_a_write_of_a_group_or_thread_kind_is_not_sent_again(inherit_from: list[str]) -> None:
    """Infrahub reads the database after such a write is committed, so its error does not prove nothing was written."""
    schema = _kind_like(SITE_SCHEMA, name="Watched", inherit_from=inherit_from)
    client = RecordingClient()
    client.schema.set_cache(BranchSchema(hash="watched", nodes={**client.live_schema.nodes, "TestWatched": schema}))
    answer = {
        "data": {"m0": None},
        "errors": [{"message": OUTDATED, "path": ["m0"], "extensions": {"code": "UNDEFINED_ERROR"}}],
    }
    adapter, transport, peers = adapter_with(client, MutationTransport(answer))
    adapter.schema["TestWatched"] = schema
    operation = make_operation(kind="TestWatched", identity={"name": "w"}, payload={"name": "w"})

    write = prepare(adapter, operation, peers)
    outcome = adapter.send_planned_group([write], RecordingStop())

    assert not write.transient_resend
    assert len(transport.requests) == 1
    assert outcome.refused == {0: Refusal(message=OUTDATED, wrote=None)}


def test_a_write_that_sets_profiles_is_not_sent_again() -> None:
    """Infrahub applies the profiles of a created node in a second write, after its first transaction."""
    from infrahub_sync.plan.models import RelationshipReference

    profiles = RelationshipSchemaAPI(
        id="site-profiles",
        name="profiles",
        peer=TAG_KIND,
        cardinality=RelationshipCardinality.MANY,
        kind=RelationshipKind.PROFILE,
        optional=True,
        identifier="node__profile",
    )
    schema = _kind_like(SITE_SCHEMA, name="Profiled", relationships=[profiles])
    client = RecordingClient()
    client.schema.set_cache(BranchSchema(hash="profiled", nodes={**client.live_schema.nodes, "TestProfiled": schema}))
    adapter, _transport, peers = adapter_with(client)
    adapter.schema["TestProfiled"] = schema
    peers.remember(TAG_KIND, {"name": "profile-a"}, "profile-id-1")
    operation = make_operation(
        kind="TestProfiled",
        identity={"name": "p"},
        payload={"name": "p"},
        relationships=[
            RelationshipReference(
                field="profiles", peer_kind=TAG_KIND, cardinality="many", peers=[{"name": "profile-a"}]
            )
        ],
    )

    assert not prepare(adapter, operation, peers).transient_resend


def test_an_ordinary_create_and_update_may_be_sent_again() -> None:
    adapter, _transport, peers = adapter_with()

    assert prepare(adapter, site_create(), peers).transient_resend
    assert prepare(adapter, site_update(), peers, 1).transient_resend


def test_an_answer_other_than_http_200_is_never_read_as_a_transient_refusal() -> None:
    """FR-021: Infrahub answers an alias's error inside HTTP 200; any other status proves nothing about the write."""
    adapter, transport, peers = adapter_with(transport=MutationTransport(_answer(500, body=_database_error("m1"))))
    writes = [prepare(adapter, site_create(f"site-{index}"), peers, index) for index in range(3)]

    outcome = adapter.send_planned_group(writes, RecordingStop())

    assert len(transport.requests) == 1
    assert outcome.resends == 0
    assert outcome.refused == {1: Refusal(message=OUTDATED, wrote=None)}
