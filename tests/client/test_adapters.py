"""The client methods of the adapters: each calls its route (spec 031, T137, contracts/http-api.md).

The client runs on the base install, so these cases use a mock transport; the routes themselves
are tested in ``tests/service/test_adapter_install.py`` and ``test_adapter_history_route.py``.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import httpx
import pytest

from infrahub_sync.client import (
    AdapterDetailResource,
    AdapterHistoryPage,
    AdapterPage,
    AdapterVersionDetailResource,
    AdapterVersionResource,
    APIError,
    ClientInputError,
    ProtocolError,
    SyncClient,
)
from infrahub_sync.client.models import (
    ADAPTER_NAME_PATTERN,
    AdapterActionResource,
    AdapterHistoryEntryResource,
    PrincipalResource,
)
from infrahub_sync.product_store import models as store_models

if TYPE_CHECKING:
    from collections.abc import Iterator

URL = "https://sync.example.test"
BEARER = "bearer-value-1"
NOW = datetime(2026, 11, 24, 10, tzinfo=timezone.utc)
VERSION = {"server_version": "3.0.0", "api_versions": ["v3-unstable"], "stability": "unstable"}
CHECKSUM = "ab" * 32
REASON = "NetBox adapter fix"


def _adapter(version: str = "1.5.0", **extra: object) -> dict[str, object]:
    """Return the answer of the version route for one version of ``netbox``."""
    return {
        "name": "netbox",
        "version": version,
        "state": "registered",
        "kept": True,
        "active": True,
        "origin": "api",
        "sha256": CHECKSUM,
        "size_bytes": 1234,
        "python_tag": "py3",
        "platform": "any",
        "sync_versions": ">=3.0.0a6,<4",
        "supports_this_sync_version": True,
        "registered_by": "root",
        "registered_at": NOW.isoformat(),
        **extra,
    }


def _listed(name: str = "netbox", version: str = "1.5.0", **extra: object) -> dict[str, object]:
    """Return one item of the list of adapters."""
    return {
        "name": name,
        "active": {
            "version": version,
            "sha256": CHECKSUM,
            "origin": "api",
            "origin_text": "installed through the Sync API",
            "source": {"kind": "file"},
            "supports_this_sync_version": True,
            "activated_by": "root",
            "activated_at": NOW.isoformat(),
        },
        "kept_versions": [version],
        "configurations": 3,
        **extra,
    }


def _action(**extra: object) -> dict[str, object]:
    """Return the answer of an install, with one configuration that is not valid."""
    return {
        "adapter": {"name": "netbox", "version": "1.5.0", "sha256": CHECKSUM},
        "previous_version": "1.4.0",
        "check": False,
        "history_id": "h-1",
        "configurations_not_valid": [
            {
                "config_id": "c-1",
                "name": "netbox-lab",
                "versions": [{"registry_version": 3, "latest": True, "schedules": []}],
                "findings": [
                    {
                        "registry_version": 3,
                        "severity": "error",
                        "code": "unknown-setting",
                        "location": "/configuration/source/settings/x",
                    }
                ],
            }
        ],
        "summary": {"validated": 40, "not_valid": 1},
        "libraries_checked": True,
        **extra,
    }


class _Recorder:
    """Answer `/api/version`, record every other request with its body, and return prepared answers."""

    def __init__(self, *responses: httpx.Response) -> None:
        self._responses = iter(responses)
        self.requests: list[httpx.Request] = []
        self.bodies: list[bytes] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=VERSION)
        self.requests.append(request)
        self.bodies.append(request.read())
        return next(self._responses)

    @property
    def request(self) -> httpx.Request:
        assert len(self.requests) == 1
        return self.requests[0]


def _client(recorder: _Recorder) -> SyncClient:
    return SyncClient(URL, BEARER, transport=httpx.MockTransport(recorder))


def test_the_adapter_name_pattern_of_the_client_is_the_one_of_the_store() -> None:
    assert ADAPTER_NAME_PATTERN == store_models.ADAPTER_NAME_PATTERN


# --- The install from an adapter source ---------------------------------------------


@pytest.mark.parametrize("status", [201, 200])
def test_install_from_adapter_source_sends_the_name_the_reference_and_the_directory_and_reads_the_answer(
    status: int,
) -> None:
    """The Sync API fetches and installs in the request and answers with the install (T237); there is no build job."""
    recorder = _Recorder(httpx.Response(status, json=_action()))

    answer = _client(recorder).install_from_adapter_source(
        "opsmill", "adapter-netbox/1.5.0", reason=REASON, directory="adapters/netbox", idempotency_key="one-key"
    )

    assert isinstance(answer, AdapterActionResource)
    assert (answer.adapter.name, answer.adapter.version, answer.history_id) == ("netbox", "1.5.0", "h-1")
    request = recorder.request
    assert (request.method, request.url.path) == ("POST", "/api/adapters/install/adapter-source")
    assert request.headers["Idempotency-Key"] == "one-key"
    assert json.loads(recorder.bodies[0]) == {
        "adapter_source": "opsmill",
        "reference": "adapter-netbox/1.5.0",
        "directory": "adapters/netbox",
        "reason": REASON,
        "check": False,
    }


@pytest.mark.parametrize("check", [False, True], ids=["install", "check"])
def test_install_from_adapter_source_without_a_reason_sends_null(*, check: bool) -> None:
    """The reason is optional (product owner, 2026-12-08): a missing reason is sent as null, never as a text."""
    recorder = _Recorder(httpx.Response(200, json=_action(check=check)))

    _client(recorder).install_from_adapter_source(
        "opsmill", "adapter-netbox/1.5.0", directory="adapters/netbox", check=check
    )

    body = json.loads(recorder.bodies[0])
    assert "reason" in body
    assert body["reason"] is None


@pytest.mark.parametrize("reason", ["", " padded ", "line\nbreak", "x" * 513])
def test_install_from_adapter_source_refuses_a_given_reason_outside_the_rules(reason: str) -> None:
    recorder = _Recorder()

    with pytest.raises(ClientInputError) as refused:
        _client(recorder).install_from_adapter_source("opsmill", "v1", reason=reason, directory="adapters/a")

    assert refused.value.argument == "reason"
    assert recorder.requests == []


def test_an_adapter_history_entry_without_a_reason_is_read_as_none() -> None:
    entry = AdapterHistoryEntryResource.model_validate(
        {
            "history_id": "h-1",
            "action": "install",
            "version": "1.5.0",
            "sha256": "ab" * 32,
            "actor": "root",
            "recorded_at": "2026-12-08T10:00:00+00:00",
            "reason": None,
            "source": {"kind": "adapter-source"},
            "invalid_configurations": 0,
            "file_kept": True,
        }
    )

    assert entry.reason is None


def test_install_from_adapter_source_waits_longer_than_the_fetch_time_limit_of_the_sync_api() -> None:
    """The command waits for the one install request, whose fetch may take 600 seconds (contracts/http-api.md)."""
    recorder = _Recorder(httpx.Response(201, json=_action()))

    _client(recorder).install_from_adapter_source(
        "opsmill", "adapter-netbox/1.5.0", reason=REASON, directory="adapters/netbox"
    )

    timeout = recorder.request.extensions["timeout"]
    assert min(timeout["read"], timeout["write"]) > 600


def test_install_from_adapter_source_with_check_reads_the_answer_of_the_check() -> None:
    check = _action(check=True, history_id=None, adapter={"name": "netbox", "version": "1.5.0", "sha256": None})
    recorder = _Recorder(httpx.Response(200, json=check))

    answer = _client(recorder).install_from_adapter_source(
        "opsmill", "v1.5.0", reason=REASON, directory="adapters/netbox", check=True
    )

    assert (answer.check, answer.history_id, answer.libraries_checked) == (True, None, True)
    assert json.loads(recorder.bodies[0])["check"] is True


def test_install_from_adapter_source_raises_the_refusal_of_the_sync_api() -> None:
    refusal = {"error": {"code": "adapter-source-local-path", "message": "m", "status": 422}}
    recorder = _Recorder(httpx.Response(422, json=refusal))

    with pytest.raises(APIError) as refused:
        _client(recorder).install_from_adapter_source("opsmill", "v1", reason=REASON, directory="adapters/netbox")

    assert refused.value.code == "adapter-source-local-path"


def test_install_from_adapter_source_needs_a_directory() -> None:
    """FR-061: the directory is required; a call without one sends nothing."""
    recorder = _Recorder()

    with pytest.raises(TypeError):
        _client(recorder).install_from_adapter_source("opsmill", "v1", reason=REASON)  # ty: ignore[missing-argument]

    assert recorder.requests == []


@pytest.mark.parametrize(
    ("arguments", "argument"),
    [
        ({"adapter_source": "Not A Name", "reference": "v1", "directory": "adapters/a"}, "adapter_source"),
        ({"adapter_source": "opsmill", "reference": "--upload-pack=x", "directory": "adapters/a"}, "reference"),
        ({"adapter_source": "opsmill", "reference": "v1", "directory": "../up"}, "directory"),
        ({"adapter_source": "opsmill", "reference": "v1", "directory": ""}, "directory"),
        ({"adapter_source": "opsmill", "reference": "v1", "directory": "adapters/a", "check": "yes"}, "check"),
    ],
)
def test_install_from_adapter_source_refuses_an_argument_before_any_request(
    arguments: dict[str, object], argument: str
) -> None:
    recorder = _Recorder()

    with pytest.raises(ClientInputError) as refused:
        _client(recorder).install_from_adapter_source(reason=REASON, **arguments)  # ty: ignore[invalid-argument-type]

    assert refused.value.argument == argument
    assert recorder.requests == []


def test_the_client_has_no_call_that_reads_a_build_job() -> None:
    """The build worker and its route are removed (spec 031, T248): an install answers in the request."""
    assert not hasattr(SyncClient, "get_adapter_build")
    assert not any("build" in name for name in dir(SyncClient))


# --- The activation, removed ---------------------------------------------------------------------------


def test_the_client_has_no_method_that_uploads_an_adapter() -> None:
    """T218: an install names an adapter source only (FR-060 and FR-063 removed)."""
    assert not hasattr(SyncClient, "install_adapter_file")
    assert not hasattr(SyncClient, "install_adapter_source")


def test_the_principal_has_no_setting_of_source_builds() -> None:
    """T218: ``source_builds`` and ``prebuilt_installs`` of ``GET /api/me`` are removed (FR-068b removed)."""
    assert {"source_builds", "prebuilt_installs"}.isdisjoint(PrincipalResource.model_fields)


def test_the_client_has_no_method_that_activates_a_version() -> None:
    """FR-056 is removed: an earlier version is made active again by an install of its tag (FR-051)."""
    assert not hasattr(SyncClient, "activate_adapter")
    assert not any("activate" in name for name in dir(SyncClient))


# --- The reads ----------------------------------------------------------------------------------------


def test_list_adapters_reads_one_page_of_adapters_with_its_filters() -> None:
    recorder = _Recorder(httpx.Response(200, json={"items": [_listed()], "next_cursor": "next"}))

    page = _client(recorder).list_adapters("netbox", limit=1, cursor="here")

    assert isinstance(page, AdapterPage)
    (item,) = page.items
    assert (item.name, item.configurations, item.kept_versions) == ("netbox", 3, ("1.5.0",))
    assert item.active is not None
    assert (item.active.version, item.active.origin_text, item.active.activated_by) == (
        "1.5.0",
        "installed through the Sync API",
        "root",
    )
    assert page.next_cursor == "next"
    assert (recorder.request.method, recorder.request.url.path) == ("GET", "/api/adapters")
    assert dict(recorder.request.url.params) == {"name": "netbox", "limit": "1", "cursor": "here"}


def test_list_adapters_sends_no_filter_by_default() -> None:
    recorder = _Recorder(httpx.Response(200, json={"items": [], "next_cursor": None}))

    page = _client(recorder).list_adapters()

    assert page.items == ()
    assert dict(recorder.request.url.params) == {}


def test_iter_adapters_follows_next_cursor() -> None:
    recorder = _Recorder(
        httpx.Response(200, json={"items": [_listed("aci")], "next_cursor": "second"}),
        httpx.Response(200, json={"items": [_listed("netbox")], "next_cursor": None}),
    )

    names = [item.name for item in _client(recorder).iter_adapters()]

    assert names == ["aci", "netbox"]
    assert [dict(request.url.params) for request in recorder.requests] == [{}, {"cursor": "second"}]


def test_iter_adapters_stops_on_a_cursor_that_repeats() -> None:
    def pages() -> Iterator[httpx.Response]:
        while True:
            yield httpx.Response(200, json={"items": [_listed()], "next_cursor": "same"})

    recorder = _Recorder(*(response for response, _ in zip(pages(), range(5), strict=False)))

    with pytest.raises(ProtocolError):
        list(_client(recorder).iter_adapters())


@pytest.mark.parametrize(
    ("arguments", "argument"),
    [
        ({"name": "NetBox"}, "name"),
        ({"name": "a/b"}, "name"),
        ({"limit": 0}, "limit"),
        ({"cursor": ""}, "cursor"),
    ],
)
def test_list_adapters_refuses_an_argument_before_any_request(arguments: dict[str, object], argument: str) -> None:
    recorder = _Recorder()

    with pytest.raises(ClientInputError) as refused:
        _client(recorder).list_adapters(**arguments)  # ty: ignore[invalid-argument-type]

    assert refused.value.argument == argument
    assert recorder.requests == []


def test_get_adapter_reads_the_versions_and_the_configurations_that_are_not_valid() -> None:
    detail = {
        **_listed(),
        "versions": [_adapter("1.4.0", state="removed", kept=False, active=False), _adapter("1.5.0")],
        "configurations_not_valid": [{"config_id": "c-1", "name": "netbox-lab", "registry_version": 3}],
    }
    recorder = _Recorder(httpx.Response(200, json=detail))

    adapter = _client(recorder).get_adapter("netbox")

    assert isinstance(adapter, AdapterDetailResource)
    assert [(item.version, item.kept, item.active) for item in adapter.versions] == [
        ("1.4.0", False, False),
        ("1.5.0", True, True),
    ]
    assert [(item.config_id, item.registry_version) for item in adapter.configurations_not_valid] == [("c-1", 3)]
    assert recorder.request.url.path == "/api/adapters/netbox"


def test_adapter_history_reads_one_page_newest_first() -> None:
    entry = {
        "history_id": "h-2",
        "action": "install",
        "version": "1.4.0",
        "previous_version": "1.5.0",
        "sha256": CHECKSUM,
        "actor": "root",
        "recorded_at": NOW.isoformat(),
        "reason": "1.5.0 breaks netbox-lab",
        "source": {"kind": "file"},
        "invalid_configurations": 0,
        "file_kept": True,
    }
    recorder = _Recorder(httpx.Response(200, json={"items": [entry], "next_cursor": "next"}))

    page = _client(recorder).adapter_history("netbox", limit=1, cursor="here")

    assert isinstance(page, AdapterHistoryPage)
    assert [(item.action, item.version, item.actor, item.source.kind) for item in page.items] == [
        ("install", "1.4.0", "root", "file")
    ]
    assert (recorder.request.url.path, dict(recorder.request.url.params)) == (
        "/api/adapters/netbox/history",
        {"limit": "1", "cursor": "here"},
    )


def test_get_adapter_version_reads_the_declaration() -> None:
    recorder = _Recorder(httpx.Response(200, json=_adapter("1.5.0+local", declaration={"name": "netbox"})))

    detail = _client(recorder).get_adapter_version("netbox", "1.5.0+local")

    assert isinstance(detail, AdapterVersionDetailResource)
    assert detail.declaration == {"name": "netbox"}
    assert (detail.kept, detail.active) == (True, True)
    # The plus sign of a local version is sent encoded, so the path names the version exactly.
    assert recorder.request.url.raw_path == b"/api/adapters/netbox/versions/1.5.0%2Blocal"


def test_get_adapter_version_raises_not_found() -> None:
    error = {"code": "adapter-version-not-found", "message": "no adapter version", "status": 404}
    recorder = _Recorder(httpx.Response(404, json={"error": error}))

    with pytest.raises(APIError) as refused:
        _client(recorder).get_adapter_version("netbox", "9.9.9")

    assert (refused.value.status, refused.value.code) == (404, "adapter-version-not-found")


@pytest.mark.parametrize(
    ("name", "version", "argument"),
    [("NetBox", "1.0.0", "name"), ("netbox", "", "version"), ("netbox", "1.0/..", "version"), ("netbox", 1, "version")],
)
def test_get_adapter_version_refuses_an_argument_before_any_request(name: str, version: str, argument: str) -> None:
    recorder = _Recorder()

    with pytest.raises(ClientInputError) as refused:
        _client(recorder).get_adapter_version(name, version)

    assert refused.value.argument == argument
    assert recorder.requests == []


# --- remove_adapter_version (decision of the product owner of 2026-12-08) ---------------------------


def test_remove_adapter_version_sends_the_reason_in_the_query_and_reads_the_removed_version() -> None:
    recorder = _Recorder(httpx.Response(200, json=_adapter(state="removed")))

    removed = _client(recorder).remove_adapter_version(
        "netbox", "1.5.0", reason="the version has a defect", idempotency_key="remove-key"
    )

    assert isinstance(removed, AdapterVersionResource)
    assert (removed.name, removed.version, removed.state) == ("netbox", "1.5.0", "removed")
    request = recorder.request
    assert (request.method, request.url.path) == ("DELETE", "/api/adapters/netbox/versions/1.5.0")
    assert dict(request.url.params) == {"reason": "the version has a defect"}
    assert request.headers["Idempotency-Key"] == "remove-key"
    assert recorder.bodies == [b""]


@pytest.mark.parametrize("reason", [None, "omitted"], ids=["none", "omitted"])
def test_remove_adapter_version_without_a_reason_sends_no_reason(reason: str | None) -> None:
    """The reason is optional (product owner, 2026-12-08): a query parameter has no null, so none is sent."""
    recorder = _Recorder(httpx.Response(200, json=_adapter(state="removed")))
    arguments = {} if reason == "omitted" else {"reason": reason}

    _client(recorder).remove_adapter_version("netbox", "1.5.0", **arguments)

    assert dict(recorder.request.url.params) == {}


def test_remove_adapter_version_quotes_the_version_and_makes_a_key_for_each_call() -> None:
    recorder = _Recorder(
        httpx.Response(200, json=_adapter("1.5.0+local", state="removed")),
        httpx.Response(200, json=_adapter(state="removed")),
    )
    client = _client(recorder)

    client.remove_adapter_version("netbox", "1.5.0+local", reason="cleanup")
    client.remove_adapter_version("netbox", "1.5.0", reason="cleanup")

    first, second = recorder.requests
    assert first.url.raw_path.split(b"?")[0] == b"/api/adapters/netbox/versions/1.5.0%2Blocal"
    assert re.fullmatch(r"adapter-remove-[0-9a-f]{32}", first.headers["Idempotency-Key"])
    assert first.headers["Idempotency-Key"] != second.headers["Idempotency-Key"]


@pytest.mark.parametrize(
    ("status", "code"),
    [(409, "adapter-version-active"), (404, "adapter-version-not-found"), (403, "forbidden")],
)
def test_remove_adapter_version_raises_the_refusal_with_its_code(status: int, code: str) -> None:
    error = {"code": code, "message": "a message that the client does not keep", "status": status}
    recorder = _Recorder(httpx.Response(status, json={"error": error}))

    with pytest.raises(APIError) as refused:
        _client(recorder).remove_adapter_version("netbox", "1.5.0", reason="cleanup")

    assert (refused.value.status, refused.value.code) == (status, code)


@pytest.mark.parametrize(
    ("arguments", "argument"),
    [
        ({"name": "Not A Name", "version": "1.5.0", "reason": "cleanup"}, "name"),
        ({"name": "netbox", "version": "not a version", "reason": "cleanup"}, "version"),
        ({"name": "netbox", "version": "1.5.0", "reason": ""}, "reason"),
        ({"name": "netbox", "version": "1.5.0", "reason": " padded "}, "reason"),
        ({"name": "netbox", "version": "1.5.0", "reason": "x" * 513}, "reason"),
        ({"name": "netbox", "version": "1.5.0", "reason": "cleanup", "idempotency_key": " "}, "idempotency_key"),
    ],
)
def test_remove_adapter_version_refuses_an_argument_before_any_request(
    arguments: dict[str, object], argument: str
) -> None:
    recorder = _Recorder()

    with pytest.raises(ClientInputError) as refused:
        _client(recorder).remove_adapter_version(**arguments)  # ty: ignore[invalid-argument-type] - TODO: the refused arguments

    assert refused.value.argument == argument
    assert recorder.requests == []


def test_remove_adapter_version_refuses_an_answer_that_is_not_an_adapter_version() -> None:
    recorder = _Recorder(httpx.Response(200, json={"removed": True}))

    with pytest.raises(ProtocolError):
        _client(recorder).remove_adapter_version("netbox", "1.5.0", reason="cleanup")
