"""OAuth of the ServiceNow client, over HTTP against a local server.

The refusals are captures of a real instance. The answer that holds a token follows RFC 6749, section 5.1,
because no OAuth client was available on that instance.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, urlsplit

import pytest

from infrahub_sync.adapters import servicenow_client
from infrahub_sync.adapters.servicenow_client import ServicenowClient, ServicenowError, TableRead

from .servicenow_fakes import CREDENTIALS, OAUTH_CLIENT, load_capture

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

LOCATIONS = TableRead("cmn_location", required={"name"})
ROWS = {"result": [{"sys_id": "1", "name": "Berlin"}]}


class Instance(HTTPServer):
    """A ServiceNow instance that gives the tokens token-1, token-2 and so on, and accepts the last one only."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.forms: list[dict[str, str]] = []
        self.reads: list[str | None] = []  # the Authorization header of each read
        self.token_headers: list[str | None] = []
        self.token_cookies: list[str | None] = []
        self.queued: list[tuple[int, Any]] = []  # answers of the token endpoint before it gives tokens
        self.expired: set[int] = set()  # reads, counted from 1, before which the token expires
        self.busy: set[int] = set()  # reads that get HTTP 503
        self.refuse_all = False

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    server: Instance  # ty: ignore[incompatible-mutable-override]

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Keep the test output clean."""

    def _answer(self, status: int, body: object) -> None:
        content = (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json;charset=UTF-8")
        self.send_header("Content-Length", str(len(content)))
        if status == 503:
            self.send_header("Retry-After", "1")
        self.send_header("Set-Cookie", "JSESSIONID=example; Path=/")
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self) -> None:
        server = self.server
        assert urlsplit(self.path).path == "/oauth_token.do"
        assert not urlsplit(self.path).query, "credentials in an address end up in logs"
        assert self.headers["Content-Type"] == "application/x-www-form-urlencoded"
        length = int(self.headers["Content-Length"])
        server.forms.append(dict(parse_qsl(self.rfile.read(length).decode())))
        server.token_headers.append(self.headers["Authorization"])
        server.token_cookies.append(self.headers["Cookie"])
        if server.queued:
            self._answer(*server.queued.pop(0))
            return
        token = f"token-{len(server.forms)}"
        self._answer(200, {"access_token": token, "scope": "useraccount", "token_type": "Bearer", "expires_in": 1799})

    def do_GET(self) -> None:
        server = self.server
        server.reads.append(self.headers["Authorization"])
        accepted = self.headers["Authorization"] == f"Bearer token-{len(server.forms)}"
        if len(server.reads) in server.busy:
            self._answer(503, "")
        elif server.refuse_all or not accepted or len(server.reads) in server.expired:
            refused = load_capture("table_401_bearer")
            self._answer(refused["status"], refused["body"])
        else:
            self._answer(200, ROWS)


@pytest.fixture(name="instance")
def _instance() -> Iterator[Instance]:
    server = Instance()
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join()


def make_client(
    monkeypatch: pytest.MonkeyPatch, instance: Instance, method: str = "oauth_client_credentials"
) -> ServicenowClient:
    for name, value in {**CREDENTIALS, **OAUTH_CLIENT}.items():
        monkeypatch.setenv(name, value)
    return ServicenowClient({"url": instance.url, "auth_method": method})


@pytest.mark.parametrize(
    ("method", "form"),
    [
        (
            "oauth_client_credentials",
            {
                "grant_type": "client_credentials",
                "client_id": "example-client",
                "client_secret": "example-client-secret",
            },
        ),
        (
            "oauth_password",
            {
                "grant_type": "password",
                "client_id": "example-client",
                "client_secret": "example-client-secret",
                "username": "example.reader",
                "password": "example-password",
            },
        ),
    ],
)
def test_one_token_serves_all_reads(
    monkeypatch: pytest.MonkeyPatch, instance: Instance, method: str, form: dict[str, str]
) -> None:
    client = make_client(monkeypatch, instance, method)
    assert not instance.forms, "building the client sends no request"
    assert client.read(LOCATIONS) == ROWS["result"]
    client.read(LOCATIONS)
    assert instance.forms == [form]
    assert instance.reads == ["Bearer token-1", "Bearer token-1"]
    assert instance.token_headers == [None]


def test_an_expired_token_is_replaced_during_the_run(monkeypatch: pytest.MonkeyPatch, instance: Instance) -> None:
    client = make_client(monkeypatch, instance)
    instance.expired = {2, 5}
    for _ in range(4):
        assert client.read(LOCATIONS) == ROWS["result"]
    assert instance.reads == [f"Bearer token-{number}" for number in (1, 1, 2, 2, 2, 3)]
    assert instance.token_cookies == [None] * 3


def test_a_token_that_expires_while_the_first_read_waits_is_replaced(
    monkeypatch: pytest.MonkeyPatch, instance: Instance
) -> None:
    client = make_client(monkeypatch, instance)
    clock = [0.0]
    monkeypatch.setattr(servicenow_client.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(servicenow_client.time, "sleep", lambda _: clock.append(clock.pop() + 1800))
    instance.busy = {1}
    instance.expired = {2}
    assert client.read(LOCATIONS) == ROWS["result"]
    assert instance.reads == ["Bearer token-1", "Bearer token-1", "Bearer token-2"]


def test_a_client_recovers_after_a_renewal_that_failed(monkeypatch: pytest.MonkeyPatch, instance: Instance) -> None:
    client = make_client(monkeypatch, instance)
    client.read(LOCATIONS)
    instance.expired = {2}
    instance.queued = [(500, "")]
    with pytest.raises(ServicenowError, match="OAuth token: HTTP 500"):
        client.read(LOCATIONS)
    assert client.read(LOCATIONS) == ROWS["result"]
    assert instance.reads[-1] == "Bearer token-3"


def test_a_new_token_that_is_refused_stops_the_run(monkeypatch: pytest.MonkeyPatch, instance: Instance) -> None:
    client = make_client(monkeypatch, instance)
    instance.refuse_all = True
    with pytest.raises(ServicenowError, match=r"cmn_location: HTTP 401.*check the user of the OAuth client"):
        client.read(LOCATIONS)
    assert len(instance.forms) == 1


@pytest.mark.parametrize(
    ("method", "message"),
    [
        ("oauth_client_credentials", r"OAuth token: HTTP 401: server_error: access_denied.*allows this grant type\)$"),
        ("oauth_password", r"OAuth token: HTTP 401: server_error: access_denied.*the user name and the password\)$"),
    ],
)
def test_a_refused_client_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, instance: Instance, method: str, message: str
) -> None:
    refused = load_capture("oauth_token_401")
    instance.queued = [(refused["status"], refused["body"])]
    with pytest.raises(ServicenowError, match=message):
        make_client(monkeypatch, instance, method).read(LOCATIONS)
    assert not instance.reads


@pytest.mark.parametrize(
    "body", ["<html>Your instance is hibernating</html>", [], {}, {"access_token": ""}, {"access_token": "a\nb"}]
)
def test_an_answer_without_a_token_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, instance: Instance, body: object
) -> None:
    instance.queued = [(200, body)]
    with pytest.raises(
        ServicenowError, match=r"the response holds no valid access token; the instance can be hibernating$"
    ):
        make_client(monkeypatch, instance).read(LOCATIONS)
    assert not instance.reads


def test_a_temporary_failure_of_the_token_request_is_retried(
    monkeypatch: pytest.MonkeyPatch, instance: Instance
) -> None:
    waits: list[float] = []
    monkeypatch.setattr(servicenow_client.time, "sleep", waits.append)
    instance.queued = [(503, "")]
    assert make_client(monkeypatch, instance).read(LOCATIONS) == ROWS["result"]
    assert waits == [1]


def test_errors_do_not_show_the_client_secret_or_the_token(monkeypatch: pytest.MonkeyPatch, instance: Instance) -> None:
    client = make_client(monkeypatch, instance)
    client.read(LOCATIONS)
    instance.expired = {2}
    instance.queued = [
        (400, {"error": "invalid_client", "error_description": "example-client-secret example-client token-1"})
    ]
    with pytest.raises(ServicenowError, match=r"invalid_client: \[redacted\] \[redacted\] \[redacted\] \(check"):
        client.read(LOCATIONS)


def test_a_netrc_file_does_not_replace_the_token(
    monkeypatch: pytest.MonkeyPatch, instance: Instance, tmp_path: Path
) -> None:
    netrc = tmp_path / "netrc"
    netrc.write_text("machine 127.0.0.1 login other password other\n", encoding="utf-8")
    monkeypatch.setenv("NETRC", str(netrc))
    make_client(monkeypatch, instance).read(LOCATIONS)
    assert instance.token_headers == [None]
    assert instance.reads == ["Bearer token-1"]


@pytest.mark.parametrize(
    ("method", "missing", "needed"),
    [
        ("oauth_client_credentials", "SERVICENOW_CLIENT_ID", True),
        ("oauth_client_credentials", "SERVICENOW_CLIENT_SECRET", True),
        ("oauth_client_credentials", "SERVICENOW_PASSWORD", False),
        ("oauth_password", "SERVICENOW_CLIENT_SECRET", True),
        ("oauth_password", "SERVICENOW_PASSWORD", True),
        ("basic", "SERVICENOW_CLIENT_ID", False),
    ],
)
def test_each_method_needs_its_own_variables(
    monkeypatch: pytest.MonkeyPatch, method: str, missing: str, *, needed: bool
) -> None:
    for name, value in {**CREDENTIALS, **OAUTH_CLIENT}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv(missing)
    settings = {"url": "https://example.service-now.com", "auth_method": method}
    if needed:
        with pytest.raises(ValueError, match=f"the environment variable {missing} is not set"):
            ServicenowClient(settings)
    else:
        ServicenowClient(settings)


def test_an_unknown_method_is_refused() -> None:
    with pytest.raises(ValueError, match="auth_method: Input should be 'basic'"):
        ServicenowClient({"url": "https://example.service-now.com", "auth_method": "oauth"})
