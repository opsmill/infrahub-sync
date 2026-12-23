"""Offline contract tests backed exclusively by redacted FortiManager captures."""

# Test fakes use arbitrary JSON, pytest injects positional parameters, and all credentials are invented.
# ruff: noqa: ANN401, FBT001, INP001, S106

from __future__ import annotations

import json
import socket
import ssl
import warnings
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote

import pytest
import requests
import yaml
from pydantic import Field
from requests.structures import CaseInsensitiveDict
from urllib3 import HTTPSConnectionPool
from urllib3.exceptions import InsecureRequestWarning, MaxRetryError
from urllib3.exceptions import SSLError as Urllib3SSLError

from infrahub_sync import SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters import fortimanagersync as fmg
from infrahub_sync.cache.cursors import CursorTier

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "fortimanagersync"


def capture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text())


def rows(name: str) -> list[dict[str, Any]]:
    return capture(name)["body"]["result"][0]["data"]


class CaptureSession:
    """Serve captured rows with captured selection, paging and inline VDOM behavior."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.queued: list[dict[str, Any] | requests.RequestException] = []
        self.pages = {
            **{f"pm/pkg/adom/adom-{letter.lower()}": rows(f"pkg_tree_{letter}.json") for letter in "ABC"},
            **{
                f"pm/config/adom/adom-{letter.lower()}/_package/status": rows(f"pkg_status_{letter}.json")
                for letter in "ABC"
            },
            **{
                f"pm/config/adom/adom-{letter}/obj/dynamic/interface": rows(
                    "adom_B__normalized_interface__page1_nofields.json"
                )
                for letter in ("a", "b", "c")
            },
            "dvmdb/adom": rows("dvmdb_adom__page1_nofields.json"),
            "dvmdb/adom/adom-a/device": rows("adom_A__device__page1_nofields.json")
            + rows("adom_A__device__page2.json"),
            "dvmdb/adom/adom-b/device": rows("adom_B__device__page1_nofields.json"),
            "dvmdb/adom/adom-c/device": rows("adom_C__device__page1_nofields.json"),
        }
        # Synthetic firewall tables of adom-b, built in the shape of FortiManager 7.4 answers.
        for path in sorted(FIXTURES.glob("fw_*.json")):
            self.pages[capture(path.name)["request"]["body"]["params"][0]["url"]] = rows(path.name)
        for package in ("baseline", "device-target"):
            self.pages[f"pm/config/adom/adom-b/pkg/{package}/firewall/policy"] = []
        devices = [row for endpoint, data in self.pages.items() if endpoint.endswith("/device") for row in data]
        for index, device in enumerate(devices):
            number = index % 3 + 1
            endpoint = f"pm/config/device/{quote(device['name'], safe='')}/global/system/interface"
            self.pages[endpoint] = rows(f"device_{number}__interface__page1_nofields.json")
            for vdom in device["vdom"]:
                endpoint = (
                    f"pm/config/device/{quote(device['name'], safe='')}/vdom/{quote(vdom['name'], safe='')}/system/zone"
                )
                self.pages[endpoint] = rows(f"device_{number}__zone__page1_nofields.json")

    def post(self, url: str, **kwargs: Any) -> requests.Response:
        assert url == "https://192.0.2.10/jsonrpc"
        assert kwargs["headers"]["Content-Type"] == "application/json"
        assert kwargs["allow_redirects"] is False
        assert isinstance(kwargs["auth"], fmg._ExplicitAuth)  # Blocks .netrc credentials on every request.
        payload = kwargs["json"]
        self.requests.append(deepcopy(kwargs))
        if kwargs.get("verify") is False:
            # urllib3 warns on every request sent without certificate verification.
            warnings.warn("Unverified HTTPS request", InsecureRequestWarning, stacklevel=2)
        endpoint = payload["params"][0]["url"]
        if self.queued:
            answer = self.queued.pop(0)
            if isinstance(answer, requests.RequestException):
                raise answer
        elif endpoint in {"sys/login/user", "sys/logout"}:
            # Logout has the same success status envelope; no data is consumed.
            answer = capture("login_ip.json")
        elif endpoint == "sys/status":
            answer = capture("sys_status__page1_nofields.json")
        else:
            answer = self._inventory_answer(payload["params"][0])
        response = requests.Response()
        response.status_code = answer["status"]
        response.headers = CaseInsensitiveDict(answer["headers"])
        body = answer["body"]
        content = body["_raw_text"] if "_raw_text" in body else json.dumps(body)
        response._content = content.encode()
        response.encoding = "utf-8"
        return response

    def _inventory_answer(self, params: dict[str, Any]) -> dict[str, Any]:
        endpoint = params["url"]
        if "/obj/firewall/" in endpoint or endpoint.endswith("/firewall/policy"):
            offset, count = params["range"]
            data = deepcopy(self.pages[endpoint][offset : offset + count])
            result = {"url": endpoint, "status": {"code": 0, "message": "OK"}, "data": data}
            return {
                "status": 200,
                "headers": {"Content-Type": "application/json"},
                "body": {"result": [result], "id": 1},
            }
        if endpoint.startswith("pm/pkg/adom/") or endpoint.endswith("/_package/status"):
            prefix = "pkg_status" if endpoint.endswith("/_package/status") else "pkg_tree"
            answer = capture(f"{prefix}_B.json")
        elif endpoint.endswith("/interface"):
            prefix = "device_1__interface" if "/system/" in endpoint else "adom_B__normalized_interface"
        elif endpoint.endswith("/system/zone"):
            prefix = "device_1__zone"
        elif endpoint.endswith("/device"):
            prefix = "adom_A__device"
        else:
            prefix = "dvmdb_adom"
        if not prefix.startswith("pkg_"):
            answer = capture(f"{prefix}__page1_nofields.json")
        offset, count = params.get("range", [0, len(self.pages[endpoint])])
        data = deepcopy(self.pages[endpoint][offset : offset + count])
        if "fields" in params:
            # Derive fields returned even without selection from the unknown-field capture.
            selected = set(params["fields"])
            if not prefix.startswith("pkg_"):
                sample = capture(f"{prefix}__fields_unknown.json")
                returned = sample["body"]["result"][0]["data"][0]
                selected |= returned.keys() - set(sample["request"]["body"]["params"][0]["fields"])
            data = [{key: value for key, value in row.items() if key in selected} for row in data]
        answer["body"]["result"][0]["data"] = data
        # Exact captured queries return that snapshot, including nested state and ordering.
        # The firewall fixtures (fw_*) are answered above and never match an inventory query.
        for path in [] if prefix.startswith("pkg_") else sorted(FIXTURES.glob("[!f]*.json")):
            candidate = capture(path.name)
            if candidate["request"]["body"]["params"] == [params]:
                answer = candidate
                break
        return answer


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        pytest.fail("Network access is forbidden in adapter unit tests")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(requests.Session, "post", refuse)
    for key in (
        "FORTIMANAGER_URL",
        "FORTIMANAGER_TOKEN",
        "FORTIMANAGER_USERNAME",
        "FORTIMANAGER_PASSWORD",
        "FORTIMANAGER_CA_BUNDLE",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(fmg.time, "sleep", lambda _: None)


def client(monkeypatch: pytest.MonkeyPatch, **settings: Any) -> tuple[fmg.FortimanagerClient, CaptureSession]:
    instance = fmg.FortimanagerClient({"url": "https://192.0.2.10", "token": "test-api-key", **settings})
    fake = CaptureSession()
    monkeypatch.setattr(instance.http, "post", fake.post)
    return instance, fake


def adapter(
    monkeypatch: pytest.MonkeyPatch,
    mappings: list[dict[str, Any]] | None = None,
    target: str = "source",
    **settings: Any,
) -> tuple[fmg.FortimanagersyncAdapter, CaptureSession]:
    source = SyncAdapter(
        name="fortimanagersync", settings={"url": "https://192.0.2.10", "token": "test-key", **settings}
    )
    config = SyncConfig(
        name="test-fortimanager",
        source=source,
        destination=SyncAdapter(name="infrahub"),
        schema_mapping=[SchemaMappingModel(**item) for item in (mappings or [])],
    )
    instance = fmg.FortimanagersyncAdapter(target, source, config)
    fake = CaptureSession()
    monkeypatch.setattr(instance.client.http, "post", fake.post)
    return instance, fake


def test_request_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = client(monkeypatch, token=None, username="reader", password="test-password", verify_ssl=False)
    instance.login()
    instance.rows("sys/status")
    instance.logout()
    login, read, logout = [item["json"] for item in fake.requests]
    assert set(login) == {"id", "method", "params"}
    assert login["params"] == [{"url": "sys/login/user", "data": {"user": "reader", "passwd": "test-password"}}]
    assert read == {"id": 2, "method": "get", "params": [{"url": "sys/status"}], "session": "<redacted>"}
    assert logout["method"] == "exec"
    assert logout["params"] == [{"url": "sys/logout"}]
    assert all(item["timeout"] == 120 and item["verify"] is False for item in fake.requests)


@pytest.mark.parametrize(
    ("method", "endpoint"),
    [
        ("set", "dvmdb/adom"),
        ("add", "dvmdb/adom"),
        ("delete", "dvmdb/adom"),
        ("exec", "sys/reboot"),
        ("get", "https://other.example/jsonrpc"),
        ("get", "sys/statusx_nosuch"),
        ("get", "dvmdb/adom/adom-a/device/other"),
        ("set", "pm/config/device/edge/global/system/interface"),
        ("delete", "pm/config/device/edge/vdom/root/system/zone"),
        ("exec", "pm/config/device/edge/global/system/interface"),
        ("set", "pm/config/adom/adom-a/obj/dynamic/interface"),
        ("add", "pm/config/adom/adom-a/obj/dynamic/interface"),
        ("delete", "pm/config/adom/adom-a/obj/dynamic/interface"),
        ("exec", "pm/config/adom/adom-a/obj/dynamic/interface"),
        ("get", "pm/config/adom/adom-a/obj/dynamic/interface/other"),
        ("get", "pm/config/device/edge/unencoded/global/system/interface"),
        ("get", "pm/config/device/edge/vdom/root/extra/system/zone"),
        ("get", "pm/config/device/edge%XX/global/system/interface"),
        ("get", "pm/config/device/edge name/global/system/interface"),
        *[
            (method, endpoint)
            for method in ("set", "add", "delete", "exec")
            for endpoint in ("pm/pkg/adom/adom-a", "pm/config/adom/adom-a/_package/status")
        ],
        ("get", "pm/pkg/adom/adom-a/other"),
        ("get", "pm/pkg/adom/adom a"),
        ("get", "pm/config/adom/adom-a/_package/status/other"),
        *[
            (method, endpoint)
            for method in ("set", "add", "update", "delete", "exec", "move", "clone")
            for endpoint in (
                "pm/config/adom/adom-a/obj/firewall/address",
                "pm/config/adom/adom-a/obj/firewall/service/custom",
                "pm/config/adom/adom-a/pkg/pkg-a/firewall/policy",
                "pm/config/adom/adom-a/pblock/blk-a/firewall/policy",
            )
        ],
        ("get", "pm/config/adom/adom-a/obj/firewall/address/net-a"),
        ("get", "pm/config/adom/adom-a/obj/firewall/schedule/recurring"),
        ("get", "pm/config/adom/adom-a/obj/firewall/service/other"),
        ("get", "pm/config/adom/adom-a/pkg/firewall/policy"),
        ("get", "pm/config/adom/adom-a/pkg/pkg a/firewall/policy"),
        ("get", "pm/config/adom/adom-a/pkg/pkg-a/firewall/policy/1"),
        ("get", "pm/config/adom/adom-a/pblock/a/b/firewall/policy"),
    ],
)
def test_client_refuses_write_methods(monkeypatch: pytest.MonkeyPatch, method: str, endpoint: str) -> None:
    instance, fake = client(monkeypatch)
    with pytest.raises(ValueError, match=r"only inventory"):
        instance.request(method, endpoint)
    assert fake.requests == []


@pytest.mark.parametrize("fails", [True, False])
def test_logout_after_failure(monkeypatch: pytest.MonkeyPatch, fails: bool) -> None:
    instance, fake = adapter(monkeypatch, token=None, username="reader", password="test-password")
    if fails:
        refused = capture("sys_status__unknown_url.json")
        fake.queued = [capture("login_ip.json"), refused, capture("login_ip.json"), refused]

    def load(_self: Any) -> None:
        instance.client.rows("sys/status")

    monkeypatch.setattr(fmg.DiffSyncMixin, "load", load)
    if fails:
        with pytest.raises(fmg.FortimanagerError, match=r"-11"):
            instance.load()
    else:
        instance.load()
    assert fake.requests[-1]["json"]["params"] == [{"url": "sys/logout"}]
    assert instance.client.session is None


def test_jsonrpc_error_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = client(monkeypatch)
    fake.queued.append(capture("sys_status__unknown_url.json"))
    with pytest.raises(
        fmg.FortimanagerError, match=r"sys/status: code -11: No permission.*unknown URL.*missing permission"
    ):
        instance.rows("sys/status")


@pytest.mark.parametrize("filename", ["login.json", "login_retry.json"])
def test_html_503_raises_clear_error(monkeypatch: pytest.MonkeyPatch, filename: str) -> None:
    instance, fake = client(monkeypatch, token=None, username="reader", password="test-password")
    answer = capture(filename)
    fake.queued.append(answer)
    with pytest.raises(fmg.FortimanagerError, match=r"HTTP 503.*not JSON") as error:
        instance.login()
    assert answer["body"]["_raw_text"][:200] in str(error.value)
    assert len(fake.requests) == 1


@pytest.mark.parametrize("size", [3, 5, 6, 50])
def test_pagination_stops_on_short_page(monkeypatch: pytest.MonkeyPatch, size: int) -> None:
    instance, fake = client(monkeypatch, page_size=size)
    expected = fake.pages["dvmdb/adom/adom-b/device"]
    assert instance.rows("dvmdb/adom/adom-b/device") == fmg._without_credentials(expected)
    ranges = [item["json"]["params"][0]["range"] for item in fake.requests]
    assert ranges == [[offset, size] for offset in range(0, len(expected) + 1, size)]


def test_pagination_three_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = client(monkeypatch)
    endpoint = "dvmdb/adom/adom-a/device"
    # Repeat captured records to exercise a larger transport, without inventing record shapes.
    fake.pages[endpoint] = (fake.pages[endpoint] * 3)[:120]
    assert len(instance.rows(endpoint)) == 120
    assert [item["json"]["params"][0]["range"][0] for item in fake.requests] == [0, 50, 100]


@pytest.mark.parametrize(
    ("resource", "missing"),
    [
        ("sys/status", False),
        ("sys/status", True),
        ("dvmdb/adom", False),
        ("dvmdb/adom", True),
        ("dvmdb/adom/adom-a/device", False),
        ("dvmdb/adom/adom-a/device", True),
        ("pm/config/device/edge-a/global/system/interface", False),
        ("pm/config/device/edge-a/global/system/interface", True),
        ("pm/config/device/edge-a/vdom/root/system/zone", False),
        ("pm/config/device/edge-a/vdom/root/system/zone", True),
        ("pm/config/adom/adom-a/obj/dynamic/interface", False),
        ("pm/config/adom/adom-a/obj/dynamic/interface", True),
        ("pm/pkg/adom/adom-b", False),
        ("pm/pkg/adom/adom-b", True),
        ("pm/config/adom/adom-b/_package/status", False),
        ("pm/config/adom/adom-b/_package/status", True),
    ],
)
def test_empty_results(monkeypatch: pytest.MonkeyPatch, resource: str, missing: bool) -> None:
    instance, fake = client(monkeypatch)
    filename = "adom_A__device__filter_nomatch.json"
    if resource.startswith("pm/pkg/"):
        filename = "pkg_tree_empty.json"
    elif resource.endswith("/_package/status"):
        filename = "pkg_status_empty.json"
    elif resource.endswith("/obj/dynamic/interface"):
        filename = "adom_B__normalized_interface__empty.json"
    answer = capture(filename)
    if missing:
        del answer["body"]["result"][0]["data"]
    fake.queued.append(answer)
    if (
        resource.startswith("pm/pkg/")
        or resource.endswith(("/device", "/zone", "/obj/dynamic/interface", "/_package/status"))
    ) and not missing:
        assert instance.rows(resource) == []
    else:
        with pytest.raises(fmg.FortimanagerError, match=r"empty|missing"):
            instance.rows(resource)


def test_adoms_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b", "adom-c"])
    records = instance._fetch("device")
    assert len(records) == 13
    assert {row["adom"] for row in records} == {"adom-b", "adom-c"}
    assert {item["json"]["params"][0]["url"] for item in fake.requests} == {
        "dvmdb/adom",
        "dvmdb/adom/adom-b/device",
        "dvmdb/adom/adom-c/device",
    }
    instance, _ = adapter(monkeypatch, adoms=["missing-adom"])
    with pytest.raises(fmg.FortimanagerError, match=r"missing-adom"):
        instance._fetch("adom")
    instance, _ = adapter(monkeypatch)
    assert len(instance._fetch("adom")) == len(rows("dvmdb_adom__page1_nofields.json"))


def test_device_fields_exclude_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    fields = ["ha_mode", "ha_slave", "ha_slave.name", "adm_pass", "adm_usr", "psk", "private_key"]
    instance, fake = adapter(
        monkeypatch,
        mappings=[
            {
                "name": "Firewall",
                "mapping": "device",
                "fields": [{"name": field, "mapping": field} for field in fields],
            }
        ],
        adoms=["adom-b"],
    )
    records = instance._fetch("device")
    sent = fake.requests[-1]["json"]["params"][0]["fields"]
    assert set(sent) == {"ha_mode", "ha_slave", "name", "oid", "vdom"}
    # Queue a complete captured page, simulating a server returning unsolicited credentials.
    instance.client.rows("dvmdb/adom/adom-b/device")
    assert all(not fmg.CREDENTIAL_FIELDS.intersection(row) for row in records)
    assert all(not fmg.CREDENTIAL_FIELDS.intersection(row) for row in instance.client.rows("dvmdb/adom/adom-b/device"))


def test_device_fields_include_transform_and_filter_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(
        monkeypatch,
        mappings=[
            {
                "name": "Firewall",
                "mapping": "device",
                "filters": [{"field": "conn_status", "operation": "==", "value": 1}],
                "transforms": [
                    {"field": "form", "expression": "{{ 'single' if ha_mode == 0 else 'ha_cluster' }}"},
                    {"field": "label", "expression": "{{ name }}-{{ adm_pass }}"},
                ],
                "fields": [
                    {"name": "name", "mapping": "name"},
                    {"name": "form", "mapping": "form"},
                    {"name": "label", "mapping": "label"},
                ],
            }
        ],
        adoms=["adom-b"],
    )
    instance._fetch("device")
    sent = fake.requests[-1]["json"]["params"][0]["fields"]
    # Transform inputs, filter fields and mapped transform outputs are requested; credentials are not.
    assert set(sent) == {"conn_status", "form", "ha_mode", "label", "name", "oid", "vdom"}


OS_TYPE_FILTER = {"device": {"filters": [{"field": "os_type", "operation": "==", "value": 0}]}}


def _with_analyzer(fake: CaptureSession) -> list[dict[str, Any]]:
    fortigates = rows("adom_B__device__page1_nofields.json")
    analyzer = {**fortigates[0], "name": "log-collector", "oid": 999, "os_type": 4, "vdom": []}
    fake.pages["dvmdb/adom/adom-b/device"] = [analyzer, *fortigates]
    return fortigates


def test_device_resource_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"], resources=OS_TYPE_FILTER)
    messages: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(fmg.log, "info", lambda message, **kwargs: messages.append((message, kwargs)))
    fortigates = _with_analyzer(fake)
    devices = instance._fetch("device")
    instance._fetch("interface")
    instance._fetch("zone")
    assert [row["name"] for row in devices] == [row["name"] for row in fortigates]
    device_request = next(
        item for item in fake.requests if item["json"]["params"][0]["url"] == "dvmdb/adom/adom-b/device"
    )
    assert "os_type" in device_request["json"]["params"][0]["fields"]
    assert not any("log-collector" in item["json"]["params"][0]["url"] for item in fake.requests)
    assert messages == [("FortiManager records left out by resource filters", {"resource": "device", "count": 1})]


def test_no_resource_filters_reads_every_device(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    fortigates = _with_analyzer(fake)
    assert len(instance._fetch("device")) == len(fortigates) + 1


@pytest.mark.parametrize(
    "resources",
    [
        ["device"],
        {},
        {"devices": {"filters": []}},
        {"device": {"filters": [], "params": {}}},
        {"device": {"filters": {"field": "os_type"}}},
        {"device": {"filters": [{"field": "os_type", "operation": "~", "value": 0}]}},
    ],
)
def test_resource_settings_validated(monkeypatch: pytest.MonkeyPatch, resources: Any) -> None:
    with pytest.raises(ValueError, match=r"FortiManager: resources"):
        adapter(monkeypatch, resources=resources)


def test_vdom_rows_from_device(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    devices = instance._fetch("device")
    requests_before = len(fake.requests)
    vdoms = instance._fetch("vdom")
    assert len(fake.requests) == requests_before
    assert vdoms == [
        {**vdom, "device": device["name"], "adom": "adom-b", "local_id": f"{device['oid']}/{vdom['oid']}"}
        for device in devices
        for vdom in device["vdom"]
    ]


def test_values_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(
        monkeypatch,
        mappings=[
            {
                "name": "Firewall",
                "mapping": "device",
                "fields": [{"name": "ha_mode", "mapping": "ha_mode"}, {"name": "ha_slave", "mapping": "ha_slave"}],
            }
        ],
        adoms=["adom-b"],
    )
    actual = instance._fetch("device")
    expected = rows("adom_B__device__page1_nofields.json")
    assert len(actual) == len(expected)
    for result, original in zip(actual, expected, strict=True):
        assert result["ha_mode"] == original["ha_mode"]
        assert type(result["ha_mode"]) is int
        assert result["ha_slave"] == fmg._without_credentials(original["ha_slave"])


def test_local_id(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-b"])
    for resource, key in [("status", "Serial Number"), ("adom", "oid"), ("device", "oid")]:
        for record in instance._fetch(resource):
            assert record["local_id"] == str(record[key])
    assert all(isinstance(row["local_id"], str) and "/" in row["local_id"] for row in instance._fetch("vdom"))
    assert instance.cursor_tier_for("Firewall") is CursorTier.NONE


@pytest.mark.parametrize("failure", [429, 502, 503, 504, "timeout", "connection", "chunked", "tls", 500, 403, 401])
def test_retry_policy(monkeypatch: pytest.MonkeyPatch, failure: int | str) -> None:
    instance, fake = client(monkeypatch)
    waits: list[float] = []
    answer: dict[str, Any] | requests.RequestException
    monkeypatch.setattr(fmg.time, "sleep", waits.append)
    if isinstance(failure, int):
        answer = capture("login.json")
        answer["status"] = failure  # Inject unobserved transport statuses; keep the captured body/headers.
    else:
        error = {
            "timeout": requests.Timeout,
            "connection": requests.ConnectionError,
            "chunked": requests.exceptions.ChunkedEncodingError,
            "tls": requests.exceptions.SSLError,
        }
        answer = error[failure]("secret must never appear")
    fake.queued.append(answer)
    if failure in {500, 401, 403, "tls"}:
        with pytest.raises(fmg.FortimanagerError):
            instance.rows("sys/status")
        assert len(fake.requests) == 1
        assert waits == []
    else:
        assert instance.rows("sys/status")
        assert len(fake.requests) == 2
        assert len(waits) == 1
        assert 1 <= waits[0] <= 2


def test_retry_shared_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = client(monkeypatch)
    waits: list[float] = []
    bounds = []
    monkeypatch.setattr(fmg.time, "sleep", waits.append)

    def uniform(low: float, high: float) -> float:
        bounds.append((low, high))
        return high

    monkeypatch.setattr(fmg.random, "uniform", uniform)
    fake.queued = [requests.Timeout(), capture("login.json")] * 3
    with pytest.raises(fmg.FortimanagerError):
        instance.rows("sys/status")
    assert len(fake.requests) == 6
    assert waits == [2, 4, 8, 16, 32]
    monkeypatch.setattr(fmg, "MAX_RETRIES", 7)
    fake.queued = [requests.ConnectionError()] * 8
    waits.clear()
    with pytest.raises(fmg.FortimanagerError):
        instance.rows("sys/status")
    assert waits[-2:] == [60, 60]
    assert all(low == 1 and high <= 60 for low, high in bounds)


@pytest.mark.parametrize("header", ["120", "date", "301", "nan", "invalid"])
def test_retry_after(monkeypatch: pytest.MonkeyPatch, header: str) -> None:
    instance, fake = client(monkeypatch)
    answer = capture("login.json")
    if header == "date":
        header = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=120), usegmt=True)
    answer["headers"]["Retry-After"] = header
    answer["headers"]["X-RateLimit-Reset"] = "reset-example"
    fake.queued.append(answer)
    waits: list[float] = []
    monkeypatch.setattr(fmg.time, "sleep", waits.append)
    if header == "301":
        with pytest.raises(fmg.FortimanagerError, match=r"301s.*300s.*reset-example"):
            instance.rows("sys/status")
        assert waits == []
    else:
        instance.rows("sys/status")
        assert len(waits) == 1
        assert (119 <= waits[0] <= 120) if header not in {"nan", "invalid"} else (1 <= waits[0] <= 2)


class InventoryModel(fmg.FortimanagersyncModel):
    _modelname = "inventory"
    _identifiers = ("name",)
    _attributes = ("mode", "zero", "disabled", "empty")
    name: str
    mode: int = 0
    zero: int = 0
    disabled: bool = False
    empty: str = ""
    local_id: str | None = None


class NormalizedInterfaceModel(fmg.FortimanagersyncModel):
    _modelname = "inventory"
    _identifiers = ("adom", "name")
    _attributes = ("default_mapping", "interfaces", "device_zones")
    adom: str
    name: str
    default_mapping: str | None = None
    interfaces: list[str] = Field(default_factory=list)
    device_zones: list[str] = Field(default_factory=list)


@pytest.mark.parametrize("target", ["source", "destination"])
def test_transforms_source_side(monkeypatch: pytest.MonkeyPatch, target: str) -> None:
    original = rows("adom_B__device__page1_nofields.json")
    instance, _ = adapter(
        monkeypatch,
        target=target,
        mappings=[
            {
                "name": "inventory",
                "mapping": "device",
                "filters": [{"field": "name", "operation": "==", "value": original[0]["name"]}],
                "transforms": [{"field": "ha_mode", "expression": "{{ ha_mode + 10 }}"}],
                "fields": [
                    {"name": "name", "mapping": "name"},
                    {"name": "mode", "mapping": "ha_mode"},
                    {"name": "zero", "static": 0},
                    {"name": "disabled", "static": False},
                    {"name": "empty", "static": ""},
                ],
            }
        ],
        adoms=["adom-b"],
    )
    instance.model_loader("inventory", InventoryModel)
    loaded = cast("list[InventoryModel]", instance.get_all("inventory"))
    assert len(loaded) == (1 if target == "source" else len(original))
    assert loaded[0].mode == original[0]["ha_mode"] + (10 if target == "source" else 0)
    assert (loaded[0].zero, loaded[0].disabled, loaded[0].empty) == (0, False, "")


def test_model_is_read_only() -> None:
    model = InventoryModel(name="example", local_id="1")
    with pytest.raises(NotImplementedError):
        InventoryModel.create(fmg.Adapter(), {}, {})
    with pytest.raises(NotImplementedError):
        model.update({})
    with pytest.raises(NotImplementedError):
        model.delete()


def test_secrets_not_logged(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    instance, fake = client(monkeypatch, password="secret-password")
    instance.session = "secret-session"
    answer = capture("sys_status__unknown_url.json")
    answer["body"]["result"][0]["status"]["message"] = "test-api-key secret-password secret-session"
    fake.queued.append(answer)
    with pytest.raises(fmg.FortimanagerError) as error:
        instance.rows("sys/status")
    text = str(error.value) + caplog.text
    assert all(secret not in text for secret in ("test-api-key", "secret-password", "secret-session"))
    answer = capture("login.json")
    answer["body"]["_raw_text"] = "test-api-key secret-password secret-session"
    fake.queued = [answer] * 6
    with pytest.raises(fmg.FortimanagerError) as error:
        instance.rows("sys/status")
    assert all(
        secret not in str(error.value) + caplog.text for secret in ("test-api-key", "secret-password", "secret-session")
    )


def test_token_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORTIMANAGER_TOKEN", "env-api-key")
    instance, fake = client(monkeypatch, username="reader", password="test-password")
    instance.login()
    instance.rows("sys/status")
    instance.logout()
    assert len(fake.requests) == 1
    assert fake.requests[0]["headers"]["Authorization"] == "Bearer env-api-key"
    assert "session" not in fake.requests[0]["json"]
    assert fake.requests[0]["json"]["method"] == "get"


def test_environment_session_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORTIMANAGER_USERNAME", "environment-reader")
    monkeypatch.setenv("FORTIMANAGER_PASSWORD", "environment-password")
    instance, fake = client(monkeypatch, token=None)
    instance.login()
    assert fake.requests[0]["json"]["params"][0]["data"] == {
        "user": "environment-reader",
        "passwd": "environment-password",
    }


def test_environment_url_overrides_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORTIMANAGER_URL", "https://192.0.2.10/")
    instance, fake = client(monkeypatch, url="https://198.51.100.20")
    instance.rows("sys/status")
    assert instance.url == "https://192.0.2.10/jsonrpc"
    assert len(fake.requests) == 1


def test_setting_url_without_environment() -> None:
    instance = fmg.FortimanagerClient({"url": "https://198.51.100.20", "token": "test-api-key"})
    assert instance.url == "https://198.51.100.20/jsonrpc"


def test_environment_url_is_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORTIMANAGER_URL", "https://user:secret@198.51.100.20")
    with pytest.raises(ValueError, match="url must be an HTTP"):
        fmg.FortimanagerClient({"token": "test-api-key"})


@pytest.mark.parametrize(
    "filename",
    [
        "adom_A__device__fields_selected.json",
        "adom_A__device__fields_unknown.json",
        "dvmdb_adom__fields_selected.json",
        "dvmdb_adom__fields_unknown.json",
    ],
)
def test_fake_field_selection_matches_captures(filename: str) -> None:
    fake = CaptureSession()
    expected = capture(filename)
    response = fake.post(
        "https://192.0.2.10/jsonrpc",
        json=expected["request"]["body"],
        headers={"Content-Type": "application/json"},
        auth=fmg._ExplicitAuth(None),
        allow_redirects=False,
    )
    assert response.json()["result"][0]["data"] == expected["body"]["result"][0]["data"]


def test_load_uses_contract_and_preserves_local_id(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(
        monkeypatch,
        mappings=[
            {
                "name": "inventory",
                "mapping": "device",
                "fields": [{"name": "name", "mapping": "name"}],
            }
        ],
        token=None,
        username="reader",
        password="test-password",
        adoms=["adom-b"],
    )
    monkeypatch.setattr(type(instance), "top_level", ["inventory"])
    monkeypatch.setattr(instance, "inventory", InventoryModel, raising=False)
    instance.load()
    loaded = cast("list[InventoryModel]", instance.get_all("inventory"))
    assert len(loaded) == 6
    assert {node.local_id for node in loaded} == {
        str(row["oid"]) for row in rows("adom_B__device__page1_nofields.json")
    }
    assert fake.requests[-1]["json"]["params"] == [{"url": "sys/logout"}]


@pytest.mark.parametrize("fails", [True, False])
def test_standalone_model_loader_authentication(monkeypatch: pytest.MonkeyPatch, fails: bool) -> None:
    instance, fake = adapter(
        monkeypatch,
        mappings=[
            {
                "name": "inventory",
                "mapping": "device",
                "fields": [{"name": "name", "mapping": "name"}],
            }
        ],
        token=None,
        username="reader",
        password="test-password",
        adoms=["adom-b"],
    )
    if fails:
        refused = capture("sys_status__unknown_url.json")
        fake.queued = [capture("login_ip.json"), refused, capture("login_ip.json"), refused]
        with pytest.raises(fmg.FortimanagerError):
            instance.model_loader("inventory", InventoryModel)
    else:
        instance.model_loader("inventory", InventoryModel)
        assert len(instance.get_all("inventory")) == 6
    assert fake.requests[0]["json"]["params"][0]["url"] == "sys/login/user"
    assert fake.requests[-1]["json"]["params"][0]["url"] == "sys/logout"
    assert instance.client.session is None


def test_interface_and_zone_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch)
    device = {"name": "edge /%é", "oid": 42, "adom": "adom-a", "vdom": [{"name": "tenant /%é", "oid": 7}]}
    instance._records["device"] = [device]
    interface_url = "pm/config/device/edge%20%2F%25%C3%A9/global/system/interface"
    zone_url = "pm/config/device/edge%20%2F%25%C3%A9/vdom/tenant%20%2F%25%C3%A9/system/zone"
    fake.pages[interface_url] = rows("device_1__interface__page1_nofields.json")
    fake.pages[zone_url] = rows("device_1__zone__page1_nofields.json")
    interfaces = instance._fetch("interface")
    zones = instance._fetch("zone")
    assert [item["json"]["params"][0]["url"] for item in fake.requests] == [interface_url, zone_url]
    assert all(row["local_id"] == f"42/{row['name']}" for row in interfaces)
    assert all(row["local_id"] == f"42/tenant /%é/{row['name']}" for row in zones)
    assert all(row["device"] == device["name"] and row["adom"] == "adom-a" for row in interfaces + zones)
    assert all(row["vdom"] == "tenant /%é" for row in zones)
    assert all(isinstance(row["vdom"], list) for row in interfaces)


@pytest.mark.parametrize("resources", [[], ["interface"], ["zone"], ["interface", "zone"]])
def test_interface_zone_requests(monkeypatch: pytest.MonkeyPatch, resources: list[str]) -> None:
    mappings = [
        {"name": resource, "mapping": resource, "fields": [{"name": "name", "mapping": "name"}]}
        for resource in resources
    ]
    instance, fake = adapter(monkeypatch, mappings=mappings, adoms=["adom-b"], page_size=5)
    devices = instance._fetch("device")
    vdoms = instance._fetch("vdom")
    for resource in resources:
        result = instance._fetch(resource)
        assert result
        assert {row["adom"] for row in result} == {"adom-b"}
        count = len(fake.requests)
        assert instance._fetch(resource) == result
        assert len(fake.requests) == count
    sent = [item["json"]["params"][0] for item in fake.requests]
    device_requests = [p for p in sent if p["url"].endswith("/device")]
    assert [p["range"] for p in device_requests] == [[0, 5], [5, 5]]
    for resource, parents in [("interface", devices), ("zone", vdoms)]:
        requests_for_resource = [p for p in sent if p["url"].endswith(f"/system/{resource}")]
        if resource not in resources:
            assert requests_for_resource == []
            continue
        assert len({p["url"] for p in requests_for_resource}) == len(parents)
        for endpoint in {p["url"] for p in requests_for_resource}:
            assert [p["range"] for p in requests_for_resource if p["url"] == endpoint] == [
                [offset, 5] for offset in range(0, len(fake.pages[endpoint]) + 1, 5)
            ]


@pytest.mark.parametrize("resource", ["interface", "zone"])
def test_interface_zone_fields(monkeypatch: pytest.MonkeyPatch, resource: str) -> None:
    instance, fake = adapter(
        monkeypatch,
        mappings=[
            {
                "name": "inventory",
                "mapping": resource,
                "filters": [{"field": "ipv6.ip6-address", "operation": "!=", "value": ""}],
                "transforms": [
                    {"field": "members", "expression": "{{ interface | fmg_keys(device, vdom) }}"},
                    {"field": "label", "expression": "{{ name }}-{{ type }}"},
                ],
                "fields": [
                    {"name": field, "mapping": field}
                    for field in [
                        "name",
                        "members",
                        "label",
                        "adom",
                        "device",
                        "vdom",
                        "local_id",
                        "description",
                        "password",
                        "eap-password",
                        "pptp-password",
                    ]
                ],
            }
        ],
        adoms=["adom-b"],
    )
    instance._fetch(resource)
    requests_for_resource = [
        r["json"]["params"][0] for r in fake.requests if r["json"]["params"][0]["url"].endswith(f"/system/{resource}")
    ]
    expected = {"name", "interface", "ipv6", "type", "description", "members", "label"}
    if resource == "interface":
        expected.add("vdom")
    assert requests_for_resource
    assert all(set(p["fields"]) == expected for p in requests_for_resource)


def test_interface_credentials_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = client(monkeypatch)
    answer = capture("device_1__interface__page1_nofields.json")
    fake.queued.append(answer)
    actual = instance.rows("pm/config/device/value-0803/global/system/interface")
    original = answer["body"]["result"][0]["data"]
    assert any("eap-password" in row and "pptp-password" in row for row in original)
    assert actual == fmg._without_credentials(original)

    def assert_clean(value: Any) -> None:
        if isinstance(value, dict):
            assert not fmg.CREDENTIAL_FIELDS.intersection(value)
            for nested in value.values():
                assert_clean(nested)
        elif isinstance(value, list):
            for nested in value:
                assert_clean(nested)

    assert_clean(actual)
    assert {0, 1, 2, 4, 6, 7, 9} <= {row["type"] for row in rows("device_3__interface__page1_nofields.json")}


@pytest.mark.parametrize(
    ("names", "parts", "expected"),
    [
        (["port1", "wan1"], ("edge-a", "tenant-a"), ["edge-a__tenant-a__port1", "edge-a__tenant-a__wan1"]),
        (None, ("edge-a",), []),
        ([], (), []),
        (["port1"], (), ["port1"]),
    ],
)
def test_fmg_keys_filter(names: list[str] | None, parts: tuple[str, ...], expected: list[str]) -> None:
    item = {"names": names, "device": "edge-a", "vdom": "tenant-a"}
    before = deepcopy(item)
    arguments = ", ".join(repr(part) for part in parts)
    fmg.FortimanagersyncModel.apply_transform(item, "{{ names | fmg_keys(" + arguments + ") }}", "keys")
    assert item.pop("keys") == expected
    assert item == before
    environment = fmg.Environment()
    original_filters = set(environment.filters)
    fmg.FortimanagersyncModel._add_custom_filters(environment, item)
    assert set(environment.filters) - original_filters == {"fmg_keys"}


def test_zone_members_resolve_to_interfaces() -> None:
    for number in (1, 2, 3):
        interfaces = rows(f"device_{number}__interface__page1_nofields.json")
        zones = rows(f"device_{number}__zone__page1_nofields.json")
        assert {name for row in zones for name in row["interface"]} <= {row["name"] for row in interfaces}
    assert any(row["intrazone"] == 0 for row in rows("device_1__zone__page1_nofields.json"))


def test_normalized_interface_url(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch)
    instance._records.update(adom=[{"name": "adom /%é", "oid": 42}], interface=[], zone=[])
    endpoint = "pm/config/adom/adom%20%2F%25%C3%A9/obj/dynamic/interface"
    fake.pages[endpoint] = rows("adom_B__normalized_interface__page1_nofields.json")
    actual = instance._fetch("normalized_interface")
    assert fake.requests[0]["json"]["params"][0]["url"] == endpoint
    assert all(row["adom"] == "adom /%é" and row["local_id"] == f"42/{row['name']}" for row in actual)


@pytest.mark.parametrize("mapped", [False, True])
def test_normalized_interface_requests(monkeypatch: pytest.MonkeyPatch, mapped: bool) -> None:
    mappings = [
        {
            "name": "inventory",
            "mapping": "normalized_interface",
            "fields": [{"name": "name", "mapping": "name"}, {"name": "adom", "mapping": "adom"}],
        }
    ]
    instance, fake = adapter(monkeypatch, mappings=mappings if mapped else [], adoms=["adom-b", "adom-c"], page_size=2)
    if mapped:
        instance.model_loader("inventory", NormalizedInterfaceModel)
        before = len(fake.requests)
        result = instance._fetch("normalized_interface")
        result[0]["mapped_interfaces"].append(["changed"])
        assert instance._fetch("normalized_interface")[0]["mapped_interfaces"] == []
        assert len(fake.requests) == before
    else:
        instance.load()
    params = [item["json"]["params"][0] for item in fake.requests]
    selected = [p for p in params if "/obj/dynamic/interface" in p["url"]]
    assert len(selected) == (6 if mapped else 0)
    if mapped:
        assert {p["url"] for p in selected} == {
            f"pm/config/adom/adom-{letter}/obj/dynamic/interface" for letter in ("b", "c")
        }
        for endpoint in {p["url"] for p in selected}:
            assert [p["range"] for p in selected if p["url"] == endpoint] == [[0, 2], [2, 2], [4, 2]]
        assert all("fields" not in p for p in selected)


@pytest.mark.parametrize("cached", [False, True])
def test_normalized_interface_mappings(monkeypatch: pytest.MonkeyPatch, cached: bool) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    if cached:
        instance._fetch("interface")
        instance._fetch("zone")
    before = len(fake.requests)
    actual = instance._fetch("normalized_interface")
    if cached:
        assert len(fake.requests) == before + 1
    assert actual[1]["mapped_interfaces"] == [["value-0803", "name-0007", "port1"]]
    assert actual[1]["mapped_zones"] == [["value-0803", "name-0007", "zone-050"]]
    assert (
        actual[1]["dynamic_mapping"] == rows("adom_B__normalized_interface__page1_nofields.json")[1]["dynamic_mapping"]
    )
    assert actual[0]["platform_mapping"]
    assert actual[0]["mapped_interfaces"] == actual[0]["mapped_zones"] == []
    # A same-name zone loses to an interface; an interface in a different VDOM cannot resolve.
    instance._records["zone"].append({"adom": "adom-b", "device": "value-0803", "vdom": "name-0007", "name": "port1"})
    del instance._records["normalized_interface"]
    assert instance._fetch("normalized_interface")[1]["mapped_zones"] == actual[1]["mapped_zones"]
    for row in instance._records["interface"]:
        row["vdom"] = ["other-vdom"]
    del instance._records["normalized_interface"]
    changed = instance._fetch("normalized_interface")[1]
    assert changed["mapped_interfaces"] == []
    assert changed["mapped_zones"] == [["value-0803", "name-0007", "port1"], ["value-0803", "name-0007", "zone-050"]]
    # A missing/empty scope VDOM means root, and matches the interface's own VDOM list.
    for row in instance._records["interface"]:
        row["vdom"] = ["root"]
    del instance._records["normalized_interface"]
    assert instance._fetch("normalized_interface")[1]["mapped_interfaces"] == [["value-0803", "root", "port1"]]


def test_unresolved_mappings_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"], page_size=3)
    warnings: list[dict[str, Any]] = []
    monkeypatch.setattr(fmg.log, "warning", lambda _message, **kwargs: warnings.append(kwargs))
    endpoint = "pm/config/adom/adom-b/obj/dynamic/interface"
    fake.pages[endpoint][1]["dynamic_mapping"][0]["local-intf"] += [f"missing-{i}" for i in range(7)]
    instance._fetch("normalized_interface")
    instance._fetch("normalized_interface")
    assert len(warnings) == 1
    assert warnings[0]["count"] == 9
    assert len(warnings[0]["examples"]) == 5
    assert warnings[0]["examples"][:2] == ["value-0803/name-0007/missing-local", "value-0803/name-0007/missing-0"]


@pytest.mark.parametrize("resource", ["device", "interface", "zone", "normalized_interface"])
def test_record_in_transforms(monkeypatch: pytest.MonkeyPatch, resource: str) -> None:
    expression = "{{ record['defmap-intf'] if record['default-mapping'] == 1 else None }}"
    instance, fake = adapter(
        monkeypatch,
        adoms=["adom-b"],
        mappings=[
            {
                "name": "inventory",
                "mapping": resource,
                "transforms": [{"field": "default_local_name", "expression": expression}],
                "fields": [{"name": "name", "mapping": "name"}, {"name": "default", "mapping": "default_local_name"}],
            }
        ],
    )
    instance._fetch(resource)
    endpoint_suffix = {
        "device": "/device",
        "interface": "/system/interface",
        "zone": "/system/zone",
        "normalized_interface": "/obj/dynamic/interface",
    }[resource]
    params = [r["json"]["params"][0] for r in fake.requests if r["json"]["params"][0]["url"].endswith(endpoint_suffix)]
    assert params
    assert all("fields" not in p for p in params)
    records = rows("adom_B__normalized_interface__page1_nofields.json")[2:]
    environments: list[fmg.Environment] = []
    original = fmg.FortimanagersyncModel._add_custom_filters

    def hook(_cls: type[fmg.FortimanagersyncModel], environment: fmg.Environment, item: dict[str, Any]) -> None:
        environments.append(environment)
        original(environment, item)

    monkeypatch.setattr(fmg.FortimanagersyncModel, "_add_custom_filters", classmethod(hook))
    mapping = instance.config.schema_mapping[0]
    actual = fmg.FortimanagersyncModel.transform_records(records, mapping)
    assert actual[0]["default_local_name"] == "wan1"
    assert "default_local_name" not in actual[1]
    assert actual[1]["defmap-intf"] == "wan2"
    assert environments[0] is not environments[1]
    assert environments[0].globals["record"] is not environments[1].globals["record"]


def test_synthetic_transform_fields_not_selected(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(
        monkeypatch,
        mappings=[
            {
                "name": "inventory",
                "mapping": "device",
                "transforms": [{"field": "keys", "expression": "{{ mapped_interfaces + mapped_zones }}"}],
                "fields": [{"name": "record", "mapping": "record"}],
            }
        ],
    )
    assert instance._device_fields() == ["name", "oid", "vdom"]


def test_normalized_interface_example_transforms(monkeypatch: pytest.MonkeyPatch) -> None:
    example = Path(__file__).resolve().parents[3] / "examples" / "fortimanager_to_infrahub" / "config.yml"
    mapping = next(
        item
        for item in yaml.safe_load(example.read_text())["schema_mapping"]
        if item["mapping"] == "normalized_interface"
    )
    instance, _ = adapter(monkeypatch, mappings=[mapping], adoms=["adom-b"])
    instance.model_loader("SecurityNormalizedInterface", NormalizedInterfaceModel)
    actual = cast("list[NormalizedInterfaceModel]", instance.get_all("inventory"))
    assert len(actual) == 4
    assert actual[1].interfaces == ["value-0803__name-0007__port1"]
    assert actual[1].device_zones == ["value-0803__name-0007__zone-050"]
    assert actual[2].default_mapping == "wan1"
    assert actual[3].default_mapping is None
    assert actual[0].interfaces == actual[0].device_zones == []


def test_package_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, page_size=2)
    instance._records["adom"] = [{"name": "adom /%é", "oid": 42}]
    tree = "pm/pkg/adom/adom%20%2F%25%C3%A9"
    status = "pm/config/adom/adom%20%2F%25%C3%A9/_package/status"
    fake.pages[tree] = rows("pkg_tree_folders.json")
    fake.pages[status] = []
    actual = instance._fetch("package")
    assert [r["json"]["params"][0]["url"] for r in fake.requests] == [tree, status]
    assert actual[0]["local_id"] == "42/5"
    assert actual[0]["adom"] == "adom /%é"


@pytest.mark.parametrize("mapped", [False, True])
def test_package_requests(monkeypatch: pytest.MonkeyPatch, mapped: bool) -> None:
    mapping = {"name": "inventory", "mapping": "package", "fields": [{"name": "name", "mapping": "name"}]}
    instance, fake = adapter(monkeypatch, mappings=[mapping] if mapped else [], adoms=["adom-b", "adom-c"], page_size=2)
    if mapped:
        instance.model_loader("inventory", InventoryModel)
        before = len(fake.requests)
        result = instance._fetch("package")
        result[1]["protected_vdoms"].clear()
        assert instance._fetch("package")[1]["protected_vdoms"]
        assert len(fake.requests) == before
    else:
        instance.load()
    params = [r["json"]["params"][0] for r in fake.requests]
    package_params = [p for p in params if p["url"].startswith("pm/pkg/")]
    status_params = [p for p in params if p["url"].endswith("/_package/status")]
    assert len(package_params) == (4 if mapped else 0)
    assert len(status_params) == (2 if mapped else 0)
    assert all("fields" not in p for p in package_params)
    assert all(set(p) == {"url"} for p in status_params)
    if mapped:
        assert [p["range"] for p in package_params if p["url"] == "pm/pkg/adom/adom-b"] == [[0, 2], [2, 2], [4, 2]]
        assert {p["url"] for p in package_params} == {"pm/pkg/adom/adom-b", "pm/pkg/adom/adom-c"}


def test_package_folders(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"], page_size=2)
    fake.pages["pm/pkg/adom/adom-b"] = rows("pkg_tree_folders.json")
    package = instance._fetch("package")[0]
    assert package["name"] == "nested/package"
    assert package["path"] == "folder-a/folder-b/nested/package"
    assert package["folder_path"] == "folder-a/folder-b"
    assert package["local_id"] == "10195/5"
    assert package["package settings"] == rows("pkg_tree_folders.json")[0]["subobj"][0]["subobj"][0]["package settings"]
    assert instance._fetch("package") == [package]


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("missing_vdom", [False, True])
def test_package_install_targets(monkeypatch: pytest.MonkeyPatch, cached: bool, missing_vdom: bool) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"], page_size=2)
    if cached:
        instance._fetch("device")
    if not missing_vdom:
        fake.pages["pm/pkg/adom/adom-b"] = fake.pages["pm/pkg/adom/adom-b"][:3]
    before = len([r for r in fake.requests if r["json"]["params"][0]["url"].endswith("/device")])
    result = instance._fetch("package")
    assert result[0]["folder_path"] is None
    assert result[0]["install_targets"] == result[0]["protected_vdoms"] == []
    assert result[1]["install_targets"] == [["value-0803", "name-0007"], ["value-0817", "name-0007"]]
    if missing_vdom:
        assert result[3]["install_targets"] == [["value-0803", "root"]]
        assert result[3]["protected_vdoms"] == [["value-0803", "root"]]
    after = len([r for r in fake.requests if r["json"]["params"][0]["url"].endswith("/device")])
    assert (after > before) == (missing_vdom and not cached)
    assert result[1]["scope member"] == rows("pkg_tree_B.json")[1]["scope member"]


@pytest.mark.parametrize("status_value", ["installed", "modified", "conflict", "out of sync", "unknown"])
@pytest.mark.parametrize("package_name", ["shared/two", "shared-one", "unmatched", None])
def test_package_protected_vdoms(monkeypatch: pytest.MonkeyPatch, status_value: str, package_name: str | None) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-a", "adom-b"], page_size=2)
    endpoint = "pm/config/adom/adom-b/_package/status"
    if package_name is None:
        fake.pages[endpoint] = []
    else:
        fake.pages[endpoint][0].update(pkg=package_name, status=status_value)
    result = instance._fetch("package")
    a = [r for r in result if r["adom"] == "adom-a"]
    b = [r for r in result if r["adom"] == "adom-b"]
    assert a[1]["protected_vdoms"] == [["value-0008", "name-0007"]]
    assert a[2]["protected_vdoms"] == a[2]["install_targets"]
    assert a[1]["name"] == b[1]["name"]
    assert a[1]["local_id"] != b[1]["local_id"]
    for row in b[1:3]:
        expected = deepcopy(row["install_targets"])
        if package_name in {"shared/two", "shared-one"} and row["name"] != package_name:
            expected.remove(["value-0803", "name-0007"])
        assert row["protected_vdoms"] == expected


@pytest.mark.parametrize("status_name", ["nested/package", "folder-a/folder-b/nested/package"])
def test_package_status_matches_name_or_path(monkeypatch: pytest.MonkeyPatch, status_name: str) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"], page_size=2)
    fake.pages["pm/pkg/adom/adom-b"] += rows("pkg_tree_folders.json")
    fake.pages["pm/config/adom/adom-b/_package/status"][0]["pkg"] = status_name
    result = instance._fetch("package")
    assert result[-1]["protected_vdoms"] == [["value-0803", "name-0007"]]
    assert all(["value-0803", "name-0007"] not in r["protected_vdoms"] for r in result[:-1])


def test_package_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-a", "adom-b"], page_size=2)
    warnings: list[dict[str, Any]] = []
    monkeypatch.setattr(fmg.log, "warning", lambda _message, **kwargs: warnings.append(kwargs))
    instance._fetch("package")
    instance._fetch("package")
    assert len(warnings) == 1
    warning = warnings[0]
    assert warning["conflicts"] == 4
    assert warning["resolved"] == warning["device_groups"] == 2
    assert warning["examples"][0] == {
        "vdom": "adom-a/value-0006/name-0007",
        "kept": ["shared/two"],
        "dropped": ["shared-one"],
    }
    assert warning["examples"][1]["kept"] == ["shared-one", "shared/two"]
    assert warning["examples"][1]["dropped"] == []


def test_package_warning_examples_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"], page_size=2)
    pairs = [{"name": "value-0803", "vdom": f"vdom-{i}"} for i in range(8)]
    for row in fake.pages["pm/pkg/adom/adom-b"][1:3]:
        row["scope member"] = deepcopy(pairs)
    warnings: list[dict[str, Any]] = []
    monkeypatch.setattr(fmg.log, "warning", lambda _message, **kwargs: warnings.append(kwargs))
    instance._fetch("package")
    assert warnings[0]["conflicts"] == 8
    assert warnings[0]["resolved"] == 0
    assert len(warnings[0]["examples"]) == 5


def test_package_conflicts_stay_within_adom(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-a", "adom-b"], page_size=2)
    # Identical target names across ADOMs must use their own status, even with no local conflict.
    a_tree = deepcopy(fake.pages["pm/pkg/adom/adom-a"][:3])
    fake.pages["pm/pkg/adom/adom-a"] = a_tree
    fake.pages["pm/pkg/adom/adom-b"] = deepcopy(a_tree[1:])
    fake.pages["pm/config/adom/adom-b/_package/status"] = deepcopy(fake.pages["pm/config/adom/adom-a/_package/status"])
    fake.pages["pm/config/adom/adom-b/_package/status"][0]["pkg"] = "shared-one"
    result = instance._fetch("package")
    a = [r for r in result if r["adom"] == "adom-a"]
    b = [r for r in result if r["adom"] == "adom-b"]
    pair = ["value-0006", "name-0007"]
    assert pair not in a[1]["protected_vdoms"]
    assert pair in a[2]["protected_vdoms"]
    assert pair in b[0]["protected_vdoms"]
    assert pair not in b[1]["protected_vdoms"]
    instance._records.pop("package")
    fake.pages["pm/pkg/adom/adom-b"] = fake.pages["pm/pkg/adom/adom-b"][:1]
    fake.pages["pm/config/adom/adom-b/_package/status"][0]["pkg"] = "unmatched"
    result = instance._fetch("package")
    assert pair in next(r for r in result if r["adom"] == "adom-b")["protected_vdoms"]


def test_package_example_transforms(monkeypatch: pytest.MonkeyPatch) -> None:
    example = Path(__file__).resolve().parents[3] / "examples" / "fortimanager_to_infrahub" / "config.yml"
    mapping = SchemaMappingModel(
        **next(item for item in yaml.safe_load(example.read_text())["schema_mapping"] if item["mapping"] == "package")
    )
    instance, _ = adapter(monkeypatch, mappings=[mapping.model_dump()], adoms=["adom-b"], page_size=2)
    original = instance._fetch("package")
    result = fmg.FortimanagersyncModel.transform_records(deepcopy(original), mapping)
    for source, transformed in zip(original, result, strict=True):
        settings = source["package settings"]
        assert transformed["package_name"] == f"{source['path']} (adom-b)"
        assert transformed["central_nat_on"] == (settings.get("central-nat") == 1)
        assert transformed["consolidated_on"] == (settings.get("consolidated-firewall-mode") == 1)
        assert transformed["ngfw"] == {0: "profile_based", 1: "policy_based"}.get(
            settings.get("ngfw-mode"), "profile_based"
        )
        assert transformed["vdom_keys"] == sorted("__".join(pair) for pair in source["protected_vdoms"])
        assert instance._mapped(transformed, mapping)["external_id"] == source["path"]


def test_package_added_fields_not_selected(monkeypatch: pytest.MonkeyPatch) -> None:
    added = ["path", "folder_path", "install_targets", "protected_vdoms"]
    instance, _ = adapter(
        monkeypatch,
        mappings=[
            {
                "name": "inventory",
                "mapping": "package",
                "transforms": [{"field": "keys", "expression": "{{ protected_vdoms | map('join', '__') | list }}"}],
                "fields": [{"name": field, "mapping": field} for field in [*added, "keys"]],
            }
        ],
    )
    fields = instance._resource_fields("package")
    assert fields is not None
    assert set(fields) == {"name", "type", "scope member", "keys"}


def test_failed_logout_keeps_read_error(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, token=None, username="reader", password="test-password")
    fake.queued = [
        capture("login_ip.json"),
        capture("sys_status__unknown_url.json"),
        capture("login_ip.json"),
        capture("sys_status__unknown_url.json"),
        capture("sys_status__unknown_url.json"),
    ]

    def load(_self: Any) -> None:
        instance.client.rows("sys/status")

    monkeypatch.setattr(fmg.DiffSyncMixin, "load", load)
    with pytest.raises(fmg.FortimanagerError, match=r"sys/status: code -11"):
        instance.load()
    assert fake.requests[-1]["json"]["params"] == [{"url": "sys/logout"}]
    assert instance.client.session is None


def test_failed_logout_after_successful_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, token=None, username="reader", password="test-password")
    fake.queued = [
        capture("login_ip.json"),
        capture("sys_status__page1_nofields.json"),
        capture("sys_status__unknown_url.json"),
    ]

    def load(_self: Any) -> None:
        instance.client.rows("sys/status")

    monkeypatch.setattr(fmg.DiffSyncMixin, "load", load)
    instance.load()
    assert fake.requests[-1]["json"]["params"] == [{"url": "sys/logout"}]
    assert instance.client.session is None


def test_empty_adoms_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match=r"nonempty list"):
        adapter(monkeypatch, adoms=[])


def test_repeated_full_page_stops_paging(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = client(monkeypatch, page_size=2)
    page = capture("dvmdb_adom__page1_nofields.json")
    page["body"]["result"][0]["data"] = page["body"]["result"][0]["data"][:2]
    fake.queued = [deepcopy(page), deepcopy(page)]
    with pytest.raises(fmg.FortimanagerError, match=r"dvmdb/adom: page at offset 2 holds only rows already read"):
        instance.rows("dvmdb/adom")
    assert len(fake.requests) == 2


@pytest.mark.parametrize("token", ["test-api-key", None])
def test_netrc_never_replaces_auth(monkeypatch: pytest.MonkeyPatch, token: str | None) -> None:
    settings: dict[str, Any] = {"token": token} if token else {"token": None, "username": "u", "password": "p"}
    instance, _ = client(monkeypatch, **settings)
    monkeypatch.setattr(requests.sessions, "get_netrc_auth", lambda *_args, **_kwargs: ("netrc-user", "netrc-pass"))
    prepared = instance.http.prepare_request(requests.Request("POST", instance.url, json={}, auth=instance.auth))
    if token:
        assert prepared.headers["Authorization"] == f"Bearer {token}"
    else:
        assert "Authorization" not in prepared.headers


def test_transform_output_keeps_record_value(monkeypatch: pytest.MonkeyPatch) -> None:
    mapping = {
        "name": "inventory",
        "mapping": "interface",
        "transforms": [{"field": "description", "expression": "{{ 'uplink' if name == 'wan1' else None }}"}],
        "fields": [{"name": "name", "mapping": "name"}, {"name": "description", "mapping": "description"}],
    }
    instance, fake = adapter(monkeypatch, mappings=[mapping], adoms=["adom-b"])
    for endpoint, data in fake.pages.items():
        if endpoint.endswith("/global/system/interface"):
            for row in data:
                row["description"] = f"from-fmg-{row['name']}"
    records = fmg.FortimanagersyncModel.transform_records(
        records=instance._fetch("interface"), schema_mapping=SchemaMappingModel.model_validate(mapping)
    )
    assert records
    for record in records:
        expected = "uplink" if record["name"] == "wan1" else f"from-fmg-{record['name']}"
        assert record["description"] == expected


def test_package_slash_name_does_not_collide_with_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"], page_size=50)
    member = [{"name": "value-0803", "vdom": "name-0007"}]
    fake.pages["pm/pkg/adom/adom-b"] = [
        {"name": "branch/edge", "type": "pkg", "oid": 1, "scope member": member},
        {
            "name": "branch",
            "type": "folder",
            "subobj": [{"name": "edge", "type": "pkg", "oid": 2, "scope member": member}],
        },
    ]
    fake.pages["pm/config/adom/adom-b/_package/status"] = [
        {"dev": "value-0803", "vdom": "name-0007", "pkg": "branch/edge"}
    ]
    packages = instance._fetch("package")
    assert packages[0]["local_id"] != packages[1]["local_id"]
    # The status names one path that both packages share, so neither loses the VDOM.
    assert all(p["protected_vdoms"] == [["value-0803", "name-0007"]] for p in packages)


def test_same_name_in_two_folders_is_not_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"], page_size=50)
    member = [{"name": "value-0803", "vdom": "name-0007"}]
    fake.pages["pm/pkg/adom/adom-b"] = [
        {
            "name": f"f{index}",
            "type": "folder",
            "subobj": [{"name": "edge", "type": "pkg", "oid": index, "scope member": member}],
        }
        for index in (1, 2)
    ]
    fake.pages["pm/config/adom/adom-b/_package/status"] = [{"dev": "value-0803", "vdom": "name-0007", "pkg": "edge"}]
    warnings: list[dict[str, Any]] = []
    monkeypatch.setattr(fmg.log, "warning", lambda _event, **kw: warnings.append(kw))
    packages = instance._fetch("package")
    assert all(p["protected_vdoms"] == [["value-0803", "name-0007"]] for p in packages)
    assert warnings[0]["conflicts"] == 1
    assert warnings[0]["resolved"] == 0


def test_reordered_repeated_page_stops_paging(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = client(monkeypatch, page_size=2)
    page = capture("dvmdb_adom__page1_nofields.json")
    first = page["body"]["result"][0]["data"][:2]
    fake.queued = []
    for data in (first, first[::-1]):
        answer = deepcopy(page)
        answer["body"]["result"][0]["data"] = deepcopy(data)
        fake.queued.append(answer)
    with pytest.raises(fmg.FortimanagerError, match=r"offset 2 holds only rows already read"):
        instance.rows("dvmdb/adom")


@pytest.mark.parametrize("value", [{}, "", 0, False])
def test_falsy_malformed_vdom_list_rejected(monkeypatch: pytest.MonkeyPatch, value: Any) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-b"])
    devices = instance._fetch("device")
    devices[0]["vdom"] = value
    instance._records["device"] = devices
    with pytest.raises(fmg.FortimanagerError, match=r"malformed inline VDOM list"):
        instance._fetch("vdom")


def test_status_name_matching_top_level_and_folder_package_is_not_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"], page_size=50)
    member = [{"name": "value-0803", "vdom": "name-0007"}]
    fake.pages["pm/pkg/adom/adom-b"] = [
        {"name": "edge", "type": "pkg", "oid": 1, "scope member": member},
        {"name": "f", "type": "folder", "subobj": [{"name": "edge", "type": "pkg", "oid": 2, "scope member": member}]},
    ]
    fake.pages["pm/config/adom/adom-b/_package/status"] = [{"dev": "value-0803", "vdom": "name-0007", "pkg": "edge"}]
    packages = instance._fetch("package")
    # "edge" is both the top-level path and the folder package's name, so neither loses the VDOM.
    assert all(p["protected_vdoms"] == [["value-0803", "name-0007"]] for p in packages)


def test_example_zone_members_are_sorted() -> None:
    example = Path(__file__).resolve().parents[3] / "examples" / "fortimanager_to_infrahub" / "config.yml"
    mapping = SchemaMappingModel(
        **next(item for item in yaml.safe_load(example.read_text())["schema_mapping"] if item["mapping"] == "zone")
    )
    record = {"name": "z", "device": "fw", "vdom": "root", "interface": ["port3", "port1", "port2"]}
    result = fmg.FortimanagersyncModel.transform_records([record], mapping)
    assert result[0]["member_keys"] == ["fw__root__port1", "fw__root__port2", "fw__root__port3"]


def login_answer(session: str) -> dict[str, Any]:
    answer = capture("login_ip.json")
    answer["body"]["session"] = session
    return answer


def session_client(
    monkeypatch: pytest.MonkeyPatch, **settings: Any
) -> tuple[fmg.FortimanagerClient, CaptureSession, list[dict[str, Any]]]:
    instance, fake = client(monkeypatch, token=None, username="reader", password="test-password", **settings)
    warnings: list[dict[str, Any]] = []
    monkeypatch.setattr(fmg.log, "warning", lambda message, **kwargs: warnings.append({"message": message, **kwargs}))
    fake.queued = [login_answer("first-session")]
    instance.login()
    return instance, fake, warnings


def urls(fake: CaptureSession) -> list[str]:
    return [item["json"]["params"][0]["url"] for item in fake.requests]


def test_relogin_after_refused_session(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(
        monkeypatch,
        mappings=[{"name": "inventory", "mapping": "device", "fields": [{"name": "name", "mapping": "name"}]}],
        token=None,
        username="reader",
        password="test-password",
        adoms=["adom-b"],
    )
    warnings: list[dict[str, Any]] = []
    monkeypatch.setattr(fmg.log, "warning", lambda message, **kwargs: warnings.append({"message": message, **kwargs}))
    monkeypatch.setattr(type(instance), "top_level", ["inventory"])
    monkeypatch.setattr(instance, "inventory", InventoryModel, raising=False)
    fake.queued = [
        login_answer("first-session"),
        capture("sys_status__unknown_url.json"),
        login_answer("second-session"),
    ]
    instance.load()
    assert len(instance.get_all("inventory")) == 6
    assert urls(fake)[:4] == ["sys/login/user", "dvmdb/adom", "sys/login/user", "dvmdb/adom"]
    assert fake.requests[3]["json"]["params"] == fake.requests[1]["json"]["params"]
    assert "session" not in fake.requests[2]["json"]
    assert all(item["json"]["session"] == "second-session" for item in fake.requests[3:])
    # The refused session is dropped without a logout; the final logout closes the new session.
    assert urls(fake).count("sys/logout") == 1
    assert urls(fake)[-1] == "sys/logout"
    assert warnings == [
        {
            "message": "FortiManager session refused; logging in again",
            "endpoint": "dvmdb/adom",
            "relogin": 1,
            "max_relogins": 5,
        }
    ]
    assert instance.client.session is None


def test_relogin_repeat_refused_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake, warnings = session_client(monkeypatch)
    refused = capture("sys_status__unknown_url.json")
    fake.queued = [refused, login_answer("second-session"), refused]
    with pytest.raises(fmg.FortimanagerError, match=r"sys/status: code -11"):
        instance.rows("sys/status")
    assert urls(fake) == ["sys/login/user", "sys/status", "sys/login/user", "sys/status"]
    assert len(warnings) == 1
    assert instance.session == "second-session"


@pytest.mark.parametrize("cap", [0, 1, 3])
def test_relogin_cap(monkeypatch: pytest.MonkeyPatch, cap: int) -> None:
    instance, fake, warnings = session_client(monkeypatch, max_relogins=cap)
    for _ in range(cap):
        fake.queued = [capture("sys_status__unknown_url.json")]
        assert instance.rows("sys/status")
    fake.queued = [capture("sys_status__unknown_url.json")]
    with pytest.raises(fmg.FortimanagerError, match=r"sys/status: code -11"):
        instance.rows("sys/status")
    assert urls(fake).count("sys/login/user") == cap + 1
    assert urls(fake)[-1] == "sys/status"
    assert [item["relogin"] for item in warnings] == list(range(1, cap + 1))
    assert all(item["max_relogins"] == cap for item in warnings)


def test_token_auth_never_relogins(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = client(monkeypatch, username="reader", password="test-password")
    fake.queued = [capture("sys_status__unknown_url.json")]
    with pytest.raises(fmg.FortimanagerError, match=r"sys/status: code -11"):
        instance.rows("sys/status")
    assert urls(fake) == ["sys/status"]
    assert instance.relogins == 0


@pytest.mark.parametrize(
    ("failed_login", "error"),
    [("sys_status__unknown_url.json", r"sys/login/user: code -11"), ("login.json", r"HTTP 503")],
)
def test_failed_relogin_raises_at_once(monkeypatch: pytest.MonkeyPatch, failed_login: str, error: str) -> None:
    instance, fake, warnings = session_client(monkeypatch)
    fake.queued = [capture("sys_status__unknown_url.json"), capture(failed_login)]
    with pytest.raises(fmg.FortimanagerError, match=error):
        instance.rows("sys/status")
    assert urls(fake) == ["sys/login/user", "sys/status", "sys/login/user"]
    assert len(warnings) == 1
    assert instance.session is None
    instance.logout()  # Neither the refused session nor a failed login is logged out.
    assert len(fake.requests) == 3


def test_relogin_sessions_redacted(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    instance, fake, warnings = session_client(monkeypatch)
    refused = capture("sys_status__unknown_url.json")
    leaked = deepcopy(refused)
    leaked["body"]["result"][0]["status"]["message"] = "first-session second-session test-password"
    fake.queued = [refused, login_answer("second-session"), leaked]
    with pytest.raises(fmg.FortimanagerError) as error:
        instance.rows("sys/status")
    text = str(error.value) + caplog.text + repr(warnings)
    assert "<redacted> <redacted> <redacted>" in str(error.value)
    assert all(secret not in text for secret in ("first-session", "second-session", "test-password", "reader"))


@pytest.mark.parametrize("value", [-1, 1.5, "5", True, None])
def test_max_relogins_validated(value: Any) -> None:
    with pytest.raises(ValueError, match=r"max_relogins must be a non-negative integer"):
        fmg.FortimanagerClient({"url": "https://192.0.2.10", "token": "test-api-key", "max_relogins": value})


@pytest.mark.parametrize(("settings", "expected"), [({}, 5), ({"max_relogins": 0}, 0), ({"max_relogins": 12}, 12)])
def test_max_relogins_setting(settings: dict[str, Any], expected: int) -> None:
    instance = fmg.FortimanagerClient({"url": "https://192.0.2.10", "token": "test-api-key", **settings})
    assert instance.max_relogins == expected


@pytest.fixture
def ca_bundle(tmp_path: Path) -> str:
    path = tmp_path / "ca.pem"
    path.write_text("-----BEGIN CERTIFICATE-----\ninvented\n-----END CERTIFICATE-----\n")
    return str(path)


@pytest.mark.parametrize("value", [True, False, "bundle"])
def test_verify_ssl_reaches_requests(monkeypatch: pytest.MonkeyPatch, ca_bundle: str, value: bool | str) -> None:
    expected = ca_bundle if value == "bundle" else value
    instance, fake = client(monkeypatch, verify_ssl=expected)
    instance.rows("sys/status")
    assert [item["verify"] for item in fake.requests] == [expected]


def test_ca_bundle_environment_overrides_setting(monkeypatch: pytest.MonkeyPatch, ca_bundle: str) -> None:
    monkeypatch.setenv("FORTIMANAGER_CA_BUNDLE", ca_bundle)
    instance, fake = client(monkeypatch, verify_ssl=False)
    instance.rows("sys/status")
    assert instance.verify_ssl == ca_bundle
    assert fake.requests[0]["verify"] == ca_bundle


@pytest.mark.parametrize("value", ["", "missing.pem", "directory", "true", 1, None, ["ca.pem"]])
def test_verify_ssl_validated(tmp_path: Path, value: Any) -> None:
    if value == "missing.pem":
        value = str(tmp_path / value)
    elif value == "directory":
        value = str(tmp_path)
    with pytest.raises(ValueError, match=r"verify_ssl must be true, false or the path of an existing CA bundle file"):
        fmg.FortimanagerClient({"url": "https://192.0.2.10", "token": "test-api-key", "verify_ssl": value})


def test_ca_bundle_environment_validated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FORTIMANAGER_CA_BUNDLE", str(tmp_path / "missing.pem"))
    with pytest.raises(ValueError, match=r"existing CA bundle file"):
        fmg.FortimanagerClient({"url": "https://192.0.2.10", "token": "test-api-key", "verify_ssl": True})


def test_verification_off_warns_once(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake, logged = session_client(monkeypatch, verify_ssl=False)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for _ in range(3):
            instance.rows("sys/status")
        instance.logout()
        # The suppression covers this client's requests only.
        warnings.warn("Unverified HTTPS request", InsecureRequestWarning, stacklevel=1)
    assert len(fake.requests) == 5
    assert [item.category for item in caught] == [InsecureRequestWarning]
    assert logged == [
        {
            "message": "FortiManager certificate verification is off",
            "hint": "set verify_ssl or FORTIMANAGER_CA_BUNDLE to the path of a CA bundle file to turn it on",
        }
    ]


@pytest.mark.parametrize("value", [True, "bundle"])
def test_verification_on_does_not_warn(monkeypatch: pytest.MonkeyPatch, ca_bundle: str, value: bool | str) -> None:
    instance, fake, logged = session_client(monkeypatch, verify_ssl=ca_bundle if value == "bundle" else value)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        instance.rows("sys/status")
        instance.logout()
    assert len(fake.requests) == 3
    assert caught == []
    assert logged == []


def tls_error(inner: BaseException) -> requests.exceptions.SSLError:
    """Chain the errors as Requests and urllib3 raise them for a failed TLS handshake."""
    wrapped = Urllib3SSLError(inner)
    wrapped.__context__ = inner
    retry = MaxRetryError(HTTPSConnectionPool("192.0.2.10", 443), "/jsonrpc", wrapped)
    retry.__cause__ = wrapped
    error = requests.exceptions.SSLError(retry)
    error.__context__ = retry
    return error


def verify_error(message: str) -> ssl.SSLCertVerificationError:
    error = ssl.SSLCertVerificationError(
        1, f"[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: {message} (_ssl.c:1035)"
    )
    error.verify_message = message
    error.verify_code = 20
    error.reason = "CERTIFICATE_VERIFY_FAILED"
    return error


@pytest.mark.parametrize("verify", [True, "bundle"])
def test_tls_verification_failure_reason(monkeypatch: pytest.MonkeyPatch, ca_bundle: str, verify: bool | str) -> None:
    instance, fake = client(monkeypatch, verify_ssl=ca_bundle if verify == "bundle" else verify)
    fake.queued.append(tls_error(verify_error("unable to get local issuer certificate")))
    with pytest.raises(fmg.FortimanagerError) as error:
        instance.rows("sys/status")
    assert str(error.value) == (
        "FortiManager: sys/status: TLS verification failed: certificate verify failed: "
        "unable to get local issuer certificate; set verify_ssl or FORTIMANAGER_CA_BUNDLE to a CA bundle "
        "that holds the CA that issued the FortiManager certificate"
    )
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (
            tls_error(ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] wrong version number (_ssl.c:1006)")),
            "[SSL: WRONG_VERSION_NUMBER] wrong version number",
        ),
        (requests.exceptions.SSLError("handshake interrupted"), "handshake interrupted"),
    ],
)
def test_tls_protocol_failure_reason(
    monkeypatch: pytest.MonkeyPatch, failure: requests.exceptions.SSLError, reason: str
) -> None:
    instance, fake = client(monkeypatch)
    fake.queued.append(failure)
    with pytest.raises(fmg.FortimanagerError) as error:
        instance.rows("sys/status")
    assert str(error.value) == f"FortiManager: sys/status: TLS or protocol failure: {reason}"
    assert "FORTIMANAGER_CA_BUNDLE" not in str(error.value)


def test_tls_reason_redacted_and_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = client(monkeypatch, password="secret-password")
    instance.session = "secret-session"
    message = "test-api-key\nsecret-password\tsecret-session " + "x" * 500
    fake.queued.append(tls_error(verify_error(message)))
    with pytest.raises(fmg.FortimanagerError) as error:
        instance.rows("sys/status")
    text = str(error.value)
    assert all(secret not in text for secret in ("test-api-key", "secret-password", "secret-session"))
    assert "certificate verify failed: <redacted> <redacted> <redacted> xxx" in text
    assert "\n" not in text
    assert "\t" not in text
    prefix = "FortiManager: sys/status: TLS verification failed: "
    reason = text.removeprefix(prefix).removesuffix(fmg.CA_BUNDLE_HINT)
    assert len(reason) == fmg.MAX_TLS_REASON
    assert reason.endswith("...")


# Firewall objects and policies: synthetic adom-b tables (fw_*.json) in the shape of FortiManager 7.4 answers.
FIREWALL_ADOM = "pm/config/adom/adom-b"
SHARED_ONE = f"{FIREWALL_ADOM}/pkg/shared-one/firewall/policy"
SHARED_TWO = f"{FIREWALL_ADOM}/pkg/shared%2Ftwo/firewall/policy"
BLOCK = f"{FIREWALL_ADOM}/pblock/blk-common/firewall/policy"


def logs(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, dict[str, Any]]]:
    lines: list[tuple[str, str, dict[str, Any]]] = []
    for level in ("debug", "info", "warning"):
        monkeypatch.setattr(
            fmg.log, level, lambda message, _level=level, **kwargs: lines.append((_level, message, kwargs))
        )
    return lines


def firewall_lines(lines: list[tuple[str, str, dict[str, Any]]], level: str) -> list[dict[str, Any]]:
    return [kwargs for line_level, message, kwargs in lines if line_level == level and "firewall" in message]


def reasons(lines: list[tuple[str, str, dict[str, Any]]], prefix: str = "shared/two/") -> list[str]:
    """The reasons of the policies not kept in one package, which the tests change."""
    debug = firewall_lines(lines, "debug")
    return [line["reason"] for line in debug if line["resource"] == "policy" and line["name"].startswith(prefix)]


def mapped(*resources: str) -> list[dict[str, Any]]:
    """Map resources, so that one build reads them all, as a sync run does."""
    return [{"name": f"model-{resource}", "mapping": resource, "fields": []} for resource in resources]


def by_name(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {row["name"]: row for row in records}


def policies(instance: fmg.FortimanagersyncAdapter) -> dict[tuple[str, str], dict[str, Any]]:
    return {(row["package_path"], row["rule_name"]): row for row in instance._fetch("policy")}


@pytest.mark.parametrize(
    "endpoint",
    [
        *[f"{FIREWALL_ADOM}/{table}" for table in fmg.OBJECT_TABLES.values()],
        SHARED_ONE,
        SHARED_TWO,
        f"{FIREWALL_ADOM}/pkg/folder-a/folder-b/nested%2Fpackage/firewall/policy",
        BLOCK,
    ],
)
def test_firewall_urls_allowed(endpoint: str) -> None:
    assert fmg.FortimanagerClient._allowed("get", endpoint)


def test_firewall_tables_read_once_per_adom(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    for resource in fmg.FIREWALL_RESOURCES:
        instance._fetch(resource)
    instance._fetch("internet_service")
    params = [r["json"]["params"][0] for r in fake.requests]
    firewall = [p for p in params if "/firewall/" in p["url"]]
    urls = [p["url"] for p in firewall]
    assert len(urls) == len(set(urls)) == 13
    # The block is placed in two packages and read once.
    assert urls.count(BLOCK) == 1
    assert all(p["verbose"] == 1 for p in firewall)
    assert all(p["option"] == ["scope member"] for p in firewall if p["url"].endswith("/firewall/policy"))
    assert all("option" not in p for p in firewall if "/obj/" in p["url"])
    assert all("fields" not in p for p in firewall)


@pytest.mark.parametrize(
    ("resource", "tables"),
    [
        ("address", ["address"]),
        ("vip", ["vip"]),
        ("service", ["service/custom"]),
        ("address_group", ["address", "vip", "addrgrp", "vipgrp", "address6", "addrgrp6"]),
        ("service_group", ["service/custom", "service/group"]),
    ],
)
def test_firewall_reads_only_needed_tables(monkeypatch: pytest.MonkeyPatch, resource: str, tables: list[str]) -> None:
    instance, fake = adapter(
        monkeypatch, adoms=["adom-b"], mappings=[{"name": "inventory", "mapping": resource, "fields": []}]
    )
    instance._fetch(resource)
    urls = {r["json"]["params"][0]["url"] for r in fake.requests}
    assert {url for url in urls if "/firewall/" in url} == {f"{FIREWALL_ADOM}/obj/firewall/{t}" for t in tables}
    assert not any("/pkg" in url or "/device" in url for url in urls)


def test_firewall_not_read_when_unmapped(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(
        monkeypatch, adoms=["adom-b"], mappings=[{"name": "inventory", "mapping": "device", "fields": []}]
    )
    instance._fetch("device")
    instance._fetch("package")
    assert not any("/firewall/" in r["json"]["params"][0]["url"] for r in fake.requests)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("all", {"address_type": "subnet", "prefix": "0.0.0.0/0", "address": None}),
        ("net-a", {"address_type": "subnet", "prefix": "192.0.2.0/24", "address": None}),
        ("host-a", {"address_type": "host", "prefix": None, "address": "192.0.2.10/32"}),
        (
            "range-a",
            {"address_type": "range", "start_address": "198.51.100.10/32", "end_address": "198.51.100.20/32"},
        ),
        ("fqdn-a", {"address_type": "fqdn", "fqdn": "www.example.com", "prefix": None}),
        # Per-device values exist; the ADOM-level subnet is kept.
        ("dm-a", {"address_type": "subnet", "prefix": "203.0.113.0/25"}),
    ],
)
def test_address_mapping(monkeypatch: pytest.MonkeyPatch, name: str, expected: dict[str, Any]) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-b"])
    row = by_name(instance._fetch("address"))[name]
    assert {key: row[key] for key in expected} == expected
    assert row["local_id"] == f"10195/{name}"
    assert row["adom"] == "adom-b"


@pytest.mark.parametrize(
    ("subnet", "expected"),
    [
        ("192.0.2.0 255.255.255.0", "192.0.2.0/24"),
        ("192.0.2.0/24", "192.0.2.0/24"),
        (["192.0.2.7", "255.255.255.0"], "192.0.2.0/24"),
        (["192.0.2.0"], None),
        ("not-an-address", None),
        (None, None),
    ],
)
def test_address_subnet_forms(subnet: Any, expected: str | None) -> None:
    row = {"name": "a", "type": "ipmask", "subnet": subnet}
    reason = fmg.FortimanagersyncAdapter._map_address(row)
    assert (row["prefix"], reason) == (expected, None if expected else "invalid_value")


def test_address_not_kept_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-b"])
    lines = logs(monkeypatch)
    assert set(by_name(instance._fetch("address"))) == {"all", "net-a", "host-a", "range-a", "fqdn-a", "dm-a"}
    reasons = {line["name"]: line["reason"] for line in firewall_lines(lines, "debug")}
    assert reasons == {
        **dict.fromkeys(("geo-a", "wild-a", "dyn-a", "isub-a", "mac-a", "wfqdn-a", "rtag-a"), "unsupported_type"),
        # An enum integer is not tied to a name without verbose.
        "int-a": "unrecognized_value",
        "bad-a": "invalid_value",
    }
    (info,) = firewall_lines(lines, "info")
    assert info["objects_with_per_device_values"] == 1


def test_address_group_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-b"])
    lines = logs(monkeypatch)
    groups = by_name(instance._fetch("address_group"))
    assert {name: row["members"] for name, row in groups.items()} == {
        "grp-web": ["host-a", "net-a"],
        # Groups in groups and VIPs are members; the list is sorted.
        "grp-nested": ["grp-web", "range-a", "vip-a"],
    }
    debug = firewall_lines(lines, "debug")
    assert {line["name"]: line["reason"] for line in debug if line["resource"] == "address_group"} == {
        "grp-bad": "member_not_kept",
        "grp-missing": "member_not_found",
        "grp-cycle-1": "cycle",
        "grp-cycle-2": "cycle",
        "grp-self": "cycle",
        "grp-above-cycle": "member_not_kept",
        "grp-excl": "exclude_members",
        "grp-v6": "member_not_kept",
        "grp-vipgrp": "member_not_kept",
        "grp-above-bad": "member_not_kept",
    }


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("HTTP", ("tcp_udp_sctp", "80", None, None)),
        ("DNS", ("tcp_udp_sctp", "53", "53", None)),
        ("RANGE", ("tcp_udp_sctp", "1000-2000:1024-65535 3000", None, None)),
        ("PING", ("icmp", None, None, 8)),
        ("ICMP-ANY", ("icmp", None, None, None)),
        ("ESP", ("ip", None, None, None)),
    ],
)
def test_service_mapping(monkeypatch: pytest.MonkeyPatch, name: str, expected: tuple[Any, ...]) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-b"])
    row = by_name(instance._fetch("service"))[name]
    assert (row["service_protocol"], row["tcp_ports"], row["udp_ports"], row["icmp_type"]) == expected
    # FortiManager has no field that marks a service as predefined.
    assert row["predefined"] is False


def test_service_and_group_not_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-b"])
    lines = logs(monkeypatch)
    groups = by_name(instance._fetch("service_group"))
    assert {name: row["members"] for name, row in groups.items()} == {
        "grp-svc-web": ["DNS", "HTTP"],
        "grp-svc-nested": ["PING", "grp-svc-web"],
    }
    assert {(line["resource"], line["name"]): line["reason"] for line in firewall_lines(lines, "debug")} == {
        ("service", "SCTP-A"): "sctp_ports",
        ("service", "PING6"): "unsupported_protocol",
        ("service", "INT-P"): "unrecognized_value",
        ("service_group", "grp-svc-bad"): "member_not_kept",
        ("service_group", "grp-svc-missing"): "member_not_found",
    }


def test_vip_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-b"])
    lines = logs(monkeypatch)
    vips = by_name(instance._fetch("vip"))
    assert {name: (row["external_ip"], row["mapped_ip"]) for name, row in vips.items()} == {
        "vip-a": ("203.0.113.10", "192.0.2.50"),
        # The first mapped range.
        "vip-range": ("203.0.113.20-203.0.113.21", "192.0.2.60-192.0.2.61"),
    }
    assert {line["name"]: line["reason"] for line in firewall_lines(lines, "debug")} == {
        "vip-pf": "port_forwarding",
        "vip-lb": "missing_ip",
    }


def test_group_verdicts_cycles_and_depth() -> None:
    chain = [{"name": f"g{i}", "member": [f"g{i + 1}"]} for i in range(200)] + [{"name": "g200", "member": ["a"]}]
    verdicts = fmg.FortimanagersyncAdapter._group_verdicts(chain, {"a"}, {"a"})
    assert set(verdicts.values()) == {None}
    loop = [{"name": "x", "member": ["y"]}, {"name": "y", "member": ["z"]}, {"name": "z", "member": ["x", "a"]}]
    loop.append({"name": "outer", "member": ["a", "x"]})
    verdicts = fmg.FortimanagersyncAdapter._group_verdicts(loop, {"a"}, {"a"})
    assert verdicts == {"x": "cycle", "y": "cycle", "z": "cycle", "outer": "member_not_kept"}


def test_policy_order_and_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-b"])
    rows = instance._fetch("policy")
    actual = [(row["package_path"], row["order"], row["rule_name"], row["block"]) for row in rows]
    assert actual == [
        ("shared-one", 10, "allow-web", None),
        # The placement row is not a policy: the block's policies take its position.
        ("shared-one", 20, "blk-allow", "blk-common"),
        ("shared-one", 30, "blk-deny", "blk-common"),
        # The name falls back to the policy ID; a repeated name gets the policy ID appended.
        ("shared-one", 40, "2", None),
        ("shared-one", 50, "allow-web (3)", None),
        ("shared-one", 60, "internet", None),
        ("shared/two", 10, "blk-allow", "blk-common"),
        ("shared/two", 20, "blk-deny", "blk-common"),
        ("shared/two", 30, "local", None),
    ]
    # Positions count every policy, kept or not, so a policy left out does not move the ones after it.
    assert len(rows) == 9
    assert {row["local_id"] for row in rows} >= {"10195/2/blk-common/100", "10195/3/blk-common/100", "10195/2/2"}
    assert len({row["local_id"] for row in rows}) == len(rows)


def test_policy_names_and_duplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    template = fake.pages[SHARED_TWO][1]
    fake.pages[SHARED_TWO] = [
        {**template, "policyid": 7, "name": "web"},
        {**template, "policyid": 8, "name": "web (9)"},
        {**template, "policyid": 9, "name": "web"},
        {key: value for key, value in template.items() if key != "name"} | {"policyid": 10},
        {**template, "policyid": 11, "name": "web"},
    ]
    lines = logs(monkeypatch)
    names = [row["rule_name"] for row in instance._fetch("policy") if row["package_path"] == "shared/two"]
    assert names == ["web", "web (9)", "10", "web (11)"]
    assert reasons(lines) == ["duplicate_name"]


def test_policy_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    row = policies(instance)["shared-one", "allow-web"]
    raw = fake.pages[SHARED_ONE][0]
    assert {
        key: row[key]
        for key in (
            "rule_action",
            "enabled",
            "nat_enabled",
            "log_traffic",
            "section",
            "schedule_name",
            "comments",
            "policyid",
            "uuid",
            "av_profile",
            "ips_sensor",
            "webfilter_profile",
            "application_list",
            "ssl_ssh_profile",
            "profile_group",
            "install_on",
            "sources",
            "destinations",
            "services",
            "source_interfaces",
            "destination_interfaces",
            "package",
            "adom",
        )
    } == {
        "rule_action": "allow",
        "enabled": True,
        "nat_enabled": True,
        "log_traffic": "all",
        "section": "Section A",
        "schedule_name": "always",
        "comments": "Web access",
        "policyid": 1,
        "uuid": raw["uuid"],
        "av_profile": "default",
        "ips_sensor": "default",
        "webfilter_profile": "default",
        "application_list": "default",
        "ssl_ssh_profile": "certificate-inspection",
        "profile_group": None,
        "install_on": [],
        "sources": ["grp-web"],
        "destinations": ["all"],
        "services": ["grp-svc-web"],
        "source_interfaces": ["normalized-2"],
        # `any` gives an empty list.
        "destination_interfaces": [],
        "package": "shared-one",
        "adom": "adom-b",
    }
    disabled = policies(instance)["shared-one", "allow-web (3)"]
    assert (disabled["enabled"], disabled["log_traffic"], disabled["rule_action"]) == (False, "utm", "allow")
    deny = policies(instance)["shared-one", "2"]
    assert (deny["rule_action"], deny["log_traffic"], deny["install_on"]) == (
        "deny",
        "disable",
        [["value-0803", "name-0007"]],
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("enable", True),
        ("disable", False),
        ("Enable", True),
        (1, True),
        (0, False),
        (None, False),
        (2, None),
        ("x", None),
    ],
)
def test_flag_values(value: Any, expected: bool | None) -> None:
    assert fmg._flag(value, default=False) is expected


@pytest.mark.parametrize(
    ("srcintf", "scope", "expected"),
    [
        # A normalized interface of the ADOM.
        (["normalized-2"], [], ["normalized-2"]),
        (["any"], [], []),
        # A FortiGate interface and a zone, through the per-device mapping of the VDOM in Install On.
        (["port1"], [{"name": "value-0803", "vdom": "name-0007"}], ["normalized-2"]),
        (["zone-050"], [{"name": "value-0803", "vdom": "name-0007"}], ["normalized-2"]),
        # The default mapping on a VDOM without a per-device mapping.
        (["wan1"], [{"name": "value-0817", "vdom": "name-0007"}], ["normalized-3"]),
        # Without Install On, every install target of the package must resolve: value-0817 has no port1.
        (["port1"], [], "interface_not_found"),
        # value-0803 has no wan1.
        (["wan1"], [{"name": "value-0803", "vdom": "name-0007"}], "interface_not_found"),
        (["no-such-interface"], [], "interface_not_found"),
    ],
)
def test_policy_interface_resolution(
    monkeypatch: pytest.MonkeyPatch, srcintf: list[str], scope: list[dict[str, str]], expected: list[str] | str
) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    fake.pages[SHARED_TWO] = [{**fake.pages[SHARED_TWO][1], "srcintf": srcintf, "_scope": scope}]
    lines = logs(monkeypatch)
    rows = [row for row in instance._fetch("policy") if row["package_path"] == "shared/two"]
    if isinstance(expected, str):
        assert rows == []
        assert reasons(lines) == [expected]
    else:
        assert rows[0]["source_interfaces"] == expected


def normalized_records(instance: fmg.FortimanagersyncAdapter) -> dict[str, dict[str, Any]]:
    """Read the normalized interfaces once and return the cached rows by name, to change them in place."""
    instance._fetch("normalized_interface")
    return by_name(instance._records["normalized_interface"])


def test_policy_interface_conflicts(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    normalized = normalized_records(instance)
    # Two normalized interfaces map port1 of the same VDOM.
    extra = {**deepcopy(normalized["normalized-2"]), "name": "normalized-5", "local_id": "10195/normalized-5"}
    instance._records["normalized_interface"].append(extra)
    template = fake.pages[SHARED_TWO][1]
    fake.pages[SHARED_TWO] = [
        {**template, "srcintf": ["port1"], "_scope": [{"name": "value-0803", "vdom": "name-0007"}]}
    ]
    lines = logs(monkeypatch)
    assert [row for row in instance._fetch("policy") if row["package_path"] == "shared/two"] == []
    assert reasons(lines) == ["interface_ambiguous"]


def test_policy_interface_differs_per_vdom(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    normalized = normalized_records(instance)
    # port1 is normalized-2 on value-0803 and normalized-4 on value-0817: the package's two VDOMs disagree.
    normalized["normalized-4"]["dynamic_mapping"] = [
        {"_scope": [{"name": "value-0817", "vdom": "name-0007"}], "local-intf": ["port1"]}
    ]
    normalized["normalized-4"]["mapped_interfaces"] = [["value-0817", "name-0007", "port1"]]
    template = fake.pages[SHARED_TWO][1]
    fake.pages[SHARED_TWO] = [{**template, "srcintf": ["port1"], "_scope": []}]
    lines = logs(monkeypatch)
    assert [row for row in instance._fetch("policy") if row["package_path"] == "shared/two"] == []
    assert reasons(lines) == ["interface_ambiguous"]


def test_default_mapping_skipped_on_vdom_with_own_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    normalized = normalized_records(instance)
    # normalized-3 maps wan1 by default and has a per-device mapping of its own on value-0817.
    normalized["normalized-3"]["dynamic_mapping"] = [
        {"_scope": [{"name": "value-0817", "vdom": "name-0007"}], "local-intf": ["interface-002"]}
    ]
    normalized["normalized-3"]["mapped_interfaces"] = [["value-0817", "name-0007", "interface-002"]]
    template = fake.pages[SHARED_TWO][1]
    scope = [{"name": "value-0817", "vdom": "name-0007"}]
    fake.pages[SHARED_TWO] = [
        {**template, "srcintf": ["wan1"], "_scope": scope},
        {**template, "policyid": 2, "name": "other", "srcintf": ["interface-002"], "_scope": scope},
    ]
    lines = logs(monkeypatch)
    rows = [row for row in instance._fetch("policy") if row["package_path"] == "shared/two"]
    assert [row["source_interfaces"] for row in rows] == [["normalized-3"]]
    assert reasons(lines) == ["interface_not_found"]


def test_policy_install_on(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    template = fake.pages[SHARED_TWO][1]
    # A device without a VDOM means its root VDOM; a missing `_scope` means no Install On.
    fake.pages[SHARED_TWO] = [
        {**template, "policyid": 1, "_scope": [{"name": "value-0803"}, {"name": "value-0803", "vdom": "root"}]},
        {key: value for key, value in template.items() if key != "_scope"} | {"policyid": 2, "name": "other"},
    ]
    rows = [row for row in instance._fetch("policy") if row["package_path"] == "shared/two"]
    assert [row["install_on"] for row in rows] == [[["value-0803", "root"]], []]


def test_policy_not_kept_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(monkeypatch, adoms=["adom-b"])
    lines = logs(monkeypatch)
    instance._fetch("internet_service")
    instance._fetch("policy")
    (info,) = firewall_lines(lines, "info")
    (warning,) = firewall_lines(lines, "warning")
    assert info == {
        "adom": "adom-b",
        "objects_with_per_device_values": 1,
        "address": 6,
        "vip": 2,
        "address_group": 2,
        "service": 6,
        "service_group": 2,
        "policy": 9,
        "internet_service": 3,
    }
    assert warning["policy"] == {
        "install_on_device_group": 1,
        "interface_not_found": 1,
        "ipv6_addresses": 1,
        "negated_match": 1,
        "not_ipv4": 1,
        "not_standard": 1,
        "object_not_found": 2,
        "object_not_kept": 2,
        "unrecognized_value": 1,
        "unsupported_action": 1,
        "unsupported_internet_service": 1,
        "users_or_groups": 1,
    }
    assert warning["address"] == {"invalid_value": 1, "unrecognized_value": 1, "unsupported_type": 7}
    assert warning["address_group"] == {"cycle": 3, "exclude_members": 1, "member_not_found": 1, "member_not_kept": 5}
    assert warning["service"] == {"sctp_ports": 1, "unrecognized_value": 1, "unsupported_protocol": 1}
    assert warning["service_group"] == {"member_not_found": 1, "member_not_kept": 1}
    assert warning["vip"] == {"missing_ip": 1, "port_forwarding": 1}
    debug = {line["name"]: line["reason"] for line in firewall_lines(lines, "debug") if line["resource"] == "policy"}
    assert debug == {
        "shared-one/vpn": "unsupported_action",
        "shared-one/v6": "ipv6_addresses",
        "shared-one/users": "users_or_groups",
        "shared-one/geo": "object_not_kept",
        "shared-one/missing": "object_not_found",
        "shared-one/no-intf": "interface_not_found",
        "shared-one/negate": "negated_match",
        "shared-one/ipv6-only": "not_ipv4",
        "shared-one/intf-policy": "not_standard",
        "shared-one/int-action": "unrecognized_value",
        "shared-one/vip-group": "object_not_kept",
        "shared-one/svc-missing": "object_not_found",
        "shared-one/devgroup": "install_on_device_group",
        "shared-one/isvc-group": "unsupported_internet_service",
    }


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"dstaddr-negate": "enable"}, "negated_match"),
        ({"service-negate": "enable"}, "negated_match"),
        ({"dstaddr6": ["addr6-a"]}, "ipv6_addresses"),
        ({"internet-service6": "enable"}, "ipv6_addresses"),
        ({"users": ["user-a"]}, "users_or_groups"),
        ({"fsso-groups": ["group-a"]}, "users_or_groups"),
        ({"status": 3}, "unrecognized_value"),
        ({"internet-service": "enable", "internet-service-name": []}, "unsupported_internet_service"),
        (
            {
                "internet-service-src": "enable",
                "internet-service-src-name": ["a"],
                "internet-service-src-custom": ["c"],
            },
            "unsupported_internet_service",
        ),
        ({"action": "deny", "service": ["grp-svc-bad"]}, "object_not_kept"),
        ({"srcaddr": ["grp6-a"]}, "object_not_kept"),
    ],
)
def test_policy_reason_per_field(monkeypatch: pytest.MonkeyPatch, change: dict[str, Any], reason: str) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    fake.pages[SHARED_TWO] = [{**fake.pages[SHARED_TWO][1], **change}]
    lines = logs(monkeypatch)
    assert [row for row in instance._fetch("policy") if row["package_path"] == "shared/two"] == []
    assert reasons(lines) == [reason]


def test_internet_services(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    template = fake.pages[SHARED_TWO][1]
    # A policy that is not kept creates no internet service.
    fake.pages[SHARED_TWO].append(
        {
            **template,
            "policyid": 2,
            "name": "dropped",
            "srcaddr": ["geo-a"],
            "internet-service": "enable",
            "internet-service-name": ["Example-Dropped", "Example-Web"],
        }
    )
    assert instance._fetch("internet_service") == [
        {"name": name, "adom": "adom-b", "fortinet_id": None, "local_id": f"10195/{name}"}
        for name in ("Example-Mail", "Example-Src", "Example-Web")
    ]
    internet = policies(instance)["shared-one", "internet"]
    assert internet["sources"] == ["Example-Src"]
    assert internet["destinations"] == ["Example-Mail", "Example-Web"]


def test_policy_block_placement_without_name(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    fake.pages[SHARED_TWO][0]["_policy_block"] = [""]
    with pytest.raises(fmg.FortimanagerError, match=r"shared%2Ftwo/firewall/policy: policy block placement"):
        instance._fetch("policy")


def test_firewall_resource_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    resources = {
        "address": {"filters": [{"field": "name", "operation": "!=", "value": "host-a"}]},
        "package": {"filters": [{"field": "name", "operation": "!=", "value": "shared/two"}]},
    }
    instance, fake = adapter(
        monkeypatch, adoms=["adom-b"], resources=resources, mappings=mapped("address", "address_group", "policy")
    )
    lines = logs(monkeypatch)
    assert "host-a" not in by_name(instance._fetch("address"))
    # Records left out by a filter are left out for the resources that name them.
    assert "grp-web" not in by_name(instance._fetch("address_group"))
    assert {row["package_path"] for row in instance._fetch("policy")} == {"shared-one"}
    assert not any(r["json"]["params"][0]["url"] == SHARED_TWO for r in fake.requests)
    (warning,) = firewall_lines(lines, "warning")
    assert warning["address"]["resource_filter"] == 1


def test_firewall_large_table_paging_and_short_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"])
    endpoint = f"{FIREWALL_ADOM}/obj/firewall/address"
    template = fake.pages[endpoint][1]
    fake.pages[endpoint] = [
        {**template, "name": f"net-{index}", "subnet": [f"198.51.100.{index % 256}", "255.255.255.255"]}
        for index in range(2000)
    ] + [{**template, "name": f"geo-{index}", "type": "geography"} for index in range(3000)]
    lines = logs(monkeypatch)
    assert len(instance._fetch("address")) == 2000
    ranges = [r["json"]["params"][0]["range"] for r in fake.requests if r["json"]["params"][0]["url"] == endpoint]
    assert ranges == [[offset, 50] for offset in range(0, 5001, 50)]
    assert len(firewall_lines(lines, "info")) == len(firewall_lines(lines, "warning")) == 1
    assert firewall_lines(lines, "warning")[0]["address"] == {"unsupported_type": 3000}
    assert len([line for line in lines if line[0] == "warning"]) == 1


def test_firewall_empty_tables(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b"], mappings=mapped(*fmg.FIREWALL_RESOURCES))
    for endpoint in list(fake.pages):
        if "/firewall/" in endpoint:
            fake.pages[endpoint] = []
    lines = logs(monkeypatch)
    for resource in fmg.FIREWALL_RESOURCES:
        assert instance._fetch(resource) == []
    assert firewall_lines(lines, "warning") == []
    (info,) = firewall_lines(lines, "info")
    assert info == {"adom": "adom-b", "objects_with_per_device_values": 0, **dict.fromkeys(fmg.FIREWALL_RESOURCES, 0)}


def test_firewall_logs_per_adom(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, fake = adapter(monkeypatch, adoms=["adom-b", "adom-c"])
    for endpoint in list(fake.pages):
        if endpoint.startswith(FIREWALL_ADOM) and "/obj/firewall/" in endpoint:
            fake.pages[endpoint.replace("adom-b", "adom-c")] = deepcopy(fake.pages[endpoint])
    lines = logs(monkeypatch)
    assert {row["adom"] for row in instance._fetch("address_group")} == {"adom-b", "adom-c"}
    # One info and one warning line per ADOM, in FortiManager's ADOM order.
    assert [line["adom"] for line in firewall_lines(lines, "info")] == ["adom-c", "adom-b"]
    assert [line["adom"] for line in firewall_lines(lines, "warning")] == ["adom-c", "adom-b"]


class RuleModel(fmg.FortimanagersyncModel):
    _modelname = "rule"
    _identifiers = ("enforcement_point", "name")
    _attributes = (
        "order",
        "action",
        "enabled",
        "status",
        "nat",
        "install_on",
        "source_interfaces",
        "destination_interfaces",
        "services",
        "sources",
        "destinations",
    )
    enforcement_point: str
    name: str
    order: int
    action: str
    enabled: bool
    status: str
    nat: bool
    install_on: list[str] = Field(default_factory=list)
    source_interfaces: list[str] = Field(default_factory=list)
    destination_interfaces: list[str] = Field(default_factory=list)
    services: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    destinations: list[str] = Field(default_factory=list)


class GroupModel(fmg.FortimanagersyncModel):
    _modelname = "group"
    _identifiers = ("adom", "name")
    _attributes = ("members",)
    adom: str
    name: str
    members: list[str] = Field(default_factory=list)


def example_mapping(resource: str) -> dict[str, Any]:
    example = Path(__file__).resolve().parents[3] / "examples" / "fortimanager_to_infrahub" / "config.yml"
    mapping = next(
        item for item in yaml.safe_load(example.read_text())["schema_mapping"] if item["mapping"] == resource
    )
    # Keep the fields the test models hold.
    model = RuleModel if resource == "policy" else GroupModel
    mapping["fields"] = [
        field for field in mapping["fields"] if field["name"] in {*model._identifiers, *model._attributes}
    ]
    return mapping


def test_firewall_example_transforms(monkeypatch: pytest.MonkeyPatch) -> None:
    instance, _ = adapter(
        monkeypatch, mappings=[example_mapping("policy"), example_mapping("address_group")], adoms=["adom-b"]
    )
    instance.model_loader("SecurityFortigateRule", RuleModel)
    instance.model_loader("SecurityFirewallAddressGroup", GroupModel)
    rules = {(rule.enforcement_point, rule.name): rule for rule in cast("list[RuleModel]", instance.get_all("rule"))}
    first = rules["shared-one (adom-b)", "allow-web"]
    assert (first.order, first.action, first.enabled, first.status, first.nat) == (10, "allow", True, "active", True)
    assert first.sources == ["adom-b__grp-web"]
    assert first.services == ["adom-b__grp-svc-web"]
    assert first.source_interfaces == ["adom-b__normalized-2"]
    assert first.destination_interfaces == []
    deny = rules["shared-one (adom-b)", "2"]
    assert deny.install_on == ["value-0803__name-0007"]
    assert rules["shared/two (adom-b)", "blk-allow"].order == 10
    assert rules["shared-one (adom-b)", "internet"].destinations == ["adom-b__Example-Mail", "adom-b__Example-Web"]
    groups = {group.name: group for group in cast("list[GroupModel]", instance.get_all("group"))}
    assert groups["grp-nested"].members == ["adom-b__grp-web", "adom-b__range-a", "adom-b__vip-a"]
