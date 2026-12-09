"""A run start or a run action that stops after its Prefect submission, then is sent again (spec 037, US2).

``plan`` and ``sync`` start a run; ``verify``, ``apply`` and ``runs resume`` act on one. Each submits a
flow run to Prefect with the receipt's Prefect key, records the execution with ``add_prefect_execution``,
then stores its answer with ``complete_mutation``. The receipt is never claimed, so it stays ``reserved``
until the answer is stored (research R1, last row).

These tests check that behaviour (FR-011): the process stops after ``add_prefect_execution`` and before
``complete_mutation``. The receipt stays ``reserved``. The retry with the same key is expected to submit
again with the same Prefect key, get back the same flow run, record no second execution and answer
``202`` with one accepted event: the store treats the receipt's own flow run, appended again, as a
duplicate, so the service observes the recorded execution and stores its answer.

A stop is a ``ProcessStop`` raised from a patched call: it passes every ``except Exception`` of the
service, as the end of the process does. The stopped request is sent inside ``killed_process``, because
a killed process runs no ``finally`` either.
"""

# ruff: noqa: F811 - the tests take the `service_api` fixture imported from `test_http_api`.

from __future__ import annotations

from hashlib import sha256
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")
pytest.importorskip("fastapi")

from tests.product_store.receipt_helpers import ProcessStop, killed_process
from tests.service.accounts import account_identifier
from tests.service.test_http_api import (
    OWNER_TOKEN,
    _create,
    _FakeOrchestration,
    _publish_plan,
    _settle_open_executions,
    service_api,  # noqa: F401 - the fixture is used by name.
)
from tests.service.test_resume_run import _interrupted_run, _resume, _verified

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi.testclient import TestClient
    from httpx import Response

    from infrahub_sync.product_store import MutationReceipt, ProductProjection

_API = tuple["TestClient", "ProductProjection", _FakeOrchestration]
_KEY = "submission-interrupted"
_OPERATIONS = ("plan", "sync", "verify", "apply", "resume")


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {OWNER_TOKEN}", "Idempotency-Key": _KEY}


def _planned_run(api: _API) -> str:
    """A run whose plan stage published its plan and ended, so a `verify` or an `apply` is admitted."""
    client, projection, _orchestration = api
    created = _create(client)
    assert created.status_code == 202, created.text
    run_id = created.json()["run"]["run_id"]
    _publish_plan(projection, run_id)
    _settle_open_executions(projection, run_id)
    return run_id


def _start(client: TestClient, operation: str) -> Response:
    version = client.app.state.run_binding
    body: dict[str, object] = {
        "operation": operation,
        "config_id": version.config_id,
        "registry_version": version.registry_version,
        "reason": f"interrupted {operation}",
    }
    if operation == "sync":
        body["confirm_writes"] = True
    return client.post("/runs", headers=_headers(), json=body)


def _request_for(api: _API, operation: str) -> Callable[[], Response]:
    """Prepare the run that ``operation`` needs, and return the request to send, twice, with one key."""
    client, _projection, _orchestration = api
    if operation in {"plan", "sync"}:
        return lambda: _start(client, operation)
    if operation == "resume":
        run_id = _interrupted_run(api, total=10, marker=4)
        _verified(api, run_id)
        return lambda: _resume(client, run_id, key=_KEY)
    run_id = _planned_run(api)
    body: dict[str, object] = (
        {"reason": "interrupted verify"}
        if operation == "verify"
        else {"expected_checksum": "a" * 64, "confirm_writes": True, "reason": "interrupted apply"}
    )
    return lambda: client.post(f"/runs/{run_id}/{operation}", headers=_headers(), json=body)


def _receipt(projection: ProductProjection) -> MutationReceipt:
    found = projection.lookup_mutation(account_identifier(projection, "owner"), sha256(_KEY.encode()).hexdigest())
    assert found.value is not None
    return found.value


def _executions(projection: ProductProjection, run_id: str, operation: str) -> list[str]:
    run = projection.lookup_run(run_id).value
    assert run is not None
    return [link.flow_run_id for link in run.prefect_executions if link.purpose == operation]


def _accepted_events(projection: ProductProjection, run_id: str, operation: str) -> int:
    return sum(
        1 for event in projection.audit_events(run_id) if event.operation == operation and event.outcome == "accepted"
    )


def _submission_keys(orchestration: _FakeOrchestration, operation: str) -> list[str]:
    return [key for parameters, key in orchestration.submissions if parameters["stage"] == operation]


def _stop_after_the_execution_is_recorded(
    api: _API, monkeypatch: pytest.MonkeyPatch, send: Callable[[], Response]
) -> None:
    """Send the request once; the process stops after ``add_prefect_execution``, before ``complete_mutation``."""
    _client, projection, _orchestration = api
    record = projection.add_prefect_execution

    def record_then_stop(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        record(*arguments, **keywords)
        raise ProcessStop

    monkeypatch.setattr(projection, "add_prefect_execution", record_then_stop)
    with killed_process(projection), pytest.raises(ProcessStop):
        send()
    monkeypatch.setattr(projection, "add_prefect_execution", record)


@pytest.mark.parametrize("operation", _OPERATIONS)
def test_interrupted_submission_leaves_the_receipt_reserved_with_one_execution(
    service_api: _API, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """The process stops after the execution is recorded: the receipt stays ``reserved``, with no answer."""
    _client, projection, orchestration = service_api
    send = _request_for(service_api, operation)

    _stop_after_the_execution_is_recorded(service_api, monkeypatch, send)

    stopped = _receipt(projection)
    assert (stopped.state, stopped.response_status) == ("reserved", None)
    assert stopped.run_id is not None
    assert stopped.prefect_key is not None
    (flow_run_id,) = _executions(projection, stopped.run_id, operation)
    assert orchestration.by_key[stopped.prefect_key].flow_run_id == flow_run_id
    assert _accepted_events(projection, stopped.run_id, operation) == 0


@pytest.mark.parametrize("operation", _OPERATIONS)
def test_interrupted_submission_retry_reuses_the_prefect_key_and_answers_once(
    service_api: _API, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """The retry submits with the same Prefect key, gets the same flow run, and answers ``202`` once."""
    _client, projection, orchestration = service_api
    send = _request_for(service_api, operation)
    _stop_after_the_execution_is_recorded(service_api, monkeypatch, send)
    stopped = _receipt(projection)
    assert stopped.run_id is not None
    run_id = stopped.run_id
    (flow_run_id,) = _executions(projection, run_id, operation)
    flow_runs = len(orchestration.by_key)

    retry = send()

    assert retry.status_code == 202, retry.text
    (first_key, second_key) = _submission_keys(orchestration, operation)
    assert first_key == second_key == stopped.prefect_key
    assert len(orchestration.by_key) == flow_runs
    assert _executions(projection, run_id, operation) == [flow_run_id]
    assert retry.json()["orchestration"][-1]["flow_run_id"] == flow_run_id
    assert _accepted_events(projection, run_id, operation) == 1
    completed = _receipt(projection)
    assert (completed.state, completed.response_status, completed.flow_run_id) == ("accepted", 202, flow_run_id)


def _cancel(client: TestClient, run_id: str, key: str) -> Response:
    headers = {"Authorization": f"Bearer {OWNER_TOKEN}", "Idempotency-Key": key}
    return client.post(f"/runs/{run_id}/cancel", headers=headers, json={"reason": "stop the interrupted apply"})


def _stopped_apply(api: _API, monkeypatch: pytest.MonkeyPatch) -> tuple[Callable[[], Response], str, str]:
    """Stop an ``apply`` after its execution is recorded; return the request, the run and its apply flow run."""
    _client, projection, _orchestration = api
    send = _request_for(api, "apply")
    _stop_after_the_execution_is_recorded(api, monkeypatch, send)
    stopped = _receipt(projection)
    assert stopped.run_id is not None
    (flow_run_id,) = _executions(projection, stopped.run_id, "apply")
    return send, stopped.run_id, flow_run_id


def test_cancel_after_the_interrupted_apply_retry_is_not_refused(
    service_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once the ``apply`` retry has completed its receipt, a ``runs cancel`` cancels the apply (FR-008, US4).

    The cancel uses its own key. It is not refused with ``run-execution-conflict``: it answers ``202``
    and asks Prefect to cancel the apply flow run.
    """
    client, projection, orchestration = service_api
    send, run_id, flow_run_id = _stopped_apply(service_api, monkeypatch)
    retry = send()
    assert retry.status_code == 202, retry.text
    assert _receipt(projection).state == "accepted"

    cancelled = _cancel(client, run_id, "cancel-after-the-apply-retry")

    assert cancelled.status_code == 202, cancelled.text
    assert "error" not in cancelled.json()
    assert orchestration.cancelled == [flow_run_id]


def test_cancel_before_the_interrupted_apply_retry_is_not_refused(
    service_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Observed today: a ``runs cancel`` sent before the ``apply`` retry is not refused either (FR-008).

    The apply receipt is still ``reserved``. The cancel answers ``202``, not ``run-execution-conflict``,
    because ``_other_receipt_unresolved`` does not check a cancel (research R7). It records the
    cancellation request on the apply flow run and asks Prefect to cancel it. The apply receipt stays
    ``reserved``: the cancel does not complete it.
    """
    client, projection, orchestration = service_api
    _send, run_id, flow_run_id = _stopped_apply(service_api, monkeypatch)

    cancelled = _cancel(client, run_id, "cancel-before-the-apply-retry")

    assert cancelled.status_code == 202, cancelled.text
    assert "error" not in cancelled.json()
    assert orchestration.cancelled == [flow_run_id]
    assert _receipt(projection).state == "reserved"
    run = projection.lookup_run(run_id).value
    assert run is not None
    (link,) = [link for link in run.prefect_executions if link.flow_run_id == flow_run_id]
    assert link.cancellation_requested_at is not None


def test_interrupted_apply_retried_after_a_cancel_answers_the_saved_change(
    service_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ``apply`` retry with its own key, sent after a ``runs cancel``, answers ``202`` (FR-001, FR-008).

    The apply stopped after its execution was recorded; the cancel then asked Prefect to cancel that
    execution. The retry is the same request, so it is not refused by the active cancellation: it completes
    its receipt with the run as it is now, with one accepted event, no second flow run and no second
    execution. A second retry replays the same answer.
    """
    client, projection, orchestration = service_api
    send, run_id, flow_run_id = _stopped_apply(service_api, monkeypatch)
    cancelled = _cancel(client, run_id, "cancel-before-the-apply-retry")
    assert cancelled.status_code == 202, cancelled.text
    flow_runs = len(orchestration.by_key)

    retry = send()

    assert retry.status_code == 202, retry.text
    assert len(orchestration.by_key) == flow_runs
    assert _executions(projection, run_id, "apply") == [flow_run_id]
    assert retry.json()["orchestration"][-1]["flow_run_id"] == flow_run_id
    assert _accepted_events(projection, run_id, "apply") == 1
    completed = _receipt(projection)
    assert (completed.state, completed.response_status, completed.flow_run_id) == ("accepted", 202, flow_run_id)

    replay = send()

    assert (replay.status_code, replay.json()) == (202, retry.json())
    assert _executions(projection, run_id, "apply") == [flow_run_id]
    assert _accepted_events(projection, run_id, "apply") == 1
