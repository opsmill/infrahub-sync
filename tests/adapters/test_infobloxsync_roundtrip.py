"""Load the shipped example and the actual generated models without any server."""

from __future__ import annotations

import importlib.util
import ipaddress
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest
import yaml
from diffsync import Adapter, DiffSyncFlags

from infrahub_sync import DiffSyncMixin, SyncConfig
from infrahub_sync.adapters.infrahub import InfrahubAdapter
from infrahub_sync.utils import import_adapter

from .infobloxsync_fakes import FakeSession

EXAMPLE = Path(__file__).resolve().parents[2] / "examples/infobloxsync_to_infrahub"


def generated_models() -> ModuleType:
    spec = importlib.util.spec_from_file_location("infoblox_example_models", EXAMPLE / "infobloxsync/sync_models.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("site_name", ["example-site", "None", "True", "1411"])
def test_shipped_config_second_diff_is_empty(monkeypatch: pytest.MonkeyPatch, site_name: str) -> None:
    from infrahub_sync import SyncInstance

    monkeypatch.setenv("INFOBLOX_URL", "https://wapi.example.test")
    monkeypatch.setenv("INFOBLOX_USERNAME", "fixture-user")
    monkeypatch.setenv("INFOBLOX_PASSWORD", "fixture-password")
    raw = yaml.safe_load((EXAMPLE / "config.yml").read_text())
    config = SyncInstance.model_validate({**raw, "directory": str(EXAMPLE)})
    adapter_class = import_adapter(config, config.source)
    assert adapter_class
    source = adapter_class(target="source", adapter=config.source, config=config)
    fake = FakeSession()
    # Select a coherent subset of captured rows; no fabricated peer data.
    network_keys = {(r["network_view"], r["network"]) for r in fake.rows["network"]}
    fake.rows["range"] = [r for r in fake.rows["range"] if (r["network_view"], r["network"]) in network_keys]
    # Synthetic EA strings check native-transform quoting, not captured vendor behavior.
    if site_name != "example-site":
        for row in fake.rows["network"]:
            row.setdefault("extattrs", {})["ExampleSite"] = {"value": site_name}
    source.client.session = fake
    source.load()
    prefixes = source.get_all("IpamPrefix")
    assert {str(row.local_id).split("/", 1)[0] for row in prefixes} == {"network", "networkcontainer"}
    addresses = source.get_all("IpamIPAddress")
    assert addresses
    assert all(row.address.endswith("/32") for row in addresses)
    models = generated_models()
    stored_models = {}
    for kind in source.top_level:
        model = getattr(models, kind)
        stored = type(
            kind,
            (model,),
            {
                "create": classmethod(
                    lambda cls, adapter, ids, attrs: cls.create_base(adapter=adapter, ids=ids, attrs=attrs)
                ),
                "update": lambda self, attrs: self.update_base(attrs),
                "delete": lambda self: self.delete_base(),
            },
        )
        stored_models[kind] = stored
    destination = cast(
        "Any", type("MemoryDestination", (DiffSyncMixin, Adapter), {"top_level": source.top_level, **stored_models})()
    )
    destination.config = config
    destination.client = SimpleNamespace(store=Mock())
    destination._model_field_selection = Mock(return_value={})
    destination._read_all = Mock(
        return_value=[
            SimpleNamespace(id="site-id", name=site_name),
            SimpleNamespace(id="other-id", name="other-site"),
        ]
    )
    destination.infrahub_node_to_diffsync = lambda node: {"local_id": node.id, "name": node.name}
    # Exercise the actual destination loader: an entry without mapping is still read.
    InfrahubAdapter.model_loader(destination, "LocationSite", stored_models["LocationSite"])
    destination._read_all.assert_called_once_with(kind="LocationSite", populate_store=True)
    assert (
        InfrahubAdapter.peer_id_from_records(
            destination,
            site_name,
            cast("Any", SimpleNamespace(peer="LocationSite")),
            cast("Any", SimpleNamespace()),
        )
        == "site-id"
    )
    before = [row.model_dump() for row in destination.get_all("LocationSite")]
    assert not source.get_all("LocationSite")
    assert any(row.site == site_name for row in prefixes)
    assert source.top_level.index("LocationSite") < source.top_level.index("IpamPrefix")
    assert (
        source.top_level.index("IpamPrefix")
        < source.top_level.index("IpamRange")
        < source.top_level.index("IpamIPAddress")
    )
    assert config.order == source.top_level
    # Potenda uses this flag by default: destination-only records are not deletions.
    flags = DiffSyncFlags.SKIP_UNMATCHED_DST
    source.sync_to(destination, flags=flags)
    assert not source.diff_to(destination, flags=flags).has_diffs()
    assert before == [row.model_dump() for row in destination.get_all("LocationSite")]


def test_generated_models_follow_shared_identifiers() -> None:
    config = SyncConfig.model_validate(yaml.safe_load((EXAMPLE / "config.yml").read_text()))
    models = generated_models()
    for entry in config.schema_mapping:
        assert list(getattr(models, entry.name)._identifiers) == entry.identifiers


def test_destination_iphost_conversion_matches_source(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    node = SimpleNamespace(
        id="invented",
        get_kind=lambda: "IpamIPAddress",
        address=SimpleNamespace(value=ipaddress.IPv4Interface("10.70.73.50/32")),
    )
    destination = object.__new__(InfrahubAdapter)
    monkeypatch.setattr(destination, "_mapped_fields", lambda *_args: ({"address"}, []))
    assert destination.infrahub_node_to_diffsync(cast("Any", node))["address"] == "10.70.73.50/32"
