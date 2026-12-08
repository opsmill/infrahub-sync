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
from diffsync import Adapter, DiffSyncModel
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.node import InfrahubNodeSync

# The SDK sets this marker on nodes a query with `only` returns; no public API builds one offline.
from infrahub_sdk.node._only import OnlyMarker  # noqa: PLC2701
from infrahub_sdk.schema import BranchSchema, GenericSchemaAPI, NodeSchemaAPI

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters import infrahub as infrahub_adapter
from infrahub_sync.adapters.infrahub import InfrahubAdapter, _field_selection  # noqa: PLC2701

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


class InfraSite(DiffSyncModel):
    """DiffSync model of a site, keyed on its name."""

    _modelname = "InfraSite"
    _identifiers = ("name",)
    _attributes = ()

    name: str
    local_id: str | None = None


class InfraDevice(DiffSyncModel):
    """DiffSync model of a device, keyed on its name, with a serial number and a site."""

    _modelname = "InfraDevice"
    _identifiers = ("name",)
    _attributes = ("serial", "site")

    name: str
    serial: str | None = None
    site: str | None = None
    local_id: str | None = None


def _config() -> SyncConfig:
    return SyncConfig(
        name="t",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="infrahub"),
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
    adapter.config = _config()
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


def test_destination_model_loader_selects_identifiers_attributes_and_mapped_fields() -> None:
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter("destination", client)

    adapter.model_loader("InfraDevice", InfraDevice)

    client.all.assert_called_once_with(
        kind="InfraDevice", populate_store=True, only=["name", "serial", "site"], prefetch_relationships=True
    )


def test_source_model_loader_keeps_the_additive_include() -> None:
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter("source", client)

    adapter.model_loader("InfraDevice", InfraDevice)

    client.all.assert_called_once_with(kind="InfraDevice", populate_store=True, include=["serial", "site"])


def test_destination_model_loader_keeps_include_for_a_generic() -> None:
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter("destination", client)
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


@pytest.mark.parametrize("sdk_supports_only", [True, False], ids=["only", "include"])
def test_destination_read_stores_peers_so_conversion_sends_no_other_request(
    monkeypatch: pytest.MonkeyPatch,
    sdk_supports_only: bool,  # noqa: FBT001
) -> None:
    """Devices are read before their sites, so the SDK store holds no site yet.

    The read must bring the peers of the selected relationships into the store, as the
    additive `include` does; otherwise each distinct site costs one more request.
    """
    monkeypatch.setattr(infrahub_adapter, "_SDK_SUPPORTS_ONLY", sdk_supports_only)
    client = InfrahubClientSync(config=Config(address="http://infrahub.invalid", default_branch="main"))
    client.schema.set_cache(
        BranchSchema(hash="test", nodes={"InfraSite": SITE_SCHEMA, "InfraDevice": DEVICE_SCHEMA}), branch="main"
    )

    def site(site_id: str, name: str) -> dict[str, Any]:
        return {
            "node": {
                "id": site_id,
                "__typename": "InfraSite",
                "display_label": name,
                "name": {"value": name},
                "description": {"value": f"{name} site"},
            }
        }

    def device(device_id: str, name: str, site_id: str, site_name: str) -> dict[str, Any]:
        return {
            "node": {
                "id": device_id,
                "__typename": "InfraDevice",
                "display_label": name,
                "name": {"value": name},
                "serial": {"value": None},
                "site": site(site_id, site_name),
            }
        }

    response = {
        "InfraDevice": {
            "count": 2,
            "edges": [device("device-1", "leaf1", "site-1", "paris"), device("device-2", "leaf2", "site-2", "lyon")],
        }
    }
    execute = MagicMock(return_value=response)
    client.execute_graphql = execute  # ty: ignore[invalid-assignment]
    fetch = MagicMock(side_effect=AssertionError("unexpected request to Infrahub"))
    client.get = fetch  # ty: ignore[invalid-assignment]
    adapter = _adapter("destination", client)
    Adapter.__init__(adapter)  # noqa: PLC2801  # pylint: disable=non-parent-init-called

    adapter.model_loader("InfraDevice", InfraDevice)

    assert execute.call_count == 1
    # The canned response holds each site's attributes; the query must ask for them too.
    query = " ".join(execute.call_args.kwargs["query"].split())
    assert "site { node { id hfid display_label __typename name { value } description { value } } }" in query
    fetch.assert_not_called()
    sites = {item.get_unique_id(): item.get_attrs()["site"] for item in adapter.get_all("InfraDevice")}
    assert sites == {"leaf1": "paris", "leaf2": "lyon"}
