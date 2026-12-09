"""Tests for the page size and the parallel page reads of the Infrahub adapter.

A full read of a kind fetches its pages in parallel, with a larger page size than the
SDK default. The SDK ignores `limit` and `offset` in a parallel read and fetches every
page (opsmill/infrahub-sdk-python#1583), so no read may combine them.
"""

from __future__ import annotations

import threading
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from diffsync import Adapter
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.schema import BranchSchema
from pydantic import ValidationError

from infrahub_sync import SyncAdapter, SyncConfig
from infrahub_sync.adapters import infrahub as infrahub_adapter
from infrahub_sync.adapters.infrahub import InfrahubAdapter
from infrahub_sync.cache.cursors import CursorState, CursorTier
from tests.adapters.test_infrahub_field_selection import SITE_SCHEMA, TARGETS, InfraDevice, InfraSite, _adapter


class _FakeClient:
    """Stand-in for `InfrahubClientSync` that records its configuration and sends no request."""

    def __init__(self, address: str, config: Config) -> None:
        self.address = address
        self.config = config
        self.pagination_size = config.pagination_size
        self.max_concurrent_execution = config.max_concurrent_execution
        self.schema = MagicMock()
        self.schema.all.return_value = {}

    @staticmethod
    def get(**_: Any) -> None:  # noqa: ANN401
        return None


def _build(monkeypatch: pytest.MonkeyPatch, settings: dict[str, Any]) -> InfrahubAdapter:
    """Build an adapter through its constructor, with the SDK client replaced."""
    monkeypatch.setattr(infrahub_adapter, "InfrahubClientSync", _FakeClient)
    for name in ("INFRAHUB_PAGINATION_SIZE", "INFRAHUB_MAX_CONCURRENT_EXECUTION", "INFRAHUB_ADDRESS", "INFRAHUB_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("INFRAHUB_API_TOKEN", "test-token")
    adapter = SyncAdapter(name="infrahub", settings={"url": "http://infrahub.test", **settings})
    config = SyncConfig(name="t", source=SyncAdapter(name="netbox"), destination=adapter, schema_mapping=[])
    return InfrahubAdapter(target="destination", adapter=adapter, config=config)


def test_default_page_size_is_500_with_parallel_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _build(monkeypatch, {})

    assert adapter.client.pagination_size == 500
    assert adapter.client.max_concurrent_execution == 5
    assert adapter.parallel_reads is True


def test_settings_set_the_page_size_and_the_concurrency(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _build(monkeypatch, {"pagination_size": 200, "max_concurrent_execution": 3})

    assert adapter.client.pagination_size == 200
    assert adapter.client.max_concurrent_execution == 3
    assert adapter.parallel_reads is True


def test_a_concurrency_of_one_reads_pages_in_sequence(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _build(monkeypatch, {"max_concurrent_execution": 1})

    assert adapter.parallel_reads is False


def test_the_sdk_environment_variables_apply_when_no_setting_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(infrahub_adapter, "InfrahubClientSync", _FakeClient)
    adapter_settings = SyncAdapter(name="infrahub", settings={"url": "http://infrahub.test"})
    config = SyncConfig(name="t", source=SyncAdapter(name="netbox"), destination=adapter_settings, schema_mapping=[])
    monkeypatch.setenv("INFRAHUB_API_TOKEN", "test-token")
    monkeypatch.setenv("INFRAHUB_PAGINATION_SIZE", "75")
    monkeypatch.setenv("INFRAHUB_MAX_CONCURRENT_EXECUTION", "1")

    adapter = InfrahubAdapter(target="destination", adapter=adapter_settings, config=config)

    assert adapter.client.pagination_size == 75
    assert adapter.parallel_reads is False


def test_a_setting_takes_precedence_over_the_sdk_environment_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(infrahub_adapter, "InfrahubClientSync", _FakeClient)
    adapter_settings = SyncAdapter(name="infrahub", settings={"url": "http://infrahub.test", "pagination_size": 300})
    config = SyncConfig(name="t", source=SyncAdapter(name="netbox"), destination=adapter_settings, schema_mapping=[])
    monkeypatch.setenv("INFRAHUB_API_TOKEN", "test-token")
    monkeypatch.setenv("INFRAHUB_PAGINATION_SIZE", "75")

    adapter = InfrahubAdapter(target="destination", adapter=adapter_settings, config=config)

    assert adapter.client.pagination_size == 300


def test_an_empty_sdk_environment_variable_is_left_for_the_sdk_to_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(infrahub_adapter, "InfrahubClientSync", _FakeClient)
    adapter_settings = SyncAdapter(name="infrahub", settings={"url": "http://infrahub.test"})
    config = SyncConfig(name="t", source=SyncAdapter(name="netbox"), destination=adapter_settings, schema_mapping=[])
    monkeypatch.setenv("INFRAHUB_API_TOKEN", "test-token")
    monkeypatch.setenv("INFRAHUB_PAGINATION_SIZE", "")

    with pytest.raises(ValidationError, match="pagination_size"):
        InfrahubAdapter(target="destination", adapter=adapter_settings, config=config)


@pytest.mark.parametrize("name", ["pagination_size", "max_concurrent_execution"])
@pytest.mark.parametrize("value", [0, -1, "500", 2.5, True])
def test_an_invalid_setting_is_refused(monkeypatch: pytest.MonkeyPatch, name: str, value: Any) -> None:  # noqa: ANN401
    with pytest.raises(ValueError, match=f"'{name}' must be an integer of at least 1"):
        _build(monkeypatch, {name: value})


def test_parallel_reads_are_off_when_the_sdk_lacks_them(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(infrahub_adapter, "_SDK_SUPPORTS_PARALLEL", False)

    adapter = _build(monkeypatch, {})

    assert adapter.parallel_reads is False


@TARGETS
def test_model_loader_reads_pages_in_parallel(target: str) -> None:
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter(target, client)
    adapter.parallel_reads = True

    adapter.model_loader("InfraDevice", InfraDevice)

    client.all.assert_called_once_with(
        kind="InfraDevice",
        populate_store=True,
        only=["name", "serial", "site"],
        prefetch_relationships=True,
        parallel=True,
    )


@TARGETS
def test_model_loader_reads_pages_in_parallel_with_include_when_the_sdk_lacks_only(
    monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    monkeypatch.setattr(infrahub_adapter, "_SDK_SUPPORTS_ONLY", False)
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter(target, client)
    adapter.parallel_reads = True

    adapter.model_loader("InfraDevice", InfraDevice)

    client.all.assert_called_once_with(
        kind="InfraDevice", populate_store=True, include=["serial", "site"], parallel=True
    )


@TARGETS
def test_model_loader_reads_pages_in_sequence_when_parallel_reads_are_off(target: str) -> None:
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter(target, client)
    adapter.parallel_reads = False

    adapter.model_loader("InfraDevice", InfraDevice)

    assert "parallel" not in client.all.call_args.kwargs


def test_list_existing_ids_reads_pages_in_parallel() -> None:
    client = MagicMock()
    client.all.return_value = []
    adapter = _adapter("destination", client)
    adapter.parallel_reads = True

    assert not list(adapter.list_existing_ids("InfraDevice"))

    client.all.assert_called_once_with(kind="InfraDevice", include=["name"], populate_store=False, parallel=True)


@TARGETS
def test_no_parallel_read_carries_limit_or_offset(target: str) -> None:
    """Guard for opsmill/infrahub-sdk-python#1583: a parallel read ignores `limit` and `offset`."""
    client = MagicMock()
    client.all.return_value = []
    client.filters.return_value = []
    adapter = _adapter(target, client)
    adapter.parallel_reads = True

    adapter.model_loader("InfraDevice", InfraDevice)
    list(adapter.list_existing_ids("InfraDevice"))
    list(
        adapter.list_changed_since("InfraDevice", CursorState(tier=CursorTier.TIMESTAMP, value="2026-01-01T00:00:00Z"))
    )

    calls = [*client.all.call_args_list, *client.filters.call_args_list]
    parallel_calls = [call for call in calls if call.kwargs.get("parallel")]
    assert parallel_calls, "expected at least one parallel read"
    for call in parallel_calls:
        assert "limit" not in call.kwargs
        assert "offset" not in call.kwargs


def test_a_parallel_read_with_limit_or_offset_is_refused() -> None:
    adapter = _adapter("destination", MagicMock())
    adapter.parallel_reads = True

    with pytest.raises(ValueError, match="limit"):
        adapter._read_all(kind="InfraDevice", limit=10)


@pytest.mark.parametrize("name", ["infrahub_pagination_size", "Infrahub_Pagination_Size"])
def test_the_sdk_page_size_variable_is_matched_without_regard_to_case(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The SDK reads its environment variables without regard to case, so the adapter does too."""
    monkeypatch.setattr(infrahub_adapter, "InfrahubClientSync", _FakeClient)
    adapter_settings = SyncAdapter(name="infrahub", settings={"url": "http://infrahub.test"})
    config = SyncConfig(name="t", source=SyncAdapter(name="netbox"), destination=adapter_settings, schema_mapping=[])
    monkeypatch.delenv("INFRAHUB_PAGINATION_SIZE", raising=False)
    monkeypatch.setenv("INFRAHUB_API_TOKEN", "test-token")
    monkeypatch.setenv(name, "75")

    adapter = InfrahubAdapter(target="destination", adapter=adapter_settings, config=config)

    assert adapter.client.pagination_size == 75


SITE_COUNT = 7
PAGE_SIZE = 2


class _GraphQLPages:
    """Answer the SDK's GraphQL reads of `InfraSite` one page at a time, as Infrahub would."""

    def __init__(self) -> None:
        self.pages: list[tuple[int, int]] = []
        self.lock = threading.Lock()

    def __call__(  # pylint: disable=too-many-positional-arguments  # matches the SDK's SyncRequester
        self,
        url: str,
        method: str,
        headers: dict[str, Any],
        timeout: int,
        payload: dict | None = None,
    ) -> httpx.Response:
        del headers, timeout  # The requester protocol passes them; these answers do not use them.
        variables = (payload or {}).get("variables") or {}
        offset, limit = variables.get("offset"), variables.get("limit")
        edges = []
        if offset is not None and limit is not None:
            with self.lock:
                self.pages.append((offset, limit))
            edges = [
                {
                    "node": {
                        "id": f"site-{index}",
                        "__typename": "InfraSite",
                        "display_label": f"site-{index}",
                        "name": {"value": f"site-{index}"},
                    }
                }
                for index in range(offset, min(offset + limit, SITE_COUNT))
            ]
        body = {"data": {"InfraSite": {"count": SITE_COUNT, "edges": edges}}}
        return httpx.Response(200, json=body, request=httpx.Request(method, url))


@TARGETS
@pytest.mark.parametrize("parallel", [True, False], ids=["parallel", "sequential"])
@pytest.mark.parametrize("sdk_supports_only", [True, False], ids=["only", "include"])
def test_model_loader_loads_the_records_of_every_page(
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    parallel: bool,  # noqa: FBT001
    sdk_supports_only: bool,  # noqa: FBT001
) -> None:
    """Run the real SDK against paged GraphQL answers and check that no page is lost."""
    monkeypatch.setattr(infrahub_adapter, "_SDK_SUPPORTS_ONLY", sdk_supports_only)
    pages = _GraphQLPages()
    client = InfrahubClientSync(
        address="http://infrahub.test",
        config=Config(
            sync_requester=pages,
            pagination_size=PAGE_SIZE,
            max_concurrent_execution=3,
        ),
    )
    client.schema.set_cache(BranchSchema(hash="test", nodes={"InfraSite": SITE_SCHEMA}), branch="main")
    adapter = _adapter(target, client)
    Adapter.__init__(adapter)  # noqa: PLC2801  # pylint: disable=non-parent-init-called
    adapter.parallel_reads = parallel

    adapter.model_loader("InfraSite", InfraSite)

    assert sorted(item.get_unique_id() for item in adapter.get_all("InfraSite")) == [
        f"site-{i}" for i in range(SITE_COUNT)
    ]
    assert sorted(pages.pages) == [(offset, PAGE_SIZE) for offset in range(0, SITE_COUNT, PAGE_SIZE)]
