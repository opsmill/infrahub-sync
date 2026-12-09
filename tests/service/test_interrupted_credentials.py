"""The stored credential changes that stop in the middle, then are sent again with the same key (spec 037, US2).

One case for each stop point of ``quickstart.md`` section 1, for each change: create, set the value,
describe and delete. A stop is a ``ProcessStop`` raised from a patched call: it passes every
``except Exception`` of the service, as the end of the process does, so no handler releases the receipt.
The request is sent inside ``killed_process``, because a killed process runs no ``finally`` either.

The projection reads the real time for a claim, so a case cannot move a clock past the reclaim age. The
cases that retry after the reclaim age build the store with a reclaim age of zero; the case of a request
in progress keeps the default age of 15 minutes.

A retry of a value change leaves one new revision, not two. No answer, error, receipt, row, event or log
line holds a value (FR-010). A check compares with ``in`` and asserts the boolean, so a failed check
prints no value.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.product_store import MutationReceipt, ProductProjection
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore
from infrahub_sync.service import credential_actions
from infrahub_sync.service.events import (
    CREDENTIAL_CREATED,
    CREDENTIAL_DELETED,
    CREDENTIAL_UPDATED,
    CREDENTIAL_VALUE_CHANGED,
)
from tests.helpers.stored_credentials import TEST_ENCRYPTION_KEY, create_stored_credential, decrypt_stored_credential
from tests.product_store.receipt_helpers import ProcessStop, killed_process, lookup_before_the_commit
from tests.service.account_api import AccountApi, build_account_api
from tests.service.adapter_access_api import admin_headers, store_dump

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from httpx import Response

_NAME = "netbox-token"
# Test values only; they reach no system.
_FIRST_VALUE = "credential-marker-first-3d7a0c2e9b"
_NEW_VALUE = "credential-marker-new-8f1b6e4d2a"
_MARKERS = (_FIRST_VALUE, _NEW_VALUE)
_DESCRIPTION = "the token of the NetBox source"
_KEY = "credential-interrupted"


@dataclass(frozen=True)
class _Operation:
    """One change of a stored credential: how to prepare it, send it and check that it was made once."""

    name: str
    method: str
    event_type: str
    status: int
    prepare: Callable[[AccountApi], None]
    send: Callable[[AccountApi], Response]
    made: Callable[[AccountApi], bool]


def _nothing(_api: AccountApi) -> None:
    return None


def _create_first(api: AccountApi) -> None:
    create_stored_credential(api.store, _NAME, {"token": _FIRST_VALUE})


def _send_create(api: AccountApi) -> Response:
    body = {"name": _NAME, "token": _NEW_VALUE}
    return api.client.post("/credentials", headers=admin_headers(_KEY), json=body)


def _send_set_value(api: AccountApi) -> Response:
    return api.client.put(f"/credentials/{_NAME}/value", headers=admin_headers(_KEY), json={"token": _NEW_VALUE})


def _send_describe(api: AccountApi) -> Response:
    return api.client.patch(f"/credentials/{_NAME}", headers=admin_headers(_KEY), json={"description": _DESCRIPTION})


def _send_delete(api: AccountApi) -> Response:
    return api.client.delete(f"/credentials/{_NAME}", headers=admin_headers(_KEY))


def _created(api: AccountApi) -> bool:
    found = api.store.lookup_stored_credential(_NAME)
    return found is not None and found.current_revision == 1


def _one_new_revision(api: AccountApi) -> bool:
    """The value changed once: revision 2 holds the new value and no revision 3 exists."""
    found = api.store.lookup_stored_credential(_NAME)
    if found is None or found.current_revision != 2:
        return False
    if api.store.lookup_stored_credential_revision(found.credential_id, 3) is not None:
        return False
    return decrypt_stored_credential(api.store, _NAME) == {"token": _NEW_VALUE}


def _described(api: AccountApi) -> bool:
    found = api.store.lookup_stored_credential(_NAME)
    return found is not None and (found.description, found.current_revision) == (_DESCRIPTION, 1)


def _deleted(api: AccountApi) -> bool:
    return api.store.lookup_stored_credential(_NAME) is None


_OPERATIONS = (
    _Operation("create", "create_stored_credential", CREDENTIAL_CREATED, 201, _nothing, _send_create, _created),
    _Operation(
        "set-value",
        "change_stored_credential_value",
        CREDENTIAL_VALUE_CHANGED,
        200,
        _create_first,
        _send_set_value,
        _one_new_revision,
    ),
    _Operation(
        "describe",
        "set_stored_credential_description",
        CREDENTIAL_UPDATED,
        200,
        _create_first,
        _send_describe,
        _described,
    ),
    _Operation("delete", "delete_stored_credential", CREDENTIAL_DELETED, 204, _create_first, _send_delete, _deleted),
)


@pytest.fixture(name="operation", params=_OPERATIONS, ids=[operation.name for operation in _OPERATIONS])
def _operation(request: pytest.FixtureRequest) -> _Operation:
    return request.param


def _api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, reclaim_age: timedelta | None) -> AccountApi:
    """Return the API over a SQLite store, with ``reclaim_age`` or the default reclaim age."""
    root = tmp_path.resolve()
    records = (
        SQLiteRunStore(root / "product-records.sqlite3")
        if reclaim_age is None
        else SQLiteRunStore(root / "product-records.sqlite3", receipt_reclaim_age=reclaim_age)
    )
    projection = ProductProjection(records, FileArtifactStore(root / "artifacts"))
    return build_account_api(tmp_path, monkeypatch, credential_key=TEST_ENCRYPTION_KEY, projection=projection)


class _Receipts:
    """Records the receipt that the change reserved, to read its state after a stop."""

    def __init__(self, api: AccountApi, monkeypatch: pytest.MonkeyPatch) -> None:
        self._api = api
        self.reserved: MutationReceipt | None = None
        reserve = api.store.reserve_mutation

        def recording_reserve(receipt: MutationReceipt, **arguments: Any) -> tuple[MutationReceipt, bool]:  # noqa: ANN401
            stored, created = reserve(receipt, **arguments)
            self.reserved = stored
            return stored, created

        monkeypatch.setattr(api.store, "reserve_mutation", recording_reserve)

    def current(self) -> MutationReceipt:
        """Return the receipt as the store holds it now."""
        assert self.reserved is not None
        found = self._api.store.lookup_mutation(self.reserved.actor, self.reserved.key_digest).value
        assert found is not None
        return found


def _events(api: AccountApi, operation: _Operation) -> int:
    return sum(1 for event in api.events() if event.event_type == operation.event_type)


def _stop(*_arguments: Any, **_keywords: Any) -> Any:  # noqa: ANN401
    raise ProcessStop


def _holds_a_value(text: str) -> bool:
    """Return whether the text holds a marker value; the caller asserts the boolean."""
    return any(marker in text for marker in _MARKERS)


def _assert_answered(response: Response, operation: _Operation) -> None:
    assert response.status_code == operation.status, response.text
    if operation.status != 204:
        assert response.json()["name"] == _NAME


def _assert_no_value(api: AccountApi, tmp_path: Path, caplog: pytest.LogCaptureFixture, *responses: Response) -> None:
    """No answer, error, receipt, row, event or log line holds a value (FR-010)."""
    leaked = [
        *(_holds_a_value(response.text) for response in responses),
        _holds_a_value(store_dump(tmp_path.resolve())),
        _holds_a_value(caplog.text),
        *(_holds_a_value(event.model_dump_json()) for event in api.events()),
    ]
    assert not any(leaked)


def test_interrupted_credential_change_after_the_commit_returns_the_stored_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, operation: _Operation
) -> None:
    """The process stops after the commit, before the HTTP answer: the retry returns the stored answer."""
    caplog.set_level(logging.DEBUG)
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    change = getattr(api.store, operation.method)

    def change_then_stop(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        change(*arguments, **keywords)
        raise ProcessStop

    monkeypatch.setattr(api.store, operation.method, change_then_stop)
    with killed_process(api.store), pytest.raises(ProcessStop):
        operation.send(api)
    monkeypatch.setattr(api.store, operation.method, change)
    assert receipts.current().state == "accepted"
    assert receipts.current().response_status == operation.status

    retry = operation.send(api)

    _assert_answered(retry, operation)
    assert operation.made(api)
    assert _events(api, operation) == 1
    _assert_no_value(api, tmp_path, caplog, retry)


def test_retry_that_finds_the_credential_change_accepted_only_at_the_reservation_returns_the_stored_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, operation: _Operation
) -> None:
    """The first attempt commits between the retry's lookup and its reservation: the retry replays, not 409."""
    caplog.set_level(logging.DEBUG)
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    first = operation.send(api)
    _assert_answered(first, operation)
    stored = receipts.current()

    with lookup_before_the_commit(api.store) as seen:
        retry = operation.send(api)

    assert seen == ["accepted"]
    assert (retry.status_code, retry.content) == (first.status_code, first.content), retry.text
    assert receipts.current() == stored
    assert operation.made(api)
    assert _events(api, operation) == 1
    _assert_no_value(api, tmp_path, caplog, first, retry)


def test_interrupted_credential_change_inside_the_transaction_saves_nothing_and_the_retry_makes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, operation: _Operation
) -> None:
    """The process stops inside the transaction, after the change: nothing is saved, the receipt stays claimed."""
    caplog.set_level(logging.DEBUG)
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    build_event = credential_actions.credential_event

    def stop_at_the_event(event_type: str, **arguments: Any) -> Any:  # noqa: ANN401
        if event_type == operation.event_type:
            raise ProcessStop
        return build_event(event_type, **arguments)

    monkeypatch.setattr(credential_actions, "credential_event", stop_at_the_event)
    with killed_process(api.store), pytest.raises(ProcessStop):
        operation.send(api)
    monkeypatch.setattr(credential_actions, "credential_event", build_event)

    assert not operation.made(api)
    assert _events(api, operation) == 0
    assert receipts.current().state == "processing"

    retry = operation.send(api)

    _assert_answered(retry, operation)
    assert operation.made(api)
    assert _events(api, operation) == 1
    assert receipts.current().state == "accepted"
    _assert_no_value(api, tmp_path, caplog, retry)


def test_interrupted_credential_change_after_the_claim_and_the_retry_makes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """The process stops after the claim, before the change: after the reclaim age the retry runs as a first attempt."""
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    change = getattr(api.store, operation.method)

    monkeypatch.setattr(api.store, operation.method, _stop)
    with killed_process(api.store), pytest.raises(ProcessStop):
        operation.send(api)
    monkeypatch.setattr(api.store, operation.method, change)
    assert receipts.current().state == "processing"

    retry = operation.send(api)

    _assert_answered(retry, operation)
    assert operation.made(api)
    assert _events(api, operation) == 1


def test_interrupted_credential_change_in_progress_is_refused_before_the_reclaim_age(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """With the default reclaim age, a retry right after a stop finds the request in progress."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    operation.prepare(api)
    change = getattr(api.store, operation.method)

    monkeypatch.setattr(api.store, operation.method, _stop)
    with killed_process(api.store), pytest.raises(ProcessStop):
        operation.send(api)
    monkeypatch.setattr(api.store, operation.method, change)

    retry = operation.send(api)

    assert retry.status_code == 409, retry.text
    assert retry.json()["error"]["code"] == "idempotency-in-progress"
    assert not operation.made(api)


def test_interrupted_credential_change_with_a_late_commit_after_a_reclaim_is_refused_and_keeps_the_second_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, operation: _Operation
) -> None:
    """A first attempt is reclaimed before its transaction: its commit fails, and the second claim stays."""
    caplog.set_level(logging.DEBUG)
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    change = getattr(api.store, operation.method)
    second_claims: list[str | None] = []

    def reclaim_then_change(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        assert receipts.reserved is not None
        second_claims.append(api.store.claim_mutation(receipts.reserved.receipt_id))
        return change(*arguments, **keywords)

    monkeypatch.setattr(api.store, operation.method, reclaim_then_change)

    late = operation.send(api)

    assert late.status_code == 409, late.text
    error = late.json()["error"]
    assert error["code"] == "idempotency-in-progress"
    assert receipts.reserved is not None
    assert error["mutation_id"] == receipts.reserved.receipt_id
    (second_claim,) = second_claims
    assert second_claim is not None
    current = receipts.current()
    assert (current.state, current.updated_at.isoformat(timespec="microseconds")) == ("processing", second_claim)
    assert not operation.made(api)
    assert _events(api, operation) == 0

    monkeypatch.setattr(api.store, operation.method, change)
    retry = operation.send(api)

    _assert_answered(retry, operation)
    assert operation.made(api)
    assert _events(api, operation) == 1
    _assert_no_value(api, tmp_path, caplog, late, retry)


class _Stopped(BaseException):
    """Stands in for a stop that is not an `Exception` and not a kill, such as a cancellation."""


def _stopped(*_arguments: Any, **_keywords: Any) -> Any:  # noqa: ANN401
    raise _Stopped


def test_stopped_credential_change_releases_its_receipt_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """A stop that is not an `Exception` releases the receipt: the retry runs before the reclaim age (FR-003)."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    change = getattr(api.store, operation.method)

    monkeypatch.setattr(api.store, operation.method, _stopped)
    with pytest.raises(_Stopped):
        operation.send(api)
    monkeypatch.setattr(api.store, operation.method, change)
    assert receipts.current().state == "reserved"

    retry = operation.send(api)

    _assert_answered(retry, operation)
    assert operation.made(api)
    assert _events(api, operation) == 1
