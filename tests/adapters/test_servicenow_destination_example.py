"""The published example that writes to ServiceNow, with its generated models."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from diffsync import Adapter
from diffsync.enum import DiffSyncFlags

from infrahub_sync import SyncConfig
from infrahub_sync.adapters.servicenow import ServicenowAdapter

from . import servicenow_instance
from .servicenow_fakes import CREDENTIALS
from .servicenow_instance import FakeInstance

if TYPE_CHECKING:
    from types import ModuleType

EXAMPLE = Path(__file__).parents[2] / "examples" / "infrahub_to_servicenow"
GENERIC, DEVICE = "ServicenowConfigurationItem", "ServicenowNetworkDevice"
CI_PREFIXES = ("cmdb_ci", "dscy_", "service_offering")


def _models(side: str) -> ModuleType:
    name = f"infrahub_to_servicenow_{side}"
    spec = importlib.util.spec_from_file_location(name, EXAMPLE / side / "sync_models.py")
    assert spec
    assert spec.loader
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(name="config")
def _config() -> dict[str, Any]:
    return yaml.safe_load((EXAMPLE / "config.yml").read_text(encoding="utf-8"))


@pytest.fixture(name="instance")
def _instance(config: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> FakeInstance:
    """Return a ServiceNow that has the tables and the fields of the example."""
    for name, value in CREDENTIALS.items():
        monkeypatch.setenv(name, value)
    resources = config["destination"]["settings"]["resources"]
    config["destination"]["settings"]["discovery_source"] = "ServiceNow"
    tables = []
    for item in config["schema_mapping"]:
        table, options = item["mapping"], resources.get(item["name"], {})
        names = {field["mapping"] for field in item["fields"]} | options.get("columns", {}).keys() | {"correlation_id"}
        monkeypatch.setitem(servicenow_instance.FIELDS, table, dict.fromkeys(names, 100))
        if table.startswith(CI_PREFIXES):
            monkeypatch.setitem(servicenow_instance.PARENTS, table, "cmdb_ci")
        for link in options.get("links", {}).values():
            fields = {link["match"]: 32, link["value"]: 32}
            monkeypatch.setitem(servicenow_instance.FIELDS, link["table"], fields)
        for child in options.get("values", {}).get("device_class", {}).values():
            if child != table:
                monkeypatch.setitem(servicenow_instance.PARENTS, child, table)
        tables.append(table)
    monkeypatch.setitem(servicenow_instance.CHOICES, "install_status", {"1", "3", "6", "7"})
    for table in ("cmdb_ci_network_adapter", "cmdb_ci_ip_address"):
        monkeypatch.setitem(servicenow_instance.DEPENDENT, table, "Owns::Owned by")
    instance = FakeInstance()
    known = {row["name"] for row in instance.rows("sys_db_object").values()}
    for table in tables:
        if table not in known:
            parents = {"super_class.name": "cmdb_ci", "super_class.super_class.name": "cmdb"}
            instance.add("sys_db_object", name=table, **(parents if table.startswith(CI_PREFIXES) else {}))
    return instance


def _nodes(config: dict[str, Any]) -> Adapter:
    """Return one node of each kind, with a value for every field and every peer."""
    source, models = Adapter(), _models("infrahub")
    source.top_level = list(config["order"])  # ty: ignore[invalid-attribute-access]
    ids: dict[str, str] = {}
    resources = config["destination"]["settings"]["resources"]
    for item in sorted(config["schema_mapping"], key=lambda item: config["order"].index(item["name"])):
        kind, values = item["name"], {}
        model = getattr(models, kind)
        for field in item["fields"]:
            name = field["name"]
            annotation = str(model.model_fields[name].annotation)
            if "reference" in field:
                peer = ids.get(DEVICE if field["reference"] == GENERIC else field["reference"])
                values[name] = ([peer] if peer else []) if "ist[" in annotation else peer
            elif name in resources.get(kind, {}).get("values", {}):
                values[name] = next(iter(resources[kind]["values"][name]))
            elif name in {"address", "management_ip", "interface_ip"}:
                values[name] = "192.0.2.1/24"
            elif name == "name":
                values[name] = f"{kind} 1"
            else:
                values[name] = True if "bool" in annotation else 4 if "int" in annotation else f"{name} of {kind}"
        node = model(**values, local_id=f"id-{kind}")
        ids[kind] = node.get_unique_id()
        source.add(node)
    return source


def _destination(config: dict[str, Any], instance: FakeInstance) -> ServicenowAdapter:
    parsed, models = SyncConfig.model_validate(config), _models("servicenow")
    generated = type("ServicenowSync", (ServicenowAdapter,), {kind: getattr(models, kind) for kind in config["order"]})
    adapter = generated(target="destination", adapter=parsed.destination, config=parsed)
    adapter.top_level = parsed.compute_order()
    adapter.client.session = instance
    adapter.load()
    return adapter


def test_the_example_writes_every_kind_and_the_second_diff_is_empty(
    config: dict[str, Any], instance: FakeInstance
) -> None:
    source, flags = _nodes(config), DiffSyncFlags.SKIP_UNMATCHED_DST
    _destination(config, instance).sync_from(source, flags=flags)
    for item in config["schema_mapping"]:
        assert instance.rows(item["mapping"]), item["mapping"]
    [address] = instance.rows("cmdb_ci_ip_address").values()
    assert (address["name"], address["ip_address"], address["netmask"]) == ("192.0.2.1", "192.0.2.1", "255.255.255.0")
    assert not _destination(config, instance).diff_from(source, flags=flags).has_diffs()


def test_generated_identifiers_match_the_config(config: dict[str, Any]) -> None:
    models = _models("servicenow")
    for item in config["schema_mapping"]:
        assert list(getattr(models, item["name"])._identifiers) == item["identifiers"]
