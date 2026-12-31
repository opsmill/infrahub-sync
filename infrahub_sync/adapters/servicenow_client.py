"""ServiceNow REST client, for the Table API and the CMDB identification API, and the validated settings."""

from __future__ import annotations

import math
import os
import random
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import SplitResult, quote, quote_plus, urlsplit

import requests
import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from requests.adapters import HTTPAdapter
from requests.auth import AuthBase, HTTPBasicAuth

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

logger = structlog.get_logger(__name__)

TABLE_API = "/api/now/table/"
BATCH_API = "/api/now/v1/batch"
IRE_API = "/api/now/identifyreconcile"
TOKEN_PATH = "/oauth_token.do"
TOKEN_REQUEST = "OAuth token"  # names the request in errors and logs, as a table does for a read
HEADERS = {"Accept": "application/json"}
RETRY_STATUSES = frozenset({429, 502, 503, 504})
MAX_RETRIES = 5  # one budget for status and connection retries
BACKOFF_BASE = 2.0
BACKOFF_CAP = 60.0
RESET_HEADER = "X-RateLimit-Reset"
TOTAL_HEADER = "X-Total-Count"
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_ERROR_LENGTH = 300
PROBE_ROWS = 100  # to check the names of the fields when a query matched no row
DEFAULT_PORTS = {"https": 443, "http": 80}

_TABLE_NAME = re.compile(r"[a-z][a-z0-9_]*")
_FIELD_PATH = r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*"
_FIELD_NAME = re.compile(_FIELD_PATH)
# One condition of an encoded query: its optional prefix, the field, then an operator, which never
# starts with a character of a field name.
_CONDITION = re.compile(rf"(?:OR|GOTO)?({_FIELD_PATH})(?![a-z0-9_.]).")
# Conditions that name no field of the table, so the adapter cannot check them.
_UNCHECKED_CONDITIONS = ("123TEXTQUERY321", "TEXTQUERY", "JOIN", "SUBQUERY", "ENDSUBQUERY")
_SORT_CONDITIONS = ("ORDERBY", "GROUPBY")
_ACCESS_TOKEN = re.compile(r"[!-~]+")  # visible ASCII, so a token cannot break the header
# "^" separates the conditions; "^^" is a "^" in a value.
_SEPARATOR = re.compile(r"(?<!\^)\^(?!\^)")


class ServicenowError(ValueError):
    """A ServiceNow request that failed, with a message that holds no credentials."""


class IncompleteRowsError(ServicenowError):
    """ServiceNow answered HTTP 200 without a complete list of rows."""


# Key of a record that holds the fields ServiceNow left out, because the account cannot read them.
UNREADABLE = "__unreadable"


def query_alternatives(query: str) -> list[list[str]]:
    """Split an encoded query into its conditions, one list for each part that `^NQ` starts.

    The end marker and the sort order are left out, because the adapter adds conditions of its own.
    The conditions between RLQUERY and ENDRLQUERY apply to another table and stay one condition.
    """
    alternatives: list[list[str]] = [[]]
    related: list[str] | None = None
    for part in _SEPARATOR.split(query):
        if related is not None:
            related.append(part)
            if part.startswith("ENDRLQUERY"):
                alternatives[-1].append("^".join(related))
                related = None
            continue
        condition = part
        if condition.startswith("NQ"):
            alternatives.append([])
            condition = condition[2:]
        if condition.startswith("RLQUERY"):
            related = [condition]
        elif condition not in {"", "EQ"} and not condition.startswith(_SORT_CONDITIONS):
            alternatives[-1].append(condition)
    if related is not None:
        msg = "the query has RLQUERY without ENDRLQUERY"
        raise ValueError(msg)
    return [conditions for conditions in alternatives if conditions] or [[]]


def query_fields(query: str) -> set[str]:
    """Return the fields that an encoded query reads, or raise when a condition cannot be understood.

    ServiceNow ignores a condition on a field that does not exist and returns every row, so the
    adapter selects these fields and checks that ServiceNow returns them.
    """
    fields: set[str] = set()
    for condition in (item for conditions in query_alternatives(query) for item in conditions):
        if condition.startswith(("RLQUERY", *_UNCHECKED_CONDITIONS)):
            continue
        match = _CONDITION.match(condition)
        if not match:
            msg = f"'{condition}' is not a condition of an encoded query, such as active=true"
            raise ValueError(msg)
        fields.add(match[1])
    return fields


def _checked_query(value: str) -> str:
    query_fields(value)
    return value


class ServicenowLink(BaseModel):
    """A table that links the records of a mapping to other records, such as `svc_ci_assoc`."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    table: str
    match: str
    value: str
    query: str = ""
    remove: bool = False  # destination: delete the links of peers that the Infrahub node does not have
    set: dict[str, str] = Field(default_factory=dict)  # destination: other fields of a new link, with their values

    _query = field_validator("query")(_checked_query)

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


def stored_text(value: Any) -> str:
    """Return a value as the text that ServiceNow stores and returns."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class ServicenowOwner(BaseModel):
    """The CI that a dependent CI belongs to, such as the device of an interface.

    ServiceNow identifies such a CI by its own fields and its relationship to the other one.
    """

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    field: str  # a relationship of the kind, or a path through peers: `interface.device`
    relation: str = "Owns::Owned by"
    side: Literal["parent", "child"] = "parent"  # the side of the relationship type that the owner takes


class ServicenowUnmatched(BaseModel):
    """What happens to a record that an earlier sync wrote and whose Infrahub node is gone."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    action: Literal["keep", "retire", "delete"] = "keep"
    set: dict[str, str] = Field(default_factory=dict)  # retire: the fields to set, with their values
    limit: int = Field(default=100, ge=0)  # refuse a sync that would retire or delete more records

    @model_validator(mode="before")
    @classmethod
    def _text_values(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("set"), dict):
            return {**data, "set": {name: stored_text(value) for name, value in data["set"].items()}}
        return data

    @model_validator(mode="after")
    def _retire_fields(self) -> ServicenowUnmatched:
        if (self.action == "retire") != bool(self.set):
            msg = "`set` names the fields that `action: retire` changes, and belongs to that action only"
            raise ValueError(msg)
        if any(not is_column(name) or name == "sys_id" for name in self.set):
            msg = "`set` must hold names of fields of the table"
            raise ValueError(msg)
        return self


# The options of a schema mapping that only a ServiceNow destination uses.
DESTINATION_OPTIONS = frozenset({"api", "values", "columns", "owner", "id_field", "unmatched"})


class ServicenowResource(BaseModel):
    """Options of one schema mapping, under `settings.resources.<schema mapping name>`."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    query: str = ""
    links: dict[str, ServicenowLink] = Field(default_factory=dict)
    unresolved_references: Literal["fail", "drop", "skip"] | None = None  # None: the source setting
    skip_invalid_records: bool = False
    api: Literal["auto", "ire", "table"] = "auto"  # auto: ire for a table of the CMDB
    values: dict[str, dict[str, str]] = Field(default_factory=dict)  # field: {Infrahub value: ServiceNow value}
    columns: dict[str, str] = Field(default_factory=dict)  # ServiceNow field: Jinja expression over the node
    owner: ServicenowOwner | None = None
    id_field: str | None = None  # the ServiceNow field that holds the id of the Infrahub node
    unmatched: ServicenowUnmatched = Field(default_factory=ServicenowUnmatched)

    @field_validator("values", mode="before")
    @classmethod
    def _value_texts(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        return {
            field: {stored_text(key): stored_text(item) for key, item in items.items()}
            if isinstance(items, dict)
            else items
            for field, items in value.items()
        }

    @field_validator("columns")
    @classmethod
    def _column_names(cls, value: dict[str, str]) -> dict[str, str]:
        for name in value:
            if not is_column(name) or name == "sys_id":
                msg = f"'{name}' is not a field that the adapter can write"
                raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def _id_field(self) -> ServicenowResource:
        if self.id_field is not None and (not is_column(self.id_field) or self.id_field == "sys_id"):
            msg = f"id_field: '{self.id_field}' is not a field that the adapter can write"
            raise ValueError(msg)
        if self.unmatched.action != "keep" and self.id_field is None:
            msg = "unmatched needs id_field, which tells the records of this sync from the other records of the table"
            raise ValueError(msg)
        return self

    _query = field_validator("query")(_checked_query)

    @field_validator("links")
    @classmethod
    def _link_names(cls, value: dict[str, ServicenowLink]) -> dict[str, ServicenowLink]:
        for name in value:
            if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
                msg = f"the link name '{name}' must hold only lowercase letters, digits and underscores"
                raise ValueError(msg)
            if name == "sys_id":
                msg = "a link cannot be named sys_id, which is the identity of each record"
                raise ValueError(msg)
        return value


class ServicenowSettings(BaseModel):
    """Connection settings; the `*_env` settings hold names of environment variables."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    url: str | None = None
    url_env: str = "SERVICENOW_URL"
    auth_method: Literal["basic", "oauth_client_credentials", "oauth_password"] = "basic"
    username_env: str = "SERVICENOW_USERNAME"
    password_env: str = "SERVICENOW_PASSWORD"
    client_id_env: str = "SERVICENOW_CLIENT_ID"
    client_secret_env: str = "SERVICENOW_CLIENT_SECRET"
    page_size: int = Field(default=1000, gt=0, le=10000)
    timeout: float = Field(default=60, gt=0, allow_inf_nan=False)
    max_retry_after: float = Field(default=300, gt=0, allow_inf_nan=False)
    unresolved_references: Literal["fail", "drop", "skip"] = "fail"
    discovery_source: str | None = None  # destination: a choice of cmdb_ci.discovery_source
    # destination: names this Infrahub in `id_field`, when several write to the same ServiceNow
    infrahub_name: str = Field(default="", pattern=r"^[A-Za-z0-9_-]*$", max_length=30)
    write_batch_size: int = Field(default=100, gt=0, le=250)
    write_concurrency: int = Field(default=4, gt=0, le=16)
    stored_differently: Literal["fail", "warn"] = "fail"  # when ServiceNow does not store a value as it was sent
    resources: dict[str, ServicenowResource] = Field(default_factory=dict)


def is_field_name(value: str) -> bool:
    """Return whether `value` can name a field, dotted through references or not."""
    return _FIELD_NAME.fullmatch(value) is not None


def is_column(value: str) -> bool:
    """Return whether `value` names a field of the table itself, which the adapter can write."""
    return is_field_name(value) and "." not in value


def table_name(value: str) -> str:
    """Return `value` when it is a table name, so it cannot change the path of a request."""
    if not _TABLE_NAME.fullmatch(value):
        msg = f"'{value}' is not a ServiceNow table name"
        raise ValueError(msg)
    return value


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


def _address(parts: SplitResult) -> str:
    """Return the scheme, host and port of a URL in one form: lowercase, without a default port."""
    host = f"[{parts.hostname}]" if ":" in (parts.hostname or "") else parts.hostname
    port = "" if parts.port in {None, DEFAULT_PORTS.get(parts.scheme)} else f":{parts.port}"
    return f"{parts.scheme}://{host}{port}"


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


def backoff(attempt: int) -> float:
    """Return an exponential delay with random jitter, between 1 s and the cap."""
    return random.uniform(1.0, max(1.0, min(BACKOFF_CAP, BACKOFF_BASE * 2**attempt)))


class BearerAuth(AuthBase):
    """Send an OAuth access token. As the `auth` of a session, it also keeps requests from reading .netrc."""

    def __init__(self, token: str) -> None:
        self.token = token

    def __call__(self, r: requests.PreparedRequest) -> requests.PreparedRequest:
        """Add the token to a request."""
        r.headers["Authorization"] = f"Bearer {self.token}"  # ty: ignore[invalid-assignment]
        return r


def _no_auth(request: requests.PreparedRequest) -> requests.PreparedRequest:
    """Send a token request without an Authorization header, because its form holds the credentials."""
    return request


class ServicenowClient:
    """Client that follows the next links of a read and retries temporary failures.

    A source only reads. A destination also calls `call`, from several threads.
    """

    def __init__(self, settings: dict[str, Any]) -> None:
        try:
            self.options = ServicenowSettings.model_validate(settings)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                for error in exc.errors(include_url=False, include_context=False, include_input=False)
            )
            msg = f"ServiceNow: invalid settings: {problems}"
            raise ValueError(msg) from None
        self.base_url = self._origin(self.options.url or self._environment(self.options.url_env))
        self.session = requests.Session()
        self.session.mount(self.base_url, HTTPAdapter(pool_maxsize=max(10, self.options.write_concurrency)))
        self.request_count = 0
        self.hidden_rows: dict[str, int] = {}  # for each table, the rows that exist and were not read
        self._token_lock = threading.Lock()
        self._token_number = 0
        self._token_form: dict[str, str] = {}  # empty: Basic authentication
        self._has_token = False
        self._token_accepted = False  # whether ServiceNow accepted the current token at least once
        self._token_expires = math.inf  # on the monotonic clock
        user: dict[str, str] = {}
        if self.options.auth_method != "oauth_client_credentials":
            user = {
                "username": self._environment(self.options.username_env),
                "password": self._environment(self.options.password_env),
            }
        if self.options.auth_method == "basic":
            # The bytes keep a password with characters outside Latin-1, which requests cannot encode.
            self.session.auth = HTTPBasicAuth(user["username"].encode(), user["password"].encode())
            self._secrets = [user["password"], user["username"]]
            return
        client = {
            "client_id": self._environment(self.options.client_id_env),
            "client_secret": self._environment(self.options.client_secret_env),
        }
        self._token_form = {"grant_type": self.options.auth_method.removeprefix("oauth_"), **client, **user}
        self._secrets = [*client.values(), *user.values()]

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
            msg = "ServiceNow: url must use https, because the requests carry credentials"
            raise ValueError(msg)
        return _address(parts)

    def _redact(self, text: str) -> str:
        """Replace the credentials in the whole text, before anything shortens it."""
        # The longest first: a client ID can be the start of the client secret.
        for secret in sorted(self._secrets, key=len, reverse=True):
            for encoded in (secret, quote(secret, safe=""), quote_plus(secret)):
                text = text.replace(encoded, "[redacted]")
        return re.sub(r"\b(Basic|Bearer)\s+[^\s\"',]+", r"\1 [redacted]", text, flags=re.IGNORECASE)

    def _error_text(self, response: requests.Response) -> str:
        """Return what ServiceNow says about a failed request, without credentials and shortened."""
        try:
            body = response.json()
            error = body.get("error")
            # The Table API sends an object, the token endpoint a text and its description.
            values = (error, "message", "detail") if isinstance(error, dict) else (body, "error", "error_description")
            parts = [values[0].get(name) for name in values[1:]]
        except (ValueError, AttributeError):
            return ""
        text = " ".join(self._redact(": ".join(str(part) for part in parts if part)).split())
        return f": {text[:MAX_ERROR_LENGTH]}" if text else ""

    def _get(self, url: str, params: dict[str, str] | None, table: str) -> requests.Response:
        """Send one GET request."""

        def send() -> requests.Response:
            return self.session.get(
                url, params=params, headers=HEADERS, timeout=self.options.timeout, allow_redirects=False
            )

        return self._authorized(send, table)

    def _authorized(self, send: Callable[[], requests.Response], table: str) -> requests.Response:
        """Send one request, with a new token when ServiceNow no longer accepts the current one."""
        if not self._token_form:
            return self._send(send, table)
        with self._token_lock:
            if not self._has_token:
                self._renew_token()
            number = self._token_number
        response = self._send(send, table)
        # A token can also expire before its first use, while a retry waits.
        if response.status_code == 401:
            with self._token_lock:
                renewed = self._token_number != number  # by another thread, while this one waited
                if not renewed and (self._token_accepted or time.monotonic() >= self._token_expires):
                    logger.info("ServiceNow no longer accepts the OAuth token, asking for a new one", table=table)
                    self._renew_token()
                    renewed = True
            if renewed:
                response = self._send(send, table)
        if response.status_code != 401:
            self._token_accepted = True
        return response

    def call(self, path: str, body: dict[str, Any], name: str, params: dict[str, str] | None = None) -> tuple[int, Any]:
        """Send one POST request, and return its status and its JSON body, or an error text.

        A temporary failure is sent again, also when it is not known whether ServiceNow handled the
        request. So every write must have the same result when it runs twice.
        """

        def send() -> requests.Response:
            return self.session.post(
                f"{self.base_url}{path}",
                params=params,
                json=body,
                headers=HEADERS,
                timeout=self.options.timeout,
                allow_redirects=False,
            )

        response = self._authorized(send, name)
        if response.status_code in {401, 403}:
            msg = (
                f"ServiceNow: {name}: HTTP {response.status_code}{self._error_text(response)} (check the credentials,"
                " and whether the account has a role that can use this API)"
            )
            raise ServicenowError(msg)
        if response.status_code == 200:
            try:
                return 200, response.json()
            except ValueError:
                msg = f"ServiceNow: {name}: the response is not JSON; the instance can be hibernating"
                raise ServicenowError(msg) from None
        return int(response.status_code or 0), f"HTTP {response.status_code}{self._error_text(response)}"

    def safe_text(self, text: Any) -> str:
        """Return a text that ServiceNow sent, without credentials and shortened."""
        return " ".join(self._redact(str(text)).split())[:MAX_ERROR_LENGTH]

    def rows_by_id(
        self, table: str, fields: Iterable[str], sys_ids: Iterable[str], query: str = ""
    ) -> dict[str, dict[str, Any]]:
        """Return the rows with these sys_ids, 200 at most, by sys_id.

        A row that does not exist, or that `query` does not select, is left out.
        """
        ids = list(sys_ids)
        chosen = f"sys_idIN{','.join(ids)}"
        parts = ["^".join([*conditions, chosen]) for conditions in query_alternatives(query)] if query else [chosen]
        params = {
            "sysparm_query": "^NQ".join(parts),
            "sysparm_fields": ",".join(sorted({"sys_id", *fields})),
            "sysparm_display_value": "false",
            "sysparm_exclude_reference_link": "true",
            "sysparm_limit": str(len(ids)),
        }
        for attempt in range(MAX_RETRIES):
            try:
                rows = self._rows(self._get(f"{self.base_url}{TABLE_API}{table_name(table)}", params, table), table)
                break
            except IncompleteRowsError as exc:
                # ServiceNow can fail inside a request and answer HTTP 200, and accept the same request later.
                if attempt == MAX_RETRIES - 1:
                    raise
                logger.warning("ServiceNow read failed, waiting before the next try", table=table, reason=str(exc))
                time.sleep(backoff(attempt))
        return {self._sys_id(row, table): row for row in rows}

    def is_cmdb_table(self, table: str) -> bool:
        """Return whether a table extends the base table of the CMDB."""
        levels = [f"{'super_class.' * level}name" for level in range(12)]
        try:
            rows = self.read(TableRead(table="sys_db_object", query=f"name={table_name(table)}", optional=set(levels)))
        except ServicenowError as exc:
            msg = f"{exc}. The adapter reads sys_db_object to choose the API; set `api` in settings.resources instead"
            raise ServicenowError(msg) from None
        if not rows:
            msg = f"ServiceNow: the instance has no table {table}"
            raise ServicenowError(msg)
        return any(rows[0].get(level) == "cmdb" for level in levels)

    def _renew_token(self) -> None:
        """Ask ServiceNow for an access token, and use it for the next requests."""
        self._has_token = self._token_accepted = False
        self.session.auth = None
        self.session.cookies.clear()  # they belong to the session of the token before

        def send() -> requests.Response:
            return self.session.post(
                f"{self.base_url}{TOKEN_PATH}",
                data=self._token_form,
                headers=HEADERS,
                auth=_no_auth,
                timeout=self.options.timeout,
                allow_redirects=False,
            )

        response = self._send(send, TOKEN_REQUEST)
        if response.status_code != 200:
            hint = ""
            if response.status_code in {400, 401}:
                hint = " (check the client ID and the client secret, and whether the instance allows this grant type"
                hint += ", and the user name and the password)" if "username" in self._token_form else ")"
            msg = f"ServiceNow: {TOKEN_REQUEST}: HTTP {response.status_code}{self._error_text(response)}{hint}"
            raise ServicenowError(msg)
        try:
            body = response.json()
            token, lifetime = body.get("access_token"), body.get("expires_in")
        except (ValueError, AttributeError):
            token = lifetime = None
        if not isinstance(token, str) or not _ACCESS_TOKEN.fullmatch(token):
            # Without the text of the response, because it can hold a token that is not redacted yet.
            msg = f"ServiceNow: {TOKEN_REQUEST}: the response holds no valid access token; the instance can be hibernating"
            raise ServicenowError(msg)
        self._token_expires = time.monotonic() + lifetime if isinstance(lifetime, (int, float)) else math.inf
        self._secrets = [*self._secrets, token]
        self._token_number += 1
        self.session.auth = BearerAuth(token)
        self._has_token = True

    def _send(self, send: Callable[[], requests.Response], table: str) -> requests.Response:
        """Send one request, and retry a temporary failure."""
        attempt = 0
        while True:
            self.request_count += 1
            try:
                response = send()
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
                wait = backoff(attempt)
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
                resets_at = None  # not a time, and the text of a header can hold anything
            msg = (
                f"{failure}. ServiceNow asks to wait {retry_after:.0f} s, more than the max_retry_after setting"
                f" of {limit:.0f} s" + (f"; the rate limit resets at {resets_at}" if resets_at else "")
            )
            raise ServicenowError(msg)
        if attempt >= MAX_RETRIES:
            msg = f"{failure}, after {MAX_RETRIES} retries"
            raise ServicenowError(msg)
        return retry_after if retry_after is not None else backoff(attempt)

    def _rows(self, response: requests.Response, table: str) -> list[dict[str, Any]]:
        """Return the rows of a response, or raise when it does not hold a complete list."""
        status = response.status_code
        if status != 200:
            hints = {
                401: "ServiceNow refused a new OAuth token; check the user of the OAuth client"
                if self._token_form
                else "check the user name and the password; ServiceNow can also refuse Basic authentication for an"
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
            raise IncompleteRowsError(msg)
        return rows

    def _next_url(self, response: requests.Response, table: str) -> str | None:
        """Return the rel="next" link as ServiceNow sent it, once its host is the instance's."""
        url = response.links.get("next", {}).get("url")
        if url is None:
            return None
        parts = urlsplit(url)
        if _address(parts) != self.base_url:
            msg = f"ServiceNow: {table}: refused a next link to another host, {parts.hostname}"
            raise ServicenowError(msg)
        return url

    def read(self, request: TableRead) -> list[dict[str, Any]]:
        """Return every row that the account can read, each once."""
        params = {
            "sysparm_fields": ",".join(request.selected()),
            "sysparm_display_value": "all" if request.display_values else "false",
            "sysparm_exclude_reference_link": "true",
            "sysparm_limit": str(self.options.page_size),
        }
        rows: dict[str, dict[str, Any]] = {}
        total: int | None = None
        for page, page_total in self._pages(request.table, params, query_alternatives(request.query)):
            total = page_total if total is None else total
            rows.update(page)
        self._check_count(request.table, len(rows), total)
        self._check_fields(request, rows.values(), params)
        return list(rows.values())

    def _pages(
        self, table: str, params: dict[str, str], alternatives: list[list[str]]
    ) -> Iterator[tuple[dict[str, dict[str, Any]], int | None]]:
        """Yield the rows of each page by sys_id, with the number of rows that match from there on.

        The next link of ServiceNow says whether more rows follow, but it counts rows from the start
        of the table: a row deleted meanwhile moves the later rows forward, and the next page misses
        one. So each page asks for the rows after the last sys_id instead. The link is followed only
        after a page without a readable row, which gives no sys_id to continue from.
        """
        start = f"{self.base_url}{TABLE_API}{table_name(table)}"
        seen: set[str] = set()
        last = ""
        link: str | None = None
        while True:
            if link is None:
                after = [f"sys_id>{last}"] if last else []
                query = "^NQ".join("^".join([*conditions, *after]) for conditions in alternatives)
                order = "^".join(part for part in (query, "ORDERBYsys_id") if part)
                response = self._get(start, {"sysparm_query": order, **params}, table)
            else:
                response = self._get(link, None, table)
            page = {self._sys_id(row, table): row for row in self._rows(response, table)}
            following = self._next_url(response, table)
            if page.keys() & seen or (following and following in seen):
                msg = f"ServiceNow: {table}: ServiceNow returned a page that was already read"
                raise ServicenowError(msg)
            header = response.headers.get(TOTAL_HEADER, "")
            yield page, int(header) if header.isdigit() else None
            if following is None:
                return
            if page:
                seen.update(page)
                last = list(page)[-1]
                link = None
            else:
                seen.add(following)
                link = following

    @staticmethod
    def _sys_id(row: dict[str, Any], table: str) -> str:
        sys_id = row.get("sys_id")
        sys_id = sys_id.get("value") if isinstance(sys_id, dict) else sys_id
        if not sys_id:
            msg = f"ServiceNow: {table}: a row has no sys_id; the account may not read that field"
            raise ServicenowError(msg)
        return str(sys_id)

    def _check_count(self, table: str, received: int, total: int | None) -> None:
        logger.info("ServiceNow table read", table=table, rows=received, total=total)
        if total is None or received >= total:
            return
        if received == 0:
            msg = (
                f"ServiceNow: {table}: {total} rows match, but the account can read none of them;"
                " give the account a role that can read this table"
            )
            raise ServicenowError(msg)
        self.hidden_rows[table] = total - received
        logger.warning(
            "ServiceNow holds rows that the account cannot read, or deleted rows during the read",
            table=table,
            rows=received,
            missing=total - received,
        )

    def _check_fields(self, request: TableRead, rows: Iterable[dict[str, Any]], params: dict[str, str]) -> None:
        """Raise when a field of the config is in no row, because ServiceNow does not report it."""
        returned = {name for row in rows for name in row}
        if not returned:
            if not request.query:
                return
            # No row matched. An instance can be set to return no row for a query on an unknown
            # field, so read rows without the query to check the names.
            probe = {**params, "sysparm_limit": str(min(PROBE_ROWS, self.options.page_size))}
            total: int | None = None
            for page, page_total in self._pages(request.table, probe, [[]]):
                total = page_total if total is None else total
                returned = {name for row in page.values() for name in row}
                if returned:
                    break
            else:
                self._check_count(request.table, 0, total)
                return
        missing = sorted(request.checked() - returned)
        if missing:
            msg = (
                f"ServiceNow: {request.table}: no row has the field {', '.join(missing)}. The table has no such field,"
                " or the account cannot read it. A field of a child table is not in the rows of its parent table."
            )
            raise ServicenowError(msg)
