# pylint: disable=too-many-lines  # one application service: the schedule requests, their checks and the match
"""Schedules of the Sync API: create, change, pause, resume, delete and take over, and the match with Prefect.

A schedule is stored in the product store. Prefect holds its cadence as one schedule of the
service deployment, with the identifier of the Sync schedule as its slug (spec 021, research R1).
The store is written first and Prefect second. One step, `match_prefect_schedules`, makes the
schedules of the deployment match the stored schedules. It runs after each schedule request, in the
background after the API process starts, and at the end of the bootstrap command (research R13).
The requests that wait for a match share the next one (`ScheduleService._failed_match`).

Idempotency (spec 037, research R5): a request that writes the schedule stores its answer and its
accepted event in the transaction of the write, with a body built from the written row, which says
``prefect_synced`` false. After the match with Prefect, the stored body is replaced with the body
read after the match. A stop between the two leaves the first body: a repeat with the same key
returns it and runs the match again. A request that finds the schedule already as it asks writes
no schedule and stores its answer with its claim time. A first attempt whose claim a newer attempt
took writes nothing and answers ``409 idempotency-in-progress``.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Final, Literal, get_args
from uuid import uuid4

import structlog
from pydantic import ValidationError

from infrahub_sync.account_roles import permission_requirement, schedule_permission
from infrahub_sync.configuration import (
    RemovedCredentialFormatError,
    SyncConfigurationParseError,
    parse_stored_sync_configuration,
)
from infrahub_sync.configuration.removed_credential_format import (
    CREDENTIAL_FORMAT_REMOVED_REASON,
    STORED_VERSION_FORMAT_REMOVED_MESSAGE,
)
from infrahub_sync.configuration.runtime import destination_has_branches
from infrahub_sync.execution import LiveSecretValues, collect_secret_values, redact
from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.product_store import (
    AuditEvent,
    EventDetails,
    MutationReceipt,
    ProductProjection,
    ProductStoreProviderError,
    ReceiptAnswer,
    ReceiptClaimLostError,
    RunFilters,
    ScheduleChangedError,
    ScheduleDeletedError,
    ScheduleExistsForConfigurationError,
    ScheduleFilters,
    ScheduleNameInUseError,
    ScheduleNotFoundError,
    ScheduleRecord,
    ScheduleSettingChange,
    ScheduleVersionNotValidForAdapterError,
    VersionCredentialsMissingError,
    configs,
    receipt_claim_time,
)
from infrahub_sync.product_store.models import (
    DEFAULT_START_LATE_SECONDS,
    SCHEDULE_ID_PATTERN,
    ScheduleSettingName,
    sync_adapter_refusal,
)

from . import schedule_cadence
from .events import SCHEDULE_START, SCHEDULE_STOPPED, schedule_decision_type, schedule_event
from .failure_cause import ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS
from .models import EmittedSchedulePage, EmittedScheduleResource, ScheduleNextStarts
from .orchestration import (
    DeploymentMissingError,
    DeploymentSchedule,
    ObservedDeploymentSchedule,
    OrchestrationUnavailableError,
    ServiceOrchestration,
)
from .paging import FilterValue, decode_cursor, timestamp_cursor, timestamp_key
from .service import ServiceAPIError, page_size_or_refuse

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from infrahub_sync.configuration.validation import AdapterValidation
    from infrahub_sync.product_store import ConfigurationSummary, ProductRun

    from .auth import Principal, PrincipalResolver
    from .models import (
        ChangeScheduleRequest,
        CreateScheduleRequest,
        ScheduleActionRequest,
        ScheduleNextStartsRequest,
    )

__all__ = ["ScheduleService", "match_prefect_schedules"]

logger = structlog.get_logger(__name__)

CREATE: Final = "schedule-create"
CHANGE: Final = "schedule-change"
PAUSE: Final = "schedule-pause"
RESUME: Final = "schedule-resume"
DELETE: Final = "schedule-delete"
TAKE_OVER: Final = "schedule-take-over"

_SCHEDULE_ID = re.compile(SCHEDULE_ID_PATTERN)
_SCHEDULE_STATES: Final = frozenset({"active", "paused", "stopped", "deleted"})
# How many times a request reads the schedule again when another writer changed it in between.
_SAVE_ATTEMPTS: Final = 3
# The refusal of a schedule that names a configuration version with an error finding for the
# active version of its adapter (spec 031, FR-026b).
SCHEDULE_VERSION_NOT_VALID_FOR_ADAPTER: Final = "schedule-version-not-valid-for-adapter"
# How many times one attempt of the start of the API process runs its stop step when the store fails,
# and the wait in seconds between two of these runs.
_STOP_ATTEMPTS: Final = 3
_STOP_RETRY_SECONDS: float = 2.0
_MATCH_PAGE_SIZE: Final = 200
# The latest moment of the next match. It can come earlier: the application repeats a failed match of its start
# (`app._schedule_match_loop`), and the liveness loop runs one (`ScheduleService.match_paused_schedules`).
_MATCHED_AGAIN: Final = "again at the latest at the next change to a schedule or at a restart of the Sync API"
_UNAVAILABLE_MESSAGE: Final = (
    "the schedule is stored, and the task manager could not be reached; the Sync API matches the task "
    f"manager to the stored schedules {_MATCHED_AGAIN}"
)
# The same answer when the product database failed while the task manager was matched to the stored
# schedules: the task manager was not the dependency that failed.
_STORE_UNAVAILABLE_MESSAGE: Final = (
    "the schedule is stored, and the product database failed while the task manager was matched to the "
    f"stored schedules; the Sync API matches them {_MATCHED_AGAIN}"
)
_MatchFailure = Literal["orchestration", "deployment-missing", "product-store"]
# What an operator runs when Prefect holds no service deployment (spec 041, FR-014 and FR-015).
_BOOTSTRAP_COMMAND: Final = "python -m infrahub_sync.service.bootstrap"
# What a stopped schedule needs before a resume is accepted, by the reason it stopped for.
_RESUME_ACTIONS: Final = {
    "owner-not-found": (
        "the owner's account is disabled or deleted; enable the account, or have another account take the schedule over"
    ),
}

# The reasons for which the Sync API stops a schedule that cannot run.
_StopReason = Literal["owner-not-found"]

# How far ahead `POST /schedules/next-starts` searches for start times: 1830 days, five years of
# 366 days, so the search covers at least five calendar years.
NEXT_STARTS_SEARCH_WINDOW: Final = timedelta(days=5 * 366)


def _secret_message(name: str) -> str:
    """Return the refusal message of a request value that holds a credential; it never quotes the value."""
    return f"{name} must not hold a credential"


# The stored fields of a schedule that its resource shows.
_RESOURCE_FIELDS: Final = frozenset(
    {
        "schedule_id",
        "name",
        "config_id",
        "registry_version",
        "cron",
        "timezone",
        "operation",
        "write_target",
        "write_when_left_out",
        "left_out_set_by",
        "left_out_set_at",
        "overlap_policy",
        "start_late_by_at_most_seconds",
        "waiting_start_at",
        "state",
        "state_reason",
        "owner",
        "prefect_synced",
        "consecutive_failures",
        "created_at",
        "updated_at",
    }
)

# The stored settings that a change can alter, in the order of the change request's fields.
_CHANGEABLE_SETTINGS: Final[tuple[ScheduleSettingName, ...]] = get_args(ScheduleSettingName)


def _change_details(stored: ScheduleRecord, changed: ScheduleRecord) -> EventDetails:
    """Return the details of a change event: each setting whose stored value differs, before and after.

    A setting that the request sent with its stored value is not listed. A setting that the
    change altered without the request naming it, such as ``write_when_left_out`` turned off
    by a change to branch review, is listed. No credential can be in a value: a change refuses
    a cadence or a time zone that holds one, and the store redacts the text values as it
    redacts the schedule.
    """
    return EventDetails(
        changes=tuple(
            ScheduleSettingChange(field=name, before=getattr(stored, name), after=getattr(changed, name))
            for name in _CHANGEABLE_SETTINGS
            if getattr(stored, name) != getattr(changed, name)
        )
    )


def _cadence_code(error: schedule_cadence.InvalidCadenceError) -> str:
    """Return the error code that names the refused value of a cadence."""
    return "schedule-cron-invalid" if error.field == "cron" else "schedule-timezone-invalid"


@dataclass(frozen=True)
class _FailedMatch:
    """A match that failed, or that the start skipped because its stop step failed: what failed, and its log line.

    ``error_class`` is the class name only, because the text of a provider error can hold an
    address. ``unexpected`` marks an error that is neither one of the task manager nor one of the
    product store.
    """

    failure: _MatchFailure
    event: str
    error_class: str | None
    unexpected: bool = False

    def write(self, step: str, *, repeated: bool = False) -> None:
        """Write the log line; for a missing deployment, it names the command that creates it.

        An unexpected error and a failure of the product store are logged at error level, and a
        task manager that could not be reached, or that holds no service deployment, as a warning.
        With ``repeated``, for a failure equal to the one before it, the line is a debug line.
        """
        if repeated:
            log = logger.debug
        elif self.unexpected or self.failure == "product-store":
            log = logger.error
        else:
            log = logger.warning
        command = {"command": _BOOTSTRAP_COMMAND} if self.failure == "deployment-missing" else {}
        log(self.event, step=step, error_class=self.error_class, **command)


class _StopRequiredError(Exception):
    """A resume found a reason that stops the schedule instead; the request stores the stop, then refuses."""

    def __init__(self, reason: _StopReason) -> None:
        super().__init__(reason)
        self.reason: _StopReason = reason


def _all_schedules(projection: ProductProjection, filters: ScheduleFilters) -> tuple[ScheduleRecord, ...]:
    """Return every stored schedule that matches ``filters``, read page after page."""
    schedules: list[ScheduleRecord] = []
    after: tuple[datetime, str] | None = None
    while True:
        page = projection.list_schedules(filters, after=after, limit=_MATCH_PAGE_SIZE)
        schedules.extend(page.items)
        if not page.has_more or not page.items:
            return tuple(schedules)
        last = page.items[-1]
        after = (last.created_at, last.schedule_id)


def _desired(schedule: ScheduleRecord) -> DeploymentSchedule:
    """Return the schedule of the deployment that a stored schedule needs; it is active only in the state active."""
    return DeploymentSchedule(
        slug=schedule.schedule_id, cron=schedule.cron, timezone=schedule.timezone, active=schedule.state == "active"
    )


async def match_prefect_schedules(projection: ProductProjection, orchestration: ServiceOrchestration) -> None:
    """Make the Prefect schedules of the service deployment match the stored schedules, by slug.

    Each stored schedule that is not deleted gets one Prefect schedule with its cadence, which is
    active only when the stored schedule is active. A Prefect schedule that differs is put back,
    and one whose slug is the identifier of no such stored schedule is deleted. A Prefect schedule
    whose slug is not a schedule identifier of Infrahub Sync is left as it is. The step reads what
    Prefect holds each time, so it also creates again a schedule that Prefect lost.

    Each schedule that matches is recorded with ``prefect_synced`` true. A schedule whose
    Prefect call or store write fails is recorded with ``prefect_synced`` false when the store
    can be written, and the step goes on with the other schedules; the first failure is raised
    at the end.

    When the step created, changed or deleted a Prefect schedule, it then asks Prefect to create
    the flow runs of the active schedules at once. Prefect's scheduler creates them only for the
    start times after its next loop, about a minute later, and a change or a deletion of one
    schedule deletes the waiting future flow runs of every schedule of the deployment; without
    this call, a start within that minute gets no flow run. A failure of this call is logged and
    not raised: the schedules match, and Prefect's scheduler creates the flow runs at its next loop.

    The calls to the store are synchronous, so the step lets the other tasks of the event loop run
    before each stored schedule. A change that such a task saves is not lost: `_match_one` reads the
    schedule again.

    Raises:
        OrchestrationUnavailableError: Prefect could not be reached.
        ProductStoreProviderError: The store failed to record the match of a schedule.
    """
    stored = _all_schedules(projection, ScheduleFilters())
    held, surplus = _held_by_slug(await orchestration.read_schedules())
    failures: list[OrchestrationUnavailableError | ProductStoreProviderError] = []
    changed = False
    for current in stored:
        await asyncio.sleep(0)
        try:
            changed |= await _match_one(projection, orchestration, current, held.pop(current.schedule_id, None))
        except (OrchestrationUnavailableError, ProductStoreProviderError) as error:
            failures.append(error)
            _record_not_synced(projection, current)
    for slug, leftover in held.items():
        try:
            # A schedule that was stored after the list above was read keeps its Prefect schedule.
            latest = projection.lookup_schedule(slug).value
            if latest is not None and latest.state != "deleted":
                continue
            await orchestration.delete_schedule(leftover.orchestrator_id)
            changed = True
            # The schedule is deleted, or it was never stored: Prefect holds nothing for it now.
            projection.record_schedule_prefect_sync(slug, prefect_schedule_id=None, synced=True)
        except (OrchestrationUnavailableError, ProductStoreProviderError) as error:
            failures.append(error)
    for duplicate in surplus:
        try:
            await orchestration.delete_schedule(duplicate.orchestrator_id)
            changed = True
        except OrchestrationUnavailableError as error:
            failures.append(error)
    if changed:
        await _create_scheduled_runs(orchestration)
    if failures:
        raise failures[0]


async def _create_scheduled_runs(orchestration: ServiceOrchestration) -> None:
    """Ask Prefect to create the flow runs of the active schedules now; log a failure and go on."""
    try:
        await orchestration.create_scheduled_runs()
    except OrchestrationUnavailableError as error:
        # Prefect's scheduler creates the flow runs at its next loop, about a minute later; a start
        # before that loop gets no flow run, and the next admitted start records it as missed.
        logger.warning("schedules.flow_runs_not_created", error_class=error.error_class)


async def _match_one(
    projection: ProductProjection,
    orchestration: ServiceOrchestration,
    current: ScheduleRecord,
    existing: ObservedDeploymentSchedule | None,
) -> bool:
    """Give one stored schedule the Prefect schedule it needs, record that it matches, and say if Prefect changed.

    The schedule is read again first: the list that the match step read can be older than a change
    that another request or the worker saved since. A schedule deleted in between is left to the
    match of its deletion. The match is recorded only when the schedule did not change after this
    read, so a later change keeps ``prefect_synced`` false until its own match.
    """
    latest = projection.lookup_schedule(current.schedule_id).value
    if latest is not None:
        if latest.state == "deleted":
            return False
        current = latest
    desired = _desired(current)
    changed = False
    if existing is None:
        orchestrator_id = await orchestration.create_schedule(desired)
        changed = True
    else:
        orchestrator_id = existing.orchestrator_id
        if existing.schedule is None or not existing.schedule.matches(desired):
            await orchestration.update_schedule(orchestrator_id, desired)
            changed = True
    if not current.prefect_synced or current.prefect_schedule_id != orchestrator_id:
        projection.record_schedule_prefect_sync(
            current.schedule_id,
            prefect_schedule_id=orchestrator_id,
            synced=True,
            expected_updated_at=current.updated_at,
        )
    return changed


def _record_not_synced(projection: ProductProjection, schedule: ScheduleRecord) -> None:
    """Record that a schedule whose match failed may differ from its Prefect schedule."""
    if not schedule.prefect_synced:
        return
    try:
        projection.record_schedule_prefect_sync(
            schedule.schedule_id, prefect_schedule_id=schedule.prefect_schedule_id, synced=False
        )
    except ProductStoreProviderError:
        # The match of the next request or start reads Prefect again and repairs it.
        logger.warning(
            "schedules.not_synced_unrecorded", schedule_id=schedule.schedule_id, error_class="ProductStoreProviderError"
        )


def _held_by_slug(
    observed: Sequence[ObservedDeploymentSchedule],
) -> tuple[dict[str, ObservedDeploymentSchedule], tuple[ObservedDeploymentSchedule, ...]]:
    """Return the Prefect schedules of Infrahub Sync by slug, and the further ones that repeat a slug.

    A Prefect schedule whose slug is not a schedule identifier of Infrahub Sync is in neither.
    """
    held: dict[str, ObservedDeploymentSchedule] = {}
    surplus: list[ObservedDeploymentSchedule] = []
    for item in observed:
        if item.slug is None or _SCHEDULE_ID.fullmatch(item.slug) is None:
            continue
        if item.slug in held:
            surplus.append(item)
        else:
            held[item.slug] = item
    return held, tuple(surplus)


@dataclass(frozen=True, slots=True)
class _Destination:
    """The destination adapter of a configuration version, and the branch that the version declares or ``None``."""

    name: str
    declared_branch: str | None


@dataclass(frozen=True, slots=True)
class _Request:
    """What every event and refusal of one schedule request names."""

    actor: str
    operation: str
    reason: str | None
    schedule_id: str | None = None
    config_id: str | None = None
    registry_version: int | None = None

    def of(self, schedule: ScheduleRecord) -> _Request:
        """Return the request with the schedule, its configuration and its version named."""
        return replace(
            self,
            schedule_id=schedule.schedule_id,
            config_id=schedule.config_id,
            registry_version=schedule.registry_version,
        )


def _newer_version(schedule: ScheduleRecord, summary: ConfigurationSummary | None) -> int | None:
    """Return the highest registered version of the configuration when it is higher than the schedule's (FR-007)."""
    latest = None if summary is None else summary.latest_version
    return latest if latest is not None and latest > schedule.registry_version else None


def _same_revision(body: Mapping[str, Any], schedule: ScheduleRecord) -> bool:
    """Say whether ``schedule`` holds the revision that a stored answer body shows, by its ``updated_at``.

    A body whose ``updated_at`` is missing or cannot be read shows no revision that can be
    compared, so it is not the same revision.
    """
    shown = body.get("updated_at")
    if not isinstance(shown, str):
        return False
    try:
        return datetime.fromisoformat(shown) == schedule.updated_at
    except ValueError:
        return False


def adapter_refusal(
    schedule: ScheduleRecord, latest_run: ProductRun | None, summary: ConfigurationSummary | None
) -> dict[str, Any] | None:
    """Say that the runs of an active schedule are refused for their adapter, from its latest run (spec 031).

    Returns the facts of the refusal while the latest run was refused for its adapter
    (``adapter_unavailable``) and the version that the run could not load is still the active
    version of the adapter of the configuration (``summary.adapter``). After an install, another
    version is active, and ``None`` is returned, although the latest run is still the refused one
    until the next start. A schedule that is paused, stopped or deleted does not run, so ``None`` is
    returned: an install does not start it again (FR-041a). `adapter_action_fields` splits the
    result by whether an install repairs the cause.
    """
    if schedule.state != "active" or latest_run is None:
        return None
    record = sync_adapter_refusal(latest_run.results)
    if record is None:
        return None
    refused = record.get("adapter")
    name = refused.get("name") if isinstance(refused, dict) else None
    version = refused.get("version") if isinstance(refused, dict) else None
    used = None if summary is None else summary.adapter
    if used is not None and (used.name, used.version) != (name, version):
        return None
    reason = record.get("reason")
    return {
        "run_id": latest_run.run_id,
        "config_id": schedule.config_id,
        "configuration_name": None if summary is None else summary.name,
        "reason": reason if isinstance(reason, str) else None,
        "adapter_name": name if isinstance(name, str) else None,
        "adapter_version": version if isinstance(version, str) else None,
    }


def adapter_action_fields(refusal: dict[str, Any] | None) -> dict[str, dict[str, Any] | None]:
    """Return ``waiting_for_adapter_action`` and ``refused_for_adapter`` of the schedule resource.

    A refusal whose cause an install repairs
    (``ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS``) is ``waiting_for_adapter_action``; any other
    cause, ``adapter-version-not-validated`` included, or a refusal with no cause code, is
    ``refused_for_adapter`` (FR-026c). At most one of the two is set.
    """
    repaired = refusal is not None and refusal["reason"] in ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS
    return {
        "waiting_for_adapter_action": refusal if repaired else None,
        "refused_for_adapter": None if repaired else refusal,
    }


class ScheduleService:  # pylint: disable=too-many-instance-attributes
    """Application service of the schedule routes.

    ``delivered_write_targets`` is the set of write targets that this build can run. A request
    for another write target is refused with ``schedule-setting-not-available``.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        projection: ProductProjection,
        orchestration: ServiceOrchestration,
        resolver: PrincipalResolver,
        *,
        delivered_write_targets: Collection[str],
        secrets: tuple[str, ...] = (),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._projection = projection
        self._orchestration = orchestration
        self._resolver = resolver
        self._delivered_write_targets = frozenset(delivered_write_targets)
        # Read again at each use, so the list holds the values registered in the current request.
        self._secrets = LiveSecretValues((*collect_secret_values(), *secrets))
        self._clock = clock
        # The failure of the last attempt of `start`, or ``None`` when it succeeded or none ran.
        self._start_failure: _FailedMatch | None = None
        # Held by the one match that runs: the background match of the start, a schedule request or the liveness loop.
        self._match_lock = asyncio.Lock()
        # Each caller of a match takes the next number when it arrives. The last match that ended is the match of
        # the callers up to `_matched_callers`, and `_last_match` is its failure, or ``None`` when it succeeded.
        self._callers = 0
        self._matched_callers = 0
        self._last_match: _FailedMatch | None = None

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def get_schedule(self, schedule_id: str) -> dict[str, Any]:
        """Return the resource of one schedule, also of a deleted schedule.

        Raises:
            ServiceAPIError: ``404 schedule-not-found``.
        """
        schedule = self._projection.lookup_schedule(schedule_id).value
        if schedule is None:
            raise self._error(404, "schedule-not-found", "the requested schedule does not exist")
        return self._resource(schedule)

    def list_schedules(
        self,
        *,
        operation: str | None = None,
        config_id: str | None = None,
        state: str | None = None,
        cursor: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Return one page of schedules, newest first; without ``state``, deleted schedules are left out.

        Raises:
            ServiceAPIError: ``422 request-invalid`` for an unknown state, a configuration
                identifier that is not one, or a limit outside 1-200.
            InvalidCursorError: ``cursor`` does not decode or was issued for other filters.
        """
        if state is not None and state not in _SCHEDULE_STATES:
            raise self._error(422, "request-invalid", "the request does not match the API schema")
        page_size = page_size_or_refuse(limit, secrets=self._secrets)
        try:
            store_filters = ScheduleFilters.model_validate(
                {"config_id": config_id, "state": state, "operation": operation}
            )
        except ValidationError:
            raise self._error(422, "request-invalid", "the request does not match the API schema") from None
        filters: dict[str, FilterValue] = {
            "list": "schedules",
            "config_id": config_id,
            "state": state,
            "operation": operation,
        }
        after = None if cursor is None else timestamp_key(decode_cursor(cursor, filters))
        page = self._projection.list_schedules(store_filters, after=after, limit=page_size)
        last = page.items[-1] if page.has_more else None
        next_cursor = None if last is None else timestamp_cursor(last.created_at, last.schedule_id, filters)
        emitted = EmittedSchedulePage.model_validate(
            {
                "items": tuple(self._emitted(schedule).model_dump() for schedule in page.items),
                "next_cursor": next_cursor,
            }
        )
        return emitted.model_dump(mode="json")

    def next_starts(self, request: ScheduleNextStartsRequest) -> dict[str, Any]:
        """Return the next start times of a cadence, as the scheduler computes them (spec 026, FR-031).

        The search ends 1830 days (``NEXT_STARTS_SEARCH_WINDOW``) after the service clock's time. Nothing is stored and no
        event is recorded, also on a refusal: a person calls this while typing a cadence.

        Raises:
            ServiceAPIError: ``422 secret-parameter-refused`` when ``cron`` or ``timezone`` holds a
                known credential, ``422 schedule-cron-invalid`` or ``422 schedule-timezone-invalid``
                with the message of ``POST /schedules``.
        """
        # Checked before the cadence: the cadence messages quote the expression.
        name = self._secret_value_name(cron=request.cron, timezone=request.timezone)
        if name is not None:
            raise self._error(422, "secret-parameter-refused", _secret_message(name))
        now = self._clock()
        searched_until = now + NEXT_STARTS_SEARCH_WINDOW
        try:
            starts = schedule_cadence.starts_between(request.cron, request.timezone, now, searched_until, request.count)
        except schedule_cadence.InvalidCadenceError as error:
            raise self._error(422, _cadence_code(error), error.reason) from None
        answer = ScheduleNextStarts(
            cron=request.cron, timezone=request.timezone, starts=starts, searched_until=searched_until
        )
        return answer.model_dump(mode="json")

    # ------------------------------------------------------------------
    # Requests
    # ------------------------------------------------------------------

    async def create(
        self, request: CreateScheduleRequest, principal: Principal, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Create a schedule that the caller owns, and hand it to Prefect.

        Raises:
            ServiceAPIError: one of the refusals of ``POST /schedules`` (contracts/http-api.md),
                or ``503 orchestration-unavailable`` when the schedule is stored and Prefect
                could not be reached.
        """
        now = self._clock()
        # Checked first, with a context that names no configuration: an identifier that holds a
        # credential must not reach an event as the configuration it names.
        self._refuse_secret_values(
            _Request(principal.actor, CREATE, request.reason),
            name=request.name,
            config_id=request.config_id,
            cron=request.cron,
            timezone=request.timezone,
        )
        context = _Request(principal.actor, CREATE, request.reason, None, request.config_id, request.registry_version)
        self._require_management(context, request.operation)
        if request.operation == "plan" and request.model_fields_set.intersection(
            {"write_target", "write_when_left_out"}
        ):
            raise self._refusal(
                context, 422, "schedule-plan-write-settings", "a plan schedule accepts no write settings"
            )
        write_target = request.write_target if request.operation == "sync" else None
        receipt = self._receipt(
            context, idempotency_key, None, f"s-{uuid4().hex}", request.model_dump(mode="json"), now
        )
        replayed = await self._replayed(receipt, context)
        if replayed is not None:
            return replayed
        # Checked before the configuration is read, so a caller can ask whether a write target is
        # delivered without registering a configuration first.
        self._require_delivered(context, write_target=write_target)
        destination = self._destination_of(context, request.config_id, request.registry_version)
        self._require_cadence(context, request.cron, request.timezone)
        self._require_write_settings(
            context,
            write_target=write_target,
            write_when_left_out=request.write_when_left_out,
            destination=destination,
        )
        self._require_valid_for_adapter(context, request.config_id, request.registry_version)
        reserved = self._reserve(receipt, context)
        if reserved.state == "accepted":
            return await self._replay(reserved, context)
        # From the claim on, the receipt is released on every exit but an answer, a stop that is not an `Exception`
        # included, so a retry with the same key runs again instead of answering
        # `409 idempotency-in-progress` (issue 469). The release names the claim time: after the
        # transaction that stored the answer the receipt is `accepted`, and after a lost claim a newer
        # attempt holds it, so in both cases the release changes nothing.
        created = False
        try:
            schedule = ScheduleRecord(
                schedule_id=reserved.resource_id,
                name=request.name,
                config_id=request.config_id,
                registry_version=request.registry_version,
                operation=request.operation,
                cron=request.cron,
                timezone=request.timezone,
                write_target=write_target,
                write_when_left_out=request.write_when_left_out,
                left_out_set_by=principal.actor if request.write_when_left_out else None,
                left_out_set_at=now if request.write_when_left_out else None,
                overlap_policy=request.overlap_policy,
                start_late_by_at_most_seconds=(
                    DEFAULT_START_LATE_SECONDS
                    if request.start_late_by_at_most_seconds is None
                    else request.start_late_by_at_most_seconds
                ),
                state="active",
                owner=principal.actor,
                created_at=now,
                updated_at=now,
            )
            # The refusals below name no schedule, because none was stored; the accepted event does.
            written = context.of(schedule)
            answer = self._receipt_answer(reserved, 201, written, now)
            self._projection.create_schedule(
                schedule, authorized_by=principal.actor, secrets=self._secrets, answer=answer
            )
            created = True
        except ReceiptClaimLostError:
            raise self._claim_lost(context, reserved.receipt_id) from None
        except PermissionError:
            raise self._forbidden(context, request.operation) from None
        except ScheduleNameInUseError:
            raise self._refusal(
                context,
                409,
                "schedule-name-in-use",
                f"a schedule that is not deleted already has the name {request.name!r}",
            ) from None
        except ScheduleExistsForConfigurationError as error:
            raise self._refusal(
                context,
                409,
                "schedule-exists-for-configuration",
                f"the configuration {request.config_id!r} already has the schedule {error.name!r} "
                f"({error.schedule_id}); a configuration has one schedule",
            ) from None
        except ScheduleVersionNotValidForAdapterError as error:
            # An install committed after the check above: the transaction of the
            # insert validated the version with the version that is active now.
            raise self._not_valid_for_adapter(context, request.registry_version, error.validation) from None
        except VersionCredentialsMissingError as error:
            raise self._credentials_missing(context, error) from None
        finally:
            if not created:
                self._release(reserved)
        return await self._matched_answer(reserved, written)

    async def change(
        self, schedule_id: str, request: ChangeScheduleRequest, principal: Principal, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Change one or more settings of a schedule; a setting that the request leaves out keeps its value.

        A change of the write target to ``branch-review`` sets ``write_when_left_out`` to
        false. ``left_out_set_by`` and ``left_out_set_at`` are set when the setting changes from
        false to true, and cleared when it changes to false.

        Raises:
            ServiceAPIError: one of the refusals of ``POST /schedules/{schedule_id}/change``.
        """
        context = _Request(principal.actor, CHANGE, request.reason)

        def changed(schedule: ScheduleRecord, now: datetime) -> ScheduleRecord:
            target = context.of(schedule)
            values = {
                name: value for name, value in request.model_dump(exclude={"reason"}).items() if value is not None
            }
            merged = {**schedule.model_dump(), **values}
            if merged["operation"] == "plan":
                if request.model_fields_set.intersection({"write_target", "write_when_left_out"}):
                    raise self._refusal(
                        target, 422, "schedule-plan-write-settings", "a plan schedule accepts no write settings"
                    )
                merged.update(write_target=None, write_when_left_out=False)
            elif schedule.operation == "plan" and request.write_target is None:
                raise self._refusal(
                    target,
                    422,
                    "schedule-write-target-required",
                    "changing a plan schedule to sync requires a write target",
                )
            if merged["write_target"] == "branch-review" and request.write_when_left_out is None:
                # The setting applies only to the default branch, so a change to branch review
                # turns it off (FR-004); a request that turns it on as well is refused below.
                merged["write_when_left_out"] = False
            self._refuse_secret_values(target, cron=request.cron, timezone=request.timezone)
            destination = self._destination_of(target, schedule.config_id, merged["registry_version"])
            self._require_cadence(target, merged["cron"], merged["timezone"])
            self._require_write_settings(
                target,
                write_target=merged["write_target"],
                write_when_left_out=merged["write_when_left_out"],
                destination=destination,
            )
            self._require_delivered(target, write_target=request.write_target)
            if request.registry_version is not None:
                self._require_valid_for_adapter(target, schedule.config_id, request.registry_version)
            if merged["write_when_left_out"] and not schedule.write_when_left_out:
                merged.update(left_out_set_by=principal.actor, left_out_set_at=now)
            elif not merged["write_when_left_out"]:
                merged.update(left_out_set_by=None, left_out_set_at=None)
            if merged["state"] == "active" and any(
                getattr(schedule, name) != merged[name] for name in _CHANGEABLE_SETTINGS
            ):
                merged["owner"] = principal.actor
            return ScheduleRecord.model_validate(merged)

        return await self._act(
            schedule_id,
            context,
            request.model_dump(mode="json"),
            idempotency_key,
            changed,
            details_of=_change_details,
        )

    async def pause(
        self, schedule_id: str, request: ScheduleActionRequest, principal: Principal, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Pause an active schedule. A pause of a schedule that is paused or stopped changes nothing.

        Raises:
            ServiceAPIError: ``403 forbidden``, ``404 schedule-not-found`` or ``409 schedule-deleted``.
        """
        context = _Request(principal.actor, PAUSE, request.reason)

        def paused(schedule: ScheduleRecord, now: datetime) -> ScheduleRecord:
            del now
            if schedule.state != "active":
                return schedule
            return schedule.model_copy(update={"state": "paused"})

        return await self._act(schedule_id, context, request.model_dump(mode="json"), idempotency_key, paused)

    async def resume(
        self, schedule_id: str, request: ScheduleActionRequest, principal: Principal, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Make a paused schedule active, or a stopped schedule whose reason no longer holds.

        A resume of an active schedule changes nothing. A stopped schedule whose stored reason
        still holds stays as it is, and the resume is refused. Otherwise, a paused or stopped
        schedule whose owner's account is disabled or deleted cannot run: the resume stores it in the state
        ``stopped`` with that reason and its ``schedule.stopped`` event, in one write, and is
        refused. A schedule that stopped for ``repeated-failures`` becomes active only when no
        such reason holds, and the store then sets its count of failed runs to zero.

        Raises:
            ServiceAPIError: ``403 forbidden``, ``404 schedule-not-found``, ``409 schedule-deleted``,
                or ``409 schedule-stopped`` when a reason to stop the schedule holds.
        """
        context = _Request(principal.actor, RESUME, request.reason)

        def resumed(schedule: ScheduleRecord, now: datetime) -> ScheduleRecord:
            del now
            if schedule.state == "active":
                return schedule
            reason = schedule.state_reason
            if reason == "owner-not-found" and self._owner_missing(schedule):
                raise self._stopped_refusal(context.of(schedule), reason)
            # A paused schedule, or a stopped one whose stored reason no longer holds (also
            # `repeated-failures`), that cannot run is stopped with the reason that holds now
            # (FR-002, FR-013).
            stop_reason = self._stop_reason(schedule)
            if stop_reason is not None:
                raise _StopRequiredError(stop_reason)
            return schedule.model_copy(update={"state": "active", "state_reason": None, "owner": principal.actor})

        return await self._act(schedule_id, context, request.model_dump(mode="json"), idempotency_key, resumed)

    async def delete(
        self, schedule_id: str, request: ScheduleActionRequest, principal: Principal, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Delete a schedule; its record is kept in the state ``deleted``, and a second deletion changes nothing.

        A run in progress is not cancelled. The open proposed change and its branch stay in
        Infrahub, and ``open_branch`` of the answer names them.

        Raises:
            ServiceAPIError: ``403 forbidden`` or ``404 schedule-not-found``.
        """
        context = _Request(principal.actor, DELETE, request.reason)

        def deleted(schedule: ScheduleRecord, now: datetime) -> ScheduleRecord:
            del now
            return schedule.model_copy(update={"state": "deleted", "state_reason": None})

        return await self._act(schedule_id, context, request.model_dump(mode="json"), idempotency_key, deleted)

    async def take_over(
        self, schedule_id: str, request: ScheduleActionRequest, principal: Principal, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Make the caller the account responsible for future starts of the schedule.

        A schedule stopped because its owner's account is disabled or deleted becomes active. A
        schedule stopped for another reason keeps its state. A manually paused schedule stays paused.

        Raises:
            ServiceAPIError: ``403 forbidden`` for a caller without the right to manage the schedule,
                ``404 schedule-not-found`` or ``409 schedule-deleted``.
        """
        context = _Request(principal.actor, TAKE_OVER, request.reason)

        def taken_over(schedule: ScheduleRecord, now: datetime) -> ScheduleRecord:
            del now
            changes: dict[str, Any] = {}
            if schedule.owner != principal.actor:
                changes["owner"] = principal.actor
            if schedule.state_reason == "owner-not-found":
                changes.update(state="active", state_reason=None)
            return schedule.model_copy(update=changes) if changes else schedule

        return await self._act(schedule_id, context, request.model_dump(mode="json"), idempotency_key, taken_over)

    # ------------------------------------------------------------------
    # The match with Prefect, and the start of the API process
    # ------------------------------------------------------------------

    async def match_paused_schedules(self) -> None:
        """Make Prefect match the store when a paused schedule is not recorded as synced, whatever the cause.

        The liveness loop calls this method in each of its iterations. A paused schedule is not
        synced when, for example, the match of its pause request failed. The match contains every
        stored schedule, and not only the paused ones.
        """
        pending = self._projection.list_schedules(ScheduleFilters(state="paused", prefect_synced=False), limit=1)
        if pending.items:
            await self._matched(step="worker-pause")

    async def start(self) -> _FailedMatch | None:
        """Run one attempt of the step of the start of the API process; return its failure, or ``None``.

        The step stops each active schedule whose owner's account is disabled or deleted, and
        writes the event of each stop. It then makes the Prefect schedules match the stored
        schedules. When Prefect or the product store fails, the schedules that Prefect does not
        hold keep ``prefect_synced`` false. The application runs the step again until an attempt
        succeeds (spec 041, FR-014).

        A failure that differs from the one of the attempt before is logged at the level that
        `_FailedMatch.write` gives it, and a repeated one at debug level. One INFO line reports the
        success after a failure.
        """
        try:
            failed = await self._stop_then_match()
        except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # An error of the stop step that is not one of the store: the next attempt repeats the step.
            failed = _FailedMatch("product-store", "schedules.stop_failed", type(error).__name__, unexpected=True)
        before, self._start_failure = self._start_failure, failed
        if failed is not None:
            failed.write("start", repeated=failed == before)
        elif before is not None:
            logger.info("schedules.matched_after_failure", step="start")
        return failed

    async def _stop_then_match(self) -> _FailedMatch | None:
        """Stop the schedules that cannot run, then make Prefect match the store; return the failure, or ``None``.

        A store error of the stop step is tried again ``_STOP_ATTEMPTS`` times in all, with a
        wait between the attempts. When every attempt fails, the match is skipped, so Prefect
        does not turn on a schedule that should be stopped. The worker checks the owner's account
        before each scheduled run as well.
        """
        for attempt in range(1, _STOP_ATTEMPTS + 1):
            try:
                await self._stop_schedules_that_cannot_run()
                break
            except ProductStoreProviderError:
                if attempt == _STOP_ATTEMPTS:
                    return _FailedMatch("product-store", "schedules.stop_failed", "ProductStoreProviderError")
                log = logger.warning if self._start_failure is None else logger.debug
                log("schedules.stop_retried", step="start", attempt=attempt, error_class="ProductStoreProviderError")
                await asyncio.sleep(_STOP_RETRY_SECONDS)
        return await self._failed_match()

    def _owner_missing(self, schedule: ScheduleRecord) -> bool:
        """Return whether the owner of the schedule is disabled or deleted now (``owner-not-found``)."""
        return self._resolver.principal_of(schedule.owner) is None

    def _stop_reason(self, schedule: ScheduleRecord) -> _StopReason | None:
        """Return the reason for which the Sync API stops the schedule when it starts, or ``None``."""
        if self._owner_missing(schedule):
            return "owner-not-found"
        return None

    async def _stop_schedules_that_cannot_run(self) -> None:
        """Stop each active schedule whose owner's account is disabled or deleted.

        The other tasks of the event loop run before each schedule, as in `match_prefect_schedules`.
        A schedule that such a task changed is skipped, and the next start checks it again.
        """
        for schedule in _all_schedules(self._projection, ScheduleFilters(state="active")):
            await asyncio.sleep(0)
            reason = self._stop_reason(schedule)
            if reason is None:
                continue
            now = self._clock()
            stopped = ScheduleRecord.model_validate(
                {
                    **schedule.model_dump(),
                    "state": "stopped",
                    "state_reason": reason,
                    "prefect_synced": False,
                    "updated_at": now,
                }
            )
            event = schedule_event(
                event_type=SCHEDULE_STOPPED,
                actor=schedule.owner,
                operation=SCHEDULE_START,
                reason=None,
                outcome=reason,
                schedule_id=schedule.schedule_id,
                config_id=schedule.config_id,
                registry_version=schedule.registry_version,
                created_at=now,
            )
            try:
                self._projection.update_schedule(
                    stopped, expected_updated_at=schedule.updated_at, events=(event,), secrets=self._secrets
                )
            except (ScheduleChangedError, ScheduleDeletedError, ScheduleNotFoundError):
                # Another writer changed the schedule after it was read; the next start checks it again.
                logger.warning("schedules.stop_skipped", schedule_id=schedule.schedule_id, state_reason=reason)
                continue
            logger.warning("schedules.stopped", schedule_id=schedule.schedule_id, state_reason=reason)

    async def _matched(self, *, step: str = "request") -> bool:
        """Make Prefect match the store, and return whether it did."""
        return await self._match(step=step) is None

    async def _match(self, *, step: str = "request") -> _MatchFailure | None:
        """Make Prefect match the store; return ``None``, or which dependency failed.

        The schedule is stored before this step, so the request must still save its answer and
        its event, whatever the step raises. The failure is logged at the level that
        `_FailedMatch.write` gives it, with a store error apart from a failure of the task manager.
        """
        failed = await self._failed_match()
        if failed is None:
            return None
        failed.write(step)
        return failed.failure

    async def _failed_match(self) -> _FailedMatch | None:
        """Make Prefect match the store; return the failure, which the caller logs, or ``None``.

        One match at a time runs in a process. Without this order, two matches could both find a
        schedule missing in Prefect. Prefect refuses the second create, and that match would record
        the schedule as not synced after the first match recorded it as synced. A match of another
        process, such as the bootstrap command, can still run at the same time.

        The callers that arrive during a match share the next one, so at most one match runs and one
        waits, whatever the number of callers. Each caller stores its change before it calls this
        method, and a match reads the store after it starts. A match that starts after a caller
        arrived therefore contains its change, and the match that runs when the caller arrives may
        not. A match that is cancelled is the match of no caller, and the next caller runs its own.
        """
        self._callers += 1
        caller = self._callers
        async with self._match_lock:
            if caller <= self._matched_callers:
                return self._last_match
            # The match reads the store before any other task runs, so it contains the changes of these callers.
            arrived = self._callers
            failed = await self._run_match()
            self._matched_callers, self._last_match = arrived, failed
            return failed

    async def _run_match(self) -> _FailedMatch | None:
        """Run one match, and return its failure, or ``None``."""
        try:
            await match_prefect_schedules(self._projection, self._orchestration)
        except DeploymentMissingError as error:
            return _FailedMatch("deployment-missing", "schedules.deployment_missing", error.error_class)
        except OrchestrationUnavailableError as error:
            return _FailedMatch("orchestration", "schedules.match_failed", error.error_class)
        except ProductStoreProviderError:
            return _FailedMatch("product-store", "schedules.match_store_failed", "ProductStoreProviderError")
        except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # The last boundary of the step: a driver error of the local store or a fault of
            # this code must not stop the answer of a stored request or the start of the API.
            return _FailedMatch("orchestration", "schedules.match_failed", type(error).__name__, unexpected=True)
        return None

    def _unavailable(self, failure: _MatchFailure, mutation_id: str) -> ServiceAPIError:
        """The ``503 orchestration-unavailable`` answer, with a message that names the dependency that failed."""
        message = _STORE_UNAVAILABLE_MESSAGE if failure == "product-store" else _UNAVAILABLE_MESSAGE
        return self._error(503, "orchestration-unavailable", message, mutation_id=mutation_id)

    # ------------------------------------------------------------------
    # One request
    # ------------------------------------------------------------------

    async def _act(
        self,
        schedule_id: str,
        context: _Request,
        body: dict[str, Any],
        idempotency_key: str,
        decide: Callable[[ScheduleRecord, datetime], ScheduleRecord],
        *,
        details_of: Callable[[ScheduleRecord, ScheduleRecord], EventDetails] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Run one request on an existing schedule: ``decide`` returns the schedule to store.

        ``decide`` returns the schedule that it received when the request changes nothing.
        ``details_of`` returns the details of the accepted event from the schedule as it was read
        and the schedule that the write stores; the event is saved with the answer (ADR 0033).
        """
        schedule = self._managed_schedule(schedule_id, context, body.get("operation"))
        context = context.of(schedule)
        now = self._clock()
        receipt = self._receipt(context, idempotency_key, schedule_id, schedule_id, body, now)
        replayed = await self._replayed(receipt, context)
        if replayed is not None:
            return replayed
        reserved: MutationReceipt | None = None
        # From the claim on, the receipt is released on every exit but an answer, a stop that is not an `Exception`
        # included, so a retry with the same key runs again instead of answering
        # `409 idempotency-in-progress` (issue 469). The release names the claim time: after the
        # transaction that stored the answer the receipt is `accepted`, and after a lost claim a newer
        # attempt holds it, so in both cases the release changes nothing.
        answered = False
        try:
            for _attempt in range(_SAVE_ATTEMPTS):
                if schedule.state == "deleted" and context.operation != DELETE:
                    raise self._refusal(
                        context, 409, "schedule-deleted", "the schedule is deleted and accepts no action"
                    )
                try:
                    wanted = schedule if schedule.state == "deleted" else decide(schedule, now)
                except _StopRequiredError as required:
                    try:
                        self._save_stop(schedule, required.reason, context, now)
                    except (ScheduleChangedError, ScheduleDeletedError):
                        schedule = self._managed_schedule(schedule_id, context, body.get("operation"))
                        now = self._clock()
                        continue
                    raise self._stopped_refusal(context, required.reason) from None
                if reserved is None:
                    reserved = self._reserve(receipt, context)
                    if reserved.state == "accepted":
                        # Nothing to release: the receipt holds no claim of this request.
                        answered = True
                        return await self._replay(reserved, context)
                # The write below is refused when the stored schedule changed after it was read
                # (`expected_updated_at`), so when it succeeds, `schedule` holds the values it replaced.
                details = None if details_of is None else details_of(schedule, wanted)
                if wanted is schedule:
                    failure, completed = await self._unchanged_answer(reserved, context, now, details=details)
                    answered = True
                    if failure is not None:
                        raise self._unavailable(failure, reserved.receipt_id)
                    assert completed.response_status is not None
                    assert completed.response_body is not None
                    return completed.response_status, completed.response_body
                # A fixed or adjusted service clock must still produce a new revision.
                now = max(now, schedule.updated_at + timedelta(microseconds=1))
                wanted = wanted.model_copy(update={"prefect_synced": False, "updated_at": now})
                written = context.of(wanted)
                answer = self._receipt_answer(reserved, 200, written, now, details=details)
                if not self._saved(schedule, wanted, context, answer):
                    # Another writer, such as the worker that stops a schedule, saved a change in between.
                    schedule = self._managed_schedule(schedule_id, context, body.get("operation"))
                    now = self._clock()
                    continue
                answered = True
                return await self._matched_answer(reserved, written)
            raise self._refusal(
                context,
                409,
                "schedule-changed",
                "the schedule changed while the request was processed; send the request again",
            )
        finally:
            if not answered:
                self._release(reserved)

    def _saved(
        self,
        schedule: ScheduleRecord,
        wanted: ScheduleRecord,
        context: _Request,
        answer: ReceiptAnswer[ScheduleRecord],
    ) -> bool:
        """Write ``wanted`` in place of ``schedule`` with the answer of the request; return whether it was written.

        Returns ``False`` when another writer changed or deleted the schedule after it was read;
        nothing was written and the receipt keeps its claim. The caller releases the receipt on a
        refusal.

        Raises:
            ServiceAPIError: the refusal of the write, or ``409 idempotency-in-progress`` when a
                newer attempt claimed the receipt.
        """
        try:
            self._projection.update_schedule(
                wanted,
                expected_updated_at=schedule.updated_at,
                authorized_by=context.actor,
                secrets=self._secrets,
                answer=answer,
            )
        except ReceiptClaimLostError:
            raise self._claim_lost(context.of(wanted), answer.receipt_id) from None
        except PermissionError:
            raise self._forbidden(context, wanted.operation) from None
        except ScheduleVersionNotValidForAdapterError as error:
            raise self._not_valid_for_adapter(context, wanted.registry_version, error.validation) from None
        except VersionCredentialsMissingError as error:
            raise self._credentials_missing(context, error) from None
        except (ScheduleChangedError, ScheduleDeletedError):
            return False
        return True

    def _save_stop(self, schedule: ScheduleRecord, reason: _StopReason, context: _Request, now: datetime) -> None:
        """Store a paused or stopped schedule as stopped with ``reason``, with its event, in one write.

        A paused schedule moves to ``stopped`` directly, and a stopped schedule gets the reason
        that holds now in place of the one it stopped for (data-model.md). The state stays
        inactive for Prefect, so ``prefect_synced`` keeps its value; a schedule that the worker
        stopped can still have an active Prefect schedule until the next match; its admission
        of a start answers ``schedule-not-active`` meanwhile. The event names the caller of the request that
        found the reason.

        Raises:
            ScheduleChangedError: Another writer saved a change of the schedule after it was read.
            ScheduleDeletedError: The schedule was deleted after it was read.
        """
        stopped = schedule.model_copy(update={"state": "stopped", "state_reason": reason, "updated_at": now})
        event = schedule_event(
            event_type=SCHEDULE_STOPPED,
            actor=context.actor,
            operation=context.operation,
            reason=None,
            outcome=reason,
            schedule_id=schedule.schedule_id,
            config_id=schedule.config_id,
            registry_version=schedule.registry_version,
            created_at=now,
        )
        self._projection.update_schedule(
            stopped, expected_updated_at=schedule.updated_at, events=(event,), secrets=self._secrets
        )
        logger.warning("schedules.stopped", schedule_id=schedule.schedule_id, state_reason=reason, step="resume")

    def _stopped_refusal(self, context: _Request, reason: _StopReason) -> ServiceAPIError:
        """Return the refusal of a resume of a schedule that is stopped for ``reason``, with its event."""
        return self._refusal(
            context,
            409,
            "schedule-stopped",
            f"the schedule is stopped with the reason {reason}: {_RESUME_ACTIONS[reason]}",
        )

    def _credentials_missing(self, context: _Request, error: VersionCredentialsMissingError) -> ServiceAPIError:
        """Return ``422 credential-not-found`` for a version that names missing stored credentials, with its event.

        The message lists the missing names, as a registration does, and the command that an
        administrator runs to create each one (contracts/http-api.md); a name is not secret.
        """
        commands = ", ".join(f"`infrahub-sync credentials create {name}`" for name in error.names)
        message = f"{error}; a Credential Manager creates each one with {commands}"
        return self._refusal(context, 422, "credential-not-found", message)

    def _release(self, receipt: MutationReceipt | None) -> None:
        """Return the receipt to ``reserved`` while it holds this request's claim time; a newer claim stays."""
        if receipt is not None:
            self._projection.release_mutation(
                receipt.receipt_id, claimed_at=receipt_claim_time(receipt), secrets=self._secrets
            )

    def _managed_schedule(self, schedule_id: str, context: _Request, requested: str | None) -> ScheduleRecord:
        """Check rights for both sides of a transition at the revision used to decide the request."""
        schedule = self._projection.lookup_schedule(schedule_id).value
        if schedule is None:
            raise self._refusal(context, 404, "schedule-not-found", "the requested schedule does not exist")
        self._require_management(context.of(schedule), schedule.operation)
        if requested is not None:
            self._require_management(context.of(schedule), requested)
        return schedule

    def _require_management(self, context: _Request, operation: str) -> None:
        principal = self._resolver.principal_of(context.actor)
        if principal is None or schedule_permission(operation) not in principal.permissions:
            raise self._forbidden(context, operation)

    def _forbidden(self, context: _Request, operation: str) -> ServiceAPIError:
        return self._refusal(
            context,
            403,
            "forbidden",
            permission_requirement((schedule_permission(operation),)),
            outcome="refused-authorization",
        )

    def _receipt(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        context: _Request,
        idempotency_key: str,
        target: str | None,
        resource_id: str,
        body: dict[str, Any],
        now: datetime,
    ) -> MutationReceipt:
        """Build the receipt of a schedule request; ``target`` is the schedule that the request acts on.

        The fingerprint leaves out the identifier that a create request generates, so a repeated
        create request has the fingerprint of the first.
        """
        fingerprint = sha256(
            canonical_json_bytes({"operation": context.operation, "schedule_id": target, "body": body})
        ).hexdigest()
        return MutationReceipt(
            receipt_id=f"m-{uuid4().hex}",
            actor=context.actor,
            key_digest=sha256(idempotency_key.encode()).hexdigest(),
            operation=context.operation,
            request_fingerprint=fingerprint,
            reason=context.reason,
            resource_kind="schedule",
            resource_id=resource_id,
            created_at=now,
            updated_at=now,
        )

    def _require_matching(self, stored: MutationReceipt, requested: MutationReceipt, context: _Request) -> None:
        if (stored.resource_kind, stored.operation, stored.request_fingerprint) != (
            requested.resource_kind,
            requested.operation,
            requested.request_fingerprint,
        ):
            raise self._refusal(
                context,
                409,
                "idempotency-conflict",
                "Idempotency-Key was already used by this actor for different content",
                outcome="refused-idempotency",
                mutation_id=stored.receipt_id,
            )

    async def _replayed(self, receipt: MutationReceipt, context: _Request) -> tuple[int, dict[str, Any]] | None:
        """Return the stored answer of a request that repeats an idempotency key, or ``None`` for a new request.

        A replay also runs the match with Prefect, so a request that was answered with
        ``orchestration-unavailable`` hands the schedule to Prefect when it is sent again.

        A stored body that still says ``prefect_synced`` false was not replaced after a match
        that succeeded: the process stopped before the replacement, or the match failed. After a
        match that succeeds, the replay replaces it with the body read after the match, as
        :meth:`_matched_answer` does, and returns that body; later replays return it unchanged
        (research R5). A body that says ``prefect_synced`` true is returned unchanged.

        The replacement is made only while the schedule holds the revision that the stored body
        shows (its ``updated_at``). After a later request changed the schedule, the schedule as
        stored now is the answer of that request, not of this one, so the stored body is returned
        unchanged.
        """
        existing = self._projection.lookup_mutation(receipt.actor, receipt.key_digest).value
        if existing is None:
            return None
        self._require_matching(existing, receipt, context)
        if existing.state != "accepted":
            return None
        return await self._replay(existing, context)

    async def _replay(self, existing: MutationReceipt, context: _Request) -> tuple[int, dict[str, Any]]:
        """Return the stored answer of the ``accepted`` receipt ``existing``, as :meth:`_replayed` describes."""
        assert existing.response_status is not None
        assert existing.response_body is not None
        schedule = self._projection.lookup_schedule(existing.resource_id).value
        if schedule is not None:
            self._require_management(context.of(schedule), schedule.operation)
        self._require_management(context, existing.response_body.get("operation", "sync"))
        self._audit(context if schedule is None else context.of(schedule), "replayed")
        if schedule is None or existing.response_body.get("prefect_synced") is not False:
            failure = await self._match()
            if failure is not None:
                raise self._unavailable(failure, existing.receipt_id)
            return existing.response_status, existing.response_body
        failure, current = await self._after_match(context.of(schedule))
        if failure is not None:
            raise self._unavailable(failure, existing.receipt_id)
        if not _same_revision(existing.response_body, current):
            # A later request changed the schedule: its state is not the answer of this request.
            return existing.response_status, existing.response_body
        completed = self._projection.replace_accepted_response_body(
            existing.receipt_id, response_body=self._resource(current), secrets=self._secrets
        )
        assert completed.response_status is not None
        assert completed.response_body is not None
        return completed.response_status, completed.response_body

    def _reserve(self, receipt: MutationReceipt, context: _Request) -> MutationReceipt:
        """Reserve the receipt and make this request its one caller in progress.

        Returns the stored receipt unclaimed when it is ``accepted`` already: an earlier attempt
        stored its answer after the lookup of :meth:`_replayed`, and the caller returns
        :meth:`_replay` of it (FR-005).

        Raises:
            ServiceAPIError: ``409 idempotency-conflict`` or ``409 idempotency-in-progress``.
        """
        stored, _created = self._projection.reserve_mutation(receipt, secrets=self._secrets)
        self._require_matching(stored, receipt, context)
        if stored.state == "accepted":
            return stored
        claimed_at = self._projection.claim_mutation(stored.receipt_id, secrets=self._secrets)
        if claimed_at is None:
            raise self._refusal(
                context,
                409,
                "idempotency-in-progress",
                "the matching request is still being processed",
                mutation_id=stored.receipt_id,
            )
        # The returned receipt carries the claim, so ``receipt_claim_time`` gives the claim time back.
        return stored.model_copy(update={"state": "processing", "updated_at": datetime.fromisoformat(claimed_at)})

    def _receipt_answer(
        self,
        receipt: MutationReceipt,
        status: int,
        context: _Request,
        now: datetime,
        *,
        details: EventDetails | None = None,
    ) -> ReceiptAnswer[ScheduleRecord]:
        """Build the answer that the schedule write stores on the receipt, with the accepted event.

        The body is built from the written schedule row only (`_written_resource`). The event
        carries ``now``, the time of the request's decision that the schedule record also carries,
        and ``details``.
        """
        return ReceiptAnswer(
            receipt_id=receipt.receipt_id,
            claimed_at=receipt_claim_time(receipt),
            status=status,
            body_for=self._written_resource,
            events=(self._event(context, "accepted", created_at=now, details=details),),
        )

    def _claim_lost(self, context: _Request, mutation_id: str) -> ServiceAPIError:
        """Return the refusal of a first attempt whose claim a newer attempt took; nothing was stored."""
        logger.warning("schedules.claim_lost", operation=context.operation, mutation_id=mutation_id)
        return self._refusal(
            context,
            409,
            "idempotency-in-progress",
            "the matching request is still being processed",
            mutation_id=mutation_id,
        )

    async def _after_match(self, context: _Request) -> tuple[_MatchFailure | None, ScheduleRecord]:
        """Match Prefect to the store, and return the failure, or ``None``, and the schedule read after it."""
        assert context.schedule_id is not None
        failure = await self._match()
        schedule = self._projection.lookup_schedule(context.schedule_id).value
        assert schedule is not None
        if failure is None and schedule.state == "deleted" and not schedule.prefect_synced:
            # Prefect holds no schedule for a deleted schedule, which is what the record asks for.
            self._projection.record_schedule_prefect_sync(schedule.schedule_id, prefect_schedule_id=None, synced=True)
            schedule = schedule.model_copy(update={"prefect_schedule_id": None, "prefect_synced": True})
        return failure, schedule

    async def _matched_answer(self, receipt: MutationReceipt, context: _Request) -> tuple[int, dict[str, Any]]:
        """Match Prefect to the store after a write that stored the answer, then replace the stored body.

        The write stored the answer with a body that says ``prefect_synced`` false; the body read
        after the match replaces it, also when the match failed (research R5).

        Raises:
            ServiceAPIError: ``503 orchestration-unavailable`` when Prefect could not be reached.
                The schedule and the answer are stored, and a repeated request returns the answer.
        """
        failure, schedule = await self._after_match(context)
        completed = self._projection.replace_accepted_response_body(
            receipt.receipt_id, response_body=self._resource(schedule), secrets=self._secrets
        )
        if failure is not None:
            raise self._unavailable(failure, receipt.receipt_id)
        assert completed.response_status is not None
        assert completed.response_body is not None
        return completed.response_status, completed.response_body

    async def _unchanged_answer(
        self, receipt: MutationReceipt, context: _Request, now: datetime, *, details: EventDetails | None = None
    ) -> tuple[_MatchFailure | None, MutationReceipt]:
        """Match Prefect to the store, then save the answer of a request that wrote no schedule, with its event.

        The answer is stored only while the receipt holds this request's claim time. Returns the
        failure of the match, or ``None``, and the completed receipt; the caller answers
        ``503 orchestration-unavailable`` for a failure, after the answer is stored.

        Raises:
            ServiceAPIError: ``409 idempotency-in-progress`` when a newer attempt claimed the
                receipt, and nothing is stored.
        """
        failure, schedule = await self._after_match(context)
        try:
            completed = self._projection.complete_mutation(
                receipt.receipt_id,
                response_status=200,
                response_body=self._resource(schedule),
                flow_run_id=None,
                events=(self._event(context, "accepted", created_at=now, details=details),),
                secrets=self._secrets,
                claimed_at=receipt_claim_time(receipt),
            )
        except ReceiptClaimLostError:
            raise self._claim_lost(context, receipt.receipt_id) from None
        return failure, completed

    # ------------------------------------------------------------------
    # The checks of a create and of a change
    # ------------------------------------------------------------------

    def _secret_value_name(self, **values: str | None) -> str | None:
        """Return the name of the first value that holds a known credential, or ``None``."""
        for name, value in values.items():
            if value is not None and redact(value, self._secrets) != value:
                return name
        return None

    def _refuse_secret_values(self, context: _Request, **values: str | None) -> None:
        name = self._secret_value_name(**values)
        if name is not None:
            raise self._refusal(
                context, 422, "secret-parameter-refused", _secret_message(name), outcome="refused-secret-parameter"
            )

    def _destination_of(self, context: _Request, config_id: str, registry_version: int) -> _Destination:
        """Return the destination adapter of the configuration version and the branch it declares.

        Raises:
            ServiceAPIError: ``404 configuration-version-not-found``, ``422
                credential-format-removed`` for a version stored in the removed credential
                format (spec 027, FR-021), or ``503 configuration-version-invalid`` for any
                other registered version that cannot be read.
        """
        stored = self._projection.lookup_configuration_version(config_id, registry_version).value
        if stored is None:
            raise self._refusal(
                context,
                404,
                "configuration-version-not-found",
                "the requested configuration version does not exist",
            )
        try:
            sync_configuration = parse_stored_sync_configuration(stored.declared_content).sync_configuration
        except RemovedCredentialFormatError:
            # No run of this version can start, so no schedule may name it. The message is fixed
            # text, the same as on the run routes, and names nothing of the stored content.
            raise self._refusal(
                context, 422, CREDENTIAL_FORMAT_REMOVED_REASON, STORED_VERSION_FORMAT_REMOVED_MESSAGE
            ) from None
        except SyncConfigurationParseError:
            raise self._refusal(
                context, 503, "configuration-version-invalid", "the registered configuration version is invalid"
            ) from None
        destination = sync_configuration.configuration.destination
        declared = (destination.settings or {}).get("branch")
        return _Destination(
            name=destination.name, declared_branch=declared if isinstance(declared, str) and declared else None
        )

    def _require_valid_for_adapter(self, context: _Request, config_id: str, registry_version: int) -> None:
        """Validate a configuration version with the active version of its adapter (spec 031, FR-026b).

        The store validates the stored version and records the validation when it has no error
        finding, in one transaction. A version whose adapter has no active version is not
        validated here: nothing is refused for it, and its runs are refused with
        ``adapter-not-installed``. The caller read the version before, so it exists and it is a
        sync configuration.

        The transaction that writes the schedule checks again, under the lock of the active
        version (``ScheduleVersionNotValidForAdapterError``), because an install
        can commit between this check and that write.

        Raises:
            ServiceAPIError: ``422 schedule-version-not-valid-for-adapter`` when the version has
                an error finding. ``details.findings`` holds every finding, redacted with the
                secrets of this server, and no value of a setting.
        """
        validation = self._projection.validate_version_for_adapter(
            config_id, registry_version, secrets=self._secrets, now=self._clock()
        )
        if validation is None or validation.valid:
            return
        raise self._not_valid_for_adapter(context, registry_version, validation)

    def _not_valid_for_adapter(
        self, context: _Request, registry_version: int, validation: AdapterValidation
    ) -> ServiceAPIError:
        """Record and return the refusal ``422 schedule-version-not-valid-for-adapter`` with its findings."""
        self._audit(context, f"refused-{SCHEDULE_VERSION_NOT_VALID_FOR_ADAPTER}")
        return ServiceAPIError(
            422,
            SCHEDULE_VERSION_NOT_VALID_FOR_ADAPTER,
            f"configuration version {registry_version} has an error finding with the active version of its "
            "adapter; `details.findings` lists each finding",
            details={
                "findings": [
                    configs.redact_finding(finding, self._secrets).model_dump(mode="json")
                    for finding in validation.findings
                ]
            },
            secrets=self._secrets,
        )

    def _require_cadence(self, context: _Request, cron: str, timezone_name: str) -> None:
        try:
            schedule_cadence.validate(cron, timezone_name)
        except schedule_cadence.InvalidCadenceError as error:
            raise self._refusal(context, 422, _cadence_code(error), error.reason) from None

    def _require_write_settings(
        self, context: _Request, *, write_target: str | None, write_when_left_out: bool, destination: _Destination
    ) -> None:
        """Refuse a write target that the configuration version does not allow.

        A run with branch review writes to a new branch of the destination, so a destination
        without branches refuses it (spec 036, FR-013).
        """
        if write_target == "branch-review" and not destination_has_branches(destination.name):
            raise self._refusal(
                context,
                422,
                "destination-has-no-branches",
                f"the destination adapter {destination.name!r} has no branches, so a run with branch review "
                "cannot write to a branch for review; use the write target default-branch",
            )
        if write_target == "branch-review" and destination.declared_branch is not None:
            raise self._refusal(
                context,
                409,
                "schedule-branch-declared",
                "the configuration version declares its own destination branch, so a run with branch review "
                "would write to that branch with no review; use the write target default-branch",
            )
        if write_target == "branch-review" and write_when_left_out:
            raise self._refusal(
                context,
                422,
                "schedule-left-out-not-applicable",
                "write_when_left_out applies only to the write target default-branch; a run with branch review "
                "always writes the remaining records, and its proposed change states the count left out",
            )

    def _require_delivered(self, context: _Request, *, write_target: str | None) -> None:
        """Refuse a write target that this build does not run; ``None`` is a write target that a change leaves out."""
        if write_target is None or write_target in self._delivered_write_targets:
            return
        message = f"the write target {write_target} is not available on this Sync API"
        raise self._refusal(context, 422, "schedule-setting-not-available", message)

    # ------------------------------------------------------------------
    # Resources, events and errors
    # ------------------------------------------------------------------

    def _next_start_at(self, schedule: ScheduleRecord) -> datetime | None:
        """Return the next start of an active schedule, or ``None``."""
        if schedule.state != "active":
            return None
        try:
            return schedule_cadence.next_start(schedule.cron, schedule.timezone, self._clock())
        except schedule_cadence.InvalidCadenceError:
            return None

    def _written_resource(self, schedule: ScheduleRecord) -> dict[str, Any]:
        """Return the resource of a schedule built from its row only, as the write stores it on the receipt.

        It runs inside the transaction of the write, so it makes no store call: the fields that
        need other reads (``newer_version``, ``last_run_id``, ``open_branch`` and the adapter
        refusals) are left empty, and the body read after the match replaces it.
        """
        return EmittedScheduleResource.model_validate(
            {**schedule.model_dump(include=set(_RESOURCE_FIELDS)), "next_start_at": self._next_start_at(schedule)}
        ).model_dump(mode="json")

    def _emitted(self, schedule: ScheduleRecord) -> Any:
        """Build the bounded resource of a schedule, with the values that are computed and not stored."""
        next_start_at = self._next_start_at(schedule)
        runs = self._projection.list_runs(RunFilters(schedule_id=schedule.schedule_id), limit=1).items
        summary = self._projection.lookup_configuration(schedule.config_id).value
        open_branches = self._projection.schedule_branches(schedule.schedule_id, states=("open",))
        open_branch = None
        if open_branches:
            latest = open_branches[-1]
            open_branch = {
                "run_id": latest.run_id,
                "branch": latest.branch,
                "proposed_change_id": latest.proposed_change_id,
            }
        return EmittedScheduleResource.model_validate(
            {
                **schedule.model_dump(include=set(_RESOURCE_FIELDS)),
                "next_start_at": next_start_at,
                "newer_version": _newer_version(schedule, summary),
                "last_run_id": runs[0].run_id if runs else None,
                "open_branch": open_branch,
                **adapter_action_fields(adapter_refusal(schedule, runs[0] if runs else None, summary)),
            }
        )

    def _resource(self, schedule: ScheduleRecord) -> dict[str, Any]:
        """Return the schedule resource as the API answers it."""
        return self._emitted(schedule).model_dump(mode="json")

    def _event(
        self,
        context: _Request,
        outcome: str,
        *,
        created_at: datetime | None = None,
        details: EventDetails | None = None,
    ) -> AuditEvent:
        return schedule_event(
            event_type=schedule_decision_type(context.operation, outcome),
            actor=context.actor,
            operation=context.operation,
            reason=context.reason,
            outcome=outcome,
            schedule_id=context.schedule_id,
            config_id=context.config_id,
            registry_version=context.registry_version,
            created_at=self._clock() if created_at is None else created_at,
            details=details,
        )

    def _audit(self, context: _Request, outcome: str) -> None:
        """Record the event of a decision that saves nothing else: a refusal or a replay."""
        self._projection.record_audit(self._event(context, outcome), secrets=self._secrets)

    def _refusal(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        context: _Request,
        status: int,
        code: str,
        message: str,
        *,
        outcome: str | None = None,
        mutation_id: str | None = None,
    ) -> ServiceAPIError:
        """Record the event of a refusal, then return the error for the caller to raise."""
        self._audit(context, outcome or f"refused-{code}")
        return self._error(status, code, message, mutation_id=mutation_id)

    def _error(self, status: int, code: str, message: str, *, mutation_id: str | None = None) -> ServiceAPIError:
        return ServiceAPIError(status, code, message, mutation_id=mutation_id, secrets=self._secrets)
