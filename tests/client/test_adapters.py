"""The client methods of the adapters: each calls its route (spec 031, T137, contracts/http-api.md).

The client runs on the base install, so these cases use a mock transport; the routes themselves
are tested in ``tests/service/test_adapter_install.py``, ``test_adapter_activate_route.py`` and
``test_adapter_history_route.py``.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import httpx
import pytest

from infrahub_sync.client import (
    AdapterActionResource,
    AdapterBuildResource,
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
from infrahub_sync.client import client as client_module
from infrahub_sync.client.models import ADAPTER_NAME_PATTERN
from infrahub_sync.product_store import models as store_models

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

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
            "origin_text": "installed by an administrator",
            "source": {"kind": "file"},
            "supports_this_sync_version": True,
            "activated_by": "root",
            "activated_at": NOW.isoformat(),
        },
        "kept_versions": [version],
        "newer_maintained_version": None,
        "configurations": 3,
        **extra,
    }


def _action(**extra: object) -> dict[str, object]:
    """Return the answer of an install or an activation, with one configuration that is not valid."""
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


@pytest.fixture
def adapter_file(tmp_path: Path) -> Path:
    path = tmp_path / "netbox-1.5.0-py3-any.adapter.zip"
    path.write_bytes(b"the bytes of an adapter file")
    return path


def test_the_adapter_name_pattern_of_the_client_is_the_one_of_the_store() -> None:
    assert ADAPTER_NAME_PATTERN == store_models.ADAPTER_NAME_PATTERN


# --- The install of a prebuilt file -------------------------------------------------------------------


def test_install_adapter_file_sends_the_bytes_the_reason_and_a_key_and_reads_the_warning(adapter_file: Path) -> None:
    recorder = _Recorder(httpx.Response(201, json=_action()))

    status, answer = _client(recorder).install_adapter_file(adapter_file, reason=REASON, idempotency_key="one-key")

    assert status == 201
    assert isinstance(answer, AdapterActionResource)
    assert (answer.adapter.name, answer.adapter.version, answer.previous_version) == ("netbox", "1.5.0", "1.4.0")
    (item,) = answer.configurations_not_valid
    assert [(finding.code, finding.location) for finding in item.findings] == [
        ("unknown-setting", "/configuration/source/settings/x")
    ]
    request = recorder.request
    assert (request.method, request.url.path) == ("POST", "/api/adapters/install/file")
    assert dict(request.url.params) == {"reason": REASON}
    assert recorder.bodies == [b"the bytes of an adapter file"]
    assert request.headers["Content-Type"] == "application/zip"
    assert request.headers["Content-Length"] == str(len(b"the bytes of an adapter file"))
    assert "Transfer-Encoding" not in request.headers
    assert request.headers["Idempotency-Key"] == "one-key"
    assert request.headers["Authorization"] == f"Bearer {BEARER}"


def test_install_adapter_file_reads_the_file_in_parts(adapter_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The file is sent as a stream: the request body is an iterator of parts, never the whole file."""
    monkeypatch.setattr(client_module, "_UPLOAD_CHUNK_BYTES", 5)
    parts: list[bytes] = []

    class Transport(httpx.BaseTransport):
        """Read the body part by part, as a network transport does. ``MockTransport`` reads it whole first."""

        def handle_request(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR6301
            if request.url.path == "/api/version":
                return httpx.Response(200, json=VERSION)
            assert isinstance(request.stream, httpx.SyncByteStream)
            parts.extend(request.stream)
            return httpx.Response(201, json=_action())

    SyncClient(URL, BEARER, transport=Transport()).install_adapter_file(adapter_file, reason=REASON)

    assert parts == [b"the b", b"ytes ", b"of an", b" adap", b"ter f", b"ile"]


def test_install_adapter_file_sends_check_and_makes_a_key_when_none_is_given(adapter_file: Path) -> None:
    recorder = _Recorder(
        httpx.Response(200, json=_action(check=True, history_id=None)), httpx.Response(200, json=_action())
    )
    client = _client(recorder)

    status, answer = client.install_adapter_file(str(adapter_file), reason=REASON, check=True)
    client.install_adapter_file(adapter_file, reason=REASON)

    assert (status, answer.check, answer.history_id) == (200, True, None)
    first, second = recorder.requests
    assert dict(first.url.params) == {"reason": REASON, "check": "true"}
    assert re.fullmatch(r"adapter-install-[0-9a-f]{32}", first.headers["Idempotency-Key"])
    assert first.headers["Idempotency-Key"] != second.headers["Idempotency-Key"]


@pytest.mark.parametrize(
    ("status", "code", "details"),
    [
        (413, "adapter-file-too-large", {"limit": "file-bytes", "maximum": 10}),
        (422, "adapter-declaration-invalid", {"field": "name"}),
        (409, "adapter-version-exists", None),
        (403, "forbidden", None),
        (503, "object-store-unavailable", None),
    ],
)
def test_install_adapter_file_raises_the_refusal_with_its_code_and_its_details(
    adapter_file: Path, status: int, code: str, details: dict[str, object] | None
) -> None:
    error: dict[str, object] = {"code": code, "message": "a message that the client does not keep", "status": status}
    if details is not None:
        error["details"] = details
    recorder = _Recorder(httpx.Response(status, json={"error": error}))

    with pytest.raises(APIError) as refused:
        _client(recorder).install_adapter_file(adapter_file, reason=REASON)

    assert (refused.value.status, refused.value.code, refused.value.details) == (status, code, details)
    assert "a message" not in str(refused.value)


@pytest.mark.parametrize(
    ("arguments", "argument"),
    [
        ({"reason": None}, "reason"),
        ({"reason": " padded"}, "reason"),
        ({"reason": REASON, "check": "yes"}, "check"),
        ({"reason": REASON, "idempotency_key": " "}, "idempotency_key"),
    ],
)
def test_install_adapter_file_refuses_an_argument_before_any_request(
    adapter_file: Path, arguments: dict[str, object], argument: str
) -> None:
    recorder = _Recorder()

    with pytest.raises(ClientInputError) as refused:
        _client(recorder).install_adapter_file(adapter_file, **arguments)  # ty: ignore[invalid-argument-type]

    assert refused.value.argument == argument
    assert recorder.requests == []


def test_install_adapter_file_refuses_a_file_that_cannot_be_opened(tmp_path: Path) -> None:
    recorder = _Recorder()
    client = _client(recorder)

    for path in (tmp_path / "missing.adapter.zip", tmp_path):
        with pytest.raises(ClientInputError) as refused:
            client.install_adapter_file(path, reason=REASON)
        assert refused.value.argument == "path"
        assert str(tmp_path) not in str(refused.value)
    assert recorder.requests == []


def test_install_adapter_file_refuses_an_answer_that_is_not_the_answer_of_an_install(adapter_file: Path) -> None:
    recorder = _Recorder(httpx.Response(201, json={"name": "netbox"}))

    with pytest.raises(ProtocolError):
        _client(recorder).install_adapter_file(adapter_file, reason=REASON)


# --- The install from a source archive and the build jobs ---------------------------------------------

ARCHIVE = b"the bytes of a source archive"


def _job(state: str = "waiting", **extra: object) -> dict[str, object]:
    """Return the answer of the build job route."""
    return {
        "build_job_id": "build-1",
        "state": state,
        "cause": None,
        "message": None,
        "adapter": {"name": "netbox", "version": "1.5.0", "sha256": None},
        "source": {"kind": "archive", "sha256": CHECKSUM},
        "check": False,
        "requested_by": "root",
        "requested_at": NOW.isoformat(),
        "started_at": None,
        "ended_at": None,
        "install": None,
        **extra,
    }


def test_install_adapter_source_sends_the_archive_and_reads_the_build_job() -> None:
    recorder = _Recorder(httpx.Response(202, json=_job()))

    status, answer = _client(recorder).install_adapter_source(ARCHIVE, reason=REASON, idempotency_key="one-key")

    assert status == 202
    assert isinstance(answer, AdapterBuildResource)
    assert (answer.build_job_id, answer.state, answer.ended, answer.install) == ("build-1", "waiting", False, None)
    request = recorder.request
    assert (request.method, request.url.path) == ("POST", "/api/adapters/install/source")
    assert dict(request.url.params) == {"reason": REASON}
    assert recorder.bodies == [ARCHIVE]
    assert request.headers["Content-Type"] == "application/zip"
    assert request.headers["Content-Length"] == str(len(ARCHIVE))
    assert request.headers["Idempotency-Key"] == "one-key"


def test_install_adapter_source_with_check_reads_the_answer_of_an_install() -> None:
    answer_body = _action(check=True, history_id=None, libraries_checked=False)
    answer_body["adapter"] = {"name": "netbox", "version": "1.5.0", "sha256": None}
    recorder = _Recorder(httpx.Response(200, json=answer_body))

    status, answer = _client(recorder).install_adapter_source(ARCHIVE, reason=REASON, check=True)

    assert status == 200
    assert isinstance(answer, AdapterActionResource)
    assert (answer.libraries_checked, answer.adapter.sha256) == (False, None)
    assert dict(recorder.request.url.params) == {"reason": REASON, "check": "true"}
    assert re.fullmatch(r"adapter-install-[0-9a-f]{32}", recorder.request.headers["Idempotency-Key"])


def test_install_adapter_source_raises_the_refusal_with_its_details() -> None:
    error = {
        "code": "adapter-source-local-path",
        "message": "a message that the client does not keep",
        "status": 422,
        "details": {"library": "acme-lib"},
    }
    recorder = _Recorder(httpx.Response(422, json={"error": error}))

    with pytest.raises(APIError) as refused:
        _client(recorder).install_adapter_source(ARCHIVE, reason=REASON)

    assert (refused.value.code, refused.value.details) == ("adapter-source-local-path", {"library": "acme-lib"})


@pytest.mark.parametrize(
    ("arguments", "argument"),
    [
        ({"archive": b"", "reason": REASON}, "archive"),
        ({"archive": "text", "reason": REASON}, "archive"),
        ({"archive": ARCHIVE, "reason": None}, "reason"),
        ({"archive": ARCHIVE, "reason": REASON, "check": "yes"}, "check"),
        ({"archive": ARCHIVE, "reason": REASON, "idempotency_key": " "}, "idempotency_key"),
    ],
)
def test_install_adapter_source_refuses_an_argument_before_any_request(
    arguments: dict[str, object], argument: str
) -> None:
    recorder = _Recorder()
    archive = arguments.pop("archive")

    with pytest.raises(ClientInputError) as refused:
        _client(recorder).install_adapter_source(archive, **arguments)  # ty: ignore[invalid-argument-type]

    assert refused.value.argument == argument
    assert recorder.requests == []


def test_install_from_adapter_source_sends_the_name_the_reference_and_the_directory() -> None:
    source = {"kind": "adapter-source", "adapter_source": "opsmill", "reference": "adapter-netbox/1.5.0"}
    recorder = _Recorder(httpx.Response(202, json=_job(adapter=None, source=source)))

    answer = _client(recorder).install_from_adapter_source(
        "opsmill", "adapter-netbox/1.5.0", reason=REASON, directory="adapters/netbox", idempotency_key="one-key"
    )

    assert (answer.build_job_id, answer.state) == ("build-1", "waiting")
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


@pytest.mark.parametrize(
    ("arguments", "argument"),
    [
        ({"adapter_source": "Not A Name", "reference": "v1"}, "adapter_source"),
        ({"adapter_source": "opsmill", "reference": "--upload-pack=x"}, "reference"),
        ({"adapter_source": "opsmill", "reference": "v1", "directory": "../up"}, "directory"),
        ({"adapter_source": "opsmill", "reference": "v1", "check": "yes"}, "check"),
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


def test_get_adapter_build_reads_one_job_and_its_install() -> None:
    install = _action()
    recorder = _Recorder(httpx.Response(200, json=_job("built", install=install)))

    job = _client(recorder).get_adapter_build("build-1")

    assert (job.state, job.ended, job.install) == ("built", True, install)
    assert (recorder.request.method, recorder.request.url.path) == ("GET", "/api/adapter-builds/build-1")


def test_get_adapter_build_refuses_a_text_that_is_not_an_identifier_and_raises_not_found() -> None:
    recorder = _Recorder(
        httpx.Response(404, json={"error": {"code": "adapter-build-not-found", "message": "m", "status": 404}})
    )
    client = _client(recorder)

    with pytest.raises(ClientInputError) as refused:
        client.get_adapter_build("../runs")
    with pytest.raises(APIError) as missing:
        client.get_adapter_build("build-2")

    assert refused.value.argument == "build_job_id"
    assert missing.value.code == "adapter-build-not-found"


# --- The activation -----------------------------------------------------------------------------------


def test_activate_adapter_sends_the_version_the_reason_and_check_with_a_key() -> None:
    recorder = _Recorder(httpx.Response(200, json=_action()), httpx.Response(200, json=_action(check=True)))
    client = _client(recorder)

    answer = client.activate_adapter("netbox", "1.4.0", reason=REASON, idempotency_key="one-key")
    client.activate_adapter("netbox", "1.4.0", reason=REASON, check=True)

    assert isinstance(answer, AdapterActionResource)
    first, second = recorder.requests
    assert (first.method, first.url.path) == ("POST", "/api/adapters/netbox/activate")
    assert json.loads(recorder.bodies[0]) == {"version": "1.4.0", "reason": REASON, "check": False}
    assert json.loads(recorder.bodies[1]) == {"version": "1.4.0", "reason": REASON, "check": True}
    assert first.headers["Idempotency-Key"] == "one-key"
    assert re.fullmatch(r"adapter-activate-[0-9a-f]{32}", second.headers["Idempotency-Key"])


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (404, "adapter-version-not-found"),
        (409, "adapter-version-not-kept"),
        (409, "adapter-version-active"),
        (422, "adapter-sync-version-unsupported"),
    ],
)
def test_activate_adapter_raises_the_refusal_with_its_code(status: int, code: str) -> None:
    error = {"code": code, "message": "a message", "status": status, "details": {"findings": []}}
    recorder = _Recorder(httpx.Response(status, json={"error": error}))

    with pytest.raises(APIError) as refused:
        _client(recorder).activate_adapter("netbox", "1.4.0", reason=REASON)

    assert (refused.value.status, refused.value.code) == (status, code)


@pytest.mark.parametrize(
    ("arguments", "argument"),
    [
        ({"name": "NetBox", "version": "1.0.0", "reason": REASON}, "name"),
        ({"name": "netbox", "version": "", "reason": REASON}, "version"),
        ({"name": "netbox", "version": "1.0.0", "reason": ""}, "reason"),
        ({"name": "netbox", "version": "1.0.0", "reason": REASON, "check": 1}, "check"),
    ],
)
def test_activate_adapter_refuses_an_argument_before_any_request(arguments: dict[str, object], argument: str) -> None:
    recorder = _Recorder()

    with pytest.raises(ClientInputError) as refused:
        _client(recorder).activate_adapter(**arguments)  # ty: ignore[invalid-argument-type]

    assert refused.value.argument == argument
    assert recorder.requests == []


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
        "installed by an administrator",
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
        "action": "activate",
        "version": "1.4.0",
        "previous_version": "1.5.0",
        "sha256": CHECKSUM,
        "actor": "root",
        "recorded_at": NOW.isoformat(),
        "reason": "1.5.0 breaks netbox-lab",
        "source": {"kind": "file"},
        "build_job_id": None,
        "invalid_configurations": 0,
        "file_kept": True,
    }
    recorder = _Recorder(httpx.Response(200, json={"items": [entry], "next_cursor": "next"}))

    page = _client(recorder).adapter_history("netbox", limit=1, cursor="here")

    assert isinstance(page, AdapterHistoryPage)
    assert [(item.action, item.version, item.actor, item.source.kind) for item in page.items] == [
        ("activate", "1.4.0", "root", "file")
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


# --- remove_adapter_version ------------------------------------------------------------------------

CONFIG = "c-" + "1" * 32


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


def test_remove_adapter_version_raises_the_refusal_with_the_configurations_and_the_schedules() -> None:
    details = {
        "configurations": [{"config_id": CONFIG, "name": "netbox-prod", "registry_version": 7}],
        "schedules": [{"schedule_id": "s-" + "1" * 32, "name": "nightly"}],
    }
    error = {
        "code": "adapter-version-in-use",
        "message": "a message that the client does not keep",
        "status": 409,
        "details": details,
    }
    recorder = _Recorder(httpx.Response(409, json={"error": error}))

    with pytest.raises(APIError) as refused:
        _client(recorder).remove_adapter_version("netbox", "1.5.0", reason="cleanup")

    assert (refused.value.status, refused.value.code, refused.value.details) == (409, "adapter-version-in-use", details)


@pytest.mark.parametrize(("status", "code"), [(404, "adapter-version-not-found"), (403, "forbidden")])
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
        ({"name": "netbox", "version": "1.5.0", "reason": None}, "reason"),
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
