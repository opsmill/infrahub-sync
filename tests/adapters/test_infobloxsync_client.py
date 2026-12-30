"""Capture-backed transport tests and explicitly synthetic fault injections."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import cast
from unittest.mock import Mock

import pytest
import requests
import requests.certs

from infrahub_sync.adapters.infobloxsync_client import InfobloxClient, InfobloxError, InfobloxSettings

from .infobloxsync_fakes import BEHAVIOR, FakeSession, capture, response


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> InfobloxClient:
    monkeypatch.setenv("INFOBLOX_URL", "https://wapi.example.test")
    monkeypatch.setenv("INFOBLOX_USERNAME", "fixture-user")
    monkeypatch.setenv("INFOBLOX_PASSWORD", "fixture-password")
    result = InfobloxClient(InfobloxSettings(page_size=1))
    result.session = FakeSession()
    return result


def test_cookie_only_cursor_pages(client: InfobloxClient) -> None:
    rows = client.read("network", {"network", "network_view", "extattrs"}, {}, "Prefix/network")
    assert rows
    calls = cast("FakeSession", client.session).calls
    assert calls[0]["auth"] == ("fixture-user", "fixture-password")
    assert all(c["auth"] is None and set(c["params"]) == {"_page_id"} for c in calls[1:])
    assert all("_ref" not in c["params"].get("_return_fields", "").split(",") for c in calls)


def test_filtered_continuation_keeps_scope(client: InfobloxClient) -> None:
    rows = client.read("network", {"network", "network_view"}, {"network_view": "view-1"}, "Prefix/network")
    assert rows
    assert all(r["network_view"] == "view-1" for r in rows)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 502])
def test_basic_attempt_never_retried(client: InfobloxClient, status: int) -> None:
    cast("FakeSession", client.session).queued = [response({"status": status, "headers": {}, "body": {}})]
    with pytest.raises(InfobloxError):
        client.read("network", {"network"}, {}, "Prefix/network")
    assert len(cast("FakeSession", client.session).calls) == 1


@pytest.mark.parametrize("fault", [requests.Timeout, requests.ConnectionError, requests.exceptions.SSLError])
def test_initial_ambiguous_fault_stops(client: InfobloxClient, fault: type[Exception]) -> None:
    cast("FakeSession", client.session).queued = [fault("fixture-password")]
    with pytest.raises(InfobloxError, match="initial") as error:
        client.read("network", {"network"}, {}, "Prefix/network")
    assert "fixture-password" not in str(error.value)
    assert error.value.__suppress_context__
    assert len(cast("FakeSession", client.session).calls) == 1


def authenticate(client: InfobloxClient) -> None:
    client.read("networkview", {"name"}, {}, "Namespace")


@pytest.mark.parametrize("name", ["network_unknown_field.json", "s2_invalid_page_id.json"])
def test_capture_error_redaction(client: InfobloxClient, name: str) -> None:
    authenticate(client)
    cast("FakeSession", client.session).queued = [response(capture(name))]
    with pytest.raises(InfobloxError) as error:
        client.read("network", {"network"}, {}, "Prefix/network")
    message = str(error.value)
    assert "Prefix/network" in message
    assert "400" in message
    assert "fixture-page-" not in message
    if "unknown" in name:
        assert "probe_nonexistent_field" in message


@pytest.mark.parametrize("status", [401, 403, 400, 404, 500])
def test_cookie_errors_do_not_retry(client: InfobloxClient, status: int) -> None:
    authenticate(client)
    before = len(cast("FakeSession", client.session).calls)
    cast("FakeSession", client.session).queued = [response({"status": status, "headers": {}, "body": {}})]
    with pytest.raises(InfobloxError):
        client.read("network", {"network"}, {}, "Prefix/network")
    assert len(cast("FakeSession", client.session).calls) == before + 1


@pytest.mark.parametrize("retry_after", ["301", format_datetime(datetime.now(timezone.utc) + timedelta(hours=1))])
def test_long_retry_after_stops(client: InfobloxClient, retry_after: str, monkeypatch: pytest.MonkeyPatch) -> None:
    authenticate(client)
    sleeper = Mock()
    monkeypatch.setattr("infrahub_sync.adapters.infobloxsync_client.time.sleep", sleeper)
    cast("FakeSession", client.session).queued = [
        response({"status": 429, "headers": {"Retry-After": retry_after}, "body": {}})
    ]
    with pytest.raises(InfobloxError, match="300"):
        client.read("network", {"network"}, {}, "Prefix/network")
    sleeper.assert_not_called()


def test_mixed_retry_budget(client: InfobloxClient, monkeypatch: pytest.MonkeyPatch) -> None:
    authenticate(client)
    sleeper = Mock()
    monkeypatch.setattr("infrahub_sync.adapters.infobloxsync_client.time.sleep", sleeper)
    cast("FakeSession", client.session).queued = [
        requests.Timeout("secret"),
        response({"status": 503, "headers": {}, "body": {}}),
    ] * 3
    with pytest.raises(InfobloxError):
        client.read("network", {"network"}, {}, "Prefix/network")
    assert sleeper.call_count == 5
    assert all(0 <= args.args[0] <= 60 for args in sleeper.call_args_list)


@pytest.mark.parametrize("body", [{}, [], {"result": {}}, {"result": [], "next_page_id": "loop"}])
def test_malformed_pages_stop(client: InfobloxClient, body: object) -> None:
    cast("FakeSession", client.session).queued = [response({"status": 200, "headers": {}, "body": body})]
    with pytest.raises(InfobloxError):
        client.read("network", {"network"}, {}, "Prefix/network")


@pytest.mark.parametrize("prefix", ["s2_ea_exact_multiple", "s2_ea_partial_last"])
def test_captured_terminal_page(client: InfobloxClient, prefix: str) -> None:
    cast("FakeSession", client.session).queued = [
        response(capture(prefix + "_p1.json")),
        response(capture(prefix + "_p2.json")),
    ]
    rows = client.read("extensibleattributedef", {"name", "type"}, {}, "Definition")
    assert rows
    assert len(cast("FakeSession", client.session).calls) == 2


def test_every_fixture_is_readable() -> None:
    import yaml

    for endpoint in yaml.safe_load(BEHAVIOR.read_text())["endpoints"]:
        for name in endpoint["captures"]:
            data = capture(name)
            assert response(data).json() == data["body"]
            assert "pageid-" not in json.dumps(data)


@pytest.mark.parametrize(
    "options",
    [
        {"page_size": True},
        {"page_size": 0},
        {"page_size": 1001},
        {"timeout": True},
        {"timeout": 0},
        {"timeout": float("inf")},
        {"unknown": True},
    ],
)
def test_invalid_settings(options: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        InfobloxSettings.model_validate(options)


@pytest.mark.parametrize(
    "value",
    [
        "http://wapi.example.test",
        "https://user:pass@wapi.example.test",
        "https://wapi.example.test/wapi",
        "https://wapi.example.test?query=1",
        "https://wapi.example.test#fragment",
    ],
)
def test_invalid_origins_before_session(value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFOBLOX_URL", value)
    factory = Mock()
    monkeypatch.setattr("infrahub_sync.adapters.infobloxsync_client.requests.Session", factory)
    with pytest.raises(InfobloxError, match="HTTPS origin"):
        InfobloxClient(InfobloxSettings())
    factory.assert_not_called()


@pytest.mark.parametrize("name", ["INFOBLOX_URL", "INFOBLOX_USERNAME", "INFOBLOX_PASSWORD"])
def test_missing_environment(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFOBLOX_URL", "https://wapi.example.test")
    monkeypatch.setenv("INFOBLOX_USERNAME", "fixture-user")
    monkeypatch.setenv("INFOBLOX_PASSWORD", "fixture-password")
    monkeypatch.delenv(name)
    with pytest.raises(InfobloxError, match=name):
        InfobloxClient(InfobloxSettings())


def test_cookie_required_without_reauthentication(client: InfobloxClient, monkeypatch: pytest.MonkeyPatch) -> None:
    request = Mock(return_value=response(capture("networkview_default.json")))
    monkeypatch.setattr(client.session, "get", request)
    with pytest.raises(InfobloxError, match="cookie"):
        client.read("networkview", {"name"}, {}, "Namespace")
    with pytest.raises(InfobloxError, match="initial"):
        client.read("networkview", {"name"}, {}, "Namespace")
    assert request.call_count == 1


@pytest.mark.usefixtures("client")
def test_invalid_ca_file(tmp_path) -> None:
    path = tmp_path / "not-a-ca.pem"
    path.write_text("invalid CA data")
    with pytest.raises(InfobloxError, match="CA bundle"):
        InfobloxClient(InfobloxSettings(ca_file=str(path)))
    with pytest.raises(InfobloxError, match="verify_ssl"):
        InfobloxClient(InfobloxSettings(ca_file=str(path), verify_ssl=False))


def test_cookie_tls_error_is_not_retried(client: InfobloxClient) -> None:
    authenticate(client)
    before = len(cast("FakeSession", client.session).calls)
    cast("FakeSession", client.session).queued = [requests.exceptions.SSLError("fixture-password")]
    with pytest.raises(InfobloxError, match="TLS"):
        client.read("network", {"network"}, {}, "Prefix/network")
    assert len(cast("FakeSession", client.session).calls) == before + 1


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_retry_after_short_value_is_honored(
    client: InfobloxClient, status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    authenticate(client)
    sleeper = Mock()
    monkeypatch.setattr("infrahub_sync.adapters.infobloxsync_client.time.sleep", sleeper)
    cast("FakeSession", client.session).queued = [
        response({"status": status, "headers": {"Retry-After": "2"}, "body": {}})
    ]
    client.read("networkview", {"name"}, {}, "Namespace")
    sleeper.assert_called_once_with(2)


def test_repeated_ticket_stops(client: InfobloxClient) -> None:
    data = {"status": 200, "headers": {}, "body": {"result": [{"_ref": "fixture-ref"}], "next_page_id": "loop-secret"}}
    later = {**data, "body": {"result": [{"_ref": "different-ref"}], "next_page_id": "loop-secret"}}
    cast("FakeSession", client.session).queued = [response(data), response(later)]
    with pytest.raises(InfobloxError, match="repeated paging token") as error:
        client.read("network", {"network"}, {}, "Prefix/network")
    assert "loop-secret" not in str(error.value)


@pytest.mark.parametrize("same_page", [False, True])
def test_repeated_row_stops_before_another_request(client: InfobloxClient, *, same_page: bool) -> None:
    row = {"_ref": "private-reference", "name": "view-1"}
    pages = [
        {"result": [row], "next_page_id": "private-ticket-1"},
        {"result": [row], "next_page_id": "private-ticket-2"},
        {"result": []},
    ]
    if same_page:
        pages[0]["result"] = [row, row]
    fake = cast("FakeSession", client.session)
    fake.queued = [response({"status": 200, "headers": {}, "body": page}) for page in pages]
    with pytest.raises(InfobloxError, match=r"Namespace.*networkview.*repeated row") as error:
        client.read("networkview", {"name"}, {}, "Namespace")
    assert len(fake.calls) == (1 if same_page else 2)
    assert "private-reference" not in str(error.value)
    assert "private-ticket" not in str(error.value)


@pytest.mark.usefixtures("client")
@pytest.mark.parametrize("name", ["INFOBLOX_USERNAME", "INFOBLOX_PASSWORD"])
def test_unencodable_credentials_fail_before_session(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import traceback

    monkeypatch.setenv(name, "private-\u2603-value")
    factory = Mock()
    monkeypatch.setattr("infrahub_sync.adapters.infobloxsync_client.requests.Session", factory)
    with pytest.raises(InfobloxError, match=name) as error:
        InfobloxClient(InfobloxSettings())
    visible = "".join(traceback.format_exception(error.value))
    assert "private-" not in visible
    assert "\u2603" not in visible
    factory.assert_not_called()


def test_long_retry_reports_safe_reset(client: InfobloxClient) -> None:
    authenticate(client)
    cast("FakeSession", client.session).queued = [
        response(
            {
                "status": 429,
                "headers": {"Retry-After": "301", "X-RateLimit-Reset": "2000000000"},
                "body": {},
            }
        )
    ]
    with pytest.raises(InfobloxError, match="2000000000"):
        client.read("network", {"network"}, {}, "Prefix/network")


def test_fake_preserves_captured_range_filter_error(client: InfobloxClient) -> None:
    from urllib.parse import parse_qsl, urlsplit

    original = capture("range_empty_filter.json")
    network = dict(parse_qsl(urlsplit(original["request"]["path"]).query))["network"]
    with pytest.raises(InfobloxError, match="400"):
        client.read("range", {"start_addr"}, {"network": network}, "Range")


def test_fake_refuses_unobserved_selection_instead_of_dropping_it(client: InfobloxClient) -> None:
    with pytest.raises(AssertionError, match="uncaptured"):
        client.read("network", {"uncaptured_property"}, {}, "Prefix/network")


def test_error_body_and_tokens_do_not_enter_logs(client: InfobloxClient) -> None:
    import traceback

    from structlog.testing import capture_logs

    authenticate(client)
    cast("FakeSession", client.session).queued = [response(capture("s2_invalid_page_id.json"))]
    with capture_logs() as logs, pytest.raises(InfobloxError) as error:
        client.read("network", {"network"}, {}, "Prefix/network")
    visible = json.dumps(logs) + "".join(traceback.format_exception(error.value))
    assert all(
        value not in visible for value in ("fixture-password", "fixture-cookie", "fixture-page-", "wapi.example.test")
    )


@pytest.mark.usefixtures("client")
@pytest.mark.parametrize("explicit_ca", [False, True])
def test_verified_transport_uses_selected_trust_store(monkeypatch: pytest.MonkeyPatch, *, explicit_ca: bool) -> None:
    import ssl

    factory = Mock(wraps=ssl.create_default_context)
    monkeypatch.setattr("infrahub_sync.adapters.infobloxsync_client.ssl.create_default_context", factory)
    options = InfobloxSettings(ca_file=requests.certs.where() if explicit_ca else None)
    transport = InfobloxClient(options)
    if explicit_ca:
        factory.assert_called_once_with(cafile=options.ca_file)
    else:
        factory.assert_called_once_with()
    adapter = transport.session.get_adapter("https://wapi.example.test")
    context = adapter.poolmanager.connection_pool_kw["ssl_context"]
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    prepared = requests.Request("GET", "https://wapi.example.test/wapi/v2.13.9/network").prepare()
    connection = adapter.get_connection_with_tls_context(prepared, verify=transport.verify)
    adapter.cert_verify(connection, prepared.url, transport.verify, None)
    assert connection.conn_kw["ssl_context"] is context
    assert connection.ca_certs is None
    assert connection.ca_cert_dir is None
    assert not transport.session.trust_env
    transport.session.close()
