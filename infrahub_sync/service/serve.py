"""Run the optional Sync HTTP service with environment-owned providers."""

from __future__ import annotations

import os
import platform
from functools import partial
from typing import TYPE_CHECKING, Any

import structlog
import uvicorn
from prefect.client.orchestration import get_client
from prefect.settings import get_current_settings

from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.execution import collect_secret_values
from infrahub_sync.log import configure_service_logging
from infrahub_sync.product_store.accounts import DuplicateCredentialError, EnvironmentAccountConflictError

from .adapter_health import adapters_health, log_adapters_at_start
from .app import create_app
from .auth import WORKER_ACCOUNT_NAME, StoreAccountResolver, apply_admin_account, apply_worker_account
from .bootstrap import BootstrapError, ensure_setup
from .config_routes import ConfigurationRoutes
from .credential_crypto import CredentialCipher
from .credentials import no_account_hash
from .health import (
    Check,
    DependencyCheck,
    HealthChecker,
    adapters_check,
    database_check,
    object_store_check,
    task_manager_check,
    task_manager_db_check,
)
from .liveness import LivenessPolicy, RunLivenessReconciler
from .maintained_adapters import packaged_maintained_adapters
from .orchestration import (
    CancellationResult,
    DeploymentSchedule,
    Observation,
    ObservedDeploymentSchedule,
    PoolStatus,
    PrefectOrchestration,
    RunLogRead,
    Submission,
)
from .prefect_ui import prefect_ui_url_from_environment
from .schedules import ScheduleService
from .service import RunService
from .settings import (
    ADMIN_ACCOUNT_PASSWORD_ENV,
    ADMIN_ACCOUNT_TOKEN_ENV,
    ENCRYPTION_KEY_ENV,
    WORKER_TOKEN_ENV,
    AccountSettingsError,
    CredentialSettingsError,
    HealthSettingsError,
    admin_account_settings,
    credential_settings,
    encryption_key,
    health_check_timeout_seconds,
    health_min_workers,
    session_idle_seconds,
    web_directory,
    worker_account_token,
)
from .start_check import StartRefusedError, check_bootstrap_record
from .storage import S3_BUCKET_ENV, _database_url, _required_setting, service_product_projection
from .trust_store import TrustStoreError, install_custom_ca_bundle
from .web import create_site

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fastapi import FastAPI
    from starlette.applications import Starlette

    from infrahub_sync.product_store import ProductProjection

# The write targets of a schedule that this build can run. A request for another write target
# is refused with ``schedule-setting-not-available``.
DELIVERED_SCHEDULE_WRITE_TARGETS: frozenset[str] = frozenset({"branch-review", "default-branch"})

# Named, not `__name__`: under `python -m`, this module is `__main__`, which is outside the
# `infrahub_sync` package logger, so its lines would not get the format of the other ones.
logger = structlog.get_logger("infrahub_sync.service.serve")


class _ClientPerCallOrchestration:
    """Keep Prefect client ownership inside each asynchronous API operation."""

    async def submit(self, parameters: dict[str, object], *, idempotency_key: str) -> Submission:
        async with get_client() as client:
            return await PrefectOrchestration(client).submit(parameters, idempotency_key=idempotency_key)

    async def observe(self, flow_run_id: str) -> Observation:
        async with get_client() as client:
            return await PrefectOrchestration(client).observe(flow_run_id)

    async def pool_status(self, work_pool_name: str, now: Any) -> PoolStatus:
        async with get_client() as client:
            return await PrefectOrchestration(client).pool_status(work_pool_name, now)

    async def cancel(self, flow_run_id: str) -> CancellationResult:
        async with get_client() as client:
            return await PrefectOrchestration(client).cancel(flow_run_id)

    async def read_logs(self, flow_run_ids: Sequence[str]) -> RunLogRead:
        async with get_client() as client:
            return await PrefectOrchestration(client).read_logs(flow_run_ids)

    async def read_schedules(self) -> tuple[ObservedDeploymentSchedule, ...]:
        async with get_client() as client:
            return await PrefectOrchestration(client).read_schedules()

    async def create_schedule(self, schedule: DeploymentSchedule) -> str:
        async with get_client() as client:
            return await PrefectOrchestration(client).create_schedule(schedule)

    async def update_schedule(self, orchestrator_id: str, schedule: DeploymentSchedule) -> None:
        async with get_client() as client:
            await PrefectOrchestration(client).update_schedule(orchestrator_id, schedule)

    async def delete_schedule(self, orchestrator_id: str) -> None:
        async with get_client() as client:
            await PrefectOrchestration(client).delete_schedule(orchestrator_id)

    async def create_scheduled_runs(self) -> None:
        async with get_client() as client:
            await PrefectOrchestration(client).create_scheduled_runs()


class HealthSettingMissingError(Exception):
    """A health check cannot run because a setting of its component is absent or refused."""

    def __init__(self) -> None:
        super().__init__("a setting of this component is absent or refused")


def _missing_setting_check() -> Check:
    async def check() -> None:  # noqa: RUF029 - the checker awaits every check.
        raise HealthSettingMissingError

    return check


def health_checks(environ: Mapping[str, str], limit: int, prefect_api_url: str | None) -> list[DependencyCheck]:
    """Build the four component checks from the settings the product store and Prefect use.

    In a served process the product projection is built first from the same settings, and it
    stops start-up when one is refused, so a refused setting reaches this function only when a
    test built the API with a fake projection. Such a component then reports `down` with
    `unknown_error` instead of adding a start-up failure; no message names a value.
    """
    names_missing: list[str] = []
    try:
        database = database_check(_database_url(environ), limit)
    except ValueError:
        names_missing.append("database")
        database = _missing_setting_check()
    try:
        object_store = object_store_check(environ, _required_setting(environ, S3_BUCKET_ENV), limit)
    except ValueError:
        names_missing.append("object_store")
        object_store = _missing_setting_check()
    if prefect_api_url:
        task_manager = task_manager_check(prefect_api_url, limit)
        task_manager_db = task_manager_db_check(prefect_api_url, limit)
    else:
        names_missing.extend(("task_manager", "task_manager_db"))
        task_manager = task_manager_db = _missing_setting_check()
    for name in names_missing:
        logger.warning("health check has no usable setting", component=name)
    return [
        DependencyCheck("database", database),
        DependencyCheck("object_store", object_store),
        DependencyCheck("task_manager", task_manager),
        DependencyCheck("task_manager_db", task_manager_db),
    ]


def build_app(
    *,
    projection_factory: Any = service_product_projection,
    resolver_factory: Any = None,
    run_service_factory: Any = RunService,
    configuration_routes_factory: Any = ConfigurationRoutes,
    app_factory: Any = create_app,
    start_check: Any = check_bootstrap_record,
    schedule_service_factory: Any = ScheduleService,
) -> FastAPI:
    """Construct the service app from its environment-owned durable storage profile.

    The CA bundle is installed here, before any client exists, so `main()` and an ASGI server
    that calls this factory (`uvicorn --factory`, as `dev.api` does) trust the same certificates.

    ``start_check`` runs here too, after these settings are validated and before the projection
    initializes the product schema. The default only reads the bootstrap record, so a start that it
    refuses changes nothing in the database (spec 018 FR-007b). `main()` passes `ensure_setup`,
    which runs the setup when the record or the setup hash does not match (spec 041).

    Without a ``resolver_factory``, the ``admin`` account of the store is made to match
    ``INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD`` and ``INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN``, the
    password is removed from the environment of the process, and callers are resolved from the
    accounts of the store. When ``INFRAHUB_SYNC_WORKER_TOKEN`` is set, the ``worker`` account is
    made to match it too. ``INFRAHUB_SYNC_ENCRYPTION_KEY`` gives the credential routes their key.

    This factory accepts an environment without the key or without the worker token, for an
    application that a test builds in its own process: it then logs each missing variable, the
    credential routes answer every change with ``503 credential-key-not-configured``, and no
    ``worker`` account is applied. A Sync API process never starts that way:
    ``build_process_service`` refuses a start without either variable before it calls this
    factory.

    Raises:
        TrustStoreError: when the CA directory holds a private key or an unreadable certificate.
        AccountSettingsError: when a variable of the ``admin`` account or the idle period of a
            session holds a value that is not accepted, or when another account already has the
            token of ``admin`` as an API token. The message names the variable. Its subclass
            ``CredentialSettingsError`` when the encryption key or the worker token is not
            accepted, when another
            account already holds it, or when an account named ``worker`` exists that the
            environment does not manage.
        StartRefusedError: when the bootstrap record is missing or names another Sync version
            or work pool, or cannot be read.
        HealthSettingsError: when ``INFRAHUB_SYNC_HEALTH_CHECK_TIMEOUT`` or
            ``INFRAHUB_SYNC_HEALTH_MIN_WORKERS`` holds a value that is not accepted; it is raised
            before the bootstrap record is read. The message names the variable.
    """
    install_custom_ca_bundle()
    policy = LivenessPolicy.from_environment(worker_query_seconds=os.environ.get("PREFECT_WORKER_QUERY_SECONDS", "10"))
    health_timeout = health_check_timeout_seconds()
    health_minimum = health_min_workers()
    # Validated before any dependency is built, so a bad address stops start-up with no side effect.
    prefect_ui_url = prefect_ui_url_from_environment()
    admin_account = admin_account_settings() if resolver_factory is None else None
    worker_token = worker_account_token() if resolver_factory is None else None
    # A process start has the key: `build_process_service` refuses a start without it. Only an
    # application built in a test gets here without one, and its credential routes answer `503`.
    credential_key = encryption_key()
    if credential_key is None:
        logger.warning("stored credentials cannot be changed: the variable is not set", variable=ENCRYPTION_KEY_ENV)
    idle_seconds = session_idle_seconds()
    work_pool = os.environ.get("INFRAHUB_SYNC_SERVICE_WORK_POOL", "default")
    start_check(work_pool)
    projection = projection_factory()
    if admin_account is None:
        resolver = resolver_factory()
    else:
        try:
            apply_admin_account(projection, admin_account)
        except DuplicateCredentialError:
            msg = f"{ADMIN_ACCOUNT_TOKEN_ENV} is the value of an API token of another account; choose another value"
            raise AccountSettingsError(msg) from None
        # Removed before the secret values are collected below: the password is in no list of
        # secret values, so no free-text check can be used to test candidate passwords.
        os.environ.pop(ADMIN_ACCOUNT_PASSWORD_ENV, None)
        # Made now, so the first sign-in with an unknown name does not compute it and take
        # longer than a sign-in with a known name.
        no_account_hash()
        _apply_worker_account(projection, worker_token)
        resolver = StoreAccountResolver(
            projection, idle_seconds=idle_seconds, admin_token=admin_account.token, worker_token=worker_token
        )
    # The configuration diagnostics quote declared keys, so this surface needs the ordinary
    # environment secrets as well as the `admin` token that the environment defines.
    configuration_secrets = tuple(dict.fromkeys((*collect_secret_values(), *resolver.secret_values)))
    configuration_routes = configuration_routes_factory(product_projection=projection, secrets=configuration_secrets)
    orchestration = _ClientPerCallOrchestration()
    service = run_service_factory(
        projection,
        orchestration,
        secrets=resolver.secret_values,
        cancellation_recovery_seconds=policy.stall_threshold_seconds,
        prefect_ui_url=prefect_ui_url,
    )
    # The adapter versions that no longer fit this Sync release, and the configurations that use
    # none: one log line for each at start, and the health check `adapters` (spec 031, FR-034).
    provided_libraries = packaged_provided_libraries()
    machine = platform.machine()
    log_adapters_at_start(projection, provided=provided_libraries, machine=machine)
    # Built after the projection, which has already refused any bad database or S3 setting.
    health_checker = HealthChecker(
        checks=health_checks(os.environ, health_timeout, get_current_settings().api.url),
        pool_reader=partial(orchestration.pool_status, work_pool),
        minimum=health_minimum,
        check_timeout=health_timeout,
        adapters_reader=adapters_check(
            partial(adapters_health, projection, provided=provided_libraries, machine=machine)
        ),
    )
    reconciler = RunLivenessReconciler(
        projection,
        orchestration,
        policy,
        work_pool,
        # The reconciler submits the automatic check and resume through the run service.
        submitter=service,
    )
    schedules = schedule_service_factory(
        projection,
        orchestration,
        resolver,
        delivered_write_targets=DELIVERED_SCHEDULE_WRITE_TARGETS,
        secrets=resolver.secret_values,
    )
    # The list of maintained adapters of the Sync package (spec 031, T272). An empty list starts no
    # pass of the install of listed versions (T273).
    listed_adapters = packaged_maintained_adapters()
    return app_factory(
        service,
        resolver,
        configuration_routes,
        reconciler,
        schedules=schedules,
        health_checker=health_checker,
        credential_cipher=None if credential_key is None else CredentialCipher(credential_key),
        **({"listed_adapters": listed_adapters} if listed_adapters else {}),
    )


def _apply_worker_account(projection: ProductProjection, token: str | None) -> None:
    """Apply the ``worker`` account of ``INFRAHUB_SYNC_WORKER_TOKEN``, or log that none is applied.

    Raises:
        CredentialSettingsError: an account named ``worker`` exists that the environment does not
            manage, or another account already has the worker token as an API token. The message
            names the account or the variable, never a value.
    """
    if token is None:
        # Only an application built in a test: `build_process_service` refuses a process start
        # without the variable.
        logger.warning("worker account not applied: the variable is not set", variable=WORKER_TOKEN_ENV)
        return
    try:
        apply_worker_account(projection, token)
    except EnvironmentAccountConflictError:
        msg = (
            f"an account named {WORKER_ACCOUNT_NAME} exists that the environment does not manage; "
            f"{WORKER_TOKEN_ENV} defines that account, so delete the existing account"
        )
        raise CredentialSettingsError(msg) from None
    except DuplicateCredentialError:
        msg = f"{WORKER_TOKEN_ENV} is the value of an API token of another account; choose another value"
        raise CredentialSettingsError(msg) from None


def build_service(
    *,
    projection_factory: Any = service_product_projection,
    resolver_factory: Any = None,
    run_service_factory: Any = RunService,
    configuration_routes_factory: Any = ConfigurationRoutes,
    app_factory: Any = create_app,
    start_check: Any = check_bootstrap_record,
    schedule_service_factory: Any = ScheduleService,
) -> Starlette:
    """Construct the served application: the Sync API under ``/api`` and the web interface elsewhere.

    The factories and ``start_check`` pass through to ``build_app`` unchanged. ``INFRAHUB_SYNC_WEB_DIRECTORY`` is read
    here, once; when it names no built web interface, only the API is served.

    Raises:
        TrustStoreError: when the CA directory holds a private key or an unreadable certificate.
        AccountSettingsError: when a variable of the ``admin`` account or the idle period of a
            session holds a value that is not accepted.
        StartRefusedError: when the bootstrap record does not name this version and work pool.
    """
    api = build_app(
        projection_factory=projection_factory,
        resolver_factory=resolver_factory,
        run_service_factory=run_service_factory,
        configuration_routes_factory=configuration_routes_factory,
        app_factory=app_factory,
        start_check=start_check,
        schedule_service_factory=schedule_service_factory,
    )
    return create_site(api, web_directory())


def build_process_service(*, start_check: Any = check_bootstrap_record) -> Starlette:
    """Construct the application that a Sync API process serves, or refuse the start.

    It is the factory of every process start: ``main`` calls it, and so does an ASGI server that
    is given a factory (``uvicorn --factory``, as ``dev.api`` does). ``INFRAHUB_SYNC_ENCRYPTION_KEY``
    and ``INFRAHUB_SYNC_WORKER_TOKEN`` are required here, and they are checked before anything is
    built, so a refused start opens no database.

    From here on, the process prints its log lines through a handler of its own, because the import of
    the setup loads the part of Prefect that adds a handler to the root logger.

    ``start_check`` receives the work pool. An ASGI server passes none, and gets the check that only
    reads the bootstrap record; ``main`` passes the one that runs the setup (spec 041, FR-016).

    Raises:
        CredentialSettingsError: the encryption key is unset, empty, not base64 or not 32 bytes
            once decoded; or the worker token is unset, empty or not accepted, or equals the token
            of the ``admin`` account. The message names the variable, never a value.
        TrustStoreError: when the CA directory holds a private key or an unreadable certificate.
        AccountSettingsError: when a variable of the ``admin`` account or the idle period of a
            session holds a value that is not accepted.
        StartRefusedError: when the bootstrap record does not name this version and work pool.
        BootstrapError: when ``start_check`` runs the setup and a step of it fails.
    """
    configure_service_logging(own_handler=True)
    credential_settings()
    return build_service(start_check=start_check)


def main() -> None:
    """Set up the deployment when it is needed, then serve the Sync API and the web interface.

    Prefect workers are separate processes. A start without ``INFRAHUB_SYNC_ENCRYPTION_KEY`` or
    ``INFRAHUB_SYNC_WORKER_TOKEN``, or with a value that is not accepted, exits with a message that
    names the variable. A failed setup exits with status 1 after the line ``refused: <failure family>``.
    """
    try:
        app = build_process_service(start_check=ensure_setup)
    except (TrustStoreError, AccountSettingsError, HealthSettingsError, StartRefusedError) as error:
        raise SystemExit(str(error)) from None
    except BootstrapError as error:
        logger.error("refused: %s", error.family)  # noqa: TRY400 - the family is the whole report.
        raise SystemExit(1) from None
    uvicorn.run(app, host=os.environ.get("INFRAHUB_SYNC_SERVICE_HOST", "127.0.0.1"), port=8000)


if __name__ == "__main__":
    main()
