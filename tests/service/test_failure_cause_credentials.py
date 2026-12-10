"""No credential and no error text reaches the record of a failed run (spec 007 T047, SC-005, SC-007).

FR-019, FR-029 and FR-030, and decision 3 of the specification: a failure record is built only
from allowlisted fields, never from the text of an error or from connection settings, so its
protection does not depend on replacing values in text.

Each failure type of `tests/service/failure_cases.py` is raised with error text that holds a
credential of five characters and a credential that holds `"`, `\\` and `,`, in an address with a
user name and password, a request header and a traceback. The checks run with no secret list, so
the masking pass replaces nothing. Neither value, in any form JSON gives it, nor any part of that
text may appear in:

- the failure record that the worker writes (`results.<stage>_failure`)
- `GET /runs/{run_id}` and `GET /runs/{run_id}/results`
- the CLI output of `runs show` and of the failed stage's command
- the Prefect run summary artifact of the stage

The worker and Prefect log lines keep masked error text until 3.0 (FR-030); they are not
checked here.
"""

from __future__ import annotations

import json
import logging
import traceback
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import NAMESPACE_URL, uuid5

import pytest
import requests

pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")
pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from infrahub_sync.client import ResultsResource, RunResource
from infrahub_sync.execution import redaction_scope, register_secret_values
from infrahub_sync.plan.errors import OperationApplyFailedError
from infrahub_sync.plan.models import ApplyRecord
from infrahub_sync.product_store import (
    ExecutionMergeWriteback,
    PrefectExecutionLink,
    ProductRun,
    local_product_projection,
)
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.app import create_app
from infrahub_sync.service.run_artifact import run_markdown
from infrahub_sync.service.service import RunService
from tests.cli.test_client_commands import (
    CHECKSUM,
    _invoke,
    _restore_package_logging,  # noqa: F401 - the CLI suite's autouse fixture, used by name.
    _terminal,
    client,  # noqa: F401 - the fixture is used by name.
)
from tests.configuration.validation_configurations import DESTINATION_CREDENTIAL, SOURCE_CREDENTIAL
from tests.helpers.stored_credentials import create_stored_credential_names
from tests.service.accounts import account_identifier, seed_accounts
from tests.service.execution_fixtures import append_execution
from tests.service.failure_cases import CASES, CREDENTIALS, ERROR_TEXT, HOLDER_RUN_ID, FailureCase, forbidden_values
from tests.service.test_http_api import _FakeOrchestration, _registered_configuration

if TYPE_CHECKING:
    from pathlib import Path
    from unittest.mock import MagicMock

    from infrahub_sync.product_store import ProductProjection

OWNER_TOKEN = "owner-token-canary-0190"  # noqa: S105 - deliberate non-secret boundary canary.
HEADERS = {"Authorization": f"Bearer {OWNER_TOKEN}"}
WORKER_ID = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
RUN_ID = "run-failure-credentials"

ALL_CASES = [pytest.param(case, id=case.case_id) for case in CASES]

# The command of each stage, as the CLI starts it.
_STAGE_COMMANDS: dict[str, tuple[str, ...]] = {
    "plan": ("plan", "--config-id", "edge-sync", "--version", "1", "--reason", "review"),
    "apply": ("apply", "service-run-1", "--expected-checksum", CHECKSUM, "--reason", "apply reviewed plan"),
}


def _raised(case: FailureCase) -> Exception:
    """The case's error with the credentials in its text; checks that they really are there."""
    exc = case.build(ERROR_TEXT)
    formatted = "".join(traceback.format_exception(exc))
    for credential in CREDENTIALS:
        assert credential in formatted, "The error text holds the credential, so its absence is the record's doing."
    return exc


def _assert_absent(raw: str | bytes, surface: str) -> None:
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    for forbidden in forbidden_values():
        assert forbidden not in text, f"{forbidden!r} reached {surface}"


def _serialized(value: Any) -> list[str]:  # noqa: ANN401 - any JSON value.
    """The value as JSON, with and without escaping of characters outside ASCII."""
    return [json.dumps(value, ensure_ascii=True), json.dumps(value, ensure_ascii=False)]


@pytest.mark.parametrize("case", ALL_CASES)
def test_no_credential_reaches_the_failure_record(case: FailureCase) -> None:
    evidence = service_flow._failure_evidence(case.stage, _raised(case), outcome="failed", record=None, secrets=())

    for rendered in _serialized(evidence):
        _assert_absent(rendered, f"the {case.case_id} failure record")


def _service(tmp_path: Path) -> tuple[ProductProjection, TestClient, str]:
    """A product store with one claimed run, and a client of the Sync API over it."""
    projection = local_product_projection((tmp_path / "store").resolve())
    resolver = seed_accounts(projection, {"owner": {"token": OWNER_TOKEN}}).resolver
    create_stored_credential_names(projection, SOURCE_CREDENTIAL, DESTINATION_CREDENTIAL)
    version = projection.create_configuration(_registered_configuration())
    projection.create_run(
        ProductRun(
            run_id=RUN_ID,
            operation="plan",
            configuration_reference=f"{version.config_id}@{version.registry_version}",
            config_id=version.config_id,
            registry_version=version.registry_version,
            configuration_checksum=version.configuration_checksum,
            actor=account_identifier(projection, "owner"),
            started_at=datetime(2026, 11, 11, 12, tzinfo=UTC),
            phase="accepted",
            summary={"sync_name": "inventory"},
        )
    )
    flow_run_id = str(uuid5(NAMESPACE_URL, RUN_ID))
    append_execution(projection, RUN_ID, PrefectExecutionLink(flow_run_id=flow_run_id, purpose="plan", attempt=1))
    assert projection.claim_execution(RUN_ID, flow_run_id, worker_id=WORKER_ID)
    service = RunService(projection, _FakeOrchestration(), secrets=resolver.secret_values)
    return projection, TestClient(create_app(service, resolver)), flow_run_id


def _arrange_holder(projection: ProductProjection, case: FailureCase, monkeypatch: pytest.MonkeyPatch) -> str | None:
    """Make the run records answer the case's holder candidate as the case says; return the run named.

    "confirmed" records the candidate as a run of the failing run's configuration whose claimed
    sync execution ended long before the wait began. "confirmed-writing" gives it a claimed sync
    execution with no verdict, an open write. "rejected" records nothing, so no run has the candidate's ID. "lookup-raised" makes
    the lookup raise an error whose text holds both credentials.
    """
    if case.holder in {"confirmed", "confirmed-writing"}:
        failing = projection.lookup_run(RUN_ID).value
        assert failing is not None
        projection.create_run(
            ProductRun(
                run_id=HOLDER_RUN_ID,
                operation="sync",
                configuration_reference=failing.configuration_reference,
                config_id=failing.config_id,
                registry_version=failing.registry_version,
                configuration_checksum=failing.configuration_checksum,
                actor=failing.actor,
                started_at=failing.started_at,
                phase="accepted",
            )
        )
        holder_flow_run_id = str(uuid5(NAMESPACE_URL, HOLDER_RUN_ID))
        append_execution(
            projection,
            HOLDER_RUN_ID,
            PrefectExecutionLink(flow_run_id=holder_flow_run_id, purpose="sync", attempt=1),
        )
        assert projection.claim_execution(HOLDER_RUN_ID, holder_flow_run_id, worker_id=WORKER_ID)
        if case.holder == "confirmed":
            assert projection.commit_claimed_execution(
                HOLDER_RUN_ID,
                holder_flow_run_id,
                worker_id=WORKER_ID,
                terminal_at=datetime(2026, 11, 11, 12, 5, tzinfo=UTC),
                terminal_state="failed",
                terminal_outcome="failed",
                writeback=ExecutionMergeWriteback(results={}),
            )
        return HOLDER_RUN_ID
    if case.holder == "lookup-raised":

        def raising(*_args: object, **_kwargs: object) -> object:
            raise RuntimeError(ERROR_TEXT)

        monkeypatch.setattr(projection, "write_holder_state", raising)
    return None


def _record(projection: ProductProjection, flow_run_id: str, case: FailureCase) -> service_flow.RecordedFailure:
    """Record the case's failure for the claimed run, the way the worker does, with no secret list."""
    recorded = service_flow._record_failure(
        RUN_ID,
        case.stage,
        _raised(case),
        logging.getLogger("test-service"),
        [],
        projection,
        flow_run_id,
        WORKER_ID,
        dispatch_started=False,
        record=None,
    )
    assert recorded is not None
    return recorded


@pytest.mark.parametrize("case", ALL_CASES)
def test_no_credential_reaches_the_api_the_cli_or_the_run_artifact(
    case: FailureCase,
    tmp_path: Path,
    client: MagicMock,  # noqa: F811 - the imported fixture.
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    projection, api, flow_run_id = _service(tmp_path)
    named = _arrange_holder(projection, case, monkeypatch)
    with caplog.at_level(logging.DEBUG):
        recorded = _record(projection, flow_run_id, case)
    _assert_absent(caplog.text, "the worker log")

    run_response = api.get(f"/runs/{RUN_ID}", headers=HEADERS)
    results_response = api.get(f"/runs/{RUN_ID}/results", headers=HEADERS)
    assert run_response.status_code == 200, run_response.text
    assert results_response.status_code == 200, results_response.text
    assert f"{case.stage}_failure" in results_response.json()["results"]
    # The failure type reaches the API through the store commit (FR-015).
    stored_failure = ResultsResource.model_validate(results_response.json()).stage_failure(case.stage)
    assert stored_failure is not None
    assert stored_failure.failure_type == case.failure_type
    if case.holder is not None:
        # Each holder variant reaches its own path: only a confirmed candidate is named.
        assert stored_failure.active_run_id == named
        # A named run whose write ended before the wait began gets the "write had ended" variant
        # (spec 028, US3).
        ended = "although its write had ended" in (stored_failure.cause or "")
        assert ended == (case.holder == "confirmed")
    assert run_response.json()["run"]["results"][f"{case.stage}_failure"]["failure_type"] == case.failure_type
    _assert_absent(run_response.content, "GET /runs/{run_id}")
    _assert_absent(results_response.content, "GET /runs/{run_id}/results")

    client.get_run.return_value = RunResource.model_validate(run_response.json())
    shown = _invoke(client, "runs", "show", RUN_ID)
    assert shown.exit_code == 0, shown.output
    assert f"{case.stage} failed: " in shown.output
    _assert_absent(shown.output, "runs show")
    assert f"failure type: {case.failure_type}" in shown.output

    client.wait_for_run.side_effect = _terminal(f"{case.stage}-failed")
    client.get_results.return_value = ResultsResource.model_validate(results_response.json())
    failed = _invoke(client, *_STAGE_COMMANDS[case.stage])
    assert f"{case.stage} failed: " in failed.output
    _assert_absent(failed.output, f"the output of {case.stage}")
    assert f"failure type: {case.failure_type}" in failed.output

    stored = projection.lookup_run(RUN_ID).value
    assert stored is not None
    artifact = run_markdown(stored, case.stage, stored.outcome or "failed", recorded.next_action)
    _assert_absent(artifact, "the run summary artifact")


# Spec 036 T031: the answer of a destination other than Infrahub to a refused write is quoted in the
# record (`destination_response`). It is the one record text whose protection depends on
# replacement, so this test follows it the way the worker records it: inside the run's redaction
# scope, with the destination token known only as the worker's credential client registers a
# released value, and no secret list given to `_record_failure` beyond that scope's list.

_RELEASED_TOKEN = "released-destination-token-0007"  # noqa: S105 - a canary, not a credential
_PEERING_MANAGER_URL = "https://pm.invalid/api/peering/internet-exchanges/"


def _refused_create() -> Exception:
    response = requests.Response()
    response.status_code = 400
    response.url = _PEERING_MANAGER_URL
    response._content = json.dumps(
        {"local_autonomous_system": ["This field is required."], "echo": f"Token {_RELEASED_TOKEN}"}
    ).encode()
    response.request = requests.Request(
        "POST", _PEERING_MANAGER_URL, headers={"Authorization": f"Token {_RELEASED_TOKEN}"}, json={"name": "ixp"}
    ).prepare()
    error = OperationApplyFailedError(
        "Applying the operation failed.",
        apply_record=ApplyRecord(
            failed_operation="op_518aada155d790ad",
            failed_operation_detail={"action": "create", "kind": "InfraIXP", "identity": {"name": "ixp"}},
        ),
    )
    error.__cause__ = requests.HTTPError(f"400 Client Error for url: {_PEERING_MANAGER_URL}", response=response)
    return error


def test_the_answer_to_a_refused_write_reaches_the_api_and_the_cli_without_the_released_token(
    tmp_path: Path,
    client: MagicMock,  # noqa: F811 - the imported fixture.
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    projection, api, flow_run_id = _service(tmp_path)
    monkeypatch.setattr(service_flow, "_failure_destination", lambda *_args: "peeringmanager")

    with redaction_scope() as secrets, caplog.at_level(logging.DEBUG):
        # As `credential_client` does with the values the Sync API releases to the run.
        register_secret_values([_RELEASED_TOKEN])
        recorded = service_flow._record_failure(
            RUN_ID,
            "apply",
            _refused_create(),
            logging.getLogger("test-service"),
            secrets,
            projection,
            flow_run_id,
            WORKER_ID,
            dispatch_started=False,
            record=None,
        )
    assert recorded is not None

    results_response = api.get(f"/runs/{RUN_ID}/results", headers=HEADERS)
    run_response = api.get(f"/runs/{RUN_ID}", headers=HEADERS)
    stored_failure = ResultsResource.model_validate(results_response.json()).stage_failure("apply")
    assert stored_failure is not None
    assert stored_failure.failure_type == "destination_rejected_write"
    assert stored_failure.destination_response is not None
    assert '"local_autonomous_system": ["This field is required."]' in stored_failure.destination_response
    client.get_run.return_value = RunResource.model_validate(run_response.json())
    shown = _invoke(client, "runs", "show", RUN_ID)
    assert "destination response: " in shown.output
    assert "This field is required." in caplog.text
    for surface, text in (
        ("GET /runs/{run_id}/results", results_response.text),
        ("GET /runs/{run_id}", run_response.text),
        ("runs show", shown.output),
        ("the worker log", caplog.text),
    ):
        for forbidden in (_RELEASED_TOKEN, "pm.invalid", "Authorization"):
            assert forbidden not in text, f"{forbidden!r} reached {surface}"
