"""Validated settings and GET-only WAPI transport for the Infoblox source."""

from __future__ import annotations

import math
import os
import random
import re
import ssl
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests
import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from requests.adapters import HTTPAdapter

logger = structlog.get_logger(__name__)
RESOURCES = {
    "networkview": {"name"},
    "network": {"network_view", "network"},
    "networkcontainer": {"network_view", "network"},
    "range": {"network_view", "network", "start_addr"},
    "fixedaddress": {"network_view", "ipv4addr"},
    "extensibleattributedef": {"name"},
}
RETRY_STATUSES = frozenset({429, 502, 503, 504})


class InfobloxError(ValueError):
    """An extraction failed; the message never includes a URL or credentials."""


class InfobloxResource(BaseModel):
    """Options for exactly one canonical mapping-entry key."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True)
    params: dict[str, str] = Field(default_factory=dict)
    extra_fields: list[str] = Field(default_factory=list)
    allow_empty: bool = False

    @field_validator("extra_fields")
    @classmethod
    def valid_fields(cls, fields: list[str]) -> list[str]:
        """Allow raw property names only, never WAPI controls or wildcards."""
        if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) for name in fields):
            msg = "extra_fields must contain raw field names without wildcards or controls"
            raise ValueError(msg)
        return fields


class InfobloxSettings(BaseModel):
    """Connection and per-entry settings; secrets live in environment variables."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True)
    url_env: str = "INFOBLOX_URL"
    username_env: str = "INFOBLOX_USERNAME"
    password_env: str = "INFOBLOX_PASSWORD"
    wapi_version: str = "2.13.9"
    verify_ssl: bool = True
    ca_file: str | None = None
    page_size: int = Field(default=1000, ge=1, le=1000)
    timeout: float = Field(default=30, gt=0, allow_inf_nan=False)
    resources: dict[str, InfobloxResource] = Field(default_factory=dict)

    @field_validator("url_env", "username_env", "password_env")
    @classmethod
    def environment_name(cls, value: str) -> str:
        """Validate environment variable names without reading their contents."""
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
            msg = "invalid environment variable name"
            raise ValueError(msg)
        return value

    @field_validator("wapi_version")
    @classmethod
    def version(cls, value: str) -> str:
        """Keep the version confined to one numeric URL component."""
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}", value):
            msg = "WAPI version must be numeric and dotted"
            raise ValueError(msg)
        return value

    @field_validator("timeout", mode="before")
    @classmethod
    def numeric_timeout(cls, value: object) -> object:
        """Boolean values are not numeric timeouts."""
        if isinstance(value, bool):
            msg = "timeout must be a positive number"
            raise ValueError(msg)  # noqa: TRY004 - Pydantic validators report ValueError without leaking the value.
        return value


def settings_from(value: dict[str, Any]) -> InfobloxSettings:
    """Hide raw option values in errors while retaining the invalid key locations."""
    try:
        return InfobloxSettings.model_validate(value)
    except ValidationError as exc:
        locations = [".".join(map(str, item["loc"])) for item in exc.errors()]
        msg = f"Infoblox: invalid settings at {', '.join(locations)}"
        raise InfobloxError(msg) from None


def _environment(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        msg = f"Infoblox: environment variable {name} is missing or empty"
        raise InfobloxError(msg)
    return value


def _credential(name: str) -> str:
    value = _environment(name)
    try:
        value.encode("latin-1")
    except UnicodeEncodeError:
        msg = f"Infoblox: environment variable {name} must be Latin-1 encodable for Basic authentication"
        raise InfobloxError(msg) from None
    return value


def _retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return max(0, (when - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return None
    return max(0, seconds) if math.isfinite(seconds) else None


class _TLSAdapter(HTTPAdapter):
    """Keep the chosen SSLContext without Requests adding its certifi bundle."""

    def __init__(self, context: ssl.SSLContext) -> None:
        self._context = context
        super().__init__()

    def init_poolmanager(self, connections: int, maxsize: int, block: bool = False, **pool_kwargs: Any) -> None:
        pool_kwargs["ssl_context"] = self._context
        super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)

    def build_connection_pool_key_attributes(
        self, request: requests.PreparedRequest, verify: bool | str, cert: Any = None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        host, pool = super().build_connection_pool_key_attributes(request, verify, cert)
        pool["ssl_context"] = self._context
        pool.pop("ca_certs", None)
        pool.pop("ca_cert_dir", None)
        return host, pool

    def cert_verify(self, conn: Any, url: str, verify: bool | str, cert: Any) -> None:
        # The context already contains exactly the selected trust roots; do not
        # call the base method, which adds certifi even with a custom context.
        if verify is not True or cert:
            super().cert_verify(conn, url, verify, cert)
            return
        conn.cert_reqs = "CERT_REQUIRED"


class InfobloxClient:
    """Read complete WAPI collections with one Basic attempt and cookie reuse."""

    def __init__(self, options: InfobloxSettings) -> None:
        self.options = options
        origin = _environment(options.url_env)
        try:
            parts = urlsplit(origin)
            valid = (
                parts.scheme == "https"
                and parts.hostname
                and not (parts.username or parts.password or parts.query or parts.fragment)
                and parts.path in {"", "/"}
            )
            _ = parts.port
        except ValueError:
            valid = False
        if not valid:
            msg = "Infoblox: URL environment variable must contain an HTTPS origin"
            raise InfobloxError(msg)
        self._base = origin.rstrip("/") + f"/wapi/v{options.wapi_version}"
        self._credentials = (_credential(options.username_env), _credential(options.password_env))
        self.verify = options.verify_ssl
        context = None
        if options.ca_file:
            if not options.verify_ssl:
                msg = "Infoblox: ca_file requires verify_ssl true"
                raise InfobloxError(msg)
            try:
                Path(options.ca_file).read_bytes()
                context = ssl.create_default_context(cafile=options.ca_file)
            except (OSError, ssl.SSLError):
                msg = "Infoblox: ca_file is not a readable CA bundle"
                raise InfobloxError(msg) from None
        elif options.verify_ssl:
            context = ssl.create_default_context()
        self.session = requests.Session()
        if context is not None:
            self.session.mount("https://", _TLSAdapter(context))
        self.session.trust_env = False  # no netrc credential fallback or implicit proxy authentication
        self._attempted = False
        self._authenticated = False

    def _error(self, result: requests.Response, context: str) -> InfobloxError:
        # Never quote arbitrary server text: invalid paging tickets echo credentials/tokens.
        field = ""
        if result.status_code == 400:
            try:
                body = result.json()
            except ValueError:
                body = {}
            text = body.get("text", "") if isinstance(body, dict) else ""
            match = re.fullmatch(r"Unknown argument/field: '([A-Za-z_][A-Za-z0-9_]*)'", str(text))
            if match:
                field = f"; unknown field {match[1][:120]}"
        return InfobloxError(f"Infoblox: {context}: HTTP {result.status_code}{field}")

    def _get(self, resource: str, params: dict[str, str], entry: str) -> requests.Response:
        context = f"{entry} ({resource})"
        initial = not self._attempted
        if not initial and not self._authenticated:
            msg = f"Infoblox: {context}: initial authentication failed; start a new run"
            raise InfobloxError(msg)
        self._attempted = True
        for attempt in range(6):
            try:
                result = self.session.get(
                    self._base + "/" + resource,
                    params=params,
                    auth=self._credentials if initial else None,
                    timeout=self.options.timeout,
                    verify=self.verify,
                    allow_redirects=False,
                    headers={"Accept": "application/json"},
                )
            except (requests.exceptions.SSLError, requests.exceptions.ContentDecodingError) as exc:
                reason = "TLS" if isinstance(exc, requests.exceptions.SSLError) else "content decoding"
                msg = f"Infoblox: {context}: {reason} failure during {'initial ' if initial else ''}read"
                raise InfobloxError(msg) from None
            except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
                if initial or attempt == 5:
                    msg = f"Infoblox: {context}: {'initial ' if initial else ''}connection/timeout failure"
                    raise InfobloxError(msg) from None
                wait = random.uniform(0, min(60, 2 ** (attempt + 1)))
            else:
                if result.status_code == 200:
                    if not self.session.cookies.get("ibapauth"):
                        msg = f"Infoblox: {context}: missing authentication session cookie"
                        raise InfobloxError(msg)
                    self._authenticated = True
                    return result
                if initial or result.status_code not in RETRY_STATUSES or attempt == 5:
                    raise self._error(result, context) from None
                wait = _retry_after(result.headers.get("Retry-After"))
                if wait is not None and wait > 300:
                    reset = result.headers.get("X-RateLimit-Reset", "")
                    # Reset values are untrusted too; never quote arbitrary header text.
                    reset = reset if re.fullmatch(r"[0-9T:Z.+-]+", reset) else ""
                    msg = f"Infoblox: {context}: Retry-After exceeds 300 seconds"
                    if reset:
                        msg += f"; reset {reset[:80]}"
                    raise InfobloxError(msg)
                if wait is None:
                    wait = random.uniform(0, min(60, 2 ** (attempt + 1)))
            logger.warning("Infoblox retry", entry=entry, resource=resource, retry=attempt + 1, seconds=wait)
            time.sleep(wait)
        msg = f"Infoblox: {context}: retry budget exhausted"
        raise InfobloxError(msg)

    def read(self, resource: str, fields: set[str], filters: dict[str, str], entry: str) -> list[dict[str, Any]]:
        """Fetch one complete selection, never publishing an incomplete extraction."""
        if resource not in RESOURCES:
            msg = f"Infoblox: {entry}: unsupported resource"
            raise InfobloxError(msg)
        fields -= {"_ref"}
        params = {
            "_paging": "1",
            "_return_as_object": "1",
            "_max_results": str(self.options.page_size),
            "_return_fields": ",".join(sorted(fields)),
            **filters,
        }
        records: list[dict[str, Any]] = []
        seen: set[str] = set()
        seen_refs: set[str] = set()
        page = 0
        started = time.monotonic()
        while True:
            result = self._get(resource, params, entry)
            try:
                body = result.json()
            except ValueError:
                msg = f"Infoblox: {entry}: response is not JSON"
                raise InfobloxError(msg) from None
            if not isinstance(body, dict) or not isinstance(body.get("result"), list):
                msg = f"Infoblox: {entry}: missing result list"
                raise InfobloxError(msg)
            rows = body["result"]
            if any(
                not isinstance(row, dict) or not isinstance(row.get("_ref"), str) or not row["_ref"] for row in rows
            ):
                msg = f"Infoblox: {entry}: invalid row identity"
                raise InfobloxError(msg)
            for row in rows:
                if row["_ref"] in seen_refs:
                    msg = f"Infoblox: {entry} ({resource}): repeated row identity"
                    raise InfobloxError(msg)
                seen_refs.add(row["_ref"])
            records.extend(rows)
            page += 1
            logger.info("Infoblox page", entry=entry, resource=resource, page=page, rows=len(rows))
            if "next_page_id" not in body:
                logger.info(
                    "Infoblox extraction",
                    entry=entry,
                    resource=resource,
                    rows=len(records),
                    seconds=time.monotonic() - started,
                )
                return records
            ticket = body["next_page_id"]
            if not rows or not isinstance(ticket, str) or not ticket or ticket in seen:
                msg = f"Infoblox: {entry}: invalid or repeated paging token"
                raise InfobloxError(msg)
            seen.add(ticket)
            params = {"_page_id": ticket}
