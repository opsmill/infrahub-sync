"""Store profiles with the account schema and existing credentials from before delegated roles."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.product_store import ProductProjection
from infrahub_sync.product_store.store import FileArtifactStore, PostgreSQLRunStore, SQLiteRunStore
from tests.product_store.postgresql_isolation import isolated_schema_fixture

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


@pytest.fixture(params=["sqlite", pytest.param("postgresql", marks=pytest.mark.integration)])
def old_account_store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Callable[[], ProductProjection]]:
    """Seed the historical account schema, then let the test start or restart the current store."""
    script = Path(__file__).with_name("old_accounts.sql").read_text(encoding="utf-8")
    artifacts = FileArtifactStore(tmp_path / "objects")
    if request.param == "sqlite":
        database = tmp_path / "legacy.sqlite3"
        with closing(sqlite3.connect(database)) as connection:
            connection.executescript(script)
        yield lambda: ProductProjection(SQLiteRunStore(database), artifacts)
        return

    psycopg = pytest.importorskip("psycopg")
    from infrahub_sync.service.storage import PsycopgConnectionFactory

    for schema in isolated_schema_fixture("legacy accounts on PostgreSQL"):
        with psycopg.connect(schema.dsn) as connection:
            connection.execute(script)
        connect = PsycopgConnectionFactory(psycopg.connect)
        open_database = partial(connect, schema.dsn)
        yield partial(_open_postgresql, open_database, artifacts)


def _open_postgresql(connect: Callable[[], Any], artifacts: FileArtifactStore) -> ProductProjection:
    return ProductProjection(PostgreSQLRunStore(connect), artifacts)
