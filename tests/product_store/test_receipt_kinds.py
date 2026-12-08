"""The receipt resource kind ``adapter_version`` on a database that an earlier build created (spec 031).

A build before registered adapters gave ``mutation_receipts`` a check, and on SQLite a pair of
triggers, that accept the kinds up to ``credential``. The names and the text of that check are
written out here, so the tests keep describing the earlier database after the store changes.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from infrahub_sync.product_store import MutationReceipt, ProductProjection
from infrahub_sync.product_store.store import FileArtifactStore, PostgreSQLRunStore, SQLiteRunStore
from tests.product_store.postgresql_isolation import dsn_or_skip, isolated_schema

if TYPE_CHECKING:
    from pathlib import Path

_T0 = datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)
_ADMIN = "acct_" + "a" * 32
_REFUSAL = "mutation receipt resource identity is inconsistent"
# The check of the build that added ``credential`` (spec 027), which refuses ``adapter_version``.
_EARLIER_CONSTRAINT = "mutation_receipts_resource_kinds"
_EARLIER_CHECK = (
    "(resource_kind = 'run' AND run_id IS NOT NULL AND prefect_key IS NOT NULL) OR "
    "(resource_kind IN ('configuration', 'configuration-registry', 'schedule', 'credential') AND run_id IS NULL "
    "AND prefect_key IS NULL AND target_run_id IS NULL AND flow_run_id IS NULL)"
)
_EARLIER_SQLITE_CHECK = (
    "(NEW.resource_kind = 'run' AND NEW.run_id IS NOT NULL AND NEW.prefect_key IS NOT NULL) OR "
    "(NEW.resource_kind IN ('configuration', 'configuration-registry', 'schedule', 'credential') "
    "AND NEW.run_id IS NULL AND NEW.prefect_key IS NULL AND NEW.target_run_id IS NULL AND NEW.flow_run_id IS NULL)"
)
_EARLIER_SQLITE_TRIGGERS = {
    "mutation_receipts_resource_kinds_insert": "INSERT",
    "mutation_receipts_resource_kinds_update": "UPDATE",
}
# The check of the build before that one, which a database can also still hold.
_FIRST_SQLITE_TRIGGERS = (
    "mutation_receipts_resource_consistent_insert",
    "mutation_receipts_resource_consistent_update",
)
# The check of the build that added ``adapter_version`` (spec 031 before phase 11), which refuses
# ``adapter_install`` and ``adapter_activation``.
_ADAPTER_VERSION_SQLITE_TRIGGERS = {
    "mutation_receipts_kinds_with_adapter_version_insert": "INSERT",
    "mutation_receipts_kinds_with_adapter_version_update": "UPDATE",
}
_ADAPTER_VERSION_SQLITE_CHECK = (
    "(NEW.resource_kind = 'run' AND NEW.run_id IS NOT NULL AND NEW.prefect_key IS NOT NULL) OR "
    "(NEW.resource_kind IN ('configuration', 'configuration-registry', 'schedule', 'credential', 'adapter_version') "
    "AND NEW.run_id IS NULL AND NEW.prefect_key IS NULL AND NEW.target_run_id IS NULL AND NEW.flow_run_id IS NULL)"
)
# The check of the build that added ``adapter_install`` and ``adapter_activation`` (phase 11 before
# T159), which refuses ``adapter_source``.
_ADAPTER_ACTIVATION_SQLITE_TRIGGERS = {
    "mutation_receipts_kinds_with_adapter_activation_insert": "INSERT",
    "mutation_receipts_kinds_with_adapter_activation_update": "UPDATE",
}
_ADAPTER_ACTIVATION_SQLITE_CHECK = (
    "(NEW.resource_kind = 'run' AND NEW.run_id IS NOT NULL AND NEW.prefect_key IS NOT NULL) OR "
    "(NEW.resource_kind IN ('configuration', 'configuration-registry', 'schedule', 'credential', 'adapter_version', "
    "'adapter_install', 'adapter_activation') "
    "AND NEW.run_id IS NULL AND NEW.prefect_key IS NULL AND NEW.target_run_id IS NULL AND NEW.flow_run_id IS NULL)"
)
# The check of the build that added ``adapter_source`` (T159), which still accepts ``adapter_activation``.
_ADAPTER_SOURCE_SQLITE_TRIGGERS = {
    "mutation_receipts_kinds_with_adapter_source_insert": "INSERT",
    "mutation_receipts_kinds_with_adapter_source_update": "UPDATE",
}
_ADAPTER_SOURCE_SQLITE_CHECK = (
    "(NEW.resource_kind = 'run' AND NEW.run_id IS NOT NULL AND NEW.prefect_key IS NOT NULL) OR "
    "(NEW.resource_kind IN ('configuration', 'configuration-registry', 'schedule', 'credential', 'adapter_version', "
    "'adapter_install', 'adapter_activation', 'adapter_source') "
    "AND NEW.run_id IS NULL AND NEW.prefect_key IS NULL AND NEW.target_run_id IS NULL AND NEW.flow_run_id IS NULL)"
)
# The check accepts ``account-role`` (spec 034) and no longer ``adapter_activation`` (T215).
_CURRENT_SQLITE_TRIGGERS = {
    "mutation_receipts_kinds_account_role_no_activation_insert",
    "mutation_receipts_kinds_account_role_no_activation_update",
}
_CURRENT_CONSTRAINT = "mutation_receipts_kinds_account_role_no_activation"
_INSERT_RECEIPT = (
    "INSERT INTO mutation_receipts (receipt_id, actor, key_digest, operation, request_fingerprint, "
    "resource_kind, resource_id, run_id, state, created_at, updated_at) "
    "VALUES ('{receipt_id}', 'operator', '{receipt_id}', 'adapter-register', 'fingerprint', '{kind}', "
    "'netbox@1.5.0', {run_id}, 'reserved', 'now', 'now')"
)


def _adapter_receipt(key: str = "a", kind: str = "adapter_version") -> MutationReceipt:
    return MutationReceipt.model_validate(
        {
            "receipt_id": f"m-{key * 8}",
            "actor": _ADMIN,
            "key_digest": key * 64,
            "operation": "adapter-register",
            "request_fingerprint": "f" * 64,
            "reason": None,
            "resource_kind": kind,
            "resource_id": "netbox@1.5.0",
            "created_at": _T0,
            "updated_at": _T0,
        }
    )


def test_package_index_is_not_a_mutation_receipt_kind(tmp_path: Path) -> None:
    database = tmp_path / "new.sqlite3"
    SQLiteRunStore(database)
    with pytest.raises(ValidationError):
        _adapter_receipt(kind="adapter_package_index")
    with sqlite3.connect(database) as connection, pytest.raises(sqlite3.IntegrityError, match=_REFUSAL):
        connection.execute(_INSERT_RECEIPT.format(receipt_id="m-1", kind="adapter_package_index", run_id="NULL"))


def _sqlite_triggers(database: Path) -> set[str]:
    with sqlite3.connect(database) as connection:
        return {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'mutation_receipts_%'"
            )
        }


def _earlier_sqlite_database(database: Path, *, with_first_generation: bool = False) -> None:
    """Create a database and give it the receipt triggers of the earlier build in place of this build's."""
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        for name in _sqlite_triggers(database):
            connection.execute(f"DROP TRIGGER {name}")
        names = dict(_EARLIER_SQLITE_TRIGGERS)
        if with_first_generation:
            names.update(zip(_FIRST_SQLITE_TRIGGERS, ("INSERT", "UPDATE"), strict=True))
        for name, event in names.items():
            connection.execute(
                f"CREATE TRIGGER {name} BEFORE {event} ON mutation_receipts FOR EACH ROW "
                f"WHEN NOT ({_EARLIER_SQLITE_CHECK}) BEGIN SELECT RAISE(ABORT, '{_REFUSAL}'); END"
            )
        connection.commit()


def test_an_adapter_version_receipt_is_reserved_on_a_new_database(tmp_path: Path) -> None:
    projection = ProductProjection(SQLiteRunStore(tmp_path / "new.sqlite3"), FileArtifactStore(tmp_path / "objects"))

    stored, created = projection.reserve_mutation(_adapter_receipt())

    assert created
    assert (stored.resource_kind, stored.resource_id) == ("adapter_version", "netbox@1.5.0")
    assert _sqlite_triggers(tmp_path / "new.sqlite3") == _CURRENT_SQLITE_TRIGGERS


def test_the_triggers_of_the_earlier_build_refuse_an_adapter_version_receipt(tmp_path: Path) -> None:
    """The earlier database is what the next test starts from: it refuses the new kind."""
    database = tmp_path / "earlier.sqlite3"
    _earlier_sqlite_database(database)

    assert _sqlite_triggers(database) == set(_EARLIER_SQLITE_TRIGGERS)
    with sqlite3.connect(database) as connection, pytest.raises(sqlite3.IntegrityError, match=_REFUSAL):
        connection.execute(_INSERT_RECEIPT.format(receipt_id="m-1", kind="adapter_version", run_id="NULL"))


@pytest.mark.parametrize("with_first_generation", [False, True])
def test_a_sqlite_database_of_an_earlier_build_accepts_an_adapter_version_receipt_after_the_start(
    tmp_path: Path,
    with_first_generation: bool,  # noqa: FBT001 - one parametrized dimension.
) -> None:
    """The start of this build replaces the earlier triggers, and the new ones still refuse an inconsistent receipt."""
    database = tmp_path / "earlier.sqlite3"
    _earlier_sqlite_database(database, with_first_generation=with_first_generation)

    projection = ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    stored, created = projection.reserve_mutation(_adapter_receipt())

    assert created
    assert stored.resource_kind == "adapter_version"
    assert _sqlite_triggers(database) == _CURRENT_SQLITE_TRIGGERS
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match=_REFUSAL):
            connection.execute(_INSERT_RECEIPT.format(receipt_id="m-2", kind="adapter_version", run_id="'run-1'"))
        with pytest.raises(sqlite3.IntegrityError, match=_REFUSAL):
            connection.execute(_INSERT_RECEIPT.format(receipt_id="m-3", kind="adapter", run_id="NULL"))


def test_a_second_start_keeps_the_triggers_and_the_receipts(tmp_path: Path) -> None:
    database = tmp_path / "earlier.sqlite3"
    _earlier_sqlite_database(database)
    ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects")).reserve_mutation(
        _adapter_receipt()
    )

    projection = ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    replayed, created = projection.reserve_mutation(_adapter_receipt())

    assert not created
    assert replayed.resource_kind == "adapter_version"
    assert _sqlite_triggers(database) == _CURRENT_SQLITE_TRIGGERS


def _adapter_version_sqlite_database(
    database: Path,
    triggers: dict[str, str] = _ADAPTER_VERSION_SQLITE_TRIGGERS,
    check: str = _ADAPTER_VERSION_SQLITE_CHECK,
) -> None:
    """Create a database and give it the receipt triggers of an earlier build of this branch."""
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        for name in _sqlite_triggers(database):
            connection.execute(f"DROP TRIGGER {name}")
        for name, event in triggers.items():
            connection.execute(
                f"CREATE TRIGGER {name} BEFORE {event} ON mutation_receipts FOR EACH ROW "
                f"WHEN NOT ({check}) BEGIN SELECT RAISE(ABORT, '{_REFUSAL}'); END"
            )
        connection.commit()


@pytest.mark.parametrize("kind", ["adapter_install"])
def test_a_database_with_the_adapter_version_check_accepts_an_install_receipt_after_the_start(
    tmp_path: Path, kind: str
) -> None:
    """The check that this branch gave first refuses the install kind of phase 11; the start replaces it."""
    database = tmp_path / "adapter-version.sqlite3"
    _adapter_version_sqlite_database(database)
    with sqlite3.connect(database) as connection, pytest.raises(sqlite3.IntegrityError, match=_REFUSAL):
        connection.execute(_INSERT_RECEIPT.format(receipt_id="m-1", kind=kind, run_id="NULL"))

    projection = ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    stored, created = projection.reserve_mutation(_adapter_receipt(kind=kind))

    assert created
    assert stored.resource_kind == kind
    assert _sqlite_triggers(database) == _CURRENT_SQLITE_TRIGGERS


@pytest.mark.parametrize("kind", ["adapter_source"])
def test_a_database_with_the_adapter_activation_check_accepts_an_adapter_access_receipt_after_the_start(
    tmp_path: Path, kind: str
) -> None:
    """The check of phase 11 before T159 refuses the adapter source kind."""
    database = tmp_path / "adapter-activation.sqlite3"
    _adapter_version_sqlite_database(database, _ADAPTER_ACTIVATION_SQLITE_TRIGGERS, _ADAPTER_ACTIVATION_SQLITE_CHECK)
    with sqlite3.connect(database) as connection, pytest.raises(sqlite3.IntegrityError, match=_REFUSAL):
        connection.execute(_INSERT_RECEIPT.format(receipt_id="m-1", kind=kind, run_id="NULL"))

    projection = ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    stored, created = projection.reserve_mutation(_adapter_receipt(kind=kind))

    assert created
    assert stored.resource_kind == kind
    assert _sqlite_triggers(database) == _CURRENT_SQLITE_TRIGGERS


def test_a_database_with_the_adapter_source_check_refuses_an_activation_receipt_after_the_start(
    tmp_path: Path,
) -> None:
    """FR-056 is removed (T215): the start replaces the check that accepted ``adapter_activation``."""
    database = tmp_path / "adapter-source.sqlite3"
    _adapter_version_sqlite_database(database, _ADAPTER_SOURCE_SQLITE_TRIGGERS, _ADAPTER_SOURCE_SQLITE_CHECK)
    with sqlite3.connect(database) as connection:
        connection.execute(_INSERT_RECEIPT.format(receipt_id="m-1", kind="adapter_activation", run_id="NULL"))
        connection.execute("DELETE FROM mutation_receipts")

    projection = ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    stored, created = projection.reserve_mutation(_adapter_receipt(kind="adapter_source"))

    assert (created, stored.resource_kind) == (True, "adapter_source")
    assert _sqlite_triggers(database) == _CURRENT_SQLITE_TRIGGERS
    with sqlite3.connect(database) as connection, pytest.raises(sqlite3.IntegrityError, match=_REFUSAL):
        connection.execute(_INSERT_RECEIPT.format(receipt_id="m-2", kind="adapter_activation", run_id="NULL"))
    with pytest.raises(ValidationError):
        _adapter_receipt(kind="adapter_activation")


def test_an_adapter_version_receipt_names_no_run() -> None:
    with pytest.raises(ValidationError, match="an adapter version mutation receipt cannot carry run"):
        MutationReceipt(
            receipt_id="m-1",
            actor=_ADMIN,
            key_digest="a" * 64,
            operation="adapter-register",
            request_fingerprint="f" * 64,
            reason=None,
            resource_kind="adapter_version",
            resource_id="netbox@1.5.0",
            target_run_id="run-1",
            created_at=_T0,
            updated_at=_T0,
        )


@pytest.mark.integration
def test_a_postgresql_database_of_an_earlier_build_accepts_an_adapter_version_receipt_after_the_start(
    tmp_path: Path,
) -> None:
    """The receipt check of the earlier build is replaced at start-up on PostgreSQL too."""
    schema = isolated_schema(dsn_or_skip("the earlier receipt check's PostgreSQL parameter"))
    schema.create()
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    def connect() -> Any:  # noqa: ANN401
        return PsycopgConnectionFactory(psycopg.connect)(schema.dsn)

    def constraints() -> set[str]:
        with psycopg.connect(schema.dsn) as admin:
            return {
                row[0]
                for row in admin.execute(
                    "SELECT constraint_name FROM information_schema.table_constraints "
                    "WHERE table_name = 'mutation_receipts' AND constraint_type = 'CHECK' "
                    "AND constraint_name LIKE 'mutation_receipts_%%' AND constraint_name NOT LIKE '%%not_null' "
                    "AND table_schema = %s",
                    (schema.name,),
                ).fetchall()
            }

    try:
        PostgreSQLRunStore(connect)
        assert constraints() == {_CURRENT_CONSTRAINT}
        with psycopg.connect(schema.dsn) as admin:
            admin.execute(f"ALTER TABLE mutation_receipts DROP CONSTRAINT {_CURRENT_CONSTRAINT}")
            admin.execute(
                f"ALTER TABLE mutation_receipts ADD CONSTRAINT {_EARLIER_CONSTRAINT} CHECK ({_EARLIER_CHECK})"
            )
        with psycopg.connect(schema.dsn) as admin, pytest.raises(psycopg.errors.CheckViolation):
            admin.execute(_INSERT_RECEIPT.format(receipt_id="m-1", kind="adapter_version", run_id="NULL"))

        projection = ProductProjection(PostgreSQLRunStore(connect), FileArtifactStore(tmp_path / "objects"))
        stored, created = projection.reserve_mutation(_adapter_receipt())

        assert created
        assert stored.resource_kind == "adapter_version"
        assert constraints() == {_CURRENT_CONSTRAINT}
    finally:
        schema.drop()
