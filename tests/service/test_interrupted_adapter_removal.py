"""The removal of an adapter version that stops in the middle, then is sent again with the same key (spec 037, US1).

One case for each stop point of ``quickstart.md`` section 1. A stop is a ``ProcessStop`` raised from a
patched call: it passes every ``except Exception`` of the service, as the end of the process does, so
no handler releases the receipt. The request is sent inside ``killed_process``, because a killed
process runs no ``finally`` either.

The projection reads the real time for a claim, so a case cannot move a clock past the reclaim age. The
cases that retry after the reclaim age build the store with a reclaim age of zero; the case of a request
in progress keeps the default age of 15 minutes.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.product_store import MutationReceipt, ProductProjection
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore
from infrahub_sync.service import adapter_removal
from infrahub_sync.service.events import ADAPTER_REMOVED
from tests.product_store.receipt_helpers import ProcessStop, killed_process, lookup_before_the_commit
from tests.product_store.sample_adapters import SAMPLE, register_adapter_file
from tests.service.account_api import AccountApi, build_account_api

if TYPE_CHECKING:
    from pathlib import Path

    from httpx import Response

_KEY = "adapter-remove-interrupted"


def _api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, reclaim_age: timedelta | None) -> AccountApi:
    """Return the API over a SQLite store, with ``reclaim_age`` or the default reclaim age."""
    root = tmp_path.resolve()
    records = (
        SQLiteRunStore(root / "product-records.sqlite3")
        if reclaim_age is None
        else SQLiteRunStore(root / "product-records.sqlite3", receipt_reclaim_age=reclaim_age)
    )
    projection = ProductProjection(records, FileArtifactStore(root / "artifacts"))
    return build_account_api(tmp_path, monkeypatch, projection=projection)


@pytest.fixture(name="api")
def _reclaiming_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample_adapter_files: dict[str, Path]
) -> AccountApi:
    """The API whose store reclaims a receipt at once, with the version ``1.0.0`` registered and not active."""
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    register_adapter_file(api.store, sample_adapter_files["1.0.0"])
    return api


class _Receipts:
    """Records the receipt that the removal reserved, to read its state after a stop."""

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


def _remove(api: AccountApi) -> Response:
    headers = {**api.token_headers("root"), "Idempotency-Key": _KEY}
    return api.client.delete(f"/adapters/{SAMPLE}/versions/1.0.0", headers=headers)


def _state(api: AccountApi) -> str:
    found = api.store.read_adapter_version(SAMPLE, "1.0.0")
    assert found is not None
    return found.state


def _removal_events(api: AccountApi) -> int:
    return sum(1 for event in api.events() if event.event_type == ADAPTER_REMOVED)


def test_interrupted_removal_after_the_commit_returns_the_stored_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample_adapter_files: dict[str, Path]
) -> None:
    """The process stops after the commit, before the HTTP answer: the retry returns the stored answer.

    The default reclaim age keeps the receipt from being claimed again: the answer comes from the receipt.
    """
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    register_adapter_file(api.store, sample_adapter_files["1.0.0"])
    receipts = _Receipts(api, monkeypatch)
    remove = api.store.remove_adapter_version

    def remove_then_stop(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        remove(*arguments, **keywords)
        raise ProcessStop

    monkeypatch.setattr(api.store, "remove_adapter_version", remove_then_stop)
    with killed_process(api.store), pytest.raises(ProcessStop):
        _remove(api)
    monkeypatch.setattr(api.store, "remove_adapter_version", remove)
    assert receipts.current().state == "accepted"

    retry = _remove(api)

    assert retry.status_code == 200, retry.text
    assert (retry.json()["state"], retry.json()["active"]) == ("removed", False)
    assert _state(api) == "removed"
    assert _removal_events(api) == 1


def test_retry_that_finds_the_removal_accepted_only_at_the_reservation_returns_the_stored_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample_adapter_files: dict[str, Path]
) -> None:
    """The first attempt commits between the retry's lookup and its reservation: the retry replays, not 409."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    register_adapter_file(api.store, sample_adapter_files["1.0.0"])
    receipts = _Receipts(api, monkeypatch)
    first = _remove(api)
    assert first.status_code == 200, first.text
    stored = receipts.current()

    with lookup_before_the_commit(api.store) as seen:
        retry = _remove(api)

    assert seen == ["accepted"]
    assert (retry.status_code, retry.json()) == (first.status_code, first.json()), retry.text
    assert receipts.current() == stored
    assert _state(api) == "removed"
    assert _removal_events(api) == 1


def test_interrupted_removal_inside_the_transaction_saves_nothing_and_the_retry_removes_the_version(
    api: AccountApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process stops inside the transaction, after the change: nothing is saved, the receipt stays claimed."""
    receipts = _Receipts(api, monkeypatch)
    stored_source = api.store.read_stored_source(SAMPLE, "1.0.0")
    build_event = adapter_removal.adapter_event

    def stop_at_the_removed_event(event_type: str, **arguments: Any) -> Any:  # noqa: ANN401
        if event_type == ADAPTER_REMOVED:
            raise ProcessStop
        return build_event(event_type, **arguments)

    monkeypatch.setattr(adapter_removal, "adapter_event", stop_at_the_removed_event)
    with killed_process(api.store), pytest.raises(ProcessStop):
        _remove(api)
    monkeypatch.setattr(adapter_removal, "adapter_event", build_event)

    assert _state(api) == "registered"
    assert api.store.read_stored_source(SAMPLE, "1.0.0") == stored_source
    assert _removal_events(api) == 0
    assert receipts.current().state == "processing"

    retry = _remove(api)

    assert retry.status_code == 200, retry.text
    assert retry.json()["state"] == "removed"
    assert _state(api) == "removed"
    assert _removal_events(api) == 1
    assert receipts.current().state == "accepted"


def test_interrupted_removal_after_the_claim_and_the_retry_removes_the_version(
    api: AccountApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process stops after the claim, before the change: after the reclaim age the retry runs as a first attempt."""
    receipts = _Receipts(api, monkeypatch)
    remove = api.store.remove_adapter_version

    def stop(*_arguments: Any, **_keywords: Any) -> Any:  # noqa: ANN401
        raise ProcessStop

    monkeypatch.setattr(api.store, "remove_adapter_version", stop)
    with killed_process(api.store), pytest.raises(ProcessStop):
        _remove(api)
    monkeypatch.setattr(api.store, "remove_adapter_version", remove)
    assert receipts.current().state == "processing"

    retry = _remove(api)

    assert retry.status_code == 200, retry.text
    assert retry.json()["state"] == "removed"
    assert _removal_events(api) == 1


def test_interrupted_removal_in_progress_is_refused_before_the_reclaim_age(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample_adapter_files: dict[str, Path]
) -> None:
    """With the default reclaim age, a retry right after a stop finds the request in progress."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    register_adapter_file(api.store, sample_adapter_files["1.0.0"])
    remove = api.store.remove_adapter_version

    def stop(*_arguments: Any, **_keywords: Any) -> Any:  # noqa: ANN401
        raise ProcessStop

    monkeypatch.setattr(api.store, "remove_adapter_version", stop)
    with killed_process(api.store), pytest.raises(ProcessStop):
        _remove(api)
    monkeypatch.setattr(api.store, "remove_adapter_version", remove)

    retry = _remove(api)

    assert retry.status_code == 409, retry.text
    assert retry.json()["error"]["code"] == "idempotency-in-progress"
    assert _state(api) == "registered"


def test_interrupted_removal_with_a_late_commit_after_a_reclaim_is_refused_and_keeps_the_second_claim(
    api: AccountApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A first attempt is reclaimed before its transaction: its commit fails, and the second claim stays."""
    receipts = _Receipts(api, monkeypatch)
    remove = api.store.remove_adapter_version
    second_claims: list[str | None] = []

    def reclaim_then_remove(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        assert receipts.reserved is not None
        second_claims.append(api.store.claim_mutation(receipts.reserved.receipt_id))
        return remove(*arguments, **keywords)

    monkeypatch.setattr(api.store, "remove_adapter_version", reclaim_then_remove)

    late = _remove(api)

    assert late.status_code == 409, late.text
    error = late.json()["error"]
    assert error["code"] == "idempotency-in-progress"
    assert receipts.reserved is not None
    assert error["mutation_id"] == receipts.reserved.receipt_id
    (second_claim,) = second_claims
    assert second_claim is not None
    current = receipts.current()
    assert (current.state, current.updated_at.isoformat(timespec="microseconds")) == ("processing", second_claim)
    assert _state(api) == "registered"
    assert _removal_events(api) == 0

    monkeypatch.setattr(api.store, "remove_adapter_version", remove)
    retry = _remove(api)

    assert retry.status_code == 200, retry.text
    assert _state(api) == "removed"
    assert _removal_events(api) == 1
