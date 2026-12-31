"""Request counts for reading and updating Infrahub groups and other nodes with many peers.

A fake GraphQL server answers the queries a real `InfrahubClientSync` renders, with only
the fields each query selects, and records every request. The tests check that a group's
members are read as references and that the members missing from the SDK store are read
in pages of ids, not one by one, and that an update reads only the fields it changes.
"""

from __future__ import annotations

import logging
import re
from itertools import starmap
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, ClassVar, cast

import pytest
from diffsync import Adapter
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.exceptions import GraphQLError, NodeNotFoundError
from infrahub_sdk.node import InfrahubNodeSync
from infrahub_sdk.schema import BranchSchema, GenericSchemaAPI, MainSchemaTypesAPI, NodeSchemaAPI

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters import infrahub as infrahub_adapter
from infrahub_sync.adapters.infrahub import InfrahubAdapter, InfrahubModel, InfrahubWriteError
from infrahub_sync.cache.cursors import CursorState, CursorTier

if TYPE_CHECKING:
    from infrahub_sdk.node import RelatedNodeSync

SITE = NodeSchemaAPI.model_validate(
    {"name": "Site", "namespace": "Infra", "attributes": [{"name": "name", "kind": "Text"}]}
)
DEVICE = NodeSchemaAPI.model_validate(
    {
        "name": "Device",
        "namespace": "Infra",
        "inherit_from": ["InfraGenericThing"],
        "attributes": [
            {"name": "name", "kind": "Text"},
            {"name": "serial", "kind": "Text", "optional": True},
            # Required, but not mapped by the sync.
            {"name": "role", "kind": "Text", "optional": False},
        ],
        "relationships": [{"name": "site", "peer": "InfraSite", "cardinality": "one", "optional": True}],
    }
)
CABLE = NodeSchemaAPI.model_validate(
    {
        "name": "Cable",
        "namespace": "Infra",
        "inherit_from": ["InfraGenericThing"],
        "attributes": [{"name": "name", "kind": "Text"}],
    }
)
GENERIC_THING = GenericSchemaAPI.model_validate(
    {
        "name": "GenericThing",
        "namespace": "Infra",
        "attributes": [{"name": "name", "kind": "Text"}],
        "used_by": ["InfraDevice", "InfraCable"],
    }
)
DEVICE_GROUP = NodeSchemaAPI.model_validate(
    {
        "name": "DeviceGroup",
        "namespace": "Infra",
        "attributes": [
            {"name": "name", "kind": "Text"},
            {"name": "description", "kind": "Text", "optional": True},
        ],
        "relationships": [{"name": "members", "peer": "InfraDevice", "cardinality": "many", "optional": True}],
    }
)
GENERIC_GROUP = NodeSchemaAPI.model_validate(
    {
        "name": "GenericGroup",
        "namespace": "Infra",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [{"name": "members", "peer": "InfraGenericThing", "cardinality": "many", "optional": True}],
    }
)
SCHEMAS: dict[str, MainSchemaTypesAPI] = {
    "InfraSite": SITE,
    "InfraDevice": DEVICE,
    "InfraCable": CABLE,
    "InfraGenericThing": GENERIC_THING,
    "InfraDeviceGroup": DEVICE_GROUP,
    "InfraGenericGroup": GENERIC_GROUP,
}


class InfraSite(InfrahubModel):
    """DiffSync model of a site, keyed on its name."""

    _modelname = "InfraSite"
    _identifiers = ("name",)
    _attributes = ()

    name: str


class InfraDevice(InfrahubModel):
    """DiffSync model of a device, keyed on its name, with a serial number and a site."""

    _modelname = "InfraDevice"
    _identifiers = ("name",)
    _attributes = ("serial", "site")

    name: str
    serial: str | None = None
    site: str | None = None


class InfraDeviceBySite(InfraDevice):
    """DiffSync model of a device keyed on its name and its site: an identifier is a relationship."""

    _identifiers = ("name", "site")
    _attributes: ClassVar[tuple[str, ...]] = ("serial",)


class InfraDeviceGroup(InfrahubModel):
    """DiffSync model of a group of devices."""

    _modelname = "InfraDeviceGroup"
    _identifiers = ("name",)
    _attributes = ("description", "members")

    name: str
    description: str | None = None
    members: list[str] = []  # noqa: RUF012  # a pydantic field, copied per instance


class InfraGenericGroup(InfrahubModel):
    """DiffSync model of a group whose members relationship points to a generic."""

    _modelname = "InfraGenericGroup"
    _identifiers = ("name",)
    _attributes = ("members",)

    name: str
    members: list[str] = []  # noqa: RUF012  # a pydantic field, copied per instance


def _reference(node_id: str, kind: str) -> dict[str, Any]:
    return {"node": {"id": node_id, "hfid": None, "display_label": None, "__typename": kind}}


class FakeInfrahub:
    """Answer the GraphQL queries and mutations of the SDK from an in-memory dataset, and record them.

    A query returns, for each node, only the attributes and relationships it selects.
    Relationships are returned as references.
    """

    def __init__(self, nodes: dict[str, list[dict[str, Any]]]) -> None:
        self.nodes = nodes
        self.queries: list[str] = []
        self.mutations: list[str] = []
        # The mutations, such as `RelationshipRemove`, that fail with a GraphQL error.
        self.refuse: set[str] = set()

    def __call__(self, query: str, variables: dict[str, Any] | None = None, **_: Any) -> dict[str, Any]:  # noqa: ANN401
        text = " ".join(query.split())
        if text.startswith("mutation"):
            self.mutations.append(text)
            aliases = re.findall(r"\b(m\d+): (\w+)\( data: \{.*? id: \"([^\"]+)\" \}", text)
            if aliases:
                # A group of aliased Upserts of existing nodes: each returns the id it was sent.
                return {alias: {"ok": True, "object": {"id": node_id}} for alias, _, node_id in aliases}
            operation = re.search(r"mutation \{ (\w+)\(", text)
            assert operation is not None
            if operation.group(1) in self.refuse:
                raise GraphQLError(errors=[{"message": f"{operation.group(1)} refused"}], query=query)
            return {operation.group(1): {"ok": True, "object": {"id": "saved"}}}
        self.queries.append(text)
        match = re.search(r"\{ (\w+)(?:\((.*?)\))? \{ count edges", text)
        assert match is not None, text
        kind, arguments = match.group(1), match.group(2) or ""
        records = self.nodes.get(kind, [])
        ids = re.search(r"ids: \[(.*?)\]", arguments)
        if ids:
            wanted = re.findall(r'"([^"]+)"', ids.group(1))
            records = [record for record in records if record["id"] in wanted]
        variables = variables or {}
        offset, limit = variables.get("offset", 0), variables.get("limit", len(records))
        page = records[offset : offset + limit]
        return {kind: {"count": len(records), "edges": [{"node": self._select(record, text)} for record in page]}}

    @staticmethod
    def _select(record: dict[str, Any], text: str) -> dict[str, Any]:
        node: dict[str, Any] = {"id": record["id"], "__typename": record["kind"], "display_label": record["id"]}
        for name, value in record.get("attributes", {}).items():
            if re.search(rf"\b{name} {{ value", text):
                node[name] = {"value": value}
        for name, peer in record.get("one", {}).items():
            if re.search(rf"\b{name} {{ node", text):
                node[name] = _reference(*peer) if peer else {"node": None}
        for name, peers in record.get("many", {}).items():
            if re.search(rf"\b{name} {{ edges", text):
                node[name] = {"edges": list(starmap(_reference, peers))}
        return node


def _site(index: int) -> dict[str, Any]:
    return {"id": f"site-{index}", "kind": "InfraSite", "attributes": {"name": f"site{index}"}}


def _device(index: int) -> dict[str, Any]:
    return {
        "id": f"device-{index}",
        "kind": "InfraDevice",
        "attributes": {"name": f"leaf{index}", "serial": f"SN{index}", "role": "leaf"},
        "one": {"site": (f"site-{index % 2}", "InfraSite")},
    }


DEVICE_COUNT = 5


def _dataset() -> dict[str, list[dict[str, Any]]]:
    devices = [_device(index) for index in range(DEVICE_COUNT)]
    members = [(device["id"], "InfraDevice") for device in devices]
    return {
        "InfraSite": [_site(0), _site(1)],
        "InfraDevice": devices,
        "InfraCable": [{"id": "cable-1", "kind": "InfraCable", "attributes": {"name": "c1"}}],
        "InfraDeviceGroup": [
            {
                "id": "group-1",
                "kind": "InfraDeviceGroup",
                "attributes": {"name": "g1", "description": None},
                "many": {"members": members},
            }
        ],
        "InfraGenericGroup": [
            {
                "id": "group-2",
                "kind": "InfraGenericGroup",
                "attributes": {"name": "g2"},
                "many": {"members": [*members, ("cable-1", "InfraCable")]},
            }
        ],
    }


def _mapping(name: str, fields: list[str], references: dict[str, str] | None = None) -> SchemaMappingModel:
    references = references or {}
    return SchemaMappingModel(
        name=name,
        mapping=name.lower(),
        identifiers=["name"],
        fields=[SchemaMappingField(name=field, mapping=field, reference=references.get(field)) for field in fields],
    )


def _adapter(
    server: FakeInfrahub,
    device_model: type[InfraDevice] = InfraDevice,
    page_size: int = 2,
    *,
    single_reads: bool = False,
) -> InfrahubAdapter:
    """Build a destination adapter on a real SDK client whose GraphQL requests go to `server`.

    Unless `single_reads` is set, a read of a single node with `client.get` fails the test.
    """
    client = InfrahubClientSync(
        config=Config(address="http://infrahub.invalid", default_branch="main", pagination_size=page_size)
    )
    client.schema.set_cache(BranchSchema(hash="test", nodes=SCHEMAS), branch="main")
    client.execute_graphql = server  # ty: ignore[invalid-assignment]
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    Adapter.__init__(adapter)  # noqa: PLC2801  # pylint: disable=non-parent-init-called
    adapter.target = "destination"
    adapter.config = SyncConfig(
        name="t",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="infrahub"),
        schema_mapping=[
            _mapping("InfraSite", ["name"]),
            _mapping("InfraDevice", ["name", "serial", "site"], {"site": "InfraSite"}),
            _mapping("InfraDeviceGroup", ["name", "description", "members"], {"members": "InfraDevice"}),
            _mapping("InfraGenericGroup", ["name", "members"], {"members": "InfraDevice"}),
        ],
    )
    adapter.client = client
    adapter.schema = dict(SCHEMAS)
    adapter.source_node = None
    adapter.owner_node = None
    adapter.continue_on_error = False
    adapter.InfraSite = InfraSite  # ty: ignore[missing-attribute]
    adapter.InfraDevice = device_model  # ty: ignore[missing-attribute]
    adapter.InfraDeviceGroup = InfraDeviceGroup  # ty: ignore[missing-attribute]
    adapter.InfraGenericGroup = InfraGenericGroup  # ty: ignore[missing-attribute]

    def _no_single_read(**kwargs: Any) -> None:  # noqa: ANN401
        msg = f"unexpected read of a single node: {kwargs}"
        raise AssertionError(msg)

    if not single_reads:
        client.get = _no_single_read  # ty: ignore[invalid-assignment]
    return adapter


EXPECTED_MEMBERS = sorted(f"leaf{index}" for index in range(DEVICE_COUNT))


def _id_reads(server: FakeInfrahub, kind: str) -> list[str]:
    return [query for query in server.queries if f"{kind}(ids:" in query]


def test_group_read_before_its_members_reads_them_in_pages_of_ids() -> None:
    server = FakeInfrahub(_dataset())
    adapter = _adapter(server)

    adapter.model_loader("InfraSite", InfraSite)
    adapter.model_loader("InfraDeviceGroup", InfraDeviceGroup)

    assert adapter.get("InfraDeviceGroup", "g1").get_attrs()["members"] == EXPECTED_MEMBERS
    device_reads = _id_reads(server, "InfraDevice")
    # Five members in pages of two: three requests, each limited to its page.
    assert len(device_reads) == 3
    assert all("name { value }" in query and "serial" not in query for query in device_reads)
    # The group read selects members as references, without their attributes.
    group_query = next(query for query in server.queries if "InfraDeviceGroup" in query)
    assert "members { edges { node { id hfid display_label __typename } } }" in group_query
    # After the sites: one read of the group and three pages of members.
    assert len([query for query in server.queries if "InfraSite" not in query]) == 1 + 3


def test_group_read_after_its_members_sends_no_other_request() -> None:
    server = FakeInfrahub(_dataset())
    adapter = _adapter(server)

    adapter.model_loader("InfraSite", InfraSite)
    adapter.model_loader("InfraDevice", InfraDevice)
    before = len(server.queries)
    adapter.model_loader("InfraDeviceGroup", InfraDeviceGroup)

    assert adapter.get("InfraDeviceGroup", "g1").get_attrs()["members"] == EXPECTED_MEMBERS
    assert len(server.queries) == before + 1


def test_generic_members_are_read_by_their_kind_and_unmapped_members_are_skipped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = FakeInfrahub(_dataset())
    adapter = _adapter(server)

    adapter.model_loader("InfraGenericGroup", InfraGenericGroup)

    assert adapter.get("InfraGenericGroup", "g2").get_attrs()["members"] == EXPECTED_MEMBERS
    assert len(_id_reads(server, "InfraDevice")) == 3
    # InfraCable has no DiffSync model: its member is skipped, not read.
    assert not _id_reads(server, "InfraCable")
    assert "Unable to map 'cable-1' with kind 'InfraCable' - Ignored" in caplog.text
    # A destination that clears fields can tell this group from one that lost a member.
    assert list((adapter.incomplete_relationships or {}).values()) == [{"members"}]


def test_peers_of_an_identifier_relationship_are_read_in_pages_too() -> None:
    server = FakeInfrahub(_dataset())
    adapter = _adapter(server, device_model=InfraDeviceBySite)

    adapter.model_loader("InfraDeviceGroup", InfraDeviceGroup)

    members = adapter.get("InfraDeviceGroup", "g1").get_attrs()["members"]
    assert members == sorted(f"leaf{index}__site{index % 2}" for index in range(DEVICE_COUNT))
    device_reads = _id_reads(server, "InfraDevice")
    assert all("site { node { id hfid display_label __typename } }" in query for query in device_reads)
    # Two distinct sites: one page.
    assert len(_id_reads(server, "InfraSite")) == 1


def test_peers_of_an_identifier_relationship_of_a_stored_peer_are_read_in_pages_too() -> None:
    """A member already in the store is not read again, but the peers of its identifier relationship are."""
    server = FakeInfrahub(_dataset())
    adapter = _adapter(server, device_model=InfraDeviceBySite)
    # The devices are in the store with their attributes, and each site only as a reference.
    adapter.client.filters(kind="InfraDevice", populate_store=True, only=["name", "serial", "site"])
    before = len(server.queries)

    adapter.model_loader("InfraDeviceGroup", InfraDeviceGroup)

    members = adapter.get("InfraDeviceGroup", "g1").get_attrs()["members"]
    assert members == sorted(f"leaf{index}__site{index % 2}" for index in range(DEVICE_COUNT))
    assert not _id_reads(server, "InfraDevice")
    # Two distinct sites: one page.
    assert len(_id_reads(server, "InfraSite")) == 1
    # One read of the group and one page of sites.
    assert len(server.queries) == before + 2


def test_an_identifier_relationship_a_stored_peer_was_read_without_is_left_to_the_conversion() -> None:
    server = FakeInfrahub(_dataset())
    adapter = _adapter(server, device_model=InfraDeviceBySite, single_reads=True)
    # The devices are in the store without their site relationship.
    adapter.client.filters(kind="InfraDevice", populate_store=True, only=["name", "serial"])

    adapter.model_loader("InfraDeviceGroup", InfraDeviceGroup)

    members = adapter.get("InfraDeviceGroup", "g1").get_attrs()["members"]
    assert members == sorted(f"leaf{index}__site{index % 2}" for index in range(DEVICE_COUNT))


def test_the_error_fields_of_a_peer_read_with_its_identifiers_only_skip_the_fields_not_read() -> None:
    """A peer read by ids holds its identifiers only: building the error message does not read its other fields."""
    server = FakeInfrahub(_dataset())
    adapter = _adapter(server)
    (device,) = adapter.client.filters(
        kind="InfraDevice", ids=["device-0"], limit=1, populate_store=False, only=["name"]
    )

    assert adapter._peer_fields_for_error(device) == ["name", "serial"]


def test_update_of_a_cardinality_one_peer_uses_the_record_when_the_store_matches_another_node_by_hfid() -> None:
    """The DiffSync unique id of the peer is the HFID of another node that the SDK store holds."""
    device = NodeSchemaAPI.model_validate(
        {
            "name": "Device",
            "namespace": "Infra",
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text"}, {"name": "serial", "kind": "Text"}],
        }
    )
    interface = NodeSchemaAPI.model_validate(
        {
            "name": "Interface",
            "namespace": "Infra",
            "attributes": [{"name": "name", "kind": "Text"}],
            "relationships": [{"name": "device", "peer": "InfraDevice", "cardinality": "one", "optional": True}],
        }
    )
    schemas: dict[str, MainSchemaTypesAPI] = {"InfraDevice": device, "InfraInterface": interface}
    client = InfrahubClientSync(config=Config(address="http://infrahub.invalid", default_branch="main"))
    client.schema.set_cache(BranchSchema(hash="test", nodes=schemas), branch="main")
    # Device B is named "SN-1"; the DiffSync devices are keyed on their serial, and "SN-1" is device A.
    client.store.set(
        node=InfrahubNodeSync(
            client=client, schema=device, data={"id": "dev-B", "name": {"value": "SN-1"}, "serial": {"value": "SN-9"}}
        )
    )
    node = InfrahubNodeSync(client=client, schema=interface, data={"id": "if-1", "name": {"value": "eth0"}})

    infrahub_adapter.update_node(
        node, {"device": "SN-1"}, client, interface, schemas, peer_id_lookup=lambda key, *_: {"SN-1": "dev-A"}.get(key)
    )

    assert cast("RelatedNodeSync", node.device).id == "dev-A"


def _loaded_group(server: FakeInfrahub) -> tuple[InfrahubAdapter, InfraDeviceGroup]:
    """Load the sites, the devices and the group. A later read of a single node fails the test."""
    adapter = _adapter(server)
    adapter.model_loader("InfraSite", InfraSite)
    adapter.model_loader("InfraDevice", InfraDevice)
    adapter.model_loader("InfraDeviceGroup", InfraDeviceGroup)
    group = adapter.get("InfraDeviceGroup", "g1")
    assert isinstance(group, InfraDeviceGroup)
    server.queries.clear()
    return adapter, group


REMOVE_DEVICE_0 = (
    'mutation { RelationshipRemove( data: { id: "group-1", name: "members", nodes: [{ id: "device-0" }] } ) { ok } }'
)


def _add(*device_ids: str, properties: str = "") -> str:
    nodes = " ".join(f'{{ id: "{device_id}"{properties} }},' for device_id in device_ids)
    return f'mutation {{ RelationshipAdd( data: {{ id: "group-1" name: "members" nodes: [ {nodes} ] }} ){{ ok }} }}'


def test_update_of_group_members_reads_nothing_and_sends_only_the_changed_members() -> None:
    dataset = _dataset()
    dataset["InfraDevice"].append(_device(DEVICE_COUNT))
    server = FakeInfrahub(dataset)
    _, group = _loaded_group(server)

    group.update(attrs={"members": [*EXPECTED_MEMBERS[1:], f"leaf{DEVICE_COUNT}"]})

    # The current members come from the load: neither the group nor a member is read.
    assert server.queries == []
    # Only the members change: no node mutation, one addition, then one removal.
    assert server.mutations == [_add(f"device-{DEVICE_COUNT}"), REMOVE_DEVICE_0]


def test_update_that_only_removes_members_sends_only_a_removal() -> None:
    server = FakeInfrahub(_dataset())
    _, group = _loaded_group(server)

    group.update(attrs={"members": EXPECTED_MEMBERS[1:]})

    assert server.mutations == [REMOVE_DEVICE_0]


def test_update_that_only_adds_members_sends_only_an_addition() -> None:
    dataset = _dataset()
    dataset["InfraDevice"].append(_device(DEVICE_COUNT))
    server = FakeInfrahub(dataset)
    _, group = _loaded_group(server)

    group.update(attrs={"members": [*EXPECTED_MEMBERS, f"leaf{DEVICE_COUNT}"]})

    assert server.mutations == [_add(f"device-{DEVICE_COUNT}")]


def test_update_with_an_unresolved_member_adds_the_resolved_members_and_removes_none(
    caplog: pytest.LogCaptureFixture,
) -> None:
    dataset = _dataset()
    dataset["InfraDevice"].append(_device(DEVICE_COUNT))
    server = FakeInfrahub(dataset)
    _, group = _loaded_group(server)

    group.update(attrs={"members": [*EXPECTED_MEMBERS[1:], f"leaf{DEVICE_COUNT}", "unknown"]})

    assert server.mutations == [_add(f"device-{DEVICE_COUNT}")]
    assert "Unable to find InfraDevice [unknown] in the Store - Ignored" in caplog.text


def test_update_of_an_attribute_and_the_members_sends_the_members_out_of_the_node_mutation() -> None:
    dataset = _dataset()
    dataset["InfraDevice"].append(_device(DEVICE_COUNT))
    server = FakeInfrahub(dataset)
    _, group = _loaded_group(server)

    group.update(attrs={"description": "new", "members": [*EXPECTED_MEMBERS[1:], f"leaf{DEVICE_COUNT}"]})

    assert server.mutations == [
        _add(f"device-{DEVICE_COUNT}"),
        REMOVE_DEVICE_0,
        'mutation { InfraDeviceGroupUpsert( data: { description: { value: "new" } id: "group-1" } )'
        "{ ok object { id } } }",
    ]


def test_update_of_the_members_keeps_the_source_and_owner_of_the_added_members() -> None:
    dataset = _dataset()
    dataset["InfraDevice"].append(_device(DEVICE_COUNT))
    server = FakeInfrahub(dataset)
    adapter, group = _loaded_group(server)
    adapter.source_node = SimpleNamespace(id="source-1")  # ty: ignore[invalid-assignment]
    adapter.owner_node = SimpleNamespace(id="owner-1")  # ty: ignore[invalid-assignment]

    group.update(attrs={"members": [*EXPECTED_MEMBERS, f"leaf{DEVICE_COUNT}"]})

    properties = ' _relation__source: "source-1" _relation__owner: "owner-1"'
    assert server.mutations == [_add(f"device-{DEVICE_COUNT}", properties=properties)]


def test_update_with_unchanged_members_sends_no_mutation() -> None:
    server = FakeInfrahub(_dataset())
    _, group = _loaded_group(server)

    group.update(attrs={"members": EXPECTED_MEMBERS})

    assert server.mutations == []


def test_update_of_an_attribute_reads_nothing_and_sends_only_that_attribute() -> None:
    server = FakeInfrahub(_dataset())
    adapter, _ = _loaded_group(server)
    device = adapter.get("InfraDevice", "leaf1")

    device.update(attrs={"serial": "NEW"})

    assert server.queries == []
    assert server.mutations == [
        'mutation { InfraDeviceUpsert( data: { serial: { value: "NEW" } id: "device-1" } ){ ok object { id } } }'
    ]


def test_update_of_a_generic_group_keeps_the_members_outside_the_mapping() -> None:
    """`cable-1`, a member of a kind without a DiffSync model, is not in the loaded list: it stays."""
    server = FakeInfrahub(_dataset())
    adapter = _adapter(server)
    adapter.model_loader("InfraSite", InfraSite)
    adapter.model_loader("InfraDevice", InfraDevice)
    adapter.model_loader("InfraGenericGroup", InfraGenericGroup)
    group = adapter.get("InfraGenericGroup", "g2")
    server.queries.clear()

    group.update(attrs={"members": EXPECTED_MEMBERS[1:]})

    assert server.queries == []
    assert server.mutations == [REMOVE_DEVICE_0.replace("group-1", "group-2")]


def test_an_update_that_reads_a_generic_group_keeps_the_members_outside_the_mapping(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The read returns `cable-1` among the current members; it is not removed either."""
    server = FakeInfrahub(_dataset())
    adapter = _adapter(server, single_reads=True)
    adapter.model_loader("InfraSite", InfraSite)
    adapter.model_loader("InfraDevice", InfraDevice)
    adapter.model_loader("InfraGenericGroup", InfraGenericGroup)
    group = adapter.get("InfraGenericGroup", "g2")
    server.queries.clear()
    # The id of `leaf0`, the member to remove, is not known: the update reads the group.
    lookup = infrahub_adapter._lookup_peer_id

    def _lookup(key: str, *args: Any, **kwargs: Any) -> str | None:  # noqa: ANN401
        return None if key == "leaf0" else lookup(key, *args, **kwargs)

    monkeypatch.setattr(infrahub_adapter, "_lookup_peer_id", _lookup)

    with caplog.at_level(logging.INFO, logger=infrahub_adapter.__name__):
        group.update(attrs={"members": EXPECTED_MEMBERS[1:]})

    assert "Reading InfraGenericGroup [g2] before its update" in caplog.text
    assert len(server.queries) == 1
    assert server.mutations == [REMOVE_DEVICE_0.replace("group-1", "group-2")]


def _without_device_0(server: FakeInfrahub) -> tuple[InfrahubAdapter, InfrahubModel]:
    """Return a warm adapter whose records no longer hold `leaf0`, and its group `g1`."""
    adapter = _warm_adapter(server)
    adapter.remove(adapter.get("InfraDevice", "leaf0"))
    return adapter, cast("InfrahubModel", adapter.get("InfraDeviceGroup", "g1"))


def test_update_reads_the_node_when_a_member_to_remove_has_no_known_id(caplog: pytest.LogCaptureFixture) -> None:
    server = FakeInfrahub(_dataset())
    _, group = _without_device_0(server)

    with caplog.at_level(logging.INFO, logger=infrahub_adapter.__name__):
        group.update(attrs={"members": EXPECTED_MEMBERS[1:]})

    # The group is read with its members, and the member that left is removed by its id.
    assert len(server.queries) == 1
    assert 'InfraDeviceGroup(ids: ["group-1"]' in server.queries[0]
    assert "members { edges { node { id hfid display_label __typename } } }" in server.queries[0]
    assert server.mutations == [REMOVE_DEVICE_0]
    assert "Reading InfraDeviceGroup [g1] before its update: the Infrahub id of its peer [leaf0]" in caplog.text


@pytest.mark.parametrize(
    ("supports_only", "expected_call"),
    [
        (True, {"id": None, "kind": "InfraDevice", "populate_store": False, "only": ["serial"]}),
        (False, {"id": None, "kind": "InfraDevice"}),
    ],
    ids=["only-the-changed-fields", "whole-node-without-only"],
)
def test_update_without_an_infrahub_id_reads_the_node(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    *,
    supports_only: bool,
    expected_call: dict[str, Any],
) -> None:
    monkeypatch.setattr(infrahub_adapter, "_SDK_SUPPORTS_ONLY", supports_only)
    server = FakeInfrahub(_dataset())
    adapter = _warm_adapter(server)
    device = cast("InfraDevice", adapter.get("InfraDevice", "leaf1"))
    device.local_id = None
    calls: list[dict[str, Any]] = []

    def _get(**kwargs: Any) -> Any:  # noqa: ANN401
        calls.append(kwargs)
        raise NodeNotFoundError(identifier=str(kwargs.get("id")))

    adapter.client.get = _get  # ty: ignore[invalid-assignment]

    with caplog.at_level(logging.INFO, logger=infrahub_adapter.__name__), pytest.raises(NodeNotFoundError):
        device.update(attrs={"serial": "NEW"})

    assert calls == [expected_call]
    assert "Reading InfraDevice [leaf1] before its update: it has no Infrahub id" in caplog.text


def test_incremental_read_reads_members_as_references_and_missing_members_in_pages() -> None:
    server = FakeInfrahub(_dataset())
    adapter = _adapter(server)

    rows = list(
        adapter.list_changed_since(
            "InfraDeviceGroup", CursorState(tier=CursorTier.TIMESTAMP, value="2026-01-01T00:00:00Z")
        )
    )

    assert [row["members"] for row in rows] == [EXPECTED_MEMBERS]
    group_query = server.queries[0]
    assert 'node_metadata__updated_at__after: "2026-01-01T00:00:00Z"' in group_query
    assert "members { edges { node { id hfid display_label __typename } } }" in group_query
    assert len(_id_reads(server, "InfraDevice")) == 3


def _warm_adapter(server: FakeInfrahub) -> InfrahubAdapter:
    """Build an adapter as a warm incremental run leaves it: records restored, the SDK store empty."""
    adapter = _adapter(server, single_reads=True)
    for index in range(2):
        adapter.add(InfraSite.model_validate({"name": f"site{index}", "local_id": f"site-{index}"}))
    for record in server.nodes["InfraDevice"]:
        attributes = record["attributes"]
        site_id = record["one"]["site"][0]
        adapter.add(
            InfraDevice.model_validate(
                {
                    "name": attributes["name"],
                    "serial": attributes["serial"],
                    "site": f"site{site_id.removeprefix('site-')}",
                    "local_id": record["id"],
                }
            )
        )
    adapter.add(InfraDeviceGroup.model_validate({"name": "g1", "members": EXPECTED_MEMBERS, "local_id": "group-1"}))
    return adapter


def test_a_warm_update_resolves_the_members_from_the_records() -> None:
    dataset = _dataset()
    dataset["InfraDevice"].append(_device(DEVICE_COUNT))
    server = FakeInfrahub(dataset)
    adapter = _warm_adapter(server)
    group = adapter.get("InfraDeviceGroup", "g1")

    group.update(attrs={"members": [*EXPECTED_MEMBERS[1:], f"leaf{DEVICE_COUNT}"]})

    # Nothing is read: the current members and their ids come from the restored records.
    assert server.queries == []
    # The removal is not blocked by a member that the SDK store does not hold.
    assert server.mutations == [_add(f"device-{DEVICE_COUNT}"), REMOVE_DEVICE_0]


def test_a_warm_update_of_a_cardinality_one_peer_sends_the_peer_id_from_the_records() -> None:
    server = FakeInfrahub(_dataset())
    adapter = _warm_adapter(server)
    device = adapter.get("InfraDevice", "leaf0")

    device.update(attrs={"site": "site1"})

    assert server.queries == []
    assert '"site-1"' in server.mutations[0]


def test_a_warm_create_resolves_its_peer_from_the_records_and_records_its_id() -> None:
    server = FakeInfrahub(_dataset())
    adapter = _warm_adapter(server)

    created = InfraDevice.create(adapter=adapter, ids={"name": "leaf9"}, attrs={"serial": "SN9", "site": "site1"})

    assert created is not None
    assert created.local_id == "saved"
    assert '"site-1"' in server.mutations[0]
    assert not server.queries


def _queued_group(server: FakeInfrahub) -> tuple[InfrahubAdapter, InfraDeviceGroup]:
    """Load the group on an adapter that sends its writes in groups of aliased Upserts."""
    adapter, group = _loaded_group(server)
    adapter.write_batch_size = 20
    adapter.write_concurrency = 2
    return adapter, group


def test_a_queued_update_of_only_the_members_sends_the_changed_members_and_no_upsert() -> None:
    dataset = _dataset()
    dataset["InfraDevice"].append(_device(DEVICE_COUNT))
    server = FakeInfrahub(dataset)
    adapter, group = _queued_group(server)

    group.update(attrs={"members": [*EXPECTED_MEMBERS[1:], f"leaf{DEVICE_COUNT}"]})
    assert not server.mutations
    adapter.flush_writes()

    assert server.mutations == [_add(f"device-{DEVICE_COUNT}"), REMOVE_DEVICE_0]


def test_a_queued_update_of_an_attribute_and_the_members_sends_the_members_out_of_the_group() -> None:
    dataset = _dataset()
    dataset["InfraDevice"].append(_device(DEVICE_COUNT))
    server = FakeInfrahub(dataset)
    adapter, group = _queued_group(server)

    group.update(attrs={"description": "new", "members": [*EXPECTED_MEMBERS[1:], f"leaf{DEVICE_COUNT}"]})
    adapter.flush_writes()

    assert server.mutations[:2] == [_add(f"device-{DEVICE_COUNT}"), REMOVE_DEVICE_0]
    (upserts,) = server.mutations[2:]
    assert upserts.startswith("mutation { m0: InfraDeviceGroupUpsert(")
    assert 'description: { value: "new" }' in upserts
    assert "members" not in upserts


def test_a_queued_update_whose_member_change_fails_is_a_failure_of_unknown_outcome() -> None:
    dataset = _dataset()
    dataset["InfraDevice"].append(_device(DEVICE_COUNT))
    server = FakeInfrahub(dataset)
    server.refuse = {"RelationshipRemove"}
    adapter, group = _queued_group(server)

    group.update(attrs={"description": "new", "members": [*EXPECTED_MEMBERS[1:], f"leaf{DEVICE_COUNT}"]})
    with pytest.raises(InfrahubWriteError) as info:
        adapter.flush_writes()

    # The addition was applied before the removal failed, and the Upsert is not sent.
    assert server.mutations == [_add(f"device-{DEVICE_COUNT}"), REMOVE_DEVICE_0]
    assert [(f.kind, f.unique_id, f.action, f.applied) for f in info.value.failures] == [
        ("InfraDeviceGroup", "g1", "update", None)
    ]
