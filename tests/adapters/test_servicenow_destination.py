"""ServiceNow as the destination: Infrahub nodes written to an in-memory ServiceNow."""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
import requests
from diffsync import Adapter, DiffSyncModel
from diffsync.enum import DiffSyncFlags

from infrahub_sync import DiffSyncModelMixin, SyncConfig, SyncInstance
from infrahub_sync.adapters import servicenow_client, servicenow_writer
from infrahub_sync.adapters.servicenow import ServicenowAdapter, ServicenowModel
from infrahub_sync.adapters.servicenow_client import ServicenowError
from infrahub_sync.adapters.servicenow_destination import (
    ServicenowWriteError,
    ip_address,
    netmask,
    prefix_length,
    servicenow_datetime,
)
from infrahub_sync.potenda import Potenda

from .servicenow_fakes import CREDENTIALS, URL
from .servicenow_instance import FakeInstance, respond

if TYPE_CHECKING:
    from collections.abc import Sequence

    from diffsync.diff import Diff

    from infrahub_sync.adapters.servicenow_writer import RecordWrite

FLAGS = DiffSyncFlags.SKIP_UNMATCHED_DST  # what a sync project uses when it sets no flag
SITE, DEVICE, PORT, USER, GROUP = "Site", "Device", "Port", "User", "Group"
CONFIG: dict[str, Any] = {
    "name": "to-servicenow",
    "source": {"name": "infrahub"},
    "destination": {
        "name": "servicenow",
        "settings": {
            "url": URL,
            "discovery_source": "ServiceNow",
            "resources": {
                DEVICE: {"id_field": "correlation_id", "values": {"status": {"active": 1, "maintenance": 3}}},
                PORT: {"owner": {"field": "device"}},
                GROUP: {"links": {"members": {"table": "sys_user_grmember", "match": "group", "value": "user"}}},
            },
        },
    },
    "order": [SITE, DEVICE, PORT, USER, GROUP],
    "schema_mapping": [
        {
            "name": SITE,
            "mapping": "cmn_location",
            "identifiers": ["name"],
            "fields": [
                {"name": "name", "mapping": "name"},
                {"name": "latitude", "mapping": "latitude"},
                {"name": "parent", "mapping": "parent", "reference": SITE},
            ],
        },
        {
            "name": DEVICE,
            "mapping": "cmdb_ci_netgear",
            "identifiers": ["name"],
            "fields": [
                {"name": "name", "mapping": "name"},
                {"name": "status", "mapping": "install_status"},
                {"name": "description", "mapping": "short_description"},
                {"name": "serial", "mapping": "serial_number"},
                {"name": "site", "mapping": "location", "reference": SITE},
            ],
        },
        {
            "name": PORT,
            "mapping": "cmdb_ci_network_adapter",
            "identifiers": ["device", "name"],
            "fields": [
                {"name": "name", "mapping": "name"},
                {"name": "device", "mapping": "cmdb_ci", "reference": DEVICE},
            ],
        },
        {
            "name": USER,
            "mapping": "sys_user",
            "identifiers": ["name"],
            "fields": [{"name": "name", "mapping": "name"}, {"name": "enabled", "mapping": "active"}],
        },
        {
            "name": GROUP,
            "mapping": "sys_user_group",
            "identifiers": ["name"],
            "fields": [
                {"name": "name", "mapping": "name"},
                {"name": "members", "mapping": "members", "reference": USER},
            ],
        },
    ],
}


def _model(base: type, kind: str, identifiers: tuple[str, ...], **fields: Any) -> type[DiffSyncModel]:  # noqa: ANN401
    return type(
        kind,
        (base,),
        {
            "__module__": __name__,
            "__annotations__": dict.fromkeys((*identifiers, *fields, "local_id"), Any),
            "_modelname": kind,
            "_identifiers": identifiers,
            "_attributes": tuple(fields),
            **fields,
            "local_id": None,
        },
    )


def _models(base: type) -> dict[str, type[DiffSyncModel]]:
    return {
        SITE: _model(base, SITE, ("name",), latitude=None, parent=None),
        DEVICE: _model(base, DEVICE, ("name",), status=None, description=None, serial=None, site=None),
        PORT: _model(base, PORT, ("device", "name")),
        USER: _model(base, USER, ("name",), enabled=None),
        GROUP: _model(base, GROUP, ("name",), members=[]),
    }


class _Node(DiffSyncModelMixin, DiffSyncModel):
    """A node of the source."""


NODES, RECORDS = _models(_Node), _models(ServicenowModel)


class Lab:
    """An Infrahub with some nodes, a ServiceNow in memory, and the sync between them."""

    def __init__(self) -> None:
        self.config = copy.deepcopy(CONFIG)
        self.instance = FakeInstance()
        self.source = Adapter()
        self.source.top_level = list(CONFIG["order"])  # ty: ignore[invalid-attribute-access]
        self.flags = FLAGS

    def options(self, kind: str) -> dict[str, Any]:
        return self.config["destination"]["settings"]["resources"].setdefault(kind, {})

    def settings(self) -> dict[str, Any]:
        return self.config["destination"]["settings"]

    def field(self, kind: str, name: str) -> dict[str, Any]:
        item = next(item for item in self.config["schema_mapping"] if item["name"] == kind)
        return next(field for field in item["fields"] if field["name"] == name)

    def node(self, kind: str, **values: Any) -> DiffSyncModel:  # noqa: ANN401
        item = NODES[kind](**values)
        values.setdefault("local_id", f"id-{kind}-{item.get_unique_id()}")
        item = NODES[kind](**values)
        self.source.add(item)
        return item

    def get(self, kind: str, name: str) -> Any:  # noqa: ANN401  # the attributes depend on the kind
        return self.source.get(kind, name)

    def adapter(self) -> ServicenowAdapter:
        config = SyncConfig.model_validate(copy.deepcopy(self.config))
        adapter = type("ServicenowSync", (ServicenowAdapter,), dict(RECORDS))(
            target="destination", adapter=config.destination, config=config
        )
        adapter.top_level = config.compute_order()
        adapter.client.session = self.instance
        adapter.load()
        return adapter

    def diff(self) -> Diff:
        return self.adapter().diff_from(self.source, flags=self.flags)

    def sync(self) -> ServicenowAdapter:
        adapter = self.adapter()
        adapter.sync_from(self.source, diff=adapter.diff_from(self.source, flags=self.flags), flags=self.flags)
        return adapter

    def small_inventory(self) -> None:
        self.node(SITE, name="Paris", parent="France", latitude=48.0)
        self.node(SITE, name="France")
        self.node(DEVICE, name="sw1", status="active", description="First", serial="S1", site="Paris")
        self.node(PORT, name="eth0", device="sw1")
        self.node(PORT, name="eth1", device="sw1")
        self.node(USER, name="Ana", enabled=True)
        self.node(USER, name="Ben", enabled=False)
        self.node(GROUP, name="NOC", members=["Ana", "Ben"])


@pytest.fixture(name="lab")
def _lab(monkeypatch: pytest.MonkeyPatch) -> Lab:
    for name, value in CREDENTIALS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(servicenow_client.time, "sleep", lambda _: None)
    monkeypatch.setattr(servicenow_writer.time, "sleep", lambda _: None)
    return Lab()


def changes(diff: Diff) -> dict[str, dict[str, Any]]:
    """Return the attributes that a diff changes, for each record that it creates, updates or deletes."""
    return {
        f"{kind} {name}": {"action": element.action, **element.get_attrs_diffs().get("+", {})}
        for kind, elements in diff.children.items()
        for name, element in elements.items()
        if element.action
    }


# --- Create, compare, update


def test_the_inventory_is_written_with_its_peers_and_a_second_diff_is_empty(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    paris, france = lab.instance.named("cmn_location", "Paris"), lab.instance.named("cmn_location", "France")
    device = lab.instance.named("cmdb_ci_netgear", "sw1")
    assert paris["parent"] == france["sys_id"]
    assert device["location"] == paris["sys_id"]
    assert device["install_status"] == "1"
    assert device["correlation_id"] == "infrahub:Device:id-Device-sw1"
    ports = lab.instance.rows("cmdb_ci_network_adapter").values()
    assert {(port["name"], port["cmdb_ci"]) for port in ports} == {
        ("eth0", device["sys_id"]),
        ("eth1", device["sys_id"]),
    }
    assert {parent for parent, _, _ in lab.instance.relations} == {device["sys_id"]}
    assert len(lab.instance.rows("sys_user_grmember")) == 2
    assert not changes(lab.diff())


def test_a_diff_writes_nothing(lab: Lab) -> None:
    lab.small_inventory()
    assert len(changes(lab.diff())) == 8
    assert not lab.instance.calls


def test_a_second_sync_writes_nothing(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    lab.instance.calls.clear()
    lab.sync()
    assert not lab.instance.calls


def test_the_start_of_a_maintenance_changes_the_status_only(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    lab.get(DEVICE, "sw1").status = "maintenance"
    assert changes(lab.diff()) == {"Device sw1": {"action": "update", "status": "maintenance"}}
    lab.instance.calls.clear()
    lab.sync()
    [body] = lab.instance.sent("/enhanced")
    device = lab.instance.named("cmdb_ci_netgear", "sw1")
    assert body["items"][0]["values"] == {"install_status": "3", "sys_id": device["sys_id"]}
    assert device["install_status"] == "3"


@pytest.mark.parametrize(("name", "value"), [("description", None), ("site", None)])
def test_a_value_removed_in_infrahub_is_cleared(lab: Lab, name: str, value: None) -> None:
    lab.small_inventory()
    lab.sync()
    setattr(lab.get(DEVICE, "sw1"), name, value)
    lab.sync()
    column = {"description": "short_description", "site": "location"}[name]
    assert not lab.instance.named("cmdb_ci_netgear", "sw1")[column]
    assert not changes(lab.diff())


def test_a_value_changed_in_servicenow_is_set_back(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    lab.instance.named("cmdb_ci_netgear", "sw1")["short_description"] = "by hand"
    element = lab.diff().children[DEVICE]["sw1"]
    assert element.get_attrs_diffs() == {"-": {"description": "by hand"}, "+": {"description": "First"}}
    lab.sync()
    assert lab.instance.named("cmdb_ci_netgear", "sw1")["short_description"] == "First"


def test_fields_that_are_not_mapped_stay_as_they_are(lab: Lab) -> None:
    sys_id = lab.instance.add("cmdb_ci_ip_switch", name="sw1", short_description="old")
    lab.instance.tables["cmdb_ci_ip_switch"][sys_id]["asset_tag"] = "A1"
    lab.node(DEVICE, name="sw1", status="active", description="new")
    lab.sync()
    row = lab.instance.named("cmdb_ci_netgear", "sw1")
    assert (row["sys_id"], row["short_description"], row["asset_tag"]) == (sys_id, "new", "A1")


@pytest.mark.parametrize("stored", ["48.0", "48", "48.000"])
def test_two_forms_of_one_number_are_the_same(lab: Lab, stored: str) -> None:
    lab.instance.add("cmn_location", name="Paris", latitude=stored)
    lab.node(SITE, name="Paris", latitude=48.0)
    assert not changes(lab.diff())


def test_two_texts_that_look_like_one_number_are_different(lab: Lab) -> None:
    lab.instance.add("cmdb_ci_ip_switch", name="sw1", serial_number="7", correlation_id="infrahub:Device:id-Device-sw1")
    lab.node(DEVICE, name="sw1", serial="007")
    assert changes(lab.diff()) == {"Device sw1": {"action": "update", "serial": "007"}}


# --- Match nodes with records


def test_a_renamed_device_stays_the_same_record(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    before = lab.instance.named("cmdb_ci_netgear", "sw1")["sys_id"]
    device = lab.get(DEVICE, "sw1")
    lab.source.remove(device)
    for port in lab.source.get_all(PORT):
        lab.source.remove(port)
    lab.node(
        DEVICE,
        name="sw1-new",
        status="active",
        description="First",
        serial="S1",
        site="Paris",
        local_id=device.local_id,
    )
    assert changes(lab.diff()) == {"Device sw1-new": {"action": "update", "name": "sw1-new"}}
    lab.sync()
    assert lab.instance.named("cmdb_ci_netgear", "sw1-new")["sys_id"] == before
    assert len(lab.instance.rows("cmdb_ci_netgear")) == 1


def test_two_devices_that_swap_names_keep_their_records(lab: Lab) -> None:
    lab.node(DEVICE, name="a", serial="A", local_id="1")
    lab.node(DEVICE, name="b", serial="B", local_id="2")
    lab.sync()
    for item in list(lab.source.get_all(DEVICE)):
        lab.source.remove(item)
    lab.node(DEVICE, name="b", serial="A", local_id="1")
    lab.node(DEVICE, name="a", serial="B", local_id="2")
    lab.sync()
    rows = lab.instance.rows("cmdb_ci_netgear").values()
    assert {(row["name"], row["serial_number"]) for row in rows} == {("b", "A"), ("a", "B")}
    assert not changes(lab.diff())


def test_several_records_with_the_identifiers_of_a_node_stop_the_sync_before_any_write(lab: Lab) -> None:
    for _ in range(2):
        lab.instance.add("cmn_location", name="Paris")
    lab.node(SITE, name="Paris", latitude=1.0)
    with pytest.raises(ServicenowError, match="ServiceNow has 2 records with these identifiers"):
        lab.sync()
    assert not lab.instance.calls


def test_duplicate_records_that_no_node_matches_do_not_matter(lab: Lab) -> None:
    for _ in range(2):
        lab.instance.add("cmn_location", name="Rome")
    lab.instance.add("cmn_location", name="")
    lab.node(SITE, name="Paris")
    lab.sync()
    assert len(lab.instance.rows("cmn_location")) == 4


def test_a_device_that_servicenow_takes_for_another_one_is_refused(lab: Lab) -> None:
    lab.instance.add("cmdb_ci_ip_switch", name="theirs", serial_number="S1", short_description="First")
    lab.node(DEVICE, name="sw2", serial="S1", description="Second")
    with pytest.raises(ServicenowWriteError, match="match it with a record that the diff did not match"):
        lab.sync()
    [row] = lab.instance.rows("cmdb_ci").values()
    assert (row["name"], row["short_description"]) == ("theirs", "First")


def test_two_devices_with_one_serial_number_stop_the_sync_before_any_write(lab: Lab) -> None:
    lab.node(DEVICE, name="sw1", serial="S1")
    lab.node(DEVICE, name="sw2", serial="S1")
    with pytest.raises(ServicenowError, match="Device sw1 and Device sw2 have the same serial number"):
        lab.sync()
    assert not lab.instance.calls


def test_a_node_that_replaces_a_deleted_one_does_not_lose_its_record(lab: Lab) -> None:
    lab.options(DEVICE)["unmatched"] = {"action": "delete"}
    lab.node(DEVICE, name="old", serial="S1")
    lab.sync()
    lab.source.remove(lab.get(DEVICE, "old"))
    lab.node(DEVICE, name="new", serial="S1")
    with pytest.raises(ServicenowWriteError, match="Device new: not written"):
        lab.sync()
    lab.sync()
    assert lab.instance.named("cmdb_ci", "new")
    assert not changes(lab.diff())


def test_the_id_of_another_system_is_not_replaced(lab: Lab) -> None:
    lab.instance.add("cmdb_ci_ip_switch", name="sw1", correlation_id="other:1")
    lab.node(DEVICE, name="sw1")
    with pytest.raises(ServicenowError, match="holds an ID of another system"):
        lab.sync()
    assert not lab.instance.calls


def test_a_sys_id_that_does_not_exist_stops_the_sync(lab: Lab) -> None:
    lab.field(SITE, "name")["mapping"] = "sys_id"
    lab.node(SITE, name="nosuch", latitude=1.0)
    with pytest.raises(ServicenowError, match="ServiceNow has no record with this sys_id"):
        lab.sync()
    assert not lab.instance.calls


@pytest.mark.parametrize("table", ["cmn_location", "sys_user_grmember"])
def test_a_record_that_the_query_leaves_out_is_not_created_again_and_again(lab: Lab, table: str) -> None:
    lab.small_inventory()
    if table == "cmn_location":
        lab.options(SITE)["query"] = "company=x"
    else:
        lab.options(GROUP)["links"]["members"]["query"] = "source=x"
    for _ in range(2):
        with pytest.raises(ServicenowWriteError, match="`query` leaves the record out"):
            lab.sync()
        assert not lab.instance.rows(table)


def test_a_new_link_gets_the_fields_that_the_config_sets(lab: Lab) -> None:
    lab.small_inventory()
    lab.options(GROUP)["links"]["members"] |= {"query": "source=x", "set": {"source": "x"}}
    lab.sync()
    assert {row["source"] for row in lab.instance.rows("sys_user_grmember").values()} == {"x"}
    assert not changes(lab.diff())


def test_a_record_without_a_readable_identifier_stops_the_sync(lab: Lab) -> None:
    sys_id = lab.instance.add("cmn_location", name="Paris")
    lab.instance.add("cmn_location", name="Rome")
    del lab.instance.tables["cmn_location"][sys_id]["name"]
    lab.node(SITE, name="Paris")
    with pytest.raises(ServicenowError, match=f"cannot read name of the record {sys_id}"):
        lab.sync()
    assert not lab.instance.calls


# --- Peers that are not part of the sync


def test_a_node_without_its_identifying_peer_is_left_out(lab: Lab) -> None:
    lab.settings()["unresolved_references"] = "drop"
    theirs = lab.instance.add("cmdb_ci_network_adapter", name="eth0")
    lab.node(PORT, name="eth0", device="ghost")
    lab.sync()
    assert list(lab.instance.rows("cmdb_ci")) == [theirs]
    assert not lab.instance.calls


def test_links_stay_when_a_peer_is_not_part_of_the_sync(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    lab.settings()["unresolved_references"] = "drop"
    lab.options(GROUP)["links"]["members"]["remove"] = True
    lab.source.remove(lab.get(USER, "Ben"))
    lab.sync()
    assert len(lab.instance.rows("sys_user_grmember")) == 2


def test_every_row_of_a_removed_link_is_deleted(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    row = next(iter(lab.instance.rows("sys_user_grmember").values()))
    lab.instance.add("sys_user_grmember", group=row["group"], user=row["user"])
    lab.options(GROUP)["links"]["members"]["remove"] = True
    lab.get(GROUP, "NOC").members = []
    lab.sync()
    assert not lab.instance.rows("sys_user_grmember")


def test_kinds_that_share_a_table_need_something_that_tells_their_records_apart(lab: Lab) -> None:
    lab.node(SITE, name="Paris")
    lab.config["schema_mapping"][1] = {
        **lab.config["schema_mapping"][0],
        "name": DEVICE,
        "fields": [{"name": "name", "mapping": "name"}],
    }
    lab.options(DEVICE).clear()
    lab.node(DEVICE, name="Paris")
    with pytest.raises(ServicenowError, match="Site Paris and Device Paris would have the same name in cmn_location"):
        lab.diff()


# --- References


def test_nodes_that_refer_to_each_other_are_written_in_two_steps(lab: Lab) -> None:
    lab.node(SITE, name="a", parent="b")
    lab.node(SITE, name="b", parent="a")
    lab.sync()
    a, b = lab.instance.named("cmn_location", "a"), lab.instance.named("cmn_location", "b")
    assert (a["parent"], b["parent"]) == (b["sys_id"], a["sys_id"])


@pytest.mark.parametrize(("action", "written"), [("drop", True), ("skip", False)])
def test_a_node_whose_peer_is_not_in_the_sync(lab: Lab, action: str, *, written: bool) -> None:
    lab.settings()["unresolved_references"] = action
    lab.node(DEVICE, name="sw1", site="Atlantis")
    lab.sync()
    assert len(lab.instance.rows("cmdb_ci_netgear")) == int(written)
    assert not changes(lab.diff())


def test_a_missing_peer_stops_the_sync_before_any_write(lab: Lab) -> None:
    lab.node(DEVICE, name="sw1", site="Atlantis")
    with pytest.raises(ServicenowError, match=r"Device sw1: refers to Site 'Atlantis', not part of this sync"):
        lab.sync()
    assert not lab.instance.calls


def test_links_are_added_and_not_removed_by_default(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    lab.get(GROUP, "NOC").members = ["Ana"]
    assert not changes(lab.diff())
    lab.node(USER, name="Cleo")
    lab.get(GROUP, "NOC").members = ["Cleo"]
    lab.sync()
    assert len(lab.instance.rows("sys_user_grmember")) == 3


def test_links_are_removed_when_the_config_says_so(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    lab.options(GROUP)["links"]["members"]["remove"] = True
    lab.get(GROUP, "NOC").members = ["Ana"]
    assert changes(lab.diff()) == {"Group NOC": {"action": "update", "members": ["Ana"]}}
    lab.sync()
    ana = lab.instance.named("sys_user", "Ana")["sys_id"]
    assert [row["user"] for row in lab.instance.rows("sys_user_grmember").values()] == [ana]


# --- Columns


def test_columns_are_computed_from_the_node(lab: Lab) -> None:
    lab.options(DEVICE)["columns"] = {
        "name": "dc-{{ name }}",
        "sys_class_name": "{{ 'cmdb_ci_ip_router' if serial else 'cmdb_ci_ip_switch' }}",
    }
    lab.node(DEVICE, name="r1", serial="R")
    lab.node(DEVICE, name="s1")
    lab.sync()
    assert lab.instance.named("cmdb_ci_ip_router", "dc-r1")
    assert lab.instance.named("cmdb_ci_ip_switch", "dc-s1")
    assert not changes(lab.diff())


def test_the_diff_names_the_field_that_an_expression_changes(lab: Lab) -> None:
    lab.options(DEVICE)["columns"] = {"short_description": "{{ name }}/{{ serial }}"}
    lab.instance.add(
        "cmdb_ci_ip_switch", name="sw1", short_description="x", correlation_id="infrahub:Device:id-Device-sw1"
    )
    lab.node(DEVICE, name="sw1", serial="")
    assert changes(lab.diff()) == {"Device sw1": {"action": "update", "short_description": "sw1/"}}


def test_a_value_without_a_translation_stops_the_sync_before_any_write(lab: Lab) -> None:
    lab.node(DEVICE, name="sw1", status="lost")
    with pytest.raises(ServicenowError, match="Device sw1: status: `values` has no ServiceNow value for 'lost'"):
        lab.sync()
    assert not lab.instance.calls


def test_the_filters_give_what_servicenow_stores() -> None:
    assert ip_address("192.0.2.1/24") == "192.0.2.1"
    assert netmask("192.0.2.1/24") == "255.255.255.0"
    assert prefix_length("2001:db8::1/64") == "64"
    assert servicenow_datetime("2026-12-31T01:02:03+01:00") == "2026-12-31 00:02:03"
    assert [ip_address(None), netmask(""), prefix_length(None), servicenow_datetime(None)] == [""] * 4


# --- What ServiceNow refuses or changes without saying so


def test_a_text_that_servicenow_cuts_is_reported(lab: Lab) -> None:
    lab.node(DEVICE, name="sw1", description="a text of more than twenty characters")
    with pytest.raises(ServicenowWriteError, match="short_description: ServiceNow stores 'a text of more than'"):
        lab.sync()


def test_a_value_that_servicenow_ignores_is_reported(lab: Lab) -> None:
    lab.options(DEVICE)["values"] = {"status": {"active": "Installed"}}
    lab.node(DEVICE, name="sw1", status="active")
    with pytest.raises(ServicenowWriteError, match="install_status: ServiceNow stores '' instead of 'Installed'"):
        lab.sync()


def test_a_field_that_does_not_exist_is_reported_for_an_empty_table(lab: Lab) -> None:
    lab.field(DEVICE, "description")["mapping"] = "nosuchfield"
    lab.node(DEVICE, name="sw1", description="x")
    with pytest.raises(ServicenowWriteError, match="nosuchfield: the table has no such field"):
        lab.sync()


def test_a_difference_is_only_logged_when_the_config_says_so(lab: Lab) -> None:
    lab.settings()["stored_differently"] = "warn"
    lab.node(DEVICE, name="sw1", description="a text of more than twenty characters")
    lab.sync()


def test_a_refused_record_does_not_stop_the_others_and_its_children_are_named(lab: Lab) -> None:
    lab.small_inventory()
    lab.node(DEVICE, name="sw2", description="refuse me")
    lab.node(PORT, name="eth0", device="sw2")
    lab.instance.refused["refuse me"] = "a business rule"
    with pytest.raises(ServicenowWriteError) as error:
        lab.sync()
    assert "2 problems while writing; the other records are written" in str(error.value)
    assert "Device sw2: INSERT_FAILED" in str(error.value)
    assert "Port sw2__eth0: not written, because Device sw2 has no record in ServiceNow" in str(error.value)
    assert len(lab.instance.rows("cmdb_ci_network_adapter")) == 2
    lab.instance.refused.clear()
    assert set(changes(lab.diff())) == {"Device sw2", "Port sw2__eth0"}
    lab.sync()
    assert not changes(lab.diff())


def test_the_error_says_how_to_write_a_class_without_identification_rule(lab: Lab) -> None:
    lab.config["schema_mapping"][1]["mapping"] = "cmdb_ci_rack"
    lab.node(DEVICE, name="rack1")
    with pytest.raises(ServicenowWriteError, match="set `api: table` for this schema mapping"):
        lab.sync()
    lab.options(DEVICE)["api"] = "table"
    lab.sync()
    assert lab.instance.named("cmdb_ci_rack", "rack1")


# --- Failures on the way


@pytest.mark.parametrize(
    "failure",
    [respond(503, {}), respond(429, {}, {"Retry-After": "1"}), requests.ConnectionError(), requests.ReadTimeout()],
)
@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("path", ["/batch", "/enhanced", "/queryEnhanced"])
def test_a_temporary_failure_creates_no_record_twice(
    lab: Lab, path: str, failure: requests.Response | Exception, *, after: bool
) -> None:
    lab.small_inventory()
    lab.instance.fail(path, failure, after=after)
    lab.sync()
    assert {table: len(lab.instance.rows(table)) for table in ("cmn_location", "cmdb_ci", "sys_user_grmember")} == {
        "cmn_location": 2,
        "cmdb_ci": 3,
        "sys_user_grmember": 2,
    }
    assert not changes(lab.diff())


def test_a_sync_that_stops_in_the_middle_can_run_again(lab: Lab) -> None:
    lab.small_inventory()
    lab.instance.fail("/enhanced", respond(401, {"error": {"message": "User Not Authenticated"}}))
    with pytest.raises(ServicenowError, match="CMDB identification: HTTP 401"):
        lab.sync()
    assert len(lab.instance.rows("cmn_location")) == 2
    assert not lab.instance.rows("cmdb_ci")
    lab.sync()
    assert not changes(lab.diff())
    assert len(lab.instance.rows("cmn_location")) == 2


def test_one_record_that_breaks_the_request_does_not_stop_the_others(lab: Lab) -> None:
    for name in ("a", "b", "c"):
        lab.node(DEVICE, name=name)
    lab.instance.fail("/enhanced", respond(500, {"error": {"message": "Exception"}}))
    lab.sync()
    assert len(lab.instance.rows("cmdb_ci")) == 3


def test_interfaces_of_one_device_are_never_in_two_requests_at_a_time(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab.settings().update(write_batch_size=2, write_concurrency=4)
    lab.node(DEVICE, name="sw1")
    lab.node(DEVICE, name="sw2")
    for number in range(5):
        lab.node(PORT, name=f"eth{number}", device="sw1")
    lab.node(PORT, name="eth0", device="sw2")
    adapter = lab.adapter()
    diff = adapter.diff_from(lab.source, flags=FLAGS)
    assert adapter.destination
    writer, seen = adapter.destination.writer, []
    group = writer._lanes

    def lanes(creates: Sequence[RecordWrite]) -> list[list[Sequence[RecordWrite]]]:
        seen.append(group(creates))
        return seen[-1]

    monkeypatch.setattr(writer, "_lanes", lanes)
    adapter.sync_from(lab.source, diff=diff, flags=FLAGS)
    [ports] = [part for part in seen if part and part[0][0][0].owner_id]
    owners = [{record.owner_id for chunk in lane for record in chunk} for lane in ports]
    assert sorted(len(lane) for lane in ports) == [1, 3]
    assert not owners[0] & owners[1]


# --- Records whose node is gone


def test_a_record_whose_node_is_gone_stays_by_default(lab: Lab) -> None:
    lab.node(DEVICE, name="sw1")
    lab.sync()
    lab.source.remove(lab.get(DEVICE, "sw1"))
    lab.flags = DiffSyncFlags.NONE  # even when the project asks DiffSync for every deletion
    assert not changes(lab.diff())


@pytest.mark.parametrize("action", ["retire", "delete"])
def test_only_records_of_the_sync_are_retired_or_deleted(lab: Lab, action: str) -> None:
    lab.instance.add("cmdb_ci_ip_switch", name="of somebody else")
    lab.instance.add("cmdb_ci_ip_switch", name="of another tool", correlation_id="other:1")
    lab.node(DEVICE, name="sw1", status="active")
    lab.node(DEVICE, name="sw2", status="active")
    lab.sync()
    lab.source.remove(lab.get(DEVICE, "sw1"))
    lab.options(DEVICE)["unmatched"] = {
        "action": action,
        **({"set": {"install_status": 7}} if action == "retire" else {}),
    }
    assert [item["action"] for item in changes(lab.diff()).values()] == ["delete"]
    lab.sync()
    rows = {row["name"]: row["install_status"] for row in lab.instance.rows("cmdb_ci_netgear").values()}
    expected = {
        "of somebody else": "",
        "of another tool": "",
        "sw2": "1",
        **({"sw1": "7"} if action == "retire" else {}),
    }
    assert rows == expected
    assert not changes(lab.diff())


def test_too_many_gone_nodes_stop_the_sync_before_any_write(lab: Lab) -> None:
    for number in range(3):
        lab.node(DEVICE, name=f"sw{number}")
    lab.sync()
    for item in list(lab.source.get_all(DEVICE)):
        lab.source.remove(item)
    lab.options(DEVICE)["unmatched"] = {"action": "delete", "limit": 2}
    lab.instance.calls.clear()
    with pytest.raises(ServicenowError, match=r"would delete 3 records, more than unmatched\.limit, which is 2"):
        lab.sync()
    assert not lab.instance.calls


# --- Config


@pytest.mark.parametrize(
    ("kind", "options", "message"),
    [
        (DEVICE, {"values": {"nosuch": {"a": 1}}}, "names nosuch, which is not in `fields`"),
        (DEVICE, {"columns": {"name": "{{ nosuch }}"}}, "reads nosuch, not a field of the mapping"),
        (DEVICE, {"columns": {"name": "{{ name"}}, "expression of the column 'name' is not valid"),
        (DEVICE, {"columns": {"sys_id": "x"}}, "not a field that the adapter can write"),
        (DEVICE, {"id_field": "name"}, "id_field: the mapping already writes to 'name'"),
        (DEVICE, {"unmatched": {"action": "delete"}}, "unmatched needs id_field"),
        (DEVICE, {"id_field": "correlation_id", "unmatched": {"action": "retire"}}, "`set` names the fields"),
        (PORT, {"unmatched": {"action": "delete"}, "id_field": "correlation_id"}, "cannot be used with `filters`"),
        (PORT, {"owner": {"field": "name"}}, "must start with a field that has a `reference`"),
    ],
)
def test_a_config_that_cannot_work_is_refused(lab: Lab, kind: str, options: dict[str, Any], message: str) -> None:
    lab.settings()["resources"][kind] = options
    if "filters" in message:
        lab.config["schema_mapping"][2]["filters"] = [{"field": "name", "operation": "==", "value": "eth0"}]
    with pytest.raises(ValueError, match=message):
        lab.adapter()


@pytest.mark.parametrize("mapping", ["location.name", "install_status.display_value"])
def test_a_mapping_that_cannot_be_written_is_refused(lab: Lab, mapping: str) -> None:
    lab.field(DEVICE, "description")["mapping"] = mapping
    with pytest.raises(ServicenowError, match="cannot be written"):
        lab.adapter()


def test_the_cmdb_api_needs_a_discovery_source(lab: Lab) -> None:
    del lab.settings()["discovery_source"]
    with pytest.raises(ValueError, match="set `discovery_source`"):
        lab.adapter()


def test_a_source_refuses_the_options_of_a_destination(lab: Lab) -> None:
    config = SyncConfig.model_validate(lab.config)
    with pytest.raises(ValueError, match="can only be used when ServiceNow is the destination"):
        ServicenowAdapter(target="source", adapter=config.destination, config=config)


# --- The modes of the sync engine


def _tiers(lab: Lab) -> Potenda:
    adapter = lab.adapter()
    config = SyncInstance(**adapter.config.model_dump(), directory="")
    engine = Potenda(source=lab.source, destination=adapter, config=config, top_level=list(CONFIG["order"]))
    engine.flags = lab.flags
    engine.tiers = [{SITE, USER}, {DEVICE, GROUP}, {PORT}]
    engine.load_both_sides = lambda: None  # both sides are loaded
    return engine


def test_a_sync_in_tiers_writes_the_same_records(lab: Lab) -> None:
    lab.small_inventory()
    _tiers(lab).sync_in_tiers(parallel=True)
    device = lab.instance.named("cmdb_ci_netgear", "sw1")
    assert device["location"] == lab.instance.named("cmn_location", "Paris")["sys_id"]
    assert {row["cmdb_ci"] for row in lab.instance.rows("cmdb_ci_network_adapter").values()} == {device["sys_id"]}
    assert len(lab.instance.rows("sys_user_grmember")) == 2
    assert not changes(lab.diff())


def test_a_sync_in_tiers_finds_the_problems_of_every_tier_before_any_write(lab: Lab) -> None:
    lab.small_inventory()
    lab.node(PORT, name="eth0", device="nosuch")
    with pytest.raises(ServicenowError, match="nothing was written"):
        _tiers(lab).sync_in_tiers(parallel=True)
    assert not lab.instance.calls


def test_a_deleted_device_and_its_ports_are_deleted_in_tiers(lab: Lab) -> None:
    lab.small_inventory()
    lab.options(PORT)["id_field"] = "correlation_id"
    lab.sync()
    for kind in (DEVICE, PORT):
        lab.options(kind)["unmatched"] = {"action": "delete"}
        for item in list(lab.source.get_all(kind)):
            lab.source.remove(item)
    _tiers(lab).sync_in_tiers(parallel=True)
    assert not lab.instance.rows("cmdb_ci")


def test_a_node_that_is_skipped_is_not_a_node_that_is_gone(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    lab.settings()["unresolved_references"] = "skip"
    lab.options(DEVICE)["unmatched"] = {"action": "delete"}
    lab.get(DEVICE, "sw1").site = "Atlantis"
    lab.sync()
    assert lab.instance.named("cmdb_ci_netgear", "sw1")
    assert len(lab.instance.rows("cmdb_ci_network_adapter")) == 2


def test_a_node_that_refers_to_a_skipped_node_is_skipped_too(lab: Lab) -> None:
    lab.settings()["unresolved_references"] = "skip"
    lab.node(SITE, name="a", parent="b")
    lab.node(SITE, name="b", parent="Atlantis")
    lab.node(DEVICE, name="sw1", site="a")
    lab.node(PORT, name="eth0", device="sw1")
    lab.sync()
    assert not lab.instance.calls


def test_a_sync_in_tiers_writes_the_later_tiers_after_a_failure(lab: Lab) -> None:
    lab.small_inventory()
    lab.node(SITE, name="refuse me")
    lab.instance.refused["refuse me"] = "a business rule"
    with pytest.raises(ServicenowWriteError, match="1 problems while writing"):
        _tiers(lab).sync_in_tiers(parallel=True)
    assert len(lab.instance.rows("cmdb_ci")) == 3


def test_a_failure_is_reported_when_the_last_tier_has_no_difference(lab: Lab) -> None:
    lab.node(SITE, name="refuse me")
    lab.instance.refused["refuse me"] = "a business rule"
    with pytest.raises(ServicenowWriteError, match="Site refuse me"):
        _tiers(lab).sync_in_tiers(parallel=True)


def test_a_source_that_leaves_peers_out_is_refused(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    lab.source.continue_on_error = True  # ty: ignore[missing-attribute]
    lab.get(DEVICE, "sw1").site = None
    with pytest.raises(ServicenowError, match="--continue-on-error cannot be used"):
        lab.sync()
    assert lab.instance.named("cmdb_ci", "sw1")["location"]


@pytest.mark.parametrize("policy", ["fail", "drop", "skip"])
def test_a_peer_that_infrahub_could_not_name_is_not_a_removed_peer(lab: Lab, policy: str) -> None:
    lab.options(GROUP)["links"]["members"]["remove"] = True
    lab.small_inventory()
    lab.sync()
    lab.settings()["unresolved_references"] = policy
    lab.get(DEVICE, "sw1").site = None
    lab.get(GROUP, "NOC").members = ["Ana"]
    cut_off = {"id-Device-sw1": {"site"}, "id-Group-NOC": {"members"}}
    lab.source.incomplete_relationships = cut_off  # ty: ignore[missing-attribute]
    if policy == "fail":
        with pytest.raises(ServicenowError, match="Device sw1: refers to a peer of site, not part of this sync"):
            lab.sync()
    else:
        if policy == "skip":
            lab.source.remove(lab.get(PORT, "sw1__eth0"))  # its device is left out too
            lab.source.remove(lab.get(PORT, "sw1__eth1"))
        lab.sync()
    assert lab.instance.named("cmdb_ci", "sw1")["location"]
    assert len(lab.instance.rows("sys_user_grmember")) == 2


def test_nodes_from_a_snapshot_need_complete_peers(lab: Lab) -> None:
    lab.source.from_snapshot = True  # ty: ignore[missing-attribute]
    lab.small_inventory()
    lab.sync()
    lab.options(DEVICE)["unresolved_references"] = "drop"
    with pytest.raises(ServicenowError, match="--no-full-extract needs `unresolved_references: fail`"):
        lab.sync()


def test_a_read_that_fails_inside_servicenow_is_sent_again(lab: Lab) -> None:
    lab.small_inventory()
    adapter = lab.adapter()
    diff = adapter.diff_from(lab.source, flags=FLAGS)
    lab.instance.fail("/cmn_location", respond(200, {"error": {"message": "null"}, "result": []}))
    adapter.sync_from(lab.source, diff=diff, flags=FLAGS)
    assert not changes(lab.diff())


# --- A configuration item that gets another owner


@pytest.mark.parametrize("direct", [True, False])
def test_a_port_that_moves_to_another_device_leaves_the_first_one(lab: Lab, *, direct: bool) -> None:
    """With `direct`, the port names its device. Without it, the port names a port whose device changes."""
    lab.options(PORT)["id_field"] = "correlation_id"
    if not direct:
        lab.options(USER)["api"] = "ire"
        lab.options(USER)["owner"] = {"field": "enabled.device"}
        item = lab.config["schema_mapping"].pop(3)
        item.update(mapping="cmdb_ci_network_adapter", identifiers=["name"])
        item["fields"] = [
            {"name": "name", "mapping": "name"},
            {"name": "enabled", "mapping": "mac_address", "reference": PORT},
        ]
        lab.config["schema_mapping"].append(item)
        lab.node(USER, name="address", enabled="sw1__eth0")
    lab.node(DEVICE, name="sw1")
    lab.node(DEVICE, name="sw2")
    lab.node(PORT, name="eth0", device="sw1", local_id="p1")
    lab.sync()
    lab.source.remove(lab.get(PORT, "sw1__eth0"))
    lab.node(PORT, name="eth0", device="sw2", local_id="p1")
    if not direct:
        lab.get(USER, "address").enabled = "sw2__eth0"
    lab.sync()
    owner = lab.instance.named("cmdb_ci_netgear", "sw2")["sys_id"]
    assert {parent for parent, _, _ in lab.instance.relations} == {owner}
    assert len(lab.instance.relations) == (1 if direct else 2)
    assert not changes(lab.diff())


def _owners(lab: Lab) -> set[str]:
    names = {sys_id: row["name"] for sys_id, row in lab.instance.rows("cmdb_ci").items()}
    return {names[parent] for parent, _, _ in lab.instance.relations}


def _moved_port(lab: Lab) -> None:
    """Write a port of sw1, then move it to sw2 in Infrahub."""
    lab.options(PORT)["id_field"] = "correlation_id"
    lab.node(DEVICE, name="sw1")
    lab.node(DEVICE, name="sw2")
    lab.node(PORT, name="eth0", device="sw1", local_id="p1")
    lab.sync()
    lab.source.remove(lab.get(PORT, "sw1__eth0"))
    lab.node(PORT, name="eth0", device="sw2", local_id="p1")


def test_a_move_that_stopped_halfway_is_completed_by_the_next_sync(lab: Lab) -> None:
    _moved_port(lab)
    adapter = lab.adapter()
    diff = adapter.diff_from(lab.source, flags=FLAGS)
    lab.instance.fail("/cmdb_rel_ci", respond(403, {"error": {"message": "x"}}))
    with pytest.raises(ServicenowError):
        adapter.sync_from(lab.source, diff=diff, flags=FLAGS)
    assert _owners(lab) == {"sw1", "sw2"}
    assert changes(lab.diff())
    lab.sync()
    assert _owners(lab) == {"sw2"}
    assert not changes(lab.diff())


def test_a_move_is_found_when_a_query_selects_the_ports(lab: Lab) -> None:
    lab.options(PORT)["query"] = "sys_class_name=cmdb_ci_network_adapter"
    _moved_port(lab)
    lab.sync()
    assert _owners(lab) == {"sw2"}
    assert not changes(lab.diff())


def test_a_move_is_found_when_the_reference_field_was_cleared(lab: Lab) -> None:
    _moved_port(lab)
    lab.instance.named("cmdb_ci_network_adapter", "eth0")["cmdb_ci"] = ""
    lab.sync()
    assert _owners(lab) == {"sw2"}


def test_the_former_owner_stays_when_servicenow_does_not_create_the_new_relationship(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    _moved_port(lab)
    monkeypatch.setattr(lab.instance, "_relate", lambda *_: None)
    with pytest.raises(ServicenowWriteError, match="did not create the relationship to its owner"):
        lab.sync()
    assert _owners(lab) == {"sw1"}
    assert changes(lab.diff())


def test_the_relationship_to_an_owner_that_the_sync_does_not_know_stays(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    chassis = lab.instance.add("cmdb_ci_rack", name="chassis")
    port = lab.instance.named("cmdb_ci_network_adapter", "eth0")["sys_id"]
    lab.instance.add("cmdb_rel_ci", parent=chassis, child=port, **{"type.name": "Owns::Owned by"})
    assert not changes(lab.diff())
    lab.sync()
    assert _owners(lab) == {"sw1", "chassis"}


def test_a_moved_port_without_an_id_field_is_refused_with_the_reason(lab: Lab) -> None:
    _moved_port(lab)
    del lab.options(PORT)["id_field"]
    with pytest.raises(ServicenowWriteError, match="only `id_field` finds its record"):
        lab.sync()


# --- Records that must not be taken, repeated or deleted


def test_a_node_does_not_take_the_record_of_a_node_that_is_left_out(lab: Lab) -> None:
    lab.settings()["unresolved_references"] = "skip"
    lab.node(SITE, name="Paris")
    lab.node(DEVICE, name="sw1", serial="S1", site="Paris", local_id="X")
    lab.sync()
    lab.source.remove(lab.get(DEVICE, "sw1"))
    lab.node(DEVICE, name="sw1-old", serial="S1", site="Atlantis", local_id="X")
    lab.node(DEVICE, name="sw1", serial="S2", site="Paris", local_id="Y")
    lab.sync()
    stored = {(row["serial_number"], row["correlation_id"]) for row in lab.instance.rows("cmdb_ci").values()}
    assert stored == {("S1", "infrahub:Device:X"), ("S2", "infrahub:Device:Y")}


def test_a_device_is_not_deleted_while_a_port_of_infrahub_still_belongs_to_it(lab: Lab) -> None:
    lab.options(DEVICE)["unmatched"] = {"action": "delete"}
    _moved_port(lab)
    lab.source.remove(lab.get(DEVICE, "sw1"))
    lab.instance.refused[lab.instance.named("cmdb_ci", "eth0")["sys_id"]] = "locked"
    with pytest.raises(ServicenowWriteError, match="not deleted, because the record of Port sw2__eth0 still refers"):
        lab.sync()
    assert lab.instance.named("cmdb_ci", "sw1")
    lab.instance.refused.clear()
    lab.sync()
    assert _owners(lab) == {"sw2"}
    assert {row["name"] for row in lab.instance.rows("cmdb_ci").values()} == {"sw2", "eth0"}


def test_a_refused_peer_does_not_clear_the_field_of_a_loop(lab: Lab) -> None:
    lab.node(SITE, name="France")
    lab.node(SITE, name="A", parent="France")
    lab.sync()
    lab.get(SITE, "A").parent = "B"
    lab.node(SITE, name="B", parent="C")
    lab.node(SITE, name="C", parent="B")
    lab.instance.refused["B"] = "rule"
    with pytest.raises(ServicenowWriteError, match="Site A: parent not written, because Site B") as caught:
        lab.sync()
    assert "Site C: parent not written" in str(caught.value)
    assert lab.instance.named("cmn_location", "A")["parent"] == lab.instance.named("cmn_location", "France")["sys_id"]


@pytest.mark.parametrize("mode", ["fail", "warn"])
def test_a_cut_identifier_does_not_create_one_more_record_on_each_run(lab: Lab, mode: str) -> None:
    lab.settings()["stored_differently"] = mode
    lab.node(SITE, name="x" * 120)
    for _ in range(2):
        with pytest.raises(ServicenowWriteError, match=r"could not find the record by name\. It was deleted again"):
            lab.sync()
    assert not lab.instance.rows("cmn_location")


def test_a_number_that_servicenow_stores_in_another_form_finds_its_record(lab: Lab) -> None:
    lab.config["schema_mapping"][0]["identifiers"] = ["name", "latitude"]
    lab.node(SITE, name="Paris", latitude=48.0)
    lab.instance.add("cmn_location", name="Paris", latitude="48")
    assert not changes(lab.diff())


def test_a_record_that_left_the_query_is_not_created_again(lab: Lab) -> None:
    lab.config["schema_mapping"][1]["mapping"] = "cmdb_ci_rack"
    lab.options(DEVICE).update(api="table", query="location=")
    lab.config["schema_mapping"][1]["fields"].pop()
    lab.node(DEVICE, name="r1")
    lab.sync()
    lab.instance.named("cmdb_ci_rack", "r1")["location"] = "somewhere"
    with pytest.raises(ServicenowError, match="`query` leaves out its record"):
        lab.sync()
    assert len(lab.instance.rows("cmdb_ci_rack")) == 1


def test_two_infrahubs_do_not_take_each_other_for_a_deleted_node(lab: Lab) -> None:
    lab.settings()["infrahub_name"] = "production"
    lab.node(DEVICE, name="sw1")
    lab.sync()
    assert lab.instance.named("cmdb_ci", "sw1")["correlation_id"] == "infrahub:production:Device:id-Device-sw1"
    other = Lab()
    other.instance = lab.instance
    other.settings()["infrahub_name"] = "lab"
    other.options(DEVICE)["unmatched"] = {"action": "delete"}
    other.node(DEVICE, name="lab1")
    other.sync()
    assert lab.instance.named("cmdb_ci", "sw1")


def test_a_generic_does_not_find_a_node_of_a_kind_that_does_not_implement_it(lab: Lab) -> None:
    lab.field(PORT, "device")["reference"] = "GenericDevice"
    lab.options(PORT).clear()
    lab.options(PORT)["api"] = "table"
    lab.source.schema = {"GenericDevice": SimpleNamespace(used_by=[DEVICE])}  # ty: ignore[missing-attribute]
    lab.node(SITE, name="core")
    lab.node(PORT, name="eth0", device="core")
    with pytest.raises(ServicenowError, match="refers to GenericDevice 'core', not part of this sync"):
        lab.sync()


# --- Links


@pytest.fixture(name="typed_links")
def _typed_links(lab: Lab) -> tuple[str, str]:
    """Link groups to users by `cmdb_rel_ci` rows of type T1. Return the sys_ids of one group and one user."""
    lab.options(GROUP)["links"]["members"] = {
        "table": "cmdb_rel_ci",
        "match": "parent",
        "value": "child",
        "set": {"type": "T1"},
        "remove": True,
    }
    lab.node(USER, name="Ana")
    lab.node(GROUP, name="NOC", members=[])
    lab.sync()
    ids = lab.instance.named("sys_user_group", "NOC")["sys_id"], lab.instance.named("sys_user", "Ana")["sys_id"]
    lab.instance.add("cmdb_rel_ci", parent=ids[0], child=ids[1], type="T2")
    return ids


@pytest.mark.usefixtures("typed_links")
def test_a_link_of_another_type_is_neither_counted_nor_removed(lab: Lab) -> None:
    lab.sync()
    assert [row["type"] for row in lab.instance.rows("cmdb_rel_ci").values()] == ["T2"]
    lab.get(GROUP, "NOC").members = ["Ana", "Ana"]
    lab.sync()
    assert sorted(row["type"] for row in lab.instance.rows("cmdb_rel_ci").values()) == ["T1", "T2"]
    assert not changes(lab.diff())


def test_a_relationship_that_appeared_since_the_diff_is_not_created_twice(
    lab: Lab, typed_links: tuple[str, str]
) -> None:
    lab.get(GROUP, "NOC").members = ["Ana"]
    adapter = lab.adapter()
    diff = adapter.diff_from(lab.source, flags=FLAGS)
    lab.instance.add("cmdb_rel_ci", parent=typed_links[0], child=typed_links[1], type="T1")
    adapter.sync_from(lab.source, diff=diff, flags=FLAGS)
    assert sorted(row["type"] for row in lab.instance.rows("cmdb_rel_ci").values()) == ["T1", "T2"]


def test_link_rows_that_the_account_cannot_read_stop_the_sync(lab: Lab) -> None:
    lab.small_inventory()
    lab.sync()
    lab.instance.hidden.add(next(iter(lab.instance.rows("sys_user_grmember"))))
    with pytest.raises(ServicenowError, match="sys_user_grmember holds 1 rows that the account cannot read"):
        lab.sync()
    assert len(lab.instance.rows("sys_user_grmember")) == 2


def test_values_apply_to_each_item_of_a_list(lab: Lab) -> None:
    lab.options(GROUP).clear()
    lab.options(GROUP)["values"] = {"members": {"b": "2", "a": "1"}}
    lab.field(GROUP, "members").update(mapping="manager", reference=None)
    lab.node(GROUP, name="NOC", members=["b", "a"])
    lab.sync()
    assert lab.instance.named("sys_user_group", "NOC")["manager"] == "1,2"
    lab.get(GROUP, "NOC").members = ["c"]
    with pytest.raises(ServicenowError, match="`values` has no ServiceNow value for 'c'"):
        lab.sync()


# --- Owners and identifiers that are found in a less direct way


def test_an_owner_that_is_a_link_is_replaced_too(lab: Lab) -> None:
    lab.config["schema_mapping"][4]["mapping"] = "cmdb_ci_network_adapter"
    lab.field(GROUP, "members")["reference"] = DEVICE
    lab.options(GROUP)["owner"] = {"field": "members"}
    lab.options(GROUP)["links"]["members"]["remove"] = True
    lab.node(DEVICE, name="sw1")
    lab.node(DEVICE, name="sw2")
    lab.node(GROUP, name="eth0", members=["sw1"])
    lab.sync()
    lab.get(GROUP, "eth0").members = ["sw2"]
    lab.sync()
    assert _owners(lab) == {"sw2"}
    assert not changes(lab.diff())


def test_a_node_whose_identifier_is_a_node_of_a_loop_is_written(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    mapping = lab.config["schema_mapping"][0]
    mapping["identifiers"] = ["name", "parent"]
    mapping["fields"][1] = {"name": "latitude", "mapping": "latitude", "reference": SITE}  # any second reference
    monkeypatch.setitem(NODES, SITE, _model(_Node, SITE, ("name", "parent"), latitude=None))
    monkeypatch.setitem(RECORDS, SITE, _model(ServicenowModel, SITE, ("name", "parent"), latitude=None))
    lab.node(SITE, name="Room", parent="A__")
    lab.node(SITE, name="A", parent="", latitude="B__")
    lab.node(SITE, name="B", parent="", latitude="A__")
    lab.sync()
    assert lab.instance.named("cmn_location", "Room")["parent"] == lab.instance.named("cmn_location", "A")["sys_id"]
    assert not changes(lab.diff())
