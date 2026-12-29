"""The `bootstrap_record` table: the Sync version and work pool the bootstrap set up (spec 018 FR-007b).

The table `setup_hash` holds the hash of the values that the same setup used (spec 041 FR-012).

SQLite covers every case. The same cases run against a real PostgreSQL server when
``PRODUCT_STORE_TEST_POSTGRESQL_DSN`` names one (``-m integration``), confined to a generated
schema; see ``tests/product_store/postgresql_isolation``.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from infrahub_sync.product_store import (
    BootstrapRecord,
    DBAPIConnection,
    ProductProjection,
    ProductStoreProviderError,
    read_bootstrap_record,
    read_setup_hash,
    write_bootstrap_record,
)
from infrahub_sync.product_store.store import FileArtifactStore, PostgreSQLRunStore, SQLiteRunStore
from tests.product_store.postgresql_isolation import postgresql_schema_fixture

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.product_store.postgresql_isolation import IsolatedSchema

_FIRST = datetime(2026, 11, 16, 9, tzinfo=UTC)
_SECOND = datetime(2026, 11, 16, 10, tzinfo=UTC)
_RECORD = BootstrapRecord(sync_version="3.0.0a8", work_pool="infrahub-sync", completed_at=_FIRST)
_HASH = "a" * 64
_OTHER_HASH = "b" * 64
_SCHEMA_3_0_0A8 = Path(__file__).parent / "data" / "schema_3_0_0a8.sql"

_BOTH_READS = pytest.mark.parametrize("read", [read_bootstrap_record, read_setup_hash])

_postgresql_schema = postgresql_schema_fixture("the bootstrap record PostgreSQL parameter")


@dataclass(frozen=True)
class _Profile:
    """One database: a plain connection to it, the store that initializes its schema, and the write of both rows."""

    connect: Callable[[], DBAPIConnection]
    projection: Callable[[], ProductProjection]
    write: Callable[[DBAPIConnection, BootstrapRecord, str], None]
    tables_query: str


@pytest.fixture(params=("sqlite", pytest.param("postgresql", marks=pytest.mark.integration)))
def profile(request: pytest.FixtureRequest, tmp_path: Path) -> _Profile:
    """An empty database per test, on each provider profile."""
    artifacts = FileArtifactStore(tmp_path / "objects")
    if request.param == "sqlite":
        database = tmp_path / "records.sqlite3"

        def sqlite_connect() -> DBAPIConnection:
            return cast("DBAPIConnection", sqlite3.connect(database))

        return _Profile(
            connect=sqlite_connect,
            projection=lambda: ProductProjection(SQLiteRunStore(database), artifacts),
            write=partial(write_bootstrap_record, placeholder="?"),
            tables_query="SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'",
        )
    return _postgresql_profile(request.getfixturevalue("_postgresql_schema"), artifacts)


def _postgresql_profile(schema: IsolatedSchema, artifacts: FileArtifactStore) -> _Profile:
    """The generated schema of this module, made empty."""
    schema.reset()
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    def postgresql_connect() -> Any:  # noqa: ANN401 - the store's own DB-API connection protocol.
        return PsycopgConnectionFactory(psycopg.connect)(schema.dsn)

    return _Profile(
        connect=postgresql_connect,
        projection=lambda: ProductProjection(PostgreSQLRunStore(postgresql_connect), artifacts),
        write=write_bootstrap_record,
        tables_query="SELECT COUNT(*) FROM pg_tables WHERE schemaname = current_schema()",
    )


@pytest.fixture
def profile_3_0_0a8(_postgresql_schema: IsolatedSchema, tmp_path: Path) -> _Profile:
    """A PostgreSQL database that 3.0.0a8 made and set up: it holds the record, and no table `setup_hash`."""
    profile = _postgresql_profile(_postgresql_schema, FileArtifactStore(tmp_path / "objects"))
    connection = profile.connect()
    try:
        cursor = connection.cursor()
        for statement in _SCHEMA_3_0_0A8.read_text(encoding="utf-8").split(";"):
            if statement.strip():
                cursor.execute(statement)
        cursor.execute(
            "INSERT INTO bootstrap_record (record_id, sync_version, work_pool, completed_at) VALUES (1, %s, %s, %s)",
            (_RECORD.sync_version, _RECORD.work_pool, _RECORD.completed_at.isoformat()),
        )
        cursor.close()
        connection.commit()
    finally:
        connection.close()
    return profile


def _read(profile: _Profile) -> BootstrapRecord | None:
    connection = profile.connect()
    try:
        return read_bootstrap_record(connection)
    finally:
        connection.close()


def _read_hash(profile: _Profile) -> str | None:
    connection = profile.connect()
    try:
        return read_setup_hash(connection)
    finally:
        connection.close()


def _write(profile: _Profile, record: BootstrapRecord, setup_hash: str) -> None:
    connection = profile.connect()
    try:
        profile.write(connection, record, setup_hash)
    finally:
        connection.close()


def _count(profile: _Profile, query: str) -> int:
    connection = profile.connect()
    try:
        cursor = connection.cursor()
        cursor.execute(query)
        row = cursor.fetchone()
        cursor.close()
        connection.rollback()
    finally:
        connection.close()
    assert row is not None
    return int(row[0])


def test_a_database_without_the_table_holds_no_record(profile: _Profile) -> None:
    assert _read(profile) is None


@_BOTH_READS
def test_reading_creates_no_table(profile: _Profile, read: Callable[[DBAPIConnection], object]) -> None:
    connection = profile.connect()
    try:
        read(connection)
        connection.commit()
    finally:
        connection.close()

    assert _count(profile, profile.tables_query) == 0


@_BOTH_READS
def test_a_read_without_the_table_leaves_the_connection_usable(
    profile: _Profile, read: Callable[[DBAPIConnection], object]
) -> None:
    connection = profile.connect()
    try:
        # A second read on the same connection works: the first left no aborted transaction.
        assert read(connection) is None
        assert read(connection) is None
    finally:
        connection.close()


def test_an_initialized_schema_without_a_bootstrap_holds_no_record(profile: _Profile) -> None:
    profile.projection()

    assert _read(profile) is None


def test_the_written_record_is_read_back(profile: _Profile) -> None:
    written = profile.projection().write_bootstrap_record("3.0.0a5", "infrahub-sync", completed_at=_FIRST)

    assert (
        _read(profile)
        == written
        == BootstrapRecord(sync_version="3.0.0a5", work_pool="infrahub-sync", completed_at=_FIRST)
    )


def test_a_second_write_replaces_the_one_row(profile: _Profile) -> None:
    projection = profile.projection()
    projection.write_bootstrap_record("3.0.0a5", "infrahub-sync", completed_at=_FIRST)
    projection.write_bootstrap_record("3.0.0a6", "other-pool", completed_at=_SECOND)

    assert _read(profile) == BootstrapRecord(sync_version="3.0.0a6", work_pool="other-pool", completed_at=_SECOND)
    assert _count(profile, "SELECT COUNT(*) FROM bootstrap_record") == 1


def test_a_repeated_write_for_the_same_version_and_pool_changes_nothing(profile: _Profile) -> None:
    """A repeated bootstrap on a converged deployment keeps the first completion time (FR-010)."""
    projection = profile.projection()
    projection.write_bootstrap_record("3.0.0a5", "infrahub-sync", completed_at=_FIRST)
    projection.write_bootstrap_record("3.0.0a5", "infrahub-sync", completed_at=_SECOND)

    assert _read(profile) == BootstrapRecord(sync_version="3.0.0a5", work_pool="infrahub-sync", completed_at=_FIRST)


@pytest.mark.parametrize(("version", "pool"), [("3.0.0a6", "infrahub-sync"), ("3.0.0a5", "other-pool")])
def test_a_write_for_another_version_or_pool_replaces_the_record(profile: _Profile, version: str, pool: str) -> None:
    projection = profile.projection()
    projection.write_bootstrap_record("3.0.0a5", "infrahub-sync", completed_at=_FIRST)
    projection.write_bootstrap_record(version, pool, completed_at=_SECOND)

    assert _read(profile) == BootstrapRecord(sync_version=version, work_pool=pool, completed_at=_SECOND)


def test_a_record_survives_a_later_schema_initialization(profile: _Profile) -> None:
    profile.projection().write_bootstrap_record("3.0.0a5", "infrahub-sync", completed_at=_FIRST)

    profile.projection()

    assert _read(profile) == BootstrapRecord(sync_version="3.0.0a5", work_pool="infrahub-sync", completed_at=_FIRST)


@pytest.mark.parametrize("initialized", [False, True], ids=["no-table", "no-row"])
def test_a_database_without_the_table_or_its_row_holds_no_setup_hash(profile: _Profile, *, initialized: bool) -> None:
    if initialized:
        profile.projection()

    assert _read_hash(profile) is None


def test_a_write_stores_the_record_and_the_setup_hash(profile: _Profile) -> None:
    profile.projection()

    _write(profile, _RECORD, _HASH)

    assert (_read(profile), _read_hash(profile)) == (_RECORD, _HASH)


def test_a_second_write_replaces_the_setup_hash(profile: _Profile) -> None:
    profile.projection()
    _write(profile, _RECORD, _HASH)

    _write(profile, _RECORD, _OTHER_HASH)

    assert _read_hash(profile) == _OTHER_HASH
    assert _count(profile, "SELECT COUNT(*) FROM setup_hash") == 1


def test_a_write_for_the_same_version_and_pool_keeps_the_completion_time(profile: _Profile) -> None:
    profile.projection()
    _write(profile, _RECORD, _HASH)

    _write(profile, _RECORD.model_copy(update={"completed_at": _SECOND}), _OTHER_HASH)

    assert _read(profile) == _RECORD


def test_a_write_replaces_a_record_that_cannot_be_read(profile: _Profile) -> None:
    """The bootstrap command repairs such a record, also for the same version and work pool (spec 041, FR-015)."""
    profile.projection()
    _write(profile, _RECORD, _HASH)
    connection = profile.connect()
    try:
        connection.cursor().execute("UPDATE bootstrap_record SET completed_at = 'not a time'")
        connection.commit()
    finally:
        connection.close()

    _write(profile, _RECORD, _HASH)

    assert _read(profile) == _RECORD


def test_a_failure_of_the_second_statement_changes_neither_row(profile: _Profile) -> None:
    profile.projection()
    _write(profile, _RECORD, _HASH)
    other = BootstrapRecord(sync_version="3.0.0a9", work_pool="other-pool", completed_at=_SECOND)
    connection = profile.connect()
    try:
        # The column refuses NULL, so the statement for the record succeeds and the one for the hash fails.
        with pytest.raises((sqlite3.IntegrityError, ProductStoreProviderError)):
            profile.write(connection, other, cast("str", None))
        # The same connection reads the first record: the write was rolled back, not left open.
        assert read_bootstrap_record(connection) == _RECORD
    finally:
        connection.close()

    assert (_read(profile), _read_hash(profile)) == (_RECORD, _HASH)


@pytest.mark.integration
def test_the_store_adds_the_setup_hash_table_to_a_database_of_3_0_0a8(profile_3_0_0a8: _Profile) -> None:
    table_query = f"{profile_3_0_0a8.tables_query} AND tablename = 'setup_hash'"
    assert _count(profile_3_0_0a8, table_query) == 0

    profile_3_0_0a8.projection()

    assert _count(profile_3_0_0a8, table_query) == 1
    assert _read_hash(profile_3_0_0a8) is None


@pytest.mark.integration
def test_a_database_of_3_0_0a8_then_holds_one_row_in_each_table(profile_3_0_0a8: _Profile) -> None:
    profile_3_0_0a8.projection()

    _write(profile_3_0_0a8, _RECORD, _HASH)

    assert [
        _count(profile_3_0_0a8, f"SELECT COUNT(*) FROM {table}")  # noqa: S608 - fixed names.
        for table in ("bootstrap_record", "setup_hash")
    ] == [1, 1]


class _RefusingConnection:
    """A connection whose one statement fails with a PostgreSQL SQLSTATE, as `_PsycopgConnection` reports it."""

    def __init__(self, sqlstate: str) -> None:
        self.sqlstate = sqlstate
        self.rolled_back = 0
        self.cursor_closed = False

    def cursor(self) -> _RefusingConnection:
        return self

    def execute(self, _statement: str, _parameters: Any = ()) -> None:  # noqa: ANN401 - DB-API parameters.
        raise ProductStoreProviderError(sqlstate=self.sqlstate)

    @staticmethod
    def fetchone() -> None:
        return None

    def rollback(self) -> None:
        self.rolled_back += 1

    def close(self) -> None:
        self.cursor_closed = True


def test_an_undefined_table_answer_is_no_record_and_is_rolled_back() -> None:
    connection = _RefusingConnection("42P01")

    assert read_bootstrap_record(cast("DBAPIConnection", connection)) is None
    assert connection.rolled_back == 1
    assert connection.cursor_closed


@_BOTH_READS
def test_any_other_database_failure_is_raised_after_a_rollback(read: Callable[[DBAPIConnection], object]) -> None:
    connection = _RefusingConnection("08006")

    with pytest.raises(ProductStoreProviderError) as raised:
        read(cast("DBAPIConnection", connection))

    assert raised.value.sqlstate == "08006"
    assert connection.rolled_back == 1
