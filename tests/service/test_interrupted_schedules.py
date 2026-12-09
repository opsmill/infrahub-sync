"""A schedule request that stops while it holds its receipt (spec 037, research R5).

A schedule write stores the answer and the accepted event with the change, built from the
written schedule row, so the stored answer says ``prefect_synced`` false. After the match with
Prefect, the service replaces the stored body with the body read after the match. A stop between
the two leaves the first body; a retry with the same key returns it and runs the match again, as
a replay does. A request that finds the schedule already in the state it asks for writes no
schedule and stores its answer with the claim time.

A stop is a ``ProcessStop`` raised from a patched call: it passes every ``except Exception`` of
the service, as the end of the process does. The request is sent inside ``killed_process``,
because a killed process runs no ``finally`` either.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from infrahub_sync.product_store import MutationReceipt, ProductProjection, ScheduleFilters
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore
from infrahub_sync.service import schedules as schedule_module
from infrahub_sync.service.events import (
    SCHEDULE_CHANGED,
    SCHEDULE_CREATED,
    SCHEDULE_DELETED,
    SCHEDULE_PAUSED,
    SCHEDULE_REFUSED,
    SCHEDULE_RESUMED,
    SCHEDULE_TAKEN_OVER,
)
from tests.product_store.receipt_helpers import ProcessStop, killed_process, lookup_before_the_commit
from tests.service.schedule_fixtures import OTHER_TOKEN, OWNER_TOKEN, ScheduleApi, headers, schedule_api

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from httpx import Response

_KEY = "schedule-interrupted"
_CHANGED_CRON = "0 3 * * *"


def _created(api: ScheduleApi) -> str:
    return api.create()["schedule_id"]


def _created_and_paused(api: ScheduleApi) -> str:
    schedule_id = _created(api)
    assert api.post(schedule_id, "pause").status_code == 200
    return schedule_id


def _nothing(_api: ScheduleApi) -> str | None:
    return None


def _action(action: str, token: str = OWNER_TOKEN, **body: object) -> Callable[[ScheduleApi, str | None], Response]:
    def send(api: ScheduleApi, schedule_id: str | None) -> Response:
        return api.client.post(f"/schedules/{schedule_id}/{action}", json=body, headers=headers(token, _KEY))

    return send


def _send_create(api: ScheduleApi, _schedule_id: str | None) -> Response:
    return api.client.post("/schedules", json=api.body(), headers=headers(key=_KEY))


@dataclass(frozen=True)
class _Operation:
    """One schedule request: how to prepare it, send it, and tell that its change is stored."""

    name: str
    event_type: str
    status: int
    store_method: str
    prepare: Callable[[ScheduleApi], str | None]
    send: Callable[[ScheduleApi, str | None], Response]
    made: Callable[[ScheduleApi, str], bool]
    prefect_schedules: int


_OPERATIONS = (
    _Operation(
        "create",
        SCHEDULE_CREATED,
        201,
        "create_schedule",
        _nothing,
        _send_create,
        lambda api, schedule_id: api.projection.lookup_schedule(schedule_id).value is not None,
        1,
    ),
    _Operation(
        "change",
        SCHEDULE_CHANGED,
        200,
        "update_schedule",
        _created,
        _action("change", cron=_CHANGED_CRON),
        lambda api, schedule_id: api.stored(schedule_id).cron == _CHANGED_CRON,
        1,
    ),
    _Operation(
        "pause",
        SCHEDULE_PAUSED,
        200,
        "update_schedule",
        _created,
        _action("pause"),
        lambda api, schedule_id: api.stored(schedule_id).state == "paused",
        1,
    ),
    _Operation(
        "resume",
        SCHEDULE_RESUMED,
        200,
        "update_schedule",
        _created_and_paused,
        _action("resume"),
        lambda api, schedule_id: api.stored(schedule_id).state == "active",
        1,
    ),
    _Operation(
        "delete",
        SCHEDULE_DELETED,
        200,
        "update_schedule",
        _created,
        _action("delete"),
        lambda api, schedule_id: api.stored(schedule_id).state == "deleted",
        0,
    ),
    _Operation(
        "take-over",
        SCHEDULE_TAKEN_OVER,
        200,
        "update_schedule",
        _created,
        _action("take-over", OTHER_TOKEN),
        lambda api, schedule_id: api.get(schedule_id)["owner"] == "other",
        1,
    ),
)

# Requests that find the schedule already in the state they ask for: they write no schedule.
_UNCHANGED = (
    _Operation(
        "pause-paused",
        SCHEDULE_PAUSED,
        200,
        "update_schedule",
        _created_and_paused,
        _action("pause"),
        lambda api, schedule_id: api.stored(schedule_id).state == "paused",
        1,
    ),
    _Operation(
        "resume-active",
        SCHEDULE_RESUMED,
        200,
        "update_schedule",
        _created,
        _action("resume"),
        lambda api, schedule_id: api.stored(schedule_id).state == "active",
        1,
    ),
    _Operation(
        "take-over-own",
        SCHEDULE_TAKEN_OVER,
        200,
        "update_schedule",
        _created,
        _action("take-over"),
        lambda api, schedule_id: api.get(schedule_id)["owner"] == "owner",
        1,
    ),
)


@pytest.fixture(name="operation", params=_OPERATIONS, ids=[operation.name for operation in _OPERATIONS])
def _operation(request: pytest.FixtureRequest) -> _Operation:
    return request.param


@pytest.fixture(name="unchanged", params=_UNCHANGED, ids=[operation.name for operation in _UNCHANGED])
def _unchanged(request: pytest.FixtureRequest) -> _Operation:
    return request.param


def _api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, reclaim_age: timedelta | None) -> ScheduleApi:
    """Return the schedule API over a SQLite store, with ``reclaim_age`` or the default reclaim age."""
    root = tmp_path.resolve()
    records = (
        SQLiteRunStore(root / "product-records.sqlite3")
        if reclaim_age is None
        else SQLiteRunStore(root / "product-records.sqlite3", receipt_reclaim_age=reclaim_age)
    )
    projection = ProductProjection(records, FileArtifactStore(root / "artifacts"))
    return schedule_api(monkeypatch, tmp_path, projection=projection)


class _Receipts:
    """Records the receipt that the request reserved, to read its state after a stop."""

    def __init__(self, api: ScheduleApi, monkeypatch: pytest.MonkeyPatch) -> None:
        self._api = api
        self.reserved: MutationReceipt | None = None
        reserve = api.projection.reserve_mutation

        def recording_reserve(receipt: MutationReceipt, **arguments: Any) -> tuple[MutationReceipt, bool]:  # noqa: ANN401
            stored, created = reserve(receipt, **arguments)
            self.reserved = stored
            return stored, created

        monkeypatch.setattr(api.projection, "reserve_mutation", recording_reserve)

    def current(self) -> MutationReceipt:
        """Return the receipt as the store holds it now."""
        assert self.reserved is not None
        found = self._api.projection.lookup_mutation(self.reserved.actor, self.reserved.key_digest).value
        assert found is not None
        return found

    def schedule_id(self) -> str:
        """Return the schedule that the request names."""
        assert self.reserved is not None
        return self.reserved.resource_id


class _Matches:
    """Counts the runs of the match with Prefect."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.count = 0
        match = schedule_module.match_prefect_schedules

        async def counted(*arguments: Any, **keywords: Any) -> None:  # noqa: ANN401
            self.count += 1
            await match(*arguments, **keywords)

        monkeypatch.setattr(schedule_module, "match_prefect_schedules", counted)


def _events(api: ScheduleApi, operation: _Operation) -> int:
    return sum(1 for event_type in api.event_types() if event_type == operation.event_type)


def _stop(*_arguments: Any, **_keywords: Any) -> Any:  # noqa: ANN401
    raise ProcessStop


def _without_owner(body: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return an answer body without its owner: the receipt names the account by its identifier, the answer by its name."""
    assert body is not None
    return {name: value for name, value in body.items() if name != "owner"}


def _assert_prefect_matches(api: ScheduleApi, operation: _Operation, schedule_id: str) -> None:
    """Prefect holds one schedule for the stored schedule, or none for a deleted one, and the store says it matches."""
    held = [slug for slug in api.orchestration.slugs() if slug == schedule_id]
    assert len(held) == operation.prefect_schedules
    stored = api.stored(schedule_id)
    assert stored.prefect_synced
    if held:
        assert api.orchestration.by_slug(schedule_id).active is (stored.state == "active")


def test_interrupted_schedule_request_before_the_match_matches_and_replaces_the_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """The process stops after the commit, before the match: the retry matches and completes the stored body."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    target = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    match = api.schedules._match

    monkeypatch.setattr(api.schedules, "_match", _stop)
    with killed_process(api.projection), pytest.raises(ProcessStop):
        operation.send(api, target)
    monkeypatch.setattr(api.schedules, "_match", match)
    schedule_id = receipts.schedule_id()
    stored = receipts.current()
    assert (stored.state, stored.response_status) == ("accepted", operation.status)
    assert stored.response_body is not None
    assert stored.response_body["prefect_synced"] is False
    assert operation.made(api, schedule_id)
    assert _events(api, operation) == 1
    matches = _Matches(monkeypatch)

    retry = operation.send(api, target)
    replay = operation.send(api, target)

    assert retry.status_code == operation.status, retry.text
    assert retry.json()["prefect_synced"] is True
    assert _without_owner(receipts.current().response_body) == _without_owner(retry.json())
    assert replay.json() == retry.json()
    assert matches.count == 2
    assert _events(api, operation) == 1
    _assert_prefect_matches(api, operation, schedule_id)


def test_interrupted_schedule_request_before_the_body_replacement_matches_again_and_replaces_the_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """The process stops after the match, before the stored body is replaced: the retry replaces it and returns it."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    target = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    matches = _Matches(monkeypatch)
    replace = api.projection.replace_accepted_response_body

    monkeypatch.setattr(api.projection, "replace_accepted_response_body", _stop)
    with killed_process(api.projection), pytest.raises(ProcessStop):
        operation.send(api, target)
    monkeypatch.setattr(api.projection, "replace_accepted_response_body", replace)
    schedule_id = receipts.schedule_id()
    assert matches.count == 1
    stored = receipts.current()
    assert stored.response_body is not None
    assert stored.response_body["prefect_synced"] is False

    retry = operation.send(api, target)
    replay = operation.send(api, target)

    assert retry.status_code == operation.status, retry.text
    assert retry.json()["prefect_synced"] is True
    assert _without_owner(receipts.current().response_body) == _without_owner(retry.json())
    assert replay.json() == retry.json()
    assert matches.count == 3
    assert _events(api, operation) == 1
    _assert_prefect_matches(api, operation, schedule_id)


def test_interrupted_schedule_request_without_a_stop_replaces_the_body_after_the_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """An uninterrupted request answers the body read after the match, and a replay returns the same body."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    target = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)

    first = operation.send(api, target)
    replay = operation.send(api, target)

    assert first.status_code == operation.status, first.text
    assert first.json()["prefect_synced"] is True
    assert _without_owner(receipts.current().response_body) == _without_owner(first.json())
    assert replay.json() == first.json()
    assert _events(api, operation) == 1


def test_retry_that_finds_the_schedule_request_accepted_only_at_the_reservation_replays_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """The first attempt commits between the retry's lookup and its reservation: the retry replays, not 409.

    The retry takes the path of a replay: it runs the match with Prefect once and returns the stored answer.
    """
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    target = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    first = operation.send(api, target)
    assert first.status_code == operation.status, first.text
    stored = receipts.current()
    matches = _Matches(monkeypatch)

    with lookup_before_the_commit(api.projection) as seen:
        retry = operation.send(api, target)

    assert seen == ["accepted"]
    assert (retry.status_code, retry.json()) == (first.status_code, first.json()), retry.text
    assert receipts.current() == stored
    assert matches.count == 1
    assert _events(api, operation) == 1
    _assert_prefect_matches(api, operation, receipts.schedule_id())


def test_a_retry_after_a_later_change_returns_the_stored_body_and_not_the_later_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A create answered 503, then paused by another request: the retry of the create answers the created schedule."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    receipts = _Receipts(api, monkeypatch)
    api.orchestration.unavailable = True

    first = _send_create(api, None)

    assert first.status_code == 503, first.text
    schedule_id = receipts.schedule_id()
    created = receipts.current()
    assert created.response_body is not None
    assert (created.response_body["state"], created.response_body["prefect_synced"]) == ("active", False)
    api.orchestration.unavailable = False
    assert api.post(schedule_id, "pause").status_code == 200

    retry = _send_create(api, None)

    assert retry.status_code == 201, retry.text
    assert retry.json()["state"] == "active"
    kept = api.projection.lookup_mutation(created.actor, created.key_digest).value
    assert kept is not None
    assert kept.response_body == created.response_body
    assert api.stored(schedule_id).state == "paused"


def test_interrupted_schedule_request_inside_the_transaction_saves_nothing_and_the_retry_makes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """The process stops inside the transaction, as the answer is built: nothing is saved, the receipt stays claimed."""
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    target = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    before = _events(api, operation)
    build = api.schedules._written_resource

    monkeypatch.setattr(api.schedules, "_written_resource", _stop)
    with killed_process(api.projection), pytest.raises(ProcessStop):
        operation.send(api, target)
    monkeypatch.setattr(api.schedules, "_written_resource", build)
    assert receipts.current().state == "processing"
    schedule_id = target or ""
    if target is not None:
        assert not operation.made(api, target)
    else:
        assert not api.projection.list_schedules(ScheduleFilters()).items
    assert _events(api, operation) == before

    retry = operation.send(api, target)

    assert retry.status_code == operation.status, retry.text
    schedule_id = schedule_id or retry.json()["schedule_id"]
    assert operation.made(api, schedule_id)
    assert _events(api, operation) == before + 1
    assert receipts.current().state == "accepted"
    _assert_prefect_matches(api, operation, schedule_id)


def test_interrupted_schedule_request_after_the_claim_and_the_retry_makes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """The process stops after the claim, before the write: after the reclaim age the retry runs as a first attempt."""
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    target = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    write = getattr(api.projection, operation.store_method)
    before = _events(api, operation)

    monkeypatch.setattr(api.projection, operation.store_method, _stop)
    with killed_process(api.projection), pytest.raises(ProcessStop):
        operation.send(api, target)
    monkeypatch.setattr(api.projection, operation.store_method, write)
    assert receipts.current().state == "processing"

    retry = operation.send(api, target)

    assert retry.status_code == operation.status, retry.text
    schedule_id = receipts.schedule_id()
    assert operation.made(api, schedule_id)
    assert _events(api, operation) == before + 1
    _assert_prefect_matches(api, operation, schedule_id)


def test_interrupted_schedule_request_in_progress_is_refused_before_the_reclaim_age(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """With the default reclaim age, a retry right after a stop finds the request in progress."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    target = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    write = getattr(api.projection, operation.store_method)

    monkeypatch.setattr(api.projection, operation.store_method, _stop)
    with killed_process(api.projection), pytest.raises(ProcessStop):
        operation.send(api, target)
    monkeypatch.setattr(api.projection, operation.store_method, write)

    retry = operation.send(api, target)

    assert retry.status_code == 409, retry.text
    error = retry.json()["error"]
    assert error["code"] == "idempotency-in-progress"
    assert receipts.reserved is not None
    assert error["mutation_id"] == receipts.reserved.receipt_id


def test_interrupted_schedule_request_with_a_late_commit_after_a_reclaim_is_refused_and_keeps_the_second_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """A first attempt is reclaimed before its transaction: its write fails, and the second claim stays."""
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    target = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    write = getattr(api.projection, operation.store_method)
    before = _events(api, operation)
    second_claims: list[str | None] = []

    def reclaim_then_write(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        assert receipts.reserved is not None
        second_claims.append(api.projection.claim_mutation(receipts.reserved.receipt_id))
        return write(*arguments, **keywords)

    monkeypatch.setattr(api.projection, operation.store_method, reclaim_then_write)

    late = operation.send(api, target)

    assert late.status_code == 409, late.text
    error = late.json()["error"]
    assert error["code"] == "idempotency-in-progress"
    assert receipts.reserved is not None
    assert error["mutation_id"] == receipts.reserved.receipt_id
    (second_claim,) = second_claims
    assert second_claim is not None
    current = receipts.current()
    assert (current.state, current.updated_at.isoformat(timespec="microseconds")) == ("processing", second_claim)
    if target is not None:
        assert not operation.made(api, target)
    else:
        assert not api.projection.list_schedules(ScheduleFilters()).items
    assert _events(api, operation) == before

    monkeypatch.setattr(api.projection, operation.store_method, write)
    retry = operation.send(api, target)

    assert retry.status_code == operation.status, retry.text
    schedule_id = receipts.schedule_id()
    assert operation.made(api, schedule_id)
    assert _events(api, operation) == before + 1
    _assert_prefect_matches(api, operation, schedule_id)


def test_interrupted_unchanged_schedule_request_before_its_answer_is_reclaimed_and_the_retry_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unchanged: _Operation
) -> None:
    """A request that writes no schedule stops before its answer is stored: after the reclaim age the retry answers."""
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    target = unchanged.prepare(api)
    assert target is not None
    receipts = _Receipts(api, monkeypatch)
    write = api.projection.update_schedule
    writes: list[object] = []
    before = _events(api, unchanged)
    complete = api.projection.complete_mutation

    def recorded_write(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        writes.append(arguments)
        return write(*arguments, **keywords)

    monkeypatch.setattr(api.projection, "update_schedule", recorded_write)
    monkeypatch.setattr(api.projection, "complete_mutation", _stop)
    with killed_process(api.projection), pytest.raises(ProcessStop):
        unchanged.send(api, target)
    monkeypatch.setattr(api.projection, "complete_mutation", complete)
    assert receipts.current().state == "processing"
    assert _events(api, unchanged) == before

    retry = unchanged.send(api, target)

    assert retry.status_code == unchanged.status, retry.text
    assert retry.json()["prefect_synced"] is True
    assert unchanged.made(api, target)
    assert _events(api, unchanged) == before + 1
    assert receipts.current().state == "accepted"
    assert writes == []


def test_interrupted_unchanged_schedule_request_in_progress_is_refused_before_the_reclaim_age(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unchanged: _Operation
) -> None:
    """With the default reclaim age, a retry right after a stop before the answer finds the request in progress."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    target = unchanged.prepare(api)
    complete = api.projection.complete_mutation

    monkeypatch.setattr(api.projection, "complete_mutation", _stop)
    with killed_process(api.projection), pytest.raises(ProcessStop):
        unchanged.send(api, target)
    monkeypatch.setattr(api.projection, "complete_mutation", complete)

    retry = unchanged.send(api, target)

    assert retry.status_code == 409, retry.text
    assert retry.json()["error"]["code"] == "idempotency-in-progress"


def test_interrupted_unchanged_schedule_request_with_a_late_answer_after_a_reclaim_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unchanged: _Operation
) -> None:
    """A request that writes no schedule is reclaimed before its answer: its answer is not stored."""
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    target = unchanged.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    complete = api.projection.complete_mutation
    before = _events(api, unchanged)
    second_claims: list[str | None] = []

    def reclaim_then_complete(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        assert receipts.reserved is not None
        second_claims.append(api.projection.claim_mutation(receipts.reserved.receipt_id))
        return complete(*arguments, **keywords)

    monkeypatch.setattr(api.projection, "complete_mutation", reclaim_then_complete)

    late = unchanged.send(api, target)

    assert late.status_code == 409, late.text
    assert late.json()["error"]["code"] == "idempotency-in-progress"
    (second_claim,) = second_claims
    current = receipts.current()
    assert (current.state, current.updated_at.isoformat(timespec="microseconds")) == ("processing", second_claim)
    assert _events(api, unchanged) == before

    monkeypatch.setattr(api.projection, "complete_mutation", complete)
    retry = unchanged.send(api, target)

    assert retry.status_code == unchanged.status, retry.text
    assert _events(api, unchanged) == before + 1


def test_the_replacement_of_a_stored_body_changes_only_an_accepted_receipt_and_redacts_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The body of a receipt that is not ``accepted`` stays as it is; a replaced body holds no secret."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    schedule_id = _created(api)
    receipts = _Receipts(api, monkeypatch)
    assert _action("pause")(api, schedule_id).status_code == 200
    accepted = receipts.current()
    secret = "schedule-secret-canary-5c2e"  # noqa: S105 - a canary, not a credential.

    replaced = api.projection.replace_accepted_response_body(
        accepted.receipt_id, response_body={"note": f"holds {secret}"}, secrets=(secret,)
    )

    assert replaced.response_status == accepted.response_status
    assert replaced.response_body is not None
    assert secret not in str(replaced.response_body)
    assert replaced.response_body["note"].startswith("holds ")

    write = api.projection.update_schedule
    monkeypatch.setattr(api.projection, "update_schedule", _stop)
    with killed_process(api.projection), pytest.raises(ProcessStop):
        api.client.post(f"/schedules/{schedule_id}/resume", json={}, headers=headers(key="resume-stopped"))
    monkeypatch.setattr(api.projection, "update_schedule", write)
    processing = receipts.current()
    assert processing.state == "processing"

    unchanged = api.projection.replace_accepted_response_body(processing.receipt_id, response_body={"note": "x"})

    assert (unchanged.state, unchanged.response_body) == ("processing", None)


def test_a_create_refused_by_the_store_names_no_schedule_in_its_event_and_releases_its_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A create whose name is in use stores no schedule, so its refusal event names none."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    api.create()
    receipts = _Receipts(api, monkeypatch)

    refused = api.client.post("/schedules", json=api.body(), headers=headers(key="create-name-in-use"))

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "schedule-name-in-use"
    (event,) = [item for item in api.projection.audit_events() if item.event_type == SCHEDULE_REFUSED]
    assert "schedule" not in {related.kind for related in event.related}
    assert receipts.current().state == "reserved"


class _Stopped(BaseException):
    """Stands in for a stop that is not an `Exception` and not a kill, such as a cancellation."""


def _stopped(*_arguments: Any, **_keywords: Any) -> Any:  # noqa: ANN401
    raise _Stopped


def test_stopped_schedule_request_releases_its_receipt_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """A stop that is not an `Exception` releases the receipt: the retry runs before the reclaim age (FR-003)."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    target = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    write = getattr(api.projection, operation.store_method)
    before = _events(api, operation)

    monkeypatch.setattr(api.projection, operation.store_method, _stopped)
    with pytest.raises(_Stopped):
        operation.send(api, target)
    monkeypatch.setattr(api.projection, operation.store_method, write)
    assert receipts.current().state == "reserved"

    retry = operation.send(api, target)

    assert retry.status_code == operation.status, retry.text
    schedule_id = receipts.schedule_id()
    assert operation.made(api, schedule_id)
    assert _events(api, operation) == before + 1
    _assert_prefect_matches(api, operation, schedule_id)


def test_stopped_unchanged_schedule_request_releases_its_receipt_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unchanged: _Operation
) -> None:
    """A stop before the answer of a request that writes no schedule releases the receipt (FR-003)."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    target = unchanged.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    complete = api.projection.complete_mutation

    monkeypatch.setattr(api.projection, "complete_mutation", _stopped)
    with pytest.raises(_Stopped):
        unchanged.send(api, target)
    monkeypatch.setattr(api.projection, "complete_mutation", complete)
    assert receipts.current().state == "reserved"

    retry = unchanged.send(api, target)

    assert retry.status_code == unchanged.status, retry.text
    assert receipts.current().state == "accepted"
