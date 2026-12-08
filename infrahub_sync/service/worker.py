"""Run the service ProcessWorker with a canonical self-hosted Prefect identity.

A worker has one of two roles (spec 031, FR-068c). A ``sync`` worker, the default, polls the service
work pool and admits only flow runs of the service deployment with no ``build_job_id``. A ``build``
worker polls the build work pool and admits only flow runs of the build deployment whose one
parameter is ``build_job_id``. Only the build worker has the build network settings
(``INFRAHUB_SYNC_BUILD_INDEX_URL``, ``INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`` and
``INFRAHUB_SYNC_BUILD_NETRC_FILE``): a ``sync`` worker whose environment sets one refuses to start,
because a run loads adapter code that would read them.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import signal
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from typing import TYPE_CHECKING, Any, ClassVar, Final, Literal, cast
from uuid import UUID, uuid4

import anyio
import httpx
from prefect.client.schemas.objects import Worker, WorkerStatus
from prefect.exceptions import ObjectNotFound
from prefect.logging.loggers import PrefectLogAdapter
from prefect.settings import get_current_settings
from prefect.utilities.processutils import command_to_string, get_sys_executable
from prefect.workers.process import ProcessJobConfiguration, ProcessWorker, ProcessWorkerResult
from pydantic import PrivateAttr

from .orchestration import BUILD_DEFINITION, SERVICE_DEFINITION, SERVICE_WORKER_NAME_PREFIX, is_build_job
from .orchestration import BUILD_JOB_PARAMETER as _BUILD_JOB_PARAMETER
from .settings import build_network_variables_set
from .start_check import StartRefusedError, check_bootstrap_record
from .trust_store import TrustStoreError, install_custom_ca_bundle
from .worker_alive import alive_file_path, remove_alive_file, run_alive_writer

if TYPE_CHECKING:
    import logging
    from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence

    from anyio.abc import TaskStatus
    from opsmill_prefect_extras.workflows import WorkflowDefinition
    from prefect.client.schemas.objects import Flow as APIFlow
    from prefect.client.schemas.objects import FlowRun, WorkPool
    from prefect.client.schemas.responses import DeploymentResponse

_IDENTITY_ERROR = "service worker identity is unavailable"
_WORKER_PAGE_SIZE = 200
_NOT_ADMITTED = "flow run was not admitted as the service deployment"
WorkerRole = Literal["sync", "build"]
ROLES: Final = ("sync", "build")
_DEFINITIONS: Final = {"sync": SERVICE_DEFINITION, "build": BUILD_DEFINITION}
_NOT_THE_DEPLOYMENT: Final = {
    "sync": "flow run is not a run of the service deployment",
    "build": "flow run is not a run of the build deployment",
}
_SYNC_FLOW_DEFAULTS: Final[dict[str, object]] = {
    "stage": "sync",
    "run_id": None,
    "config_id": None,
    "registry_version": None,
    "package_checksum": None,
    "branch": None,
    "expected_checksum": None,
    "confirm_writes": False,
    "configuration_name": None,
    "confirm_left_out": False,
    "schedule_id": None,
}
_BUILD_JOB_ON_SYNC = "flow run of a build job is not admitted by a sync worker"
_NOT_ONE_BUILD_JOB = "flow run of the build deployment names no build job only"
# What Prefect 3.8.6's process job configuration resolves an unset command to.
_SERVICE_CHILD_COMMAND = command_to_string([get_sys_executable(), "-m", "prefect.engine"])
_SUBMISSION_IDENTITY: ContextVar[tuple[bool, int | None]] = ContextVar(
    "service_worker_submission_identity",
    default=(False, None),
)


class ServiceWorkerIdentityError(RuntimeError):
    """Refuse polling when the worker's exact server identity is unavailable."""


class ServiceFlowRunRefusedError(RuntimeError):
    """Refuse a flow run that is not the service deployment exactly as the service applied it."""


def service_worker_name() -> str:
    """Return a process-unique Prefect worker name for the supported entrypoint."""
    return f"{SERVICE_WORKER_NAME_PREFIX}-{uuid4()}"


def _canonical_uuid(value: object) -> UUID | None:
    if isinstance(value, UUID):
        return value
    if not isinstance(value, str):
        return None
    try:
        parsed = UUID(value)
    except ValueError:
        return None
    return parsed if str(parsed) == value else None


def _without_worker_id(
    logger: logging.Logger | logging.LoggerAdapter[logging.Logger],
) -> logging.Logger | logging.LoggerAdapter[logging.Logger]:
    if not isinstance(logger, PrefectLogAdapter):
        return logger
    extra = dict(logger.extra or {})
    extra.pop("worker_id", None)
    return PrefectLogAdapter(logger.logger, extra=extra)


def _names_the_deployment(
    flow_run: FlowRun, deployment: DeploymentResponse, flow: APIFlow, definition: WorkflowDefinition
) -> bool:
    """Whether these records are the deployment of ``definition``, and this run belongs to it."""
    same_records = (
        flow_run.deployment_id is not None
        and deployment.id == flow_run.deployment_id
        and deployment.flow_id == flow_run.flow_id
        and flow.id == flow_run.flow_id
    )
    return same_records and flow.name == definition.flow_name and deployment.name == definition.deployment_name


def _parameters_refusal(role: WorkerRole, flow_run: FlowRun) -> str | None:
    """Name the way the parameters of the flow run do not fit the role, if any (FR-068c).

    A ``build`` worker admits a flow run whose one parameter is ``build_job_id``; a ``sync`` worker
    admits no flow run with ``build_job_id``. The text is fixed: it never quotes a parameter.
    """
    given = getattr(flow_run, "parameters", None)
    parameters = given if isinstance(given, dict) else {}
    if role == "build":
        # Prefect fills in omitted arguments from the shared flow signature.
        # Ignore only those defaults and keep rejecting mixed build/sync requests.
        supplied = {
            key: value
            for key, value in parameters.items()
            if key not in _SYNC_FLOW_DEFAULTS
            or value != _SYNC_FLOW_DEFAULTS[key]
            or type(value) is not type(_SYNC_FLOW_DEFAULTS[key])
        }
        return None if is_build_job(supplied) else _NOT_ONE_BUILD_JOB
    return _BUILD_JOB_ON_SYNC if parameters.get(_BUILD_JOB_PARAMETER) is not None else None


def _admission_refusal(
    configuration: ProcessJobConfiguration,
    flow_run: FlowRun,
    deployment: DeploymentResponse | None,
    flow: APIFlow | None,
    work_pool: WorkPool | None,
) -> str | None:
    """Name the first way this flow run differs from the deployment of the worker's role, if any.

    Everything that decides what a process child executes is data on the Prefect
    server: the deployment's entrypoint and pull steps, the pool's job template, and
    job variables on the deployment or the flow run. Anyone who can write to that
    server can change any of it, so none of it is trusted by default. A run is
    admitted only when every fact is what `deploy` and `bootstrap` themselves
    write. The reasons are fixed text: they are recorded on the flow run, and the
    values they describe are server data that may carry anything.

    The role of the configuration chooses the deployment: the service deployment for a ``sync``
    worker, the build deployment for a ``build`` worker, each with its rule on ``build_job_id``.
    """
    # The child binds the requested stage to its durable execution and rechecks the
    # writer at claim, after this process-level deployment admission.
    role: WorkerRole = getattr(configuration, "role", "sync")
    definition = _DEFINITIONS[role]
    if deployment is None or flow is None or not _names_the_deployment(flow_run, deployment, flow, definition):
        return _NOT_THE_DEPLOYMENT[role]
    parameters = _parameters_refusal(role, flow_run)
    if parameters is not None:
        return parameters
    checks = (
        (
            deployment.entrypoint == definition.entrypoint,
            "service deployment entrypoint is not the service flow",
        ),
        (not deployment.pull_steps, "service deployment declares pull steps"),
        (
            not deployment.job_variables and not flow_run.job_variables,
            "job variables are not accepted for service flow runs",
        ),
        (
            work_pool is not None and work_pool.base_job_template == ProcessWorker.get_default_base_job_template(),
            "work pool job template is not the process default",
        ),
        # Implied by the two checks above; stated because these two fields are
        # exactly what a child's command line and import root are made of, once
        # `prepare_for_flow_run` sends the admitted run through the direct starter.
        (
            configuration.command == _SERVICE_CHILD_COMMAND and configuration.working_dir is None,
            "resolved child command is not the service default",
        ),
    )
    return next((reason for held, reason in checks if not held), None)


class ServiceProcessJobConfiguration(ProcessJobConfiguration):
    """Carry the worker identity generation and admission used to prepare this child.

    ``role`` is the role of the worker that prepares it, which chooses the deployment it admits.
    """

    role: ClassVar[WorkerRole] = "sync"
    _identity_generation: int | None = PrivateAttr(default=None)
    _admitted: bool = PrivateAttr(default=False)

    def prepare_for_flow_run(  # pylint: disable=too-many-positional-arguments
        self,
        flow_run: FlowRun,
        deployment: DeploymentResponse | None = None,
        flow: APIFlow | None = None,
        work_pool: WorkPool | None = None,
        worker_name: str | None = None,
        worker_id: UUID | None = None,
    ) -> None:
        """Prepare the child, refusing it unless it is the service deployment as applied.

        Raising here reaches Prefect's submission handler before the run is labelled
        or proposed Submitting, and that handler records the refusal as a Crashed
        state. Nothing has started by then.
        """
        super().prepare_for_flow_run(
            flow_run,
            deployment,
            flow,
            work_pool,
            worker_name,
            worker_id,
        )
        refusal = _admission_refusal(self, flow_run, deployment, flow, work_pool)
        if refusal is not None:
            raise ServiceFlowRunRefusedError(refusal)
        # The admitted command is the one the child runs. With no command configured,
        # Prefect starts a workspace supervisor instead: it reads the deployment again,
        # copies code from the deployment's storage into the run's workspace, and can
        # relaunch through `uv run` when that workspace holds a project. None of that is
        # admitted above, and storage is server data like everything else. Marking the
        # command configured sends the run through Prefect's direct engine starter,
        # which runs exactly `_SERVICE_CHILD_COMMAND`; for a module-path entrypoint the
        # engine then imports the installed flow and pulls no storage.
        self._command_configured = True
        self._admitted = True
        bound, generation = _SUBMISSION_IDENTITY.get()
        self._identity_generation = generation if bound else None


class BuildProcessJobConfiguration(ServiceProcessJobConfiguration):
    """The configuration of a child of a ``build`` worker: it admits flow runs of the build deployment only."""

    role: ClassVar[WorkerRole] = "build"


_CONFIGURATIONS: Final = {"sync": ServiceProcessJobConfiguration, "build": BuildProcessJobConfiguration}


class _IdentityLeaseTaskStatus:
    """Release the identity lease when Prefect reports that the child started."""

    def __init__(self, task_status: TaskStatus[int], lock: asyncio.Lock) -> None:
        self._task_status = task_status
        self._lock = lock
        self._released = False

    def started(self, value: int | None = None) -> None:
        try:
            if value is None:
                cast("TaskStatus[None]", self._task_status).started()
            else:
                self._task_status.started(value)
        finally:
            self.release()

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._lock.release()


# Prefect's `BaseWorker._initiate_run` and `kill_infrastructure` raise NotImplementedError as
# optional hooks; `ProcessWorker` does not override them either, and this worker does not use them.
class ServiceProcessWorker(ProcessWorker):  # pylint: disable=abstract-method
    """Resolve this process worker's server record before Prefect can poll runs.

    ``role`` is ``sync`` (the default) or ``build``; it chooses the configuration of each child,
    and so the deployment that the worker admits (FR-068c).
    """

    job_configuration: type[ServiceProcessJobConfiguration] = ServiceProcessJobConfiguration

    def __init__(  # pylint: disable=too-many-positional-arguments
        self,
        work_pool_name: str,
        work_queues: list[str] | None = None,
        name: str | None = None,
        prefetch_seconds: float | None = None,
        create_pool_if_not_found: bool = True,
        limit: int | None = None,
        heartbeat_interval_seconds: int | None = None,
        *,
        base_job_template: dict[str, Any] | None = None,
        role: WorkerRole = "sync",
    ) -> None:
        super().__init__(
            work_pool_name=work_pool_name,
            work_queues=work_queues,
            name=name,
            prefetch_seconds=prefetch_seconds,
            create_pool_if_not_found=create_pool_if_not_found,
            limit=limit,
            heartbeat_interval_seconds=heartbeat_interval_seconds,
            base_job_template=base_job_template,
        )
        # An attribute of the instance: Prefect builds each configuration from `self.job_configuration`.
        self.job_configuration = _CONFIGURATIONS[role]
        self._identity_lock = asyncio.Lock()
        self._identity_generation = 0
        self._identity_refresh_requests = 0
        self._identity_refresh_active = False

    @classmethod
    def __dispatch_key__(cls) -> str | None:
        """Keep the explicit service entrypoint separate from Prefect's process key."""
        return "infrahub-sync-service-process"

    async def sync_with_backend(self) -> None:
        """Make readiness depend on a fresh heartbeat followed by identity resolution."""
        self._identity_refresh_requests += 1
        try:
            async with self._identity_lock:
                self._identity_refresh_active = True
                previous_identity = self.backend_id
                previous_generation = self._identity_generation
                self._identity_generation += 1
                self._has_successfully_synced = False
                self.backend_id = None
                if previous_identity is not None and os.environ.get("PREFECT__WORKER_ID") == str(previous_identity):
                    os.environ.pop("PREFECT__WORKER_ID", None)
                try:
                    await super().sync_with_backend()
                finally:
                    self._identity_refresh_active = False
                # A heartbeat that re-resolved the same record changed nothing
                # about this worker's identity, so the generation goes back to
                # what it was and configurations prepared against it stay valid.
                # Without this, every periodic sync refused whatever submission
                # was in flight, and Prefect had already proposed Submitting by
                # then -- so the run was marked Crashed for a replacement that
                # never happened. A genuinely different record keeps the
                # increment, which is what makes a stale child refusable.
                if self.backend_id is not None and self.backend_id == previous_identity:
                    self._identity_generation = previous_generation
        finally:
            self._identity_refresh_requests -= 1

    async def _initialize_after_sync(self) -> None:
        if self._work_pool is None:
            await super()._initialize_after_sync()
            return
        if not await self._resolve_worker_identity():
            # No identity, so nothing may run: `_submission_generation` refuses
            # every submission while `backend_id` is None, and readiness stays
            # false. Raising instead would leave the sync loop, and Prefect
            # terminates the worker on anything it does not recognise as
            # intermittent -- which turned a momentary window into a deployment
            # that never came back. The next heartbeat resolves it.
            return
        await super()._initialize_after_sync()

    async def _resolve_worker_identity(self) -> bool:
        """Install this worker's server UUID, or report that it is not available yet."""
        try:
            await self._refresh_worker_identity()
        except ServiceWorkerIdentityError:
            self._logger.debug("Service worker identity is unavailable; deferring to the next heartbeat.")
            return False
        return True

    async def _refresh_worker_identity(self) -> None:
        """Resolve exactly one online, pool-scoped record and install its UUID."""
        try:
            records = await self._read_worker_records()
            matches = [record for record in records if record.name == self.name]
            if len(matches) != 1:
                raise ServiceWorkerIdentityError(_IDENTITY_ERROR)
            record = matches[0]
            worker_id = _canonical_uuid(record.id)
            record_pool_id = _canonical_uuid(record.work_pool_id)
            expected_pool_id = _canonical_uuid(self.work_pool.id)
            if (
                worker_id is None
                or record_pool_id is None
                or expected_pool_id is None
                or record_pool_id != expected_pool_id
                or record.status != WorkerStatus.ONLINE
            ):
                raise ServiceWorkerIdentityError(_IDENTITY_ERROR)
        except (httpx.HTTPError, ObjectNotFound, AttributeError, TypeError, ValueError):
            raise ServiceWorkerIdentityError(_IDENTITY_ERROR) from None
        self._record_worker_id(worker_id)

    def _record_worker_id(self, remote_id: UUID) -> None:
        super()._record_worker_id(remote_id)
        self._logger = _without_worker_id(self._logger)

    def get_flow_run_logger(self, flow_run: FlowRun) -> PrefectLogAdapter:
        logger = _without_worker_id(super().get_flow_run_logger(flow_run))
        return cast("PrefectLogAdapter", logger)

    def _submission_generation(self) -> int | None:
        if self._identity_refresh_requests or self._identity_refresh_active or self.backend_id is None:
            return None
        return self._identity_generation

    async def get_and_submit_flow_runs(self) -> list[FlowRun]:
        generation = self._submission_generation()
        if generation is None:
            self._logger.debug("Service worker identity is unavailable; skipping flow run submission.")
            self._last_polled_time = datetime.now(timezone.utc)
            return []
        token = _SUBMISSION_IDENTITY.set((True, generation))
        try:
            return await super().get_and_submit_flow_runs()
        finally:
            _SUBMISSION_IDENTITY.reset(token)

    async def _submit_run_and_capture_errors(
        self,
        flow_run: FlowRun,
        task_status: TaskStatus[int | Exception] | None = None,
    ) -> ProcessWorkerResult | Exception:
        bound, generation = _SUBMISSION_IDENTITY.get()
        token = None
        if not bound:
            generation = self._submission_generation()
            token = _SUBMISSION_IDENTITY.set((True, generation))
        try:
            return cast(
                "ProcessWorkerResult | Exception",
                await super()._submit_run_and_capture_errors(flow_run, task_status),
            )
        finally:
            if token is not None:
                _SUBMISSION_IDENTITY.reset(token)

    def _validate_child_identity(self, configuration: ProcessJobConfiguration) -> None:
        if not isinstance(configuration, ServiceProcessJobConfiguration):
            raise ServiceWorkerIdentityError(_IDENTITY_ERROR)
        # Only identity facts belong here. The two refresh flags are lock state:
        # `_identity_refresh_active` is set and cleared inside `_identity_lock`,
        # so it is always false for this caller, and a non-zero
        # `_identity_refresh_requests` says a heartbeat is queued -- which
        # cannot change anything until we release, and says nothing about
        # whether the identity we hold right now is the one we hold. Treating
        # either as invalidating refused children whose identity was current.
        if (
            self.backend_id is None
            or configuration._identity_generation != self._identity_generation
            or configuration.env.get("PREFECT__WORKER_ID") != str(self.backend_id)
        ):
            raise ServiceWorkerIdentityError(_IDENTITY_ERROR)

    async def run(
        self,
        flow_run: FlowRun,
        configuration: ProcessJobConfiguration,
        task_status: TaskStatus[int] | None = None,
    ) -> ProcessWorkerResult:
        """Start a child once it is admitted and its prepared identity is still current."""
        # Admission is decided while the configuration is prepared; this refuses any
        # configuration that reached `run` without going through that step.
        if not isinstance(configuration, ServiceProcessJobConfiguration) or not configuration._admitted:
            raise ServiceFlowRunRefusedError(_NOT_ADMITTED)
        # Waiting is the deferral. A refresh owns `_identity_lock` for its whole
        # window, so acquiring it holds this submission until the refresh has
        # finished and then revalidates against whatever it left. Refusing here
        # instead refused a submission that was valid immediately before and
        # immediately after, with no wait and no revalidation -- and Prefect had
        # already proposed Submitting, so the run was marked Crashed for a
        # replacement that never happened.
        await self._identity_lock.acquire()
        effective_status: TaskStatus[int] = task_status if task_status is not None else anyio.TASK_STATUS_IGNORED
        lease = _IdentityLeaseTaskStatus(effective_status, self._identity_lock)
        try:
            self._validate_child_identity(configuration)
            return await super().run(flow_run, configuration, task_status=lease)
        finally:
            lease.release()

    async def _read_worker_records(self) -> list[Worker]:
        records: list[Worker] = []
        offset = 0
        while True:
            page = await self.client.read_workers_for_work_pool(
                self._work_pool_name,
                offset=offset,
                limit=_WORKER_PAGE_SIZE,
            )
            if not isinstance(page, list):
                raise TypeError
            records.extend(page)
            if len(page) < _WORKER_PAGE_SIZE:
                return records
            offset += _WORKER_PAGE_SIZE


def _arguments(argv: Sequence[str] | None = None) -> tuple[str, WorkerRole]:
    """Return the work pool and the role of the command line."""
    parser = argparse.ArgumentParser(description="Start an Infrahub Sync service process worker")
    parser.add_argument("--pool", required=True, help="existing Prefect process work pool")
    parser.add_argument(
        "--role",
        choices=ROLES,
        default="sync",
        help="sync (the default) runs the stages of runs; build runs build jobs on the build work pool",
    )
    arguments = parser.parse_args(argv)
    pool = arguments.pool
    if not isinstance(pool, str) or not pool.strip():
        parser.error("--pool must be non-empty")
    return pool, cast("WorkerRole", arguments.role)


def start_check_of(role: WorkerRole) -> Callable[[str], None]:
    """Return the check of the bootstrap record for a role.

    A ``build`` worker compares the Sync version only: the record names the service work pool.
    """
    if role == "build":
        return partial(check_bootstrap_record, pool_checked=False)
    return check_bootstrap_record


def build_settings_refusal(role: WorkerRole, environ: Mapping[str, str] | None = None) -> str | None:
    """Return why a worker of ``role`` must not start with its environment, or ``None`` (FR-068c).

    A ``sync`` worker refuses each build network setting that its environment sets; the text names
    the variables, never a value.
    """
    if role == "build":
        return None
    names = build_network_variables_set(environ)
    if not names:
        return None
    return (
        f"a sync worker must not have {', '.join(names)}: only the build worker (--role build) has the "
        "build network settings, because a run loads adapter code that would read them"
    )


@contextmanager
def neutral_working_directory() -> Iterator[Path]:
    """Run this parent from a fresh empty directory, and remove it on the way out.

    Prefect prepends the process working directory to ``sys.path`` every time it resolves
    a deployment's module entrypoint, and this parent does resolve it: the direct engine
    starter that admitted runs use leaves Prefect's hook runner in this process, and that
    runner imports the flow to run ``on_crashed`` hooks once a child dies. A parent started inside a source tree would
    import that copy of the package rather than the installed distribution, which is the
    checkout dependence this service does not have. An empty directory holds nothing to
    import, so the installed distribution is the only answer available -- for the whole
    lifetime of the parent, hook inspection after a crash included.
    """
    previous = Path.cwd()
    root = Path(mkdtemp(prefix="infrahub-sync-worker-"))
    os.chdir(root)
    try:
        yield root
    finally:
        os.chdir(previous)
        rmtree(root, ignore_errors=True)


async def run_until_terminated(start: Callable[[], Awaitable[object]]) -> None:
    """Run `start()` and stop it when the process receives SIGTERM.

    Kubernetes and Docker stop a container with SIGTERM, and tini, the image's entrypoint,
    passes it on to the worker. Python installs no SIGTERM handler, and neither does
    Prefect's worker, so without this handler the signal ends the worker at once, before
    its exit steps run; a worker started as the container's first process (PID 1), without
    tini, does not receive the signal at all and is killed when the grace period ends. The
    handler cancels the worker task, so the worker's own exit steps run, and the process
    exits 0.
    """
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    if task is None:  # pragma: no cover -- a coroutine run by asyncio always has a task
        msg = "run_until_terminated must run inside an asyncio task"
        raise RuntimeError(msg)
    terminated = False

    def terminate() -> None:
        nonlocal terminated
        terminated = True
        task.cancel()

    loop.add_signal_handler(signal.SIGTERM, terminate)
    try:
        await start()
    except asyncio.CancelledError:
        if not terminated:
            raise
        # The cancellation this handler requested ends here. asyncio asks a task that
        # suppresses one to withdraw it, so a later `TaskGroup` or `timeout` in this task
        # does not count it as a cancellation still pending.
        if sys.version_info >= (3, 11):
            task.uncancel()
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


async def run_with_alive_file(start: Callable[[], Awaitable[object]], interval_seconds: int) -> None:
    """Run `start()` with the alive-file writer beside it, and stop the writer when it returns.

    The writer is an asyncio task of this process only; it calls neither Prefect, PostgreSQL
    nor the Sync API, so the Compose healthcheck that reads its file reports this process and
    nothing else (spec 029, research R-7).
    """
    writer = asyncio.create_task(run_alive_writer(interval_seconds, alive_file_path(os.environ)))
    try:
        await start()
    finally:
        writer.cancel()
        # The writer only ends by this cancellation; waiting for it keeps the task from
        # outliving the worker. `gather` with `return_exceptions` collects that cancellation
        # instead of raising it into this task.
        await asyncio.gather(writer, return_exceptions=True)


def _heartbeat_interval_seconds() -> int:
    """Return the worker's heartbeat interval: `PREFECT_WORKER_HEARTBEAT_SECONDS`, 30 by default.

    Read from the local Prefect settings; no server is called.
    """
    # Whole seconds, at least one: the file holds an integer, and a zero would spin the writer.
    return max(1, math.ceil(get_current_settings().worker.heartbeat_seconds))


def main(
    argv: Sequence[str] | None = None,
    *,
    start_check: Callable[[str], None] | None = None,
) -> int:
    """Start one fail-closed service process worker.

    The bootstrap record is checked before the worker is built: a worker whose version or
    work pool the bootstrap has not set up exits 1 (spec 018 FR-007b); a build worker checks
    the version only. `start_check` replaces that check, for tests; unset, the check of the
    role (`start_check_of`) is looked up when `main` runs.

    `--role` is `sync` (the default) or `build` (spec 031, FR-068c). A `sync` worker whose
    environment sets a build network setting exits 1 before it reads the bootstrap record, and
    names the variable, never its value.

    The alive file of a previous process is removed first, so the Compose healthcheck fails
    until this process writes its own.
    """
    remove_alive_file(alive_file_path(os.environ))
    try:
        install_custom_ca_bundle()
    except TrustStoreError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    pool, role = _arguments(argv)
    refusal = build_settings_refusal(role)
    if refusal is not None:
        sys.stderr.write(f"{refusal}\n")
        return 1
    try:
        (start_check or start_check_of(role))(pool)
    except StartRefusedError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    # Entered before the worker exists, so nothing this parent imports later -- the
    # runner, its crash hooks, or an adapter -- can resolve out of a source tree.
    with neutral_working_directory():
        worker = ServiceProcessWorker(
            work_pool_name=pool,
            name=service_worker_name(),
            create_pool_if_not_found=False,
            role=role,
        )
        interval_seconds = _heartbeat_interval_seconds()
        asyncio.run(run_until_terminated(lambda: run_with_alive_file(worker.start, interval_seconds)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
