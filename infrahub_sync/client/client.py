# pylint: disable=too-many-lines  # one method per Sync API operation
"""Synchronous client for the Sync HTTP API."""

from __future__ import annotations

import os
import re
from datetime import datetime
from hashlib import sha256
from math import isfinite
from time import monotonic, sleep
from typing import TYPE_CHECKING, Any, Literal, Self, TypeVar, cast
from urllib.parse import quote
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from infrahub_sync.account_roles import Permission, Role

from .errors import (
    APIError,
    ClientInputError,
    ClientTimeoutError,
    CompatibilityError,
    ConfigsAPIError,
    DestinationCheckFailedError,
    DestinationCheckPendingError,
    NotSyncAPIError,
    ProtocolError,
    RefusedCredential,
    RefusedFinding,
    RunTerminalError,
    RunWaitTimeoutError,
    TransportError,
)
from .models import (
    ACCOUNT_NAME_PATTERN,
    ADAPTER_NAME_PATTERN,
    ADAPTER_VERSION_PATTERN,
    CREDENTIAL_NAME_PATTERN,
    LOG_STAGES,
    MAX_LIMIT,
    MAX_LOG_LIMIT,
    MAX_REPORT_LIMIT,
    MIN_LIMIT,
    REASON_MAX_LENGTH,
    AccountResource,
    AdapterActionResource,
    AdapterDetailResource,
    AdapterHistoryPage,
    AdapterPage,
    AdapterResource,
    AdapterSourceInstallRequest,
    AdapterSourceItemResource,
    AdapterSourceListResource,
    AdapterVersionDetailResource,
    AdapterVersionResource,
    ApplyRunRequest,
    ArtifactContent,
    ArtifactListResource,
    CancelRunRequest,
    ChangeScheduleRequest,
    ConfigErrorEnvelope,
    ConfigMutationRequest,
    ConfigurationCheckRequest,
    ConfigurationCheckResource,
    ConfigurationPage,
    ConfigurationSummaryResource,
    ConfigurationVersionPage,
    ConfigurationVersionResource,
    ConfigurationVersionSummaryResource,
    CreatedAccountResource,
    CreatedTokenResource,
    CreateRunRequest,
    CreateScheduleRequest,
    CredentialPage,
    CredentialResource,
    DeletedAccountResource,
    DestinationCheckQueuedResource,
    DestinationCheckResource,
    ErrorEnvelope,
    EventPage,
    EventResource,
    HealthResource,
    ListPage,
    OrchestrationSummary,
    PlanReportPageResource,
    PlanResource,
    PrincipalResource,
    PublicRunResource,
    RegisteredConfigurationResource,
    RegisteredVersionResource,
    ResultsResource,
    ResumeRunRequest,
    RoleChangeRequest,
    RoleChangeResource,
    RoleDecisionRequest,
    RoleRequestPage,
    RoleRequestResource,
    RunLogPage,
    RunPage,
    RunResource,
    ScheduleActionRequest,
    SchedulePage,
    ScheduleResource,
    SessionResource,
    TokenResource,
    ValidationFindingResource,
    ValidationReportResource,
    VerifyRunRequest,
    VersionResource,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence
    from types import TracebackType

_Model = TypeVar("_Model", bound=BaseModel)
_Item = TypeVar("_Item")

_ROLE_REQUEST_ID = re.compile(r"req-[0-9a-f]{32}")
_ROLE_REQUEST_LIMIT = 100
_REQUEST_ID_ARG = "request_id"
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_CHECK_ID = re.compile(r"chk-[0-9a-f]{32}")
# How long `configs validate` and `configs check` wait for a destination check job (spec 036, FR-022).
DESTINATION_CHECK_WAIT_SECONDS = 120.0
_VALIDATE_CONFIG = "validate_config"
_CHECK_ID_ARG = "check_id"
_DESTINATION_ARG = "destination"
_CHECK_CONFIGURATION_OPERATION = "check_configuration"
_DIGEST = re.compile(r"sha-256=(?P<digest>[0-9a-f]{64})")
# 413 is the answer of the adapter registration to a file above the limit of the deployment.
_ERROR_STATUSES = frozenset({401, 403, 404, 409, 410, 413, 422, 503})
# 429 refuses a destination check of an account that has as many as it can have.
_CONFIG_ERROR_STATUSES = _ERROR_STATUSES | {400, 429}
_MAX_JSON_BYTES = 16 * 1024 * 1024
# Twice the size limit of a saved plan (`MAX_BUNDLE_BYTES` in `infrahub_sync/product_store/bundle.py`): the
# answer also writes the empty fields of each operation, which the saved plan omits.
_MAX_PLAN_JSON_BYTES = 256 * 1024 * 1024
# The health report's `status` that each HTTP status of `GET /health` must carry.
_HEALTH_STATUS_BY_CODE = {200: "healthy", 503: "unhealthy"}
_SERVICE_URL_ARG = "service_url"
_TOKEN_ARG = "token"
_TIMEOUT_ARG = "timeout"
# The Sync API fetches an adapter source and reads the package index during the install request, for at
# most 600 seconds together (contracts/http-api.md); the client waits for that answer with a margin for the store and the reply.
_INSTALL_REQUEST_TIMEOUT_SECONDS = 660.0
_OFFSET_ARG = "offset"
_LIMIT_ARG = "limit"
_BRANCH_ARG = "branch"
_EXPECTED_CHECKSUM_ARG = "expected_checksum"
# A saved plan's checksum: 64 lowercase hexadecimal characters.
_PLAN_CHECKSUM = re.compile(r"[0-9a-f]{64}")
_CURSOR_ARG = "cursor"
_NAME_ARG = "name"
_CONFIG_ID_ARG = "config_id"
_LIST_RUNS = "list_runs"
_LIST_EVENTS = "list_events"
_EVENT_TYPES_ARG = "event_types"
_RELATED_ARG = "related"
_LIST_CONFIGS = "list_configs"
_LIST_CONFIG_VERSIONS = "list_config_versions"
_REQUEST_ARG = "request"
_IDEMPOTENCY_KEY_ARG = "idempotency_key"
_GET_ARTIFACT = "get_artifact"
_CLOSE = "close"
_WAIT_FOR_RUN = "wait_for_run"
_POLL_INTERVAL_ARG = "poll_interval"
_WAIT_SECONDS_ARG = "wait_seconds"
_STAGE_ARG = "stage"
_LIST_SCHEDULES = "list_schedules"
_SCHEDULE_ID_ARG = "schedule_id"
_STATE_ARG = "state"
_OPERATION_ARG = "operation"
# The operations a schedule starts (`ScheduleOperation` in models.py).
_SCHEDULE_OPERATIONS = frozenset({"plan", "sync"})
# The settings that only a sync schedule has; a plan schedule refuses a request that names one.
_SCHEDULE_WRITE_SETTINGS = ("write_target", "write_when_left_out")
_TRIGGER_TYPE_ARG = "trigger_type"
# The trigger types a run records (`TriggerType` in models.py).
_TRIGGER_TYPES = frozenset({"manual", "scheduled"})
_PASSWORD_ARG = "password"
_CURRENT_PASSWORD_ARG = "current_password"
_NEW_PASSWORD_ARG = "new_password"
_REASON_ARG = "reason"
_STATE_ARG = "state"
_ADMINISTRATOR_ARG = "administrator"
_ROLES_ARG = "roles"
_DISABLED_ARG = "disabled"
_EXPIRES_AT_ARG = "expires_at"
_TOKEN_ID_ARG = "token_id"
_ACCOUNT_STATES = frozenset({"active", "disabled", "all"})
# The rule of an account name, as the Sync API applies it. A name that matches is safe in a URL path.
_ACCOUNT_NAME = re.compile(ACCOUNT_NAME_PATTERN)
_CREDENTIAL_NAME = re.compile(CREDENTIAL_NAME_PATTERN)
_DESCRIPTION_ARG = "description"
_LIST_CREDENTIALS = "list_credentials"
_ADAPTER_NAME = re.compile(ADAPTER_NAME_PATTERN)
_ADAPTER_VERSION = re.compile(ADAPTER_VERSION_PATTERN)
_LIST_ADAPTERS = "list_adapters"
_ADAPTER_HISTORY = "adapter_history"
_CHECK_ARG = "check"
_VERSION_ARG = "version"
# The refusal of a deletion while something current names the credential: its ``details`` hold two lists.
_CREDENTIAL_IN_USE = (409, "credential-in-use")
# The value a client built by `SyncClient.without_token` holds in place of a token. It is never sent.
_NO_TOKEN = "-"


def _text_list(details: Mapping[str, object] | None, field: str) -> tuple[str, ...]:
    """Return one list of texts of the ``details`` of a refusal.

    Raises:
        ValueError: the details hold no such list, or an item is not a text.
    """
    items = None if details is None else details.get(field)
    if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
        raise ValueError
    return tuple(cast("list[str]", items))


class _RefusedCredentialEntry(BaseModel):
    """One entry of ``details.credentials`` of a refused registration; any other shape is refused."""

    model_config = ConfigDict(extra="ignore", strict=True)

    block: Literal["source", "destination"]
    name: str
    code: Literal["credential-not-found", "credential-field-missing", "credential-method-unknown"]
    fields: tuple[str, ...]

    @field_validator("fields", mode="before")
    @classmethod
    def _fields_from_a_list(cls, value: object) -> object:
        # JSON has no tuple, and strict mode takes no list for one.
        return tuple(value) if isinstance(value, list) else value


class _RefusedCredentialDetails(BaseModel):
    """The ``details`` of a refused registration: ``credentials`` is absent or a list of entries."""

    model_config = ConfigDict(extra="ignore", strict=True)

    credentials: list[_RefusedCredentialEntry] = []


def _refused_credentials(details: Mapping[str, object] | None) -> tuple[RefusedCredential, ...]:
    """Return the stored credentials that the ``details`` of a refused registration name.

    An answer without ``details``, or whose details hold no ``credentials``, names none.

    Raises:
        ValidationError: ``credentials`` is not a list of entries with a known block, a name, a
            known code and a list of field names.
    """
    if details is None:
        return ()
    parsed = _RefusedCredentialDetails.model_validate(details)
    return tuple(RefusedCredential(item.block, item.name, item.code, item.fields) for item in parsed.credentials)


class _RefusedConfigurationDetails(BaseModel):
    """The ``details`` of a refused sync configuration: ``findings`` is absent or a list of validation findings."""

    model_config = ConfigDict(extra="ignore")

    findings: tuple[ValidationFindingResource, ...] = ()


def _refused_findings(details: Mapping[str, object] | None) -> tuple[RefusedFinding, ...]:
    """Return the findings that the ``details`` of a sync configuration refused by validation hold.

    An answer without ``details``, or whose details hold no ``findings``, has none.

    Raises:
        ValidationError: ``findings`` is not a list of findings with a code, a severity, a
            location and a message.
    """
    if details is None:
        return ()
    parsed = _RefusedConfigurationDetails.model_validate(details)
    return tuple(RefusedFinding(item.code, item.severity, item.location, item.message) for item in parsed.findings)


def _schedule_body(request: CreateScheduleRequest | ChangeScheduleRequest) -> dict[str, Any]:
    """Return the JSON body of a schedule create or change request.

    A plan schedule has no write settings, and the Sync API refuses a plan request whose body names
    one, even with its default or a null value (``schedule-plan-write-settings``). The body of a
    plan request therefore leaves out each write setting that the caller did not set. A change
    request that leaves out ``operation`` can change a plan schedule, and a null setting of a
    change keeps its value, so the body of a change also leaves out each write setting that is null.
    """
    body = request.model_dump(mode="json")
    for name in _SCHEDULE_WRITE_SETTINGS:
        left_out = name not in request.model_fields_set
        if (request.operation == "plan" and left_out) or (
            isinstance(request, ChangeScheduleRequest) and getattr(request, name) is None
        ):
            body.pop(name, None)
    return body


class SyncClient:  # pylint: disable=too-many-public-methods
    """One side-effect-free synchronous client for every shipped Sync API route."""

    def __init__(
        self,
        service_url: str,
        token: str,
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        url = self._service_url(service_url)
        if not isinstance(token, str) or not token:
            raise ClientInputError(_TOKEN_ARG)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not isfinite(timeout) or timeout <= 0:
            raise ClientInputError(_TIMEOUT_ARG)
        self._service = url
        self._http = httpx.Client(
            base_url=f"{url}/api",
            timeout=float(timeout),
            transport=transport,
            follow_redirects=False,
        )
        self._authorization: str | None = f"Bearer {token}"
        self._compatible = False

    @classmethod
    def without_token(
        cls,
        service_url: str,
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> SyncClient:
        """Build a client that holds no token: it can call `sign_in` and the routes that need no token.

        Every other call raises `ClientInputError("token")` before any request is sent.
        """
        client = cls(service_url, _NO_TOKEN, timeout=timeout, transport=transport)
        client._authorization = None
        return client

    @classmethod
    def from_environment(
        cls,
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> SyncClient:
        """Build a client from the documented URL and token environment settings."""
        return cls(
            os.environ.get("INFRAHUB_SYNC_API_URL", ""),
            os.environ.get("INFRAHUB_SYNC_API_TOKEN", ""),
            timeout=timeout,
            transport=transport,
        )

    @staticmethod
    def _service_url(value: object) -> str:
        if not isinstance(value, str):
            raise ClientInputError(_SERVICE_URL_ARG)
        try:
            url = httpx.URL(value)
        except Exception:  # noqa: BLE001 - all URL parser failures are one client-input refusal.
            raise ClientInputError(_SERVICE_URL_ARG) from None
        authority_invalid = url.scheme not in {"http", "https"} or not url.host
        carries_credentials = any((url.username, url.password, url.query, url.fragment))
        if authority_invalid or carries_credentials:
            raise ClientInputError(_SERVICE_URL_ARG)
        # The value is the Sync service's address; one trailing `api` path segment is the Sync
        # API's own prefix, which the client adds itself (ADR 0043, decision 4). The path stays
        # percent-encoded: decoding it would turn `%2F` into `/` and make `%3F` or `%23` invalid.
        # An empty `?` or `#` passes the check above and is dropped here, so the routes the client
        # adds never land in a query string or a fragment.
        path = url.raw_path.partition(b"?")[0].decode("ascii").rstrip("/")
        if path.endswith("/api"):
            path = path.removesuffix("/api").rstrip("/")
        return str(url.copy_with(raw_path=(path or "/").encode("ascii"), fragment=None)).rstrip("/")

    @property
    def service_url(self) -> str:
        """Return the Sync service's address, without the `/api` prefix the client adds."""
        return self._service

    def close(self) -> None:
        """Close the underlying HTTP transport."""

        try:
            self._http.close()
        except Exception:  # noqa: BLE001 - no injected transport exception crosses the public boundary.
            raise TransportError(_CLOSE) from None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    def get_version(self) -> VersionResource:
        """Return the unauthenticated server version declaration."""

        operation = "get_version"
        response = self._send(operation, "GET", "/version", authenticated=False)
        self._require_json(response, operation)
        if response.status_code == 404 and not self._is_error_envelope(response, operation):
            # A route that does not exist on a Sync API: an older service without `/api`, or
            # another application at this address.
            raise self._not_sync_api(response, operation)
        if response.status_code != 200:
            raise self._compatibility_error(response)
        try:
            return VersionResource.model_validate(self._json(response, "get_version"))
        except (ValidationError, ProtocolError):
            raise self._compatibility_error(response) from None

    def get_health(self) -> HealthResource:
        """Return the unauthenticated health report of the Sync API's components and workers.

        A ``200`` answer that carries a ``healthy`` report, or a ``503`` answer that carries an
        ``unhealthy`` report, returns it. A ``503`` that carries the error envelope instead raises
        ``APIError``. Any other answer, including a report whose ``status`` does not match the
        HTTP status, raises ``ProtocolError``.
        """

        operation = "get_health"
        response = self._send(operation, "GET", "/health", authenticated=False)
        self._require_json(response, operation)
        if response.status_code not in _HEALTH_STATUS_BY_CODE:
            raise ProtocolError(operation, response.status_code)
        payload = self._json(response, operation)
        try:
            report = HealthResource.model_validate(payload)
        except (ValidationError, TypeError, ValueError):
            report = None
        if report is not None:
            if report.status != _HEALTH_STATUS_BY_CODE[response.status_code]:
                raise ProtocolError(operation, response.status_code)
            return report
        if response.status_code != 503:
            raise ProtocolError(operation, response.status_code)
        try:
            error = self._parse_api_error(payload, response.status_code, config_route=False)
        except (ValidationError, KeyError, TypeError, ValueError):
            raise ProtocolError(operation, response.status_code) from None
        raise error

    def register_config(self, request: ConfigMutationRequest, idempotency_key: str) -> RegisteredConfigurationResource:
        """Register a sync configuration idempotently."""

        return self._request_model(
            "register_config",
            "POST",
            "/configs",
            model=RegisteredConfigurationResource,
            success={201},
            body=request,
            idempotency_key=idempotency_key,
            config_route=True,
        )

    def create_config_version(
        self, config_id: str, request: ConfigMutationRequest, idempotency_key: str
    ) -> RegisteredVersionResource:
        """Create or retrieve an identical configuration version idempotently."""

        config_id = self._identifier(config_id, "config_id")
        return self._request_model(
            "create_config_version",
            "POST",
            f"/configs/{config_id}/versions",
            model=RegisteredVersionResource,
            success={200, 201},
            body=request,
            idempotency_key=idempotency_key,
            config_route=True,
        )

    def list_configs(
        self, name: str | None = None, limit: int | None = None, cursor: str | None = None
    ) -> ConfigurationPage:
        """Return one page of configurations, newest first, optionally only those named ``name``."""

        params = self._page_params(limit, cursor)
        if name is not None:
            if not isinstance(name, str) or not name:
                raise ClientInputError(_NAME_ARG)
            params = {_NAME_ARG: name, **params}
        return self._request_model(
            _LIST_CONFIGS,
            "GET",
            "/configs",
            model=ConfigurationPage,
            success={200},
            params=params,
            config_route=True,
        )

    def iter_configs(self, name: str | None = None, limit: int | None = None) -> Iterator[ConfigurationSummaryResource]:
        """Yield every configuration, newest first, reading pages until ``next_cursor`` is null."""

        return self._iterate(_LIST_CONFIGS, self.list_configs, name=name, limit=limit)

    def get_config(self, config_id: str) -> ConfigurationSummaryResource:
        """Return one registered configuration summary."""

        config_id = self._identifier(config_id, "config_id")
        return self._request_model(
            "get_config",
            "GET",
            f"/configs/{config_id}",
            model=ConfigurationSummaryResource,
            success={200},
            config_route=True,
        )

    def list_config_versions(
        self, config_id: str, limit: int | None = None, cursor: str | None = None
    ) -> ConfigurationVersionPage:
        """Return one page of a configuration's version summaries, newest version first."""

        config_id = self._identifier(config_id, _CONFIG_ID_ARG)
        return self._request_model(
            _LIST_CONFIG_VERSIONS,
            "GET",
            f"/configs/{config_id}/versions",
            model=ConfigurationVersionPage,
            success={200},
            params=self._page_params(limit, cursor),
            config_route=True,
        )

    def iter_config_versions(
        self, config_id: str, limit: int | None = None
    ) -> Iterator[ConfigurationVersionSummaryResource]:
        """Yield every version summary of one configuration, newest version first."""

        return self._iterate(_LIST_CONFIG_VERSIONS, self.list_config_versions, config_id=config_id, limit=limit)

    def get_config_version(self, config_id: str, registry_version: int) -> ConfigurationVersionResource:
        """Return one immutable registered configuration version."""

        config_id = self._identifier(config_id, "config_id")
        version = self._positive_integer(registry_version, "registry_version")
        return self._request_model(
            "get_config_version",
            "GET",
            f"/configs/{config_id}/versions/{version}",
            model=ConfigurationVersionResource,
            success={200},
            config_route=True,
        )

    def validate_config(  # pylint: disable=too-many-arguments
        self,
        config_id: str,
        registry_version: int,
        *,
        offset: int = 0,
        limit: int = 256,
        branch: str | None = None,
        destination: bool = False,
        wait_seconds: float = DESTINATION_CHECK_WAIT_SECONDS,
    ) -> ValidationReportResource:
        """Validate a configuration version and return one findings page.

        With ``branch`` (an Infrahub branch) or ``destination``, the destination checks run in a
        destination check job of a sync worker (spec 036, FR-022): the method queues the job, waits up
        to ``wait_seconds`` for it, and returns its result, the same page that the synchronous check
        returned. The calling account needs permission to manage configurations.

        Raises:
            APIError: the Sync API refused the request, with the code ``destination-check-limit`` when the
                account already has as many destination checks that have not ended as it can have. The
                method does not send the request again.
            DestinationCheckPendingError: the job did not end before the wait ended.
            DestinationCheckFailedError: the job ended without a result.
        """
        if branch is None and not self._destination_flag(destination):
            config_id = self._identifier(config_id, "config_id")
            version = self._positive_integer(registry_version, "registry_version")
            return self._request_model(
                "validate_config",
                "POST",
                f"/configs/{config_id}/versions/{version}/validate",
                model=ValidationReportResource,
                success={200},
                params=self._validation_params(offset, limit, None),
                config_route=True,
            )
        # Refused before the check starts, so a wait that cannot be used queues no job.
        self._positive_duration(wait_seconds, _WAIT_SECONDS_ARG)
        queued = self.start_config_check(
            config_id, registry_version, offset=offset, limit=limit, branch=branch, destination=destination
        )
        result = self._finished_check(queued.check_id, wait_seconds).version_check
        if result is None:
            raise ProtocolError(_VALIDATE_CONFIG)
        return result

    def check_configuration(  # pylint: disable=too-many-arguments
        self,
        request: ConfigurationCheckRequest,
        *,
        offset: int = 0,
        limit: int = 256,
        branch: str | None = None,
        destination: bool = False,
        wait_seconds: float = DESTINATION_CHECK_WAIT_SECONDS,
    ) -> ConfigurationCheckResource:
        """Validate a sync configuration without registering it and return one findings page.

        The service stores nothing but the job of a destination check. With ``branch`` or
        ``destination``, the method queues a destination check job and waits for its result, as
        :meth:`validate_config` does; ``destination_read`` in the result says whether the read
        succeeded. The calling account needs permission to manage configurations.

        Raises:
            APIError: the Sync API refused the request, with the code ``destination-check-limit`` when the
                account already has as many destination checks that have not ended as it can have. The
                method does not send the request again.
            DestinationCheckPendingError: the job did not end before the wait ended.
            DestinationCheckFailedError: the job ended without a result.
        """
        if branch is None and not self._destination_flag(destination):
            return self._request_model(
                "check_configuration",
                "POST",
                "/configs/validate",
                model=ConfigurationCheckResource,
                success={200},
                body=request,
                params=self._validation_params(offset, limit, None),
                config_route=True,
            )
        self._positive_duration(wait_seconds, _WAIT_SECONDS_ARG)
        queued = self.start_configuration_check(
            request, offset=offset, limit=limit, branch=branch, destination=destination
        )
        result = self._finished_check(queued.check_id, wait_seconds).configuration_check
        if result is None:
            raise ProtocolError(_CHECK_CONFIGURATION_OPERATION)
        return result

    def start_config_check(  # pylint: disable=too-many-arguments
        self,
        config_id: str,
        registry_version: int,
        *,
        offset: int = 0,
        limit: int = 256,
        branch: str | None = None,
        destination: bool = False,
    ) -> DestinationCheckQueuedResource:
        """Queue the destination check job of a configuration version, and return the job (spec 036, FR-022).

        The answer holds the findings of the checks that read no destination.
        """
        config_id = self._identifier(config_id, "config_id")
        version = self._positive_integer(registry_version, "registry_version")
        return self._request_model(
            "validate_config",
            "POST",
            f"/configs/{config_id}/versions/{version}/validate",
            model=DestinationCheckQueuedResource,
            success={202},
            params=self._check_params(offset, limit, branch, destination),
            config_route=True,
        )

    def start_configuration_check(
        self,
        request: ConfigurationCheckRequest,
        *,
        offset: int = 0,
        limit: int = 256,
        branch: str | None = None,
        destination: bool = False,
    ) -> DestinationCheckQueuedResource:
        """Queue the destination check job of a sync configuration that is not registered, and return the job."""
        return self._request_model(
            "check_configuration",
            "POST",
            "/configs/validate",
            model=DestinationCheckQueuedResource,
            success={202},
            body=request,
            params=self._check_params(offset, limit, branch, destination),
            config_route=True,
        )

    def read_destination_check(
        self, check_id: str, *, offset: int | None = None, limit: int | None = None
    ) -> DestinationCheckResource:
        """Return the state of a destination check job, and its result when it is done (spec 036, FR-022).

        ``offset`` and ``limit`` page the findings of the result; without them, the result is paged as
        the request that queued the check asked.
        """
        if not isinstance(check_id, str) or not _CHECK_ID.fullmatch(check_id):
            raise ClientInputError(_CHECK_ID_ARG)
        params: dict[str, str | int] = {}
        if offset is not None:
            self._offset(offset)
            params["offset"] = offset
        if limit is not None:
            if type(limit) is not int or not 1 <= limit <= 256:  # pylint: disable=unidiomatic-typecheck
                raise ClientInputError(_LIMIT_ARG)
            params["limit"] = limit
        return self._request_model(
            "read_destination_check",
            "GET",
            f"/configs/checks/{check_id}",
            model=DestinationCheckResource,
            success={200},
            params=params or None,
        )

    def wait_for_destination_check(
        self, check_id: str, *, wait_seconds: float = DESTINATION_CHECK_WAIT_SECONDS, poll_interval: float = 1.0
    ) -> DestinationCheckResource:
        """Read a destination check job until it is ``done`` or ``failed``, or until ``wait_seconds`` pass.

        Returns the last state read: ``queued`` or ``running`` when the wait ended first.
        """
        self._positive_duration(wait_seconds, _TIMEOUT_ARG)
        self._positive_duration(poll_interval, _POLL_INTERVAL_ARG)
        deadline = monotonic() + wait_seconds
        latest = self.read_destination_check(check_id)
        while latest.state in {"queued", "running"}:
            remaining = deadline - monotonic()
            if remaining <= 0:
                return latest
            sleep(min(poll_interval, remaining))
            latest = self.read_destination_check(check_id)
        return latest

    def _finished_check(self, check_id: str, wait_seconds: float) -> DestinationCheckResource:
        """Wait for a destination check job and return it when it is done.

        Raises:
            DestinationCheckPendingError: the job did not end before the wait ended.
            DestinationCheckFailedError: the job ended without a result.
        """
        latest = self.wait_for_destination_check(check_id, wait_seconds=wait_seconds)
        if latest.state == "failed":
            raise DestinationCheckFailedError(
                check_id, failure=latest.failure or "internal_error", detail=latest.message
            )
        if latest.state != "done":
            raise DestinationCheckPendingError(check_id, state=latest.state, worker_seen=latest.worker_seen)
        return latest

    @staticmethod
    def _destination_flag(destination: object) -> bool:
        """Return ``destination``, refusing a value that is not a boolean (a string such as "false" is truthy)."""
        if not isinstance(destination, bool):
            raise ClientInputError(_DESTINATION_ARG)
        return destination

    @classmethod
    def _check_params(cls, offset: int, limit: int, branch: str | None, destination: bool) -> dict[str, str | int]:
        """Return the query parameters of a validation that asks for destination checks."""
        if branch is None and not cls._destination_flag(destination):
            raise ClientInputError(_DESTINATION_ARG)
        params = cls._validation_params(offset, limit, branch)
        if destination:
            params["destination"] = "true"
        return params

    def create_run(self, request: CreateRunRequest, idempotency_key: str) -> RunResource:
        """Create a plan or synchronization run idempotently."""

        return self._request_model(
            "create_run",
            "POST",
            "/runs",
            model=RunResource,
            success={202},
            body=request,
            idempotency_key=idempotency_key,
        )

    def plan(self, request: CreateRunRequest, idempotency_key: str) -> RunResource:
        """Create a read-only plan run idempotently."""

        if request.operation != "plan" or request.confirm_writes:
            raise ClientInputError(_REQUEST_ARG)
        return self.create_run(request, idempotency_key)

    def sync(self, request: CreateRunRequest, idempotency_key: str) -> RunResource:
        """Create a confirmed synchronization run idempotently."""

        if request.operation != "sync" or not request.confirm_writes:
            raise ClientInputError(_REQUEST_ARG)
        return self.create_run(request, idempotency_key)

    def list_runs(  # pylint: disable=too-many-arguments
        self,
        config_id: str | None = None,
        registry_version: int | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        *,
        trigger_type: str | None = None,
        schedule_id: str | None = None,
    ) -> RunPage:
        """Return one page of runs, newest first.

        The filters are optional and every given one must match: one configuration or version,
        the trigger type (``manual`` or ``scheduled``), or the schedule that started the run.
        """

        params: dict[str, str | int] = {}
        if config_id is not None:
            params[_CONFIG_ID_ARG] = self._identifier(config_id, _CONFIG_ID_ARG)
        if registry_version is not None:
            params["registry_version"] = self._positive_integer(registry_version, "registry_version")
        if trigger_type is not None:
            if not isinstance(trigger_type, str) or trigger_type not in _TRIGGER_TYPES:
                raise ClientInputError(_TRIGGER_TYPE_ARG)
            params[_TRIGGER_TYPE_ARG] = trigger_type
        if schedule_id is not None:
            params[_SCHEDULE_ID_ARG] = self._identifier(schedule_id, _SCHEDULE_ID_ARG)
        params.update(self._page_params(limit, cursor))
        return self._request_model(_LIST_RUNS, "GET", "/runs", model=RunPage, success={200}, params=params)

    def iter_runs(
        self,
        config_id: str | None = None,
        registry_version: int | None = None,
        limit: int | None = None,
        *,
        trigger_type: str | None = None,
        schedule_id: str | None = None,
    ) -> Iterator[PublicRunResource]:
        """Yield every run that matches the filters, newest first, reading pages until ``next_cursor`` is null."""

        return self._iterate(
            _LIST_RUNS,
            self.list_runs,
            config_id=config_id,
            registry_version=registry_version,
            limit=limit,
            trigger_type=trigger_type,
            schedule_id=schedule_id,
        )

    def create_schedule(self, request: CreateScheduleRequest, idempotency_key: str) -> ScheduleResource:
        """Create a schedule that starts a ``sync`` run of one configuration version on a cron cadence.

        The Sync API validates the cron expression and the time zone. A ``503
        orchestration-unavailable`` refusal means the schedule is stored but starts no run until
        the Sync API hands it to the task manager.
        """

        return self._request_model(
            "create_schedule",
            "POST",
            "/schedules",
            model=ScheduleResource,
            success={201},
            body=_schedule_body(request),
            idempotency_key=idempotency_key,
        )

    def list_schedules(  # pylint: disable=too-many-arguments
        self,
        config_id: str | None = None,
        state: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        operation: str | None = None,
    ) -> SchedulePage:
        """Return one page of schedules, newest first; without ``state``, deleted schedules are left out.

        ``operation`` keeps the ``plan`` or the ``sync`` schedules only. Without it, the Sync API
        returns the schedules of each operation that the account may read.
        """

        params: dict[str, str | int] = {}
        if operation is not None:
            if operation not in _SCHEDULE_OPERATIONS:
                raise ClientInputError(_OPERATION_ARG)
            params[_OPERATION_ARG] = operation
        if config_id is not None:
            params[_CONFIG_ID_ARG] = self._identifier(config_id, _CONFIG_ID_ARG)
        if state is not None:
            if not isinstance(state, str) or not state or state.strip() != state:
                raise ClientInputError(_STATE_ARG)
            params[_STATE_ARG] = state
        params.update(self._page_params(limit, cursor))
        return self._request_model(
            _LIST_SCHEDULES, "GET", "/schedules", model=SchedulePage, success={200}, params=params
        )

    def iter_schedules(
        self,
        config_id: str | None = None,
        state: str | None = None,
        limit: int | None = None,
        operation: str | None = None,
    ) -> Iterator[ScheduleResource]:
        """Yield every schedule that matches the filters, newest first, reading pages until ``next_cursor`` is null."""

        # `_iterate` takes its own `operation` argument, so the filter is bound here.
        return self._iterate(
            _LIST_SCHEDULES,
            lambda **page: self.list_schedules(operation=operation, **page),
            config_id=config_id,
            state=state,
            limit=limit,
        )

    def get_schedule(self, schedule_id: str) -> ScheduleResource:
        """Return one schedule, also a deleted schedule."""

        schedule_id = self._identifier(schedule_id, _SCHEDULE_ID_ARG)
        return self._request_model(
            "get_schedule", "GET", f"/schedules/{schedule_id}", model=ScheduleResource, success={200}
        )

    def change_schedule(
        self, schedule_id: str, request: ChangeScheduleRequest, idempotency_key: str
    ) -> ScheduleResource:
        """Change one or more settings of a schedule; the answer holds the new ``next_start_at``."""

        return self._schedule_action("change_schedule", schedule_id, "change", _schedule_body(request), idempotency_key)

    def pause_schedule(
        self, schedule_id: str, request: ScheduleActionRequest, idempotency_key: str
    ) -> ScheduleResource:
        """Pause a schedule: it starts no run until it is resumed."""

        return self._schedule_action("pause_schedule", schedule_id, "pause", request, idempotency_key)

    def resume_schedule(
        self, schedule_id: str, request: ScheduleActionRequest, idempotency_key: str
    ) -> ScheduleResource:
        """Make a paused schedule active, or a stopped schedule whose reason no longer holds."""

        return self._schedule_action("resume_schedule", schedule_id, "resume", request, idempotency_key)

    def delete_schedule(
        self, schedule_id: str, request: ScheduleActionRequest, idempotency_key: str
    ) -> ScheduleResource:
        """Delete a schedule; its record, its runs and its open proposed change are kept.

        The answer's ``open_branch`` names the branch and the proposed change that stay in Infrahub.
        """

        return self._schedule_action("delete_schedule", schedule_id, "delete", request, idempotency_key)

    def take_over_schedule(
        self, schedule_id: str, request: ScheduleActionRequest, idempotency_key: str
    ) -> ScheduleResource:
        """Make the calling account the owner of a schedule.

        A schedule stopped because its owner's account is disabled or deleted becomes active. Every
        account except ``worker`` can call it; the Sync API refuses ``worker`` with ``403 forbidden``.
        """

        return self._schedule_action("take_over_schedule", schedule_id, "take-over", request, idempotency_key)

    def _schedule_action(
        self,
        operation: str,
        schedule_id: str,
        suffix: str,
        request: BaseModel | dict[str, Any],
        idempotency_key: str,
    ) -> ScheduleResource:
        schedule_id = self._identifier(schedule_id, _SCHEDULE_ID_ARG)
        return self._request_model(
            operation,
            "POST",
            f"/schedules/{schedule_id}/{suffix}",
            model=ScheduleResource,
            success={200},
            body=request,
            idempotency_key=idempotency_key,
        )

    def list_events(  # pylint: disable=too-many-arguments
        self,
        *,
        run_id: str | None = None,
        config_id: str | None = None,
        event_types: Sequence[str] = (),
        related: Sequence[tuple[str, str]] = (),
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> EventPage:
        """Return one page of typed events, oldest first.

        Every given filter must match. ``event_types`` matches any of the types; ``related``
        takes ``(kind, id)`` pairs, such as ``("account", "alice")`` or
        ``("schedule", schedule_id)``, and an event must name each of them. ``since`` is inclusive and ``until`` exclusive; both need a timezone.
        """

        params: list[tuple[str, str | int]] = []
        if run_id is not None:
            params.append(("run_id", self._identifier(run_id, "run_id")))
        if config_id is not None:
            params.append((_CONFIG_ID_ARG, self._identifier(config_id, _CONFIG_ID_ARG)))
        params.extend(
            ("event_type", self._event_type(value)) for value in self._sequence(event_types, _EVENT_TYPES_ARG)
        )
        params.extend(("related", self._related(pair)) for pair in self._sequence(related, _RELATED_ARG))
        for name, bound in (("since", since), ("until", until)):
            if bound is not None:
                params.append((name, self._aware_time(bound, name)))
        params.extend(self._page_params(limit, None).items())
        self._offset(offset)
        if offset:
            params.append((_OFFSET_ARG, offset))
        return self._request_model(_LIST_EVENTS, "GET", "/events", model=EventPage, success={200}, params=tuple(params))

    def iter_events(  # pylint: disable=too-many-arguments
        self,
        *,
        run_id: str | None = None,
        config_id: str | None = None,
        event_types: Sequence[str] = (),
        related: Sequence[tuple[str, str]] = (),
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
    ) -> Iterator[EventResource]:
        """Yield every event that matches the filters, oldest first, raising ``offset`` until ``has_more`` is false."""

        offset = 0
        while True:
            page = self.list_events(
                run_id=run_id,
                config_id=config_id,
                event_types=event_types,
                related=related,
                since=since,
                until=until,
                limit=limit,
                offset=offset,
            )
            yield from page.items
            if not page.has_more:
                return
            # A page that says more follow but holds none would repeat forever.
            if not page.items:
                raise ProtocolError(_LIST_EVENTS)
            offset += len(page.items)

    def list_credentials(self, *, offset: int = 0, limit: int | None = None) -> CredentialPage:
        """Return one page of stored credentials sorted by name, with the names of their fields and no value."""

        if type(offset) is not int or offset < 0:  # pylint: disable=unidiomatic-typecheck
            raise ClientInputError(_OFFSET_ARG)
        params: dict[str, str | int] = {_OFFSET_ARG: offset}
        params.update(self._page_params(limit, None))
        return self._request_model(
            _LIST_CREDENTIALS, "GET", "/credentials", model=CredentialPage, success={200}, params=params
        )

    def iter_credentials(self, limit: int | None = None) -> Iterator[CredentialResource]:
        """Yield every stored credential sorted by name, reading pages until ``next_offset`` is null."""

        offset = 0
        while True:
            page = self.list_credentials(offset=offset, limit=limit)
            yield from page.items
            if page.next_offset is None:
                return
            # A page that names a next offset but holds no item would repeat forever.
            if page.next_offset <= offset or not page.items:
                raise ProtocolError(_LIST_CREDENTIALS)
            offset = page.next_offset

    def get_credential(self, name: str) -> CredentialResource:
        """Return one stored credential by its name, with the names of its fields and no value."""

        name = self._credential_name(name)
        return self._request_model(
            "get_credential", "GET", f"/credentials/{name}", model=CredentialResource, success={200}
        )

    def create_credential(
        self,
        name: str,
        *,
        username: str | None = None,
        password: str | None = None,
        token: str | None = None,
        description: str | None = None,
        idempotency_key: str | None = None,
    ) -> CredentialResource:
        """Create a stored credential with its first value. Requires manage-credentials.

        The values are sent in the request body only, as given; the answer holds no value. A call
        without ``idempotency_key`` sends a new key.
        """

        body: dict[str, object] = {"name": self._credential_name(name)}
        if description is not None:
            body[_DESCRIPTION_ARG] = self._text(description, _DESCRIPTION_ARG)
        body.update(self._credential_values(username=username, password=password, token=token))
        return self._request_model(
            "create_credential",
            "POST",
            "/credentials",
            model=CredentialResource,
            success={201},
            body=body,
            idempotency_key=self._new_key(idempotency_key),
        )

    def set_credential_value(
        self,
        name: str,
        *,
        username: str | None = None,
        password: str | None = None,
        token: str | None = None,
        idempotency_key: str | None = None,
    ) -> CredentialResource:
        """Replace the whole set of fields of a stored credential; its revision goes up by one. Requires manage-credentials.

        The values are sent in the request body only, as given. A call without ``idempotency_key``
        sends a new key.
        """

        name = self._credential_name(name)
        return self._request_model(
            "set_credential_value",
            "PUT",
            f"/credentials/{name}/value",
            model=CredentialResource,
            success={200},
            body=self._credential_values(username=username, password=password, token=token),
            idempotency_key=self._new_key(idempotency_key),
        )

    def set_credential_description(
        self, name: str, description: str, *, idempotency_key: str | None = None
    ) -> CredentialResource:
        """Replace the description of a stored credential; its revision stays. Requires manage-credentials."""

        name = self._credential_name(name)
        return self._request_model(
            "set_credential_description",
            "PATCH",
            f"/credentials/{name}",
            model=CredentialResource,
            success={200},
            body={_DESCRIPTION_ARG: self._text(description, _DESCRIPTION_ARG)},
            idempotency_key=self._new_key(idempotency_key),
        )

    def delete_credential(self, name: str, *, idempotency_key: str | None = None) -> None:
        """Delete a stored credential and every revision of its value. Requires manage-credentials.

        The deletion cannot be reversed. A call without ``idempotency_key`` sends a new key.

        Raises:
            APIError: with ``409 credential-in-use`` when the latest version of a configuration, or
                a schedule that is not deleted, names the credential. ``configurations`` and
                ``schedules`` of the error list them, and nothing was deleted.
        """

        name = self._credential_name(name)
        self._request_empty(
            "delete_credential", "DELETE", f"/credentials/{name}", idempotency_key=self._new_key(idempotency_key)
        )

    def list_adapters(
        self, name: str | None = None, *, limit: int | None = None, cursor: str | None = None
    ) -> AdapterPage:
        """Return one page of adapters, one item for each adapter, by name.

        Each item holds the active version with its origin and source, the kept versions, the
        newer version that a start added, and the number of configurations. ``name`` keeps one
        adapter.
        """

        params: dict[str, str | int] = {}
        if name is not None:
            params[_NAME_ARG] = self._adapter_name(name)
        params.update(self._page_params(limit, cursor))
        return self._request_model(_LIST_ADAPTERS, "GET", "/adapters", model=AdapterPage, success={200}, params=params)

    def iter_adapters(self, name: str | None = None, *, limit: int | None = None) -> Iterator[AdapterResource]:
        """Yield every adapter that matches the filter, reading pages until ``next_cursor`` is null."""

        return self._iterate(_LIST_ADAPTERS, self.list_adapters, name=name, limit=limit)

    def get_adapter(self, name: str) -> AdapterDetailResource:
        """Return one adapter, with each version, kept and removed, and the configurations that are not valid.

        Raises:
            APIError: with ``404 adapter-not-found`` when the adapter has no version.
        """

        name = self._adapter_name(name)
        return self._request_model(
            "get_adapter", "GET", f"/adapters/{name}", model=AdapterDetailResource, success={200}
        )

    def get_adapter_version(self, name: str, version: str) -> AdapterVersionDetailResource:
        """Return one adapter version, also a removed one, with its declaration."""

        name = self._adapter_name(name)
        if not isinstance(version, str) or _ADAPTER_VERSION.fullmatch(version) is None:
            raise ClientInputError(_VERSION_ARG)
        return self._request_model(
            "get_adapter_version",
            "GET",
            f"/adapters/{name}/versions/{quote(version, safe='')}",
            model=AdapterVersionDetailResource,
            success={200},
        )

    def adapter_history(self, name: str, *, limit: int | None = None, cursor: str | None = None) -> AdapterHistoryPage:
        """Return one page of the history of an adapter, newest first: each install."""

        name = self._adapter_name(name)
        return self._request_model(
            _ADAPTER_HISTORY,
            "GET",
            f"/adapters/{name}/history",
            model=AdapterHistoryPage,
            success={200},
            params=self._page_params(limit, cursor),
        )

    def remove_adapter_version(
        self, name: str, version: str, *, reason: str | None = None, idempotency_key: str | None = None
    ) -> AdapterVersionResource:
        """Remove one adapter version that is not active, with its stored source, and return it. Administrator only.

        The answer has the state ``removed``. The Sync API keeps the record of the version and its
        history entries, so an earlier run still shows its name and its version, and removes the
        stored source. A saved plan of the version does not refuse the removal: a later verify,
        apply or resume of it is refused with ``409 adapter-version-removed``. Installing the same
        source again returns the version to ``registered``. ``reason`` is optional: the event of the
        removal records it, and a call without one sends no reason. Removing a version that is removed already changes nothing and returns it.

        Raises:
            ClientInputError: with the name of the argument that is not accepted. Nothing is sent.
            APIError: with ``409 adapter-version-active`` when the version is the active version of
                its adapter, and ``404 adapter-version-not-found`` when no such version exists.
                Nothing was removed.
        """

        name = self._adapter_name(name)
        if not isinstance(version, str) or _ADAPTER_VERSION.fullmatch(version) is None:
            raise ClientInputError(_VERSION_ARG)
        params = cast("dict[str, str | int]", self._with_reason({}, reason))
        return self._request_model(
            "remove_adapter_version",
            "DELETE",
            f"/adapters/{name}/versions/{quote(version, safe='')}",
            model=AdapterVersionResource,
            success={200},
            params=params,
            idempotency_key=f"adapter-remove-{uuid4().hex}" if idempotency_key is None else idempotency_key,
        )

    def install_from_adapter_source(  # pylint: disable=too-many-arguments
        self,
        adapter_source: str,
        reference: str,
        *,
        directory: str,
        reason: str | None = None,
        check: bool = False,
        idempotency_key: str | None = None,
    ) -> AdapterActionResource:
        """Install from an adapter source at a tag or a commit, and return the answer of the install. Requires manage-adapters.

        The request names the adapter source, the reference and the directory of the project,
        never a token or an address (FR-061). The Sync API reads the repository with the token
        stored with the adapter source, checks the source and installs it during the request, and
        answers ``201`` when the active version changed and ``200`` otherwise; there is no build
        job (FR-062). With ``check``, the Sync API fetches the source and runs every check, and
        stores nothing (FR-055). ``reason`` is optional; without one, the body sends ``null``.

        Raises:
            ClientInputError: with the name of the argument that is not accepted. Nothing is sent.
            APIError: with the code of the refusal, for example ``404 adapter-source-not-found``.
        """

        if check is not True and check is not False:
            raise ClientInputError(_CHECK_ARG)
        values = {
            "adapter_source": adapter_source,
            "reference": reference,
            "directory": directory,
            _REASON_ARG: reason,
            _CHECK_ARG: check,
        }
        try:
            request = AdapterSourceInstallRequest.model_validate(values)
        except ValidationError as error:
            # The error names the argument and never the value.
            fields = sorted(str(item["loc"][0]) for item in error.errors() if item["loc"])
            raise ClientInputError(fields[0] if fields else _REASON_ARG) from None
        return self._request_model(
            "install_from_adapter_source",
            "POST",
            "/adapters/install/adapter-source",
            model=AdapterActionResource,
            success={200, 201},
            body=request,
            idempotency_key=f"adapter-install-{uuid4().hex}" if idempotency_key is None else idempotency_key,
            request_timeout=_INSTALL_REQUEST_TIMEOUT_SECONDS,
        )

    def list_adapter_sources(self) -> tuple[AdapterSourceItemResource, ...]:
        """Return every adapter source by name, with whether a token is set and no token. Administrator only."""

        page = self._request_model(
            "list_adapter_sources", "GET", "/adapter-sources", model=AdapterSourceListResource, success={200}
        )
        return page.items

    def get_adapter_source(self, name: str) -> AdapterSourceItemResource:
        """Return one adapter source, with no token. Administrator only.

        Raises:
            APIError: with ``404 adapter-source-not-found``.
        """

        name = self._credential_name(name)
        return self._request_model(
            "get_adapter_source", "GET", f"/adapter-sources/{name}", model=AdapterSourceItemResource, success={200}
        )

    def create_adapter_source(
        self, name: str, address: str, *, token: str | None = None, idempotency_key: str | None = None
    ) -> AdapterSourceItemResource:
        """Create an adapter source: a name, an ``https://`` address and an optional token. Administrator only.

        The token is sent in the request body only; the answer holds none.

        Raises:
            APIError: with ``409 adapter-source-exists`` or ``422 adapter-source-address-invalid``.
        """

        body: dict[str, object] = {"name": self._credential_name(name), "address": self._text(address, "address")}
        body.update(self._credential_values(token=token))
        return self._request_model(
            "create_adapter_source",
            "POST",
            "/adapter-sources",
            model=AdapterSourceItemResource,
            success={201},
            body=body,
            idempotency_key=self._new_key(idempotency_key),
        )

    def set_adapter_source_token(
        self, name: str, token: str | None, *, idempotency_key: str | None = None
    ) -> AdapterSourceItemResource:
        """Replace the token of an adapter source, or remove it with ``token`` ``None``. Administrator only."""

        name = self._credential_name(name)
        return self._request_model(
            "set_adapter_source_token",
            "POST",
            f"/adapter-sources/{name}/token",
            model=AdapterSourceItemResource,
            success={200},
            body={"token": None if token is None else self._text(token, "token")},
            idempotency_key=self._new_key(idempotency_key),
        )

    def delete_adapter_source(self, name: str, *, idempotency_key: str | None = None) -> None:
        """Delete an adapter source and its token. Administrator only.

        Raises:
            APIError: with ``404 adapter-source-not-found`` when no adapter source has this name.
        """

        name = self._credential_name(name)
        self._request_empty(
            "delete_adapter_source",
            "DELETE",
            f"/adapter-sources/{name}",
            idempotency_key=self._new_key(idempotency_key),
        )

    def me(self) -> PrincipalResource:
        """Return the actor the token authenticates as and whether it is an administrator."""

        return self._request_model("me", "GET", "/me", model=PrincipalResource, success={200})

    def sign_in(self, name: str, password: str) -> SessionResource:
        """Open a session with an account name and its password. The request carries no token.

        The answer holds the session token once. The password is sent in the request body only.
        """

        body = {"name": self._text(name, _NAME_ARG), "password": self._text(password, _PASSWORD_ARG)}
        return self._request_model(
            "sign_in",
            "POST",
            "/auth/sign-in",
            model=SessionResource,
            success={200},
            body=body,
            authenticated=False,
        )

    def sign_out(self) -> None:
        """End the session whose token this client presents."""

        self._request_empty("sign_out", "POST", "/auth/sign-out")

    def change_password(self, current_password: str, new_password: str, *, reason: str | None = None) -> None:
        """Replace the password of the caller's account. Both passwords are sent in the request body only."""

        body = {
            "current_password": self._text(current_password, _CURRENT_PASSWORD_ARG),
            "new_password": self._text(new_password, _NEW_PASSWORD_ARG),
        }
        self._request_empty("change_password", "PUT", "/me/password", body=self._with_reason(body, reason))

    def list_tokens(self) -> tuple[TokenResource, ...]:
        """Return the API tokens of the caller's account, without any value."""

        return self._request_list("list_tokens", "/me/tokens", TokenResource)

    def create_token(
        self, name: str, *, expires_at: datetime | None = None, reason: str | None = None
    ) -> CreatedTokenResource:
        """Create an API token for the caller's account. The answer holds its value this once.

        ``expires_at`` must carry a time zone.
        """

        body: dict[str, object] = {"name": self._text(name, _NAME_ARG)}
        if expires_at is not None:
            body["expires_at"] = self._aware_time(expires_at, _EXPIRES_AT_ARG)
        return self._request_model(
            "create_token",
            "POST",
            "/me/tokens",
            model=CreatedTokenResource,
            success={201},
            body=self._with_reason(body, reason),
        )

    def delete_token(self, token_id: str, *, reason: str | None = None) -> None:
        """Delete one API token of the caller's account."""

        token_id = self._identifier(token_id, _TOKEN_ID_ARG)
        params = self._with_reason({}, reason)
        self._request_empty(
            "delete_token", "DELETE", f"/me/tokens/{token_id}", params=cast("dict[str, str | int]", params)
        )

    def list_accounts(self, state: str = "all") -> tuple[AccountResource, ...]:
        """Return the accounts in one state: ``active``, ``disabled`` or ``all``."""

        if not isinstance(state, str) or state not in _ACCOUNT_STATES:
            raise ClientInputError(_STATE_ARG)
        return self._request_list("list_accounts", "/accounts", AccountResource, params={"state": state})

    def create_account(
        self,
        name: str,
        password: str,
        *,
        administrator: bool = False,
        roles: Sequence[Role] = (),
        reason: str | None = None,
    ) -> CreatedAccountResource:
        """Create an account with its first password and, optionally, roles.

        The password is sent in the request body only. The Sync API grants the roles that the caller
        may grant with the creation, and records a pending request for each other role; the answer
        lists those in ``requested_roles``.
        """

        if not isinstance(administrator, bool):
            raise ClientInputError(_ADMINISTRATOR_ARG)
        chosen = self._sequence(roles, _ROLES_ARG)
        if not all(isinstance(role, Role) for role in chosen):
            raise ClientInputError(_ROLES_ARG)
        body: dict[str, object] = {
            "name": self._text(name, _NAME_ARG),
            "password": self._text(password, _PASSWORD_ARG),
            "administrator": administrator,
        }
        if chosen:
            body["roles"] = [role.value for role in chosen if isinstance(role, Role)]
        return self._request_model(
            "create_account",
            "POST",
            "/accounts",
            model=CreatedAccountResource,
            success={201},
            body=self._with_reason(body, reason),
        )

    def get_account(self, name: str) -> AccountResource:
        """Return one account by its name."""

        name = self._account_name(name)
        return self._request_model("get_account", "GET", f"/accounts/{name}", model=AccountResource, success={200})

    def change_account_role(
        self, name: str, request: RoleChangeRequest, *, idempotency_key: str | None = None
    ) -> RoleChangeResource:
        """Grant or revoke one ordinary role. Retry the same decision with the same key."""
        name = self._account_name(name)
        return self._request_model(
            "change_account_role",
            "POST",
            f"/accounts/{name}/role-changes",
            model=RoleChangeResource,
            success={200, 202},
            body=request,
            idempotency_key=self._new_key(idempotency_key),
        )

    def list_role_requests(self, *, cursor: str | None = None, limit: int | None = None) -> RoleRequestPage:
        """Read one page of role requests visible to the authenticated account."""
        params = self._page_params(limit, cursor)
        if limit is not None and limit > _ROLE_REQUEST_LIMIT:
            raise ClientInputError(_LIMIT_ARG)
        if cursor is not None and not _ROLE_REQUEST_ID.fullmatch(cursor):
            raise ClientInputError(_CURSOR_ARG)
        return self._request_model(
            "list_role_requests",
            "GET",
            "/role-requests",
            model=RoleRequestPage,
            success={200},
            params=params,
        )

    def decide_role_request(
        self, request_id: str, decision: RoleDecisionRequest, *, idempotency_key: str | None = None
    ) -> RoleRequestResource:
        """Record an independent administrator's decision about one request."""
        if not isinstance(request_id, str) or not _ROLE_REQUEST_ID.fullmatch(request_id):
            raise ClientInputError(_REQUEST_ID_ARG)
        return self._request_model(
            "decide_role_request",
            "POST",
            f"/role-requests/{request_id}/decision",
            model=RoleRequestResource,
            success={200},
            body=decision,
            idempotency_key=self._new_key(idempotency_key),
        )

    def handoff_account(self, name: str, new_password: str, *, reason: str | None = None) -> None:
        """Complete independent credential handoff, invalidating earlier sessions and tokens."""
        name = self._account_name(name)
        body = {"new_password": self._text(new_password, _NEW_PASSWORD_ARG)}
        self._request_empty(
            "handoff_account", "POST", f"/accounts/{name}/handoff", body=self._with_reason(body, reason)
        )

    def set_account_disabled(self, name: str, disabled: bool, *, reason: str | None = None) -> AccountResource:
        """Disable an account, which deletes its tokens and its sessions, or enable it again."""

        name = self._account_name(name)
        if not isinstance(disabled, bool):
            raise ClientInputError(_DISABLED_ARG)
        return self._request_model(
            "set_account_disabled",
            "PATCH",
            f"/accounts/{name}",
            model=AccountResource,
            success={200},
            body=self._with_reason({"disabled": disabled}, reason),
        )

    def set_account_password(self, name: str, new_password: str, *, reason: str | None = None) -> None:
        """Replace the password of an account.

        The password is sent in the request body only.
        """

        name = self._account_name(name)
        body = {"new_password": self._text(new_password, _NEW_PASSWORD_ARG)}
        self._request_empty(
            "set_account_password", "PUT", f"/accounts/{name}/password", body=self._with_reason(body, reason)
        )

    def unlock_account(self, name: str, *, reason: str | None = None) -> None:
        """End the refusal of an account's sign-ins that follows repeated failures."""

        name = self._account_name(name)
        body = self._with_reason({}, reason)
        self._request_empty("unlock_account", "POST", f"/accounts/{name}/unlock", body=body or None)

    def set_account_level(self, name: str, administrator: bool, *, reason: str | None = None) -> AccountResource:
        """Set whether an account is an administrator. Administrator only.

        The account has the new level from its next request, with no new sign-in.
        """

        name = self._account_name(name)
        if not isinstance(administrator, bool):
            raise ClientInputError(_ADMINISTRATOR_ARG)
        return self._request_model(
            "set_account_level",
            "PATCH",
            f"/accounts/{name}",
            model=AccountResource,
            success={200},
            body=self._with_reason({"administrator": administrator}, reason),
        )

    def delete_account(self, name: str, *, reason: str | None = None) -> str:
        """Delete an account and return what its records display from now on.

        The deletion cannot be reversed. The answer is ``Deleted account`` and a short identifier.
        """

        name = self._account_name(name)
        params = cast("dict[str, str | int]", self._with_reason({}, reason))
        deleted = self._request_model(
            "delete_account",
            "DELETE",
            f"/accounts/{name}",
            model=DeletedAccountResource,
            success={200},
            params=params or None,
        )
        return deleted.placeholder

    def list_account_tokens(self, name: str) -> tuple[TokenResource, ...]:
        """Return the API tokens of an account, without any value."""

        name = self._account_name(name)
        return self._request_list("list_account_tokens", f"/accounts/{name}/tokens", TokenResource)

    def delete_account_token(self, name: str, token_id: str, *, reason: str | None = None) -> None:
        """Delete one API token of an account."""

        name = self._account_name(name)
        token_id = self._identifier(token_id, _TOKEN_ID_ARG)
        params = cast("dict[str, str | int]", self._with_reason({}, reason))
        self._request_empty("delete_account_token", "DELETE", f"/accounts/{name}/tokens/{token_id}", params=params)

    def get_run(self, run_id: str) -> RunResource:
        """Return one run and its orchestration history."""

        return self._get_run(run_id)

    def _get_run(self, run_id: str, *, request_timeout: float | None = None) -> RunResource:
        run_id = self._identifier(run_id, "run_id")
        return self._request_model(
            "get_run",
            "GET",
            f"/runs/{run_id}",
            model=RunResource,
            success={200},
            request_timeout=request_timeout,
        )

    def read_run_logs(
        self, run_id: str, stage: str | None = None, limit: int | None = None, offset: int = 0
    ) -> RunLogPage:
        """Return one page of the lines Sync wrote during a run, oldest first.

        ``offset`` counts the lines already read, so passing that count returns only newer
        lines. A log the server no longer holds raises ``APIError`` with status 410
        (``log-expired``); a log it cannot read now raises ``APIError`` with status 503
        (``log-unavailable``).
        """

        run_id = self._identifier(run_id, "run_id")
        params: list[tuple[str, str | int]] = []
        if stage is not None:
            if stage not in LOG_STAGES:
                raise ClientInputError(_STAGE_ARG)
            params.append((_STAGE_ARG, stage))
        if limit is not None:
            if type(limit) is not int or not MIN_LIMIT <= limit <= MAX_LOG_LIMIT:  # pylint: disable=unidiomatic-typecheck
                raise ClientInputError(_LIMIT_ARG)
            params.append((_LIMIT_ARG, limit))
        self._offset(offset)
        if offset:
            params.append((_OFFSET_ARG, offset))
        return self._request_model(
            "read_run_logs", "GET", f"/runs/{run_id}/logs", model=RunLogPage, success={200}, params=tuple(params)
        )

    def get_plan(self, run_id: str) -> PlanResource:
        """Return one saved plan and its checksum."""

        run_id = self._identifier(run_id, "run_id")
        return self._request_model(
            "get_plan",
            "GET",
            f"/runs/{run_id}/plan",
            model=PlanResource,
            success={200},
            max_bytes=_MAX_PLAN_JSON_BYTES,
        )

    def get_plan_problems(
        self,
        run_id: str,
        *,
        offset: int = 0,
        limit: int = MAX_REPORT_LIMIT,
        problem_type: str | None = None,
        kind: str | None = None,
        expected_checksum: str | None = None,
    ) -> PlanReportPageResource:
        """Return one page of a saved plan's problems, optionally of one problem type or kind (spec 007).

        With `expected_checksum`, the Sync API refuses the read (409 `plan-changed`) when the
        saved plan has another checksum; the same holds for the left-out and kept lists.
        """

        return self._plan_report_page(
            "get_plan_problems",
            run_id,
            "problems",
            offset=offset,
            limit=limit,
            problem_type=problem_type,
            kind=kind,
            expected_checksum=expected_checksum,
        )

    def get_plan_left_out(
        self,
        run_id: str,
        *,
        offset: int = 0,
        limit: int = MAX_REPORT_LIMIT,
        kind: str | None = None,
        expected_checksum: str | None = None,
    ) -> PlanReportPageResource:
        """Return one page of the records a saved plan leaves out, optionally of one kind (spec 007)."""

        return self._plan_report_page(
            "get_plan_left_out",
            run_id,
            "left-out",
            offset=offset,
            limit=limit,
            kind=kind,
            expected_checksum=expected_checksum,
        )

    def get_plan_kept(
        self,
        run_id: str,
        *,
        offset: int = 0,
        limit: int = MAX_REPORT_LIMIT,
        kind: str | None = None,
        expected_checksum: str | None = None,
    ) -> PlanReportPageResource:
        """Return one page of the records a saved plan keeps without one optional relationship (spec 007)."""

        return self._plan_report_page(
            "get_plan_kept",
            run_id,
            "kept",
            offset=offset,
            limit=limit,
            kind=kind,
            expected_checksum=expected_checksum,
        )

    def _plan_report_page(
        self,
        operation: str,
        run_id: str,
        route: str,
        *,
        offset: int,
        limit: int,
        problem_type: str | None = None,
        kind: str | None = None,
        expected_checksum: str | None = None,
    ) -> PlanReportPageResource:
        run_id = self._identifier(run_id, "run_id")
        if expected_checksum is not None and (
            type(expected_checksum) is not str or not _PLAN_CHECKSUM.fullmatch(expected_checksum)  # pylint: disable=unidiomatic-typecheck
        ):
            raise ClientInputError(_EXPECTED_CHECKSUM_ARG)
        self._offset(offset)
        if type(limit) is not int or not MIN_LIMIT <= limit <= MAX_REPORT_LIMIT:  # pylint: disable=unidiomatic-typecheck
            raise ClientInputError(_LIMIT_ARG)
        params: dict[str, str | int] = {"offset": offset, "limit": limit}
        if problem_type is not None:
            params["problem_type"] = problem_type
        if kind is not None:
            params["kind"] = kind
        if expected_checksum is not None:
            params["expected_checksum"] = expected_checksum
        return self._request_model(
            operation,
            "GET",
            f"/runs/{run_id}/plan/{route}",
            model=PlanReportPageResource,
            success={200},
            params=params,
        )

    def get_results(self, run_id: str) -> ResultsResource:
        """Return the recorded results for one run."""

        run_id = self._identifier(run_id, "run_id")
        return self._request_model(
            "get_results", "GET", f"/runs/{run_id}/results", model=ResultsResource, success={200}
        )

    def list_artifacts(self, run_id: str) -> ArtifactListResource:
        """Return all artifact references for one run."""

        run_id = self._identifier(run_id, "run_id")
        return self._request_model(
            "list_artifacts",
            "GET",
            f"/runs/{run_id}/artifacts",
            model=ArtifactListResource,
            success={200},
        )

    def get_artifact(self, run_id: str, artifact_id: str) -> ArtifactContent:
        """Download an artifact and verify its declared digest."""

        run_id = self._identifier(run_id, "run_id")
        artifact_id = self._identifier(artifact_id, "artifact_id")
        self._ensure_compatible()
        response = self._send(_GET_ARTIFACT, "GET", f"/runs/{run_id}/artifacts/{artifact_id}")
        if response.status_code != 200:
            self._raise_response_error(response, _GET_ARTIFACT, config_route=False)
        values = [value.strip() for header in response.headers.get_list("Digest") for value in header.split(",")]
        matches = {match.group("digest") for value in values if (match := _DIGEST.fullmatch(value)) is not None}
        if (
            not values
            or len(matches) != 1
            or len(matches) != len(set(values))
            or sha256(response.content).hexdigest() not in matches
        ):
            raise ProtocolError(_GET_ARTIFACT, response.status_code)
        digest = matches.pop()
        media_type = response.headers.get("Content-Type", "").partition(";")[0].strip()
        if not media_type:
            raise ProtocolError(_GET_ARTIFACT, response.status_code)
        return ArtifactContent(data=response.content, media_type=media_type, digest=digest)

    def verify_run(self, run_id: str, request: VerifyRunRequest, idempotency_key: str) -> RunResource:
        """Start verification of a saved plan idempotently."""

        return self._run_mutation("verify_run", run_id, "verify", request=request, idempotency_key=idempotency_key)

    def verify(self, run_id: str, request: VerifyRunRequest, idempotency_key: str) -> RunResource:
        """Start verification of a saved plan idempotently."""

        return self.verify_run(run_id, request, idempotency_key)

    def apply_run(self, run_id: str, request: ApplyRunRequest, idempotency_key: str) -> RunResource:
        """Apply a reviewed saved plan idempotently."""

        return self._run_mutation("apply_run", run_id, "apply", request=request, idempotency_key=idempotency_key)

    def apply(self, run_id: str, request: ApplyRunRequest, idempotency_key: str) -> RunResource:
        """Apply a reviewed saved plan idempotently."""

        return self.apply_run(run_id, request, idempotency_key)

    def resume_run(self, run_id: str, request: ResumeRunRequest, idempotency_key: str) -> RunResource:
        """Resume an interrupted apply from the run's saved position, idempotently (spec 016)."""

        return self._run_mutation("resume_run", run_id, "resume", request=request, idempotency_key=idempotency_key)

    def resume(self, run_id: str, request: ResumeRunRequest, idempotency_key: str) -> RunResource:
        """Resume an interrupted apply from the run's saved position, idempotently (spec 016)."""

        return self.resume_run(run_id, request, idempotency_key)

    def cancel_run(self, run_id: str, request: CancelRunRequest, idempotency_key: str) -> RunResource:
        """Request cancellation of a run idempotently.

        The service answers ``202`` when it cancels an active execution, and ``200`` when it
        withdraws a finished plan; both return the run resource.
        """

        return self._run_mutation(
            "cancel_run", run_id, "cancel", request=request, idempotency_key=idempotency_key, success={200, 202}
        )

    def wait_for_run(
        self,
        accepted_resource: RunResource,
        *,
        timeout: float,
        poll_interval: float,
        on_observation: Callable[[RunResource], None] | None = None,
    ) -> RunResource:
        """Follow the execution selected by one accepted mutation response."""
        self._positive_duration(timeout, _TIMEOUT_ARG)
        self._positive_duration(poll_interval, _POLL_INTERVAL_ARG)
        if not accepted_resource.orchestration:
            raise ProtocolError(_WAIT_FOR_RUN)
        flow_run_id = accepted_resource.orchestration[-1].flow_run_id
        latest = accepted_resource
        if on_observation is not None:
            on_observation(latest)
        selected = accepted_resource.orchestration[-1]
        terminal = self._wait_verdict(latest, selected)
        if terminal is not None:
            return terminal
        deadline = monotonic() + timeout
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise self._wait_timeout(latest, selected)
            sleep(min(poll_interval, remaining))
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise self._wait_timeout(latest, selected)
            latest = self._get_run(accepted_resource.run.run_id, request_timeout=remaining)
            if on_observation is not None:
                on_observation(latest)
            selected = next(
                (entry for entry in latest.orchestration if entry.flow_run_id == flow_run_id),
                None,
            )
            if selected is None:
                raise ProtocolError(_WAIT_FOR_RUN)
            if monotonic() >= deadline:
                raise self._wait_timeout(latest, selected)
            terminal = self._wait_verdict(latest, selected)
            if terminal is not None:
                return terminal

    @staticmethod
    def _wait_verdict(resource: RunResource, execution: OrchestrationSummary) -> RunResource | None:
        if execution.terminal_outcome is None:
            return None
        if execution.terminal_state == "completed" and execution.terminal_outcome == "succeeded":
            return resource
        assert execution.terminal_state is not None
        raise RunTerminalError(
            resource.run.run_id,
            terminal_state=execution.terminal_state,
            terminal_outcome=execution.terminal_outcome,
            phase=resource.run.phase,
            outcome=resource.run.outcome,
        )

    @staticmethod
    def _wait_timeout(resource: RunResource, execution: OrchestrationSummary) -> RunWaitTimeoutError:
        return RunWaitTimeoutError(
            resource.run.run_id,
            phase=resource.run.phase,
            outcome=resource.run.outcome,
            execution_state=execution.state,
        )

    @staticmethod
    def _positive_duration(value: object, argument: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value <= 0:
            raise ClientInputError(argument)
        return float(value)

    def _run_mutation(
        self,
        operation: str,
        run_id: str,
        suffix: str,
        *,
        request: BaseModel,
        idempotency_key: str,
        success: set[int] | None = None,
    ) -> RunResource:
        run_id = self._identifier(run_id, "run_id")
        return self._request_model(
            operation,
            "POST",
            f"/runs/{run_id}/{suffix}",
            model=RunResource,
            success={202} if success is None else success,
            body=request,
            idempotency_key=idempotency_key,
        )

    def _page_params(self, limit: int | None, cursor: str | None) -> dict[str, str | int]:
        params: dict[str, str | int] = {}
        if limit is not None:
            if type(limit) is not int or not MIN_LIMIT <= limit <= MAX_LIMIT:  # pylint: disable=unidiomatic-typecheck
                raise ClientInputError(_LIMIT_ARG)
            params[_LIMIT_ARG] = limit
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor:
                raise ClientInputError(_CURSOR_ARG)
            params[_CURSOR_ARG] = cursor
        return params

    @staticmethod
    def _iterate(operation: str, read_page: Callable[..., ListPage[_Item]], **arguments: Any) -> Iterator[_Item]:
        """Yield every item of ``read_page(**arguments, cursor=...)``, following ``next_cursor``."""
        cursor: str | None = None
        seen: set[str] = set()
        while True:
            page = read_page(**arguments, cursor=cursor)
            yield from page.items
            cursor = page.next_cursor
            if cursor is None:
                return
            # A cursor the server already returned would repeat pages forever.
            if cursor in seen:
                raise ProtocolError(operation)
            seen.add(cursor)

    def _request_model(
        self,
        operation: str,
        method: str,
        path: str,
        *,
        model: type[_Model],
        success: set[int],
        body: BaseModel | Mapping[str, object] | None = None,
        idempotency_key: str | None = None,
        params: dict[str, str | int] | tuple[tuple[str, str | int], ...] | None = None,
        config_route: bool = False,
        request_timeout: float | None = None,
        authenticated: bool = True,
        max_bytes: int = _MAX_JSON_BYTES,
    ) -> _Model:
        if idempotency_key is not None and (not isinstance(idempotency_key, str) or not idempotency_key.strip()):
            raise ClientInputError(_IDEMPOTENCY_KEY_ARG)
        if authenticated:
            self._require_token()
        self._ensure_compatible()
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key is not None else None
        response = self._send(
            operation,
            method,
            path,
            authenticated=authenticated,
            headers=headers,
            json=body.model_dump(mode="json") if isinstance(body, BaseModel) else body,
            params=params,
            request_timeout=request_timeout,
        )
        return self._success(response, operation, model, success, config_route=config_route, max_bytes=max_bytes)

    def _request_empty(
        self,
        operation: str,
        method: str,
        path: str,
        *,
        body: Mapping[str, object] | None = None,
        params: dict[str, str | int] | None = None,
        idempotency_key: str | None = None,
    ) -> None:
        """Send a request whose success answer is ``204`` with no body."""
        if idempotency_key is not None and (not isinstance(idempotency_key, str) or not idempotency_key.strip()):
            raise ClientInputError(_IDEMPOTENCY_KEY_ARG)
        self._require_token()
        self._ensure_compatible()
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key is not None else None
        response = self._send(operation, method, path, headers=headers, json=body, params=params or None)
        if response.status_code != 204:
            self._raise_response_error(response, operation, config_route=False)

    def _request_list(
        self,
        operation: str,
        path: str,
        model: type[_Model],
        *,
        params: dict[str, str | int] | None = None,
    ) -> tuple[_Model, ...]:
        """Read a route whose success answer is a JSON array of one resource."""
        self._require_token()
        self._ensure_compatible()
        response = self._send(operation, "GET", path, params=params)
        self._require_json(response, operation)
        if response.status_code != 200:
            self._raise_response_error(response, operation, config_route=False)
        payload = self._json(response, operation)
        if not isinstance(payload, list):
            raise ProtocolError(operation, response.status_code)
        try:
            return tuple(model.model_validate(item) for item in payload)
        except (ValidationError, TypeError, ValueError):
            raise ProtocolError(operation, response.status_code) from None

    def _require_token(self) -> None:
        """Refuse, before any request, a call that needs a token on a client that holds none."""
        if self._authorization is None:
            raise ClientInputError(_TOKEN_ARG)

    def _success(
        self,
        response: httpx.Response,
        operation: str,
        model: type[_Model],
        success: set[int],
        *,
        config_route: bool = False,
        max_bytes: int = _MAX_JSON_BYTES,
    ) -> _Model:
        self._require_json(response, operation)
        if response.status_code not in success:
            self._raise_response_error(response, operation, config_route=config_route)
        try:
            return model.model_validate(self._json(response, operation, max_bytes=max_bytes))
        except (ValidationError, TypeError, ValueError):
            raise ProtocolError(operation, response.status_code) from None

    def _ensure_compatible(self) -> None:
        if self._compatible:
            return
        version = self.get_version()
        if not version.api_versions or "v3-unstable" not in version.api_versions:
            raise CompatibilityError(version.server_version, version.api_versions)
        self._compatible = True

    def _compatibility_error(self, response: httpx.Response) -> CompatibilityError:
        server_version = None
        api_versions: tuple[str, ...] = ()
        try:
            payload = self._json(response, "get_version")
            if isinstance(payload, dict):
                raw = cast("dict[str, object]", payload)
                version_value = raw.get("server_version")
                versions_value = raw.get("api_versions")
                if isinstance(version_value, str):
                    server_version = version_value
                if isinstance(versions_value, (list, tuple)) and all(
                    isinstance(value, str) for value in versions_value
                ):
                    api_versions = tuple(cast("list[str] | tuple[str, ...]", versions_value))
        except ProtocolError:
            pass
        return CompatibilityError(server_version, api_versions)

    def _send(
        self,
        operation: str,
        method: str,
        path: str,
        *,
        authenticated: bool = True,
        headers: dict[str, str] | None = None,
        json: object = None,
        content: Iterator[bytes] | None = None,
        params: dict[str, str | int] | tuple[tuple[str, str | int], ...] | None = None,
        request_timeout: float | None = None,
    ) -> httpx.Response:
        request_headers = dict(headers or {})
        if authenticated:
            if self._authorization is None:
                raise ClientInputError(_TOKEN_ARG)
            request_headers["Authorization"] = self._authorization
        try:
            return self._http.request(
                method,
                path,
                headers=request_headers,
                json=json,
                content=content,
                params=params,
                timeout=self._http.timeout if request_timeout is None else request_timeout,
            )
        except httpx.TimeoutException:
            raise ClientTimeoutError(operation) from None
        except httpx.HTTPError:
            raise TransportError(operation) from None
        except Exception:  # noqa: BLE001 - no injected transport exception crosses the public boundary.
            raise TransportError(operation) from None

    @staticmethod
    def _json(response: httpx.Response, operation: str, *, max_bytes: int = _MAX_JSON_BYTES) -> Any:
        if len(response.content) > max_bytes:
            raise ProtocolError(operation, response.status_code)
        try:
            return response.json()
        except Exception:  # noqa: BLE001 - response decoders are contained at the external boundary.
            raise ProtocolError(operation, response.status_code) from None

    @staticmethod
    def _not_sync_api(response: httpx.Response, operation: str) -> NotSyncAPIError:
        # Only the address without its query string and the status are kept, never the body.
        url = response.request.url.copy_with(query=None, fragment=None)
        return NotSyncAPIError(operation, str(url), response.status_code)

    @classmethod
    def _require_json(cls, response: httpx.Response, operation: str) -> None:
        """Refuse an answer that is not a JSON document: it does not come from a Sync API."""
        media_type = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
        if media_type != "application/json" and not media_type.endswith("+json"):
            raise cls._not_sync_api(response, operation)

    @classmethod
    def _is_error_envelope(cls, response: httpx.Response, operation: str) -> bool:
        try:
            ErrorEnvelope.model_validate(cls._json(response, operation))
        except (ValidationError, ProtocolError):
            return False
        return True

    def _raise_response_error(self, response: httpx.Response, operation: str, *, config_route: bool) -> None:
        # Reached by every operation's error answer, `get_artifact` included.
        self._require_json(response, operation)
        accepted = _CONFIG_ERROR_STATUSES if config_route else _ERROR_STATUSES
        if response.is_redirect or response.status_code not in accepted:
            raise ProtocolError(operation, response.status_code)
        payload = self._json(response, operation)
        try:
            error = self._parse_api_error(payload, response.status_code, config_route=config_route)
        except (ValidationError, KeyError, TypeError, ValueError):
            raise ProtocolError(operation, response.status_code) from None
        error.operation = operation
        raise error

    @staticmethod
    def _parse_api_error(payload: object, status: int, *, config_route: bool) -> APIError:
        raw_error = cast("dict[str, object]", payload).get("error") if isinstance(payload, dict) else None
        if config_route and isinstance(raw_error, dict) and "family" in raw_error:
            detail = ConfigErrorEnvelope.model_validate(payload).error
            if detail.status != status:
                raise ValueError
            mutation_id = cast("dict[str, object]", raw_error).get("mutation_id")
            if mutation_id is not None and not isinstance(mutation_id, str):
                raise ValueError
            return ConfigsAPIError(
                detail.status,
                detail.code,
                detail.family,
                detail.reason,
                mutation_id=mutation_id,
                credentials=_refused_credentials(detail.details),
                findings=_refused_findings(detail.details),
            )
        detail = ErrorEnvelope.model_validate(payload).error
        if detail.status != status:
            raise ValueError
        if (detail.status, detail.code) == _CREDENTIAL_IN_USE:
            return APIError(
                detail.status,
                detail.code,
                mutation_id=detail.mutation_id,
                configurations=_text_list(detail.details, "configurations"),
                schedules=_text_list(detail.details, "schedules"),
                details=detail.details,
            )
        required = (detail.details or {}).get("permissions") if (status, detail.code) == (403, "forbidden") else None
        return APIError(
            detail.status,
            detail.code,
            required_permissions=tuple(p for p in Permission if p.value in required)
            if isinstance(required, list)
            else (),
            run_id=detail.run_id,
            mutation_id=detail.mutation_id,
            left_out=detail.left_out,
            details=detail.details,
        )

    @staticmethod
    def _identifier(value: object, argument: str) -> str:
        if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
            raise ClientInputError(argument)
        return value

    @staticmethod
    def _account_name(value: object) -> str:
        """Refuse an account name that the Sync API cannot hold, so the name is safe in a URL path."""
        if not isinstance(value, str) or _ACCOUNT_NAME.fullmatch(value) is None:
            raise ClientInputError(_NAME_ARG)
        return value

    @staticmethod
    def _adapter_name(value: object) -> str:
        """Refuse a name that no adapter can have, so the name is safe in a URL path."""
        if not isinstance(value, str) or _ADAPTER_NAME.fullmatch(value) is None:
            raise ClientInputError(_NAME_ARG)
        return value

    @staticmethod
    def _credential_name(value: object) -> str:
        """Refuse a name that no stored credential can have, so the name is safe in a URL path."""
        if not isinstance(value, str) or _CREDENTIAL_NAME.fullmatch(value) is None:
            raise ClientInputError(_NAME_ARG)
        return value

    @classmethod
    def _credential_values(cls, **values: str | None) -> dict[str, object]:
        """Return the fields of a credential that are set. Each value is sent as given, never trimmed.

        A value that is not text is refused by its argument name; the Sync API checks the set.
        """
        return {name: cls._text(value, name) for name, value in values.items() if value is not None}

    @staticmethod
    def _new_key(value: str | None) -> str:
        """Return the given idempotency key, or a new one for a call that gives none."""
        return f"credential-{uuid4().hex}" if value is None else value

    @staticmethod
    def _text(value: object, argument: str) -> str:
        """Refuse a value that is not text. The error names the argument and never the value."""
        if not isinstance(value, str):
            raise ClientInputError(argument)
        return value

    @staticmethod
    def _with_reason(values: dict[str, Any], reason: object) -> dict[str, Any]:
        """Add the optional audit reason to a request body or to query parameters.

        The reason follows the rule of the account routes: 1 to 512 printable characters, with no
        space at either end. Another reason is refused before any request.
        """
        if reason is None:
            return values
        if (
            not isinstance(reason, str)
            or not 1 <= len(reason) <= REASON_MAX_LENGTH
            or reason != reason.strip()
            or not reason.isprintable()
        ):
            raise ClientInputError(_REASON_ARG)
        return {**values, _REASON_ARG: reason}

    @staticmethod
    def _sequence(value: object, argument: str) -> tuple[object, ...]:
        if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
            raise ClientInputError(argument)
        return tuple(value)

    @staticmethod
    def _event_type(value: object) -> str:
        if not isinstance(value, str) or not value or value.strip() != value:
            raise ClientInputError(_EVENT_TYPES_ARG)
        return value

    @staticmethod
    def _related(value: object) -> str:
        if not isinstance(value, tuple) or len(value) != 2:
            raise ClientInputError(_RELATED_ARG)
        kind, identifier = value
        if not isinstance(kind, str) or not kind or ":" in kind or not isinstance(identifier, str) or not identifier:
            raise ClientInputError(_RELATED_ARG)
        return f"{kind}:{identifier}"

    @staticmethod
    def _aware_time(value: object, argument: str) -> str:
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ClientInputError(argument)
        return value.isoformat()

    @classmethod
    def _validation_params(cls, offset: int, limit: int, branch: str | None) -> dict[str, str | int]:
        """Check and return the query parameters of a validation findings page."""
        cls._offset(offset)
        if type(limit) is not int or not 1 <= limit <= 256:  # pylint: disable=unidiomatic-typecheck
            raise ClientInputError(_LIMIT_ARG)
        # The service refuses an empty name and one with surrounding whitespace (`parse_branch`).
        if branch is not None and (type(branch) is not str or not branch.strip() or branch != branch.strip()):  # pylint: disable=unidiomatic-typecheck
            raise ClientInputError(_BRANCH_ARG)
        return (
            {"offset": offset, "limit": limit}
            if branch is None
            else {"offset": offset, "limit": limit, "branch": branch}
        )

    @staticmethod
    def _offset(offset: object) -> None:
        """Refuse an `offset` that is not a non-negative integer."""
        if type(offset) is not int or offset < 0:  # pylint: disable=unidiomatic-typecheck
            raise ClientInputError(_OFFSET_ARG)

    @staticmethod
    def _positive_integer(value: object, argument: str) -> int:
        if type(value) is not int or not 1 <= value <= 2**63 - 1:  # pylint: disable=unidiomatic-typecheck
            raise ClientInputError(argument)
        return value
