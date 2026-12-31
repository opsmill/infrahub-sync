"""A small ServiceNow in memory, for the tests of the destination.

It does what the live instance did in the runs of dev/specs/003-servicenow-destination/api-behavior.yml,
the silent parts included: an unknown field and a value that is no choice are ignored with a success, a
long text is cut, a reference is stored without a check, and a class cannot be changed.
"""

from __future__ import annotations

import base64
import json
import re
import threading
import uuid
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import requests

TABLE_PATH = "/api/now/table/"
CMDB = ("cmdb_ci_netgear", "cmdb_ci_ip_switch", "cmdb_ci_ip_router", "cmdb_ci_network_adapter", "cmdb_ci_rack")
PARENTS = {
    **dict.fromkeys(CMDB, "cmdb_ci"),
    "cmdb_ci_ip_switch": "cmdb_ci_netgear",
    "cmdb_ci_ip_router": "cmdb_ci_netgear",
    "cmdb_ci": "cmdb",
}
CI_FIELDS = {
    "name": 255,
    "short_description": 20,
    "serial_number": 40,
    "install_status": 40,
    "location": 32,
    "correlation_id": 100,
    "sys_class_name": 80,
}
FIELDS: dict[str, dict[str, int]] = {
    "cmn_location": {"name": 100, "parent": 32, "latitude": 40},
    "cmdb_ci": CI_FIELDS,
    "cmdb_ci_network_adapter": {**CI_FIELDS, "cmdb_ci": 32, "mac_address": 40},
    "sys_user": {"name": 100, "user_name": 40, "active": 40},
    "sys_user_group": {"name": 100, "manager": 32},
    "sys_user_grmember": {"group": 32, "user": 32, "source": 40},
    "cmdb_rel_ci": {"parent": 32, "child": 32, "type": 32, "type.name": 80},
    "sys_db_object": {"name": 80, **{f"{'super_class.' * level}name": 80 for level in range(1, 12)}},
}
CHOICES = {"install_status": {"1", "3", "6", "7"}}
NO_RULE = {"cmdb_ci_rack"}
DEPENDENT = {"cmdb_ci_network_adapter": "Owns::Owned by"}


def _lineage(table: str) -> list[str]:
    names = [table]
    while names[-1] in PARENTS:
        names.append(PARENTS[names[-1]])
    return names


def _fields(table: str) -> dict[str, int]:
    return next(FIELDS[name] for name in _lineage(table) if name in FIELDS)


class FakeInstance:
    """Stands in for the `requests.Session` of the client."""

    def __init__(self) -> None:
        self.tables: dict[str, dict[str, dict[str, str]]] = {}
        self.keys: dict[tuple[str, str], str] = {}  # sys_object_source
        self.calls: list[tuple[str, dict[str, Any]]] = []  # the POST requests: path and body
        self.failures: list[tuple[str, requests.Response | Exception, bool]] = []
        self.refused: dict[str, str] = {}  # a text in a record: the error of the business rule that refuses it
        self.hidden: set[str] = set()  # the rows that the account cannot read
        self.ids = 0
        self._lock = threading.RLock()
        for table in (*CMDB, "cmn_location", "sys_user", "sys_user_group"):
            row = {"name": table}
            for level, parent in enumerate(_lineage(table)[1:], start=1):
                row[f"{'super_class.' * level}name"] = parent
            self.add("sys_db_object", **row)

    # --- What a test reads and prepares

    @property
    def relations(self) -> list[tuple[str, str, str]]:
        """Return the parent, the child and the type of each CI relationship."""
        return [(row["parent"], row["child"], row["type.name"]) for row in self.rows("cmdb_rel_ci").values()]

    def add(self, table: str, sys_id: str | None = None, **values: str) -> str:
        """Create a record, as somebody else would, and return its sys_id."""
        self.ids += 1
        sys_id = sys_id or f"{self.ids:032x}"
        blank = dict.fromkeys(_fields(table), "")
        self.tables.setdefault(table, {})[sys_id] = {
            **blank,
            "sys_id": sys_id,
            "sys_class_name": table,
            **values,
        }
        return sys_id

    def rows(self, table: str) -> dict[str, dict[str, str]]:
        """Return the records of a table and of its child tables."""
        return {
            sys_id: row for name, rows in self.tables.items() if table in _lineage(name) for sys_id, row in rows.items()
        }

    def named(self, table: str, name: str) -> dict[str, str]:
        """Return the one record with this name."""
        [row] = [row for row in self.rows(table).values() if row.get("name") == name]
        return row

    def fail(self, path: str, answer: requests.Response | Exception, *, after: bool = False) -> None:
        """Make the next request to `path` fail, before the instance handles it or after."""
        self.failures.append((path, answer, after))

    def sent(self, path: str) -> list[dict[str, Any]]:
        """Return the bodies of the POST requests to a path."""
        return [body for name, body in self.calls if name.endswith(path)]

    # --- The session

    def get(
        self,
        url: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,  # noqa: ARG002
        timeout: float | None = None,
        *,
        allow_redirects: bool = True,
    ) -> requests.Response:
        """Answer a read of a table."""
        assert timeout
        assert not allow_redirects
        parts = urlsplit(url)
        merged = {**dict(parse_qsl(parts.query)), **(params or {})}
        table = parts.path.removeprefix(TABLE_PATH)
        with self._lock:
            failure = self._failure(parts.path)
            return self._read(table, merged) if failure is None else failure

    def post(  # noqa: PLR0913  # the signature of requests
        self,
        url: str,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,  # pylint: disable=redefined-outer-name
        headers: dict[str, str] | None = None,  # noqa: ARG002
        timeout: float | None = None,
        *,
        allow_redirects: bool = True,
    ) -> requests.Response:
        """Answer a batch or a CMDB identification request."""
        assert timeout
        assert not allow_redirects
        path, body = urlsplit(url).path, json or {}
        with self._lock:
            self.calls.append((path, body))
            if (failure := self._failure(path)) is not None:
                return failure
            if path.endswith("/batch"):
                answer = {"serviced_requests": [self._batched(item) for item in body["rest_requests"]]}
            else:
                assert params
                answer = {"result": self._identify(body, params, dry_run=path.endswith("queryEnhanced"))}
            failure = self._failure(path, after=True)
            return respond(200, answer) if failure is None else failure

    def _failure(self, path: str, *, after: bool = False) -> requests.Response | None:
        for item in list(self.failures):
            if path.endswith(item[0]) and item[2] == after:
                self.failures.remove(item)
                if isinstance(item[1], Exception):
                    raise item[1]
                return item[1]
        return None

    # --- The Table API

    def _read(self, table: str, params: dict[str, str]) -> requests.Response:
        rows = [row for _, row in sorted(self.rows(table).items())]
        if table == "cmdb_rel_ci":
            classes = {sys_id: row["sys_class_name"] for sys_id, row in self.rows("cmdb_ci").items()}
            rows = [
                {**row, **{f"{side}.sys_class_name": classes.get(row[side], "") for side in ("parent", "child")}}
                for row in rows
            ]
        for condition in params["sysparm_query"].split("^"):
            if condition.startswith("ORDERBY"):
                continue
            match = re.fullmatch(r"([a-z_.]+)(ISNOTEMPTY|INSTANCEOF|STARTSWITH|IN|=|>)(.*)", condition)
            assert match, condition
            name, operator, value = match.groups()
            rows = [
                row
                for row in rows
                if {
                    "=": row.get(name) == value,
                    ">": row.get(name, "") > value,
                    "INSTANCEOF": value in _lineage(row.get(name, "")),
                    "STARTSWITH": row.get(name, "").startswith(value),
                    "IN": row.get(name) in value.split(","),
                    "ISNOTEMPTY": bool(row.get(name)),
                }[operator]
            ]
        limit = int(params["sysparm_limit"])
        wanted = params["sysparm_fields"].split(",")
        page = [
            {name: row[name] for name in wanted if name in row}
            for row in rows[:limit]
            if row["sys_id"] not in self.hidden
        ]
        response = respond(200, {"result": page})
        response.headers["X-Total-Count"] = str(len(rows))
        if len(rows) > limit:
            response.headers["Link"] = f'<https://example.service-now.com{TABLE_PATH}{table}?next=1>;rel="next"'
        return response

    def _batched(self, item: dict[str, Any]) -> dict[str, Any]:
        path = urlsplit(item["url"]).path.removeprefix(TABLE_PATH)
        table, _, sys_id = path.partition("/")
        values = json.loads(base64.b64decode(item["body"])) if "body" in item else {}
        status, body = self._change(item["method"], table, sys_id, values)
        return {
            "id": item["id"],
            "status_code": status,
            "body": base64.b64encode(json.dumps(body).encode()).decode(),
        }

    def _change(self, method: str, table: str, sys_id: str, values: dict[str, str]) -> tuple[int, dict[str, Any]]:
        rows = self.rows(table)
        refusal = next((error for text, error in self.refused.items() if text in values.values()), None)
        if refusal:
            return 403, {"error": {"message": "Operation Failed", "detail": refusal}}
        if method == "POST":
            sys_id = values.pop("sys_id", uuid.uuid4().hex)
            if sys_id in rows:
                return 403, {"error": {"message": "Operation Failed", "detail": "Error during insert"}}
            self.add(table, sys_id)
            self._store(self.tables[table][sys_id], values)
            return 201, {"result": {"sys_id": sys_id}}
        if sys_id not in rows:
            return 404, {"error": {"message": "No Record found", "detail": "Record doesn't exist"}}
        if method == "DELETE":
            for group in self.tables.values():
                group.pop(sys_id, None)
            return 204, {}
        self._store(rows[sys_id], values)
        return 200, {"result": {"sys_id": sys_id}}

    @staticmethod
    def _store(row: dict[str, str], values: dict[str, str]) -> bool:
        before = dict(row)
        for name, value in values.items():
            size = _fields(row["sys_class_name"]).get(name)
            if size is None or name in {"sys_id", "sys_class_name"}:
                continue
            if value and name in CHOICES and value not in CHOICES[name]:
                continue
            row[name] = value[:size]
        return row != before

    # --- The CMDB identification API

    def _identify(self, body: dict[str, Any], params: dict[str, str], *, dry_run: bool) -> dict[str, Any]:
        assert "partial_payloads:false" in params["options"]
        answers = []
        owners = {link["child"]: (link["parent"], link["type"]) for link in body["relations"]}
        for index, item in enumerate(body["items"]):
            owner = None
            if index in owners:
                position, relation = owners[index]
                owner = body["items"][position]["values"].get("sys_id")
                if relation != DEPENDENT.get(item["className"]):
                    owner = None
            answers.append({"inputIndices": [index], **self._identify_item(item, owner, params, dry_run=dry_run)})
        return {"items": answers, "relations": []}

    def _identify_item(  # noqa: PLR0911  # one answer for each case
        self, item: dict[str, Any], owner: str | None, params: dict[str, str], *, dry_run: bool
    ) -> dict[str, Any]:
        table, values = item["className"], item["values"]

        def error(code: str) -> dict[str, Any]:
            return {"sysId": "Unknown", "errors": [{"error": code, "message": f"about {table}"}]}

        if params["sysparm_data_source"] != "ServiceNow":
            return error("INVALID_INPUT_DATA")
        if any(text in values.values() for text in self.refused):
            return error("INSERT_FAILED")
        if table in NO_RULE:
            return error("IDENTIFICATION_RULE_MISSING")
        rows = self.rows(table)
        key = item.get("sys_object_source_info", {}).get("source_native_key")
        found = values.get("sys_id") or self.keys.get((table, key or ""))
        if found and found not in rows:
            return error("INVALID_INPUT_DATA")
        if not found:
            if table in DEPENDENT and not owner:
                return error("MISSING_DEPENDENCY")
            if not values.get("name"):
                return error("MISSING_MATCHING_ATTRIBUTES")
            found = self._identified(table, values, owner)
        if dry_run:
            return {"operation": "UPDATE" if found else "INSERT", **({"sysId": found} if found else {})}
        operation = "NO_CHANGE"
        if not found:
            found, operation = self.add(table), "INSERT"
        self._relate(owner, found, table)
        if self._store(self.rows(table)[found], values) and operation != "INSERT":
            operation = "UPDATE"
        if key:
            self.keys[table, key] = found
        return {"operation": operation, "sysId": found}

    def _relate(self, owner: str | None, sys_id: str, table: str) -> None:
        if owner and table in DEPENDENT and (owner, sys_id, DEPENDENT[table]) not in self.relations:
            self.add("cmdb_rel_ci", parent=owner, child=sys_id, **{"type.name": DEPENDENT[table]})

    def _identified(self, table: str, values: dict[str, str], owner: str | None) -> str | None:
        """Match a serial number when both sides have one, and else the name."""
        owned = {child for parent, child, _ in self.relations if parent == owner}
        for sys_id, row in self.rows(table).items():
            if owner and sys_id not in owned:
                continue
            serials = {row.get("serial_number", ""), values.get("serial_number", "")}
            same = len(serials) == 1 if "" not in serials else row["name"] == values["name"]
            if same:
                return sys_id
        return None


def respond(status: int, body: Any, headers: dict[str, str] | None = None) -> requests.Response:  # noqa: ANN401
    """Build a real `requests.Response`."""
    response = requests.Response()
    response.status_code = status
    response.headers.update({"Content-Type": "application/json", **(headers or {})})
    response._content = json.dumps(body).encode()
    return response
