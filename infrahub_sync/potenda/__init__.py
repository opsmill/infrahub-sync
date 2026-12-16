# pylint: disable=too-many-lines  # the engine owns load, compare, plan writing and apply
from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC
from operator import methodcaller
from typing import TYPE_CHECKING, Any, cast

import httpx
import pydantic
import requests
import structlog

# The costly module-level imports: apply's exception boundary must name the SDK's errors, and the
# errors of `requests` and `httpx` above (`EXTERNAL_DESTINATION_HTTP_FAILURES`).
from infrahub_sdk.exceptions import Error as InfrahubSDKError
from infrahub_sdk.exceptions import GraphQLError, ServerNotResponsiveError

from infrahub_sync import DiffSyncMixin, IncrementalConfig, resolve_effective_diffsync_flags
from infrahub_sync.infrahub_errors import cause_chain, classify_infrahub_error, quotable_text
from infrahub_sync.load_report import source_record_id

# These plan imports are cheap; imports that reach pyarrow stay deferred below.
from infrahub_sync.plan.config_version import resolve_config_version, validate_config_version
from infrahub_sync.plan.errors import (
    ApplyRecordInvariantError,
    CreateKeyAmbiguousError,
    CreateKeyUnfilterableError,
    CreateNodeExistsError,
    LeftOutConfirmationRequiredError,
    OperationApplyFailedError,
    PlanArtifactError,
    PlanFormatApplyUnsupportedError,
    PlanVerificationError,
    SkippedDeleteOperation,
    StaleDestinationIdError,
    WriteRequestShedError,
)
from infrahub_sync.plan.models import (
    ACTIONS,
    DESTINATION_ID_FORMAT_VERSION,
    REPORT_FORMAT_VERSION,
    ApplyRecord,
    ordered_checks,
)
from infrahub_sync.plan.write_surface import (
    GroupedWriteDestination,
    LineageResolvingDestination,
    PlannedWriteDestination,
    destination_builtin_node_ids,
    destination_last_changes,
    destination_lineage_record,
    read_destination_last_changes,
    resolve_destination_lineage,
    resolve_destination_metadata_read,
)
from infrahub_sync.potenda.apply_progress import ApplyProgressLostError
from infrahub_sync.potenda.read_progress import SideReadReport

# Justified once here rather than per site. Nearly every `infrahub_sync`
# import in this module is deliberately deferred into the function that needs it: the cache
# layer and the plan reader, verifier and writer all reach `pyarrow`, which costs hundreds of
# milliseconds to import and is not needed to construct an engine, list runs, or fail on a
# configuration error. Hoisting them would trade that for tidiness in a module whose import
# cost every CLI invocation pays. The four cheap plan imports that *are* at module level say
# so where they sit; anything reaching pyarrow stays local to its caller.
# pylint: disable=import-outside-toplevel

logger = structlog.get_logger(__name__)


# The apply path's **operational** exception boundary. An exception from
# the write surface is reported as `OperationApplyFailedError` — a designed destination refusal,
# whose remedy is to repair the destination and re-plan — only if it is one of these:
#
#   * `PlanArtifactError` — the plan taxonomy the write surface raises deliberately: a peer that
#     matches nothing or matches many, an unaccounted identity component, a create that cannot
#     be proven keyed, a stale recorded id.
#   * `SkippedDeleteOperation` — the surface's defensive delete refusal. Unreachable on this
#     loop's own path, which filters deletes before dispatch, and a designed limitation rather
#     than a defect when some other caller provokes it.
#   * `InfrahubSDKError` — the destination library's own base, and therefore its transport,
#     authentication, GraphQL and object-validation rejections.
#
# Everything else — `TypeError`, `AttributeError`, `KeyError` after an SDK shape change, a bare
# `AssertionError` — is a **defect**, and a defect wrapped in this taxonomy advises an operator
# to repair a destination that is working while hiding the traceback that would diagnose it. So
# it escapes unchanged, carrying the partial record. Deliberately narrow: an `httpx` error the
# SDK failed to translate escapes as a defect rather than being wrapped on suspicion — the run
# still records what was written, and mislabelling a defect as a refusal is the worse failure.
OPERATIONAL_APPLY_FAILURES: tuple[type[Exception], ...] = (
    PlanArtifactError,
    SkippedDeleteOperation,
    InfrahubSDKError,
)

# The HTTP client errors that a destination outside Sync raises for a failed write (spec 036,
# FR-018a): the destination refused the write (`requests.HTTPError`, `httpx.HTTPStatusError`), the
# connection failed (`requests.ConnectionError`, `httpx.NetworkError`), or the destination did not
# answer in time (`requests.Timeout`, `httpx.TimeoutException`). They are operational for such a
# destination only, added to `OPERATIONAL_APPLY_FAILURES` by `_operational_apply_failures`; for the
# Infrahub destination they stay defects, as above. An error of a request that Sync could not send
# (an invalid address, a missing scheme, an invalid header, a body that is not JSON) is a defect of
# the adapter or of the configuration, and escapes for every destination. The text of an HTTP client
# error can hold the address, the request or the response body, so `_operational_failure_summary`
# renders only its type name and status code.
EXTERNAL_DESTINATION_HTTP_FAILURES: tuple[type[Exception], ...] = (
    requests.HTTPError,
    requests.ConnectionError,
    requests.Timeout,
    httpx.HTTPStatusError,
    httpx.NetworkError,
    httpx.TimeoutException,
)

# The destination adapter name of Infrahub, whose refusals `classify_infrahub_error` describes.
_INFRAHUB_DESTINATION = "infrahub"


def _writes_to_infrahub(destination: str | None) -> bool:
    """Whether the configured destination adapter is Infrahub; no configured name counts as Infrahub."""
    return destination is None or destination == _INFRAHUB_DESTINATION


def _operational_apply_failures(destination: str | None) -> tuple[type[Exception], ...]:
    """The exceptions of a write that the apply loop records as a failed operation for `destination`."""
    if _writes_to_infrahub(destination):
        return OPERATIONAL_APPLY_FAILURES
    return (*OPERATIONAL_APPLY_FAILURES, *EXTERNAL_DESTINATION_HTTP_FAILURES)


def _configured_destination(config: SyncInstance | None) -> str | None:
    """The destination adapter name that the sync configuration declares, else `None`."""
    name = getattr(getattr(config, "destination", None), "name", None)
    return name if isinstance(name, str) and name else None


@dataclass(frozen=True, slots=True)
class InvalidRecord:
    """The first error of a read whose record failed the validation of an adapter's model (spec 036, T031).

    - `kind`: the title of the model, the kind of the record for an adapter's node model.
    - `field`: the location of the first error, its parts joined with dots.
    - `error_type`: Pydantic's code of the first error, such as `string_type`.
    - `message`: Pydantic's message of the first error, kept only when its type is one of
      `QUOTABLE_VALIDATION_TYPES`, whose messages Pydantic writes from the model and never from
      the input value. `None` for any other type, such as `value_error` or `assertion_error`,
      whose message a validator can write from the value (product owner, 2026-12-09).
    - `count`: the number of errors of the validation.

    No field holds the input value: the summary is read with `include_input=False`.
    """

    kind: str | None
    field: str | None
    error_type: str | None
    message: str | None
    count: int


# The Pydantic built-in error types whose message holds no input value: the failure record may quote
# their message (product owner decision of 2026-12-09, ADR 0021 amendment). The message of every
# other type, such as `value_error`, `assertion_error` or a custom type, is never kept.
QUOTABLE_VALIDATION_TYPES: frozenset[str] = frozenset(
    {
        "missing",
        "extra_forbidden",
        "string_type",
        "int_type",
        "int_parsing",
        "float_type",
        "float_parsing",
        "bool_type",
        "bool_parsing",
        "list_type",
        "dict_type",
        "literal_error",
        "enum",
    }
)


def validation_summary(exc: BaseException) -> InvalidRecord | None:
    """The summary of the first Pydantic validation error in the cause chain of `exc`, else `None`.

    Reads the typed attributes of the error only (`title`, `error_count()`, `errors()` without the
    input, the context or the address of its documentation), never its text, which holds the input
    value. Any value of an unexpected shape gives `None`.
    """
    error = next((link for link in cause_chain(exc) if isinstance(link, pydantic.ValidationError)), None)
    if error is None:
        return None
    try:
        details = error.errors(include_url=False, include_context=False, include_input=False)
        count = error.error_count()
        title = error.title
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # A summary must not fail the read's error.
        return None
    first = details[0] if details else {}
    location = first.get("loc")
    field = ".".join(str(part) for part in location) if isinstance(location, tuple) and location else None
    message, error_type = first.get("msg"), first.get("type")
    if error_type not in QUOTABLE_VALIDATION_TYPES:
        message = None
    return InvalidRecord(
        kind=title if isinstance(title, str) and title else None,
        field=field,
        error_type=error_type if isinstance(error_type, str) and error_type else None,
        message=message if isinstance(message, str) and message else None,
        count=count if isinstance(count, int) else len(details),
    )


class SideLoadError(ValueError):
    """Reading one side of the sync failed (spec 007 research R12).

    `role` is `source` or `destination`, and `adapter` the adapter name the sync configuration
    declares, else the adapter's type. The error that stopped the read is kept as `__cause__`.
    `invalid_record` is the summary of a Pydantic validation error in that cause chain, when the
    read failed because a record did not match an adapter's model (spec 036, T031), else `None`.
    A subclass of `ValueError`, so every handler that matches `ValueError` still matches it.
    """

    def __init__(self, message: str, *, role: Side, adapter: str, invalid_record: InvalidRecord | None = None) -> None:
        super().__init__(message)
        self.role: Side = role
        self.adapter = adapter
        self.invalid_record = invalid_record

    def __reduce__(self) -> tuple[Any, ...]:
        # Keep the named attributes when the error is pickled, as it is across a process boundary.
        return (_rebuild_side_load_error, (str(self), self.role, self.adapter, self.invalid_record))


def _rebuild_side_load_error(
    message: str, role: Side, adapter: str, invalid: InvalidRecord | None = None
) -> SideLoadError:
    return SideLoadError(message, role=role, adapter=adapter, invalid_record=invalid)


def _admits_records(adapter: Adapter) -> bool:
    """Tell whether an adapter reads through the read loop of `DiffSyncMixin` (`load_record`)."""
    return isinstance(adapter, DiffSyncMixin)


# The reasons of the `Kind read` log line: why a kind of one side read in full, or that it read
# warm (spec 038, data-model.md "Decision per kind and side"). These are the only reasons.
_REASON_FORCED_FULL_READ = "forced full read"
_REASON_NO_PREVIOUS_RUN = "no previous run"
_REASON_SCHEMA_CHANGED = "schema changed"
_REASON_NO_SNAPSHOT = "no snapshot"
_REASON_NO_SAFE_CURSOR = "no safe cursor"
_REASON_BUILTIN_KIND = "built-in kind"
_REASON_NO_LOCAL_ID = "no local_id"
_REASON_IDENTITY_AMBIGUITY = "identity ambiguity"
_REASON_NO_ID_ONLY_READ = "no id-only read"
_REASON_IDENTITY_COLLISION = "identity collision"
_REASON_ID_ONLY_READ_FAILED = "id-only read failed"
_REASON_ID_ONLY_READ_UNKNOWN_IDS = "id-only read found unknown ids"
_REASON_PEER_CHANGED_IDENTITY = "peer changed identity"
_REASON_CHANGED_NODES_ONLY = "changed nodes only"
# Both sides: `incremental.full_resync_every` plans were reached since the last full plan, or
# the previous runs do not record how they read.
_REASON_FULL_READ_CADENCE = "full plan due"
# Source side only: the source adapter has no changed-record read, or the warm read of a kind
# recorded a problem (a load report entry or a filtered record).
_REASON_NO_CHANGED_RECORD_READ = "no changed-record read"
_REASON_PROBLEMS_IN_CHANGED_RECORDS = "problems in changed records"


def _log_kind_read(side: str, kind: str, *, warm: bool, reason: str) -> None:
    """Log how one kind of one side was read, and why (research R7)."""
    logger.info("Kind read", side=side, kind=kind, mode="warm" if warm else "full", reason=reason)


def _side_full_read_reason(*, force_full: bool, prev_run: Path | None, full_plan_due: bool = False) -> str:
    """The reason a whole side reads in full, in the order `should_use_incremental` checks."""
    if force_full:
        return _REASON_FORCED_FULL_READ
    if prev_run is None:
        return _REASON_NO_PREVIOUS_RUN
    if full_plan_due:
        return _REASON_FULL_READ_CADENCE
    # A previous run without a schema sub-hash counts as a changed schema, as the gate treats it.
    return _REASON_SCHEMA_CHANGED


def _reads_metadata(adapter: Adapter, resource: str) -> bool:
    """Whether the adapter's full read of `resource` asks for metadata (a built-in Infrahub kind)."""
    reads_metadata = getattr(adapter, "_reads_metadata", None)
    return callable(reads_metadata) and bool(reads_metadata(resource))


def _cursor_full_read_reason(  # pylint: disable=too-many-arguments  # one keyword per input of the decision
    adapter: Adapter,
    *,
    prev_run: Path,
    side: str,
    resource: str,
    cursor: CursorState | None,
    next_cursors: Mapping[str, CursorState],
) -> str | None:
    """The reason a kind reads in full for want of a snapshot or a safe cursor, or None.

    A kind whose tier is `NONE` because its full read asks for metadata is a built-in kind.
    """
    from infrahub_sync.cache.cursors import CursorTier

    if not (prev_run / side / f"{resource}.parquet").is_file():
        return _REASON_NO_SNAPSHOT
    tier_supported = adapter.cursor_tier_for(resource)  # ty: ignore[unresolved-attribute]
    if cursor is None or not cursor.safe or cursor.tier is not tier_supported or resource not in next_cursors:
        if tier_supported is CursorTier.NONE and _reads_metadata(adapter, resource):
            return _REASON_BUILTIN_KIND
        return _REASON_NO_SAFE_CURSOR
    return None


def _destination_full_read_reason(adapter: Adapter, prev_run: Path, resource: str) -> str | None:
    """Side B: the reason a kind with a safe cursor and a snapshot must still be read in full, or None.

    Checked before the snapshot is hydrated; the reason is logged here.
    """
    from infrahub_sync.cache.incremental import destination_snapshot_is_unique, snapshot_carries_local_id

    # Pre-format-3 destination snapshots lack the local_id required to key updates.
    if not snapshot_carries_local_id(run_dir=prev_run, side="B", resource=resource):
        logger.info(
            "Incremental: the previous run's destination snapshot for %s carries no local_id column, "
            "so it cannot key updates; extracting this resource in full instead",
            resource,
        )
        return _REASON_NO_LOCAL_ID
    # A snapshot of an ambiguous kind holds one record for two nodes; one written before the
    # mark existed may too (research R6).
    if not destination_snapshot_is_unique(run_dir=prev_run, side="B", resource=resource):
        logger.info("Incremental: the destination snapshot of %s is not marked unique; loading in full", resource)
        return _REASON_IDENTITY_AMBIGUITY
    # The id-only read finds the deleted nodes; without it, a warm kind would keep them.
    if not _reads_existing_local_ids(adapter):
        logger.info("Incremental: %s has no id-only read of %s; loading in full", adapter, resource)
        return _REASON_NO_ID_ONLY_READ
    return None


def _identity_holds_relationship(config: SyncConfig | None, adapter: Adapter, kind: str) -> bool:
    """Whether an identifier of `kind` is a relationship (spec 038, FR-017).

    An identifier counts as a relationship when its mapping field sets `reference`, or when the
    adapter's schema of the kind lists a relationship of that name. An identifier such as
    `device__name` is checked by its first part.
    """
    element = next((el for el in getattr(config, "schema_mapping", None) or () if el.name == kind), None)
    if element is None:
        return False
    referenced = {field.name for field in element.fields if field.reference}
    schema = getattr(adapter, "schema", None)
    kind_schema = schema.get(kind) if isinstance(schema, Mapping) else None
    relationships = {rel.name for rel in getattr(kind_schema, "relationships", None) or ()}
    return any(identifier.split("__", 1)[0] in referenced | relationships for identifier in element.identifiers or ())


def _reads_existing_local_ids(adapter: Adapter) -> bool:
    """Tell whether a destination adapter reads the node ids of a kind (`list_existing_local_ids`).

    A `DiffSyncMixin` adapter answers through `implements_list_existing_local_ids`; any other
    adapter does when it defines the method.
    """
    if isinstance(adapter, DiffSyncMixin):
        return adapter.implements_list_existing_local_ids()
    return callable(getattr(adapter, "list_existing_local_ids", None))


@dataclass(frozen=True)
class _DestinationKindRead:
    """The outcome of the warm read of one destination kind.

    `full_read_reason` is set when the kind was read in full instead; `identity_changed` is
    true when the warm read renamed or dropped a record.
    """

    full_read_reason: str | None = None
    identity_changed: bool = False


def _discard_destination_kind(adapter: Adapter, resource: str) -> None:
    """Remove the stored records of a destination kind and their peer index, before a full read.

    Modelled on `discard_kind` of the read loop, for an adapter of any class. The adapter's own
    caches (the Infrahub SDK store) are kept: the full read stores its nodes again.
    """
    for item in list(adapter.get_all(resource)):
        adapter.remove(item)
    if isinstance(adapter, DiffSyncMixin):
        peer_index = adapter._read_state.peer_index  # pylint: disable=protected-access
        for key in [key for key in peer_index if key[0] == resource]:
            del peer_index[key]


def _read_destination_kind_in_full(
    adapter: Adapter, resource: str, model_cls: type[DiffSyncModel], reason: str
) -> _DestinationKindRead:
    """Discard what the warm read stored for a destination kind and read the kind in full."""
    logger.info("Incremental: reading destination kind %s in full (%s)", resource, reason)
    _discard_destination_kind(adapter, resource)
    adapter.model_loader(model_name=resource, model=model_cls)  # ty: ignore[unresolved-attribute]
    return _DestinationKindRead(full_read_reason=reason)


def _existing_local_ids(
    adapter: Adapter, resource: str, model_cls: type[DiffSyncModel], snapshot_rows: int
) -> tuple[set[str], str | None]:
    """Read the node ids of a merged destination kind, as text, or the reason to read it in full.

    The reason is set when a stored record carries no `local_id`, when the id-only read fails
    or returns no id while the snapshot held records, and when it returns an id that no record
    carries (research R5).
    """
    from infrahub_sync.cache.incremental import has_record_without_local_id, unknown_local_ids

    # The id-only read cannot match a record without a node id: it could neither keep nor drop it.
    if has_record_without_local_id(adapter, model_cls):
        return set(), _REASON_NO_LOCAL_ID
    try:
        # The ids are consumed here: a paged read fails while it is iterated, not when it is called.
        existing = {str(local_id) for local_id in adapter.list_existing_local_ids(resource)}  # ty: ignore[unresolved-attribute]
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # each adapter raises its own errors; the full read reports a real outage
        return set(), _REASON_ID_ONLY_READ_FAILED
    if not existing and snapshot_rows:
        return set(), _REASON_ID_ONLY_READ_FAILED
    # A node the stored records miss would otherwise stay missing on every later warm plan.
    if unknown_local_ids(adapter, model_cls, existing):
        return existing, _REASON_ID_ONLY_READ_UNKNOWN_IDS
    return existing, None


def _read_destination_kind_warm(
    *,
    adapter: Adapter,
    resource: str,
    model_cls: type[DiffSyncModel],
    cursor: CursorState,
    snapshot_rows: int,
) -> _DestinationKindRead:
    """Merge the changed nodes of a hydrated destination kind, then drop its deleted nodes.

    A stored record whose node id the id-only read did not return is dropped only when the
    adapter's `confirm_missing_local_ids` confirms that its node does not exist now. Falls back
    to a full read of the kind on an identity collision; when a changed node or a stored record
    carries no `local_id`; when the id-only read or the confirmation read fails, or the id-only
    read returns no id while the snapshot held records; and when it returns an id that no
    record carries after the merge (research R4, R5). Node ids are compared as text.
    """
    from infrahub_sync.cache.incremental import (
        WarmReadCollision,
        WarmReadNoLocalId,
        apply_changed_rows,
        drop_missing_local_ids,
    )

    try:
        renamed = apply_changed_rows(adapter, resource, model_cls, cursor, destination=True)
    except WarmReadCollision:
        return _read_destination_kind_in_full(adapter, resource, model_cls, _REASON_IDENTITY_COLLISION)
    except WarmReadNoLocalId:
        return _read_destination_kind_in_full(adapter, resource, model_cls, _REASON_NO_LOCAL_ID)
    existing, reason = _existing_local_ids(adapter, resource, model_cls, snapshot_rows)
    if reason is not None:
        return _read_destination_kind_in_full(adapter, resource, model_cls, reason)
    try:
        kept = _missing_local_ids_not_confirmed(adapter, resource, model_cls, existing)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # each adapter raises its own errors; the full read reports a real outage
        return _read_destination_kind_in_full(adapter, resource, model_cls, _REASON_ID_ONLY_READ_FAILED)
    dropped = drop_missing_local_ids(adapter, resource, model_cls, existing | kept)
    return _DestinationKindRead(identity_changed=renamed or dropped > 0)


def _missing_local_ids_not_confirmed(
    adapter: Adapter, resource: str, model_cls: type[DiffSyncModel], existing: set[str]
) -> set[str]:
    """The node ids of stored records missing from the id-only read whose node the adapter still finds.

    The ids of the stored records that `existing` does not hold go to the adapter's
    `confirm_missing_local_ids`, which returns those whose node does not exist now. An adapter
    without the hook is not asked: every missing id counts as confirmed. Ids are compared as
    text. No call is made when no id is missing. Raises what the hook raises.
    """
    from infrahub_sync.cache.incremental import stored_local_ids

    missing = stored_local_ids(adapter, model_cls) - existing
    hook = getattr(adapter, "confirm_missing_local_ids", None)
    if not missing or not callable(hook):
        return set()
    confirmed = {str(local_id) for local_id in hook(resource, missing)}
    return missing - confirmed


def _identities_moved(adapter: Adapter, prev_run: Path, resource: str) -> bool:
    """Whether a destination kind read in full holds a node of its snapshot under another identity.

    Compares the snapshot's unique id of each `local_id` with the stored record of that
    `local_id` after the full read: a node gone, or held under another unique id, moved. A kind
    whose snapshot is missing or holds no `local_id` is not compared (research R12). A snapshot
    that is not marked `unique` holds one record for two nodes, so a rename of the hidden node
    does not show: such a kind counts as moved.
    """
    from infrahub_sync.cache.incremental import destination_snapshot_is_unique, snapshot_unique_ids_by_local_id

    if (prev_run / "B" / f"{resource}.parquet").is_file() and not destination_snapshot_is_unique(
        run_dir=prev_run, side="B", resource=resource
    ):
        return True
    before = snapshot_unique_ids_by_local_id(run_dir=prev_run, side="B", resource=resource)
    if not before:
        return False
    after = {
        str(local_id): item.get_unique_id()
        for item in adapter.get_all(resource)
        if (local_id := getattr(item, "local_id", None)) is not None
    }
    return any(after.get(local_id) != unique_id for local_id, unique_id in before.items())


def _peer_kinds_of(adapter: Adapter, kind: str) -> set[str]:
    """The peer kinds a destination adapter names for the records of `kind` (`peer_kinds_of`), or none."""
    hook = getattr(adapter, "peer_kinds_of", None)
    return set(hook(kind)) if callable(hook) else set()


def _side_adapter_name(config: SyncInstance | None, role: Side, adapter: Adapter) -> str:
    """The adapter name of one side: the configured name, else the adapter's type or class name."""
    declared = getattr(config, role, None) if config is not None else None
    name = getattr(declared, "name", None)
    if isinstance(name, str) and name:
        return name
    adapter_type = getattr(type(adapter), "type", None)
    return adapter_type if isinstance(adapter_type, str) and adapter_type else type(adapter).__name__


if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from diffsync import Adapter, DiffSyncModel
    from diffsync.diff import Diff
    from diffsync.enum import DiffSyncFlags

    from infrahub_sync import SyncConfig, SyncInstance
    from infrahub_sync.cache.cursors import CursorState
    from infrahub_sync.plan.models import PlanManifest, PlannedOperation, PreWriteCheck, VerificationFailure
    from infrahub_sync.plan.ownership import WriteOwnership
    from infrahub_sync.plan.peer_resolver import PeerResolver
    from infrahub_sync.plan.reader import LoadedPlan, RawPlanArtifact
    from infrahub_sync.potenda.apply_progress import ApplyProgressObserver
    from infrahub_sync.potenda.plan_step import PlanStepObserver, PlanStepPartName
    from infrahub_sync.potenda.read_progress import Side, SideReadObserver


@dataclass(frozen=True)
class PlanCheck:
    """The outcome of the pre-write gate: the plan it parsed and the checks that passed, in order.

    `apply_plan` writes `loaded.operations`; `verify` reports `checks`. Both come from one
    `Potenda.check_plan` call, so the plan `verify` passed is checked exactly as `apply` checks it.
    """

    loaded: LoadedPlan
    checks: tuple[PreWriteCheck, ...]


def _plan_refusal(failures: Sequence[VerificationFailure], *, run_id: str) -> PlanVerificationError:
    """Build the refusal for a non-empty set of pre-apply failures, naming every one of them.

    One refusal for the whole gate rather than one per check, so an operator learns
    everything that is wrong from a single attempt (AD036), and each entry carries its own
    next action (AD059).
    """
    detail = "\n".join(
        f"  - {failure.check}: expected {failure.expected}, found {failure.found}. {failure.next_action}"
        for failure in failures
    )
    msg = (
        f"The plan artifact of run {run_id!r} cannot be applied: {len(failures)} pre-apply check(s) "
        f"failed and nothing was written to the destination.\n{detail}"
    )
    from infrahub_sync.plan.verify import failure_guidance

    # The next action names each failed check with its own next action, so the hint the CLI
    # prints says what to fix.
    return PlanVerificationError(
        msg, next_action=failure_guidance(failures), checks=[failure.check for failure in failures]
    )


# The destination's uniqueness refusal, as measured: this exact message grammar, and
# `extensions.http_status` 422. Both halves are required. The transport status is 200 even
# for a refused mutation, and `extensions.code` is the generic `UNDEFINED_ERROR`, so neither
# of those can discriminate and neither is consulted.
#
# The pattern is anchored at both ends and the name is bounded to a schema-identifier
# charset, because the capture is the **only** server-authored text this module ever
# renders. A destination can put anything after the quoted name — including something it was
# sent — so a message that is not exactly the measured shape is not parsed for a name at
# all; it takes the category-only summary instead and discloses nothing.
_UNIQUENESS_MESSAGE_PATTERN = re.compile(r"^Violates uniqueness constraint '([A-Za-z0-9_.\-]{1,64})'$")
_UNIQUENESS_HTTP_STATUS = 422


def _uniqueness_refusal_summary(exc: GraphQLError) -> str | None:
    """Name a uniqueness refusal, or return `None` for every other rejection.

    The single, deliberate widening of what server text this module discloses: the
    constraint name, because an operator cannot act on "a destination GraphQL rejection"
    when the cause is a duplicate on a kind with no human-friendly ID. Nothing else from
    the response — not the message body, not the query, not the variables — is rendered.

    Matched only on the measured signature, so a rejection that merely shares its status
    keeps the category-only summary rather than being described as something it is not. The
    constraint name is taken from the pattern's capture and nowhere else, so no text the
    destination appended can ride along with it.
    """
    for error in getattr(exc, "errors", ()) or ():
        if not isinstance(error, Mapping):
            continue
        extensions = error.get("extensions")
        message = error.get("message")
        if not isinstance(extensions, Mapping) or not isinstance(message, str):
            continue
        if extensions.get("http_status") != _UNIQUENESS_HTTP_STATUS:
            continue
        matched = _UNIQUENESS_MESSAGE_PATTERN.match(message.strip())
        if matched is None:
            continue
        constraint = matched.group(1)
        return f"a destination uniqueness constraint {constraint!r} violated (HTTP status {_UNIQUENESS_HTTP_STATUS})"
    return None


def _require_applyable_format(manifest: PlanManifest, *, run_id: str) -> None:
    """Refuse a plan whose format this version can read and review but not apply.

    A format-2 plan records no destination id on its updates, and an update is keyed by that
    id alone. Applying one would fall back to the create-shaped convergent upsert, whose
    failure mode on an incomplete payload is a silent duplicate — so the plan is read,
    rendered for review, and refused at the write.

    A format-3 plan was never checked for problems and carries no count of left-out records,
    so the person cannot confirm what it leaves out (spec 007 SC-006, research R9).
    """
    if manifest.format_version >= REPORT_FORMAT_VERSION:
        return
    reason = (
        "its updates carry no recorded destination id, so they cannot be keyed"
        if manifest.format_version < DESTINATION_ID_FORMAT_VERSION
        else "it was never checked for problems and records no count of the records it leaves out"
    )
    msg = (
        f"The plan artifact of run {run_id!r} declares format version {manifest.format_version}, which "
        f"this version of infrahub-sync can read and review but cannot apply: {reason}. "
        "Nothing was written to the destination."
    )
    raise PlanFormatApplyUnsupportedError(msg)


def _require_left_out_confirmation(manifest: PlanManifest, *, run_id: str, confirm_left_out: bool) -> None:
    """Refuse a plan that leaves out records unless the apply confirms it (spec 007 FR-010).

    The count is the manifest's, which the plan checksum binds, so it is the count of the plan
    this call applies. A plan that leaves out nothing accepts and ignores a confirmation.
    """
    left_out = 0 if manifest.report is None else manifest.report.left_out
    if left_out > 0 and not confirm_left_out:
        raise LeftOutConfirmationRequiredError(left_out, run_id=run_id)


def _validate_infrahub_plan_payload(
    destination: PlannedWriteDestination, operations: Sequence[PlannedOperation], *, run_id: str
) -> bool:
    """Check all Infrahub direct fields before dispatch; other adapters are unchanged.

    Returns whether the check ran, so a destination it does not apply to does not report it
    as passed.
    """
    from infrahub_sync.adapters.infrahub import InfrahubAdapter

    if not isinstance(destination, InfrahubAdapter):
        return False
    try:
        destination.validate_planned_payload_fields(operations)
    except InfrahubSDKError as exc:
        msg = (
            f"The live destination schema for run {run_id!r} could not be checked before apply: "
            f"{_operational_failure_summary(exc)}. Nothing was written to the destination."
        )
        raise PlanVerificationError(
            msg,
            next_action="Check destination access, then retry applying the reviewed plan.",
            checks=["planned_fields"],
        ) from exc
    return True


def _failure_reach_and_remedy(exc: Exception | None, *, record: ApplyRecord) -> tuple[str, str | None]:
    """How far the failing operation got, and what the operator should do about it.

    Three cases, and the message and the next action have to agree on which one it is.

    A refusal the record marks `failed_operation_wrote is False` attempted no destination
    mutation of its own, so it must not be described as a possible partial write (S6). The
    claim is about **this** operation: operations applied earlier in the plan stay written.

    A uniqueness refusal is the one destination rejection re-applying cannot fix. The plan
    proposes a create, the destination already holds an object the constraint collides with,
    and applying the same plan again proposes the same create and is refused identically —
    so "re-apply, it converges" is a loop, and the remedy is a fresh `plan`.

    Everything else has unknown reach and converges on re-apply (AD033), which is the
    unchanged majority and the default `next_action`.
    """
    if record.failed_operation_wrote is False:
        return (
            "this operation attempted no destination write, so the destination is otherwise as it was",
            OperationApplyFailedError.NOT_WRITTEN_NEXT_ACTION,
        )
    if isinstance(exc, GraphQLError) and _uniqueness_refusal_summary(exc) is not None:
        return (
            "the destination refused this operation for an existing object it conflicts with, so "
            "re-applying the same plan is refused the same way",
            OperationApplyFailedError.UNIQUENESS_NEXT_ACTION,
        )
    return (
        "this operation may itself have written part of its change before failing — re-applying the plan converges it",
        None,
    )


# The refusals of a grouped apply that name their own remedy: each proves its operation wrote
# nothing, and each needs a new plan rather than the same plan applied again (spec 039).
_REFUSALS_WITH_OWN_REMEDY: tuple[type[PlanArtifactError], ...] = (
    StaleDestinationIdError,
    CreateKeyAmbiguousError,
    CreateKeyUnfilterableError,
    CreateNodeExistsError,
    WriteRequestShedError,
)
# How many refused operations the message of a grouped apply lists before it counts the others.
_LISTED_REFUSALS = 5
# The longest part of a refusal's message, or of an identity value, that the failure's message quotes.
_LISTED_MESSAGE_TEXT = 200
_LISTED_NAME_TEXT = 128

# The next action of a grouped apply whose record holds an operation that may have written.
# Applying the same plan again is not a remedy: its `Create` of a node that now exists is refused.
GROUPED_UNCERTAIN_NEXT_ACTION = (
    "Nothing was rolled back: the operations applied stay written, and an operation that was refused "
    "or not confirmed may have written part of its change. Resolve the underlying error, then re-run "
    "`plan` and apply the new plan: a new plan records as an update each node that already exists in "
    "Infrahub."
)


def _listed_operation(operation_id: str, action: str, kind: str, identity: Mapping[str, Any]) -> str:
    """One operation as the failure's message names it: id, action, kind and identity, each capped."""
    parts = " ".join(
        f"{quotable_text(str(key), limit=_LISTED_NAME_TEXT)}={quotable_text(str(value), limit=_LISTED_NAME_TEXT)}"
        for key, value in identity.items()
    )
    named = f"{operation_id} {action} {kind}"
    return f"{named} {parts}" if parts else named


def _refused_operations_text(record: ApplyRecord) -> str:
    """The refused operations of a grouped apply: the first five with their message, then a count (FR-011).

    Built from the record only: each message there is already redacted and capped by the
    destination, and is quoted again here, shorter. Never from an exception's text, which can
    hold the request and its variables.
    """
    refused = [failed for failed in record.failed_operations if failed.sent]
    not_sent = len(record.failed_operations) - len(refused)
    # An operation not sent because the apply stopped is counted apart: nothing refused it.
    unsent_text = f"{not_sent} operation(s) were not sent because the apply stopped" if not_sent else ""
    if not refused:
        return unsent_text
    listed = "; ".join(
        f"{_listed_operation(failed.operation_id, failed.action, failed.kind, failed.identity)} "
        f"({quotable_text(failed.message, limit=_LISTED_MESSAGE_TEXT)})"
        for failed in refused[:_LISTED_REFUSALS]
    )
    more = len(refused) - _LISTED_REFUSALS
    text = f"{len(refused)} operation(s) were refused: {listed}" + (f"; and {more} more" if more > 0 else "")
    if any(failed.action == "create" and failed.wrote is not False for failed in refused):
        text += ". For each refused create: if its node already exists in Infrahub, a new plan records it as an update"
    return f"{text}. {unsent_text}" if unsent_text else text


def _grouped_reach_and_remedy(exc: Exception | None, *, record: ApplyRecord) -> tuple[str, str]:
    """How far the operations of a grouped apply got, and the next action (spec 039, FR-011, research R9).

    Read from the whole record, not from the named operation alone: with groups, the first
    failed operation can be proven not written while a later one was refused or not confirmed.
    No case tells the operator to apply the same plan again: its `Create` of a node that now
    exists is refused, which the one-at-a-time loop's "re-applying converges it" did not foresee.
    """
    named_wrote = record.failed_operation_wrote
    if named_wrote is False:
        reach = "this operation wrote nothing"
    elif record.failed_operation in record.unconfirmed_operations:
        reach = "the destination did not confirm whether this operation was written"
    else:
        reach = "the destination refused this operation, and whether it wrote part of its change is not known"
    unconfirmed = len(record.unconfirmed_operations)
    if unconfirmed and record.failed_operation not in record.unconfirmed_operations:
        reach += f"; {unconfirmed} operation(s) sent were not confirmed and may have written"
    elif unconfirmed > 1:
        reach += f"; {unconfirmed} operation(s) sent were not confirmed in all"
    if not record.may_have_partially_written:
        if isinstance(exc, _REFUSALS_WITH_OWN_REMEDY):
            return reach, exc.next_action
        return reach, OperationApplyFailedError.NOT_WRITTEN_NEXT_ACTION
    if isinstance(exc, GraphQLError) and _uniqueness_refusal_summary(exc) is not None:
        return reach, OperationApplyFailedError.UNIQUENESS_NEXT_ACTION
    return reach, GROUPED_UNCERTAIN_NEXT_ACTION


def _grouped_failure_text(
    exc: Exception | None, record: ApplyRecord, *, destination: str | None
) -> tuple[str, str, str | None]:
    """The summary, reach and next action of the failed operation a grouped apply names (spec 039).

    `exc` is the exception of the operation: raised by its preparation, or given by its group's
    answer (`GroupOutcome.errors`), so the summary, the uniqueness summary and the cause chain are
    those of the one-at-a-time loop. `None` when there is none: the summary then says only whether
    the destination refused the write or did not confirm it, because the refusal's text is the
    destination's (the record holds it, in `failed_operations`). The reach lists the refused
    operations (FR-011).
    """
    if exc is not None:
        summary = _operational_failure_summary(exc, destination=destination)
    elif record.failed_operation in record.unconfirmed_operations:
        summary = "a write whose outcome the destination did not confirm"
    elif any(failed.operation_id == record.failed_operation and not failed.sent for failed in record.failed_operations):
        summary = "a write not sent because the apply stopped"
    else:
        summary = "a refusal by the destination"
    reach, next_action = _grouped_reach_and_remedy(exc, record=record)
    refused = _refused_operations_text(record)
    if refused:
        reach = f"{reach}. {refused}"
    return summary, reach, next_action


def _report_progress(progress: ApplyProgressObserver | None, report: Callable[[ApplyProgressObserver], object]) -> bool:
    """Make one call on the apply's progress observer, and return its answer as a `bool`.

    An observer that raises never changes the apply's result, as for spec 013's read observer:
    its failure is logged once, by error class only, and the apply continues — so a failure
    in `stopped` cannot replace the error that stopped the apply, nor drop the partial record
    that error carries. A `should_stop` that raises counts as "do not stop". `None` reports
    nothing and answers false.
    """
    if progress is None:
        return False
    try:
        return bool(report(progress))
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # an observer never fails an apply
        logger.warning("Apply: the progress observer failed (%s)", type(exc).__name__)
        return False


def _http_status_in_chain(exc: BaseException) -> int | None:
    """The first HTTP status code that a `requests` or `httpx` error of the cause chain carries, else `None`.

    An adapter may raise its own exception from the error of its HTTP client, so every link is
    read, through `__cause__` and `__context__`. Only the typed `response.status_code` is read.
    """
    for link in cause_chain(exc):
        if isinstance(link, (requests.HTTPError, httpx.HTTPStatusError)):
            status = getattr(link.response, "status_code", None)
            if isinstance(status, int) and not isinstance(status, bool):
                return status
    return None


def _defined_in_sync(exc: BaseException) -> bool:
    """Whether the class of `exc` is defined in a module of the `infrahub_sync` package."""
    module = type(exc).__module__
    return module == "infrahub_sync" or module.startswith("infrahub_sync.")


def _operational_failure_summary(exc: Exception, *, destination: str | None = None) -> str:
    """Return stable operator context without rendering untrusted SDK/server text.

    SDK exceptions can embed a complete GraphQL request or response body in
    ``str(exc)``.  The exception remains chained for an explicitly requested
    developer traceback, while normal CLI output receives only its category, or for a refused
    token or a missing permission the classification, which quotes only the permission (FR-008).

    `destination` is the destination adapter name that the configuration declares; `None` is
    Infrahub (`_writes_to_infrahub`). For a destination other than Infrahub, a failed write whose
    cause chain holds an HTTP status code renders the destination adapter, the status code and the
    type name of `exc` (spec 036, FR-020), and any other exception renders its type name only: its
    text can hold the response body, a request header or a token. The Infrahub classification
    applies to an Infrahub SDK error, and to a plain `httpx` error only when the destination is
    Infrahub: an `httpx` 401 of another destination is not Infrahub's refusal.
    """
    infrahub = _writes_to_infrahub(destination) or isinstance(exc, InfrahubSDKError)
    if infrahub and (classification := classify_infrahub_error(exc)) is not None:
        return classification.describe()  # Every `AuthenticationError` is classified here.
    if isinstance(exc, ServerNotResponsiveError):
        return "a destination timeout (ServerNotResponsiveError)"
    if isinstance(exc, GraphQLError):
        return _uniqueness_refusal_summary(exc) or "a destination GraphQL rejection (GraphQLError)"
    if isinstance(exc, InfrahubSDKError):
        return f"a destination SDK failure ({type(exc).__name__})"
    if _writes_to_infrahub(destination):
        return _infrahub_failure_summary(exc)
    return _foreign_failure_summary(exc, destination=destination)


def _infrahub_failure_summary(exc: Exception) -> str:
    """The summary of a failure of the Infrahub destination that is not an Infrahub SDK error."""
    if not _defined_in_sync(exc):
        return f"a destination failure ({type(exc).__name__})"
    # PlanArtifactError and SkippedDeleteOperation are in-tree, purpose-built
    # operator errors. Their detail identifies the affected peer or plan field
    # and is not SDK/server response text.
    return str(exc)


def _foreign_failure_summary(exc: Exception, *, destination: str | None) -> str:
    """The summary of a failed write to a destination other than Infrahub (`_operational_failure_summary`).

    The text of the exception is never rendered, even for an exception class that Sync defines: a
    destination adapter outside Sync raises it, and can fill it with what the destination answered.
    """
    if (status := _http_status_in_chain(exc)) is not None:
        return f"{destination or 'the destination'} answered HTTP {status} ({type(exc).__name__})"
    return f"a destination failure ({type(exc).__name__})"


def _nodes_by_kind(adapter: Adapter) -> dict[str, int]:
    """The number of nodes of every top-level kind and stored model, sorted by kind name.

    A top-level kind with no node shows `0` (research R5).
    """
    names = set(adapter.top_level) | set(adapter.get_all_model_names())
    return {name: adapter.count(name) for name in sorted(names)}


def _counted_nodes(side: Side, adapter: Adapter) -> dict[str, int]:
    """`_nodes_by_kind`, or no counts when the adapter's store cannot be counted.

    Counting only reports the read, so a failure here never changes the read's result
    (FR-007): it logs one WARNING with the error class and reports no counts.
    """
    try:
        return _nodes_by_kind(adapter)
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # reporting never fails a read
        logger.warning("Load: could not count the %s side's nodes (%s)", side, type(exc).__name__)
        return {}


class Potenda:
    def __init__(  # pylint: disable=too-many-positional-arguments  # public constructor; callers may pass positionally
        self,
        source: Adapter,
        destination: Adapter,
        config: SyncInstance,
        top_level: list[str],
        partition=None,
        verbosity: int | None = None,
        tiers: list[set[str]] | None = None,
        run_dir: Path | None = None,
        run_id: str | None = None,
        cache_root: Path | None = None,
        schema_subhash: str = "",
        concurrent_load: bool = True,
    ):
        """Initialize adapters, execution options, and per-run cache state."""
        self.top_level = top_level
        self.tiers: list[set[str]] | None = tiers
        self.concurrent_load = concurrent_load
        # Cache/run identity — passed at construction so the object is fully
        # valid on return rather than mutated into shape by the caller.
        self.run_dir: Path | None = run_dir
        self.run_id: str | None = run_id
        self.cache_root: Path | None = cache_root
        self._schema_subhash: str = schema_subhash
        self._counts: dict[str, int] = {}
        self._last_plan_action_counts: dict[str, int] | None = None
        self._last_applied_plan_action_counts: dict[str, int] | None = None
        self.configuration_binding = getattr(config, "_configuration_binding", None)
        # The schema identity of the snapshot this run's models were built from, so the plan
        # records the semantics it was actually computed against rather than a second read.
        runtime_models = getattr(config, "_runtime_models", None)
        self.schema_fingerprint: str | None = None if runtime_models is None else runtime_models.schema_fingerprint
        if config is not None and runtime_models is None:
            # A direct run has no validated snapshot; plan derivation reads the same live
            # schema ordering does, so a generic reference expands consistently.
            from infrahub_sync.generic_peers import generic_peers_for_destination

            config._direct_generic_peers = generic_peers_for_destination(destination, None) or None
        self._did_full_extract: bool = False
        # Per-side extraction mode, recorded alongside the OR-accumulated
        # `_did_full_extract` rather than in place of it. FR-015 derives deletes only
        # when the *destination* side ran a full extract, and the OR-accumulated flag
        # cannot answer for one side: it is deliberately true when either side ran
        # full. Absent side means "did not load".
        self._side_full_extract: dict[str, bool] = {}
        # Per side: whether the store holds exactly the records that exist now, even where a
        # kind was read warm. True for a side read in full, and for a destination whose warm
        # kinds each ran the id-only read (spec 038, FR-017). Deletes are derived from it.
        self._side_presence_complete: dict[str, bool] = {}
        # The number of successful plans since the last full plan, or None when a previous run
        # does not record how it read; resolved once per run (spec 038, FR-018).
        self._plans_since_full_resolved: bool = False
        self._plans_since_full_cached: int | None = None
        self._side_cursors: dict[str, dict[str, CursorState]] = {}
        # The destination kinds whose warm read renamed or dropped a record in the last
        # side-B load (spec 038, research R12): a kind that references one as a peer cannot
        # keep the peer identities of its snapshot.
        self._destination_identity_changed: set[str] = set()
        self._prev_run_resolved: bool = False
        self._prev_run_cached: Path | None = None
        # Runtime toggle set per-command by the CLI just before load.
        self.force_full_extract: bool = False
        # Receives the start and the end of each side's read; set by the caller after
        # construction, as `force_full_extract` is. `None` reports nothing.
        self.read_observer: SideReadObserver | None = None
        # Receives the start and the end of comparing, checking and saving (spec 019,
        # research R12); set by the caller after construction. `None` reports nothing.
        self.plan_step_observer: PlanStepObserver | None = None

        self.config = config

        self.source = source
        self.destination = destination

        # diffsync's `Adapter.top_level` is a ClassVar but the library supports per-instance overrides.
        self.source.top_level = top_level  # ty: ignore[invalid-attribute-access]
        self.destination.top_level = top_level  # ty: ignore[invalid-attribute-access]

        self.partition = partition

        if verbosity is not None:
            logging.getLogger("diffsync").setLevel(verbosity)

        # Effective DiffSync flags come from the one shared SYNC-78 rule —
        # never interpreted inline here. `config` is typed as SyncInstance but
        # tests pass None — guard explicitly.
        self.flags: DiffSyncFlags = resolve_effective_diffsync_flags(
            self.config.diffsync_flags if self.config is not None else None
        )

    @property
    def last_applied_plan_action_counts(self) -> dict[str, int] | None:
        """Return a copy of the most recent applied plan's action counts."""
        if self._last_applied_plan_action_counts is None:
            return None
        return dict(self._last_applied_plan_action_counts)

    def _print_callback(self, stage: str, elements_processed: int, total_models: int):
        """Log one line when DiffSync has processed every model of a stage."""
        if elements_processed == total_models:
            logger.info("%s: %d/%d models processed", stage, elements_processed, total_models)

    def _previous_run(self) -> Path | None:
        """Cached lookup of the most recent successful run dir.

        Called once per side load — recompute is wasteful since both sides
        share the same cache_root and the answer is invariant within a run.
        """
        if not self._prev_run_resolved:
            from infrahub_sync.cache.incremental import previous_successful_run_dir

            self._prev_run_cached = previous_successful_run_dir(self.cache_root) if self.cache_root else None
            self._prev_run_resolved = True
        return self._prev_run_cached

    def _plans_since_full(self) -> int | None:
        """The successful plans since the last full plan, newest first; cached for the run.

        A full plan is a run whose `read-modes.json` says both sides read in full. A successful
        run without that file, written by an earlier build, makes the count unknown (None).
        """
        if not self._plans_since_full_resolved:
            from infrahub_sync.cache.incremental import plans_since_full_read

            self._plans_since_full_cached = plans_since_full_read(self.cache_root) if self.cache_root else 0
            self._plans_since_full_resolved = True
        return self._plans_since_full_cached

    def _full_plan_due(self) -> bool:
        """Whether this plan reads both sides in full because of `incremental.full_resync_every`.

        With `full_resync_every` N of 1 or more, at most N - 1 plans read warm between two full
        plans, so every Nth plan is full; 1 makes every plan full. A value below 1 turns the
        count off. An unknown count makes the plan full once.
        """
        incremental = getattr(self.config, "incremental", None) if self.config is not None else None
        every = incremental.full_resync_every if incremental is not None else IncrementalConfig().full_resync_every
        if every < 1:
            return False
        since = self._plans_since_full()
        return since is None or since + 1 >= every

    def _record_read_modes(self) -> None:
        """Record in the run folder whether each side read in full, for the count of `_plans_since_full`.

        Called once both sides loaded, from the thread that started the loads.
        """
        if not self.run_dir:
            return
        from infrahub_sync.cache.incremental import record_read_modes

        record_read_modes(self.run_dir, {side: self._side_full_extract.get(side, False) for side in ("A", "B")})

    def _write_side_snapshot(self, side: str, adapter: Adapter) -> None:
        """Write each resource snapshot with diagnostic extraction metadata."""
        if not self.run_dir:
            return
        from datetime import datetime

        from infrahub_sync.cache.incremental import (
            SOURCE_READ_COMPLETE,
            SOURCE_READ_INCOMPLETE,
            SOURCE_READ_METADATA_KEY,
            destination_identity_metadata,
        )
        from infrahub_sync.cache.parquet_io import write_resource_side

        admits = side == "A" and _admits_records(adapter)
        # The kinds in which the read found one identity held by two or more nodes (research R6).
        ambiguous_kinds = {
            ambiguity.kind for ambiguity in getattr(adapter, "destination_identity_ambiguities", None) or ()
        }
        extract_ts = datetime.now(UTC)
        # Snapshot timestamps are diagnostic metadata, never incremental bounds.
        for kind in adapter.top_level:
            records = list(adapter.get_all(kind))
            # Include identifiers for cached-row validation when the adapter supports get_identifiers.
            # Side B additionally carries `local_id`, the destination node id an update is
            # keyed by. Without it a warm run rebuilds destination models with no id and
            # every derived update is refused. It is written as its own column and never
            # conflated with the engine-controlled `_source_id`, which is DiffSync's
            # unique-id string and keys nothing at the destination. Side A carries `local_id`,
            # the source record ID, when the source admits records through `load_record`, so a
            # warm read resolves references to unchanged records (research R22).
            carries_local_id = side == "B" or admits
            rows = [
                {
                    **(r.get_identifiers() if hasattr(r, "get_identifiers") else {}),
                    **r.get_attrs(),
                    **({"local_id": getattr(r, "local_id", None)} if carries_local_id else {}),
                }
                for r in records
            ]
            source_ids = [r.get_unique_id() for r in records]
            metadata = None
            if admits:
                complete = adapter.kind_read_is_clean(kind) and all(  # ty: ignore[unresolved-attribute]
                    source_record_id(getattr(r, "local_id", None)) is not None for r in records
                )
                metadata = {SOURCE_READ_METADATA_KEY: SOURCE_READ_COMPLETE if complete else SOURCE_READ_INCOMPLETE}
            elif side == "B":
                metadata = destination_identity_metadata(ambiguous=kind in ambiguous_kinds)
            if side == "A":
                self._counts[kind] = len(records)
            write_resource_side(
                run_dir=self.run_dir,
                side=side,
                resource=kind,
                rows=rows,
                source_ids=source_ids,
                extract_ts=extract_ts,
                metadata=metadata,
            )

    def load_one_side(self, *, side: str, adapter: Adapter) -> None:
        """Load one side, choosing incremental vs full based on cursors.

        Falls back to the legacy full-extract path (``adapter.load()``) when
        there is no prior successful run, the schema-subhash mismatches, or
        the caller asked for a full extract.
        """
        from infrahub_sync.cache.cursors import capture_safe_cursors
        from infrahub_sync.cache.incremental import (
            apply_changed_rows,
            hydrate_from_parquet,
            load_cursors,
            required_resource_models,
            should_use_incremental,
        )

        # Capture every resource before the first query, including empty resources.
        # Clear earlier candidates so a failed repeated load cannot advance a cursor.
        self._side_cursors.pop(side, None)
        self._side_full_extract[side] = False
        self._side_presence_complete[side] = False
        if side == "B":
            self._destination_identity_changed = set()
        # A full plan due to the count keeps its cursors: only `force_full_extract` drops them,
        # so the plan after it can read warm.
        next_cursors = {} if self.force_full_extract else capture_safe_cursors(adapter, adapter.top_level)

        prev_run = self._previous_run()
        full_plan_due = prev_run is not None and not self.force_full_extract and self._full_plan_due()

        use_inc = not full_plan_due and should_use_incremental(
            prev_run_dir=prev_run,
            current_subhash=self._schema_subhash,
            force_full=self.force_full_extract,
        )

        if not use_inc or prev_run is None:
            reason = _side_full_read_reason(
                force_full=self.force_full_extract, prev_run=prev_run, full_plan_due=full_plan_due
            )
            for resource in adapter.top_level:
                _log_kind_read(side, resource, warm=False, reason=reason)
            adapter.load()
            self._side_full_extract[side] = True
            self._side_presence_complete[side] = True
            self._did_full_extract = True
            self._side_cursors[side] = next_cursors
            return

        # Validate all models before querying; a skipped source kind could cause false deletes.
        models = required_resource_models(adapter=adapter, side=side)

        def _add(model_name: str, payload: dict, _adapter: Adapter = adapter) -> None:
            """Add a cached resource row to the selected adapter."""
            _adapter.add(models[model_name](**payload))

        cursors = load_cursors(prev_run / "cursors.json", side=side)
        full_resources: set[str] = set()
        if side == "B":
            self._load_destination_kinds(
                adapter=adapter,
                prev_run=prev_run,
                models=models,
                cursors=cursors,
                next_cursors=next_cursors,
                full_resources=full_resources,
            )
            # Every destination kind was read in full or warm with the id-only read, which
            # drops the records of deleted nodes (FR-007), so the store holds exactly the nodes
            # that exist now (FR-017). A warm kind whose identity holds a relationship can keep
            # an old identity: Infrahub does not move `updated_at` for every relationship
            # change (FR-015), so such a kind leaves the deletes uncomputed.
            self._side_presence_complete[side] = not any(
                _identity_holds_relationship(self.config, adapter, resource)
                for resource in adapter.top_level
                if resource not in full_resources
            )
        elif side == "A" and _admits_records(adapter):
            # A source with the read loop admits its changed records through `load_record`.
            self._load_source_kinds(
                adapter=cast("DiffSyncMixin", adapter),
                prev_run=prev_run,
                models=models,
                cursors=cursors,
                next_cursors=next_cursors,
                full_resources=full_resources,
            )
        else:
            for resource in adapter.top_level:
                cursor = cursors.get(resource)
                model_cls = models[resource]
                reason = _cursor_full_read_reason(
                    adapter, prev_run=prev_run, side=side, resource=resource, cursor=cursor, next_cursors=next_cursors
                )
                if reason is not None:
                    logger.info("Incremental: no safe cursor or snapshot for %s; loading in full", resource)
                    adapter.model_loader(model_name=resource, model=model_cls)  # ty: ignore[unresolved-attribute]
                    full_resources.add(resource)
                    _log_kind_read(side, resource, warm=False, reason=reason)
                    continue
                hydrate_from_parquet(run_dir=prev_run, side=side, resource=resource, add_row=_add)
                apply_changed_rows(adapter, resource, model_cls, cast("CursorState", cursor))
                _log_kind_read(side, resource, warm=True, reason=_REASON_CHANGED_NODES_ONLY)
        # Only successful full resource loads establish a complete side.
        self._side_full_extract[side] = full_resources == set(adapter.top_level)
        self._side_presence_complete[side] = self._side_presence_complete[side] or self._side_full_extract[side]
        self._did_full_extract = self._did_full_extract or self._side_full_extract[side]
        self._side_cursors[side] = next_cursors

    def _load_destination_kinds(  # pylint: disable=too-many-arguments
        self,
        *,
        adapter: Adapter,
        prev_run: Path,
        models: Mapping[str, type[DiffSyncModel]],
        cursors: Mapping[str, CursorState],
        next_cursors: Mapping[str, CursorState],
        full_resources: set[str],
    ) -> None:
        """Read each kind of a destination, warm where the checks of data-model.md allow it.

        A kind read in full on this warm run whose nodes moved to other identities since its
        snapshot, or whose snapshot is not marked `unique`, counts as changed in identity, as a
        warm kind with a rename or a drop does.
        After all kinds, every warm kind that references a changed kind as a peer is read in
        full (research R12). The `Kind read` line of each kind is logged once its decision is
        final.
        """
        from infrahub_sync.cache.incremental import hydrate_from_parquet

        reasons: dict[str, str] = {}
        for resource in adapter.top_level:
            model_cls = models[resource]
            cursor = cursors.get(resource)
            reason = _cursor_full_read_reason(
                adapter, prev_run=prev_run, side="B", resource=resource, cursor=cursor, next_cursors=next_cursors
            )
            if reason is not None:
                logger.info("Incremental: no safe cursor or snapshot for %s; loading in full", resource)
            else:
                reason = _destination_full_read_reason(adapter, prev_run, resource)
            if reason is None:
                snapshot_rows, _ = hydrate_from_parquet(
                    run_dir=prev_run,
                    side="B",
                    resource=resource,
                    add_row=lambda _name, payload, _model=model_cls: adapter.add(_model(**payload)),
                )
                kind_read = _read_destination_kind_warm(
                    adapter=adapter,
                    resource=resource,
                    model_cls=model_cls,
                    cursor=cast("CursorState", cursor),
                    snapshot_rows=snapshot_rows,
                )
                reason = kind_read.full_read_reason
                if reason is None:
                    reasons[resource] = _REASON_CHANGED_NODES_ONLY
                    if kind_read.identity_changed:
                        self._destination_identity_changed.add(resource)
                    continue
            else:
                adapter.model_loader(model_name=resource, model=model_cls)  # ty: ignore[unresolved-attribute]
            full_resources.add(resource)
            reasons[resource] = reason
            if _identities_moved(adapter, prev_run, resource):
                self._destination_identity_changed.add(resource)
        self._read_referrers_in_full(adapter=adapter, prev_run=prev_run, models=models, full_resources=full_resources)
        for resource in adapter.top_level:
            if resource in full_resources and reasons[resource] == _REASON_CHANGED_NODES_ONLY:
                reasons[resource] = _REASON_PEER_CHANGED_IDENTITY
            _log_kind_read("B", resource, warm=resource not in full_resources, reason=reasons[resource])

    def _read_referrers_in_full(
        self,
        *,
        adapter: Adapter,
        prev_run: Path,
        models: Mapping[str, type[DiffSyncModel]],
        full_resources: set[str],
    ) -> None:
        """Read in full each warm destination kind that references a kind changed in identity.

        Records taken from a snapshot hold a peer as its unique id at the time of the snapshot.
        A kind's peer kinds are the kinds its mapping fields reference, and the kinds the
        adapter's `peer_kinds_of` names, which covers relationships mapped without `reference`.
        One kind at a time, in read order, so a kind is read after the peers it references; a
        kind whose full read moves its own identities is added to the changed kinds, and the
        search repeats until no kind is added.
        """
        from infrahub_sync.cache.incremental import referenced_kinds

        changed = self._destination_identity_changed
        while changed:
            resource = next(
                (
                    kind
                    for kind in adapter.top_level
                    if kind not in full_resources
                    and (referenced_kinds(self.config, kind) | _peer_kinds_of(adapter, kind)) & changed
                ),
                None,
            )
            if resource is None:
                return
            _read_destination_kind_in_full(adapter, resource, models[resource], _REASON_PEER_CHANGED_IDENTITY)
            full_resources.add(resource)
            if _identities_moved(adapter, prev_run, resource):
                changed.add(resource)

    def _load_source_kinds(  # pylint: disable=too-many-arguments
        self,
        *,
        adapter: DiffSyncMixin,
        prev_run: Path,
        models: Mapping[str, type[DiffSyncModel]],
        cursors: Mapping[str, CursorState],
        next_cursors: Mapping[str, CursorState],
        full_resources: set[str],
    ) -> None:
        """Read each kind of a source with the read loop, warm where that gives a cold read's result.

        A kind reads warm only when the adapter implements `list_changed_records`, the previous
        snapshot of the kind is marked complete, and no peer kind it references was unclean
        earlier in this read. A warm read that records a load report entry is discarded and the
        kind is read cold. A kind whose read records an entry, or whose warm read stored a
        changed record under another unique ID, is unclean (research R22).
        """
        from infrahub_sync.cache.incremental import (
            hydrate_from_parquet,
            referenced_kinds,
            source_snapshot_is_complete,
        )

        unclean: set[str] = set()
        for resource in adapter.top_level:
            model_cls = models[resource]
            cursor = cursors.get(resource)
            reason = None
            # The `Kind read` reason, one of the fixed reasons of data-model.md; the detailed
            # reason stays in the message below.
            kind_reason = _REASON_NO_SAFE_CURSOR
            if (
                cursor is None
                or not cursor.safe
                or cursor.tier is not adapter.cursor_tier_for(resource)
                or resource not in next_cursors
            ):
                reason = "no safe cursor"
            elif not adapter.implements_list_changed_records():
                reason = "the source adapter does not implement list_changed_records"
                kind_reason = _REASON_NO_CHANGED_RECORD_READ
            elif not source_snapshot_is_complete(run_dir=prev_run, resource=resource):
                reason = "the previous snapshot is missing, older, or holds records the read left out"
                kind_reason = _REASON_NO_SNAPSHOT
            elif referenced_kinds(self.config, resource) & unclean:
                reason = "a peer kind it references was read with problems or renamed records"
                kind_reason = _REASON_PEER_CHANGED_IDENTITY
            if reason is None:
                start = len(adapter.load_report.entries)
                hydrate_from_parquet(
                    run_dir=prev_run,
                    side="A",
                    resource=resource,
                    add_row=lambda _name, payload, _model=model_cls: adapter.restore_record(_model, payload),
                )
                identities_changed = adapter.load_changed_records(resource, model_cls, cast("CursorState", cursor))
                if not adapter.kind_read_is_clean(resource):
                    reason = "the changed records hold problems"
                    kind_reason = _REASON_PROBLEMS_IN_CHANGED_RECORDS
                elif not identities_changed or resource not in referenced_kinds(self.config, resource):
                    if identities_changed:
                        # Unchanged records that reference a renamed record hold its old identity.
                        unclean.add(resource)
                    _log_kind_read("A", resource, warm=True, reason=_REASON_CHANGED_NODES_ONLY)
                    continue
                else:
                    # The kind references itself: its own unchanged records hold the old identity
                    # of a renamed record, so the kind is read in full, and so are its referrers.
                    unclean.add(resource)
                    reason = "a record that other records of its kind reference was renamed"
                    kind_reason = _REASON_PEER_CHANGED_IDENTITY
                adapter.discard_kind(resource, entries_from=start)
            logger.info("Incremental: reading source kind %s in full (%s)", resource, reason)
            _log_kind_read("A", resource, warm=False, reason=kind_reason)
            adapter.model_loader(model_name=resource, model=model_cls)
            full_resources.add(resource)
            if not adapter.kind_read_is_clean(resource):
                unclean.add(resource)

    def _load_side(self, *, side: str, adapter: Adapter) -> None:
        """Keep cursors publishable only when loading and snapshotting both succeed.

        Reports the start and the end of the read to `read_observer`, and logs the end. Side
        `A` is the source and side `B` the destination. A read succeeds only when the load and
        the snapshot both return; its node counts are taken after the snapshot is written.
        """
        side_name: Side = "source" if side == "A" else "destination"
        self._notify_read_observer(side_name, None)
        completed = False
        try:
            logger.info("Load: Importing data from %s", adapter)
            self.load_one_side(side=side, adapter=adapter)
            self._write_side_snapshot(side, adapter)
            completed = True
        except Exception as exc:
            # The class name only: the message can hold an address or a secret (FR-013).
            self._end_read(side_name, SideReadReport(succeeded=False, error_class=type(exc).__name__))
            msg = f"An error occurred while loading {adapter}: {exc!s}"
            raise SideLoadError(
                msg,
                role=side_name,
                adapter=_side_adapter_name(self.config, side_name, adapter),
                invalid_record=validation_summary(exc),
            ) from exc
        finally:
            if not completed:
                self._side_cursors.pop(side, None)
        self._end_read(
            side_name,
            SideReadReport(
                succeeded=True,
                read_mode="full" if self._side_full_extract.get(side, False) else "incremental",
                nodes_by_kind=_counted_nodes(side_name, adapter),
            ),
        )

    def _end_read(self, side: Side, report: SideReadReport) -> None:
        """Report the end of one side's read to the observer, then log it."""
        self._notify_read_observer(side, report)
        if not report.succeeded:
            logger.info("Load: %s read failed (%s)", side, report.error_class)
            return
        total = sum(report.nodes_by_kind.values())
        counts = ", ".join(f"{kind} {count}" for kind, count in report.nodes_by_kind.items())
        logger.info(
            "Load: %s read succeeded (%s): %d nodes%s", side, report.read_mode, total, f"; {counts}" if counts else ""
        )

    def _notify_read_observer(self, side: Side, report: SideReadReport | None) -> None:
        """Call the observer's start method, or its end method when `report` is given.

        An observer that raises never changes the read's result (FR-007): its failure is
        logged once, by error class only, and the read continues.
        """
        observer = self.read_observer
        if observer is None:
            return
        try:
            if report is None:
                observer.read_started(side)
            else:
                observer.read_ended(side, report)
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # an observer never fails a read
            logger.warning("Load: the read observer failed for the %s side (%s)", side, type(exc).__name__)

    def source_load(self):
        """Load the source and write its snapshot."""
        self._load_side(side="A", adapter=self.source)

    def destination_load(self):
        """Load the destination and write its snapshot."""
        self._load_side(side="B", adapter=self.destination)

    def load_both_sides(self) -> None:
        """Load source and destination.

        When ``self.concurrent_load`` is True (the default), the two loads
        run on a 2-thread ``ThreadPoolExecutor`` since they hit independent
        services, write to independent ``DiffSyncStore``s, and write to
        disjoint cache subdirectories. Roughly halves wall-clock time on
        real APIs.

        When ``self.concurrent_load`` is False, falls back to sequential
        execution (``source_load`` then ``destination_load``) — useful when
        a custom adapter isn't thread-safe.

        Exceptions from either side are surfaced: the first failure to
        complete is re-raised, just like the sequential path would do.
        The destination's lineage is resolved first, then the destination decides whether its
        reads ask for metadata (a server version read for Infrahub). Both happen before either
        side is loaded, and `metadata_read` is set before the destination's cursors are captured.
        A lineage refusal, or a version read error that propagates (an HTTP 401 or a transport
        error), stops the plan before the source system is read. A version query that Infrahub
        refuses with a GraphQL error or a missing permission does not stop the plan: the plan
        continues without reading metadata (see `InfrahubAdapter.resolve_metadata_read`).
        """
        resolve_destination_lineage(self.destination)
        resolve_destination_metadata_read(self.destination)
        if not self.concurrent_load:
            self.source_load()
            self.destination_load()
            self._record_read_modes()
            return

        from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait

        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="potenda-load") as pool:
            src_fut = pool.submit(self.source_load)
            dst_fut = pool.submit(self.destination_load)
            wait([src_fut, dst_fut], return_when=FIRST_EXCEPTION)
            # Surface the failure (if any). Both futures have run or are
            # being cancelled by the pool's shutdown. ``.result()`` re-raises.
            for fut in (src_fut, dst_fut):
                fut.result()
        # Once both loads succeed, on this thread only: the two loads must not write one file.
        self._record_read_modes()

    def load(self):
        try:
            self.load_both_sides()
        except Exception as exc:
            msg = f"An error occurred while loading the sync: {exc!s}"
            raise ValueError(msg) from exc

    def _notify_plan_step(self, part: PlanStepPartName, *, ended: bool) -> None:
        """Report the start, or the end when `ended`, of one part of the plan step.

        An observer that raises never changes the plan: its failure is logged by error class
        only, and the plan step continues (spec 019, research R12).
        """
        observer = self.plan_step_observer
        if observer is None:
            return
        try:
            if ended:
                observer.part_ended(part)
            else:
                observer.part_started(part)
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # an observer never fails a plan
            logger.warning("Plan: the plan step observer failed for %s (%s)", part, type(exc).__name__)

    def diff(self) -> Diff:
        """Compare both loaded sides; this starts the `comparing` part of the plan step."""
        self._notify_plan_step("comparing", ended=False)
        logger.info("Diff: Comparing data from %s to %s", self.source, self.destination)
        return self.destination.diff_from(self.source, flags=self.flags, callback=self._print_callback)

    def _diff_to_rows(self, diff: Any) -> list[dict[str, str]]:
        """Materialize a diffsync.Diff into plan-row dicts (one per change)."""
        import json

        rows: list[dict[str, str]] = []
        children = getattr(diff, "children", None) or {}
        for resource, elements_by_name in children.items():
            # `elements_by_name` is the diffsync `{name: DiffElement}` mapping.
            for element in elements_by_name.values():
                action = getattr(element, "action", None) or ""
                if not action:
                    # Skip elements with no actionable change (no-op).
                    continue
                attrs_diffs = element.get_attrs_diffs() if hasattr(element, "get_attrs_diffs") else {}
                old_attrs = attrs_diffs.get("-") or {}
                new_attrs = attrs_diffs.get("+") or {}
                rows.append(
                    {
                        "action": action,
                        "resource": resource,
                        "source_id": getattr(element, "name", "") or "",
                        "dest_id": "",
                        "attribute": "",
                        "old_value": json.dumps(old_attrs, sort_keys=True, default=str) if old_attrs else "",
                        "new_value": json.dumps(new_attrs, sort_keys=True, default=str) if new_attrs else "",
                        "owner": "",
                        "skip_reason": "",
                        "conflict_class": "",
                    }
                )
        return rows

    def write_plan(self, diff: Any) -> dict[str, int] | None:
        """Write both plan representations for a single-diff run.

        `plan.parquet` remains available for operator queries (V23); `apply_plan` reads
        only `<run_dir>/plan/` and refuses parquet-only runs. This method runs before any
        destination write (FR-001), including on the one-diff path.

        Returns the saved artifact's in-memory per-action counts, or `None` when no
        saved artifact can be written. For `operation="plan"`, the shared execution
        surface uses those counts instead of the narrower legacy parquet rows; legacy
        behavioral engines that return nothing retain the row fallback.
        """
        if not self.run_dir:
            self.write_plan_artifact([diff])
            return None
        from infrahub_sync.cache.parquet_io import write_plan

        write_plan(run_dir=self.run_dir, rows=self._diff_to_rows(diff))
        self._last_plan_action_counts = None
        self.write_plan_artifact([diff])
        return self._last_plan_action_counts

    def write_plan_artifact(self, diffs: Sequence[Any]) -> PlanManifest | None:
        """Derive and write `<run_dir>/plan/` for `diffs`, before any destination write.

        Infrahub identity checks run even without artifact storage and require a
        parsed configuration. Other destinations without storage skip derivation.
        With a cache identity, bind the source snapshot and configuration version,
        then write the artifact and return its manifest; otherwise return `None`.
        A sequence supports the tier path's one diff per tier. Derivation and write
        failures propagate before any destination write (FR-030, AD047).
        """
        written = self._write_plan_artifact(diffs)
        return None if written is None else written[0]

    def _write_plan_artifact(self, diffs: Sequence[Any]) -> tuple[PlanManifest, dict[str, int]] | None:
        """Check Infrahub identities even without storage, then write the artifact and its action counts."""
        if (not self.run_dir or not self.run_id) and getattr(self.destination, "type", None) != "Infrahub":
            logger.debug("Plan artifact: skipped, this run has no run_dir/run_id")
            return None
        if self.config is None:
            if getattr(self.destination, "type", None) == "Infrahub":
                msg = (
                    "Infrahub planning requires a parsed configuration to check source identities. "
                    "No destination write was attempted."
                )
                raise PlanVerificationError(
                    msg,
                    next_action="Supply the parsed configuration, then re-run `plan`.",
                )
            logger.debug("Plan artifact: skipped, this run has no config")
            return None

        from functools import partial

        from infrahub_sync.plan.checksum import source_snapshot_records
        from infrahub_sync.plan.config_version import default_config_version
        from infrahub_sync.plan.derive import (
            derive_deletes,
            operations_from_diff,
            tier_of,
            warn_missing_convergence_key,
        )
        from infrahub_sync.plan.last_changes import selected_last_changes
        from infrahub_sync.plan.models import SourceSnapshotRecord
        from infrahub_sync.plan.problems import run_problem_pass
        from infrahub_sync.plan.writer import write_plan_artifact as write_artifact
        from infrahub_sync.runtime_schema.worker import planned_dropdown_choices, registered_destination_snapshot

        resolve_tier = partial(tier_of, tiers=self.tiers, top_level=self.top_level)
        # FR-007; `None` writes no last-change file. A destination outside Sync gets a file that lists
        # the changed fields of each update with no author and no time (spec 036, T031).
        last_changes = destination_last_changes(
            self.destination, outside_sync=registered_destination_snapshot(self.config) is not None
        )
        operations = []
        for diff in diffs:
            operations.extend(
                operations_from_diff(
                    diff,
                    config=self.config,
                    tier_of=resolve_tier,
                    source_adapter=self.source,
                    destination_adapter=self.destination,
                    last_changes=last_changes,
                )
            )

        # FR-015: deletes are derived only where the destination side holds a complete
        # picture, and the manifest records which of the two happened. A source hydrated
        # from a prior snapshot plus changed-since rows still holds objects deleted at the
        # source, so the source must also be fully extracted before deletes count as computed.
        # A destination read warm counts when every warm kind ran the id-only read (spec 038,
        # FR-017): its store then holds exactly the nodes that exist now.
        deletes_computed = self._side_full_extract.get("A", False) and (
            self._side_full_extract.get("B", False) or self._side_presence_complete.get("B", False)
        )
        operations.extend(
            derive_deletes(
                kinds=list(self.top_level),
                source_adapter=self.source,
                destination_adapter=self.destination,
                config=self.config,
                tier_of=resolve_tier,
                destination_full_extract=deletes_computed,
                builtin_node_ids=destination_builtin_node_ids(self.destination),  # spec 019 FR-001
            )
        )
        identity_groups = warn_missing_convergence_key(
            destination=self.destination, operations=operations, source_adapter=self.source, config=self.config
        )
        # Spec 007 research R3: find every problem, then leave out the records that have one and
        # the records that depend on them, before anything is written. The report and the
        # selected operations are the plan; no store and no derived operation is changed.
        # Comparing ends here and checking the plan starts (spec 019, research R10). A part
        # that raises is not reported as ended, so it stays the running part (FR-016).
        self._notify_plan_step("comparing", ended=True)
        self._notify_plan_step("checking", ended=False)
        result = run_problem_pass(
            source=self.source,
            destination=self.destination,
            operations=operations,
            config=self.config,
            identity_groups=identity_groups,
            dropdown_choices=planned_dropdown_choices(self.config),
        )
        operations = result.operations
        # The last changes are those of the fields the selected updates change, read now that
        # the updates are known, rather than with every node of the full read (spec 007 FR-007).
        read_destination_last_changes(self.destination, operations, last_changes)
        self._notify_plan_step("checking", ended=True)
        action_counts: dict[str, int] = dict.fromkeys(ACTIONS, 0)
        for operation in operations:
            action_counts[operation.action] += 1

        if not self.run_dir or not self.run_id:
            logger.debug("Plan artifact: skipped after the problem pass, this run has no run_dir/run_id")
            return None

        destination_binding = getattr(self.destination, "destination_binding", None)
        if destination_binding is None and registered_destination_snapshot(self.config) is not None:
            # A destination outside Sync must name the destination the plan is applied to, which
            # the plan checksum covers (spec 036, FR-004). Refused before anything is saved.
            name = self.config.destination.name
            msg = (
                f"The destination adapter {name!r} gives no destination_binding, so the plan cannot record "
                "which destination it is applied to. No plan was saved."
            )
            raise PlanVerificationError(
                msg,
                next_action=f"Use a version of the adapter {name!r} that sets destination_binding, then run `plan` again.",
            )

        self._notify_plan_step("saving", ended=False)
        manifest = write_artifact(
            run_dir=self.run_dir,
            run_id=self.run_id,
            config_version=default_config_version(self.config),
            source_snapshot=[SourceSnapshotRecord(**record) for record in source_snapshot_records(self.run_dir)],
            deletes_computed=deletes_computed,
            operations=operations,
            # The resolved destination identity, when the adapter captured one; `None`
            # writes the manifest shape older plans carry.
            destination_binding=destination_binding,
            configuration_binding=self.configuration_binding,
            schema_fingerprint=self.schema_fingerprint,
            lineage=destination_lineage_record(self.destination),
            last_changes=None if last_changes is None else selected_last_changes(last_changes.records, operations),
            metadata_read=last_changes is not None and last_changes.metadata_read,
            report=result.report,
            dropdown_values_checked=result.dropdown_values_checked,
        )
        # The engine's part of saving ends here; the Sync service worker's observer keeps the
        # part open until the plan is published (research R10).
        self._notify_plan_step("saving", ended=True)
        logger.info(
            "Plan artifact: wrote %d operation(s) to %s (deletes computed: %s)",
            manifest.operations_count,
            self.run_dir / "plan",
            deletes_computed,
        )
        self._last_plan_action_counts = action_counts
        return manifest, action_counts

    def _apply_config_version(self, supplied: str | None) -> str:
        """The configuration version the apply compares the artifact's against (FR-011, AD013).

        Recomputed by the default rule from the parsed configuration on the CLI path, or
        taken **verbatim** — validated as non-empty printable ASCII, never parsed — when an
        in-process caller supplies one. A caller with neither is asking for a comparison
        that cannot be made, so it is refused here rather than silently skipped.
        """
        if self.config is not None:
            return resolve_config_version(self.config, supplied)
        if supplied is None:
            msg = (
                "Potenda.apply_plan needs a configuration version to compare the plan artifact "
                "against: construct Potenda with a parsed configuration, or pass `config_version`."
            )
            raise ValueError(msg)
        return validate_config_version(supplied)

    def apply_plan(  # pylint: disable=too-many-statements,too-many-branches  # one sequential gate-then-write flow; splitting would hide the order
        self,
        *,
        ownership: WriteOwnership,
        config_version: str | None = None,
        artifact: RawPlanArtifact | None = None,
        expected_checksum: str | None = None,
        confirm_left_out: bool = False,
        progress: ApplyProgressObserver | None = None,
        start_after: int | None = None,
        resume: bool = False,
    ) -> ApplyRecord:
        """Apply this run's saved plan artifact to the destination, and return what it did.

        Neither side is loaded, nothing is re-compared and nothing is re-derived: the stored
        operations are executed in **stored order**, exactly as recorded (FR-012, SC-001).

        The step order is load-bearing: **read once, verify those bytes, then parse them.**
        FR-019's `plan/`-directory verdict is settled first, on its own. The artifact is then
        read from disk exactly once — or supplied by a caller that has already read it, so a
        caller with its own pre-apply check answers it about these bytes rather than a second
        read — and verification, the checksum comparison, parsing and the loop below all
        consume that one `RawPlanArtifact`, so the bytes verified and reviewed are the bytes
        applied (DBR-006, DBA-004). Verification is one gate over those raw bytes, the write-surface check
        included, and it **precedes** the parse: FR-009 requires the format-version gate to
        report that the remaining checks were not evaluated, and a co-occurring tear to be
        reported alongside every other failure, neither of which survives the parser's
        single-condition refusal. The parse still precedes the loop, so an unrecognized
        `action` is refused before any destination write (FR-017, AD055).

        A recorded `delete` is **collected, never dispatched**: a delete-bearing plan ends
        `applied` with the skipped identifiers, their count, and one `WARNING` naming that
        count — pinned at that level because `--quiet` floors the package logger there
        (FR-016, FR-017, AD055, AD089).

        A destination with grouped writes (`GroupedWriteDestination`, spec 039) is applied in
        groups at every limit (`grouped_apply.apply_in_groups`); any other destination one
        operation at a time (`_apply_one_at_a_time`). Both return the same record and raise the
        same errors.

        This method **writes no run file** (AD069). It returns the record; the CLI is the
        single writer and merges `as_summary_keys()` into `run_file.summary` before saving.

        Args:
            ownership: The write-ownership boundary this apply dispatches through. It is
                proven immediately before every operation the loop dispatches and once
                after the last one, so a hold lost mid-apply stops the next write instead
                of being discovered afterwards. It is required and has no default: an
                apply that could run without one would run without one.
            config_version: The comparison value for the configuration-version check,
                compared for equality and never parsed. `None` recomputes it from the
                parsed configuration by the default rule (FR-011, AD013).
            artifact: The plan artifact's bytes, when the caller has already read them.
                `None` reads them here. Either way it is read once per apply.
            expected_checksum: The reviewed plan checksum the artifact must hash to. The
                **authoritative** answer to `--expected-checksum`, because it is given about
                the bytes this call applies; a caller's earlier check is a fast path, not a
                substitute. `None` asks for no checksum comparison at all.
            confirm_left_out: The person confirmed that they reviewed the records the plan
                leaves out. Required when the plan's report leaves out any record, and
                ignored otherwise (spec 007 FR-010, FR-011).
            progress: Receives each committed operation, each finished kind and the stop of
                this apply, and is asked before every dispatch whether the apply must stop
                (spec 016, research R3, R4). `committed` is called only after the destination
                call returned and the operation was recorded as applied, so a saved position
                never runs ahead of a commit (FR-002). `None` reports nothing.
            start_after: For a resume, the position in stored order of the last operation an
                earlier execution committed. Operations at that position or before it are
                neither dispatched nor recorded by this apply, recorded deletes included;
                every pre-write check still runs on the whole plan first (research R6).
                `None` applies the plan from its first operation.
            resume: The apply is the service's resume stage (spec 039, research R10). A grouped
                destination then checks each create against the destination before it sends it.
                Not derived from `start_after`: a resume whose stopped execution saved no
                position starts at the first operation and still checks.

        Returns:
            The `ApplyRecord`: the ordered applied identifiers (whose final element is
            FR-025's last-applied pointer), the skipped deletes in stored order, and their
            count. A completed apply records `failed_operation` as `None`.

        Raises:
            ValueError: this run has no `run_dir`, no configuration version can be formed, or
                `start_after` is not a position in the plan; nothing was written.
            PlanFormatV1Error: this run holds no `plan/` directory (FR-019).
            PlanVerificationError: a pre-apply check failed, or the artifact does not hash to
                `expected_checksum`; nothing was written.
            PlanArtifactTornError: an operations record fails validation for a reason the
                line count cannot see (FR-010).
            UnsupportedOperationActionError: an operation's `action` is outside `ACTIONS`.
            PlanFormatApplyUnsupportedError: the plan's format is 2 or 3; nothing was written.
            LeftOutConfirmationRequiredError: the plan leaves out records and
                `confirm_left_out` is false; nothing was written.
            ApplyProgressLostError: `progress.should_stop()` returned true before a dispatch,
                carrying the partial record; the operation it stopped at was not written.
            OperationApplyFailedError: an operation failed inside the operational boundary
                (`OPERATIONAL_APPLY_FAILURES`, and `EXTERNAL_DESTINATION_HTTP_FAILURES` for a
                destination other than Infrahub), carrying the partial record.
            ApplyRecordInvariantError: a completed apply's record does not account for every
                operation in the plan (AD062). Carries the record it is complaining about.
            BaseException: anything outside that boundary — an interrupt, or a defect such as
                a `TypeError` from an SDK shape change — propagates **unchanged** with the
                partial record attached as `apply_record`.
        """
        from infrahub_sync.plan.reader import read_plan_artifact_bytes, require_plan_directory

        if not self.run_dir:
            msg = "Potenda.apply_plan requires run_dir to be set."
            raise ValueError(msg)
        run_id = self.run_id or self.run_dir.name
        comparison_version = self._apply_config_version(config_version)

        # FR-019's verdict first, and on its own: a run that never reached the writer holds
        # the pre-existing row format, which is a different condition with a different remedy
        # from an artifact whose manifest the gate below cannot parse. The CLI already reaches
        # this before it constructs anything (AD026); an in-process caller reaches it here.
        require_plan_directory(self.run_dir)

        # The one read — the caller's, when it has already read the artifact for a check of its
        # own. Verification, the checksum comparison, parsing and the loop below all consume this
        # object, so the bytes verified and reviewed are the bytes applied and nothing re-reads
        # the disk between the gate and the writes (DBR-006, DBA-004).
        raw = read_plan_artifact_bytes(self.run_dir) if artifact is None else artifact

        # The whole pre-write gate, on those bytes. `verify` runs the same function and stops
        # here, so the two cannot disagree about whether a plan would apply (SC-004).
        loaded = self.check_plan(
            run_id=run_id, config_version=comparison_version, artifact=raw, expected_checksum=expected_checksum
        ).loaded
        # The gate evaluated the write-surface check, so passing it proves the surface is
        # present — the cast narrows for the type checker; it is not a second gate.
        destination = cast("PlannedWriteDestination", self.destination)
        # The configured destination adapter decides which write errors are a failed operation.
        destination_name = _configured_destination(self.config)

        # The person's confirmation of the records the plan leaves out. Checked after
        # `check_plan`, not inside it: `verify` takes no confirmation, so it does not run this
        # check. The Sync API checks this too, and a direct caller of this method cannot skip
        # it; refused before the first dispatch, so nothing is written.
        _require_left_out_confirmation(loaded.manifest, run_id=run_id, confirm_left_out=confirm_left_out)

        # One memo for the whole apply, discarded with it — the same lifetime as the run. The
        # destination supplies it, so the engine builds a resolver for a destination it does
        # not have to name (AD086).
        peers = destination.new_peer_resolver()

        operations = loaded.operations
        # Read from the plan for the failure record of a stopped apply (spec 007 FR-014).
        operations_total = len(operations)
        if start_after is not None and not 0 <= start_after < operations_total:
            msg = (
                f"Cannot resume the apply of run {run_id!r} after position {start_after}: the plan holds "
                f"{operations_total} operation(s), at positions 0 to {operations_total - 1}."
            )
            raise ValueError(msg)
        # A resume starts after the last operation an earlier execution committed; the
        # operations before it belong to that execution's record, not to this one (R6).
        first = 0 if start_after is None else start_after + 1
        # The run's counts, not this execution's: an apply that returns has accounted for the
        # whole plan, the operations before `start_after` through the executions that committed
        # them, so a resume reports the counts an apply that was never interrupted reports (R6).
        self._last_applied_plan_action_counts = {
            action: sum(operation.action == action for operation in operations) for action in ACTIONS
        }
        # The creates and updates the run committed before this execution: every one at or
        # before `start_after`, because a saved position never points past an operation that was
        # not committed (FR-002). A recorded delete is never written, so it is not counted. An
        # earlier execution that stopped may have written more after its marker; this execution
        # writes those again and counts them once, as its own.
        written_before = sum(operation.action != "delete" for operation in operations[:first])

        if isinstance(destination, GroupedWriteDestination):
            # Spec 039 (FR-023): a destination with grouped writes is always applied in groups, at
            # every limit; with limits 1 and 1 each group holds one operation, so the resume's
            # check of its creates runs at every setting.
            from functools import partial

            from infrahub_sync.potenda.grouped_apply import ApplyHooks, apply_in_groups

            completed = apply_in_groups(
                destination=destination,
                operations=operations,
                first=first,
                peers=peers,
                ownership=ownership,
                run_id=run_id,
                written_before=written_before,
                hooks=ApplyHooks(
                    operational=_operational_apply_failures(destination_name),
                    report=partial(_report_progress, progress),
                    summarize=partial(_operational_failure_summary, destination=destination_name),
                    describe=partial(_grouped_failure_text, destination=destination_name),
                ),
                resume=resume,
            )
        else:
            completed = self._apply_one_at_a_time(
                destination=destination,
                operations=operations,
                first=first,
                peers=peers,
                ownership=ownership,
                progress=progress,
                run_id=run_id,
                written_before=written_before,
                destination_name=destination_name,
            )
        applied = list(completed.applied_operations)
        skipped_deletes = list(completed.skipped_delete_operations)

        # The closing proof, before anything may record this apply as complete: a hold
        # lost after the last operation means nobody can say the destination was left as
        # the plan describes, so it must not become a success.
        try:
            ownership.after_final_operation()
        except BaseException as exc:
            exc.apply_record = completed  # ty: ignore[unresolved-attribute]
            raise

        # AFTER the loop and off the rejection path (AD069): a partial apply breaks both
        # clauses by construction, so checking unconditionally would replace a clear
        # destination-rejection message with an invariant error, and checking inside the
        # loop would fail on the first iteration.
        # A resume accounts only for the operations after `start_after`; the ones before it are
        # in the record of the execution that reached them (R6).
        planned_ids = {operation.operation_id for operation in operations[first:]}
        recorded_ids = set(applied) | set(skipped_deletes)
        expected_count = loaded.manifest.operations_count - first
        if recorded_ids != planned_ids or len(applied) + len(skipped_deletes) != expected_count:
            msg = (
                f"The apply of run {run_id!r} completed but its record does not account for the plan: "
                f"{len(applied)} applied and {len(skipped_deletes)} delete(s) skipped against "
                f"{expected_count} recorded operation(s) to apply; "
                f"{sorted(planned_ids - recorded_ids)} are in neither set and "
                f"{sorted(recorded_ids - planned_ids)} are in no plan."
            )
            # The **real** record travels with it: every non-delete operation above was
            # written before this check ran, so an empty one would misreport a fully applied
            # run as having applied nothing.
            raise ApplyRecordInvariantError(msg, apply_record=completed)

        if skipped_deletes:
            logger.warning(
                "Apply of run %s: %d recorded delete operation(s) were not executed. Applying deletes "
                "is not supported; their identifiers are recorded on the run under "
                "'skipped_delete_operations'.",
                run_id,
                len(skipped_deletes),
            )

        return completed

    def _apply_one_at_a_time(  # pylint: disable=too-many-arguments  # one keyword per input of the loop
        self,
        *,
        destination: PlannedWriteDestination,
        operations: Sequence[PlannedOperation],
        first: int,
        peers: PeerResolver,
        ownership: WriteOwnership,
        progress: ApplyProgressObserver | None,
        run_id: str,
        written_before: int,
        destination_name: str | None,
    ) -> ApplyRecord:
        """Apply the operations from `first` one at a time, for a destination without grouped writes.

        The loop of `apply_plan` before spec 039, unchanged: see `apply_plan` for the rules it keeps.
        Returns the record of a completed loop; raises as `apply_plan` documents.
        """
        operations_total = len(operations)
        applied: list[str] = []
        skipped_deletes: list[str] = []
        for index in range(first, operations_total):
            operation = operations[index]
            if operation.action == "delete":
                skipped_deletes.append(operation.operation_id)
            else:
                # Asked before the ownership proof, so the proof stays immediately before the
                # dispatch it authorizes. Progress that can no longer be saved stops the next
                # write rather than letting the apply run on without a resumable position (R4).
                if _report_progress(progress, methodcaller("should_stop")):
                    _report_progress(progress, methodcaller("stopped", index))
                    msg = (
                        f"The apply of run {run_id!r} stopped before operation {operation.operation_id!r} "
                        f"because its progress could not be saved. The {len(applied)} operation(s) applied "
                        "before it stay written, and the operation it stopped at was not written."
                    )
                    raise ApplyProgressLostError(
                        msg,
                        apply_record=ApplyRecord(
                            applied_operations=tuple(applied),
                            skipped_delete_operations=tuple(skipped_deletes),
                            operations_total=operations_total,
                            operations_written=written_before + len(applied),
                        ),
                    )
                try:
                    ownership.before_operation()
                except BaseException as exc:
                    # A lost hold dispatched nothing, so this operation is named in neither
                    # set and is **not** recorded as possibly half-written.
                    # The suppression is not masking a defect — no annotation can declare an
                    # attribute on an exception type this module does not own.
                    exc.apply_record = ApplyRecord(  # ty: ignore[unresolved-attribute]
                        applied_operations=tuple(applied),
                        skipped_delete_operations=tuple(skipped_deletes),
                        operations_total=operations_total,
                        operations_written=written_before + len(applied),
                    )
                    _report_progress(progress, methodcaller("stopped", index))
                    raise
                try:
                    destination.apply_planned_operation(operation=operation, peers=peers)
                except BaseException as exc:
                    # The partial record travels on the error so the CLI can merge what was
                    # written before it records `failed` (AD069). Re-raising bare would lose it.
                    partial = ApplyRecord(
                        applied_operations=tuple(applied),
                        skipped_delete_operations=tuple(skipped_deletes),
                        # Named on the record because a mutation can commit remotely before its
                        # response or transport fails, so this operation may have changed the
                        # destination while belonging to neither recorded set.
                        failed_operation=operation.operation_id,
                        # Carried up from the refusal itself: only the write surface knows
                        # whether it got as far as a mutation. `None` for anything that does not
                        # say, which is the unchanged "may have written" reading (S6).
                        failed_operation_wrote=getattr(exc, "wrote", None),
                        operations_total=operations_total,
                        operations_written=written_before + len(applied),
                        failed_operation_detail={
                            "action": operation.action,
                            "kind": operation.kind,
                            "identity": dict(operation.identity),
                        },
                    )
                    # Never `committed`: the call raised, so this operation is not known to be
                    # written, and a saved position must not claim it (FR-002).
                    _report_progress(progress, methodcaller("stopped", index))
                    if not isinstance(exc, _operational_apply_failures(destination_name)):
                        # An interrupt or a defect: it propagates as itself, with its own
                        # traceback, carrying the record so what was written stays readable from
                        # the run (AD062). See `OPERATIONAL_APPLY_FAILURES` for the boundary.
                        # The suppression is not masking a defect — no annotation can declare an
                        # attribute on an exception type this module does not own.
                        exc.apply_record = partial  # ty: ignore[unresolved-attribute]
                        raise
                    reach, next_action = _failure_reach_and_remedy(exc, record=partial)
                    summary = _operational_failure_summary(exc, destination=destination_name)
                    msg = (
                        f"Applying operation {operation.operation_id!r} of run {run_id!r} to the destination "
                        f"failed with {summary}. The {len(applied)} operation(s) "
                        f"applied before it stay written, and {reach}."
                    )
                    raise OperationApplyFailedError(msg, apply_record=partial, next_action=next_action) from exc
                applied.append(operation.operation_id)
                # Only now, after the destination call returned and the record holds it (FR-002).
                _report_progress(progress, methodcaller("committed", index, operation))
            if index + 1 == operations_total or operations[index + 1].kind != operation.kind:
                _report_progress(progress, methodcaller("kind_finished", index))

        completed = ApplyRecord(
            applied_operations=tuple(applied),
            skipped_delete_operations=tuple(skipped_deletes),
            operations_written=written_before + len(applied),
        )
        return completed

    def check_plan(
        self,
        *,
        run_id: str,
        config_version: str | None,
        artifact: RawPlanArtifact,
        expected_checksum: str | None = None,
    ) -> PlanCheck:
        """Run the pre-write gate on `artifact`; return the parsed plan and the checks that passed.

        The gate `apply_plan` runs before its first write, and nothing after it: no ownership
        is proven and no destination write method is called, so `verify` runs it to learn
        whether the plan would apply now. The checks read the destination (its lineage, and
        for Infrahub its schema) but never write to it.

        `expected_checksum=None` skips only the checksum comparison. Every other check runs.
        A check that does not apply to this destination — the planned-field check outside
        Infrahub, the lineage check for a destination that records no lineage — is skipped
        and not reported as passed.

        Raises:
            ValueError: no configuration version can be formed.
            PlanVerificationError: a check failed; `checks` on the error names it.
            PlanFormatApplyUnsupportedError: the plan's format can be reviewed but not applied.
            PlanArtifactTornError: an operations record fails validation.
            UnsupportedOperationActionError: an operation's `action` is outside `ACTIONS`.
            ReviewedPayloadFieldMissingError: the destination schema lacks a planned field.
            PlanLineageMissingError: the plan records no import account (lineage).
            ImportAccountMismatchError: the import account differs from the plan's (lineage).
            NamedLineageNodeNotFoundError: a named lineage node does not exist (lineage).
        """
        from infrahub_sync.plan.reader import parse_plan_artifact
        from infrahub_sync.plan.review import expected_checksum_refusal
        from infrahub_sync.plan.verify import verify_plan

        comparison_version = self._apply_config_version(config_version)
        raw = artifact
        destination = self.destination
        # FR-023's write-surface check joins the same pre-write gate as the five verification
        # checks, so one attempt tells the operator everything that is wrong (AD036). The
        # adapter's **name** goes in, not a boolean, because the failure it drives names the
        # adapter (AD058). On what the protocol check does and does not verify, see
        # `infrahub_sync.plan.write_surface`.
        failures = verify_plan(
            artifact=raw,
            run_id=run_id,
            config_version=comparison_version,
            write_surface_missing_on=(
                None if isinstance(destination, PlannedWriteDestination) else type(destination).__name__
            ),
        )
        if failures:
            raise _plan_refusal(failures, run_id=run_id)

        # The checksum the operator reviewed, compared with the bytes above and therefore the bytes
        # applied. **After** the gate so FR-009's evaluate-all disclosure still reaches an operator
        # whose artifact is torn as well as not the reviewed one, and **before** the parse and the
        # loop so a plan that is not the reviewed one is refused with nothing written. A caller's earlier check
        # is a fast path that spares building a destination; this one is what decides.
        if expected_checksum is not None:
            refusal = expected_checksum_refusal(
                artifact=raw, run_id=run_id, expected=expected_checksum, destination_contacted=True
            )
            if refusal is not None:
                raise PlanVerificationError(refusal.reason, next_action=refusal.next_action)

        # The gate evaluated the write-surface check, so an empty failure list proves the
        # surface is present — the cast narrows for the type checker; it is not a second gate.
        destination = cast("PlannedWriteDestination", destination)

        # Parse after the gate and before the loop — the same bytes the gate verified.
        # Everything the gate can see is already reported; what remains for the parser is
        # per-record validity — an unrecognized `action` above all — which is still refused
        # before the first destination write.
        # `last_changes.jsonl` is display-only: the gate above checked it, and apply never reads it.
        loaded = parse_plan_artifact(raw, run_id=run_id, parse_last_changes=False)

        # Readable and reviewable, but not applyable. Refused after the artifact has been
        # read, before `ownership.before_operation` and therefore before the first dispatch,
        # so the destination is provably untouched.
        _require_applyable_format(loaded.manifest, run_id=run_id)
        checks: list[PreWriteCheck] = [
            "run_binding",
            "plan_checksum",
            "source_snapshot",
            "config_version",
            "format_version",
            "write_surface",
        ]

        # The registered service has a schema fingerprint guard, but direct Python apply
        # callers need the same no-write guarantee for reviewed Infrahub payload fields.
        # Check the entire artifact before dispatching its first operation.
        if _validate_infrahub_plan_payload(destination, loaded.operations, run_id=run_id):
            checks.append("planned_fields")

        # Resolved again before the first write, never reused; compared with the plan's (FR-012).
        resolve_destination_lineage(destination, saved_plan=loaded.manifest)
        if isinstance(destination, LineageResolvingDestination):
            checks.append("lineage")
        return PlanCheck(loaded=loaded, checks=ordered_checks(checks))

    def persist_cursors_for_run(self, *, side: str) -> None:
        """Persist source-guaranteed bounds captured before a successful side load.

        Snapshot timestamps, including those of empty resources, do not establish
        a safe changed-since bound. Callers still own the successful-run lifecycle.
        """
        if not self.run_dir:
            return
        from infrahub_sync.cache.incremental import persist_cursors

        cursors = {
            resource: cursor
            for resource, cursor in self._side_cursors.get(side, {}).items()
            if (self.run_dir / side / f"{resource}.parquet").exists()
        }
        if cursors:
            persist_cursors(self.run_dir / "cursors.json", side=side, cursors=cursors)
