"""Build the typed event each Sync API decision and each stage result records (spec 012, FR-012).

The event type follows the table in the spec's data model: a request's outcome names a run or
configuration decision, and a stage's outcome names the stage result. A request refused for a
missing or invalid token gets no type, because the event list never returns it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from infrahub_sync.product_store import (
    SCHEDULE_START_OPERATION,
    SCHEDULE_STOPPED_EVENT_TYPE,
    AuditEvent,
    AutomaticResume,
    EventDetails,
    ProductRun,
    RelatedResource,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub_sync.product_store.adapter_installs import SourceKind as AdapterSourceKind

_RUN_PREFIX = "infrahub_sync.run."
_CONFIG_PREFIX = "infrahub_sync.config."
_SCHEDULE_PREFIX = "infrahub_sync.schedule."
_ACCOUNT_PREFIX = "infrahub_sync.account."
_CREDENTIAL_PREFIX = "infrahub_sync.credential."
_ADAPTER_PREFIX = "infrahub_sync.adapter."
# The event a successful stage records, by stage.
_STAGE_SUCCESS_TYPES = {
    "plan": f"{_RUN_PREFIX}planned",
    "verify": f"{_RUN_PREFIX}verified",
    "apply": f"{_RUN_PREFIX}applied",
    "sync": f"{_RUN_PREFIX}synced",
    # A resume of an interrupted apply (spec 016): the rest of the saved plan was applied.
    "resume": f"{_RUN_PREFIX}resumed",
}
RUN_CANCELLED = f"{_RUN_PREFIX}cancelled"
RUN_FAILED = f"{_RUN_PREFIX}failed"
# The decision on resuming an interrupted write without a person (spec 030, FR-017): Sync
# submitted the resume, or the decision ended without a resume. Their operation is
# ``AUTOMATIC_RESUME_OPERATION`` and their details hold codes and counts only.
RUN_AUTOMATIC_RESUME_STARTED = f"{_RUN_PREFIX}automatic_resume_started"
RUN_AUTOMATIC_RESUME_NOT_STARTED = f"{_RUN_PREFIX}automatic_resume_not_started"
AUTOMATIC_RESUME_OPERATION = "automatic-resume"
CONFIG_REGISTERED = f"{_CONFIG_PREFIX}registered"
CONFIG_VERSION_REGISTERED = f"{_CONFIG_PREFIX}version_registered"
# A version request whose content matches an existing version returns that version.
CONFIG_VERSION_RETRIEVED = f"{_CONFIG_PREFIX}version_retrieved"
# The events of a schedule request (spec 021, contracts/events.md).
SCHEDULE_CREATED = f"{_SCHEDULE_PREFIX}created"
SCHEDULE_CHANGED = f"{_SCHEDULE_PREFIX}changed"
SCHEDULE_PAUSED = f"{_SCHEDULE_PREFIX}paused"
SCHEDULE_RESUMED = f"{_SCHEDULE_PREFIX}resumed"
SCHEDULE_DELETED = f"{_SCHEDULE_PREFIX}deleted"
SCHEDULE_TAKEN_OVER = f"{_SCHEDULE_PREFIX}taken_over"
SCHEDULE_REFUSED = f"{_SCHEDULE_PREFIX}refused"
SCHEDULE_REPLAYED = f"{_SCHEDULE_PREFIX}replayed"
# The events of a start, written when the worker admits a scheduled flow run. Their
# ``operation`` is ``SCHEDULE_START``.
SCHEDULE_START = SCHEDULE_START_OPERATION
SCHEDULE_START_SKIPPED = f"{_SCHEDULE_PREFIX}start_skipped"
SCHEDULE_START_QUEUED = f"{_SCHEDULE_PREFIX}start_queued"
SCHEDULE_START_MISSED = f"{_SCHEDULE_PREFIX}start_missed"
SCHEDULE_START_FAILED = f"{_SCHEDULE_PREFIX}start_failed"
# The product store writes this event itself when the fifth failed run in a row ends, so it
# owns the name.
SCHEDULE_STOPPED = SCHEDULE_STOPPED_EVENT_TYPE
# The events of a proposed change, written by the worker after the write is committed.
SCHEDULE_PROPOSED_CHANGE_OPENED = f"{_SCHEDULE_PREFIX}proposed_change_opened"
SCHEDULE_PROPOSED_CHANGE_REPLACED = f"{_SCHEDULE_PREFIX}proposed_change_replaced"
SCHEDULE_PROPOSED_CHANGE_KEPT = f"{_SCHEDULE_PREFIX}proposed_change_kept"
SCHEDULE_PROPOSED_CHANGE_FAILED = f"{_SCHEDULE_PREFIX}proposed_change_failed"
# The event an accepted schedule request records, by the operation of the request.
_SCHEDULE_ACCEPTED_TYPES = {
    "schedule-create": SCHEDULE_CREATED,
    "schedule-change": SCHEDULE_CHANGED,
    "schedule-pause": SCHEDULE_PAUSED,
    "schedule-resume": SCHEDULE_RESUMED,
    "schedule-delete": SCHEDULE_DELETED,
    "schedule-take-over": SCHEDULE_TAKEN_OVER,
}
# The events of the account actions. An action is written with underscores, as every event type is.
ACCOUNT_SIGNED_IN = f"{_ACCOUNT_PREFIX}signed_in"
ACCOUNT_SIGNED_OUT = f"{_ACCOUNT_PREFIX}signed_out"
ACCOUNT_CREATED = f"{_ACCOUNT_PREFIX}created"
ACCOUNT_DISABLED = f"{_ACCOUNT_PREFIX}disabled"
ACCOUNT_ENABLED = f"{_ACCOUNT_PREFIX}enabled"
# An administrator or an Account Manager set the password of an account.
ACCOUNT_PASSWORD_SET = f"{_ACCOUNT_PREFIX}password_set"
# An account changed its own password.
ACCOUNT_PASSWORD_CHANGED = f"{_ACCOUNT_PREFIX}password_changed"
# An administrator or an Account Manager ended the refusal that follows repeated failed sign-ins.
ACCOUNT_UNLOCKED = f"{_ACCOUNT_PREFIX}unlocked"
ACCOUNT_TOKEN_CREATED = f"{_ACCOUNT_PREFIX}token_created"
ACCOUNT_TOKEN_DELETED = f"{_ACCOUNT_PREFIX}token_deleted"
# An administrator or an Account Manager granted or revoked a role of an account.
ACCOUNT_ROLE_CHANGED = f"{_ACCOUNT_PREFIX}role_changed"
# An administrator changed the level of an account.
ACCOUNT_LEVEL_SET = f"{_ACCOUNT_PREFIX}level_set"
# An administrator or an Account Manager deleted an account. The store writes this event in the transaction of the deletion.
ACCOUNT_DELETED = f"{_ACCOUNT_PREFIX}deleted"
# A request for an account action that was refused: its outcome says why.
ACCOUNT_REFUSED = f"{_ACCOUNT_PREFIX}refused"


def _decision_action(outcome: str) -> str | None:
    """Name the action a request decision records, or nothing for a refused authentication."""
    if outcome == "refused-authentication":
        return None
    if outcome.startswith("refused-"):
        return "refused"
    if outcome in {"accepted", "replayed", "unavailable"}:
        return outcome
    # A cancel that withdraws a finished plan is an accepted request (spec 014).
    if outcome == "accepted-withdrawn":
        return "accepted"
    msg = f"no event type for the request outcome {outcome!r}"
    raise ValueError(msg)


def run_decision_type(outcome: str) -> str | None:
    """Return the run event type for a request's outcome, such as ``infrahub_sync.run.refused``."""
    action = _decision_action(outcome)
    return None if action is None else f"{_RUN_PREFIX}{action}"


def config_decision_type(outcome: str) -> str | None:
    """Return the configuration event type for a refused, replayed or unavailable request."""
    action = _decision_action(outcome)
    return None if action is None else f"{_CONFIG_PREFIX}{action}"


def schedule_decision_type(operation: str, outcome: str) -> str | None:
    """Return the schedule event type for the outcome of a schedule request.

    An accepted request records the event of its operation, such as
    ``infrahub_sync.schedule.paused`` for ``schedule-pause``. A refused request records
    ``infrahub_sync.schedule.refused`` and a repeated idempotency key
    ``infrahub_sync.schedule.replayed``. A request refused for a missing or invalid token has
    no type.

    Raises:
        ValueError: The outcome, or the operation of an accepted request, has no schedule event.
    """
    if outcome == "refused-authentication":
        return None
    if outcome.startswith("refused-"):
        return SCHEDULE_REFUSED
    if outcome == "replayed":
        return SCHEDULE_REPLAYED
    if outcome == "accepted":
        try:
            return _SCHEDULE_ACCEPTED_TYPES[operation]
        except KeyError:
            msg = f"no schedule event type for the operation {operation!r}"
            raise ValueError(msg) from None
    msg = f"no schedule event type for the request outcome {outcome!r}"
    raise ValueError(msg)


# The events of the stored credentials (spec 027, contracts/http-api.md). Each names the
# credential by its name and its revision, never a value.
CREDENTIAL_CREATED = f"{_CREDENTIAL_PREFIX}created"
CREDENTIAL_VALUE_CHANGED = f"{_CREDENTIAL_PREFIX}value_changed"
CREDENTIAL_UPDATED = f"{_CREDENTIAL_PREFIX}updated"
CREDENTIAL_DELETED = f"{_CREDENTIAL_PREFIX}deleted"
CREDENTIAL_REFUSED = f"{_CREDENTIAL_PREFIX}refused"
CREDENTIAL_RELEASED = f"{_CREDENTIAL_PREFIX}released"


def credential_event(  # pylint: disable=too-many-arguments
    event_type: str,
    *,
    actor: str,
    operation: str,
    name: str | None,
    revision: int | None = None,
    outcome: str = "accepted",
    cause: str | None = None,
    created_at: datetime | None = None,
) -> AuditEvent:
    """Build the event of one credential action, which names the credential and its revision.

    ``actor`` is an account identifier. ``name`` is ``None`` for a refusal that came before the
    request named a credential that can be recorded. The event holds no value.
    """
    related = [RelatedResource(kind="account", id=actor)]
    if name is not None:
        related.append(RelatedResource(kind="credential", id=name))
    details = None if revision is None and cause is None else EventDetails(revision=revision, cause=cause)
    return AuditEvent(
        event_id=f"a-{uuid4().hex}",
        run_id=None,
        actor=actor,
        operation=operation,
        reason=None,
        outcome=outcome,
        created_at=created_at or datetime.now(UTC),
        event_type=event_type,
        related=tuple(related),
        details=details,
    )


def credentials_released_event(  # pylint: disable=too-many-arguments
    *,
    actor: str,
    operation: str,
    run_id: str,
    config_id: str | None,
    registry_version: int | None,
    released: Sequence[tuple[str, int]],
    created_at: datetime,
) -> AuditEvent:
    """Build the one event of a release of stored values to a stage execution of a run.

    ``released`` holds the name and the revision of each credential released. The event names
    every credential. ``details.revision`` is set when one credential was released: the details
    of an event hold one revision, and ``run_credential_uses`` holds the revision of each block.
    The event holds no value.
    """
    names = sorted({name for name, _revision in released})
    revisions = {revision for _name, revision in released}
    related = [RelatedResource(kind="account", id=actor)]
    related.extend(RelatedResource(kind="credential", id=name) for name in names)
    single = len(names) == 1 and len(revisions) == 1
    return AuditEvent(
        event_id=f"a-{uuid4().hex}",
        run_id=run_id,
        actor=actor,
        operation=operation,
        reason=None,
        outcome="accepted",
        created_at=created_at,
        event_type=CREDENTIAL_RELEASED,
        config_id=config_id,
        registry_version=registry_version,
        related=tuple(related),
        details=EventDetails(revision=next(iter(revisions))) if single else None,
    )


def check_credential_released_event(  # pylint: disable=too-many-arguments
    *,
    actor: str,
    starter: str,
    operation: str,
    config_id: str | None,
    registry_version: int | None,
    name: str,
    revision: int,
    created_at: datetime,
) -> AuditEvent:
    """Build the event of a release of the destination credential to a destination check job (spec 036, T032).

    ``actor`` is the worker account that received the value and ``starter`` the account that started
    the check. The event names both accounts and the credential, with its revision, and the
    configuration version of a check of a registered version. It has no run and holds no value.
    """
    related = {RelatedResource(kind="account", id=actor), RelatedResource(kind="account", id=starter)}
    related.add(RelatedResource(kind="credential", id=name))
    return AuditEvent(
        event_id=f"a-{uuid4().hex}",
        run_id=None,
        actor=actor,
        operation=operation,
        reason=None,
        outcome="accepted",
        created_at=created_at,
        event_type=CREDENTIAL_RELEASED,
        config_id=config_id,
        registry_version=registry_version,
        related=tuple(related),
        details=EventDetails(revision=revision),
    )


# The events of the registered adapters (spec 031, contracts/http-api.md). Each names the adapter
# version as ``<name>@<version>``, with its checksum. None holds a
# setting value or a byte of the adapter file.
ADAPTER_REGISTERED = f"{_ADAPTER_PREFIX}registered"
# The removal of the stored source of a version: by the expiry task, by the reserved actor
# ``sync:expiry`` (FR-021, FR-096, decision of T262), or by an administrator, with the account and
# the reason (decision of the product owner of 2026-12-08). Each refusal of a removal by an
# administrator is recorded as ``adapter.removal_refused``, with its code.
ADAPTER_REMOVED = f"{_ADAPTER_PREFIX}removed"
ADAPTER_REGISTRATION_REFUSED = f"{_ADAPTER_PREFIX}registration_refused"
ADAPTER_REMOVAL_REFUSED = f"{_ADAPTER_PREFIX}removal_refused"
# The events of an install (spec 031, phase 11). The activation and its two events are removed
# (FR-056, T215).
ADAPTER_INSTALLED = f"{_ADAPTER_PREFIX}installed"
ADAPTER_INSTALL_REFUSED = f"{_ADAPTER_PREFIX}install_refused"
# Events of adapter sources (spec 031, FR-069). The events of a build job and of the release of a
# token to it are removed with the build worker (T247).
ADAPTER_SOURCE_CREATED = f"{_ADAPTER_PREFIX}source_created"
ADAPTER_SOURCE_TOKEN_CHANGED = f"{_ADAPTER_PREFIX}source_token_changed"
ADAPTER_SOURCE_DELETED = f"{_ADAPTER_PREFIX}source_deleted"
ADAPTER_SOURCE_REFUSED = f"{_ADAPTER_PREFIX}source_refused"


def adapter_access_event(  # pylint: disable=too-many-arguments
    event_type: str,
    *,
    actor: str,
    operation: str,
    sources: Sequence[str] = (),
    outcome: str = "accepted",
    cause: str | None = None,
    run_id: str | None = None,
    created_at: datetime | None = None,
) -> AuditEvent:
    """Build an adapter-source action event without including the token."""
    related = [RelatedResource(kind="account", id=actor)]
    related.extend(RelatedResource(kind="adapter_source", id=name) for name in sorted(set(sources)))
    details = None if cause is None else EventDetails(cause=cause)
    return AuditEvent(
        event_id=f"a-{uuid4().hex}",
        run_id=run_id,
        actor=actor,
        operation=operation,
        reason=None,
        outcome=outcome,
        created_at=created_at or datetime.now(UTC),
        event_type=event_type,
        related=tuple(related),
        details=details,
    )


def adapter_event(  # pylint: disable=too-many-arguments
    event_type: str,
    *,
    actor: str,
    operation: str,
    name: str | None = None,
    version: str | None = None,
    sha256: str | None = None,
    from_version: str | None = None,
    config_id: str | None = None,
    reason: str | None = None,
    outcome: str = "accepted",
    cause: str | None = None,
    created_at: datetime | None = None,
    source_kind: AdapterSourceKind | None = None,
    git_commit: str | None = None,
    invalid_configurations: int | None = None,
) -> AuditEvent:
    """Build the event of one adapter action: an install, a removal or a refusal.

    ``actor`` is an account identifier, or the reserved actor of bootstrap. ``name`` and
    ``version`` are ``None`` for a refusal that came before the declaration of the file was
    read; the event names the adapter version only when it has both. ``reason`` is the text
    that the administrator gave for the action. ``cause`` is the code of a refusal.
    ``config_id`` relates the event to one configuration. For an install,
    ``from_version`` is the version that was active before, ``source_kind`` and ``git_commit`` say where
    the file came from, and ``invalid_configurations`` is the number of configurations of the
    warning (contracts/http-api.md, "Events").
    """
    related = [RelatedResource(kind="account", id=actor)]
    if config_id is not None:
        related.append(RelatedResource(kind="config", id=config_id))
    if name is not None and version is not None:
        related.append(RelatedResource(kind="adapter_version", id=f"{name}@{version}"))
    facts = (
        version,
        sha256,
        from_version,
        cause,
        source_kind,
        git_commit,
        invalid_configurations,
    )
    details = (
        None
        if all(fact is None for fact in facts)
        else EventDetails(
            adapter_version=version,
            sha256=sha256,
            from_adapter_version=from_version,
            cause=cause,
            source_kind=source_kind,
            git_commit=git_commit,
            invalid_configurations=invalid_configurations,
        )
    )
    return AuditEvent(
        event_id=f"a-{uuid4().hex}",
        run_id=None,
        actor=actor,
        operation=operation,
        reason=reason,
        outcome=outcome,
        created_at=created_at or datetime.now(UTC),
        event_type=event_type,
        config_id=config_id,
        related=tuple(related),
        details=details,
    )


def stage_result_type(stage: str, outcome: str) -> str:
    """Return the event type of a stage result: the stage's success type, else ``run.failed``."""
    if outcome == "succeeded":
        try:
            return _STAGE_SUCCESS_TYPES[stage]
        except KeyError:
            msg = f"no event type for the stage {stage!r}"
            raise ValueError(msg) from None
    return RUN_FAILED


def related_resources(
    actor: str,
    *,
    config_id: str | None = None,
    registry_version: int | None = None,
    branch: str | None = None,
    schedule_id: str | None = None,
) -> tuple[RelatedResource, ...]:
    """Return the account, configuration, version, schedule and branch an event names, where known."""
    related = [RelatedResource(kind="account", id=actor)]
    if config_id is not None:
        related.append(RelatedResource(kind="config", id=config_id))
        if registry_version is not None:
            related.append(RelatedResource(kind="config_version", id=f"{config_id}@{registry_version}"))
    if schedule_id is not None:
        related.append(RelatedResource(kind="schedule", id=schedule_id))
    if branch is not None:
        related.append(RelatedResource(kind="branch", id=branch))
    return tuple(related)


def run_event(  # pylint: disable=too-many-arguments
    run_id: str | None,
    run: ProductRun | None,
    *,
    event_type: str | None,
    actor: str,
    operation: str,
    reason: str | None,
    outcome: str,
    config_id: str | None = None,
    registry_version: int | None = None,
    branch: str | None = None,
    created_at: datetime | None = None,
    details: EventDetails | None = None,
) -> AuditEvent:
    """Build one run event; the configuration, version and branch come from ``run`` when it is given.

    An event of a run that a schedule started also names the schedule as a related resource, so
    the events of a schedule include the events of its runs (spec 021, research R9). ``details``
    holds the facts of the event, such as the left-out count of a scheduled run's result.
    ``created_at`` defaults to the current UTC time; a caller with an injected clock passes its value.
    """
    schedule_id = None
    if run is not None:
        config_id, registry_version, branch = run.config_id, run.registry_version, run.destination_branch
        schedule_id = run.schedule_id
    return AuditEvent(
        event_id=f"a-{uuid4().hex}",
        run_id=run_id,
        actor=actor,
        operation=operation,
        reason=reason,
        outcome=outcome,
        created_at=created_at or datetime.now(UTC),
        event_type=event_type,
        config_id=config_id,
        registry_version=registry_version,
        branch=branch,
        related=related_resources(
            actor, config_id=config_id, registry_version=registry_version, branch=branch, schedule_id=schedule_id
        ),
        details=details,
    )


def automatic_resume_event(
    row: AutomaticResume, run: ProductRun | None, *, actor: str, created_at: datetime
) -> AuditEvent:
    """Build the event of an automatic resume decision ``row``, once it started or ended without a resume.

    A row with the decision ``resume`` records ``automatic_resume_started`` with the cause, the
    marker the resume starts after, the operations the check left out and the resume's flow run.
    A row with the decision ``no-resume`` records ``automatic_resume_not_started`` with the cause,
    the reason code and its codes and counts (FR-017). ``actor`` is the reserved actor of the
    automatic resume, which the caller passes so that this module does not depend on the reconciler.

    Raises:
        ValueError: ``row`` holds no decision yet.
    """
    if row.decision == "resume":
        event_type = RUN_AUTOMATIC_RESUME_STARTED
        details = EventDetails(
            cause=row.cause,
            start_after=row.start_after,
            operations_not_checked=row.operations_not_checked,
            resume_flow_run_id=row.resume_flow_run_id,
        )
    elif row.decision == "no-resume":
        event_type = RUN_AUTOMATIC_RESUME_NOT_STARTED
        details = EventDetails(cause=row.cause, reason=row.reason, reason_detail=row.reason_detail)
    else:
        msg = "an automatic resume record without a decision has no event"
        raise ValueError(msg)
    return run_event(
        row.run_id,
        run,
        event_type=event_type,
        actor=actor,
        operation=AUTOMATIC_RESUME_OPERATION,
        reason=None,
        outcome=row.decision,
        created_at=created_at,
        details=details,
    )


def config_event(
    *,
    event_type: str | None,
    actor: str,
    operation: str,
    reason: str | None,
    outcome: str,
    config_id: str | None,
    registry_version: int | None = None,
    created_at: datetime | None = None,
) -> AuditEvent:
    """Build one configuration event, whose primary resource is the configuration when it is known.

    ``created_at`` defaults to the current UTC time; a caller with an injected clock passes its value.
    """
    return AuditEvent(
        event_id=f"a-{uuid4().hex}",
        run_id=None,
        actor=actor,
        operation=operation,
        reason=reason,
        outcome=outcome,
        created_at=created_at or datetime.now(UTC),
        event_type=event_type,
        config_id=config_id,
        registry_version=registry_version if config_id is not None else None,
        related=related_resources(actor, config_id=config_id, registry_version=registry_version),
    )


def schedule_event(  # pylint: disable=too-many-arguments
    *,
    event_type: str | None,
    actor: str,
    operation: str,
    reason: str | None,
    outcome: str,
    schedule_id: str | None,
    config_id: str | None = None,
    registry_version: int | None = None,
    run_id: str | None = None,
    details: EventDetails | None = None,
    created_at: datetime | None = None,
) -> AuditEvent:
    """Build one schedule event, which names the schedule, its configuration and the version.

    ``schedule_id`` is ``None`` only for a request that is refused before a schedule exists.
    ``run_id`` is the run that the event concerns: the run that a start created, or the run in
    progress that caused a skipped start. ``reason`` holds only the text that a person gave
    with a request; the facts of the event, such as the start time, go in ``details``.
    ``created_at`` defaults to the current UTC time; a caller with an injected clock passes its value.
    """
    return AuditEvent(
        event_id=f"a-{uuid4().hex}",
        run_id=run_id,
        actor=actor,
        operation=operation,
        reason=reason,
        outcome=outcome,
        created_at=created_at or datetime.now(UTC),
        event_type=event_type,
        config_id=config_id,
        registry_version=registry_version if config_id is not None else None,
        related=related_resources(
            actor, config_id=config_id, registry_version=registry_version, schedule_id=schedule_id
        ),
        details=details,
    )


def account_event(
    event_type: str,
    *,
    actor: str,
    account_id: str,
    operation: str,
    reason: str | None = None,
    outcome: str = "accepted",
    created_at: datetime | None = None,
) -> AuditEvent:
    """Build the event of one account action, which names the account acted on.

    ``actor`` and ``account_id`` are account identifiers, never names: ``actor`` made the request
    and ``account_id`` is the account that the action changed. They are the same for an action
    of a person on their own account. The event has no primary resource.

    ``created_at`` defaults to the current UTC time; a caller with an injected clock passes its value.
    """
    related = {RelatedResource(kind="account", id=identifier) for identifier in (actor, account_id)}
    return AuditEvent(
        event_id=f"a-{uuid4().hex}",
        run_id=None,
        actor=actor,
        operation=operation,
        reason=reason,
        outcome=outcome,
        created_at=created_at or datetime.now(UTC),
        event_type=event_type,
        related=tuple(related),
    )
