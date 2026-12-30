"""The product database of the setup on SQLite, for the tests that have no PostgreSQL server (spec 041).

The setup reads the bootstrap record, holds its lock and writes the record on one PostgreSQL
session. `SetupDatabase` gives it a session on a SQLite file instead, and answers the two lock
statements, which SQLite does not have. `tests/product_store/test_setup_lock.py` runs the same
code on a real server.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

from infrahub_sync.product_store import (
    BootstrapRecord,
    DBAPIConnection,
    ProductStoreProviderError,
    read_bootstrap_record,
    read_setup_hash,
    write_bootstrap_record,
)
from infrahub_sync.service import bootstrap

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    import pytest

DATABASE_PASSWORD_CANARY = "setup-database-password-canary"  # noqa: S105 - a canary, not a credential.
# Port 1 on loopback refuses at once, so a test that forgets to replace the session reaches no server.
DATABASE_URL = f"postgresql://sync:{DATABASE_PASSWORD_CANARY}@127.0.0.1:1/sync"
PREFECT_URL = "http://prefect.example.test:4200/api"
# The settings that a setup requires, apart from the address of Prefect, which Prefect reads itself.
SETUP_SETTINGS = {
    "INFRAHUB_SYNC_DATABASE_URL": DATABASE_URL,
    "INFRAHUB_SYNC_S3_BUCKET": "artifacts",
    "INFRAHUB_SYNC_SERVICE_WORK_POOL": "team-pool",
}


@dataclass
class SetupDatabase:
    """One SQLite file, and the sessions that the setup opens on it.

    `events` receives `locked` and `closed`, and a test can add the steps of the setup to the same
    list. With `other_process`, another process holds the lock when the setup asks for it. The
    function runs during the wait, and returns whether that process then released the lock.
    `lost` makes every later statement, commit and rollback fail, as after PostgreSQL ended the session.
    """

    path: Path
    events: list[str] = field(default_factory=list)
    other_process: Callable[[], bool] | None = None
    lost: bool = False

    def connect(self, _database_url: str) -> DBAPIConnection:
        """Open one session, in place of `bootstrap.connect_for_setup`."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return cast("DBAPIConnection", _Session(self, sqlite3.connect(self.path)))

    def store(self, version: str, pool: str, setup_hash: str) -> None:
        """Write a record and a hash, as the setup of another process does."""
        record = BootstrapRecord(sync_version=version, work_pool=pool, completed_at=datetime(2026, 12, 1, tzinfo=UTC))
        with closing(sqlite3.connect(self.path)) as connection:
            write_bootstrap_record(cast("DBAPIConnection", connection), record, setup_hash, placeholder="?")

    def stored(self) -> tuple[str, str, str | None] | None:
        """Return the version, the work pool and the hash that the database holds, or None without a record."""
        with closing(sqlite3.connect(self.path)) as connection:
            record = read_bootstrap_record(cast("DBAPIConnection", connection))
            setup_hash = read_setup_hash(cast("DBAPIConnection", connection))
        return None if record is None else (record.sync_version, record.work_pool, setup_hash)


def replace_setup_database(monkeypatch: pytest.MonkeyPatch, path: Path) -> SetupDatabase:
    """Set the settings that a setup requires, and give the setup its sessions on a SQLite file.

    The address of Prefect is not set here: a test sets it with `temporary_settings`.
    """
    for name, value in SETUP_SETTINGS.items():
        monkeypatch.setenv(name, value)
    database = SetupDatabase(path)
    monkeypatch.setattr(bootstrap, "connect_for_setup", database.connect)
    return database


class _Session:
    """One session of the setup."""

    def __init__(self, database: SetupDatabase, connection: sqlite3.Connection) -> None:
        self.database = database
        self.connection = connection

    def require_session(self) -> None:
        if self.database.lost:
            raise ProductStoreProviderError(sqlstate="57P01")

    def cursor(self) -> _Cursor:
        return _Cursor(self, self.connection.cursor())

    def commit(self) -> None:
        self.require_session()
        self.connection.commit()

    def rollback(self) -> None:
        self.require_session()
        self.connection.rollback()

    def close(self) -> None:
        self.connection.close()
        self.database.events.append("closed")


class _Cursor:
    """A cursor that answers the lock statements itself, and gives the other ones to SQLite."""

    def __init__(self, session: _Session, cursor: sqlite3.Cursor) -> None:
        self._session = session
        self._cursor = cursor
        self._answer: tuple[Any, ...] | None = None

    def execute(self, statement: str, parameters: Sequence[Any] = ()) -> None:
        self._session.require_session()
        self._answer = None
        if "pg_try_advisory_lock" in statement:
            self._answer = (self._session.database.other_process is None,)
        elif "pg_advisory_lock" in statement:
            other_process = self._session.database.other_process
            if other_process is not None and not other_process():
                raise ProductStoreProviderError(sqlstate="55P03")
            self._answer = (True,)
        elif "information_schema.columns" in statement:
            self._cursor.execute("SELECT name FROM pragma_table_info(?)", parameters)
        else:
            self._cursor.execute(statement.replace("%s", "?"), parameters)
        if self._answer == (True,):
            self._session.database.events.append("locked")

    def fetchone(self) -> Any:  # noqa: ANN401 - the row type of the DB-API protocol.
        return self._cursor.fetchone() if self._answer is None else self._answer

    def fetchall(self) -> list[Any]:
        return self._cursor.fetchall()

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    def close(self) -> None:
        self._cursor.close()
