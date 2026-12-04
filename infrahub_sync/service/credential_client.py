"""The worker's calls to the worker routes of the Sync API (spec 027, research R6).

A stage execution calls ``release_run_credentials`` after it claimed its execution. The Sync API
answers with the values of the stored credentials that the blocks of the stage name
(``POST /api/worker/runs/{run_id}/credentials``, contracts/http-api.md).

A build job calls ``release_build_access`` after its worker took the job (spec 031, FR-069). The
Sync API answers with the token of the adapter source of the job, paired with its stored
address (``POST /api/worker/adapter-builds/{id}/credentials``).
A refusal is a ``BuildAccessUnavailableError`` with the code of the refusal and, for a value that
cannot be decrypted, what it belongs to.

The admission of a scheduled start calls ``read_schedule_proposed_change_states`` before its run
exists (``POST /api/worker/schedules/{schedule_id}/proposed-change-states``). The Sync API reads
Infrahub itself and answers with the state of each earlier proposed change. That answer holds no
value, so the call needs no redaction registry. A read of Infrahub that failed is a
``ProposedChangeStatesUnreadableError`` with a failure class from the fixed list; the answer
``424`` is not tried again.

Rules of both calls:

- The request presents ``INFRAHUB_SYNC_WORKER_TOKEN`` and waits at most 10 seconds.
- A connection error, a timeout and the answers ``502``, ``503`` and ``504`` are tried again
  three times, after 1, 2 and 4 seconds. The route can be repeated: the Sync API replaces the
  rows of the execution. Every other refusal is final at once.
- ``https://`` addresses trust the bundle that ``trust_store.install_custom_ca_bundle`` wrote
  from ``INFRAHUB_SYNC_CA_DIRECTORY`` when the worker started, as the rest of the worker does.
  A redirect is not followed and no proxy variable is read: the request carries the worker token.
- Every released value is added to the redaction registry of the run before the function
  returns, and before the answer is checked. Without a registry, no request is sent.
- A failure is a ``CredentialUnavailableError`` with a reason. Its message is written here, from
  the reason, the code of the refusal and the names the refusal gives; it never repeats the text
  of an answer, which could hold a value.
"""

from __future__ import annotations

import os
import re
import ssl
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, Literal
from urllib.parse import quote

import httpx
import structlog

from infrahub_sync.client.models import FAILURE_TYPES
from infrahub_sync.execution import register_secret_values
from infrahub_sync.product_store.claim_proof import CLAIM_HEADER, CLAIM_PROOF_REFUSED, current_claim_proof

from .branch_review import PROPOSED_CHANGE_STATES
from .settings import WorkerSettings, worker_settings

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from pydantic import SecretStr

logger = structlog.get_logger(__name__)

TIMEOUT_SECONDS: Final = 10.0
RETRY_DELAYS_SECONDS: Final = (1.0, 2.0, 4.0)
RETRIED_STATUSES: Final = frozenset({502, 503, 504})
# The variable that `trust_store.install_custom_ca_bundle` sets to the bundle it wrote.
CA_BUNDLE_ENV: Final = "SSL_CERT_FILE"
# The prefix under which `service.web` serves the Sync API; a test holds the two equal.
_API_PREFIX: Final = "/api"
_ANSWER_INVALID: Final = "answer-invalid"
_BLOCKS: Final = ("source", "destination")
_FIELD_NAMES: Final = frozenset({"username", "password", "token"})
_NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_CODE = re.compile(r"^[a-z][a-z0-9-]{0,99}$")
_OK: Final = 200
_UNAUTHENTICATED: Final = 401
_FORBIDDEN: Final = 403
# The answer of the states route when the Sync API could not read Infrahub, and its code.
_READ_FAILED: Final = 424
_READ_FAILED_CODE: Final = "proposed-change-read-failed"
# The longest name or address of a refusal of the build route that an error keeps.
_SUBJECT_MAX_LENGTH: Final = 2048

CredentialUnavailableReason = Literal[
    "api-unreachable",
    "worker-token-refused",
    "credential-missing",
    "credential-field-missing",
    "credential-undecryptable",
    "credential-format-removed",
    "release-refused",
]

_API_UNREACHABLE: Final[CredentialUnavailableReason] = "api-unreachable"
_WORKER_TOKEN_REFUSED: Final[CredentialUnavailableReason] = "worker-token-refused"
_RELEASE_REFUSED: Final[CredentialUnavailableReason] = "release-refused"

# The refusal codes of the worker route that have a reason of their own (research R6).
_REASON_OF_CODE: Final[dict[str, CredentialUnavailableReason]] = {
    "credential-not-found": "credential-missing",
    "credential-field-missing": "credential-field-missing",
    "credential-undecryptable": "credential-undecryptable",
    "credential-format-removed": "credential-format-removed",
}
_MESSAGES: Final[dict[CredentialUnavailableReason, str]] = {
    "api-unreachable": "the Sync API could not be reached to release the stored credentials of the run",
    "worker-token-refused": "the Sync API refused the worker token",
    "credential-missing": "a stored credential that the configuration names does not exist",
    "credential-field-missing": "a stored credential does not hold a field that its block needs",
    "credential-undecryptable": "the Sync API cannot decrypt a stored credential with its current key",
    "credential-format-removed": (
        "the configuration version of the run uses the removed credential format, so no run of it can start"
    ),
    "release-refused": "the Sync API refused to release the stored credentials of the run",
}


class CredentialUnavailableError(RuntimeError):
    """The worker could not get the stored credential values of its run. The message holds no value.

    ``reason`` is the cause that the run failure reports. ``code`` is the code of the refusal of
    the Sync API, when it gave one; ``answer-invalid`` when a ``200`` answer was not the
    contract. ``block``, ``name`` and ``fields`` are the block, the credential name and the
    missing field names that the refusal gave, kept only when they have the form of one.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        reason: CredentialUnavailableReason,
        *,
        code: str | None = None,
        block: str | None = None,
        name: str | None = None,
        fields: tuple[str, ...] = (),
    ) -> None:
        parts = [_MESSAGES[reason]]
        if code is not None:
            parts.append(f"code {code}")
        if block is not None:
            parts.append(f"block {block}")
        if name is not None:
            parts.append(f"credential {name}")
        if fields:
            parts.append(f"missing {', '.join(fields)}")
        super().__init__("; ".join(parts))
        self.reason: CredentialUnavailableReason = reason
        self.code = code
        self.block = block
        self.name = name
        self.fields = fields


class ProposedChangeStatesUnreadableError(RuntimeError):
    """The Sync API could not read the earlier proposed changes of a schedule from Infrahub.

    ``failure`` is the failure class that the Sync API gave, one of ``FAILURE_TYPES``. The
    message holds the class only, never the text of the answer or of the error of Infrahub.
    """

    def __init__(self, failure: str) -> None:
        super().__init__(f"the Sync API could not read the earlier proposed changes from Infrahub ({failure})")
        self.failure = failure


@dataclass(frozen=True)
class ReleasedBlock:
    """The credential that the Sync API released for one block: ``fields`` holds the values."""

    name: str
    revision: int
    fields: dict[str, str] = field(repr=False)


def certificate_trust() -> ssl.SSLContext | bool:
    """Return what the request trusts: the worker's CA bundle when it installed one, else the public roots.

    Raises:
        OSError: the bundle cannot be read (``ssl.SSLError`` is one).
    """
    bundle = os.environ.get(CA_BUNDLE_ENV)
    return ssl.create_default_context(cafile=bundle) if bundle else True


def release_run_credentials(
    run_id: str,
    flow_run_id: str,
    *,
    proof: SecretStr | None = None,
    settings: WorkerSettings | None = None,
    sleep: Callable[[float], object] = time.sleep,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, ReleasedBlock]:
    """Return the stored credentials of the blocks that this stage execution needs, by block.

    A block that names no credential is absent. ``settings`` defaults to the variables of the
    worker (``settings.worker_settings``). ``sleep`` and ``transport`` are for tests.

    Raises:
        CredentialUnavailableError: the Sync API could not be reached after the retries, or it
            refused. No value is in the error.
        NoRedactionScopeError: no redaction registry is bound (``execution.redaction_scope``).
            Checked before the request, so no value is received.
        CredentialSettingsError: ``settings`` is not given and the variables of the worker
            break a rule.
    """
    # Refuses here when no registry is bound, before a value can be received.
    register_secret_values(())
    request = _Request(
        path=f"/worker/runs/{quote(run_id, safe='')}/credentials",
        body={"flow_run_id": flow_run_id},
        proof=proof or current_claim_proof(),
        context={"run_id": run_id, "flow_run_id": flow_run_id},
    )
    response = _post(request, settings, sleep, transport)
    if response.status_code != _OK:
        raise _refusal(response)
    return _released(response, run_id)


class BuildAccessUnavailableError(RuntimeError):
    """The worker could not get the access values of its build job. The message holds no value.

    ``code`` is the code of the refusal of the Sync API, or ``api-unreachable``, ``worker-token-refused``
    or ``answer-invalid``. ``kind`` and ``subject`` name what a value that cannot be decrypted
    belongs to: ``adapter-source`` and its name, kept only when it has the form of one.
    """

    def __init__(self, code: str, *, kind: str | None = None, subject: str | None = None) -> None:
        parts = [f"the Sync API did not release the access values of the build job; code {code}"]
        if kind is not None and subject is not None:
            parts.append(f"{kind} {subject}")
        super().__init__("; ".join(parts))
        self.code = code
        self.kind = kind
        self.subject = subject


@dataclass(frozen=True)
class ReleasedBuildAccess:
    """The token of an adapter source and its address, or neither for a source archive."""

    source_address: str | None = None
    token: str | None = field(default=None, repr=False)


def release_build_access(
    build_job_id: str,
    worker_identity: str,
    *,
    proof: SecretStr | None = None,
    settings: WorkerSettings | None = None,
    sleep: Callable[[float], object] = time.sleep,
    transport: httpx.BaseTransport | None = None,
) -> ReleasedBuildAccess:
    """Return the access values of one build job that this worker took, each with its address.

    Every released value is added to the redaction registry before the answer is checked.
    ``settings``, ``sleep`` and ``transport`` are as for ``release_run_credentials``.

    Raises:
        BuildAccessUnavailableError: the Sync API could not be reached after the retries, it
            refused, or its answer is not the contract. No value is in the error.
        NoRedactionScopeError: no redaction registry is bound; checked before the request.
        CredentialSettingsError: ``settings`` is not given and the variables of the worker break a rule.
    """
    register_secret_values(())
    request = _Request(
        path=f"/worker/adapter-builds/{quote(build_job_id, safe='')}/credentials",
        body={"worker_identity": worker_identity},
        proof=proof or current_claim_proof(),
        context={"build_job_id": build_job_id},
    )
    try:
        response = _post(request, settings, sleep, transport)
    except CredentialUnavailableError as error:
        raise BuildAccessUnavailableError(error.reason) from None
    if response.status_code != _OK:
        document = _json(response)
        code = _error_code(document)
        if response.status_code in {_UNAUTHENTICATED, _FORBIDDEN} and code != CLAIM_PROOF_REFUSED:
            raise BuildAccessUnavailableError(_WORKER_TOKEN_REFUSED)
        details = document["error"].get("details") if code is not None else None
        details = details if isinstance(details, dict) else {}
        kind = details.get("kind")
        subject = details.get("name") if kind == "adapter-source" else None
        known = kind == "adapter-source" and isinstance(subject, str) and _subject(subject)
        raise BuildAccessUnavailableError(
            code or _RELEASE_REFUSED, kind=kind if known else None, subject=subject if known else None
        )
    return _released_access(response, build_job_id)


def _subject(text: str) -> bool:
    """Return whether a name or an address of a refusal can be kept: printable and of a bounded length."""
    return 0 < len(text) <= _SUBJECT_MAX_LENGTH and text.isprintable()


def _released_access(response: httpx.Response, build_job_id: str) -> ReleasedBuildAccess:
    """Register every value of the answer, then check the answer and return the access values.

    Raises:
        BuildAccessUnavailableError: ``answer-invalid``.
    """
    document = _json(response)
    if not isinstance(document, dict):
        raise BuildAccessUnavailableError(_ANSWER_INVALID)
    source = document.get("adapter_source")
    entries = [source]
    # Before any check: an answer that is refused below has its values in the registry too.
    for entry in entries:
        if isinstance(entry, dict):
            register_secret_values(
                value for key in ("username", "password", "token") if isinstance(value := entry.get(key), str)
            )
    if document.get("build_job_id") != build_job_id:
        raise BuildAccessUnavailableError(_ANSWER_INVALID)
    try:
        return ReleasedBuildAccess(
            source_address=None if source is None else _text(source, "address", optional=False),
            token=None if source is None else _text(source, "token"),
        )
    except (TypeError, KeyError):
        raise BuildAccessUnavailableError(_ANSWER_INVALID) from None


def _text(entry: Any, key: str, *, optional: bool = True) -> str | None:
    """Return one text value of an object of the answer.

    Raises:
        TypeError: the entry is not an object, or the value is not text (or ``None`` when optional).
    """
    if not isinstance(entry, dict):
        raise TypeError
    value = entry.get(key)
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise TypeError
    return value


def read_schedule_proposed_change_states(
    schedule_id: str,
    *,
    settings: WorkerSettings | None = None,
    sleep: Callable[[float], object] = time.sleep,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, str]:
    """Return the state of each earlier proposed change of a schedule, by the run of its branch.

    The Sync API reads the states from Infrahub with the stored credential of the destination,
    for the ``pending`` and ``open`` branch rows of the schedule that have a proposed change.
    The request names the schedule only and has no body. The answer holds no value, so no
    redaction registry is needed. ``settings``, ``sleep`` and ``transport`` are as for
    ``release_run_credentials``.

    Raises:
        ProposedChangeStatesUnreadableError: the Sync API could not read Infrahub. The answer
            is final at once: the Sync API reached, the read is not repeated.
        CredentialUnavailableError: the Sync API could not be reached after the retries, it
            refused, or its answer is not a map of run identifiers to states.
        CredentialSettingsError: ``settings`` is not given and the variables of the worker
            break a rule.
    """
    request = _Request(
        path=f"/worker/schedules/{quote(schedule_id, safe='')}/proposed-change-states",
        body=None,
        context={"schedule_id": schedule_id},
    )
    response = _post(request, settings, sleep, transport)
    if response.status_code == _READ_FAILED:
        raise _read_failure(response)
    if response.status_code != _OK:
        raise _refusal(response)
    document = _json(response)
    states = document.get("states") if isinstance(document, dict) and set(document) == {"states"} else None
    if not isinstance(states, dict) or not all(
        isinstance(run_id, str) and state in PROPOSED_CHANGE_STATES for run_id, state in states.items()
    ):
        raise _answer_invalid()
    return dict(states)


@dataclass(frozen=True)
class _Request:
    """One request to a worker route: its path under the API prefix, its body, and what its log lines name."""

    path: str
    body: dict[str, str] | None
    context: dict[str, str]
    proof: SecretStr | None = field(default=None, repr=False)


def _post(
    request: _Request,
    settings: WorkerSettings | None,
    sleep: Callable[[float], object],
    transport: httpx.BaseTransport | None,
) -> httpx.Response:
    """Send one request to a worker route under the rules of the module, and return its answer.

    Raises:
        CredentialUnavailableError: ``api-unreachable``.
        CredentialSettingsError: ``settings`` is not given and the variables of the worker
            break a rule.
    """
    resolved = worker_settings() if settings is None else settings
    url = f"{resolved.api_url.rstrip('/')}{_API_PREFIX}{request.path}"
    try:
        verify = certificate_trust()
    except OSError as error:
        logger.warning("credential.release_unreachable", **request.context, error_type=type(error).__name__)
        raise CredentialUnavailableError(_API_UNREACHABLE) from None
    with httpx.Client(
        timeout=httpx.Timeout(TIMEOUT_SECONDS),
        verify=verify,
        transport=transport,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        return _send(client, url, resolved.token, request, sleep)


def _send(
    client: httpx.Client, url: str, token: str, request: _Request, sleep: Callable[[float], object]
) -> httpx.Response:
    """Send the request, with the retries, and return the first answer that is not retried.

    Raises:
        CredentialUnavailableError: ``api-unreachable`` after the last attempt.
    """
    code: str | None = None
    headers = {"Authorization": f"Bearer {token}"}
    if request.proof is not None:
        raw_proof = request.proof.get_secret_value()
        register_secret_values((raw_proof,))
        headers[CLAIM_HEADER] = raw_proof
    for delay in _delays():
        code = None
        try:
            response = client.post(url, headers=headers, json=request.body)
        except httpx.TransportError as error:
            # Only the class is logged: the text of a transport error names the address.
            failure = type(error).__name__
        else:
            if response.status_code not in RETRIED_STATUSES:
                return response
            failure = f"status {response.status_code}"
            code = _error_code(_json(response))
        logger.warning(
            "credential.release_retry" if delay is not None else "credential.release_unreachable",
            **request.context,
            failure=failure,
            retry_after_seconds=delay,
        )
        if delay is not None:
            sleep(delay)
    raise CredentialUnavailableError(_API_UNREACHABLE, code=code)


def _delays() -> Iterator[float | None]:
    """Yield, for each attempt, the wait before the next one; ``None`` for the last attempt."""
    yield from RETRY_DELAYS_SECONDS
    yield None


def _json(response: httpx.Response) -> Any:
    """Return the JSON document of an answer, or ``None``; a JSON error quotes the text, so it is dropped."""
    try:
        return response.json()
    except ValueError:
        return None


def _error_code(document: Any) -> str | None:
    error = document.get("error") if isinstance(document, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) and _CODE.fullmatch(code) else None


def _refusal(response: httpx.Response) -> CredentialUnavailableError:
    """Return the error of a refusal: its reason, its code, and the names it gives when they have their form."""
    document = _json(response)
    code = _error_code(document)
    details = document["error"].get("details") if code is not None else None
    details = details if isinstance(details, dict) else {}
    block = details.get("block")
    name = details.get("name")
    fields = details.get("fields")
    refused_token = response.status_code in {_UNAUTHENTICATED, _FORBIDDEN} and code != CLAIM_PROOF_REFUSED
    reason = "worker-token-refused" if refused_token else _REASON_OF_CODE.get(code or "", _RELEASE_REFUSED)
    return CredentialUnavailableError(
        reason,
        code=code,
        block=block if block in _BLOCKS else None,
        name=name if isinstance(name, str) and _NAME.fullmatch(name) else None,
        fields=tuple(sorted(item for item in fields if item in _FIELD_NAMES)) if isinstance(fields, list) else (),
    )


def _read_failure(response: httpx.Response) -> ProposedChangeStatesUnreadableError | CredentialUnavailableError:
    """Return the error of a ``424`` answer: the failure class it gives, when it is one of the fixed list.

    Any other ``424`` answer is a refusal like the others: a class outside the list could be
    text of Infrahub, which the cause of a failed start must not hold.
    """
    document = _json(response)
    code = _error_code(document)
    details = document["error"].get("details") if code is not None else None
    failure = details.get("failure") if isinstance(details, dict) else None
    if code == _READ_FAILED_CODE and isinstance(failure, str) and failure in FAILURE_TYPES:
        return ProposedChangeStatesUnreadableError(failure)
    return _refusal(response)


def _answer_invalid() -> CredentialUnavailableError:
    return CredentialUnavailableError(_RELEASE_REFUSED, code=_ANSWER_INVALID)


def _released(response: httpx.Response, run_id: str) -> dict[str, ReleasedBlock]:
    """Register every value of the answer, then check the answer and return its blocks.

    Raises:
        CredentialUnavailableError: ``release-refused`` with the code ``answer-invalid``.
    """
    document = _json(response)
    blocks = document.get("blocks") if isinstance(document, dict) else None
    if not isinstance(blocks, dict):
        raise _answer_invalid()
    # Before any check: an answer that is refused below has its values in the registry too.
    for block in blocks.values():
        fields = block.get("fields") if isinstance(block, dict) else None
        if isinstance(fields, dict):
            register_secret_values(value for value in fields.values() if isinstance(value, str))
    if document.get("run_id") != run_id:
        raise _answer_invalid()
    released: dict[str, ReleasedBlock] = {}
    for key, block in blocks.items():
        entry = _released_block(block) if key in _BLOCKS else None
        if entry is None:
            raise _answer_invalid()
        released[key] = entry
    return released


def _released_block(block: Any) -> ReleasedBlock | None:
    """Return one block of the answer, or ``None`` when it is not a name, a revision and fields of text."""
    if not isinstance(block, dict):
        return None
    name, revision, fields = block.get("name"), block.get("revision"), block.get("fields")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        return None
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        return None
    if not isinstance(fields, dict) or not all(
        key in _FIELD_NAMES and isinstance(value, str) for key, value in fields.items()
    ):
        return None
    return ReleasedBlock(name=name, revision=revision, fields=dict(fields))
