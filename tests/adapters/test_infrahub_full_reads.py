"""Full reads of an Infrahub kind: exact field selection, parallel pages and page size, on both sides."""

from __future__ import annotations

import ast
import re
from inspect import signature
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.exceptions import FieldNotLoadedError
from infrahub_sdk.node import InfrahubNodeSync
from infrahub_sdk.schema import BranchSchema, MainSchemaTypesAPI
from infrahub_sdk.schema.main import GenericSchemaAPI, NodeSchemaAPI
from pydantic import ValidationError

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
    """Run the full read of `kind` and return the keywords of its one `client.all` call."""
    seen: dict[str, Any] = {}

    def fetch(**keywords: Any) -> list[Any]:  # noqa: ANN401 -- the keywords of the SDK
        seen.update(keywords)
        return []

    with patch.object(adapter.client, "all", side_effect=fetch):
        adapter.model_loader(kind, getattr(adapter, kind))
    return seen


class _ConfigClient:
    """The SDK client the constructor builds, holding the page settings of its `Config`."""

    def __init__(self, address: str, config: Config) -> None:
        self.address = address
        self.pagination_size = config.pagination_size
        self.max_concurrent_execution = config.max_concurrent_execution
        self.schema = SimpleNamespace(all=lambda **_: {})


def _configured(monkeypatch: pytest.MonkeyPatch, settings: dict[str, Any], **environment: str) -> InfrahubAdapter:
    """Build an adapter through its constructor and the SDK `Config`, with the given SDK variables."""
    monkeypatch.setattr(infrahub_module, "InfrahubClientSync", _ConfigClient)
    for name in ("INFRAHUB_PAGINATION_SIZE", "INFRAHUB_MAX_CONCURRENT_EXECUTION"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    adapter_config = SyncAdapter(
        name="infrahub", settings={"url": "http://infrahub.test", "token": "unused", **settings}
    )
    config = SyncConfig(name="t", source=SyncAdapter(name="netbox"), destination=adapter_config, schema_mapping=[])
    return InfrahubAdapter(target="destination", adapter=adapter_config, config=config)


def test_the_default_page_size_is_500_with_five_pages_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _configured(monkeypatch, {})

    assert (adapter.client.pagination_size, adapter.client.max_concurrent_execution) == (500, 5)
    assert adapter.parallel_reads is True


def test_settings_set_the_page_size_and_the_concurrency(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _configured(monkeypatch, {"pagination_size": 200, "max_concurrent_execution": 8})

    assert (adapter.client.pagination_size, adapter.client.max_concurrent_execution) == (200, 8)


def test_a_concurrency_of_one_reads_pages_in_sequence(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _configured(monkeypatch, {"max_concurrent_execution": 1}).parallel_reads is False


def test_the_sdk_variables_apply_when_no_setting_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _configured(monkeypatch, {}, INFRAHUB_PAGINATION_SIZE="75", INFRAHUB_MAX_CONCURRENT_EXECUTION="1")

    assert adapter.client.pagination_size == 75
    assert adapter.parallel_reads is False


def test_a_setting_takes_precedence_over_the_sdk_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _configured(
        monkeypatch,
        {"pagination_size": 300, "max_concurrent_execution": 2},
        INFRAHUB_PAGINATION_SIZE="75",
        INFRAHUB_MAX_CONCURRENT_EXECUTION="9",
    )

    assert (adapter.client.pagination_size, adapter.client.max_concurrent_execution) == (300, 2)


def test_an_empty_page_size_variable_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError, match="pagination_size"):
        _configured(monkeypatch, {}, INFRAHUB_PAGINATION_SIZE="")


@pytest.mark.parametrize("name", ["pagination_size", "max_concurrent_execution"])
@pytest.mark.parametrize("value", [0, -1, "500", 2.5, True])
def test_an_invalid_setting_is_refused(monkeypatch: pytest.MonkeyPatch, name: str, value: object) -> None:
    with pytest.raises(ValueError, match=f"'{name}' must be an integer of at least 1"):
        _configured(monkeypatch, {name: value})


def test_parallel_reads_are_off_when_the_sdk_lacks_them(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(infrahub_module, "_SDK_SUPPORTS_PARALLEL", False)

    assert _configured(monkeypatch, {}).parallel_reads is False


@pytest.mark.parametrize("role", ["source", "destination"])
@pytest.mark.parametrize("kind", KINDS)
def test_every_full_read_selects_its_fields_and_reads_pages_in_parallel(role: str, kind: str) -> None:
    read = _read(_adapter(role), kind)

    assert read["only"]
    assert "include" not in read
    assert read["parallel"] is True


def test_a_destination_is_read_without_the_ordering_of_its_schema() -> None:
    order = _read(_adapter("destination"), "BenchDevice")["order"]

    assert order.disable is True


def test_a_source_keeps_the_ordering_of_its_schema() -> None:
    assert "order" not in _read(_adapter("source"), "BenchDevice")


def test_the_source_reads_only_the_fields_the_mapping_converts() -> None:
    """Filters and transforms run on the converted record, so the source needs no other field."""
    assert _read(_adapter("source"), "BenchMember")["only"] == ["name", "bundle"]


@pytest.mark.parametrize("role", ["source", "destination"])
def test_a_concurrency_of_one_reads_every_full_read_in_sequence(role: str) -> None:
    assert "parallel" not in _read(_adapter(role, limit=1), "BenchMember")


def test_the_deprecated_kind_list_no_longer_limits_parallel_pages() -> None:
    adapter = _adapter("destination", {"parallel_read_kinds": ["BenchMember"]})

    assert _read(adapter, "BenchDevice")["parallel"] is True


def test_the_id_scan_of_the_incremental_cache_reads_pages_in_parallel() -> None:
    adapter = _adapter("source")

    with patch.object(adapter.client, "all", return_value=[]) as fetch:
        list(adapter.list_existing_ids("BenchDevice"))

    assert fetch.call_args.kwargs["parallel"] is True


@pytest.mark.parametrize("role", ["source", "destination"])
def test_no_read_combines_parallel_pages_with_a_limit_or_an_offset(role: str) -> None:
    """opsmill/infrahub-sdk-python#1583: a parallel read with `limit` or `offset` reads every page."""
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

    parallel = [call for call in calls if call.get("parallel")]
    assert parallel
    assert all("limit" not in call and "offset" not in call for call in parallel)


@pytest.mark.parametrize("keyword", ["limit", "offset"])
def test_a_parallel_read_with_a_limit_or_an_offset_is_refused(keyword: str) -> None:
    adapter = _adapter("destination")

    with patch.object(adapter.client, "all") as fetch, pytest.raises(ValueError, match="limit or offset"):
        adapter._read_all("BenchDevice", **{keyword: 10})

    fetch.assert_not_called()


def test_only_the_full_read_asks_for_parallel_pages() -> None:
    """Every `parallel` keyword of the adapter goes through `_read_all`, which refuses `limit` and `offset`."""
    tree = ast.parse(Path(infrahub_module.__file__).read_text(encoding="utf-8"))
    setters = {
        function.name
        for function in ast.walk(tree)
        if isinstance(function, ast.FunctionDef)
        for node in ast.walk(function)
        if (isinstance(node, ast.keyword) and node.arg == "parallel")
        or (isinstance(node, ast.Constant) and node.value == "parallel")
    }
    assert setters == {"_read_all"}


_GENERIC_LOCATION = {
    "name": "GenericLocation",
    "namespace": "Infra",
    "attributes": [{"name": "description", "kind": "Text", "optional": True}],
    "used_by": ["InfraLocationSite"],
}
_LOCATION_SITE = {
    "name": "LocationSite",
    "namespace": "Infra",
    "inherit_from": ["InfraGenericLocation"],
    "attributes": [
        {"name": "description", "kind": "Text", "optional": True, "inherited": True},
        # Defined on the concrete kind only: a peer built from the generic's fields lacks it.
        {"name": "name", "kind": "Text"},
    ],
}
_LOCATED_DEVICE = {
    "name": "LocatedDevice",
    "namespace": "Infra",
    "attributes": [{"name": "name", "kind": "Text"}],
    "relationships": [{"name": "location", "peer": "InfraGenericLocation", "cardinality": "one", "optional": True}],
}


@pytest.mark.parametrize("stored", [False, True], ids=["missing-from-the-store", "stored-without-its-name"])
@pytest.mark.parametrize("role", ["source", "destination"])
def test_a_generic_peer_without_its_concrete_identifier_is_fetched_again(role: str, *, stored: bool) -> None:
    """A device read with `only` holds its location as a peer built from the generic's fields.

    The site's identifier, `name`, is defined on the concrete kind only, so the peer lacks it.
    The conversion must fetch the site again instead of failing on a field the read did not fetch.
    """
    schemas: dict[str, MainSchemaTypesAPI] = {
        "InfraGenericLocation": GenericSchemaAPI.model_validate(_GENERIC_LOCATION),
        "InfraLocationSite": NodeSchemaAPI.model_validate(_LOCATION_SITE),
        "InfraLocatedDevice": NodeSchemaAPI.model_validate(_LOCATED_DEVICE),
    }
    client = InfrahubClientSync(address="http://localhost", config=Config(api_token=None, max_concurrent_execution=1))
    client.schema.set_cache(BranchSchema(hash="test", nodes=schemas), branch="main")
    adapter_config = SyncAdapter(name="infrahub", settings={"url": "http://localhost", "token": "unused"})
    other = SyncAdapter(name="netbox")
    config = SyncConfig(
        name="generic-peer",
        source=adapter_config if role == "source" else other,
        destination=adapter_config if role == "destination" else other,
        schema_mapping=[
            SchemaMappingModel(
                name="InfraLocationSite",
                mapping="InfraLocationSite",
                identifiers=["name"],
                fields=[SchemaMappingField(name="name", mapping="name")],
            ),
            SchemaMappingModel(
                name="InfraLocatedDevice",
                mapping="InfraLocatedDevice",
                identifiers=["name"],
                fields=[
                    SchemaMappingField(name="name", mapping="name"),
                    SchemaMappingField(name="location", mapping="location", reference="InfraLocationSite"),
                ],
            ),
        ],
    )
    with (
        patch("infrahub_sync.adapters.infrahub.InfrahubClientSync", return_value=client),
        patch.object(client.schema, "all", return_value=schemas),
    ):
        adapter = InfrahubAdapter(target=role, adapter=adapter_config, config=config)
    snapshot = normalize_destination_schema(_normalized_schema_snapshot(adapter.schema))
    bind_runtime_models(
        adapter, build_runtime_models(snapshot=snapshot, configuration=adapter.config, model_base=InfrahubModel)
    )
    location = {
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
        "location": location,
    }

    site = {"id": "site-1", "__typename": "InfraLocationSite", "display_label": "paris", "name": {"value": "paris"}}

    def answer(*, query: str, **_: Any) -> dict[str, Any]:  # noqa: ANN401 -- the keywords of the SDK
        # A read of the device, then the read of its missing location by its concrete kind.
        if "InfraLocationSite" in query:
            return {"InfraLocationSite": {"count": 1, "edges": [{"node": site}]}}
        return {"InfraLocatedDevice": {"count": 1, "edges": [{"node": device}]}}

    def fetch_again(**keywords: Any) -> InfrahubNodeSync:  # noqa: ANN401 -- the keywords of the SDK
        node = InfrahubNodeSync(client=client, schema=schemas["InfraLocationSite"], data=site)
        client.store.set(node=node)
        assert keywords["id"] == "site-1"
        return node

    with (
        patch.object(client, "execute_graphql", side_effect=answer),
        patch.object(client, "get", side_effect=fetch_again) as fetch,
    ):
        if stored:
            # A read that selected the generic's fields only stored the site without `name`.
            without_name = {key: value for key, value in site.items() if key != "name"}
            with patch.dict(site, without_name, clear=True):
                client.all(kind="InfraLocationSite", only=["description"], populate_store=True)
            stored_site = client.store.get(key="site-1", kind="InfraLocationSite")
            with pytest.raises(FieldNotLoadedError):
                _ = stored_site.name.value  # ty: ignore[unresolved-attribute]  # an attribute of the site
        adapter.model_loader("InfraLocatedDevice", adapter.InfraLocatedDevice)  # ty: ignore[unresolved-attribute]
        fetched_again = [call.kwargs["id"] for call in fetch.call_args_list]

    (loaded,) = adapter.get_all("InfraLocatedDevice")
    assert loaded.get_attrs()["location"] == "paris"
    # Missing from the store, the site is read by its concrete kind with its name; stored
    # without its name, it is fetched again once.
    assert fetched_again == (["site-1"] if stored else [])


@pytest.mark.parametrize("name", ["infrahub_pagination_size", "Infrahub_Pagination_Size"])
def test_the_page_size_variable_is_found_in_any_letter_case_as_the_sdk_finds_it(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The SDK reads its variables in any letter case, so the adapter's default must yield to them too."""
    adapter = _configured(monkeypatch, {}, **{name: "75"})

    assert adapter.client.pagination_size == 75


def _paged_answers(kind: str, names: list[str]) -> Any:  # noqa: ANN401 -- the SDK's GraphQL stand-in
    """Answer each page query of `kind` with the nodes at its offset, and each count query with the total."""

    def answer(*, query: str, **_: Any) -> dict[str, Any]:  # noqa: ANN401 -- the keywords of the SDK
        offset = int(match.group(1)) if (match := re.search(r"offset: (\d+)", query)) else 0
        limit = int(match.group(1)) if (match := re.search(r"limit: (\d+)", query)) else len(names)
        page = [
            {
                "node": {
                    "id": f"{kind}-{name}",
                    "__typename": kind,
                    "display_label": name,
                    "name": {"value": name},
                    "bundles": {"count": 0, "edges": []},
                }
            }
            for name in names[offset : offset + limit]
        ]
        return {kind: {"count": len(names), "edges": page}}

    return answer


@pytest.mark.parametrize("readers", [1, 3], ids=["sequential", "parallel"])
@pytest.mark.parametrize("role", ["source", "destination"])
def test_a_full_read_through_the_sdk_returns_the_nodes_of_every_page(role: str, readers: int) -> None:
    """The real SDK reads seven pages of two nodes; no node of a later page may be lost."""
    adapter = _adapter(role, limit=readers)
    adapter.client.pagination_size = 2
    names = [f"device-{number:02d}" for number in range(13)]

    with (
        patch.object(adapter.client.schema, "get", side_effect=lambda kind, **_: adapter.schema[kind]),
        patch.object(adapter.client, "execute_graphql", side_effect=_paged_answers("BenchDevice", names)) as graphql,
    ):
        adapter.model_loader("BenchDevice", adapter.BenchDevice)  # ty: ignore[unresolved-attribute]

    assert sorted(item.get_unique_id() for item in adapter.get_all("BenchDevice")) == names
    pages = [call for call in graphql.call_args_list if "offset:" in call.kwargs["query"]]
    assert len(pages) == 7
    # Every page of a destination, and no page of a source, asks Infrahub not to order the nodes.
    unordered = [call for call in pages if re.search(r"disable:\s*true", call.kwargs["query"])]
    assert len(unordered) == (7 if role == "destination" else 0)
    # A parallel read counts the nodes first, in one more request.
    assert graphql.call_count == len(pages) + (1 if readers > 1 else 0)
