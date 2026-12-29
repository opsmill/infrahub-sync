"""Separate Prefect flow for API-created durable Sync runs."""

# pylint: disable=too-many-lines  # one module owns the worker's claim, stage execution and run reporting

# Deliberately no ``from __future__ import annotations``. Prefect parameter
# validation must receive the concrete Literal at runtime; the direct Prefect
# flow (``infrahub_sync/orchestration/flow.py``) documents the affected
# Prefect/Pydantic versions.

import logging
import os
import re
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import gettempdir
from typing import TYPE_CHECKING, Any, Literal, NoReturn
from uuid import UUID

import httpx
import structlog
from infrahub_sdk.exceptions import Error as InfrahubSdkError
from prefect import flow, get_run_logger
from prefect.artifacts import create_markdown_artifact
from prefect.client.orchestration import get_client
from prefect.client.schemas.objects import WorkerStatus
from prefect.client.schemas.responses import SetStateStatus
from prefect.exceptions import MissingContextError, ObjectNotFound, Pause
from prefect.runtime import flow_run as current_flow_run
from prefect.states import AwaitingRetry, Completed, Failed, State
from pydantic_core import to_json

from infrahub_sync.adapter_files.declaration import SYNC_ADAPTER_NAMES, AdapterDeclaration, AdapterDeclarationError
from infrahub_sync.adapter_files.loading import (
    AdapterLoadError,
    AdapterLoadSettings,
    AdapterLoadStepError,
    LoadedAdapter,
    load_destination_adapter,
    load_registered_adapter,
    release_loaded_adapters,
)
from infrahub_sync.client.models import RECOVERY_NEXT_ACTIONS, RecoveryAction
from infrahub_sync.configuration import (
    RemovedCredentialFormatError,
    SyncConfiguration,
    SyncConfigurationParseError,
    parse_stored_sync_configuration,
)
from infrahub_sync.configuration.capabilities import (
    PACKAGED_DECLARATIONS,
    DeclarationSource,
    DestinationSchemaReadError,
    ListedDeclarationSource,
    destination_token,
)
from infrahub_sync.configuration.credential_admission import (
    CREDENTIAL_BLOCKS,
    STAGE_CREDENTIAL_BLOCKS,
    named_credentials,
)
from infrahub_sync.configuration.credentials import CredentialConfigurationError
from infrahub_sync.configuration.removed_credential_format import CREDENTIAL_FORMAT_REMOVED_REASON
from infrahub_sync.configuration.runtime import (
    destination_branch,
    effective_destination_branch,
    resolve_runtime_instance,
)
from infrahub_sync.configuration.storage import (
    UNSUPPORTED_STORE_MESSAGE,
    UNSUPPORTED_STORE_REASON,
    UnsupportedSyncStoreError,
)
from infrahub_sync.execution import (
    ACTION_KEYS,
    RunResult,
    collect_secret_values,
    execute_run,
    merge_secret_values,
    redact,
    redaction_scope,
    sanitize_exception_chain,
)
from infrahub_sync.orchestration.flow import RunLogger, remote_log_bridge
from infrahub_sync.plan.config_version import resolve_config_version
from infrahub_sync.plan.destination_check import (
    DestinationNodeReader,
    DestinationReadError,
    reported_operations,
    verification_report,
)
from infrahub_sync.plan.errors import PlanSchemaChangedError, PlanVerificationError, failed_checks
from infrahub_sync.plan.models import (
    ApplyRecord,
    CheckName,
    PlanManifest,
    PlannedOperation,
    PreWriteCheck,
    ordered_checks,
)
from infrahub_sync.plan.ownership import ProvenWriteOwnership, WriteDispatchTracker
from infrahub_sync.plan.reader import parse_plan_artifact, read_plan_artifact_bytes
from infrahub_sync.plan.review import SavedPlan, resolve_run_directory
from infrahub_sync.plan.verify import (
    RE_PLAN_NEXT_ACTION,
    UNSUPPORTED_FORMAT_NEXT_ACTION,
    failure_guidance,
    verify_plan,
)
from infrahub_sync.product_store import (
    WRITE_PURPOSES,
    AuditEvent,
    BaselineWriteback,
    BranchReviewKept,
    BranchReviewOutcome,
    DuplicateRunError,
    EventDetails,
    ExecutionFinishWriteback,
    ExecutionMergeWriteback,
    ExecutionWriteback,
    ProductProjection,
    ProductRun,
    ProductStoreProviderError,
    ScheduleBranch,
    ScheduleRecord,
    run_apply_progress,
)
from infrahub_sync.product_store.adapter_versions import (
    RegistryDeclarationSource,
    active_adapter_version,
    declaration_of,
    declarations_of_configuration,
)
from infrahub_sync.product_store.claim_proof import current_claim_proof, worker_claim_scope
from infrahub_sync.product_store.models import BranchReviewKeptCause
from infrahub_sync.product_store.run_adapter_uses import DESTINATION_ROLE
from infrahub_sync.runtime_schema import (
    STAGE_RUNTIME_MODEL_SCOPE,
    RegisteredDestinationClasses,
    RegisteredSourceClasses,
    RuntimeModelPlan,
    RuntimeModelScope,
    build_runtime_model_plan,
)
from infrahub_sync.runtime_schema import worker as runtime_schema_worker
from infrahub_sync.runtime_schema.errors import RuntimeSchemaError
from infrahub_sync.utils import PlanApplier

from . import branch_review as review_ops
from .apply_guard import (
    HOLDER_LOOKUP_TIMEOUT_SECONDS,
    MAX_DEADLINE_SECONDS,
    ApplyGuard,
    ApplyGuardContentionError,
    hold_apply_guard,
)
from .apply_progress import StoreApplyProgressObserver
from .checkpoints import (
    CheckpointUnavailableError,
    publish_final_checkpoint,
    publish_plan_checkpoint,
    rehydrate_plan_checkpoint,
)
from .credential_client import (
    CredentialUnavailableError,
    ProposedChangeStatesUnreadableError,
    ReleasedBlock,
    read_schedule_proposed_change_states,
    release_run_credentials,
)
from .destination_check_job import DestinationCheckFailedError, run_destination_check
from .events import (
    SCHEDULE_PROPOSED_CHANGE_FAILED,
    SCHEDULE_PROPOSED_CHANGE_KEPT,
    SCHEDULE_PROPOSED_CHANGE_OPENED,
    SCHEDULE_PROPOSED_CHANGE_REPLACED,
    run_event,
    schedule_event,
    stage_result_type,
)
from .failure_cause import (
    APPLY_DESTINATION_ADAPTER,
    FAILURE_RECORD_KEYS,
    adapter_load_details,
    apply_progress,
    failed_operations_evidence,
    failure_class,
    failure_record,
    operator_cause,
    resumable_next_action,
)
from .liveness import LivenessPolicy
from .models import PlanResource
from .orchestration import SERVICE_FLOW_NAME, run_name
from .plan_step import StorePlanStepObserver
from .read_progress import StoreSideReadObserver, record_waiting
from .resume_view import earlier_last_sent_position, uncertain_positions
from .run_artifact import publish_run_artifact
from .schedule_admission import EarlierProposedChangesUnreadableError, admit_scheduled_start
from .scratch import StageScratch, stage_scratch
from .service import PLAN_ARTIFACT_ID, PLAN_REPORT_KEY
from .settings import (
    CredentialSettingsError,
)
from .storage import service_guard_secrets, service_guard_session, service_product_projection
from .worker_install import adapter_load_settings, with_stored_source_install

if TYPE_CHECKING:
    from infrahub_sync.product_store.destination_checks import CheckFailure

logger = structlog.get_logger(__name__)
_REGISTERED_VERSION_UNAVAILABLE = "registered configuration version is unavailable"
_REGISTERED_VERSION_INVALID = "registered configuration version is invalid"
_REGISTERED_CHECKSUM_MISMATCH = "registered configuration checksum does not match run binding"
_REGISTERED_PLAN_BINDING_MISMATCH = "registered saved plan binding does not match run binding"
_REGISTERED_PLAN_VERIFICATION_FAILED = "registered saved plan verification failed"
_STAGE_CREDENTIALS_REQUIRED = "the stage of a configuration that names a stored credential needs its execution"
# The failure class of a read that needs a stored credential before the run exists: see
# `_destination_settings`.
_CREDENTIAL_UNAVAILABLE = "credential_unavailable"
# The cause of a start whose answer of the Sync API lacks the state of an earlier proposed change.
_STATES_INCOMPLETE = "proposed-change-states-incomplete"
# The outcome of a `sync` that stopped after a plan that leaves out records (spec 007 FR-012).
LEFT_OUT_STOP_OUTCOME = "left-out-review-required"
# How long a start that waits under the `queue` policy waits before its flow run checks again
# whether a run of the configuration is in progress (spec 021, research R7).
QUEUED_START_RECHECK_SECONDS = 60
# How long a start whose destination does not answer yet waits before its flow run reads the
# destination again (spec 021, FR-035).
DESTINATION_RECHECK_SECONDS = 60
# The schema read reasons of a destination that does not answer yet: no connection, a server
# error or no answer in time. A refused token or a missing branch does not wait.
_NOT_READY_REASONS = frozenset({"timeout", "unreachable"})
_REGISTERED_PLAN_CHECKSUM_MISMATCH = "registered saved plan checksum does not match the reviewed expected_checksum"
_WORKER_BINDING_PARAMETERS_INVALID = "service worker configuration binding parameters must all be present"
# The one refusal of a run that names no registered configuration, whichever stage it asks for
# and whether the worker parameters or the stored run lack the binding.
_RUN_BINDING_REQUIRED = (
    "the Sync service worker runs only a run with a complete registered configuration binding, and this run has none"
)
_WORKER_EXECUTION_REFUSED = "service worker execution claim was refused"
# Fixed text with the run ID as its only value, so the refusal echoes nothing else.
_WORKER_EXECUTION_REFUSED_GUIDANCE = (
    "this Prefect flow run is not an execution the Sync API submitted for run {run_id} and is waiting for. "
    "A Prefect Retry, a run started by hand from the deployment, and an execution whose admission expired "
    "are refused. Nothing was read or written. A Sync run is not replayed from Prefect: check it with "
    "`infrahub-sync runs show {run_id}`, then start a new run with `infrahub-sync plan` or "
    "`infrahub-sync sync`, or apply a reviewed plan with "
    "`infrahub-sync apply {run_id} --expected-checksum <checksum>`."
)
# The form of a product run ID (`ProductRun.run_id`). A Prefect run started by hand can pass any
# text as `run_id`, so the refusal names only an ID of this form and a placeholder otherwise.
_RUN_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_UNNAMED_RUN_ID = "<run-id>"
_WORKER_EXECUTION_ID_INVALID = "service worker execution identity is invalid"
_WORKER_EXECUTION_IDENTITY_UNAVAILABLE = "service worker execution identity is unavailable"
_WORKER_EXECUTION_WRITEBACK_REFUSED = "service worker execution writeback was refused"
_WORKER_PAGE_SIZE = 200
# A registered run takes its source classes from its adapter file, or from the Sync package for
# the Infrahub adapter, and reads no generated code, so its runtime instance names no
# generated-code root. Empty is the value
# `import_adapter` already reads as "there is no such root", not a placeholder path.
_NO_CONFIGURATION_DIRECTORY = ""
# The declarations that this module gives to each reader of adapter facts: the ones stored in the
# Sync package. This module is an entry point, so it names the source; no reader names one.
_DECLARATIONS = PACKAGED_DECLARATIONS
# The stages the managed write scope covers. A read stage has nothing to be uncertain
# about, so it keeps its own deliberate handling where the two differ.
_WRITE_STAGES = ("apply", "sync", "resume")
# The stages that apply a saved plan the run already holds, without planning: an apply, and a
# resume of an interrupted one from the run's saved position (spec 016, FR-010). The resume of
# an interrupted `sync` is the same stage: the `sync` saved its plan and checksum before its
# apply part, so the resume never plans again or reads the source (FR-017, research R9).
_SAVED_PLAN_WRITE_STAGES = ("apply", "resume")
# The stages that use the plan of an earlier stage of the run, so they load the destination adapter
# version that the plan recorded, not the active one (spec 031, T281).
_RECORDED_DESTINATION_STAGES = ("apply", "resume", "verify")
# Every stage the service worker runs. A `resume` applies the rest of an interrupted run's
# saved plan (spec 016).
ServiceStage = Literal["plan", "verify", "apply", "sync", "resume"]
# The stage of a destination check job, which is not a run (spec 036, FR-022).
DestinationCheckStage = Literal["destination-check"]


class RegisteredPlanVerificationError(PlanVerificationError, ValueError):
    """A managed plan refusal with a fixed, safe recovery signal for the CLI.

    `next_action` is the fixed text for `recovery_action`. Without a recovery signal it is
    `guidance`: each failed check's name and its fixed next action, the text the message is
    built from, which echoes no manifest value.
    """

    def __init__(
        self,
        message: str,
        recovery_action: RecoveryAction | None,
        *,
        guidance: str,
        checks: Sequence[CheckName] = (),
    ) -> None:
        super().__init__(
            message,
            next_action=guidance if recovery_action is None else RECOVERY_NEXT_ACTIONS[recovery_action],
            checks=checks,
        )
        self.recovery_action = recovery_action
        # The message already carries the guidance, so the exception's text stays the message
        # alone rather than the base class's message followed by its next action.
        self.args = (message,)


class ExecutionClaimRefusedError(RuntimeError):
    """The worker refused to claim a Prefect flow run the Sync API is not waiting for.

    The message is built from fixed text and the run ID only, and tells the operator how to
    recover the Sync run without replaying it from Prefect. A run ID that is not of the product
    run ID form, such as one with a newline or a terminal control sequence, is replaced by a
    fixed placeholder, so the message cannot add lines of its own to the flow run log.
    """

    def __init__(self, run_id: str) -> None:
        shown = run_id if _RUN_ID_PATTERN.fullmatch(run_id) else _UNNAMED_RUN_ID
        guidance = _WORKER_EXECUTION_REFUSED_GUIDANCE.format(run_id=shown)
        super().__init__(f"{_WORKER_EXECUTION_REFUSED}: {guidance}")
        self.run_id = run_id


def _raise_writeback_refused() -> NoReturn:
    raise RuntimeError(_WORKER_EXECUTION_WRITEBACK_REFUSED)


def _run_logger() -> tuple[RunLogger, bool]:
    """Use Prefect logging in a run and a local logger in executor-only tests."""
    try:
        return get_run_logger(), True
    except MissingContextError:
        return logger, False


class SyncFlowLines:
    """Write the service flow's own lines through the run logger, as Sync lines.

    Each line starts with `infrahub_sync.service.flow | `, the form `RunLoggerBridge` gives every
    bridged line, so the log reader can tell every line Sync writes from Prefect's own lines. Each
    line is redacted with the stage's secrets as they are when the line is written.
    """

    def __init__(self, run_logger: RunLogger, secrets: Sequence[str]) -> None:
        self._run_logger = run_logger
        self._secrets = secrets

    def _text(self, msg: str, args: tuple[object, ...]) -> str:
        return redact(msg % args if args else msg, self._secrets)

    def log(self, level: int, msg: str, *args: object) -> None:
        """Write one line at `level`."""
        self._run_logger.log(level, "%s | %s", __name__, self._text(msg, args))

    def info(self, msg: str, *args: object) -> None:
        """Write one INFO line."""
        self._run_logger.info("%s | %s", __name__, self._text(msg, args))


@contextmanager
def _remote_log_bridge(
    run_logger: RunLogger,
    *,
    prefect_context: bool,
    secrets: Sequence[str] = (),
) -> Iterator[None]:
    """Bridge shared logs only when a real Prefect run context owns the logger."""
    if not prefect_context:
        yield
        return
    with remote_log_bridge(run_logger, secrets=secrets):
        yield


def _runtime(*, projection_factory: Any = service_product_projection) -> ProductProjection:
    """Resolve the worker's product store.

    A run reads its declared configuration out of the registry and resolves both adapter
    classes out of installed code, so the worker reads no configuration directory. No cache
    location is read either: every stage creates its own private scratch.
    """
    return projection_factory()


def _review_document(run_id: str, saved: SavedPlan) -> PlanResource:
    summary = saved.summary()
    return PlanResource(
        run_id=run_id,
        checksum=saved.manifest.plan_checksum,
        checksum_ok=saved.checksum_ok,
        verification_notes=tuple(saved.verification_notes),
        summary=summary.model_dump(mode="json"),
        operations=tuple(operation.model_dump(mode="json") for operation in saved.operations()),
        schema_fingerprint=saved.manifest.registered_schema_fingerprint,
        destination_branch=saved.manifest.destination_binding.branch if saved.manifest.destination_binding else None,
        lineage=saved.manifest.lineage.model_dump(mode="json") if saved.manifest.lineage is not None else None,
        last_changes=(
            None
            if saved.last_changes is None
            else tuple(record.model_dump(mode="json") for record in saved.last_changes)
        ),
    )


def _publish_plan(projection: ProductProjection, run_id: str, saved: SavedPlan, secrets: Sequence[str]) -> None:
    document = _review_document(run_id, saved)
    data = document.model_dump_json().encode()
    if saved.report:
        # The plan report's lines travel in the same document, under a key `GET /runs/{run_id}/plan`
        # does not return; the paged report routes read them (spec 007 contracts/sync-api.md). The
        # same serializer as `model_dump_json`, so secret redaction sees the same value text.
        data = to_json({**document.model_dump(mode="json"), PLAN_REPORT_KEY: list(saved.report)})
    projection.publish_artifact(
        run_id,
        artifact_id=PLAN_ARTIFACT_ID,
        kind="saved-plan-review",
        media_type="application/json",
        data=data,
        secrets=secrets,
    )


def _result_data(result: RunResult) -> dict[str, Any]:
    return {
        "run_id": result.run_id,
        "operation": result.operation,
        "outcome": result.status,
        "changed": result.changed,
        "summary": {key: result.summary[key] for key in ACTION_KEYS},
    }


def _plan(
    instance: Any,
    *,
    run_id: str,
    branch: str | None,
    composed_sync: bool,
    base_directory: Path | None = None,
    observer: StoreSideReadObserver | None = None,
    plan_step: StorePlanStepObserver | None = None,
) -> SavedPlan:
    saved = execute_run(
        instance,
        operation="plan",
        branch=branch,
        run_id=run_id,
        print_diff=False,
        base_directory=base_directory,
        _run_file_mode="sync" if composed_sync else None,
        _return_saved_plan=True,
        _read_observer=observer,
        _plan_step_observer=plan_step,
    )
    assert isinstance(saved, SavedPlan)
    return saved


def _verify_registered_apply(
    *,
    instance: Any,
    run_id: str,
    binding: tuple[str, int, str],
    expected_checksum: str | None,
    base_directory: Path | None = None,
) -> PlanManifest:
    """Verify a retained artifact before the apply path can construct a destination.

    Returns the verified manifest. Its `plan_checksum` must already be the checksum the
    operator reviewed, which is the same value the later `PlanApplier` read is given: one
    checksum gates both reads, so bytes swapped between them cannot reach the write loop.
    """
    artifact = read_plan_artifact_bytes(resolve_run_directory(instance.name, run_id, base_directory=base_directory))
    failures = verify_plan(artifact=artifact, run_id=run_id, config_version=resolve_config_version(instance))
    if failures:
        guidance = failure_guidance(failures)
        message = f"{_REGISTERED_PLAN_VERIFICATION_FAILED}: {guidance}"
        format_failure = next((failure for failure in failures if failure.check == "format_version"), None)
        recovery_action: RecoveryAction | None = None
        if format_failure is not None:
            if format_failure.next_action.endswith(RE_PLAN_NEXT_ACTION):
                recovery_action = "rebuild"
            elif format_failure.next_action.endswith(UNSUPPORTED_FORMAT_NEXT_ACTION):
                recovery_action = "compatible_version"
        raise RegisteredPlanVerificationError(
            message, recovery_action, guidance=guidance, checks=[failure.check for failure in failures]
        )
    manifest = parse_plan_artifact(artifact, run_id=run_id, parse_last_changes=False).manifest
    if manifest.configuration_binding != binding:
        # Named `run_binding`: the plan was written for another registered configuration than
        # this run's, so it is not this run's plan. `verify` and `apply` name the same check.
        raise RegisteredPlanVerificationError(
            _REGISTERED_PLAN_BINDING_MISMATCH,
            "rebuild",
            guidance=RECOVERY_NEXT_ACTIONS["rebuild"],
            checks=["run_binding"],
        )
    if manifest.plan_checksum != expected_checksum:
        raise ValueError(_REGISTERED_PLAN_CHECKSUM_MISMATCH)
    return manifest


def _require_planned_schema(*, run_id: str, manifest: PlanManifest, models: RuntimeModelPlan | None) -> None:
    """Refuse a retained registered plan whose consumed schema semantics have changed.

    Both fingerprints come from the one canonical projection: the manifest's was written
    from the snapshot that built the plan's models, and `models` carries the one this
    stage's single live schema read produced. Compared before any adapter is constructed,
    so a refusal has read no source and written nothing. Absent values never compare equal,
    so the comparison fails closed rather than skipping.
    """
    recorded = manifest.registered_schema_fingerprint
    live = None if models is None else models.schema_fingerprint
    if recorded is not None and recorded == live:
        return
    msg = (
        f"The saved plan of run {run_id!r} was computed against destination schema semantics "
        f"{recorded!r} and this destination now reports {live!r}, so the plan's recorded "
        f"operations may no longer mean what they did when it was reviewed. Nothing was "
        f"written to the destination and no source was read."
    )
    raise PlanSchemaChangedError(msg)


def _baseline_writeback(manifest: PlanManifest) -> BaselineWriteback:
    """Return the durable safety reference this successful write contributes.

    The counts are the plan manifest's own source snapshots: the write applied that
    plan, so those are the source counts its success corresponds to. Each snapshot is
    one resource's `A/<resource>.parquet`, and the supported service path always extracts
    in full, so the cadence fact is stated rather than counted.

    It records what this run observed. Nothing in this unit reads it back: there is no
    managed row-count refusal, no pre-dispatch lookup, and no override.
    """
    return BaselineWriteback(
        source_row_counts={Path(record.path).stem: record.row_count for record in manifest.source_snapshot},
        full_extract=True,
    )


def _worker_binding(
    config_id: str | None, registry_version: int | None, configuration_checksum: str | None
) -> tuple[str, int, str]:
    """Return the registered configuration binding the Prefect parameters carry, or refuse.

    Parameters that carry no binding get the fixed refusal of a run without a registered
    configuration. Parameters that carry only part of one are refused as invalid.
    """
    if config_id is None and registry_version is None and configuration_checksum is None:
        raise ValueError(_RUN_BINDING_REQUIRED)
    if config_id is None or registry_version is None or configuration_checksum is None:
        raise ValueError(_WORKER_BINDING_PARAMETERS_INVALID)
    return config_id, registry_version, configuration_checksum


def _canonical_uuid(value: object) -> str | None:
    """Return the canonical text of a UUID object or already-canonical UUID string."""
    if isinstance(value, UUID):
        return str(value)
    if not isinstance(value, str):
        return None
    try:
        return value if str(UUID(value)) == value else None
    except ValueError:
        return None


def _require_worker_page(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise TypeError
    return value


def _require_work_pool_binding(flow_run: object) -> tuple[str, str]:
    work_pool_name = getattr(flow_run, "work_pool_name", None)
    work_pool_id = _canonical_uuid(getattr(flow_run, "work_pool_id", None))
    if not isinstance(work_pool_name, str) or not work_pool_name or work_pool_id is None:
        raise ValueError
    return work_pool_name, work_pool_id


def _require_current_worker_identity(flow_run_id: str, worker_id: str) -> Any:
    """Require the child's worker UUID to remain canonical immediately before claim.

    Returns the flow run that Prefect holds, as it was read for the check.
    """
    worker_name = os.environ.get("PREFECT__WORKER_NAME")
    if not worker_name:
        raise RuntimeError(_WORKER_EXECUTION_IDENTITY_UNAVAILABLE)
    try:
        client = get_client(sync_client=True)
        with client:
            flow_run = client.read_flow_run(UUID(flow_run_id))
            work_pool_name, work_pool_id = _require_work_pool_binding(flow_run)
            records: list[Any] = []
            offset = 0
            while True:
                page = _require_worker_page(
                    client.read_workers_for_work_pool(
                        work_pool_name,
                        offset=offset,
                        limit=_WORKER_PAGE_SIZE,
                    )
                )
                records.extend(page)
                if len(page) < _WORKER_PAGE_SIZE:
                    break
                offset += _WORKER_PAGE_SIZE
    except (httpx.HTTPError, ObjectNotFound, AttributeError, RuntimeError, TypeError, ValueError):
        raise RuntimeError(_WORKER_EXECUTION_IDENTITY_UNAVAILABLE) from None

    matches = [record for record in records if record.name == worker_name]
    if len(matches) != 1:
        raise RuntimeError(_WORKER_EXECUTION_IDENTITY_UNAVAILABLE)
    record = matches[0]
    if (
        _canonical_uuid(record.id) != worker_id
        or _canonical_uuid(record.work_pool_id) != work_pool_id
        or record.status != WorkerStatus.ONLINE
    ):
        raise RuntimeError(_WORKER_EXECUTION_IDENTITY_UNAVAILABLE)
    return flow_run


def _prefect_flow_run_id() -> str:
    """Read the flow-run UUID from Prefect's process-local runtime context."""
    flow_run_id = _canonical_uuid(current_flow_run.id)
    if flow_run_id is None:
        raise RuntimeError(_WORKER_EXECUTION_ID_INVALID)
    return flow_run_id


def _claim_current_execution(projection: ProductProjection, run_id: str, stage: ServiceStage) -> tuple[str, str]:
    """Claim this Prefect execution before any configuration or adapter work begins."""
    worker_id = _canonical_uuid(os.environ.get("PREFECT__WORKER_ID"))
    flow_run_id = _prefect_flow_run_id()
    if worker_id is None:
        raise RuntimeError(_WORKER_EXECUTION_ID_INVALID)
    _require_current_worker_identity(flow_run_id, worker_id)
    admission_ttl_seconds = LivenessPolicy.from_environment().admission_ttl_seconds
    if not projection.claim_execution(
        run_id,
        flow_run_id,
        worker_id=worker_id,
        admission_ttl_seconds=admission_ttl_seconds,
        expected_stage=stage,
        proof=current_claim_proof(),
    ):
        raise ExecutionClaimRefusedError(run_id)
    return flow_run_id, worker_id


def _now() -> datetime:
    """Return the current time in UTC; the one clock of a scheduled start, which tests replace (research R14)."""
    return datetime.now(UTC)


@dataclass(frozen=True)
class ScheduledFlowRun:
    """What the flow run that Prefect holds says about a scheduled start.

    `auto_scheduled` is true only for a flow run that a Prefect schedule created.
    `expected_start_time` is the start time of the cadence.
    """

    auto_scheduled: bool
    expected_start_time: datetime | None


def _scheduled_flow_run(flow_run_id: str, worker_id: str) -> ScheduledFlowRun:
    """Check this worker's identity and read the scheduling facts of the flow run from Prefect.

    `prefect.runtime.flow_run` does not expose `auto_scheduled`, so the flow run is read
    through the Prefect client, in the read that the worker identity check makes.
    """
    flow_run = _require_current_worker_identity(flow_run_id, worker_id)
    expected = getattr(flow_run, "expected_start_time", None)
    return ScheduledFlowRun(
        auto_scheduled=getattr(flow_run, "auto_scheduled", None) is True,
        expected_start_time=expected if isinstance(expected, datetime) and expected.utcoffset() is not None else None,
    )


# The errors of a branch review operation that the steps of a scheduled run record as a failure
# class (spec 021, research R15). The Sync API's read of a schedule's earlier proposed changes
# catches the same list, so it lives beside the operations.
_BRANCH_REVIEW_ERRORS = review_ops.BRANCH_REVIEW_ERRORS
# The outcome of the event of an earlier proposed change that a run left in place, by its cause.
_KEPT_OUTCOMES: dict[str, str] = {
    "approved": "kept-approved",
    "merged": "kept-merged",
    "closed": "kept-closed",
    "missing": "kept-missing",
}


@dataclass
class _BranchReview:  # pylint: disable=too-many-instance-attributes
    """The branch review of one scheduled run (spec 021, research R11).

    The admission fills the schedule's values and the schedule's earlier branch rows in the
    states `pending` and `open`. The `sync` stage builds the Infrahub client, before the
    destination adapter, and records the plan's counts and whether it wrote to the branch. The
    flow keeps it after the stage returns, for the steps that follow the commit of the write.
    """

    schedule_id: str
    schedule_name: str
    owner: str
    config_id: str
    registry_version: int
    scheduled_start_at: datetime
    branch: str
    earlier_branches: tuple[ScheduleBranch, ...] = ()
    client: Any = None
    written: bool = False
    created: int = 0
    updated: int = 0
    left_out: int = 0


@dataclass
class _ScheduledRun:
    """What the `sync` stage of a scheduled run takes from its admission, and the count it records.

    `confirm_left_out` is the admission's value: the run writes the remaining records when its
    plan leaves some out (research R5, R11). The stage sets `left_out`, the plan's count of
    records left out, once the plan is saved; the stage result and the result event carry it,
    also when the stage fails after the plan (FR-005).
    """

    confirm_left_out: bool
    left_out: int | None = None


@dataclass
class _RunCredentials:
    """The stored credential values that the Sync API released to one stage execution (spec 027).

    The worker asks once, the first time the stage resolves a configuration that names a
    stored credential, and after it claimed the execution: the worker route answers only a
    claimed execution that has not ended. Every later resolution of the stage reuses the
    answer, so one stage execution writes one release event. The flow owns the object beside
    its write tracker, so the values outlive the stage for the steps that follow it.

    The client adds every value to the redaction registry of the run before it returns it.
    """

    run_id: str
    flow_run_id: str
    _released: dict[str, ReleasedBlock] | None = field(default=None, repr=False)

    def values(self) -> dict[str, dict[str, str]]:
        """Return the released fields of each block that the stage needs and that names a credential.

        Raises:
            CredentialUnavailableError: the Sync API could not be reached, or it refused.
            CredentialSettingsError: the worker's variables for the Sync API break a rule.
        """
        if self._released is None:
            self._released = release_run_credentials(self.run_id, self.flow_run_id)
        return {block: dict(released.fields) for block, released in self._released.items()}


@dataclass(frozen=True)
class _Execution:  # pylint: disable=too-many-instance-attributes
    """The execution this flow run holds, and the run values that its stage takes.

    A flow run of the Sync API takes the values from its parameters. A scheduled flow run
    takes them from the run that its admission created.
    """

    run_id: str
    flow_run_id: str
    worker_id: str
    config_id: str | None
    registry_version: int | None
    configuration_checksum: str | None
    branch: str | None
    confirm_writes: bool
    schedule_operation: Literal["plan", "sync"] | None = None
    branch_review: _BranchReview | None = None
    scheduled: _ScheduledRun | None = None


def _refused_flow_run(lines: SyncFlowLines, message: str) -> State[Any]:
    """Log a refusal in the flow run log and fail the flow run with a returned state, with no traceback."""
    lines.log(logging.ERROR, "%s", message)
    return Failed(message=message)


def _run_again_later(state: State[Any], lines: SyncFlowLines) -> State[Any]:
    """Store the scheduled state of a start that waits, and end this flow run's process with it.

    Prefect 3.8.6 cannot end a flow run in a scheduled state from the state the flow returns:
    the engine then asks for the flow's result, which a scheduled state has not, and the process
    exits with an error, so the runner marks the flow run as crashed. The flow therefore sets the
    state itself and raises `Pause` with it, Prefect's signal for a flow run that exits to be
    submitted again: the engine keeps the state, proposes no other one, and the process exits
    with status 0. The worker submits the flow run again at the state's time, with the same
    start time (research R7, FR-035).

    Returns a failed state only when Prefect refuses the scheduled state.
    """
    flow_run_id = _prefect_flow_run_id()
    with get_client(sync_client=True) as client:
        answer = client.set_flow_run_state(flow_run_id, state)
    if answer.status != SetStateStatus.ACCEPT or answer.state is None:
        return _refused_flow_run(lines, f"Prefect refused to schedule flow run {flow_run_id} again ({answer.status})")
    raise Pause(state=answer.state)


def _admit_scheduled_flow_run(
    projection: ProductProjection, schedule_id: str, lines: SyncFlowLines
) -> _Execution | State[Any]:
    """Admit the start of a scheduled flow run, and return its execution or the state that ends it.

    A flow run that no Prefect schedule created is refused. A start that creates no run ends
    the flow run as completed, with one line that says why, and no run record. A start that
    waits under the `queue` policy, or for its destination to answer (FR-035), returns
    `AwaitingRetry`, a scheduled state that Prefect runs again one minute later;
    `_run_again_later` stores it and ends the process. A start that already has a run is
    refused, as a second claim of a run is.
    """
    worker_id = _canonical_uuid(os.environ.get("PREFECT__WORKER_ID"))
    flow_run_id = _prefect_flow_run_id()
    if worker_id is None:
        raise RuntimeError(_WORKER_EXECUTION_ID_INVALID)
    facts = _scheduled_flow_run(flow_run_id, worker_id)
    if not facts.auto_scheduled or facts.expected_start_time is None:
        return _refused_flow_run(
            lines,
            f"flow run {flow_run_id} names schedule {schedule_id} but no Prefect schedule created it; "
            "a scheduled run starts only from its schedule",
        )
    start = facts.expected_start_time.astimezone(UTC)
    now = _now()
    try:
        admission = admit_scheduled_start(
            projection,
            schedule_id=schedule_id,
            scheduled_start_at=start,
            flow_run_id=flow_run_id,
            worker_id=worker_id,
            now=now,
            receipt_age_limit=timedelta(seconds=LivenessPolicy.from_environment().admission_ttl_seconds),
            read_proposed_changes=_earlier_proposed_changes_reader(projection),
            destination_not_ready=lambda schedule: _destination_not_ready(projection, schedule, start, now),
        )
    except DuplicateRunError:
        return _refused_flow_run(
            lines,
            f"the start {start.isoformat()} of schedule {schedule_id} already has a run; "
            "this flow run creates no second run",
        )
    run = admission.run
    if run is None and admission.cause == "destination-not-ready":
        # The destination does not answer yet, for example while it starts again after a
        # maintenance: Prefect runs this flow run again one minute later, while the start can
        # still run. No run is created, so the wait counts as no failure (FR-035).
        recheck_at = now + timedelta(seconds=DESTINATION_RECHECK_SECONDS)
        message = (
            f"the start {start.isoformat()} of schedule {schedule_id} waits for its destination "
            f"to answer ({admission.not_ready}); this flow run starts again at {recheck_at.isoformat()}"
        )
        lines.info(message)
        return AwaitingRetry(scheduled_time=recheck_at, message=message)
    if run is None and admission.cause == "queued":
        # The start waits under the `queue` policy: Prefect runs this flow run again one minute
        # later, until no run of the configuration is in progress (research R7).
        recheck_at = now + timedelta(seconds=QUEUED_START_RECHECK_SECONDS)
        message = (
            f"the start {start.isoformat()} of schedule {schedule_id} waits for the run in progress to end; "
            f"this flow run starts again at {recheck_at.isoformat()}"
        )
        lines.info(message)
        return AwaitingRetry(scheduled_time=recheck_at, message=message)
    if run is None:
        message = f"the start {start.isoformat()} of schedule {schedule_id} created no run ({admission.cause})"
        lines.info(message)
        return Completed(message=message)
    lines.info(f"the start {start.isoformat()} of schedule {schedule_id} created run {run.run_id}")
    review = None
    if admission.branch_review:
        schedule = projection.lookup_schedule(schedule_id).value
        assert schedule is not None
        assert run.destination_branch is not None
        assert run.config_id is not None
        assert run.registry_version is not None
        review = _BranchReview(
            schedule_id=schedule_id,
            schedule_name=schedule.name,
            owner=run.actor or schedule.owner,
            config_id=run.config_id,
            registry_version=run.registry_version,
            scheduled_start_at=start,
            branch=run.destination_branch,
            earlier_branches=admission.earlier_branches,
        )
    return _Execution(
        run_id=run.run_id,
        flow_run_id=flow_run_id,
        worker_id=worker_id,
        config_id=run.config_id,
        registry_version=run.registry_version,
        configuration_checksum=run.configuration_checksum,
        # A run that writes to the default branch passes no branch, as a `sync` of a person
        # that names none; a run with branch review writes to its derived branch.
        branch=run.destination_branch if admission.branch_review else None,
        confirm_writes=run.operation == "sync",
        schedule_operation="plan" if run.operation == "plan" else "sync",
        branch_review=review,
        scheduled=_ScheduledRun(confirm_left_out=admission.confirm_left_out) if run.operation == "sync" else None,
    )


def _destination_not_ready(
    projection: ProductProjection, schedule: ScheduleRecord, start: datetime, now: datetime
) -> str | None:
    """Return why the destination of a scheduled start does not answer yet, or `None` (spec 021, FR-035).

    The worker reads the destination schema of the schedule's version, as the `sync` stage
    does first, on the branch the run reads: the default branch for both write targets, since
    a branch review creates its branch later. Only a read that fails because the destination
    cannot be reached, answers with a server error or does not answer in time makes the start
    wait. The start waits only while it can still run one recheck later, within its late-start
    duration; after that the start runs, and its run records the destination failure. A schedule
    that is not active, and any other failure, wait for nothing: the admission decides.

    A destination adapter outside Sync is read through the active version of the installed adapter,
    which the check loads with no run recorded (spec 036, FR-018; spec 031, T281). See
    `_installed_destination_not_ready`.
    """
    last_wait = start + timedelta(seconds=schedule.start_late_by_at_most_seconds - DESTINATION_RECHECK_SECONDS)
    if schedule.state != "active" or now > last_wait:
        return None
    stored = projection.lookup_configuration_version(schedule.config_id, schedule.registry_version).value
    if stored is None:
        return None
    try:
        sync_configuration = parse_stored_sync_configuration(stored.declared_content).sync_configuration
        if sync_configuration.configuration.destination.name not in SYNC_ADAPTER_NAMES:
            return _installed_destination_not_ready(projection, sync_configuration)
        branch = effective_destination_branch(sync_configuration.configuration.destination.settings, None)
        if sync_configuration.configuration.destination.credential is None:
            runtime_schema_worker.read_destination_schema_snapshot(
                sync_configuration, branch, declarations=_DECLARATIONS
            )
        else:
            # No run exists yet, so the Sync API releases no value (spec 027, FR-004). The read
            # goes without a token: it still shows whether the destination answers, and a
            # refusal for the missing token is no reason to wait.
            with destination_token(None):
                runtime_schema_worker.read_destination_schema_snapshot(
                    sync_configuration, branch, declarations=_DECLARATIONS
                )
    except DestinationSchemaReadError as exc:
        return exc.reason if exc.reason in _NOT_READY_REASONS else None
    except (SyncConfigurationParseError, RuntimeSchemaError):
        return None
    return None


def _installed_destination_not_ready(
    projection: ProductProjection, sync_configuration: SyncConfiguration
) -> str | None:
    """Return why an installed destination adapter does not answer yet, or `None` (spec 036, FR-018).

    The check loads the active version of the destination adapter with no run, so nothing is
    recorded and no configuration version is validated (spec 031, T281), and reads the schema
    through the class method `read_destination_schema` of its adapter class, with the branch of
    `destination_branch` (`None` for a destination without branches) and no token: no run exists
    yet, so the Sync API releases no value. With no claimed execution, the check installs nothing
    (T241): a worker that does not hold the directory of the version yet, below
    `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` or else below the temporary directory, does not read the
    destination, and the start waits for nothing. A destination that cannot be loaded or read for
    any other reason waits for nothing either: its run records the failure. What the check loaded
    leaves the process before it returns.
    """
    destination = sync_configuration.configuration.destination
    with _loaded_adapters_released():
        try:
            loaded = load_destination_adapter(
                projection,
                run_id=None,
                sync_configuration=sync_configuration,
                scratch=Path(gettempdir()),
                settings=_adapter_load_settings(),
            )
            if loaded is None:
                return None
            read = runtime_schema_worker.registered_destination_schema_read(
                destination,
                RegisteredDestinationClasses(
                    adapter_class=loaded.adapter_class,
                    model_base=loaded.model_base,
                    declaration=loaded.declaration,
                ),
            )
            with destination_token(None):
                read(sync_configuration, destination_branch(destination.settings, destination.name, None))
        except DestinationSchemaReadError as exc:
            return exc.reason if exc.reason in _NOT_READY_REASONS else None
        except (AdapterLoadError, AdapterLoadStepError, ValueError, RuntimeSchemaError):
            # `AdapterSettingsError` is a `ValueError`; `UnsupportedDestinationProfileError` is a
            # `RuntimeSchemaError`. The run meets the same failure and records it.
            return None
    return None


def _schedule_configuration(projection: ProductProjection, schedule: ScheduleRecord) -> SyncConfiguration:
    """The sync configuration of the schedule's version.

    Raises:
        EarlierProposedChangesUnreadableError: the version is not found.
        SyncConfigurationParseError: the stored content is not a sync configuration.
    """
    stored = projection.lookup_configuration_version(schedule.config_id, schedule.registry_version).value
    if stored is None:
        cause = "configuration-version-not-found"
        raise EarlierProposedChangesUnreadableError(cause)
    return parse_stored_sync_configuration(stored.declared_content).sync_configuration


def _destination_settings(projection: ProductProjection, schedule: ScheduleRecord) -> Mapping[str, Any]:
    """The destination settings of the schedule's version, with its credentials resolved, and no source.

    Raises:
        EarlierProposedChangesUnreadableError: the version is not found, or its destination
            names a stored credential (cause ``credential_unavailable``).
    """
    sync_configuration = _schedule_configuration(projection, schedule)
    if sync_configuration.configuration.destination.credential is not None:
        # The Sync API releases a value only to a claimed execution of a run (spec 027, FR-004),
        # and no run exists yet: the worker holds no token of this destination. The reader asks
        # the Sync API for the states and never calls this function for such a destination.
        raise EarlierProposedChangesUnreadableError(_CREDENTIAL_UNAVAILABLE)
    instance = resolve_runtime_instance(
        sync_configuration,
        directory=_NO_CONFIGURATION_DIRECTORY,
        resolve_source_credentials=False,
        declarations=_DECLARATIONS,
    )
    return instance.destination.settings or {}


def _states_from_the_sync_api(schedule: ScheduleRecord, branches: tuple[ScheduleBranch, ...]) -> dict[str, str]:
    """The states of the earlier proposed changes, read by the Sync API (spec 027, FR-004).

    The destination names a stored credential and no run exists yet, so the worker receives no
    token. The Sync API decrypts the token, reads Infrahub and answers with the states only.
    Every row the admission passed must have a state: a row without one would read as not
    approved, and a new run could then replace a proposed change that a person approved.

    Raises:
        EarlierProposedChangesUnreadableError: the answer lacks the state of a row.
        ProposedChangeStatesUnreadableError: the Sync API could not read Infrahub.
        CredentialUnavailableError: the Sync API could not be reached, or it refused.
        CredentialSettingsError: the worker's variables for the Sync API break a rule.
    """
    states = read_schedule_proposed_change_states(schedule.schedule_id)
    expected = [branch.run_id for branch in branches if branch.proposed_change_id is not None]
    if any(run_id not in states for run_id in expected):
        raise EarlierProposedChangesUnreadableError(_STATES_INCOMPLETE)
    return {run_id: states[run_id] for run_id in expected}


def _earlier_proposed_changes_reader(
    projection: ProductProjection,
) -> Callable[[ScheduleRecord, tuple[ScheduleBranch, ...]], dict[str, str]]:
    """Read the states of a schedule's earlier proposed changes from Infrahub (research R11, FR-031).

    The run's branch does not exist yet, so the reads go to `main`. A destination that names a
    stored credential is read by the Sync API, which answers with the states only; any other
    destination is read here, with the worker's own credentials. A read that fails raises
    `EarlierProposedChangesUnreadableError` with the failure class of the error, never its text.
    """

    def read(schedule: ScheduleRecord, branches: tuple[ScheduleBranch, ...]) -> dict[str, str]:
        try:
            if _schedule_configuration(projection, schedule).configuration.destination.credential is not None:
                return _states_from_the_sync_api(schedule, branches)
            client = review_ops.build_client(_destination_settings(projection, schedule), review_ops.DEFAULT_BRANCH)
            return {
                branch.run_id: review_ops.read_proposed_change(
                    client, branch.proposed_change_id, branch=review_ops.DEFAULT_BRANCH
                )
                for branch in branches
                if branch.proposed_change_id is not None
            }
        except ProposedChangeStatesUnreadableError as exc:
            # The class that the Sync API gave, which the client checked against the fixed list.
            raise EarlierProposedChangesUnreadableError(exc.failure) from None
        except (
            *_BRANCH_REVIEW_ERRORS,
            CredentialConfigurationError,
            SyncConfigurationParseError,
            CredentialUnavailableError,
            CredentialSettingsError,
        ) as exc:
            raise EarlierProposedChangesUnreadableError(failure_class(exc, declarations=_DECLARATIONS)) from exc

    return read


@contextmanager
def _loaded_adapters_released() -> Iterator[None]:
    """Release what the loading step of the stage left in this process, however the stage ends."""
    try:
        yield
    finally:
        release_loaded_adapters()


def _adapter_load_settings() -> AdapterLoadSettings:
    """Return the deployment settings of the loading step of a run, read from the environment.

    Raises:
        AdapterSettingsError: a variable holds a value that is not accepted.
    """
    return adapter_load_settings()


def _settings_for_run(run_id: str, credentials: _RunCredentials | None) -> AdapterLoadSettings:
    """Return the loading settings of a stage, with the install of a version from its stored source (T241).

    A worker installs a version that it does not hold from the stored source in the product store
    and from its own package indexes (``INFRAHUB_SYNC_RUNTIME_INDEX_URL``, T239); no run reaches Git
    (FR-030). A stage with no claimed execution installs nothing.

    The package index settings are read when a run installs a version: a setting that is not
    accepted fails that install (``AdapterSettingsError``, an ordinary failure), and a run whose
    version is ready reads none.
    """
    del run_id
    settings = _adapter_load_settings()
    if credentials is None:
        return settings
    return with_stored_source_install(settings)


def _declarations_of_run(
    projection: ProductProjection, source_name: str, destination_name: str, run_id: str
) -> RegistryDeclarationSource:
    """Return the declarations that a stage of a run reads its settings with, or refuse an unreadable one.

    A destination adapter that is not part of Sync gets the declaration of the version that the run
    recorded for its destination (spec 031, T281), or else of its active version (spec 036,
    FR-010), so the stage reads its settings and credential fields from it.

    Raises:
        AdapterLoadError: ``adapter-declaration-unreadable`` (FR-030e), as the loading step refuses
            it: the stored declaration of the adapter version cannot be read. The error names the
            adapter version that the run recorded, or else the active version, and holds no field
            and no value of the document. When the declaration of the source adapter can be read,
            the error names the destination version that the run recorded, or else its active version.
    """
    try:
        return declarations_of_configuration(
            projection, source_name, destination_name=destination_name, run_id=run_id, fallback=_DECLARATIONS
        )
    except (ValueError, TypeError):
        # `AdapterDeclarationError` is a `ValueError`; a stored document that is not a mapping
        # gives a `TypeError` or a `ValueError`.
        with suppress(ValueError, TypeError):
            declarations_of_configuration(projection, source_name, run_id=run_id, fallback=_DECLARATIONS)
            # The declaration of the source adapter can be read: the destination's cannot.
            recorded = projection.read_run_adapter_use(run_id, role=DESTINATION_ROLE)
            unreadable = (
                recorded
                if recorded is not None and recorded.adapter_name == destination_name
                else projection.read_active_version(destination_name)
            )
            refused = AdapterLoadError(
                "adapter-declaration-unreadable",
                adapter_name=destination_name,
                adapter_version=None if unreadable is None else unreadable.adapter_version,
            )
            # The failure record of the run names the destination as the system that failed.
            refused.role = DESTINATION_ROLE
            raise refused from None
        used = projection.read_run_adapter_use(run_id)
        if used is not None and used.adapter_name == source_name:
            version: str | None = used.adapter_version
        else:
            active = projection.read_active_version(source_name)
            version = None if active is None else active.adapter_version
        raise AdapterLoadError(
            "adapter-declaration-unreadable",  # noqa: EM101 - the cause code of the error, not its message.
            adapter_name=source_name,
            adapter_version=version,
        ) from None


def _loaded_destination(  # pylint: disable=too-many-arguments
    projection: ProductProjection,
    run_id: str,
    version: tuple[str, int],
    sync_configuration: SyncConfiguration,
    *,
    stage: str,
    scratch: Path,
    credentials: _RunCredentials | None,
) -> LoadedAdapter | None:
    """Load the installed destination adapter version of a stage, or nothing for the destination `infrahub`.

    A `plan` and a `sync` load the active version and record it; an `apply`, a `resume` and a
    `verify` load the version that the plan recorded (spec 031, T281). A `plan` and a `sync` also
    validate the configuration version `version` (configuration ID and registry version) with the
    destination version once (T278). The loading settings are read only for a destination outside
    Sync, so an Infrahub run reads none, as before.

    Raises:
        AdapterLoadError: the stage cannot load the destination adapter version of its run.
    """
    if sync_configuration.configuration.destination.name in SYNC_ADAPTER_NAMES:
        return None
    return load_destination_adapter(
        projection,
        run_id=run_id,
        sync_configuration=sync_configuration,
        scratch=scratch,
        settings=_settings_for_run(run_id, credentials),
        recorded=stage in _RECORDED_DESTINATION_STAGES,
        config_id=version[0],
        registry_version=version[1],
        declarations=_DECLARATIONS,
    )


def _run_adapters(  # pylint: disable=too-many-arguments
    projection: ProductProjection,
    run_id: str,
    version: tuple[str, int],
    sync_configuration: SyncConfiguration,
    *,
    stage: str,
    scratch: Path,
    credentials: _RunCredentials | None,
) -> tuple[LoadedAdapter | None, LoadedAdapter | None]:
    """Load the source adapter version of a stage that reads the source, then its destination adapter version.

    ``version`` is the configuration ID and registry version of the run. See
    `_worker_execution_context` for when each one is loaded.

    Raises:
        AdapterLoadError: the stage cannot load an adapter version of its run.
    """
    loaded = None
    if STAGE_RUNTIME_MODEL_SCOPE.get(stage) == "both":
        config_id, registry_version = version
        loaded = load_registered_adapter(
            projection,
            run_id=run_id,
            config_id=config_id,
            registry_version=registry_version,
            sync_configuration=sync_configuration,
            scratch=scratch,
            settings=_settings_for_run(run_id, credentials),
            # The store adds the active version of an installed destination adapter when it
            # validates the configuration version (spec 036, FR-010).
            declarations=_DECLARATIONS,
        )
    destination = _loaded_destination(
        projection, run_id, version, sync_configuration, stage=stage, scratch=scratch, credentials=credentials
    )
    return loaded, destination


def _worker_execution_context(
    run_id: str,
    binding: tuple[str, int, str],
    *,
    projection: ProductProjection,
    run_branch: str | None,
    stage: str,
    build_models: bool = True,
    model_scope: RuntimeModelScope | None = None,
    credentials: _RunCredentials | None = None,
    scratch: Path | None = None,
) -> tuple[ProductProjection, Any, str]:
    """Load the durable run and resolve the runtime of its registered configuration.

    When a block that the stage connects to names a stored credential, the values come from
    `credentials`, which asks the Sync API once for the stage execution (spec 027, research
    R6). A configuration that names none makes no request and reads no worker variable.

    A stored run that names no registered configuration is refused with the same fixed text
    as worker parameters that carry no binding, before the two are compared.

    The runtime model plan is built here, from one destination schema read,
    before any adapter is constructed or any source is extracted. A saved-plan apply defers
    that build until its artifact binding is verified. What the plan covers follows the stage:
    both sides for plan and sync, the destination only for a saved-plan apply, and nothing at
    all for verify's file checks. `model_scope` asks for a scope the stage does not build by
    itself: verify's destination checks request the destination scope once its file checks
    have passed.

    A `plan` and a `sync`, whose scope is both sides, load the registered adapter file of the
    source here (spec 031, research R10): after the checksum of the sync configuration is verified and
    before the stored credentials are requested, so a run whose adapter cannot be verified
    receives no credential value. The file is unpacked below `scratch`, the scratch root of the
    stage, unless the deployment names another directory. The load happens once in the process:
    the second call of a `sync` gets the first result. An `apply`, a `resume` and a `verify`
    load no source adapter. A source that names the Infrahub adapter loads nothing: that adapter is
    part of Sync. Any other source needs the active version of its adapter; an adapter with no
    active version is refused with `adapter-not-installed`, because the Sync package holds no
    source adapter.

    Every stage loads the destination adapter version of its run, at the same point: the active
    version for a `plan` and a `sync`, which record it, and the version that the plan recorded for
    an `apply`, a `resume` and a `verify` (spec 031, T281). A destination that names the Infrahub
    adapter loads nothing. The first context of a stage loads it, with the scratch root of the
    stage; a later context of the same stage gets the first result.

    Raises:
        AdapterLoadError: the run cannot load the adapter version of its configuration.
    """
    stored = projection.lookup_run(run_id)
    if stored.value is None:
        msg = f"API-created Sync run {run_id!r} is unavailable"
        raise RuntimeError(msg)
    if stored.value.configuration_binding is None:
        raise ValueError(_RUN_BINDING_REQUIRED)
    if stored.value.configuration_binding != binding:
        msg = "service run binding does not match worker parameters"
        raise ValueError(msg)
    config_id, registry_version, configuration_checksum = binding
    registered = projection.lookup_configuration_version(config_id, registry_version).value
    if registered is None:
        raise ValueError(_REGISTERED_VERSION_UNAVAILABLE)
    try:
        sync_configuration, stored_checksum = parse_stored_sync_configuration(registered.declared_content)
    except RemovedCredentialFormatError:
        # A run that was queued before the removal of the `credentials` block (spec 027,
        # FR-021). The Sync API refuses its stored credentials with the same code; the worker
        # reads the stored version first, so it gives the cause here, with no request.
        raise CredentialUnavailableError(
            "credential-format-removed",  # noqa: EM101 - the reason of the error, not its message.
            code=CREDENTIAL_FORMAT_REMOVED_REASON,
        ) from None
    except SyncConfigurationParseError:
        raise ValueError(_REGISTERED_VERSION_INVALID) from None
    if registered.configuration_checksum != configuration_checksum or stored_checksum != configuration_checksum:
        raise ValueError(_REGISTERED_CHECKSUM_MISMATCH)
    # A saved-plan apply, a resume and a verify construct the destination only, so they
    # resolve no source credential (spec 016 FR-010: a resume never reads the source).
    if sync_configuration.configuration.store is not None:
        # Refused before the request for the stored credentials: a stage that cannot run
        # receives no value, and the Sync API records no release for it.
        raise UnsupportedSyncStoreError
    # Before the request for the stored credentials: a run whose adapter cannot be verified
    # receives no credential value (spec 031, FR-027).
    loaded, destination = _run_adapters(
        projection,
        run_id,
        (config_id, registry_version),
        sync_configuration,
        stage=stage,
        scratch=scratch if scratch is not None else Path(gettempdir()),
        credentials=credentials,
    )
    # The declaration of the adapter version that the run recorded (spec 031, research R12).
    # Before a run records one: the declaration of the active version of the adapter. The
    # Infrahub adapter: the declaration of the Sync package. A destination adapter that is not
    # part of Sync: the declaration of the version that the stage loaded and recorded above with
    # the role `destination` (T281), which is the plan's for an apply, a resume and a verify, also
    # after a newer install (spec 036, FR-010). Read before the request for the stored
    # credentials, as the loading step is: an apply, a resume and a verify load no source adapter
    # file, so this is where they meet a stored declaration that cannot be read (FR-030e).
    declarations: DeclarationSource = _declarations_of_run(
        projection,
        sync_configuration.configuration.source.name,
        sync_configuration.configuration.destination.name,
        run_id,
    )
    released: dict[str, Mapping[str, Mapping[str, str]]] = {}
    if named_credentials(sync_configuration, STAGE_CREDENTIAL_BLOCKS.get(stage, CREDENTIAL_BLOCKS)):
        if credentials is None:
            raise ValueError(_STAGE_CREDENTIALS_REQUIRED)
        released["released"] = credentials.values()
    instance = resolve_runtime_instance(
        sync_configuration,
        directory=_NO_CONFIGURATION_DIRECTORY,
        resolve_source_credentials=stage not in ("apply", "resume", "verify"),
        declarations=declarations,
        # Passed only for a configuration that names a stored credential.
        **released,
    )
    instance._configuration_binding = binding
    scope = model_scope if model_scope is not None else STAGE_RUNTIME_MODEL_SCOPE.get(stage)
    if scope is not None and build_models:
        instance._runtime_models = build_runtime_model_plan(
            sync_configuration=sync_configuration,
            instance=instance,
            run_branch=run_branch,
            scope=scope,
            declarations=declarations,
            registered_source=(
                None
                if loaded is None
                else RegisteredSourceClasses(adapter_class=loaded.adapter_class, model_base=loaded.model_base)
            ),
            registered_destination=(
                None
                if destination is None
                else RegisteredDestinationClasses(
                    adapter_class=destination.adapter_class,
                    model_base=destination.model_base,
                    declaration=destination.declaration,
                )
            ),
        )
    return projection, instance, sync_configuration.configuration.name


# The checks a verify runs on the plan files alone, before it contacts the destination.
_FILE_CHECKS: tuple[PreWriteCheck, ...] = (
    "checkpoint",
    "run_binding",
    "plan_checksum",
    "source_snapshot",
    "config_version",
    "format_version",
)


def _check_destination(  # pylint: disable=too-many-arguments
    instance: Any,
    *,
    run_id: str,
    binding: tuple[str, int, str],
    manifest_checksum: str,
    branch: str | None,
    projection: ProductProjection,
    scratch: StageScratch,
    report: dict[str, Any] | None = None,
    credentials: _RunCredentials | None = None,
) -> tuple[PreWriteCheck, ...]:
    """Run, against the destination, every pre-write check a saved-plan apply runs, and write nothing.

    The same steps the apply stage takes before its loop, in its order: the configuration
    binding, one live destination schema read and its fingerprint comparison, the
    destination adapter, then `PlanApplier.check_plan` — the destination binding and the
    engine's gate. No write guard is taken: nothing here writes, and the result describes
    the destination as it was when it was read. Returns every check that passed, in order.

    When every check passed and `report` is given, the destination report of an interrupted
    run is added to it (`_destination_report`), from the same destination adapter and the
    same read of the plan the checks used.
    """
    manifest = _verify_registered_apply(
        instance=instance,
        run_id=run_id,
        binding=binding,
        expected_checksum=manifest_checksum,
        base_directory=scratch.root,
    )
    _, destination_instance, _ = _worker_execution_context(
        run_id,
        binding,
        projection=projection,
        run_branch=branch,
        stage="verify",
        model_scope="destination",
        credentials=credentials,
    )
    _require_planned_schema(run_id=run_id, manifest=manifest, models=destination_instance._runtime_models)
    applier = PlanApplier.open_existing(destination_instance, run_id=run_id, branch=branch, base_directory=scratch.root)
    passed = applier.check_plan()
    if report is not None:
        report.update(
            _destination_report(
                projection, run_id, operations=passed.loaded.operations, destination=applier.engine.destination
            )
        )
    return ordered_checks((*_FILE_CHECKS, "destination_schema", *passed.checks))


def _destination_report(
    projection: ProductProjection,
    run_id: str,
    *,
    operations: Sequence[PlannedOperation],
    destination: object,
) -> dict[str, Any]:
    """The per-operation report of an interrupted run's `verify` (spec 016 FR-005 to FR-008).

    Empty unless the run requires reconciliation and is not cancelled. The running `verify`
    itself is unfinished, so the store's resumable-run rule, which requires every execution
    to be finished, cannot be asked here; the store admitted this `verify` on that rule.

    The uncertain window is the one the run's progress view shows (`uncertain_positions`).
    Its creates and updates are read from the destination, at most `VERIFY_REPORT_LIMIT` of
    them, and each is reported as `matches`, `differs` or `missing`. Nothing is written, and
    the report holds no value. A failed read fails the `verify` with a fixed message.
    """
    stored = projection.lookup_run(run_id).value
    if (
        stored is None
        or not stored.reconciliation_required
        or stored.phase == "cancelled"
        or not isinstance(destination, DestinationNodeReader)
    ):
        return {}
    window = uncertain_positions(stored, [(operation.operation_id, operation.action) for operation in operations])
    reported, truncated = reported_operations(operations, window)
    try:
        reads = destination.read_planned_nodes(reported)
    except (InfrahubSdkError, httpx.HTTPError, OSError) as exc:
        # The message is fixed: the original's text can carry a destination address, a header
        # or a credential. The original stays the cause, so the failure record classifies it
        # (an unreachable destination, a refused token) by its class, never by its text.
        raise DestinationReadError from exc
    result: dict[str, Any] = {"operations": verification_report(reported, reads)}
    if truncated:
        result["operations_truncated"] = truncated
    return result


def _configuration_write_guard(configuration_id: str, run_id: str) -> AbstractContextManager[ApplyGuard]:
    """Return the hold of one registered configuration's write guard, labelled with `run_id`.

    Everything destination-sensitive belongs inside that hold: the live schema read, the
    runtime models built from it, and every operation dispatched against them. A snapshot
    taken before a contended wait describes a destination another writer may still have
    been changing, so it cannot gate a write that happens after the wait.

    The dedicated session it opens is the guard's alone. It is never handed to an adapter
    or to the product store. Its label names `run_id`, so a write refused by contention can
    name this run as the holder.
    """
    return hold_apply_guard(
        configuration_id, connect=service_guard_session, secrets=service_guard_secrets(), run_id=run_id
    )


def resume_start_after(projection: ProductProjection, run_id: str) -> int | None:
    """The position a resume starts after: the run's highest saved progress marker.

    `None` when no write execution of the run saved a marker, so the resume applies the plan
    from its first operation (spec 016, critique E2, research R6).
    """
    stored = projection.lookup_run(run_id).value
    if stored is None:
        msg = f"API-created Sync run {run_id!r} is unavailable"
        raise RuntimeError(msg)
    marker = run_apply_progress(stored)
    return None if marker is None else marker.position


def _end_saving(plan_step: StorePlanStepObserver | None) -> None:
    """End the `saving` part of the plan step once the plan is published (spec 019, research R10)."""
    if plan_step is not None:
        plan_step.close_saving()


def _execute_stage(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-statements
    run_id: str,
    stage: ServiceStage,
    config_id: str | None,
    registry_version: int | None,
    configuration_checksum: str | None,
    branch: str | None,
    expected_checksum: str | None,
    *,
    confirm_writes: bool,
    secrets: list[str],
    projection: ProductProjection,
    tracker: WriteDispatchTracker,
    scratch: StageScratch,
    flow_run_id: str,
    confirm_left_out: bool = False,
    plan_step: StorePlanStepObserver | None = None,
    branch_review: _BranchReview | None = None,
    scheduled: _ScheduledRun | None = None,
    credentials: _RunCredentials | None = None,
) -> tuple[dict[str, Any], ExecutionWriteback]:
    """Resolve and execute one service stage within the sanitized worker boundary.

    `credentials` holds the stored credential values of this stage execution; one is made
    when the caller passes none. The stage asks the Sync API for them once, when it first
    resolves its configuration, and only when a block it connects to names a stored
    credential (spec 027, research R6).

    A `plan` or `sync` stage records both sides as `waiting` as soon as it starts, before the
    live schema read and before a `sync` waits for its write guard, so a stage that fails
    before either read returns both sides as `not_started`. It then gives the engine an
    observer that stores each side's read on the execution `flow_run_id`. It also writes an
    empty plan step document at the start, gives the engine `plan_step` (one is made when the
    caller passes none), and ends the `saving` part once the plan is published (spec 019,
    research R10 and R12). An `apply` or `sync`
    stage gives the engine an observer that saves its progress marker on the same execution
    (spec 016, research R3).

    A `sync` whose plan leaves out records stops after the plan is saved, before any write,
    and gives back its write admission (spec 007 FR-012, research R11): see `_left_out_stop`.

    A scheduled run with branch review (`branch_review`, a `sync` only) writes to its own
    branch (spec 021, research R11 steps 1 to 4): under the write guard it checks that the
    destination's default branch is `main`, creates the branch, and plans on it. A plan with no
    operation deletes the branch and ends with the outcome `no-change`. Otherwise the run
    verifies and applies on the branch, and writes the remaining records when the plan leaves
    some out: the proposed change that follows is the review, so the left-out stop applies
    only to a write to the default branch.

    A scheduled run (`scheduled`, a `sync` only) that writes to the default branch skips the
    left-out stop and writes the remaining records when its admission returned
    `confirm_left_out` true, which follows the schedule's left-out setting (research R5). Its
    stage result holds `left_out`, the plan's count of records left out (FR-005). The flow
    parameter `confirm_left_out` is the confirmation of an `apply` or a `resume`: a `sync` that
    a person starts keeps the left-out stop.
    """
    if stage in ("plan", "sync"):
        record_waiting(projection, run_id, flow_run_id)
        plan_step = plan_step or StorePlanStepObserver(projection, run_id, flow_run_id)
        plan_step.begin()
    parameter_binding = _worker_binding(config_id, registry_version, configuration_checksum)
    credentials = credentials or _RunCredentials(run_id, flow_run_id)
    if (branch_review is not None or scheduled is not None) and stage != "sync":
        msg = f"branch review and a scheduled run apply only to the stage sync, not {stage}"
        raise ValueError(msg)
    if stage in _WRITE_STAGES and not confirm_writes:
        msg = f"confirm_writes=true is required for service stage={stage}"
        raise ValueError(msg)
    if stage in _SAVED_PLAN_WRITE_STAGES and expected_checksum is None:
        msg = f"expected_checksum is required for service stage={stage}"
        raise ValueError(msg)
    # A write defers its live schema read until the guard is held, so no destination
    # snapshot it validates against can predate a contended wait.
    projection, instance, sync_name = _worker_execution_context(
        run_id,
        parameter_binding,
        projection=projection,
        run_branch=branch,
        stage=stage,
        build_models=stage not in _WRITE_STAGES,
        credentials=credentials,
        scratch=scratch.root,
    )

    # Merged, never replaced: the list is the run's redaction registry, and it can already hold
    # values that the Sync API released to this run.
    merge_secret_values(secrets, collect_secret_values(instance))
    result: dict[str, Any]
    if stage == "plan":
        saved = _plan(
            instance,
            run_id=run_id,
            branch=branch,
            composed_sync=False,
            base_directory=scratch.root,
            observer=StoreSideReadObserver(projection, run_id, flow_run_id),
            plan_step=plan_step,
        )
        # The internal handoff first: a plan that is publicly reviewable but has no
        # durable checkpoint would invite an apply on another worker that cannot read it.
        publish_plan_checkpoint(
            projection,
            run_id,
            run_directory=scratch.run_directory(instance.name, run_id),
            manifest=saved.manifest,
            secrets=secrets,
        )
        _publish_plan(projection, run_id, saved, secrets)
        _end_saving(plan_step)
        summary = saved.summary()
        outcome = "no-change" if summary.total == 0 else "planned"
        result = {"run_id": run_id, "stage": stage, "outcome": outcome, "summary": summary.model_dump(mode="json")}
        writeback: ExecutionWriteback = ExecutionFinishWriteback(
            phase="planned",
            outcome=outcome,
            finished_at=datetime.now(UTC),
            summary={"sync_name": sync_name, **summary.model_dump(mode="json")},
            results=result,
        )
    elif stage == "verify":
        # Rehydrated and validated whole before the engine reads any of it. Verification
        # constructs no adapter, so a refusal here has contacted nothing at all.
        rehydrate_plan_checkpoint(projection, run_id, destination=scratch.run_directory(instance.name, run_id))
        saved = execute_run(
            instance,
            operation="verify",
            run_id=run_id,
            base_directory=scratch.root,
            _require_verified=True,
        )
        assert isinstance(saved, SavedPlan)
        # The per-operation report of an interrupted run, filled only after every check passed.
        destination_report: dict[str, Any] = {}
        checks = _check_destination(
            instance,
            run_id=run_id,
            binding=parameter_binding,
            manifest_checksum=saved.manifest.plan_checksum,
            branch=branch,
            projection=projection,
            scratch=scratch,
            report=destination_report,
            credentials=credentials,
        )
        result = {
            "run_id": run_id,
            "stage": stage,
            "outcome": "verified",
            "checksum": saved.manifest.plan_checksum,
            "checksum_ok": saved.checksum_ok,
            "verification_notes": list(saved.verification_notes),
            "checks": list(checks),
            "destination_checked": True,
            # The `verify` execution that wrote this result: a later `verify` replaces it, so
            # the automatic check reads only its own report (spec 030, research R7).
            "flow_run_id": flow_run_id,
            **destination_report,
        }
        writeback = ExecutionMergeWriteback(results={"verification": result})
    elif stage in _SAVED_PLAN_WRITE_STAGES:
        # An apply, or a resume of an interrupted `apply` or `sync`: the same saved plan, the
        # same checks in the same order, and never the plan stage or the source (spec 016
        # FR-010, FR-011, FR-017).
        run_directory = scratch.run_directory(instance.name, run_id)
        # The plan whose checksum this apply names, resolved and validated whole before any
        # adapter factory exists. A checkpoint that is absent, oversized, corrupt,
        # digest-mismatched, or another run's refuses here, having contacted nothing.
        rehydrate_plan_checkpoint(projection, run_id, destination=run_directory)
        # Deterministic next, and still outside the guard: a run whose rehydrated artifact
        # does not match its binding or the checksum the operator reviewed is refused without
        # making another writer wait.
        manifest = _verify_registered_apply(
            instance=instance,
            run_id=run_id,
            binding=parameter_binding,
            expected_checksum=expected_checksum,
            base_directory=scratch.root,
        )
        with _configuration_write_guard(parameter_binding[0], run_id) as guard:
            ownership = ProvenWriteOwnership(prove=guard.require_ownership, tracker=tracker)
            # The live schema read, and the comparison it exists for, both under the guard
            # and both before any adapter is constructed: the registered pre-write gate.
            _, instance, sync_name = _worker_execution_context(
                run_id,
                parameter_binding,
                projection=projection,
                run_branch=branch,
                stage=stage,
                credentials=credentials,
                scratch=scratch.root,
            )
            _require_planned_schema(run_id=run_id, manifest=manifest, models=instance._runtime_models)
            # Read under the guard, so no other write of this configuration moves it; the same
            # value is where the engine starts and what the resume's markers record (R6).
            start_after = resume_start_after(projection, run_id) if stage == "resume" else None
            applied = execute_run(
                instance,
                operation="apply",
                run_id=run_id,
                branch=branch,
                expected_checksum=expected_checksum,
                confirm_writes=True,
                confirm_left_out=confirm_left_out,
                ownership=ownership,
                record_applied=tracker.record_applied,
                base_directory=scratch.root,
                _lock_already_held=True,
                _apply_progress=StoreApplyProgressObserver(
                    projection, run_id, flow_run_id, total=manifest.operations_count, start_after=start_after
                ),
                _start_after=start_after,
                # Set from the stage, never from `start_after`: a resume whose stopped execution
                # saved no position starts at the first operation and still checks its creates
                # (spec 039, research R10). Automatic resume (ADR 0056) runs this same stage.
                _resume=stage == "resume",
            )
        # Outside the guard, so the release this stage reports is already confirmed, and
        # before the product commit, so the run's evidence is durable before its verdict.
        assert isinstance(applied, RunResult)
        publish_final_checkpoint(projection, run_id, run_directory=run_directory, secrets=secrets)
        result = _result_data(applied)
        outcome = applied.status
        if stage == "resume":
            # A resume that succeeds leaves the whole saved plan applied, so the run's outcome is
            # `applied` even when nothing was left to write after the saved position, and the
            # engine's counts, which become the run's summary, are the whole plan's, as for an
            # apply that was never interrupted. Each resume's own count is derived from its
            # marker in the run's `resumes` (spec 016 FR-016, research R6).
            outcome = "applied"
            result = {**result, "operation": "resume", "outcome": outcome, "start_after": start_after}
        writeback = ExecutionFinishWriteback(
            phase="applied",
            outcome=outcome,
            finished_at=datetime.now(UTC),
            summary={"sync_name": sync_name, **{key: applied.summary[key] for key in ACTION_KEYS}},
            results=result,
            baseline=_baseline_writeback(manifest),
        )
    else:
        # One guard across planning, verification, and the write that follows: a plan
        # generated outside it could go stale behind another writer before being applied.
        with _configuration_write_guard(parameter_binding[0], run_id) as guard:
            ownership = ProvenWriteOwnership(prove=guard.require_ownership, tracker=tracker)
            if branch_review is not None:
                _create_run_branch(branch_review, instance.destination.settings or {})
            _, instance, sync_name = _worker_execution_context(
                run_id,
                parameter_binding,
                projection=projection,
                run_branch=branch,
                stage=stage,
                credentials=credentials,
                scratch=scratch.root,
            )
            run_directory = scratch.run_directory(instance.name, run_id)
            saved = _plan(
                instance,
                run_id=run_id,
                branch=branch,
                composed_sync=True,
                base_directory=scratch.root,
                observer=StoreSideReadObserver(projection, run_id, flow_run_id),
                plan_step=plan_step,
            )
            # Durable before the first destination operation: a sync interrupted
            # mid-write leaves the plan an operator reconciles what happened against.
            publish_plan_checkpoint(
                projection,
                run_id,
                run_directory=run_directory,
                manifest=saved.manifest,
                secrets=secrets,
            )
            _publish_plan(projection, run_id, saved, secrets)
            _end_saving(plan_step)
            # After the plan is durable and reviewable, before the verification and the
            # write. On the default branch, the team reviews the records left out and applies
            # this run itself; with branch review, only a plan with no operation stops here. A
            # scheduled run whose left-out setting is on writes the remaining records (R5).
            write_remaining = branch_review is not None or (scheduled is not None and scheduled.confirm_left_out)
            stop = _sync_stop(run_id, saved, sync_name, branch_review, scheduled, write_remaining=write_remaining)
            if stop is not None:
                return stop
            verified = execute_run(
                instance,
                operation="verify",
                run_id=run_id,
                base_directory=scratch.root,
                _run_file_mode="sync",
                _require_verified=True,
            )
            assert isinstance(verified, SavedPlan)
            manifest = _verify_registered_apply(
                instance=instance,
                run_id=run_id,
                binding=parameter_binding,
                expected_checksum=verified.manifest.plan_checksum,
                base_directory=scratch.root,
            )
            _require_planned_schema(run_id=run_id, manifest=manifest, models=instance._runtime_models)
            applied = execute_run(
                instance,
                operation="apply",
                run_id=run_id,
                branch=branch,
                expected_checksum=verified.manifest.plan_checksum,
                confirm_writes=True,
                # A run with branch review always writes the remaining records (R11 step 4); a
                # scheduled run to the default branch does when its left-out setting is on (R5).
                confirm_left_out=write_remaining,
                ownership=ownership,
                record_applied=tracker.record_applied,
                base_directory=scratch.root,
                _lock_already_held=True,
                _run_file_mode="sync",
                _apply_progress=StoreApplyProgressObserver(
                    projection, run_id, flow_run_id, total=manifest.operations_count
                ),
            )
            assert isinstance(applied, RunResult)
        # Same order the apply stage publishes in, for the same reason.
        publish_final_checkpoint(projection, run_id, run_directory=run_directory, secrets=secrets)
        result = {**_result_data(applied), "operation": "sync", **_left_out_entry(scheduled)}
        if branch_review is not None:
            # The part of `branch_review` known when the write is committed (data-model.md).
            result["branch_review"] = {"branch": branch_review.branch, "branch_state": "written"}
            branch_review.written = True
        writeback = ExecutionFinishWriteback(
            phase="applied",
            outcome=applied.status,
            finished_at=datetime.now(UTC),
            summary={"sync_name": sync_name, **{key: applied.summary[key] for key in ACTION_KEYS}},
            results=result,
            baseline=_baseline_writeback(verified.manifest),
        )
    return result, writeback


def _left_out_entry(scheduled: _ScheduledRun | None) -> dict[str, Any]:
    """The `left_out` entry of the stage result of a scheduled run; nothing for a run of a person."""
    return {} if scheduled is None else {"left_out": scheduled.left_out}


def _sync_stop(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    run_id: str,
    saved: SavedPlan,
    sync_name: str,
    branch_review: _BranchReview | None,
    scheduled: _ScheduledRun | None,
    *,
    write_remaining: bool,
) -> tuple[dict[str, Any], ExecutionFinishWriteback] | None:
    """Return the end of a `sync` stage after its saved plan, or `None` when the stage goes on to write.

    With branch review, only a plan with no operation ends the stage. On the default branch,
    a plan that leaves out records ends it unless the run writes the remaining records. For a
    scheduled run, the plan's left-out count is recorded first, and the result holds it.
    """
    if scheduled is not None:
        scheduled.left_out = saved.summary().left_out
    if branch_review is not None:
        stop = _branch_review_stop(run_id, saved, sync_name, branch_review)
    else:
        stop = None if write_remaining else _left_out_stop(run_id, saved, sync_name)
    if stop is None or scheduled is None:
        return stop
    result, writeback = stop
    result = {**result, **_left_out_entry(scheduled)}
    return result, writeback.model_copy(update={"results": result})


def _create_run_branch(review: _BranchReview, settings: Mapping[str, Any]) -> None:
    """Build the run's Infrahub client and create its branch, before the destination adapter exists.

    The client is built from the resolved destination settings; building it reads nothing, and
    the destination adapter reads the schema of the run's branch, which must exist first. The
    branch exists before the plan, because the plan is made on the branch it is applied to
    (contracts/branch-review.md, rules 1 and 6).
    """
    review.client = review_ops.build_client(settings, review.branch)
    review_ops.check_default_branch_is_main(review.client)
    review_ops.create_branch(review.client, review.branch)


def _branch_review_stop(
    run_id: str, saved: SavedPlan, sync_name: str, review: _BranchReview
) -> tuple[dict[str, Any], ExecutionFinishWriteback] | None:
    """Record the plan's counts for the proposed change; end the stage when the plan writes nothing.

    The run then deletes its branch, writes nothing and opens no proposed change (FR-022); its
    result says that the branch was removed, and the store moves its branch row to `removed` in
    the same commit. A delete operation counts as no write: the apply never executes a delete,
    so a plan that holds only deletes would leave an empty branch for review.
    """
    summary = saved.summary()
    review.created = summary.by_action.get("create", 0)
    review.updated = summary.by_action.get("update", 0)
    review.left_out = summary.left_out
    if summary.total - summary.deletes_not_executed > 0:
        return None
    review_ops.delete_branch(review.client, review.branch)
    branch = review.branch
    result = {
        "run_id": run_id,
        "operation": "sync",
        "outcome": "no-change",
        "changed": False,
        "summary": dict.fromkeys(ACTION_KEYS, 0),
        "branch_review": {"branch": branch, "branch_state": "removed"},
    }
    writeback = ExecutionFinishWriteback(
        phase="applied",
        outcome="no-change",
        finished_at=datetime.now(UTC),
        summary={"sync_name": sync_name, **dict.fromkeys(ACTION_KEYS, 0)},
        results=result,
    )
    return result, writeback


def left_out_stop_next_action(run_id: str, checksum: str) -> str:
    """The next action of a `sync` that stopped after a plan that leaves out records."""
    return (
        f"Review the plan with `infrahub-sync runs plan {run_id} --problems` and `--left-out`, then apply it "
        f"with `infrahub-sync apply {run_id} --expected-checksum {checksum} --confirm-left-out`."
    )


def _left_out_stop(
    run_id: str, saved: SavedPlan, sync_name: str
) -> tuple[dict[str, Any], ExecutionFinishWriteback] | None:
    """The result and writeback of a `sync` whose plan leaves out records, else `None`.

    The stage ends with phase `planned` and outcome `left-out-review-required`, and its
    result carries `failure`, whose next action the last log line, the run artifact and the
    CLI show (spec 007 FR-012, data-model.md "Stage result `failure` for a stopped `sync`").
    The writeback asks the store to give back the run's write admission in the same commit,
    so the team can apply the reviewed plan once with the confirmation. It carries no
    baseline: nothing was written.
    """
    summary = saved.summary()
    if summary.left_out == 0:
        return None
    failure = {
        "stage": "sync",
        "failure_type": "left_out_review_required",
        "left_out": summary.left_out,
        "next_action": left_out_stop_next_action(run_id, saved.manifest.plan_checksum),
    }
    summary_data = summary.model_dump(mode="json")
    result = {
        "run_id": run_id,
        "stage": "sync",
        "outcome": LEFT_OUT_STOP_OUTCOME,
        "summary": summary_data,
        "failure": failure,
    }
    writeback = ExecutionFinishWriteback(
        phase="planned",
        outcome=LEFT_OUT_STOP_OUTCOME,
        finished_at=datetime.now(UTC),
        summary={"sync_name": sync_name, **summary_data},
        results=result,
        release_write_admission=True,
    )
    return result, writeback


# The errors of a read of the product store: the provider error of the Postgres store, and a driver
# error of the local store.
_STORE_READ_ERRORS: tuple[type[Exception], ...] = (ProductStoreProviderError, sqlite3.Error)


class _DeclarationsWithLoadedAdapter:
    """The declarations of the Sync package, and the declarations of the adapter versions that a run used.

    The failure of a run is classified with the declarations of the adapters that the run used
    (`failure_class`): the request error modules of a registered adapter, such as `pynetbox.` for
    NetBox, are in its adapter file only, not in the Sync package (spec 031). They are the adapter
    version that the run loaded for its source, and the active version of an installed destination
    adapter (spec 036).
    """

    def __init__(self, *loaded: AdapterDeclaration) -> None:
        self._loaded = {declaration.name: declaration for declaration in loaded}

    def get(self, name: str) -> AdapterDeclaration | None:
        """Return the declaration of a loaded adapter for its name, and the packaged one otherwise."""
        return self._loaded.get(name) or _DECLARATIONS.get(name)

    def names(self) -> tuple[str, ...]:
        """Return the names of the packaged declarations and of the loaded adapters, sorted."""
        return tuple(sorted({*_DECLARATIONS.names(), *self._loaded}))


def _failure_declarations(
    projection: ProductProjection, run_id: str, destination: str | None = None
) -> ListedDeclarationSource:
    """Return the declarations that classify the failure of a run.

    They are the declarations of the Sync package, with the declaration of the adapter version that
    the run recorded (`run_adapter_uses`) when it loaded one, and, for a destination adapter
    `destination` that is not part of Sync (spec 036), the declaration of the version that the run
    recorded for its destination, or else of its active version (spec 031, T281). A run
    that loaded none and has no such destination, or a stored declaration that cannot be read,
    gives the declarations of the Sync package alone for that adapter. A read of the product store
    that fails gives them too: the failure record is best effort, and this read must not cost the
    run its record.
    """
    loaded: list[AdapterDeclaration] = []
    try:
        used = projection.read_run_adapter_use(run_id)
        version = None if used is None else projection.read_adapter_version(used.adapter_name, used.adapter_version)
        if version is not None:
            loaded.append(declaration_of(version))
    except AdapterDeclarationError:
        pass
    except Exception as unexpected:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.warning("the adapter version of the failed run could not be read (%s)", type(unexpected).__name__)
    if (
        destination is not None
        and destination not in SYNC_ADAPTER_NAMES
        and destination not in {declaration.name for declaration in loaded}
    ):
        declaration = _destination_declaration(projection, run_id, destination)
        if declaration is not None:
            loaded.append(declaration)
    return _DeclarationsWithLoadedAdapter(*loaded) if loaded else _DECLARATIONS


def _destination_declaration(projection: ProductProjection, run_id: str, destination: str) -> AdapterDeclaration | None:
    """Return the declaration of the destination adapter version of a failed run, else `None`.

    The version is the one that the run recorded with the role `destination`, which an apply, a
    resume and a verify load also after a newer install (spec 031, T281), or else the active version
    of the installed destination adapter. A best-effort read for `_failure_declarations`: no
    version, a stored document that is not a declaration, and a read of the product store that
    fails give `None`.
    """
    try:
        used = projection.read_run_adapter_use(run_id, role=DESTINATION_ROLE)
        version = (
            projection.read_adapter_version(used.adapter_name, used.adapter_version)
            if used is not None and used.adapter_name == destination
            else active_adapter_version(projection, destination)
        )
        return None if version is None else declaration_of(version)
    except (ValueError, TypeError):
        # `AdapterDeclarationError` is a `ValueError`; a stored document that is not a mapping
        # gives a `TypeError` or a `ValueError`.
        return None
    except (RuntimeError, sqlite3.Error) as unexpected:
        # `ProductStoreProviderError` is a `RuntimeError`, as is an active version that has no row.
        logger.warning(
            "the destination adapter version of the failed run could not be read (%s)", type(unexpected).__name__
        )
        return None


def _failure_destination(projection: ProductProjection, run: ProductRun) -> str | None:
    """Return the destination adapter name of the configuration version of a failed run, else `None`.

    The failure record names this destination (spec 036, FR-020). A run without a configuration
    version, a version that is not found or not a sync configuration, and a read of the product store that
    fails give `None`, and the record keeps its default: the read is best effort, like
    `_failure_declarations`, and must not cost the run its record.
    """
    if run.config_id is None or run.registry_version is None:
        return None
    try:
        stored = projection.lookup_configuration_version(run.config_id, run.registry_version).value
        if stored is None:
            return None
        return parse_stored_sync_configuration(
            stored.declared_content
        ).sync_configuration.configuration.destination.name
    # `SyncConfigurationParseError` covers `RemovedCredentialFormatError`, a version stored in the
    # removed credential format.
    except (LookupError, SyncConfigurationParseError, *_STORE_READ_ERRORS) as unexpected:
        logger.warning("the destination of the failed run could not be read (%s)", type(unexpected).__name__)
        return None


def _failure_evidence(  # pylint: disable=too-many-arguments
    stage: ServiceStage,
    exc: Exception,
    *,
    outcome: str,
    record: ApplyRecord | None,
    secrets: Sequence[str],
    resumable: bool = False,
    active_run_id: str | None = None,
    active_run_ended: bool = False,
    declarations: ListedDeclarationSource | None = None,
    destination_adapter: str | None = None,
) -> dict[str, Any]:
    """Describe one failure, with whatever is known about what it wrote.

    The failure's operator cause is recorded too, when it has one: see `operator_cause`. Every
    record carries the spec 007 fields of `failure_record` (ADR 0021): the failure type, the
    system involved and the allowlisted values the failure names. Where `operator_cause`
    records no cause or next action, the fixed template of the failure type supplies it.

    A failure raised by the engine carries its own partial record; a failure raised after
    the engine returned — a sidecar write, the guard's release, the product commit — carries
    none, and the scope's record is what that one wrote. The engine's record also holds the
    plan's operation count and the failed operation's action, kind and identity.

    `resumable` is true when the run's write stopped part-way and the run keeps its saved plan
    (spec 016); a template's next action then names `verify` and `runs resume`.

    `active_run_id` is the run that held the configuration's write guard when this write's
    wait for it ended (`_active_write_run`): the candidate comes from the label of the session
    that held the lock and is confirmed in the run records. `failure_record` records it for
    that failure only. `active_run_ended` is true when that run's write had ended before this
    write started waiting; it selects the cause and next action and is not recorded.

    `destination_adapter` is the destination adapter name of the run's configuration
    (`_failure_destination`); `None` keeps the default of `failure_record`.
    """
    evidence: dict[str, Any] = {
        "stage": stage,
        "outcome": outcome,
        "error_type": type(exc).__name__,
        # The class the wrapper was raised from. Every designed refusal the apply path
        # recognises is reported as one `OperationApplyFailedError`, so the wrapper alone
        # cannot tell an unkeyed render from a peer that matched nothing or from a
        # destination's own rejection; the immediate cause only, because the apply path wraps
        # exactly once.
        #
        # ADR 0021: the record holds the class name of the immediate cause and the allowlisted
        # fields of `failure_record` (the failure type, the system, Infrahub's error code, node
        # kind, attribute and own message of a rejected write, the kind, record and field a
        # typed Sync error names, the apply progress) and fixed template text filled with them.
        # It never holds the text of any other error: an adapter's, an HTTP library's or a
        # parser's text can carry an address, a header or a credential. Spec 036 (T031) quotes two
        # texts of another system, redacted and capped: the start of the body of a destination's
        # answer to a failed write (`destination_response`), and the allow-listed Pydantic message of the first
        # error of a read whose record failed an adapter's model, in `cause`.
        "cause_type": None if exc.__cause__ is None else type(exc.__cause__).__name__,
    }
    if isinstance(exc, UnsupportedSyncStoreError):
        evidence.update(reason=UNSUPPORTED_STORE_REASON, message=UNSUPPORTED_STORE_MESSAGE)
    # A run that could not load its registered adapter (spec 031): the cause code, the adapter
    # name and version, and the code and location of each finding. Never a message of a finding.
    evidence.update(adapter_load_details(exc))
    evidence.update(operator_cause(exc, secrets, destination_adapter=destination_adapter or APPLY_DESTINATION_ADAPTER))
    if resumable:
        evidence.update(
            resumable_next_action(exc, secrets, declarations=_DECLARATIONS if declarations is None else declarations)
        )
    evidence.update(
        _structured_cause(
            stage,
            exc,
            secrets,
            evidence,
            resumable=resumable,
            active_run_id=active_run_id,
            active_run_ended=active_run_ended,
            declarations=declarations,
            destination_adapter=destination_adapter,
        )
    )
    answer = evidence.get("destination_response")
    if answer:
        # The destination's own reason for refusing the write, which the HTTP error's text does not
        # hold (spec 036, T031). Already redacted, stripped of control characters and capped.
        logger.warning(
            "the destination %s answered the failed write of the %s stage with: %s",
            destination_adapter or APPLY_DESTINATION_ADAPTER,
            stage,
            answer,
        )
    if stage in ("verify", *_SAVED_PLAN_WRITE_STAGES):
        # The pre-write check a verify or an apply failed on, by name, so an operator reads
        # which check refuses the apply, and both stages name the same one (SC-004). Both
        # rehydrate the plan checkpoint first. Names from this repository's own vocabulary,
        # never a message.
        named = ("checkpoint",) if isinstance(exc, CheckpointUnavailableError) else failed_checks(exc)
        if named:
            evidence["failed_checks"] = list(named)
    if (
        stage in _SAVED_PLAN_WRITE_STAGES
        and isinstance(exc, RegisteredPlanVerificationError)
        and exc.recovery_action is not None
    ):
        evidence["recovery_action"] = exc.recovery_action
    written = effective_apply_record(exc, record)
    if written is not None:
        evidence.update(written.as_summary_keys())
        # Each refused operation's message and identity capped and redacted again with the run's
        # secrets, whatever the destination did (spec 039, T023).
        evidence["failed_operations"] = failed_operations_evidence(written, secrets)
        evidence.update(apply_progress(written))
    return evidence


def _structured_cause(  # pylint: disable=too-many-arguments
    stage: str,
    exc: Exception,
    secrets: Sequence[str],
    recorded: Mapping[str, Any],
    *,
    resumable: bool = False,
    active_run_id: str | None = None,
    active_run_ended: bool = False,
    declarations: ListedDeclarationSource | None = None,
    destination_adapter: str | None = None,
) -> dict[str, Any]:
    """The `failure_record` fields, keeping the cause and next action `operator_cause` recorded.

    `failure_record` reads typed values only, but an unexpected shape must not cost the run its
    whole failure record (`_record_failure` stores nothing when building it raises), so any
    error here records `internal_error`. `destination_adapter`, when given, is the destination
    that the record names (spec 036, FR-020).
    """
    try:
        fields = failure_record(
            stage,
            exc,
            secrets=secrets,
            declarations=_DECLARATIONS if declarations is None else declarations,
            resumable=resumable,
            active_run_id=active_run_id,
            active_run_ended=active_run_ended,
            destination_adapter=APPLY_DESTINATION_ADAPTER if destination_adapter is None else destination_adapter,
        )
    except Exception as unexpected:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.warning("failure record fields could not be built (%s)", type(unexpected).__name__)
        fields = dict.fromkeys(FAILURE_RECORD_KEYS)
        fields["failure_type"] = "internal_error"
    for key in ("cause", "next_action"):
        if recorded.get(key):
            fields.pop(key, None)
    return fields


def effective_apply_record(exc: Exception, record: ApplyRecord | None) -> ApplyRecord | None:
    """The record that describes this failure: the one the error carries, else the scope's.

    A failure raised by the engine carries its own partial record; one raised after the
    engine returned carries none, and the scope's record is what that one wrote. Resolved in
    one place because the ambiguity verdict and the recorded evidence must agree about what
    was written — reading different records is how a run gets an outcome its own evidence
    contradicts.
    """
    carried = getattr(exc, "apply_record", None)
    return carried if isinstance(carried, ApplyRecord) else record


def _active_write_run(projection: ProductProjection, stored: ProductRun, exc: Exception) -> tuple[str | None, bool]:
    """The run that held the configuration's write guard when this write's wait for it ended.

    Returns `(run_id, ended)`, or `(None, False)` when the run is not known. Only an
    `ApplyGuardContentionError` carries a candidate: the run ID parsed from the label of the
    session that held the lock. The candidate is accepted only when it is not the failing run
    and the run records hold a run of the same configuration with that ID. The error's text
    is never read. A lookup that fails gives `(None, False)`, so the failure record is still
    stored and says the run is not known.

    `ended` is true only when the run has no claimed, open write and its last write ended
    before this write started waiting (`_wait_started_at`). A run whose write ended during the
    wait may have released the lock and recorded its verdict after the lock timeout, so it is
    reported as writing; telling the operator to stop a healthy worker would be wrong.
    """
    if not isinstance(exc, ApplyGuardContentionError) or stored.config_id is None:
        return None, False
    candidate = exc.holder_run_id
    if candidate is None or candidate == stored.run_id:
        return None, False
    try:
        state = projection.write_holder_state(candidate, stored.config_id)
        if state is None:
            return None, False
        ended = not state.writing and state.write_ended_at is not None and state.write_ended_at < _wait_started_at(exc)
    except Exception as unexpected:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.warning("the run that holds the write guard could not be looked up (%s)", type(unexpected).__name__)
        return None, False
    return candidate, ended


def _wait_started_at(exc: ApplyGuardContentionError) -> datetime:
    """When the failing write started waiting for the guard.

    The guard stamps it as the time it took immediately before sending the lock request. Without
    that stamp, the earliest moment the wait can have started is used: now, minus the largest
    accepted deadline and the holder lookup's own bound. An earlier start reports fewer runs
    as ended, so the estimate errs toward "writing".
    """
    if exc.wait_started_at is not None:
        return exc.wait_started_at
    return datetime.now(UTC) - timedelta(seconds=MAX_DEADLINE_SECONDS + HOLDER_LOOKUP_TIMEOUT_SECONDS)


@dataclass(frozen=True)
class RecordedFailure:
    """What `_record_failure` stored: the run's terminal outcome and the failure's next action.

    `cause` is the cause `operator_cause` recorded, for a known error class only; a cause from
    a `failure_record` template is not repeated here.
    """

    outcome: Literal["failed", "ambiguous"]
    next_action: str | None
    cause: str | None = None


def _next_step(run_id: str, next_action: str | None) -> str:
    """The operator's next step: the failure's next action, else reading the run's record."""
    return next_action or f"`infrahub-sync runs show {run_id}`"


def final_log_line(run_id: str, stage: str, outcome: str, next_action: str | None) -> str:
    """The last log line of a stage: its outcome and the operator's next step.

    Without a next action from the failure, the next step is to read the run's record.
    """
    return f"service run {run_id} stage={stage} outcome={outcome}; next step: {_next_step(run_id, next_action)}"


def result_next_action(result: dict[str, Any]) -> str | None:
    """The next action a successful stage's result carries for its failure, if any.

    The CLI reads the same `failure.next_action` field from the stored result.
    """
    failure = result.get("failure")
    if not isinstance(failure, dict):
        return None
    next_action = failure.get("next_action")
    return next_action if isinstance(next_action, str) and next_action else None


def _record_failure(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    run_id: str,
    stage: ServiceStage,
    exc: Exception,
    run_logger: RunLogger,
    secrets: Sequence[str],
    projection: ProductProjection,
    flow_run_id: str,
    worker_id: str,
    *,
    dispatch_started: bool,
    record: ApplyRecord | None,
    left_out: int | None = None,
) -> RecordedFailure | None:
    """Best-effort durable product evidence without masking the worker failure.

    Returns the stored outcome and next action, or `None` when nothing was stored.

    `left_out` is the plan's count of records left out of a scheduled run that failed after
    its plan; the results and the result event then hold it (spec 021 FR-005).

    `dispatch_started` is the one thing this boundary cannot re-derive: only the stage
    that ran knows whether it proved its hold and began a destination operation. Before
    that point a failure is an ordinary failed run; after it, nothing can claim the
    destination was left untouched, so the verdict is interrupted/ambiguous and the store
    records that the run requires reconciliation in the same transaction.

    A record that **names a failing operation** is the sharper account, and it overrides
    `dispatch_started` for exactly that case: the write surface knows whether that operation
    reached a mutation, and a refusal it raised before the write leaves nothing to
    reconcile. So a named failing operation is ambiguous only where its reach is unknown
    (S6). Everything else keeps the `dispatch_started` rule — including a **completed**
    record attached to a post-write failure, where the operations did write and the
    interruption came afterwards, in `record_applied`, the sidecar transition, the product
    commit or the final ownership proof.
    """
    try:
        stored = projection.lookup_run(run_id).value
        if stored is None:
            return None
        described = effective_apply_record(exc, record)
        # A record that names a failed operation is read whole: with groups (spec 039), another
        # refused operation, or an operation sent and not confirmed, may have written while the
        # named one did not.
        ambiguous = (
            described.may_have_partially_written
            if described is not None and described.failed_operation is not None
            else dispatch_started
        )
        terminal_state, terminal_outcome = ("interrupted", "ambiguous") if ambiguous else ("failed", "failed")
        # The run keeps its saved plan when this failure leaves it interrupted, or when it was
        # already interrupted, as for a failed `verify` or a resume that failed before its first
        # write: the next step is `verify`, then `runs resume` (spec 016), not a new plan.
        resumable = stored.phase != "cancelled" and (ambiguous or stored.reconciliation_required)
        active_run_id, active_run_ended = _active_write_run(projection, stored, exc)
        destination = _failure_destination(projection, stored)
        evidence = _failure_evidence(
            stage,
            exc,
            outcome=terminal_outcome,
            record=record,
            secrets=secrets,
            resumable=resumable,
            active_run_id=active_run_id,
            active_run_ended=active_run_ended,
            declarations=_failure_declarations(projection, run_id, destination),
            destination_adapter=destination,
        )
        # The execution that wrote the record: results are merged, so a later execution of the
        # same purpose that never records a failure leaves this record in place (spec 016,
        # research R11). The progress view uses a record only when it names the latest write.
        evidence["flow_run_id"] = flow_run_id
        if stage in WRITE_PURPOSES:
            # The highest position an earlier write execution of the run sent: a later execution of
            # the same purpose replaces that execution's record, so this one carries what it named
            # (second code review of 2026-12-16, data-model.md "Uncertain window").
            evidence["carried_last_sent_position"] = earlier_last_sent_position(stored, flow_run_id)
        results: dict[str, Any] = {f"{stage}_failure": evidence}
        if left_out is not None:
            results["left_out"] = left_out
        if stage == "verify":
            writeback: ExecutionWriteback = ExecutionMergeWriteback(results=results)
        else:
            partial = {
                key: evidence[key]
                for key in (
                    "applied_operations",
                    "skipped_delete_operations",
                    "skipped_delete_count",
                    "failed_operation",
                    "failed_operation_wrote",
                    "may_have_partially_written",
                    "failed_operations",
                    "unconfirmed_operations",
                    "last_sent_position",
                    "transient_resends",
                )
                if key in evidence
            }
            writeback = ExecutionFinishWriteback(
                phase=f"{stage}-interrupted" if ambiguous else f"{stage}-failed",
                outcome=terminal_outcome,
                finished_at=datetime.now(UTC),
                summary={**stored.summary, "failed_stage": stage, **partial},
                results={**stored.results, **results},
            )
        # Built before the commit: a receipt lookup error falls back to the run's actor
        # rather than losing the failure evidence.
        event = _stage_event(projection, stored, flow_run_id, stage, terminal_outcome, run_logger, left_out=left_out)
        committed = projection.commit_claimed_execution(
            run_id,
            flow_run_id,
            worker_id=worker_id,
            terminal_at=datetime.now(UTC),
            terminal_state=terminal_state,
            terminal_outcome=terminal_outcome,
            writeback=writeback,
            event=event,
            secrets=secrets,
        )
    except Exception as persistence_error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        run_logger.log(
            logging.WARNING,
            "service failure evidence could not be persisted (%s)",
            type(persistence_error).__name__,
        )
        return None
    if not committed:
        # The store refused the commit because this worker no longer holds the execution, so
        # nothing was recorded and the failure takes the unrecorded path.
        run_logger.log(
            logging.WARNING, "service failure evidence was not recorded: this worker no longer holds the execution"
        )
        return None
    next_action = evidence.get("next_action")
    # The worker's ERROR line and its returned `Failed` state repeat only a cause that
    # `operator_cause` recorded (spec 012); a cause from a `failure_record` template stays in
    # the record, and the failure keeps the sanitized raise.
    cause = operator_cause(exc, secrets, destination_adapter=destination or APPLY_DESTINATION_ADAPTER).get("cause")
    return RecordedFailure(
        outcome=terminal_outcome,
        next_action=next_action if isinstance(next_action, str) and next_action else None,
        cause=cause if isinstance(cause, str) and cause else None,
    )


def known_failure_line(run_id: str, recorded: RecordedFailure | None) -> str | None:
    """The one ERROR line for a failure whose recorded evidence has a cause, else `None`.

    The same text is the message of the `Failed` state the flow returns. Without a next action
    from the failure, the next step is to read the run's record, as in the last log line.
    """
    if recorded is None or recorded.cause is None:
        return None
    return f"{recorded.cause} Next step: {_next_step(run_id, recorded.next_action)}"


def _publish_run_summary(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    projection: ProductProjection,
    run_id: str,
    stage: str,
    outcome: str,
    next_action: str | None,
    secrets: Sequence[str],
    run_logger: RunLogger,
    *,
    prefect_context: bool,
) -> None:
    """Publish the stage's run summary artifact, with the outcome and next action of its last line.

    Only a real Prefect flow run has a place to publish it; elsewhere this does nothing.
    """
    if not prefect_context:
        return
    publish_run_artifact(
        projection,
        run_id,
        stage,
        outcome=outcome,
        next_action=next_action,
        secrets=secrets,
        run_logger=run_logger,
        create=create_markdown_artifact,
    )


def _failure_exit(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    run_id: str,
    stage: str,
    failure: Exception,
    recorded: RecordedFailure | None,
    lines: SyncFlowLines,
    secrets: list[str],
    projection: ProductProjection,
    *,
    prefect_context: bool,
) -> State[Any]:
    """End a failed stage: write its lines and artifact, clear the secrets, then fail the flow run.

    A failure whose recorded evidence has a cause writes one ERROR line, `<cause> Next step:
    <next_action>`, and returns `Failed` with the same text, so no traceback passes through
    Prefect's engine. Any other failure writes its class name as the ERROR line and raises its
    sanitized copy.

    The lines and the artifact are written before `secrets.clear()`, so they are redacted with
    this stage's secrets. A recorded failure reports the outcome the store holds. An unrecorded
    failure reports `failed` and points at `runs show`, while the store keeps the run
    nonterminal for reconciliation to decide.
    """
    if recorded is None:
        outcome, next_action = "failed", None
    else:
        outcome, next_action = recorded.outcome, recorded.next_action
    known = known_failure_line(run_id, recorded)
    try:
        # Best-effort: neither the lines nor the artifact may replace the stage's failure.
        with suppress(Exception):
            lines.log(logging.ERROR, "%s", type(failure).__name__ if known is None else known)
        with suppress(Exception):
            lines.info(final_log_line(run_id, stage, outcome, next_action))
            _publish_run_summary(
                projection, run_id, stage, outcome, next_action, secrets, lines, prefect_context=prefect_context
            )
        if known is not None:
            return Failed(message=redact(known, secrets))
        # Rebuilt after the original exception context exits.
        sanitized = sanitize_exception_chain(failure, secrets)
    finally:
        secrets.clear()
    raise sanitized


def _service_run_name() -> str:
    """The run's title, set by Prefect when the run starts."""
    parameters = current_flow_run.parameters
    return run_name(parameters.get("stage"), parameters.get("configuration_name"))


@flow(name=SERVICE_FLOW_NAME, flow_run_name=_service_run_name)
def service_sync_run(  # pylint: disable=too-many-positional-arguments,too-many-locals
    run_id: str | None = None,
    stage: ServiceStage | DestinationCheckStage = "sync",
    config_id: str | None = None,
    registry_version: int | None = None,
    configuration_checksum: str | None = None,
    branch: str | None = None,
    expected_checksum: str | None = None,
    confirm_writes: bool = False,
    configuration_name: str | None = None,
    confirm_left_out: bool = False,
    schedule_id: str | None = None,
    check_id: str | None = None,
) -> dict[str, Any] | State[Any]:
    """Execute one API-reserved stage or one scheduled start, and publish its durable product data.

    `configuration_name` is the configuration's readable name, used only for the run's
    title; the configuration is identified by `config_id`. `confirm_left_out` is the apply
    request's confirmation that the records the plan leaves out were reviewed; the engine
    checks it again (spec 007 research R10).

    A flow run of the Sync API carries `run_id`. A flow run of a Prefect schedule carries
    `schedule_id` and the stage `sync` instead: the worker admits its start first and, when
    the start runs, executes the `sync` stage of the run that the admission created
    (spec 021, research R2). A start that creates no run ends the flow run as completed.

    A flow run of a destination check job carries `check_id` and the stage `destination-check`
    instead, and no run (spec 036, FR-022): see `_destination_check`.

    A refused execution claim, and a failure whose recorded evidence has a cause, end the flow
    run with a returned `Failed` state, so no traceback passes through Prefect's engine; any
    other failure raises its sanitized copy (plan.md, "Failure exit for known error classes").

    The whole flow run executes inside one redaction scope. Its list is the run's redaction
    registry: the log bridge and the failure boundary read it at each use, and a value that the
    Sync API releases to the run is added to it by `execution.register_secret_values` before the
    code that received it returns it (spec 027, research R6).
    """
    del configuration_name
    with redaction_scope() as secrets:
        if check_id is not None or stage == "destination-check":
            return _destination_check(check_id, stage, run_id=run_id, schedule_id=schedule_id, secrets=secrets)
        return _service_sync_run(
            run_id,
            stage,
            config_id,
            registry_version,
            configuration_checksum,
            branch,
            expected_checksum,
            confirm_writes=confirm_writes,
            confirm_left_out=confirm_left_out,
            schedule_id=schedule_id,
            secrets=secrets,
        )


@worker_claim_scope()
def _destination_check(
    check_id: str | None,
    stage: str,
    *,
    run_id: str | None,
    schedule_id: str | None,
    secrets: list[str],
) -> dict[str, Any] | State[Any]:
    """Run one destination check job: claim it with the proof of this flow run, check, record the outcome.

    The job is not a run (spec 036, FR-022, research R8). The worker claims the row of the job with
    a fresh proof, whose verifier only the store keeps; the Sync API releases the destination
    credential of the job to that claim only (constitution 4.1.0, Principle VI). The check itself is
    `destination_check_job.run_destination_check`. A check that cannot give a result is failed with
    a failure type; the flow run then ends with a returned `Failed` state and no traceback.

    A newer check can replace this one before the claim or during the read. The store then refuses
    the claim or the end of the check, and in the same transaction stops counting the check for the
    limit of the account that started it (`destination_checks.CHECK_ACCOUNT_LIMIT`), because this
    flow run ends without another read.
    """
    run_logger, prefect_context = _run_logger()
    lines = SyncFlowLines(run_logger, secrets)
    if check_id is None or stage != "destination-check" or run_id is not None or schedule_id is not None:
        return _refused_flow_run(
            lines, "a destination check flow run carries check_id, the stage destination-check, and no run"
        )
    worker_id = _canonical_uuid(os.environ.get("PREFECT__WORKER_ID"))
    flow_run_id = _prefect_flow_run_id()
    if worker_id is None:
        raise RuntimeError(_WORKER_EXECUTION_ID_INVALID)
    _require_current_worker_identity(flow_run_id, worker_id)
    proof = current_claim_proof()
    assert proof is not None
    projection = _runtime()
    if not projection.claim_destination_check(check_id, worker_id=worker_id, flow_run_id=flow_run_id, proof=proof):
        return _refused_flow_run(lines, f"destination check {check_id} is not queued; nothing was checked")
    job = projection.read_destination_check(check_id)
    assert job is not None
    # As a stage of a run does after its claim: the secrets of the worker's own environment join the
    # registry, so the findings and the lines of the check are redacted with them too.
    merge_secret_values(secrets, collect_secret_values())
    result: dict[str, Any] | None = None
    failure: CheckFailure | None = None
    try:
        with (
            stage_scratch("destination-check") as scratch,
            _remote_log_bridge(run_logger, prefect_context=prefect_context, secrets=secrets),
        ):
            result = run_destination_check(
                projection,
                job,
                flow_run_id=flow_run_id,
                scratch=scratch.root,
                settings=with_stored_source_install(_adapter_load_settings()),
                secrets=secrets,
            )
    except DestinationCheckFailedError as failed:
        failure = failed.failure
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # Only the class: the text of an error can hold text of the destination.
        lines.log(logging.ERROR, "destination check %s failed (%s)", check_id, type(exc).__name__)
        failure = "internal_error"
    recorded = projection.finish_destination_check(
        check_id, worker_id=worker_id, flow_run_id=flow_run_id, proof=proof, result=result, failure=failure
    )
    if failure is not None or not recorded:
        outcome = failure or "claim-lost"
        return _refused_flow_run(lines, f"destination check {check_id} ended without a result ({outcome})")
    # Only a sync configuration check holds how the destination read ended; a version check holds no such outcome.
    read = None if result is None else result.get("destination_read")
    lines.info(f"destination check {check_id} done" + ("" if read is None else f": destination read {read}"))
    return {"check_id": check_id, "state": "done"}


@worker_claim_scope()
def _service_sync_run(  # pylint: disable=too-many-positional-arguments,too-many-locals
    run_id: str | None,
    stage: ServiceStage,
    config_id: str | None,
    registry_version: int | None,
    configuration_checksum: str | None,
    branch: str | None,
    expected_checksum: str | None,
    *,
    confirm_writes: bool,
    confirm_left_out: bool,
    schedule_id: str | None,
    secrets: list[str],
) -> dict[str, Any] | State[Any]:
    """Run the body of `service_sync_run` with the run's redaction registry, `secrets`."""
    run_logger, prefect_context = _run_logger()
    # Every line this function writes itself goes through `lines`; the bridge below forwards
    # the `infrahub_sync` logger tree with the same prefix.
    lines = SyncFlowLines(run_logger, secrets)
    failure: Exception | None = None
    if (run_id is None) is (schedule_id is None):
        return _refused_flow_run(lines, "a service flow run carries exactly one of run_id and schedule_id")
    if schedule_id is not None and stage != "sync":
        return _refused_flow_run(lines, f"a flow run of schedule {schedule_id} runs the stage sync, not {stage}")
    projection = _runtime()
    if schedule_id is not None:
        admitted = _admit_scheduled_flow_run(projection, schedule_id, lines)
        if not isinstance(admitted, _Execution):
            return _run_again_later(admitted, lines) if admitted.is_scheduled() else admitted
        execution = admitted
        assert execution.schedule_operation is not None
        stage = execution.schedule_operation
    else:
        assert run_id is not None
        try:
            flow_run_id, worker_id = _claim_current_execution(projection, run_id, stage)
        except ExecutionClaimRefusedError as refused:
            # Put the recovery guidance in the flow run log, where an operator who
            # pressed Retry looks for it, then fail the flow run with a returned state,
            # so Prefect's engine does not log the refusal a second time with a traceback.
            return _refused_flow_run(lines, str(refused))
        execution = _Execution(
            run_id=run_id,
            flow_run_id=flow_run_id,
            worker_id=worker_id,
            config_id=config_id,
            registry_version=registry_version,
            configuration_checksum=configuration_checksum,
            branch=branch,
            confirm_writes=confirm_writes,
        )
    run_id, flow_run_id, worker_id = execution.run_id, execution.flow_run_id, execution.worker_id
    merge_secret_values(secrets, collect_secret_values())
    # Owned here rather than by the stage, so the failure boundary can read it however the
    # stage ended.
    tracker = WriteDispatchTracker()
    # Owned here, as `tracker` is: the stored credential values of this stage execution, asked
    # from the Sync API once, inside the stage, after the claim above.
    credentials = _RunCredentials(run_id, flow_run_id)
    # Owned here, as `tracker` is, so the failure boundary can store the part that was running
    # before it commits the verdict, after which the store refuses the write (research R13).
    plan_step = StorePlanStepObserver(projection, run_id, flow_run_id) if stage in ("plan", "sync") else None
    try:
        # One new private root per stage, released before this worker reports anything.
        # Everything the stage needs from its predecessor arrives through product
        # storage, so nothing here has to survive the stage that created it.
        with (
            stage_scratch(stage) as scratch,
            # Left before the scratch root is removed: the directory of the adapter file leaves
            # the import path, also when it is below another directory (spec 031).
            _loaded_adapters_released(),
            _remote_log_bridge(run_logger, prefect_context=prefect_context, secrets=secrets),
        ):
            result, writeback = _execute_stage(
                run_id,
                stage,
                execution.config_id,
                execution.registry_version,
                execution.configuration_checksum,
                execution.branch,
                expected_checksum,
                confirm_writes=execution.confirm_writes,
                secrets=secrets,
                projection=projection,
                tracker=tracker,
                scratch=scratch,
                flow_run_id=flow_run_id,
                confirm_left_out=confirm_left_out,
                plan_step=plan_step,
                branch_review=execution.branch_review,
                scheduled=execution.scheduled,
                credentials=credentials,
            )
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        failure = exc
    record_terminal = True
    # The plan's left-out count, for the result event of a scheduled run; `None` before the plan.
    left_out = None if execution.scheduled is None else execution.scheduled.left_out
    if failure is None:
        try:
            _commit_success(
                projection,
                run_id,
                flow_run_id,
                stage=stage,
                worker_id=worker_id,
                writeback=writeback,
                secrets=secrets,
                run_logger=lines,
                left_out=left_out,
            )
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            failure = exc
            # A read stage whose success did not store stays nonterminal on purpose: it
            # wrote nothing, so reconciliation decides it rather than this worker.
            record_terminal = stage in _WRITE_STAGES
    if failure is not None:
        # The one exit for the whole managed write scope. Everything after the first proven
        # dispatch reaches it — a failed operation, a lost hold, a sidecar that could not
        # record the applied transition, a release that could not be confirmed, and a
        # product commit that did not store its success — so all of them commit the same
        # ambiguous verdict, the same evidence, the record the scope kept, and
        # `reconciliation_required` together.
        if plan_step is not None:
            # Before the verdict: the part that was running stays the running part, and the
            # run response returns it stopped at the verdict time (spec 019 FR-016).
            plan_step.stopped()
        recorded = None
        if record_terminal:
            recorded = _record_failure(
                run_id,
                stage,
                failure,
                lines,
                secrets,
                projection,
                flow_run_id,
                worker_id,
                dispatch_started=tracker.dispatch_started,
                record=tracker.applied_record,
                left_out=left_out,
            )
        return _failure_exit(
            run_id,
            stage,
            failure,
            recorded,
            lines,
            secrets,
            projection,
            prefect_context=prefect_context,
        )
    # After the commit, outside the scope whose failures make the write ambiguous: a failure
    # here changes nothing of the write's verdict (research R11 steps 5 and 6).
    _finish_branch_review(projection, run_id, execution.branch_review, secrets, lines)
    outcome, next_action = str(result["outcome"]), result_next_action(result)
    lines.info(final_log_line(run_id, stage, outcome, next_action))
    _publish_run_summary(
        projection, run_id, stage, outcome, next_action, secrets, lines, prefect_context=prefect_context
    )
    return result


def proposed_change_title(schedule_name: str, start: datetime) -> str:
    """The title of the proposed change of a scheduled run (contracts/branch-review.md)."""
    return f"Scheduled sync {schedule_name} {start.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


def proposed_change_description(run_id: str, review: _BranchReview) -> str:
    """The description of the proposed change: the run, the configuration and the plan's counts, no source data."""
    description = (
        f"Infrahub Sync scheduled run {run_id} of configuration {review.config_id}, "
        f"version {review.registry_version}.\n\n"
        f"Records to create: {review.created}. Records to update: {review.updated}. "
        f"Records left out: {review.left_out}."
    )
    if review.left_out:
        description += (
            "\n\nThe records left out were not written to this branch. "
            f"Review them with `infrahub-sync runs plan {run_id} --left-out`."
        )
    return description


def _kept_cause(state: str) -> BranchReviewKeptCause:
    """Why an earlier proposed change that the close left in place is kept."""
    if state == "approved":
        return "approved"
    if state in ("merged", "merging"):
        return "merged"
    if state == "missing":
        return "missing"
    return "closed"


def _replace_earlier(client: Any, earlier: ScheduleBranch, comment: str) -> BranchReviewKeptCause | None:
    """Close the proposed change of an earlier run, if any, then delete its branch (rule 7).

    Returns `None` when the earlier run was replaced, else why it is kept: a proposed change
    that a person approved, merged or closed is left in place with its branch (FR-021).
    """
    if earlier.proposed_change_id is not None:
        closed = review_ops.close_proposed_change(client, earlier.proposed_change_id, comment)
        if not closed.closed_now:
            return _kept_cause(closed.state)
    review_ops.delete_branch(client, earlier.branch)
    return None


def _log_unexpected_branch_review_error(run_id: str, step: str, exc: Exception) -> None:
    """Log an error of a branch review step that is not one of the typed errors, with its class only."""
    logger.error("branch_review.unexpected_error run_id=%s step=%s error_class=%s", run_id, step, type(exc).__name__)


def _record_branch_review_outcome(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    projection: ProductProjection,
    outcome: BranchReviewOutcome,
    events: Sequence[AuditEvent],
    earlier_events: Mapping[str, Sequence[AuditEvent]],
    secrets: Sequence[str],
    lines: SyncFlowLines,
) -> BranchReviewOutcome | None:
    """Save the second part of `branch_review` and its events; return what was saved, or `None`.

    The write is committed, so no failure of the save may fail the flow run or skip its summary:
    a store error (`ProductStoreProviderError`), a driver error of the local store, or any other
    error is logged with its class only, and the identifier of the proposed change goes to the
    logs, so a person can find it in Infrahub.
    """
    try:
        return projection.record_branch_review_outcome(
            outcome, events=events, earlier_events=earlier_events, secrets=secrets
        )
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.error(  # noqa: TRY400 - the class only: the text of a store error can hold an address.
            "branch_review.outcome_not_recorded run_id=%s proposed_change_id=%s failure=%s error_class=%s",
            outcome.run_id,
            outcome.proposed_change_id,
            outcome.failure,
            type(exc).__name__,
        )
        lines.log(
            logging.ERROR,
            "run %s could not record its branch review (%s); the write is kept, and the proposed change is %s",
            outcome.run_id,
            type(exc).__name__,
            outcome.proposed_change_id or "not opened",
        )
        return None


def _finish_branch_review(
    projection: ProductProjection,
    run_id: str,
    review: _BranchReview | None,
    secrets: Sequence[str],
    lines: SyncFlowLines,
) -> None:
    """Run steps 5 and 6 for a run with branch review that wrote to its branch; nothing otherwise."""
    if review is not None and review.written:
        _open_and_replace(projection, run_id, review, secrets, lines)


def _open_and_replace(  # pylint: disable=too-many-locals
    projection: ProductProjection,
    run_id: str,
    review: _BranchReview,
    secrets: Sequence[str],
    lines: SyncFlowLines,
) -> None:
    """Open the run's proposed change, then replace the schedule's earlier branches (R11 steps 5 and 6).

    A failure is recorded as `branch_review.failure` and as the event `proposed_change_failed`
    with its failure class, never its text, and does not change the run's verdict. When the
    proposed change cannot be opened, no earlier branch is replaced: the run's own branch stays
    `pending`, and the next successful run of the schedule replaces it with the others. The
    second part of `branch_review` and its events are saved with one store call.
    """

    def event(event_type: str, outcome: str, details: EventDetails) -> AuditEvent:
        return schedule_event(
            event_type=event_type,
            actor=review.owner,
            operation="sync",
            reason=None,
            outcome=outcome,
            schedule_id=review.schedule_id,
            config_id=review.config_id,
            registry_version=review.registry_version,
            run_id=run_id,
            details=details,
        )

    events: list[AuditEvent] = []
    earlier_events: dict[str, list[AuditEvent]] = {}
    failure: str | None = None
    replaced: list[str] = []
    kept: list[BranchReviewKept] = []
    try:
        proposed_change_id: str | None = review_ops.open_proposed_change(
            review.client,
            branch=review.branch,
            title=proposed_change_title(review.schedule_name, review.scheduled_start_at),
            description=proposed_change_description(run_id, review),
        )
    except _BRANCH_REVIEW_ERRORS as exc:
        proposed_change_id = None
        failure = failure_class(exc, declarations=_DECLARATIONS)
        events.append(
            event(SCHEDULE_PROPOSED_CHANGE_FAILED, "failed", EventDetails(branch=review.branch, cause=failure))
        )
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # The write is committed: no failure of this step may fail the flow run, change the
        # write's verdict or skip the run summary. The failure is recorded as `internal_error`.
        _log_unexpected_branch_review_error(run_id, "open", exc)
        proposed_change_id = None
        failure = failure_class(exc, declarations=_DECLARATIONS)
        events.append(
            event(SCHEDULE_PROPOSED_CHANGE_FAILED, "failed", EventDetails(branch=review.branch, cause=failure))
        )
    else:
        details = EventDetails(branch=review.branch, proposed_change_id=proposed_change_id)
        events.append(event(SCHEDULE_PROPOSED_CHANGE_OPENED, "opened", details))
        comment = f"Replaced by {proposed_change_id} (run {run_id})"
        for earlier in review.earlier_branches:
            about = EventDetails(
                branch=earlier.branch, proposed_change_id=earlier.proposed_change_id, replaced_run_id=earlier.run_id
            )
            try:
                cause = _replace_earlier(review.client, earlier, comment)
            except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
                # The write is committed, as for the open above; an error outside the typed
                # branch review errors is logged with its class and recorded as `internal_error`.
                if not isinstance(exc, _BRANCH_REVIEW_ERRORS):
                    _log_unexpected_branch_review_error(run_id, "replace", exc)
                failed = failure_class(exc, declarations=_DECLARATIONS)
                failure = failure or failed
                failed_details = about.model_copy(update={"replaced_run_id": None, "cause": failed})
                events.append(event(SCHEDULE_PROPOSED_CHANGE_FAILED, "failed", failed_details))
                continue
            if cause is None:
                replaced.append(earlier.run_id)
                earlier_events[earlier.run_id] = [event(SCHEDULE_PROPOSED_CHANGE_REPLACED, "replaced", about)]
            else:
                kept.append(BranchReviewKept(run_id=earlier.run_id, cause=cause))
                kept_details = about.model_copy(update={"replaced_run_id": None})
                earlier_events[earlier.run_id] = [
                    event(SCHEDULE_PROPOSED_CHANGE_KEPT, _KEPT_OUTCOMES[cause], kept_details)
                ]
    saved = _record_branch_review_outcome(
        projection,
        BranchReviewOutcome(
            run_id=run_id,
            proposed_change_id=proposed_change_id,
            replaced=tuple(replaced),
            kept=tuple(kept),
            failure=failure,
        ),
        events,
        earlier_events,
        secrets,
        lines,
    )
    if saved is None:
        return
    if saved.proposed_change_id is not None:
        lines.info(
            f"run {run_id} opened the proposed change {saved.proposed_change_id} from the branch {review.branch}"
        )
    if saved.replaced:
        lines.info(f"run {run_id} replaced the branches of the runs {', '.join(saved.replaced)}")
    if saved.failure is not None:
        lines.log(
            logging.WARNING,
            "a branch review step of run %s failed (%s); the write is kept, and the next successful run "
            "of the schedule replaces the earlier branches",
            run_id,
            saved.failure,
        )


def _stage_event(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    projection: ProductProjection,
    run: ProductRun,
    flow_run_id: str,
    stage: str,
    outcome: str,
    run_logger: RunLogger,
    *,
    left_out: int | None = None,
) -> AuditEvent:
    """Build the event of one stage result (spec 012 data model).

    For a scheduled run whose plan is saved, `details.left_out` holds the plan's count of
    records left out (spec 021 FR-005); the event of any other run has no details.

    The actor and reason are those of the request whose receipt holds this flow run ID, so an
    apply an administrator requested names the administrator; when no receipt holds it, the
    event names the run's actor. When the receipt cannot be read, the event names the run's
    actor too and a WARNING line names the error class, so a lookup error neither loses a
    failure's evidence nor turns a success into a failure.
    """
    try:
        request = projection.lookup_mutation_for_execution(run.run_id, flow_run_id, stage).value
    except Exception as lookup_error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        run_logger.log(
            logging.WARNING,
            "the request that started this execution could not be read (%s)",
            type(lookup_error).__name__,
        )
        request = None
    actor = request.actor if request is not None else run.actor
    return run_event(
        run.run_id,
        run,
        event_type=stage_result_type(stage, outcome),
        actor=actor or "unknown",
        operation=stage,
        reason=None if request is None else request.reason,
        outcome=outcome,
        details=EventDetails(left_out=left_out) if left_out is not None and run.schedule_id is not None else None,
    )


def _commit_success(  # pylint: disable=too-many-arguments
    projection: ProductProjection,
    run_id: str,
    flow_run_id: str,
    *,
    stage: str,
    worker_id: str,
    writeback: ExecutionWriteback,
    secrets: Sequence[str],
    run_logger: RunLogger,
    left_out: int | None = None,
) -> None:
    """Commit this stage's success, tolerating only a commit that actually landed.

    A commit can succeed and still fail to answer. Rereading the link is what tells those
    apart: a stored success is this stage's success whatever the call reported, and
    anything else is a failure the scope's one exit path has to handle.
    """
    try:
        stored = projection.lookup_run(run_id).value
        if stored is None:
            _raise_writeback_refused()
        event = _stage_event(projection, stored, flow_run_id, stage, "succeeded", run_logger, left_out=left_out)
        if not projection.commit_claimed_execution(
            run_id,
            flow_run_id,
            worker_id=worker_id,
            terminal_at=datetime.now(UTC),
            terminal_state="completed",
            terminal_outcome="succeeded",
            writeback=writeback,
            event=event,
            secrets=secrets,
        ):
            _raise_writeback_refused()
    except Exception:
        if _stored_success(projection, run_id, flow_run_id):
            return
        raise


def _stored_success(projection: ProductProjection, run_id: str, flow_run_id: str) -> bool:
    """Answer whether this execution's success is already durable."""
    try:
        stored = projection.lookup_run(run_id).value
        link = (
            None
            if stored is None
            else next(
                (candidate for candidate in stored.prefect_executions if candidate.flow_run_id == flow_run_id),
                None,
            )
        )
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        return False
    return link is not None and (link.terminal_state, link.terminal_outcome) == ("completed", "succeeded")
