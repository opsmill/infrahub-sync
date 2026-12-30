"""Render packaged templates from this example's minimal materialized schema.

This does not validate against a running Infrahub schema and opens no connection.
Use the normal generate command against an explicitly authorized server to verify
the deployed schema. Inherited mapped fields are expanded below for offline tests.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from infrahub_sdk.schema import NodeSchema

from infrahub_sync import SyncInstance
from infrahub_sync.utils import render_adapter

DIRECTORY = Path(__file__).resolve().parent


def materialized_schema() -> dict[str, NodeSchema]:
    """Return only the mapped schema surface needed by the generator templates."""
    raw = yaml.safe_load((DIRECTORY / "schema.yml").read_text())
    namespace = {
        "name": "Namespace", "namespace": "Ipam", "inherit_from": ["BuiltinIPNamespace"],
        "attributes": [{"name": "name", "kind": "Text", "optional": False}],
    }
    nodes = [namespace, *raw["nodes"]]
    for node in nodes:
        if "BuiltinIPPrefix" in node.get("inherit_from", []):
            node["attributes"] += [
                {"name": "prefix", "kind": "IPNetwork", "optional": False},
                {"name": "member_type", "kind": "Text", "optional": False},
            ]
        if "BuiltinIPAddress" in node.get("inherit_from", []):
            node["attributes"].append({"name": "address", "kind": "IPHost", "optional": False})
        if {"BuiltinIPPrefix", "BuiltinIPAddress"} & set(node.get("inherit_from", [])):
            node.setdefault("relationships", []).append({"name": "ip_namespace", "peer": "IpamNamespace", "cardinality": "one", "optional": False})
    result = [NodeSchema.model_validate(node) for node in nodes]
    return {node.kind: node for node in result}


def render() -> None:
    """Generate both adapters through the same templates as the CLI, offline."""
    config = SyncInstance.model_validate({**yaml.safe_load((DIRECTORY / "config.yml").read_text()), "directory": str(DIRECTORY)})
    render_adapter(sync_instance=config, schema=materialized_schema())


if __name__ == "__main__":
    render()
