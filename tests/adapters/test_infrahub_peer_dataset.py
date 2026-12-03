"""Resolve a shared projected peer against the portable peer-rescue demo inventory."""

from __future__ import annotations

from collections import Counter
from inspect import signature
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.node import InfrahubNodeSync
from infrahub_sdk.schema import RelationshipKind
from infrahub_sdk.schema.main import NodeSchemaAPI

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters.infrahub import InfrahubAdapter, InfrahubModel
from infrahub_sync.configuration.capabilities import (
    _normalized_schema_snapshot,  # noqa: PLC2701 -- use the worker's schema projection
)
from infrahub_sync.runtime_schema.domain import normalize_destination_schema
from infrahub_sync.runtime_schema.models import build_runtime_models
from infrahub_sync.runtime_schema.worker import bind_runtime_models

DATASET = Path(__file__).resolve().parents[2] / "development/bench/datasets/peer-rescue"


def _adapter(
    *, parallel_kinds: tuple[str, ...] = (), limit: int = 5, member_component: bool = False
) -> InfrahubAdapter:
    schemas = [
        NodeSchemaAPI.model_validate(row) for row in yaml.safe_load((DATASET / "schema.yml").read_text())["nodes"]
    ]
    if member_component:
        member = next(schema for schema in schemas if schema.kind == "BenchMember")
        member.get_relationship(name="bundle").kind = RelationshipKind.COMPONENT
    client = InfrahubClientSync(
        address="http://localhost", config=Config(api_token=None, max_concurrent_execution=limit)
    )
    config = SyncConfig(
        name="peer-rescue",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(
            name="infrahub",
            settings={"url": "http://localhost", "token": "unused", "parallel_read_kinds": list(parallel_kinds)},
        ),
        schema_mapping=[
            SchemaMappingModel(
                name=kind,
                mapping=kind,
                identifiers=identifiers,
                fields=[SchemaMappingField(name=name, mapping=name) for name in fields],
            )
            for kind, identifiers, fields in [
                ("BenchDevice", ["name"], ["name", "bundles"]),
                ("BenchBundle", ["device", "name"], ["device", "name", "members"]),
                ("BenchMember", ["name"], ["name", "bundle"]),
            ]
        ],
    )
    with (
        patch("infrahub_sync.adapters.infrahub.InfrahubClientSync", return_value=client),
        patch.object(client.schema, "all", return_value={schema.kind: schema for schema in schemas}),
    ):
        adapter = InfrahubAdapter(target="destination", adapter=config.destination, config=config)
    snapshot = normalize_destination_schema(_normalized_schema_snapshot(adapter.schema))
    bind_runtime_models(
        adapter, build_runtime_models(snapshot=snapshot, configuration=adapter.config, model_base=InfrahubModel)
    )
    return adapter


def _peer(kind: str, node_id: str) -> dict:
    return {"node": {"id": node_id, "__typename": kind, "display_label": node_id}}


@pytest.mark.skipif("only" not in signature(InfrahubClientSync.all).parameters, reason="SDK predates projected nodes")
@pytest.mark.parametrize(
    ("kind", "limit", "parallel"), [("BenchMember", 8, True), ("BenchBundle", 4, False), ("BenchMember", 1, False)]
)
def test_only_selected_full_reads_use_parallel_pages(kind: str, limit: int, *, parallel: bool) -> None:
    adapter = _adapter(parallel_kinds=("BenchMember",), limit=limit)
    assert adapter.client.max_concurrent_execution == min(limit, 4)
    with patch.object(adapter.client, "all", return_value=[]) as fetch:
        adapter.model_loader(kind, getattr(adapter, kind))
    assert fetch.call_args.kwargs.get("parallel", False) is parallel


@pytest.mark.skipif("only" not in signature(InfrahubClientSync.all).parameters, reason="SDK predates projected nodes")
@pytest.mark.parametrize("missing_device", [False, True], ids=["warm-identities", "rescue-once-per-bundle"])
@pytest.mark.parametrize("member_component", [False, True], ids=["attribute", "component"])
def test_projected_lag_members_resolve_to_their_own_device(*, missing_device: bool, member_component: bool) -> None:
    """An omitted required serial or reverse edge costs no fetch; a missing identifier costs one."""
    adapter = _adapter(member_component=member_component)
    adapter.metadata_read = member_component
    client = adapter.client
    objects = {
        doc["spec"]["kind"]: doc["spec"]["data"] for doc in yaml.safe_load_all((DATASET / "objects.yml").read_text())
    }
    full_bundles = {}
    rows = {kind: [] for kind in objects}
    for device in objects["BenchDevice"]:
        rows["BenchDevice"].append({**_peer("BenchDevice", device["name"])["node"], "name": {"value": device["name"]}})
    for bundle in objects["BenchBundle"]:
        bundle_id = f"{bundle['device']}/{bundle['name']}"
        full = {
            **_peer("BenchBundle", bundle_id)["node"],
            "name": {"value": bundle["name"]},
            "device": _peer("BenchDevice", bundle["device"]),
        }
        full_bundles[bundle_id] = full
        rows["BenchBundle"].append({k: v for k, v in full.items() if not (missing_device and k == "device")})
    for member in objects["BenchMember"]:
        rows["BenchMember"].append(
            {
                **_peer("BenchMember", member["name"])["node"],
                "name": {"value": member["name"]},
                "bundle": _peer("BenchBundle", "/".join(member["bundle"])),
            }
        )

    def response(*, operation_name: str, query: str, **_kwargs: object) -> dict:
        kind = operation_name.removeprefix("All_")
        selected = rows[kind]
        if kind == "BenchMember" and "bundle {" not in query:
            selected = [{key: value for key, value in row.items() if key != "bundle"} for row in selected]
        return {kind: {"count": len(selected), "edges": [{"node": node} for node in selected]}}

    def hydrate(*, kind: str, id: str, only: list[str], populate_store: bool) -> InfrahubNodeSync:  # noqa: A002 -- match SDK keywords
        assert kind == "BenchBundle"
        assert set(only) == {"device", "name"}
        assert not populate_store
        return InfrahubNodeSync.from_graphql(
            client=client, branch="main", schema=adapter.schema[kind], data={"node": full_bundles[id]}
        )

    with (
        patch.object(adapter, "top_level", ["BenchMember"]),
        patch.object(client.schema, "get", side_effect=lambda kind, **_: adapter.schema[kind]),
        patch.object(client, "execute_graphql", side_effect=response),
        patch.object(client, "get", side_effect=hydrate) as rescue,
        patch.object(client, "all", wraps=client.all) as list_nodes,
    ):
        projection: dict[str, Any] = {"only": ["name"]}
        devices = client.all(kind="BenchDevice", **projection)
        assert all(getattr(device.serial, "is_loaded", None) is False for device in devices)
        projection["only"] = ["name"] if missing_device else ["name", "device"]
        client.all(kind="BenchBundle", **projection)
        adapter.load()

    assert list_nodes.call_args.kwargs["only"] == ["name", "bundle"]
    identities = {item.get_unique_id(): item.model_dump()["bundle"] for item in adapter.get_all("BenchMember")}
    expected = {item["name"]: "__".join(item["bundle"]) for item in objects["BenchMember"]}
    assert identities == expected
    assert len(set(identities.values())) == 2
    if member_component:
        assert all((name, "bundle") in adapter.last_changes for name in expected)
    assert Counter(call.kwargs["id"] for call in rescue.call_args_list) == (
        Counter(full_bundles.keys()) if missing_device else {}
    )


@pytest.mark.skipif("only" not in signature(InfrahubClientSync.all).parameters, reason="SDK predates projected nodes")
def test_cold_store_reads_distinct_device_peers_in_bulk() -> None:
    adapter = _adapter()
    devices = ["leaf-a", "leaf-b", "leaf-c"]
    rows = {
        "BenchDevice": [{**_peer("BenchDevice", device)["node"], "name": {"value": device}} for device in devices],
        "BenchBundle": [
            {
                **_peer("BenchBundle", f"{device}/Po1")["node"],
                "name": {"value": "Po1"},
                "device": _peer("BenchDevice", device),
                "members": {"edges": [], "count": 0},
            }
            for device in devices
        ],
    }

    def response(*, operation_name: str, query: str, **_kwargs: object) -> dict:
        operation, kind = operation_name.split("_", maxsplit=1)
        selected = rows[kind]
        if operation != "All":
            selected = [row for row in selected if f'"{row["id"]}"' in query]
        return {kind: {"count": len(selected), "edges": [{"node": node} for node in selected]}}

    with (
        patch.object(adapter, "top_level", ["BenchBundle"]),
        patch.object(adapter.client.schema, "get", side_effect=lambda kind, **_: adapter.schema[kind]),
        patch.object(adapter.client, "execute_graphql", side_effect=response) as request,
    ):
        adapter.load()

    assert {item.get_unique_id() for item in adapter.get_all("BenchBundle")} == {f"{device}__Po1" for device in devices}
    assert request.call_count == 2
