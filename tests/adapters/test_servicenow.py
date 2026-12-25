"""The ServiceNow adapter: the shipped example with its generated models, read from the captures."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from diffsync import Adapter

from infrahub_sync import SyncConfig
from infrahub_sync.adapters.servicenow import (
    ServicenowAdapter,
    ServicenowModel,
    ip_interface,
    ip_network,
    utc_datetime,
)
from infrahub_sync.adapters.servicenow_client import ServicenowError
from infrahub_sync.plugin_loader import PluginLoader

from .servicenow_fakes import CREDENTIALS, PAGE_SIZE, FakeSession, changed

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "servicenow_to_infrahub"
LOCATION = "ServicenowLocation"
DEVICE = "ServicenowNetworkDevice"


@pytest.fixture(name="models", scope="module")
def _models() -> ModuleType:
    path = EXAMPLE / "servicenow" / "sync_models.py"
    spec = importlib.util.spec_from_file_location("servicenow_sync_models", path)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in CREDENTIALS.items():
        monkeypatch.setenv(name, value)


def example() -> dict[str, Any]:
    """Return the shipped config, with the page size of the captures."""
    config = yaml.safe_load((EXAMPLE / "config.yml").read_text(encoding="utf-8"))
    config["source"]["settings"]["page_size"] = PAGE_SIZE
    return config


def mapping(config: dict[str, Any], kind: str) -> dict[str, Any]:
    return next(item for item in config["schema_mapping"] if item["name"] == kind)


def field(config: dict[str, Any], kind: str, name: str) -> dict[str, Any]:
    return next(item for item in mapping(config, kind)["fields"] if item["name"] == name)


def options(config: dict[str, Any], kind: str) -> dict[str, Any]:
    return config["source"]["settings"]["resources"].setdefault(kind, {})


def make_source(models: ModuleType, config: dict[str, Any] | None = None) -> ServicenowAdapter:
    parsed = SyncConfig.model_validate(config or example())
    kinds = list(dict.fromkeys(item.name for item in parsed.schema_mapping))
    generated = type("ServicenowSync", (ServicenowAdapter,), {kind: getattr(models, kind) for kind in kinds})
    source = generated(target="source", adapter=parsed.source, config=parsed)
    source.top_level = parsed.compute_order()
    source.client.session = FakeSession()
    return source


def load(source: ServicenowAdapter, *kinds: str) -> None:
    for kind in kinds:
        source.model_loader(kind, getattr(source, kind))


def session(source: ServicenowAdapter) -> FakeSession:
    assert isinstance(source.client.session, FakeSession)
    return source.client.session


def records(source: Adapter, kind: str) -> list[Any]:
    return source.get_all(kind)


def peer(source: Adapter, kind: str, unique_id: str) -> Any:  # noqa: ANN401  # the generated models are not typed
    return source.get(kind, unique_id)


def by_name(source: ServicenowAdapter, kind: str) -> dict[str, Any]:
    return {item.name: item for item in records(source, kind)}


# --- the shipped example


def _stored(model: type) -> type:
    """Return the generated model with writes kept in memory, because the adapter's own model refuses them."""
    return type(
        model.__name__,
        (model,),
        {
            "create": classmethod(
                lambda cls, adapter, ids, attrs: cls.create_base(adapter=adapter, ids=ids, attrs=attrs)
            ),
            "update": lambda self, attrs: self.update_base(attrs),
            "delete": lambda self: self.delete_base(),
        },
    )


def test_second_diff_of_the_shipped_example_is_empty(models: ModuleType) -> None:
    source = make_source(models)
    source.load()
    destination = Adapter()
    for kind in source.top_level:
        setattr(destination, kind, _stored(getattr(models, kind)))
        assert records(source, kind), kind
    destination.top_level = source.top_level  # ty: ignore[invalid-attribute-access]

    source.sync_to(destination)

    assert not source.diff_to(destination).has_diffs()
    assert len(records(destination, DEVICE)) == 16


def test_generated_identifiers_match_the_config(models: ModuleType) -> None:
    for item in example()["schema_mapping"]:
        model = getattr(models, item["name"])
        assert list(model._identifiers) == item["identifiers"]
        assert all(model.model_fields[name].is_required() for name in item["identifiers"])


def test_the_plugin_loader_finds_the_adapter_and_its_model() -> None:
    assert PluginLoader().resolve("servicenow") is ServicenowAdapter
    assert PluginLoader().resolve("servicenow", default_class_candidates=("Model",)) is ServicenowModel


def test_a_device_holds_labels_peers_and_its_address(models: ModuleType) -> None:
    source = make_source(models)
    source.load()
    device = by_name(source, DEVICE)["ihs-ams01-sw-00001"]

    assert device.local_id == device.sys_id
    assert device.status == "Installed"
    assert device.device_class == "IP Switch"
    assert device.management_ip == "10.128.0.11/32"
    assert peer(source, LOCATION, device.location).name == "ihs Server Room"
    assert peer(source, "ServicenowProductModel", device.model).name.startswith("ihs Eastbridge")
    assert peer(source, "ServicenowGroup", device.support_group).name == "ihs Network Team 01"


def test_an_incomplete_device_keeps_its_other_values(models: ModuleType) -> None:
    source = make_source(models)
    source.load()
    device = by_name(source, DEVICE)["ihs-ams01-sw-00005"]
    assert device.location is None
    assert device.serial_number is None
    assert device.management_ip == "10.128.0.15/32"


def test_text_is_kept_as_servicenow_holds_it(models: ModuleType) -> None:
    source = make_source(models)
    source.load()
    device = by_name(source, DEVICE)["ihs-ams01-sw-00008"]
    assert device.description == 'Ünïcode "quoted", <b>tag</b> & ^caret\nsecond line'


def test_numbers_and_booleans_are_converted(models: ModuleType) -> None:
    source = make_source(models)
    source.load()
    server = by_name(source, "ServicenowServer")["ihs-ams01-lnx-00016"]
    assert (server.ram_mb, server.cpu_count, server.is_virtual) == (65536, 2, False)


def test_a_location_holds_the_name_and_email_of_its_contact(models: ModuleType) -> None:
    source = make_source(models)
    load(source, "ServicenowCompany", "ServicenowUser", LOCATION)
    site = by_name(source, LOCATION)["ihs Amsterdam Site 02"]
    assert site.contact_name == "Ihs User001"
    assert site.contact_email == "ihs.user001@example.com"
    assert peer(source, "ServicenowUser", site.contact).email == site.contact_email


def test_locations_load_after_their_parent(models: ModuleType) -> None:
    source = make_source(models)
    load(source, "ServicenowCompany", "ServicenowUser", LOCATION)
    seen: set[str] = set()
    for location in records(source, LOCATION):
        assert location.parent is None or location.parent in seen
        seen.add(location.sys_id)
    assert len(seen) == 8


def test_an_application_service_refers_to_configuration_items_of_several_kinds(models: ModuleType) -> None:
    source = make_source(models)
    source.load()
    service = by_name(source, "ServicenowApplicationService")["ihs Application Service 000"]
    # svc_ci_assoc also links this service to a device that the captures do not hold: it is dropped.
    assert [peer(source, DEVICE, item).name for item in service.configuration_items] == ["ihs-ams01-sw-00000"]
    offering = by_name(source, "ServicenowServiceOffering")["ihs Offering 001"]
    assert peer(source, "ServicenowBusinessService", offering.service).name == "ihs Business Service 001"


def test_relationships_link_two_loaded_items(models: ModuleType) -> None:
    source = make_source(models)
    source.load()
    relationships = records(source, "ServicenowRelationship")
    assert len(relationships) == 18  # 19 captured, one of them to a device that is not loaded
    assert {item.type for item in relationships} == {"Contains::Contained by", "Depends on::Used by", "Runs on::Runs"}


def test_relationships_place_a_device_in_its_rack_and_room(models: ModuleType) -> None:
    source = make_source(models)
    source.load()
    contained = {
        item.child_item: item.parent_item
        for item in records(source, "ServicenowRelationship")
        if item.type == "Contains::Contained by"
    }
    rack = contained[by_name(source, DEVICE)["ihs-ams01-sw-00000"].sys_id]
    assert peer(source, "ServicenowRack", rack).rack_units == 42
    assert peer(source, "ServicenowComputerRoom", contained[rack]).name == "ihs Computer Room 0"
    assert peer(source, "ServicenowDataCenter", contained[contained[rack]]).name == "ihs Data Center 0"


@pytest.mark.parametrize(
    ("kind", "name", "relationship", "expected"),
    [
        ("ServicenowComputer", "ihs-ams01-pc-1", "assigned_to", ("ServicenowUser", "Ihs User001")),
        ("ServicenowStorageDevice", "ihs-ams01-disk-0", "device", ("ServicenowServer", "ihs-ams01-lnx-00016")),
        ("ServicenowMassStorageDevice", "ihs-ams01-array-0", "location", (LOCATION, "ihs Server Room")),
        ("ServicenowUps", "ihs-ams01-ups-0", "manufacturer", ("ServicenowCompany", "ihs Northnet")),
        ("ServicenowPrinter", "ihs-ams01-printer-0", "location", (LOCATION, "ihs Server Room")),
        ("ServicenowVirtualMachine", "ihs-ams01-vm-0", "server", ("ServicenowServer", "ihs-ams01-lnx-00016")),
        ("ServicenowClusterNode", "ihs-ams01-node-0", "cluster", ("ServicenowCluster", "ihs-ams01-cluster")),
        ("ServicenowDatabase", "ihs_database_0", "server", ("ServicenowServer", "ihs-ams01-lnx-00016")),
        ("ServicenowApplication", "ihs web server", "support_group", ("ServicenowGroup", "ihs Network Team 01")),
        ("ServicenowSwitchPort", "Vlan-port-0", "device", (DEVICE, "ihs-ams01-sw-00000")),
        ("ServicenowService", "ihs Service 1", "owner", ("ServicenowUser", "Ihs User001")),
    ],
)
def test_cmdb_items_refer_to_their_peers(
    models: ModuleType, kind: str, name: str, relationship: str, expected: tuple[str, str]
) -> None:
    source = make_source(models)
    source.load()
    item = by_name(source, kind)[name]
    peer_kind, peer_name = expected
    assert peer(source, peer_kind, getattr(item, relationship)).name == peer_name


def test_values_of_a_virtual_machine_and_a_router_interface(models: ModuleType) -> None:
    source = make_source(models)
    source.load()
    machine = by_name(source, "ServicenowVirtualMachine")["ihs-ams01-vm-0"]
    assert (machine.cpu_count, machine.memory_mb, machine.disk_size_gb) == (4, 8192, 100)
    assert by_name(source, "ServicenowRouterInterface")["Te0/1/0"].interface_ip == "10.200.0.1/32"


def test_group_members_come_from_the_link_table(models: ModuleType) -> None:
    source = make_source(models)
    load(source, "ServicenowUser", "ServicenowGroup")
    group = by_name(source, "ServicenowGroup")["ihs Network Team 03"]
    assert [peer(source, "ServicenowUser", item).user_name for item in group.members] == ["ihs.user003"]


# --- requests


def test_only_the_mapped_fields_are_selected(models: ModuleType) -> None:
    source = make_source(models)
    load(source, "ServicenowCompany", "ServicenowUser", LOCATION)
    selected = session(source).requests[-1][1]["sysparm_fields"].split(",")
    assert {"contact", "contact.name", "contact.email", "sys_id"} <= set(selected)
    assert "full_name" not in selected


def test_a_table_that_two_mappings_use_is_read_once(models: ModuleType) -> None:
    config = example()
    users = mapping(config, "ServicenowUser")
    config["schema_mapping"].append(
        {
            **users,
            "name": "ServicenowCompany",
            "fields": [{"name": "sys_id", "mapping": "sys_id"}, *users["fields"][1:2]],
        }
    )
    source = make_source(models, config)
    load(source, "ServicenowCompany", "ServicenowUser")
    assert session(source).tables().count("sys_user") == 2  # two pages
    assert len(records(source, "ServicenowCompany")) == 7 + 20


def test_building_the_adapter_sends_no_request(models: ModuleType) -> None:
    assert make_source(models).client.request_count == 0


# --- checks before the first request


def _set(kind: str, key: str, value: object) -> Callable[[dict[str, Any]], None]:
    return lambda config: mapping(config, kind).update({key: value})


def _set_option(kind: str, key: str, value: object) -> Callable[[dict[str, Any]], None]:
    return lambda config: options(config, kind).update({key: value})


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_set_option("Servicenowlocation", "query", "a=b"), "names no schema mapping: Servicenowlocation"),
        (lambda config: config.pop("order"), "which no schema mapping loads. When it is a generic, set `order`"),
        (lambda config: config["order"].reverse(), "which loads later. Move"),
        (_set(LOCATION, "mapping", None), "`mapping` must name a table"),
        (_set(LOCATION, "mapping", "sys_user?x=1"), "not a ServiceNow table name"),
        (_set(LOCATION, "mapping", "../../v2/table/sys_user"), "not a ServiceNow table name"),
        (_set(LOCATION, "transforms", [{"field": "sys_id", "expression": "{{ name }}"}]), "cannot set 'sys_id'"),
        (_set(LOCATION, "transforms", [{"field": "contact.email", "expression": "x"}]), "cannot set 'contact.email'"),
        (_set(LOCATION, "filters", [{"field": "name", "operation": "=", "value": "x"}]), "'=' is not a filter"),
        (lambda config: config["order"].remove("ServicenowUser"), "`order` does not name ServicenowUser"),
        (lambda config: config["order"].append("ServicenowUsr"), "no schema mapping loads: ServicenowUsr"),
        (lambda config: config["order"].append("ServicenowUser"), "names more than once ServicenowUser"),
        (_set(LOCATION, "transforms", [{"field": "name", "expression": "{{ name | }}"}]), "transform of 'name'"),
        (_set(LOCATION, "filters", [{"field": "Name", "operation": "is_empty"}]), "'Name' is not a ServiceNow field"),
    ],
)
def test_a_wrong_config_is_refused_before_the_first_request(
    models: ModuleType, change: Callable[[dict[str, Any]], None], message: str
) -> None:
    config = example()
    change(config)
    with pytest.raises(ValueError, match=message):
        make_source(models, config)


def test_the_adapter_is_a_source_only(models: ModuleType) -> None:
    config = SyncConfig.model_validate(example())
    with pytest.raises(ValueError, match="only be used as a source"):
        ServicenowAdapter(target="destination", adapter=config.source, config=config)
    company = models.ServicenowCompany(sys_id="1", name="a")
    for write in (lambda: company.update({}), company.delete, lambda: company.create(Adapter(), {}, {})):
        with pytest.raises(NotImplementedError, match="only be used as a source"):
            write()


# --- filters and transforms


def test_filters_and_transforms_select_the_fields_that_they_read(models: ModuleType) -> None:
    config = example()
    mapping(config, LOCATION)["filters"] = [{"field": "contact.active", "operation": "==", "value": "true"}]
    mapping(config, LOCATION)["transforms"] = [
        {"field": "city", "expression": "{{ name.split(' ')[1] | upper }}"},
        {"field": "label", "expression": "{{ city }} {{ parent.name | lower }}"},
        {"field": "zip", "expression": "{{ label }}"},
    ]
    source = make_source(models, config)
    assert {"contact.active", "parent.name", "name"} <= source._reads["cmn_location", ""].required
    assert "label" not in source._reads["cmn_location", ""].required
    assert "label" in source._reads["cmn_location", ""].optional


def test_a_filter_compares_a_reference_with_a_sys_id(models: ModuleType) -> None:
    first = make_source(models)
    load(first, "ServicenowCompany", "ServicenowUser", LOCATION)
    parent = by_name(first, LOCATION)["ihs Amsterdam"].sys_id
    config = example()
    mapping(config, LOCATION)["filters"] = [{"field": "parent", "operation": "==", "value": parent}]
    source = make_source(models, config)
    load(source, "ServicenowCompany", "ServicenowUser", LOCATION)
    assert sorted(by_name(source, LOCATION)) == [f"ihs Amsterdam Site 0{index}" for index in (1, 2, 3)]


def test_a_transform_reads_a_field_of_an_empty_reference(models: ModuleType) -> None:
    config = example()
    mapping(config, LOCATION)["transforms"] = [{"field": "phone", "expression": "{{ contact.email or 'no contact' }}"}]
    field(config, LOCATION, "zip")["mapping"] = "phone"
    source = make_source(models, config)
    load_pages(source, "cmn_location", add={"phone": "1"})
    load(source, "ServicenowCompany", "ServicenowUser", LOCATION)
    zips = {name: item.zip for name, item in by_name(source, LOCATION).items()}
    assert zips["ihs EMEA"] == "no contact"
    assert zips["ihs Amsterdam Site 02"] == "ihs.user001@example.com"


def load_pages(source: ServicenowAdapter, table: str, add: dict[str, str]) -> None:
    """Serve the captured pages of a table with more fields, for a config that selects them."""
    fake = session(source)
    original = fake._page

    def page(path: str, params: dict[str, str]) -> dict[str, Any]:
        if not path.endswith(f"/{table}"):
            return original(path, params)
        selected = ",".join(name for name in params["sysparm_fields"].split(",") if name not in add)
        capture = original(path, {**params, "sysparm_fields": selected})
        rows = [{**row, **add} for row in capture["body"]["result"]]
        return {**capture, "body": {"result": rows}}

    fake._page = page


@pytest.mark.parametrize(
    ("function", "arguments", "expected"),
    [
        (ip_interface, ("10.0.0.1",), "10.0.0.1/32"),
        (ip_interface, ("10.0.0.1", "255.255.255.0"), "10.0.0.1/24"),
        (ip_interface, ("10.0.0.1", ""), "10.0.0.1/32"),
        (ip_interface, ("10.0.0.1/16", "255.255.255.0"), "10.0.0.1/16"),
        (ip_interface, ("2001:DB8::1", "64"), "2001:db8::1/64"),
        (ip_interface, ("2001:db8::1",), "2001:db8::1/128"),
        (ip_interface, (" ", "64"), ""),
        (ip_interface, (None,), ""),
        (ip_network, ("10.0.0.0", "255.255.255.0"), "10.0.0.0/24"),
        (ip_network, ("10.0.0.7/24",), "10.0.0.0/24"),
        (ip_network, ("",), ""),
        (utc_datetime, ("2026-12-24 18:07:46",), "2026-12-24T18:07:46Z"),
        (utc_datetime, ("",), ""),
        (utc_datetime, ("2026-12-24",), "2026-12-24T00:00:00Z"),
        (utc_datetime, ("2026-12-24T18:07:46Z",), "2026-12-24T18:07:46Z"),
        (utc_datetime, ("2026-12-24T18:07:46+01:00",), "2026-12-24T17:07:46Z"),
        (ip_interface, ("2001:db8::1", "ffff:ffff:ffff:ffff::"), "2001:db8::1/64"),
    ],
)
def test_transform_filters(function: Callable[..., str], arguments: tuple[Any, ...], expected: str) -> None:
    assert function(*arguments) == expected


# --- records that cannot be loaded


def _unloaded(config: dict[str, Any]) -> None:
    """Leave out every location but one, so most devices refer to a location that is not loaded."""
    mapping(config, LOCATION)["filters"] = [{"field": "name", "operation": "==", "value": "ihs Server Room"}]


@pytest.mark.parametrize("policy", ["drop", "skip", "fail"])
def test_the_policy_for_unresolved_references(models: ModuleType, policy: str) -> None:
    config = example()
    _unloaded(config)
    options(config, LOCATION)["unresolved_references"] = "drop"
    options(config, DEVICE)["unresolved_references"] = policy
    source = make_source(models, config)
    before = source.top_level[: source.top_level.index(DEVICE)]
    load(source, *before)
    if policy == "fail":
        with pytest.raises(ServicenowError, match="8 records of cmdb_ci_netgear cannot be loaded") as error:
            load(source, DEVICE)
        assert str(error.value).count("location: ServicenowLocation") == 8
        return
    load(source, DEVICE)
    devices = records(source, DEVICE)
    assert len(devices) == (16 if policy == "drop" else 8)
    # Without the 8 devices of other locations, the rest is the devices of the room and the one without a location.
    assert len([device for device in devices if device.location]) == 7


def test_the_source_setting_is_the_default_policy(models: ModuleType) -> None:
    config = example()
    source = make_source(models, config)
    assert source._options(LOCATION).unresolved_references == "drop"
    assert source._options("ServicenowRelationship").unresolved_references == "skip"
    del config["source"]["settings"]["unresolved_references"]
    assert make_source(models, config)._options(LOCATION).unresolved_references == "fail"


def test_records_with_the_same_identifiers_are_all_reported(models: ModuleType) -> None:
    config = example()
    field(config, LOCATION, "sys_id")["mapping"] = "name"
    source = make_source(models, config)
    load(source, "ServicenowCompany", "ServicenowUser")
    with pytest.raises(ServicenowError, match="2 records of cmn_location cannot be loaded") as error:
        load(source, LOCATION)
    assert "the identifiers 'ihs Server Room' are also those of the record" in str(error.value)


def test_invalid_records_can_be_skipped(models: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    config = example()
    field(config, LOCATION, "sys_id")["mapping"] = "name"
    options(config, LOCATION)["skip_invalid_records"] = True
    source = make_source(models, config)
    load(source, "ServicenowCompany", "ServicenowUser", LOCATION)
    assert len(records(source, LOCATION)) == 6
    assert "cannot be loaded and are skipped" in capsys.readouterr().out


def test_an_empty_identifier_is_reported(models: ModuleType) -> None:
    config = example()
    field(config, LOCATION, "sys_id")["mapping"] = "contact.email"
    source = make_source(models, config)
    load(source, "ServicenowCompany", "ServicenowUser")
    with pytest.raises(ServicenowError, match="the identifier 'sys_id' has no value"):
        load(source, LOCATION)


def test_a_failed_transform_names_each_record(models: ModuleType) -> None:
    config = example()
    mapping(config, DEVICE)["transforms"] = [{"field": "ip_address", "expression": "{{ name | ip_interface }}"}]
    source = make_source(models, config)
    load(source, *source.top_level[: source.top_level.index(DEVICE)])
    with pytest.raises(ServicenowError, match="16 records of cmdb_ci_netgear cannot be loaded"):
        load(source, DEVICE)


def test_a_wrong_type_names_the_field(models: ModuleType) -> None:
    config = example()
    field(config, "ServicenowServer", "ram_mb")["mapping"] = "name"
    source = make_source(models, config)
    load(source, *source.top_level[: source.top_level.index("ServicenowServer")])
    with pytest.raises(ServicenowError, match="ram_mb: Input should be a valid integer"):
        load(source, "ServicenowServer")


def test_locations_that_are_their_own_ancestors_are_reported(models: ModuleType) -> None:
    config = example()
    config["source"]["settings"]["unresolved_references"] = "fail"
    source = make_source(models, config)
    load(source, "ServicenowCompany", "ServicenowUser")
    page = changed("cmn_location_page1")
    rows = {row["name"]: row for row in page["body"]["result"] if row["name"] != "ihs Server Room"}
    rows["ihs EMEA"]["parent"] = rows["ihs Amsterdam"]["sys_id"]
    session(source).queued = [page]
    with pytest.raises(ServicenowError, match="8 records of cmn_location cannot be loaded"):
        load(source, LOCATION)


def test_a_record_that_two_mappings_of_a_kind_load_is_reported(models: ModuleType) -> None:
    config = example()
    config["schema_mapping"].append(mapping(config, "ServicenowCompany"))
    with pytest.raises(ServicenowError, match="another schema mapping of this kind already loaded this record"):
        load(make_source(models, config), "ServicenowCompany")


def test_static_values_that_are_false_or_zero_are_kept(models: ModuleType) -> None:
    config = example()
    company = field(config, "ServicenowCompany", "is_customer")
    company.pop("mapping")
    company["static"] = False
    source = make_source(models, config)
    load(source, "ServicenowCompany")
    assert {item.is_customer for item in records(source, "ServicenowCompany")} == {False}


# --- references between records of one kind, and to records that load later


def _location_pages(models: ModuleType, parents: dict[str, str]) -> tuple[ServicenowAdapter, dict[str, str]]:
    """Return a source whose locations have other parents: a name for each name, or "" for none."""
    source = make_source(models)
    load(source, "ServicenowCompany", "ServicenowUser")
    page = changed("cmn_location_page1")
    ids = {row["name"]: row["sys_id"] for row in page["body"]["result"]}
    for row in page["body"]["result"]:
        if row["name"] in parents:
            row["parent"] = ids.get(parents[row["name"]], "")
    session(source).queued = [page]
    return source, ids


def test_a_location_that_is_its_own_parent_does_not_change_the_others(models: ModuleType) -> None:
    source, ids = _location_pages(models, {"ihs EMEA": "ihs EMEA"})
    load(source, LOCATION)
    locations = by_name(source, LOCATION)
    assert locations["ihs EMEA"].parent is None
    assert locations["ihs Amsterdam"].parent == ids["ihs EMEA"]
    assert locations["ihs Amsterdam Site 02"].parent == ids["ihs Amsterdam"]


def test_a_loop_loses_one_reference_and_is_reported(models: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    source, _ = _location_pages(models, {"ihs EMEA": "ihs Amsterdam"})
    load(source, LOCATION)
    assert len([item for item in records(source, LOCATION) if item.parent is None]) == 1
    assert "references are lost" in capsys.readouterr().out


def _service_links(source: ServicenowAdapter, links: list[tuple[str, str]]) -> None:
    """Serve these links from `svc_ci_assoc` in place of the captured ones."""
    fake = session(source)
    original = fake._page
    rows = [
        {"sys_id": f"{number:032x}", "service_id": service, "ci_id": item}
        for number, (service, item) in enumerate(links)
    ]
    fake._page = lambda path, params: (
        changed("svc_ci_assoc_page1", body={"result": rows}, headers={"X-Total-Count": str(len(rows))})
        if path.endswith("/svc_ci_assoc")
        else original(path, params)
    )


@pytest.mark.parametrize("reverse", [False, True])
def test_a_service_refers_to_another_service_in_any_order(models: ModuleType, reverse: bool) -> None:  # noqa: FBT001
    kind = "ServicenowApplicationService"
    first = make_source(models)
    first.load()
    one, two = sorted((item.sys_id for item in records(first, kind)), reverse=reverse)[:2]
    source = make_source(models)
    _service_links(source, [(one, two)])
    source.load()
    assert peer(source, kind, one).configuration_items == [two]


def test_a_reference_to_a_record_that_loads_later_is_reported(
    models: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    first = make_source(models)
    first.load()
    service = records(first, "ServicenowApplicationService")[0].sys_id
    offering = records(first, "ServicenowServiceOffering")[0].sys_id
    source = make_source(models)
    _service_links(source, [(service, offering)])
    capsys.readouterr()
    source.load()
    output = capsys.readouterr().out
    assert "references are lost" in output
    assert "put ServicenowServiceOffering before ServicenowApplicationService in `order`" in output


def test_two_kinds_that_refer_to_each_other_are_refused(models: ModuleType) -> None:
    config = example()
    del config["order"]
    config["schema_mapping"] = [mapping(config, "ServicenowUser"), mapping(config, "ServicenowGroup")]
    config["source"]["settings"]["resources"] = {}
    fields = mapping(config, "ServicenowGroup")["fields"]
    fields[:] = [item for item in fields if item["name"] != "members"]
    mapping(config, "ServicenowUser")["fields"].append(
        {"name": "group", "mapping": "default_group", "reference": "ServicenowGroup"}
    )
    with pytest.raises(ValueError, match="When the two kinds refer to each other"):
        make_source(models, config)


# --- values that cannot be read


def test_a_field_that_the_account_cannot_read_does_not_become_empty(models: ModuleType) -> None:
    """An empty value would clear the value in Infrahub."""
    page = changed("core_company_page1")
    del page["body"]["result"][2]["customer"]
    source = make_source(models)
    session(source).queued = [page]
    with pytest.raises(ServicenowError, match="1 records of core_company") as error:
        load(source, "ServicenowCompany")
    assert "the account cannot read customer of this record" in str(error.value)


def test_a_filter_that_fails_names_the_record(models: ModuleType) -> None:
    config = example()
    mapping(config, LOCATION)["filters"] = [{"field": "name", "operation": ">", "value": 5}]
    source = make_source(models, config)
    load(source, "ServicenowCompany", "ServicenowUser")
    with pytest.raises(ServicenowError, match="8 records of cmn_location cannot be loaded") as error:
        load(source, LOCATION)
    assert "Cannot convert 'ihs" in str(error.value)


def test_a_transform_can_read_a_reference_with_brackets(models: ModuleType) -> None:
    config = example()
    mapping(config, LOCATION)["transforms"] = [
        {"field": "zip", "expression": "{{ contact['email'] | lower }}{{ name.split(' ')[0] }}"}
    ]
    source = make_source(models, config)
    assert {"contact.email", "name"} <= source._reads["cmn_location", ""].required
