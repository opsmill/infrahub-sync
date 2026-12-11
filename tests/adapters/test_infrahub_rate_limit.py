"""Tests for the retry of requests that Infrahub sheds with HTTP 429.

infrahub-sdk retries a request that receives HTTP 429; the Infrahub adapter only configures how
many times and how long. The SDK tests below send requests through a fake requester, so they
check the behavior of the SDK version the sync pins with the configuration the adapter builds.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import httpx
import pytest
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.exceptions import GraphQLError, RateLimitError

from infrahub_sync import SyncAdapter, SyncConfig
from infrahub_sync.adapters import infrahub as infrahub_adapter
from infrahub_sync.adapters.infrahub import InfrahubAdapter
from infrahub_sync.adapters.infrahub_rate_limit import DEFAULT_RATE_LIMIT_MAX_RETRIES, rate_limit_config
from tests.adapters.test_infrahub_parallel_reads import _FakeClient

if TYPE_CHECKING:
    from infrahub_sdk.types import HTTPMethod

ADDRESS = "http://infrahub.test"
QUERY = "query { InfraSite { count } }"
MUTATION = 'mutation { InfraSiteUpsert(data: {name: {value: "a"}}) { ok } }'
SHED_BODY = {
    "data": None,
    "errors": [{"message": "Server is shedding load; retry later.", "extensions": {"code": 429}}],
}
RATE_LIMIT_ENV = (
    "INFRAHUB_RATE_LIMIT_RETRY_ENABLED",
    "INFRAHUB_RATE_LIMIT_MAX_RETRIES",
    "INFRAHUB_RATE_LIMIT_BACKOFF_BASE",
    "INFRAHUB_RATE_LIMIT_BACKOFF_MAX",
)


@pytest.fixture(autouse=True)
def _no_rate_limit_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in RATE_LIMIT_ENV:
        monkeypatch.delenv(name, raising=False)


class _Requester:
    """Fake SDK requester that answers with the given responses in order and records each send."""

    def __init__(self, responses: list[tuple[int, dict[str, str], dict[str, Any]]]) -> None:
        self.responses = responses
        self.sent: list[str] = []

    def __call__(
        self,
        url: str,
        method: HTTPMethod,
        headers: dict[str, Any],
        timeout: int,
        payload: dict | None = None,
    ) -> httpx.Response:
        del headers, timeout, payload  # the answer depends only on the order of the sends
        status, response_headers, body = self.responses[min(len(self.sent), len(self.responses) - 1)]
        self.sent.append(url)
        return httpx.Response(status, headers=response_headers, json=body, request=httpx.Request(method.value, url))


def _shed(retry_after: str | None = "1") -> tuple[int, dict[str, str], dict[str, Any]]:
    headers = {"X-Infrahub-Admission": "shed"}
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return 429, headers, SHED_BODY


OK = (200, {}, {"data": {"InfraSite": {"count": 1}}})


def _client(requester: _Requester, settings: dict[str, Any] | None = None) -> InfrahubClientSync:
    config = Config(
        api_token="test-token",  # noqa: S106 - a fake token for a fake requester
        sync_requester=requester,
        **rate_limit_config(settings or {}),
    )
    return InfrahubClientSync(address=ADDRESS, config=config)


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record the waits of the SDK's 429 retries instead of sleeping."""
    recorded: list[float] = []
    monkeypatch.setattr("infrahub_sdk.rate_limit.time.sleep", recorded.append)
    return recorded


def test_default_max_retries_is_30() -> None:
    assert rate_limit_config({}) == {"rate_limit_max_retries": DEFAULT_RATE_LIMIT_MAX_RETRIES}
    assert DEFAULT_RATE_LIMIT_MAX_RETRIES == 30


@pytest.mark.parametrize("env_name", ["INFRAHUB_RATE_LIMIT_MAX_RETRIES", "infrahub_rate_limit_max_retries"])
def test_environment_variable_replaces_the_default(monkeypatch: pytest.MonkeyPatch, env_name: str) -> None:
    monkeypatch.setenv(env_name, "4")

    assert "rate_limit_max_retries" not in rate_limit_config({})
    assert Config(**rate_limit_config({})).rate_limit_max_retries == 4


def test_setting_takes_precedence_over_environment_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFRAHUB_RATE_LIMIT_MAX_RETRIES", "4")

    assert rate_limit_config({"rate_limit_max_retries": 7})["rate_limit_max_retries"] == 7


def test_settings_map_to_sdk_fields() -> None:
    config = rate_limit_config(
        {
            "rate_limit_retry_enabled": False,
            "rate_limit_max_retries": 0,
            "rate_limit_backoff_base": 2,
            "rate_limit_backoff_max": 12.5,
        }
    )

    assert config == {
        "rate_limit_retry_enabled": False,
        "rate_limit_max_retries": 0,
        "rate_limit_backoff_base": 2.0,
        "rate_limit_backoff_max": 12.5,
    }


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("rate_limit_retry_enabled", "yes"),
        ("rate_limit_max_retries", -1),
        ("rate_limit_max_retries", True),
        ("rate_limit_max_retries", 1.5),
        ("rate_limit_backoff_base", 0),
        ("rate_limit_backoff_base", "1"),
        ("rate_limit_backoff_max", -2.0),
        ("rate_limit_backoff_max", float("inf")),
    ],
)
def test_invalid_setting_is_refused(name: str, value: object) -> None:
    with pytest.raises(ValueError, match=name):
        rate_limit_config({name: value})


@pytest.mark.parametrize("query", [QUERY, MUTATION], ids=["query", "mutation"])
def test_shed_request_is_sent_again(query: str, sleeps: list[float]) -> None:
    requester = _Requester([_shed(), OK])

    data = _client(requester).execute_graphql(query=query)

    assert data == {"InfraSite": {"count": 1}}
    assert len(requester.sent) == 2
    assert len(sleeps) == 1


def test_each_retry_logs_a_warning_with_the_url_and_no_token(
    sleeps: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    requester = _Requester([_shed(), _shed(), OK])

    with caplog.at_level(logging.WARNING, logger="infrahub_sdk"):
        _client(requester).execute_graphql(query=QUERY)

    messages = [record.getMessage() for record in caplog.records if record.name == "infrahub_sdk"]
    assert len(messages) == 2
    assert all(ADDRESS in message and "HTTP 429" in message for message in messages)
    assert "retry 1 " in messages[0]
    assert "retry 2 " in messages[1]
    assert not any("test-token" in message for message in messages)
    assert len(sleeps) == 2


def test_retry_after_is_honoured(sleeps: list[float]) -> None:
    requester = _Requester([_shed("5"), _shed("10"), OK])

    _client(requester).execute_graphql(query=QUERY)

    assert sleeps == [5.0, 10.0]


def test_retry_after_is_clamped_to_backoff_max(sleeps: list[float]) -> None:
    requester = _Requester([_shed("30"), OK])

    _client(requester, {"rate_limit_backoff_max": 2}).execute_graphql(query=QUERY)

    assert sleeps == [2.0]


def test_backoff_without_retry_after_stays_under_its_ceiling(sleeps: list[float]) -> None:
    requester = _Requester([_shed(None), _shed(None), _shed(None), OK])

    _client(requester, {"rate_limit_backoff_base": 1}).execute_graphql(query=QUERY)

    assert len(sleeps) == 3
    assert all(0 <= delay <= ceiling for delay, ceiling in zip(sleeps, [1.0, 2.0, 4.0], strict=True))


def test_gives_up_after_max_retries(sleeps: list[float]) -> None:
    requester = _Requester([_shed()])

    with pytest.raises(RateLimitError):
        _client(requester, {"rate_limit_max_retries": 3}).execute_graphql(query=MUTATION)

    assert len(requester.sent) == 4
    assert len(sleeps) == 3


def test_disabled_retry_fails_on_the_first_429(sleeps: list[float]) -> None:
    requester = _Requester([_shed(), OK])

    with pytest.raises(GraphQLError):
        _client(requester, {"rate_limit_retry_enabled": False}).execute_graphql(query=QUERY)

    assert len(requester.sent) == 1
    assert sleeps == []


def test_other_errors_are_not_retried(sleeps: list[float]) -> None:
    body = {"data": None, "errors": [{"message": "boom", "extensions": {"code": 500}}]}
    requester = _Requester([(500, {}, body), OK])

    with pytest.raises(GraphQLError):
        _client(requester).execute_graphql(query=MUTATION)

    assert len(requester.sent) == 1
    assert sleeps == []


def _build_adapter(monkeypatch: pytest.MonkeyPatch, settings: dict[str, Any]) -> InfrahubAdapter:
    """Build an adapter through its constructor, with the SDK client replaced."""
    monkeypatch.setattr(infrahub_adapter, "InfrahubClientSync", _FakeClient)
    for name in ("INFRAHUB_PAGINATION_SIZE", "INFRAHUB_MAX_CONCURRENT_EXECUTION", "INFRAHUB_ADDRESS", "INFRAHUB_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("INFRAHUB_API_TOKEN", "test-token")
    adapter = SyncAdapter(name="infrahub", settings={"url": ADDRESS, **settings})
    config = SyncConfig(name="t", source=SyncAdapter(name="netbox"), destination=adapter, schema_mapping=[])
    return InfrahubAdapter(target="destination", adapter=adapter, config=config)


def test_adapter_passes_the_default_to_the_client(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _build_adapter(monkeypatch, {})

    assert adapter.client.config.rate_limit_max_retries == DEFAULT_RATE_LIMIT_MAX_RETRIES
    assert adapter.client.config.rate_limit_retry_enabled is True


def test_adapter_passes_its_settings_to_the_client(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _build_adapter(monkeypatch, {"rate_limit_max_retries": 5, "rate_limit_backoff_max": 20})

    assert adapter.client.config.rate_limit_max_retries == 5
    assert adapter.client.config.rate_limit_backoff_max == pytest.approx(20.0)
