"""Entry validation, typed peer resolution and source mapping acceptance tests."""

from __future__ import annotations

from typing import Any, ClassVar, cast

import pytest
from diffsync import Adapter

from infrahub_sync import SyncConfig
from infrahub_sync.adapters.infobloxsync import InfobloxsyncAdapter, InfobloxsyncModel
from infrahub_sync.adapters.infobloxsync_client import InfobloxError

from .infobloxsync_fakes import FakeSession


class Namespace(InfobloxsyncModel):
    _modelname = "Namespace"
    _identifiers = ("name",)
    name: str
    local_id: str | None = None


class Prefix(InfobloxsyncModel):
    _modelname = "Prefix"
    _identifiers = ("view", "cidr")
    _attributes = ("parent", "description", "flag")
    view: str
    cidr: str
    parent: str | None = None
    description: str | None = None
    flag: bool = True
    local_id: str | None = None


class Address(InfobloxsyncModel):
    _modelname = "Address"
    _identifiers = ("view", "address")
    _attributes = ("network",)
    view: str
    address: str
    network: str | None = None
    local_id: str | None = None


class Source(InfobloxsyncAdapter):
    Namespace = Namespace
    Prefix = Prefix
    Address = Address
    top_level: ClassVar[list[str]] = []


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFOBLOX_URL", "https://wapi.example.test")
    monkeypatch.setenv("INFOBLOX_USERNAME", "fixture-user")
    monkeypatch.setenv("INFOBLOX_PASSWORD", "fixture-password")


def mapping(resource: str, *, kind: str = "Prefix") -> dict[str, Any]:
    if kind == "Namespace":
        return {
            "name": kind,
            "mapping": resource,
            "identifiers": ["name"],
            "fields": [{"name": "name", "mapping": "name"}],
        }
    return {
        "name": kind,
        "mapping": resource,
        "identifiers": ["view", "cidr"],
        "fields": [{"name": "view", "mapping": "network_view"}, {"name": "cidr", "mapping": "network"}],
    }


def config(
    entries: list[dict[str, Any]], resources: dict[str, Any] | None = None, order: list[str] | None = None
) -> SyncConfig:
    return SyncConfig.model_validate(
        {
            "name": "fixture",
            "source": {"name": "infobloxsync", "settings": {"page_size": 1, "resources": resources or {}}},
            "destination": {"name": "infrahub"},
            "schema_mapping": entries,
            "order": order or [],
        }
    )


def source(cfg: SyncConfig) -> Source:
    result = Source(target="source", adapter=cfg.source, config=cfg)
    result.client.session = FakeSession()
    return result


def test_repeated_kind_loads_both_entries_in_order() -> None:
    cfg = config([mapping("network"), mapping("networkcontainer")])
    adapter = source(cfg)
    adapter.load()
    rows = cast("list[Prefix]", adapter.get_all("Prefix"))
    assert {str(row.local_id).split("/", 1)[0] for row in rows} == {"network", "networkcontainer"}
    first_requests = [
        c["path"].rsplit("/", 1)[-1]
        for c in cast("FakeSession", adapter.client.session).calls
        if "_return_fields" in c["params"]
    ]
    assert first_requests == ["network", "networkcontainer"]


@pytest.mark.parametrize("later", [["cidr", "view"], ["cidr"], None])
def test_identifier_mismatch_before_request(later: list[str] | None) -> None:
    first, second = mapping("network"), mapping("networkcontainer")
    second["identifiers"] = later
    with pytest.raises(InfobloxError, match="identifiers"):
        source(config([first, second]))


@pytest.mark.parametrize("key", ["Prefix", "Prefix/network", "wrong"])
def test_ambiguous_entry_options_rejected(key: str) -> None:
    with pytest.raises(InfobloxError, match="Prefix/network/1"):
        source(config([mapping("network"), mapping("network"), mapping("networkcontainer")], {key: {}}))


def test_overlapping_entries_are_a_collision() -> None:
    adapter = source(config([mapping("network"), mapping("network")]))
    with pytest.raises(InfobloxError, match=r"Prefix/network/1.*Prefix/network/2"):
        adapter.load()
    assert not adapter.get_all("Prefix")


def test_empty_entry_guard_is_independent() -> None:
    a, b = mapping("network"), mapping("networkcontainer")
    b["filters"] = [{"field": "network", "operation": "==", "value": "absent"}]
    with pytest.raises(InfobloxError, match=r"Prefix/networkcontainer.*empty"):
        source(config([a, b])).load()
    adapter = source(config([a, b], {"Prefix/networkcontainer": {"allow_empty": True}}))
    adapter.load()
    assert adapter.get_all("Prefix")


def test_transform_and_filter_dependencies_and_static_false() -> None:
    entry = mapping("network")
    entry["transforms"] = [
        {"field": "description", "expression": "{{ extattrs.get('EA_4', {}).get('value', 'unset') }}"}
    ]
    entry["fields"] += [{"name": "description", "mapping": "description"}, {"name": "flag", "static": False}]
    entry["filters"] = [{"field": "network_view", "operation": "==", "value": "view-1"}]
    adapter = source(config([entry]))
    adapter.load()
    first = cast("FakeSession", adapter.client.session).calls[0]["params"]["_return_fields"].split(",")
    assert "extattrs" in first
    assert "description" not in first
    assert all(row.flag is False for row in cast("list[Prefix]", adapter.get_all("Prefix")))
    assert any(row.description == "value-3" for row in cast("list[Prefix]", adapter.get_all("Prefix")))


def test_typed_same_kind_peer_from_later_entry() -> None:
    network, container = mapping("network"), mapping("networkcontainer")
    network["fields"].append({"name": "parent", "mapping": "network_container", "reference": "Prefix"})
    adapter = source(config([network, container]))
    fake = cast("FakeSession", adapter.client.session)
    # Coherent subset from the supplied captures, not invented rows.
    child = next(r for r in fake.rows["network"] if r["network_container"] == "10.254.254.0/23")
    parent = next(r for r in fake.rows["networkcontainer"] if r["network"] == child["network_container"])
    fake.rows["network"] = [child]
    fake.rows["networkcontainer"] = [parent]
    adapter.load()
    children = [r for r in cast("list[Prefix]", adapter.get_all("Prefix")) if str(r.local_id).startswith("network/")]
    assert children[0].parent == f"{child['network_view']}__{parent['network']}"


def test_missing_required_peer_stops() -> None:
    entry = mapping("network")
    entry["fields"].append({"name": "parent", "mapping": "network_container", "reference": "Prefix"})
    adapter = source(config([entry, mapping("networkcontainer")], {"Prefix/networkcontainer": {"allow_empty": True}}))
    cast("FakeSession", adapter.client.session).rows["networkcontainer"] = []
    with pytest.raises(InfobloxError, match="missing"):
        adapter.load()


@pytest.mark.parametrize("case", ["destination", "unknown", "unsafe_params", "tree", "dynamic", "self_identifier"])
def test_invalid_configuration(case: str) -> None:
    entry = mapping("networkcontainer" if case == "tree" else "network")
    settings: dict[str, Any] = {}
    if case == "unknown":
        entry["mapping"] = "record:host"
    if case == "unsafe_params":
        settings = {"Prefix": {"params": {"_method": "DELETE"}}}
    if case in {"tree", "self_identifier"}:
        entry["fields"].append({"name": "parent", "mapping": "network_container", "reference": "Prefix"})
        if case == "self_identifier":
            entry["identifiers"].append("parent")
    if case == "dynamic":
        entry["transforms"] = [{"field": "description", "expression": "{{ extattrs[cidr] }}"}]
    cfg = config([entry], settings)
    with pytest.raises(InfobloxError):
        Source(target="destination" if case == "destination" else "source", adapter=cfg.source, config=cfg)


def test_read_only_model_methods() -> None:
    model = Namespace(name="view-1", local_id="ref")
    with pytest.raises(NotImplementedError):
        Namespace.create(Adapter(), {"name": "view-1"}, {})
    with pytest.raises(NotImplementedError):
        model.update({})
    with pytest.raises(NotImplementedError):
        model.delete()


def test_default_cursor_and_storage() -> None:
    from diffsync.store.local import LocalStore

    cfg = config([mapping("network")])
    store = LocalStore(adapter=None)
    adapter = Source(target="source", adapter=cfg.source, config=cfg, internal_storage_engine=store)
    assert adapter.store is store
    assert adapter.cursor_tier_for("Prefix").value == 0


def test_missing_required_model_field_fails_before_read() -> None:
    entry = mapping("network")
    entry["fields"] = [entry["fields"][0]]
    entry["identifiers"] = ["view"]
    with pytest.raises(InfobloxError, match=r"required.*cidr"):
        source(config([entry]))


def test_extra_field_selection_does_not_mutate_input() -> None:
    from infrahub_sync.adapters.infobloxsync_client import InfobloxResource

    cfg = config([mapping("network")])
    assert cfg.source.settings is not None
    cfg.source.settings["resources"] = {"Prefix": InfobloxResource(extra_fields=["comment"]).model_dump()}
    adapter = source(cfg)
    adapter.load()
    assert "comment" in cast("FakeSession", adapter.client.session).calls[0]["params"]["_return_fields"]


def test_prefix_identifier_must_preserve_view() -> None:
    entry = mapping("network")
    entry["identifiers"] = ["cidr"]
    with pytest.raises(InfobloxError, match=r"identifiers.*view"):
        source(config([entry]))


def test_ea_server_filter_cannot_smuggle_an_operator() -> None:
    with pytest.raises(InfobloxError, match="server filter"):
        source(config([mapping("network")], {"Prefix": {"params": {"*EA_4~": "value-3"}}}))


def test_final_typed_identifier_collisions_name_both_entries() -> None:
    class Numeric(InfobloxsyncModel):
        _modelname = "Numeric"
        _identifiers = ("number",)
        number: int
        local_id: str | None = None

    entries = [
        {
            "name": "Numeric",
            "mapping": resource,
            "identifiers": ["number"],
            "fields": [{"name": "number", "static": value}],
        }
        for resource, value in (("networkview", "01"), ("extensibleattributedef", 1))
    ]
    cfg = config(
        entries,
        {
            "Numeric/networkview": {"params": {"name": "view-1"}},
            "Numeric/extensibleattributedef": {"params": {"name": "EA_3"}},
        },
    )
    adapter_type = type("NumericSource", (InfobloxsyncAdapter,), {"Numeric": Numeric})
    adapter = adapter_type(target="source", adapter=cfg.source, config=cfg)
    fake = FakeSession()
    fake.rows["networkview"] = fake.rows["networkview"][:1]
    adapter.client.session = fake
    with pytest.raises(InfobloxError, match=r"Numeric/networkview.*Numeric/extensibleattributedef"):
        adapter.load()
    assert not adapter.get_all("Numeric")


def ea_relationship(*, transformed: bool = False, destination_only: bool = False) -> list[dict[str, Any]]:
    """Use observed EA values with a source-backed or destination-only peer kind."""
    peer = mapping("extensibleattributedef", kind="Namespace")
    peer["fields"] = [{"name": "name", "static": "value-3"}]
    peer["filters"] = [{"field": "name", "operation": "==", "value": "EA_3"}]
    if destination_only:
        peer = {"name": "Namespace", "identifiers": ["name"], "fields": [{"name": "name"}]}
    entry = mapping("network")
    entry["filters"] = [{"field": "extattrs.EA_4.value", "operation": "==", "value": "value-3"}]
    entry["fields"].append(
        {"name": "parent", "mapping": "peer_key" if transformed else "extattrs.EA_4.value", "reference": "Namespace"}
    )
    if transformed:
        entry["transforms"] = [{"field": "peer_key", "expression": "{{ extattrs.EA_4.value }}"}]
    return [peer, entry]


@pytest.mark.parametrize("transformed", [False, True])
@pytest.mark.parametrize("destination_only", [False, True])
def test_ea_peer_unique_id(*, transformed: bool, destination_only: bool) -> None:
    adapter = source(config(ea_relationship(transformed=transformed, destination_only=destination_only)))
    adapter.load()
    assert all(row.parent == "value-3" for row in cast("list[Prefix]", adapter.get_all("Prefix")))
    if destination_only:
        assert not adapter.get_all("Namespace")
        assert all(
            not c["path"].endswith("extensibleattributedef") for c in cast("FakeSession", adapter.client.session).calls
        )


def test_ea_peer_default_after_transform() -> None:
    entries = ea_relationship(transformed=True)
    entries[1]["transforms"][0]["expression"] = "{{ extattrs.get('InventedMissingSite', {}).get('value', 'value-3') }}"
    adapter = source(config(entries))
    adapter.load()
    assert all(row.parent == "value-3" for row in cast("list[Prefix]", adapter.get_all("Prefix")))


def test_unknown_ea_peer_with_source_rows_stops() -> None:
    entries = ea_relationship()
    entries[0]["fields"][0]["static"] = "other-site"
    adapter = source(config(entries))
    with pytest.raises(InfobloxError, match=r"Prefix.*missing peer.*parent"):
        adapter.load()


@pytest.mark.parametrize("required", [False, True])
def test_absent_ea_peer_is_optional_or_named_error(*, required: bool) -> None:
    entries = ea_relationship(destination_only=True)
    entries[1]["fields"][-1]["mapping"] = "extattrs.InventedMissingSite.value"
    adapter = source(config(entries))
    if required:

        class RequiredPrefix(InfobloxsyncModel):
            _modelname = "Prefix"
            _identifiers = ("view", "cidr")
            view: str
            cidr: str
            parent: str

        cast("Any", adapter).Prefix = RequiredPrefix
        with pytest.raises(InfobloxError, match=r"Prefix.*parent"):
            adapter.load()
    else:
        adapter.load()
        assert all(row.parent is None for row in cast("list[Prefix]", adapter.get_all("Prefix")))


def test_absent_ea_identifier_names_entry_and_field() -> None:
    entries = ea_relationship(destination_only=True)
    entries[1]["identifiers"].append("parent")
    entries[1]["fields"][-1]["mapping"] = "extattrs.InventedMissingSite.value"
    with pytest.raises(InfobloxError, match=r"Prefix.*parent"):
        source(config(entries)).load()


def test_source_mapped_empty_peer_kind_does_not_become_destination_only() -> None:
    entries = ea_relationship()
    entries[0]["filters"][0]["value"] = "absent"
    adapter = source(config(entries, {"Namespace": {"allow_empty": True}}))
    with pytest.raises(InfobloxError, match=r"Prefix.*missing peer.*parent"):
        adapter.load()


def test_generic_same_kind_peer_uses_joined_identifier() -> None:
    network, container = mapping("network"), mapping("networkcontainer")
    network["transforms"] = [{"field": "peer_key", "expression": "{{ network_view ~ '__' ~ network_container }}"}]
    network["fields"].append({"name": "parent", "mapping": "peer_key", "reference": "Prefix"})
    adapter = source(config([network, container]))
    fake = cast("FakeSession", adapter.client.session)
    child = next(r for r in fake.rows["network"] if r["network_container"] == "10.254.254.0/23")
    parent = next(r for r in fake.rows["networkcontainer"] if r["network"] == child["network_container"])
    fake.rows["network"], fake.rows["networkcontainer"] = [child], [parent]
    adapter.load()
    children = [
        row for row in cast("list[Prefix]", adapter.get_all("Prefix")) if str(row.local_id).startswith("network/")
    ]
    assert children[0].parent == f"{child['network_view']}__{parent['network']}"


@pytest.mark.parametrize("case", ["undeclared", "resource_options", "mixed", "no_identifiers"])
def test_invalid_destination_only_declaration(case: str) -> None:
    entries = ea_relationship(destination_only=True)
    resources = {}
    if case == "undeclared":
        entries.pop(0)
    if case == "resource_options":
        resources = {"Namespace": {"allow_empty": True}}
    if case == "mixed":
        entries.insert(1, mapping("networkview", kind="Namespace"))
    if case == "no_identifiers":
        entries[0].pop("identifiers")
    with pytest.raises(InfobloxError):
        source(config(entries, resources))


@pytest.mark.parametrize("engine", ["diffsync", "potenda"])
def test_prefix_create_order_is_stable_shortest_first(engine: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from infrahub_sync.potenda import Potenda

    cfg = config([mapping("networkcontainer"), mapping("network")])
    adapter = source(cfg)
    # Synthetic ordering data exercises equal lengths across entries, not WAPI behavior.
    cidrs = {
        "networkcontainer": ["10.1.1.0/24", "10.2.0.0/16", "10.3.1.0/24"],
        "network": ["10.4.1.0/24", "11.0.0.0/8", "10.5.0.0/16"],
    }
    rows = {
        resource: [
            {"_ref": f"{resource}/synthetic-{index}", "network": cidr, "network_view": "view-1"}
            for index, cidr in enumerate(values)
        ]
        for resource, values in cidrs.items()
    }
    monkeypatch.setattr(adapter.client, "read", lambda resource, *_args: rows[resource])
    adapter.load()
    creates: list[str] = []

    def record_create(cls: type[Prefix], adapter: Adapter, ids: dict[Any, Any], attrs: dict[Any, Any]) -> Prefix | None:
        creates.append(ids["cidr"])
        return cls.create_base(adapter=adapter, ids=ids, attrs=attrs)

    stored = type("StoredPrefix", (Prefix,), {"create": classmethod(record_create)})
    destination = type("RecordingDestination", (Adapter,), {"Prefix": stored, "top_level": ["Prefix"]})()
    if engine == "potenda":
        sync = Potenda(
            source=adapter,
            destination=destination,
            config=cast("Any", cfg),
            top_level=cfg.compute_order(),
            show_progress=False,
        )
        sync.sync(sync.diff())
    else:
        adapter.sync_to(destination)
    assert creates == ["11.0.0.0/8", "10.2.0.0/16", "10.5.0.0/16", "10.1.1.0/24", "10.3.1.0/24", "10.4.1.0/24"]
    assert adapter.config.order == []
    assert adapter.top_level == ["Prefix"]


def test_non_prefix_kind_keeps_entry_and_source_order() -> None:
    adapter = source(
        config([mapping("networkview", kind="Namespace"), mapping("extensibleattributedef", kind="Namespace")])
    )
    fake = cast("FakeSession", adapter.client.session)
    expected = [row["name"] for resource in ["networkview", "extensibleattributedef"] for row in fake.rows[resource]]
    adapter.load()
    assert [row.get_unique_id() for row in adapter.get_all("Namespace")] == expected


def test_renamed_network_view_keeps_native_peer_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    namespace = mapping("networkview", kind="Namespace")
    namespace["transforms"] = [{"field": "network_view", "expression": "{{ (name ~ '-namespace') | tojson }}"}]
    namespace["fields"][0]["mapping"] = "network_view"
    prefix = mapping("network")
    prefix["fields"][0]["reference"] = "Namespace"
    adapter = source(config([namespace, prefix]))
    rows = {
        "networkview": [{"_ref": f"networkview/{index}", "name": f"view-{index}"} for index in (1, 2)],
        "network": [
            {"_ref": f"network/{index}", "network_view": f"view-{index}", "network": "10.0.0.0/24"} for index in (1, 2)
        ],
    }
    monkeypatch.setattr(adapter.client, "read", lambda resource, *_args: rows[resource])
    adapter.load()
    assert {row.get_unique_id() for row in adapter.get_all("Namespace")} == {"view-1-namespace", "view-2-namespace"}
    assert {row.get_unique_id() for row in adapter.get_all("Prefix")} == {
        "view-1-namespace__10.0.0.0/24",
        "view-2-namespace__10.0.0.0/24",
    }
