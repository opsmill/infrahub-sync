"""Full reads of an Infrahub kind: exact field selection, parallel pages and page size, on both sides."""

from __future__ import annotations

import ast
from inspect import signature
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.schema.main import NodeSchemaAPI

import infrahub_sync.adapters.infrahub as infrahub_module
from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters.infrahub import InfrahubAdapter, InfrahubModel
from infrahub_sync.configuration.capabilities import (
    _normalized_schema_snapshot,  # noqa: PLC2701 -- use the worker's schema projection
)
from infrahub_sync.runtime_schema.domain import normalize_destination_schema
from infrahub_sync.runtime_schema.models import build_runtime_models
from infrahub_sync.runtime_schema.worker import bind_runtime_models

pytestmark = pytest.mark.skipif(
    "only" not in signature(InfrahubClientSync.all).parameters, reason="SDK predates exact field selection"
)

DATASET = Path(__file__).resolve().parents[2] / "development/bench/datasets/peer-rescue"
MAPPING = [
    ("BenchDevice", ["name"], ["name", "bundles"]),
    ("BenchBundle", ["device", "name"], ["device", "name", "members"]),
    ("BenchMember", ["name"], ["name", "bundle"]),
]
KINDS = [kind for kind, _, _ in MAPPING]


def _adapter(role: str, settings: dict[str, Any] | None = None, *, limit: int = 8) -> InfrahubAdapter:
    schemas = [
        NodeSchemaAPI.model_validate(row) for row in yaml.safe_load((DATASET / "schema.yml").read_text())["nodes"]
    ]
    client = InfrahubClientSync(
        address="http://localhost", config=Config(api_token=None, max_concurrent_execution=limit)
    )
    adapter_config = SyncAdapter(
        name="infrahub", settings={"url": "http://localhost", "token": "unused", **(settings or {})}
    )
    other = SyncAdapter(name="netbox")
    config = SyncConfig(
        name="full-reads",
        source=adapter_config if role == "source" else other,
        destination=adapter_config if role == "destination" else other,
        schema_mapping=[
            SchemaMappingModel(
                name=kind,
                mapping=kind,
                identifiers=identifiers,
                fields=[SchemaMappingField(name=name, mapping=name) for name in fields],
            )
            for kind, identifiers, fields in MAPPING
        ],
    )
    with (
        patch("infrahub_sync.adapters.infrahub.InfrahubClientSync", return_value=client),
        patch.object(client.schema, "all", return_value={schema.kind: schema for schema in schemas}),
    ):
        adapter = InfrahubAdapter(target=role, adapter=adapter_config, config=config)
    snapshot = normalize_destination_schema(_normalized_schema_snapshot(adapter.schema))
    bind_runtime_models(
        adapter, build_runtime_models(snapshot=snapshot, configuration=adapter.config, model_base=InfrahubModel)
    )
    return adapter


def _read(adapter: InfrahubAdapter, kind: str) -> dict[str, Any]:
    """Run the full read of `kind` and return the keywords of its one `client.all` call and the page size."""
    seen: dict[str, Any] = {}

    def fetch(**keywords: Any) -> list[Any]:  # noqa: ANN401 -- the keywords of the SDK
        seen.update(keywords, page_size=adapter.client.pagination_size, readers=adapter.client.max_concurrent_execution)
        return []

    with patch.object(adapter.client, "all", side_effect=fetch):
        adapter.model_loader(kind, getattr(adapter, kind))
    return seen


@pytest.mark.parametrize("role", ["source", "destination"])
@pytest.mark.parametrize("kind", KINDS)
def test_every_full_read_selects_its_fields_and_reads_pages_in_parallel_by_default(role: str, kind: str) -> None:
    adapter = _adapter(role)

    read = _read(adapter, kind)

    assert read["only"]
    assert "include" not in read
    assert read["parallel"] is True
    assert read["page_size"] == 500
    assert read["readers"] == 4


def test_the_source_reads_only_the_fields_the_mapping_converts() -> None:
    """Filters and transforms run on the converted record, so the source needs no other field."""
    read = _read(_adapter("source"), "BenchMember")

    assert read["only"] == ["name", "bundle"]


@pytest.mark.parametrize("role", ["source", "destination"])
def test_a_page_size_setting_applies_to_the_full_read_only(role: str) -> None:
    adapter = _adapter(role, {"pagination_size": 120})
    before = adapter.client.pagination_size

    read = _read(adapter, "BenchDevice")

    assert read["page_size"] == 120
    assert adapter.client.pagination_size == before


@pytest.mark.parametrize(
    ("settings", "limit"),
    [({"parallel_reads": False}, 8), ({}, 1)],
    ids=["turned-off", "one-reader"],
)
@pytest.mark.parametrize("role", ["source", "destination"])
def test_parallel_pages_can_be_turned_off(role: str, settings: dict[str, Any], limit: int) -> None:
    adapter = _adapter(role, settings, limit=limit)

    read = _read(adapter, "BenchMember")

    assert read.get("parallel", False) is False


def test_the_deprecated_kind_list_no_longer_limits_parallel_pages() -> None:
    adapter = _adapter("destination", {"parallel_read_kinds": ["BenchMember"]})

    assert _read(adapter, "BenchDevice")["parallel"] is True


@pytest.mark.parametrize("limit", [2, 8])
def test_the_number_of_page_readers_is_capped_at_four_during_the_read_only(limit: int) -> None:
    adapter = _adapter("source", limit=limit)

    assert _read(adapter, "BenchDevice")["readers"] == min(limit, 4)
    assert adapter.client.max_concurrent_execution == limit


@pytest.mark.parametrize("role", ["source", "destination"])
def test_no_read_combines_parallel_pages_with_a_limit_or_an_offset(role: str) -> None:
    """opsmill/infrahub-sdk-python#1583: a parallel read with `limit` or `offset` returns wrong pages."""
    adapter = _adapter(role)
    calls: list[dict[str, Any]] = []

    def record(**keywords: Any) -> list[Any]:  # noqa: ANN401 -- the keywords of the SDK
        calls.append(keywords)
        return []

    with (
        patch.object(adapter.client, "all", side_effect=record),
        patch.object(adapter.client, "filters", side_effect=record),
        patch.object(adapter, "top_level", KINDS),
    ):
        adapter.load()
        list(adapter.list_existing_ids("BenchDevice"))

    assert calls
    parallel = [call for call in calls if call.get("parallel")]
    assert parallel
    assert all(call.get("limit") is None and call.get("offset") is None for call in parallel)


def test_one_function_of_the_adapter_asks_for_parallel_pages_and_it_takes_no_limit() -> None:
    """Every `parallel` keyword goes through the full read, which accepts no `limit` and no `offset`."""
    tree = ast.parse(Path(infrahub_module.__file__).read_text(encoding="utf-8"))
    setters = {
        function.name
        for function in ast.walk(tree)
        if isinstance(function, ast.FunctionDef)
        for node in ast.walk(function)
        if (isinstance(node, ast.keyword) and node.arg == "parallel")
        or (isinstance(node, ast.Constant) and node.value == "parallel")
    }
    assert setters == {"_read_all_nodes"}
    parameters = signature(InfrahubAdapter._read_all_nodes).parameters
    assert "limit" not in parameters
    assert "offset" not in parameters
