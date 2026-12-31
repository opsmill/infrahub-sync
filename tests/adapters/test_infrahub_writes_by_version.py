"""Infrahub 1.12 and Infrahub 1.13 each accept the mutations that the adapter renders and sends.

Every request of these cases goes through the real SDK client to an `InfrahubGraphQLServer`, which
validates it against the GraphQL schema of its version. The assertions read what the server
accepted, so a mutation in the form of the other version fails the case.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.node import InfrahubNodeSync
from infrahub_sdk.schema import InfrahubSchemaSync
from infrahub_sdk.schema.main import BranchSchema, NodeSchemaAPI

from infrahub_sync.adapters.infrahub import InfrahubAdapter
from infrahub_sync.configuration.infrahub_lineage import InfrahubLineageSettings, NamedLineageNode
from infrahub_sync.infrahub_relationship_input import RelationshipInputUnreadableError
from infrahub_sync.plan.models import PlannedOperation, RelationshipReference
from tests.adapters.test_infrahub_planned_write import (
    APPLY_RUN_ID,
    DEFAULT_DESTINATION_ID,
    IMPORT_ACCOUNT_ID,
    OWNER_ID,
    SITE_KIND,
    SITE_SCHEMA,
    TAG_KIND,
    TAG_SCHEMA,
    apply_and_record_state,
    apply_run_dir,
    engine_over,
    make_operation,
    write_artifact,
)
from tests.helpers.infrahub_graphql import ROUTER_KIND, ROUTER_SCHEMA, InfrahubGraphQLServer, InfrahubVersion
from tests.plan.artifact_fixtures import CONFIG_VERSION, operation_record
from tests.plan.ownership_fixtures import granted_ownership

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

VERSIONS: tuple[InfrahubVersion, ...] = ("1.12", "1.13")
GROUP_KIND = "CoreAccountGroup"
GROUP_SCHEMA = NodeSchemaAPI(id="group-schema", name="AccountGroup", namespace="Core", attributes=[], relationships=[])
OWNERS = [{"id": OWNER_ID}]


class RouterClient(InfrahubClientSync):
    """A real SDK client whose GraphQL requests an `InfrahubGraphQLServer` answers.

    `get` answers the lookup of the named owner and the read of a router's current tags.
    """

    def __init__(self, server: InfrahubGraphQLServer, current_tags: Sequence[str] = ()) -> None:
        config = Config(address="http://infrahub.test", api_token="token", sync_requester=server.request)  # noqa: S106
        super().__init__(config=config)
        branch_schema = BranchSchema(
            hash="fixture",
            nodes={ROUTER_KIND: ROUTER_SCHEMA, SITE_KIND: SITE_SCHEMA, TAG_KIND: TAG_SCHEMA, GROUP_KIND: GROUP_SCHEMA},
        )
        self.schema.set_cache(branch_schema)
        self.schema._fetch = lambda *_args, **_kwargs: branch_schema  # ty: ignore[invalid-assignment]
        self.current_tags = current_tags
        self.reads: list[str] = []

    def get(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        del args
        self.reads.append(kwargs["kind"])
        if kwargs["kind"] == GROUP_KIND:
            return InfrahubNodeSync(client=self, schema=GROUP_SCHEMA, data={"id": OWNER_ID})
        tags = [{"id": f"id-{name}", "hfid": [name], "__typename": TAG_KIND} for name in self.current_tags]
        return InfrahubNodeSync(client=self, schema=ROUTER_SCHEMA, data={"id": kwargs["id"], "tags": tags})


def _adapter(client: RouterClient, *, owner: bool, protect: bool = False) -> InfrahubAdapter:
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    adapter.client = client
    adapter.schema = client.schema.all()
    adapter.lineage_settings = InfrahubLineageSettings(
        owner=NamedLineageNode(kind="CoreAccountGroup", name="network-team") if owner else None, protect=protect
    )
    return adapter


def _written(
    version: InfrahubVersion,
    *operations: PlannedOperation,
    owner: bool = False,
    protect: bool = False,
    existing_id: str | None = None,
    current_tags: Sequence[str] = (),
) -> list[tuple[str, dict[str, Any]]]:
    """Send the operations as one group to one Infrahub version, and return what the server accepted."""
    server = InfrahubGraphQLServer(version, account_id=IMPORT_ACCOUNT_ID)
    client = RouterClient(server, current_tags)
    adapter = _adapter(client, owner=owner, protect=protect)
    adapter.resolve_lineage()
    peers = adapter.new_peer_resolver()
    for name in ("site-a", "site-b"):
        peers.remember(SITE_KIND, {"name": name}, f"id-{name}")
    for name in ("tag-a", "tag-b", "tag-c"):
        peers.remember(TAG_KIND, {"name": name}, f"id-{name}")

    writes = [
        adapter.prepare_planned_write(operation=operation, position=index, peers=peers, existing_id=existing_id)
        for index, operation in enumerate(operations)
    ]
    outcome = adapter.send_planned_group(writes, threading.Event())

    assert (outcome.refused, outcome.unconfirmed) == ({}, {}), f"Infrahub {version} accepts every write."
    assert len(outcome.confirmed) == len(operations)
    return server.written


def _router(
    action: str,
    payload: Mapping[str, Any] | None = None,
    *,
    site: str | None = None,
    tags: Sequence[str] | None = None,
    empties_site: bool = False,
) -> PlannedOperation:
    """A create or an update of the router `router-a`, with a relationship for each argument that is given."""
    relationships: list[RelationshipReference] = []
    if site is not None or empties_site:
        sites = [] if site is None else [{"name": site}]
        relationships.append(RelationshipReference(field="site", peer_kind=SITE_KIND, cardinality="one", peers=sites))
    if tags is not None:
        relationships.append(
            RelationshipReference(
                field="tags", peer_kind=TAG_KIND, cardinality="many", peers=[{"name": name} for name in tags]
            )
        )
    return make_operation(
        kind=ROUTER_KIND,
        action=action,
        identity={"name": "router-a"},
        payload={"name": "router-a", **(payload or {})},
        relationships=relationships or None,
    )


def _peer(name: str, **properties: Any) -> dict[str, Any]:  # noqa: ANN401
    return {"id": f"id-{name}", "_relation__source": IMPORT_ACCOUNT_ID, **properties}


NAME = {"value": "router-a", "source": IMPORT_ACCOUNT_ID}
UPDATED = {"name": NAME, "id": DEFAULT_DESTINATION_ID}


def test_infrahub_1_12_accepts_a_create_with_one_peer_and_with_many() -> None:
    assert _written("1.12", _router("create", site="site-a", tags=["tag-a", "tag-b"])) == [
        ("TestRouterCreate", {"name": NAME, "site": _peer("site-a"), "tags": [_peer("tag-a"), _peer("tag-b")]})
    ]


def test_infrahub_1_13_accepts_a_create_with_one_peer_and_with_many() -> None:
    assert _written("1.13", _router("create", site="site-a", tags=["tag-a", "tag-b"])) == [
        (
            "TestRouterCreate",
            {
                "name": NAME,
                "site": {"peer": _peer("site-a")},
                "tags": {"peers": [_peer("tag-a"), _peer("tag-b")]},
            },
        )
    ]


def test_infrahub_1_12_stores_the_owner_of_a_create_on_each_attribute_and_each_peer() -> None:
    """A relationship without a peer has no edge, so Infrahub 1.12 has no place for its owner."""
    operation = _router("create", {"description": None}, site="site-a", tags=[])

    assert _written("1.12", operation, owner=True, protect=True) == [
        (
            "TestRouterCreate",
            {
                "name": {**NAME, "owner": OWNER_ID, "is_protected": True},
                "description": {"value": None},
                "site": _peer("site-a", _relation__owner=OWNER_ID, _relation__is_protected=True),
                "tags": [],
            },
        )
    ]


def test_infrahub_1_13_stores_the_owner_of_a_create_on_each_attribute_and_each_relationship() -> None:
    """The same fields as on 1.12, and a relationship without a peer; no deprecated `owner` and no link owner."""
    operation = _router("create", {"description": None}, site="site-a", tags=[])

    assert _written("1.13", operation, owner=True, protect=True) == [
        (
            "TestRouterCreate",
            {
                "name": {**NAME, "owners": OWNERS, "is_protected": True},
                "description": {"value": None},
                "site": {"peer": _peer("site-a", _relation__is_protected=True), "owners": OWNERS},
                "tags": {"peers": [], "owners": OWNERS},
            },
        )
    ]


@pytest.mark.parametrize("owner", [False, True], ids=["no-owner", "owner"])
@pytest.mark.parametrize(
    ("version", "operation", "relationships"),
    [
        pytest.param(
            "1.12",
            _router("update", site="site-b", tags=["tag-b", "tag-c"]),
            {"site": _peer("site-b"), "tags": [_peer("tag-b"), _peer("tag-c")]},
            id="1.12-changes",
        ),
        pytest.param(
            "1.13",
            _router("update", site="site-b", tags=["tag-b", "tag-c"]),
            {"site": {"peer": _peer("site-b")}, "tags": {"peers": [_peer("tag-b"), _peer("tag-c")]}},
            id="1.13-changes",
        ),
        pytest.param("1.12", _router("update", tags=["tag-a"]), {"tags": [_peer("tag-a")]}, id="1.12-shrinks"),
        pytest.param(
            "1.13", _router("update", tags=["tag-a"]), {"tags": {"peers": [_peer("tag-a")]}}, id="1.13-shrinks"
        ),
        pytest.param("1.12", _router("update", tags=[]), {"tags": []}, id="1.12-empties-many"),
        pytest.param("1.13", _router("update", tags=[]), {"tags": {"peers": []}}, id="1.13-empties-many"),
        pytest.param("1.12", _router("update", empties_site=True), {"site": None}, id="1.12-empties-one-peer"),
        pytest.param(
            "1.13", _router("update", empties_site=True), {"site": {"peer": None}}, id="1.13-empties-one-peer"
        ),
    ],
)
def test_each_version_accepts_an_update_that_sends_no_owner(
    version: InfrahubVersion, operation: PlannedOperation, relationships: dict[str, Any], *, owner: bool
) -> None:
    """The update is the same with and without a configured owner, so Infrahub keeps the owners it holds."""
    written = _written(version, operation, owner=owner, current_tags=["tag-a", "tag-b"])

    assert written == [("TestRouterUpdate", {**UPDATED, **relationships})]


@pytest.mark.parametrize("version", VERSIONS)
def test_each_version_accepts_a_large_update_as_changes_without_an_owner(version: InfrahubVersion) -> None:
    """The peers to remove and to add keep the list of peers that `RelationshipAdd` takes in both versions."""
    kept = [f"tag-{index:02d}" for index in range(12)]
    operation = _router("update", tags=[*kept, "tag-c"])

    assert _written(version, operation, owner=True, protect=True, current_tags=[*kept, "tag-dropped"]) == [
        ("TestRouterUpdate", {"name": {**NAME, "is_protected": True}, "id": DEFAULT_DESTINATION_ID}),
        ("RelationshipRemove", {"id": DEFAULT_DESTINATION_ID, "name": "tags", "nodes": [{"id": "id-tag-dropped"}]}),
        (
            "RelationshipAdd",
            {"id": DEFAULT_DESTINATION_ID, "name": "tags", "nodes": [_peer("tag-c", _relation__is_protected=True)]},
        ),
    ]


@pytest.mark.parametrize(
    ("version", "relationships"),
    [
        ("1.12", {"site": _peer("site-a"), "tags": [_peer("tag-a")]}),
        ("1.13", {"site": {"peer": _peer("site-a")}, "tags": {"peers": [_peer("tag-a")]}}),
    ],
)
def test_a_create_that_a_resume_found_is_an_update_that_sends_no_owner(
    version: InfrahubVersion, relationships: dict[str, Any]
) -> None:
    operation = _router("create", site="site-a", tags=["tag-a"])

    assert _written(version, operation, owner=True, existing_id="found-router") == [
        ("TestRouterUpdate", {"name": NAME, "id": "found-router", **relationships})
    ]


@pytest.mark.parametrize("version", VERSIONS)
def test_each_version_accepts_a_group_of_writes_with_and_without_relationships(version: InfrahubVersion) -> None:
    """Infrahub refuses a whole request for one relationship in the wrong form."""
    written = _written(version, _router("create"), _router("create", site="site-a"), _router("update", tags=["tag-a"]))

    assert [mutation for mutation, _ in written] == ["TestRouterCreate", "TestRouterCreate", "TestRouterUpdate"]


@pytest.mark.parametrize(
    ("version", "name", "site", "tags"),
    [
        (
            "1.12",
            {**NAME, "owner": OWNER_ID},
            _peer("site-a", _relation__owner=OWNER_ID),
            [{"id": "id-tag-a"}, _peer("tag-b", _relation__owner=OWNER_ID)],
        ),
        (
            "1.13",
            {**NAME, "owners": OWNERS},
            {"peer": _peer("site-a"), "owners": OWNERS},
            {"peers": [{"id": "id-tag-a"}, _peer("tag-b")]},
        ),
    ],
)
def test_a_relationship_with_a_peer_from_a_pool_gets_no_owners(
    version: InfrahubVersion, name: dict[str, Any], site: dict[str, Any], tags: object
) -> None:
    """Infrahub 1.13 has one list of owners for all peers of a relationship, so one pool peer leaves it out."""
    render = InfrahubSchemaSync.generate_payload_create

    def allocate_first_tag(self: InfrahubSchemaSync, **kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
        payload = render(self, **kwargs)
        payload["tags"][0]["from_pool"] = {"id": "pool-1"}
        return payload

    with patch.object(InfrahubSchemaSync, "generate_payload_create", allocate_first_tag):
        written = _written(version, _router("create", site="site-a", tags=["tag-a", "tag-b"]), owner=True)

    assert written == [("TestRouterCreate", {"name": name, "site": site, "tags": tags})]


@pytest.mark.parametrize("version", VERSIONS)
def test_the_relationship_form_is_read_once_per_apply_before_the_first_write(
    version: InfrahubVersion, tmp_path: Path
) -> None:
    server = InfrahubGraphQLServer(version, account_id=IMPORT_ACCOUNT_ID)
    directory = apply_run_dir(tmp_path)
    records = [
        operation_record(kind=ROUTER_KIND, identity={"name": name}, payload={"name": name})
        for name in ("router-a", "router-b")
    ]
    write_artifact(directory, records, run_id=APPLY_RUN_ID, source_snapshot=[])

    state, _ = apply_and_record_state(engine_over(directory, _adapter(RouterClient(server), owner=False)))

    assert state == "applied"
    asked = [index for index, query in enumerate(server.queries) if "RELATIONSHIP_INPUT" in query]
    first_write = next(index for index, query in enumerate(server.queries) if "TestRouterCreate" in query)
    assert len(asked) == 1
    assert asked[0] < first_write


def test_an_apply_that_cannot_read_the_relationship_form_writes_nothing(tmp_path: Path) -> None:
    server = InfrahubGraphQLServer("1.13", account_id=IMPORT_ACCOUNT_ID)
    client = RouterClient(server)
    directory = apply_run_dir(tmp_path)
    record = operation_record(kind=ROUTER_KIND, identity={"name": "router-a"}, payload={"name": "router-a"})
    write_artifact(directory, [record], run_id=APPLY_RUN_ID, source_snapshot=[])
    answer = client.execute_graphql

    def without_introspection(query: str, **kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
        return {"relationship_input": None} if "__type" in query else answer(query=query, **kwargs)

    with (
        patch.object(client, "execute_graphql", without_introspection),
        pytest.raises(RelationshipInputUnreadableError),
    ):
        engine_over(directory, _adapter(client, owner=False)).apply_plan(
            ownership=granted_ownership(), config_version=CONFIG_VERSION
        )

    assert server.written == []
