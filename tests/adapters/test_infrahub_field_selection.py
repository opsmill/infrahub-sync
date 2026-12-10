"""Tests for the exact field selection (`only`) of Infrahub reads.

The SDK raises `FieldNotLoadedError` when code reads a field that a query with `only`
did not fetch. These tests check which reads use `only`, that the selected list holds
every field the adapter converts, and that a peer read with `only` is converted without
a second request even when its schema has a required attribute the sync does not map.
"""

from __future__ import annotations

from typing import Any, ClassVar
from unittest.mock import MagicMock

import pytest
from diffsync import Adapter
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.node import InfrahubNodeSync

# The SDK sets this marker on nodes a query with `only` returns; no public API builds one offline.
from infrahub_sdk.node._only import OnlyMarker  # noqa: PLC2701
from infrahub_sdk.schema import (
    BranchSchema,
    GenericSchemaAPI,
    MainSchemaTypesAPI,
    NodeSchemaAPI,
    RelationshipSchemaAPI,
)

from infrahub_sync import (
    SchemaMappingField,
    SchemaMappingFilter,
    SchemaMappingModel,
    SchemaMappingTransform,
    SyncAdapter,
    SyncConfig,
)
from infrahub_sync.adapters import infrahub as infrahub_adapter
from infrahub_sync.adapters.infrahub import (
    InfrahubAdapter,
    InfrahubModel,
    _field_selection,  # noqa: PLC2701
    _peers_in_store,  # noqa: PLC2701
)
from infrahub_sync.cache.cursors import CursorState, CursorTier

SITE_SCHEMA = NodeSchemaAPI.model_validate(
    {
        "name": "Site",
        "namespace": "Infra",
        "attributes": [
            {"name": "name", "kind": "Text"},
            # Required, but not mapped by the sync: a read with `only` does not fetch it.
            {"name": "description", "kind": "Text", "optional": False},
        ],
    }
)
DEVICE_SCHEMA = NodeSchemaAPI.model_validate(
    {
        "name": "Device",
        "namespace": "Infra",
        "attributes": [
            {"name": "name", "kind": "Text"},
            {"name": "serial", "kind": "Text", "optional": True},
            {"name": "role", "kind": "Text", "optional": False},
        ],
        "relationships": [{"name": "site", "peer": "InfraSite", "cardinality": "one", "optional": True}],
    }
)
GENERIC_SCHEMA = GenericSchemaAPI.model_validate(
    {
        "name": "GenericDevice",
        "namespace": "Infra",
        "attributes": [{"name": "name", "kind": "Text"}],
        "used_by": ["InfraDevice"],
    }
)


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


def _config(target: str) -> SyncConfig:
    """Map sites and devices, with Infrahub on the `target` side and NetBox on the other."""
    infrahub, netbox = SyncAdapter(name="infrahub"), SyncAdapter(name="netbox")
    return SyncConfig(
        name="t",
        source=infrahub if target == "source" else netbox,
        destination=netbox if target == "source" else infrahub,
        schema_mapping=[
            SchemaMappingModel(
                name="InfraSite",
                mapping="dcim.sites",
                identifiers=["name"],
                fields=[SchemaMappingField(name="name", mapping="name")],
            ),
            SchemaMappingModel(
                name="InfraDevice",
                mapping="dcim.devices",
                identifiers=["name"],
                fields=[
                    SchemaMappingField(name="name", mapping="name"),
                    SchemaMappingField(name="serial", mapping="serial"),
                    SchemaMappingField(name="site", mapping="site", reference="InfraSite"),
                ],
            ),
        ],
    )


def _adapter(target: str, client: Any) -> InfrahubAdapter:  # noqa: ANN401
    """Build an adapter without the constructor's requests to Infrahub."""
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    adapter.target = target
    adapter.config = _config(target)
    adapter.client = client
    adapter.schema = {"InfraSite": SITE_SCHEMA, "InfraDevice": DEVICE_SCHEMA, "InfraGenericDevice": GENERIC_SCHEMA}
    adapter.source_node = None
    adapter.owner_node = None
    adapter.continue_on_error = False
    adapter.InfraSite = InfraSite
    adapter.InfraDevice = InfraDevice
    return adapter


def test_field_selection_uses_only_for_a_node_schema_holding_every_field() -> None:
    assert _field_selection(DEVICE_SCHEMA, ["name", "serial", "site"]) == {"only": ["name", "serial", "site"]}


@pytest.mark.parametrize(
    ("schema", "fields"),
    [
        pytest.param(GENERIC_SCHEMA, ["name"], id="generic"),
        pytest.param(DEVICE_SCHEMA, ["name", "missing"], id="field-missing-from-schema"),
        pytest.param(None, ["name"], id="no-schema"),
        pytest.param(DEVICE_SCHEMA, [], id="no-field"),
    ],
)
def test_field_selection_falls_back_to_include(schema: Any, fields: list[str]) -> None:  # noqa: ANN401
    assert _field_selection(schema, fields) == {"include": fields}


def test_field_selection_falls_back_to_include_when_the_sdk_lacks_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(infrahub_adapter, "_SDK_SUPPORTS_ONLY", False)
    assert _field_selection(DEVICE_SCHEMA, ["name"]) == {"include": ["name"]}


TARGETS = pytest.mark.parametrize("target", ["destination", "source"])


@TARGETS
def test_model_loader_selects_identifiers_attributes_and_mapped_fields(target: str) -> None:
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter(target, client)

    adapter.model_loader("InfraDevice", InfraDevice)

    client.all.assert_called_once_with(
        kind="InfraDevice", populate_store=True, only=["name", "serial", "site"], prefetch_relationships=True
    )


@TARGETS
def test_model_loader_keeps_the_additive_include_when_the_sdk_lacks_only(
    monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    monkeypatch.setattr(infrahub_adapter, "_SDK_SUPPORTS_ONLY", False)
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter(target, client)

    adapter.model_loader("InfraDevice", InfraDevice)

    client.all.assert_called_once_with(kind="InfraDevice", populate_store=True, include=["serial", "site"])


@TARGETS
def test_model_loader_keeps_include_for_a_generic(target: str) -> None:
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter(target, client)
    adapter.config.schema_mapping.append(
        SchemaMappingModel(name="InfraGenericDevice", mapping="x", identifiers=["name"])
    )

    class InfraGenericDevice(InfraDevice):
        _modelname = "InfraGenericDevice"
        _attributes: ClassVar[tuple[str, ...]] = ()

    adapter.model_loader("InfraGenericDevice", InfraGenericDevice)

    client.all.assert_called_once_with(kind="InfraGenericDevice", populate_store=True, include=[])


def test_conversion_reads_a_peer_loaded_with_only_without_a_second_request() -> None:
    """A stored peer misses a required attribute that `only` did not fetch.

    Reading that attribute raises `FieldNotLoadedError`, and treating it as missing would
    fetch every peer again. The conversion must use the fetched identifiers instead.
    """
    client = InfrahubClientSync(config=Config(address="http://infrahub.invalid"))
    fetch = MagicMock(side_effect=AssertionError("unexpected request to Infrahub"))
    client.get = fetch  # ty: ignore[invalid-assignment]
    adapter = _adapter("destination", client)

    site_selection = _field_selection(SITE_SCHEMA, ["name"])
    device_selection = _field_selection(DEVICE_SCHEMA, ["name", "serial", "site"])
    assert "only" in site_selection
    assert "only" in device_selection

    site = InfrahubNodeSync(client=client, schema=SITE_SCHEMA, data={"id": "site-1", "name": {"value": "paris"}})
    site._only_marker = OnlyMarker(only=tuple(site_selection["only"]))
    client.store.set(key="site-1", node=site)

    device = InfrahubNodeSync(
        client=client,
        schema=DEVICE_SCHEMA,
        data={
            "id": "device-1",
            "name": {"value": "leaf1"},
            "serial": {"value": "SN1"},
            "site": {"node": {"id": "site-1", "__typename": "InfraSite"}},
        },
    )
    device._only_marker = OnlyMarker(only=tuple(device_selection["only"]))

    data = adapter.infrahub_node_to_diffsync(device)

    assert data == {"local_id": "device-1", "name": "leaf1", "serial": "SN1", "site": "paris"}
    fetch.assert_not_called()


def _site_edge(site_id: str, name: str) -> dict[str, Any]:
    return {
        "node": {
            "id": site_id,
            "__typename": "InfraSite",
            "display_label": name,
            "name": {"value": name},
            "description": {"value": f"{name} site"},
        }
    }


def _device_edge(device_id: str, name: str, site_id: str, site_name: str) -> dict[str, Any]:
    return {
        "node": {
            "id": device_id,
            "__typename": "InfraDevice",
            "display_label": name,
            "name": {"value": name},
            "serial": {"value": f"SN-{name}"},
            "site": _site_edge(site_id, site_name),
        }
    }


def _adapter_with_canned_devices(target: str) -> tuple[InfrahubAdapter, MagicMock, MagicMock]:
    """Build an adapter on a real SDK client whose GraphQL answers return two devices and their sites.

    The SDK store starts empty: the devices are read before their sites. Returns the adapter, the
    GraphQL mock and a `client.get` mock that fails the test when called.
    """
    client = InfrahubClientSync(config=Config(address="http://infrahub.invalid", default_branch="main"))
    client.schema.set_cache(
        BranchSchema(hash="test", nodes={"InfraSite": SITE_SCHEMA, "InfraDevice": DEVICE_SCHEMA}), branch="main"
    )
    response = {
        "InfraDevice": {
            "count": 2,
            "edges": [
                _device_edge("device-1", "leaf1", "site-1", "paris"),
                _device_edge("device-2", "leaf2", "site-2", "lyon"),
            ],
        }
    }
    execute = MagicMock(return_value=response)
    client.execute_graphql = execute  # ty: ignore[invalid-assignment]
    fetch = MagicMock(side_effect=AssertionError("unexpected request to Infrahub"))
    client.get = fetch  # ty: ignore[invalid-assignment]
    adapter = _adapter(target, client)
    Adapter.__init__(adapter)  # noqa: PLC2801  # pylint: disable=non-parent-init-called
    return adapter, execute, fetch


def _query(execute: MagicMock) -> str:
    return " ".join(execute.call_args.kwargs["query"].split())


@TARGETS
@pytest.mark.parametrize("sdk_supports_only", [True, False], ids=["only", "include"])
def test_read_stores_peers_so_conversion_sends_no_other_request(
    monkeypatch: pytest.MonkeyPatch,
    sdk_supports_only: bool,  # noqa: FBT001
    target: str,
) -> None:
    """Devices are read before their sites, so the SDK store holds no site yet.

    The read must bring the peers of the selected relationships into the store, as the
    additive `include` does; otherwise each distinct site costs one more request.
    """
    monkeypatch.setattr(infrahub_adapter, "_SDK_SUPPORTS_ONLY", sdk_supports_only)
    adapter, execute, fetch = _adapter_with_canned_devices(target)

    adapter.model_loader("InfraDevice", InfraDevice)

    assert execute.call_count == 1
    # The canned response holds each site's attributes; the query must ask for them too.
    assert "site { node { id hfid display_label __typename name { value } description { value } } }" in _query(execute)
    fetch.assert_not_called()
    sites = {item.get_unique_id(): item.get_attrs()["site"] for item in adapter.get_all("InfraDevice")}
    assert sites == {"leaf1": "paris", "leaf2": "lyon"}


def _site_only_edge(site_id: str, name: str) -> dict[str, Any]:
    """A site as a read with `only=["name"]` returns it: no `description`."""
    return {"node": {"id": site_id, "__typename": "InfraSite", "display_label": name, "name": {"value": name}}}


def _device_edge_with_site_reference(device_id: str, name: str, site_id: str) -> dict[str, Any]:
    """A device as a read without prefetch returns it: the site is a reference, not a node."""
    return {
        "node": {
            "id": device_id,
            "__typename": "InfraDevice",
            "display_label": name,
            "name": {"value": name},
            "serial": {"value": f"SN-{name}"},
            "site": {"node": {"id": site_id, "hfid": None, "display_label": None, "__typename": "InfraSite"}},
        }
    }


def _answer_per_kind(query: str, **_: Any) -> dict[str, Any]:  # noqa: ANN401
    """Answer a read of sites or of devices, each kind with its own canned page."""
    if query.split("{")[1].strip().startswith("InfraSite"):
        sites = [_site_only_edge("site-1", "paris"), _site_only_edge("site-2", "lyon")]
        return {"InfraSite": {"count": 2, "edges": sites}}
    return {
        "InfraDevice": {
            "count": 2,
            "edges": [
                _device_edge_with_site_reference("device-1", "leaf1", "site-1"),
                _device_edge_with_site_reference("device-2", "leaf2", "site-2"),
            ],
        }
    }


@TARGETS
def test_read_after_its_peer_kind_skips_prefetch_and_resolves_peers_from_the_store(target: str) -> None:
    """Sites are read in full before devices, so the store already holds every site.

    The device read must not prefetch the sites again, and the conversion must still
    resolve each site from the store without another request.
    """
    adapter, execute, fetch = _adapter_with_canned_devices(target)
    execute.side_effect = _answer_per_kind

    adapter.model_loader("InfraSite", InfraSite)
    adapter.model_loader("InfraDevice", InfraDevice)

    assert execute.call_count == 2
    device_query = _query(execute)
    assert "InfraDevice" in device_query
    # Without prefetch, the site is a reference: its attributes are not asked for again.
    assert "description" not in device_query
    assert "name { value } description" not in device_query
    fetch.assert_not_called()
    sites = {item.get_unique_id(): item.get_attrs()["site"] for item in adapter.get_all("InfraDevice")}
    assert sites == {"leaf1": "paris", "leaf2": "lyon"}


RACK_SCHEMA = NodeSchemaAPI.model_validate(
    {
        "name": "Rack",
        "namespace": "Infra",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [
            {"name": "site", "peer": "InfraSite", "cardinality": "one", "optional": True},
            {"name": "device", "peer": "InfraDevice", "cardinality": "one", "optional": True},
        ],
    }
)


class InfraRack(InfrahubModel):
    """DiffSync model of a rack, keyed on its name, with a site and a device."""

    _modelname = "InfraRack"
    _identifiers = ("name",)
    _attributes = ("site", "device")

    name: str
    site: str | None = None
    device: str | None = None


class InfraRackWithUnknownField(InfrahubModel):
    """DiffSync model of a rack whose mapping names a field its schema lacks, so the read keeps `include`."""

    _modelname = "InfraRack"
    _identifiers = ("name",)
    _attributes = ("device", "unknown")

    name: str
    device: str | None = None
    unknown: str | None = None


def _rack_answer(query: str, **_: Any) -> dict[str, Any]:  # noqa: ANN401
    """Answer sites, a rack and devices, with or without peers, as the query asks."""
    kind = query.split("{")[1].strip().split("(")[0].split()[0]
    if kind == "InfraRack":
        site_reference = {"node": {"id": "site-1", "hfid": None, "display_label": None, "__typename": "InfraSite"}}
        rack = {
            "id": "rack-1",
            "__typename": "InfraRack",
            "display_label": "r1",
            "name": {"value": "r1"},
            # A prefetched site holds the default fields; an `include` read that does not name
            # `site` still stores it, as a reference without attributes.
            "site": _site_edge("site-1", "paris") if "description" in query else site_reference,
            # A device peer holds the default fields of its kind, `role` included.
            "device": {
                "node": {**_device_edge("device-1", "leaf1", "site-1", "paris")["node"], "role": {"value": "leaf"}}
            },
        }
        return {"InfraRack": {"count": 1, "edges": [{"node": rack}]}}
    if kind == "InfraDevice" and "description" in query:
        edges = [
            _device_edge("device-1", "leaf1", "site-1", "paris"),
            _device_edge("device-2", "leaf2", "site-2", "lyon"),
        ]
        return {"InfraDevice": {"count": 2, "edges": edges}}
    return _answer_per_kind(query)


@pytest.mark.parametrize(
    ("rack_model", "rack_fields", "rack_selection"),
    [
        pytest.param(InfraRack, ["name", "site", "device"], "only+prefetch", id="only-with-prefetch"),
        pytest.param(InfraRackWithUnknownField, ["name", "device", "unknown"], "include", id="include"),
    ],
)
def test_read_after_a_read_that_replaced_stored_peers_prefetches_them_again(
    rack_model: type[InfrahubModel], rack_fields: list[str], rack_selection: str
) -> None:
    """A read that stores peers can replace the nodes of a kind read in full earlier.

    A prefetch stores peer copies with the default fields of the peer kind. An `include`
    read stores a peer for every relationship of the node, and a relationship it does not
    name holds a reference without attributes. Either way, the kind no longer counts as read
    in full, so the device read prefetches its sites again instead of resolving the copies.
    """
    adapter, execute, fetch = _adapter_with_canned_devices("destination")
    adapter.client.schema.set_cache(
        BranchSchema(
            hash="test", nodes={"InfraSite": SITE_SCHEMA, "InfraDevice": DEVICE_SCHEMA, "InfraRack": RACK_SCHEMA}
        ),
        branch="main",
    )
    adapter.schema["InfraRack"] = RACK_SCHEMA
    adapter.InfraRack = rack_model  # ty: ignore[unresolved-attribute]
    adapter.config.schema_mapping.append(
        SchemaMappingModel(
            name="InfraRack",
            mapping="dcim.racks",
            identifiers=["name"],
            fields=[
                SchemaMappingField(name=name, mapping=name, reference="InfraSite" if name == "site" else None)
                if name != "device"
                else SchemaMappingField(name="device", mapping="device", reference="InfraDevice")
                for name in rack_fields
            ],
        )
    )
    execute.side_effect = _rack_answer
    client_all = adapter.client.all
    selections: list[str] = []

    def _all(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        sel = "only" if "only" in kwargs else "include"
        selections.append(sel + ("+prefetch" if kwargs.get("prefetch_relationships") else ""))
        return client_all(*args, **kwargs)

    adapter.client.all = _all  # ty: ignore[invalid-assignment]

    adapter.model_loader("InfraSite", InfraSite)
    site_read_in_full = adapter.client.store.get(key="site-1", kind="InfraSite")
    adapter.model_loader("InfraRack", rack_model)
    assert adapter.client.store.get(key="site-1", kind="InfraSite") is not site_read_in_full
    adapter.model_loader("InfraDevice", InfraDevice)

    assert selections == ["only", rack_selection, "only+prefetch"]
    fetch.assert_not_called()
    assert adapter.get("InfraRack", "r1").get_attrs()["device"] == "leaf1"
    sites = {item.get_unique_id(): item.get_attrs()["site"] for item in adapter.get_all("InfraDevice")}
    assert sites == {"leaf1": "paris", "leaf2": "lyon"}


@TARGETS
def test_model_loader_skips_prefetch_when_the_peer_kind_was_read_in_full(target: str) -> None:
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter(target, client)

    adapter.model_loader("InfraSite", InfraSite)
    adapter.model_loader("InfraDevice", InfraDevice)

    assert client.all.call_args_list[-1].kwargs == {
        "kind": "InfraDevice",
        "populate_store": True,
        "only": ["name", "serial", "site"],
    }


def test_model_loader_prefetches_after_a_generic_read_stored_peers_of_an_implementing_kind() -> None:
    """A generic read returns nodes of the kinds implementing it, which store the peers of their relationships."""
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter("destination", client)
    adapter.config.schema_mapping.append(
        SchemaMappingModel(name="InfraGenericDevice", mapping="x", identifiers=["name"])
    )

    class InfraGenericDevice(InfraDevice):
        _modelname = "InfraGenericDevice"
        _attributes: ClassVar[tuple[str, ...]] = ()

    adapter.model_loader("InfraSite", InfraSite)
    adapter.model_loader("InfraGenericDevice", InfraGenericDevice)
    adapter.model_loader("InfraDevice", InfraDevice)

    assert client.all.call_args_list[-1].kwargs.get("prefetch_relationships") is True


@pytest.mark.parametrize(
    ("kind_read", "selection"),
    [
        pytest.param(
            "InfraDevice",
            {"only": ["name", "serial", "site"], "prefetch_relationships": True},
            id="a-prefetch-replaces-an-implementing-kind",
        ),
        pytest.param("InfraSite", {"only": ["name"]}, id="a-read-of-an-implementing-kind"),
    ],
)
def test_a_generic_stops_counting_as_read_in_full_when_an_implementing_kind_is_stored_again(
    kind_read: str, selection: dict[str, Any]
) -> None:
    """A relationship to a generic resolves its peers under the kinds implementing it.

    Once a read stores nodes of one of those kinds again, the generic read earlier no longer
    describes what the store holds for it.
    """
    adapter = _adapter("destination", MagicMock())
    adapter.schema["InfraGenericSite"] = SITE_GENERIC_SCHEMA
    adapter._kinds_read_in_full().update({"InfraGenericSite", "InfraGenericDevice"})

    adapter._record_full_read(kind_read, selection)

    assert "InfraGenericSite" not in adapter._kinds_read_in_full()
    # A generic that the read does not concern stays recorded.
    assert ("InfraGenericDevice" in adapter._kinds_read_in_full()) is (kind_read != "InfraDevice")


def test_model_loader_prefetches_when_the_peer_kind_was_only_read_incrementally() -> None:
    """An incremental read stores only the changed nodes of a kind, not every node."""
    client = MagicMock()
    client.all.return_value = []
    client.filters.return_value = []
    adapter = _adapter("destination", client)

    list(adapter.list_changed_since("InfraSite", CursorState(tier=CursorTier.TIMESTAMP, value="2026-01-01T00:00:00Z")))
    adapter.model_loader("InfraDevice", InfraDevice)

    client.all.assert_called_once_with(
        kind="InfraDevice", populate_store=True, only=["name", "serial", "site"], prefetch_relationships=True
    )


def test_model_loader_keeps_include_without_prefetch_on_an_old_sdk_after_the_peer_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(infrahub_adapter, "_SDK_SUPPORTS_ONLY", False)
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter("destination", client)

    adapter.model_loader("InfraSite", InfraSite)
    adapter.model_loader("InfraDevice", InfraDevice)

    assert client.all.call_args_list[-1].kwargs == {
        "kind": "InfraDevice",
        "populate_store": True,
        "include": ["serial", "site"],
    }


def _relationship(peer: str) -> RelationshipSchemaAPI:
    return RelationshipSchemaAPI.model_validate({"name": peer.lower(), "peer": peer, "cardinality": "one"})


SITE_GENERIC_SCHEMA = GenericSchemaAPI.model_validate(
    {"name": "GenericSite", "namespace": "Infra", "used_by": ["InfraSite", "InfraBuilding"]}
)


@pytest.mark.parametrize(
    ("relationships", "kinds_read", "expected"),
    [
        pytest.param([("InfraSite", SITE_SCHEMA)], {"InfraSite"}, True, id="node-peer-read"),
        pytest.param([("InfraSite", SITE_SCHEMA)], set(), False, id="node-peer-not-read"),
        pytest.param(
            [("InfraSite", SITE_SCHEMA), ("InfraDevice", DEVICE_SCHEMA)],
            {"InfraSite"},
            False,
            id="one-peer-read-one-not",
        ),
        pytest.param([("InfraGenericSite", SITE_GENERIC_SCHEMA)], {"InfraGenericSite"}, True, id="generic-read"),
        pytest.param(
            [("InfraGenericSite", SITE_GENERIC_SCHEMA)],
            {"InfraSite", "InfraBuilding"},
            True,
            id="every-implementing-kind-read",
        ),
        pytest.param(
            [("InfraGenericSite", SITE_GENERIC_SCHEMA)], {"InfraSite"}, False, id="one-implementing-kind-not-read"
        ),
        pytest.param([], set(), True, id="no-relationship"),
    ],
)
def test_peers_in_store(
    relationships: list[tuple[str, Any]],
    kinds_read: set[str],
    expected: bool,  # noqa: FBT001
) -> None:
    pairs = [(_relationship(peer), peer_schema) for peer, peer_schema in relationships]
    assert _peers_in_store(pairs, kinds_read) is expected


def test_source_read_with_only_feeds_filters_and_transforms_the_peer_data() -> None:
    """A source mapping filters and transforms on fields read from the node and from its site peer."""
    adapter, execute, fetch = _adapter_with_canned_devices("source")
    device_mapping = next(item for item in adapter.config.schema_mapping if item.name == "InfraDevice")
    device_mapping.filters = [SchemaMappingFilter(field="site", operation="==", value="paris")]
    device_mapping.transforms = [SchemaMappingTransform(field="serial", expression="{{ serial }}@{{ site }}")]

    adapter.model_loader("InfraDevice", InfraDevice)

    # `role` is an attribute the mapping does not use: the read with `only` does not ask for it.
    assert "role" not in _query(execute)
    fetch.assert_not_called()
    devices = {item.get_unique_id(): item.get_attrs() for item in adapter.get_all("InfraDevice")}
    assert devices == {"leaf1": {"serial": "SN-leaf1@paris", "site": "paris"}}


GENERIC_SITE_SCHEMA = GenericSchemaAPI.model_validate(
    {
        "name": "GenericLocation",
        "namespace": "Infra",
        "attributes": [{"name": "description", "kind": "Text", "optional": True}],
        "used_by": ["InfraLocationSite"],
    }
)
LOCATION_SITE_SCHEMA = NodeSchemaAPI.model_validate(
    {
        "name": "LocationSite",
        "namespace": "Infra",
        "inherit_from": ["InfraGenericLocation"],
        "attributes": [
            {"name": "description", "kind": "Text", "optional": True, "inherited": True},
            # Defined on the concrete kind only: a peer built from the generic's fields lacks it.
            {"name": "name", "kind": "Text"},
        ],
    }
)
LOCATED_DEVICE_SCHEMA = NodeSchemaAPI.model_validate(
    {
        "name": "LocatedDevice",
        "namespace": "Infra",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [{"name": "location", "peer": "InfraGenericLocation", "cardinality": "one", "optional": True}],
    }
)


class InfraLocationSite(InfrahubModel):
    """DiffSync model of a site implementing a generic location, keyed on its name."""

    _modelname = "InfraLocationSite"
    _identifiers = ("name",)
    _attributes = ()

    name: str


class InfraLocatedDevice(InfrahubModel):
    """DiffSync model of a device whose location relationship targets a generic."""

    _modelname = "InfraLocatedDevice"
    _identifiers = ("name",)
    _attributes = ("location",)

    name: str
    location: str | None = None


@TARGETS
@pytest.mark.parametrize("sdk_supports_only", [True, False], ids=["only", "include"])
def test_peer_of_a_generic_kind_missing_a_concrete_identifier_is_fetched_again(
    monkeypatch: pytest.MonkeyPatch,
    sdk_supports_only: bool,  # noqa: FBT001
    target: str,
) -> None:
    """A device is read before the site its generic location relationship points to.

    The prefetched site is built from the generic's fields, so it lacks `name`, which only
    the concrete kind defines. The conversion must fetch the site again, as the additive
    `include` read did, instead of failing on the field the read did not fetch.
    """
    monkeypatch.setattr(infrahub_adapter, "_SDK_SUPPORTS_ONLY", sdk_supports_only)
    schemas: dict[str, MainSchemaTypesAPI] = {
        "InfraGenericLocation": GENERIC_SITE_SCHEMA,
        "InfraLocationSite": LOCATION_SITE_SCHEMA,
        "InfraLocatedDevice": LOCATED_DEVICE_SCHEMA,
    }
    client = InfrahubClientSync(config=Config(address="http://infrahub.invalid", default_branch="main"))
    client.schema.set_cache(BranchSchema(hash="test", nodes=schemas), branch="main")
    location_peer = {
        "node": {
            "id": "site-1",
            "hfid": None,
            "display_label": "paris",
            "__typename": "InfraLocationSite",
            "description": {"value": "main site"},
        }
    }
    device = {
        "id": "device-1",
        "__typename": "InfraLocatedDevice",
        "display_label": "leaf1",
        "name": {"value": "leaf1"},
        "location": location_peer,
    }
    client.execute_graphql = MagicMock(  # ty: ignore[invalid-assignment]
        return_value={"InfraLocatedDevice": {"count": 1, "edges": [{"node": device}]}}
    )

    def _get(id: str, **_: Any) -> InfrahubNodeSync:  # noqa: A002, ANN401
        site = InfrahubNodeSync(client=client, schema=LOCATION_SITE_SCHEMA, data={"id": id, "name": {"value": "paris"}})
        client.store.set(node=site)
        return site

    fetch = MagicMock(side_effect=_get)
    client.get = fetch  # ty: ignore[invalid-assignment]
    adapter = _adapter(target, client)
    Adapter.__init__(adapter)  # noqa: PLC2801  # pylint: disable=non-parent-init-called
    adapter.schema = schemas
    adapter.InfraLocationSite = InfraLocationSite  # ty: ignore[unresolved-attribute]
    adapter.InfraLocatedDevice = InfraLocatedDevice  # ty: ignore[unresolved-attribute]
    adapter.config.schema_mapping = [
        SchemaMappingModel(
            name="InfraLocationSite",
            mapping="dcim.sites",
            identifiers=["name"],
            fields=[SchemaMappingField(name="name", mapping="name")],
        ),
        SchemaMappingModel(
            name="InfraLocatedDevice",
            mapping="dcim.devices",
            identifiers=["name"],
            fields=[
                SchemaMappingField(name="name", mapping="name"),
                SchemaMappingField(name="location", mapping="location", reference="InfraLocationSite"),
            ],
        ),
    ]

    adapter.model_loader("InfraLocatedDevice", InfraLocatedDevice)

    assert adapter.get("InfraLocatedDevice", "leaf1").get_attrs() == {"location": "paris"}
    fetch.assert_called_once_with(id="site-1", kind="InfraLocationSite", populate_store=True)


@pytest.mark.parametrize(
    ("references", "kinds_read", "expected"),
    [
        pytest.param({"infragenericsite": "InfraSite"}, {"InfraSite"}, True, id="reference-read"),
        pytest.param({"infragenericsite": "InfraSite"}, set(), False, id="reference-not-read"),
        pytest.param({"infragenericsite": "InfraDevice"}, {"InfraDevice"}, False, id="reference-not-implementing"),
        pytest.param({}, {"InfraSite"}, False, id="no-reference"),
    ],
)
def test_peers_in_store_accepts_the_reference_kind_of_a_generic_peer(
    references: dict[str, str],
    kinds_read: set[str],
    expected: bool,  # noqa: FBT001
) -> None:
    """A mapping field's `reference` names the kind its peers are; reading that kind is enough."""
    pairs = [(_relationship("InfraGenericSite"), SITE_GENERIC_SCHEMA)]
    assert _peers_in_store(pairs, kinds_read, references) is expected


CABINET_SCHEMA = NodeSchemaAPI.model_validate(
    {
        "name": "Cabinet",
        "namespace": "Infra",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [{"name": "sites", "peer": "InfraGenericSite", "cardinality": "many", "optional": True}],
    }
)


class InfraCabinet(InfrahubModel):
    """DiffSync model of a cabinet, keyed on its name, whose sites point to a generic peer kind."""

    _modelname = "InfraCabinet"
    _identifiers = ("name",)
    _attributes = ("sites",)

    name: str
    sites: list[str] | None = None


@pytest.mark.parametrize(
    ("reference", "prefetch"),
    [
        pytest.param("InfraSite", None, id="reference-read-no-prefetch"),
        pytest.param(None, True, id="no-reference-prefetch"),
    ],
)
def test_model_loader_skips_prefetch_of_a_generic_peer_when_the_reference_kind_was_read(
    reference: str | None,
    prefetch: bool | None,  # noqa: FBT001
) -> None:
    """InfraBuilding also implements the generic and is never read: only the reference makes the store enough."""
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter("destination", client)
    adapter.schema["InfraCabinet"] = CABINET_SCHEMA
    adapter.schema["InfraGenericSite"] = SITE_GENERIC_SCHEMA
    adapter.config.schema_mapping.append(
        SchemaMappingModel(
            name="InfraCabinet",
            mapping="dcim.cabinets",
            identifiers=["name"],
            fields=[
                SchemaMappingField(name="name", mapping="name"),
                SchemaMappingField(name="sites", mapping="sites", reference=reference),
            ],
        )
    )

    adapter.model_loader("InfraSite", InfraSite)
    adapter.model_loader("InfraCabinet", InfraCabinet)

    kwargs = client.all.call_args_list[-1].kwargs
    assert kwargs["only"] == ["name", "sites"]
    assert kwargs.get("prefetch_relationships") is prefetch
