"""Closed public error taxonomy for the Sync HTTP client."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub_sync.account_roles import Permission


class SyncClientError(Exception):
    """Base class for every client-owned failure."""


class ClientInputError(SyncClientError):
    """Report an invalid explicit client argument before network I/O."""

    def __init__(self, argument: str) -> None:
        self.argument = argument
        super().__init__("invalid client input")


class CompatibilityError(SyncClientError):
    """Report an API version that the client cannot use."""

    def __init__(self, server_version: str | None = None, api_versions: tuple[str, ...] = ()) -> None:
        self.server_version = server_version
        self.api_versions = api_versions
        super().__init__("the Sync API is not compatible with this client")


class TransportError(SyncClientError):
    """Contain a non-timeout HTTP transport failure."""

    def __init__(self, operation: str, *, message: str = "the Sync API transport failed") -> None:
        self.operation = operation
        super().__init__(message)


class ClientTimeoutError(TransportError):
    """Contain an HTTP request timeout."""

    def __init__(self, operation: str) -> None:
        super().__init__(operation, message="the Sync API request timed out")


class ProtocolError(SyncClientError):
    """Report a response that violates the declared HTTP contract."""

    def __init__(self, operation: str, status: int | None = None) -> None:
        self.operation = operation
        self.status = status
        super().__init__("the Sync API response violated the protocol")


class NotSyncAPIError(SyncClientError):
    """Report an answer that does not come from a Sync API, for example a web page or a proxy page.

    The response body is never kept: only the operation, the address called without its query
    string, and the HTTP status.
    """

    def __init__(self, operation: str, url: str, status: int) -> None:
        self.operation = operation
        self.url = url
        self.status = status
        super().__init__("the address did not answer as a Sync API")


# The refusal of a sync configuration whose name another configuration already has. The Sync API and the
# CLI write the same message: the CLI rebuilds it from the refusal's ``details``.
CONFIGURATION_NAME_IN_USE = "configuration-name-in-use"


def configuration_name_in_use_message(name: str, config_id: str) -> str:
    """Return the message of a ``configuration-name-in-use`` refusal."""
    return (
        f"A configuration named {name!r} already exists ({config_id}). Did you mean to add a new version "
        "of it? Register the sync configuration as a new version of that configuration."
    )


# The refusal of a destination check while the account has as many as it can have. The client keeps no
# message text of an answer, so the CLI rebuilds the message of the Sync API from the refusal's ``details``.
DESTINATION_CHECK_LIMIT = "destination-check-limit"


def destination_check_limit_message(limit: int) -> str:
    """Return the message of a ``destination-check-limit`` refusal, with the words of the Sync API."""
    return (
        f"this account already has {limit} destination checks that have not ended (a replaced check counts "
        "until its flow run ends); wait for one to end, then start the check again"
    )


class APIError(SyncClientError):
    """Expose safe machine fields from a general API refusal."""

    def __init__(
        self,
        status: int,
        code: str,
        *,
        run_id: str | None = None,
        mutation_id: str | None = None,
        left_out: int | None = None,
        configurations: tuple[str, ...] | None = None,
        schedules: tuple[str, ...] | None = None,
        details: dict[str, object] | None = None,
        required_permissions: tuple[Permission, ...] = (),
    ) -> None:
        self.status = status
        self.code = code
        self.operation: str | None = None
        self.run_id = run_id
        self.mutation_id = mutation_id
        # Set on a `left-out-confirmation-required` refusal: the count the plan leaves out.
        self.left_out = left_out
        # Set on a `409 credential-in-use` refusal only: the identifiers of the configurations whose
        # latest version names the credential, and the names of the schedules that are not deleted
        # and pin a version that names it. The message text of the answer is not kept.
        self.configurations = configurations
        self.schedules = schedules
        # The structured context of a refusal, such as the configuration that already has the
        # name of a sync configuration on `configuration-name-in-use`. Absent from most refusals.
        self.required_permissions = required_permissions
        self.details = details
        super().__init__("the Sync API refused the request")


@dataclass(frozen=True, slots=True)
class RefusedCredential:
    """One stored credential that a refused registration names, with no value.

    ``block`` is ``source`` or ``destination``. ``code`` says what is wrong:
    ``credential-not-found``, ``credential-field-missing`` or ``credential-method-unknown``.
    ``fields`` are the fields to supply: every field the block needs when the credential does
    not exist, and the fields it does not hold otherwise.
    """

    block: str
    name: str
    code: str
    fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RefusedFinding:
    """One finding of a sync configuration that validation refused, as a validation report states it.

    ``severity`` is ``error`` or ``warning``. ``location`` is the JSON Pointer of the field the
    finding is about. The Sync API redacts its own secrets from each text before it answers, as
    it does for the findings of a validation report.
    """

    code: str
    severity: str
    location: str
    message: str


class ConfigsAPIError(APIError):
    """Expose safe machine fields from a configuration API refusal."""

    def __init__(
        self,
        status: int,
        code: str,
        family: str,
        reason: str | None = None,
        *,
        mutation_id: str | None = None,
        credentials: tuple[RefusedCredential, ...] = (),
        findings: tuple[RefusedFinding, ...] = (),
    ) -> None:
        self.family = family
        self.reason = reason
        # Set on a registration refused for the stored credentials it names; empty otherwise.
        self.credentials = credentials
        # Set when validation refused the sync configuration (`details.findings`), in the order of a
        # validation report; empty otherwise.
        self.findings = findings
        super().__init__(status, code, mutation_id=mutation_id)


class RunWaitTimeoutError(SyncClientError):
    """Report an accepted run that exceeded its bounded wait deadline."""

    def __init__(
        self,
        run_id: str,
        *,
        phase: str,
        outcome: str | None,
        execution_state: str | None,
    ) -> None:
        self.run_id = run_id
        self.phase = phase
        self.outcome = outcome
        self.execution_state = execution_state
        super().__init__("the accepted Sync run did not finish before the wait deadline")


class RunTerminalError(SyncClientError):
    """Report an accepted run that reached a non-success terminal verdict."""

    def __init__(
        self,
        run_id: str,
        *,
        terminal_state: str,
        terminal_outcome: str,
        phase: str,
        outcome: str | None,
    ) -> None:
        self.run_id = run_id
        self.terminal_state = terminal_state
        self.terminal_outcome = terminal_outcome
        self.phase = phase
        self.outcome = outcome
        super().__init__("the accepted Sync run ended without success")


class DestinationCheckPendingError(SyncClientError):
    """Report a destination check job that did not end before the wait ended (spec 036, FR-022).

    ``state`` is ``queued`` or ``running``; ``worker_seen`` is ``False`` when the check is queued and no
    sync worker reported that it runs.
    """

    def __init__(self, check_id: str, *, state: str, worker_seen: bool | None) -> None:
        self.check_id = check_id
        self.state = state
        self.worker_seen = worker_seen
        super().__init__("the destination check did not end before the wait ended")


class DestinationCheckFailedError(SyncClientError):
    """Report a destination check job that ended without a result (spec 036, FR-022).

    ``failure`` is the failure type of the job and ``detail`` its message, which holds no text of the
    destination.
    """

    def __init__(self, check_id: str, *, failure: str, detail: str | None) -> None:
        self.check_id = check_id
        self.failure = failure
        self.detail = detail
        super().__init__(f"the destination check failed ({failure})")
