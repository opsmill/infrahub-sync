"""One exception per failure type of a failed run (spec 007 User Story 3, T046 and T047).

Not a test module: it holds the exceptions that the failure record tests share. No assertion
lives here.

Each case builds the exception a stage raises today, with `text` placed in the error's own text:
its message, a request address, a request header, a GraphQL query and its variables, the extra
data of a GraphQL error, or an inner error in the cause chain. T046 passes neutral text and
checks the fields of the failure record. T047 passes text that holds two credentials and checks
that neither value reaches any output.

Infrahub's own `errors[].message` and the permission text of a 403 never hold `text`: FR-019
allows the failure record to quote them.

The destination peer errors are raised by the real `PeerResolver` of an apply, against the
recording client of `tests/adapters/test_infrahub_planned_write.py`.
"""

from __future__ import annotations

import json
import ssl
import traceback
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

import httpx
import requests
from infrahub_sdk.exceptions import AuthenticationError, GraphQLError, ServerNotReachableError, ServerNotResponsiveError

from infrahub_sync import RecordLoadError, TransformError
from infrahub_sync.adapters.infrahub import PeerResolver
from infrahub_sync.configuration.credentials import CredentialConfigurationError
from infrahub_sync.infrahub_relationship_input import RelationshipInputUnreadableError
from infrahub_sync.plan.errors import (
    LeftOutConfirmationRequiredError,
    NamedLineageNodeNotFoundError,
    OperationApplyFailedError,
    PlanVerificationError,
)
from infrahub_sync.plan.identity import operation_id
from infrahub_sync.plan.models import ApplyRecord, PlannedOperation
from infrahub_sync.potenda import EXTERNAL_DESTINATION_HTTP_FAILURES, OPERATIONAL_APPLY_FAILURES, SideLoadError
from infrahub_sync.runtime_schema.errors import DestinationSchemaUnavailableError
from infrahub_sync.service.apply_guard import ApplyGuardContentionError
from tests.adapters.test_infrahub_planned_write import SITE_KIND, RecordingClient, make_adapter, server_operation
from tests.helpers.external_destination import HTTPClient, PeeringmanagerAdapter, PeeringmanagerWriteError

if TYPE_CHECKING:
    from collections.abc import Callable

Stage = Literal["plan", "verify", "apply", "sync"]
# What the run records answer for the candidate of a contended write guard (spec 028, SC-003):
# a run of the same configuration whose write ended before the wait began ("confirmed") or is still open
# ("confirmed-writing"), no such run ("rejected"), or a lookup that raised.
HolderLookup = Literal["confirmed", "confirmed-writing", "rejected", "lookup-raised"]

# A referenced credential of five characters, below the masking pass's minimum length of six
# (`MIN_SECRET_LENGTH`), so masking cannot hide it.
SHORT_CREDENTIAL = "k3yQz"
# A referenced credential that holds the characters JSON escapes (`"` and `\`) and a comma. It
# starts with a run of characters that no form escapes, so a leak in any escaped form (JSON,
# Python's `repr`, a double escape) still shows that run.
SPECIAL_CREDENTIAL = 'Wq7Zm"ss\\wo,rd'
SPECIAL_CREDENTIAL_RUN = "Wq7Zm"
CREDENTIALS = (SHORT_CREDENTIAL, SPECIAL_CREDENTIAL)

# An address with a user name and password, and a request header.
ADDRESS = f"https://admin:{SHORT_CREDENTIAL}@netbox.example.test:8443/api/dcim/devices/?token={SPECIAL_CREDENTIAL}"
HEADER = f"Authorization: Token {SPECIAL_CREDENTIAL}"

# The destination and the operation of every apply case.
DESTINATION = {"role": "destination", "adapter": "infrahub"}
SOURCE = {"role": "source", "adapter": "netbox"}
APPLIED_OPERATION = "op_0a1b2c3d4e5f6a7b"
FAILED_OPERATION = "op_518aada155d790ad"

# Infrahub's own messages: the failure record may quote them, so they never hold credentials.
INFRAHUB_MESSAGE = "planned is not a valid value for status"

# The run a contended write guard's holder candidate names when the run records confirm it.
HOLDER_RUN_ID = "run-failure-holder"
PERMISSION = "object:*:DcimDevice:create:allow_all"


def _connect() -> None:
    msg = f"connect {ADDRESS} with {HEADER}"
    raise RuntimeError(msg)


def _traceback_text() -> str:
    try:
        _connect()
    except RuntimeError:
        return traceback.format_exc()
    return ""


# Error text that holds both credentials: an address, a request header and a traceback.
ERROR_TEXT = f"request to {ADDRESS} failed; {HEADER}; {_traceback_text()}"
# Neutral error text, for the tests that check the fields of the record.
NEUTRAL_TEXT = "the request failed"

# Parts of `ERROR_TEXT` that must not appear in any output, besides the credential values.
ERROR_TEXT_PARTS = (
    "netbox.example.test",
    "Authorization: Token",
    "Traceback (most recent call last)",
    "request to https",
    "connect https",
)


def forbidden_values() -> list[str]:
    """Each credential raw and as JSON writes it inside a string, then the parts of the error text."""
    values: list[str] = []
    for value in CREDENTIALS:
        values.extend((value, json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]))
    values.append(SPECIAL_CREDENTIAL_RUN)
    values.extend(ERROR_TEXT_PARTS)
    return list(dict.fromkeys(values))


@dataclass(frozen=True)
class FailureCase:
    """One failure: the stage it fails, the error it raises and what its record holds.

    `fields` are the record's spec 007 fields that this failure sets (data-model.md "Stage
    failure record additions"); `record` is compared key by key, so an added `identity` does
    not fail it.
    """

    case_id: str
    stage: Stage
    build: Callable[[str], Exception]
    failure_type: str
    fields: dict[str, Any] = field(default_factory=dict)
    # For a contended write guard only: what the run records say about the holder candidate the
    # error carries. A test that records the failure against a product store arranges it.
    holder: HolderLookup | None = None


def _side(role: Literal["source", "destination"], adapter: str, inner: BaseException, text: str) -> SideLoadError:
    """The plan's wrapper of one side's read failure, raised `from` `inner`."""
    error = SideLoadError(f"An error occurred while loading {adapter}: {text}", role=role, adapter=adapter)
    error.__cause__ = inner
    return error


def _chained(outer: Exception, inner: BaseException) -> Exception:
    outer.__cause__ = inner
    return outer


def _apply_failed(inner: Exception, text: str) -> OperationApplyFailedError:
    """The engine's wrapper of a failed operation, as `Potenda.apply_plan` raises it."""
    record = ApplyRecord(
        applied_operations=(APPLIED_OPERATION,),
        failed_operation=FAILED_OPERATION,
        failed_operation_wrote=getattr(inner, "wrote", None),
    )
    msg = f"Applying operation {FAILED_OPERATION!r} to the destination failed with {text}."
    return _chained(OperationApplyFailedError(msg, apply_record=record), inner)  # ty: ignore[invalid-return-type]


def _rejected_write(text: str, *, with_code: bool) -> Exception:
    error: dict[str, Any] = {"message": INFRAHUB_MESSAGE, "path": ["DcimDeviceUpsert"]}
    if with_code:
        error["extensions"] = {
            "code": "ATTRIBUTE_CONSTRAINT_VIOLATION",
            "data": {"node_kind": "DcimDevice", "field_name": "status", "detail": text},
        }
    query = f"mutation {{ DcimDeviceUpsert(data: {{token: {json.dumps(text)}}}) {{ ok }} }}"
    rejected = GraphQLError(errors=[error], query=query, variables={"token": SHORT_CREDENTIAL, "text": text})
    return _apply_failed(rejected, text)


def _requests_status(status: int, text: str) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    response.url = ADDRESS
    response.reason = text
    response._content = json.dumps({"detail": text}).encode()
    response.request = requests.Request(
        "GET", ADDRESS, headers={"Authorization": f"Token {SPECIAL_CREDENTIAL}"}
    ).prepare()
    return requests.HTTPError(text, response=response)


def _request_error_type(module: str) -> type[Exception]:
    """A stand-in for the `RequestError` of the vendor client `module`: the same name, module and `req` attribute.

    `pynetbox` and `pynautobot` left the Sync environment with their adapters (spec 031, T063 and
    T064). The failure cause recognizes the class by its name and by the prefix (`pynetbox.`,
    `pynautobot.`) that the declaration of the adapter states, and reads the refused response from
    `req`, as for the class of the vendor client.
    """

    class RequestError(Exception):
        def __init__(self, req: requests.Response) -> None:
            self.req = req
            super().__init__(f"The request failed with code {req.status_code} {req.reason}: {req.text}")

    RequestError.__qualname__ = "RequestError"
    RequestError.__module__ = module
    return RequestError


_PynetboxRequestError = _request_error_type("pynetbox.core.query")
_PynautobotRequestError = _request_error_type("pynautobot.core.query")


def _netbox_status(status: int, text: str) -> Exception:
    """The `RequestError` that pynetbox raises for a refused request."""
    response = _requests_status(status, text).response
    assert response is not None
    return _PynetboxRequestError(response)


def _nautobot_status(status: int, text: str) -> Exception:
    """The `RequestError` that pynautobot raises for a refused request."""
    response = _requests_status(status, text).response
    assert response is not None
    return _PynautobotRequestError(response)


def _infrahub_status(status: int, text: str) -> AuthenticationError:
    """The SDK's `AuthenticationError`, raised `from` the HTTP error of a refused request."""
    request = httpx.Request(
        "POST", ADDRESS, headers={"Authorization": f"Token {SPECIAL_CREDENTIAL}"}, content=text.encode()
    )
    body = {"errors": [{"message": f"You do not have the following permission: {PERMISSION}"}]} if status == 403 else {}
    response = httpx.Response(status, request=request, json=body)
    return _chained(  # ty: ignore[invalid-return-type]
        AuthenticationError(text), httpx.HTTPStatusError(text, request=request, response=response)
    )


def _httpx_write_status(status: int, text: str) -> httpx.HTTPStatusError:
    """The `httpx` error of a write answered with `status`, with `text` in the request, the body and the message."""
    request = httpx.Request(
        "POST", ADDRESS, headers={"Authorization": f"Token {SPECIAL_CREDENTIAL}"}, content=text.encode()
    )
    response = httpx.Response(status, request=request, json={"detail": text})
    return httpx.HTTPStatusError(text, request=request, response=response)


# The operation of every failed HTTP write that `failed_http_write` builds.
HTTP_WRITE_OPERATION = PlannedOperation(
    operation_id=operation_id("create", "InfraBGPCommunity", {"name": "blackhole"}),
    action="create",
    kind="InfraBGPCommunity",
    identity={"name": "blackhole"},
    tier=0,
    payload={"name": "blackhole", "value": "65535:666"},
)


def failed_http_write(status: int, *, client: HTTPClient = "requests", wrapped: bool = False) -> Exception:
    """The engine's wrapper of the error that the test destination `peeringmanager` raises for a write.

    The destination answers the write with `status`, through the error of `client`, wrapped in
    the adapter's own exception when `wrapped` is true (`tests/helpers/external_destination.py`).
    """
    destination = PeeringmanagerAdapter()
    destination.fail_writes_with(status, client=client, wrapped=wrapped)
    operation = HTTP_WRITE_OPERATION
    try:
        destination.apply_planned_operation(operation=operation, peers=destination.new_peer_resolver())
    # The errors that the apply records as a failed operation for a destination other than Infrahub.
    except (*OPERATIONAL_APPLY_FAILURES, *EXTERNAL_DESTINATION_HTTP_FAILURES) as raised:
        record = ApplyRecord(
            applied_operations=(APPLIED_OPERATION,),
            failed_operation=operation.operation_id,
            failed_operation_detail={
                "action": operation.action,
                "kind": operation.kind,
                "identity": operation.identity,
            },
        )
        msg = f"Applying operation {operation.operation_id!r} to the destination failed."
        return _chained(OperationApplyFailedError(msg, apply_record=record), raised)
    msg = "The test destination did not fail the write."
    raise AssertionError(msg)


def _tls_refused(text: str) -> Exception:
    return _chained(requests.exceptions.SSLError(text), ssl.SSLCertVerificationError(text))


def _peer_refusal(text: str, *, matches: int) -> Exception:
    """The refusal the apply's peer resolver raises for the site a server create refers to."""
    client = RecordingClient()
    client.filter_results = [[object() for _ in range(matches)]]  # ty: ignore[invalid-assignment]
    adapter = make_adapter(client)
    try:
        adapter.apply_planned_operation(operation=server_operation("server-a"), peers=PeerResolver(adapter))
    except Exception as refusal:  # noqa: BLE001 - the case keeps whichever refusal the resolver raised.
        refusal.args = (f"{refusal} {text}",)
        return _apply_failed(refusal, text)
    msg = "The peer resolver did not refuse the operation."
    raise AssertionError(msg)


def _contended(text: str, holder_run_id: str | None = None) -> Exception:
    """The guard's contention error, with the holder candidate read from the holding session's label."""
    error = ApplyGuardContentionError("another writer holds this configuration's write guard")
    error.holder_run_id = holder_run_id
    return _chained(error, RuntimeError(text))


def _transform_failed(text: str) -> Exception:
    error = TransformError(f"Failed to transform 'name' with '{{{{ {text} }}}}'", field="name", position=0)
    return _side("source", "netbox", _chained(error, RuntimeError(text)), text)


# Every failure type of T046, with the fields its record holds.
CASES: tuple[FailureCase, ...] = (
    FailureCase(
        "rejected-write-with-code",
        "apply",
        lambda text: _rejected_write(text, with_code=True),
        "destination_rejected_write",
        {
            "system": DESTINATION,
            "error_code": "ATTRIBUTE_CONSTRAINT_VIOLATION",
            "node_kind": "DcimDevice",
            "attribute": "status",
            "infrahub_message": INFRAHUB_MESSAGE,
        },
    ),
    FailureCase(
        "rejected-write-without-code",
        "apply",
        lambda text: _rejected_write(text, with_code=False),
        "destination_rejected_write",
        {"system": DESTINATION, "error_code": None, "infrahub_message": INFRAHUB_MESSAGE},
    ),
    # A write that a destination outside Sync answered with an HTTP status (spec 036, FR-019).
    # `tests/service/test_failure_cause.py` checks every status from 400 to 599.
    FailureCase(
        "http-write-rejected",
        "apply",
        lambda text: _apply_failed(_requests_status(422, text), text),
        "destination_rejected_write",
        {"system": DESTINATION, "error_code": None, "infrahub_message": None},
    ),
    FailureCase(
        "http-write-peer-missing",
        "apply",
        lambda text: _apply_failed(_httpx_write_status(404, text), text),
        "destination_peer_missing",
        {"system": DESTINATION},
    ),
    FailureCase(
        "http-write-unavailable",
        "apply",
        lambda text: _apply_failed(_requests_status(503, text), text),
        "destination_unavailable",
        {"system": DESTINATION},
    ),
    FailureCase(
        "http-write-wrapped-by-the-adapter",
        "apply",
        lambda text: _apply_failed(_chained(PeeringmanagerWriteError(text), _requests_status(429, text)), text),
        "destination_unavailable",
        {"system": DESTINATION},
    ),
    FailureCase(
        "source-unreachable",
        "plan",
        lambda text: _side("source", "netbox", requests.ConnectionError(text), text),
        "system_unreachable",
        {"system": SOURCE},
    ),
    FailureCase(
        "destination-unreachable",
        "plan",
        lambda text: _side("destination", "infrahub", ServerNotReachableError(address=ADDRESS, message=text), text),
        "system_unreachable",
        {"system": DESTINATION},
    ),
    FailureCase(
        "source-timeout",
        "plan",
        lambda text: _side("source", "netbox", requests.ReadTimeout(text), text),
        "system_timeout",
        {"system": SOURCE},
    ),
    FailureCase(
        "destination-timeout",
        "plan",
        lambda text: _side(
            "destination", "infrahub", ServerNotResponsiveError(url=ADDRESS, timeout=5, message=text), text
        ),
        "system_timeout",
        {"system": DESTINATION},
    ),
    FailureCase(
        "source-token-refused",
        "plan",
        lambda text: _side("source", "netbox", _requests_status(401, text), text),
        "token_rejected",
        {"system": SOURCE},
    ),
    FailureCase(
        "source-token-refused-by-netbox",
        "plan",
        lambda text: _side("source", "netbox", _netbox_status(401, text), text),
        "token_rejected",
        {"system": SOURCE},
    ),
    FailureCase(
        "source-permission-missing-in-netbox",
        "plan",
        lambda text: _side("source", "netbox", _netbox_status(403, text), text),
        "permission_missing",
        {"system": SOURCE},
    ),
    FailureCase(
        "destination-token-refused",
        "plan",
        lambda text: _side("destination", "infrahub", _infrahub_status(401, text), text),
        "token_rejected",
        {"system": DESTINATION},
    ),
    FailureCase(
        "permission-missing",
        "plan",
        lambda text: _side("destination", "infrahub", _infrahub_status(403, text), text),
        "permission_missing",
        {"system": DESTINATION},
    ),
    FailureCase(
        "tls-certificate-refused",
        "plan",
        lambda text: _side("source", "netbox", _tls_refused(text), text),
        "tls_certificate_rejected",
        {"system": SOURCE},
    ),
    FailureCase(
        "lineage-refused",
        "plan",
        lambda text: _chained(
            NamedLineageNodeNotFoundError(setting="source", kind="CoreAccount", name="netbox"), RuntimeError(text)
        ),
        "lineage_refused",
    ),
    FailureCase(
        "destination-schema-unavailable",
        "plan",
        lambda text: _chained(
            DestinationSchemaUnavailableError(reason="timeout", branch="main"),
            ServerNotResponsiveError(url=ADDRESS, message=text),
        ),
        "destination_schema_unavailable",
    ),
    FailureCase(
        "relationship-form-unreadable",
        "apply",
        lambda text: _chained(RelationshipInputUnreadableError(), RuntimeError(text)),
        "destination_schema_unavailable",
        {"system": DESTINATION},
    ),
    FailureCase(
        "destination-peer-missing",
        "apply",
        lambda text: _peer_refusal(text, matches=0),
        "destination_peer_missing",
        {"system": DESTINATION, "node_kind": SITE_KIND},
    ),
    FailureCase(
        "destination-peer-ambiguous",
        "apply",
        lambda text: _peer_refusal(text, matches=2),
        "destination_peer_ambiguous",
        {"system": DESTINATION, "node_kind": SITE_KIND},
    ),
    FailureCase(
        "record-load-failed",
        "plan",
        lambda text: _side(
            "source",
            "netbox",
            _chained(RecordLoadError(kind="DcimDevice", source_id="42", field="name"), RuntimeError(text)),
            text,
        ),
        "record_load_failed",
        {"system": SOURCE, "record": {"kind": "DcimDevice", "source_id": "42"}, "field": "name"},
    ),
    FailureCase("transform-failed", "plan", _transform_failed, "transform_failed", {"system": SOURCE, "field": "name"}),
    FailureCase(
        "credential-missing",
        "plan",
        lambda text: CredentialConfigurationError(f"environment credential '{text}' is missing or empty"),
        "credential_missing",
    ),
    FailureCase("verification-failed", "apply", PlanVerificationError, "verification_failed"),
    FailureCase(
        "apply-refused",
        "apply",
        lambda text: _chained(LeftOutConfirmationRequiredError(2, run_id="run-failure-case"), RuntimeError(text)),
        "apply_refused",
    ),
    FailureCase(
        "write-guard-contended", "apply", _contended, "write_guard_contended", {"system": None, "active_run_id": None}
    ),
    # The candidate names a run of the same configuration, so the record names it. `active_run_id`
    # stays `None` in `fields`: a record built without the run records names no run. That run's
    # write ended before the wait began, so the record carries the "write had ended" cause and
    # next action.
    FailureCase(
        "write-guard-contended-holder-confirmed",
        "apply",
        lambda text: _contended(text, HOLDER_RUN_ID),
        "write_guard_contended",
        {"system": None, "active_run_id": None},
        holder="confirmed",
    ),
    # The same, with a claimed, open write on the named run: the "still writing" variant.
    FailureCase(
        "write-guard-contended-holder-writing",
        "apply",
        lambda text: _contended(text, HOLDER_RUN_ID),
        "write_guard_contended",
        {"system": None, "active_run_id": None},
        holder="confirmed-writing",
    ),
    # The candidate is a credential that has the shape of a run ID and names no run: the run
    # records reject it, so it must not reach any output.
    FailureCase(
        "write-guard-contended-holder-rejected",
        "apply",
        lambda text: _contended(text, SHORT_CREDENTIAL),
        "write_guard_contended",
        {"system": None, "active_run_id": None},
        holder="rejected",
    ),
    # The run-record lookup raises an error whose text holds both credentials.
    FailureCase(
        "write-guard-contended-holder-lookup-raised",
        "apply",
        lambda text: _contended(text, HOLDER_RUN_ID),
        "write_guard_contended",
        {"system": None, "active_run_id": None},
        holder="lookup-raised",
    ),
    FailureCase("unknown-class", "plan", RuntimeError, "internal_error"),
    FailureCase(
        "unknown-class-in-a-side-read",
        "plan",
        lambda text: _side("source", "netbox", RuntimeError(text), text),
        "internal_error",
        {"system": SOURCE},
    ),
)

__all__ = [
    "ADDRESS",
    "CASES",
    "CREDENTIALS",
    "ERROR_TEXT",
    "FAILED_OPERATION",
    "HOLDER_RUN_ID",
    "HTTP_WRITE_OPERATION",
    "NEUTRAL_TEXT",
    "SHORT_CREDENTIAL",
    "SPECIAL_CREDENTIAL",
    "SPECIAL_CREDENTIAL_RUN",
    "FailureCase",
    "HolderLookup",
    "failed_http_write",
    "forbidden_values",
]
