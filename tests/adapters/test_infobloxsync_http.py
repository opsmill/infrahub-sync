"""Synthetic HTTP framing and redirect faults over a real loopback socket."""

from __future__ import annotations

import json
import threading
import traceback
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast
from unittest.mock import Mock

import pytest

from infrahub_sync.adapters.infobloxsync_client import InfobloxClient, InfobloxError, InfobloxSettings


@dataclass
class _Responses:
    bodies: list[str] = field(default_factory=list)
    calls: list[tuple[bool, bool]] = field(default_factory=list)


@pytest.fixture
def http_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[InfobloxClient, _Responses]]:
    responses = _Responses()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - standard-library override signature.
            """Keep synthetic request data out of the test output."""

        def do_GET(self) -> None:
            """Send the next deliberately malformed or normal response."""
            responses.calls.append((bool(self.headers.get("Authorization")), bool(self.headers.get("Cookie"))))
            mode = responses.bodies.pop(0)
            self.send_response(302 if mode == "redirect" else 503 if mode == "busy" else 200)
            self.send_header("Set-Cookie", "ibapauth=private-cookie; Path=/")
            if mode == "redirect":
                port = cast("ThreadingHTTPServer", self.server).server_port
                self.send_header("Location", f"http://127.0.0.1:{port}/target")
            elif mode in {"cut", "invalid_chunk"}:
                self.send_header("Transfer-Encoding", "chunked")
            elif mode == "encoding":
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            if mode == "cut":
                self.wfile.write(b'20\r\n{"result":[')
            elif mode == "invalid_chunk":
                self.wfile.write(b"private-server-marker\r\n")
            elif mode == "encoding":
                self.wfile.write(b"private-server-marker")
            elif mode == "normal":
                self.wfile.write(json.dumps({"result": [{"_ref": "view/1", "name": "view-1"}]}).encode())
            self.close_connection = True

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("INFOBLOX_URL", f"https://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("INFOBLOX_USERNAME", "fixture-user")
    monkeypatch.setenv("INFOBLOX_PASSWORD", "fixture-password")
    client = InfobloxClient(InfobloxSettings(timeout=2))
    # Keep production HTTPS validation; only this fixture routes requests to loopback HTTP.
    client._base = f"http://127.0.0.1:{server.server_port}/wapi/v2.13.9"
    try:
        yield client, responses
    finally:
        client.session.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("mode", ["cut", "invalid_chunk", "encoding"])
@pytest.mark.parametrize("authenticated", [False, True])
def test_body_failure_is_sanitized_without_repeating_login(
    http_client: tuple[InfobloxClient, _Responses], monkeypatch: pytest.MonkeyPatch, mode: str, *, authenticated: bool
) -> None:
    client, handler = http_client
    handler.bodies = (["normal"] if authenticated else []) + [mode] * 6
    if authenticated:
        client.read("networkview", {"name"}, {}, "Namespace")
    sleep = Mock()
    monkeypatch.setattr("infrahub_sync.adapters.infobloxsync_client.time.sleep", sleep)
    with pytest.raises(InfobloxError, match="Namespace") as error:
        client.read("networkview", {"name"}, {}, "Namespace")
    retried = authenticated and mode != "encoding"
    assert sleep.call_count == (5 if retried else 0)
    assert len(handler.calls) == (7 if retried else 1 + int(authenticated))
    assert handler.calls[0] == (True, False)
    assert all(call == (False, True) for call in handler.calls[1:])
    visible = "".join(traceback.format_exception(error.value))
    assert all(value not in visible for value in ("private-server-marker", "fixture-password", "private-cookie"))


def test_cut_body_uses_the_shared_retry_budget(
    http_client: tuple[InfobloxClient, _Responses], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, handler = http_client
    handler.bodies = ["normal", "cut", "normal"]
    client.read("networkview", {"name"}, {}, "Namespace")
    sleep = Mock()
    monkeypatch.setattr("infrahub_sync.adapters.infobloxsync_client.time.sleep", sleep)
    rows = client.read("networkview", {"name"}, {}, "Namespace")
    assert [row["name"] for row in rows] == ["view-1"]
    sleep.assert_called_once()
    assert handler.calls == [(True, False), (False, True), (False, True)]


def test_cut_body_and_status_share_retry_budget(
    http_client: tuple[InfobloxClient, _Responses], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, handler = http_client
    handler.bodies = ["normal", "cut", "busy", "cut", "busy", "cut", "busy", "normal"]
    client.read("networkview", {"name"}, {}, "Namespace")
    sleep = Mock()
    monkeypatch.setattr("infrahub_sync.adapters.infobloxsync_client.time.sleep", sleep)
    with pytest.raises(InfobloxError):
        client.read("networkview", {"name"}, {}, "Namespace")
    assert sleep.call_count == 5
    assert len(handler.calls) == 7
    assert handler.bodies == ["normal"]


def test_redirect_is_not_followed_or_reauthenticated(http_client: tuple[InfobloxClient, _Responses]) -> None:
    client, handler = http_client
    handler.bodies = ["redirect", "normal"]
    with pytest.raises(InfobloxError, match="HTTP 302"):
        client.read("networkview", {"name"}, {}, "Namespace")
    with pytest.raises(InfobloxError, match="initial authentication failed"):
        client.read("networkview", {"name"}, {}, "Namespace")
    assert handler.calls == [(True, False)]
