"""Read FortiManager inventory through its JSON-RPC API."""

from __future__ import annotations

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
    from collections.abc import Iterator

    from typing_extensions import Self

    from infrahub_sync import SchemaMappingModel, SyncAdapter, SyncConfig

log = structlog.get_logger(__name__)
RETRY_STATUSES = frozenset({429, 502, 503, 504})
MAX_RETRIES = 5
MAX_RETRY_AFTER = 300
CREDENTIAL_FIELDS = frozenset(
    {"adm_pass", "adm_usr", "psk", "private_key", "password", "eap-password", "pptp-password"}
)
RESOURCES = frozenset({"status", "adom", "device", "vdom", "interface", "zone", "normalized_interface", "package"})
NAME_SEGMENT = r"(?:[A-Za-z0-9_.~-]|%[0-9A-Fa-f]{2})+"
MAX_TLS_REASON = 200
CA_BUNDLE_HINT = "; set verify_ssl or FORTIMANAGER_CA_BUNDLE to a CA bundle that holds the CA that issued the FortiManager certificate"


def _fmg_keys(names: list[str] | None, *parts: str) -> list[str]:
    return ["__".join((*parts, name)) for name in names or []]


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

    def rows(self, endpoint: str, *, fields: list[str] | None = None) -> list[dict[str, Any]]:
        """Read status or all offset pages, rejecting missing or malformed data."""
        records: list[dict[str, Any]] = []
        offset = 0
        single = endpoint == "sys/status" or endpoint.endswith("/_package/status")
        seen: set[str] = set()
        while True:
            params: dict[str, Any] = {} if single else {"range": [offset, self.page_size]}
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
        }
        if resource not in readers:
            msg = "FortiManager: mapping must be status, adom, device, vdom, interface, zone, normalized_interface or package"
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
