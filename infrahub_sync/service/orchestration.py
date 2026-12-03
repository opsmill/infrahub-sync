"""Prefect Extras translation and live-state access for the Sync API."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from typing import TYPE_CHECKING, Any, Final, Protocol, cast
from uuid import UUID

import httpx
from opsmill_prefect_extras.executors import (
    IdempotentWorkflowExecutor,
    RemoteExecutionClient,
    RemoteWorkflowExecutor,
)
from opsmill_prefect_extras.workflows import WorkflowDefinition
from prefect.client.schemas.actions import DeploymentScheduleCreate
from prefect.client.schemas.filters import LogFilter, LogFilterFlowRunId
from prefect.client.schemas.objects import State, StateType, WorkerStatus
from prefect.client.schemas.responses import (
    OrchestrationResult,
    SetStateStatus,
    StateAcceptDetails,
    T,
)
from prefect.client.schemas.schedules import CronSchedule
from prefect.client.schemas.sorting import LogSort
from prefect.exceptions import ObjectNotFound, PrefectException
from prefect.states import Cancelling

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

SERVICE_FLOW_NAME = "infrahub-sync-service"
SERVICE_DEPLOYMENT_NAME = "run"
# The Sync worker entrypoint registers each worker as `<prefix>-<uuid4>`; the health report reads it too.
SERVICE_WORKER_NAME_PREFIX: Final = "infrahub-sync-service"
_TERMINAL_STATE_TYPES = frozenset({StateType.COMPLETED, StateType.FAILED, StateType.CRASHED, StateType.CANCELLED})
# Freshness uses three intervals; cap it at the largest age two datetimes can express.
_MAX_DATETIME_AGE = datetime.max.replace(tzinfo=timezone.utc) - datetime.min.replace(tzinfo=timezone.utc)
_MAX_HEARTBEAT_INTERVAL_SECONDS = (_MAX_DATETIME_AGE.days * 24 * 60 * 60 + _MAX_DATETIME_AGE.seconds) // 3
# The installed dotted identity of the flow, and deliberately colon-free. Prefect
# routes an entrypoint containing a colon through its source-file branch, which
# executes a script at a recorded path -- a path that belongs to whichever
# installation applied the deployment and need not exist on a worker at all. The
# module form resolves through the installed distribution instead, so a worker
# needs the package installed and nothing else. An entrypoint is still required:
# without one a process worker refuses the flow run with "does not have an
# entrypoint and can not be run".
_SERVICE_FLOW_ENTRYPOINT = "infrahub_sync.service.flow.service_sync_run"

SERVICE_DEFINITION = WorkflowDefinition(
    flow_name=SERVICE_FLOW_NAME,
    deployment_name=SERVICE_DEPLOYMENT_NAME,
    module="infrahub_sync.service.flow",
    function="service_sync_run",
    entrypoint=_SERVICE_FLOW_ENTRYPOINT,
    tags=("infrahub-sync", "service"),
)
# The second deployment of the service flow, bound to the build work pool
# (`INFRAHUB_SYNC_BUILD_WORK_POOL`): every build job, a check included, is a flow run of it, so the
# orchestrator hands it only to a worker that polls the build pool, a worker started with
# `--role build` (spec 031, FR-068c).
BUILD_DEPLOYMENT_NAME = "build"
BUILD_DEFINITION = WorkflowDefinition(
    flow_name=SERVICE_FLOW_NAME,
    deployment_name=BUILD_DEPLOYMENT_NAME,
    module="infrahub_sync.service.flow",
    function="service_sync_run",
    entrypoint=_SERVICE_FLOW_ENTRYPOINT,
    tags=("infrahub-sync", "build"),
)
# The title of the flow run of a build job, at its creation and when it starts.
BUILD_RUN_NAME: Final = "Build adapter file"


# The title Prefect's UI shows for a run, instead of the name Prefect generates for a
# flow run. It follows the rule Infrahub applies to its own flow runs (`dev/guides/
# backend/creating-async-tasks.md` in Infrahub): say what the run does, and leave out
# the branch and any ID, which the run's page already shows.
_RUN_NAMES: Final = {
    "plan": "Plan sync of {configuration}",
    "verify": "Verify sync plan of {configuration}",
    "apply": "Apply sync plan of {configuration}",
    "sync": "Sync {configuration}",
    "resume": "Resume sync plan of {configuration}",
}
# Lines read per Prefect log request (spec 012, research R4). Prefect's own default page size;
# a page shorter than this is the last one.
LOG_PAGE_SIZE: Final = 200


class OrchestrationUnavailableError(RuntimeError):
    """The orchestrator could not be reached or did not answer in time.

    The message names no provider and no address: it can reach an API error. ``error_class``
    is the class name of the client error behind it, for the server log only.
    """

    def __init__(self, message: str, *, error_class: str | None = None) -> None:
        super().__init__(message)
        self.error_class = error_class


@dataclass(frozen=True)
class FlowRunLog:
    """One log line of a flow run, as the orchestrator stores it."""

    log_id: str
    flow_run_id: str
    timestamp: datetime
    level: int
    message: str


@dataclass(frozen=True)
class RunLogRead:
    """The log lines of a run's flow runs, or that one of them is no longer held."""

    expired: bool
    logs: tuple[FlowRunLog, ...] = ()


_UNNAMED_RUNS: Final = {
    "plan": "Plan sync",
    "verify": "Verify sync plan",
    "apply": "Apply sync plan",
    "sync": "Sync",
    "resume": "Resume sync plan",
}


def run_name(stage: object, configuration_name: object) -> str:
    """Return the title of one stage's run: what it does, and to which configuration.

    The configuration is named by its readable name, never by its ID.
    """
    if not isinstance(stage, str) or stage not in _RUN_NAMES:
        return "Sync run"
    if isinstance(configuration_name, str) and configuration_name:
        return _RUN_NAMES[stage].format(configuration=configuration_name)
    return _UNNAMED_RUNS[stage]


@dataclass(frozen=True, slots=True)
class Submission:
    """One Prefect-accepted service execution."""

    flow_run_id: str
    state: str


@dataclass(frozen=True, slots=True)
class Observation:
    """Available Prefect state or explicit missing detail."""

    available: bool
    state: str | None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class CancellationResult:
    """Remote cancellation acknowledgement; never a fabricated terminal state."""

    acknowledged: bool
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class PoolWorker:
    """Internal, non-public worker liveness evidence from Prefect."""

    worker_id: str
    status: str
    last_heartbeat: datetime | None
    heartbeat_interval_seconds: float | None
    name: str | None = None

    def __post_init__(self) -> None:
        """Reject worker evidence outside the documented value domain."""
        _validate_pool_worker(self)


def worker_is_live(worker: PoolWorker, now: datetime) -> bool:
    """Whether the worker is online and its last heartbeat is within ``max(3 * interval, 30)`` seconds.

    A worker with no heartbeat or no positive heartbeat interval is not live. A heartbeat later
    than ``now`` counts as zero seconds old, so a reversed clock cannot end a live worker.
    """
    if worker.status != "online" or worker.last_heartbeat is None or worker.heartbeat_interval_seconds is None:
        return False
    if worker.heartbeat_interval_seconds <= 0:
        return False
    elapsed = max(0.0, (now - worker.last_heartbeat).total_seconds())
    return elapsed <= max(3 * worker.heartbeat_interval_seconds, 30)


@dataclass(frozen=True, slots=True)
class PoolStatus:
    """One value-free work-pool observation."""

    detail_available: bool
    queue_depth: int | None
    observed_at: datetime | None
    workers: tuple[PoolWorker, ...] = ()

    def __post_init__(self) -> None:
        """Keep unavailable and available snapshots structurally disjoint."""
        if not self.detail_available:
            if self.queue_depth is not None or self.observed_at is not None or self.workers:
                raise ValueError
            return
        if self.queue_depth is None or self.queue_depth < 0:
            raise ValueError
        if not isinstance(self.observed_at, datetime) or self.observed_at.utcoffset() is None:
            raise ValueError
        if not all(isinstance(worker, PoolWorker) for worker in self.workers):
            raise ValueError
        if len({worker.worker_id for worker in self.workers}) != len(self.workers):
            raise ValueError


# The stage that a flow run of a schedule runs (spec 021, research R1).
SCHEDULE_STAGE: Final = "sync"
# The one parameter of a flow run of the build deployment, which carries a build job (spec 031).
BUILD_JOB_PARAMETER: Final = "build_job_id"


def build_job_parameters(build_job_id: str) -> dict[str, object]:
    """Return the parameters of the flow run of the build deployment that runs one build job."""
    return {BUILD_JOB_PARAMETER: build_job_id}


def is_build_job(parameters: dict[str, object]) -> bool:
    """Return whether the parameters are those of a build job: ``build_job_id`` and nothing else."""
    value = parameters.get(BUILD_JOB_PARAMETER)
    return set(parameters) == {BUILD_JOB_PARAMETER} and isinstance(value, str) and bool(value)


@dataclass(frozen=True, slots=True)
class DeploymentSchedule:
    """One schedule of the service deployment: the cadence that the orchestrator runs for one Sync schedule.

    ``slug`` is the identifier of the Sync schedule. The flow runs of the schedule carry the
    parameters ``schedule_id`` and ``stage``. ``orchestrator_id`` is the identifier that the
    orchestrator gave the schedule; it is ``None`` for a schedule that is not created yet.
    """

    slug: str
    cron: str
    timezone: str
    active: bool
    orchestrator_id: str | None = None

    @property
    def parameters(self) -> dict[str, object]:
        """Return the parameters of the flow runs that the schedule creates."""
        return {"schedule_id": self.slug, "stage": SCHEDULE_STAGE}

    def matches(self, other: DeploymentSchedule) -> bool:
        """Return whether both schedules hold the same cadence and the same active flag."""
        return (self.slug, self.cron, self.timezone, self.active) == (
            other.slug,
            other.cron,
            other.timezone,
            other.active,
        )


@dataclass(frozen=True, slots=True)
class ObservedDeploymentSchedule:
    """One schedule that the orchestrator holds for the service deployment.

    ``schedule`` is ``None`` when the orchestrator's schedule is not one that the Sync API
    writes: it has no slug, another kind of cadence or other parameters. Such a schedule
    matches no stored schedule.
    """

    orchestrator_id: str
    slug: str | None
    schedule: DeploymentSchedule | None


class ServiceOrchestration(Protocol):
    """Small orchestration boundary consumed by the HTTP service."""

    async def submit(self, parameters: dict[str, object], *, idempotency_key: str) -> Submission: ...

    async def observe(self, flow_run_id: str) -> Observation: ...

    async def pool_status(self, work_pool_name: str, now: datetime) -> PoolStatus: ...

    async def cancel(self, flow_run_id: str) -> CancellationResult: ...

    async def read_logs(self, flow_run_ids: Sequence[str]) -> RunLogRead: ...

    async def read_schedules(self) -> tuple[ObservedDeploymentSchedule, ...]: ...

    async def create_schedule(self, schedule: DeploymentSchedule) -> str: ...

    async def update_schedule(self, orchestrator_id: str, schedule: DeploymentSchedule) -> None: ...

    async def delete_schedule(self, orchestrator_id: str) -> None: ...

    async def create_scheduled_runs(self) -> None: ...


def run_tags(parameters: dict[str, object]) -> frozenset[str]:
    """Return the Prefect tags that identify one run, its stage and its configuration version.

    Built only from identifiers the run resource already publishes: never the actor, the
    branch, the work pool or a secret. Parameters that carry no configuration ID and
    registry version get no configuration tags.
    """
    tags: set[str] = set()
    run_id = parameters.get("run_id")
    if isinstance(run_id, str) and run_id:
        tags.add(f"run:{run_id}")
    stage = parameters.get("stage")
    if isinstance(stage, str) and stage:
        tags.add(f"stage:{stage}")
    config_id = parameters.get("config_id")
    registry_version = parameters.get("registry_version")
    registered = isinstance(registry_version, int) and not isinstance(registry_version, bool)
    if isinstance(config_id, str) and config_id and registered:
        tags.add(f"config:{config_id}")
        tags.add(f"config-version:{config_id}@{registry_version}")
    return frozenset(tags)


class _LabellingClient(Protocol):
    """The Prefect flow-run creation call with the title and tags Prefect accepts at creation."""

    async def create_flow_run_from_deployment(
        self,
        deployment_id: UUID,
        *,
        parameters: dict[str, Any],
        idempotency_key: str | None = None,
        name: str | None = None,
        tags: list[str] | None = None,
    ) -> Any: ...


class _LabelledCreationClient:
    """Pass the executor's Prefect calls through, adding one run's title and tags at creation.

    The vendored executor creates the flow run without a name or tags, and its copy must stay
    identical to upstream. Prefect's ``create_flow_run_from_deployment`` accepts both; the
    server gives the run the union of the deployment's tags and these, so the deployment's
    tags, including any an operator added to the deployment, are kept.
    """

    def __init__(self, client: RemoteExecutionClient, *, name: str, tags: list[str]) -> None:
        self._client = client
        self._name = name
        self._tags = tags

    async def read_deployment_by_name(self, name: str) -> Any:
        """Read the deployment unchanged."""
        return await self._client.read_deployment_by_name(name)

    async def create_flow_run_from_deployment(
        self,
        deployment_id: UUID,
        *,
        parameters: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> Any:
        """Create the flow run with this run's title and tags."""
        client = cast("_LabellingClient", self._client)
        return await client.create_flow_run_from_deployment(
            deployment_id,
            parameters=parameters,
            idempotency_key=idempotency_key,
            name=self._name,
            tags=self._tags,
        )

    async def read_flow_run(self, flow_run_id: UUID) -> Any:
        """Read the flow run unchanged."""
        return await self._client.read_flow_run(flow_run_id)

    async def set_flow_run_state(self, flow_run_id: UUID, state: State[Any]) -> object:
        """Request the state transition unchanged."""
        return await self._client.set_flow_run_state(flow_run_id, state)


class _LogClient(Protocol):
    """Pinned Prefect client methods used only by the log reader."""

    async def read_flow_run(self, flow_run_id: UUID) -> Any: ...

    async def read_logs(
        self,
        log_filter: LogFilter | None = None,
        limit: int | None = None,
        offset: int | None = None,
        sort: LogSort | None = None,
    ) -> list[Any]: ...


class _PoolClient(Protocol):
    """Pinned Prefect client methods used only by the service liveness adapter."""

    async def read_workers_for_work_pool(self, work_pool_name: str) -> list[Any]: ...

    async def get_scheduled_flow_runs_for_work_pool(
        self, work_pool_name: str, *, scheduled_before: datetime | None = None
    ) -> list[Any]: ...


class _ScheduleClient(Protocol):
    """Pinned Prefect client methods used only for the schedules of the service deployment."""

    async def read_deployment_by_name(self, name: str) -> Any: ...

    async def read_deployment_schedules(self, deployment_id: UUID) -> list[Any]: ...

    async def create_deployment_schedules(
        self, deployment_id: UUID, schedules: list[DeploymentScheduleCreate]
    ) -> list[Any]: ...

    async def update_deployment_schedule(  # pylint: disable=too-many-positional-arguments  # Prefect's signature
        self,
        deployment_id: UUID,
        schedule_id: UUID,
        active: bool | None = None,
        schedule: CronSchedule | None = None,
        max_scheduled_runs: int | None = None,
        parameters: dict[str, Any] | None = None,
        slug: str | None = None,
    ) -> None: ...

    async def delete_deployment_schedule(self, deployment_id: UUID, schedule_id: UUID) -> None: ...

    async def request(
        self,
        method: Any,
        path: Any,
        params: dict[str, Any] | None = None,
        path_params: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> httpx.Response: ...


_SCHEDULES_UNAVAILABLE: Final = "the orchestrator could not be reached"
# What a call about the schedules of the deployment raises that counts as "unavailable": a
# Prefect error (``ObjectNotFound`` among them), a failed or late request, and a value that
# Prefect refuses when the request is built (a pydantic `ValidationError` is a `ValueError`, as
# is the error of an orchestrator identifier that is not a UUID).
_SCHEDULE_CALL_ERRORS: Final = (PrefectException, httpx.HTTPError, TimeoutError, ValueError)


class PrefectOrchestration:
    """Use Prefect Extras for submission and Prefect as live-state authority."""

    def __init__(
        self,
        client: RemoteExecutionClient,
        executor_factory: Callable[[RemoteExecutionClient], IdempotentWorkflowExecutor] = RemoteWorkflowExecutor,
    ) -> None:
        self._client = client
        self._executor_factory = executor_factory

    async def submit(self, parameters: dict[str, object], *, idempotency_key: str) -> Submission:
        """Create the flow run with its title and run tags, so a waiting run is already labelled.

        The flow sets the same title again when it starts. The run tags are ``run:``,
        ``stage:`` and, for a registered run, ``config:`` and ``config-version:``; Prefect adds
        the deployment's tags. A replay with the same idempotency key returns the flow run
        Prefect created first, with the title and tags it was created with.

        A build job, whose parameters are ``build_job_id`` only, is a flow run of the build
        deployment, which only a build worker polls; every other flow run is one of the service
        deployment (spec 031, FR-068c).
        """
        build = is_build_job(parameters)
        labelled = _LabelledCreationClient(
            self._client,
            name=BUILD_RUN_NAME if build else run_name(parameters.get("stage"), parameters.get("configuration_name")),
            tags=sorted(run_tags(parameters)),
        )
        executor = self._executor_factory(labelled)
        definition = BUILD_DEFINITION if build else SERVICE_DEFINITION
        handle = await executor.submit(definition, parameters, idempotency_key=idempotency_key)
        return Submission(flow_run_id=handle.id, state=await handle.status())

    async def observe(self, flow_run_id: str) -> Observation:
        try:
            run = await self._client.read_flow_run(UUID(flow_run_id))
        except ObjectNotFound:
            return Observation(available=False, state=None, reason="prefect-execution-unavailable")
        except httpx.HTTPError:
            return Observation(available=False, state=None, reason="prefect-read-unavailable")
        state = run.state
        if state is None:
            return Observation(available=True, state="pending")
        state_type = state.type
        state_name = state_type.value if state_type in _TERMINAL_STATE_TYPES else state.name or state_type.value
        return Observation(available=True, state=state_name.lower())

    async def pool_status(self, work_pool_name: str, now: datetime) -> PoolStatus:
        """Read worker heartbeats and scheduled queue depth without exposing provider detail."""
        try:
            client = cast("_PoolClient", self._client)
            workers = _pinned_list(await client.read_workers_for_work_pool(work_pool_name))
            # Only the flow runs due by now: Prefect's scheduler creates the future flow runs of
            # each active schedule in advance, and those wait for their time, not for a worker.
            scheduled = _pinned_list(
                await client.get_scheduled_flow_runs_for_work_pool(work_pool_name, scheduled_before=now)
            )
            parsed = tuple(_pool_worker(worker) for worker in workers)
            return PoolStatus(detail_available=True, queue_depth=len(scheduled), observed_at=now, workers=parsed)
        except (ObjectNotFound, httpx.HTTPError, AttributeError, TypeError, ValueError):
            return PoolStatus(detail_available=False, queue_depth=None, observed_at=None)

    async def cancel(self, flow_run_id: str) -> CancellationResult:
        """Cancel one flow run and report only what Prefect acknowledged."""
        requested_state = Cancelling()
        try:
            result = await self._client.set_flow_run_state(UUID(flow_run_id), requested_state)
        except (ObjectNotFound, httpx.HTTPError):
            return CancellationResult(acknowledged=False, reason="prefect-cancellation-unavailable")
        if not _cancellation_acknowledged(result, requested_state):
            return CancellationResult(acknowledged=False, reason="prefect-cancellation-unavailable")
        return CancellationResult(acknowledged=True)

    async def read_logs(self, flow_run_ids: Sequence[str]) -> RunLogRead:
        """Read every log line of the given flow runs, oldest first.

        Each flow run is read first, so a flow run the orchestrator no longer holds is told
        apart from one that has written no line yet. Lines are read in pages of
        ``LOG_PAGE_SIZE`` until a short page.

        Raises:
            OrchestrationUnavailableError: a request failed or timed out.
        """
        if not flow_run_ids:
            return RunLogRead(expired=False)
        client = cast("_LogClient", self._client)
        identifiers = [UUID(flow_run_id) for flow_run_id in flow_run_ids]
        try:
            for identifier in identifiers:
                try:
                    await client.read_flow_run(identifier)
                except ObjectNotFound:
                    return RunLogRead(expired=True)
            log_filter = LogFilter(flow_run_id=LogFilterFlowRunId(any_=identifiers))
            logs: list[FlowRunLog] = []
            while True:
                batch = await client.read_logs(
                    log_filter, limit=LOG_PAGE_SIZE, offset=len(logs), sort=LogSort.TIMESTAMP_ASC
                )
                logs.extend(_flow_run_log(entry) for entry in batch)
                if len(batch) < LOG_PAGE_SIZE:
                    break
        except (httpx.HTTPError, TimeoutError) as exc:
            msg = "the orchestrator could not be reached"
            raise OrchestrationUnavailableError(msg, error_class=type(exc).__name__) from None
        return RunLogRead(expired=False, logs=tuple(logs))

    async def _deployment_id(self, client: _ScheduleClient) -> UUID:
        """Return the identifier of the service deployment ``infrahub-sync-service/run``."""
        deployment = await client.read_deployment_by_name(SERVICE_DEFINITION.key)
        return cast("UUID", deployment.id)

    async def read_schedules(self) -> tuple[ObservedDeploymentSchedule, ...]:
        """Read the schedules of the service deployment.

        Raises:
            OrchestrationUnavailableError: a request failed or timed out, or the deployment does not exist.
        """
        client = cast("_ScheduleClient", self._client)
        try:
            schedules = await client.read_deployment_schedules(await self._deployment_id(client))
        except _SCHEDULE_CALL_ERRORS as exc:
            raise OrchestrationUnavailableError(_SCHEDULES_UNAVAILABLE, error_class=type(exc).__name__) from None
        return tuple(_observed_schedule(schedule) for schedule in schedules)

    async def create_schedule(self, schedule: DeploymentSchedule) -> str:
        """Create one schedule of the service deployment and return the orchestrator's identifier of it.

        Raises:
            OrchestrationUnavailableError: a request failed or timed out, or the deployment does not exist.
        """
        client = cast("_ScheduleClient", self._client)
        try:
            # Built inside the boundary: Prefect refuses a cadence with a pydantic error.
            create = DeploymentScheduleCreate(
                schedule=CronSchedule(cron=schedule.cron, timezone=schedule.timezone),
                active=schedule.active,
                parameters=schedule.parameters,
                slug=schedule.slug,
            )
            created = await client.create_deployment_schedules(await self._deployment_id(client), [create])
        except _SCHEDULE_CALL_ERRORS as exc:
            raise OrchestrationUnavailableError(_SCHEDULES_UNAVAILABLE, error_class=type(exc).__name__) from None
        if len(created) != 1:
            raise OrchestrationUnavailableError(_SCHEDULES_UNAVAILABLE, error_class="UnexpectedScheduleCount")
        return str(created[0].id)

    async def update_schedule(self, orchestrator_id: str, schedule: DeploymentSchedule) -> None:
        """Set the cadence, the active flag, the slug and the parameters of one schedule of the deployment.

        Raises:
            OrchestrationUnavailableError: a request failed or timed out, or the schedule does not exist.
        """
        client = cast("_ScheduleClient", self._client)
        try:
            await client.update_deployment_schedule(
                await self._deployment_id(client),
                UUID(orchestrator_id),
                active=schedule.active,
                schedule=CronSchedule(cron=schedule.cron, timezone=schedule.timezone),
                parameters=schedule.parameters,
                slug=schedule.slug,
            )
        except _SCHEDULE_CALL_ERRORS as exc:
            raise OrchestrationUnavailableError(_SCHEDULES_UNAVAILABLE, error_class=type(exc).__name__) from None

    async def delete_schedule(self, orchestrator_id: str) -> None:
        """Delete one schedule of the service deployment; a schedule that no longer exists counts as deleted.

        Raises:
            OrchestrationUnavailableError: a request failed or timed out, or the deployment does not exist.
        """
        client = cast("_ScheduleClient", self._client)
        try:
            deployment_id = await self._deployment_id(client)
        except _SCHEDULE_CALL_ERRORS as exc:
            raise OrchestrationUnavailableError(_SCHEDULES_UNAVAILABLE, error_class=type(exc).__name__) from None
        try:
            await client.delete_deployment_schedule(deployment_id, UUID(orchestrator_id))
        except ObjectNotFound:
            return
        except _SCHEDULE_CALL_ERRORS as exc:
            raise OrchestrationUnavailableError(_SCHEDULES_UNAVAILABLE, error_class=type(exc).__name__) from None

    async def create_scheduled_runs(self) -> None:
        """Ask Prefect to create now the flow runs of the active schedules of the service deployment.

        Prefect's scheduler creates the flow runs of a schedule only for the start times after the
        moment its loop runs, about once a minute. A new or changed schedule therefore gets no flow
        run for a start that comes before that loop, and a change of any schedule deletes the future
        flow runs of every schedule of the deployment. This call runs the same creation at once
        (``POST /deployments/{id}/schedule``, from the current time). Prefect creates the flow runs
        exactly as its scheduler does, with the same idempotency key, so a flow run that exists is
        not created twice.

        Raises:
            OrchestrationUnavailableError: a request failed or timed out, or the deployment does not exist.
        """
        client = cast("_ScheduleClient", self._client)
        try:
            deployment_id = await self._deployment_id(client)
            await client.request("POST", "/deployments/{id}/schedule", path_params={"id": deployment_id}, json={})
        except _SCHEDULE_CALL_ERRORS as exc:
            raise OrchestrationUnavailableError(_SCHEDULES_UNAVAILABLE, error_class=type(exc).__name__) from None


def _observed_schedule(entry: Any) -> ObservedDeploymentSchedule:
    """Copy what the match step compares from one schedule that the orchestrator holds."""
    orchestrator_id = str(entry.id)
    slug = entry.slug if isinstance(entry.slug, str) and entry.slug else None
    cadence = entry.schedule
    cron = getattr(cadence, "cron", None)
    timezone_name = getattr(cadence, "timezone", None)
    if slug is None or not isinstance(cron, str) or not isinstance(timezone_name, str):
        return ObservedDeploymentSchedule(orchestrator_id=orchestrator_id, slug=slug, schedule=None)
    schedule = DeploymentSchedule(
        slug=slug, cron=cron, timezone=timezone_name, active=bool(entry.active), orchestrator_id=orchestrator_id
    )
    if dict(entry.parameters or {}) != schedule.parameters:
        return ObservedDeploymentSchedule(orchestrator_id=orchestrator_id, slug=slug, schedule=None)
    return ObservedDeploymentSchedule(orchestrator_id=orchestrator_id, slug=slug, schedule=schedule)


def _flow_run_log(entry: Any) -> FlowRunLog:
    """Copy the fields the log reader uses from one orchestrator log line."""
    return FlowRunLog(
        log_id=str(entry.id),
        flow_run_id=str(entry.flow_run_id),
        timestamp=entry.timestamp,
        level=int(entry.level),
        message=str(entry.message),
    )


def _pinned_list(value: object) -> list[Any]:
    """Require the pinned Prefect list response; every failure here means unavailable."""
    if not isinstance(value, list):
        raise ValueError  # noqa: TRY004 - pool_status contains ValueError, not TypeError.
    return cast("list[Any]", value)


def _canonical_uuid(value: object) -> str:
    """Return the canonical form of the UUID Prefect assigned to the worker."""
    if not isinstance(value, UUID):
        raise ValueError  # noqa: TRY004 - pool_status contains ValueError, not TypeError.
    return str(value)


def _validate_pool_worker(worker: PoolWorker) -> None:
    """Validate one internal worker observation against its documented domain."""
    try:
        canonical_worker_id = str(UUID(worker.worker_id))
    except ValueError:
        raise ValueError from None
    if canonical_worker_id != worker.worker_id:
        raise ValueError
    if worker.status not in {member.value.lower() for member in WorkerStatus}:
        raise ValueError
    heartbeat = worker.last_heartbeat
    if heartbeat is not None and heartbeat.utcoffset() is None:
        raise ValueError
    interval = worker.heartbeat_interval_seconds
    if interval is not None and (interval <= 0 or not isfinite(interval) or interval > _MAX_HEARTBEAT_INTERVAL_SECONDS):
        raise ValueError


def _cancellation_acknowledged(result: object, requested_state: State[T]) -> bool:
    """Accept only Prefect's acknowledgement of the requested cancelling transition."""
    if not isinstance(result, OrchestrationResult):
        return False
    state = result.state
    return (
        result.status is SetStateStatus.ACCEPT
        and isinstance(result.details, StateAcceptDetails)
        and state is not None
        and state.type is StateType.CANCELLING
        and state.name == requested_state.name
    )


def normalized_pool_status(snapshot: object) -> PoolStatus:
    """Map any malformed orchestration snapshot to the fixed unavailable value."""
    if not isinstance(snapshot, PoolStatus):
        return PoolStatus(detail_available=False, queue_depth=None, observed_at=None)
    try:
        return PoolStatus(
            detail_available=snapshot.detail_available,
            queue_depth=snapshot.queue_depth,
            observed_at=snapshot.observed_at,
            workers=snapshot.workers,
        )
    except (AttributeError, TypeError, ValueError):
        return PoolStatus(detail_available=False, queue_depth=None, observed_at=None)


def _status_value(value: object) -> str:
    """Normalize one Prefect worker status into the documented vocabulary."""
    if isinstance(value, WorkerStatus):
        return value.value.lower()
    if not isinstance(value, str):
        raise ValueError  # noqa: TRY004 - pool_status contains ValueError, not TypeError.
    status = value.lower()
    if status not in {member.value.lower() for member in WorkerStatus}:
        raise ValueError
    return status


def _pool_worker(worker: Any) -> PoolWorker:
    """Parse one Prefect worker record into the internal liveness evidence."""
    heartbeat = worker.last_heartbeat_time
    interval = worker.heartbeat_interval_seconds
    if heartbeat is not None and (not isinstance(heartbeat, datetime) or heartbeat.utcoffset() is None):
        raise ValueError
    if not isinstance(interval, int) or interval <= 0 or interval > _MAX_HEARTBEAT_INTERVAL_SECONDS:
        raise ValueError
    return PoolWorker(
        worker_id=_canonical_uuid(worker.id),
        status=_status_value(worker.status),
        last_heartbeat=heartbeat,
        heartbeat_interval_seconds=float(interval),
        name=_worker_name(getattr(worker, "name", None)),
    )


def _worker_name(value: object) -> str | None:
    """Keep a worker's name only when it is a non-empty string; any other value is no name."""
    return value if isinstance(value, str) and value else None
