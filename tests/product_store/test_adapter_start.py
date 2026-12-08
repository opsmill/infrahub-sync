"""The product store at a start (spec 031, T221, T268; FR-004, FR-032, FR-099).

The Sync image carries no adapter, so a start installs nothing from it: the store has no start
rule, and neither a version nor a history entry can name the image as its origin (T222).

A database that 3.0.0a6 or 3.0.0a7 created has no adapter table. Decision of T268: no migration
code; this build adds its tables, and the deployment starts as a new deployment.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from infrahub_sync.product_store import MutationReceipt, NewAdapterVersion, ProductProjection, adapter_installs
from infrahub_sync.product_store import store as store_module
from infrahub_sync.product_store.models import EventFilters
from infrahub_sync.product_store.store import (
    FileArtifactStore,
    PostgreSQLRunStore,
    S3ArtifactStore,
    SQLiteRunStore,
)
from infrahub_sync.service.events import ADAPTER_INSTALLED, adapter_event
from tests.product_store.sample_adapters import ADMIN, SAMPLE_SOURCE, T0, new_sample_version, sample_stored_source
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
def test_a_database_of_an_alpha_release_starts_as_a_new_deployment(tmp_path: Path, dialect: str) -> None:
    """Decision of T268: no migration code. This build adds its adapter tables to the database and installs into it.

    The database has no adapter version, so its configurations wait for an install, as on a new
    deployment. The PostgreSQL case runs the statements of the PostgreSQL store on the emulator; a real
    PostgreSQL server is not used.
    """
    projection = _alpha_projection(dialect, tmp_path)

    assert projection.read_active_versions() == ()
    assert projection.list_adapter_sources() == ()
    source = projection.create_adapter_source(
        name=SAMPLE_SOURCE.details["adapter_source"],
        address=SAMPLE_SOURCE.details["address"],
        token=None,
        actor=ADMIN,
        now=T0,
    )
    receipt = MutationReceipt(
        receipt_id="m-alpha",
        actor=ADMIN,
        key_digest="0" * 64,
        operation="adapter-install",
        request_fingerprint="1" * 64,
        reason="the first install",
        resource_kind="adapter_install",
        resource_id=f"adapter-source:{source.name}",
        created_at=T0,
        updated_at=T0,
    )
    stored, created = projection.reserve_mutation(receipt)
    action = projection.install_adapter_version(
        new_sample_version("1.0.0"),
        stored_source=sample_stored_source("1.0.0"),
        actor=ADMIN,
        reason="the first install",
        source=SAMPLE_SOURCE,
        now=T0,
        event_for=lambda done: adapter_event(
            ADAPTER_INSTALLED,
            actor=ADMIN,
            operation="adapter-install",
            name=done.adapter_name,
            version=done.adapter_version,
            sha256=done.sha256,
            created_at=T0,
        ),
        require_adapter_source=True,
    )

    assert created
    assert stored.resource_kind == "adapter_install"
    assert action.history_id is not None
    active = projection.read_active_version("sample")
    assert active is not None
    assert active.adapter_version == "1.0.0"
    assert projection.read_stored_source("sample", "1.0.0") is not None
    events = projection.list_events(EventFilters(), limit=10).items
    assert [event.event_type for event in events] == [ADAPTER_INSTALLED]
    # The check of the receipts of 3.0.0a6 accepted no adapter receipt: the start replaced it by its name.
    with sqlite3.connect(tmp_path / "alpha.sqlite3") as connection:
        if dialect == "sqlite":
            rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
        else:
            rows = connection.execute("SELECT constraint_name FROM _fake_postgresql_constraints")
        names = {row[0] for row in rows}
    assert not any(name.startswith("mutation_receipts_resource_kinds") for name in names)
    assert any(name.startswith("mutation_receipts_kinds_account_role_no_activation") for name in names)
