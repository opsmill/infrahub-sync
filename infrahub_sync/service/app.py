"""FastAPI routing for the stable Sync HTTP contract."""

import platform
from asyncio import CancelledError, create_task, sleep, to_thread
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from functools import partial
from typing import Annotated, Any, Protocol

import anyio
import structlog
from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from infrahub_sync.client.models import (
    DEFAULT_LOG_LIMIT,
    LOG_STAGES,
    MAX_LOG_LIMIT,
    MAX_REPORT_LIMIT,
    MIN_LIMIT,
    HealthResource,
    PlanReportPageResource,
)
from infrahub_sync.configuration.removed_credential_format import (
    CREDENTIAL_FORMAT_REMOVED_MESSAGE,
    CREDENTIAL_FORMAT_REMOVED_REASON,
)
from infrahub_sync.configuration.storage import UNSUPPORTED_STORE_MESSAGE, UNSUPPORTED_STORE_REASON
from infrahub_sync.execution import redaction_scope
from infrahub_sync.plan.models import PROBLEM_TYPES
from infrahub_sync.product_store import Account, EventOrder
from infrahub_sync.product_store.pending_installs import PENDING_RETRY_SECONDS

from . import route_permissions as policy
from .account_routes import account_router
from .adapter_access_actions import AdapterAccessActions
from .adapter_access_routes import adapter_access_router
from .adapter_actions import AdapterActions, AdapterRegistrationSettings, process_adapter_settings
from .adapter_bootstrap import converge_listed_adapters
from .adapter_routes import adapter_router
from .auth import Principal, PrincipalResolver
from .compatibility import API_STABILITY, API_VERSIONS, installed_sdk_version, installed_server_version
from .config_routes import (
    CONFIG_ID_PATTERN,
    MAX_REGISTRY_VERSION,
    V2_CONFIGURATION_MESSAGE,
    V2_CONFIGURATION_REASON,
    ConfigurationAPIError,
    ConfigurationRoutes,
    configuration_router,
    parse_bounded_integer,
    parse_page_limit,
)
from .credential_actions import CredentialActions
from .credential_crypto import CredentialCipher
from .credential_routes import credential_router
from .events import ACCOUNT_REFUSED
from .liveness import RunLivenessReconciler
from .maintained_adapters import MaintainedAdapter
from .models import (
    ApplyRunRequest,
    ArtifactListResource,
    CancelRunRequest,
    ConfigErrorDetail,
    ConfigErrorEnvelope,
    CreateRunRequest,
    ErrorDetail,
    ErrorEnvelope,
    EventPage,
    PlanResource,
    PrincipalResource,
    ResultsResource,
    ResumeRunRequest,
    RunLogPage,
    RunPage,
    RunResource,
    VerifyRunRequest,
    VersionResource,
)
from .paging import InvalidCursorError
from .permissions import Permission
from .presentation import RESERVED_ACTORS, AccountNameMiddleware, AccountReader
from .schedule_routes import schedule_router
from .schedules import ScheduleService
from .service import MAX_EVENT_OFFSET, RunService, ServiceAPIError, parse_event_time, require_permission
from .settings import validate_settings

logger = structlog.get_logger(__name__)

ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope} for status in (401, 403, 404, 409, 410, 422, 503)
}


async def _service_error(_request: Request, exc: ServiceAPIError) -> JSONResponse:  # noqa: RUF029
    """Return a classified service refusal; its ``details`` appear only when the refusal has any."""
    envelope = ErrorEnvelope(
        error=ErrorDetail(
            code=exc.code,
            message=exc.message,
            status=exc.status,
            run_id=exc.run_id,
            mutation_id=exc.mutation_id,
            details=exc.details,
            left_out=exc.left_out,
        )
    )
    headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
    return JSONResponse(status_code=exc.status, content=_error_content(envelope), headers=headers)


_HTTP_ERROR_CODES = {404: "not-found", 405: "method-not-allowed"}
# The fixed message of each configuration refusal reason that has its own; any other refusal
# gets one general message, so no caller-supplied text reaches the response.
_CONFIGURATION_REFUSAL_MESSAGES: dict[str | None, str] = {
    UNSUPPORTED_STORE_REASON: UNSUPPORTED_STORE_MESSAGE,
    CREDENTIAL_FORMAT_REMOVED_REASON: CREDENTIAL_FORMAT_REMOVED_MESSAGE,
    V2_CONFIGURATION_REASON: V2_CONFIGURATION_MESSAGE,
}


async def _http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:  # noqa: RUF029
    """Return the error envelope for a routing refusal such as an unknown path or a wrong method.

    The exception's headers are kept, so a 405 still names the accepted methods in ``Allow``.
    """
    envelope = ErrorEnvelope(
        error=ErrorDetail(
            code=_HTTP_ERROR_CODES.get(exc.status_code, "http-error"),
            message=str(exc.detail),
            status=exc.status_code,
        )
    )
    return JSONResponse(status_code=exc.status_code, content=_error_content(envelope), headers=exc.headers)


def _error_content(envelope: ErrorEnvelope) -> dict[str, Any]:
    """Dump an error envelope, leaving ``details`` out when the refusal has none.

    Most refusals carry no structured context, so their body keeps the fields it always had.
    """
    content = envelope.model_dump(mode="json")
    if envelope.error.details is None:
        del content["error"]["details"]
    return content


def _repeated(values: list[str] | None) -> tuple[str, ...]:
    """Return a repeatable query parameter's values, none when it is absent."""
    return () if values is None else tuple(values)


def _optional_time(value: str | None) -> datetime | None:
    """Parse an event-list time bound when one is given."""
    return None if value is None else parse_event_time(value)


def _page_offset(value: str | None) -> int:
    """Parse the ``offset`` of the event list or a run's log without FastAPI's coercions; zero when absent."""
    return 0 if value is None else parse_bounded_integer(value, minimum=0, maximum=MAX_EVENT_OFFSET)


def _log_stage(value: str | None) -> str | None:
    """Parse the run log's ``stage`` filter; none when it is absent."""
    if value is not None and value not in LOG_STAGES:
        raise ServiceAPIError(422, "request-invalid", "the request does not match the API schema")
    return value


def _log_limit(value: str | None) -> int:
    """Parse the run log's ``limit`` without FastAPI's coercions; the default when absent."""
    if value is None:
        return DEFAULT_LOG_LIMIT
    return parse_bounded_integer(value, minimum=MIN_LIMIT, maximum=MAX_LOG_LIMIT)


def _report_limit(value: str | None) -> int:
    """Parse a plan report route's ``limit`` without FastAPI's coercions; the maximum when absent."""
    if value is None:
        return MAX_REPORT_LIMIT
    return parse_bounded_integer(value, minimum=MIN_LIMIT, maximum=MAX_REPORT_LIMIT)


def plan_router(service: RunService, authenticate: Callable[..., Principal]) -> APIRouter:
    """Return the authenticated routes of a saved plan: its review and its problem, left-out and kept lists.

    The three lists are spec 007's (contracts/sync-api.md).
    """
    router = APIRouter()

    @router.get("/runs/{run_id}/plan", responses=ERROR_RESPONSES)
    def get_plan(run_id: str, _principal: Annotated[Principal, Depends(authenticate)]) -> PlanResource:
        return service.get_plan(run_id)

    @router.get("/runs/{run_id}/plan/problems", responses=ERROR_RESPONSES)
    def get_plan_problems(  # pylint: disable=too-many-arguments,too-many-positional-arguments  # the route's filters and paging
        run_id: str,
        _principal: Annotated[Principal, Depends(authenticate)],
        offset: Annotated[str | None, Query()] = None,
        limit: Annotated[str | None, Query()] = None,
        problem_type: Annotated[str | None, Query()] = None,
        kind: Annotated[str | None, Query()] = None,
        expected_checksum: Annotated[str | None, Query()] = None,
    ) -> PlanReportPageResource:
        """Return one page of the saved plan's problems (spec 007, contracts/sync-api.md)."""
        if problem_type is not None and problem_type not in PROBLEM_TYPES:
            raise ServiceAPIError(422, "request-invalid", "the request does not match the API schema")
        return service.get_plan_report(
            run_id,
            entry="problem",
            offset=_page_offset(offset),
            limit=_report_limit(limit),
            problem_type=problem_type,
            kind=kind,
            expected_checksum=expected_checksum,
        )

    @router.get("/runs/{run_id}/plan/left-out", responses=ERROR_RESPONSES)
    def get_plan_left_out(
        run_id: str,
        _principal: Annotated[Principal, Depends(authenticate)],
        offset: Annotated[str | None, Query()] = None,
        limit: Annotated[str | None, Query()] = None,
        kind: Annotated[str | None, Query()] = None,
        expected_checksum: Annotated[str | None, Query()] = None,
    ) -> PlanReportPageResource:
        """Return one page of the records the saved plan leaves out (spec 007)."""
        return service.get_plan_report(
            run_id,
            entry="left_out",
            offset=_page_offset(offset),
            limit=_report_limit(limit),
            kind=kind,
            expected_checksum=expected_checksum,
        )

    @router.get("/runs/{run_id}/plan/kept", responses=ERROR_RESPONSES)
    def get_plan_kept(
        run_id: str,
        _principal: Annotated[Principal, Depends(authenticate)],
        offset: Annotated[str | None, Query()] = None,
        limit: Annotated[str | None, Query()] = None,
        kind: Annotated[str | None, Query()] = None,
        expected_checksum: Annotated[str | None, Query()] = None,
    ) -> PlanReportPageResource:
        """Return one page of the records the saved plan keeps without one optional relationship (spec 007)."""
        return service.get_plan_report(
            run_id,
            entry="kept",
            offset=_page_offset(offset),
            limit=_report_limit(limit),
            kind=kind,
            expected_checksum=expected_checksum,
        )

    return router


def run_logs_router(service: RunService, authenticate: Callable[..., Principal]) -> APIRouter:
    """Return the authenticated ``GET /runs/{run_id}/logs`` route (spec 012, contracts/logs-route.md)."""
    router = APIRouter()

    @router.get("/runs/{run_id}/logs", responses=ERROR_RESPONSES)
    async def read_run_logs(
        run_id: str,
        _principal: Annotated[Principal, Depends(authenticate)],
        stage: Annotated[str | None, Query()] = None,
        limit: Annotated[str | None, Query()] = None,
        offset: Annotated[str | None, Query()] = None,
    ) -> RunLogPage:
        """Return one page of the lines Sync wrote during the run, oldest first."""
        return await service.read_run_logs(
            run_id, stage=_log_stage(stage), limit=_log_limit(limit), offset=_page_offset(offset)
        )

    return router


def events_router(service: RunService, authenticate: Callable[..., Principal]) -> APIRouter:
    """Return the authenticated ``GET /events`` route (spec 012, contracts/events-route.md)."""
    router = APIRouter()

    @router.get("/events", responses=ERROR_RESPONSES)
    def list_events(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        _principal: Annotated[Principal, Depends(authenticate)],
        run_id: Annotated[str | None, Query()] = None,
        config_id: Annotated[str | None, Query()] = None,
        event_type: Annotated[list[str] | None, Query()] = None,
        related: Annotated[list[str] | None, Query()] = None,
        since: Annotated[str | None, Query()] = None,
        until: Annotated[str | None, Query()] = None,
        limit: Annotated[str | None, Query()] = None,
        offset: Annotated[str | None, Query()] = None,
        order: Annotated[EventOrder, Query()] = "asc",
    ) -> EventPage:
        """Return one page of typed events that match every given filter, oldest first or, for ``desc``, newest first."""
        return service.list_events(
            run_id=run_id,
            config_id=config_id,
            event_types=_repeated(event_type),
            related=_repeated(related),
            since=_optional_time(since),
            until=_optional_time(until),
            limit=parse_page_limit(limit),
            offset=_page_offset(offset),
            order=order,
        )

    return router


def _submit_from_thread(service: RunService, parameters: dict[str, object], idempotency_key: str) -> object:
    """Submit one flow run that is not a run from a synchronous route, which runs in a worker thread."""
    return anyio.from_thread.run(partial(service.submit_flow_run, parameters, idempotency_key=idempotency_key))


def _include_routers(
    application: FastAPI,
    service: RunService,
    authenticate: Callable[..., Principal],
    idempotency_key: Callable[..., str],
    configuration_routes: ConfigurationRoutes | None,
    *,
    schedules: ScheduleService | None,
    credential_cipher: CredentialCipher | None,
    authenticate_worker: Callable[..., Principal],
    adapter_settings: AdapterRegistrationSettings,
) -> None:
    """Add the routes built outside ``create_app``.

    They are the configurations, the schedules, the events, the run logs, the saved
    plan, the accounts, the stored credentials, the registered adapters, and the adapter
    sources of their builds.
    """
    if configuration_routes is not None:
        if isinstance(configuration_routes, ConfigurationRoutes):
            # A validation that asks for destination checks queues a job for a sync worker; the Sync
            # API never reads a destination schema itself (spec 036, FR-022).
            configuration_routes.queue_destination_checks_with(partial(_submit_from_thread, service))
        application.include_router(configuration_router(configuration_routes, authenticate, idempotency_key))
    if schedules is not None:
        application.include_router(schedule_router(schedules, authenticate, idempotency_key))
    application.include_router(events_router(service, authenticate))
    application.include_router(run_logs_router(service, authenticate))
    application.include_router(plan_router(service, authenticate))
    application.include_router(account_router(service, authenticate, idempotency_key))
    application.include_router(
        credential_router(
            CredentialActions(service, credential_cipher),
            authenticate,
            idempotency_key,
            authenticate_worker,
        )
    )
    application.include_router(
        adapter_router(
            AdapterActions(service, adapter_settings, credential_cipher),
            authenticate,
            idempotency_key,
        )
    )
    application.include_router(
        adapter_access_router(AdapterAccessActions(service, credential_cipher), authenticate, idempotency_key)
    )


_BEARER_AUTH = HTTPBearer(auto_error=False, scheme_name="BearerAuth")
WORKER_ONLY_MESSAGE = "the worker account is accepted on the worker routes only"
WORKER_REQUIRED_MESSAGE = "this route accepts the worker account only"


def _route_operation(request: Request) -> str:
    """Identify a route by its declared template, excluding user-supplied path values."""
    return f"{request.method} {request.scope['route'].path}"


def _deny_undeclared(service: RunService, principal: Principal) -> None:
    service.record_account_event(
        ACCOUNT_REFUSED,
        actor=principal.actor,
        account_id=principal.actor,
        operation="unclassified-operation",
        outcome="refused-authorization",
    )
    raise ServiceAPIError(403, "forbidden", "this operation has no authorization policy")


def _authenticator(service: RunService, resolver: PrincipalResolver) -> Callable[..., Principal]:
    """Return the dependency that resolves the bearer value of a request to its principal.

    A missing or unknown value answers ``401 unauthenticated``. An API token after its expiry date
    answers ``401 token-expired``. The ``worker`` account answers ``403 forbidden``: every route
    that uses this dependency is outside the worker routes, which use ``require_worker`` instead
    (spec 027, research R4). Every refusal is recorded, without the value.
    """
    resolve = _principal_resolver(service, resolver)

    def authenticate(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_BEARER_AUTH)],
    ) -> Principal:
        principal = resolve(request, credentials)
        if principal.worker:
            _record_refused_authorization(service, principal, request)
            raise ServiceAPIError(403, "forbidden", WORKER_ONLY_MESSAGE)
        route = _route_operation(request)
        if permission := policy.ROUTE_PERMISSIONS.get(route):
            if route.startswith("POST /runs/{run_id}/") and permission not in principal.permissions:
                service.refuse_run_permission(request.path_params["run_id"], principal, permission.value)
            require_permission(service, principal, permission)
        elif route in policy.SCHEDULE_READS:
            require_permission(service, principal, Permission.READ_PLAN_SCHEDULES, Permission.READ_WRITE_SCHEDULES)
        elif route in policy.SCHEDULE_ACTIONS:
            require_permission(service, principal, Permission.MANAGE_PLAN_SCHEDULES, Permission.MANAGE_WRITE_SCHEDULES)
        elif route == policy.RUN_CREATION:
            require_permission(service, principal, Permission.PLAN, Permission.SYNC)
        elif route == policy.RUN_CANCELLATION:
            if not principal.permissions.intersection(
                {Permission.CANCEL_PLAN, Permission.CANCEL_VERIFY, Permission.CANCEL_WRITE}
            ):
                service.refuse_run_permission(request.path_params["run_id"], principal, "cancel")
        elif route not in policy.PERSONAL_ROUTES and route not in policy.INDEPENDENTLY_AUTHORIZED:
            _deny_undeclared(service, principal)
        return principal

    return authenticate


def _signed_in(resolver: PrincipalResolver, authorization: str | None) -> bool:
    """Return whether a request on the health route carries a bearer value of an account that is accepted.

    The route needs no sign-in and declares no security scheme, so it reads the ``Authorization``
    header itself. A missing, unknown or expired value is not refused and not recorded: a
    monitoring tool polls this route. The reserved actors are not signed in, and a value that
    cannot be read gives the answer without sign-in.
    """
    scheme, _, value = (authorization or "").partition(" ")
    token = value.strip(" ") if scheme.lower() == "bearer" else ""
    if not token:
        return False
    try:
        principal = resolver.resolve(token).principal
    # The health report must answer while the product database cannot be read: the caller then
    # gets the answer without sign-in. Only the type of the error is logged.
    except Exception as error:  # pylint: disable=broad-exception-caught  # noqa: BLE001
        logger.warning("health route: the bearer value was not read", error_type=type(error).__name__)
        return False
    return principal is not None and principal.actor not in RESERVED_ACTORS


def require_worker(service: RunService, resolver: PrincipalResolver) -> Callable[..., Principal]:
    """Return the dependency of the worker routes: it accepts the ``worker`` account and no other.

    An unknown, missing or expired value is refused as by ``authenticate``. Every other account,
    an administrator included, answers ``403 forbidden`` (spec 027, FR-005). Every refusal is
    recorded, without the value.
    """
    resolve = _principal_resolver(service, resolver)

    def authenticate_worker(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_BEARER_AUTH)],
    ) -> Principal:
        principal = resolve(request, credentials)
        if not principal.worker:
            _record_refused_authorization(service, principal, request)
            raise ServiceAPIError(403, "forbidden", WORKER_REQUIRED_MESSAGE)
        return principal

    return authenticate_worker


def _record_refused_authorization(service: RunService, principal: Principal, request: Request) -> None:
    """Record a known account refused on a route, as ``require_administrator`` does; no token value."""
    service.record_account_event(
        ACCOUNT_REFUSED,
        actor=principal.actor,
        account_id=principal.actor,
        operation=request.scope["route"].path,
        outcome="refused-authorization",
    )


def _principal_resolver(
    service: RunService, resolver: PrincipalResolver
) -> Callable[[Request, HTTPAuthorizationCredentials | None], Principal]:
    """Return the step that both dependencies share: the bearer value to its principal, or a ``401``."""

    def resolve(request: Request, credentials: HTTPAuthorizationCredentials | None) -> Principal:
        token = credentials.credentials.lstrip(" ") if credentials is not None else ""
        if not token:
            service.record_authentication_refusal(request.scope["route"].path, "missing-or-invalid-authorization")
            raise ServiceAPIError(401, "unauthenticated", "a valid bearer token is required")
        resolution = resolver.resolve(token)
        if resolution.principal is not None and resolution.principal.actor in RESERVED_ACTORS:
            # A reserved actor is never a request's actor, whatever resolver is configured: only the
            # liveness reconciler acts as the actor of the automatic check and resume (spec 030,
            # research R5), and only a start of the Sync API as the actor that installs the listed
            # adapter versions (spec 031).
            service.record_authentication_refusal(request.scope["route"].path, "reserved-actor")
            raise ServiceAPIError(401, "unauthenticated", "a valid bearer token is required")
        if resolution.principal is not None:
            return resolution.principal
        if resolution.refusal == "token-expired":
            service.record_authentication_refusal(request.scope["route"].path, "expired-bearer-token")
            raise ServiceAPIError(401, "token-expired", "the API token has expired")
        service.record_authentication_refusal(request.scope["route"].path, "invalid-bearer-token")
        raise ServiceAPIError(401, "unauthenticated", "a valid bearer token is required")

    return resolve


class RedactionScopeMiddleware:  # pylint: disable=too-few-public-methods
    """Bind one redaction registry for each request (spec 027, research R6).

    A stored value that the Sync API decrypts while it answers a request is added to this
    registry by `CredentialCipher.decrypt` before it is returned, so each message, answer and
    log line of the request is redacted with it. The registry ends with the request, so the
    value is in no list while another request is answered. The work that the application does
    outside a request (its start, the liveness loop) has no registry: a decryption there must
    bind its own `redaction_scope`.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass an HTTP request on inside a new redaction scope.

        Every other scope is passed on with no registry: the `lifespan` scope lasts until the
        process stops, so a registry bound for it would keep its values for that long.
        """
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        with redaction_scope():
            await self._app(scope, receive, send)


def _account_reader(service: RunService) -> AccountReader:
    """Return the account read of the presentation; the service is asked only when an answer names an account."""

    def read_accounts(account_ids: Sequence[str]) -> Mapping[str, Account]:
        return service.read_accounts(account_ids)

    return read_accounts


def _run_adapter_start(adapter_start: Callable[[], Sequence[object]]) -> Sequence[object]:
    """Run one pass of the install of the listed adapter versions, in the redaction registry of a pass."""
    with redaction_scope():
        return adapter_start()


async def _adapter_start_loop(adapter_start: Callable[[], Sequence[object]]) -> None:
    """Run the pass at start, then again every `PENDING_RETRY_SECONDS` while an install stays pending (FR-097)."""
    while True:
        try:
            pending = await to_thread(_run_adapter_start, adapter_start)
        except CancelledError:  # pylint: disable=try-except-raise
            raise
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # The pass records its own refusals; this is an error that it did not expect.
            logger.error("listed adapter versions not installed: %s", type(exc).__name__)  # noqa: TRY400
            pending = (exc,)
        if not pending:
            return
        await sleep(PENDING_RETRY_SECONDS)


# How long the application waits after a failed match of the schedules before the next attempt (spec 041, FR-014).
SCHEDULE_MATCH_RETRY_SECONDS = 60


async def _schedule_match_loop(schedules: ScheduleService) -> None:
    """Match the schedules with Prefect, again `SCHEDULE_MATCH_RETRY_SECONDS` after each failure, until a success.

    It runs on the event loop, not in a thread. The calls to the product store are synchronous, as
    those of the liveness loop are, so the application serves nothing during each of them. It serves
    between two schedules, and while an attempt waits, as for an answer of Prefect. The task ends at
    its next pause or at once during a wait, when the application stops and cancels it.
    """
    while True:
        try:
            failed = await schedules.start()
        except CancelledError:  # pylint: disable=try-except-raise
            raise
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # The attempt logs and returns its own failures; this is an error that it did not expect.
            logger.error("schedules not matched after the start: %s", type(exc).__name__)  # noqa: TRY400
            failed = exc
        if failed is None:
            return
        await sleep(SCHEDULE_MATCH_RETRY_SECONDS)


def _lifespan(
    reconciler: RunLivenessReconciler | None,
    schedules: ScheduleService | None,
    adapter_start: Callable[[], Sequence[object]] | None = None,
) -> Any:
    """Return the lifespan of the application: the steps of its start, then the liveness loop until it stops.

    With ``adapter_start``, the pass that installs the listed adapter versions runs in a thread, and
    again every `PENDING_RETRY_SECONDS` while one stays pending; the start does not wait for it.
    With ``schedules``, `_schedule_match_loop` runs in the background; the start does not wait for it.
    """

    @asynccontextmanager
    async def lifespan(_application: FastAPI):
        task = None
        start_task = None if adapter_start is None else create_task(_adapter_start_loop(adapter_start))
        match_task = None if schedules is None else create_task(_schedule_match_loop(schedules))
        if reconciler is not None:

            async def reconcile_loop() -> None:
                while True:
                    try:
                        await reconciler.reconcile_once()
                        if schedules is not None:
                            await schedules.match_paused_schedules()
                    except CancelledError:  # pylint: disable=try-except-raise
                        raise
                    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
                        logger.error("service liveness iteration failed: %s", type(exc).__name__)  # noqa: TRY400
                    await sleep(reconciler.cadence_seconds)

            task = create_task(reconcile_loop())
        try:
            yield
        finally:
            for running in (task, start_task, match_task):
                if running is not None:
                    running.cancel()
                    with suppress(CancelledError):
                        await running

    return lifespan


class HealthReporter(Protocol):
    """What the health route reads: `HealthChecker` in a served process, a fake in a test."""

    async def report(self) -> HealthResource:
        """Return the latest health report."""
        ...


def create_app(
    service: RunService,
    resolver: PrincipalResolver,
    configuration_routes: ConfigurationRoutes | None = None,
    reconciler: RunLivenessReconciler | None = None,
    *,
    schedules: ScheduleService | None = None,
    credential_cipher: CredentialCipher | None = None,
    health_checker: HealthReporter | None = None,
    adapter_settings: AdapterRegistrationSettings | None = None,
    listed_adapters: Sequence[MaintainedAdapter] = (),
) -> FastAPI:
    """Create the service application from explicit providers.

    ``GET /health`` answers the report of ``health_checker``. Without one, as in a test that does
    not exercise the route, it answers the 503 ``service-unavailable`` envelope; it never builds a
    client of a real component.

    With ``schedules``, the application serves the schedule routes. After the API process starts, a
    background task stops the schedules that can no longer run and makes the Prefect schedules match
    the stored schedules, and repeats both until they succeed (spec 021, research R6, R8 and R13).

    The stored credential routes are always served. Without ``credential_cipher``, which holds the
    key of ``INFRAHUB_SYNC_ENCRYPTION_KEY``, they list and show credentials and answer every change
    with ``503 credential-key-not-configured`` (spec 027). A Sync API process always has the key
    (``serve.build_process_service``); only an application built in a test has none.

    The adapter routes are always served. ``adapter_settings`` holds what an install checks an
    adapter file against. Without it, the application reads the settings of the process once, here:
    the limits from the environment and the provided libraries from the Sync package. A test passes
    its own.

    ``listed_adapters`` is the list of maintained adapters of the Sync package. When it names an
    adapter, the application installs the listed versions that bootstrap or the migration needs,
    after its start and every 300 seconds while one stays pending (spec 031, FR-031, FR-032,
    FR-097). A test that passes none starts no such pass.

    Raises:
        ValueError: A service setting such as ``INFRAHUB_SYNC_AUTOMATIC_RESUME`` holds a value that
            is not accepted, so the service does not start.
    """
    validate_settings()
    adapter_settings = process_adapter_settings() if adapter_settings is None else adapter_settings
    adapter_start = (
        partial(
            converge_listed_adapters,
            service.accounts.projection,
            AdapterActions(service, adapter_settings, credential_cipher),
            tuple(listed_adapters),
            provided=adapter_settings.provided,
            machine=platform.machine(),
            now=service.accounts.now,
        )
        if listed_adapters
        else None
    )

    async def require_declared_route(request: Request) -> None:
        if _route_operation(request) not in policy.DECLARED_ROUTES:
            principal = _principal_resolver(service, resolver)(request, await _BEARER_AUTH(request))
            _deny_undeclared(service, principal)

    application = FastAPI(
        dependencies=[Depends(require_declared_route)],
        title="Infrahub Sync API",
        version=installed_server_version(),
        lifespan=_lifespan(reconciler, schedules, adapter_start),
    )
    authenticate = _authenticator(service, resolver)

    def idempotency_key(value: Annotated[str | None, Header(alias="Idempotency-Key")] = None) -> str:
        if value is None or not value.strip():
            raise ServiceAPIError(422, "idempotency-key-required", "a non-empty Idempotency-Key header is required")
        return value

    application.add_exception_handler(ServiceAPIError, _service_error)  # ty: ignore[invalid-argument-type]

    @application.exception_handler(ConfigurationAPIError)
    async def configuration_error(_request: Request, exc: ConfigurationAPIError) -> JSONResponse:  # noqa: RUF029
        """Return a safe configuration refusal with its structured reason."""
        envelope = ConfigErrorEnvelope(
            error=ConfigErrorDetail(
                code=f"configs-{exc.family}",
                message=_CONFIGURATION_REFUSAL_MESSAGES.get(
                    exc.reason, "the configuration service refused the request"
                ),
                status=exc.status,
                family=exc.family,
                reason=exc.reason,
                details=exc.details,
            )
        )
        return JSONResponse(status_code=exc.status, content=envelope.model_dump(mode="json"))

    @application.exception_handler(InvalidCursorError)
    async def invalid_cursor(_request: Request, exc: InvalidCursorError) -> JSONResponse:  # noqa: RUF029
        """Refuse a paging cursor that does not decode or was issued for other filters."""
        envelope = ErrorEnvelope(error=ErrorDetail(code="invalid-cursor", message=exc.message, status=422))
        return JSONResponse(status_code=422, content=_error_content(envelope))

    @application.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError) -> JSONResponse:  # noqa: RUF029
        envelope = ErrorEnvelope(
            error=ErrorDetail(code="request-invalid", message="the request does not match the API schema", status=422)
        )
        return JSONResponse(status_code=422, content=_error_content(envelope))

    # TODO: Starlette types a handler's exception as `Exception`; drop the ignore once ty accepts a narrower one.
    application.add_exception_handler(StarletteHTTPException, _http_error)  # ty: ignore[invalid-argument-type]

    @application.get("/version")
    def get_version() -> VersionResource:
        """Return the installed server and Infrahub SDK versions and the supported unstable API versions."""
        return VersionResource(
            server_version=installed_server_version(),
            api_versions=API_VERSIONS,
            stability=API_STABILITY,
            sdk_version=installed_sdk_version(),
        )

    # A 503 carries the unhealthy report, or the error envelope when there is no report: no
    # health checker is configured, or the route fails before the report is built.
    @application.get(
        "/health",
        response_model=HealthResource,
        responses={503: {"model": HealthResource | ErrorEnvelope}},
    )
    async def get_health(request: Request) -> JSONResponse:
        """Return the health of the components and workers, without authentication (spec 029).

        The check ``adapters`` names the adapters, their versions and the cause codes only for a
        signed-in caller; any other caller gets its status and its counts (spec 031, FR-034a).
        """
        return await health_answer(signed_in=_signed_in(resolver, request.headers.get("authorization")))

    # A monitoring tool can ask with HEAD: the same status and headers, and the server sends no body.
    # Left out of the OpenAPI document, which keeps one operation for the report.
    @application.head("/health", include_in_schema=False)
    async def head_health() -> JSONResponse:
        """Answer `GET /health`'s status and headers for a HEAD request."""
        return await health_answer(signed_in=False)

    async def health_answer(*, signed_in: bool) -> JSONResponse:
        if health_checker is None:
            raise ServiceAPIError(503, "service-unavailable", "the Sync service is temporarily unavailable")
        report = await health_checker.report()
        content = report.model_dump(mode="json")
        if report.adapters is not None and not signed_in:
            content["adapters"] = report.adapters.without_names().model_dump(
                mode="json", exclude={"versions", "ready", "preheat_errors", "pending"}
            )
        return JSONResponse(
            status_code=200 if report.status == "healthy" else 503,
            content=content,
            headers={"Cache-Control": "no-store"},
        )

    # Added before `contain_unhandled_error`, so it runs inside it: every JSON answer of a route or
    # of an exception handler passes through it, and a failed account read answers that 503.
    application.add_middleware(AccountNameMiddleware, read_accounts=_account_reader(service))

    @application.middleware("http")
    async def contain_unhandled_error(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        try:
            return await call_next(request)
        except Exception as exc:  # pylint: disable=broad-exception-caught  # noqa: BLE001
            logger.error(  # noqa: TRY400 - raw traceback text must not cross this log boundary.
                "Sync API request failed: %s", type(exc).__name__
            )
        envelope = ErrorEnvelope(
            error=ErrorDetail(
                code="service-unavailable",
                message="the Sync service is temporarily unavailable",
                status=503,
            )
        )
        return JSONResponse(status_code=503, content=_error_content(envelope))

    @application.get("/me", responses=ERROR_RESPONSES)
    def get_me(principal: Annotated[Principal, Depends(authenticate)]) -> PrincipalResource:
        """Return the caller's actor name and administrator flag; performs no other action."""
        return PrincipalResource(
            # A principal of the product store carries its account name; the identifier in
            # `actor` is never shown.
            actor=principal.actor if principal.name is None else principal.name,
            administrator=principal.administrator,
            roles=tuple(sorted(principal.roles)),
            handoff_required_for=service.accounts.projection.handoff_required_for(principal.actor)
            if principal.delegated_credentials
            else (),
            permissions=tuple(sorted(principal.permissions)),
        )

    @application.post("/runs", status_code=202, response_model=RunResource, responses=ERROR_RESPONSES)
    async def create_run(
        body: CreateRunRequest,
        principal: Annotated[Principal, Depends(authenticate)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> JSONResponse:
        status, content = await service.create_run(body, principal, key)
        return JSONResponse(status_code=status, content=content)

    @application.get("/runs", responses=ERROR_RESPONSES)
    def list_runs(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        _principal: Annotated[Principal, Depends(authenticate)],
        config_id: Annotated[str | None, Query(pattern=CONFIG_ID_PATTERN)] = None,
        registry_version: Annotated[str | None, Query()] = None,
        trigger_type: Annotated[str | None, Query()] = None,
        schedule_id: Annotated[str | None, Query()] = None,
        limit: Annotated[str | None, Query()] = None,
        cursor: Annotated[str | None, Query()] = None,
    ) -> RunPage:
        """Return one page of runs, newest first, optionally for one configuration, version, trigger or schedule."""
        version = (
            None
            if registry_version is None
            else parse_bounded_integer(registry_version, minimum=1, maximum=MAX_REGISTRY_VERSION)
        )
        return service.list_runs(
            config_id=config_id,
            registry_version=version,
            trigger_type=trigger_type,
            schedule_id=schedule_id,
            cursor=cursor,
            limit=parse_page_limit(limit),
        )

    @application.get("/runs/{run_id}", responses=ERROR_RESPONSES)
    async def get_run(run_id: str, _principal: Annotated[Principal, Depends(authenticate)]) -> RunResource:
        observations = await reconciler.reconcile_run(run_id) if reconciler is not None else {}
        return await service.get_run(run_id, observations)

    @application.get("/runs/{run_id}/results", responses=ERROR_RESPONSES)
    def get_results(run_id: str, _principal: Annotated[Principal, Depends(authenticate)]) -> ResultsResource:
        return service.get_results(run_id)

    @application.get(
        "/runs/{run_id}/artifacts",
        responses=ERROR_RESPONSES,
    )
    def list_artifacts(run_id: str, _principal: Annotated[Principal, Depends(authenticate)]) -> ArtifactListResource:
        return service.list_artifacts(run_id)

    @application.get("/runs/{run_id}/artifacts/{artifact_id}", responses=ERROR_RESPONSES)
    def get_artifact(
        run_id: str, artifact_id: str, _principal: Annotated[Principal, Depends(authenticate)]
    ) -> Response:
        data, media_type, digest = service.get_artifact(run_id, artifact_id)
        return Response(content=data, media_type=media_type, headers={"Digest": f"sha-256={digest}"})

    @application.post("/runs/{run_id}/verify", status_code=202, response_model=RunResource, responses=ERROR_RESPONSES)
    async def verify_run(
        run_id: str,
        body: VerifyRunRequest,
        principal: Annotated[Principal, Depends(authenticate)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> JSONResponse:
        status, content = await service.verify_run(run_id, body, principal, key)
        return JSONResponse(status_code=status, content=content)

    @application.post("/runs/{run_id}/apply", status_code=202, response_model=RunResource, responses=ERROR_RESPONSES)
    async def apply_run(
        run_id: str,
        body: ApplyRunRequest,
        principal: Annotated[Principal, Depends(authenticate)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> JSONResponse:
        status, content = await service.apply_run(run_id, body, principal, key)
        return JSONResponse(status_code=status, content=content)

    @application.post("/runs/{run_id}/resume", status_code=202, response_model=RunResource, responses=ERROR_RESPONSES)
    async def resume_run(
        run_id: str,
        body: ResumeRunRequest,
        principal: Annotated[Principal, Depends(authenticate)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> JSONResponse:
        """Resume an interrupted write from the run's saved position, after a `verify` passed (spec 016)."""
        status, content = await service.resume_run(run_id, body, principal, key)
        return JSONResponse(status_code=status, content=content)

    @application.post(
        "/runs/{run_id}/cancel",
        status_code=202,
        response_model=RunResource,
        responses={
            # A run with nothing running whose plan finished is withdrawn in the request itself.
            200: {"model": RunResource, "description": "The finished plan was withdrawn; the run is cancelled."},
            **ERROR_RESPONSES,
        },
    )
    async def cancel_run(
        run_id: str,
        body: CancelRunRequest,
        principal: Annotated[Principal, Depends(authenticate)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> JSONResponse:
        status, content = await service.cancel_run(run_id, body, principal, key)
        return JSONResponse(status_code=status, content=content)

    _include_routers(
        application,
        service,
        authenticate,
        idempotency_key,
        configuration_routes,
        schedules=schedules,
        credential_cipher=credential_cipher,
        authenticate_worker=require_worker(service, resolver),
        adapter_settings=adapter_settings,
    )
    # Added last, so it is the outermost middleware: the registry is bound before any route,
    # exception handler or other middleware of the request runs, and all of them share it.
    application.add_middleware(RedactionScopeMiddleware)

    return application
