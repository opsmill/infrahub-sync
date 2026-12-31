"""The branch and proposed change operations of a scheduled run, against a fake Infrahub client.

contracts/branch-review.md and research R15 of spec 021. The fake records the GraphQL operation
and the branch of every request, so the tests also check where each request is sent: the branch
requests go to `main`, because a request to a branch that does not exist answers 404 in Infrahub
(`graphql/app.py:133-138`), and the requests about a proposed change go to the client's default
branch, the run's branch. The fake refuses each document that a server of its version refuses.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest
from graphql import graphql_sync, parse, validate
from infrahub_sdk.exceptions import (
    AuthenticationError,
    GraphQLError,
    ServerNotReachableError,
    ServerNotResponsiveError,
    URLNotFoundError,
)

from infrahub_sync.client.models import FAILURE_TYPES
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.credentials import CredentialConfigurationError
from infrahub_sync.service import branch_review
from infrahub_sync.service.branch_review import (
    BranchCreateFailedError,
    BranchDeleteFailedError,
    BranchListFailedError,
    CloseResult,
    DestinationDefaultBranchNotMainError,
    ProposedChangeCloseFailedError,
    ProposedChangeOpenFailedError,
    ProposedChangeReadFailedError,
    build_client,
    check_default_branch_is_main,
    close_proposed_change,
    create_branch,
    delete_branch,
    open_proposed_change,
    read_proposed_change,
)
from infrahub_sync.service.failure_cause import failure_class, failure_record, operator_cause
from tests.helpers.infrahub_graphql import InfrahubVersion, infrahub_graphql_schema

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sdk import InfrahubClientSync

RUN_BRANCH = "sync/nightly-20261118-a1b2c3"
PROPOSED_CHANGE_ID = "18a7c3e0-0000-0000-0000-000000000001"
# Text that only Infrahub would send. It must never reach a failure record or a typed error.
INFRAHUB_TEXT = "infrahub-said-this-7f3a"
TOKEN = "token-must-not-leak-91c2"  # noqa: S105

_OPERATION = re.compile(r"^\s*(?:query|mutation)\s+(\w+)")
INFRAHUB_VERSIONS: tuple[InfrahubVersion, ...] = ("1.12", "1.13")
# The documents that only one version accepts; both versions accept every other document of the module.
ONE_VERSION_DOCUMENTS: dict[str, InfrahubVersion] = {
    "_CHANGE_COMMENT_CREATE": "1.12",
    "_CHANGE_COMMENT_CREATE_WITH_OBJECT": "1.13",
}


def refused_document(query: str, version: InfrahubVersion) -> GraphQLError | None:
    """The SDK error of a server of `version` that refuses the document, or `None` when it accepts it."""
    errors = validate(infrahub_graphql_schema(version), parse(query))
    return GraphQLError(errors=[{"message": error.message} for error in errors], query=query) if errors else None


def server_answer(query: str, version: InfrahubVersion) -> dict[str, Any]:
    """What a server of `version` answers to a query of its own GraphQL schema."""
    result = graphql_sync(infrahub_graphql_schema(version), query)
    assert result.errors is None
    assert result.data is not None
    return result.data


@dataclass
class Call:
    """One request the fake received."""

    operation: str
    branch: str
    variables: dict[str, Any]


@dataclass
class FakeInfrahub:
    """A fake `InfrahubClientSync` that answers `execute_graphql` from one handler per operation.

    It answers the question about the form of a relationship as a server of `version`, unless a
    handler does.
    """

    default_branch: str = RUN_BRANCH
    version: InfrahubVersion = "1.12"
    handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = field(default_factory=dict)
    calls: list[Call] = field(default_factory=list)

    def execute_graphql(
        self,
        query: str,
        variables: dict | None = None,
        branch_name: str | None = None,
        **_: str | None,
    ) -> dict[str, Any]:
        match = _OPERATION.match(query)
        assert match is not None, query
        operation = match.group(1)
        self.calls.append(Call(operation, branch_name or self.default_branch, dict(variables or {})))
        refused = refused_document(query, self.version)
        if refused is not None:
            raise refused
        if operation == "RELATIONSHIP_INPUT" and operation not in self.handlers:
            return server_answer(query, self.version)
        return self.handlers[operation](dict(variables or {}))

    def operations(self) -> list[str]:
        return [call.operation for call in self.calls]


def _sdk(fake: FakeInfrahub) -> InfrahubClientSync:
    """The fake, typed as the client the operations take: they call only `execute_graphql`."""
    return cast("InfrahubClientSync", fake)


def _graphql_error() -> GraphQLError:
    return GraphQLError(
        errors=[{"message": f"{INFRAHUB_TEXT} {TOKEN}"}],
        query=f"mutation {{ x(token: {TOKEN!r}) }}",
        variables={"token": TOKEN},
    )


def _raise(exc: BaseException) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def handler(_variables: dict[str, Any]) -> dict[str, Any]:
        raise exc

    return handler


def _branches(*names: str, default: str = "main") -> Callable[[dict[str, Any]], dict[str, Any]]:
    def handler(_variables: dict[str, Any]) -> dict[str, Any]:
        return {"Branch": [{"name": name, "is_default": name == default} for name in names]}

    return handler


def _proposed_change(state: str, approvers: int = 0) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def handler(variables: dict[str, Any]) -> dict[str, Any]:
        return {
            "CoreProposedChange": {
                "edges": [
                    {
                        "node": {
                            "id": variables["id"],
                            "state": {"value": state},
                            "approved_by": {"edges": [{"node": {"id": f"account-{n}"}} for n in range(approvers)]},
                        }
                    }
                ]
            }
        }

    return handler


def _ok(key: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    return lambda _variables: {key: {"ok": True}}


def _assert_no_infrahub_text(exc: BaseException) -> None:
    """The typed error and the failure record hold no text from Infrahub and no token."""
    record = failure_record("sync", exc, secrets=(), declarations=PACKAGED_DECLARATIONS)
    cause = operator_cause(exc, secrets=())
    rendered = json.dumps(record) + json.dumps(cause) + str(exc) + repr(exc)
    assert INFRAHUB_TEXT not in rendered
    assert TOKEN not in rendered


# --- Building the client ---------------------------------------------------------------------


def test_build_client_uses_the_run_branch_and_reads_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INFRAHUB_API_TOKEN", raising=False)
    monkeypatch.delenv("INFRAHUB_ADDRESS", raising=False)
    monkeypatch.delenv("INFRAHUB_URL", raising=False)
    # An address that cannot resolve: any request made while building would raise.
    settings = {"url": "http://infrahub.invalid:8000", "token": TOKEN, "verify_ssl": False}

    client = build_client(settings, RUN_BRANCH)

    assert client.default_branch == RUN_BRANCH
    assert client.config.address == "http://infrahub.invalid:8000"
    assert client.config.api_token == TOKEN
    assert client.config.tls_insecure is True
    assert client.config.default_branch_from_git is False


def test_build_client_of_a_registered_configuration_reads_no_worker_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFRAHUB_API_TOKEN", "worker-environment-token")
    monkeypatch.setenv("INFRAHUB_ADDRESS", "http://worker-environment.invalid")
    settings = {
        "url": "http://infrahub.invalid:8000",
        "token": TOKEN,
        "_infrahub_sync_registered_context": True,
    }

    client = build_client(settings, RUN_BRANCH)

    assert client.config.address == "http://infrahub.invalid:8000"
    assert client.config.api_token == TOKEN
    assert client.config.tls_insecure is False


@pytest.mark.parametrize(("variable", "expected"), [(None, 10), ("7", 7)])
def test_build_client_keeps_the_sdk_resends_after_http_429(
    monkeypatch: pytest.MonkeyPatch, variable: str | None, expected: int
) -> None:
    """The branch review reads `INFRAHUB_RATE_LIMIT_MAX_RETRIES`, else the SDK's 10, as before spec 039."""
    monkeypatch.delenv("INFRAHUB_RATE_LIMIT_MAX_RETRIES", raising=False)
    if variable is not None:
        monkeypatch.setenv("INFRAHUB_RATE_LIMIT_MAX_RETRIES", variable)
    settings = {"url": "http://infrahub.invalid:8000", "token": TOKEN, "_infrahub_sync_registered_context": True}

    client = build_client(settings, RUN_BRANCH)

    assert client.config.rate_limit_max_retries == expected


def test_build_client_without_a_token_is_a_missing_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INFRAHUB_API_TOKEN", raising=False)
    settings = {"url": "http://infrahub.invalid:8000", "_infrahub_sync_registered_context": True}

    with pytest.raises(CredentialConfigurationError) as caught:
        build_client(settings, RUN_BRANCH)

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == "credential_missing"


# --- The default branch of the destination ---------------------------------------------------


def test_default_branch_main_passes_and_is_read_on_main() -> None:
    client = FakeInfrahub(handlers={"SyncBranchList": _branches("main", "other")})

    check_default_branch_is_main(_sdk(client))

    assert [(call.operation, call.branch) for call in client.calls] == [("SyncBranchList", "main")]


def test_default_branch_other_than_main_fails_with_its_own_class() -> None:
    client = FakeInfrahub(handlers={"SyncBranchList": _branches("main", "trunk", default="trunk")})

    with pytest.raises(DestinationDefaultBranchNotMainError) as caught:
        check_default_branch_is_main(_sdk(client))

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == "destination_default_branch_not_main"
    _assert_no_infrahub_text(caught.value)


def test_destination_without_a_main_branch_fails_with_the_same_class() -> None:
    # Infrahub answers 404 to a request sent to a branch that does not exist.
    client = FakeInfrahub(handlers={"SyncBranchList": _raise(URLNotFoundError(url=f"http://x/graphql/main?{TOKEN}"))})

    with pytest.raises(DestinationDefaultBranchNotMainError) as caught:
        check_default_branch_is_main(_sdk(client))

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == "destination_default_branch_not_main"
    _assert_no_infrahub_text(caught.value)


def test_default_branch_check_that_cannot_reach_infrahub_is_a_transport_failure() -> None:
    client = FakeInfrahub(handlers={"SyncBranchList": _raise(ServerNotReachableError(address="http://x"))})

    with pytest.raises(ServerNotReachableError) as caught:
        check_default_branch_is_main(_sdk(client))

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == "system_unreachable"


# --- Create a branch -------------------------------------------------------------------------


def test_create_branch_sends_the_mutation_to_main() -> None:
    client = FakeInfrahub(handlers={"SyncBranchCreate": lambda _v: {"BranchCreate": {"ok": True}}})

    create_branch(_sdk(client), RUN_BRANCH)

    assert [(call.operation, call.branch, call.variables) for call in client.calls] == [
        ("SyncBranchCreate", "main", {"name": RUN_BRANCH}),
    ]


def test_create_branch_that_exists_counts_as_created() -> None:
    client = FakeInfrahub(
        handlers={"SyncBranchCreate": _raise(_graphql_error()), "SyncBranchList": _branches("main", RUN_BRANCH)}
    )

    create_branch(_sdk(client), RUN_BRANCH)

    assert client.operations() == ["SyncBranchCreate", "SyncBranchList"]
    assert all(call.branch == "main" for call in client.calls)


def test_create_branch_refused_maps_to_its_class() -> None:
    client = FakeInfrahub(handlers={"SyncBranchCreate": _raise(_graphql_error()), "SyncBranchList": _branches("main")})

    with pytest.raises(BranchCreateFailedError) as caught:
        create_branch(_sdk(client), RUN_BRANCH)

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == "branch_create_failed"
    _assert_no_infrahub_text(caught.value)


@pytest.mark.parametrize("answer", [{"BranchCreate": {"ok": False}}, {"BranchCreate": None}, {}], ids=str)
def test_create_branch_answered_without_ok_and_no_branch_maps_to_its_class(answer: dict[str, Any]) -> None:
    client = FakeInfrahub(handlers={"SyncBranchCreate": lambda _v: answer, "SyncBranchList": _branches("main")})

    with pytest.raises(BranchCreateFailedError):
        create_branch(_sdk(client), RUN_BRANCH)

    assert client.operations() == ["SyncBranchCreate", "SyncBranchList"]


def test_create_branch_answered_without_ok_counts_as_created_when_the_branch_exists() -> None:
    client = FakeInfrahub(
        handlers={
            "SyncBranchCreate": lambda _v: {"BranchCreate": {"ok": False}},
            "SyncBranchList": _branches("main", RUN_BRANCH),
        }
    )

    create_branch(_sdk(client), RUN_BRANCH)

    assert client.operations() == ["SyncBranchCreate", "SyncBranchList"]


@pytest.mark.parametrize(
    ("operation", "mutation", "call", "error"),
    [
        ("SyncBranchCreate", "BranchCreate", create_branch, BranchCreateFailedError),
        ("SyncBranchDelete", "BranchDelete", delete_branch, BranchDeleteFailedError),
    ],
    ids=["create", "delete"],
)
def test_a_branch_list_that_cannot_be_reached_after_a_refused_mutation_stays_the_cause(
    operation: str, mutation: str, call: Callable[..., None], error: type[Exception]
) -> None:
    unreachable = ServerNotReachableError(address="http://x")
    client = FakeInfrahub(
        handlers={operation: lambda _v: {mutation: {"ok": False}}, "SyncBranchList": _raise(unreachable)}
    )

    with pytest.raises(error) as caught:
        call(_sdk(client), RUN_BRANCH)

    assert caught.value.__cause__ is unreachable


# --- Delete a branch -------------------------------------------------------------------------


def test_delete_branch_sends_the_mutation_to_main() -> None:
    client = FakeInfrahub(handlers={"SyncBranchDelete": _ok("BranchDelete")})

    delete_branch(_sdk(client), RUN_BRANCH)

    assert [(call.operation, call.branch, call.variables) for call in client.calls] == [
        ("SyncBranchDelete", "main", {"name": RUN_BRANCH}),
    ]


def test_delete_branch_that_is_missing_counts_as_deleted() -> None:
    client = FakeInfrahub(handlers={"SyncBranchDelete": _raise(_graphql_error()), "SyncBranchList": _branches("main")})

    delete_branch(_sdk(client), RUN_BRANCH)

    assert client.operations() == ["SyncBranchDelete", "SyncBranchList"]


def test_delete_branch_refused_maps_to_its_class() -> None:
    client = FakeInfrahub(
        handlers={"SyncBranchDelete": _raise(_graphql_error()), "SyncBranchList": _branches("main", RUN_BRANCH)}
    )

    with pytest.raises(BranchDeleteFailedError) as caught:
        delete_branch(_sdk(client), RUN_BRANCH)

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == "branch_delete_failed"
    _assert_no_infrahub_text(caught.value)


def test_delete_branch_answered_without_ok_and_the_branch_still_there_maps_to_its_class() -> None:
    client = FakeInfrahub(
        handlers={
            "SyncBranchDelete": lambda _v: {"BranchDelete": {"ok": False}},
            "SyncBranchList": _branches("main", RUN_BRANCH),
        }
    )

    with pytest.raises(BranchDeleteFailedError):
        delete_branch(_sdk(client), RUN_BRANCH)


# --- Open a proposed change ------------------------------------------------------------------


def test_open_proposed_change_targets_main_from_the_run_branch() -> None:
    def created(_variables: dict[str, Any]) -> dict[str, Any]:
        return {"CoreProposedChangeCreate": {"ok": True, "object": {"id": PROPOSED_CHANGE_ID}}}

    client = FakeInfrahub(handlers={"SyncProposedChangeCreate": created})

    identifier = open_proposed_change(
        _sdk(client), branch=RUN_BRANCH, title="Scheduled sync nightly 2026-11-18T02:00:00Z", description="run r-1"
    )

    assert identifier == PROPOSED_CHANGE_ID
    [call] = client.calls
    assert call.branch == RUN_BRANCH
    assert call.variables == {
        "name": "Scheduled sync nightly 2026-11-18T02:00:00Z",
        "description": "run r-1",
        "source_branch": RUN_BRANCH,
        "destination_branch": "main",
    }


def test_open_proposed_change_refused_maps_to_its_class() -> None:
    client = FakeInfrahub(handlers={"SyncProposedChangeCreate": _raise(_graphql_error())})

    with pytest.raises(ProposedChangeOpenFailedError) as caught:
        open_proposed_change(_sdk(client), branch=RUN_BRANCH, title="t", description="d")

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == "proposed_change_open_failed"
    _assert_no_infrahub_text(caught.value)


@pytest.mark.parametrize(
    "answer",
    [
        {"CoreProposedChangeCreate": {"ok": True, "object": None}},
        {"CoreProposedChangeCreate": {"ok": False, "object": {"id": PROPOSED_CHANGE_ID}}},
        {"CoreProposedChangeCreate": None},
    ],
    ids=["no-identifier", "not-ok", "no-payload"],
)
def test_open_proposed_change_without_an_identifier_fails(answer: dict[str, Any]) -> None:
    client = FakeInfrahub(handlers={"SyncProposedChangeCreate": lambda _v: answer})

    with pytest.raises(ProposedChangeOpenFailedError):
        open_proposed_change(_sdk(client), branch=RUN_BRANCH, title="t", description="d")


# --- Read a proposed change ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "approvers", "expected"),
    [
        ("open", 0, "open"),
        ("open", 1, "approved"),
        ("open", 2, "approved"),
        ("merging", 1, "merging"),
        ("merged", 1, "merged"),
        ("closed", 1, "closed"),
        ("canceled", 0, "canceled"),
    ],
)
def test_read_proposed_change(state: str, approvers: int, expected: str) -> None:
    client = FakeInfrahub(handlers={"SyncProposedChangeRead": _proposed_change(state, approvers)})

    assert read_proposed_change(_sdk(client), PROPOSED_CHANGE_ID) == expected
    [call] = client.calls
    assert call.branch == RUN_BRANCH
    assert call.variables == {"id": PROPOSED_CHANGE_ID}


def test_read_proposed_change_on_a_named_branch() -> None:
    client = FakeInfrahub(handlers={"SyncProposedChangeRead": _proposed_change("open")})

    read_proposed_change(_sdk(client), PROPOSED_CHANGE_ID, branch="main")

    assert client.calls[0].branch == "main"


@pytest.mark.parametrize(
    "handler",
    [
        _raise(_graphql_error()),
        _proposed_change(INFRAHUB_TEXT),
        lambda _v: {},
        lambda _v: {"CoreProposedChange": None},
        lambda _v: {"CoreProposedChange": {"edges": None}},
        lambda _v: {"CoreProposedChange": {}},
        lambda _v: {"CoreProposedChange": {"edges": [None]}},
        lambda _v: {"CoreProposedChange": {"edges": [{"node": {"id": PROPOSED_CHANGE_ID}}]}},
        lambda _v: {"CoreProposedChange": {"edges": [{"node": {"state": {"value": "open"}}}]}},
        lambda _v: {"CoreProposedChange": {"edges": [{"node": {"state": {"value": "open"}, "approved_by": None}}]}},
        lambda _v: {
            "CoreProposedChange": {"edges": [{"node": {"state": {"value": "open"}, "approved_by": {"edges": None}}}]}
        },
    ],
    ids=[
        "refused",
        "unknown-state",
        "no-connection",
        "null-connection",
        "null-edges",
        "no-edges",
        "null-edge",
        "no-state",
        "no-approvers",
        "null-approvers",
        "null-approver-edges",
    ],
)
def test_read_proposed_change_failure_maps_to_its_class(handler: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    client = FakeInfrahub(handlers={"SyncProposedChangeRead": handler})

    with pytest.raises(ProposedChangeReadFailedError) as caught:
        read_proposed_change(_sdk(client), PROPOSED_CHANGE_ID)

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == "proposed_change_read_failed"
    _assert_no_infrahub_text(caught.value)


def test_a_proposed_change_that_does_not_exist_reads_as_missing() -> None:
    """A person can delete a proposed change in Infrahub; the schedule must not fail every later start for it."""
    client = FakeInfrahub(handlers={"SyncProposedChangeRead": lambda _v: {"CoreProposedChange": {"edges": []}}})

    assert read_proposed_change(_sdk(client), PROPOSED_CHANGE_ID) == "missing"


def test_close_of_a_proposed_change_that_does_not_exist_is_done_and_sends_no_update() -> None:
    client = FakeInfrahub(handlers={"SyncProposedChangeRead": lambda _v: {"CoreProposedChange": {"edges": []}}})

    result = close_proposed_change(_sdk(client), PROPOSED_CHANGE_ID, "replaced")

    assert (result.state, result.closed_now, result.done) == ("missing", False, True)
    assert [call.operation for call in client.calls] == ["SyncProposedChangeRead"]


@pytest.mark.parametrize("answer", [{}, {"Branch": None}, {"Branch": [{"is_default": True}]}], ids=str)
def test_a_branch_list_that_infrahub_answers_out_of_shape_maps_to_its_class(answer: dict[str, Any]) -> None:
    client = FakeInfrahub(handlers={"SyncBranchList": lambda _v: answer})

    with pytest.raises(BranchListFailedError) as caught:
        check_default_branch_is_main(_sdk(client))

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == "branch_list_failed"


def test_a_create_whose_branch_list_is_out_of_shape_maps_to_the_create_class() -> None:
    client = FakeInfrahub(handlers={"SyncBranchCreate": _raise(_graphql_error()), "SyncBranchList": lambda _v: {}})

    with pytest.raises(BranchCreateFailedError):
        create_branch(_sdk(client), RUN_BRANCH)


# --- Close a proposed change -----------------------------------------------------------------


@pytest.mark.parametrize("version", INFRAHUB_VERSIONS)
def test_close_open_proposed_change_comments_then_closes(version: InfrahubVersion) -> None:
    client = FakeInfrahub(
        version=version,
        handlers={
            "SyncProposedChangeRead": _proposed_change("open"),
            "SyncChangeCommentCreate": _ok("CoreChangeCommentCreate"),
            "SyncProposedChangeClose": _ok("CoreProposedChangeUpdate"),
        },
    )

    result = close_proposed_change(_sdk(client), PROPOSED_CHANGE_ID, "Replaced by pc-2 (run r-2)")

    assert result == CloseResult(state="open", closed_now=True)
    assert result.done
    assert not result.left_in_place
    assert [(call.operation, call.variables) for call in client.calls] == [
        ("SyncProposedChangeRead", {"id": PROPOSED_CHANGE_ID}),
        ("RELATIONSHIP_INPUT", {}),
        ("SyncChangeCommentCreate", {"text": "Replaced by pc-2 (run r-2)", "change": PROPOSED_CHANGE_ID}),
        ("SyncProposedChangeClose", {"id": PROPOSED_CHANGE_ID}),
    ]
    assert all(call.branch == RUN_BRANCH for call in client.calls)


@pytest.mark.parametrize(
    ("state", "approvers", "done", "left_in_place"),
    [
        ("closed", 0, True, False),
        ("canceled", 0, True, False),
        ("merged", 0, True, False),
        ("merging", 0, False, True),
        ("open", 1, False, True),
    ],
    ids=["closed", "canceled", "merged", "merging", "approved"],
)
def test_close_acts_only_on_an_open_proposed_change(
    state: str, approvers: int, *, done: bool, left_in_place: bool
) -> None:
    client = FakeInfrahub(handlers={"SyncProposedChangeRead": _proposed_change(state, approvers)})

    result = close_proposed_change(_sdk(client), PROPOSED_CHANGE_ID, "Replaced by pc-2 (run r-2)")

    assert not result.closed_now
    assert result.done is done
    assert result.left_in_place is left_in_place
    assert client.operations() == ["SyncProposedChangeRead"]


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (_raise(_graphql_error()), "proposed_change_close_failed"),
        (_raise(ServerNotReachableError(address=f"http://x?{TOKEN}")), "system_unreachable"),
        (_raise(httpx.DecodingError(INFRAHUB_TEXT)), "proposed_change_close_failed"),
        (lambda _v: {"relationship_input": None}, "proposed_change_close_failed"),
        (
            lambda _v: {
                "relationship_input": {"inputFields": [{"name": "members", "type": {"kind": "SCALAR", "ofType": None}}]}
            },
            "proposed_change_close_failed",
        ),
    ],
    ids=["refused", "unreachable", "http-error", "type-missing", "other-form"],
)
def test_close_without_the_form_of_a_relationship_writes_nothing(
    handler: Callable[[dict[str, Any]], dict[str, Any]], expected: str
) -> None:
    client = FakeInfrahub(
        handlers={
            "SyncProposedChangeRead": _proposed_change("open"),
            "RELATIONSHIP_INPUT": handler,
            "SyncChangeCommentCreate": _ok("CoreChangeCommentCreate"),
            "SyncProposedChangeClose": _ok("CoreProposedChangeUpdate"),
        }
    )

    with pytest.raises(ProposedChangeCloseFailedError) as caught:
        close_proposed_change(_sdk(client), PROPOSED_CHANGE_ID, "Replaced by pc-2 (run r-2)")

    assert client.operations() == ["SyncProposedChangeRead", "RELATIONSHIP_INPUT"]
    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == expected
    _assert_no_infrahub_text(caught.value)


@pytest.mark.parametrize("failing", ["SyncProposedChangeRead", "SyncChangeCommentCreate", "SyncProposedChangeClose"])
def test_close_failure_maps_to_its_class(failing: str) -> None:
    handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
        "SyncProposedChangeRead": _proposed_change("open"),
        "SyncChangeCommentCreate": _ok("CoreChangeCommentCreate"),
        "SyncProposedChangeClose": _ok("CoreProposedChangeUpdate"),
    }
    handlers[failing] = _raise(_graphql_error())
    client = FakeInfrahub(handlers=handlers)

    with pytest.raises(ProposedChangeCloseFailedError) as caught:
        close_proposed_change(_sdk(client), PROPOSED_CHANGE_ID, "Replaced by pc-2 (run r-2)")

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == "proposed_change_close_failed"
    _assert_no_infrahub_text(caught.value)


@pytest.mark.parametrize(
    ("operation", "key"),
    [("SyncChangeCommentCreate", "CoreChangeCommentCreate"), ("SyncProposedChangeClose", "CoreProposedChangeUpdate")],
)
def test_close_answered_without_ok_maps_to_its_class(operation: str, key: str) -> None:
    handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
        "SyncProposedChangeRead": _proposed_change("open"),
        "SyncChangeCommentCreate": _ok("CoreChangeCommentCreate"),
        "SyncProposedChangeClose": _ok("CoreProposedChangeUpdate"),
    }
    handlers[operation] = lambda _v: {key: {"ok": False}}
    client = FakeInfrahub(handlers=handlers)

    with pytest.raises(ProposedChangeCloseFailedError):
        close_proposed_change(_sdk(client), PROPOSED_CHANGE_ID, "Replaced by pc-2 (run r-2)")


# --- The documents on each version of Infrahub -----------------------------------------------


def _documents() -> dict[str, str]:
    """Each GraphQL document of the module, by the name of its constant."""
    return {
        name: value
        for name, value in vars(branch_review).items()
        if isinstance(value, str) and _OPERATION.match(value) is not None
    }


@pytest.mark.parametrize("version", INFRAHUB_VERSIONS)
@pytest.mark.parametrize("name", sorted(_documents()))
def test_each_infrahub_version_accepts_the_documents_that_it_receives(name: str, version: InfrahubVersion) -> None:
    refused = refused_document(_documents()[name], version)

    assert (refused is None) is (ONE_VERSION_DOCUMENTS.get(name, version) == version), refused


# --- Transport failures win over the operation's class ---------------------------------------


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ServerNotReachableError(address=f"http://x?{TOKEN}"), "system_unreachable"),
        (ServerNotResponsiveError(url=f"http://x?{TOKEN}", timeout=60), "system_timeout"),
        (AuthenticationError(INFRAHUB_TEXT), "token_rejected"),
        (
            GraphQLError(errors=[{"message": "You do not have one of the following permissions: x"}]),
            "permission_missing",
        ),
    ],
    ids=["unreachable", "timeout", "token", "permission"],
)
def test_transport_failure_of_an_operation_keeps_the_transport_class(error: BaseException, expected: str) -> None:
    client = FakeInfrahub(handlers={"SyncBranchCreate": _raise(error), "SyncBranchList": _raise(error)})

    with pytest.raises(BranchCreateFailedError) as caught:
        create_branch(_sdk(client), RUN_BRANCH)

    assert failure_class(caught.value, declarations=PACKAGED_DECLARATIONS) == expected


def test_every_operation_class_is_a_failure_type() -> None:
    for name in (
        "destination_default_branch_not_main",
        "branch_list_failed",
        "branch_create_failed",
        "branch_delete_failed",
        "proposed_change_open_failed",
        "proposed_change_read_failed",
        "proposed_change_close_failed",
    ):
        assert name in FAILURE_TYPES


def test_failure_record_of_an_operation_names_the_destination_and_a_template() -> None:
    client = FakeInfrahub(handlers={"SyncBranchCreate": _raise(_graphql_error()), "SyncBranchList": _branches("main")})
    with pytest.raises(BranchCreateFailedError) as caught:
        create_branch(_sdk(client), RUN_BRANCH)

    record = failure_record("sync", caught.value, declarations=PACKAGED_DECLARATIONS)

    assert record["failure_type"] == "branch_create_failed"
    assert record["system"] == {"role": "destination", "adapter": "infrahub"}
    assert record["cause"]
    assert record["next_action"]
    assert record["infrahub_message"] is None


def test_module_exposes_no_infrahub_text_in_its_fixed_messages() -> None:
    for error_class in (
        DestinationDefaultBranchNotMainError,
        BranchListFailedError,
        BranchCreateFailedError,
        BranchDeleteFailedError,
        ProposedChangeOpenFailedError,
        ProposedChangeReadFailedError,
        ProposedChangeCloseFailedError,
    ):
        assert issubclass(error_class, branch_review.BranchReviewError)
        assert str(error_class()) == error_class.message
