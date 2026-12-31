# pylint: disable=too-many-lines  # one fixed template for the cause and the next action of every failure type
"""The cause a failed run records for the operator, beside the error's class name.

The service worker records a failure's class name and the class of its immediate cause, and,
since spec 007, a structured cause (ADR 0021): a failure type from a fixed list, the system
involved, Infrahub's error code, node kind, attribute name and message for a rejected write, the
kind, record and field a typed Sync error names, and text from fixed templates filled with
those values. `failure_record` builds those fields; `operator_cause` builds the cause and next
action of spec 012.

Every value comes from a class name, an HTTP status code, a typed attribute this repository
defines, or one of the four values Infrahub returns with a rejected write
(`infrahub_sync.infrahub_errors.rejected_write`). No value is built from the text of an
exception, from an address, a request header or a traceback (spec 007 FR-019, FR-029). Every
value is stripped of control characters and capped, and the cause, the next action and
Infrahub's message are still redacted.

Two texts of another system are quoted, because without them the operator cannot tell what to
correct (spec 036, T031). Both are redacted with the run's secrets, in every form JSON writes
them, stripped of control characters and capped, so their protection depends on that
redaction:

- `destination_response`: the start of the body of the answer of a destination other than
  Infrahub to a failed write, read from the typed response of the HTTP error. Never the address,
  the request or a header.
- the validation message that the cause of a read quotes when a record failed an adapter's
  model (`SideLoadError.invalid_record`): Pydantic's message of the first error, read without
  the input value, and only for a type of `QUOTABLE_VALIDATION_TYPES`, whose messages hold no input
  value (product owner, 2026-12-09). For any other type only the kind, the field and the type are
  kept.
"""

from __future__ import annotations

import ssl
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import httpx
import requests
from infrahub_sdk.exceptions import Error as InfrahubSDKError
from infrahub_sdk.exceptions import GraphQLError, ServerNotReachableError, ServerNotResponsiveError

from infrahub_sync import RecordLoadError, TransformError
from infrahub_sync.adapter_files.loading import AdapterLoadError, AdapterLoadStepError
from infrahub_sync.client.models import MAX_DESTINATION_RESPONSE_TEXT, MAX_FAILURE_CAUSE_TEXT, MAX_FAILURE_NAME_TEXT
from infrahub_sync.configuration.credentials import CredentialConfigurationError
from infrahub_sync.execution import json_string_forms, redact, registered_secret_values
from infrahub_sync.infrahub_errors import (
    MAX_REJECTED_WRITE_MESSAGE,
    MISSING_PERMISSION_STATUS,
    REFUSED_TOKEN_STATUS,
    cause_chain,
    classify_infrahub_error_chain,
    quotable_text,
    rejected_write,
)
from infrahub_sync.infrahub_relationship_input import RelationshipInputUnreadableError
from infrahub_sync.plan.errors import (
    LINEAGE_REFUSALS,
    LeftOutConfirmationRequiredError,
    OperationApplyFailedError,
    PeerAmbiguousError,
    PeerNotFoundError,
    PlanArtifactError,
    PlanFormatApplyUnsupportedError,
    PlanSchemaChangedError,
    PlanVerificationError,
)
from infrahub_sync.potenda import (
    GROUPED_UNCERTAIN_NEXT_ACTION,
    QUOTABLE_VALIDATION_TYPES,
    InvalidRecord,
    SideLoadError,
)
from infrahub_sync.runtime_schema.errors import DestinationSchemaUnavailableError
from infrahub_sync.service.branch_review import (
    BranchCreateFailedError,
    BranchDeleteFailedError,
    BranchListFailedError,
    DestinationDefaultBranchNotMainError,
    ProposedChangeCloseFailedError,
    ProposedChangeOpenFailedError,
    ProposedChangeReadFailedError,
)
from infrahub_sync.service.credential_client import CredentialUnavailableError
from infrahub_sync.service.settings import (
    ADAPTER_UNPACK_DIR_ENV,
    WORKER_API_URL_ENV,
    WORKER_TOKEN_ENV,
    CredentialSettingsError,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from infrahub_sync.client.models import FailureType
    from infrahub_sync.configuration.capabilities import ListedDeclarationSource
    from infrahub_sync.plan.models import ApplyRecord

# The destination adapter a failure record names when its caller has no configuration. The
# service flow passes the destination adapter of the run's configuration (spec 036, FR-020).
APPLY_DESTINATION_ADAPTER = "infrahub"

# The keys `failure_record` adds to `<stage>_failure` (spec 007 data-model.md). Each one is set
# on every record the worker writes, `None` when the failure does not name it.
FAILURE_RECORD_KEYS = (
    "failure_type",
    "system",
    "error_code",
    "node_kind",
    "attribute",
    "infrahub_message",
    "record",
    "field",
    "active_run_id",
)


_NO_NODE_WRITTEN = "This stage stopped before it wrote any node to the destination."


def _recordable(text: str, secrets: Sequence[str]) -> str:
    """Return text fit to record and print: redacted, without control characters, capped."""
    return quotable_text(redact(text, secrets), limit=MAX_FAILURE_CAUSE_TEXT)


def _name(value: object) -> str | None:
    """A typed name (a kind, a field, an ID, an adapter) fit to record, else `None`."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return None
    return quotable_text(value, limit=MAX_FAILURE_NAME_TEXT) or None


def operator_cause(
    exc: BaseException, secrets: Sequence[str], *, destination_adapter: str = APPLY_DESTINATION_ADAPTER
) -> dict[str, Any]:
    """The cause and next action an operator acts on, from the cause chain.

    A plan wraps each side's load failure in a `SideLoadError` raised `from` the original, and
    the lineage resolution that starts a plan, and an apply, raise the original, so the walk
    covers both stages.

    - A lineage refusal (`LINEAGE_REFUSALS`) records its `message` as `cause` and its
      `next_action`. This repository writes those messages, and they
      name settings, kinds, node names, account names and ids only.
    - A destination schema read failure (`DestinationSchemaUnavailableError`, and its subclasses
      `DestinationBranchNotFoundError` for a missing branch and
      `ExternalDestinationSchemaUnavailableError` for a destination adapter outside Sync) records
      its `message` as `cause` and its `next_action` the same way. Both come from one fixed
      template per reason, filled with the branch or the destination adapter name and, for a
      refused token or a missing permission, the cause the accessor states.
    - An unreadable answer about the form of a relationship (`RelationshipInputUnreadableError`)
      records its `message` and `next_action` the same way. A stage asks before it writes a
      node, so the cause also says that it wrote none. A scheduled run with branch review has created
      its branch by then.
    - Otherwise, the first link that carries a non-empty `next_action` this repository writes
      (a `PlanArtifactError`) records that
      `next_action`, and never its message.

    The search for a next action follows only the explicit `raise ... from` links, never an
    error that was being handled when another was raised. The Infrahub classification below
    walks the whole chain.
    - A refused token or a missing permission records `infrahub_error` and its description as
      `cause`. The description quotes only the permission Infrahub names, or a
      capped server message, never the request or the token.

    Every text is redacted, stripped of control characters and capped, like every value a
    run records. Any other message records nothing here: its text can be a destination's
    response.

    A failed write to a destination other than Infrahub (`destination_adapter`) records no
    Infrahub classification: an `httpx` 401 or 403 of that destination is not Infrahub's, and
    the template of `failure_record` names the destination instead (spec 036, FR-020).
    """
    # The explicit `raise ... from` links only: an unrelated error that was being handled when
    # `exc` was raised (its `__context__`) must not lend `exc` its next action.
    links = tuple(cause_chain(exc, follow_context=False))
    for link in links:
        if isinstance(link, (*LINEAGE_REFUSALS, DestinationSchemaUnavailableError)):
            return {
                "cause": _recordable(link.message, secrets),
                "next_action": _recordable(link.next_action, secrets),
            }
        if isinstance(link, RelationshipInputUnreadableError):
            return {
                "cause": _recordable(f"{link.message} {_NO_NODE_WRITTEN}", secrets),
                "next_action": _recordable(link.next_action, secrets),
            }
    recorded: dict[str, Any] = {}
    next_action = next(
        (link.next_action for link in links if isinstance(link, PlanArtifactError) and link.next_action), ""
    )
    if next_action:
        recorded["next_action"] = _recordable(next_action, secrets)
    written_elsewhere = destination_adapter != APPLY_DESTINATION_ADAPTER and any(
        isinstance(link, OperationApplyFailedError) for link in links
    )
    classification = None if written_elsewhere else classify_infrahub_error_chain(exc)
    if classification is not None:
        recorded["infrahub_error"] = {
            "problem": classification.problem,
            "http_status": classification.http_status,
            "permissions": list(classification.permissions),
        }
        recorded["cause"] = _recordable(classification.describe(), secrets)
    return recorded


def resumable_next_action(
    exc: BaseException, secrets: Sequence[str], *, declarations: ListedDeclarationSource
) -> dict[str, Any]:
    """The next action of a stopped write on a run that keeps its saved plan, or nothing.

    Only the default next action of `OperationApplyFailedError`, the one for an operation whose
    reach is unknown, and `GROUPED_UNCERTAIN_NEXT_ACTION`, the one for a grouped apply that holds
    an operation that may have written, name a new plan where a resume applies: the resume checks
    each create against the destination before it sends it (spec 039, FR-015). The uniqueness
    refusal and the operation that wrote nothing keep their own advice. The link is the one `operator_cause`
    takes its next action from. A failure whose fix is in the source data or the configuration
    (`_SOURCE_FIX_TYPES`) keeps the new-plan advice of its template, as `_templates` does: a
    resume would apply the same saved plan again. A failed write that the destination answered
    with an HTTP status keeps the new-plan advice too, unless its failure type is resumable
    (`destination_unavailable`): a rejected payload or a missing node is refused again by a resume
    (spec 036, FR-019). `declarations` is what `failure_class` takes.
    """
    classified = _classify(exc, declarations)
    if classified.failure_type in _SOURCE_FIX_TYPES:
        return {}
    if classified.http_status is not None and classified.failure_type not in _RESUMABLE_TYPES:
        return {}
    links = cause_chain(exc, follow_context=False)
    link = next((link for link in links if isinstance(link, PlanArtifactError) and link.next_action), None)
    if isinstance(link, OperationApplyFailedError) and link.next_action in _RESUME_REPLACES_NEXT_ACTIONS:
        return {"next_action": _recordable(RESUMABLE_WRITE_NEXT_ACTION, secrets)}
    return {}


# The classification table for connection, timeout and token failures (spec 007 plan.md, open
# risk R12). It reads the exception type and the HTTP status code attribute only, never text.
#
# | Library and adapters | Exception type | Failure type |
# | --- | --- | --- |
# | Python `ssl` (any adapter) | `ssl.SSLCertVerificationError` | `tls_certificate_rejected` |
# | `requests` (netbox, nautobot, aci, prometheus, peeringmanager, genericrestapi) | `requests.exceptions.SSLError` | `tls_certificate_rejected` |
# | `requests` | `requests.Timeout` (`ReadTimeout`, `ConnectTimeout`) | `system_timeout` |
# | `requests` | `requests.ConnectionError` | `system_unreachable` |
# | `requests` | `requests.HTTPError` with `response.status_code` 401 or 403 | `token_rejected`, `permission_missing` |
# | pynetbox and pynautobot (netbox, nautobot) | `RequestError` with `req.status_code` 401 or 403 | `token_rejected`, `permission_missing` |
# | `httpx` (infrahub, ipfabricsync, slurpitsync) | `httpx.TimeoutException` | `system_timeout` |
# | `httpx` | `httpx.TransportError` | `system_unreachable` |
# | `httpx` | `httpx.HTTPStatusError` with `response.status_code` 401 or 403 | `token_rejected`, `permission_missing` |
# | `requests`, `httpx` (a failed write only) | any other status from 400 to 599 | see `_http_write_failure_type` |
# | infrahub-sdk (infrahub) | `ServerNotResponsiveError` | `system_timeout` |
# | infrahub-sdk (infrahub) | `ServerNotReachableError` | `system_unreachable` |
# | infrahub-sdk (infrahub) | `AuthenticationError`, a GraphQL permission denial | `token_rejected`, `permission_missing` |
# | Python (any adapter) | `TimeoutError` | `system_timeout` |
# | Python (any adapter) | `ConnectionError` | `system_unreachable` |
#
# The certificate checks come first: `requests.exceptions.SSLError` is a `ConnectionError`. The
# timeout checks come before the connection checks: `requests.ConnectTimeout` is both.
_TLS_ERRORS: tuple[type[BaseException], ...] = (ssl.SSLCertVerificationError, requests.exceptions.SSLError)
_TIMEOUT_ERRORS: tuple[type[BaseException], ...] = (
    requests.Timeout,
    httpx.TimeoutException,
    ServerNotResponsiveError,
    TimeoutError,
)
_UNREACHABLE_ERRORS: tuple[type[BaseException], ...] = (
    requests.ConnectionError,
    httpx.TransportError,
    ServerNotReachableError,
    ConnectionError,
)


def _request_error_modules(declarations: ListedDeclarationSource) -> tuple[str, ...]:
    """The module prefixes whose `RequestError` carries the refused response as `req`.

    Each declaration states the prefixes of its adapter (`pynetbox.` for NetBox, `pynautobot.`
    for Nautobot). The answer holds the prefixes of every declaration of the source.
    """
    prefixes: list[str] = []
    for name in declarations.names():
        declaration = declarations.get(name)
        if declaration is not None:
            prefixes.extend(prefix for prefix in declaration.request_error_modules if prefix not in prefixes)
    return tuple(prefixes)


def _http_response(link: BaseException, request_error_modules: tuple[str, ...]) -> object:
    """The response of a refused request, from the exception's typed response attribute, else `None`."""
    if isinstance(link, (requests.HTTPError, httpx.HTTPStatusError)):
        return link.response
    if type(link).__name__ == "RequestError" and type(link).__module__.startswith(request_error_modules):
        return getattr(link, "req", None)
    return None


def _http_status(link: BaseException, request_error_modules: tuple[str, ...]) -> int | None:
    """The HTTP status code of a refused request, from the exception's typed response attribute."""
    status = getattr(_http_response(link, request_error_modules), "status_code", None)
    return status if isinstance(status, int) and not isinstance(status, bool) else None


# The most bytes of a refused write's answer that are decoded and redacted for `destination_response`.
# A destination can answer with a body of any size; the excerpt keeps 1,000 characters.
MAX_DESTINATION_RESPONSE_READ_BYTES = 1024 * 1024


def _response_body(response: object) -> tuple[str, bool] | None:
    """The body of `response`, decoded, and whether it was cut, else `None` when it has none or cannot be read.

    At most `MAX_DESTINATION_RESPONSE_READ_BYTES` are decoded. A body cut there can end with the start of a
    secret, which redaction would not match: `destination_response` drops that end. Reads
    `content` only: never the request, its address or a header. A streamed `httpx` answer that was
    never read raises here, and gives `None`.
    """
    try:
        content = getattr(response, "content", None)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # The record must not fail.
        return None
    if not isinstance(content, (bytes, bytearray)) or not content:
        return None
    cut = len(content) > MAX_DESTINATION_RESPONSE_READ_BYTES
    return bytes(content[:MAX_DESTINATION_RESPONSE_READ_BYTES]).decode("utf-8", errors="replace"), cut


def destination_response(
    exc: BaseException,
    secrets: Sequence[str],
    *,
    destination_adapter: str,
    declarations: ListedDeclarationSource,
) -> str | None:
    """The excerpt of the body of a destination's answer to a refused write, else `None` (spec 036, T031).

    Only for a failed write to a destination other than Infrahub whose HTTP status decided the
    failure type (`_classify_failed_write`): `destination_rejected_write`,
    `destination_peer_missing` or `destination_unavailable`. A refused token or a missing
    permission (401, 403), a read failure and every Infrahub record keep the values they had.
    The body is the one of the first HTTP response in the whole cause chain, the one whose status
    decided the failure type. It is redacted with `secrets` and the registered secret values, in
    every form JSON writes them, then stripped of control characters and capped at
    `MAX_DESTINATION_RESPONSE_TEXT`.
    """
    if destination_adapter == APPLY_DESTINATION_ADAPTER:
        return None
    if _classify(exc, declarations).http_status is None:
        return None
    request_error_modules = _request_error_modules(declarations)
    response = next(
        (
            found
            for found in (_http_response(link, request_error_modules) for link in cause_chain(exc))
            if found is not None
        ),
        None,
    )
    read = None if response is None else _response_body(response)
    if read is None:
        return None
    body, cut = read
    forms = json_string_forms((*secrets, *registered_secret_values()))
    redacted = redact(body, forms)
    if cut and forms:
        # A secret that the cut split is not matched, and its start is within the last characters
        # of the body, which no replacement follows: drop as many as the longest form, less one.
        redacted = redacted[: max(len(redacted) - (max(len(form) for form in forms) - 1), 0)]
    return quotable_text(redacted, limit=MAX_DESTINATION_RESPONSE_TEXT) or None


def _transport_failure_type(
    links: Sequence[BaseException], declarations: ListedDeclarationSource
) -> FailureType | None:
    """The failure type of a refused token or permission, a certificate, a timeout or a connection."""
    classification = classify_infrahub_error_chain(links[0])
    if classification is not None:
        return "token_rejected" if classification.problem == "refused_token" else "permission_missing"
    request_error_modules = _request_error_modules(declarations)
    for link in links:
        status = _http_status(link, request_error_modules)
        if status == REFUSED_TOKEN_STATUS:
            return "token_rejected"
        if status == MISSING_PERMISSION_STATUS:
            return "permission_missing"
    for errors, failure_type in (
        (_TLS_ERRORS, "tls_certificate_rejected"),
        (_TIMEOUT_ERRORS, "system_timeout"),
        (_UNREACHABLE_ERRORS, "system_unreachable"),
    ):
        if any(isinstance(link, errors) for link in links):
            return failure_type
    return None


@dataclass(frozen=True, slots=True)
class _Classified:
    """The failure type, the link of the chain that decided it, and the HTTP status of a failed write.

    `http_status` is set only when the status code of a failed write decided the failure type
    (`_http_write_failure_type`).
    """

    failure_type: FailureType
    link: BaseException | None = None
    http_status: int | None = None


# The failure types of a failed write whose cause chain holds an HTTP status code (spec 036,
# FR-019, contracts/failure-types.md). 401 and 403 are decided before, by
# `_transport_failure_type`, as for every other stage.
#
# | Status code | Failure type |
# | --- | --- |
# | 404 | `destination_peer_missing` |
# | 429, 500 to 599 | `destination_unavailable` |
# | every other 4xx | `destination_rejected_write` |
_NOT_FOUND_STATUS = 404
_TOO_MANY_REQUESTS_STATUS = 429
_CLIENT_ERROR_STATUSES = range(400, 500)
_SERVER_ERROR_STATUSES = range(500, 600)


def _http_write_failure_type(status: int) -> FailureType | None:
    """The failure type of a write that the destination answered with `status`, else `None`."""
    if status == _NOT_FOUND_STATUS:
        return "destination_peer_missing"
    if status == _TOO_MANY_REQUESTS_STATUS or status in _SERVER_ERROR_STATUSES:
        return "destination_unavailable"
    if status in _CLIENT_ERROR_STATUSES:
        return "destination_rejected_write"
    return None


def _http_write_status(exc: BaseException, declarations: ListedDeclarationSource) -> int | None:
    """The first HTTP status code of the whole cause chain, at any depth, else `None`.

    An adapter may raise its own exception from the error of its HTTP client, so the status is
    looked for in every link, through `__cause__` and `__context__`.
    """
    request_error_modules = _request_error_modules(declarations)
    for link in cause_chain(exc):
        status = _http_status(link, request_error_modules)
        if status is not None:
            return status
    return None


# The typed Sync errors, in the order they decide a failure type. Each one is found on the
# explicit `raise ... from` links only.
_TYPED_ERRORS: tuple[tuple[tuple[type[BaseException], ...], FailureType], ...] = (
    (LINEAGE_REFUSALS, "lineage_refused"),
    ((DestinationSchemaUnavailableError,), "destination_schema_unavailable"),
    # A run that could not load the registered adapter version of its configuration (spec 031,
    # research R10). It comes before the credential errors: it is raised before any request for
    # a credential.
    ((AdapterLoadError,), "adapter_unavailable"),
    # A stage that could not get the stored credential values of its run (spec 027, FR-019). A
    # worker whose variables for the Sync API are unset or not accepted cannot ask at all.
    ((CredentialUnavailableError, CredentialSettingsError), "credential_unavailable"),
    ((CredentialConfigurationError,), "credential_missing"),
    ((LeftOutConfirmationRequiredError, PlanFormatApplyUnsupportedError), "apply_refused"),
    ((PlanVerificationError, PlanSchemaChangedError), "verification_failed"),
    ((PeerNotFoundError,), "destination_peer_missing"),
    ((PeerAmbiguousError,), "destination_peer_ambiguous"),
    ((RecordLoadError,), "record_load_failed"),
    ((TransformError,), "transform_failed"),
    # The branch review operations of a scheduled run (spec 021, research R15). The close comes
    # before the read, because a close that fails at its read is raised from the read's error.
    ((DestinationDefaultBranchNotMainError,), "destination_default_branch_not_main"),
    ((BranchListFailedError,), "branch_list_failed"),
    ((ProposedChangeCloseFailedError,), "proposed_change_close_failed"),
    ((ProposedChangeOpenFailedError,), "proposed_change_open_failed"),
    ((ProposedChangeReadFailedError,), "proposed_change_read_failed"),
    ((BranchCreateFailedError,), "branch_create_failed"),
    ((BranchDeleteFailedError,), "branch_delete_failed"),
    # After the branch review errors, because a close that cannot read the form is a failed close.
    ((RelationshipInputUnreadableError,), "destination_schema_unavailable"),
)

# The failure types whose typed error wraps any failure of a request: when the cause is a
# transport, token or permission failure, that classification wins, so a destination that cannot
# be reached is recorded as such and not as a failed operation. The record is still named.
_TRANSPORT_FIRST_TYPES: frozenset[str] = frozenset(
    {
        "record_load_failed",
        "proposed_change_close_failed",
        "proposed_change_open_failed",
        "proposed_change_read_failed",
        "branch_create_failed",
        "branch_delete_failed",
    }
)


# The guard's contention error, matched by its module and class name: `apply_guard` imports the
# PostgreSQL driver, which an install without the service runtimes does not have.
_GUARD_CONTENTION = ("infrahub_sync.service.apply_guard", "ApplyGuardContentionError")


def _is_guard_contention(link: BaseException) -> bool:
    """Whether `link` is the write guard's refusal after its wait for another writer's hold ended."""
    return (type(link).__module__, type(link).__name__) == _GUARD_CONTENTION


def failure_class(exc: BaseException, *, declarations: ListedDeclarationSource) -> FailureType:
    """The failure type of an error, from the fixed table, else `internal_error`.

    A scheduled run with branch review records it as `branch_review.failure` and as
    `details.cause` of its events (spec 021 data-model.md): a name from a fixed list, never text.

    `declarations` states, for each adapter, the modules whose `RequestError` carries a refused
    response. The caller gives the declarations of the adapters that the failed work used.
    """
    return _classify(exc, declarations).failure_type


def _classify(exc: BaseException, declarations: ListedDeclarationSource) -> _Classified:
    """Map the cause chain to one failure type through the fixed table, else `internal_error`."""
    explicit = tuple(cause_chain(exc, follow_context=False))
    contended = next((link for link in explicit if _is_guard_contention(link)), None)
    if contended is not None:
        return _Classified("write_guard_contended", contended)
    for errors, failure_type in _TYPED_ERRORS:
        link = next((link for link in explicit if isinstance(link, errors)), None)
        if link is not None:
            if failure_type in _TRANSPORT_FIRST_TYPES:
                # The read loop raises every unrecorded failure of a record as `RecordLoadError`,
                # including a source that stopped answering while the record was converted (a
                # peer kind read, for example). That failure names the system, not the record
                # (FR-017), so the transport classification wins; the record is still named.
                transport = _transport_failure_type(tuple(cause_chain(exc)), declarations)
                if transport is not None:
                    return _Classified(transport, link)
            return _Classified(failure_type, link)
    # A certificate error can be set as the `__context__` of the transport error a library
    # raises, so the transport checks walk the whole chain.
    transport = _transport_failure_type(tuple(cause_chain(exc)), declarations)
    if transport is not None:
        return _Classified(transport)
    if any(isinstance(link, OperationApplyFailedError) for link in explicit):
        written = _classify_failed_write(exc, declarations)
        if written is not None:
            return written
    return _Classified("internal_error")


def _classify_failed_write(exc: BaseException, declarations: ListedDeclarationSource) -> _Classified | None:
    """The failure type of a failed write that the destination answered, else `None`.

    Infrahub's GraphQL rejection first, then an HTTP status at any depth of the chain (spec 036,
    FR-019). The caller calls it only for a failed write: a read failure with the same status keeps
    its class.
    """
    if any(isinstance(link, GraphQLError) for link in cause_chain(exc)):
        return _Classified("destination_rejected_write")
    status = _http_write_status(exc, declarations)
    failure_type = None if status is None else _http_write_failure_type(status)
    return None if failure_type is None else _Classified(failure_type, http_status=status)


# The failure types whose failure involves the destination even when no side read failed.
_DESTINATION_TYPES: frozenset[str] = frozenset(
    {
        "destination_rejected_write",
        "destination_unavailable",
        "destination_peer_missing",
        "destination_peer_ambiguous",
        "destination_schema_unavailable",
        "lineage_refused",
        "destination_default_branch_not_main",
        "branch_list_failed",
        "branch_create_failed",
        "branch_delete_failed",
        "proposed_change_open_failed",
        "proposed_change_read_failed",
        "proposed_change_close_failed",
    }
)


def _system(exc: BaseException, failure_type: FailureType, *, destination_adapter: str) -> dict[str, str] | None:
    """The role and adapter of the one system involved, or `None` when no one system is.

    A side read names its side (`SideLoadError`), and a run that could not load its registered
    adapter names the side of that adapter (`AdapterLoadError.role`, the source or the destination). Otherwise the destination is the system when
    the failure type is one of the destination's, when an apply operation failed, or when the
    chain holds an infrahub-sdk error: only the destination is read through the SDK outside a
    side read (the lineage resolution, the schema read, an apply).
    """
    explicit = tuple(cause_chain(exc, follow_context=False))
    side = next((link for link in explicit if isinstance(link, SideLoadError)), None)
    if side is not None:
        adapter = _name(side.adapter)
        return {"role": side.role, "adapter": adapter} if adapter else None
    refused = next((link for link in explicit if isinstance(link, AdapterLoadError)), None)
    if refused is not None:
        adapter = _name(refused.adapter_name)
        return {"role": refused.role, "adapter": adapter} if adapter else None
    if (
        failure_type in _DESTINATION_TYPES
        or any(isinstance(link, OperationApplyFailedError) for link in explicit)
        or any(isinstance(link, InfrahubSDKError) for link in cause_chain(exc))
        or classify_infrahub_error_chain(exc) is not None
    ):
        return {"role": "destination", "adapter": destination_adapter}
    return None


def _where(system: dict[str, str] | None) -> str:
    """The system as a cause names it: "The source (netbox)", or "The system" when none is known."""
    if system is None:
        return "A system"
    return f"The {system['role']} ({system['adapter']})"


_Template = tuple[str | None, str | None]


def _http_status_text(fields: dict[str, Any]) -> str:
    """The status code of a failed write in parentheses, such as `(HTTP 422)`, else an empty string."""
    status = fields.get("http_status")
    return f" (HTTP {status})" if status is not None else ""


def _rejected_write_template(fields: dict[str, Any], where: str, adapter: str) -> _Template:
    """A write that the destination rejected: Infrahub by name, any other destination by its adapter (FR-020)."""
    cause = "Infrahub rejected a write" if adapter == APPLY_DESTINATION_ADAPTER else f"{where} rejected a write"
    if fields["node_kind"]:
        cause += f" to {fields['node_kind']}"
    if fields["attribute"]:
        cause += f" attribute {fields['attribute']}"
    if fields["error_code"]:
        cause += f" ({fields['error_code']})"
    return cause + _http_status_text(fields), None


def _peer_missing_template(fields: dict[str, Any], where: str, _adapter: str) -> _Template:
    """A peer that matches no node, or a write that the destination answered with HTTP 404."""
    if fields.get("http_status") is None:
        return f"No {fields['node_kind']} node at the destination matches a peer that the operation refers to", None
    target = f" to {fields['node_kind']}" if fields["node_kind"] else ""
    return (
        f"{where} answered a write{target} with HTTP 404: the node, or a peer that the operation refers to, "
        "does not exist at the destination",
        None,
    )


def _unavailable_template(fields: dict[str, Any], where: str, adapter: str) -> _Template:
    """A write that the destination did not process: HTTP 429 or a server error."""
    target = f" to {fields['node_kind']}" if fields["node_kind"] else ""
    return (
        f"{where} did not process a write{target}{_http_status_text(fields)}",
        f"Check that {adapter} is running and accepts requests, {_PLAN_AGAIN}",
    )


def _guard_contended_template(fields: dict[str, Any], _where: str, _adapter: str) -> _Template:
    """A write that did not start: the run that holds the guard, or that it is not known (ADR 0010).

    A named run whose write had ended before this write started waiting (`active_run_ended`)
    still holds the guard through its worker's session, so the next action names stopping that
    worker, never waiting for the run. Each cause says who held the guard when this write's wait
    ended, not for the whole wait: the holder can change during the wait.
    """
    active = fields["active_run_id"]
    if active and fields.get("active_run_ended"):
        return (
            f"Sync run {active} held this configuration's write guard when this write's wait for the guard "
            "ended, although its write had ended before that wait began, so this write did not start and "
            "changed nothing",
            f"The guard is released only when the worker of run {active} stops. Ask the administrator of the "
            f"Sync service to stop or restart that worker, {_PLAN_AGAIN}",
        )
    if active:
        return (
            f"Sync run {active} was writing to this configuration and held its write guard when this write's "
            "wait for the guard ended, so this write did not start and changed nothing",
            f"Check that run with `infrahub-sync runs show {active}` and wait for it to finish, {_PLAN_AGAIN}",
        )
    return (
        "Another writer held this configuration's write guard when this write's wait for the guard ended, "
        "so this write did not start and changed nothing. Which Sync run holds the guard is not known",
        f"List the runs of this configuration with `infrahub-sync runs list` and wait for its write to finish, "
        f"{_PLAN_AGAIN}",
    )


def _record_load_template(fields: dict[str, Any], _where: str, _adapter: str) -> _Template:
    record = fields["record"] or {}
    cause = f"A {record.get('kind')} record (source ID {record.get('source_id')}) could not be loaded"
    if fields["field"]:
        cause += f": field {fields['field']}"
    return cause, f"Correct that record in the source, {_PLAN_AGAIN}"


_PLAN_AGAIN = "then plan again."
# The closing step on a run whose write stopped part-way (spec 016): it keeps its saved plan,
# and a resume needs a `verify` that passed after the latest write.
_VERIFY_AND_RESUME = (
    "then run `infrahub-sync verify RUN_ID` again, then "
    "`infrahub-sync runs resume RUN_ID --expected-checksum CHECKSUM`."
)
# The next action of a write that stopped at an operation whose reach is unknown, on a run that
# keeps its saved plan (spec 016). It replaces `OperationApplyFailedError.next_action`, which
# names a new plan because the CLI-local and direct Prefect paths have no resume.
RESUMABLE_WRITE_NEXT_ACTION = (
    "Nothing was rolled back: the operations applied before this one stay written, and this one may have "
    "written part of its own change. Resolve the underlying error at the destination, then run "
    "`infrahub-sync verify RUN_ID`, then `infrahub-sync runs resume RUN_ID --expected-checksum CHECKSUM`: the "
    "resume writes the rest of the "
    "saved plan, and writing an operation that already succeeded again converges rather than duplicating."
)
# The next actions of a stopped write whose reach is unknown that `resumable_next_action` replaces
# with `RESUMABLE_WRITE_NEXT_ACTION`: the one-at-a-time loop's default, and the grouped apply's.
_RESUME_REPLACES_NEXT_ACTIONS = frozenset({OperationApplyFailedError.next_action, GROUPED_UNCERTAIN_NEXT_ACTION})
# The failure types that name a system or a credential, not the source data: once fixed, a
# resumable run continues with its saved plan. A record or a transform fix needs a new plan.
_RESUMABLE_TYPES = frozenset(
    {
        "system_unreachable",
        "system_timeout",
        "token_rejected",
        "permission_missing",
        "tls_certificate_rejected",
        "credential_missing",
        "credential_unavailable",
        "write_guard_contended",
        "destination_unavailable",
    }
)
# The failure types whose fix is in a source record or a transform: a new plan is needed even on
# a run that keeps its saved plan, because the saved plan holds the values that failed.
_SOURCE_FIX_TYPES = frozenset({"record_load_failed", "transform_failed"})
_REACH = "Check that {adapter} answers at the address the configuration names, " + _PLAN_AGAIN
# The closing step of a scheduled run's failure: the schedule starts again at its next start time.
_NEXT_START = "then wait for the next start of the schedule."

# One fixed template per failure type: the cause and the next action, filled with the recorded
# fields, the system ("The source (netbox)") and the adapter name. `internal_error` has none: an
# error class with no template records only its class name. A type whose error carries its own
# next action (`PlanArtifactError`) leaves the next action to `operator_cause`.
_TEMPLATES: dict[str, Callable[[dict[str, Any], str, str], _Template]] = {
    "destination_rejected_write": _rejected_write_template,
    "write_guard_contended": _guard_contended_template,
    "system_unreachable": lambda _f, where, adapter: (
        f"{where} could not be reached",
        _REACH.format(adapter=adapter),
    ),
    "system_timeout": lambda _f, where, adapter: (f"{where} did not answer in time", _REACH.format(adapter=adapter)),
    "token_rejected": lambda _f, where, adapter: (
        f"{where} rejected the token",
        f"Check the credential that the configuration references for {adapter}, {_PLAN_AGAIN}",
    ),
    "permission_missing": lambda _f, where, adapter: (
        f"{where} refused the request: the account lacks a permission",
        f"Give the account that the configuration references for {adapter} the permission it needs, {_PLAN_AGAIN}",
    ),
    "tls_certificate_rejected": lambda _f, where, adapter: (
        f"{where} presented a TLS certificate that was not accepted",
        f"Check the certificate of {adapter}, or the certificate authorities the Sync worker trusts, {_PLAN_AGAIN}",
    ),
    "record_load_failed": _record_load_template,
    "transform_failed": lambda fields, where, _adapter: (
        f"A transform of field {fields['field']} failed for a record of {where[0].lower()}{where[1:]}",
        f"Correct the transform of field {fields['field']} in the configuration, or the source value it reads, "
        f"{_PLAN_AGAIN}",
    ),
    "credential_missing": lambda _f, _where, _adapter: (
        "A credential that the configuration references is missing or not usable",
        f"Set the credential that the configuration references, {_PLAN_AGAIN}",
    ),
    "destination_unavailable": _unavailable_template,
    "destination_peer_missing": _peer_missing_template,
    "destination_peer_ambiguous": lambda fields, _where, _adapter: (
        f"More than one {fields['node_kind']} node at the destination matches a peer that the operation refers to",
        None,
    ),
    "destination_default_branch_not_main": lambda _f, _where, _adapter: (
        "The default branch of the destination is not main, and Infrahub accepts a proposed change only to main",
        "Change the schedule's write target to default-branch, or use a destination whose default branch is main.",
    ),
    "branch_list_failed": lambda _f, _where, _adapter: (
        "Infrahub answered the branch list of the destination in a form that cannot be read",
        f"Check the Infrahub version and the account's permissions, {_NEXT_START}",
    ),
    "branch_create_failed": lambda _f, _where, _adapter: (
        "Infrahub did not create the branch of the scheduled run",
        f"Check the Infrahub task log and the account's permissions, {_NEXT_START}",
    ),
    "branch_delete_failed": lambda _f, _where, _adapter: (
        "Infrahub did not delete a branch of the schedule",
        "Check the account's permission delete_branch; the next successful run of the schedule deletes it again.",
    ),
    "proposed_change_open_failed": lambda _f, _where, _adapter: (
        "Infrahub did not open the proposed change of the scheduled run; the branch holds the written records",
        "Open a proposed change from the run's branch in Infrahub, or wait for the next run of the schedule.",
    ),
    "proposed_change_read_failed": lambda _f, _where, _adapter: (
        "The state of a proposed change of the schedule could not be read from Infrahub",
        f"Check that the proposed change still exists and that the account can read it, {_NEXT_START}",
    ),
    "proposed_change_close_failed": lambda _f, _where, _adapter: (
        "Infrahub did not close a proposed change of the schedule",
        "Check the account's permissions on proposed changes; the next successful run of the schedule closes it again.",
    ),
}


_ENCRYPTION_KEY_ENV = "INFRAHUB_SYNC_ENCRYPTION_KEY"
_WORKER_VARIABLES_CAUSE = (
    f"The worker cannot ask the Sync API for the stored credentials of the run: its variables "
    f"{WORKER_API_URL_ENV} and {WORKER_TOKEN_ENV} are not set or not accepted"
)
_WORKER_VARIABLES_NEXT_ACTION = (
    f"Set {WORKER_API_URL_ENV} to the address of the Sync API and {WORKER_TOKEN_ENV} to the worker token "
    f"on every worker, {_PLAN_AGAIN}"
)


def _credential_unavailable_template(link: BaseException | None) -> _Template:
    """The cause and the next action of a stage that could not get its stored credential values.

    One text for each reason of `CredentialUnavailableError` (spec 027, FR-019). The block,
    the credential name, the field names and the refusal code come from the typed attributes
    of the error, which keeps them only when they have the form of one; no text of the error
    or of an answer is used. A missing credential names the command that creates it and says
    that a Credential Manager runs it (critique P5).
    """
    if not isinstance(link, CredentialUnavailableError):
        # `CredentialSettingsError`: the worker's own variables, checked before any request.
        return _WORKER_VARIABLES_CAUSE, _WORKER_VARIABLES_NEXT_ACTION
    name = link.name or "that the configuration names"
    block = f"the {link.block} block" if link.block else "the configuration"
    create = f"`infrahub-sync credentials create {link.name}`" if link.name else "`infrahub-sync credentials create`"
    change = f"`infrahub-sync credentials set {link.name}`" if link.name else "`infrahub-sync credentials set`"
    fields = f"the fields {', '.join(link.fields)}" if link.fields else "a field"
    code = f" ({link.code})" if link.code else ""
    templates: dict[str, _Template] = {
        "api-unreachable": (
            "The worker could not reach the Sync API to get the stored credentials of the run",
            f"Check that the Sync API answers at the address in {WORKER_API_URL_ENV} of the worker, {_PLAN_AGAIN}",
        ),
        "worker-token-refused": (
            "The Sync API refused the worker token, so the worker did not get the stored credentials of the run",
            f"Set {WORKER_TOKEN_ENV} to the same value on the Sync API and on every worker, {_PLAN_AGAIN}",
        ),
        "credential-missing": (
            f"The stored credential {name} that {block} names does not exist",
            f"Ask a Credential Manager to create it with {create}, {_PLAN_AGAIN}",
        ),
        "credential-field-missing": (
            f"The stored credential {name} does not hold {fields} that {block} needs",
            f"Ask a Credential Manager to set its value with {change}, {_PLAN_AGAIN}",
        ),
        "credential-undecryptable": (
            f"The Sync API cannot decrypt the stored credential {name} with its current key",
            f"Check {_ENCRYPTION_KEY_ENV} of the Sync API, or ask a Credential Manager to set the value again "
            f"with {change}, {_PLAN_AGAIN}",
        ),
        # No run of this version can start again, so the next action does not end with a new
        # plan of the same version, and a resumable run is not told to resume (spec 027, FR-021).
        "credential-format-removed": (
            "The configuration version of the run uses the removed `credentials` block or `$credential` "
            "references, so the Sync API released no stored credential",
            "Register a new version of the configuration whose adapter blocks name stored credentials with "
            "`credential: <name>`, then plan with the new version.",
        ),
    }
    # `release-refused`, and any reason a later client adds: the refusal names its own code.
    refused: _Template = (
        f"The Sync API refused to release the stored credentials of the run{code}",
        f"Check the log of the Sync API for the refusal, {_PLAN_AGAIN}",
    )
    return templates.get(link.reason, refused)


_ASK_ADAPTER_MANAGER = "Ask an Adapter Manager to"
_NEW_VERSION_WITHOUT_OVERRIDE = (
    "Register a new version of the configuration without `source.adapter`, then plan with the new version."
)


def adapter_load_details(exc: BaseException) -> dict[str, Any]:
    """The cause code, the adapter and the findings of a run that could not load its adapter.

    Returns `reason` (the cause code of `contracts/http-api.md`), `adapter` (the name, and the
    version or `None` when the adapter has no active version) and, for `adapter-version-not-validated`,
    `findings` with the code and the location of each finding. `error_type_of_import` holds the
    class of the error of an import (`adapter-load-failed`), and `cause_type` the class of a disk
    error (`adapter-unpack-dir-error`), and `pending_install` the cause code of the pending install
    of the adapter by a start, for `adapter-not-installed` (FR-097, T267). Every value comes from a
    typed attribute of `AdapterLoadError`: no message of a finding, no content of the file and no
    value of a setting.

    A store, database or internal error of the loading step (`AdapterLoadStepError`) has no
    cause code: only `cause_type`, the class of that error (FR-030f). Returns an empty mapping
    for any other failure.
    """
    links = tuple(cause_chain(exc, follow_context=False))
    step = next((link for link in links if isinstance(link, AdapterLoadStepError)), None)
    if step is not None:
        return {"cause_type": _name(step.error_type)}
    link = next((link for link in links if isinstance(link, AdapterLoadError)), None)
    if link is None:
        return {}
    details: dict[str, Any] = {
        "reason": link.code,
        "adapter": {"name": _name(link.adapter_name), "version": _name(link.adapter_version)},
    }
    if link.findings:
        details["findings"] = [
            {"code": _name(code), "location": quotable_text(location, limit=MAX_FAILURE_CAUSE_TEXT)}
            for code, location in link.findings
        ]
    if link.pending_cause is not None:
        details["pending_install"] = {"cause": _name(link.pending_cause)}
    if link.error_type and link.code == "adapter-load-failed":
        details["error_type_of_import"] = _name(link.error_type)
    elif link.error_type:
        details["cause_type"] = _name(link.error_type)
    return details


# The cause codes of `AdapterLoadError` that an install of an adapter version repairs by itself
# (decision 2 of 2026-11-30, FR-026c): the next action of each one is an install. An earlier version
# is made active again by an install of its tag (FR-051); no activation exists.
# The other causes need another action first: a new configuration version
# (`adapter-override-not-supported`, `adapter-version-not-validated`), a new plan
# (`adapter-version-changed`: an install caused it), a directory of the worker that is the same as
# its install again (`adapter-checksum-mismatch`), a setting of the worker
# (`adapter-unpack-dir-noexec`), or a disk of the worker (`adapter-unpack-dir-error`, decision 3).
# The causes of the adapter file are removed with it (T222). A schedule shows that it waits for an adapter action
# only for these. No refusal for the adapter counts toward stopping a schedule.
ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS: frozenset[str] = frozenset(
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


def _adapter_unavailable_template(link: BaseException | None) -> _Template:
    """The cause and the next action of a run that could not load its registered adapter.

    One text for each cause code of `AdapterLoadError` (spec 031, `contracts/http-api.md`). The
    adapter name and version come from the typed attributes of the error. No text holds content
    of the adapter or a value of a setting.
    """
    if not isinstance(link, AdapterLoadError):
        return None, None
    name = _name(link.adapter_name) or "of the source"
    version = _name(link.adapter_version)
    # A refusal of the destination adapter names it as the destination (spec 031, T278).
    kind = "The destination adapter" if link.role == "destination" else "The adapter"
    adapter = f"{kind} {name} {version}" if version else f"{kind} {name}"
    install = "`infrahub-sync adapters install`"
    action = (
        f"{_ASK_ADAPTER_MANAGER} install another version of the adapter, or an earlier version again, "
        f"with {install}, {_PLAN_AGAIN}"
    )
    ask_manager = "ask an Adapter Manager to"
    templates: dict[str, _Template] = {
        "adapter-override-not-supported": (
            f"The configuration version of the run sets `source.adapter` for the adapter {name}, which Sync "
            "does not support",
            _NEW_VERSION_WITHOUT_OVERRIDE,
        ),
        "adapter-not-installed": (
            f"The adapter {name} has no active version in this deployment"
            + (
                ""
                if link.pending_cause is None
                else f"; the install of its listed version by a start is pending ({_name(link.pending_cause)})"
            ),
            f"{_ASK_ADAPTER_MANAGER} install a version of the adapter with `infrahub-sync adapters install`, "
            f"{_PLAN_AGAIN}",
        ),
        "adapter-version-not-validated": (
            f"The configuration version of the run is not valid for the adapter {name} {version or ''}".rstrip()
            + ", which is the active version",
            "Read the findings of the failure, register a new version of the configuration that corrects them "
            "with `infrahub-sync configs version`, then plan with the new version; for a schedule, change it to "
            "the new version with `infrahub-sync schedules change`.",
        ),
        "adapter-version-removed": (f"{adapter} was removed", action),
        "adapter-sync-version-unsupported": (f"{adapter} does not support this Sync version", action),
        "adapter-library-version": (
            f"{adapter} requires a version of a library that this Sync release does not provide",
            action,
        ),
        "adapter-library-provided": (
            f"{adapter} carries a library that this Sync release provides itself",
            action,
        ),
        "adapter-library-missing": (
            f"{adapter} requires a library that neither the adapter nor this Sync release has",
            action,
        ),
        "adapter-checksum-mismatch": (
            f"The installed directory of the adapter {name} {version or ''}".rstrip()
            + " on the worker does not have the digest that its manifest records, and another stage uses it, "
            "or its stored source does not have the checksum of the version",
            f"Plan again once the other stages end: the worker installs the directory again. When the plan fails "
            f"the same way, {ask_manager} install the version again with {install}.",
        ),
        # A failed install by the run reuses the codes of the download step (T230).
        "adapter-package-index-unavailable": (
            f"The worker could not install {adapter[0].lower()}{adapter[1:]}: a package index did not answer, "
            "or refused the user name and the password",
            "Check the package index settings of the workers (INFRAHUB_SYNC_RUNTIME_INDEX_URL, "
            f"INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS, INFRAHUB_SYNC_RUNTIME_NETRC_FILE), {_PLAN_AGAIN}",
        ),
        "adapter-library-hash-mismatch": (
            f"The worker could not install {adapter[0].lower()}{adapter[1:]}: a wheel from the package index does "
            "not have the hash that the lock of the adapter records",
            f"Check that the package index serves the files that the lock records, {_PLAN_AGAIN}",
        ),
        "adapter-library-no-wheel": (
            f"The worker could not install {adapter[0].lower()}{adapter[1:]}: the lock records no wheel of a "
            "library for the processor type of the worker",
            "Run the workers on linux/amd64 or linux/arm64, which every install checks, "
            f"or ask an Adapter Manager to install a version whose lock records a wheel for this type, {_PLAN_AGAIN}",
        ),
        "adapter-unpack-dir-noexec": (
            f"{adapter} holds compiled code, and the worker keeps installed adapter versions in a directory on "
            "a mount that does not allow loading compiled code (noexec)",
            f"Set {ADAPTER_UNPACK_DIR_ENV} on every worker to a directory on a mount that allows it, {_PLAN_AGAIN}",
        ),
        # A condition of the deployment (decision 3): the record holds the class of the error.
        "adapter-unpack-dir-error": (
            f"{adapter} cannot be loaded: the directory of the installed adapter versions of the worker gives a "
            "disk error",
            f"Check the free space and the permissions of that directory on every worker ({ADAPTER_UNPACK_DIR_ENV} "
            f"when it is set, else the scratch directory of the stage), {_PLAN_AGAIN}",
        ),
        "adapter-declaration-unreadable": (
            f"The stored declaration of the adapter {name} {version or ''}".rstrip() + " cannot be read",
            action,
        ),
        "adapter-load-failed": (
            f"{adapter} raised an error when the worker imported it",
            action,
        ),
        # A safeguard of the loading step: an earlier execution of the run recorded another adapter
        # version, and the row of a run never changes. The Sync API does not start a plan or a sync
        # of a run again. Only a new run repairs it; another install does not.
        "adapter-version-changed": (
            f"An earlier execution of the run used another version of the adapter {name} than "
            f"{version or 'the version'} that is active now: an install happened in between",
            "Plan again: a new run uses the version of the adapter that is active now.",
        ),
    }
    return templates.get(link.code, (f"{adapter} cannot be loaded for the run", action))


def _templates(fields: dict[str, Any], *, resumable: bool = False, link: BaseException | None = None) -> _Template:
    """The cause and the next action of one failure type, from fixed templates over recorded fields.

    On a resumable run, the next action of a system or credential failure ends with `verify`
    and `runs resume` instead of a new plan. `link` is the error that decided the failure
    type: `credential_unavailable` writes its texts from the reason that error holds.
    """
    if fields["failure_type"] == "adapter_unavailable":
        # Never a resume: a run that could not load its adapter wrote nothing and has no plan.
        return _adapter_unavailable_template(link)
    if fields["failure_type"] == "credential_unavailable":
        cause, next_action = _credential_unavailable_template(link)
        # Only a next action that ends with a new plan becomes a resume: a version in the
        # removed credential format needs a new version, which a resume cannot use.
        if resumable and next_action is not None and next_action.endswith(_PLAN_AGAIN):
            next_action = next_action.removesuffix(_PLAN_AGAIN) + _VERIFY_AND_RESUME
        return cause, next_action
    template = _TEMPLATES.get(fields["failure_type"])
    if template is None:
        return None, None
    system = fields["system"]
    cause, next_action = template(fields, _where(system), system["adapter"] if system else "the system")
    if resumable and next_action is not None and fields["failure_type"] in _RESUMABLE_TYPES:
        next_action = next_action.removesuffix(_PLAN_AGAIN) + _VERIFY_AND_RESUME
    return cause, next_action


def _record_reference(link: BaseException | None) -> dict[str, Any] | None:
    """The source record a `RecordLoadError` names: its kind and source ID."""
    if not isinstance(link, RecordLoadError):
        return None
    kind = _name(link.kind)
    if kind is None:
        return None
    return {"kind": kind, "source_id": _name(link.source_id)}


def _failed_operation_kind(exc: BaseException) -> str | None:
    """The kind of the operation that a failed write names (`OperationApplyFailedError`), else `None`."""
    failed = next(
        (link for link in cause_chain(exc, follow_context=False) if isinstance(link, OperationApplyFailedError)), None
    )
    detail = None if failed is None else failed.apply_record.failed_operation_detail
    return _name(detail.get("kind")) if isinstance(detail, dict) else None


def _node_kind(classified: _Classified, written: Any, exc: BaseException) -> str | None:
    link = classified.link
    if isinstance(link, (PeerNotFoundError, PeerAmbiguousError)):
        return _name(getattr(link, "peer_kind", None))
    if isinstance(link, RecordLoadError):
        return _name(link.kind)
    if written is not None:
        return written.node_kind
    if classified.http_status is not None:
        # A failed HTTP write names no kind of its own: the record names the kind of the operation.
        return _failed_operation_kind(exc)
    return None


def _invalid_read(exc: BaseException) -> InvalidRecord | None:
    """The summary of the validation error of a side read (`SideLoadError.invalid_record`), else `None`."""
    side = next((link for link in cause_chain(exc, follow_context=False) if isinstance(link, SideLoadError)), None)
    invalid = None if side is None else getattr(side, "invalid_record", None)
    return invalid if isinstance(invalid, InvalidRecord) else None


def _invalid_read_template(invalid: InvalidRecord, system: dict[str, str] | None) -> _Template:
    """The cause and the next action of a read that stopped at a record that failed an adapter's model.

    The failure keeps the type `internal_error` (spec 036, T031): the cause names the kind, the
    field, the code of the first error, its message when the code is one of
    `QUOTABLE_VALIDATION_TYPES`, and how many other errors there are.
    """
    kind = _name(invalid.kind) or "an unknown kind"
    cause = f"{_where(system)} could not be read: a record of kind {kind} failed the validation"
    field = _name(invalid.field)
    if field:
        cause += f" of field {field}"
    # Only the message of a type whose message holds no input value (product owner, 2026-12-09);
    # checked again here for a summary built elsewhere.
    if invalid.message and invalid.error_type in QUOTABLE_VALIDATION_TYPES:
        cause += f": {invalid.message}"
    error_type = _name(invalid.error_type)
    if error_type:
        cause += f" ({error_type})"
    others = invalid.count - 1
    if others > 0:
        cause += f"; {others} more validation error{'s' if others > 1 else ''}"
    adapter = system["adapter"] if system else "the system"
    return (
        cause,
        f"Correct that {kind} data in {adapter}, or ask an Adapter Manager to install an adapter version that "
        f"reads it, {_PLAN_AGAIN}",
    )


def failure_record(
    stage: str,
    exc: BaseException,
    *,
    secrets: Sequence[str] = (),
    destination_adapter: str = APPLY_DESTINATION_ADAPTER,
    resumable: bool = False,
    active_run_id: str | None = None,
    active_run_ended: bool = False,
    declarations: ListedDeclarationSource,
) -> dict[str, Any]:
    """The spec 007 fields of a `<stage>_failure` record, and a template cause and next action.

    `resumable` is true when the run's write stopped part-way and the run keeps its saved plan
    (spec 016): the next action then names `verify` and `runs resume`, not a new plan.

    `active_run_id` is the Sync run that held the configuration's write guard when the wait
    ended: the caller takes the candidate from the label of the session that held the lock and
    confirms it in the run records. It is recorded only for `write_guard_contended`.
    `active_run_ended` is true when that run's write had ended before this write started
    waiting, although its session still held the guard; it selects the template variant and is
    not recorded.

    Returns every key of `FAILURE_RECORD_KEYS`, `None` where the failure does not name it, and
    `cause` and `next_action` when a template exists for the failure type. The caller keeps the
    `cause` and `next_action` that `operator_cause` returns where it returns one, so the keys
    spec 012 records keep their values (FR-014).

    The failure type comes from the fixed table of research R12. The values come from typed
    attributes, HTTP status codes and Infrahub's own description of a rejected write, never from
    the text of an exception (FR-019). Two texts of another system are quoted, redacted and
    capped (spec 036, T031): `destination_response`, the start of the body of the answer of a
    destination other than Infrahub to a failed write, and, for an `internal_error` whose side
    read stopped at a record that failed an adapter's model, the allow-listed Pydantic message of the first
    error in the cause, with `node_kind` and `field` set from that error. The function does not raise: any value of an unexpected
    shape is recorded as `None`. The failure type does not depend on `stage`: the caller records
    the stage, and the same error means the same failure in every stage. `declarations` is what
    `failure_class` takes.
    """
    del stage
    classified = _classify(exc, declarations)
    failure_type = classified.failure_type
    written = rejected_write(exc) if failure_type == "destination_rejected_write" else None
    link = classified.link
    field_name = _name(getattr(link, "field", None)) if isinstance(link, (RecordLoadError, TransformError)) else None
    destination = _name(destination_adapter) or APPLY_DESTINATION_ADAPTER
    invalid = _invalid_read(exc) if failure_type == "internal_error" else None
    fields: dict[str, Any] = {
        "failure_type": failure_type,
        "system": _system(exc, failure_type, destination_adapter=destination),
        "error_code": written.error_code if written else None,
        "node_kind": _name(invalid.kind) if invalid else _node_kind(classified, written, exc),
        "attribute": written.attribute if written else None,
        "infrahub_message": (
            quotable_text(
                redact(written.message, secrets), limit=min(MAX_REJECTED_WRITE_MESSAGE, MAX_FAILURE_CAUSE_TEXT)
            )
            or None
        )
        if written and written.message
        else None,
        "record": _record_reference(link),
        "field": _name(invalid.field) if invalid else field_name,
        "active_run_id": _name(active_run_id) if failure_type == "write_guard_contended" else None,
    }
    # The status code of a failed HTTP write fills the cause; it is not a field of the record.
    cause, next_action = _templates(
        {**fields, "active_run_ended": active_run_ended, "http_status": classified.http_status},
        resumable=resumable,
        link=link,
    )
    if invalid is not None and cause is None:
        invalid_cause, next_action = _invalid_read_template(invalid, fields["system"])
        # The quoted validation message can hold a value in the form a JSON string writes it
        # (a quote or a backslash escaped), so it is redacted in those forms too, as
        # `destination_response` is.
        cause = (
            redact(invalid_cause, json_string_forms((*secrets, *registered_secret_values())))
            if invalid_cause
            else invalid_cause
        )
    recorded = dict(fields)
    # Set only when there is an answer to quote, as `cause` is: every key of `FAILURE_RECORD_KEYS`
    # is set on every record, and a record of any other failure keeps the keys it had.
    answer = destination_response(exc, secrets, destination_adapter=destination, declarations=declarations)
    if answer is not None:
        recorded["destination_response"] = answer
    if cause:
        recorded["cause"] = _recordable(cause, secrets)
    if next_action:
        recorded["next_action"] = _recordable(next_action, secrets)
    return recorded


def _identity_value(value: object, depth: int = 0) -> object:
    """An identity value fit to record: a scalar, a capped string, or a small nested mapping or list."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return quotable_text(value, limit=MAX_FAILURE_NAME_TEXT)
    if depth < _MAX_IDENTITY_DEPTH and isinstance(value, dict):
        return {str(key)[:MAX_FAILURE_NAME_TEXT]: _identity_value(item, depth + 1) for key, item in value.items()}
    if depth < _MAX_IDENTITY_DEPTH and isinstance(value, (list, tuple)):
        return [_identity_value(item, depth + 1) for item in value]
    return None


_MAX_IDENTITY_DEPTH = 3


def failed_operations_evidence(record: ApplyRecord, secrets: Sequence[str]) -> list[dict[str, Any]]:
    """The `failed_operations` of a failure record: each refused operation, fit to store (spec 039, T023).

    The destination already redacts and caps each message (`_refusal_text` of the Infrahub
    adapter); the record redacts it again with the run's secrets and the registered secret
    values, and caps it at `MAX_REJECTED_WRITE_MESSAGE`, so no destination, a future one
    included, can store an uncapped or unredacted message. Names and identity values are capped
    as `failed_operation_detail`'s are.
    """
    forms = json_string_forms((*secrets, *registered_secret_values()))
    return [
        {
            "operation_id": _name(failed.operation_id),
            "action": _name(failed.action),
            "kind": _name(failed.kind),
            "identity": _identity_value(dict(failed.identity)),
            "wrote": failed.wrote,
            "sent": failed.sent,
            "message": quotable_text(redact(failed.message, forms), limit=MAX_REJECTED_WRITE_MESSAGE),
        }
        for failed in record.failed_operations
    ]


def apply_progress(record: ApplyRecord | None) -> dict[str, Any]:
    """The plan's operation count, the run's written count and the failed operation, when known.

    The engine reads them from the plan (`Potenda.apply_plan`). `operations_written` counts the
    creates and updates of every execution of the run, through the position a resume started
    after (spec 016 research R6). The identity is the source record identity the plan holds,
    which FR-019 allows; each string is capped.
    """
    if record is None:
        return {}
    progress: dict[str, Any] = {}
    total = record.operations_total
    if isinstance(total, int) and not isinstance(total, bool) and total >= 0:
        progress["operations_total"] = total
    written = record.operations_written
    if isinstance(written, int) and not isinstance(written, bool) and written >= 0:
        progress["operations_written"] = written
    detail = record.failed_operation_detail
    if record.failed_operation is not None and detail is not None:
        action, kind = _name(detail.get("action")), _name(detail.get("kind"))
        if action and kind:
            identity = detail.get("identity")
            progress["failed_operation_detail"] = {
                "action": action,
                "kind": kind,
                "identity": _identity_value(identity) if isinstance(identity, dict) else None,
            }
    return progress
