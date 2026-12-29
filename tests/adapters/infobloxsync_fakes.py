"""Strict in-memory WAPI session whose data and errors come from captures."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import requests
import yaml

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "infobloxsync"
BEHAVIOR = Path(__file__).resolve().parents[2] / "dev/specs/002-infobloxsync-adapter/api-behavior.yml"


def capture(name: str) -> dict[str, Any]:
    """Return a fresh shortened response capture."""
    return json.loads((FIXTURES / name).read_text())


def response(data: dict[str, Any]) -> requests.Response:
    """Build a real requests response, preserving captured status and headers."""
    result = requests.Response()
    result.status_code = data["status"]
    result.headers.update(data["headers"])
    result._content = json.dumps(data["body"]).encode()  # pylint: disable=protected-access
    result.url = "https://wapi.example.test/wapi/v2.13.9/fixture"
    return result


class FakeSession(requests.Session):
    """Enforce the capture-backed read contract without using a socket."""

    def __init__(self) -> None:
        super().__init__()
        behavior = yaml.safe_load(BEHAVIOR.read_text())["endpoints"]
        self.filters = {entry["path"].rsplit("/", 1)[-1]: entry["filters_supported"] for entry in behavior}
        self.rows: dict[str, list[dict[str, Any]]] = {}
        self.selected_fields: dict[str, set[str]] = {}
        self.response_headers: dict[str, dict[str, str]] = {}
        self.calls: list[dict[str, Any]] = []
        self.queued: list[requests.Response | BaseException] = []
        self.tickets: dict[str, tuple[str, list[dict[str, Any]], int]] = {}
        for entry in behavior:
            kind = entry["path"].rsplit("/", 1)[-1]
            by_ref: dict[str, dict[str, Any]] = {}
            fields: set[str] = set()
            for name in entry["captures"]:
                data = capture(name)
                if data["status"] != 200:
                    continue
                self.response_headers.setdefault(kind, data["headers"])
                query = dict(parse_qsl(urlsplit(data["request"]["path"]).query))
                for parameter in ("_return_fields", "_return_fields+"):
                    fields.update(name for name in query.get(parameter, "").split(",") if name)
                body = data["body"]
                rows = body.get("result", [body]) if isinstance(body, dict) else body
                for row in rows:
                    if isinstance(row, dict) and "_ref" in row:
                        by_ref.setdefault(row["_ref"], {}).update(row)
                        fields.update(row)
            self.rows[kind] = list(by_ref.values())
            self.selected_fields[kind] = fields

    def get(self, url: str, params: Any = None, **kwargs: Any) -> requests.Response:  # noqa: ANN401, PLR0912
        """Serve selected rows; continuation carries no parameter but its ticket."""
        parts = urlsplit(url)
        assert parts.hostname == "wapi.example.test", "unexpected fake origin"
        query = dict(parse_qsl(parts.query))
        query.update({k: str(v) for k, v in (params or {}).items()})
        self.calls.append({"path": parts.path, "params": query, **kwargs})
        if len(self.calls) == 1:
            assert kwargs.get("auth"), "first request must use Basic"
        else:
            assert kwargs.get("auth") is None, "Basic must never be repeated"
            assert self.cookies.get("ibapauth"), "subsequent request must use the cookie"
        if self.queued:
            item = self.queued.pop(0)
            if isinstance(item, BaseException):
                raise item
            result = item
        else:
            kind = parts.path.rsplit("/", 1)[-1]
            assert kind in self.rows, "unsupported fake collection"
            if "_page_id" in query:
                assert set(query) == {"_page_id"}, "continuation repeats initial parameters"
                ticket = query["_page_id"]
                assert ticket in self.tickets, "unknown fake cursor"
                expected_kind, rows, size = self.tickets.pop(ticket)
                assert expected_kind == kind
            else:
                assert query.get("_paging") == query.get("_return_as_object") == "1"
                size = int(query["_max_results"])
                selected = set(query["_return_fields"].split(","))
                error = self._selection_error(kind, selected, query)
                if error is not None:
                    return error
                source = copy.deepcopy(self.rows[kind])
                for key, value in query.items():
                    if key.startswith("_"):
                        continue
                    assert key in self.filters[kind] or (kind == "network" and key.startswith("*"))
                    if key.startswith("*"):
                        source = [
                            r for r in source if str(r.get("extattrs", {}).get(key[1:], {}).get("value")) == value
                        ]
                    else:
                        source = [r for r in source if str(r.get(key)) == value]
                rows = [{k: v for k, v in row.items() if k == "_ref" or k in selected} for row in source]
            page, remaining = rows[:size], rows[size:]
            body: dict[str, Any] = {"result": page}
            if remaining:
                ticket = f"fake-ticket-{len(self.calls)}"
                self.tickets[ticket] = kind, remaining, size
                body["next_page_id"] = ticket
            result = response({"status": 200, "headers": self.response_headers[kind], "body": body})
        if result.status_code == 200 and not self.cookies.get("ibapauth"):
            self.cookies.set("ibapauth", "fixture-cookie")
        return result

    def _selection_error(self, kind: str, selected: set[str], query: dict[str, str]) -> requests.Response | None:
        if "_ref" in selected:
            return response(capture("02_networkview_paging_1000_ref.json"))
        if kind == "extensibleattributedef" and "extattrs" in selected:
            return response(capture("extensibleattributedef_plus_extattrs.json"))
        if "probe_nonexistent_field" in selected:
            return response(capture(kind + "_unknown_field.json"))
        assert selected <= self.selected_fields[kind], "uncaptured property selection"
        if kind == "range" and "network" in query:
            rejected = capture("range_empty_filter.json")
            original = dict(parse_qsl(urlsplit(rejected["request"]["path"]).query))
            if query["network"] == original["network"]:
                return response(rejected)
        return None
