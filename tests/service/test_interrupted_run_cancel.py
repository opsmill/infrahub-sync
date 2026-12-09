"""A run cancel that stops in the middle, then is sent again with the same key (spec 037, US2, research R6).

A stop is a ``ProcessStop`` raised from a patched call: it passes every ``except Exception`` of the
service, as the end of the process does, so no handler answers the request. The stopped request is sent
inside ``killed_process``, because a killed process runs no ``finally`` either.

A cancel claims its receipt before it writes the cancellation intent, and the intent write needs the
receipt to be ``processing``. Two stop points:

- after the claim, before the intent: nothing on the run changed, and the retry cancels;
- after the intent, before Prefect answers: the cancellation deadline completes the receipt with its
  ``503`` answer, and the retry replays that answer.

The projection reads the real time for a claim, so a case that retries after the reclaim age builds the
store with a reclaim age of zero.
"""

# ruff: noqa: F811 - the tests take the `service_api` fixture imported from `test_http_api`.

from __future__ import annotations

from datetime import timedelta
from hashlib import sha256
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")
pytest.importorskip("fastapi")

from infrahub_sync.product_store import MutationReceipt, PrefectExecutionLink, ProductProjection
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore
from tests.product_store.receipt_helpers import ProcessStop, killed_process
from tests.service.accounts import account_identifier
from tests.service.test_http_api import (
    OWNER_TOKEN,
    _create,
    _FakeOrchestration,
    build_run_api,
    service_api,  # noqa: F401 - the fixture is used by name.
)

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi.testclient import TestClient
    from httpx import Response

_API = tuple["TestClient", ProductProjection, _FakeOrchestration]
_KEY = "cancel-interrupted"
_BODY = {"reason": "stop the running plan"}


@pytest.fixture(name="reclaiming_api")
def _reclaiming_api(tmp_path: Path) -> _API:
    """The run API over a SQLite store that reclaims a ``processing`` receipt at once."""
    root = tmp_path.resolve()
    records = SQLiteRunStore(root / "product-records.sqlite3", receipt_reclaim_age=timedelta(0))
    return build_run_api(ProductProjection(records, FileArtifactStore(root / "artifacts")))


def _cancel(client: TestClient, run_id: str) -> Response:
    headers = {"Authorization": f"Bearer {OWNER_TOKEN}", "Idempotency-Key": _KEY}
    return client.post(f"/runs/{run_id}/cancel", headers=headers, json=_BODY)


def _running_plan(api: _API) -> tuple[str, str]:
    """Start a plan, whose execution Prefect reports as running; return the run and its flow run."""
    client, _projection, _orchestration = api
    created = _create(client)
    assert created.status_code == 202, created.text
    return created.json()["run"]["run_id"], created.json()["orchestration"][-1]["flow_run_id"]


def _receipt(projection: ProductProjection) -> MutationReceipt:
    found = projection.lookup_mutation(account_identifier(projection, "owner"), sha256(_KEY.encode()).hexdigest())
    assert found.value is not None
    return found.value


def _latest_link(projection: ProductProjection, run_id: str) -> PrefectExecutionLink:
    run = projection.lookup_run(run_id).value
    assert run is not None
    return run.prefect_executions[-1]


def _cancel_outcomes(projection: ProductProjection, run_id: str) -> list[str]:
    return [event.outcome for event in projection.audit_events(run_id) if event.operation == "cancel"]


def _stop_before_the_intent(projection: ProductProjection, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the next intent write stop the process; the claim has been made by then."""
    request = projection.request_execution_cancellation

    def stop(*_arguments: Any, **_keywords: Any) -> Any:  # noqa: ANN401
        monkeypatch.setattr(projection, "request_execution_cancellation", request)
        raise ProcessStop

    monkeypatch.setattr(projection, "request_execution_cancellation", stop)


def test_interrupted_cancel_after_the_claim_and_the_retry_cancels(
    reclaiming_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process stops after the claim, before the intent: the retry cancels the execution.

    The retry does not reclaim the receipt: a cancel claims only a ``reserved`` receipt, and goes on
    to the intent write with a ``processing`` one (see the next test).
    """
    client, projection, orchestration = reclaiming_api
    run_id, flow_run_id = _running_plan(reclaiming_api)
    _stop_before_the_intent(projection, monkeypatch)

    with killed_process(projection), pytest.raises(ProcessStop):
        _cancel(client, run_id)

    assert _receipt(projection).state == "processing"
    link = _latest_link(projection, run_id)
    assert link.cancellation_requested_at is None
    assert orchestration.cancelled == []
    claim = projection.claim_mutation
    claims: list[str] = []

    def recording_claim(receipt_id: str, **keywords: Any) -> str | None:  # noqa: ANN401
        claims.append(receipt_id)
        return claim(receipt_id, **keywords)

    monkeypatch.setattr(projection, "claim_mutation", recording_claim)

    retry = _cancel(client, run_id)

    assert retry.status_code == 202, retry.text
    assert claims == []
    assert orchestration.cancelled == [flow_run_id]
    assert _receipt(projection).state == "accepted"
    assert _cancel_outcomes(projection, run_id) == ["accepted"]
    assert _cancel(client, run_id).json() == retry.json()


def test_interrupted_cancel_after_the_claim_is_retried_before_the_reclaim_age(
    service_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Today's behaviour, pinned: with the default reclaim age, the retry cancels at once.

    A cancel claims its receipt only while it is ``reserved``. A retry that finds it ``processing``
    goes on to the intent write without a claim, whatever the age of the claim, so it does not answer
    ``409 idempotency-in-progress`` (spec FR-002). The intent write accepts it, because the receipt is
    ``processing``. A retry after a ``503`` from Prefect relies on the same path
    (``test_cancellation_remote_success_then_crash_resumes_same_intent``).
    """
    client, projection, orchestration = service_api
    run_id, flow_run_id = _running_plan(service_api)
    _stop_before_the_intent(projection, monkeypatch)

    with killed_process(projection), pytest.raises(ProcessStop):
        _cancel(client, run_id)
    assert _receipt(projection).state == "processing"

    retry = _cancel(client, run_id)

    assert retry.status_code == 202, retry.text
    assert orchestration.cancelled == [flow_run_id]
    assert _cancel_outcomes(projection, run_id) == ["accepted"]


def test_interrupted_cancel_after_the_intent_is_completed_by_the_deadline_and_the_retry_replays_it(
    service_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process stops after the intent: the cancellation deadline answers, and the retry replays it."""
    client, projection, orchestration = service_api
    run_id, flow_run_id = _running_plan(service_api)
    cancel = orchestration.cancel

    async def stop(_flow_run_id: str) -> Any:  # noqa: ANN401, RUF029 - replaces an async call.
        raise ProcessStop

    monkeypatch.setattr(orchestration, "cancel", stop)
    with killed_process(projection), pytest.raises(ProcessStop):
        _cancel(client, run_id)
    monkeypatch.setattr(orchestration, "cancel", cancel)

    assert _receipt(projection).state == "processing"
    link = _latest_link(projection, run_id)
    assert link.cancellation_requested_at is not None
    assert link.cancellation_recovery_deadline_at is not None
    # What the liveness reconciler does once the deadline has passed.
    assert projection.expire_execution_cancellation(
        run_id, flow_run_id, terminal_at=link.cancellation_recovery_deadline_at + timedelta(seconds=1)
    )
    stored = _receipt(projection)
    assert (stored.state, stored.response_status) == ("accepted", 503)

    retry = _cancel(client, run_id)

    assert retry.status_code == 503, retry.text
    assert retry.json() == stored.response_body
    assert retry.json()["error"]["mutation_id"] == stored.receipt_id
    assert orchestration.cancelled == []
    assert _cancel(client, run_id).json() == retry.json()


def test_two_cancel_attempts_after_a_reclaim_make_one_cancellation_request(
    reclaiming_api: _API, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two attempts run after a stop: they share one intent and one stored answer (critique E4).

    The second attempt runs to its end while the first waits for Prefect, after the first wrote the
    intent. It reuses the first request time, so the link keeps one cancellation request. Prefect is
    asked twice, which R6 accepts: a cancel of a flow run that is already cancelling changes nothing.
    The first attempt then finds the answer of the second stored, and records a replay, not a refusal.
    """
    client, projection, orchestration = reclaiming_api
    run_id, flow_run_id = _running_plan(reclaiming_api)
    _stop_before_the_intent(projection, monkeypatch)
    with killed_process(projection), pytest.raises(ProcessStop):
        _cancel(client, run_id)

    cancel = orchestration.cancel
    second: list[Response] = []
    requested_at: list[object] = []

    async def second_attempt_first(target: str) -> Any:  # noqa: ANN401
        if not requested_at:
            link = _latest_link(projection, run_id)
            requested_at.append(link.cancellation_requested_at)
            # The client starts a new event loop for each request, so the second attempt runs to its end here.
            second.append(_cancel(client, run_id))
        return await cancel(target)

    monkeypatch.setattr(orchestration, "cancel", second_attempt_first)

    first = _cancel(client, run_id)

    (second_response,) = second
    assert second_response.status_code == 202, second_response.text
    assert first.status_code == 202, first.text
    assert first.json() == second_response.json()
    link = _latest_link(projection, run_id)
    assert requested_at == [link.cancellation_requested_at]
    assert link.cancellation_acknowledged_at is not None
    assert orchestration.cancelled == [flow_run_id, flow_run_id]
    stored = _receipt(projection)
    assert (stored.state, stored.response_status) == ("accepted", 202)
    # The second attempt acknowledged and wrote the accepted event; the first returns its answer as a replay.
    assert _cancel_outcomes(projection, run_id) == ["accepted", "replayed"]
