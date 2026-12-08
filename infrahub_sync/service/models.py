"""Server projections into the neutral Sync HTTP contract.

The client's resource models tolerate fields they do not declare, so a client stays
readable against a newer server. The server may not: what it emits is an operator-facing
surface, and it has to own everything that can appear in there. So every resource the
server *builds* from data it did not write literally — a store record's fields, a retained
artifact's bytes — is validated through a strict variant of the same model. Adding an
internal field to a durable record therefore forces an explicit decision about publishing
it, instead of publishing it silently.
"""

from __future__ import annotations

from types import UnionType
from typing import TYPE_CHECKING, Any, Union, cast, get_args, get_origin

from pydantic import BaseModel, ConfigDict

from infrahub_sync.client.models import (
    ApplyRunRequest,
    ApprovedPlanSummaryResource,
    ApprovedRunResource,
    ApproveRunRequest,
    ArtifactListResource,
    AutomaticResumeResource,
    CancelRunRequest,
    ChangeScheduleRequest,
    ConfigErrorDetail,
    ConfigErrorEnvelope,
    ConfigMutationRequest,
    CreateRunRequest,
    CreateScheduleRequest,
    CredentialUsedResource,
    DependencyHealthResource,
    ErrorDetail,
    ErrorEnvelope,
    EventDetailsResource,
    EventPage,
    EventPrimaryResource,
    EventRelatedResource,
    EventResource,
    HealthResource,
    OrchestrationSummary,
    PlanOperationResource,
    PlanResource,
    PlanSummaryResource,
    PrincipalResource,
    PublicExecutionLink,
    PublicRunResource,
    ResultsResource,
    ResumeRunRequest,
    RunAdapterResource,
    RunApprovalResource,
    RunLogLine,
    RunLogPage,
    RunPage,
    RunResource,
    ScheduleActionRequest,
    ScheduleAdapterRefusalResource,
    ScheduleNextStarts,
    ScheduleNextStartsRequest,
    ScheduleOpenBranchResource,
    SchedulePage,
    ScheduleResource,
    VerifyRunRequest,
    VersionResource,
    WorkerHealthResource,
    WorkersHealthResource,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from infrahub_sync.product_store import AuditEvent, PrefectExecutionLink, ProductRun, RunAdapterUse

__all__ = [
    "ApplyRunRequest",
    "ApproveRunRequest",
    "ApprovedPlanSummaryResource",
    "ApprovedRunResource",
    "ArtifactListResource",
    "AutomaticResumeResource",
    "CancelRunRequest",
    "ChangeScheduleRequest",
    "ConfigErrorDetail",
    "ConfigErrorEnvelope",
    "ConfigMutationRequest",
    "CreateRunRequest",
    "CreateScheduleRequest",
    "CredentialUsedResource",
    "DependencyHealthResource",
    "ErrorDetail",
    "ErrorEnvelope",
    "EventDetailsResource",
    "EventPage",
    "EventPrimaryResource",
    "EventRelatedResource",
    "EventResource",
    "HealthResource",
    "OrchestrationSummary",
    "PlanOperationResource",
    "PlanResource",
    "PlanSummaryResource",
    "PrincipalResource",
    "PublicExecutionLink",
    "PublicRunResource",
    "ResultsResource",
    "ResumeRunRequest",
    "RunApprovalResource",
    "RunLogLine",
    "RunLogPage",
    "RunPage",
    "RunResource",
    "ScheduleActionRequest",
    "ScheduleAdapterRefusalResource",
    "ScheduleNextStarts",
    "ScheduleNextStartsRequest",
    "ScheduleOpenBranchResource",
    "SchedulePage",
    "ScheduleResource",
    "VerifyRunRequest",
    "VersionResource",
    "WorkerHealthResource",
    "WorkersHealthResource",
    "bounded_emitted_model",
    "public_event_page",
    "public_execution_link",
    "public_run_log_page",
    "public_run_page",
    "public_run_resource",
]


_EMITTED_CONFIG = ConfigDict(extra="ignore", frozen=True, str_strip_whitespace=True)


def _bounded_annotation(annotation: Any, bounded: dict[type[BaseModel], type[BaseModel]]) -> Any:
    """Rewrite one field annotation so every model inside it is bounded too.

    Bounding a resource one level deep is not bounding it: the leak simply moves into the
    first nested model that still accepts what it was not declared. So the rewrite walks
    the annotation — through unions, tuples, and anything else generic — and swaps each
    model it finds for that model's bounded twin.
    """
    origin = get_origin(annotation)
    if origin is None:
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            return _bounded_model(annotation, bounded)
        return annotation
    arguments = tuple(_bounded_annotation(argument, bounded) for argument in get_args(annotation))
    if origin in (Union, UnionType):
        return Union[arguments]
    return origin[arguments]


def _bounded_model(model: type[BaseModel], bounded: dict[type[BaseModel], type[BaseModel]]) -> type[BaseModel]:
    """Return the variant of `model` the server emits, bounded all the way down.

    The twin subclasses the original, so it stays assignable wherever the declared type is
    used and its fields cannot drift from the contract. Only the model-typed fields are
    redeclared, carrying their own `FieldInfo` so defaults and constraints come with them.
    """
    existing = bounded.get(model)
    if existing is not None:
        return existing
    annotations: dict[str, Any] = {}
    namespace: dict[str, Any] = {
        "model_config": _EMITTED_CONFIG,
        "__doc__": f"The bounded variant of `{model.__name__}` the server emits.",
    }
    bounded[model] = model  # guards a self-referential field while this twin is being built
    for name, field in model.model_fields.items():
        rewritten = _bounded_annotation(field.annotation, bounded)
        if rewritten is not field.annotation:
            annotations[name] = rewritten
            namespace[name] = field
    namespace["__annotations__"] = annotations
    twin = type(f"Emitted{model.__name__}", (model,), namespace)
    bounded[model] = twin
    return twin


def bounded_emitted_model(model: type[BaseModel]) -> type[BaseModel]:
    """Return the bounded variant of one resource the server emits."""
    return _bounded_model(model, {})


EmittedRunResource = cast("type[PublicRunResource]", bounded_emitted_model(PublicRunResource))
EmittedPlanResource = cast("type[PlanResource]", bounded_emitted_model(PlanResource))
EmittedArtifactListResource = cast("type[ArtifactListResource]", bounded_emitted_model(ArtifactListResource))
EmittedRunPage = cast("type[RunPage]", bounded_emitted_model(RunPage))
EmittedEventPage = cast("type[EventPage]", bounded_emitted_model(EventPage))
EmittedRunLogPage = cast("type[RunLogPage]", bounded_emitted_model(RunLogPage))
EmittedScheduleResource = cast("type[ScheduleResource]", bounded_emitted_model(ScheduleResource))
EmittedSchedulePage = cast("type[SchedulePage]", bounded_emitted_model(SchedulePage))

# What the server builds out of data it did not write literally, and therefore what the
# boundedness check in the test suite walks.
EMITTED_RESOURCES: tuple[type[BaseModel], ...] = (
    EmittedRunResource,
    EmittedPlanResource,
    EmittedArtifactListResource,
    EmittedRunPage,
    EmittedEventPage,
    EmittedRunLogPage,
    EmittedScheduleResource,
    EmittedSchedulePage,
)
# The run resource declares its executions as bounded, so the projection has to build them
# that way; a parent-class instance is not one of these.
_EmittedExecutionLink = cast(
    "type[PublicExecutionLink]", EmittedRunResource.model_fields["prefect_executions"].annotation.__args__[0]
)
# The run list's own bounded item class. Building each item as this class lets the page take
# the items without validating them again: Pydantic does not revalidate an instance of a
# field's own model class.
_EmittedRunPageItem = cast("type[PublicRunResource]", EmittedRunPage.model_fields["items"].annotation.__args__[0])


def _execution_link_class(resource: type[PublicRunResource]) -> type[PublicExecutionLink]:
    return cast("type[PublicExecutionLink]", resource.model_fields["prefect_executions"].annotation.__args__[0])


def public_execution_link(
    link: PrefectExecutionLink, model: type[PublicExecutionLink] = _EmittedExecutionLink
) -> PublicExecutionLink:
    """Project one persistence record without internal worker identities."""
    return model.model_validate(
        link.model_dump(
            include={
                "flow_run_id",
                "deployment_id",
                "purpose",
                "attempt",
                "last_observed_state",
                "last_observed_at",
            }
        )
    )


def run_adapter_resource(used: RunAdapterUse) -> RunAdapterResource:
    """Project what a run loaded into the adapter of the run resource."""
    return RunAdapterResource(
        name=used.adapter_name,
        version=used.adapter_version,
        sha256=used.sha256,
        commit=used.git_commit,
        lock_sha256=used.lock_sha256,
    )


def public_run_resource(
    run: ProductRun,
    model: type[PublicRunResource] = EmittedRunResource,
    *,
    automatic_resume_count: int = 0,
    adapter: RunAdapterUse | None = None,
) -> PublicRunResource:
    """Project a store run into the self-contained public wire resource.

    The projection copies the record's fields wholesale, so the strict variant is what
    keeps a future internal field from reaching an operator without anyone choosing to
    publish it. ``automatic_resume_count`` is read from the run's automatic resume records,
    which the run record does not hold (spec 030). ``adapter`` is what the run recorded when it
    loaded the adapter of its source (spec 031), which the run record does not hold either.
    """
    link_model = _execution_link_class(model)
    return model.model_validate(
        {
            **run.model_dump(exclude={"prefect_executions"}),
            "prefect_executions": tuple(public_execution_link(link, link_model) for link in run.prefect_executions),
            "automatic_resume_count": automatic_resume_count,
            # As plain values: the bounded variant of the model builds its own nested class.
            "adapter": None if adapter is None else run_adapter_resource(adapter).model_dump(),
        }
    )


def public_run_page(
    runs: Iterable[ProductRun],
    next_cursor: str | None,
    automatic_resume_counts: Mapping[str, int] | None = None,
    adapters: Mapping[str, RunAdapterUse] | None = None,
) -> RunPage:
    """Project one page of store runs into the bounded public run list.

    Each run goes through `public_run_resource` first, so a list item has the same fields as
    the resource `GET /runs/{run_id}` builds from the same record, with `artifact_refs` and
    `prefect_executions` empty. Each item is validated once, as the page's own bounded item
    class, and the page then checks only its own fields. ``automatic_resume_counts`` holds the
    count of each run that received an automatic resume; a run it does not name received none.
    ``adapters`` holds what each run loaded for its source; a run it does not name loaded none.
    """
    counts = automatic_resume_counts or {}
    loaded = adapters or {}
    return EmittedRunPage.model_validate(
        {
            "items": tuple(
                public_run_resource(
                    run,
                    _EmittedRunPageItem,
                    automatic_resume_count=counts.get(run.run_id, 0),
                    adapter=loaded.get(run.run_id),
                )
                for run in runs
            ),
            "next_cursor": next_cursor,
        }
    )


def public_event_page(events: Iterable[AuditEvent], *, limit: int, offset: int, has_more: bool) -> EventPage:
    """Project one page of stored typed events into the bounded public event list.

    Only the fields the event contract declares are copied: ``run_id``, ``config_id``,
    ``registry_version`` and ``branch`` reach the reader as the primary and related
    resources, not as fields of their own. ``details`` holds the facts of an event of a
    schedule, such as the start time (spec 021), and is ``None`` for an event that records none.
    """
    items = []
    for event in events:
        primary = event.primary_resource
        items.append(
            {
                "event_id": event.event_id,
                "event_type": event.event_type,
                "occurred_at": event.created_at,
                "actor": event.actor,
                "operation": event.operation,
                "outcome": event.outcome,
                "reason": event.reason,
                "primary_resource": None if primary is None else primary.model_dump(),
                "related": tuple(resource.model_dump() for resource in event.related),
                "details": None if event.details is None else event.details.model_dump(),
            }
        )
    return EmittedEventPage.model_validate({"items": items, "limit": limit, "offset": offset, "has_more": has_more})


def public_run_log_page(
    run_id: str, lines: Iterable[RunLogLine], *, limit: int, offset: int, has_more: bool, run_phase: str
) -> RunLogPage:
    """Project one page of a run's Sync log lines into the bounded public log page."""
    return EmittedRunLogPage.model_validate(
        {
            "run_id": run_id,
            "items": tuple(line.model_dump() for line in lines),
            "limit": limit,
            "offset": offset,
            "has_more": has_more,
            "run_phase": run_phase,
        }
    )
