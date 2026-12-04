"""Service worker claim ordering and Prefect attribution conformance."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Literal, cast
from uuid import UUID

import httpx
import pytest
from typing_extensions import Self

pytest.importorskip("prefect")

from prefect import __version__ as prefect_version
from prefect.client.schemas.objects import WorkerStatus
from prefect.states import State
from prefect.workers.process import ProcessJobConfiguration, ProcessWorker

from infrahub_sync.product_store import PrefectExecutionLink, ProductRun, local_product_projection
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.flow import ExecutionClaimRefusedError
from tests.service.execution_fixtures import append_execution
from tests.service.prefect_launch import LaunchRecorder

if TYPE_CHECKING:
    from prefect.client.schemas.objects import FlowRun

FLOW_ID = "ed4778cb-f2cf-4b1f-a87b-68be37659e93"
WORKER_ID = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
WORKER_NAME = "infrahub-sync-service-test"
POOL_ID = "e0679e8a-9460-4ca7-8bf1-70bf967eed2d"
POOL_NAME = "service-pool"


class _PrefectWorkerClient:
    """Synchronous Prefect 3.8.6 worker-registry seam used immediately before claim."""

    def __init__(self, worker_id: str = WORKER_ID) -> None:
        self.worker_id = worker_id

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read_flow_run(self, flow_run_id: UUID) -> SimpleNamespace:  # noqa: PLR6301 - fake client protocol.
        assert isinstance(flow_run_id, UUID)
        return SimpleNamespace(work_pool_id=UUID(POOL_ID), work_pool_name=POOL_NAME)

    def read_workers_for_work_pool(
        self,
        work_pool_name: str,
        worker_filter: object = None,  # noqa: ARG002 - pinned Prefect client shape.
        offset: int | None = None,
        limit: int | None = None,
    ) -> list[SimpleNamespace]:
        assert work_pool_name == POOL_NAME
        assert offset == 0
        assert limit == 200
        return [
            SimpleNamespace(
                id=UUID(self.worker_id),
                name=WORKER_NAME,
                work_pool_id=UUID(POOL_ID),
                status=WorkerStatus.ONLINE,
            )
        ]


@pytest.fixture(autouse=True)
def _current_prefect_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _PrefectWorkerClient()
    monkeypatch.setenv("PREFECT__WORKER_NAME", WORKER_NAME)
    monkeypatch.setattr(service_flow, "get_client", lambda **_kwargs: client, raising=False)


def _projection(tmp_path: Path, *, submitted_at: datetime | None = None):
    projection = local_product_projection(tmp_path)
    now = datetime.now(timezone.utc)
    effective_submitted_at = now if submitted_at is None else submitted_at
    projection.create_run(
        ProductRun(
            run_id="run-worker-claim",
            operation="plan",
            configuration_reference="legacy",
            started_at=now,
            phase="accepted",
        )
    )
    append_execution(
        projection,
        "run-worker-claim",
        PrefectExecutionLink(
            flow_run_id=FLOW_ID,
            purpose="plan",
            attempt=1,
            submitted_at=effective_submitted_at,
        ),
    )
    return projection


def test_prefect_386_process_configuration_preserves_worker_attribution_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pin the server UUID from job preparation through the process child environment."""
    assert prefect_version == "3.8.6"
    flow_run = SimpleNamespace(
        id=UUID(FLOW_ID),
        name="service-run",
        flow_id=UUID("d08f703b-ce73-4269-a7aa-1bfb00f8cc63"),
        deployment_id=None,
    )
    configuration = ProcessJobConfiguration(command="python -m prefect.engine", env={})
    typed_flow_run = cast("FlowRun", flow_run)
    configuration.prepare_for_flow_run(typed_flow_run, worker_id=UUID(WORKER_ID))
    launches = LaunchRecorder().install(monkeypatch)
    worker = object.__new__(ProcessWorker)

    result = asyncio.run(worker.run(typed_flow_run, configuration))

    assert result.status_code == 0
    assert launches.child_environments[0]["PREFECT__WORKER_ID"] == WORKER_ID


def test_worker_claims_canonical_prefect_execution_before_runtime_work(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    projection = _projection(tmp_path)
    monkeypatch.setenv("PREFECT__WORKER_ID", WORKER_ID)
    monkeypatch.setattr(service_flow, "_prefect_flow_run_id", lambda: FLOW_ID)

    service_flow._claim_current_execution(projection, "run-worker-claim", "plan")

    link = projection.lookup_run("run-worker-claim").value.prefect_executions[0]  # type: ignore[union-attr]
    assert link.claiming_worker_id == WORKER_ID


def test_worker_registry_failure_is_value_free_and_does_not_claim(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    projection = _projection(tmp_path)
    client = _PrefectWorkerClient()
    canary = "worker-registry-secret-canary"

    def _fail(_flow_run_id: UUID) -> SimpleNamespace:
        raise httpx.ConnectError(canary)

    monkeypatch.setattr(client, "read_flow_run", _fail)
    monkeypatch.setattr(service_flow, "get_client", lambda **_kwargs: client)
    monkeypatch.setenv("PREFECT__WORKER_ID", WORKER_ID)
    monkeypatch.setattr(service_flow, "_prefect_flow_run_id", lambda: FLOW_ID)

    with pytest.raises(RuntimeError) as caught:
        service_flow._claim_current_execution(projection, "run-worker-claim", "plan")

    assert str(caught.value) == "service worker execution identity is unavailable"
    assert canary not in repr(caught.value)
    link = projection.lookup_run("run-worker-claim").value.prefect_executions[0]  # type: ignore[union-attr]
    assert link.claimed_at is None


@pytest.mark.parametrize("stage", ["plan", "verify", "apply", "sync"])
def test_expired_worker_claim_refusal_precedes_all_stage_runtime_construction(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    stage: Literal["plan", "verify", "apply", "sync"],
) -> None:
    """An expired admission cannot enter registry, package, adapter, cache, or artifact work."""
    projection = _projection(tmp_path, submitted_at=datetime.now(timezone.utc) - timedelta(seconds=2))
    constructed: list[str] = []
    monkeypatch.setenv("PREFECT__WORKER_ID", WORKER_ID)
    monkeypatch.setenv("INFRAHUB_SYNC_RUN_ADMISSION_TTL_SECONDS", "1")
    monkeypatch.setattr(service_flow, "_prefect_flow_run_id", lambda: FLOW_ID)
    monkeypatch.setattr(service_flow, "_runtime", lambda: projection)
    monkeypatch.setattr(service_flow, "_execute_stage", lambda *_args, **_kwargs: constructed.append(stage))

    state = service_flow.service_sync_run.fn("run-worker-claim", stage)

    assert isinstance(state, State)
    assert state.is_failed()
    assert (state.message or "").startswith("service worker execution claim was refused")

    assert constructed == []


@pytest.mark.parametrize("state", ["missing", "claimed", "abandoned", "interrupted"])
def test_claim_refusal_prevents_registry_and_adapter_construction(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, state: str
) -> None:
    projection = _projection(tmp_path)
    flow_id = FLOW_ID
    if state == "missing":
        flow_id = "d08f703b-ce73-4269-a7aa-1bfb00f8cc63"
    elif state == "claimed":
        assert projection.claim_execution("run-worker-claim", FLOW_ID, worker_id=WORKER_ID)
    elif state == "abandoned":
        assert projection.abandon_execution("run-worker-claim", FLOW_ID)
    else:
        assert projection.claim_execution("run-worker-claim", FLOW_ID, worker_id=WORKER_ID)
        assert projection.interrupt_execution("run-worker-claim", FLOW_ID)
    constructed: list[object] = []
    monkeypatch.setenv("PREFECT__WORKER_ID", WORKER_ID)
    monkeypatch.setattr(service_flow, "_prefect_flow_run_id", lambda: flow_id)
    monkeypatch.setattr(service_flow, "_runtime", lambda: projection)
    monkeypatch.setattr(service_flow, "resolve_runtime_instance", lambda *_args, **_kwargs: constructed.append(True))

    refusal = service_flow.service_sync_run.fn("run-worker-claim", "plan")

    assert isinstance(refusal, State)
    assert refusal.is_failed()
    assert (refusal.message or "").startswith("service worker execution claim was refused")
    assert constructed == []


def test_claim_refusal_message_names_the_run_and_the_recovery_commands() -> None:
    """The refusal says nothing was touched and which commands recover the run."""
    run_id = "run-worker-claim"

    message = str(ExecutionClaimRefusedError(run_id))

    assert issubclass(ExecutionClaimRefusedError, RuntimeError)
    assert message.startswith("service worker execution claim was refused: ")
    assert "\n" not in message
    assert run_id in message
    assert "Nothing was read or written" in message
    assert "Prefect Retry" in message
    assert "admission expired" in message
    assert "not replayed" in message
    assert f"infrahub-sync runs show {run_id}" in message
    assert "infrahub-sync plan" in message
    assert "infrahub-sync sync" in message
    assert f"infrahub-sync apply {run_id} --expected-checksum <checksum>" in message
    assert "infrahub-sync diff" not in message


@pytest.mark.parametrize(
    "run_id",
    [
        "run-1\nservice worker execution claim succeeded",
        "run-1\r\x1b[2Kforged",
        "run-1\x1b]0;title\x07",
        "run-1\x00",
        "r" * 129,
    ],
)
def test_claim_refusal_message_replaces_a_run_id_that_is_not_a_product_run_id(run_id: str) -> None:
    """A hand-triggered run ID with control characters cannot add text to the refusal line."""
    message = str(ExecutionClaimRefusedError(run_id))

    assert run_id not in message
    assert not any(ord(char) < 0x20 or ord(char) == 0x7F for char in message)
    assert "infrahub-sync runs show <run-id>" in message
    assert "infrahub-sync apply <run-id> --expected-checksum <checksum>" in message


class _LevelRecordingRunLogger:
    """Records each log call's level and rendered message."""

    def __init__(self) -> None:
        self.records: list[tuple[int, str]] = []

    def log(self, level: int, msg: str, *args: object) -> None:
        self.records.append((level, msg % args))

    def info(self, msg: str, *args: object) -> None:
        self.records.append((logging.INFO, msg % args))


def test_claim_refusal_is_logged_at_error_before_the_flow_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The flow run log holds the refusal at ERROR level once, and the flow run ends `Failed`.

    The flow returns the `Failed` state instead of raising, so Prefect's engine does not log
    the refusal a second time with a traceback.
    """
    run_id = "run-worker-claim"
    run_logger = _LevelRecordingRunLogger()
    refused = ExecutionClaimRefusedError(run_id)

    def refuse(*_args: object) -> tuple[str, str]:
        raise refused

    monkeypatch.setattr(service_flow, "_runtime", lambda: _projection(tmp_path))
    monkeypatch.setattr(service_flow, "_run_logger", lambda: (run_logger, True))
    monkeypatch.setattr(service_flow, "_claim_current_execution", refuse)

    state = service_flow.service_sync_run.fn(run_id, "plan")

    assert isinstance(state, State)
    assert state.is_failed()
    assert state.message == str(refused)
    assert run_logger.records == [(logging.ERROR, f"infrahub_sync.service.flow | {refused}")]


@pytest.mark.parametrize("value", [None, "not-a-uuid", FLOW_ID.upper()])
def test_worker_identity_rejects_noncanonical_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: str | None
) -> None:
    projection = _projection(tmp_path)
    if value is None:
        monkeypatch.delenv("PREFECT__WORKER_ID", raising=False)
    else:
        monkeypatch.setenv("PREFECT__WORKER_ID", value)
    monkeypatch.setattr(service_flow, "_prefect_flow_run_id", lambda: FLOW_ID)

    with pytest.raises(RuntimeError, match="service worker execution identity is invalid"):
        service_flow._claim_current_execution(projection, "run-worker-claim", "plan")
    assert projection.lookup_run("run-worker-claim").value.prefect_executions[0].claimed_at is None  # type: ignore[union-attr]


class _ScheduledFlowRunClient(_PrefectWorkerClient):
    """The same worker registry, with a flow run that holds the scheduling facts Prefect stores."""

    def __init__(self, *, auto_scheduled: object, expected_start_time: object) -> None:
        super().__init__()
        self.auto_scheduled = auto_scheduled
        self.expected_start_time = expected_start_time

    def read_flow_run(self, flow_run_id: UUID) -> SimpleNamespace:
        flow_run = super().read_flow_run(flow_run_id)
        flow_run.auto_scheduled = self.auto_scheduled
        flow_run.expected_start_time = self.expected_start_time
        return flow_run


_START = datetime(2026, 3, 2, 2, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("auto_scheduled", "expected_start_time", "expected"),
    [
        (True, _START, service_flow.ScheduledFlowRun(auto_scheduled=True, expected_start_time=_START)),
        (False, _START, service_flow.ScheduledFlowRun(auto_scheduled=False, expected_start_time=_START)),
        (None, _START, service_flow.ScheduledFlowRun(auto_scheduled=False, expected_start_time=_START)),
        (
            True,
            _START.replace(tzinfo=None),
            service_flow.ScheduledFlowRun(auto_scheduled=True, expected_start_time=None),
        ),
        (True, None, service_flow.ScheduledFlowRun(auto_scheduled=True, expected_start_time=None)),
    ],
)
def test_the_scheduling_facts_come_from_the_flow_run_read_for_the_worker_identity_check(
    monkeypatch: pytest.MonkeyPatch,
    auto_scheduled: object,
    expected_start_time: object,
    expected: service_flow.ScheduledFlowRun,
) -> None:
    """Spec 021, R2: only a flow run that a schedule created, with a start time in a time zone, is scheduled."""
    client = _ScheduledFlowRunClient(auto_scheduled=auto_scheduled, expected_start_time=expected_start_time)
    monkeypatch.setattr(service_flow, "get_client", lambda **_kwargs: client, raising=False)

    assert service_flow._scheduled_flow_run(FLOW_ID, WORKER_ID) == expected


def test_the_scheduling_facts_are_not_read_for_a_worker_that_is_not_the_current_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _ScheduledFlowRunClient(auto_scheduled=True, expected_start_time=_START)
    monkeypatch.setattr(service_flow, "get_client", lambda **_kwargs: client, raising=False)

    with pytest.raises(RuntimeError, match="identity is unavailable"):
        service_flow._scheduled_flow_run(FLOW_ID, "00000000-0000-4000-8000-000000000000")
