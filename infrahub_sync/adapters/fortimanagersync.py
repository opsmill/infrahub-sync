"""Read FortiManager inventory, firewall objects and policies through its JSON-RPC API."""

# One module holds the client, the adapter and the model, as for the other adapters.
# pylint: disable=too-many-lines

from __future__ import annotations

import ipaddress
import json
import math
import os
import random
import re
import ssl
import time
import warnings
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote, urlsplit

import requests
import structlog
from diffsync import Adapter, DiffSyncModel
from jinja2 import Environment
from jinja2.meta import find_undeclared_variables
from requests.auth import AuthBase
from urllib3.exceptions import InsecureRequestWarning

from infrahub_sync import FILTERS_OPERATIONS, DiffSyncMixin, DiffSyncModelMixin, SchemaMappingFilter
from infrahub_sync.adapters.utils import get_value

if TYPE_CHECKING:
    import builtins
    from collections.abc import Callable, Iterator
    from typing import TypeAlias

    from typing_extensions import Self

    # Resolve a policy interface name on (device, VDOM) pairs: the normalized interface, or None and the reason.
    _Resolver: TypeAlias = Callable[[str, list[list[str]]], tuple[str | None, str | None]]

    from infrahub_sync import SchemaMappingModel, SyncAdapter, SyncConfig

log = structlog.get_logger(__name__)
RETRY_STATUSES = frozenset({429, 502, 503, 504})
MAX_RETRIES = 5
MAX_RETRY_AFTER = 300
CREDENTIAL_FIELDS = frozenset(
    {"adm_pass", "adm_usr", "psk", "private_key", "password", "eap-password", "pptp-password"}
)
# In dependency order: each resource comes after those it needs.
FIREWALL_RESOURCES = ("address", "vip", "address_group", "service", "service_group", "policy", "internet_service")
RESOURCES = frozenset(
    {"status", "adom", "device", "vdom", "interface", "zone", "normalized_interface", "package", *FIREWALL_RESOURCES}
)
# Resources each firewall resource needs first; a policy names objects of every kind.
FIREWALL_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "address": (),
    "vip": (),
    "service": (),
    "address_group": ("address", "vip"),
    "service_group": ("service",),
    "policy": ("address", "address_group", "vip", "service", "service_group"),
    "internet_service": ("policy",),
}
# ADOM object tables, by the short name the adapter uses for each.
OBJECT_TABLES = {
    "address": "obj/firewall/address",
    "addrgrp": "obj/firewall/addrgrp",
    "address6": "obj/firewall/address6",
    "addrgrp6": "obj/firewall/addrgrp6",
    "vip": "obj/firewall/vip",
    "vipgrp": "obj/firewall/vipgrp",
    "service": "obj/firewall/service/custom",
    "servicegrp": "obj/firewall/service/group",
}
# Tables whose names a policy or a group can name: one namespace for addresses, one for services.
ADDRESS_TABLES = ("address", "addrgrp", "vip", "vipgrp", "address6", "addrgrp6")
SERVICE_TABLES = ("service", "servicegrp")
# FortiManager returns enum values as integers unless the request sets verbose; with it, it returns their names.
OBJECT_PARAMS: dict[str, Any] = {"verbose": 1}
# Without the option "scope member", a policy row has no `_scope` (Install On).
POLICY_PARAMS: dict[str, Any] = {"verbose": 1, "option": ["scope member"]}
LOG_TRAFFIC = frozenset({"all", "utm", "disable"})
PROFILE_FIELDS = {
    "av_profile": "av-profile",
    "ips_sensor": "ips-sensor",
    "webfilter_profile": "webfilter-profile",
    "application_list": "application-list",
    "ssl_ssh_profile": "ssl-ssh-profile",
    "profile_group": "profile-group",
}
NAME_SEGMENT = r"(?:[A-Za-z0-9_.~-]|%[0-9A-Fa-f]{2})+"
OBJECT_PATH = r"obj/firewall/(?:address|addrgrp|address6|addrgrp6|vip|vipgrp|service/custom|service/group)"
MAX_TLS_REASON = 200
CA_BUNDLE_HINT = "; set verify_ssl or FORTIMANAGER_CA_BUNDLE to a CA bundle that holds the CA that issued the FortiManager certificate"


def _fmg_keys(names: list[str] | None, *parts: str) -> list[str]:
    return ["__".join((*parts, name)) for name in names or []]


def _names(value: Any) -> list[str]:
    """Read a FortiManager reference list (a name, a list of names or of `{name: ...}`) as names."""
    if value is None or (isinstance(value, str) and not value):
        return []
    items = value if isinstance(value, list) else [value]
    names = []
    for item in items:
        name = item.get("name") if isinstance(item, dict) else item
        if not isinstance(name, (str, int)) or isinstance(name, bool):
            msg = "FortiManager: malformed name list in a firewall object or policy"
            raise FortimanagerError(msg)
        if str(name):
            names.append(str(name))
    return names


def _first(value: Any) -> str | None:
    names = _names(value)
    return names[0] if names else None


def _flag(value: Any, *, default: bool) -> bool | None:
    """Read an enable/disable value: its name, or 0 and 1; None for any other value."""
    if value is None:
        return default
    if isinstance(value, str):
        return {"enable": True, "disable": False}.get(value.lower())
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    return None


def _enum(value: Any) -> str | None:
    """Return an enum name in lower case; an integer is not tied to a name and gives None."""
    return value.lower() if isinstance(value, str) and value else None


def _ipv4_network(value: Any) -> ipaddress.IPv4Network | None:
    """Read an address `subnet`: `[address, mask]`, `"address mask"` or `"address/length"`."""
    if isinstance(value, list) and len(value) == 2 and all(isinstance(item, str) for item in value):
        text = "/".join(value)
    elif isinstance(value, str):
        text = "/".join(value.split())
    else:
        return None
    try:
        return ipaddress.IPv4Network(text, strict=False)
    except ValueError:
        return None


def _ipv4_host(value: Any) -> str | None:
    """Give an IPv4 address in the form Infrahub returns for an IP host: `<address>/32`."""
    try:
        return f"{ipaddress.IPv4Address(value)}/32" if isinstance(value, str) else None
    except ValueError:
        return None


def _ports(value: Any) -> str | None:
    """Join a port range list (`["80", "1000-2000:1024-65535"]`) with spaces."""
    text = " ".join(_names(value))
    return text or None


class _Tally:
    """Counts of kept and not kept firewall items of one ADOM, for its two log lines."""

    def __init__(self, adom: str) -> None:
        self.adom = adom
        self.kept: dict[str, int] = {}
        self.skipped: dict[str, dict[str, int]] = {}
        self.per_device = 0

    def keep(self, resource: str, count: int) -> None:
        self.kept[resource] = self.kept.get(resource, 0) + count

    def skip(self, resource: str, name: str, reason: str) -> None:
        reasons = self.skipped.setdefault(resource, {})
        reasons[reason] = reasons.get(reason, 0) + 1
        log.debug("FortiManager firewall item not kept", adom=self.adom, resource=resource, name=name, reason=reason)

    def report(self) -> None:
        log.info(
            "FortiManager firewall objects and policies kept",
            adom=self.adom,
            objects_with_per_device_values=self.per_device,
            **self.kept,
        )
        if self.skipped:
            log.warning(
                "FortiManager firewall objects and policies not kept",
                adom=self.adom,
                **{resource: dict(sorted(reasons.items())) for resource, reasons in self.skipped.items()},
            )


class FortimanagerError(RuntimeError):
    """A sanitized FortiManager protocol or transport failure."""


class _NoPermissionError(FortimanagerError):
    """JSON-RPC code -11: a missing permission, an unknown URL, or a session sent on another network path."""


class _ExplicitAuth(AuthBase):
    """Set the API key header, and stop Requests from adding Basic credentials from .netrc."""

    def __init__(self, token: str | None) -> None:
        self.token = token

    def __call__(self, r: requests.PreparedRequest) -> requests.PreparedRequest:
        if self.token and r.headers is not None:
            r.headers["Authorization"] = f"Bearer {self.token}"
        return r


def _without_credentials(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _without_credentials(item) for key, item in value.items() if key not in CREDENTIAL_FIELDS}
    if isinstance(value, list):
        return [_without_credentials(item) for item in value]
    return value


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            seconds = (when - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    return max(0.0, seconds) if math.isfinite(seconds) else None


def _tls_reason(error: BaseException) -> tuple[str, bool]:
    """Find the OpenSSL reason in a Requests TLS error chain, and whether certificate verification failed."""
    # Requests wraps urllib3's MaxRetryError, which wraps urllib3's SSLError, which wraps the ssl module's error.
    pending: list[BaseException] = [error]
    seen: set[int] = set()
    reason = str(error)
    while pending:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, ssl.SSLCertVerificationError):
            return f"certificate verify failed: {current.verify_message or current.reason or current}", True
        if isinstance(current, ssl.SSLError):
            return re.sub(r"\s*\(_ssl\.c:\d+\)$", "", str(current)), False
        reason = str(current) or reason
        linked = (current.__cause__, current.__context__, getattr(current, "reason", None), *current.args)
        pending.extend(item for item in linked if isinstance(item, BaseException))
    return reason, False


class FortimanagerClient:
    """Allowlisted JSON-RPC reads with bounded retries and session authentication."""

    def __init__(self, settings: dict[str, Any]) -> None:
        base = os.environ.get("FORTIMANAGER_URL") or settings.get("url", "")
        if not isinstance(base, str):
            msg = "FortiManager: url must be an HTTP(S) origin"
            raise TypeError(msg)
        origin = urlsplit(base.rstrip("/"))
        if (
            origin.scheme not in {"http", "https"}
            or not origin.hostname
            or any((origin.username, origin.password, origin.path, origin.query, origin.fragment))
        ):
            msg = "FortiManager: url must be an HTTP(S) origin without credentials or a path"
            raise ValueError(msg)
        self.url = base.rstrip("/") + "/jsonrpc"
        self.token = os.environ.get("FORTIMANAGER_TOKEN") or settings.get("token")
        self.username = os.environ.get("FORTIMANAGER_USERNAME") or settings.get("username")
        self.password = os.environ.get("FORTIMANAGER_PASSWORD") or settings.get("password")
        if not self.token and not (self.username and self.password):
            msg = "FortiManager: token or username and password are required"
            raise ValueError(msg)
        self.timeout = float(settings.get("timeout", 120))
        self.page_size = settings.get("page_size", 50)
        self.verify_ssl = os.environ.get("FORTIMANAGER_CA_BUNDLE") or settings.get("verify_ssl", True)
        self.max_relogins = settings.get("max_relogins", 5)
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            msg = "FortiManager: timeout must be a positive finite number"
            raise ValueError(msg)
        if isinstance(self.page_size, bool) or not isinstance(self.page_size, int) or self.page_size <= 0:
            msg = "FortiManager: page_size must be a positive integer"
            raise ValueError(msg)
        if not isinstance(self.verify_ssl, bool) and not (
            isinstance(self.verify_ssl, str) and self.verify_ssl and Path(self.verify_ssl).is_file()
        ):
            msg = "FortiManager: verify_ssl must be true, false or the path of an existing CA bundle file"
            raise ValueError(msg)
        if isinstance(self.max_relogins, bool) or not isinstance(self.max_relogins, int) or self.max_relogins < 0:
            msg = "FortiManager: max_relogins must be a non-negative integer"
            raise ValueError(msg)
        self.session: str | None = None
        # Sessions replaced by a new login stay open on FortiManager until their idle timeout.
        self.dropped_sessions: set[str] = set()
        self.relogins = 0
        self._insecure_warned = False
        self.http = requests.Session()
        self.auth = _ExplicitAuth(self.token)
        self._request_id = 0

    def _redact(self, value: str) -> str:
        secrets: set[str] = {
            str(item) for item in (self.token, self.password, self.session, *self.dropped_sessions) if item
        }
        ordered = list(secrets)
        ordered.sort(key=len, reverse=True)
        for secret in ordered:
            value = value.replace(secret, "<redacted>")
        return value

    @staticmethod
    def _allowed(method: str, endpoint: str) -> bool:
        if method == "exec":
            return endpoint in {"sys/login/user", "sys/logout"}
        return method == "get" and (
            endpoint in {"sys/status", "dvmdb/adom"}
            or re.fullmatch(rf"dvmdb/adom/{NAME_SEGMENT}/device", endpoint) is not None
            or re.fullmatch(rf"pm/config/device/{NAME_SEGMENT}/global/system/interface", endpoint) is not None
            or re.fullmatch(rf"pm/config/device/{NAME_SEGMENT}/vdom/{NAME_SEGMENT}/system/zone", endpoint) is not None
            or re.fullmatch(rf"pm/config/adom/{NAME_SEGMENT}/obj/dynamic/interface", endpoint) is not None
            or re.fullmatch(rf"pm/pkg/adom/{NAME_SEGMENT}", endpoint) is not None
            or re.fullmatch(rf"pm/config/adom/{NAME_SEGMENT}/_package/status", endpoint) is not None
            or re.fullmatch(rf"pm/config/adom/{NAME_SEGMENT}/{OBJECT_PATH}", endpoint) is not None
            or re.fullmatch(
                rf"pm/config/adom/{NAME_SEGMENT}/pkg/{NAME_SEGMENT}(?:/{NAME_SEGMENT})*/firewall/policy", endpoint
            )
            is not None
            or re.fullmatch(rf"pm/config/adom/{NAME_SEGMENT}/pblock/{NAME_SEGMENT}/firewall/policy", endpoint)
            is not None
        )

    def _send(self, payload: dict[str, Any], endpoint: str) -> requests.Response:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        # Authentication exec calls are sent once; only inventory reads are retried.
        budget = MAX_RETRIES if payload["method"] == "get" else 0
        if self.verify_ssl is False and not self._insecure_warned:
            self._insecure_warned = True
            log.warning(
                "FortiManager certificate verification is off",
                hint="set verify_ssl or FORTIMANAGER_CA_BUNDLE to the path of a CA bundle file to turn it on",
            )
        for attempt in range(budget + 1):
            response = None
            try:
                with warnings.catch_warnings():
                    # urllib3 warns on every unverified request; the single warning above replaces it,
                    # for this client's requests only.
                    if self.verify_ssl is False:
                        warnings.simplefilter("ignore", InsecureRequestWarning)
                    response = self.http.post(
                        self.url,
                        json=payload,
                        headers=headers,
                        auth=self.auth,
                        timeout=self.timeout,
                        verify=self.verify_ssl,
                        allow_redirects=False,
                    )
            except requests.exceptions.SSLError as error:
                raise self._tls_error(endpoint, error) from None
            except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
                if attempt == budget:
                    msg = f"FortiManager: {endpoint}: connection or timeout retries exhausted"
                    raise FortimanagerError(msg) from None
            except requests.RequestException:
                msg = f"FortiManager: {endpoint}: HTTP request failed"
                raise FortimanagerError(msg) from None
            else:
                if response.status_code not in RETRY_STATUSES or attempt == budget:
                    return response
            delay = _retry_after(response.headers.get("Retry-After")) if response is not None else None
            if delay is not None and delay > MAX_RETRY_AFTER:
                reset = response.headers.get("X-RateLimit-Reset") if response is not None else None
                suffix = f"; reset {self._redact(reset)}" if reset else ""
                msg = f"FortiManager: {endpoint}: Retry-After {delay:g}s exceeds 300s{suffix}"
                raise FortimanagerError(msg)
            wait = delay if delay is not None else random.uniform(1, max(1, min(60, 2 * 2**attempt)))
            log.warning("FortiManager read retry", endpoint=endpoint, attempt=attempt + 1, delay=wait)
            time.sleep(wait)
        msg = "FortiManager: retries exhausted"
        raise FortimanagerError(msg)

    def _tls_error(self, endpoint: str, error: requests.exceptions.SSLError) -> FortimanagerError:
        """Name the OpenSSL reason on one redacted, bounded line, with a CA bundle hint when verification fails."""
        reason, verification = _tls_reason(error)
        reason = " ".join(self._redact(reason).split())
        if len(reason) > MAX_TLS_REASON:
            reason = reason[: MAX_TLS_REASON - 3] + "..."
        if verification:
            hint = CA_BUNDLE_HINT if self.verify_ssl is not False else ""
            return FortimanagerError(f"FortiManager: {endpoint}: TLS verification failed: {reason}{hint}")
        return FortimanagerError(f"FortiManager: {endpoint}: TLS or protocol failure: {reason}")

    def request(self, method: str, endpoint: str, **params: Any) -> dict[str, Any]:
        """Send one allowlisted operation; repeat a read once after a new login when its session is refused."""
        if not self._allowed(method, endpoint) or {"url", "session"} & params.keys():
            msg = "FortiManager: only inventory get, login and logout operations are allowed"
            raise ValueError(msg)
        try:
            return self._call(method, endpoint, params)
        except _NoPermissionError:
            # A session works only on the network path it logged in on; a client with several paths
            # gets -11 once a new connection takes another path. Login and logout are never repeated.
            if method != "get" or self.token or not self.session or self.relogins >= self.max_relogins:
                raise
        self._relogin(endpoint)
        return self._call(method, endpoint, params)

    def _relogin(self, endpoint: str) -> None:
        """Drop the refused session without a logout, which fails on another path too, and log in again."""
        self.relogins += 1
        log.warning(
            "FortiManager session refused; logging in again",
            endpoint=endpoint,
            relogin=self.relogins,
            max_relogins=self.max_relogins,
        )
        if self.session:
            self.dropped_sessions.add(self.session)
        self.session = None
        self.login()

    def _call(self, method: str, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        """Send one JSON-RPC request with the current session and validate its result."""
        self._request_id += 1
        payload: dict[str, Any] = {
            "id": self._request_id,
            "method": method,
            "params": [{"url": endpoint, **params}],
        }
        if not self.token and self.session:
            payload["session"] = self.session
        response = self._send(payload, endpoint)
        try:
            body = response.json()
        except ValueError:
            text = self._redact(response.text)[:200]
            msg = f"FortiManager: {endpoint}: HTTP {response.status_code}: JSON-RPC answer was not JSON: {text}"
            raise FortimanagerError(msg) from None
        if not isinstance(response.status_code, int) or not 200 <= response.status_code < 300:
            msg = f"FortiManager: {endpoint}: HTTP {response.status_code}"
            raise FortimanagerError(msg)
        try:
            result = body["result"][0]
            code = result["status"]["code"]
            message = result["status"].get("message", "")
        except (KeyError, IndexError, TypeError):
            msg = f"FortiManager: {endpoint}: malformed JSON-RPC result"
            raise FortimanagerError(msg) from None
        if not isinstance(code, int):
            msg = f"FortiManager: {endpoint}: malformed JSON-RPC status code"
            raise FortimanagerError(msg)
        if code != 0:
            note = "; -11 can mean an unknown URL or a missing permission" if code == -11 else ""
            msg = f"FortiManager: {endpoint}: code {code}: {self._redact(str(message))}{note}"
            raise (_NoPermissionError if code == -11 else FortimanagerError)(msg)
        if endpoint == "sys/login/user":
            session = body.get("session")
            if not isinstance(session, str) or not session:
                msg = "FortiManager: login answer has no session token"
                raise FortimanagerError(msg)
            self.session = session
        return result

    def login(self) -> None:
        """Start a session unless API key authentication is configured."""
        if not self.token and not self.session:
            self.request("exec", "sys/login/user", data={"user": self.username, "passwd": self.password})

    def logout(self) -> None:
        """End a session and clear its token even when logout fails."""
        if self.session and not self.token:
            try:
                self.request("exec", "sys/logout")
            finally:
                self.session = None

    @contextmanager
    def authenticated(self) -> Iterator[None]:
        """Share an active session across nested loads and close only the session opened here."""
        owner = self.session is None
        if owner:
            self.login()
        try:
            yield
        finally:
            if owner:
                # A failed logout must not replace the read error, nor fail a run whose reads all succeeded.
                try:
                    self.logout()
                except FortimanagerError as error:
                    log.warning("FortiManager logout failed", error=str(error))

    def rows(
        self, endpoint: str, *, fields: list[str] | None = None, options: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Read status or all offset pages, rejecting missing or malformed data; `options` go in every request."""
        records: list[dict[str, Any]] = []
        offset = 0
        single = endpoint == "sys/status" or endpoint.endswith("/_package/status")
        seen: set[str] = set()
        while True:
            params: dict[str, Any] = dict(options or {})
            if not single:
                params["range"] = [offset, self.page_size]
            if fields is not None:
                params["fields"] = fields
            result = self.request("get", endpoint, **params)
            data = result.get("data")
            if endpoint == "sys/status" and isinstance(data, dict):
                data = [data] if data else []
            if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
                msg = f"FortiManager: {endpoint}: missing or malformed data"
                raise FortimanagerError(msg)
            if not single:
                keys = {json.dumps(row, sort_keys=True, default=str) for row in data}
                if len(data) >= self.page_size and keys <= seen:
                    msg = f"FortiManager: {endpoint}: page at offset {offset} holds only rows already read; offset ignored"
                    raise FortimanagerError(msg)
                seen |= keys
            records.extend(_without_credentials(data))
            if single or len(data) < self.page_size:
                break
            offset += self.page_size
        if not records and (endpoint in {"sys/status", "dvmdb/adom"} or endpoint.endswith("/system/interface")):
            msg = f"FortiManager: {endpoint}: empty result is not valid"
            raise FortimanagerError(msg)
        return records


class FortimanagersyncAdapter(DiffSyncMixin, Adapter):
    """Load FortiManager inventory, FortiGate interfaces and VDOM security zones."""

    type = "Fortimanagersync"

    def __init__(self, target: str, adapter: SyncAdapter, config: SyncConfig, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.target = target
        self.config = config
        settings = adapter.settings or {}
        self.client = FortimanagerClient(settings)
        self.adoms = settings.get("adoms")
        if self.adoms is not None and (
            not isinstance(self.adoms, list)
            or not self.adoms
            or any(not isinstance(name, str) or not name for name in self.adoms)
        ):
            msg = "FortiManager: adoms must be a nonempty list of nonempty names"
            raise ValueError(msg)
        self.resource_filters = self._parse_resources(settings.get("resources"))
        self._records: dict[str, list[dict[str, Any]]] = {}
        # Raw ADOM object tables and policy blocks, read once per run: (ADOM name, table or block) to rows.
        self._tables: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._blocks: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._policy_lists: dict[str, list[dict[str, Any]]] = {}
        self._firewall: dict[str, list[dict[str, Any]]] = {}
        # Folder and package names of each package, by package local_id, for the policy URL.
        self._package_parts: dict[str, tuple[str, ...]] = {}

    @staticmethod
    def _parse_resources(value: Any) -> dict[str, list[SchemaMappingFilter]]:
        """Validate the per-resource options; `filters` is the only option."""
        if value is None:
            return {}
        msg = (
            "FortiManager: resources must map a resource name "
            f"({', '.join(sorted(RESOURCES))}) to options with a list of filters"
        )
        if not isinstance(value, dict) or not value:
            raise ValueError(msg)
        filters: dict[str, list[SchemaMappingFilter]] = {}
        for resource, options in value.items():
            if resource not in RESOURCES or not isinstance(options, dict) or set(options) - {"filters"}:
                raise ValueError(msg)
            items = options.get("filters") or []
            if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                raise ValueError(msg)
            parsed = [SchemaMappingFilter(**item) for item in items]
            for item in parsed:
                if item.operation not in FILTERS_OPERATIONS:
                    unsupported = f"FortiManager: resources.{resource}: unsupported filter operation {item.operation}"
                    raise ValueError(unsupported)
            filters[resource] = parsed
        return filters

    def load(self) -> None:
        """Load configured models and always log out after session authentication."""
        self._records.clear()
        self._tables.clear()
        self._blocks.clear()
        self._policy_lists.clear()
        self._firewall.clear()
        with self.client.authenticated():
            super().load()

    def _device_fields(self) -> list[str] | None:
        """Request the device fields read by mappings, filters and transforms."""
        return self._resource_fields("device")

    def _resource_fields(self, resource: str) -> list[str] | None:
        """Select API inputs while excluding synthetic outputs and credentials."""
        fields = {
            "device": {"name", "oid", "vdom"},
            "interface": {"name", "vdom"},
            "zone": {"name"},
            "package": {"name", "type", "scope member"},
        }[resource]
        environment = Environment(autoescape=False)  # parsed only, never rendered
        FortimanagersyncModel._add_custom_filters(environment, {})
        del environment.globals["record"]  # Keep whole-row access visible during input discovery.
        for element in self.config.schema_mapping:
            if element.mapping != resource:
                continue
            inputs = {item.field.split(".")[0] for item in element.filters or []}
            for transform in element.transforms or []:
                variables = find_undeclared_variables(environment.parse(transform.expression))
                if "record" in variables:
                    return None
                inputs |= variables
            # Fields a transform writes stay requested: a transform that returns None keeps the record's own value.
            # FortiManager ignores requested fields that do not exist.
            mapped = {field.mapping.split(".")[0] for field in element.fields if field.mapping}
            fields |= inputs | mapped
        fields |= {item.field.split(".")[0] for item in self.resource_filters.get(resource, [])}
        synthetic = {
            "adom",
            "local_id",
            "record",
            "mapped_interfaces",
            "mapped_zones",
            "path",
            "folder_path",
            "install_targets",
            "protected_vdoms",
        }
        if resource in {"interface", "zone"}:
            synthetic.add("device")
        if resource == "zone":
            synthetic.add("vdom")
        return sorted(fields - CREDENTIAL_FIELDS - synthetic)

    def _fetch(self, resource: str) -> list[dict[str, Any]]:
        if resource in self._records:
            return deepcopy(self._records[resource])
        readers = {
            "status": self._status_rows,
            "adom": self._adom_rows,
            "device": self._device_rows,
            "vdom": self._vdom_rows,
            "interface": self._interface_rows,
            "zone": self._zone_rows,
            "normalized_interface": self._normalized_interface_rows,
            "package": self._package_rows,
            **{name: (lambda name=name: self._firewall_rows(name)) for name in FIREWALL_RESOURCES},
        }
        if resource not in readers:
            msg = f"FortiManager: mapping must be one of {', '.join(sorted(RESOURCES))}"
            raise ValueError(msg)
        rows = readers[resource]()
        filters = self.resource_filters.get(resource)
        if filters:
            kept = [row for row in rows if DiffSyncModelMixin.apply_filters(row, filters)]
            if len(kept) < len(rows):
                log.info(
                    "FortiManager records left out by resource filters", resource=resource, count=len(rows) - len(kept)
                )
            rows = kept
        self._records[resource] = deepcopy(rows)
        return rows

    def _status_rows(self) -> list[dict[str, Any]]:
        rows = self.client.rows("sys/status")
        for row in rows:
            row["local_id"] = str(row["Serial Number"])
        return rows

    def _device_rows(self) -> list[dict[str, Any]]:
        rows = []
        for adom in self._fetch("adom"):
            endpoint = f"dvmdb/adom/{quote(adom['name'], safe='')}/device"
            for row in self.client.rows(endpoint, fields=self._device_fields()):
                rows.append({**row, "adom": adom["name"], "local_id": str(row["oid"])})
        return rows

    def _vdom_rows(self) -> list[dict[str, Any]]:
        rows = []
        for device in self._fetch("device"):
            vdoms = device.get("vdom")
            if vdoms is None:
                vdoms = []
            if not isinstance(vdoms, list) or any(not isinstance(vdom, dict) for vdom in vdoms):
                msg = "FortiManager: malformed inline VDOM list"
                raise FortimanagerError(msg)
            rows.extend(
                {
                    **vdom,
                    "device": device["name"],
                    "adom": device["adom"],
                    "local_id": f"{device['oid']}/{vdom['oid']}",
                }
                for vdom in vdoms
            )
        return rows

    def _interface_rows(self) -> list[dict[str, Any]]:
        rows = []
        for device in self._fetch("device"):
            endpoint = f"pm/config/device/{quote(device['name'], safe='')}/global/system/interface"
            rows.extend(
                {
                    **row,
                    "device": device["name"],
                    "adom": device["adom"],
                    "local_id": f"{device['oid']}/{row['name']}",
                }
                for row in self.client.rows(endpoint, fields=self._resource_fields("interface"))
            )
        return rows

    def _zone_rows(self) -> list[dict[str, Any]]:
        rows = []
        for vdom in self._fetch("vdom"):
            endpoint = (
                f"pm/config/device/{quote(vdom['device'], safe='')}/vdom/{quote(vdom['name'], safe='')}/system/zone"
            )
            device_oid = vdom["local_id"].split("/", 1)[0]
            rows.extend(
                {
                    **row,
                    "device": vdom["device"],
                    "vdom": vdom["name"],
                    "adom": vdom["adom"],
                    "local_id": f"{device_oid}/{vdom['name']}/{row['name']}",
                }
                for row in self.client.rows(endpoint, fields=self._resource_fields("zone"))
            )
        return rows

    def _package_nodes(
        self, nodes: list[dict[str, Any]], adom: dict[str, Any], folders: tuple[str, ...] = ()
    ) -> list[dict[str, Any]]:
        """Flatten folder children while preserving each package's original fields."""
        rows = []
        for node in nodes:
            parts = (*folders, node["name"])
            if node.get("type") == "folder":
                rows.extend(self._package_nodes(node.get("subobj") or [], adom, parts))
                continue
            path = "/".join(parts)
            self._package_parts[f"{adom['oid']}/{node['oid']}"] = parts
            rows.append(
                {
                    **node,
                    "adom": adom["name"],
                    "path": path,
                    "folder_path": "/".join(folders) or None,
                    # The package oid, not the path: a package name can contain "/" and collide with a folder path.
                    "local_id": f"{adom['oid']}/{node['oid']}",
                }
            )
        return rows

    def _package_rows(self) -> list[dict[str, Any]]:
        """Resolve install targets and use ADOM package status to disambiguate shared VDOMs."""
        rows: list[dict[str, Any]] = []
        conflicts = resolved = groups = 0
        examples: list[dict[str, Any]] = []
        devices: set[tuple[str, str]] | None = None
        for adom in self._fetch("adom"):
            name = adom["name"]
            encoded = quote(name, safe="")
            packages = self._package_nodes(self.client.rows(f"pm/pkg/adom/{encoded}"), adom)
            status = {
                (row["dev"], row["vdom"]): row["pkg"]
                for row in self.client.rows(f"pm/config/adom/{encoded}/_package/status")
            }
            targets: dict[tuple[str, str], list[dict[str, Any]]] = {}
            for package in packages:
                package["install_targets"] = []
                for member in package.get("scope member") or []:
                    device, vdom = member["name"], member.get("vdom")
                    if not vdom:
                        if devices is None:
                            devices = {(row["adom"], row["name"]) for row in self._fetch("device")}
                        if (name, device) not in devices:
                            groups += 1
                            continue
                        vdom = "root"
                    pair = [device, vdom]
                    if pair not in package["install_targets"]:
                        package["install_targets"].append(pair)
                        targets.setdefault((device, vdom), []).append(package)
                package["protected_vdoms"] = deepcopy(package["install_targets"])
            for pair, candidates in targets.items():
                if len(candidates) < 2:
                    continue
                conflicts += 1
                installed = status.get(pair)
                # The status names a package without its folder, so a name and a path count the same.
                selected = [p for p in candidates if installed in {p["name"], p["path"]}]
                # Only a match on exactly one package resolves the conflict; otherwise every candidate keeps the VDOM.
                kept = selected if len(selected) == 1 else candidates
                dropped = [p for p in candidates if p not in kept]
                resolved += len(selected) == 1
                for package in dropped:
                    package["protected_vdoms"].remove(list(pair))
                if len(examples) < 5:
                    examples.append(
                        {
                            "vdom": f"{name}/{pair[0]}/{pair[1]}",
                            "kept": [p["path"] for p in kept],
                            "dropped": [p["path"] for p in dropped],
                        }
                    )
            rows.extend(packages)
        if conflicts or groups:
            log.warning(
                "FortiManager package target conflicts",
                conflicts=conflicts,
                resolved=resolved,
                device_groups=groups,
                examples=examples,
            )
        return rows

    def _normalized_interface_rows(self) -> list[dict[str, Any]]:
        """Resolve per-device local names against interfaces first, then VDOM zones."""
        interfaces = {
            (row["adom"], row["device"], vdom, row["name"])
            for row in self._fetch("interface")
            for vdom in row.get("vdom") or []
        }
        zones = {(row["adom"], row["device"], row["vdom"], row["name"]) for row in self._fetch("zone")}
        rows = []
        unresolved = 0
        examples: list[str] = []
        for adom in self._fetch("adom"):
            endpoint = f"pm/config/adom/{quote(adom['name'], safe='')}/obj/dynamic/interface"
            for row in self.client.rows(endpoint):
                row.update(adom=adom["name"], local_id=f"{adom['oid']}/{row['name']}")
                row["mapped_interfaces"], row["mapped_zones"] = [], []
                for key in self._mapping_keys(row):
                    lookup = (adom["name"], *key)
                    if lookup in interfaces:
                        row["mapped_interfaces"].append(list(key))
                    elif lookup in zones:
                        row["mapped_zones"].append(list(key))
                    else:
                        unresolved += 1
                        if len(examples) < 5:
                            examples.append("/".join(key))
                rows.append(row)
        if unresolved:
            log.warning("FortiManager unresolved normalized interface mappings", count=unresolved, examples=examples)
        return rows

    @staticmethod
    def _mapping_keys(row: dict[str, Any]) -> list[tuple[str, str, str]]:
        """List each distinct (device, VDOM, local interface) of a normalized interface, in mapping order."""
        keys: dict[tuple[str, str, str], None] = {}
        for mapping in row.get("dynamic_mapping") or []:
            for scope in mapping.get("_scope") or []:
                for name in mapping.get("local-intf") or []:
                    keys.setdefault((scope["name"], scope.get("vdom") or "root", name), None)
        return list(keys)

    def _firewall_rows(self, resource: str) -> list[dict[str, Any]]:
        """Build the firewall resources this run maps, the one asked for included, and return one of them."""
        if resource not in self._firewall:
            wanted = {resource} | {element.mapping for element in self.config.schema_mapping} | set(self._firewall)
            needed: set[str] = set()
            pending = [name for name in wanted if name in FIREWALL_DEPENDENCIES]
            while pending:
                name = pending.pop()
                if name not in needed:
                    needed.add(name)
                    pending.extend(FIREWALL_DEPENDENCIES[name])
            self._build_firewall(needed)
        return deepcopy(self._firewall[resource])

    def _build_firewall(self, resources: set[str]) -> None:
        """Read the object tables and policies of each ADOM once and log one kept and one not-kept line per ADOM."""
        built: dict[str, list[dict[str, Any]]] = {name: [] for name in resources}
        packages = self._fetch("package") if "policy" in resources else []
        for adom in self._fetch("adom"):
            tally = _Tally(adom["name"])
            kept: dict[str, list[dict[str, Any]]] = {}
            for resource in FIREWALL_RESOURCES:
                if resource not in resources:
                    continue
                if resource == "policy":
                    rows = self._adom_policies(adom, [p for p in packages if p["adom"] == adom["name"]], kept, tally)
                elif resource == "internet_service":
                    rows = self._adom_internet_services(adom, kept["policy"])
                else:
                    rows = self._adom_objects(resource, adom, kept, tally)
                filters = self.resource_filters.get(resource)
                if filters:
                    passed = []
                    for row in rows:
                        if DiffSyncModelMixin.apply_filters(row, filters):
                            passed.append(row)
                        else:
                            tally.skip(resource, row["name"], "resource_filter")
                    rows = passed
                kept[resource] = rows
                tally.keep(resource, len(rows))
                built[resource].extend(rows)
            tally.report()
        self._firewall = built

    def _table(self, adom: dict[str, Any], table: str) -> list[dict[str, Any]]:
        """Read one object table of an ADOM, once per run, with enum values as names."""
        key = (adom["name"], table)
        if key not in self._tables:
            endpoint = f"pm/config/adom/{quote(adom['name'], safe='')}/{OBJECT_TABLES[table]}"
            self._tables[key] = self.client.rows(endpoint, options=OBJECT_PARAMS)
        return self._tables[key]

    def _known(self, adom: dict[str, Any], tables: tuple[str, ...]) -> set[str]:
        return {row["name"] for table in tables for row in self._table(adom, table)}

    def _adom_objects(
        self, resource: str, adom: dict[str, Any], kept: dict[str, list[dict[str, Any]]], tally: _Tally
    ) -> list[dict[str, Any]]:
        """Map one object table of an ADOM to the rows kept, counting the others with their reason."""
        table = {
            "address": "address",
            "address_group": "addrgrp",
            "vip": "vip",
            "service": "service",
            "service_group": "servicegrp",
        }[resource]
        source = self._table(adom, table)
        verdicts: dict[str, str | None] = {}
        if resource == "address_group":
            members = {row["name"] for name in ("address", "vip") for row in kept[name]}
            verdicts = self._group_verdicts(source, members, self._known(adom, ADDRESS_TABLES))
        elif resource == "service_group":
            members = {row["name"] for row in kept["service"]}
            verdicts = self._group_verdicts(source, members, self._known(adom, SERVICE_TABLES))
        rows = []
        for raw in source:
            row = {**raw, "adom": adom["name"], "local_id": f"{adom['oid']}/{raw['name']}"}
            if resource == "address":
                reason = self._map_address(row)
            elif resource == "vip":
                reason = self._map_vip(row)
            elif resource == "service":
                reason = self._map_service(row)
            else:
                reason = verdicts[raw["name"]]
                row["members"] = sorted(set(_names(raw.get("member"))))
            if reason:
                tally.skip(resource, raw["name"], reason)
                continue
            if raw.get("dynamic_mapping"):
                # Per-device values exist; the row keeps the ADOM-level values.
                tally.per_device += 1
            rows.append(row)
        return rows

    @staticmethod
    def _map_address(row: dict[str, Any]) -> str | None:
        """Add the address fields; return why the address is not kept, or None."""
        kind = _enum(row.get("type", "ipmask"))
        row.update(address_type=None, prefix=None, address=None, start_address=None, end_address=None)
        if kind is None:
            return "unrecognized_value"
        if kind == "ipmask":
            network = _ipv4_network(row.get("subnet"))
            if network is None:
                return "invalid_value"
            if network.prefixlen == 32:
                row.update(address_type="host", address=f"{network.network_address}/32")
            else:
                row.update(address_type="subnet", prefix=str(network))
        elif kind == "iprange":
            start, end = _ipv4_host(row.get("start-ip")), _ipv4_host(row.get("end-ip"))
            if start is None or end is None:
                return "invalid_value"
            row.update(address_type="range", start_address=start, end_address=end)
        elif kind == "fqdn":
            fqdn = row.get("fqdn")
            if not isinstance(fqdn, str) or not fqdn:
                return "invalid_value"
            row.update(address_type="fqdn", fqdn=fqdn.lower())
        else:
            return "unsupported_type"
        return None

    @staticmethod
    def _map_service(row: dict[str, Any]) -> str | None:
        """Add the service fields; return why the service is not kept, or None."""
        protocol = _enum(row.get("protocol"))
        unset = set(_names(row.get("unset attrs")))
        icmp_type = row.get("icmptype")
        if isinstance(icmp_type, list):
            icmp_type = icmp_type[0] if icmp_type else None
        row.update(service_protocol=None, tcp_ports=None, udp_ports=None, icmp_type=None, predefined=False)
        if protocol is None:
            return "unrecognized_value"
        if protocol == "tcp/udp/sctp":
            if _names(row.get("sctp-portrange")):
                return "sctp_ports"
            row.update(
                service_protocol="tcp_udp_sctp",
                tcp_ports=_ports(row.get("tcp-portrange")),
                udp_ports=_ports(row.get("udp-portrange")),
            )
        elif protocol == "icmp":
            valid = isinstance(icmp_type, int) and not isinstance(icmp_type, bool) and "icmptype" not in unset
            row.update(service_protocol="icmp", icmp_type=icmp_type if valid else None)
        elif protocol == "ip":
            row["service_protocol"] = "ip"
        else:
            return "unsupported_protocol"
        return None

    @staticmethod
    def _map_vip(row: dict[str, Any]) -> str | None:
        """Add the VIP fields; return why the VIP is not kept, or None."""
        mapped = row.get("mappedip")
        first = mapped[0] if isinstance(mapped, list) and mapped else mapped
        if isinstance(first, dict):
            first = first.get("range")
        row["external_ip"] = _first(row.get("extip"))
        row["mapped_ip"] = first if isinstance(first, str) and first else None
        forward = _flag(row.get("portforward"), default=False)
        if forward is None:
            return "unrecognized_value"
        if forward:
            return "port_forwarding"
        if not row["external_ip"] or not row["mapped_ip"]:
            return "missing_ip"
        return None

    @staticmethod
    def _group_verdicts(groups: list[dict[str, Any]], kept: set[str], known: set[str]) -> dict[str, str | None]:
        """Decide each group: kept (None) only when every member is kept, groups in groups resolved, cycles not kept."""
        by_name = {row["name"]: row for row in groups}
        verdicts: dict[str, str | None] = {}
        # Groups on a cycle: a group that can reach itself through its member groups.
        for start in by_name:
            stack, seen = [start], set()
            while stack:
                current = stack.pop()
                for member in _names(by_name[current].get("member")):
                    if member == start:
                        verdicts[start] = "cycle"
                        stack.clear()
                        break
                    if member in by_name and member not in seen:
                        seen.add(member)
                        stack.append(member)

        def verdict(name: str) -> str | None:
            if name not in verdicts:
                row = by_name[name]
                exclude = _flag(row.get("exclude"), default=False)
                if exclude is None:
                    verdicts[name] = "unrecognized_value"
                elif exclude:
                    verdicts[name] = "exclude_members"
                else:
                    reason = None
                    for member in _names(row.get("member")):
                        if member in by_name:
                            if verdict(member) is not None:
                                reason = reason or "member_not_kept"
                        elif member not in kept:
                            reason = reason or ("member_not_kept" if member in known else "member_not_found")
                    verdicts[name] = reason
            return verdicts[name]

        for name in by_name:
            verdict(name)
        return verdicts

    def _block_policies(self, adom: dict[str, Any], block: str) -> list[dict[str, Any]]:
        """Read the policies of one policy block, once per run."""
        key = (adom["name"], block)
        if key not in self._blocks:
            endpoint = f"pm/config/adom/{quote(adom['name'], safe='')}/pblock/{quote(block, safe='')}/firewall/policy"
            self._blocks[key] = self.client.rows(endpoint, options=POLICY_PARAMS)
        return self._blocks[key]

    def _package_policies(
        self, adom: dict[str, Any], package: dict[str, Any]
    ) -> list[tuple[str | None, dict[str, Any]]]:
        """List a package's policies in order, each block placement replaced by the block's policies."""
        parts = self._package_parts[package["local_id"]]
        path = "/".join(quote(part, safe="") for part in parts)
        endpoint = f"pm/config/adom/{quote(adom['name'], safe='')}/pkg/{path}/firewall/policy"
        if endpoint not in self._policy_lists:
            self._policy_lists[endpoint] = self.client.rows(endpoint, options=POLICY_PARAMS)
        policies: list[tuple[str | None, dict[str, Any]]] = []
        for row in deepcopy(self._policy_lists[endpoint]):
            placement = row.get("_policy_block")
            if not placement:
                policies.append((None, row))
                continue
            block = _first(placement)
            if block is None:
                msg = f"FortiManager: {endpoint}: policy block placement without a block name"
                raise FortimanagerError(msg)
            policies.extend((block, policy) for policy in deepcopy(self._block_policies(adom, block)))
        return policies

    def _interface_resolver(self, adom: dict[str, Any]) -> _Resolver:
        """Resolve a policy interface name to one normalized interface of the ADOM, or give the reason it fails."""
        normalized = [row for row in self._fetch("normalized_interface") if row["adom"] == adom["name"]]
        names = {row["name"] for row in normalized}
        mapped: dict[tuple[str, str, str], set[str]] = {}
        covered: dict[tuple[str, str], set[str]] = {}
        defaults: dict[str, set[str]] = {}
        for row in normalized:
            for key in row["mapped_interfaces"] + row["mapped_zones"]:
                mapped.setdefault(tuple(key), set()).add(row["name"])
            for device, vdom, _local in self._mapping_keys(row):
                covered.setdefault((device, vdom), set()).add(row["name"])
            if _flag(row.get("default-mapping"), default=False):
                for local in _names(row.get("defmap-intf")):
                    defaults.setdefault(local, set()).add(row["name"])
        local = {
            (row["device"], vdom, row["name"])
            for row in self._fetch("interface")
            if row["adom"] == adom["name"]
            for vdom in row.get("vdom") or []
        } | {(row["device"], row["vdom"], row["name"]) for row in self._fetch("zone") if row["adom"] == adom["name"]}

        def resolve(name: str, vdoms: list[list[str]]) -> tuple[str | None, str | None]:
            if name in names:
                return name, None
            found: set[str] = set()
            for device, vdom in vdoms:
                candidates = mapped.get((device, vdom, name), set())
                if not candidates and (device, vdom, name) in local:
                    # The default mapping applies on a FortiGate VDOM that has no per-device mapping of its own.
                    candidates = defaults.get(name, set()) - covered.get((device, vdom), set())
                if not candidates:
                    return None, "interface_not_found"
                found |= candidates
            if len(found) != 1:
                return None, "interface_ambiguous" if found else "interface_not_found"
            return found.pop(), None

        return resolve

    def _install_on(self, adom: dict[str, Any], policy: dict[str, Any]) -> list[list[str]] | None:
        """Read `_scope` as `[device, vdom]` pairs; None when it names a device group."""
        pairs: list[list[str]] = []
        devices = None
        for member in policy.get("_scope") or []:
            device, vdom = member["name"], member.get("vdom")
            if not vdom:
                if devices is None:
                    devices = {row["name"] for row in self._fetch("device") if row["adom"] == adom["name"]}
                if device not in devices:
                    return None
                vdom = "root"
            if [device, vdom] not in pairs:
                pairs.append([device, vdom])
        return pairs

    def _adom_policies(
        self,
        adom: dict[str, Any],
        packages: list[dict[str, Any]],
        kept: dict[str, list[dict[str, Any]]],
        tally: _Tally,
    ) -> list[dict[str, Any]]:
        """Map the policies of each package of an ADOM, block policies included, in package order."""
        addresses = {row["name"] for name in ("address", "address_group", "vip") for row in kept[name]}
        services = {row["name"] for name in ("service", "service_group") for row in kept[name]}
        known_addresses = self._known(adom, ADDRESS_TABLES)
        known_services = self._known(adom, SERVICE_TABLES)
        resolve: _Resolver | None = None
        rows = []
        for package in packages:
            if resolve is None:
                resolve = self._interface_resolver(adom)
            used: set[str] = set()
            for position, (block, raw) in enumerate(self._package_policies(adom, package), start=1):
                policy_id = raw.get("policyid")
                name = str(raw.get("name") or policy_id)
                if name in used:
                    name = f"{name} ({policy_id})"
                duplicate = name in used
                used.add(name)
                identity = f"{block}/{policy_id}" if block else str(policy_id)
                row = {
                    **raw,
                    "adom": adom["name"],
                    "package": package["name"],
                    "package_path": package["path"],
                    "block": block,
                    "order": position * 10,
                    "rule_name": name,
                    "local_id": f"{package['local_id']}/{identity}",
                }
                reason = "duplicate_name" if duplicate else None
                reason = reason or self._map_policy(row, adom, package, resolve)
                reason = reason or self._policy_objects(row, addresses, known_addresses, services, known_services)
                if reason:
                    tally.skip("policy", f"{package['path']}/{name}", reason)
                    continue
                rows.append(row)
        return rows

    POLICY_FLAGS = (
        ("status", True),
        ("nat", False),
        ("srcaddr-negate", False),
        ("dstaddr-negate", False),
        ("service-negate", False),
        ("internet-service", False),
        ("internet-service-src", False),
        ("internet-service6", False),
        ("internet-service6-src", False),
    )

    @staticmethod
    def _policy_match_reason(row: dict[str, Any], action: str | None, flags: dict[str, bool | None]) -> str | None:
        """Return the first reason, in this order, that the policy's action or match fields prevent keeping it."""
        checks = (
            (lambda: action is None, "unrecognized_value"),
            (lambda: action not in {"accept", "deny"}, "unsupported_action"),
            (lambda: str(row.get("ip-version-type") or "ipv4").lower() != "ipv4", "not_ipv4"),
            (lambda: str(row.get("policy-behaviour-type") or "standard").lower() != "standard", "not_standard"),
            (lambda: None in flags.values(), "unrecognized_value"),
            (
                lambda: (
                    bool(_names(row.get("srcaddr6")) or _names(row.get("dstaddr6")))
                    or bool(flags["internet-service6"] or flags["internet-service6-src"])
                ),
                "ipv6_addresses",
            ),
            (lambda: any(_names(row.get(field)) for field in ("groups", "users", "fsso-groups")), "users_or_groups"),
            (
                lambda: bool(flags["srcaddr-negate"] or flags["dstaddr-negate"] or flags["service-negate"]),
                "negated_match",
            ),
        )
        return next((reason for failed, reason in checks if failed()), None)

    @staticmethod
    def _policy_internet_services(row: dict[str, Any], flags: dict[str, bool | None]) -> dict[str, list[str]] | None:
        """Read the internet service names of each side; None when a side uses what the adapter does not load."""
        internet: dict[str, list[str]] = {"dst": [], "src": []}
        for side, flag in (("dst", "internet-service"), ("src", "internet-service-src")):
            if not flags[flag]:
                continue
            others = ("group", "custom", "custom-group")
            internet[side] = _names(row.get(f"{flag}-name"))
            if not internet[side] or any(_names(row.get(f"{flag}-{other}")) for other in others):
                return None
        return internet

    @staticmethod
    def _policy_interfaces(
        row: dict[str, Any], vdoms: list[list[str]], resolve: _Resolver
    ) -> tuple[dict[str, list[str]], str | None]:
        """Resolve `srcintf` and `dstintf` to sorted normalized interface names; `any` gives an empty list."""
        interfaces: dict[str, list[str]] = {}
        for field, target in (("srcintf", "source_interfaces"), ("dstintf", "destination_interfaces")):
            names = _names(row.get(field))
            resolved: set[str] = set()
            for name in [] if "any" in names else names:
                normalized, reason = resolve(name, vdoms)
                if normalized is None:
                    return interfaces, reason
                resolved.add(normalized)
            interfaces[target] = sorted(resolved)
        return interfaces, None

    def _map_policy(
        self, row: dict[str, Any], adom: dict[str, Any], package: dict[str, Any], resolve: _Resolver
    ) -> str | None:
        """Add the policy fields; return why the policy is not kept, or None."""
        action = _enum(row.get("action"))
        flags = {field: _flag(row.get(field), default=default) for field, default in self.POLICY_FLAGS}
        reason = self._policy_match_reason(row, action, flags)
        if reason:
            return reason
        internet = self._policy_internet_services(row, flags)
        if internet is None:
            return "unsupported_internet_service"
        install_on = self._install_on(adom, row)
        if install_on is None:
            return "install_on_device_group"
        interfaces, reason = self._policy_interfaces(row, install_on or package["install_targets"], resolve)
        if reason:
            return reason
        log_traffic = _enum(row.get("logtraffic"))
        row.update(
            rule_action="allow" if action == "accept" else "deny",
            enabled=flags["status"],
            nat_enabled=flags["nat"],
            log_traffic=log_traffic if log_traffic in LOG_TRAFFIC else None,
            section=row.get("global-label") or None,
            schedule_name=_first(row.get("schedule")),
            install_on=install_on,
            internet_services=sorted(set(internet["src"] + internet["dst"])),
            sources=sorted(set(_names(row.get("srcaddr")) + internet["src"])),
            destinations=sorted(set(_names(row.get("dstaddr")) + internet["dst"])),
            services=sorted(set(_names(row.get("service")))),
            **interfaces,
            **{name: _first(row.get(field)) for name, field in PROFILE_FIELDS.items()},
        )
        return None

    @staticmethod
    def _policy_objects(
        row: dict[str, Any],
        addresses: set[str],
        known_addresses: set[str],
        services: set[str],
        known_services: set[str],
    ) -> str | None:
        """Return why a policy's addresses or services prevent keeping it, or None."""
        named = [
            (name, addresses, known_addresses) for field in ("srcaddr", "dstaddr") for name in _names(row.get(field))
        ]
        named += [(name, services, known_services) for name in _names(row.get("service"))]
        reason = None
        for name, kept, known in named:
            if name not in kept:
                if name not in known:
                    return "object_not_found"
                reason = "object_not_kept"
        return reason

    @staticmethod
    def _adom_internet_services(adom: dict[str, Any], policies: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Give one internet service per distinct name the kept policies of the ADOM use."""
        names = sorted({name for row in policies for name in row["internet_services"]})
        return [
            {"name": name, "adom": adom["name"], "fortinet_id": None, "local_id": f"{adom['oid']}/{name}"}
            for name in names
        ]

    def _adom_rows(self) -> list[dict[str, Any]]:
        rows = self.client.rows("dvmdb/adom")
        if self.adoms is not None:
            missing = set(self.adoms) - {row["name"] for row in rows}
            if missing:
                msg = f"FortiManager: configured ADOMs not found: {', '.join(sorted(missing))}"
                raise FortimanagerError(msg)
            rows = [row for row in rows if row["name"] in self.adoms]
        for row in rows:
            row["local_id"] = str(row["oid"])
        return rows

    def model_loader(self, model_name: str, model: builtins.type[FortimanagersyncModel]) -> None:
        """Map captured API values after applying source filters and transforms."""
        # Core also calls model_loader directly for CursorTier.NONE during incremental runs.
        with self.client.authenticated():
            self._load_model(model_name, model)

    def _load_model(self, model_name: str, model: builtins.type[FortimanagersyncModel]) -> None:
        element = next((item for item in self.config.schema_mapping if item.name == model_name), None)
        if element is None or not element.mapping:
            msg = "FortiManager: model requires a resource mapping"
            raise ValueError(msg)
        records = self._fetch(element.mapping)
        if self.target == "source":
            records = model.filter_records(records=records, schema_mapping=element)
            records = model.transform_records(records=records, schema_mapping=element)
        for record in records:
            self.add(model(**self._mapped(record, element)))

    def _mapped(self, record: dict[str, Any], element: SchemaMappingModel) -> dict[str, Any]:
        data: dict[str, Any] = {"local_id": record["local_id"]}
        for field in element.fields:
            if field.static is not None:
                data[field.name] = field.static
            elif field.mapping:
                value = get_value(record, field.mapping)
                if field.reference and isinstance(value, dict):
                    identity = str(value["oid"])
                    nodes = [
                        node
                        for node in self.store.get_all(model=field.reference)
                        if getattr(node, "local_id", None) == identity
                    ]
                    if len(nodes) != 1:
                        msg = "FortiManager: mapped reference must resolve to one loaded model"
                        raise ValueError(msg)
                    value = nodes[0].get_unique_id()
                if value is not None:
                    data[field.name] = value
        return data


class FortimanagersyncModel(DiffSyncModelMixin, DiffSyncModel):
    """Read-only source model; mutations are never implemented."""

    @classmethod
    def _add_custom_filters(cls, native_env: Environment, item: dict[str, Any]) -> None:
        """Expose the current row and the FortiManager reference-key filter."""
        native_env.filters["fmg_keys"] = _fmg_keys
        cast("dict[str, Any]", native_env.globals)["record"] = item

    @classmethod
    def create(cls, adapter: Adapter, ids: dict[Any, Any], attrs: dict[Any, Any]) -> Self | None:
        """Refuse creation in FortiManager."""
        msg = "FortiManager is a read-only source"
        raise NotImplementedError(msg)

    def update(self, attrs: dict[Any, Any]) -> Self | None:
        """Refuse updates in FortiManager."""
        msg = "FortiManager is a read-only source"
        raise NotImplementedError(msg)

    def delete(self) -> Self | None:
        """Refuse deletion in FortiManager."""
        msg = "FortiManager is a read-only source"
        raise NotImplementedError(msg)
