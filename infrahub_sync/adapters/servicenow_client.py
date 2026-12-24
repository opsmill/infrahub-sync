"""Read-only ServiceNow Table API client and the validated source settings."""

from __future__ import annotations

import math
import os
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote, quote_plus, urlsplit

import requests
import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from requests.auth import HTTPBasicAuth

if TYPE_CHECKING:
    from collections.abc import Iterable

logger = structlog.get_logger(__name__)

TABLE_API = "/api/now/table/"
HEADERS = {"Accept": "application/json"}
RETRY_STATUSES = frozenset({429, 502, 503, 504})
MAX_RETRIES = 5  # one budget for status and connection retries
BACKOFF_BASE = 2.0
BACKOFF_CAP = 60.0
RESET_HEADER = "X-RateLimit-Reset"
TOTAL_HEADER = "X-Total-Count"
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_ERROR_LENGTH = 300
MAX_READS = 3  # of a table whose rows are deleted during the read

_TABLE_NAME = re.compile(r"[a-z][a-z0-9_]*")
_FIELD_PATH = r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*"
_FIELD_NAME = re.compile(_FIELD_PATH)
# One condition of an encoded query: its optional prefix, then the field, then an operator, which
# never starts with a character of a field name.
_CONDITION = re.compile(rf"(?:ORDERBYDESC|ORDERBY|GROUPBY|OR|NQ)?({_FIELD_PATH})")
# "^" separates the conditions; "^^" is a "^" in a value.
_SEPARATOR = re.compile(r"(?<!\^)\^(?!\^)")


class ServicenowError(ValueError):
    """A ServiceNow read that failed, with a message that holds no credentials."""


class ServicenowLink(BaseModel):
    """A table that links the records of a mapping to other records, such as `svc_ci_assoc`."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    table: str
    match: str
    value: str
    query: str = ""

    @field_validator("table")
    @classmethod
    def _table_name(cls, value: str) -> str:
        return table_name(value)

    @field_validator("match", "value")
    @classmethod
    def _field_name(cls, value: str) -> str:
        if not is_field_name(value):
            msg = f"'{value}' is not a ServiceNow field name"
            raise ValueError(msg)
        return value


class ServicenowResource(BaseModel):
    """Options of one schema mapping, under `settings.resources.<schema mapping name>`."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    query: str = ""
    links: dict[str, ServicenowLink] = Field(default_factory=dict)
    unresolved_references: Literal["fail", "drop", "skip"] | None = None  # None: the source setting
    skip_invalid_records: bool = False

    @field_validator("links")
    @classmethod
    def _link_names(cls, value: dict[str, ServicenowLink]) -> dict[str, ServicenowLink]:
        for name in value:
            if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
                msg = f"the link name '{name}' must hold only lowercase letters, digits and underscores"
                raise ValueError(msg)
        return value


class ServicenowSettings(BaseModel):
    """Connection settings; the `*_env` settings hold names of environment variables."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    url: str | None = None
    url_env: str = "SERVICENOW_URL"
    username_env: str = "SERVICENOW_USERNAME"
    password_env: str = "SERVICENOW_PASSWORD"
    page_size: int = Field(default=1000, gt=0, le=10000)
    timeout: float = Field(default=60, gt=0, allow_inf_nan=False)
    max_retry_after: float = Field(default=300, gt=0, allow_inf_nan=False)
    unresolved_references: Literal["fail", "drop", "skip"] = "fail"
    resources: dict[str, ServicenowResource] = Field(default_factory=dict)


def is_field_name(value: str) -> bool:
    """Return whether `value` can name a field, dotted through references or not."""
    return _FIELD_NAME.fullmatch(value) is not None


def table_name(value: str) -> str:
    """Return `value` when it is a table name, so it cannot change the path of a request."""
    if not _TABLE_NAME.fullmatch(value):
        msg = f"'{value}' is not a ServiceNow table name"
        raise ValueError(msg)
    return value


def query_fields(query: str) -> set[str]:
    """Return the fields that an encoded query reads.

    ServiceNow ignores a condition on a field that does not exist and returns every row, so the
    adapter selects these fields and checks that ServiceNow returns them.
    """
    fields: set[str] = set()
    related_list = False
    for condition in _SEPARATOR.split(query):
        # The conditions between RLQUERY and ENDRLQUERY apply to another table.
        if condition.startswith("RLQUERY"):
            related_list = True
        elif condition.startswith("ENDRLQUERY"):
            related_list = False
        elif not related_list and (match := _CONDITION.match(condition)):
            fields.add(match[1])
    return fields


@dataclass
class TableRead:
    """One read of a table: the rows a query selects, with every field that the mappings use."""

    table: str
    query: str = ""
    required: set[str] = field(default_factory=set)
    # Selected too, but allowed not to exist: the target of a transform can be a new name.
    optional: set[str] = field(default_factory=set)
    display_values: bool = False

    def selected(self) -> list[str]:
        """Return every field to select, with the references that a dotted field passes through."""
        fields = {"sys_id", *self.required, *self.optional, *query_fields(self.query)}
        for name in tuple(fields):
            parts = name.split(".")
            fields.update(".".join(parts[:end]) for end in range(1, len(parts)))
        return sorted(fields)

    def checked(self) -> set[str]:
        """Return the fields that must exist in the table."""
        return {*self.required, *query_fields(self.query)}


def _retry_after_seconds(value: str | None) -> float | None:
    """Return Retry-After as seconds; the header is a number or an HTTP date."""
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        pass
    else:
        return max(0.0, seconds) if math.isfinite(seconds) else None
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def _backoff(attempt: int) -> float:
    """Return an exponential delay with random jitter, between 1 s and the cap."""
    return random.uniform(1.0, max(1.0, min(BACKOFF_CAP, BACKOFF_BASE * 2**attempt)))


class ServicenowClient:
    """GET-only client for the Table API: follows the next links and retries temporary failures."""

    def __init__(self, settings: dict[str, Any]) -> None:
        try:
            self.options = ServicenowSettings.model_validate(settings)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                for error in exc.errors(include_url=False, include_context=False, include_input=False)
            )
            msg = f"ServiceNow: invalid source settings: {problems}"
            raise ValueError(msg) from None
        self.base_url = self._origin(self.options.url or self._environment(self.options.url_env))
        username = self._environment(self.options.username_env)
        password = self._environment(self.options.password_env)
        self._secrets = [password, username]
        self.session = requests.Session()
        # The bytes keep a password with characters outside Latin-1, which requests cannot encode.
        self.session.auth = HTTPBasicAuth(username.encode(), password.encode())
        self.request_count = 0

    @staticmethod
    def _environment(name: str) -> str:
        value = os.environ.get(name)
        if not value:
            msg = f"ServiceNow: the environment variable {name} is not set"
            raise ValueError(msg)
        return value

    @staticmethod
    def _origin(url: str) -> str:
        parts = urlsplit(url.strip().rstrip("/"))
        if any((parts.username, parts.password, parts.path, parts.query, parts.fragment)) or not parts.hostname:
            msg = "ServiceNow: url must be the address of the instance only, such as https://example.service-now.com"
            raise ValueError(msg)
        if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS):
            msg = "ServiceNow: url must use https, because each request carries the password"
            raise ValueError(msg)
        return f"{parts.scheme}://{parts.netloc}"

    def _redact(self, text: str) -> str:
        """Replace the credentials in the whole text, before anything shortens it."""
        for secret in self._secrets:
            for encoded in {secret, quote(secret, safe=""), quote_plus(secret)}:
                text = text.replace(encoded, "[redacted]")
        return re.sub(r"\b(Basic|Bearer)\s+[^\s\"',]+", r"\1 [redacted]", text, flags=re.IGNORECASE)

    def _error_text(self, response: requests.Response) -> str:
        """Return what ServiceNow says about a failed request, without credentials and shortened."""
        try:
            error = response.json().get("error")
            parts = [error.get("message"), error.get("detail")] if isinstance(error, dict) else [error]
        except (ValueError, AttributeError):
            return ""
        text = " ".join(self._redact(": ".join(str(part) for part in parts if part)).split())
        return f": {text[:MAX_ERROR_LENGTH]}" if text else ""

    def _get(self, url: str, params: dict[str, str] | None, table: str) -> requests.Response:
        """Send one GET request, and retry a temporary failure."""
        attempt = 0
        while True:
            self.request_count += 1
            try:
                response = self.session.get(
                    url, params=params, headers=HEADERS, timeout=self.options.timeout, allow_redirects=False
                )
            except requests.exceptions.SSLError as exc:
                msg = f"ServiceNow: {table}: the TLS connection failed: {self._redact(str(exc))[:MAX_ERROR_LENGTH]}"
                raise ServicenowError(msg) from None
            except (
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout,
                requests.exceptions.ChunkedEncodingError,  # the connection dropped inside the body
            ) as exc:
                reason = type(exc).__name__
                if attempt >= MAX_RETRIES:
                    msg = f"ServiceNow: {table}: {reason} after {MAX_RETRIES} retries"
                    raise ServicenowError(msg) from None
                wait = _backoff(attempt)
            except requests.exceptions.RequestException as exc:
                msg = f"ServiceNow: {table}: the request failed: {type(exc).__name__}"
                raise ServicenowError(msg) from None
            else:
                if response.status_code not in RETRY_STATUSES:
                    return response
                reason = f"HTTP {response.status_code}"
                wait = self._status_wait(response, table, attempt)
            attempt += 1
            logger.warning(
                "ServiceNow request failed, waiting before the next try",
                table=table,
                reason=reason,
                retry=attempt,
                retries=MAX_RETRIES,
                seconds=round(wait, 1),
            )
            time.sleep(wait)

    def _status_wait(self, response: requests.Response, table: str, attempt: int) -> float:
        """Return the seconds to wait before the next try, or raise when there is none."""
        failure = f"ServiceNow: {table}: HTTP {response.status_code}{self._error_text(response)}"
        retry_after = _retry_after_seconds(response.headers.get("Retry-After"))
        limit = self.options.max_retry_after
        if retry_after is not None and retry_after > limit:
            reset = response.headers.get(RESET_HEADER)
            try:
                resets_at = datetime.fromtimestamp(int(reset), tz=timezone.utc).isoformat() if reset else None
            except (ValueError, OverflowError, OSError):
                resets_at = reset
            msg = (
                f"{failure}. ServiceNow asks to wait {retry_after:.0f} s, more than the max_retry_after setting"
                f" of {limit:.0f} s" + (f"; the rate limit resets at {resets_at}" if resets_at else "")
            )
            raise ServicenowError(msg)
        if attempt >= MAX_RETRIES:
            msg = f"{failure}, after {MAX_RETRIES} retries"
            raise ServicenowError(msg)
        return retry_after if retry_after is not None else _backoff(attempt)

    def _rows(self, response: requests.Response, table: str) -> list[dict[str, Any]]:
        """Return the rows of a response, or raise when it does not hold a complete list."""
        status = response.status_code
        if status != 200:
            hints = {
                401: "check the user name and the password; ServiceNow can also refuse Basic authentication for an"
                " account that is not a service account",
                403: "the account has no role that can read this table, or a field of the query",
            }
            hint = f" ({hints[status]})" if status in hints else ""
            msg = f"ServiceNow: {table}: HTTP {status}{self._error_text(response)}{hint}"
            raise ServicenowError(msg)
        try:
            body = response.json()
        except ValueError:
            msg = (
                f"ServiceNow: {table}: the response is not JSON; the instance can be hibernating, or it returned a"
                " login page or an incomplete response"
            )
            raise ServicenowError(msg) from None
        rows = body.get("result") if isinstance(body, dict) else None
        if not isinstance(rows, list) or "error" in body or any(not isinstance(row, dict) for row in rows):
            msg = (
                f"ServiceNow: {table}: the response holds no complete list of rows{self._error_text(response)};"
                " when ServiceNow cancelled the request because it ran too long, set a smaller page_size"
            )
            raise ServicenowError(msg)
        return rows

    def _next_url(self, response: requests.Response, table: str) -> str | None:
        """Return the rel="next" link as ServiceNow sent it, once its host is the instance's."""
        url = response.links.get("next", {}).get("url")
        if url is None:
            return None
        parts = urlsplit(url)
        if f"{parts.scheme}://{parts.netloc}" != self.base_url:
            msg = f"ServiceNow: {table}: refused a next link to another host, {parts.hostname}"
            raise ServicenowError(msg)
        return url

    def read(self, request: TableRead) -> list[dict[str, Any]]:
        """Return every row that the account can read, each once."""
        params = {
            # Without a fixed order, a row can move to another page between two requests.
            "sysparm_query": "^".join(part for part in (request.query, "ORDERBYsys_id") if part),
            "sysparm_fields": ",".join(request.selected()),
            "sysparm_display_value": "all" if request.display_values else "false",
            "sysparm_exclude_reference_link": "true",
            "sysparm_limit": str(self.options.page_size),
        }
        rows: dict[str, dict[str, Any]] = {}
        for attempt in range(1, MAX_READS + 1):
            shrank = self._read_pages(request.table, params, rows)
            if not shrank:
                break
            # The next link counts rows from the start of the table. A row deleted from a page that
            # was read moves each later row forward, so the next page starts one row too late.
            logger.warning(
                "ServiceNow deleted rows of the table during the read, so the read can miss rows",
                table=request.table,
                read=attempt,
                reads=MAX_READS,
            )
        self._check_fields(request, rows.values(), params)
        return list(rows.values())

    def _read_pages(self, table: str, params: dict[str, str], rows: dict[str, dict[str, Any]]) -> bool:
        """Add every page of a table to `rows`, and return whether the table lost rows meanwhile."""
        url: str | None = f"{self.base_url}{TABLE_API}{table_name(table)}"
        query: dict[str, str] | None = params
        visited: set[str] = set()
        received = 0
        total: int | None = None
        shrank = False
        while url:
            if url in visited:
                msg = f"ServiceNow: {table}: the next link points at a page that was already read"
                raise ServicenowError(msg)
            visited.add(url)
            response = self._get(url, query, table)
            page = self._rows(response, table)
            received += len(page)
            for row in page:
                sys_id = row.get("sys_id")
                sys_id = sys_id.get("value") if isinstance(sys_id, dict) else sys_id
                if not sys_id:
                    msg = f"ServiceNow: {table}: a row has no sys_id; the account may not read that field"
                    raise ServicenowError(msg)
                rows[str(sys_id)] = row
            header = response.headers.get(TOTAL_HEADER, "")
            if header.isdigit():
                shrank |= total is not None and int(header) < total
                total = int(header)
            # A page can hold fewer rows than the limit, or none, because ServiceNow removes the
            # rows that the account cannot read after it selected the page. Only the link ends the read.
            url, query = self._next_url(response, table), None
        self._check_count(table, received, total)
        return shrank

    @staticmethod
    def _check_count(table: str, received: int, total: int | None) -> None:
        logger.info("ServiceNow table read", table=table, rows=received, total=total)
        if total is None or received >= total:
            return
        if received == 0:
            msg = (
                f"ServiceNow: {table}: {total} rows match, but the account can read none of them;"
                " give the account a role that can read this table"
            )
            raise ServicenowError(msg)
        logger.warning(
            "ServiceNow holds rows that the account cannot read", table=table, rows=received, hidden=total - received
        )

    def _check_fields(self, request: TableRead, rows: Iterable[dict[str, Any]], params: dict[str, str]) -> None:
        """Raise when a field of the config is in no row, because ServiceNow does not report it."""
        returned = {name for row in rows for name in row}
        if not returned:
            if not request.query:
                return
            # No row matched. An instance can be set to return no row for a query on an unknown
            # field, so read one row without the query to check the names.
            response = self._get(
                f"{self.base_url}{TABLE_API}{request.table}",
                {**params, "sysparm_query": "ORDERBYsys_id", "sysparm_limit": "1"},
                request.table,
            )
            returned = {name for row in self._rows(response, request.table) for name in row}
            if not returned:
                return
        missing = sorted(request.checked() - returned)
        if missing:
            msg = (
                f"ServiceNow: {request.table}: no row has the field {', '.join(missing)}. The table has no such field,"
                " or the account cannot read it. A field of a child table is not in the rows of its parent table."
            )
            raise ServicenowError(msg)
