"""Fake ServiceNow Table API, built from the redacted captures in tests/fixtures/servicenow.

It answers as dev/specs/002-servicenow-adapter/api-behavior.yml records: only the selected fields come
back, an unknown field is left out with HTTP 200, and the headers go back as captured. The captures are
narrowed to a small set of invented records; that condition is not part of the stored requests. They were
taken with a page size of 10, so a test that reads them sets `page_size` to 10.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import requests

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "servicenow"
URL = "https://example.service-now.com"
PAGE_SIZE = 10
SELECT_PARAM = "sysparm_fields"
IGNORED = {SELECT_PARAM, "sysparm_offset"}
CREDENTIALS = {"SERVICENOW_USERNAME": "example.reader", "SERVICENOW_PASSWORD": "example-password"}


def load_capture(name: str) -> dict[str, Any]:
    """Return one capture: its request, status, headers and body."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def changed(name: str, *, headers: dict[str, str | None] | None = None, **changes: object) -> dict[str, Any]:
    """Return a capture with another `status` or `body`, or other `headers`. A header set to None is left out."""
    capture = copy.deepcopy(load_capture(name))
    capture["headers"] = {
        key: value for key, value in {**capture["headers"], **(headers or {})}.items() if value is not None
    }
    return {**capture, **changes}


def make_response(capture: dict[str, Any]) -> requests.Response:
    """Build a real `requests.Response`, so its `links` and `json` behave as they do on a live run."""
    response = requests.Response()
    response.status_code = capture["status"]
    response.headers.update(capture["headers"])
    body = capture["body"]
    response._content = (body if isinstance(body, str) else json.dumps(body)).encode()
    response.encoding = "utf-8"
    return response


def _request(url: str, params: dict[str, str] | None) -> tuple[str, dict[str, str]]:
    parts = urlsplit(url)
    return parts.path, {**dict(parse_qsl(parts.query)), **(params or {})}


def _page_key(path: str, params: dict[str, str]) -> tuple[Any, ...]:
    """Return what tells pages apart: everything but the selected fields. The first page has offset 0."""
    fixed = tuple(sorted((key, value) for key, value in params.items() if key not in IGNORED))
    return path, params.get("sysparm_offset", "0"), fixed


def _selection(params: dict[str, str]) -> set[str]:
    return {name for name in params.get(SELECT_PARAM, "").split(",") if name}


class FakeSession:
    """Serve the captured pages, and the queued answers or exceptions before them."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.queued: list[dict[str, Any] | Exception] = []
        self._pages: dict[tuple[Any, ...], list[tuple[set[str], dict[str, Any]]]] = {}
        for file in sorted(FIXTURES.glob("*.json")):
            capture = load_capture(file.stem)
            if capture["status"] == 200:
                path, params = _request(capture["request"]["path"], None)
                self._pages.setdefault(_page_key(path, params), []).append((_selection(params), capture))

    def tables(self) -> list[str]:
        """Return the table of each request, in the order of the requests."""
        return [path.rsplit("/", 1)[-1] for path, _ in self.requests]

    def get(
        self,
        url: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        *,
        allow_redirects: bool = True,
    ) -> requests.Response:
        """Answer one GET request."""
        assert headers == {"Accept": "application/json"}
        assert timeout, "a request without a timeout can wait without end"
        assert not allow_redirects, "a redirect can send the credentials to another host"
        path, merged = _request(url, params)
        self.requests.append((path, merged))
        if self.queued:
            answer = self.queued.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return make_response(answer)
        return make_response(self._page(path, merged))

    def _page(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        candidates = self._pages.get(_page_key(path, params), [])
        wanted = _selection(params)
        for captured, capture in candidates:
            if captured and not wanted:
                continue  # every field was asked for, and this capture holds a selection
            known = {name for row in capture["body"]["result"] for name in row}
            if captured and not wanted <= captured and wanted & known != wanted:
                continue
            rows = capture["body"]["result"]
            if wanted:
                rows = [{name: value for name, value in row.items() if name in wanted} for row in rows]
            return {**capture, "body": {"result": rows}}
        msg = f"no capture for {path} {params}"
        raise AssertionError(msg)
