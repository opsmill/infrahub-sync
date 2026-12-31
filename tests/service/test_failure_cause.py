"""The cause a failed run records.

- Spec 012 FR-001: a destination schema read failure records a cause and a next action the
  reader acts on.
- Spec 007 T046: each failure type records its `failure_type` and the fields of FR-014.
- Spec 036 T020: a failed write answered with an HTTP status records the failure type of FR-019.
"""

from __future__ import annotations

import json
import logging
import ssl
from typing import TYPE_CHECKING, Any, Literal, get_args

import httpx
import pytest
import requests
from infrahub_sdk.exceptions import GraphQLError, ServerNotReachableError, ServerNotResponsiveError

from infrahub_sync import RecordLoadError
from infrahub_sync.adapter_files.loading import AdapterLoadCause, AdapterLoadError, AdapterLoadStepError
from infrahub_sync.client.models import (
    FAILURE_TYPES,
    MAX_DESTINATION_RESPONSE_TEXT,
    MAX_FAILURE_CAUSE_TEXT,
    MAX_FAILURE_NAME_TEXT,
    StageFailureResource,
)
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.infrahub_errors import MAX_REJECTED_WRITE_MESSAGE
from infrahub_sync.infrahub_relationship_input import RelationshipInputUnreadableError
from infrahub_sync.plan.errors import OperationApplyFailedError
from infrahub_sync.plan.models import ApplyRecord, FailedOperation
from infrahub_sync.potenda import (
    GROUPED_UNCERTAIN_NEXT_ACTION,
    InvalidRecord,
    SideLoadError,
    _grouped_failure_text,  # noqa: PLC2701  # the grouped apply's next action
)
from infrahub_sync.runtime_schema import DestinationSchemaUnavailableError
from infrahub_sync.runtime_schema.errors import DestinationBranchNotFoundError
from infrahub_sync.service.branch_review import ProposedChangeCloseFailedError
from infrahub_sync.service.failure_cause import (
    ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS,
    FAILURE_RECORD_KEYS,
    MAX_DESTINATION_RESPONSE_READ_BYTES,
    RESUMABLE_WRITE_NEXT_ACTION,
    adapter_load_details,
    failed_operations_evidence,
    failure_class,
    failure_record,
    operator_cause,
    resumable_next_action,
)
from tests.helpers.external_destination import http_error, httpx_error
from tests.service.failure_cases import (
    APPLIED_OPERATION,
    CASES,
    FAILED_OPERATION,
    HTTP_WRITE_OPERATION,
    NEUTRAL_TEXT,
    SOURCE,
    FailureCase,
    failed_http_write,
)

if TYPE_CHECKING:
    from collections.abc import Callable

_REASONS = ("timeout", "unreachable", "unauthorized", "forbidden", "credentials", "unconfigured", "rejected")


def test_a_missing_branch_records_the_branch_and_the_fix() -> None:
    recorded = operator_cause(DestinationBranchNotFoundError(branch="demo-test"), [])

    assert recorded["cause"] == "Branch `demo-test` does not exist in Infrahub."
    assert recorded["next_action"] == "Create it, or start the run with `--branch <existing branch>`."


@pytest.mark.parametrize("reason", _REASONS)
def test_every_schema_read_reason_records_a_cause_and_a_next_action(reason: str) -> None:
    recorded = operator_cause(DestinationSchemaUnavailableError(reason=reason, branch="demo-test"), [])

    assert "`demo-test`" in recorded["cause"]
    assert recorded["next_action"]
    assert "prefect" not in f"{recorded['cause']} {recorded['next_action']}".lower()


@pytest.mark.parametrize("reason", _REASONS)
def test_the_reasons_do_not_share_one_cause(reason: str) -> None:
    others = {
        operator_cause(DestinationSchemaUnavailableError(reason=other, branch="b"), [])["cause"]
        for other in _REASONS
        if other != reason
    }

    assert operator_cause(DestinationSchemaUnavailableError(reason=reason, branch="b"), [])["cause"] not in others


def test_a_schema_read_failure_wrapped_by_a_stage_is_still_described() -> None:
    # A plan wraps a side's load failure in a `ValueError` raised `from` the original.
    outer = ValueError("destination side could not be loaded")
    outer.__cause__ = DestinationBranchNotFoundError(branch="demo-test")

    recorded = operator_cause(outer, [])

    assert recorded["cause"] == "Branch `demo-test` does not exist in Infrahub."


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(DestinationBranchNotFoundError(branch="demo-s3cr3t-value"), id="branch-missing"),
        pytest.param(DestinationSchemaUnavailableError(reason="timeout", branch="demo-s3cr3t-value"), id="timeout"),
        pytest.param(
            DestinationSchemaUnavailableError(
                reason="forbidden", branch="main", detail="missing permission `s3cr3t-value`"
            ),
            id="forbidden-detail",
        ),
    ],
)
def test_the_cause_and_next_action_are_redacted(error: DestinationSchemaUnavailableError) -> None:
    recorded = operator_cause(error, ["s3cr3t-value"])

    assert "s3cr3t-value" not in recorded["cause"]
    assert "s3cr3t-value" not in recorded["next_action"]


@pytest.mark.parametrize("reason", [*_REASONS, "nobranch"])
def test_the_cause_and_next_action_are_capped(reason: str) -> None:
    branch = "b" * (MAX_FAILURE_CAUSE_TEXT * 2)
    error = (
        DestinationBranchNotFoundError(branch=branch)
        if reason == "nobranch"
        else DestinationSchemaUnavailableError(reason=reason, branch=branch)
    )

    recorded = operator_cause(error, [])

    assert len(recorded["cause"]) <= MAX_FAILURE_CAUSE_TEXT
    assert len(recorded["next_action"]) <= MAX_FAILURE_CAUSE_TEXT


def test_a_close_that_cannot_read_the_relationship_form_stays_a_failed_close() -> None:
    """The run has written by then, so its failure is not the one of a stage that wrote nothing."""
    failure = ProposedChangeCloseFailedError()
    failure.__cause__ = RelationshipInputUnreadableError()

    assert failure_class(failure, declarations=PACKAGED_DECLARATIONS) == "proposed_change_close_failed"


def test_an_unknown_reason_still_records_a_cause_and_a_next_action() -> None:
    recorded = operator_cause(DestinationSchemaUnavailableError(reason="novel", branch="demo-test"), [])

    assert "`demo-test`" in recorded["cause"]
    assert recorded["next_action"]


# Spec 007 T046 (FR-014 to FR-018, data-model.md "Stage failure record additions"): the record of
# each failure type. The record is built by `_failure_evidence`, the function the worker writes
# `results.<stage>_failure` with; spec 007 T053 and T054 make it call `failure_record`.


@pytest.fixture
def failure_evidence() -> Callable[..., dict[str, Any]]:
    """`_failure_evidence` of the service worker; skipped where Prefect is not installed."""
    pytest.importorskip("prefect")
    from infrahub_sync.service import flow

    return flow._failure_evidence


def _evidence(failure_evidence: Callable[..., dict[str, Any]], case: FailureCase) -> dict[str, Any]:
    exc = case.build(NEUTRAL_TEXT)
    return failure_evidence(case.stage, exc, outcome="failed", record=None, secrets=())


@pytest.mark.parametrize("case", [pytest.param(case, id=case.case_id) for case in CASES])
def test_each_failure_type_records_its_type_and_fields(
    failure_evidence: Callable[..., dict[str, Any]], case: FailureCase
) -> None:
    evidence = _evidence(failure_evidence, case)

    assert evidence["failure_type"] == case.failure_type
    assert evidence["failure_type"] in FAILURE_TYPES
    for name, expected in case.fields.items():
        if name == "record":
            assert {key: evidence["record"][key] for key in expected} == expected
        else:
            assert evidence[name] == expected, name


@pytest.mark.parametrize("case", [pytest.param(case, id=case.case_id) for case in CASES])
def test_each_failure_type_keeps_the_fields_it_records_today(
    failure_evidence: Callable[..., dict[str, Any]], case: FailureCase
) -> None:
    """The keys of spec 012 keep their meaning next to the new fields (FR-014)."""
    exc = case.build(NEUTRAL_TEXT)
    evidence = failure_evidence(case.stage, exc, outcome="failed", record=None, secrets=())

    assert evidence["failure_type"] == case.failure_type
    assert evidence["stage"] == case.stage
    assert evidence["error_type"] == type(exc).__name__
    assert evidence["cause_type"] == (None if exc.__cause__ is None else type(exc.__cause__).__name__)


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(case, id=case.case_id)
        for case in CASES
        if case.case_id in {"destination-peer-missing", "destination-peer-ambiguous", "rejected-write-with-code"}
    ],
)
def test_a_stopped_apply_keeps_its_failed_operation(
    failure_evidence: Callable[..., dict[str, Any]], case: FailureCase
) -> None:
    """FR-018: a destination peer refusal names the operation; the apply record keys stay."""
    evidence = _evidence(failure_evidence, case)

    assert evidence["failure_type"] == case.failure_type
    assert evidence["failed_operation"] == FAILED_OPERATION
    assert evidence["applied_operations"] == [APPLIED_OPERATION]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.case_id) for case in CASES])
def test_every_record_carries_every_new_key(failure_evidence: Callable[..., dict[str, Any]], case: FailureCase) -> None:
    """data-model.md: `failure_type` is always present; the other fields are `None` when not named."""
    evidence = _evidence(failure_evidence, case)

    assert set(FAILURE_RECORD_KEYS) <= set(evidence)
    assert StageFailureResource.model_validate(evidence).failure_type == case.failure_type


def test_a_stopped_apply_records_the_plan_size_and_the_failed_operation(
    failure_evidence: Callable[..., dict[str, Any]],
) -> None:
    """FR-014: the operation count and the failed operation's action, kind and identity, from the plan."""
    record = ApplyRecord(
        applied_operations=(APPLIED_OPERATION,),
        failed_operation=FAILED_OPERATION,
        operations_total=2291,
        failed_operation_detail={
            "action": "update",
            "kind": "DcimDevice",
            "identity": {"location": "r1", "name": "x" * 500},
        },
    )
    exc = OperationApplyFailedError("failed", apply_record=record)

    evidence = failure_evidence("apply", exc, outcome="ambiguous", record=None, secrets=())

    assert evidence["operations_total"] == 2291
    detail = evidence["failed_operation_detail"]
    assert (detail["action"], detail["kind"], detail["identity"]["location"]) == ("update", "DcimDevice", "r1")
    assert len(detail["identity"]["name"]) <= MAX_FAILURE_NAME_TEXT


def test_a_stopped_resume_records_the_operations_the_whole_run_wrote(
    failure_evidence: Callable[..., dict[str, Any]],
) -> None:
    """Spec 016 research R6: the written count covers every execution of the run, not only this one."""
    record = ApplyRecord(
        applied_operations=(APPLIED_OPERATION,),
        failed_operation=FAILED_OPERATION,
        operations_total=10_000,
        operations_written=6_101,
    )

    evidence = failure_evidence(
        "resume", OperationApplyFailedError("failed", apply_record=record), outcome="ambiguous", record=None, secrets=()
    )

    assert (evidence["operations_written"], evidence["operations_total"]) == (6_101, 10_000)
    assert StageFailureResource.model_validate(evidence).operations_written == 6_101


def test_a_failure_record_that_cannot_be_built_is_an_internal_error(
    failure_evidence: Callable[..., dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker never loses the whole record because the structured cause could not be built."""
    from infrahub_sync.service import flow

    def broken(*_args: object, **_kwargs: object) -> dict[str, Any]:
        raise AttributeError

    monkeypatch.setattr(flow, "failure_record", broken)

    evidence = failure_evidence("plan", RuntimeError("x"), outcome="failed", record=None, secrets=())

    assert evidence["failure_type"] == "internal_error"
    assert evidence["error_type"] == "RuntimeError"


def _from(outer: BaseException, inner: BaseException) -> BaseException:
    outer.__cause__ = inner
    return outer


def _source(inner: BaseException, adapter: str = "ipfabricsync") -> BaseException:
    return _from(SideLoadError("read failed", role="source", adapter=adapter), inner)


def _with_context(outer: BaseException, inner: BaseException) -> BaseException:
    outer.__context__ = inner
    return outer


def _httpx_status(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://source.example.test/api")
    return httpx.HTTPStatusError("refused", request=request, response=httpx.Response(status, request=request))


_INFRAHUB = {"role": "destination", "adapter": "infrahub"}
_IPFABRIC = {"role": "source", "adapter": "ipfabricsync"}


@pytest.mark.parametrize(
    ("stage", "exc", "failure_type", "system"),
    [
        pytest.param(
            "plan",
            _source(requests.ConnectTimeout("t"), "netbox"),
            "system_timeout",
            SOURCE,
            id="requests-connect-timeout",
        ),
        pytest.param("plan", _source(httpx.ReadTimeout("t")), "system_timeout", _IPFABRIC, id="httpx-timeout"),
        pytest.param("plan", _source(httpx.ConnectError("c")), "system_unreachable", _IPFABRIC, id="httpx-connect"),
        pytest.param("plan", _source(_httpx_status(401)), "token_rejected", _IPFABRIC, id="httpx-401-from-a-source"),
        pytest.param(
            "plan",
            _source(_with_context(requests.ConnectionError("c"), ssl.SSLCertVerificationError("v")), "netbox"),
            "tls_certificate_rejected",
            SOURCE,
            id="certificate-error-as-context",
        ),
        pytest.param(
            "sync",
            _from(
                OperationApplyFailedError("failed", apply_record=ApplyRecord(failed_operation="op_1")),
                ServerNotResponsiveError(url="https://infrahub.example.test", timeout=5),
            ),
            "system_timeout",
            _INFRAHUB,
            id="sync-apply-timeout",
        ),
        pytest.param(
            "verify",
            ServerNotReachableError(address="https://infrahub.example.test"),
            "system_unreachable",
            _INFRAHUB,
            id="unwrapped-sdk-error",
        ),
    ],
)
def test_the_classification_table(stage: str, exc: BaseException, failure_type: str, system: dict[str, str]) -> None:
    """T052: the exception type and the HTTP status code decide the failure type and the system."""
    recorded = failure_record(stage, exc, declarations=PACKAGED_DECLARATIONS)

    assert (recorded["failure_type"], recorded["system"]) == (failure_type, system)


def _record_load(inner: BaseException) -> BaseException:
    return _source(_from(RecordLoadError(kind="DcimInterface", source_id="12"), inner), "netbox")


@pytest.mark.parametrize(
    ("inner", "failure_type"),
    [
        pytest.param(requests.ReadTimeout("t"), "system_timeout", id="timeout"),
        pytest.param(httpx.ConnectError("c"), "system_unreachable", id="connection"),
        pytest.param(_httpx_status(401), "token_rejected", id="token"),
    ],
)
def test_a_transport_failure_while_a_record_is_converted_names_the_system_and_the_record(
    inner: BaseException, failure_type: str
) -> None:
    """FR-017: a source that stops answering while record 12 is converted is a transport failure, not the record's."""
    recorded = failure_record("plan", _record_load(inner), declarations=PACKAGED_DECLARATIONS)

    assert (recorded["failure_type"], recorded["system"]) == (failure_type, SOURCE)
    assert recorded["record"] == {"kind": "DcimInterface", "source_id": "12"}


def test_a_record_load_failure_without_a_transport_cause_stays_a_record_failure() -> None:
    """A conversion error of record 12 that no transport error caused is still `record_load_failed`."""
    recorded = failure_record(
        "plan", _record_load(RuntimeError("conversion failed")), declarations=PACKAGED_DECLARATIONS
    )

    assert recorded["failure_type"] == "record_load_failed"
    assert recorded["record"] == {"kind": "DcimInterface", "source_id": "12"}


def test_infrahubs_message_goes_through_the_masking_pass() -> None:
    rejected = GraphQLError(errors=[{"message": "value s3cr3t-value is not allowed"}])
    exc = _from(OperationApplyFailedError("failed", apply_record=ApplyRecord(failed_operation="op_1")), rejected)

    recorded = failure_record("apply", exc, secrets=["s3cr3t-value"], declarations=PACKAGED_DECLARATIONS)

    assert recorded["failure_type"] == "destination_rejected_write"
    assert "s3cr3t-value" not in recorded["infrahub_message"]


@pytest.mark.parametrize("offset", [0, 10, MAX_REJECTED_WRITE_MESSAGE - 20, MAX_REJECTED_WRITE_MESSAGE - 5])
def test_a_secret_in_infrahubs_rejection_message_is_masked_before_the_message_is_cut(offset: int) -> None:
    """A secret in Infrahub's own message is masked, also when it crosses the length limit (FR-019)."""
    secret = "s3cr3t-T0KEN-value-0123456789abcdef"  # noqa: S105 - a test credential
    message = "x" * offset + secret + " y" * MAX_REJECTED_WRITE_MESSAGE
    rejected = GraphQLError(errors=[{"message": message, "extensions": {"code": "X"}}], query="", variables={})
    error = OperationApplyFailedError("apply failed", apply_record=ApplyRecord())
    error.__cause__ = rejected

    record = failure_record("apply", error, secrets=[secret], declarations=PACKAGED_DECLARATIONS)

    assert record["failure_type"] == "destination_rejected_write"
    recorded = record["infrahub_message"]
    assert recorded is not None
    assert len(recorded) <= MAX_REJECTED_WRITE_MESSAGE
    assert secret[:4] not in recorded


@pytest.mark.parametrize(
    ("resumable", "ending"),
    [
        pytest.param(False, "then plan again.", id="not-resumable"),
        pytest.param(
            True,
            "then run `infrahub-sync verify RUN_ID` again, then "
            "`infrahub-sync runs resume RUN_ID --expected-checksum CHECKSUM`.",
            id="resumable",
        ),
    ],
)
def test_an_unreachable_destination_names_the_next_step_of_the_run(resumable: bool, ending: str) -> None:  # noqa: FBT001
    """Spec 016: a run that keeps its saved plan continues with `verify` and `runs resume`."""
    recorded = failure_record(
        "verify",
        ServerNotReachableError(address="https://infrahub.example.test"),
        resumable=resumable,
        declarations=PACKAGED_DECLARATIONS,
    )

    assert recorded["next_action"].startswith("Check that infrahub answers at the address the configuration names")
    assert recorded["next_action"].endswith(ending)


def test_a_record_load_failure_keeps_plan_again_on_a_resumable_run() -> None:
    """A fix in the source data needs a new plan: a resume writes the saved plan's values."""
    exc = _record_load(ValueError("bad value"))

    recorded = failure_record("resume", exc, resumable=True, declarations=PACKAGED_DECLARATIONS)

    assert recorded["failure_type"] == "record_load_failed"
    assert recorded["next_action"].endswith("then plan again.")


def _guard_contention() -> BaseException:
    """The write guard's refusal after its wait for another writer's hold ended."""
    apply_guard = pytest.importorskip("infrahub_sync.service.apply_guard")
    return apply_guard.ApplyGuardContentionError("another writer holds this configuration's write guard")


@pytest.mark.parametrize(
    ("resumable", "ending"),
    [
        pytest.param(False, "then plan again.", id="not-resumable"),
        pytest.param(
            True,
            "then run `infrahub-sync verify RUN_ID` again, then "
            "`infrahub-sync runs resume RUN_ID --expected-checksum CHECKSUM`.",
            id="resumable",
        ),
    ],
)
def test_a_contended_write_guard_names_the_active_run(resumable: bool, ending: str) -> None:  # noqa: FBT001
    """INFP-647: the record names the run that was writing, from the caller's lookup only."""
    recorded = failure_record(
        "apply",
        _guard_contention(),
        resumable=resumable,
        active_run_id="run-holder-1",
        declarations=PACKAGED_DECLARATIONS,
    )

    assert recorded["failure_type"] == "write_guard_contended"
    assert recorded["system"] is None
    assert recorded["active_run_id"] == "run-holder-1"
    assert recorded["cause"].startswith("Sync run run-holder-1 was writing to this configuration")
    assert recorded["next_action"].startswith("Check that run with `infrahub-sync runs show run-holder-1`")
    assert recorded["next_action"].endswith(ending)
    assert StageFailureResource.model_validate(recorded).active_run_id == "run-holder-1"


def test_a_contended_write_guard_without_a_known_run_says_so() -> None:
    """No run found writing: the record says the holder is not known, and names no run."""
    recorded = failure_record("sync", _guard_contention(), declarations=PACKAGED_DECLARATIONS)

    assert recorded["failure_type"] == "write_guard_contended"
    assert recorded["active_run_id"] is None
    assert recorded["cause"].endswith("Which Sync run holds the guard is not known")
    assert "`infrahub-sync runs list`" in recorded["next_action"]


_VERIFY_AND_RESUME_ENDING = (
    "then run `infrahub-sync verify RUN_ID` again, then "
    "`infrahub-sync runs resume RUN_ID --expected-checksum CHECKSUM`."
)


@pytest.mark.parametrize(
    ("active_run_id", "active_run_ended", "cause", "next_action"),
    [
        pytest.param(
            "run-holder-1",
            False,
            "Sync run run-holder-1 was writing to this configuration and held its write guard when this write's "
            "wait for the guard ended, so this write did not start and changed nothing",
            "Check that run with `infrahub-sync runs show run-holder-1` and wait for it to finish, then plan again.",
            id="named-write-open",
        ),
        pytest.param(
            "run-holder-1",
            True,
            "Sync run run-holder-1 held this configuration's write guard when this write's wait for the guard "
            "ended, although its write had ended before that wait began, so this write did not start and "
            "changed nothing",
            "The guard is released only when the worker of run run-holder-1 stops. Ask the administrator of the "
            "Sync service to stop or restart that worker, then plan again.",
            id="named-write-ended",
        ),
        pytest.param(
            None,
            False,
            "Another writer held this configuration's write guard when this write's wait for the guard ended, "
            "so this write did not start and changed nothing. Which Sync run holds the guard is not known",
            "List the runs of this configuration with `infrahub-sync runs list` and wait for its write to finish, "
            "then plan again.",
            id="not-known",
        ),
        pytest.param(
            None,
            True,
            "Another writer held this configuration's write guard when this write's wait for the guard ended, "
            "so this write did not start and changed nothing. Which Sync run holds the guard is not known",
            "List the runs of this configuration with `infrahub-sync runs list` and wait for its write to finish, "
            "then plan again.",
            id="not-known-ended-flag-ignored",
        ),
    ],
)
def test_a_contended_write_guard_has_one_cause_and_next_action_per_holder_case(
    active_run_id: str | None,
    active_run_ended: bool,  # noqa: FBT001
    cause: str,
    next_action: str,
) -> None:
    """Spec 028 contract: the exact cause and next action of the three holder cases."""
    recorded = failure_record(
        "sync",
        _guard_contention(),
        active_run_id=active_run_id,
        active_run_ended=active_run_ended,
        declarations=PACKAGED_DECLARATIONS,
    )

    assert recorded["active_run_id"] == active_run_id
    assert recorded["cause"] == cause
    assert recorded["next_action"] == next_action
    assert "active_run_ended" not in recorded


def test_a_contended_write_guard_whose_holder_write_ended_never_says_to_wait_for_it() -> None:
    """US3: a holder whose write has ended is not waited for; its worker must stop."""
    recorded = failure_record(
        "apply",
        _guard_contention(),
        active_run_id="run-holder-1",
        active_run_ended=True,
        declarations=PACKAGED_DECLARATIONS,
    )

    assert "wait for it to finish" not in recorded["next_action"]
    assert "runs show" not in recorded["next_action"]
    assert recorded["failure_type"] == "write_guard_contended"
    assert StageFailureResource.model_validate(recorded).active_run_id == "run-holder-1"


def test_a_resume_contended_by_a_holder_whose_write_ended_ends_with_verify_then_resume() -> None:
    """A failed `runs resume` keeps its saved plan: the ended variant ends with verify, then resume."""
    recorded = failure_record(
        "resume",
        _guard_contention(),
        resumable=True,
        active_run_id="run-holder-1",
        active_run_ended=True,
        declarations=PACKAGED_DECLARATIONS,
    )

    assert recorded["next_action"] == (
        "The guard is released only when the worker of run run-holder-1 stops. Ask the administrator of the "
        "Sync service to stop or restart that worker, " + _VERIFY_AND_RESUME_ENDING
    )
    assert "plan again" not in recorded["next_action"]


def test_an_active_run_id_is_recorded_only_for_a_contended_write_guard() -> None:
    """Another failure never carries a run ID it did not look up for."""
    recorded = failure_record(
        "apply",
        ServerNotReachableError(address="https://x.test"),
        active_run_id="run-x",
        declarations=PACKAGED_DECLARATIONS,
    )

    assert recorded["active_run_id"] is None


@pytest.mark.parametrize(
    ("inner", "expected"),
    [
        pytest.param(
            ServerNotResponsiveError(url="https://infrahub.example.test", timeout=5),
            {"next_action": RESUMABLE_WRITE_NEXT_ACTION},
            id="reach-unknown-resumes",
        ),
        pytest.param(_record_load(ValueError("bad value")), {}, id="source-fix-keeps-plan-again"),
    ],
)
def test_the_resume_advice_skips_a_failure_fixed_in_the_source(inner: BaseException, expected: dict[str, str]) -> None:
    """A wrapped apply failure whose fix is in the source keeps its template's new-plan advice."""
    exc = _from(OperationApplyFailedError("failed", apply_record=ApplyRecord(failed_operation="op_1")), inner)

    assert resumable_next_action(exc, (), declarations=PACKAGED_DECLARATIONS) == expected


def test_a_grouped_apply_with_an_unconfirmed_write_names_a_resume() -> None:
    """A group request that timed out keeps its saved plan: the new-plan advice gives way to verify, then resume."""
    inner = ServerNotResponsiveError(url="https://infrahub.example.test", timeout=5)
    record = ApplyRecord(unconfirmed_operations=("op_1",))
    _summary, _reach, next_action = _grouped_failure_text(inner, record, destination=None)
    exc = _from(OperationApplyFailedError("failed", apply_record=record, next_action=next_action), inner)

    assert next_action == GROUPED_UNCERTAIN_NEXT_ACTION
    assert resumable_next_action(exc, (), declarations=PACKAGED_DECLARATIONS) == {
        "next_action": RESUMABLE_WRITE_NEXT_ACTION
    }


def test_the_next_action_of_a_version_that_is_not_valid_names_configs_version_and_schedules_change() -> None:
    """T135, FR-026a: the refusal is for one configuration version; a new one, and a schedule changed to it, repair it."""
    error = AdapterLoadError("adapter-version-not-validated", adapter_name="netbox", adapter_version="1.0.0")

    next_action = failure_record("sync", error, declarations=PACKAGED_DECLARATIONS)["next_action"]

    assert "`infrahub-sync configs version`" in next_action
    assert "`infrahub-sync schedules change`" in next_action
    assert "adapters install" not in next_action


def test_the_next_action_of_an_adapter_with_no_active_version_names_the_install() -> None:
    error = AdapterLoadError("adapter-not-installed", adapter_name="netbox")

    record = failure_record("sync", error, declarations=PACKAGED_DECLARATIONS)

    assert record["cause"] == "The adapter netbox has no active version in this deployment"
    assert "`infrahub-sync adapters install`" in record["next_action"]


def test_a_pending_install_of_the_adapter_adds_its_cause_to_the_failure() -> None:
    """T267, T273: the code stays `adapter-not-installed`; the detail and the text name the pending install."""
    error = AdapterLoadError("adapter-not-installed", adapter_name="netbox", pending_cause="adapter-git-unavailable")

    record = failure_record("sync", error, declarations=PACKAGED_DECLARATIONS)
    details = adapter_load_details(error)

    assert details["reason"] == "adapter-not-installed"
    assert details["pending_install"] == {"cause": "adapter-git-unavailable"}
    assert record["cause"] == (
        "The adapter netbox has no active version in this deployment; the install of its listed version by a "
        "start is pending (adapter-git-unavailable)"
    )
    assert "adapter-git-unavailable" not in str(
        adapter_load_details(AdapterLoadError("adapter-not-installed", adapter_name="netbox"))
    )


# The repair list of decision 2 (contracts/http-api.md, "Run refusals at start"): the causes that an
# install by an administrator repairs (FR-026c).
_REPAIR_LIST = frozenset(
    {
        "adapter-not-installed",
        "adapter-declaration-unreadable",
        "adapter-version-removed",
        "adapter-sync-version-unsupported",
        "adapter-library-version",
        "adapter-library-provided",
        "adapter-library-missing",
        "adapter-load-failed",
    }
)


def test_the_repair_list_is_the_one_of_the_contract() -> None:
    """``adapter-version-not-validated`` stays out: a corrected configuration version repairs it (FR-026c).

    Decision 3: ``adapter-declaration-unreadable`` is in the list, and ``adapter-unpack-dir-error``,
    a condition of the deployment, is not.
    """
    assert frozenset(ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS) == _REPAIR_LIST
    assert "adapter-version-not-validated" not in ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS
    assert "adapter-declaration-unreadable" in ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS
    assert "adapter-unpack-dir-error" not in ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS
    assert set(get_args(AdapterLoadCause)) >= ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS


@pytest.mark.parametrize("code", get_args(AdapterLoadCause))
def test_a_schedule_waits_for_an_adapter_action_only_for_a_cause_whose_next_action_is_one(code: str) -> None:
    """The causes of the repair list are the causes whose next action starts with an install.

    A schedule shows that it waits for an install only for these causes (spec 031, decision 2,
    FR-026c); the next action of every other cause asks for another action first, and no next
    action names the removed move or the removed activation (FR-056).
    """
    error = AdapterLoadError(code, adapter_name="netbox", adapter_version="1.0.0")  # ty: ignore[invalid-argument-type]
    next_action = failure_record("sync", error, declarations=PACKAGED_DECLARATIONS)["next_action"]

    starts_with_an_adapter_action = next_action.startswith("Ask an Adapter Manager to install")
    assert (code in ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS) == starts_with_an_adapter_action
    assert "adapters move" not in next_action
    assert "adapters activate" not in next_action
    assert "kept version" not in next_action


@pytest.mark.parametrize("stage", ["plan", "sync"])
def test_a_run_that_recorded_another_adapter_version_is_told_to_plan_again(stage: str) -> None:
    """``adapter-version-changed``: an earlier execution recorded another adapter version; only a new run repairs it."""
    error = AdapterLoadError("adapter-version-changed", adapter_name="netbox", adapter_version="1.1.0")

    record = failure_record(stage, error, declarations=PACKAGED_DECLARATIONS)

    assert record["failure_type"] == "adapter_unavailable"
    assert adapter_load_details(error)["reason"] == "adapter-version-changed"
    assert "netbox" in record["cause"]
    assert "1.1.0" in record["cause"]
    assert record["next_action"].startswith("Plan again")
    assert "resume" not in record["next_action"]
    assert "adapter-version-changed" not in ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS


# --- The cause codes of decision 3 (FR-030d to FR-030f) -----------------------------------------

_MARKER = "failure-marker-db.internal-10.0.0.7"


def test_a_disk_error_of_the_unpack_directory_names_the_directory_and_records_the_class_only() -> None:
    """FR-030d: a condition of the deployment; the record holds the class of the error, not its text."""
    error = AdapterLoadError(
        "adapter-unpack-dir-error", adapter_name="netbox", adapter_version="1.0.0", error_type="PermissionError"
    )

    record = failure_record("sync", error, declarations=PACKAGED_DECLARATIONS)
    details = adapter_load_details(error)

    assert record["failure_type"] == "adapter_unavailable"
    assert record["cause"] == (
        "The adapter netbox 1.0.0 cannot be loaded: the directory of the installed adapter versions of the worker "
        "gives a disk error"
    )
    assert "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR" in record["next_action"]
    assert "adapters install" not in record["next_action"]
    assert (details["reason"], details["cause_type"]) == ("adapter-unpack-dir-error", "PermissionError")
    assert "error_type_of_import" not in details


def test_a_stored_declaration_that_cannot_be_read_names_the_install_only() -> None:
    """FR-030e: in the repair list, so the next action is an install; no activation exists (FR-056)."""
    error = AdapterLoadError("adapter-declaration-unreadable", adapter_name="netbox", adapter_version="1.0.0")

    record = failure_record("sync", error, declarations=PACKAGED_DECLARATIONS)

    assert record["failure_type"] == "adapter_unavailable"
    assert record["cause"] == "The stored declaration of the adapter netbox 1.0.0 cannot be read"
    assert "`infrahub-sync adapters install`" in record["next_action"]
    assert "adapters activate" not in record["next_action"]
    assert "an earlier version again" in record["next_action"]
    assert adapter_load_details(error)["reason"] == "adapter-declaration-unreadable"


def test_a_store_error_of_the_loading_step_is_an_ordinary_failure_with_its_class_and_not_its_text(
    failure_evidence: Callable[..., dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    """FR-030f: no adapter cause code; the record holds the class of the error and never its message."""

    class OperationalError(Exception):
        pass

    def connect() -> None:
        message = f"could not connect to {_MARKER}"
        raise OperationalError(message)

    def load() -> None:
        # As `load_registered_adapter` raises it: from nothing, with the class of the error only.
        try:
            connect()
        except OperationalError as error:
            raise AdapterLoadStepError(adapter_name="netbox", error_type=type(error).__name__) from None

    with pytest.raises(AdapterLoadStepError) as raised:
        load()
    failed = raised.value

    evidence = failure_evidence("plan", failed, outcome="failed", record=None, secrets=())

    assert evidence["failure_type"] == "internal_error"
    assert evidence.get("reason") is None
    assert evidence.get("adapter") is None
    assert (evidence["error_type"], evidence["cause_type"]) == ("AdapterLoadStepError", "OperationalError")
    assert _MARKER not in json.dumps(evidence, default=str)
    assert _MARKER not in str(failed)
    assert _MARKER not in caplog.text


# Spec 036 T020 (FR-019, SC-004, contracts/failure-types.md): a write that a destination outside
# Sync answered with an HTTP status. The test destination `peeringmanager` raises the error during
# apply, through `requests` or `httpx`, directly or wrapped in the adapter's own exception.

_HTTP_ERROR_STATUSES = range(400, 600)
_HTTP_WRITE_FORMS = [
    pytest.param("requests", False, id="requests"),
    pytest.param("requests", True, id="requests-wrapped"),
    pytest.param("httpx", False, id="httpx"),
    pytest.param("httpx", True, id="httpx-wrapped"),
]
_PEERINGMANAGER = {"role": "destination", "adapter": "peeringmanager"}


def _expected_write_failure_type(status: int) -> str:
    """The failure type that contracts/failure-types.md gives a failed write answered with `status`."""
    if status == 401:
        return "token_rejected"
    if status == 403:
        return "permission_missing"
    if status == 404:
        return "destination_peer_missing"
    if status == 429 or status >= 500:
        return "destination_unavailable"
    return "destination_rejected_write"


@pytest.mark.parametrize(("client", "wrapped"), _HTTP_WRITE_FORMS)
@pytest.mark.parametrize("status", _HTTP_ERROR_STATUSES)
def test_every_http_status_of_a_failed_write_has_its_failure_type(
    status: int,
    client: Literal["requests", "httpx"],
    wrapped: bool,  # noqa: FBT001
) -> None:
    exc = failed_http_write(status, client=client, wrapped=wrapped)

    recorded = failure_record("apply", exc, destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS)

    assert recorded["failure_type"] == _expected_write_failure_type(status)
    assert recorded["failure_type"] != "internal_error"
    assert recorded["system"] == _PEERINGMANAGER
    if status not in {401, 403}:
        assert f"HTTP {status}" in recorded["cause"]
        assert recorded["node_kind"] == HTTP_WRITE_OPERATION.kind


@pytest.mark.parametrize(("client", "wrapped"), _HTTP_WRITE_FORMS)
@pytest.mark.parametrize("status", [429, 500, 502, 503, 504, 599])
def test_a_write_that_the_destination_did_not_process_names_a_resume(
    status: int,
    client: Literal["requests", "httpx"],
    wrapped: bool,  # noqa: FBT001
) -> None:
    exc = failed_http_write(status, client=client, wrapped=wrapped)

    recorded = failure_record(
        "apply", exc, destination_adapter="peeringmanager", resumable=True, declarations=PACKAGED_DECLARATIONS
    )

    assert recorded["failure_type"] == "destination_unavailable"
    assert recorded["next_action"].startswith("Check that peeringmanager is running and accepts requests")
    assert recorded["next_action"].endswith(_VERIFY_AND_RESUME_ENDING)
    assert resumable_next_action(exc, (), declarations=PACKAGED_DECLARATIONS) == {
        "next_action": RESUMABLE_WRITE_NEXT_ACTION
    }


@pytest.mark.parametrize("status", [400, 404, 409, 422])
def test_a_rejected_write_or_a_missing_node_names_a_new_plan_and_no_resume(status: int) -> None:
    """A resume would send the same payload, or refer to the same missing node, again."""
    exc = failed_http_write(status)

    recorded = failure_record(
        "apply", exc, destination_adapter="peeringmanager", resumable=True, declarations=PACKAGED_DECLARATIONS
    )

    assert "runs resume" not in (recorded.get("next_action") or "")
    assert resumable_next_action(exc, (), declarations=PACKAGED_DECLARATIONS) == {}


@pytest.mark.parametrize(
    ("status", "names_a_resume"),
    [
        pytest.param(503, True, id="503-resumes"),
        pytest.param(429, True, id="429-resumes"),
        pytest.param(422, False, id="422-plans-again"),
        pytest.param(404, False, id="404-plans-again"),
    ],
)
def test_the_recorded_next_action_of_a_failed_http_write_on_a_run_that_keeps_its_plan(
    failure_evidence: Callable[..., dict[str, Any]],
    status: int,
    names_a_resume: bool,  # noqa: FBT001
) -> None:
    """The record the worker writes: the next action of the wrapper, or the resume that replaces it."""
    exc = failed_http_write(status)

    evidence = failure_evidence("apply", exc, outcome="ambiguous", record=None, secrets=(), resumable=True)

    assert evidence["failure_type"] == _expected_write_failure_type(status)
    assert ("runs resume" in evidence["next_action"]) is names_a_resume
    if not names_a_resume:
        assert "`plan`" in evidence["next_action"]


@pytest.mark.parametrize("role", ["source", "destination"])
@pytest.mark.parametrize("client", ["requests", "httpx"])
@pytest.mark.parametrize("status", _HTTP_ERROR_STATUSES)
def test_a_read_failure_with_an_http_status_keeps_its_failure_type(
    status: int, client: Literal["requests", "httpx"], role: Literal["source", "destination"]
) -> None:
    """Only a failed write maps the new statuses: a side read keeps the class it records today."""
    inner = http_error(status) if client == "requests" else httpx_error(status)
    exc = _from(SideLoadError("read failed", role=role, adapter="peeringmanager"), inner)

    recorded = failure_record("plan", exc, destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS)

    expected = {401: "token_rejected", 403: "permission_missing"}.get(status, "internal_error")
    assert recorded["failure_type"] == expected


def test_destination_unavailable_is_a_failure_type_of_the_http_api() -> None:
    assert "destination_unavailable" in FAILURE_TYPES


@pytest.mark.parametrize("client", ["requests", "httpx"])
@pytest.mark.parametrize(
    ("status", "failure_type", "cause"),
    [
        pytest.param(401, "token_rejected", "The destination (peeringmanager) rejected the token", id="401"),
        pytest.param(
            403,
            "permission_missing",
            "The destination (peeringmanager) refused the request: the account lacks a permission",
            id="403",
        ),
    ],
)
def test_a_refused_token_of_another_destination_names_that_destination_and_not_infrahub(
    failure_evidence: Callable[..., dict[str, Any]],
    client: Literal["requests", "httpx"],
    status: int,
    failure_type: str,
    cause: str,
) -> None:
    """FR-020: an `httpx` 401 or 403 of `peeringmanager` is not described as Infrahub's refusal."""
    exc = failed_http_write(status, client=client)

    evidence = failure_evidence(
        "apply", exc, outcome="ambiguous", record=None, secrets=(), destination_adapter="peeringmanager"
    )

    assert evidence["failure_type"] == failure_type
    assert evidence.get("infrahub_error") is None
    assert evidence["cause"] == cause


# Spec 036 T031, first live run: a destination read that failed with a validation error of the
# adapter's model was recorded as `internal_error` with no cause; the message was only in the
# worker log. The record now names the kind, the field and the validation message, never the value.

_INVALID_STATUS = InvalidRecord(
    kind="InfraBGPPeerGroup",
    field="status",
    error_type="string_type",
    message="Input should be a valid string",
    count=1,
)


def _invalid_read(invalid: InvalidRecord | None, role: Literal["source", "destination"] = "destination") -> Exception:
    error = SideLoadError(
        "An error occurred while loading: input_value={'value': 'enabled'}",
        role=role,
        adapter="peeringmanager",
        invalid_record=invalid,
    )
    error.__cause__ = ValueError("1 validation error for InfraBGPPeerGroup")
    return error


def test_a_read_that_failed_validation_names_the_kind_the_field_and_the_message() -> None:
    recorded = failure_record(
        "plan", _invalid_read(_INVALID_STATUS), destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS
    )

    assert recorded["failure_type"] == "internal_error"
    assert recorded["system"] == {"role": "destination", "adapter": "peeringmanager"}
    assert (recorded["node_kind"], recorded["field"]) == ("InfraBGPPeerGroup", "status")
    assert recorded["cause"] == (
        "The destination (peeringmanager) could not be read: a record of kind InfraBGPPeerGroup failed the "
        "validation of field status: Input should be a valid string (string_type)"
    )
    assert "plan again" in recorded["next_action"]
    assert "enabled" not in json.dumps(recorded)
    assert StageFailureResource.model_validate(recorded).field == "status"


@pytest.mark.parametrize("error_type", ["value_error", "assertion_error", "custom_rule"])
def test_a_validation_message_that_can_repeat_the_value_is_never_quoted(error_type: str) -> None:
    """Product owner, 2026-12-09: outside the allow-list only the kind, the field and the type are kept.

    No secret list is given: the message is left out, not redacted.
    """
    secret = "pm-secret-canary-0042"  # noqa: S105 - a canary, not a credential
    invalid = InvalidRecord(
        kind="InfraIXP", field="slug", error_type=error_type, message=f"Value error, {secret} is taken", count=3
    )

    recorded = failure_record(
        "plan",
        _invalid_read(invalid, role="source"),
        destination_adapter="peeringmanager",
        declarations=PACKAGED_DECLARATIONS,
    )

    assert recorded["cause"] == (
        "The source (peeringmanager) could not be read: a record of kind InfraIXP failed the validation of field "
        f"slug ({error_type}); 2 more validation errors"
    )
    assert (recorded["node_kind"], recorded["field"]) == ("InfraIXP", "slug")
    assert secret not in json.dumps(recorded)


def test_a_secret_in_its_json_form_in_a_quoted_validation_message_is_redacted() -> None:
    """The quoted message is redacted with the JSON string forms of the run's secrets, as `destination_response` is."""
    secret = 'pm"secret\\canary-0042'  # noqa: S105 - a canary, not a credential
    escaped = json.dumps(secret)[1:-1]
    assert escaped != secret
    invalid = InvalidRecord(
        kind="InfraIXP",
        field="slug",
        error_type="string_type",
        message=f"Input should be a valid string {escaped}",
        count=1,
    )

    recorded = failure_record(
        "plan",
        _invalid_read(invalid, role="source"),
        secrets=(secret,),
        destination_adapter="peeringmanager",
        declarations=PACKAGED_DECLARATIONS,
    )

    assert escaped not in recorded["cause"]
    assert recorded["cause"].endswith("Input should be a valid string *** (string_type)")


def test_a_read_failure_without_an_invalid_record_keeps_its_record() -> None:
    recorded = failure_record(
        "plan", _invalid_read(None), destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS
    )

    assert recorded["failure_type"] == "internal_error"
    assert (recorded["node_kind"], recorded["field"]) == (None, None)
    assert "cause" not in recorded


def test_a_typed_failure_of_a_read_keeps_its_own_cause_over_the_invalid_record() -> None:
    """The validation summary fills only a record that names no other failure type."""
    error = SideLoadError("read failed", role="source", adapter="netbox", invalid_record=_INVALID_STATUS)
    error.__cause__ = requests.ConnectionError("refused")

    recorded = failure_record("plan", error, declarations=PACKAGED_DECLARATIONS)

    assert recorded["failure_type"] == "system_unreachable"
    assert recorded["cause"] == "The source (netbox) could not be reached"
    assert (recorded["node_kind"], recorded["field"]) == (None, None)


# Spec 036 T031, second live run: Peering Manager answered a create with
# `400 {"local_autonomous_system":["This field is required."]}`; the run recorded
# `destination_rejected_write`, but the answer was in neither the run record nor the worker log.
# The record now holds a capped, redacted excerpt of the body of the answer, never the address,
# the request or its headers.

_PM_TOKEN = "pm-token-canary-7f3a91"  # noqa: S105 - a canary, not a credential
_PM_URL = f"https://pm.invalid/api/peering/internet-exchanges/?key={_PM_TOKEN}"
_REQUIRED = '{"local_autonomous_system":["This field is required."]}'


def _refused_write(
    body: bytes, *, client: Literal["requests", "httpx"] = "requests", status: int = 400
) -> BaseException:
    """The engine's wrapper of a write that the destination answered with `status` and `body`."""
    inner: Exception
    if client == "requests":
        response = requests.Response()
        response.status_code = status
        response.url = _PM_URL
        response._content = body
        response.request = requests.Request(
            "POST", _PM_URL, headers={"Authorization": f"Token {_PM_TOKEN}"}, json={"name": "ixp"}
        ).prepare()
        inner = requests.HTTPError(f"{status} Client Error for url: {_PM_URL}", response=response)
    else:
        request = httpx.Request("POST", _PM_URL, headers={"Authorization": f"Token {_PM_TOKEN}"}, json={"name": "ixp"})
        inner = httpx.HTTPStatusError(
            f"{status} for url {_PM_URL}",
            request=request,
            response=httpx.Response(status, request=request, content=body),
        )
    record = ApplyRecord(
        applied_operations=(APPLIED_OPERATION,),
        failed_operation=HTTP_WRITE_OPERATION.operation_id,
        failed_operation_detail={
            "action": HTTP_WRITE_OPERATION.action,
            "kind": HTTP_WRITE_OPERATION.kind,
            "identity": HTTP_WRITE_OPERATION.identity,
        },
    )
    return _from(OperationApplyFailedError("Applying the operation failed.", apply_record=record), inner)


@pytest.mark.parametrize("client", ["requests", "httpx"])
def test_a_refused_write_records_the_body_of_the_answer(client: Literal["requests", "httpx"]) -> None:
    exc = _refused_write(_REQUIRED.encode(), client=client)

    recorded = failure_record(
        "apply", exc, secrets=(_PM_TOKEN,), destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS
    )

    assert recorded["failure_type"] == "destination_rejected_write"
    assert recorded["destination_response"] == _REQUIRED
    assert StageFailureResource.model_validate(recorded).destination_response == _REQUIRED
    rendered = json.dumps(recorded)
    for forbidden in (_PM_TOKEN, "pm.invalid", "Authorization", "ixp"):
        assert forbidden not in rendered


def test_the_body_of_a_refused_write_is_redacted_in_every_form_json_writes_a_secret() -> None:
    secret = 'Wq7Zm"ss\\wo,rd'  # noqa: S105 - a canary, not a credential
    body = json.dumps({"detail": f"token {secret} refused", "raw": secret}).encode()

    recorded = failure_record(
        "apply",
        _refused_write(body),
        secrets=(secret,),
        destination_adapter="peeringmanager",
        declarations=PACKAGED_DECLARATIONS,
    )

    assert "Wq7Zm" not in recorded["destination_response"]
    assert "refused" in recorded["destination_response"]


@pytest.mark.parametrize(
    ("prefix", "secret"),
    [
        pytest.param("token ", "Wq7Zm" + "k" * (20 * MAX_DESTINATION_RESPONSE_TEXT), id="long-secret"),
        # Blank text is joined to one space after redaction, so a secret far into the body reaches the excerpt.
        pytest.param(" " * (16 * MAX_DESTINATION_RESPONSE_TEXT - 11) + "token ", "Wq7Zm-secret", id="after-blank-text"),
    ],
)
def test_a_secret_far_into_the_body_of_a_refused_write_is_redacted(prefix: str, secret: str) -> None:
    body = f"{prefix}{secret} refused".encode()

    recorded = failure_record(
        "apply",
        _refused_write(body),
        secrets=(secret,),
        destination_adapter="peeringmanager",
        declarations=PACKAGED_DECLARATIONS,
    )

    assert "Wq7Zm" not in recorded["destination_response"]
    assert recorded["destination_response"] == "token *** refused"


def test_a_secret_that_the_read_limit_splits_leaves_none_of_its_characters() -> None:
    """Only the start of a large body is redacted; a secret cut at that limit is dropped, not quoted in part."""
    secret = "Wq7Zm-" + "k" * 40
    # The secret starts 10 bytes before the read limit, so the limit splits it.
    body = ("x" * (MAX_DESTINATION_RESPONSE_READ_BYTES - 10) + secret + " refused").encode()

    recorded = failure_record(
        "apply",
        _refused_write(body),
        secrets=(secret,),
        destination_adapter="peeringmanager",
        declarations=PACKAGED_DECLARATIONS,
    )

    excerpt = recorded["destination_response"]
    assert "Wq7Zm" not in excerpt
    assert set(excerpt.rstrip("…")) == {"x"}


def test_a_body_far_larger_than_the_read_limit_is_recorded_from_its_start() -> None:
    body = b"refused " + b"y" * (8 * MAX_DESTINATION_RESPONSE_READ_BYTES)

    recorded = failure_record(
        "apply", _refused_write(body), destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS
    )

    excerpt = recorded["destination_response"]
    assert excerpt.startswith("refused y")
    assert len(excerpt) <= MAX_DESTINATION_RESPONSE_TEXT


def test_the_body_of_a_refused_write_is_capped_and_stripped_of_control_characters() -> None:
    body = ("x" * 5000 + "\x1b[31m").encode()

    recorded = failure_record(
        "apply", _refused_write(body), destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS
    )

    excerpt = recorded["destination_response"]
    assert len(excerpt) <= MAX_DESTINATION_RESPONSE_TEXT
    assert excerpt.endswith("…")
    assert "\x1b" not in excerpt


@pytest.mark.parametrize("body", [b"", b"   \n"], ids=["empty", "blank"])
def test_an_empty_answer_records_no_body(body: bytes) -> None:
    recorded = failure_record(
        "apply", _refused_write(body), destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS
    )

    assert recorded["failure_type"] == "destination_rejected_write"
    assert recorded.get("destination_response") is None


def test_an_answer_whose_body_cannot_be_read_keeps_the_failure_type() -> None:
    """A streamed `httpx` answer that was never read has no body to quote; the record must not fail."""
    request = httpx.Request("POST", _PM_URL)
    response = httpx.Response(422, request=request, stream=httpx.ByteStream(_REQUIRED.encode()))
    inner = httpx.HTTPStatusError("422", request=request, response=response)
    exc = _from(OperationApplyFailedError("Applying the operation failed.", apply_record=ApplyRecord()), inner)

    recorded = failure_record("apply", exc, destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS)

    assert recorded["failure_type"] == "destination_rejected_write"
    assert recorded.get("destination_response") is None


def test_a_failed_write_to_infrahub_records_no_body() -> None:
    """The record of an Infrahub destination keeps its values: Infrahub's own message is `infrahub_message`."""
    recorded = failure_record("apply", _refused_write(_REQUIRED.encode()), declarations=PACKAGED_DECLARATIONS)

    assert recorded.get("destination_response") is None


def test_a_read_failure_with_an_http_answer_records_no_body() -> None:
    """Only a failed write quotes the answer: a side read keeps the record it has today."""
    response = requests.Response()
    response.status_code = 400
    response._content = _REQUIRED.encode()
    exc = _from(
        SideLoadError("read failed", role="destination", adapter="peeringmanager"),
        requests.HTTPError("400", response=response),
    )

    recorded = failure_record("plan", exc, destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS)

    assert recorded.get("destination_response") is None


def test_the_worker_logs_the_body_of_a_refused_write(
    failure_evidence: Callable[..., dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    exc = _refused_write(json.dumps({"detail": f"bad token {_PM_TOKEN}", "slug": ["required"]}).encode())

    with caplog.at_level(logging.WARNING):
        evidence = failure_evidence(
            "apply", exc, outcome="failed", record=None, secrets=(_PM_TOKEN,), destination_adapter="peeringmanager"
        )

    assert evidence["destination_response"] is not None
    assert '"slug": ["required"]' in caplog.text
    assert "peeringmanager" in caplog.text
    assert _PM_TOKEN not in caplog.text
    assert "pm.invalid" not in caplog.text


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_token_or_permission_records_no_body(status: int) -> None:
    """Only a status that decides a failed-write type quotes the answer: a 401 body may repeat the token."""
    exc = _refused_write(json.dumps({"detail": f"Invalid token {_PM_TOKEN}"}).encode(), status=status)

    recorded = failure_record("apply", exc, destination_adapter="peeringmanager", declarations=PACKAGED_DECLARATIONS)

    assert recorded["failure_type"] in {"token_rejected", "permission_missing"}
    assert recorded.get("destination_response") is None


@pytest.mark.parametrize(
    ("status", "failure_type"),
    [(404, "destination_peer_missing"), (409, "destination_rejected_write"), (503, "destination_unavailable")],
)
def test_each_failed_write_type_decided_by_a_status_records_the_body(status: int, failure_type: str) -> None:
    recorded = failure_record(
        "apply",
        _refused_write(_REQUIRED.encode(), status=status),
        destination_adapter="peeringmanager",
        declarations=PACKAGED_DECLARATIONS,
    )

    assert recorded["failure_type"] == failure_type
    assert recorded["destination_response"] == _REQUIRED


def test_the_refused_operations_of_a_failure_record_are_redacted_and_capped() -> None:
    """Spec 039 T023: whatever the destination stored, the record holds no secret and no long text."""
    secret = "a-run-secret-value-0123456789"  # noqa: S105  # a test value
    record = ApplyRecord(
        failed_operations=(
            FailedOperation(
                operation_id="op-1",
                wrote=None,
                message=f"Refused {secret} " + "y" * 5000,
                action="create",
                kind="DcimDevice",
                identity={"name": "z" * 500},
            ),
        )
    )

    (failed,) = failed_operations_evidence(record, [secret])

    assert secret not in failed["message"]
    assert failed["message"].startswith("Refused ***")
    assert len(failed["message"]) <= MAX_REJECTED_WRITE_MESSAGE
    assert len(failed["identity"]["name"]) <= 128
    assert (failed["operation_id"], failed["action"], failed["kind"], failed["wrote"], failed["sent"]) == (
        "op-1",
        "create",
        "DcimDevice",
        None,
        True,
    )
