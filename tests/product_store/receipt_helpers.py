"""Test helpers for a request that stops while it holds its receipt (spec 037).

``ProcessStop`` stands for the Sync API process ending in the middle of a request. The
``short_reclaim_records_fixture`` factory gives a record store whose reclaim age is one second,
and ``ReceiptClock`` gives the times that a test passes to it, so a test moves the clock past
the reclaim age instead of waiting.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.product_store import LookupResult, MutationReceipt
from infrahub_sync.product_store.store import PostgreSQLRunStore, SQLiteRunStore

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

SHORT_RECLAIM_AGE = timedelta(seconds=1)
"""The reclaim age of the record store that ``short_reclaim_records_fixture`` gives."""

_CLOCK_START = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)


class ProcessStop(BaseException):
    """A stop of the Sync API process in the middle of a request, raised by a test.

    It derives from ``BaseException`` so that it passes every ``except Exception`` of the
    service and of the store, as the end of a process does: no handler releases the receipt
    or answers the request. The store's transactions still roll back on it, because their
    connections close without a commit.

    It is not ``KeyboardInterrupt``: pytest treats a ``KeyboardInterrupt`` as the operator
    stopping the session, and ends the whole test run.

    A ``finally`` still runs on it, which the end of a process never does. A test of a service
    that releases its receipt in a ``finally`` sends the stopped request inside ``killed_process``.
    """


@contextmanager
def killed_process(store: Any) -> Iterator[None]:  # noqa: ANN401 - the projection or the record store.
    """Make the receipt release of ``store`` change nothing inside the block, as after the end of a process.

    A killed process runs no ``finally``, so the release that the service makes in a ``finally``
    on every exit that is not an answer does not happen for the stopped request. A request sent
    after the block releases as usual.
    """

    def no_release(*_arguments: Any, **_keywords: Any) -> None:  # noqa: ANN401
        # A killed process runs no finally.
        return

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "release_mutation", no_release)
        yield


@contextmanager
def lookup_before_the_commit(store: Any) -> Iterator[list[str]]:  # noqa: ANN401 - the projection or the record store.
    """Make the first receipt lookup inside the block find the receipt ``processing``, with no answer.

    This is what a retry finds when it looks the receipt up while the first attempt still holds
    it, and that attempt commits its change and its answer before the retry reserves the receipt:
    the reservation then returns the receipt ``accepted``. Every later lookup reads the store.
    The yielded list holds the state of the receipt that the store held at the first lookup.
    """
    lookup = store.lookup_mutation
    seen: list[str] = []

    def stale_once(actor: str, key_digest: str) -> LookupResult[MutationReceipt]:
        found = lookup(actor, key_digest)
        if seen or found.value is None:
            return found
        seen.append(found.value.state)
        return LookupResult(
            value=found.value.model_copy(update={"state": "processing", "response_status": None, "response_body": None})
        )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "lookup_mutation", stale_once)
        yield seen


@dataclass
class ReceiptClock:
    """A clock that a test moves; ``now()`` gives the current time, always in UTC."""

    current: datetime = field(default=_CLOCK_START)

    def now(self) -> datetime:
        """Return the current time of the clock."""
        return self.current

    def advance(self, delta: timedelta) -> datetime:
        """Move the clock forward by ``delta`` and return the new time."""
        self.current += delta
        return self.current


def short_reclaim_records_fixture(name: str = "records") -> Callable[..., Iterator[Any]]:
    """Build a fixture, called ``name``, that gives a record store with ``SHORT_RECLAIM_AGE``.

    The fixture has a SQLite parameter and a PostgreSQL parameter, which is marked
    ``integration``. The PostgreSQL parameter reads the ``_postgresql_schema`` fixture of the
    test module, built with ``postgresql_schema_fixture``.
    """

    @pytest.fixture(name=name, params=("sqlite", pytest.param("postgresql", marks=pytest.mark.integration)))
    def _fixture(request: pytest.FixtureRequest, tmp_path: Any) -> Iterator[Any]:  # noqa: ANN401 - pytest's tmp_path.
        if request.param == "sqlite":
            yield SQLiteRunStore(tmp_path / "records.sqlite3", receipt_reclaim_age=SHORT_RECLAIM_AGE)
            return
        schema = request.getfixturevalue("_postgresql_schema")
        # pylint: disable-next=import-outside-toplevel
        import psycopg

        # pylint: disable-next=import-outside-toplevel
        from infrahub_sync.service.storage import PsycopgConnectionFactory

        def connect() -> Any:  # noqa: ANN401 - the store's own DB-API connection protocol.
            return PsycopgConnectionFactory(psycopg.connect)(schema.dsn)

        yield PostgreSQLRunStore(connect, receipt_reclaim_age=SHORT_RECLAIM_AGE)

    return _fixture
