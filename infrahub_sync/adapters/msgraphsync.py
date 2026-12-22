"""Source-only adapter that reads users and groups from Microsoft Entra ID through Microsoft Graph.

The adapter builds every request with the `msgraph-sdk` request builders and reads the raw JSON
body, so records keep the Graph property names (`displayName`, `userPrincipalName`) that the
`schema_mapping` entries name. Reads use `GET`, including GET-only JSON batches.

`msgraph-sdk` and `azure-identity` are optional dependencies:
`pip install msgraph-sdk azure-identity`.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import random
import ssl
from collections import Counter
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, TypeVar
from urllib.parse import unquote, urlsplit

import httpx
import structlog
from azure.core.exceptions import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    AzureError,
    ClientAuthenticationError,
)
from azure.identity.aio import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    ClientSecretCredential,
    DefaultAzureCredential,
)
from diffsync import Adapter, DiffSyncModel
from jinja2 import TemplateSyntaxError
from jinja2 import meta as jinja2_meta
from jinja2.nativetypes import NativeEnvironment
from kiota_abstractions.api_error import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    APIError,
)
from kiota_abstractions.base_request_configuration import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    RequestConfiguration,
)
from kiota_abstractions.method import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    Method,
)
from kiota_abstractions.request_information import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    RequestInformation,
)
from kiota_authentication_azure.azure_identity_authentication_provider import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    AzureIdentityAuthenticationProvider,
)
from kiota_http.middleware.options import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    RetryHandlerOption,
)
from msgraph import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    GraphRequestAdapter,
    GraphServiceClient,
)
from msgraph.generated.models.o_data_errors.o_data_error import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    ODataError,
)
from msgraph.graph_request_adapter import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    options as sdk_default_options,
)
from msgraph_core import (  # ty: ignore[import-not-found]  # pylint: disable=import-error  # optional dep, installed separately
    GraphClientFactory,
)

from infrahub_sync import DiffSyncMixin, DiffSyncModelMixin
from infrahub_sync.adapters.utils import get_value

if TYPE_CHECKING:
    import builtins
    from collections.abc import Callable, Coroutine, Sequence

    from typing_extensions import Self

    from infrahub_sync import SchemaMappingModel, SyncAdapter, SyncConfig

logger = logging.getLogger(__name__)
# structlog over the package's standard logger: the CLI's level and handler apply, and caplog sees the records.
log = structlog.wrap_logger(
    logger,
    wrapper_class=structlog.stdlib.BoundLogger,
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.processors.KeyValueRenderer(key_order=["event"]),
    ],
)

USERS = "users"
GROUPS = "groups"
EXPANDED_MEMBER_LIMIT = 20
BATCH_SIZE = 20
USER_ODATA_TYPE = "#microsoft.graph.user"
GROUP_ODATA_TYPE = "#microsoft.graph.group"
# A Microsoft 365 group has this value in `groupTypes`. It cannot contain groups, and Graph refuses the group cast on
# its members with HTTP 400 Request_UnsupportedQuery.
UNIFIED_GROUP_TYPE = "Unified"
RESOURCES = (USERS, GROUPS)
# A collection cannot use these names: they already mean an unfiltered read of the resource.
RESERVED_COLLECTION_NAMES = frozenset(RESOURCES)
MEMBERS_KEY = "members"
REQUIRED_PERMISSIONS = ("User.Read.All", "Group.Read.All", "GroupMember.Read.All")
# Graph also requires this permission to list the members of a group with hidden membership.
HIDDEN_MEMBERSHIP_PERMISSION = "Member.Read.Hidden"

DEFAULT_GRAPH_URL = "https://graph.microsoft.com/v1.0"
DEFAULT_PAGE_SIZE = 999
MAX_PAGE_SIZE = 999
DEFAULT_TIMEOUT_SECONDS = 60.0
DEFAULT_MAX_RETRIES = 5
MAX_RETRIES_LIMIT = 10
# Without a `Retry-After` header, retry n waits FALLBACK_RETRY_SECONDS * 2**(n-1) seconds, at most MAX_BACKOFF_SECONDS.
FALLBACK_RETRY_SECONDS = 5.0
MAX_BACKOFF_SECONDS = 60.0
# A `Retry-After` above this limit stops the read: retrying earlier than Graph allows only prolongs the throttling.
MAX_RETRY_WAIT_SECONDS = 300.0
MEMBER_CONCURRENCY = 4
RETRY_STATUSES = frozenset({429, 502, 503, 504})
# 401: Graph rejected the access token. 403: the token is valid but lacks a Graph permission.
PERMISSION_STATUSES = frozenset({401, 403})
# A page read as zero records would make the diff plan to delete every synced node, so such reads stop.
NO_RECORDS_NOTE = "The read stops so that the sync does not treat the missing records as deleted."

AUTH_CLIENT_SECRET = "client_secret"
AUTH_DEFAULT = "default"
AUTH_MODES = (AUTH_CLIENT_SECRET, AUTH_DEFAULT)
MEMBERSHIP_DIRECT = "direct"
MEMBERSHIP_TRANSITIVE = "transitive"
MEMBERSHIP_MODES = (MEMBERSHIP_DIRECT, MEMBERSHIP_TRANSITIVE)

ENV_TENANT_ID = "MSGRAPH_TENANT_ID"
ENV_CLIENT_ID = "MSGRAPH_CLIENT_ID"
ENV_CLIENT_SECRET = "MSGRAPH_CLIENT_SECRET"

ALLOWED_SETTINGS = (
    "auth",
    "tenant_id",
    "client_id",
    "graph_url",
    "page_size",
    "timeout",
    "max_retries",
    "membership",
    "select",
    "collections",
)
COLLECTION_KEYS = ("resource", "filter", "advanced_query", "member_of", "exclude_parent_groups")
ERROR_MAPPING = {"XXX": ODataError}

# Retry waits go through this module attribute so that tests can replace it.
_sleep = asyncio.sleep

T = TypeVar("T")
# Parses transform expressions to find the Graph properties they read. Never renders.
_JINJA_ENV = NativeEnvironment()


class MsgraphConfigError(ValueError):
    """The adapter settings or the schema mapping contain a missing or invalid value."""


class MsgraphRequestError(RuntimeError):
    """A Microsoft Graph request failed.

    `status` is the HTTP status (None when no response arrived), `code` the Graph error code and
    `path` the request path and query. None of them contains a header or a token.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        code: str | None = None,
        path: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.path = path


class MsgraphPermissionError(MsgraphRequestError):
    """Microsoft Graph answered HTTP 401 (it rejected the access token) or 403 (a Graph permission is missing)."""


class MsgraphAuthenticationError(MsgraphRequestError):
    """The credential could not get an access token: the token endpoint refused the request or was not reached."""


@dataclass(frozen=True)
class Collection:
    """A named read of one Graph resource, optionally filtered with an OData `$filter`."""

    name: str
    resource: str
    filter: str | None = None
    advanced_query: bool = False
    member_of: str | None = None
    # Leave out the groups that have at least one group as a direct member (parent groups of nested groups).
    exclude_parent_groups: bool = False


@dataclass(frozen=True)
class MsgraphSettings:
    """Validated settings of the `msgraphsync` source, built with `from_settings`."""

    auth: str = AUTH_CLIENT_SECRET
    tenant_id: str | None = None
    client_id: str | None = None
    client_secret: str | None = field(default=None, repr=False, compare=False)
    graph_url: str = DEFAULT_GRAPH_URL
    page_size: int = DEFAULT_PAGE_SIZE
    timeout: float = DEFAULT_TIMEOUT_SECONDS
    max_retries: int = DEFAULT_MAX_RETRIES
    membership: str = MEMBERSHIP_DIRECT
    select: dict[str, tuple[str, ...]] = field(default_factory=dict)
    collections: dict[str, Collection] = field(default_factory=dict)

    @classmethod
    def from_settings(
        cls,
        raw: Mapping[str, Any] | None,
        environ: Mapping[str, str] | None = None,
    ) -> MsgraphSettings:
        """Validate the `source.settings` block and read the credentials from the environment.

        `MSGRAPH_TENANT_ID` and `MSGRAPH_CLIENT_ID` win over the `tenant_id` and `client_id`
        settings. The client secret comes only from `MSGRAPH_CLIENT_SECRET`.
        """
        if raw is None:
            raw = {}
        if not isinstance(raw, Mapping):
            msg = f"The msgraphsync settings must be a mapping, got {type(raw).__name__}."
            raise MsgraphConfigError(msg)
        env: Mapping[str, str] = os.environ if environ is None else environ

        if AUTH_CLIENT_SECRET in raw:
            msg = (
                "Setting 'client_secret' is not accepted in the configuration file. "
                f"Set the environment variable {ENV_CLIENT_SECRET} instead."
            )
            raise MsgraphConfigError(msg)
        unknown = sorted(str(key) for key in raw if key not in ALLOWED_SETTINGS)
        if unknown:
            msg = f"Unknown msgraphsync setting(s): {', '.join(unknown)}. Allowed settings: {', '.join(ALLOWED_SETTINGS)}."
            raise MsgraphConfigError(msg)

        auth = _choice(raw, "auth", AUTH_MODES, AUTH_CLIENT_SECRET)
        tenant_id = env.get(ENV_TENANT_ID) or _optional_str(raw, "tenant_id")
        client_id = env.get(ENV_CLIENT_ID) or _optional_str(raw, "client_id")
        client_secret = env.get(ENV_CLIENT_SECRET) or None
        if auth == AUTH_CLIENT_SECRET:
            missing = [
                name
                for name, value in (
                    (ENV_TENANT_ID, tenant_id),
                    (ENV_CLIENT_ID, client_id),
                    (ENV_CLIENT_SECRET, client_secret),
                )
                if not value
            ]
            if missing:
                msg = (
                    f"auth 'client_secret' is missing values. Set the environment variable(s): {', '.join(missing)}. "
                    "The tenant and client IDs can also come from the 'tenant_id' and 'client_id' settings."
                )
                raise MsgraphConfigError(msg)

        return cls(
            auth=auth,
            tenant_id=tenant_id,
            client_id=client_id,
            client_secret=client_secret,
            graph_url=_graph_url(raw),
            page_size=_int_in_range(raw, "page_size", DEFAULT_PAGE_SIZE, 1, MAX_PAGE_SIZE),
            timeout=_timeout(raw),
            max_retries=_int_in_range(raw, "max_retries", DEFAULT_MAX_RETRIES, 0, MAX_RETRIES_LIMIT),
            membership=_choice(raw, "membership", MEMBERSHIP_MODES, MEMBERSHIP_DIRECT),
            select=_select(raw.get("select")),
            collections=_collections(raw.get("collections")),
        )

    @property
    def token_scope(self) -> str:
        """The OAuth scope of the Graph instance in `graph_url`, for example `https://graph.microsoft.com/.default`."""
        parts = urlsplit(self.graph_url)
        return f"{parts.scheme}://{parts.netloc}/.default"

    @property
    def graph_host(self) -> str:
        """The host name of `graph_url`, the only host that receives the access token."""
        return urlsplit(self.graph_url).hostname or ""

    def resolve_collection(self, name: str) -> Collection:
        """Return the collection called `name`; `users` and `groups` are unfiltered reads."""
        if name in self.collections:
            return self.collections[name]
        if name in RESOURCES:
            return Collection(name=name, resource=name)
        valid = [*sorted(self.collections), *RESOURCES]
        msg = f"Unknown Microsoft Graph collection '{name}'. Valid names: {', '.join(valid)}."
        raise MsgraphConfigError(msg)


def _choice(raw: Mapping[str, Any], key: str, allowed: Sequence[str], default: str) -> str:
    value = raw.get(key, default)
    if value not in allowed:
        msg = f"Setting '{key}' must be one of {', '.join(allowed)}, got {value!r}."
        raise MsgraphConfigError(msg)
    return value


def _optional_str(raw: Mapping[str, Any], key: str) -> str | None:
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        msg = f"Setting '{key}' must be a string, got {value!r}."
        raise MsgraphConfigError(msg)
    return value or None


def _int_in_range(raw: Mapping[str, Any], key: str, default: int, low: int, high: int) -> int:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        msg = f"Setting '{key}' must be an integer from {low} to {high}, got {value!r}."
        raise MsgraphConfigError(msg)
    return value


def _timeout(raw: Mapping[str, Any]) -> float:
    value = raw.get("timeout", DEFAULT_TIMEOUT_SECONDS)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        msg = f"Setting 'timeout' must be a number of seconds greater than 0, got {value!r}."
        raise MsgraphConfigError(msg)
    return float(value)


def _graph_url(raw: Mapping[str, Any]) -> str:
    value = raw.get("graph_url", DEFAULT_GRAPH_URL)
    if not isinstance(value, str) or not value.lower().startswith("https://") or not urlsplit(value).hostname:
        msg = (
            f"Setting 'graph_url' must be an https:// URL, got {value!r}. "
            "The Azure authentication provider sends tokens over HTTPS only."
        )
        raise MsgraphConfigError(msg)
    return value.rstrip("/")


def _str_tuple(value: Any, key: str) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value):
        return tuple(value)
    msg = f"Setting '{key}' must be a string or a list of strings, got {value!r}."
    raise MsgraphConfigError(msg)


def _select(value: Any) -> dict[str, tuple[str, ...]]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        msg = f"Setting 'select' must be a mapping of {' or '.join(RESOURCES)} to property names, got {value!r}."
        raise MsgraphConfigError(msg)
    select: dict[str, tuple[str, ...]] = {}
    for resource, names in value.items():
        if resource not in RESOURCES:
            msg = f"Setting 'select' has key {resource!r}; allowed keys: {', '.join(RESOURCES)}."
            raise MsgraphConfigError(msg)
        select[resource] = _str_tuple(names, f"select.{resource}")
    return select


def _collections(value: Any) -> dict[str, Collection]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        msg = f"Setting 'collections' must be a mapping of collection names to definitions, got {value!r}."
        raise MsgraphConfigError(msg)
    return {name: _collection(name, body) for name, body in value.items()}


def _collection(name: Any, body: Any) -> Collection:
    if not isinstance(name, str) or not name:
        msg = f"Setting 'collections' has an invalid collection name {name!r}; names must be non-empty strings."
        raise MsgraphConfigError(msg)
    where = f"collections.{name}"
    if name in RESERVED_COLLECTION_NAMES:
        msg = (
            f"Setting '{where}': the name '{name}' is reserved for the unfiltered read of the resource. "
            "Choose another collection name."
        )
        raise MsgraphConfigError(msg)
    if not isinstance(body, Mapping):
        msg = f"Setting '{where}' must be a mapping with the keys {', '.join(COLLECTION_KEYS)}, got {body!r}."
        raise MsgraphConfigError(msg)
    unknown = sorted(str(key) for key in body if key not in COLLECTION_KEYS)
    if unknown:
        msg = f"Setting '{where}' has unknown key(s): {', '.join(unknown)}. Allowed keys: {', '.join(COLLECTION_KEYS)}."
        raise MsgraphConfigError(msg)
    resource = body.get("resource")
    if resource not in RESOURCES:
        msg = f"Setting '{where}.resource' must be one of {', '.join(RESOURCES)}, got {resource!r}."
        raise MsgraphConfigError(msg)
    query_filter = body.get("filter")
    if query_filter is not None and not isinstance(query_filter, str):
        msg = f"Setting '{where}.filter' must be a string (an OData $filter expression), got {query_filter!r}."
        raise MsgraphConfigError(msg)
    advanced_query = body.get("advanced_query", False)
    if not isinstance(advanced_query, bool):
        msg = f"Setting '{where}.advanced_query' must be true or false, got {advanced_query!r}."
        raise MsgraphConfigError(msg)
    member_of = body.get("member_of")
    if "member_of" in body:
        if not isinstance(member_of, str) or not member_of.strip():
            msg = f"Setting '{where}.member_of' must be a non-empty string (a group object ID), got {member_of!r}."
            raise MsgraphConfigError(msg)
        if resource != USERS:
            msg = f"Setting '{where}.member_of' is allowed only with resource 'users', got {resource!r}."
            raise MsgraphConfigError(msg)
    exclude_parent_groups = body.get("exclude_parent_groups", False)
    if not isinstance(exclude_parent_groups, bool):
        msg = f"Setting '{where}.exclude_parent_groups' must be true or false, got {exclude_parent_groups!r}."
        raise MsgraphConfigError(msg)
    if exclude_parent_groups and resource != GROUPS:
        msg = f"Setting '{where}.exclude_parent_groups' is allowed only with resource 'groups', got {resource!r}."
        raise MsgraphConfigError(msg)
    return Collection(
        name=name,
        resource=resource,
        filter=query_filter or None,
        advanced_query=advanced_query,
        member_of=member_of,
        exclude_parent_groups=exclude_parent_groups,
    )


def build_credential(settings: MsgraphSettings) -> Any:
    """Return the async Azure credential for the `auth` mode. Constructing it does not contact Azure."""
    if settings.auth == AUTH_CLIENT_SECRET:
        if not (settings.tenant_id and settings.client_id and settings.client_secret):
            msg = f"auth 'client_secret' needs {ENV_TENANT_ID}, {ENV_CLIENT_ID} and {ENV_CLIENT_SECRET}."
            raise MsgraphConfigError(msg)
        return ClientSecretCredential(settings.tenant_id, settings.client_id, settings.client_secret)
    return DefaultAzureCredential()


class MsgraphClient:
    """Read-only access to the Microsoft Graph endpoints the adapter needs.

    Use it as an async context manager: leaving it closes the HTTP client and the credential.
    `requests` counts every request sent (retries included), `retries` the waits after HTTP 429,
    502, 503 or 504, and `member_requests` the member operations attempted, including batch subrequests.
    """

    def __init__(
        self,
        settings: MsgraphSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        credential: Any | None = None,
    ) -> None:
        self.settings = settings
        self.requests = 0
        self.retries = 0
        self.member_requests = 0
        self.batch_calls = 0
        self._transport = transport
        self._credential: Any | None = credential
        self._http: httpx.AsyncClient | None = None

    async def __aenter__(self) -> Self:
        """Build the credential, the HTTP client and the SDK client. Close what was built if a step fails."""
        try:
            if self._credential is None:
                self._credential = build_credential(self.settings)
            middleware_options: dict[str, Any] = {
                **sdk_default_options,
                # The adapter runs its own bounded retry loop in `_send`; the SDK retry handler is off.
                RetryHandlerOption.get_key(): RetryHandlerOption(should_retry=False),
            }
            self._http = GraphClientFactory.create_with_default_middleware(
                client=httpx.AsyncClient(transport=self._transport, timeout=self.settings.timeout),
                options=middleware_options,
            )
            auth_provider = AzureIdentityAuthenticationProvider(
                self._credential,
                scopes=[self.settings.token_scope],
                allowed_hosts=[self.settings.graph_host],
            )
            self._adapter = GraphRequestAdapter(auth_provider, client=self._http)
            self._adapter.base_url = self.settings.graph_url
            self.sdk = GraphServiceClient(request_adapter=self._adapter)
        except BaseException:
            await self._close()
            raise
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._close()

    async def _close(self) -> None:
        try:
            if self._http is not None:
                await self._http.aclose()
        finally:
            close = getattr(self._credential, "close", None)
            if close is not None:
                result = close()
                if inspect.isawaitable(result):
                    await result

    async def list_collection(
        self, collection: Collection, select: Sequence[str], *, expand_members: bool = False
    ) -> list[dict[str, Any]]:
        """Return every record of a collection, following `@odata.nextLink` until the last page."""
        builder = self.sdk.users if collection.resource == USERS else self.sdk.groups
        if collection.member_of:
            builder = self._user_members(
                collection.member_of, transitive=self.settings.membership == MEMBERSHIP_TRANSITIVE
            )
        # Graph requires `$count` and `ConsistencyLevel: eventual` for the OData cast that every `member_of` read uses.
        eventual = collection.advanced_query or bool(collection.member_of)
        info = builder.to_get_request_information(
            _request_configuration(
                builder,
                select=list(select),
                top=self.settings.page_size,
                filter=collection.filter or None,
                count=True if eventual else None,
                expand=["members($select=id)"] if expand_members else None,
            )
        )
        if collection.member_of:
            _qualify_cast(info, "user")
        try:
            return await self._read_pages(builder, info, eventual=eventual, member=bool(collection.member_of))
        except MsgraphRequestError as exc:
            if collection.member_of and exc.status == 404:
                msg = (
                    f"Microsoft Graph collection '{collection.name}': group '{collection.member_of}' was not found. "
                    f"{exc} {NO_RECORDS_NOTE}"
                )
                raise MsgraphRequestError(msg, status=exc.status, code=exc.code, path=exc.path) from exc
            raise

    async def user_member_ids(self, group_id: str, *, transitive: bool) -> list[str]:
        """Return the sorted, unique IDs of the users that are direct or transitive members of a group.

        The request casts the members to users, so Graph returns no devices, service principals, contacts or
        groups. The cast needs `$count` and `ConsistencyLevel: eventual`.
        """
        builder = self._user_members(group_id, transitive=transitive)
        info = builder.to_get_request_information(
            _request_configuration(builder, select=["id"], top=self.settings.page_size, count=True)
        )
        _qualify_cast(info, "user")
        members = await self._read_pages(builder, info, eventual=True, member=True)
        return sorted({str(member["id"]) for member in members if member.get("id") is not None})

    async def batched_user_member_ids(self, group_ids: Sequence[str]) -> dict[str, list[str]]:
        """Read full direct memberships in batches of at most 20, retrying failed pages independently."""
        ids: dict[str, set[str]] = {group_id: set() for group_id in group_ids}

        def collect(group_id: str, body: dict[str, Any]) -> RequestInformation | None:
            ids[group_id].update(str(value["id"]) for value in _member_values(body) if value.get("id") is not None)
            next_link = body.get("@odata.nextLink")
            if not next_link:
                return None
            self._batch_url(next_link)
            builder = self._user_members(group_id, transitive=False)
            return builder.with_url(next_link).to_get_request_information()

        await self._read_batched(
            [
                (group_id, self._first_member_page(self._user_members(group_id, transitive=False), "user"))
                for group_id in ids
            ],
            collect,
        )
        return {group_id: sorted(members) for group_id, members in ids.items()}

    async def groups_with_group_members(self, group_ids: Sequence[str]) -> tuple[set[str], set[str]]:
        """Return the IDs of the groups that have at least one group as a direct member, and of the groups not found.

        Each group needs one request in a batch of at most 20: it asks for one member through the group cast,
        `/members/microsoft.graph.group`. A page with a member answers; an empty page with a next link is followed,
        because Graph may return empty pages before the last one. Graph answers HTTP 404 for a group deleted since
        the group list was read; such a group is returned in the second set instead of stopping the read.
        Do not pass Microsoft 365 groups: Graph refuses the group cast on their members.
        """
        parents: set[str] = set()
        not_found: set[str] = set()

        def check(group_id: str, body: dict[str, Any]) -> RequestInformation | None:
            if _member_values(body):
                parents.add(group_id)
                return None
            next_link = body.get("@odata.nextLink")
            if not next_link:
                return None
            self._batch_url(next_link)
            return self._group_members(group_id).with_url(next_link).to_get_request_information()

        await self._read_batched(
            [
                (group_id, self._first_member_page(self._group_members(group_id), "group", top=1))
                for group_id in dict.fromkeys(group_ids)
            ],
            check,
            not_found=not_found,
        )
        return parents, not_found

    def _first_member_page(self, builder: Any, cast: str, *, top: int | None = None) -> RequestInformation:
        """The request for the first page of a member read through a type cast, selecting only `id`."""
        info = builder.to_get_request_information(
            _request_configuration(builder, select=["id"], top=top or self.settings.page_size, count=True)
        )
        info.path_parameters["baseurl"] = self.settings.graph_url
        _qualify_cast(info, cast)
        return info

    async def _read_batched(
        self,
        requests: Sequence[tuple[str, RequestInformation]],
        handle: Callable[[str, dict[str, Any]], RequestInformation | None],
        *,
        not_found: set[str] | None = None,
    ) -> None:
        """Send member reads in `$batch` requests of at most 20, retrying failed pages independently.

        `handle` receives the group ID and the body of each successful page, and returns the request for the next
        page of that group, or None when the group needs no further page. When `not_found` is given, a group whose
        read returns HTTP 404 is added to it instead of stopping the read.
        """
        pending: list[tuple[str, RequestInformation, int]] = [(group_id, info, 0) for group_id, info in requests]
        while pending:
            batch, pending = pending[:BATCH_SIZE], pending[BATCH_SIZE:]
            operations = [
                {
                    "id": str(index),
                    "method": "GET",
                    "url": self._batch_url(info.url),
                    "headers": {"ConsistencyLevel": "eventual"},
                }
                for index, (_, info, _) in enumerate(batch)
            ]
            envelope = RequestInformation(Method.POST)
            envelope.url = f"{self.settings.graph_url}/$batch"
            envelope.set_stream_content(json.dumps({"requests": operations}).encode(), "application/json")
            page = await self._send(envelope, batch_size=len(batch))
            responses = self._batch_responses(page, len(batch))
            wait = 0.0
            for index, (group_id, info, attempt) in enumerate(batch):
                response = responses[str(index)]
                status = response.get("status")
                if not isinstance(status, int):
                    msg = "Microsoft Graph returned a batch response without an HTTP status."
                    raise MsgraphRequestError(msg)
                body = response.get("body")
                if not 200 <= status < 300:
                    # An error body can be missing, null or a base64 string (non-JSON content such as a gateway
                    # error page): the status alone decides the retry and the 404 handling, as in `_send`.
                    error = body.get("error", {}) if isinstance(body, dict) else {}
                    exc = APIError(
                        message=str(error.get("message", "")) if isinstance(error, dict) else "",
                        response_status_code=status,
                        response_headers=response.get("headers", {}),
                    )
                    path = _request_path(info)
                    delay = self._batch_retry_wait(exc, path, attempt)
                    if delay is not None:
                        wait = max(wait, delay)
                        pending.append((group_id, info, attempt + 1))
                        continue
                    if status == 404 and not_found is not None:
                        not_found.add(group_id)
                        continue
                    raise self._api_error(exc, path, retried=attempt, member=True, graph_error=error)
                if not isinstance(body, dict):
                    msg = "Microsoft Graph returned a batch response without an object body."
                    raise MsgraphRequestError(msg)
                next_info = handle(group_id, body)
                if next_info is not None:
                    pending.append((group_id, next_info, 0))
            if wait:
                await _sleep(wait)

    def _batch_retry_wait(self, exc: APIError, path: str, attempt: int) -> float | None:
        """Record a retry for one failed batch page, or return None when its budget is exhausted."""
        status = exc.response_status_code
        if status not in RETRY_STATUSES or attempt >= self.settings.max_retries:
            return None
        retry = attempt + 1
        delay = _retry_wait(exc.response_headers, retry)
        if delay > MAX_RETRY_WAIT_SECONDS:
            msg = (
                f"Microsoft Graph returned HTTP {status} for {path} and asked to wait {delay:g} seconds "
                f"before the next request, more than the adapter waits ({MAX_RETRY_WAIT_SECONDS:g} "
                "seconds). Run the sync again later."
            )
            raise MsgraphRequestError(msg, status=status, path=path)
        self.retries += 1
        log.warning(
            "graph request throttled, waiting before retry",
            status=status,
            path=path,
            wait_seconds=delay,
            retry=retry,
            max_retries=self.settings.max_retries,
        )
        return delay

    def _batch_url(self, url: str) -> str:
        """Return a batch-relative URL, refusing continuations outside the configured Graph endpoint."""
        prefix = f"{self.settings.graph_url}/"
        if not isinstance(url, str) or not url.startswith(prefix):
            msg = "Microsoft Graph returned a member URL outside the configured Graph endpoint."
            raise MsgraphRequestError(msg)
        return "/" + url[len(prefix) :]

    @staticmethod
    def _batch_responses(page: dict[str, Any], size: int) -> dict[str, dict[str, Any]]:
        responses = page.get("responses")
        if isinstance(responses, list) and all(isinstance(item, dict) for item in responses):
            indexed = {item.get("id"): item for item in responses if isinstance(item.get("id"), str)}
            if len(responses) == size and set(indexed) == {str(index) for index in range(size)}:
                return indexed
        msg = "Microsoft Graph returned missing, duplicate or invalid batch response IDs."
        raise MsgraphRequestError(msg)

    def _group_members(self, group_id: str) -> Any:
        """Request builder for the direct members of a group that are groups: `/members/microsoft.graph.group`."""
        return self.sdk.groups.by_group_id(group_id).members.graph_group

    def _user_members(self, group_id: str, *, transitive: bool) -> Any:
        """Request builder for the members of a group that are users: `/members/microsoft.graph.user`."""
        group = self.sdk.groups.by_group_id(group_id)
        members = group.transitive_members if transitive else group.members
        return members.graph_user

    async def _read_pages(
        self, builder: Any, info: RequestInformation, *, eventual: bool, member: bool = False
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        while True:
            if eventual:
                # `@odata.nextLink` keeps the query string but not this header; advanced queries need it on every page.
                info.headers.try_add("ConsistencyLevel", "eventual")
            page = await self._send(info, member=member)
            values = page.get("value")
            if not isinstance(values, list):
                path = _request_path(info)
                msg = f"Microsoft Graph returned a page without a 'value' list for {path}. {NO_RECORDS_NOTE}"
                raise MsgraphRequestError(msg, path=path)
            items.extend(values)
            next_link = page.get("@odata.nextLink")
            if not next_link:
                return items
            info = builder.with_url(next_link).to_get_request_information()

    async def _send(self, info: RequestInformation, *, member: bool = False, batch_size: int = 0) -> dict[str, Any]:
        """Send one read request (GET or a GET-only batch), retrying transient HTTP and transport failures up to `max_retries` times.

        `member` marks a request that reads group members: each attempt also counts in `member_requests`. The
        counters stay exact while member reads run concurrently because all reads run on one asyncio thread and
        no `await` separates the read and the write of a counter.

        The path for messages is read after the send attempt: the request adapter adds the base URL to the
        request information while it sends it.
        """
        attempt = 0
        while True:
            self.requests += 1
            if batch_size:
                self.batch_calls += 1
                self.member_requests += batch_size
            elif member:
                self.member_requests += 1
            try:
                body = await self._adapter.send_primitive_async(info, "bytes", ERROR_MAPPING)
            except APIError as exc:
                path = _request_path(info)
                status = exc.response_status_code
                if status in RETRY_STATUSES and attempt < self.settings.max_retries:
                    attempt += 1
                    wait = _retry_wait(exc.response_headers, attempt)
                    if wait > MAX_RETRY_WAIT_SECONDS:
                        msg = (
                            f"Microsoft Graph returned HTTP {status} for {path} and asked to wait {wait:g} seconds "
                            f"before the next request, more than the adapter waits ({MAX_RETRY_WAIT_SECONDS:g} "
                            "seconds). Run the sync again later."
                        )
                        raise MsgraphRequestError(msg, status=status, path=path) from exc
                    self.retries += 1
                    log.warning(
                        "graph request throttled, waiting before retry",
                        status=status,
                        path=path,
                        wait_seconds=wait,
                        retry=attempt,
                        max_retries=self.settings.max_retries,
                    )
                    await _sleep(wait)
                    continue
                raise self._api_error(exc, path, retried=attempt, member=member) from exc
            except (httpx.RequestError, httpx.InvalidURL) as exc:
                path = _request_path(info)
                if _retryable_transport_error(exc) and attempt < self.settings.max_retries:
                    attempt += 1
                    wait = _retry_wait(None, attempt)
                    self.retries += 1
                    log.warning(
                        "graph request failed, waiting before retry",
                        error=type(exc).__name__,
                        path=path,
                        wait_seconds=wait,
                        retry=attempt,
                        max_retries=self.settings.max_retries,
                    )
                    await _sleep(wait)
                    continue
                if isinstance(exc, httpx.TimeoutException):
                    msg = (
                        f"Microsoft Graph request {path} timed out after {self.settings.timeout:g} seconds "
                        f"(setting 'timeout') after {attempt} retries."
                    )
                else:
                    msg = f"Microsoft Graph request {path} failed: {type(exc).__name__} after {attempt} retries."
                raise MsgraphRequestError(msg, path=path) from exc
            except AzureError as exc:
                # Raised by the credential while it gets the token; Graph HTTP errors are `APIError`, handled above.
                raise self._authentication_error(exc, _request_path(info)) from exc
            return _parse_body(body, _request_path(info))

    def _api_error(
        self, exc: APIError, path: str, *, retried: int, member: bool = False, graph_error: Any = None
    ) -> MsgraphRequestError:
        status = exc.response_status_code
        error = exc.error if isinstance(exc, ODataError) else None
        code = graph_error.get("code") if isinstance(graph_error, dict) else getattr(error, "code", None)
        detail = (
            graph_error.get("message") if isinstance(graph_error, dict) else getattr(error, "message", None)
        ) or exc.message
        graph_says = f" ({code}: {detail})" if code or detail else ""
        if status in PERMISSION_STATUSES:
            msg = f"Microsoft Graph refused {path} with HTTP {status}{graph_says}. {self._permission_guidance()}"
            if member:
                msg += (
                    f" Reading the members of a group with hidden membership also needs {HIDDEN_MEMBERSHIP_PERMISSION}."
                )
            return MsgraphPermissionError(msg, status=status, code=code, path=path)
        if status in RETRY_STATUSES:
            msg = (
                f"Microsoft Graph returned HTTP {status} for {path} after {retried} retries{graph_says}. "
                "Run the sync again later, or raise the setting 'max_retries'."
            )
        else:
            msg = f"Microsoft Graph returned HTTP {status} for {path}{graph_says}."
        return MsgraphRequestError(msg, status=status, code=code, path=path)

    def _permission_guidance(self) -> str:
        """What HTTP 401 and 403 mean, and which permissions the identity of the `auth` mode needs."""
        user_read, group_read, group_member_read = REQUIRED_PERMISSIONS
        permissions = f"{user_read} and {group_read} (or {group_member_read} instead of {group_read})"
        if self.settings.auth == AUTH_CLIENT_SECRET:
            needs = (
                f"The application needs the Microsoft Graph application permissions {permissions}, with admin consent."
            )
        else:
            needs = (
                "The signed-in identity (user, managed identity or workload identity) needs read access to users "
                f"and groups, for example {permissions}."
            )
        return (
            "HTTP 401 means Graph rejected the access token: check the tenant, the credential, and that "
            f"'graph_url' matches the token audience. HTTP 403 means a permission is missing. {needs}"
        )

    def _authentication_error(self, exc: AzureError, path: str) -> MsgraphAuthenticationError:
        if self.settings.auth == AUTH_CLIENT_SECRET:
            check = f"Check the environment variables {ENV_TENANT_ID}, {ENV_CLIENT_ID} and {ENV_CLIENT_SECRET}."
        else:
            check = (
                "Check that an Azure CLI login (az login), a managed identity or a workload identity "
                "is available to DefaultAzureCredential."
            )
        if not isinstance(exc, ClientAuthenticationError):
            check = (
                f"The token endpoint could not be reached or refused the request ({type(exc).__name__}): check "
                f"the network connection to the Microsoft sign-in service. {check}"
            )
        msg = (
            f"Could not get an access token for Microsoft Graph (auth '{self.settings.auth}') "
            f"while requesting {path}. {check} Details: {exc.message}"
        )
        return MsgraphAuthenticationError(msg, path=path)


def _request_configuration(builder: Any, **query: Any) -> RequestConfiguration:
    """Request configuration with the builder's own query parameter class.

    Kiota nests a `<Builder>GetQueryParameters` class in every request builder class.
    """
    name = f"{type(builder).__name__}GetQueryParameters"
    params_cls = getattr(type(builder), name, None)
    if params_cls is None:
        msg = f"{type(builder).__name__} has no {name} class; the msgraph-sdk version is not supported."
        raise TypeError(msg)
    return RequestConfiguration(query_parameters=params_cls(**query))


def _request_path(info: RequestInformation) -> str:
    """Path and query of a request, for messages. URLs carry no credentials; headers are never included."""
    parts = urlsplit(info.url)
    path = unquote(parts.path)
    return f"{path}?{unquote(parts.query)}" if parts.query else path


def _qualify_cast(info: RequestInformation, cast: str) -> None:
    """Use Graph's fully qualified type name in the type cast of a member read, for example `microsoft.graph.user`.

    Some SDK versions shorten the cast to `graph.user`, which Graph refuses. If the URL template of an SDK version
    has neither form, the request would fail with a misleading error, so the adapter stops before sending it.
    """
    template = info.url_template or ""
    if f"/microsoft.graph.{cast}" not in template:
        template = template.replace(f"/graph.{cast}", f"/microsoft.graph.{cast}")
    if f"/microsoft.graph.{cast}" not in template:
        msg = (
            f"The msgraph-sdk URL template {info.url_template!r} has no {cast} cast; the msgraph-sdk version is not "
            "supported."
        )
        raise TypeError(msg)
    info.url_template = template


def _member_values(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The `value` list of a member page, refusing a page that has none, so that no member is silently lost."""
    values = body.get("value")
    if not isinstance(values, list) or any(not isinstance(value, dict) for value in values):
        msg = "Microsoft Graph returned a member page without a valid 'value' list."
        raise MsgraphRequestError(msg)
    return values


def _retryable_transport_error(exc: Exception) -> bool:
    """Whether a transport failure can recover, excluding invalid requests and untrusted certificates."""
    if not isinstance(exc, httpx.TransportError) or isinstance(
        exc, (httpx.UnsupportedProtocol, httpx.LocalProtocolError)
    ):
        return False
    cause: BaseException | None = exc
    seen: set[int] = set()
    while cause is not None and id(cause) not in seen:
        if isinstance(cause, ssl.SSLCertVerificationError):
            return False
        seen.add(id(cause))
        cause = cause.__cause__ or cause.__context__
    return True


def _retry_wait(headers: Mapping[str, str] | None, attempt: int) -> float:
    """Seconds to wait before retry number `attempt` (from 1).

    A valid `Retry-After` header is honored in full, as Microsoft Graph requires. Without one, the wait doubles at
    each retry from `FALLBACK_RETRY_SECONDS`, up to `MAX_BACKOFF_SECONDS`, with full jitter and a one-second floor.
    """
    for key, value in (headers or {}).items():
        if key.lower() == "retry-after":
            try:
                return max(0.0, float(value))
            except ValueError:
                break
    upper_bound = min(FALLBACK_RETRY_SECONDS * 2 ** (attempt - 1), MAX_BACKOFF_SECONDS)
    return max(1.0, random.uniform(0, upper_bound))


def _parse_body(body: bytes | None, path: str) -> dict[str, Any]:
    """The JSON object of a Graph response body. Every request reads a list, so an empty body is an error."""
    if not body:
        msg = f"Microsoft Graph returned an empty body for {path}. {NO_RECORDS_NOTE}"
        raise MsgraphRequestError(msg, path=path)
    try:
        page = json.loads(body)
    except ValueError as exc:
        msg = f"Microsoft Graph returned a body that is not JSON for {path}."
        raise MsgraphRequestError(msg, path=path) from exc
    if not isinstance(page, dict):
        msg = f"Microsoft Graph returned a JSON {type(page).__name__} instead of an object for {path}."
        raise MsgraphRequestError(msg, path=path)
    return page


class MsgraphsyncModel(DiffSyncModelMixin, DiffSyncModel):
    """Base class of the models generated for the `msgraphsync` source.

    The adapter is read-only, so creating, updating or deleting through it is refused.
    """

    @classmethod
    def create(cls, adapter: Adapter, ids: dict[Any, Any], attrs: dict[Any, Any]) -> MsgraphsyncModel | None:
        msg = "The Microsoft Graph adapter is read-only: it cannot create objects in Microsoft Entra ID."
        raise NotImplementedError(msg)

    def update(self, attrs: dict[Any, Any]) -> MsgraphsyncModel | None:
        msg = "The Microsoft Graph adapter is read-only: it cannot update objects in Microsoft Entra ID."
        raise NotImplementedError(msg)

    def delete(self) -> MsgraphsyncModel | None:
        msg = "The Microsoft Graph adapter is read-only: it cannot delete objects in Microsoft Entra ID."
        raise NotImplementedError(msg)


@dataclass(frozen=True)
class CollectionPlan:
    """What one run reads for a collection.

    `select` is the `$select` list: `id`, the Graph properties that the `schema_mapping` entries read, then the
    extra properties of `settings.select`. `needs_members` is true when a groups entry maps `members` to a reference.
    """

    collection: Collection
    select: tuple[str, ...]
    path: str
    needs_members: bool = False


def build_request_plan(
    settings: MsgraphSettings,
    entries: Sequence[tuple[SchemaMappingModel, Collection]],
) -> dict[str, CollectionPlan]:
    """Return one `CollectionPlan` per collection that at least one `schema_mapping` entry reads.

    Entries that read the same collection share one read, so its `select` is the union of their properties, in
    the order the entries name them, without duplicates.
    """
    collections: dict[str, Collection] = {}
    selects: dict[str, list[str]] = {}
    members: dict[str, bool] = {}
    for entry, collection in entries:
        collections[collection.name] = collection
        _append_new(selects.setdefault(collection.name, ["id"]), _entry_properties(entry, collection))
        members[collection.name] = members.get(collection.name, False) or _maps_members(entry, collection)
    plan: dict[str, CollectionPlan] = {}
    for name, collection in collections.items():
        _append_new(selects[name], settings.select.get(collection.resource, ()))
        if collection.exclude_parent_groups:
            # Microsoft 365 groups cannot contain groups and refuse the group cast, so the check skips them.
            _append_new(selects[name], ["groupTypes"])
        path = f"/{collection.resource}"
        if collection.member_of:
            relationship = "transitiveMembers" if settings.membership == MEMBERSHIP_TRANSITIVE else "members"
            path = f"/groups/{collection.member_of}/{relationship}/microsoft.graph.user"
        plan[name] = CollectionPlan(
            collection=collection, select=tuple(selects[name]), path=path, needs_members=members[name]
        )
    return plan


def _append_new(names: list[str], new: Sequence[str]) -> None:
    for name in new:
        if name not in names:
            names.append(name)


def _entry_properties(entry: SchemaMappingModel, collection: Collection) -> list[str]:
    """Top-level Graph properties that one entry reads through its filters, transforms and field mappings.

    Filters run before the transforms, so every property a filter reads is selected. Each transform reads the
    variables of its expression; a variable that an earlier transform of the entry writes is not a Graph property.
    A field mapping, with or without a `reference`, reads a Graph property unless a transform writes that key.
    `members` on groups is not a Graph property: the adapter adds it to the group records.
    """
    synthetic = {MEMBERS_KEY} if collection.resource == GROUPS else set()
    filter_reads = [_top(filter_map.field) for filter_map in entry.filters or []]
    transform_reads: list[str] = []
    written: set[str] = set()
    for transform in entry.transforms or []:
        transform_reads += [name for name in _expression_variables(entry, transform.expression) if name not in written]
        written.add(_top(transform.field))
    field_reads = [_top(field_map.mapping) for field_map in entry.fields if field_map.mapping]
    for filter_map in entry.filters or []:
        if _top(filter_map.field) in written - set(transform_reads):
            log.warning(
                "filter reads a key that a transform writes",
                entry=entry.name,
                filter_field=filter_map.field,
                detail=(
                    "filters run before the transforms, so the filter reads the Graph property of that name, not "
                    "the transform output. Graph refuses the read if no such property exists."
                ),
            )
    tops = [top for top in field_reads if top not in written] + filter_reads + transform_reads
    return [top for top in tops if top not in synthetic]


def _top(path: str) -> str:
    return path.split(".", 1)[0]


def _expression_variables(entry: SchemaMappingModel, expression: str) -> list[str]:
    """Top-level variables that a transform expression reads, sorted. Jinja globals such as `range` are left out."""
    try:
        names = jinja2_meta.find_undeclared_variables(_JINJA_ENV.parse(expression))
    except TemplateSyntaxError as exc:
        msg = f"schema_mapping '{entry.name}': the transform expression {expression!r} is not valid Jinja: {exc}"
        raise MsgraphConfigError(msg) from exc
    return sorted(name for name in names if name not in _JINJA_ENV.globals)


def _maps_members(entry: SchemaMappingModel, collection: Collection) -> bool:
    return collection.resource == GROUPS and any(
        field_map.mapping == MEMBERS_KEY and field_map.reference for field_map in entry.fields
    )


def _check_members_reference(entry: SchemaMappingModel, collection: Collection) -> None:
    """Refuse a groups field that maps `members` without a `reference`: member IDs only make sense as references."""
    if collection.resource != GROUPS:
        return
    for field_map in entry.fields:
        if field_map.mapping == MEMBERS_KEY and not field_map.reference:
            msg = (
                f"schema_mapping '{entry.name}', field '{field_map.name}': 'mapping: {MEMBERS_KEY}' holds the IDs "
                "of the group's user members and needs a 'reference' to the kind that loads those users."
            )
            raise MsgraphConfigError(msg)


def _passing_any_entry(entries: Sequence[SchemaMappingModel], groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The groups that pass the filters of at least one of these entries.

    Filters run before the members are known, so a filter on `members` would see none: if an entry filters on
    `members`, or has no filters, every group passes.
    """
    filter_sets = [entry.filters or [] for entry in entries]
    for filters in filter_sets:
        if not filters or any(_top(filter_map.field) == MEMBERS_KEY for filter_map in filters):
            return groups
    return [group for group in groups if any(MsgraphsyncModel.apply_filters(group, filters) for filters in filter_sets)]


def _peer_ids(value: Any, index: Mapping[str, str]) -> tuple[list[str], int]:
    """Resolve Graph IDs to the unique IDs of loaded objects: sorted unique IDs found, and the count not found."""
    if value is None:
        graph_ids: list[Any] = []
    elif isinstance(value, (list, tuple, set)):
        graph_ids = list(value)
    else:
        graph_ids = [value]
    found: set[str] = set()
    missing = 0
    for graph_id in graph_ids:
        unique_id = index.get(str(graph_id))
        if unique_id is None:
            missing += 1
        else:
            found.add(unique_id)
    return sorted(found), missing


class MsgraphsyncAdapter(DiffSyncMixin, Adapter):
    """Load users and groups from Microsoft Entra ID. Source only: it reads Graph through GET requests and GET-only batches.

    Each `schema_mapping` entry names a collection in `mapping` (`users`, `groups` or a name defined in
    `settings.collections`). On the first `model_loader` call, the adapter reads every planned collection once and
    keeps the records for the rest of the run.
    """

    type = "Msgraphsync"

    def __init__(
        self,
        target: str,
        adapter: SyncAdapter,
        config: SyncConfig,
        *args: Any,
        transport: httpx.AsyncBaseTransport | None = None,
        credential: Any | None = None,
        **kwargs: Any,
    ) -> None:
        if target != "source":
            msg = (
                f"The Microsoft Graph adapter can only be the source of a sync, but it is configured as the {target}. "
                "Move 'msgraphsync' to the 'source' block of the configuration."
            )
            raise MsgraphConfigError(msg)
        super().__init__(*args, **kwargs)
        self.target = target
        self.config = config
        self.settings = MsgraphSettings.from_settings(adapter.settings)
        # `transport` and `credential` let tests replace Microsoft Graph and Azure; both are None in a real run.
        self._transport = transport
        self._credential = credential
        self._entries: list[tuple[SchemaMappingModel, Collection]] = []
        for entry in config.schema_mapping:
            if entry.mapping:
                collection = self._resolve_entry_collection(entry.name, entry.mapping)
                _check_members_reference(entry, collection)
                self._entries.append((entry, collection))
        self.request_plan = build_request_plan(self.settings, self._entries)
        self._records_by_collection: dict[str, list[dict[str, Any]]] | None = None

    def _resolve_entry_collection(self, entry_name: str, collection_name: str) -> Collection:
        try:
            return self.settings.resolve_collection(collection_name)
        except MsgraphConfigError as exc:
            msg = f"schema_mapping '{entry_name}': {exc}"
            raise MsgraphConfigError(msg) from exc

    @staticmethod
    def _run(coro: Coroutine[Any, Any, T]) -> T:
        """Run a coroutine to completion from synchronous code.

        `asyncio.run` cannot start while an event loop runs in this thread (for example when the sync is started
        from a notebook or an async application), so the coroutine then runs in a new loop in a worker thread.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)

        def run_in_new_loop() -> T:
            return asyncio.run(coro)

        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(run_in_new_loop).result()

    async def _read_all(self) -> dict[str, list[dict[str, Any]]]:
        """Read every planned collection with one Graph client and return the records by collection name."""
        records: dict[str, list[dict[str, Any]]] = {}
        async with MsgraphClient(self.settings, transport=self._transport, credential=self._credential) as graph:
            for name, plan in self.request_plan.items():
                requests_before, retries_before = graph.requests, graph.retries
                member_requests_before = graph.member_requests
                batches_before = graph.batch_calls
                expand = (
                    plan.needs_members
                    and self.settings.membership == MEMBERSHIP_DIRECT
                    and not plan.collection.advanced_query
                )
                records[name] = await graph.list_collection(plan.collection, plan.select, expand_members=expand)
                parent_groups = 0
                if plan.collection.exclude_parent_groups:
                    records[name], parent_groups = await self._exclude_parent_groups(
                        graph, name, records[name], expanded=expand
                    )
                full_groups = 0
                if plan.needs_members:
                    groups = self._groups_needing_members(name, records[name])
                    full_groups = await self._add_members(graph, groups, expanded=expand)
                log.info(
                    "collection read",
                    collection=name,
                    resource=plan.collection.resource,
                    path=plan.path,
                    records=len(records[name]),
                    parent_groups_excluded=parent_groups,
                    requests=graph.requests - requests_before,
                    member_requests=graph.member_requests - member_requests_before,
                    groups_read_in_full=full_groups,
                    batch_calls=graph.batch_calls - batches_before,
                    retries=graph.retries - retries_before,
                )
            log.info(
                "graph reads finished",
                collections=len(records),
                member_requests=graph.member_requests,
                requests=graph.requests,
                retries=graph.retries,
            )
        return records

    def _groups_needing_members(self, collection_name: str, groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The groups that pass the filters of at least one entry that maps `members` from this collection.

        Filters run before the members are known, so a filter on `members` would see none: if an entry filters on
        `members`, or maps `members` without filters, every group needs its members.
        """
        entries = [
            entry
            for entry, collection in self._entries
            if collection.name == collection_name and _maps_members(entry, collection)
        ]
        return _passing_any_entry(entries, groups)

    async def _exclude_parent_groups(
        self, graph: MsgraphClient, collection_name: str, groups: list[dict[str, Any]], *, expanded: bool
    ) -> tuple[list[dict[str, Any]], int]:
        """Remove the groups that have at least one group as a direct member; return the rest and the count removed.

        A complete expansion (fewer than `EXPANDED_MEMBER_LIMIT` items) shows the member types, so it needs no
        request; so does an expansion that already lists a group. Microsoft 365 groups cannot contain groups, so
        they need no request either. Every other group that passes the filters of an entry naming this collection
        gets one batched check. Groups that no entry keeps are not checked: no entry syncs them. A group that Graph
        no longer finds is also removed, with a warning. Groups without an `id` stay; the conversion to a model
        refuses them later.
        """
        entries = [entry for entry, collection in self._entries if collection.name == collection_name]
        parents: set[str] = set()
        to_check: list[str] = []
        for group in _passing_any_entry(entries, groups):
            group_id = group.get("id")
            group_types = group.get("groupTypes")
            if not group_id or (isinstance(group_types, list) and UNIFIED_GROUP_TYPE in group_types):
                continue
            members = group.get(MEMBERS_KEY) if expanded else None
            if isinstance(members, list) and all(isinstance(member, dict) for member in members):
                if any(member.get("@odata.type") == GROUP_ODATA_TYPE for member in members):
                    parents.add(str(group_id))
                    continue
                if len(members) < EXPANDED_MEMBER_LIMIT:
                    continue
            to_check.append(str(group_id))
        checked_parents, not_found = await graph.groups_with_group_members(to_check)
        parents |= checked_parents
        if not_found:
            log.warning(
                "groups not found during the parent group check were left out",
                collection=collection_name,
                groups=len(not_found),
            )
        removed = parents | not_found
        kept = [group for group in groups if not group.get("id") or str(group["id"]) not in removed]
        return kept, len([group for group in groups if group.get("id") and str(group["id"]) in parents])

    async def _add_members(self, graph: MsgraphClient, groups: list[dict[str, Any]], *, expanded: bool = False) -> int:
        """Store the sorted user member IDs of every group under `members`.

        Direct reads use expansion unless it may be truncated, then batched full reads. Transitive reads include
        nested groups, reading at most `MEMBER_CONCURRENCY` groups at once. Return the number of groups read in full.
        Groups without an `id` are left alone; the conversion to a model refuses them later with an
        `MsgraphConfigError` that names the entry. When one read fails, the other reads are cancelled and awaited
        before the error propagates, so none of them still uses the Graph client after it closes.
        """
        transitive = self.settings.membership == MEMBERSHIP_TRANSITIVE
        with_id = [group for group in groups if group.get("id")]
        if not transitive:
            full = []
            for group in with_id:
                if not expanded:
                    full.append(group)
                    continue
                members = group.get(MEMBERS_KEY)
                if not isinstance(members, list) or any(not isinstance(member, dict) for member in members):
                    msg = "Microsoft Graph returned a group without a valid expanded 'members' list."
                    raise MsgraphRequestError(msg)
                if len(members) >= EXPANDED_MEMBER_LIMIT:
                    full.append(group)
                else:
                    group[MEMBERS_KEY] = sorted(
                        {
                            str(member["id"])
                            for member in members
                            if member.get("@odata.type") == USER_ODATA_TYPE and member.get("id") is not None
                        }
                    )
            ids = await graph.batched_user_member_ids([str(group["id"]) for group in full])
            for group in full:
                group[MEMBERS_KEY] = ids[str(group["id"])]
            return len(full)
        semaphore = asyncio.Semaphore(MEMBER_CONCURRENCY)

        async def read(group: dict[str, Any]) -> list[str]:
            async with semaphore:
                return await graph.user_member_ids(str(group["id"]), transitive=transitive)

        tasks = [asyncio.create_task(read(group)) for group in with_id]
        try:
            member_ids = await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        for group, ids in zip(with_id, member_ids, strict=True):
            group[MEMBERS_KEY] = ids
        return len(with_id)

    def _records(self) -> dict[str, list[dict[str, Any]]]:
        """The records of every planned collection, read from Graph on the first call of the run."""
        if self._records_by_collection is None:
            self._records_by_collection = self._run(self._read_all())
        return self._records_by_collection

    def model_loader(self, model_name: str, model: builtins.type[MsgraphsyncModel]) -> None:
        """Load the objects of one kind from the records of the collection its `schema_mapping` entry reads."""
        for entry, collection in self._entries:
            if entry.name != model_name:
                continue
            source = self._records()[collection.name]
            # `transform_records` writes into the record dicts. Copies keep entries that share a collection apart.
            records = model.filter_records(records=[dict(record) for record in source], schema_mapping=entry)
            records = model.transform_records(records=records, schema_mapping=entry)
            peers = self._peer_indexes(entry)
            dropped: Counter[str] = Counter()
            for record in records:
                self.add(model(**self.record_to_diffsync(record, entry, model, peers=peers, dropped=dropped)))
            log.info("kind loaded", kind=model_name, collection=collection.name, loaded=len(records), read=len(source))
            for field_name, count in sorted(dropped.items()):
                log.warning(
                    "references to objects that are not loaded were dropped",
                    kind=model_name,
                    field=field_name,
                    dropped=count,
                )

    def _peer_indexes(self, entry: SchemaMappingModel) -> dict[str, dict[str, str]]:
        """Graph ID to unique ID of the loaded objects of every kind that the entry references.

        Built once per `model_loader` call, so resolving references does not scan the store for every record.
        """
        indexes: dict[str, dict[str, str]] = {}
        for field_map in entry.fields:
            reference = field_map.reference
            if not field_map.mapping or not reference or reference in indexes:
                continue
            index: dict[str, str] = {}
            for obj in self.store.get_all(model=reference):
                local_id = getattr(obj, "local_id", None)
                if local_id is not None:
                    index[str(local_id)] = obj.get_unique_id()
            indexes[reference] = index
        return indexes

    def record_to_diffsync(
        self,
        record: dict[str, Any],
        mapping: SchemaMappingModel,
        model: builtins.type[MsgraphsyncModel],
        *,
        peers: Mapping[str, Mapping[str, str]],
        dropped: Counter[str],
    ) -> dict[str, Any]:
        """Turn one Graph record into the fields of a DiffSync model.

        `peers` maps each referenced kind to its Graph ID index, built by `_peer_indexes`. References to objects
        that are not loaded are left out and counted per field in `dropped`.
        """
        local_id = record.get("id")
        if not local_id:
            msg = (
                f"schema_mapping '{mapping.name}': a Microsoft Graph record has no 'id'. "
                "Check that no transform of this entry sets 'id'."
            )
            raise MsgraphConfigError(msg)
        data: dict[str, Any] = {"local_id": str(local_id)}
        for field_map in mapping.fields:
            if field_map.static is not None:
                data[field_map.name] = field_map.static
            elif field_map.mapping and field_map.reference:
                found, missing = _peer_ids(get_value(record, field_map.mapping), peers.get(field_map.reference, {}))
                if missing:
                    dropped[field_map.name] += missing
                if model.is_list(name=field_map.name):
                    data[field_map.name] = found
                elif len(found) > 1:
                    msg = (
                        f"schema_mapping '{mapping.name}', field '{field_map.name}': the Graph property "
                        f"'{field_map.mapping}' resolves to {len(found)} loaded '{field_map.reference}' objects, "
                        "but the relationship holds one peer. Map a property that holds one ID, or use a "
                        "relationship that holds many peers."
                    )
                    raise MsgraphConfigError(msg)
                elif found:
                    data[field_map.name] = found[0]
            elif field_map.mapping:
                value = get_value(record, field_map.mapping)
                if isinstance(value, list) and not model.is_list(name=field_map.name):
                    msg = (
                        f"schema_mapping '{mapping.name}', field '{field_map.name}': the Graph property "
                        f"'{field_map.mapping}' is a list, but the attribute holds one value. "
                        "Turn the list into one value with a transform of this entry and map the transformed key."
                    )
                    raise MsgraphConfigError(msg)
                if value is not None:
                    data[field_map.name] = value
        return data
