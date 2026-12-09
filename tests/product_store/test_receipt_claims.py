"""Claim, reclaim and release of a mutation receipt, and the check of its claim time (spec 037).

A claim sets ``updated_at`` to the claim time and returns it. A receipt left ``processing``
by a request that stopped is claimed again once its claim is older than the reclaim age. A
release, a completion and the answer stored in a write's transaction act only while the
receipt still holds the claim time of the caller (research R2, R3; critique E1, E2, E5, E8).

The same cases run against a real PostgreSQL server when `PRODUCT_STORE_TEST_POSTGRESQL_DSN`
names one; see `tests/product_store/postgresql_isolation`.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from operator import itemgetter
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest

from infrahub_sync.product_store import (
    AuditEvent,
    MutationReceipt,
    ReceiptAnswer,
    ReceiptClaimLostError,
    receipt_claim_time,
)
from infrahub_sync.product_store.store import _redacted_receipt_answer  # noqa: PLC2701 - the helper under test
from tests.product_store.postgresql_isolation import postgresql_schema_fixture
from tests.product_store.receipt_helpers import SHORT_RECLAIM_AGE, ReceiptClock, short_reclaim_records_fixture

if TYPE_CHECKING:
    from infrahub_sync.product_store.store import SQLiteRunStore

_LOGGER_NAME = "infrahub_sync.product_store.store"
_ACTOR = "acct_" + "a" * 32
_CLAIM_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00$")
_OLDER_THAN_RECLAIM_AGE = SHORT_RECLAIM_AGE + timedelta(milliseconds=1)

records = short_reclaim_records_fixture()
_postgresql_schema = postgresql_schema_fixture("the receipt claims' PostgreSQL parameter")


def _reserve(records: SQLiteRunStore, clock: ReceiptClock) -> MutationReceipt:
    """Reserve a new credential receipt of its own: the PostgreSQL leg shares one schema per module."""
    suffix = uuid4().hex
    receipt = MutationReceipt(
        receipt_id=f"m-{suffix}",
        actor=_ACTOR,
        key_digest=(suffix * 2)[:64],
        operation="credential-create",
        request_fingerprint="f" * 64,
        reason=None,
        resource_kind="credential",
        resource_id=f"credential-{suffix[:8]}",
        created_at=clock.now(),
        updated_at=clock.now(),
    )
    stored, created = records.reserve_mutation(receipt, None)
    assert created
    return stored


def _row(records: SQLiteRunStore, receipt_id: str) -> tuple[str, str, int | None, str | None]:
    """Return the stored state, the ``updated_at`` text, the status and the body text of a receipt."""
    with records._reading() as cursor:
        cursor.execute(
            records._sql(
                "SELECT state, updated_at, response_status, response_body FROM mutation_receipts WHERE receipt_id = ?"
            ),
            (receipt_id,),
        )
        row = cursor.fetchone()
    assert row is not None
    return str(row[0]), str(row[1]), row[2], row[3]


def _event(name: str, clock: ReceiptClock) -> AuditEvent:
    return AuditEvent(
        event_id=f"e-{name}-{uuid4().hex[:12]}",
        actor=_ACTOR,
        operation="credential-create",
        reason=None,
        outcome="accepted",
        created_at=clock.now(),
        event_type="infrahub_sync.credential.created",
    )


def _saved(records: SQLiteRunStore, event: AuditEvent) -> bool:
    return any(item.event_id == event.event_id for item in records.audit_events())


def test_a_claim_returns_its_claim_time_and_a_young_claim_is_refused(records: SQLiteRunStore) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)

    claimed_at = records.claim_mutation(receipt.receipt_id, updated_at=clock.advance(timedelta(milliseconds=5)))

    assert claimed_at is not None
    assert _row(records, receipt.receipt_id)[:2] == ("processing", claimed_at)
    later = clock.advance(SHORT_RECLAIM_AGE - timedelta(milliseconds=1))
    assert records.claim_mutation(receipt.receipt_id, updated_at=later) is None
    assert _row(records, receipt.receipt_id)[:2] == ("processing", claimed_at)


def test_an_old_claim_is_reclaimed_with_a_new_claim_time_and_logged(
    records: SQLiteRunStore, caplog: pytest.LogCaptureFixture
) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    first = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    assert first is not None

    with caplog.at_level(logging.INFO, logger=_LOGGER_NAME):
        second = records.claim_mutation(receipt.receipt_id, updated_at=clock.advance(_OLDER_THAN_RECLAIM_AGE))

    assert second is not None
    assert second != first
    assert _row(records, receipt.receipt_id)[:2] == ("processing", second)
    [record] = [item for item in caplog.records if "mutation receipt reclaimed" in item.getMessage()]
    message = record.getMessage()
    assert receipt.receipt_id in message
    assert "credential-create" in message
    assert "1.001" in message


def test_a_first_claim_is_not_logged_as_a_reclaim(records: SQLiteRunStore, caplog: pytest.LogCaptureFixture) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)

    with caplog.at_level(logging.INFO, logger=_LOGGER_NAME):
        assert records.claim_mutation(receipt.receipt_id, updated_at=clock.now()) is not None

    assert not [item for item in caplog.records if "mutation receipt reclaimed" in item.getMessage()]


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 12, 8, 9, 0, 0, tzinfo=UTC), "2026-12-08T09:00:00.000000+00:00"),
        (datetime(2026, 12, 8, 9, 0, 0, 120, tzinfo=UTC), "2026-12-08T09:00:00.000120+00:00"),
        (datetime(2026, 12, 8, 11, 0, 0, tzinfo=timezone(timedelta(hours=2))), "2026-12-08T09:00:00.000000+00:00"),
    ],
    ids=["zero-microseconds", "microseconds", "other-offset"],
)
def test_the_claim_time_is_utc_with_microseconds(records: SQLiteRunStore, moment: datetime, expected: str) -> None:
    clock = ReceiptClock(current=moment - timedelta(minutes=1))
    receipt = _reserve(records, clock)

    claimed_at = records.claim_mutation(receipt.receipt_id, updated_at=moment)

    assert claimed_at == expected
    assert claimed_at is not None
    assert _CLAIM_TIME.match(claimed_at)
    assert _row(records, receipt.receipt_id)[1] == expected


def test_every_receipt_time_written_by_the_store_has_the_same_format(records: SQLiteRunStore) -> None:
    """Reserve, release and completion write ``updated_at`` in the claim time's format too."""
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    assert _CLAIM_TIME.match(_row(records, receipt.receipt_id)[1])
    claimed_at = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    assert claimed_at is not None

    records.release_mutation(receipt.receipt_id, claimed_at=claimed_at, updated_at=clock.advance(timedelta(seconds=1)))
    assert _CLAIM_TIME.match(_row(records, receipt.receipt_id)[1])
    records.complete_mutation(
        receipt.receipt_id,
        response_status=201,
        response_body={"name": "x"},
        flow_run_id=None,
        updated_at=clock.advance(timedelta(seconds=1)),
    )
    assert _CLAIM_TIME.match(_row(records, receipt.receipt_id)[1])


def test_a_release_with_the_current_claim_time_makes_the_receipt_reserved(records: SQLiteRunStore) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    claimed_at = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    assert claimed_at is not None

    records.release_mutation(receipt.receipt_id, claimed_at=claimed_at, updated_at=clock.advance(timedelta(seconds=1)))

    assert _row(records, receipt.receipt_id)[0] == "reserved"


def test_a_release_with_an_older_claim_time_changes_nothing(records: SQLiteRunStore) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    first = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    second = records.claim_mutation(receipt.receipt_id, updated_at=clock.advance(_OLDER_THAN_RECLAIM_AGE))
    assert first is not None
    assert second is not None

    records.release_mutation(receipt.receipt_id, claimed_at=first, updated_at=clock.advance(timedelta(seconds=1)))

    assert _row(records, receipt.receipt_id)[:2] == ("processing", second)


def test_an_accepted_receipt_is_never_reclaimed(records: SQLiteRunStore) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    claimed_at = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    assert claimed_at is not None
    records.complete_mutation(
        receipt.receipt_id, response_status=201, response_body={"name": "x"}, flow_run_id=None, updated_at=clock.now()
    )

    assert records.claim_mutation(receipt.receipt_id, updated_at=clock.advance(timedelta(days=30))) is None
    assert _row(records, receipt.receipt_id)[0] == "accepted"


def _answer(receipt: MutationReceipt, claimed_at: str, clock: ReceiptClock) -> ReceiptAnswer[dict[str, Any]]:
    return ReceiptAnswer(
        receipt_id=receipt.receipt_id,
        claimed_at=claimed_at,
        status=201,
        body_for=lambda written: {"name": written["name"], "answered": True},
        events=(_event("accepted", clock),),
    )


def test_the_answer_is_stored_in_the_write_transaction_when_the_claim_time_matches(records: SQLiteRunStore) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    claimed_at = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    assert claimed_at is not None
    answer = _answer(receipt, claimed_at, clock)
    change = _event("change", clock)

    with records._transaction() as cursor:
        records._lock_claimed_receipt(cursor, answer)
        records._insert_event(cursor, change)
        records._store_receipt_answer(cursor, answer, {"name": "netbox-lab"}, updated_at=clock.now())

    state, _updated_at, status, body = _row(records, receipt.receipt_id)
    assert (state, status) == ("accepted", 201)
    assert body is not None
    assert json.loads(body) == {"name": "netbox-lab", "answered": True}
    assert _saved(records, change)
    assert _saved(records, answer.events[0])


def test_the_status_of_a_stored_answer_comes_from_the_written_value_when_status_for_is_set(
    records: SQLiteRunStore,
) -> None:
    """An adapter install answers ``201`` or ``200`` by what its transaction found (spec 037, T011)."""
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    claimed_at = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    assert claimed_at is not None
    answer = replace(_answer(receipt, claimed_at, clock), status_for=itemgetter("status"))

    with records._transaction() as cursor:
        records._lock_claimed_receipt(cursor, answer)
        records._store_receipt_answer(cursor, answer, {"name": "netbox-lab", "status": 200}, updated_at=clock.now())

    state, _updated_at, status, _body = _row(records, receipt.receipt_id)
    assert (state, status) == ("accepted", 200)


def test_a_lock_with_a_lost_claim_raises(records: SQLiteRunStore) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    first = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    second = records.claim_mutation(receipt.receipt_id, updated_at=clock.advance(_OLDER_THAN_RECLAIM_AGE))
    assert first is not None
    assert second is not None
    change = _event("change", clock)

    def write() -> None:
        with records._transaction() as cursor:
            records._lock_claimed_receipt(cursor, _answer(receipt, first, clock))
            records._insert_event(cursor, change)

    with pytest.raises(ReceiptClaimLostError):
        write()

    assert not _saved(records, change)
    assert _row(records, receipt.receipt_id)[:2] == ("processing", second)


def test_an_answer_with_a_lost_claim_raises_and_rolls_back_the_write(records: SQLiteRunStore) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    first = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    second = records.claim_mutation(receipt.receipt_id, updated_at=clock.advance(_OLDER_THAN_RECLAIM_AGE))
    assert first is not None
    assert second is not None
    answer = _answer(receipt, first, clock)
    change = _event("change", clock)

    def write() -> None:
        with records._transaction() as cursor:
            records._insert_event(cursor, change)
            records._store_receipt_answer(cursor, answer, {"name": "netbox-lab"}, updated_at=clock.now())

    with pytest.raises(ReceiptClaimLostError):
        write()

    assert not _saved(records, change)
    assert not _saved(records, answer.events[0])
    assert _row(records, receipt.receipt_id)[:2] == ("processing", second)


def test_a_completion_with_the_current_claim_time_stores_the_answer(records: SQLiteRunStore) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    claimed_at = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    assert claimed_at is not None

    completed = records.complete_mutation(
        receipt.receipt_id,
        response_status=200,
        response_body={"checked": True},
        flow_run_id=None,
        updated_at=clock.now(),
        claimed_at=claimed_at,
    )

    assert (completed.state, completed.response_status) == ("accepted", 200)


def test_a_completion_with_a_lost_claim_raises_and_stores_nothing(records: SQLiteRunStore) -> None:
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    first = records.claim_mutation(receipt.receipt_id, updated_at=clock.now())
    second = records.claim_mutation(receipt.receipt_id, updated_at=clock.advance(_OLDER_THAN_RECLAIM_AGE))
    assert first is not None
    assert second is not None
    event = _event("checked", clock)

    with pytest.raises(ReceiptClaimLostError):
        records.complete_mutation(
            receipt.receipt_id,
            response_status=200,
            response_body={"checked": True},
            flow_run_id=None,
            updated_at=clock.now(),
            events=(event,),
            claimed_at=first,
        )

    assert _row(records, receipt.receipt_id)[:2] == ("processing", second)
    assert not _saved(records, event)


def test_the_projection_redacts_a_receipt_answer() -> None:
    """The body and the events of an answer lose the request's secrets before a store write (FR-010)."""
    secret = "s3cr3t-token-value"  # noqa: S105 - a test canary, not a credential.
    clock = ReceiptClock()
    event = _event("accepted", clock).model_copy(update={"reason": f"set {secret}"})
    answer = ReceiptAnswer(
        receipt_id="m-receipt",
        claimed_at="2026-12-08T09:00:00.000000+00:00",
        status=200,
        body_for=lambda written: {"token": written},
        events=(event,),
    )

    redacted = _redacted_receipt_answer(answer, (secret,))

    assert redacted is not None
    assert (redacted.receipt_id, redacted.claimed_at, redacted.status) == ("m-receipt", answer.claimed_at, 200)
    assert secret not in json.dumps(dict(redacted.body_for(secret)))
    assert all(secret not in (item.reason or "") for item in redacted.events)
    assert _redacted_receipt_answer(None, (secret,)) is None


@pytest.mark.parametrize("microsecond", [0, 120], ids=["zero-microseconds", "microseconds"])
def test_a_receipt_that_carries_its_claim_time_gives_it_back(records: SQLiteRunStore, microsecond: int) -> None:
    """A service that keeps the claim in the receipt's ``updated_at`` releases with the exact text."""
    clock = ReceiptClock()
    receipt = _reserve(records, clock)
    claimed_at = records.claim_mutation(
        receipt.receipt_id, updated_at=clock.advance(timedelta(microseconds=microsecond))
    )
    assert claimed_at is not None
    carried = receipt.model_copy(update={"state": "processing", "updated_at": datetime.fromisoformat(claimed_at)})

    assert receipt_claim_time(carried) == claimed_at
    records.release_mutation(receipt.receipt_id, claimed_at=receipt_claim_time(carried), updated_at=clock.now())
    assert _row(records, receipt.receipt_id)[0] == "reserved"
