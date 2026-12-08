"""The product store at a start (spec 031, T221, T268; FR-004, FR-032, FR-099).

The Sync image carries no adapter, so a start installs nothing from it: the store has no start
rule, and neither a version nor a history entry can name the image as its origin (T222).

A database that 3.0.0a6 or 3.0.0a7 created has no adapter table. Decision of T268: no migration
code. Spec 035 (ADR 0071) removed the approval columns that every alpha release created, so the
store refuses such a database, and the deployment starts again with a new, empty database.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from infrahub_sync.product_store import NewAdapterVersion, ProductProjection, adapter_installs
from infrahub_sync.product_store import store as store_module
from infrahub_sync.product_store.store import (
    EarlierProductDatabaseError,
    FileArtifactStore,
    PostgreSQLRunStore,
    S3ArtifactStore,
    SQLiteRunStore,
)
from tests.product_store.sample_adapters import new_sample_version
from tests.product_store.test_contract import _connect, _FakeS3


def test_the_store_has_no_start_rule() -> None:
    assert not hasattr(ProductProjection, "start_adapter_version")
    assert not hasattr(adapter_installs, "START_REASON_NO_ACTIVE_VERSION")
    assert not hasattr(adapter_installs, "START_REASON_ACTIVE_CANNOT_RUN")


def test_a_version_cannot_name_the_image_as_its_origin() -> None:
    data = new_sample_version("1.0.0").model_dump()

    with pytest.raises(ValidationError):
        NewAdapterVersion.model_validate({**data, "origin": "image"})


def test_the_tables_accept_no_origin_and_no_source_kind_of_the_image() -> None:
    schema = store_module._SCHEMA  # the table definitions are the rule that is tested
    assert "origin TEXT NOT NULL CHECK (origin IN ('api'))" in schema
    assert "source_kind TEXT NOT NULL CHECK (source_kind IN ('adapter-source'))" in schema
    assert "'image'" not in schema


# --- A product database of 3.0.0a6 or 3.0.0a7 (T268) ---------------------------------------------

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
# The statements of a database that the store of tag 3.0.0a6 created, for each dialect. On PostgreSQL the
# statements are those of its PostgreSQL store on the emulator of `test_contract.py`.
_ALPHA_SCHEMAS = {
    "sqlite": _FIXTURES / "product_store_3_0_0a6.sql",
    "postgresql-emulated": _FIXTURES / "product_store_3_0_0a6_postgresql_emulated.sql",
}


def _alpha_database(path: Path, dialect: str = "sqlite") -> Path:
    """Create a database with the tables that 3.0.0a6 and 3.0.0a7 created, and no row."""
    with sqlite3.connect(path) as connection:
        connection.executescript(_ALPHA_SCHEMAS[dialect].read_text(encoding="utf-8"))
    return path


def _alpha_projection(dialect: str, tmp_path: Path) -> ProductProjection:
    database = _alpha_database(tmp_path / "alpha.sqlite3", dialect)
    if dialect == "sqlite":
        return ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    return ProductProjection(
        PostgreSQLRunStore(_connect(database)), S3ArtifactStore(_FakeS3(), bucket="artifacts", prefix="alpha")
    )


@pytest.mark.parametrize("dialect", sorted(_ALPHA_SCHEMAS))
def test_the_fixture_has_the_tables_of_the_alpha_releases_and_no_adapter_table(tmp_path: Path, dialect: str) -> None:
    with sqlite3.connect(_alpha_database(tmp_path / "alpha.sqlite3", dialect)) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

    tables.discard("_fake_postgresql_constraints")
    assert len(tables) == 24
    assert {"configurations", "configuration_versions", "accounts", "stored_credentials"} <= tables
    assert not any(table.startswith("adapter") for table in tables)


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql-emulated"])
def test_a_database_of_an_alpha_release_is_refused_at_start(tmp_path: Path, dialect: str) -> None:
    """Spec 035 (ADR 0071) replaces the decision of T268 for these databases.

    Every alpha release created the approval columns of `product_runs`, which this build removed, so
    the store refuses the database before it writes anything, and the deployment starts again with a
    new, empty database. The PostgreSQL case runs the statements of the PostgreSQL store on the
    emulator; a real PostgreSQL server is not used.
    """
    with pytest.raises(EarlierProductDatabaseError, match="product_runs"):
        _alpha_projection(dialect, tmp_path)
