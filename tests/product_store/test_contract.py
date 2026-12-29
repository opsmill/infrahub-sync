# pylint: disable=duplicate-code
# EXPECTED_PUBLIC_NAMES below intentionally mirrors infrahub_sync/product_store/__init__.py's
# __all__ as a hand-maintained, independent list; pylint's similarity checker flags that overlap.
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess  # noqa: S404 - fixed local interpreter probes restart durability.
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from itertools import count
from pathlib import Path
from threading import Barrier, Event, local
from types import SimpleNamespace
from typing import Any, Literal, cast
from unittest.mock import MagicMock

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from infrahub_sync import product_store
from infrahub_sync.configuration import CredentialConfigurationError, SyncConfiguration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.product_store import (
    ArtifactReference,
    ArtifactUnavailableError,
    AuditEvent,
    ConfigurationNameInUseError,
    ConfigurationNotFoundError,
    ConfigurationSummary,
    ConfigurationVersion,
    ConfigurationVersionAllocationError,
    DBAPIConnection,
    DuplicateArtifactError,
    DuplicateConfigurationError,
    DuplicateConfigurationNamesError,
    DuplicatePrefectExecutionError,
    DuplicateRunError,
    EarlierProductDatabaseError,
    EventDetails,
    EventFilters,
    MutationReceipt,
    PrefectExecutionLink,
    ProductProjection,
    ProductRun,
    RelatedResource,
    RunFilters,
    RunNotFoundError,
    ScheduleBranch,
    ScheduleFilters,
    ScheduleRecord,
    WriteAdmissionConflictError,
    local_product_projection,
    refuse_unusable_database,
)
from infrahub_sync.product_store import store as product_store_store
from infrahub_sync.product_store.claim_proof import ReleaseClaim, new_claim_proof, verifier
from infrahub_sync.product_store.store import (
    FileArtifactStore,
    PostgreSQLRunStore,
    S3ArtifactStore,
    SQLiteRunStore,
    _RelationalRunStore,
)
from tests.helpers.stored_credentials import create_stored_credential_names
from tests.product_store.postgresql_isolation import dsn_or_skip, isolated_schema

# This intentionally mirrors infrahub_sync/product_store/__init__.py's __all__, hand-maintained
# so a change to the module's exports has to touch this list too.
EXPECTED_PUBLIC_NAMES = {
    "MAX_CONSECUTIVE_FAILURES",
    "NO_SAVED_PLAN_MESSAGE",
    "PLAN_ARTIFACT_ID",
    "SCHEDULE_START_OPERATION",
    "SCHEDULE_STOPPED_EVENT_TYPE",
    "WRITE_PURPOSES",
    "Account",
    "AccountIdentifierAllocationError",
    "AccountNameTakenError",
    "AccountNotActiveError",
    "AccountSession",
    "AccountToken",
    # The install and the history of an adapter version (spec 031, T131, T215).
    "ActiveVersion",
    "AdapterAction",
    "AdapterVersionActiveError",
    "HistoryEntry",
    "HistoryFinding",
    "HistoryPage",
    "InstallSource",
    "InvalidConfiguration",
    "InvalidVersion",
    "AccountTokenNameTakenError",
    "AdapterFileKeyError",
    "AdapterVersion",
    "AdapterVersionChange",
    "AdapterVersionExistsError",
    "AdapterVersionNotFoundError",
    "AdapterVersionPage",
    "ApplyProgress",
    "ApplyProgressSave",
    "ArtifactReference",
    "ArtifactUnavailableError",
    "AuditEvent",
    "AutomaticResume",
    "AutomaticResumeReason",
    "AutomaticResumeState",
    "BaselineWriteback",
    "BootstrapRecord",
    "BranchReviewKept",
    "BranchReviewOutcome",
    "ConfigurationBaseline",
    "ConfigurationNameInUseError",
    "ConfigurationNotFoundError",
    "ConfigurationPage",
    "ConfigurationSummary",
    "ConfigurationVersion",
    "ConfigurationVersionAllocationError",
    "ConfigurationVersionPage",
    "ConfigurationVersionSummary",
    "CredentialIdentifierAllocationError",
    "CredentialInUseError",
    "CredentialNameTakenError",
    "CredentialUse",
    "DBAPIConnection",
    "DuplicateArtifactError",
    "DuplicateConfigurationError",
    "DuplicateConfigurationNamesError",
    "DuplicateCredentialError",
    "EnvironmentAccountConflictError",
    "DuplicatePrefectExecutionError",
    "DuplicateRunError",
    "EarlierProductDatabaseError",
    "EventDetails",
    "EventFilters",
    "EventOrder",
    "EventPage",
    "ExecutionFinishWriteback",
    "ExecutionMergeWriteback",
    "ExecutionWriteback",
    "LookupResult",
    "MutationReceipt",
    "NewAdapterVersion",
    "AdapterSource",
    "AdapterSourceExistsError",
    "AdapterSourceNotFoundError",
    "EncryptedValue",
    "PrefectExecutionLink",
    "PrimaryResource",
    "ProductProjection",
    "ProductStoreProviderError",
    "ProductRun",
    "ReceiptAnswer",
    "ReceiptClaimLostError",
    "RelatedResource",
    "ResolvedCredential",
    "RunAdapterUse",
    "RunFilters",
    "RunNotFoundError",
    "RunPage",
    "RunReference",
    "S3Client",
    "ScheduleBranch",
    "ScheduleChangedError",
    "ScheduleDeletedError",
    "ScheduleExistsForConfigurationError",
    "ScheduleFilters",
    "ScheduleNameInUseError",
    "ScheduleNotFoundError",
    "SchedulePage",
    "ScheduleRecord",
    "ScheduleSettingChange",
    "ScheduleTransitionError",
    "ScheduleVersionNotValidForAdapterError",
    "ScheduledStartAlreadyRecordedError",
    "ScheduledStartDecision",
    "ScheduledStartNotRun",
    "ScheduledStartResult",
    "ScheduledStartRun",
    "SignInAttempt",
    "SignInAttemptsFullError",
    "StoredCredential",
    "StoredCredentialInvalidError",
    "StoredCredentialNotFoundError",
    "StoredCredentialPage",
    "StoredCredentialRevision",
    "VersionCredentialsMissingError",
    "WriteAdmissionConflictError",
    "local_product_projection",
    "production_product_projection",
    "read_bootstrap_record",
    "read_setup_hash",
    "receipt_claim_time",
    "refuse_unusable_database",
    "run_apply_progress",
    "write_bootstrap_record",
}


_POSTGRESQL_EMULATION_CONSTRAINTS_TABLE = "_fake_postgresql_constraints"


class _CursorAdapter:
    """DB-API cursor over a literal SQLite file for the ``%s``-placeholder "postgresql-emulated" profile.

    This profile runs on SQLite, not a PostgreSQL server; real-server coverage lives in the
    ``integration``-marked cases that use ``PRODUCT_STORE_TEST_POSTGRESQL_DSN``.

    Genuine CRUD statements pass straight through with ``%s`` translated to ``?``, so every
    contract test below still exercises a real database engine. SQLite has neither
    ``information_schema`` nor ``ALTER TABLE ... ADD CONSTRAINT``, so this adapter emulates
    only the PostgreSQL-only statements the store's dialect-specific schema bootstrap issues:
    the two catalog reads (constraints, and a table's columns), ``ADD CONSTRAINT`` and
    ``DROP CONSTRAINT IF EXISTS``. It does
    not model transactional DDL or abort-on-error (see
    ``_FakePostgreSQLDatabase`` for the fake that does, used to prove the bootstrap fix itself).
    """

    def __init__(self, cursor: sqlite3.Cursor) -> None:
        self._cursor = cursor
        self._fake_rows: tuple[tuple[Any, ...], ...] | None = None

    def execute(self, operation: str, parameters: Sequence[Any] = ()):
        self._fake_rows = None
        stripped = operation.strip()
        if "information_schema.columns" in stripped:
            # The column names of one table, as the start-up check of an earlier database reads them.
            self._cursor.execute("SELECT name FROM pragma_table_info(?)", (parameters[0],))
            self._fake_rows = tuple(self._cursor.fetchall())
            return self
        if "information_schema.table_constraints" in stripped:
            self._cursor.execute(
                f"SELECT 1 FROM {_POSTGRESQL_EMULATION_CONSTRAINTS_TABLE} WHERE constraint_name = ?",  # noqa: S608
                (parameters[-1],),
            )
            self._fake_rows = tuple(self._cursor.fetchall())
            return self
        if "ADD CONSTRAINT" in stripped:
            constraint_name = stripped.split("ADD CONSTRAINT", 1)[1].split()[0]
            try:
                self._cursor.execute(
                    f"INSERT INTO {_POSTGRESQL_EMULATION_CONSTRAINTS_TABLE} (constraint_name) VALUES (?)",  # noqa: S608
                    (constraint_name,),
                )
            except sqlite3.IntegrityError as exc:
                raise _FakeDriverError(sqlstate="42710") from exc
            return self
        if "DROP CONSTRAINT IF EXISTS" in stripped:
            # The start-up of a later build drops the named check of an earlier build (T268).
            constraint_name = stripped.split("DROP CONSTRAINT IF EXISTS", 1)[1].split()[0]
            self._cursor.execute(
                f"DELETE FROM {_POSTGRESQL_EMULATION_CONSTRAINTS_TABLE} WHERE constraint_name = ?",  # noqa: S608
                (constraint_name,),
            )
            return self
        if "pg_advisory_xact_lock" in stripped:
            # SQLite already serializes writers; the schema-initialization lock has no
            # SQLite counterpart to emulate.
            return self
        stripped = stripped.replace(
            "CAST(submitted_at AS TIMESTAMPTZ)",
            "infrahub_sync_execution_timestamp_microseconds(submitted_at)",
        )
        stripped = stripped.replace(
            "CAST(%s AS TIMESTAMPTZ)",
            "infrahub_sync_execution_timestamp_microseconds(?)",
        )
        # PostgreSQL's byte-order collation; SQLite's is BINARY.
        stripped = stripped.replace('COLLATE "C"', "COLLATE BINARY")
        self._cursor.execute(stripped.replace("%s", "?"), parameters)
        return self

    @property
    def rowcount(self) -> int:
        if self._fake_rows is not None:
            return len(self._fake_rows)
        return self._cursor.rowcount

    def fetchone(self):
        if self._fake_rows is not None:
            return self._fake_rows[0] if self._fake_rows else None
        return self._cursor.fetchone()

    def fetchall(self):
        if self._fake_rows is not None:
            return self._fake_rows
        return self._cursor.fetchall()

    def close(self) -> None:
        self._cursor.close()


class _ConnectionAdapter:
    def __init__(self, path: Path) -> None:
        self._connection = sqlite3.connect(path)
        self._connection.create_function("clock_timestamp", 0, lambda: datetime.now(UTC).isoformat())
        # The install transaction notifies the workers on PostgreSQL (spec 031, T254); SQLite has no `pg_notify`.
        self._connection.create_function("pg_notify", 2, lambda _channel, _payload: None)
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.create_function(
            "infrahub_sync_execution_timestamp_microseconds",
            1,
            product_store_store._execution_timestamp_microseconds,
            deterministic=True,
        )
        self._connection.execute(
            f"CREATE TABLE IF NOT EXISTS {_POSTGRESQL_EMULATION_CONSTRAINTS_TABLE} (constraint_name TEXT PRIMARY KEY)"
        )
        self._connection.commit()

    def cursor(self) -> _CursorAdapter:
        return _CursorAdapter(self._connection.cursor())

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


class _FakeDriverError(Exception):
    def __init__(
        self,
        *,
        sqlstate: str | None = None,
        pgcode: str | None = None,
        diagnostic_sqlstate: str | None = None,
    ) -> None:
        super().__init__("fake database error")
        self.sqlstate = sqlstate
        self.pgcode = pgcode
        self.diag = SimpleNamespace(sqlstate=diagnostic_sqlstate)


class _FakeSQLiteIntegrityError(sqlite3.IntegrityError):
    sqlite_errorcode: int


class _FakeS3:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def put(self, *, bucket: str, key: str, data: bytes, if_absent: bool = False) -> None:
        marker = (bucket, key)
        if if_absent and marker in self.objects:
            raise DuplicateArtifactError(key)
        self.objects[marker] = data

    def get(self, *, bucket: str, key: str) -> bytes | None:
        return self.objects.get((bucket, key))

    def head(self, *, bucket: str, key: str) -> int | None:
        stored = self.objects.get((bucket, key))
        return None if stored is None else len(stored)

    def get_bounded(self, *, bucket: str, key: str, limit: int) -> bytes | None:
        stored = self.objects.get((bucket, key))
        return None if stored is None else stored[: limit + 1]

    def copy(self, *, bucket: str, source: str, destination: str) -> None:
        self.objects[bucket, destination] = self.objects[bucket, source]

    def delete(self, *, bucket: str, key: str) -> None:
        self.objects.pop((bucket, key), None)


class _FailingFileStore(FileArtifactStore):
    def _publication_checkpoint(self) -> None:  # noqa: PLR6301 - overrides the provider fault seam.
        msg = "injected interruption"
        raise OSError(msg)


class _FailingS3Store(S3ArtifactStore):
    def _publication_checkpoint(self) -> None:  # noqa: PLR6301 - overrides the provider fault seam.
        msg = "injected interruption"
        raise OSError(msg)


class _FailingMarkSQLiteStore(SQLiteRunStore):
    def mark_artifact_published(self, reference: ArtifactReference) -> None:  # noqa: ARG002, PLR6301
        msg = "injected mark failure"
        raise OSError(msg)


class _FailingMarkPostgreSQLStore(PostgreSQLRunStore):
    def mark_artifact_published(self, reference: ArtifactReference) -> None:  # noqa: ARG002, PLR6301
        msg = "injected mark failure"
        raise OSError(msg)


class _CountingArtifactStore:
    def __init__(self, store: FileArtifactStore | S3ArtifactStore) -> None:
        self._store = store
        self.publish_calls = 0

    def publish(self, reference: ArtifactReference, data: bytes) -> None:
        self.publish_calls += 1
        self._store.publish(reference, data)

    def lookup(self, reference: ArtifactReference) -> product_store.LookupResult[bytes]:
        return self._store.lookup(reference)

    def read_bounded(self, reference: ArtifactReference, *, limit: int) -> product_store.LookupResult[bytes]:
        return self._store.read_bounded(reference, limit=limit)

    def put_object_if_absent(self, key: str, data: bytes) -> None:
        self._store.put_object_if_absent(key, data)

    def object_size(self, key: str) -> int | None:
        return self._store.object_size(key)

    def read_object_bounded(self, key: str, *, limit: int) -> bytes | None:
        return self._store.read_object_bounded(key, limit=limit)

    def delete_object(self, key: str) -> None:
        self._store.delete_object(key)


class _PositionConflictOnceSQLiteStore(SQLiteRunStore):
    def __init__(self, database: Path) -> None:
        self.insert_calls = 0
        super().__init__(database)

    def _insert_prefect_execution(self, cursor, run_id, link, position, *, mutation_receipt_id=None):
        self.insert_calls += 1
        if self.insert_calls == 1:
            error = _FakeSQLiteIntegrityError("synthetic position race")
            error.sqlite_errorcode = 2067
            raise error
        return super()._insert_prefect_execution(
            cursor, run_id, link, position, mutation_receipt_id=mutation_receipt_id
        )


class _ChildConflictSQLiteStore(SQLiteRunStore):
    def _insert_prefect_execution(self, cursor, run_id, link, position, *, mutation_receipt_id=None):  # noqa: PLR6301
        _ = cursor, run_id, link, position, mutation_receipt_id
        error = _FakeSQLiteIntegrityError("synthetic child uniqueness failure")
        error.sqlite_errorcode = 2067
        raise error


class _AlwaysConflictingConfigurationVersionStore(SQLiteRunStore):
    """Forces every configuration-version insert to lose the race, deterministically
    exhausting ``_CONFIGURATION_VERSION_ATTEMPTS`` without needing real concurrency."""

    def _insert_configuration_version_row(self, cursor, version, **_registration: object):  # noqa: ARG002, PLR6301
        error = _FakeSQLiteIntegrityError("synthetic version race")
        error.sqlite_errorcode = 2067
        raise error


class _RoundCountingSQLiteStore(SQLiteRunStore):
    """Records, per calling thread, how many insert attempts the current
    ``add_configuration_version`` call has made -- the observable a mutant that retries
    before re-querying by checksum inflates without changing any other observable."""

    def __init__(self, database: Path) -> None:
        self.version_insert_rounds = local()
        super().__init__(database)

    def _insert_configuration_version_row(self, cursor, version, **registration: str | None) -> None:
        self.version_insert_rounds.count = getattr(self.version_insert_rounds, "count", 0) + 1
        super()._insert_configuration_version_row(cursor, version, **registration)


class _RoundCountingPostgreSQLRunStore(PostgreSQLRunStore):
    """PostgreSQL-profile counterpart of ``_RoundCountingSQLiteStore``."""

    def __init__(self, connect) -> None:
        self.version_insert_rounds = local()
        super().__init__(connect)

    def _insert_configuration_version_row(self, cursor, version, **registration: str | None) -> None:
        self.version_insert_rounds.count = getattr(self.version_insert_rounds, "count", 0) + 1
        super()._insert_configuration_version_row(cursor, version, **registration)


class _DeleteBeforeFinishSQLiteStore(SQLiteRunStore):
    def __init__(self, database: Path) -> None:
        self._database = database
        super().__init__(database)

    def finish(  # noqa: PLR0913
        self,
        run_id: str,
        *,
        phase: str,
        outcome: str,
        finished_at: datetime,
        summary: Mapping[str, Any],
        results: Mapping[str, Any],
    ) -> None:
        with sqlite3.connect(self._database) as connection:
            connection.execute("DELETE FROM product_runs WHERE run_id = ?", (run_id,))
        super().finish(
            run_id,
            phase=phase,
            outcome=outcome,
            finished_at=finished_at,
            summary=summary,
            results=results,
        )


class _NoHydratingLookupSQLiteStore(SQLiteRunStore):
    def lookup(self, run_id: str):  # noqa: PLR6301 - override is the assertion seam.
        msg = f"unexpected hydration for {run_id}"
        raise AssertionError(msg)


class _ManifestRaceS3(_FakeS3):
    def put(self, *, bucket: str, key: str, data: bytes, if_absent: bool = False) -> None:
        if if_absent:
            self.objects[bucket, key] = b"winner"
            raise DuplicateArtifactError(key)
        super().put(bucket=bucket, key=key, data=data, if_absent=if_absent)


class _CleanupFailingS3(_FakeS3):
    def delete(self, *, bucket: str, key: str) -> None:  # noqa: ARG002, PLR6301
        msg = "injected cleanup failure"
        raise OSError(msg)


class _CopyAndCleanupFailingS3(_CleanupFailingS3):
    def copy(self, *, bucket: str, source: str, destination: str) -> None:  # noqa: ARG002, PLR6301
        msg = "injected copy failure"
        raise ConnectionError(msg)


def _connect(path: Path):
    return lambda: _ConnectionAdapter(path)


def _bootstrap_connection(failure: BaseException | None = None) -> MagicMock:
    connection = MagicMock()
    if failure is not None:
        connection.cursor.return_value.execute.side_effect = failure
    return connection


def _run(run_id: str = "run-001", *, links: tuple[PrefectExecutionLink, ...] = ()) -> ProductRun:
    return ProductRun(
        run_id=run_id,
        operation="plan",
        configuration_reference="sha256:configuration",
        actor="operator@example.com",
        audit_links=("ticket:change-42",),
        started_at=datetime(2026, 8, 8, 12, tzinfo=UTC),
        phase="planning",
        prefect_executions=links,
    )


def test_registered_run_binding_is_all_or_none_and_survives_restart(tmp_path: Path) -> None:
    """A registered run retains its exact immutable sync configuration identity."""
    started_at = datetime(2026, 8, 8, 12, tzinfo=UTC)
    bound = ProductRun(
        run_id="bound-run-001",
        operation="plan",
        configuration_reference="config-001@1",
        config_id="config-001",
        registry_version=1,
        configuration_checksum="a" * 64,
        started_at=started_at,
        phase="accepted",
    )
    assert bound.configuration_binding == ("config-001", 1, "a" * 64)
    with pytest.raises(ValueError, match="configuration binding"):
        ProductRun(
            run_id="partial-run-001",
            operation="plan",
            configuration_reference="config-001@1",
            config_id="config-001",
            started_at=started_at,
            phase="accepted",
        )

    projection = local_product_projection(tmp_path)
    projection.create_run(bound)
    restarted = local_product_projection(tmp_path).lookup_run("bound-run-001").value
    assert restarted is not None
    assert restarted.configuration_binding == bound.configuration_binding


def _artifact_reference(
    data: bytes = b"{}",
    *,
    object_basename: str = "data",
    manifest_basename: str = "manifest.json",
    separate_manifest_directory: bool = False,
) -> ArtifactReference:
    digest = sha256(data).hexdigest()
    base = f"runs/run-001/artifacts/plan/{digest}"
    return ArtifactReference(
        artifact_id="plan",
        run_id="run-001",
        kind="plan",
        media_type="application/json",
        digest=digest,
        size=len(data),
        object_key=f"{base}/{object_basename}",
        manifest_key=f"{base}{'/manifest' if separate_manifest_directory else ''}/{manifest_basename}",
        created_at=datetime.now(UTC),
    )


def _receipt(  # noqa: PLR0913 - receipt factory exposes contract dimensions.
    receipt_id: str = "mutation-001",
    *,
    run_id: str = "run-001",
    reason: str = "operator requested a plan",
    client_key: str = "client-key",
    operation: str = "plan",
    target_run_id: str | None = None,
) -> MutationReceipt:
    now = datetime(2026, 8, 10, 12, tzinfo=UTC)
    return MutationReceipt(
        receipt_id=receipt_id,
        actor="operator@example.com",
        key_digest=sha256(client_key.encode()).hexdigest(),
        operation=operation,
        target_run_id=target_run_id,
        request_fingerprint=sha256(f"canonical-request:{operation}:{target_run_id}".encode()).hexdigest(),
        reason=reason,
        resource_id=run_id,
        run_id=run_id,
        prefect_key=sha256(receipt_id.encode()).hexdigest(),
        created_at=now,
        updated_at=now,
    )


_APPEND_ORDINAL = count(1)
_STAGE_OPERATIONS = ("plan", "verify", "apply", "sync")


def _append_execution(
    target: ProductProjection | _RelationalRunStore,
    run_id: str,
    link: PrefectExecutionLink,
    *,
    allocate_attempt: bool = False,
    secrets: Sequence[str] = (),
) -> PrefectExecutionLink:
    """Reserve the mutation receipt that owns one execution append, then append it.

    Every execution belongs to exactly one still-unresolved submission, so a case that
    wants a link has to name the receipt that asked for it. A purpose outside the four
    stages is owned by a cancellation receipt, the one kind the stage arbitration leaves
    alone.
    """
    ordinal = next(_APPEND_ORDINAL)
    receipt = _receipt(
        f"m-append-{ordinal}",
        run_id=run_id,
        client_key=f"append-key-{ordinal}",
        operation=link.purpose if link.purpose in _STAGE_OPERATIONS else "cancel",
    )
    if isinstance(target, ProductProjection):
        target.reserve_mutation(receipt)
        return target.add_prefect_execution(
            run_id, link, receipt_id=receipt.receipt_id, allocate_attempt=allocate_attempt, secrets=secrets
        )
    target.reserve_mutation(receipt, None)
    return target.add_prefect_execution(run_id, link, receipt_id=receipt.receipt_id, allocate_attempt=allocate_attempt)


def _configuration_declaration(*, credentials: bool = True, **settings_overrides: object) -> dict[str, Any]:
    """Return a sync configuration whose blocks each name a stored credential; `credentials=False` names none."""
    settings: dict[str, object] = {"url": "https://demo.netbox.dev"}
    settings.update(settings_overrides)
    source: dict[str, object] = {"name": "netbox", "credential": "netbox-token", "settings": settings}
    destination: dict[str, object] = {
        "name": "infrahub",
        "credential": "infrahub-token",
        "settings": {"url": "http://localhost:8000"},
    }
    if "token" in settings_overrides or not credentials:
        # A block that names a stored credential declares no token setting, so this block names none.
        del source["credential"]
    if not credentials:
        del destination["credential"]
    return {
        "format_version": 1,
        "configuration": {
            "name": "from-netbox",
            "source": source,
            "destination": destination,
            "order": [],
            "schema_mapping": [],
            "diffsync_flags": [],
            "incremental": None,
        },
        "configuration_metadata": {"adapter_api_version": 1},
    }


def _with_named_credentials(projection: ProductProjection) -> ProductProjection:
    """Write the two credentials that `_configuration_declaration` names into the store, and return the store."""
    create_stored_credential_names(projection, "netbox-token", "infrahub-token")
    return projection


def _sync_configuration(*, credentials: bool = True, **settings_overrides: object) -> SyncConfiguration:
    return SyncConfiguration.model_validate(_configuration_declaration(credentials=credentials, **settings_overrides))


def _configuration_name(provider: ProductProjection, config_id: str) -> str | None:
    summary = provider.lookup_configuration(config_id).value
    assert summary is not None
    return summary.name


def _named_sync_configuration(
    name: str, *, credentials: bool = False, **settings_overrides: object
) -> SyncConfiguration:
    """Return the sync configuration with another name: a name is unique among configurations.

    Its blocks name no stored credential unless ``credentials`` is set, so it registers in a
    store that holds none.
    """
    declaration = _configuration_declaration(credentials=credentials, **settings_overrides)
    declaration["configuration"]["name"] = name
    return SyncConfiguration.model_validate(declaration)


def test_public_surface_is_exactly_the_supported_contract() -> None:
    assert set(product_store.__all__) == EXPECTED_PUBLIC_NAMES


def test_generate_config_id_shares_the_run_id_generator(monkeypatch: pytest.MonkeyPatch) -> None:
    """The registry must not maintain a second, independently-drifting implementation of the
    run ID scheme: it delegates to ``generate_run_id`` so a change to the shared scheme is
    automatically reflected here too, instead of a docstring claim nothing enforces."""
    monkeypatch.setattr(product_store_store, "generate_run_id", lambda: "sentinel-generated-id")

    assert product_store_store._generate_config_id() == "sentinel-generated-id"


@pytest.mark.parametrize(
    "error",
    [
        _FakeDriverError(sqlstate="23505"),
        _FakeDriverError(pgcode="23505"),
        _FakeDriverError(diagnostic_sqlstate="23505"),
    ],
)
def test_postgresql_unique_violation_exposure_is_recognized(error: BaseException) -> None:
    assert product_store_store._is_unique_violation(error)


@pytest.mark.parametrize("sqlstate", ["23502", "23503"])
def test_postgresql_non_unique_integrity_errors_are_not_duplicates(sqlstate: str) -> None:
    assert not product_store_store._is_unique_violation(
        _FakeDriverError(sqlstate=sqlstate, pgcode=sqlstate, diagnostic_sqlstate=sqlstate)
    )


@pytest.mark.parametrize("sqlstate", ["23505", "42P07", "42710"])
def test_postgresql_schema_bootstrap_retries_only_duplicate_catalog_conflicts(sqlstate: str) -> None:
    conflicted = _bootstrap_connection(_FakeDriverError(sqlstate=sqlstate))
    successful = _bootstrap_connection()
    connections = [conflicted, successful]

    PostgreSQLRunStore(lambda: connections.pop(0))

    assert not connections
    conflicted.rollback.assert_called_once_with()
    conflicted.close.assert_called_once_with()
    successful.commit.assert_called_once_with()
    successful.close.assert_called_once_with()


def test_postgresql_schema_bootstrap_retries_a_deadlock_with_a_running_writer() -> None:
    """A writer that takes `product_runs` then `prefect_executions` can deadlock a starting
    process, which holds the opposite order; PostgreSQL aborts one side with 40P01."""
    deadlocked = _bootstrap_connection(_FakeDriverError(sqlstate="40P01"))
    successful = _bootstrap_connection()
    connections = [deadlocked, successful]

    PostgreSQLRunStore(lambda: connections.pop(0))

    assert not connections
    deadlocked.rollback.assert_called_once_with()
    deadlocked.close.assert_called_once_with()
    successful.commit.assert_called_once_with()


def test_postgresql_schema_bootstrap_does_not_swallow_other_ddl_failures() -> None:
    connection = _bootstrap_connection(_FakeDriverError(sqlstate="42501"))

    with pytest.raises(_FakeDriverError):
        PostgreSQLRunStore(lambda: connection)

    connection.rollback.assert_called_once_with()
    connection.cursor.return_value.close.assert_called_once_with()
    connection.close.assert_called_once_with()


@pytest.mark.parametrize(
    "duplicate_parameters",
    [
        ("primary", "other-unique", "present"),
        ("other-primary", "unique", "present"),
    ],
)
def test_sqlite_primary_key_and_unique_constraint_failures_are_duplicates(
    duplicate_parameters: tuple[str, str, str],
) -> None:
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute(
            "CREATE TABLE example (primary_value TEXT PRIMARY KEY, unique_value TEXT UNIQUE, required TEXT NOT NULL)"
        )
        connection.execute("INSERT INTO example VALUES (?, ?, ?)", ("primary", "unique", "present"))

        with pytest.raises(sqlite3.IntegrityError) as exc_info:
            connection.execute("INSERT INTO example VALUES (?, ?, ?)", duplicate_parameters)

        assert product_store_store._is_unique_violation(exc_info.value)
    finally:
        connection.close()


@pytest.mark.parametrize("error_code", [1555, 2067])
def test_sqlite_unique_constraint_codes_are_duplicates(error_code: int) -> None:
    error = _FakeSQLiteIntegrityError("synthetic SQLite integrity error")
    error.sqlite_errorcode = error_code

    assert product_store_store._is_unique_violation(error)


@pytest.fixture(params=("local", "postgresql-emulated"))
def provider(request, tmp_path: Path) -> ProductProjection:
    if request.param == "local":
        return _with_named_credentials(
            ProductProjection(
                SQLiteRunStore(tmp_path / "local.sqlite3"),
                FileArtifactStore(tmp_path / "objects"),
            )
        )
    fake_s3 = _FakeS3()
    return _with_named_credentials(
        ProductProjection(
            PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3")),
            S3ArtifactStore(fake_s3, bucket="product-artifacts", prefix="contract"),
        )
    )


_PROFILES_WITH_POSTGRESQL = ("local", "postgresql-emulated", pytest.param("postgresql", marks=pytest.mark.integration))


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def redaction_provider(request, tmp_path: Path) -> Iterator[ProductProjection]:
    """The ``provider`` profiles plus a real PostgreSQL server, for the redaction boundary.

    The ``postgresql`` parameter needs ``PRODUCT_STORE_TEST_POSTGRESQL_DSN`` and runs each case
    in its own generated schema, dropped afterwards.
    """
    yield from _projection_profile(request.param, tmp_path, "the redaction contract's PostgreSQL parameter")


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def listing_provider(request, tmp_path: Path) -> Iterator[ProductProjection]:
    """The ``provider`` profiles plus a real PostgreSQL server, for the run list's SQL."""
    for projection in _projection_profile(request.param, tmp_path, "the run list's PostgreSQL parameter"):
        yield _with_named_credentials(projection)


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def name_provider(request, tmp_path: Path) -> Iterator[ProductProjection]:
    """The ``provider`` profiles plus a real PostgreSQL server, for the unique configuration name."""
    for projection in _projection_profile(request.param, tmp_path, "the configuration name's PostgreSQL parameter"):
        yield _with_named_credentials(projection)


def _projection_profile(profile: str, tmp_path: Path, purpose: str) -> Iterator[ProductProjection]:
    """Yield one projection profile; a real PostgreSQL case runs in its own dropped schema."""
    if profile == "local":
        yield ProductProjection(SQLiteRunStore(tmp_path / "local.sqlite3"), FileArtifactStore(tmp_path / "objects"))
        return
    if profile == "postgresql-emulated":
        yield ProductProjection(
            PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3")),
            S3ArtifactStore(_FakeS3(), bucket="product-artifacts", prefix="contract"),
        )
        return
    schema = isolated_schema(dsn_or_skip(purpose))
    schema.create()
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    try:
        yield ProductProjection(
            PostgreSQLRunStore(lambda: PsycopgConnectionFactory(psycopg.connect)(schema.dsn)),
            FileArtifactStore(tmp_path / "objects"),
        )
    finally:
        schema.drop()


def test_zero_link_run_round_trip(provider: ProductProjection) -> None:
    expected = _run()
    provider.create_run(expected)

    result = provider.lookup_run(expected.run_id)

    assert result.available
    assert result.value == expected
    assert result.value is not None
    assert result.value.prefect_executions == ()


def test_mutation_reservation_atomically_creates_one_run_and_replays_on_sqlite_and_emulated_postgresql(
    provider: ProductProjection,
) -> None:
    receipt = _receipt()

    first, created = provider.reserve_mutation(receipt, run=_run())
    replay_request = _receipt("mutation-002", run_id="run-never-created")
    replay, replay_created = provider.reserve_mutation(replay_request, run=_run("run-never-created"))

    assert created is True
    assert replay_created is False
    assert replay == first
    assert provider.lookup_run("run-001").value == _run()
    assert provider.lookup_run("run-never-created").reason == "run-not-found"


@pytest.mark.parametrize("profile", [("sqlite",), ("postgresql",)])
def test_receipt_storage_allows_configuration_receipts_and_enforces_resource_identity(
    tmp_path: Path, profile: tuple[str]
) -> None:
    """Receipt storage holds run and configuration receipts without inventing run identifiers for configs."""
    database = tmp_path / f"{profile[0]}.sqlite3"
    records = SQLiteRunStore(database) if profile[0] == "sqlite" else PostgreSQLRunStore(_connect(database))
    projection = ProductProjection(records, FileArtifactStore(tmp_path / f"{profile[0]}-objects"))
    run_receipt = _receipt()
    projection.reserve_mutation(run_receipt, run=_run())
    restored = projection.lookup_mutation(run_receipt.actor, run_receipt.key_digest)
    assert restored.value is not None
    assert restored.value.resource_kind == "run"
    assert restored.value.resource_id == run_receipt.run_id
    assert restored.value.run_id == run_receipt.run_id
    assert restored.value.prefect_key == run_receipt.prefect_key

    restarted = ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "restarted-objects"))
    after_restart = restarted.lookup_mutation(run_receipt.actor, run_receipt.key_digest)
    assert after_restart.value is not None
    assert after_restart.value.run_id == run_receipt.run_id
    assert after_restart.value.prefect_key == run_receipt.prefect_key

    now = datetime(2026, 8, 10, 12, tzinfo=UTC)
    configuration_receipt = MutationReceipt(
        receipt_id="configuration-mutation-001",
        actor="operator@example.com",
        key_digest=sha256(b"configuration-key").hexdigest(),
        operation="register-config",
        request_fingerprint=sha256(b"configuration-request").hexdigest(),
        reason="operator registered a configuration",
        resource_kind="configuration",
        resource_id="configs",
        created_at=now,
        updated_at=now,
    )
    reserved, created = projection.reserve_mutation(configuration_receipt)
    assert created is True
    assert reserved.run_id is None
    assert reserved.prefect_key is None
    assert reserved.flow_run_id is None
    schema = sqlite3.connect(database)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            schema.execute(
                "UPDATE mutation_receipts SET resource_kind = 'configuration' WHERE receipt_id = ?",
                (run_receipt.receipt_id,),
            )
    finally:
        schema.close()


def test_fresh_sqlite_receipt_resource_invariant_rejects_mixed_direct_write(tmp_path: Path) -> None:
    """The fresh schema enforces the configuration/run shape of a mutation receipt."""
    database = tmp_path / "fresh.sqlite3"
    SQLiteRunStore(database)
    connection = sqlite3.connect(database)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO mutation_receipts (receipt_id, actor, key_digest, operation, request_fingerprint, reason, "
                "resource_kind, resource_id, run_id, prefect_key, state, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "mixed-receipt",
                    "operator",
                    "a" * 64,
                    "register-config",
                    "b" * 64,
                    "test direct write",
                    "configuration",
                    "configs",
                    "run-001",
                    "c" * 64,
                    "reserved",
                    "2026-08-10T12:00:00+00:00",
                    "2026-08-10T12:00:00+00:00",
                ),
            )
    finally:
        connection.close()


def test_sqlite_concurrent_mutation_reservation_creates_exactly_one_product_run(tmp_path: Path) -> None:
    projection = local_product_projection(tmp_path.resolve())

    def reserve(position: int) -> tuple[MutationReceipt, bool]:
        receipt = _receipt(f"mutation-{position:03d}", run_id=f"run-{position:03d}")
        return projection.reserve_mutation(receipt, run=_run(f"run-{position:03d}"))

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(reserve, range(8)))

    assert sum(created for _, created in results) == 1
    winning_run_ids = {receipt.run_id for receipt, _ in results}
    assert len(winning_run_ids) == 1
    winning_run_id = winning_run_ids.pop()
    assert winning_run_id is not None
    assert projection.lookup_run(winning_run_id).available


def test_write_capable_mutation_admission_is_atomic_on_sqlite_and_emulated_postgresql(
    provider: ProductProjection,
) -> None:
    """One admission wins; the loser keeps a receipt carrying its own stored refusal."""
    provider.create_run(_run())

    def reserve(position: int) -> str:
        receipt = _receipt(
            f"apply-{position}",
            client_key=f"apply-key-{position}",
            operation="apply",
            target_run_id="run-001",
        )
        reserved, _created = provider.reserve_mutation(receipt, admit_write=True)
        return "refused" if reserved.state == "accepted" else "admitted"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(reserve, range(2)))

    assert sorted(outcomes) == ["admitted", "refused"]
    receipts = [
        provider.lookup_mutation("operator@example.com", sha256(f"apply-key-{position}".encode()).hexdigest())
        for position in range(2)
    ]
    assert all(receipt.available for receipt in receipts), "both requests keep a durable answer"
    assert sum(receipt.value.state == "reserved" for receipt in receipts if receipt.value is not None) == 1


def test_write_admission_exact_receipt_replay_precedes_the_run_conflict(provider: ProductProjection) -> None:
    provider.create_run(_run())
    receipt = _receipt(
        "apply-001",
        client_key="apply-key",
        operation="apply",
        target_run_id="run-001",
    )

    admitted, created = provider.reserve_mutation(receipt, admit_write=True)
    replayed, replay_created = provider.reserve_mutation(
        receipt.model_copy(update={"receipt_id": "apply-002"}), admit_write=True
    )

    assert created is True
    assert replay_created is False
    assert replayed == admitted


def test_receipt_completion_and_audit_are_durable_and_secret_safe(provider: ProductProjection) -> None:
    token = "token-canary-value"  # noqa: S105 - deliberate non-secret boundary canary.
    receipt = _receipt(reason=f"requested with {token}")
    reserved, created = provider.reserve_mutation(receipt, run=_run(), secrets=(token,))
    assert created
    assert reserved.reason == "requested with ***"

    completed = provider.complete_mutation(
        reserved.receipt_id,
        response_status=202,
        response_body={"run_id": "run-001", "detail": token},
        flow_run_id="flow-001",
        secrets=(token,),
    )
    replayed_completion = provider.complete_mutation(
        reserved.receipt_id,
        response_status=202,
        response_body={"run_id": "run-001", "detail": token},
        flow_run_id="flow-001",
        secrets=(token,),
    )
    converged_completion = provider.complete_mutation(
        reserved.receipt_id,
        response_status=202,
        response_body={"run_id": "racing-response"},
        flow_run_id="flow-001",
    )
    provider.record_audit(
        AuditEvent(
            event_id="audit-001",
            run_id="run-001",
            actor="operator@example.com",
            operation="plan",
            reason=token,
            outcome="accepted",
            created_at=datetime.now(UTC),
        ),
        secrets=(token,),
    )

    assert completed.state == "accepted"
    assert replayed_completion == completed
    assert converged_completion == completed
    assert completed.response_body == {"detail": "***", "run_id": "run-001"}
    assert provider.audit_events("run-001")[0].reason == "***"
    audited_run = provider.lookup_run("run-001").value
    assert audited_run is not None
    assert audited_run.audit_links == ("ticket:change-42", "audit-001")

    with pytest.raises(ValueError, match="different response"):
        provider.complete_mutation(
            reserved.receipt_id,
            response_status=202,
            response_body={"run_id": "different"},
            flow_run_id="flow-002",
        )


def test_record_results_does_not_change_product_lifecycle(provider: ProductProjection) -> None:
    original = _run().model_copy(update={"phase": "planned", "summary": {"total": 1}})
    provider.create_run(original)

    provider.record_results("run-001", {"verification": {"outcome": "verified"}})

    updated = provider.lookup_run("run-001").value
    assert updated is not None
    assert updated.model_dump(exclude={"results"}) == original.model_dump(exclude={"results"})
    assert updated.results == {"verification": {"outcome": "verified"}}


def test_sqlite_foreign_key_failure_passes_through_as_integrity_error(tmp_path: Path) -> None:
    store = SQLiteRunStore(tmp_path / "records.sqlite3")

    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY constraint failed"):
        _append_execution(
            store,
            "missing-run",
            PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1),
        )


def test_configuration_version_foreign_key_is_enforced(tmp_path: Path) -> None:
    """``configuration_versions.config_id`` must be refused for a configuration that was never
    registered. ``add_configuration_version`` on the raw store issues no existence check of its
    own (only ``ProductProjection.add_configuration_version`` does, before delegating) -- so the
    ``configurations`` foreign key is the only thing standing between a nonexistent config_id and
    a durably orphaned version row."""
    store = SQLiteRunStore(tmp_path / "records.sqlite3")

    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY constraint failed"):
        # The raw store holds no stored credential, so the sync configuration names none.
        store.add_configuration_version(
            "missing-configuration", _sync_configuration(credentials=False), declarations=PACKAGED_DECLARATIONS
        )


def test_child_insert_uniqueness_is_not_misreported_as_a_duplicate_run(tmp_path: Path) -> None:
    store = _ChildConflictSQLiteStore(tmp_path / "records.sqlite3")
    link = PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1)

    with pytest.raises(sqlite3.IntegrityError, match="child uniqueness"):
        store.create(_run(links=(link,)))

    assert store.lookup("run-001").reason == "run-not-found"


def test_every_prefect_link_field_and_multiple_attempts_round_trip(provider: ProductProjection) -> None:
    links = (
        PrefectExecutionLink(
            flow_run_id="flow-plan-attempt-1",
            deployment_id="deployment-42",
            purpose="plan",
            attempt=1,
            last_observed_state="Failed",
            last_observed_at=datetime(2026, 8, 8, 12, 1, tzinfo=UTC),
        ),
        PrefectExecutionLink(
            flow_run_id="flow-plan-attempt-2",
            deployment_id="deployment-42",
            purpose="plan-retry",
            attempt=2,
            last_observed_state="Completed",
            last_observed_at=datetime(2026, 8, 8, 12, 2, tzinfo=UTC),
        ),
        PrefectExecutionLink(
            flow_run_id="flow-apply-attempt-1",
            deployment_id=None,
            purpose="reviewed-apply",
            attempt=1,
            last_observed_state=None,
            last_observed_at=None,
        ),
    )
    expected = _run()

    provider.create_run(expected)
    for link in links:
        _append_execution(provider, expected.run_id, link)

    loaded = provider.lookup_run(expected.run_id).value
    assert loaded is not None
    assert loaded.prefect_executions == links


def test_execution_link_requires_complete_claim_and_terminal_verdicts() -> None:
    """Liveness fields have exact all-or-none boundaries before persistence."""
    now = datetime(2026, 8, 29, tzinfo=UTC)
    with pytest.raises(ValidationError, match="claim"):
        PrefectExecutionLink(flow_run_id="flow", purpose="plan", attempt=1, submitted_at=now, claimed_at=now)
    with pytest.raises(ValidationError, match="terminal"):
        PrefectExecutionLink(flow_run_id="flow", purpose="plan", attempt=1, submitted_at=now, terminal_at=now)


@pytest.mark.parametrize(
    "field",
    [
        "last_observed_at",
        "submitted_at",
        "claimed_at",
        "stalled_at",
        "cancellation_requested_at",
        "cancellation_recovery_deadline_at",
        "cancellation_acknowledged_at",
        "terminal_at",
    ],
)
def test_execution_link_timestamp_admission_refuses_coercible_integers(field: str) -> None:
    """Every execution timestamp closes Pydantic's epoch-integer coercion path."""
    invalid_timestamp = 1_777_469_600
    now = datetime(2026, 8, 29, tzinfo=UTC)
    payload: dict[str, object] = {
        "flow_run_id": "flow",
        "purpose": "plan",
        "attempt": 1,
        "last_observed_at": now,
        "submitted_at": now,
        "claimed_at": now,
        "claiming_worker_id": "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0",
        "stalled_at": now,
        "cancellation_requested_at": now,
        "cancellation_recovery_deadline_at": now + timedelta(seconds=30),
        "cancellation_receipt_id": "mutation-001",
        "cancellation_acknowledged_at": now,
        "terminal_at": now,
        "terminal_state": "completed",
        "terminal_outcome": "succeeded",
    }
    payload[field] = invalid_timestamp

    with pytest.raises(ValidationError, match="Prefect execution timestamps"):
        PrefectExecutionLink.model_validate(payload)


def test_execution_link_explicitly_hydrates_exact_persisted_iso_timestamps() -> None:
    """Provider rows remain readable without opening general timestamp coercion."""
    persisted = "2026-08-29T12:00:00+00:00"

    link = PrefectExecutionLink.model_validate(
        {
            "flow_run_id": "flow",
            "purpose": "plan",
            "attempt": 1,
            "last_observed_at": persisted,
            "submitted_at": persisted,
            "stalled_at": persisted,
        }
    )

    assert link.last_observed_at == datetime(2026, 8, 29, 12, tzinfo=UTC)
    assert link.submitted_at == datetime(2026, 8, 29, 12, tzinfo=UTC)
    assert link.stalled_at == datetime(2026, 8, 29, 12, tzinfo=UTC)
    assert all(type(value) is datetime for value in (link.last_observed_at, link.submitted_at, link.stalled_at))


def test_execution_link_json_round_trip_hydrates_terminal_z_timestamps() -> None:
    """The Python 3.10 reader accepts the exact UTC form emitted by Pydantic."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    link = PrefectExecutionLink(
        flow_run_id="flow",
        purpose="plan",
        attempt=1,
        last_observed_at=now,
        submitted_at=now,
        claimed_at=now,
        claiming_worker_id="8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0",
        stalled_at=now,
        cancellation_requested_at=now,
        cancellation_recovery_deadline_at=now + timedelta(seconds=30),
        cancellation_receipt_id="mutation-001",
        cancellation_acknowledged_at=now,
        terminal_at=now,
        terminal_state="completed",
        terminal_outcome="succeeded",
    )

    persisted = link.model_dump(mode="json")

    timestamp_fields = (
        "last_observed_at",
        "submitted_at",
        "claimed_at",
        "stalled_at",
        "cancellation_requested_at",
        "cancellation_recovery_deadline_at",
        "cancellation_acknowledged_at",
        "terminal_at",
    )
    assert all(cast("str", persisted[field]).endswith("Z") for field in timestamp_fields)
    assert PrefectExecutionLink.model_validate(persisted) == link


@pytest.mark.parametrize(
    ("terminal_state", "terminal_outcome"),
    [
        (state, outcome)
        for state in ("completed", "failed", "cancelled", "abandoned", "interrupted")
        for outcome in ("succeeded", "failed", "cancelled", "abandoned", "ambiguous")
        if (state, outcome)
        not in {
            ("completed", "succeeded"),
            ("failed", "failed"),
            ("cancelled", "cancelled"),
            ("abandoned", "abandoned"),
            ("interrupted", "ambiguous"),
        }
    ],
)
def test_execution_link_refuses_every_illegal_terminal_verdict_pair(
    terminal_state: str,
    terminal_outcome: str,
) -> None:
    """The closed terminal vocabularies cannot be recombined into invented verdicts."""
    now = datetime(2026, 8, 29, tzinfo=UTC)

    with pytest.raises(ValidationError, match="terminal verdict"):
        PrefectExecutionLink.model_validate(
            {
                "flow_run_id": "flow",
                "purpose": "plan",
                "attempt": 1,
                "submitted_at": now,
                "terminal_at": now,
                "terminal_state": terminal_state,
                "terminal_outcome": terminal_outcome,
            }
        )


def test_execution_link_accepts_canonical_builtin_worker_uuid() -> None:
    now = datetime(2026, 8, 29, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"

    accepted = PrefectExecutionLink(
        flow_run_id="flow",
        purpose="plan",
        attempt=1,
        submitted_at=now,
        claimed_at=now,
        claiming_worker_id=worker_id,
    )
    assert accepted.claiming_worker_id == worker_id


def test_execution_link_refuses_noncanonical_worker_identity_with_fixed_error() -> None:
    worker_id = "8C1DA53D-0E6B-4D3D-A0F1-97B6A9CCEBF0"
    now = datetime(2026, 8, 29, tzinfo=UTC)

    with pytest.raises(ValidationError) as caught:
        PrefectExecutionLink.model_validate(
            {
                "flow_run_id": "flow",
                "purpose": "plan",
                "attempt": 1,
                "submitted_at": now,
                "claimed_at": now,
                "claiming_worker_id": worker_id,
            }
        )
    errors = caught.value.errors(include_input=False)
    assert errors[0]["msg"] == "Value error, service worker identity is invalid"


def test_new_execution_requires_submitted_at_without_persistence(provider: ProductProjection) -> None:
    """New link admission refuses a missing submission timestamp before provider write."""
    provider.create_run(_run())
    link = PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=None)

    with pytest.raises(ValueError, match=r"^new Prefect execution requires submitted_at$"):
        _append_execution(provider, "run-001", link)

    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert stored.prefect_executions == ()


def test_every_product_admission_refuses_embedded_execution_without_submitted_at(
    provider: ProductProjection,
) -> None:
    """No public creation path can persist an execution link without its submission time."""
    link = PrefectExecutionLink(flow_run_id="flow-legacy", purpose="plan", attempt=1, submitted_at=None)

    with pytest.raises(ValueError, match=r"^new Prefect execution requires submitted_at$"):
        provider.create_run(_run(links=(link,)))

    receipt = _receipt(run_id="run-reserved")
    with pytest.raises(ValueError, match=r"^new Prefect execution requires submitted_at$"):
        provider.reserve_mutation(receipt, run=_run("run-reserved", links=(link,)))

    assert provider.lookup_run("run-001").reason == "run-not-found"
    assert provider.lookup_run("run-reserved").reason == "run-not-found"


def test_release_verifier_tracks_the_claim_on_each_provider(listing_provider: ProductProjection) -> None:
    now = datetime.now(UTC)
    worker = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    store = listing_provider
    store.create_run(_run())
    _append_execution(
        store, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    proof = new_claim_proof()
    claim = ReleaseClaim("run-001", worker, verifier(proof), "flow-001")
    assert store.claim_execution("run-001", "flow-001", worker_id=worker, claimed_at=now, proof=proof)
    assert store.authorize_credential_release(claim, event=_audit_event("release-ok", reason=None))
    assert store.interrupt_execution("run-001", "flow-001", terminal_at=now)
    assert not store.authorize_credential_release(claim, event=_audit_event("release-ended", reason=None))
    assert [event.event_id for event in store.audit_events("run-001")] == ["release-ok"]


def test_execution_claim_stall_and_terminal_cas_contract(provider: ProductProjection) -> None:
    """A stall is informational; claim and abandonment have mutually exclusive predicates."""
    now = datetime(2026, 8, 29, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )

    assert provider.mark_execution_stalled("run-001", "flow-001", stalled_at=now)
    assert provider.claim_execution("run-001", "flow-001", worker_id=worker_id, claimed_at=now)
    assert not provider.abandon_execution("run-001", "flow-001", terminal_at=now)
    loaded = provider.lookup_run("run-001").value
    assert loaded is not None
    link = loaded.prefect_executions[0]
    assert link.stalled_at == now
    assert link.claimed_at == now
    assert link.claiming_worker_id == worker_id


@pytest.mark.parametrize(
    ("age_microseconds", "expected_outcome"),
    [
        (299_000_000, "claimed"),
        (299_999_999, "claimed"),
        (300_000_000, "refused"),
        (301_000_000, "refused"),
    ],
    ids=["before-boundary", "one-microsecond-before", "exact-boundary", "after-boundary"],
)
def test_execution_claim_respects_inclusive_admission_ttl(
    provider: ProductProjection,
    age_microseconds: int,
    expected_outcome: str,
) -> None:
    """The persistence claim refuses a link at and beyond its admission deadline."""
    claimed_at = datetime(2026, 8, 29, 12, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    provider.create_run(_run())
    _append_execution(
        provider,
        "run-001",
        PrefectExecutionLink(
            flow_run_id="flow-001",
            purpose="plan",
            attempt=1,
            submitted_at=(claimed_at - timedelta(microseconds=age_microseconds)).astimezone(
                timezone(timedelta(hours=-4))
            ),
        ),
    )

    claimed = provider.claim_execution(
        "run-001",
        "flow-001",
        worker_id=worker_id,
        claimed_at=claimed_at,
        admission_ttl_seconds=300,
    )

    expected_claimed = expected_outcome == "claimed"
    assert claimed is expected_claimed
    run = provider.lookup_run("run-001").value
    assert run is not None
    link = run.prefect_executions[0]
    assert (link.claiming_worker_id == worker_id) is expected_claimed


@pytest.mark.parametrize("mutation", ["claim", "stall", "abandon", "interrupt"])
def test_execution_liveness_mutations_refuse_naive_timestamps_without_writing(
    provider: ProductProjection,
    mutation: str,
) -> None:
    now = datetime(2026, 8, 29, tzinfo=UTC)
    naive = now.replace(tzinfo=None)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    if mutation == "interrupt":
        provider.claim_execution("run-001", "flow-001", worker_id=worker_id, claimed_at=now)
    before = provider.lookup_run("run-001")
    mutations: dict[str, Callable[[], bool]] = {
        "claim": lambda: provider.claim_execution("run-001", "flow-001", worker_id=worker_id, claimed_at=naive),
        "stall": lambda: provider.mark_execution_stalled("run-001", "flow-001", stalled_at=naive),
        "abandon": lambda: provider.abandon_execution("run-001", "flow-001", terminal_at=naive),
        "interrupt": lambda: provider.interrupt_execution("run-001", "flow-001", terminal_at=naive),
    }

    with pytest.raises(ValueError, match=r"^execution timestamps must include a timezone$"):
        mutations[mutation]()

    assert provider.lookup_run("run-001") == before


@pytest.mark.parametrize("invalid_timestamp", [0, 1_777_469_600], ids=["zero-integer", "integer"])
def test_execution_finish_writeback_refuses_coercible_integer_finished_at(invalid_timestamp: object) -> None:
    with pytest.raises(ValidationError, match="execution writeback timestamps"):
        product_store.ExecutionFinishWriteback.model_validate(
            {
                "phase": "planned",
                "outcome": "planned",
                "finished_at": invalid_timestamp,
                "summary": {},
                "results": {},
            }
        )


@pytest.mark.parametrize("transition", ["abandon", "interrupt", "commit", "cancel", "expire"])
def test_every_execution_terminal_transition_refuses_naive_timestamp_without_writing(
    provider: ProductProjection,
    transition: str,
) -> None:
    now = datetime(2026, 8, 29, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    if transition in {"interrupt", "commit"}:
        assert provider.claim_execution("run-001", "flow-001", worker_id=worker_id, claimed_at=now)
    before = provider.lookup_run("run-001")
    terminal_at = now.replace(tzinfo=None)
    actions: dict[str, Callable[[], bool]] = {
        "abandon": lambda: provider.abandon_execution("run-001", "flow-001", terminal_at=terminal_at),
        "interrupt": lambda: provider.interrupt_execution("run-001", "flow-001", terminal_at=terminal_at),
        "commit": lambda: provider.commit_claimed_execution(
            "run-001",
            "flow-001",
            worker_id=worker_id,
            terminal_at=terminal_at,
            terminal_state="completed",
            terminal_outcome="succeeded",
            writeback=product_store.ExecutionFinishWriteback(
                phase="planned",
                outcome="planned",
                finished_at=now,
                summary={},
                results={},
            ),
        ),
        "cancel": lambda: provider.cancel_execution("run-001", "flow-001", terminal_at=terminal_at),
        "expire": lambda: provider.expire_execution_cancellation("run-001", "flow-001", terminal_at=terminal_at),
    }

    with pytest.raises(ValueError, match=r"^execution timestamps must include a timezone$"):
        actions[transition]()

    assert provider.lookup_run("run-001") == before


@pytest.mark.parametrize("age_seconds", [299, 300], ids=["before-boundary", "exact-boundary"])
def test_claim_and_abandon_race_has_one_winner(provider: ProductProjection, age_seconds: int) -> None:
    """Both provider profiles serialize claim against abandonment at the TTL boundary."""
    now = datetime(2026, 8, 29, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    provider.create_run(_run())
    _append_execution(
        provider,
        "run-001",
        PrefectExecutionLink(
            flow_run_id="flow-001",
            purpose="plan",
            attempt=1,
            submitted_at=now - timedelta(seconds=age_seconds),
        ),
    )
    barrier = Barrier(2)

    def claim() -> bool:
        barrier.wait()
        return provider.claim_execution(
            "run-001",
            "flow-001",
            worker_id=worker_id,
            claimed_at=now,
            admission_ttl_seconds=300,
        )

    def abandon() -> bool:
        barrier.wait()
        return provider.abandon_execution("run-001", "flow-001", terminal_at=now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = tuple(pool.map(lambda action: action(), (claim, abandon)))
    assert outcomes.count(True) == 1
    if age_seconds == 300:
        assert outcomes == (False, True)


def test_execution_claim_refuses_invalid_worker_identity_without_mutation(provider: ProductProjection) -> None:
    now = datetime(2026, 8, 29, tzinfo=UTC)
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )

    with pytest.raises(ValueError, match="service worker identity is invalid"):
        provider.claim_execution("run-001", "flow-001", worker_id="not-a-uuid", claimed_at=now)

    loaded = provider.lookup_run("run-001").value
    assert loaded is not None
    assert loaded.prefect_executions[0].claimed_at is None


def test_claimed_finish_writeback_is_atomic_and_worker_bound(provider: ProductProjection) -> None:
    """The exact claiming worker commits the business result and link verdict together."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    assert provider.claim_execution("run-001", "flow-001", worker_id=worker_id, claimed_at=now)
    writeback = product_store.ExecutionFinishWriteback(
        phase="planned",
        outcome="planned",
        finished_at=now + timedelta(seconds=1),
        summary={"total": 1},
        results={"stage": "plan", "outcome": "planned"},
    )

    assert not provider.commit_claimed_execution(
        "run-001",
        "flow-001",
        worker_id="d08f703b-ce73-4269-a7aa-1bfb00f8cc63",
        terminal_at=now + timedelta(seconds=1),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=writeback,
    )
    assert provider.commit_claimed_execution(
        "run-001",
        "flow-001",
        worker_id=worker_id,
        terminal_at=now + timedelta(seconds=1),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=writeback,
    )

    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert (stored.phase, stored.outcome, stored.finished_at) == ("planned", "planned", now + timedelta(seconds=1))
    assert stored.results == {"stage": "plan", "outcome": "planned"}
    assert (stored.prefect_executions[0].terminal_state, stored.prefect_executions[0].terminal_outcome) == (
        "completed",
        "succeeded",
    )


@pytest.mark.parametrize(
    "older_transition",
    ["finish", "merge", "abandon", "interrupt", "cancel", "expire", "late-ack"],
)
def test_older_execution_terminalization_settles_only_its_link_and_receipt(
    provider: ProductProjection,
    older_transition: str,
) -> None:
    """Accepted position, not completion timing, decides which link owns product results."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-older", purpose="plan", attempt=1, submitted_at=now)
    )
    _append_execution(
        provider,
        "run-001",
        PrefectExecutionLink(
            flow_run_id="flow-latest", purpose="verify", attempt=1, submitted_at=now + timedelta(seconds=1)
        ),
    )
    if older_transition in {"finish", "merge", "interrupt"}:
        assert provider.claim_execution("run-001", "flow-older", worker_id=worker_id, claimed_at=now)

    receipt: MutationReceipt | None = None
    deadline = now + timedelta(seconds=30)
    if older_transition in {"cancel", "expire", "late-ack"}:
        receipt = _receipt(operation="cancel", target_run_id="run-001")
        provider.reserve_mutation(receipt)
        assert provider.claim_mutation(receipt.receipt_id)
        assert provider.request_execution_cancellation(
            "run-001",
            "flow-older",
            requested_at=now,
            recovery_deadline_at=deadline,
            recovery_seconds=30,
            expected_latest_position=1,
            receipt_id=receipt.receipt_id,
        )
    if older_transition == "cancel":
        assert receipt is not None
        assert provider.acknowledge_execution_cancellation(
            "run-001",
            "flow-older",
            acknowledged_at=now + timedelta(seconds=1),
            response_status=202,
            response_body={"accepted": True},
        )
        provider.observe_prefect_execution("run-001", "flow-older", state="cancelled")

    assert provider.claim_execution(
        "run-001", "flow-latest", worker_id=worker_id, claimed_at=now + timedelta(seconds=1)
    )
    newest_finished_at = now + timedelta(seconds=2)
    assert provider.commit_claimed_execution(
        "run-001",
        "flow-latest",
        worker_id=worker_id,
        terminal_at=newest_finished_at,
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=product_store.ExecutionFinishWriteback(
            phase="newest-complete",
            outcome="newest-result",
            finished_at=newest_finished_at,
            summary={"winner": "newest"},
            results={"winner": "newest"},
        ),
    )

    older_terminal_at = deadline if older_transition in {"expire", "late-ack"} else now + timedelta(seconds=3)
    if older_transition == "finish":
        settled = provider.commit_claimed_execution(
            "run-001",
            "flow-older",
            worker_id=worker_id,
            terminal_at=older_terminal_at,
            terminal_state="failed",
            terminal_outcome="failed",
            writeback=product_store.ExecutionFinishWriteback(
                phase="older-failed",
                outcome="failed",
                finished_at=older_terminal_at,
                summary={"winner": "older"},
                results={"winner": "older"},
            ),
        )
    elif older_transition == "merge":
        settled = provider.commit_claimed_execution(
            "run-001",
            "flow-older",
            worker_id=worker_id,
            terminal_at=older_terminal_at,
            terminal_state="completed",
            terminal_outcome="succeeded",
            writeback=product_store.ExecutionMergeWriteback(results={"older": "must-not-merge"}),
        )
    elif older_transition == "abandon":
        settled = provider.abandon_execution("run-001", "flow-older", terminal_at=older_terminal_at)
    elif older_transition == "interrupt":
        settled = provider.interrupt_execution("run-001", "flow-older", terminal_at=older_terminal_at)
    elif older_transition == "cancel":
        settled = provider.cancel_execution("run-001", "flow-older", terminal_at=older_terminal_at)
    elif older_transition == "expire":
        settled = provider.expire_execution_cancellation("run-001", "flow-older", terminal_at=older_terminal_at)
    else:
        settled = provider.acknowledge_execution_cancellation(
            "run-001",
            "flow-older",
            acknowledged_at=older_terminal_at,
            response_status=202,
            response_body={"accepted": True},
        )

    assert settled is (older_transition != "late-ack")
    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert tuple(link.flow_run_id for link in stored.prefect_executions) == ("flow-older", "flow-latest")
    assert (stored.phase, stored.outcome, stored.finished_at) == (
        "newest-complete",
        "newest-result",
        newest_finished_at,
    )
    assert stored.summary == {"winner": "newest"}
    assert stored.results == {"winner": "newest"}
    assert stored.prefect_executions[0].terminal_at == older_terminal_at
    if receipt is not None:
        replay = provider.lookup_mutation(receipt.actor, receipt.key_digest).value
        assert replay is not None
        assert replay.response_status == (202 if older_transition == "cancel" else 503)


def test_cross_link_late_writer_cannot_overwrite_newer_execution_result(provider: ProductProjection) -> None:
    """Independent link writers retain the latest accepted execution's product result."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    provider.create_run(_run())
    for attempt, flow_run_id in enumerate(("flow-older", "flow-latest"), start=1):
        _append_execution(
            provider,
            "run-001",
            PrefectExecutionLink(flow_run_id=flow_run_id, purpose="plan", attempt=attempt, submitted_at=now),
        )
        assert provider.claim_execution("run-001", flow_run_id, worker_id=worker_id, claimed_at=now)
    start = Barrier(2)
    newest_committed = Event()

    def commit_latest() -> bool:
        start.wait()
        committed = provider.commit_claimed_execution(
            "run-001",
            "flow-latest",
            worker_id=worker_id,
            terminal_at=now + timedelta(seconds=1),
            terminal_state="completed",
            terminal_outcome="succeeded",
            writeback=product_store.ExecutionFinishWriteback(
                phase="newest-complete",
                outcome="newest-result",
                finished_at=now + timedelta(seconds=1),
                summary={"winner": "newest"},
                results={"winner": "newest"},
            ),
        )
        newest_committed.set()
        return committed

    def commit_older_late() -> bool:
        start.wait()
        assert newest_committed.wait(timeout=2)
        return provider.commit_claimed_execution(
            "run-001",
            "flow-older",
            worker_id=worker_id,
            terminal_at=now + timedelta(seconds=2),
            terminal_state="failed",
            terminal_outcome="failed",
            writeback=product_store.ExecutionFinishWriteback(
                phase="older-failed",
                outcome="failed",
                finished_at=now + timedelta(seconds=2),
                summary={"winner": "older"},
                results={"winner": "older"},
            ),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = tuple(pool.map(lambda action: action(), (commit_latest, commit_older_late)))

    assert outcomes == (True, True)
    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert (stored.phase, stored.outcome, stored.results) == (
        "newest-complete",
        "newest-result",
        {"winner": "newest"},
    )
    assert all(link.terminal_at is not None for link in stored.prefect_executions)


def test_cancellation_saga_persists_intent_acknowledgement_and_clean_terminal(provider: ProductProjection) -> None:
    """Cancellation proof and its accepted receipt share provider transactions."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)
    deadline = now + timedelta(seconds=30)

    assert provider.request_execution_cancellation(
        "run-001",
        "flow-001",
        requested_at=now,
        recovery_deadline_at=deadline,
        recovery_seconds=30,
        expected_latest_position=0,
        receipt_id=receipt.receipt_id,
    )
    assert not provider.claim_execution(
        "run-001", "flow-001", worker_id="8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0", claimed_at=now
    )
    accepted = {"run": {"run_id": "run-001"}, "orchestration": []}
    assert provider.acknowledge_execution_cancellation(
        "run-001",
        "flow-001",
        acknowledged_at=now + timedelta(seconds=1),
        response_status=202,
        response_body=accepted,
    )
    provider.observe_prefect_execution("run-001", "flow-001", state="Cancelled")
    assert not provider.cancel_execution("run-001", "flow-001", terminal_at=deadline)
    provider.observe_prefect_execution("run-001", "flow-001", state="cancelled")
    assert provider.cancel_execution("run-001", "flow-001", terminal_at=deadline)

    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert (stored.phase, stored.outcome) == ("cancelled", "cancelled")
    assert stored.prefect_executions[0].terminal_state == "cancelled"
    replay = provider.lookup_mutation(receipt.actor, receipt.key_digest).value
    assert replay is not None
    assert (replay.state, replay.response_status, replay.response_body) == ("accepted", 202, accepted)


@pytest.mark.parametrize("winner", ["append", "intent"])
def test_execution_append_and_cancellation_intent_serialize_in_both_orders(
    provider: ProductProjection,
    winner: str,
) -> None:
    """The first durable operation fences the reciprocal execution-order race."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-old", purpose="plan", attempt=1, submitted_at=now)
    )
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)

    def append() -> bool:
        try:
            _append_execution(
                provider,
                "run-001",
                PrefectExecutionLink(
                    flow_run_id="flow-new",
                    purpose="verify",
                    attempt=1,
                    submitted_at=now + timedelta(seconds=1),
                ),
            )
        except WriteAdmissionConflictError:
            return False
        return True

    def request_intent() -> bool:
        return provider.request_execution_cancellation(
            "run-001",
            "flow-old",
            requested_at=now,
            recovery_deadline_at=now + timedelta(seconds=30),
            recovery_seconds=30,
            expected_latest_position=0,
            receipt_id=receipt.receipt_id,
        )

    outcomes = (append(), request_intent()) if winner == "append" else (request_intent(), append())

    assert outcomes == (True, False)
    stored = provider.lookup_run("run-001").value
    assert stored is not None
    if winner == "append":
        assert [link.flow_run_id for link in stored.prefect_executions] == ["flow-old", "flow-new"]
        assert stored.prefect_executions[0].cancellation_requested_at is None
    else:
        assert [link.flow_run_id for link in stored.prefect_executions] == ["flow-old"]
        assert stored.prefect_executions[0].cancellation_receipt_id == receipt.receipt_id


def test_execution_append_and_cancellation_intent_race_has_one_winner(provider: ProductProjection) -> None:
    """Run-row serialization gives SQLite and PostgreSQL one reciprocal winner."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-old", purpose="plan", attempt=1, submitted_at=now)
    )
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)
    barrier = Barrier(2)

    def append() -> bool:
        barrier.wait()
        try:
            _append_execution(
                provider,
                "run-001",
                PrefectExecutionLink(
                    flow_run_id="flow-new",
                    purpose="verify",
                    attempt=1,
                    submitted_at=now + timedelta(seconds=1),
                ),
            )
        except WriteAdmissionConflictError:
            return False
        return True

    def request_intent() -> bool:
        barrier.wait()
        return provider.request_execution_cancellation(
            "run-001",
            "flow-old",
            requested_at=now,
            recovery_deadline_at=now + timedelta(seconds=30),
            recovery_seconds=30,
            expected_latest_position=0,
            receipt_id=receipt.receipt_id,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = tuple(pool.map(lambda action: action(), (append, request_intent)))

    assert outcomes.count(True) == 1


def test_cancellation_intent_admission_revalidates_only_its_exact_receipt_owner(
    provider: ProductProjection,
) -> None:
    """A retry reuses one intent while a different receipt cannot claim that link."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    owner = _receipt(operation="cancel", target_run_id="run-001")
    competitor = _receipt(
        "mutation-competitor",
        operation="cancel",
        target_run_id="run-001",
        client_key="competitor-key",
    )
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-old", purpose="plan", attempt=1, submitted_at=now)
    )
    for receipt in (owner, competitor):
        provider.reserve_mutation(receipt)
        assert provider.claim_mutation(receipt.receipt_id)

    def request(receipt: MutationReceipt) -> bool:
        return provider.request_execution_cancellation(
            "run-001",
            "flow-old",
            requested_at=now,
            recovery_deadline_at=now + timedelta(seconds=30),
            recovery_seconds=30,
            expected_latest_position=0,
            receipt_id=receipt.receipt_id,
        )

    assert request(owner)
    assert request(owner)
    assert not request(competitor)
    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert stored.prefect_executions[0].cancellation_receipt_id == owner.receipt_id


def test_cancellation_intent_rejects_naive_time_without_partial_state(provider: ProductProjection) -> None:
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)

    with pytest.raises(ValueError, match="timezone"):
        provider.request_execution_cancellation(
            "run-001",
            "flow-001",
            requested_at=now.replace(tzinfo=None),
            recovery_deadline_at=now + timedelta(seconds=30),
            recovery_seconds=30,
            expected_latest_position=0,
            receipt_id=receipt.receipt_id,
        )

    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert stored.prefect_executions[0].cancellation_requested_at is None


@pytest.mark.parametrize("offset", [30, 29, 31, -30])
def test_cancellation_intent_requires_the_policy_owned_recovery_deadline(
    provider: ProductProjection, offset: int
) -> None:
    """The persistence CAS cannot accept a caller-chosen cancellation fence."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)

    if offset == 30:
        assert provider.request_execution_cancellation(
            "run-001",
            "flow-001",
            requested_at=now,
            recovery_deadline_at=now + timedelta(seconds=offset),
            recovery_seconds=30,
            expected_latest_position=0,
            receipt_id=receipt.receipt_id,
        )
    else:
        with pytest.raises(ValueError, match=r"^execution cancellation recovery deadline is invalid$"):
            provider.request_execution_cancellation(
                "run-001",
                "flow-001",
                requested_at=now,
                recovery_deadline_at=now + timedelta(seconds=offset),
                recovery_seconds=30,
                expected_latest_position=0,
                receipt_id=receipt.receipt_id,
            )
        stored = provider.lookup_run("run-001").value
        assert stored is not None
        assert stored.prefect_executions[0].cancellation_requested_at is None


@pytest.mark.parametrize("claim_state", ["unclaimed", "claimed"])
@pytest.mark.parametrize("ack_state", ["unacknowledged", "acknowledged"])
def test_cancellation_expiry_is_inclusive_bounded_and_receipt_stable(
    provider: ProductProjection, claim_state: str, ack_state: str
) -> None:
    """Recovery fences normal liveness only through one fixed inclusive deadline."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    claimed = claim_state == "claimed"
    acknowledged = ack_state == "acknowledged"
    if claimed:
        assert provider.claim_execution("run-001", "flow-001", worker_id=worker_id, claimed_at=now)
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)
    deadline = now + timedelta(seconds=30)
    assert provider.request_execution_cancellation(
        "run-001",
        "flow-001",
        requested_at=now,
        recovery_deadline_at=deadline,
        recovery_seconds=30,
        expected_latest_position=0,
        receipt_id=receipt.receipt_id,
    )
    accepted = {"run": {"run_id": "run-001"}, "orchestration": []}
    if acknowledged:
        assert provider.acknowledge_execution_cancellation(
            "run-001",
            "flow-001",
            acknowledged_at=now + timedelta(seconds=1),
            response_status=202,
            response_body=accepted,
        )

    assert not provider.abandon_execution("run-001", "flow-001", terminal_at=deadline - timedelta(seconds=1))
    assert not provider.interrupt_execution("run-001", "flow-001", terminal_at=deadline - timedelta(seconds=1))
    assert not provider.expire_execution_cancellation(
        "run-001", "flow-001", terminal_at=deadline - timedelta(microseconds=1)
    )
    assert provider.expire_execution_cancellation("run-001", "flow-001", terminal_at=deadline)
    assert not provider.expire_execution_cancellation("run-001", "flow-001", terminal_at=deadline)

    stored = provider.lookup_run("run-001").value
    replay = provider.lookup_mutation(receipt.actor, receipt.key_digest).value
    assert stored is not None
    assert replay is not None
    expected = ("interrupted", "ambiguous") if claimed else ("abandoned", "abandoned")
    assert (stored.phase, stored.outcome) == expected
    assert (stored.prefect_executions[0].terminal_state, stored.prefect_executions[0].terminal_outcome) == expected
    assert replay.response_status == (202 if acknowledged else 503)
    assert replay.response_body == (accepted if acknowledged else replay.response_body)
    if not acknowledged:
        assert replay.response_body is not None
        assert replay.response_body["error"]["code"] == "cancellation-unconfirmed"


@pytest.mark.parametrize("acknowledged_offset", [30, 31])
def test_cancellation_acknowledgement_at_or_after_deadline_atomically_expires(
    provider: ProductProjection,
    acknowledged_offset: int,
) -> None:
    """A late remote acknowledgement cannot cross the inclusive recovery fence."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    deadline = now + timedelta(seconds=30)
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)
    assert provider.request_execution_cancellation(
        "run-001",
        "flow-001",
        requested_at=now,
        recovery_deadline_at=deadline,
        recovery_seconds=30,
        expected_latest_position=0,
        receipt_id=receipt.receipt_id,
    )

    assert not provider.acknowledge_execution_cancellation(
        "run-001",
        "flow-001",
        acknowledged_at=now + timedelta(seconds=acknowledged_offset),
        response_status=202,
        response_body={"accepted": True},
    )

    stored = provider.lookup_run("run-001").value
    replay = provider.lookup_mutation(receipt.actor, receipt.key_digest).value
    assert stored is not None
    assert replay is not None
    assert (stored.phase, stored.outcome) == ("abandoned", "abandoned")
    assert stored.prefect_executions[0].cancellation_acknowledged_at is None
    assert stored.prefect_executions[0].terminal_state == "abandoned"
    assert replay.response_status == 503
    assert replay.response_body is not None
    assert replay.response_body["error"]["code"] == "cancellation-unconfirmed"


def test_cancellation_acknowledgement_and_expiry_race_converges_at_deadline(
    provider: ProductProjection,
) -> None:
    """Concurrent acknowledgement cannot revive or overwrite the inclusive expiry verdict."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    deadline = now + timedelta(seconds=30)
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)
    assert provider.request_execution_cancellation(
        "run-001",
        "flow-001",
        requested_at=now,
        recovery_deadline_at=deadline,
        recovery_seconds=30,
        expected_latest_position=0,
        receipt_id=receipt.receipt_id,
    )
    barrier = Barrier(2)

    def acknowledge() -> bool:
        barrier.wait()
        return provider.acknowledge_execution_cancellation(
            "run-001",
            "flow-001",
            acknowledged_at=deadline,
            response_status=202,
            response_body={"accepted": True},
        )

    def expire() -> bool:
        barrier.wait()
        return provider.expire_execution_cancellation("run-001", "flow-001", terminal_at=deadline)

    with ThreadPoolExecutor(max_workers=2) as pool:
        acknowledgement, _expiry = tuple(pool.map(lambda action: action(), (acknowledge, expire)))

    assert not acknowledgement
    stored = provider.lookup_run("run-001").value
    replay = provider.lookup_mutation(receipt.actor, receipt.key_digest).value
    assert stored is not None
    assert replay is not None
    assert stored.prefect_executions[0].terminal_state == "abandoned"
    assert stored.prefect_executions[0].cancellation_acknowledged_at is None
    assert replay.response_status == 503


def test_business_commit_wins_unacknowledged_cancellation_and_settles_receipt(provider: ProductProjection) -> None:
    """A known worker result is authoritative and makes cancellation replay too late."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="verify", attempt=1, submitted_at=now)
    )
    assert provider.claim_execution("run-001", "flow-001", worker_id=worker_id, claimed_at=now)
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)
    assert provider.request_execution_cancellation(
        "run-001",
        "flow-001",
        requested_at=now,
        recovery_deadline_at=now + timedelta(seconds=30),
        recovery_seconds=30,
        expected_latest_position=0,
        receipt_id=receipt.receipt_id,
    )

    assert provider.commit_claimed_execution(
        "run-001",
        "flow-001",
        worker_id=worker_id,
        terminal_at=now + timedelta(seconds=2),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=product_store.ExecutionMergeWriteback(results={"verification": {"outcome": "verified"}}),
    )

    stored = provider.lookup_run("run-001").value
    replay = provider.lookup_mutation(receipt.actor, receipt.key_digest).value
    assert stored is not None
    assert replay is not None
    assert stored.results == {"verification": {"outcome": "verified"}}
    assert stored.prefect_executions[0].terminal_state == "completed"
    assert replay.response_status == 409
    assert replay.response_body is not None
    assert replay.response_body["error"]["code"] == "execution-terminal"


def test_external_cancelled_observation_without_acknowledgement_is_not_clean(provider: ProductProjection) -> None:
    """External cancellation never fabricates acknowledgement or a clean cancelled verdict."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)
    deadline = now + timedelta(seconds=30)
    assert provider.request_execution_cancellation(
        "run-001",
        "flow-001",
        requested_at=now,
        recovery_deadline_at=deadline,
        recovery_seconds=30,
        expected_latest_position=0,
        receipt_id=receipt.receipt_id,
    )
    provider.observe_prefect_execution("run-001", "flow-001", state="cancelled")

    assert not provider.cancel_execution("run-001", "flow-001", terminal_at=deadline)
    assert provider.expire_execution_cancellation("run-001", "flow-001", terminal_at=deadline)
    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert stored.prefect_executions[0].terminal_state == "abandoned"


def test_terminal_cancelled_observation_serializes_before_expiry(provider: ProductProjection) -> None:
    """At equality, durable acknowledged cancelled evidence makes expiry ineligible."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    receipt = _receipt(operation="cancel", target_run_id="run-001")
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    provider.reserve_mutation(receipt)
    assert provider.claim_mutation(receipt.receipt_id)
    deadline = now + timedelta(seconds=30)
    assert provider.request_execution_cancellation(
        "run-001",
        "flow-001",
        requested_at=now,
        recovery_deadline_at=deadline,
        recovery_seconds=30,
        expected_latest_position=0,
        receipt_id=receipt.receipt_id,
    )
    assert provider.acknowledge_execution_cancellation(
        "run-001",
        "flow-001",
        acknowledged_at=now + timedelta(seconds=1),
        response_status=202,
        response_body={"run": {"run_id": "run-001"}, "orchestration": []},
    )
    provider.observe_prefect_execution("run-001", "flow-001", state="cancelled")
    barrier = Barrier(2)

    def cancel() -> bool:
        barrier.wait()
        return provider.cancel_execution("run-001", "flow-001", terminal_at=deadline)

    def expire() -> bool:
        barrier.wait()
        return provider.expire_execution_cancellation("run-001", "flow-001", terminal_at=deadline)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = tuple(pool.map(lambda action: action(), (cancel, expire)))

    assert outcomes.count(True) == 1
    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert stored.prefect_executions[0].terminal_state == "cancelled"


def test_claimed_success_and_failure_writebacks_have_one_consistent_winner(provider: ProductProjection) -> None:
    """Competing known worker verdicts cannot split link and product state."""
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    worker_id = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
    provider.create_run(_run())
    _append_execution(
        provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    )
    assert provider.claim_execution("run-001", "flow-001", worker_id=worker_id, claimed_at=now)
    barrier = Barrier(2)

    def commit_success() -> bool:
        barrier.wait()
        return provider.commit_claimed_execution(
            "run-001",
            "flow-001",
            worker_id=worker_id,
            terminal_at=now + timedelta(seconds=1),
            terminal_state="completed",
            terminal_outcome="succeeded",
            writeback=product_store.ExecutionFinishWriteback(
                phase="planned",
                outcome="planned",
                finished_at=now + timedelta(seconds=1),
                summary={"winner": "success"},
                results={"winner": "success"},
            ),
        )

    def commit_failure() -> bool:
        barrier.wait()
        return provider.commit_claimed_execution(
            "run-001",
            "flow-001",
            worker_id=worker_id,
            terminal_at=now + timedelta(seconds=1),
            terminal_state="failed",
            terminal_outcome="failed",
            writeback=product_store.ExecutionFinishWriteback(
                phase="plan-failed",
                outcome="failed",
                finished_at=now + timedelta(seconds=1),
                summary={"winner": "failure"},
                results={"winner": "failure"},
            ),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = tuple(pool.map(lambda action: action(), (commit_success, commit_failure)))

    assert outcomes.count(True) == 1
    stored = provider.lookup_run("run-001").value
    assert stored is not None
    winner = stored.results["winner"]
    expected = ("completed", "succeeded") if winner == "success" else ("failed", "failed")
    assert (stored.prefect_executions[0].terminal_state, stored.prefect_executions[0].terminal_outcome) == expected


def test_duplicate_prefect_execution_is_rejected_when_appended(provider: ProductProjection) -> None:
    link = PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1)
    provider.create_run(_run())
    _append_execution(provider, "run-001", link)

    with pytest.raises(DuplicatePrefectExecutionError, match="already linked"):
        _append_execution(provider, "run-001", link)


def test_same_receipt_appending_its_own_flow_run_again_is_a_duplicate(provider: ProductProjection) -> None:
    """A submission retried after its append gets the same flow run back: a duplicate, not a refusal (spec 037)."""
    link = PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1)
    provider.create_run(_run())
    receipt = _receipt("m-retried-append", run_id="run-001", client_key="retried-append-key", operation="plan")
    provider.reserve_mutation(receipt)
    provider.add_prefect_execution("run-001", link, receipt_id=receipt.receipt_id, allocate_attempt=True)

    with pytest.raises(DuplicatePrefectExecutionError, match="already linked"):
        provider.add_prefect_execution("run-001", link, receipt_id=receipt.receipt_id, allocate_attempt=True)

    other = PrefectExecutionLink(flow_run_id="flow-002", purpose="plan", attempt=1)
    with pytest.raises(ValueError, match="already appended its one execution") as refused:
        provider.add_prefect_execution("run-001", other, receipt_id=receipt.receipt_id, allocate_attempt=True)
    assert not isinstance(refused.value, DuplicatePrefectExecutionError)
    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert [execution.flow_run_id for execution in stored.prefect_executions] == ["flow-001"]


def test_same_receipt_appending_its_own_flow_run_during_a_cancellation_is_a_duplicate(
    provider: ProductProjection,
) -> None:
    """A retried submission is recognised before the active-cancellation check; a new append is still refused.

    Spec 037, FR-001: the receipt's own execution is already recorded, so its retry is the same request,
    even after a ``runs cancel`` asked Prefect to cancel that execution.
    """
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    link = PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1, submitted_at=now)
    provider.create_run(_run())
    receipt = _receipt("m-retried-append", run_id="run-001", client_key="retried-append-key", operation="plan")
    provider.reserve_mutation(receipt)
    provider.add_prefect_execution("run-001", link, receipt_id=receipt.receipt_id, allocate_attempt=True)
    cancel = _receipt("m-cancel", client_key="cancel-key", operation="cancel", target_run_id="run-001")
    provider.reserve_mutation(cancel)
    assert provider.claim_mutation(cancel.receipt_id)
    assert provider.request_execution_cancellation(
        "run-001",
        "flow-001",
        requested_at=now,
        recovery_deadline_at=now + timedelta(seconds=30),
        recovery_seconds=30,
        expected_latest_position=0,
        receipt_id=cancel.receipt_id,
    )

    with pytest.raises(DuplicatePrefectExecutionError, match="already linked"):
        provider.add_prefect_execution("run-001", link, receipt_id=receipt.receipt_id, allocate_attempt=True)

    other = _receipt("m-new-append", run_id="run-001", client_key="new-append-key", operation="plan")
    provider.reserve_mutation(other)
    new_link = PrefectExecutionLink(flow_run_id="flow-002", purpose="plan", attempt=1, submitted_at=now)
    with pytest.raises(WriteAdmissionConflictError, match="active execution cancellation"):
        provider.add_prefect_execution("run-001", new_link, receipt_id=other.receipt_id, allocate_attempt=True)
    stored = provider.lookup_run("run-001").value
    assert stored is not None
    assert [execution.flow_run_id for execution in stored.prefect_executions] == ["flow-001"]


def test_prefect_position_conflict_retries_without_misreporting_a_duplicate(tmp_path: Path) -> None:
    records = _PositionConflictOnceSQLiteStore(tmp_path / "records.sqlite3")
    projection = ProductProjection(records, FileArtifactStore(tmp_path / "objects"))
    projection.create_run(_run())

    _append_execution(
        projection,
        "run-001",
        PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1),
    )

    assert records.insert_calls == 2
    loaded = projection.lookup_run("run-001").value
    assert loaded is not None
    assert [link.flow_run_id for link in loaded.prefect_executions] == ["flow-001"]


def test_service_prefect_attempt_ordinals_are_allocated_atomically(provider: ProductProjection) -> None:
    provider.create_run(_run())

    def append(position: int) -> PrefectExecutionLink:
        return _append_execution(
            provider,
            "run-001",
            PrefectExecutionLink(flow_run_id=f"flow-{position}", purpose="verify", attempt=1),
            allocate_attempt=True,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        allocated = list(pool.map(append, range(2)))

    assert sorted(link.attempt for link in allocated) == [1, 2]
    run = provider.lookup_run("run-001").value
    assert run is not None
    assert sorted(link.attempt for link in run.prefect_executions if link.purpose == "verify") == [1, 2]


def test_mutator_existence_checks_do_not_hydrate_the_run(tmp_path: Path) -> None:
    records = _NoHydratingLookupSQLiteStore(tmp_path / "records.sqlite3")
    projection = ProductProjection(records, FileArtifactStore(tmp_path / "objects"))
    records.create(_run())

    _append_execution(
        projection,
        "run-001",
        PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1),
    )
    projection.publish_artifact("run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}")


def test_missing_run_prefect_mutator_raises_specific_public_error(provider: ProductProjection) -> None:
    with pytest.raises(RunNotFoundError, match="unavailable Sync run ID"):
        _append_execution(
            provider,
            "missing-run",
            PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1),
        )


def test_missing_run_artifact_mutator_raises_specific_public_error(provider: ProductProjection) -> None:
    with pytest.raises(RunNotFoundError, match="unavailable Sync run ID"):
        provider.publish_artifact(
            "missing-run", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}"
        )


def test_missing_run_finish_mutator_raises_specific_public_error(provider: ProductProjection) -> None:
    with pytest.raises(RunNotFoundError, match="is unavailable"):
        provider.finish_run("missing-run", phase="planned", outcome="succeeded", summary={}, results={})


def test_finish_detects_a_run_deleted_between_check_and_write(tmp_path: Path) -> None:
    records = _DeleteBeforeFinishSQLiteStore(tmp_path / "records.sqlite3")
    projection = ProductProjection(records, FileArtifactStore(tmp_path / "objects"))
    projection.create_run(_run())

    with pytest.raises(RunNotFoundError, match="Cannot finish unavailable"):
        projection.finish_run("run-001", phase="planned", outcome="succeeded", summary={}, results={})

    assert projection.lookup_run("run-001").reason == "run-not-found"


def test_duplicate_flow_run_id_is_rejected_before_a_provider_write() -> None:
    duplicate = PrefectExecutionLink(flow_run_id="same", purpose="plan", attempt=1)

    with pytest.raises(ValidationError, match="flow-run IDs must be unique"):
        _run(links=(duplicate, duplicate))


def test_stable_sync_run_id_lookup_and_duplicate_rejection(provider: ProductProjection) -> None:
    expected = _run()
    provider.create_run(expected)

    with pytest.raises(DuplicateRunError, match="already exists"):
        provider.create_run(expected)

    missing = provider.lookup_run("run-missing")
    assert not missing.available
    assert missing.reason == "run-not-found"


def test_completed_records_cannot_bypass_artifact_verification(provider: ProductProjection) -> None:
    completed = _run().model_copy(update={"finished_at": datetime.now(UTC), "outcome": "succeeded"})

    with pytest.raises(ValueError, match="must be unfinished"):
        provider.create_run(completed)


def test_published_artifact_is_immutable_and_resolves_only_through_its_run(provider: ProductProjection) -> None:
    provider.create_run(_run())
    reference = provider.publish_artifact(
        "run-001",
        artifact_id="saved-plan",
        kind="plan",
        media_type="application/json",
        data=b'{"planned":true}',
    )

    assert reference.digest in reference.object_key
    assert provider.lookup_artifact("run-001", "saved-plan").value == b'{"planned":true}'
    assert provider.lookup_artifact("run-missing", "saved-plan").reason == "run-not-found"
    assert provider.lookup_artifact("run-001", "not-attached").reason == "artifact-reference-not-found"
    with pytest.raises(DuplicateArtifactError, match="already published"):
        provider.publish_artifact(
            "run-001",
            artifact_id="saved-plan",
            kind="plan",
            media_type="application/json",
            data=b'{"planned":true}',
        )


def test_reviewed_apply_extends_plan_record_without_a_second_run_id(provider: ProductProjection) -> None:
    provider.create_run(_run())
    provider.publish_artifact("run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}")
    provider.finish_run("run-001", phase="planned", outcome="succeeded", summary={"create": 1}, results={})

    provider.publish_artifact(
        "run-001", artifact_id="apply-result", kind="result", media_type="application/json", data=b"{}"
    )
    provider.finish_run("run-001", phase="applied", outcome="succeeded", summary={"applied": 1}, results={"written": 1})

    result = provider.lookup_run("run-001").value
    assert result is not None
    assert result.run_id == "run-001"
    assert result.operation == "plan"
    assert result.phase == "applied"
    assert [reference.artifact_id for reference in result.artifact_refs] == ["apply-result", "plan"]


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
def test_interrupted_publication_can_resume_and_finish_the_run(profile: str, tmp_path: Path) -> None:
    fake_s3 = _FakeS3()
    if profile == "local":
        records = SQLiteRunStore(tmp_path / "records.sqlite3")
        artifacts = _FailingFileStore(tmp_path / "objects")
    else:
        records = PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3"))
        artifacts = _FailingS3Store(fake_s3, bucket="artifacts")
    projection = ProductProjection(records, artifacts)
    projection.create_run(_run())

    with pytest.raises(OSError, match="injected interruption"):
        projection.publish_artifact(
            "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}"
        )

    record = projection.lookup_run("run-001").value
    assert record is not None
    assert record.artifact_refs == ()
    assert record.outcome is None
    assert projection.lookup_artifact("run-001", "plan").reason == "artifact-publication-incomplete"
    with pytest.raises(ArtifactUnavailableError, match="incomplete artifact publication"):
        projection.finish_run("run-001", phase="planned", outcome="succeeded", summary={}, results={})
    projection.finish_run(
        "run-001",
        phase="plan-failed",
        outcome="failed",
        summary={"failed_stage": "plan"},
        results={"plan_failure": {"outcome": "failed"}},
    )
    failed = projection.lookup_run("run-001").value
    assert failed is not None
    assert failed.phase == "plan-failed"
    assert failed.outcome == "failed"
    assert failed.finished_at is not None
    assert projection.lookup_artifact("run-001", "plan").reason == "artifact-publication-incomplete"
    if profile == "postgresql-emulated":
        assert not [key for (_, key) in fake_s3.objects if key.endswith("manifest.json")]
    else:
        assert not list((tmp_path / "objects").rglob("manifest.json"))

    if profile == "local":
        restarted = ProductProjection(
            SQLiteRunStore(tmp_path / "records.sqlite3"), FileArtifactStore(tmp_path / "objects")
        )
    else:
        restarted = ProductProjection(
            PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3")),
            S3ArtifactStore(fake_s3, bucket="artifacts"),
        )
    assert restarted.lookup_artifact("run-001", "plan").reason == "artifact-publication-incomplete"

    reference = restarted.publish_artifact(
        "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}"
    )
    assert restarted.lookup_artifact("run-001", "plan").value == b"{}"
    restarted.finish_run("run-001", phase="planned", outcome="succeeded", summary={}, results={})
    completed = restarted.lookup_run("run-001").value
    assert completed is not None
    assert completed.outcome == "succeeded"
    assert completed.artifact_refs == (reference,)


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
def test_manifest_complete_but_relational_mark_failed_resumes_without_republication(
    profile: str, tmp_path: Path
) -> None:
    fake_s3 = _FakeS3()
    if profile == "local":
        records = _FailingMarkSQLiteStore(tmp_path / "records.sqlite3")
        artifacts = FileArtifactStore(tmp_path / "objects")
    else:
        records = _FailingMarkPostgreSQLStore(_connect(tmp_path / "postgres-emulator.sqlite3"))
        artifacts = S3ArtifactStore(fake_s3, bucket="artifacts")
    projection = ProductProjection(records, artifacts)
    projection.create_run(_run())

    with pytest.raises(OSError, match="injected mark failure"):
        projection.publish_artifact(
            "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}"
        )

    run = projection.lookup_run("run-001").value
    assert run is not None
    assert run.artifact_refs == ()
    assert projection.lookup_artifact("run-001", "plan").reason == "artifact-publication-incomplete"
    if profile == "local":
        assert len(list((tmp_path / "objects").rglob("manifest.json"))) == 1
        counting = _CountingArtifactStore(FileArtifactStore(tmp_path / "objects"))
        restarted = ProductProjection(SQLiteRunStore(tmp_path / "records.sqlite3"), counting)
    else:
        assert len([key for (_, key) in fake_s3.objects if key.endswith("manifest.json")]) == 1
        counting = _CountingArtifactStore(S3ArtifactStore(fake_s3, bucket="artifacts"))
        restarted = ProductProjection(
            PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3")),
            counting,
        )
    assert restarted.lookup_artifact("run-001", "plan").reason == "artifact-publication-incomplete"

    reference = restarted.publish_artifact(
        "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}"
    )
    assert counting.publish_calls == 0
    assert restarted.lookup_artifact("run-001", "plan").value == b"{}"
    restarted.finish_run("run-001", phase="planned", outcome="succeeded", summary={}, results={})
    completed = restarted.lookup_run("run-001").value
    assert completed is not None
    assert completed.outcome == "succeeded"
    assert completed.artifact_refs == (reference,)
    if profile == "local":
        assert len(list((tmp_path / "objects").rglob("manifest.json"))) == 1
    else:
        assert len([key for (_, key) in fake_s3.objects if key.endswith("manifest.json")]) == 1


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
def test_published_row_with_missing_manifest_accepts_only_an_exact_repair(profile: str, tmp_path: Path) -> None:
    fake_s3 = _FakeS3()
    if profile == "local":
        projection = ProductProjection(
            SQLiteRunStore(tmp_path / "records.sqlite3"),
            FileArtifactStore(tmp_path / "objects"),
        )
    else:
        projection = ProductProjection(
            PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3")),
            S3ArtifactStore(fake_s3, bucket="artifacts"),
        )
    projection.create_run(_run())
    reference = projection.publish_artifact(
        "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"original"
    )
    if profile == "local":
        (tmp_path / "objects" / reference.manifest_key).unlink()
    else:
        fake_s3.delete(bucket="artifacts", key=reference.manifest_key)

    with pytest.raises(DuplicateArtifactError, match="published record with different content or metadata"):
        projection.publish_artifact(
            "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"different"
        )

    repaired = projection.publish_artifact(
        "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"original"
    )
    assert repaired == reference
    assert projection.lookup_artifact("run-001", "plan").value == b"original"


def test_interrupted_manifest_repair_remains_retryable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    projection = ProductProjection(
        SQLiteRunStore(tmp_path / "records.sqlite3"),
        FileArtifactStore(tmp_path / "objects"),
    )
    projection.create_run(_run())
    reference = projection.publish_artifact(
        "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"original"
    )
    manifest = tmp_path / "objects" / reference.manifest_key
    manifest.unlink()
    original_write = product_store_store._write_fsynced
    interrupted = False

    def interrupt_staged_manifest(path: Path, data: bytes) -> None:
        nonlocal interrupted
        if path.parent.name.startswith(".manifest-repair-") and not interrupted:
            interrupted = True
            path.write_bytes(data[:8])
            msg = "injected staged-manifest interruption"
            raise OSError(msg)
        original_write(path, data)

    monkeypatch.setattr(product_store_store, "_write_fsynced", interrupt_staged_manifest)
    with pytest.raises(OSError, match="staged-manifest interruption"):
        projection.publish_artifact(
            "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"original"
        )

    assert interrupted
    assert projection.lookup_artifact("run-001", "plan").reason == "manifest-unavailable"
    assert not list(manifest.parent.glob(".manifest-repair-*"))

    monkeypatch.setattr(product_store_store, "_write_fsynced", original_write)
    repaired = projection.publish_artifact(
        "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"original"
    )
    assert repaired == reference
    assert projection.lookup_artifact("run-001", "plan").value == b"original"


def test_filesystem_publication_fsyncs_private_directory_before_atomic_rename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Path] = []
    original = product_store_store._fsync_directory

    def capture(path: Path) -> None:
        calls.append(path)
        original(path)

    monkeypatch.setattr(product_store_store, "_fsync_directory", capture)
    projection = ProductProjection(
        SQLiteRunStore(tmp_path / "records.sqlite3"),
        FileArtifactStore(tmp_path / "objects"),
    )
    projection.create_run(_run())

    projection.publish_artifact("run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}")

    assert calls[0].name.startswith(".plan-")
    assert calls[1] == calls[0].parent


def test_filesystem_cleanup_failure_does_not_mask_publication_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _FailingFileStore(tmp_path / "objects")

    def fail_cleanup(path: Path) -> None:  # noqa: ARG001
        msg = "injected cleanup failure"
        raise OSError(msg)

    monkeypatch.setattr(product_store_store, "_remove_private_publication", fail_cleanup)

    with pytest.raises(OSError, match="injected interruption"):
        store.publish(_artifact_reference(), b"{}")


@pytest.mark.parametrize(
    ("object_basename", "manifest_basename", "manifest_directory"),
    [("payload", "manifest.json", "same"), ("data", "metadata.json", "same"), ("data", "manifest.json", "separate")],
)
def test_filesystem_rejects_unreadable_key_layout_before_writing(
    object_basename: str,
    manifest_basename: str,
    manifest_directory: str,
    tmp_path: Path,
) -> None:
    root = tmp_path / "objects"
    store = FileArtifactStore(root)
    reference = _artifact_reference(
        object_basename=object_basename,
        manifest_basename=manifest_basename,
        separate_manifest_directory=manifest_directory == "separate",
    )

    with pytest.raises(ValueError, match="relative sibling paths"):
        store.publish(reference, b"{}")

    assert not list(root.rglob("*"))


def test_s3_conditional_manifest_conflict_is_a_duplicate_artifact_error() -> None:
    fake_s3 = _ManifestRaceS3()
    store = S3ArtifactStore(fake_s3, bucket="artifacts")
    data = b"{}"
    digest = sha256(data).hexdigest()
    reference = ArtifactReference(
        artifact_id="plan",
        run_id="run-001",
        kind="plan",
        media_type="application/json",
        digest=digest,
        size=len(data),
        object_key=f"runs/run-001/artifacts/plan/{digest}/data",
        manifest_key=f"runs/run-001/artifacts/plan/{digest}/manifest.json",
        created_at=datetime.now(UTC),
    )

    with pytest.raises(DuplicateArtifactError):
        store.publish(reference, data)

    assert fake_s3.get(bucket="artifacts", key=reference.manifest_key) == b"winner"


def test_s3_cleanup_failure_does_not_mask_transport_failure() -> None:
    fake_s3 = _CopyAndCleanupFailingS3()
    store = S3ArtifactStore(fake_s3, bucket="artifacts")

    with pytest.raises(ConnectionError, match="injected copy failure"):
        store.publish(_artifact_reference(), b"{}")


def test_s3_cleanup_is_best_effort_after_successful_manifest_commit() -> None:
    fake_s3 = _CleanupFailingS3()
    store = S3ArtifactStore(fake_s3, bucket="artifacts")
    reference = _artifact_reference()

    store.publish(reference, b"{}")

    assert store.lookup(reference).value == b"{}"


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
@pytest.mark.parametrize(
    "retry",
    [
        {"kind": "different"},
        {"media_type": "text/plain"},
        {"data": b"different"},
    ],
    ids=["kind", "media-type", "content"],
)
def test_mismatched_pending_publication_retry_is_rejected_without_overwrite(
    profile: str, retry: dict[str, str | bytes], tmp_path: Path
) -> None:
    fake_s3 = _FakeS3()
    if profile == "local":
        records = SQLiteRunStore(tmp_path / "records.sqlite3")
        artifacts = _FailingFileStore(tmp_path / "objects")
    else:
        records = PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3"))
        artifacts = _FailingS3Store(fake_s3, bucket="artifacts")
    projection = ProductProjection(records, artifacts)
    projection.create_run(_run())

    with pytest.raises(OSError, match="injected interruption"):
        projection.publish_artifact(
            "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}"
        )

    if profile == "local":
        counting = _CountingArtifactStore(FileArtifactStore(tmp_path / "objects"))
    else:
        counting = _CountingArtifactStore(S3ArtifactStore(fake_s3, bucket="artifacts"))
    resumed = ProductProjection(records, counting)
    kind = retry.get("kind", "plan")
    media_type = retry.get("media_type", "application/json")
    data = retry.get("data", b"{}")
    assert isinstance(kind, str)
    assert isinstance(media_type, str)
    assert isinstance(data, bytes)
    with pytest.raises(DuplicateArtifactError, match="pending publication with different content or metadata"):
        resumed.publish_artifact("run-001", artifact_id="plan", kind=kind, media_type=media_type, data=data)

    assert counting.publish_calls == 0
    assert resumed.lookup_artifact("run-001", "plan").reason == "artifact-publication-incomplete"
    resumed.publish_artifact("run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}")
    assert resumed.lookup_artifact("run-001", "plan").value == b"{}"


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
def test_duplicate_artifact_identity_is_rejected_before_a_second_provider_write(profile: str, tmp_path: Path) -> None:
    fake_s3 = _FakeS3()
    if profile == "local":
        records = SQLiteRunStore(tmp_path / "records.sqlite3")
        counting = _CountingArtifactStore(FileArtifactStore(tmp_path / "objects"))
    else:
        records = PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3"))
        counting = _CountingArtifactStore(S3ArtifactStore(fake_s3, bucket="artifacts"))
    projection = ProductProjection(records, counting)
    projection.create_run(_run())
    projection.publish_artifact(
        "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"first"
    )

    with pytest.raises(DuplicateArtifactError):
        projection.publish_artifact(
            "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"different"
        )

    assert counting.publish_calls == 1
    run = projection.lookup_run("run-001").value
    assert run is not None
    assert len(run.artifact_refs) == 1
    if profile == "local":
        assert len(list((tmp_path / "objects").rglob("manifest.json"))) == 1
    else:
        assert len([key for (_, key) in fake_s3.objects if key.endswith("manifest.json")]) == 1


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
def test_missing_object_is_unavailable_without_hiding_run(profile: str, tmp_path: Path) -> None:
    fake_s3 = _FakeS3()
    if profile == "local":
        projection = local_product_projection(tmp_path / "cache")
    else:
        projection = ProductProjection(
            PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3")),
            S3ArtifactStore(fake_s3, bucket="artifacts"),
        )
    projection.create_run(_run())
    reference = projection.publish_artifact(
        "run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}"
    )
    if profile == "local":
        (tmp_path / "cache" / "artifacts" / reference.object_key).unlink()
    else:
        fake_s3.delete(bucket="artifacts", key=reference.object_key)

    assert projection.lookup_artifact("run-001", "plan").reason == "data-unavailable"
    assert projection.lookup_run("run-001").available
    with pytest.raises(ArtifactUnavailableError, match="data-unavailable"):
        projection.finish_run("run-001", phase="planned", outcome="succeeded", summary={}, results={})
    unchanged = projection.lookup_run("run-001").value
    assert unchanged is not None
    assert unchanged.outcome is None


def test_expired_reference_is_explicit_and_run_remains_readable(provider: ProductProjection) -> None:
    digest = "a" * 64
    expired = ArtifactReference(
        artifact_id="expired-plan",
        run_id="run-001",
        kind="plan",
        media_type="application/json",
        digest=digest,
        size=2,
        object_key=f"runs/run-001/artifacts/expired-plan/{digest}/data",
        manifest_key=f"runs/run-001/artifacts/expired-plan/{digest}/manifest.json",
        created_at=datetime(2026, 8, 8, tzinfo=UTC),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    provider.create_run(_run())
    provider._records.reserve_artifact(expired)
    provider._records.mark_artifact_published(expired)

    assert provider.lookup_artifact("run-001", "expired-plan").reason == "artifact-expired"
    assert provider.lookup_run("run-001").available


@pytest.mark.parametrize(
    ("created_at", "expires_at"),
    [
        (datetime(2026, 8, 8), None),  # noqa: DTZ001 - deliberate naive-value validation case.
        (
            datetime(2026, 8, 8, tzinfo=UTC),
            datetime(2026, 8, 9),  # noqa: DTZ001 - deliberate naive-value validation case.
        ),
    ],
)
def test_artifact_reference_timestamps_require_timezones(created_at: datetime, expires_at: datetime | None) -> None:
    digest = "a" * 64

    with pytest.raises(ValidationError, match="artifact-reference timestamps must include a timezone"):
        ArtifactReference(
            artifact_id="plan",
            run_id="run-001",
            kind="plan",
            media_type="application/json",
            digest=digest,
            size=2,
            object_key=f"runs/run-001/artifacts/plan/{digest}/data",
            manifest_key=f"runs/run-001/artifacts/plan/{digest}/manifest.json",
            created_at=created_at,
            expires_at=expires_at,
        )


def test_prefect_execution_timestamp_requires_a_timezone() -> None:
    with pytest.raises(ValidationError, match="Prefect execution timestamps must include a timezone"):
        PrefectExecutionLink(
            flow_run_id="flow-001",
            purpose="plan",
            attempt=1,
            last_observed_at=datetime(2026, 8, 8),  # noqa: DTZ001 - deliberate validation case.
        )


def test_filesystem_path_guard_rejects_resolved_parent_escape(tmp_path: Path) -> None:
    store = FileArtifactStore(tmp_path / "objects")

    with pytest.raises(ValueError, match="escapes its configured root"):
        store._path("valid/../../../outside/data")


@pytest.mark.parametrize("manifest", [b"[]", b"42", b"null", b'"manifest"'])
def test_non_mapping_manifest_is_reported_as_invalid(manifest: bytes) -> None:
    data = b"{}"
    digest = sha256(data).hexdigest()
    reference = ArtifactReference(
        artifact_id="plan",
        run_id="run-001",
        kind="plan",
        media_type="application/json",
        digest=digest,
        size=len(data),
        object_key=f"runs/run-001/artifacts/plan/{digest}/data",
        manifest_key=f"runs/run-001/artifacts/plan/{digest}/manifest.json",
        created_at=datetime.now(UTC),
    )

    assert product_store_store._validate_publication(reference, manifest, data).reason == "manifest-invalid"


def test_redaction_precedes_every_relational_and_artifact_write(redaction_provider: ProductProjection) -> None:
    secret = "canary-secret-649"  # noqa: S105 - deliberate persistence-boundary canary.
    record = _run().model_copy(
        update={
            "configuration_reference": f"config:{secret}",
            "actor": secret,
            "audit_links": (f"https://{secret}@audit.invalid",),
            "summary": {"nested": [secret]},
        }
    )
    redaction_provider.create_run(record, secrets=(secret,))
    redaction_provider.publish_artifact(
        "run-001",
        artifact_id="result",
        kind="result",
        media_type="application/json",
        data=f'{{"credential":"{secret}"}}'.encode(),
        secrets=(secret,),
    )
    redaction_provider.finish_run(
        "run-001",
        phase="applied",
        outcome="succeeded",
        summary={"message": secret},
        results={"url": f"https://{secret}@example.invalid"},
        secrets=(secret,),
    )

    loaded = redaction_provider.lookup_run("run-001").value
    artifact = redaction_provider.lookup_artifact("run-001", "result").value
    assert loaded is not None
    assert secret not in loaded.model_dump_json()
    assert artifact is not None
    assert secret.encode() not in artifact
    assert b"***" in artifact


# A value a JSON serializer cannot write verbatim: a quote, a backslash, a line break, a
# control character and a non-ASCII letter each come out escaped, or re-encoded, in the bytes.
_ESCAPED_SECRET = 'pa"ss\\wörd\n-\x01-canary-649'  # noqa: S105 - deliberate persistence-boundary canary.


class _ReviewCanary(BaseModel):
    operations: list[dict[str, str]]


@pytest.mark.parametrize(
    "serialize",
    [
        pytest.param(
            lambda value: _ReviewCanary(operations=[{"note": f"auth {value}"}]).model_dump_json().encode(),
            id="model-dump-json",
        ),
        pytest.param(lambda value: json.dumps({"operations": [{"note": f"auth {value}"}]}).encode(), id="json-ascii"),
        pytest.param(
            lambda value: json.dumps({"operations": [{"note": f"auth {value}"}]}, ensure_ascii=False).encode(),
            id="json-unicode",
        ),
    ],
)
def test_a_public_json_artifact_is_redacted_whatever_escaping_its_serializer_used(
    serialize: Callable[[str], bytes], redaction_provider: ProductProjection
) -> None:
    redaction_provider.create_run(_run())

    reference = redaction_provider.publish_artifact(
        "run-001",
        artifact_id="plan-review",
        kind="saved-plan-review",
        media_type="application/json",
        data=serialize(_ESCAPED_SECRET),
        secrets=(_ESCAPED_SECRET,),
    )

    artifact = redaction_provider.lookup_artifact("run-001", "plan-review").value
    assert artifact is not None
    forms = {
        _ESCAPED_SECRET,
        json.dumps(_ESCAPED_SECRET)[1:-1],
        json.dumps(_ESCAPED_SECRET, ensure_ascii=False)[1:-1],
    }
    assert [form for form in forms if form.encode() in artifact] == []
    assert json.loads(artifact) == {"operations": [{"note": "auth ***"}]}
    assert reference.digest == sha256(artifact).hexdigest()
    assert reference.size == len(artifact)


def test_a_public_json_artifact_is_redacted_inside_json_text_held_by_a_field(
    redaction_provider: ProductProjection,
) -> None:
    """A field that stores a serialized document holds the secret JSON-escaped once more."""
    redaction_provider.create_run(_run())
    nested = json.dumps({"pw": _ESCAPED_SECRET})

    redaction_provider.publish_artifact(
        "run-001",
        artifact_id="plan-review",
        kind="saved-plan-review",
        media_type="application/json",
        data=json.dumps({"operations": [{"payload": {"config": nested}}]}).encode(),
        secrets=(_ESCAPED_SECRET,),
    )

    artifact = redaction_provider.lookup_artifact("run-001", "plan-review").value
    assert artifact is not None
    config = json.loads(artifact)["operations"][0]["payload"]["config"]
    assert json.loads(config) == {"pw": "***"}


def test_a_public_text_artifact_is_redacted_in_its_raw_and_json_escaped_forms(
    redaction_provider: ProductProjection,
) -> None:
    redaction_provider.create_run(_run())
    escaped = json.dumps(_ESCAPED_SECRET)[1:-1]

    redaction_provider.publish_artifact(
        "run-001",
        artifact_id="log",
        kind="log",
        media_type="text/plain",
        data=f"raw {_ESCAPED_SECRET} quoted {escaped}".encode(),
        secrets=(_ESCAPED_SECRET,),
    )

    assert redaction_provider.lookup_artifact("run-001", "log").value == b"raw *** quoted ***"


def test_a_public_json_artifact_stays_valid_json_when_a_secret_is_a_number(
    redaction_provider: ProductProjection,
) -> None:
    """Rewriting digits inside a number leaves bytes the plan reader cannot parse."""
    secret = "86427531"  # noqa: S105 - deliberate persistence-boundary canary.
    redaction_provider.create_run(_run())

    redaction_provider.publish_artifact(
        "run-001",
        artifact_id="plan-review",
        kind="saved-plan-review",
        media_type="application/json",
        data=json.dumps({"vlan": 7, "asn": int(secret), "serial": int(f"1{secret}")}).encode(),
        secrets=(secret,),
    )

    artifact = redaction_provider.lookup_artifact("run-001", "plan-review").value
    assert artifact is not None
    assert json.loads(artifact) == {"vlan": 7, "asn": "***", "serial": "***"}


@pytest.mark.parametrize(
    ("data", "secret"),
    [
        pytest.param(TypeAdapter(dict[str, float]).dump_json({"number": -1e100}), "-1e100", id="pydantic-exponent"),
        pytest.param(b'{"number":123456789012345678901234.0}', "901234567890", id="long-float"),
        pytest.param(b'{"number":-1.000E100}', "-1.000E100", id="uppercase-exponent"),
        pytest.param(b'{"number":-0.000000}', "-0.000000", id="negative-zero"),
    ],
)
def test_a_public_json_artifact_masks_the_complete_matching_number_token(
    data: bytes, secret: str, redaction_provider: ProductProjection
) -> None:
    """Mask a matching original numeric token as a whole on every provider."""
    redaction_provider.create_run(_run())

    reference = redaction_provider.publish_artifact(
        "run-001",
        artifact_id="plan-review",
        kind="saved-plan-review",
        media_type="application/json",
        data=data,
        secrets=(secret,),
    )

    artifact = redaction_provider.lookup_artifact("run-001", "plan-review").value
    assert artifact is not None
    assert json.loads(artifact) == {"number": "***"}
    assert secret.encode() not in artifact
    assert reference.digest == sha256(artifact).hexdigest()
    assert reference.size == len(artifact)


def test_a_public_json_artifact_preserves_nonmatching_numbers_and_boolean_values(
    redaction_provider: ProductProjection,
) -> None:
    """Keep the original bytes when no numeric or boolean value matches a secret."""
    data = b'{ "number": -1e100, "precise": 123456789012345678901234.0, "flag": true, "empty": null }'
    redaction_provider.create_run(_run())
    redaction_provider.publish_artifact(
        "run-001",
        artifact_id="plan-review",
        kind="saved-plan-review",
        media_type="application/json",
        data=data,
        secrets=("unmatched-canary",),
    )

    assert redaction_provider.lookup_artifact("run-001", "plan-review").value == data


@pytest.mark.skipif(sys.version_info < (3, 11), reason="The Sync service requires Python 3.11 or later.")
def test_a_public_json_artifact_plan_with_a_matching_number_is_retrievable_through_authenticated_http(
    redaction_provider: ProductProjection,
) -> None:
    """Use the worker's review serializer and publication method, then the real plan route."""
    pytest.importorskip("prefect")
    pytest.importorskip("fastapi")
    pytest.importorskip("psycopg")
    from fastapi.testclient import TestClient

    from infrahub_sync.plan.identity import operation_id
    from infrahub_sync.plan.models import PlanManifest, PlannedOperation
    from infrahub_sync.plan.review import SavedPlan
    from infrahub_sync.service import flow as service_flow
    from infrahub_sync.service.app import create_app
    from infrahub_sync.service.service import PLAN_ARTIFACT_ID, RunService
    from tests.service.accounts import seed_accounts

    token = "plan-review-auth-canary"  # noqa: S105 - synthetic authentication credential.
    secret = "-1e100"  # noqa: S105 - synthetic numeric credential.
    resolver = seed_accounts(redaction_provider, {"reviewer": {"token": token}}).resolver
    redaction_provider.create_run(_run())
    saved = SavedPlan(
        manifest=PlanManifest(
            format_version=2,
            run_id="run-001",
            created_at="2026-08-08T12:00:00+00:00",
            config_version="a" * 64,
            source_snapshot=[],
            operations_count=1,
            delete_operations_computed=True,
            plan_checksum="b" * 64,
        ),
        operations=[
            PlannedOperation(
                operation_id=operation_id("create", "Example", {"name": "example"}),
                action="create",
                kind="Example",
                identity={"name": "example"},
                tier=0,
                payload={"name": "example", "number": -1e100, "unchanged": 7, "flag": True},
            )
        ],
        checksum_ok=True,
        verification_notes=[],
    )
    serialized = service_flow._review_document("run-001", saved).model_dump_json().encode()
    assert b'"number":-1e100' in serialized

    service_flow._publish_plan(redaction_provider, "run-001", saved, (secret,))

    service = RunService(redaction_provider, MagicMock(), secrets=resolver.secret_values)
    with TestClient(create_app(service, resolver)) as client:
        assert client.get("/runs/run-001/plan").status_code == 401
        response = client.get("/runs/run-001/plan", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["operations"][0]["payload"] == {
        "name": "example",
        "number": "***",
        "unchanged": 7,
        "flag": True,
    }
    artifact = redaction_provider.lookup_artifact("run-001", PLAN_ARTIFACT_ID).value
    assert artifact is not None
    assert json.loads(artifact) == response.json()
    assert secret.encode() not in artifact


def test_a_public_json_artifact_masks_a_number_written_without_the_exponent_sign(
    redaction_provider: ProductProjection,
) -> None:
    """Pydantic writes 1e100 where json.dumps writes 1e+100; the decoded pass still sees the secret."""
    secret = "1e+100"  # noqa: S105 - deliberate persistence-boundary canary.
    redaction_provider.create_run(_run())

    redaction_provider.publish_artifact(
        "run-001",
        artifact_id="plan-review",
        kind="saved-plan-review",
        media_type="application/json",
        data=b'{"operations":[{"payload":{"x":1e100}}]}',
        secrets=(secret,),
    )

    artifact = redaction_provider.lookup_artifact("run-001", "plan-review").value
    assert artifact is not None
    assert json.loads(artifact) == {"operations": [{"payload": {"x": "***"}}]}


def test_a_public_json_artifact_whose_keys_collapse_under_redaction_is_refused(
    redaction_provider: ProductProjection,
) -> None:
    """Two keys that redact to the same text would publish a document with a duplicate key."""
    secret = "collapse-canary-5521"  # noqa: S105 - deliberate persistence-boundary canary.
    redaction_provider.create_run(_run())

    with pytest.raises(ValueError, match="collapse multiple mapping keys"):
        redaction_provider.publish_artifact(
            "run-001",
            artifact_id="plan-review",
            kind="saved-plan-review",
            media_type="application/json",
            data=json.dumps({secret: "one", "***": "two"}).encode(),
            secrets=(secret,),
        )

    assert redaction_provider.lookup_artifact("run-001", "plan-review").value is None


def test_a_public_json_artifact_without_secrets_is_published_byte_for_byte(
    redaction_provider: ProductProjection,
) -> None:
    """With nothing to redact, the bytes are stored as given, spacing included."""
    data = b'{ "operations" : [ { "note" : "nothing to hide" } ] }'
    redaction_provider.create_run(_run())

    redaction_provider.publish_artifact(
        "run-001",
        artifact_id="plan-review",
        kind="saved-plan-review",
        media_type="application/json",
        data=data,
        secrets=(),
    )

    assert redaction_provider.lookup_artifact("run-001", "plan-review").value == data


@pytest.mark.parametrize("mutation", ["create", "finish"])
def test_redaction_key_collision_is_rejected_before_a_relational_write(
    mutation: str, provider: ProductProjection
) -> None:
    secret = "secret-key-649"  # noqa: S105 - deliberate redaction collision.
    collision = {secret: "one", "***": "two"}

    if mutation == "create":
        with pytest.raises(ValueError, match="collapse multiple mapping keys"):
            provider.create_run(_run().model_copy(update={"summary": collision}), secrets=(secret,))
        assert provider.lookup_run("run-001").reason == "run-not-found"
    else:
        provider.create_run(_run())
        with pytest.raises(ValueError, match="collapse multiple mapping keys"):
            provider.finish_run(
                "run-001",
                phase="planned",
                outcome="succeeded",
                summary=collision,
                results={},
                secrets=(secret,),
            )
        unchanged = provider.lookup_run("run-001").value
        assert unchanged is not None
        assert unchanged.outcome is None


def test_finish_run_uses_the_create_run_json_normalization_boundary(provider: ProductProjection) -> None:
    provider.create_run(_run().model_copy(update={"summary": {"payload": b"created"}}))

    provider.finish_run(
        "run-001",
        phase="planned",
        outcome="succeeded",
        summary={"payload": b"finished"},
        results={"payload": b"result"},
    )

    loaded = provider.lookup_run("run-001").value
    assert loaded is not None
    assert loaded.summary == {"payload": "finished"}
    assert loaded.results == {"payload": "result"}


def test_finish_run_redacts_secrets_carried_in_bytes_before_persistence(provider: ProductProjection) -> None:
    secret = "bytes-secret-649"  # noqa: S105 - deliberate persistence-boundary canary.
    provider.create_run(_run())

    provider.finish_run(
        "run-001",
        phase="planned",
        outcome="succeeded",
        summary={"payload": f"summary:{secret}".encode()},
        results={"payload": f"result:{secret}".encode()},
        secrets=(secret,),
    )

    loaded = provider.lookup_run("run-001").value
    assert loaded is not None
    assert secret not in loaded.model_dump_json()
    assert loaded.summary == {"payload": "summary:***"}
    assert loaded.results == {"payload": "result:***"}


def test_finish_run_rejects_non_utf8_bytes_before_updating_the_record(provider: ProductProjection) -> None:
    provider.create_run(_run())

    with pytest.raises(UnicodeDecodeError):
        provider.finish_run(
            "run-001",
            phase="planned",
            outcome="succeeded",
            summary={"payload": b"\xff"},
            results={},
        )

    unchanged = provider.lookup_run("run-001").value
    assert unchanged is not None
    assert unchanged.outcome is None


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
def test_secret_canary_is_absent_from_raw_provider_contents(
    profile: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(globals(), "_APPEND_ORDINAL", count(1))
    secret = "raw-provider-canary-649"  # noqa: S105 - deliberate persistence-boundary canary.
    fake_s3 = _FakeS3()
    if profile == "local":
        database = tmp_path / "local.sqlite3"
        projection = ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    else:
        database = tmp_path / "postgres-emulator.sqlite3"
        projection = ProductProjection(
            PostgreSQLRunStore(_connect(database)),
            S3ArtifactStore(fake_s3, bucket="artifacts"),
        )
    projection.create_run(
        _run().model_copy(update={"actor": secret, "results": {"credential": secret}}),
        secrets=(secret,),
    )
    _append_execution(
        projection,
        "run-001",
        PrefectExecutionLink(flow_run_id="flow-001", purpose=f"plan:{secret}", attempt=1),
        secrets=(secret,),
    )
    projection.publish_artifact(
        "run-001",
        artifact_id="result",
        kind="result",
        media_type="text/plain",
        data=f"artifact contains {secret}".encode(),
        secrets=(secret,),
    )

    persisted = database.read_bytes()
    if profile == "local":
        persisted += b"".join(path.read_bytes() for path in (tmp_path / "objects").rglob("*") if path.is_file())
    else:
        persisted += b"".join(fake_s3.objects.values())
    assert secret.encode() not in persisted


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
def test_pending_publication_persists_no_secret_canary(profile: str, tmp_path: Path) -> None:
    secret = "pending-provider-canary-649"  # noqa: S105 - deliberate persistence-boundary canary.
    fake_s3 = _FakeS3()
    if profile == "local":
        database = tmp_path / "local.sqlite3"
        projection = ProductProjection(_FailingMarkSQLiteStore(database), FileArtifactStore(tmp_path / "objects"))
    else:
        database = tmp_path / "postgres-emulator.sqlite3"
        projection = ProductProjection(
            _FailingMarkPostgreSQLStore(_connect(database)),
            S3ArtifactStore(fake_s3, bucket="artifacts"),
        )
    projection.create_run(_run())

    with pytest.raises(OSError, match="injected mark failure"):
        projection.publish_artifact(
            "run-001",
            artifact_id="result",
            kind=f"result:{secret}",
            media_type=f"text/{secret}",
            data=f"artifact contains {secret}".encode(),
            secrets=(secret,),
        )

    persisted = database.read_bytes()
    if profile == "local":
        persisted += b"".join(path.read_bytes() for path in (tmp_path / "objects").rglob("*") if path.is_file())
    else:
        persisted += b"".join(fake_s3.objects.values())
    assert secret.encode() not in persisted
    assert projection.lookup_artifact("run-001", "result").reason == "artifact-publication-incomplete"

    if profile == "local":
        resumed = ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    else:
        resumed = ProductProjection(
            PostgreSQLRunStore(_connect(database)),
            S3ArtifactStore(fake_s3, bucket="artifacts"),
        )
    resumed.publish_artifact(
        "run-001",
        artifact_id="result",
        kind=f"result:{secret}",
        media_type=f"text/{secret}",
        data=f"artifact contains {secret}".encode(),
        secrets=(secret,),
    )
    assert resumed.lookup_artifact("run-001", "result").value == b"artifact contains ***"

    persisted = database.read_bytes()
    if profile == "local":
        persisted += b"".join(path.read_bytes() for path in (tmp_path / "objects").rglob("*") if path.is_file())
    else:
        persisted += b"".join(fake_s3.objects.values())
    assert secret.encode() not in persisted


def test_local_profile_survives_restart_and_does_not_depend_on_cwd(tmp_path: Path) -> None:
    cache = tmp_path / "explicit-cache"
    first_cwd = tmp_path / "first"
    second_cwd = tmp_path / "second"
    first_cwd.mkdir()
    second_cwd.mkdir()
    create_script = """
from datetime import datetime, timezone
from pathlib import Path
from infrahub_sync.product_store import ProductRun, local_product_projection
p = local_product_projection(Path(sys.argv[1]))
p.create_run(ProductRun(run_id='run-001', operation='sync', configuration_reference='cfg',
    started_at=datetime.now(timezone.utc), phase='syncing'))
p.publish_artifact('run-001', artifact_id='result', kind='result', media_type='text/plain', data=b'durable')
"""
    read_script = """
from pathlib import Path
from infrahub_sync.product_store import local_product_projection
p = local_product_projection(Path(sys.argv[1]))
assert p.lookup_run('run-001').available
assert p.lookup_artifact('run-001', 'result').value == b'durable'
"""
    for cwd, script in ((first_cwd, create_script), (second_cwd, read_script)):
        result = subprocess.run(  # noqa: S603 - fixed interpreter and test-owned script.
            [sys.executable, "-c", "import sys\n" + script, str(cache)],
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
    assert cache.is_dir()
    assert not (first_cwd / ".infrahub-sync-cache").exists()
    assert not (second_cwd / ".infrahub-sync-cache").exists()


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
def test_provider_profile_survives_reconstruction(profile: str, tmp_path: Path) -> None:
    fake_s3 = _FakeS3()

    def build() -> ProductProjection:
        if profile == "local":
            return local_product_projection(tmp_path / "cache")
        return ProductProjection(
            PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3")),
            S3ArtifactStore(fake_s3, bucket="artifacts"),
        )

    before_restart = build()
    before_restart.create_run(_run())
    before_restart.publish_artifact(
        "run-001", artifact_id="result", kind="result", media_type="text/plain", data=b"durable"
    )

    after_restart = build()

    assert after_restart.lookup_run("run-001").available
    assert after_restart.lookup_artifact("run-001", "result").value == b"durable"


def test_production_factories_share_exact_configuration_run_and_artifact_state(tmp_path: Path) -> None:
    """Independent API and worker factories observe one production-profile backend."""
    database = tmp_path / "shared-postgresql-emulator.sqlite3"
    fake_s3 = _FakeS3()

    def build() -> ProductProjection:
        return product_store.production_product_projection(
            connect=_connect(database),
            s3_client=fake_s3,
            bucket="shared-artifacts",
            prefix="shared-state",
        )

    api_projection = _with_named_credentials(build())
    worker_projection = build()
    version = api_projection.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)
    expected_run = ProductRun(
        run_id="run-shared-production-state",
        operation="plan",
        configuration_reference=f"{version.config_id}@{version.registry_version}",
        config_id=version.config_id,
        registry_version=version.registry_version,
        configuration_checksum=version.configuration_checksum,
        actor="api",
        started_at=datetime(2026, 8, 29, 12, tzinfo=UTC),
        phase="accepted",
    )
    api_projection.create_run(expected_run)

    assert worker_projection.lookup_configuration_version(version.config_id, version.registry_version).value == version
    assert worker_projection.lookup_run(expected_run.run_id).value == expected_run

    reference = worker_projection.publish_artifact(
        expected_run.run_id,
        artifact_id="shared-artifact",
        kind="integration-proof",
        media_type="text/plain",
        data=b"shared durable state",
    )
    expected_published_run = expected_run.model_copy(update={"artifact_refs": (reference,)})

    assert api_projection.lookup_run(expected_run.run_id).value == expected_published_run
    assert api_projection.lookup_artifact(expected_run.run_id, "shared-artifact").value == b"shared durable state"


def test_local_profile_rejects_a_cwd_relative_cache_location() -> None:
    with pytest.raises(ValueError, match="cache_location must be absolute"):
        local_product_projection(Path("relative-cache"))


# --- Configuration registry -------------------------------------------------------------------


def test_configuration_version_requires_timezone() -> None:
    with pytest.raises(ValidationError, match="configuration-version timestamps must include a timezone"):
        ConfigurationVersion(
            config_id="20260808T1200-aaaaaaaa",
            registry_version=1,
            configuration_checksum="a" * 64,
            declared_content={},
            created_at=datetime(2026, 8, 8),  # noqa: DTZ001 - deliberate naive-value validation case.
        )


def test_configuration_summary_requires_timezone() -> None:
    with pytest.raises(ValidationError, match="configuration timestamps must include a timezone"):
        ConfigurationSummary(
            config_id="20260808T1200-aaaaaaaa",
            created_at=datetime(2026, 8, 8),  # noqa: DTZ001 - deliberate naive-value validation case.
        )


@pytest.mark.parametrize("registry_version", [0, -1])
def test_configuration_version_rejects_a_non_positive_registry_version(registry_version: int) -> None:
    with pytest.raises(ValidationError, match="greater than or equal to 1"):
        ConfigurationVersion(
            config_id="20260808T1200-aaaaaaaa",
            registry_version=registry_version,
            configuration_checksum="a" * 64,
            declared_content={},
            created_at=datetime.now(UTC),
        )


def test_configuration_version_is_frozen() -> None:
    version = ConfigurationVersion(
        config_id="20260808T1200-aaaaaaaa",
        registry_version=1,
        configuration_checksum="a" * 64,
        declared_content={},
        created_at=datetime.now(UTC),
    )

    with pytest.raises(ValidationError, match="frozen"):
        version.registry_version = 2  # type: ignore[misc]


_ALLOWED_STORE_CONFIGURATION_METHODS = frozenset(
    {
        "configuration_exists",
        "create_configuration",
        "add_configuration_version",
        "lookup_configuration",
        "lookup_configuration_version",
        "configuration_version_exists",
        "list_configurations",
        "list_configuration_versions",
        "list_configuration_page",
        "list_configuration_version_page",
        "lookup_configuration_baseline",
        # The configuration versions that the history entry of the active version of an adapter
        # listed as not valid (spec 031, phase 11). A read.
        "read_not_valid_configurations",
    }
)
_ALLOWED_PROJECTION_CONFIGURATION_METHODS = frozenset(
    {
        "create_configuration",
        "add_configuration_version",
        "lookup_configuration",
        "lookup_configuration_version",
        "configuration_version_exists",
        "list_configurations",
        "list_configuration_versions",
        "list_configuration_page",
        "list_configuration_version_page",
        "lookup_configuration_baseline",
        # Build the declarations that a sync configuration is validated with (spec 031). Neither writes.
        "new_configuration_declarations",
        "configuration_declarations",
        # The configuration versions that the history entry of the active version of an adapter
        # listed as not valid (spec 031, phase 11). A read.
        "read_not_valid_configurations",
    }
)


def test_no_public_configuration_method_deletes_or_updates_a_version() -> None:
    """Configuration versions are append-only. Pins the exact set of public
    configuration-facing methods on ``ProductProjection`` and both relational stores,
    structurally, rather than by name-guessing for words like "delete": a future
    ``delete_configuration_version()`` or ``update_configuration_version()`` would sail
    through ``test_public_surface_is_exactly_the_supported_contract`` undetected, since that
    test pins only the module's ``__all__``, not method names on these classes.
    """
    for cls, allowed in (
        (SQLiteRunStore, _ALLOWED_STORE_CONFIGURATION_METHODS),
        (PostgreSQLRunStore, _ALLOWED_STORE_CONFIGURATION_METHODS),
        (ProductProjection, _ALLOWED_PROJECTION_CONFIGURATION_METHODS),
    ):
        public = {
            name
            for name in dir(cls)
            if not name.startswith("_") and "configuration" in name.lower() and callable(getattr(cls, name))
        }
        assert public == allowed, f"{cls.__name__} exposes unexpected configuration methods: {public - allowed}"

    # Belt-and-suspenders directly on the SQL surface: no statement anywhere in the store
    # module issues a DELETE or UPDATE against the append-only configuration_versions table.
    source = Path(product_store_store.__file__).read_text(encoding="utf-8")
    assert not re.search(r"\b(DELETE\s+FROM|UPDATE)\s+configuration_versions\b", source, re.IGNORECASE)


def test_created_configuration_round_trips_its_first_version(provider: ProductProjection) -> None:
    sync_configuration = _sync_configuration()

    version = provider.create_configuration(sync_configuration, declarations=PACKAGED_DECLARATIONS)

    assert version.registry_version == 1
    assert version.configuration_checksum == sync_configuration.checksum()
    assert version.declared_content == sync_configuration.declared_content()
    summary = provider.lookup_configuration(version.config_id)
    assert summary.available
    assert summary.value is not None
    assert summary.value.config_id == version.config_id
    assert provider.lookup_configuration_version(version.config_id, 1).value == version
    assert provider.list_configuration_versions(version.config_id) == (version,)


def test_insert_configuration_version_row_rejects_a_checksum_content_mismatch(tmp_path: Path) -> None:
    """The store trusts ``sync_configuration.checksum()`` and separately persists
    ``sync_configuration.declared_content()``; nothing else checks they correspond, and an append-only
    table gets no later chance to catch drift between the two."""
    store = SQLiteRunStore(tmp_path / "records.sqlite3")
    # The raw store holds no stored credential, so the sync configurations of this test name none.
    first = store.create_configuration(_sync_configuration(credentials=False), declarations=PACKAGED_DECLARATIONS)
    mismatched = ConfigurationVersion(
        config_id=first.config_id,
        registry_version=2,
        configuration_checksum="a" * 64,
        declared_content={"does": "not-match-the-checksum-above"},
        created_at=datetime.now(UTC),
    )

    connection = store._connect()
    try:
        cursor = connection.cursor()
        with pytest.raises(AssertionError, match="does not digest"):
            store._insert_configuration_version_row(cursor, mismatched, name=None)
    finally:
        connection.close()


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
def test_configuration_registry_survives_store_reconstruction(profile: str, tmp_path: Path) -> None:
    fake_s3 = _FakeS3()

    def build() -> ProductProjection:
        if profile == "local":
            return local_product_projection(tmp_path / "cache")
        return ProductProjection(
            PostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3")),
            S3ArtifactStore(fake_s3, bucket="artifacts"),
        )

    before_restart = _with_named_credentials(build())
    first = before_restart.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)
    second, _ = before_restart.add_configuration_version(
        first.config_id, _sync_configuration(verify_ssl=False), declarations=PACKAGED_DECLARATIONS
    )

    after_restart = build()

    assert after_restart.lookup_configuration(first.config_id).available
    assert after_restart.list_configuration_versions(first.config_id) == (first, second)
    assert after_restart.lookup_configuration_version(first.config_id, 2) == product_store.LookupResult(value=second)


def test_list_configurations_orders_by_created_at_then_config_id_on_sqlite_and_emulated_postgresql(
    provider: ProductProjection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The configurations listing carries one total ORDER BY: ``created_at``, then ``config_id``.

    ``created_at`` is server-generated, so on an append-only table insertion order equals
    timestamp order and a missing ORDER BY would pass trivially. The generated IDs and the
    clock are therefore pinned so two rows share one ``created_at`` (only the ``config_id``
    tiebreak separates them) and the last-inserted row carries the earliest timestamp (only
    ordering by ``created_at`` puts it first).
    """
    assert provider.list_configurations() == ()
    registrations = (
        ("config-b", datetime(2026, 8, 8, 12, 30, tzinfo=UTC)),
        ("config-a", datetime(2026, 8, 8, 12, 30, tzinfo=UTC)),
        ("config-z", datetime(2026, 8, 8, 12, 0, tzinfo=UTC)),
    )
    ids = iter([config_id for config_id, _ in registrations])
    clock = iter([created_at for _, created_at in registrations])
    monkeypatch.setattr(product_store_store, "_generate_config_id", lambda: next(ids))
    monkeypatch.setattr(product_store_store, "datetime", SimpleNamespace(now=lambda tz: next(clock)))  # noqa: ARG005
    for config_id, _ in registrations:
        provider.create_configuration(_named_sync_configuration(config_id), declarations=PACKAGED_DECLARATIONS)

    listed = provider.list_configurations()

    assert listed == (
        ConfigurationSummary(
            config_id="config-z",
            created_at=datetime(2026, 8, 8, 12, 0, tzinfo=UTC),
            name="config-z",
            latest_version=1,
        ),
        ConfigurationSummary(
            config_id="config-a",
            created_at=datetime(2026, 8, 8, 12, 30, tzinfo=UTC),
            name="config-a",
            latest_version=1,
        ),
        ConfigurationSummary(
            config_id="config-b",
            created_at=datetime(2026, 8, 8, 12, 30, tzinfo=UTC),
            name="config-b",
            latest_version=1,
        ),
    )
    assert provider.list_configurations() == listed


def test_distinct_configurations_without_a_name_may_share_identical_configuration_content(
    name_provider: ProductProjection,
) -> None:
    sync_configuration = _named_sync_configuration("")

    first = name_provider.create_configuration(sync_configuration, declarations=PACKAGED_DECLARATIONS)
    second = name_provider.create_configuration(sync_configuration, declarations=PACKAGED_DECLARATIONS)

    assert first.config_id != second.config_id
    assert first.configuration_checksum == second.configuration_checksum
    assert first.registry_version == second.registry_version == 1
    assert _configuration_name(name_provider, first.config_id) is None
    assert _configuration_name(name_provider, second.config_id) is None


def test_registering_a_name_another_configuration_has_is_refused_and_stores_nothing(
    name_provider: ProductProjection,
) -> None:
    first = name_provider.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)

    with pytest.raises(ConfigurationNameInUseError) as refusal:
        name_provider.create_configuration(_sync_configuration(verify_ssl=False), declarations=PACKAGED_DECLARATIONS)

    assert (refusal.value.config_id, refusal.value.name) == (first.config_id, "from-netbox")
    assert [summary.config_id for summary in name_provider.list_configurations()] == [first.config_id]


def test_a_new_version_with_the_name_of_another_configuration_is_refused_and_stores_nothing(
    name_provider: ProductProjection,
) -> None:
    first = name_provider.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)
    other = name_provider.create_configuration(
        _named_sync_configuration("other-inventory"), declarations=PACKAGED_DECLARATIONS
    )

    with pytest.raises(ConfigurationNameInUseError) as refusal:
        name_provider.add_configuration_version(
            other.config_id, _sync_configuration(verify_ssl=False), declarations=PACKAGED_DECLARATIONS
        )

    assert (refusal.value.config_id, refusal.value.name) == (first.config_id, "from-netbox")
    assert name_provider.list_configuration_versions(other.config_id) == (other,)
    assert _configuration_name(name_provider, other.config_id) == "other-inventory"


def test_a_new_version_may_keep_its_name_or_take_a_free_one(name_provider: ProductProjection) -> None:
    first = name_provider.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)

    kept, _ = name_provider.add_configuration_version(
        first.config_id, _sync_configuration(verify_ssl=False), declarations=PACKAGED_DECLARATIONS
    )
    renamed, _ = name_provider.add_configuration_version(
        first.config_id,
        _named_sync_configuration("renamed-inventory", verify_ssl=False),
        declarations=PACKAGED_DECLARATIONS,
    )
    # The name the configuration gave up is free for another configuration.
    second = name_provider.create_configuration(
        _sync_configuration(url="https://second.netbox.test"), declarations=PACKAGED_DECLARATIONS
    )

    assert (kept.registry_version, renamed.registry_version) == (2, 3)
    assert _configuration_name(name_provider, first.config_id) == "renamed-inventory"
    assert _configuration_name(name_provider, second.config_id) == "from-netbox"


def test_a_known_checksum_returns_its_version_even_when_another_configuration_has_its_name(
    name_provider: ProductProjection,
) -> None:
    first = name_provider.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)
    name_provider.add_configuration_version(
        first.config_id, _named_sync_configuration("renamed-inventory"), declarations=PACKAGED_DECLARATIONS
    )
    name_provider.create_configuration(
        _sync_configuration(url="https://second.netbox.test"), declarations=PACKAGED_DECLARATIONS
    )

    replay, created = name_provider.add_configuration_version(
        first.config_id, _sync_configuration(), declarations=PACKAGED_DECLARATIONS
    )

    assert (replay, created) == (first, False)
    assert _configuration_name(name_provider, first.config_id) == "renamed-inventory"


@pytest.mark.parametrize("operation", ["register", "version"])
def test_the_unique_index_refuses_a_name_that_passed_the_check_and_names_the_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """Two registrations can both pass the check; the index refuses the second with the same error."""
    store = SQLiteRunStore(tmp_path / "records.sqlite3")
    first = store.create_configuration(_sync_configuration(credentials=False), declarations=PACKAGED_DECLARATIONS)
    other = store.create_configuration(_named_sync_configuration("other-inventory"), declarations=PACKAGED_DECLARATIONS)
    checks: list[str] = []
    original = SQLiteRunStore._refuse_configuration_name_in_use

    def skip_the_first_check(self: SQLiteRunStore, cursor: Any, name: str | None, config_id: str) -> None:  # noqa: ANN401
        checks.append(config_id)
        if len(checks) > 1:
            original(self, cursor, name, config_id)

    monkeypatch.setattr(SQLiteRunStore, "_refuse_configuration_name_in_use", skip_the_first_check)

    def write() -> object:
        if operation == "register":
            return store.create_configuration(
                _sync_configuration(credentials=False, verify_ssl=False), declarations=PACKAGED_DECLARATIONS
            )
        return store.add_configuration_version(
            other.config_id,
            _sync_configuration(credentials=False, verify_ssl=False),
            declarations=PACKAGED_DECLARATIONS,
        )

    with pytest.raises(ConfigurationNameInUseError) as refusal:
        write()

    assert refusal.value.config_id == first.config_id
    assert len(checks) == 2


def test_start_up_refuses_a_database_where_configurations_share_a_name(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    store = SQLiteRunStore(database)
    first = store.create_configuration(_sync_configuration(credentials=False), declarations=PACKAGED_DECLARATIONS)
    second = store.create_configuration(
        _named_sync_configuration("second-inventory"), declarations=PACKAGED_DECLARATIONS
    )
    store.create_configuration(_named_sync_configuration(""), declarations=PACKAGED_DECLARATIONS)
    store.create_configuration(_named_sync_configuration(""), declarations=PACKAGED_DECLARATIONS)
    with sqlite3.connect(database) as connection:
        # The database of an earlier build: the plain index, two configurations with one name,
        # and no table of a later build.
        connection.execute("DROP INDEX configurations_name_unique")
        connection.execute("CREATE INDEX configurations_name ON configurations (name)")
        connection.execute("UPDATE configurations SET name = 'from-netbox' WHERE config_id = ?", (second.config_id,))
        connection.execute("DROP TABLE schedule_branches")

    with pytest.raises(DuplicateConfigurationNamesError) as refusal:
        SQLiteRunStore(database)

    assert refusal.value.duplicates == {"from-netbox": tuple(sorted((first.config_id, second.config_id)))}
    message = str(refusal.value)
    assert "'from-netbox'" in message
    assert first.config_id in message
    assert second.config_id in message
    assert "register a new version with another name" in message
    with sqlite3.connect(database) as connection:
        indexes = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "configurations_name_unique" not in indexes
    # SQLite commits each CREATE TABLE on its own, so the refusal comes before any of them.
    assert "schedule_branches" not in tables


def test_start_up_replaces_the_plain_name_index_of_an_earlier_build(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP INDEX configurations_name_unique")
        connection.execute("CREATE INDEX configurations_name ON configurations (name)")

    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        indexes = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert "configurations_name_unique" in indexes
    assert "configurations_name" not in indexes


def test_configuration_reads_are_scoped_to_their_own_configuration_with_two_in_one_store(
    provider: ProductProjection,
) -> None:
    """Every scoped read must stay scoped even when a second configuration exists in the same
    store and happens to share a registry_version number or a sync configuration checksum with the first --
    a predicate that also matched every row would be indistinguishable from a correctly scoped
    one until two configurations with overlapping numbers are actually present together.
    """
    # Without a name, so the two configurations can hold the same sync configuration: a name is unique.
    configuration_a = _named_sync_configuration("")
    configuration_b = _named_sync_configuration("", url="https://demo.netbox.dev/tenant-b")
    config_a = provider.create_configuration(configuration_a, declarations=PACKAGED_DECLARATIONS)
    config_b = provider.create_configuration(configuration_b, declarations=PACKAGED_DECLARATIONS)
    config_a_v2, _ = provider.add_configuration_version(
        config_a.config_id, _named_sync_configuration("", verify_ssl=False), declarations=PACKAGED_DECLARATIONS
    )
    # config_b's second version shares its checksum with config_a's first version -- a checksum
    # that has never been registered under config_b before, so this is a plain new-checksum
    # insert, not yet the dedup path exercised below.
    config_b_v2, created = provider.add_configuration_version(
        config_b.config_id, configuration_a, declarations=PACKAGED_DECLARATIONS
    )
    assert created is True
    assert config_b_v2.config_id == config_b.config_id

    # list_configuration_versions: config_a's own two rows, none of config_b's.
    assert provider.list_configuration_versions(config_a.config_id) == (config_a, config_a_v2)
    assert provider.list_configuration_versions(config_b.config_id) == (config_b, config_b_v2)

    # lookup_configuration_version: both configurations have a registry_version 1; a lookup for
    # one must resolve to its own row, never the other's.
    looked_up_a = provider.lookup_configuration_version(config_a.config_id, 1)
    looked_up_b = provider.lookup_configuration_version(config_b.config_id, 1)
    assert looked_up_a.value == config_a
    assert looked_up_b.value == config_b

    # lookup_configuration: a nonexistent ID must be unavailable even though real configurations
    # exist in the same store.
    missing = provider.lookup_configuration("nonexistent-configuration")
    assert not missing.available
    assert missing.reason == "configuration-not-found"

    # The checksum-dedup path: config_b now already has a version with config_a's checksum
    # (config_b_v2, above). Registering that same content again must resolve to config_b's own
    # row, not config_a's, even though config_a also has a version with that checksum.
    replay, replay_created = provider.add_configuration_version(
        config_b.config_id, configuration_a, declarations=PACKAGED_DECLARATIONS
    )
    assert replay_created is False
    assert replay == config_b_v2


def test_adding_a_version_with_a_new_checksum_allocates_the_next_integer(provider: ProductProjection) -> None:
    first = provider.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)

    version, created = provider.add_configuration_version(
        first.config_id, _sync_configuration(verify_ssl=False), declarations=PACKAGED_DECLARATIONS
    )

    assert created is True
    assert version.registry_version == 2
    assert provider.list_configuration_versions(first.config_id) == (first, version)


def test_adding_a_version_with_a_known_checksum_returns_the_existing_version_and_creates_no_row(
    provider: ProductProjection,
) -> None:
    sync_configuration = _sync_configuration()
    first = provider.create_configuration(sync_configuration, declarations=PACKAGED_DECLARATIONS)

    replay, created = provider.add_configuration_version(
        first.config_id, sync_configuration, declarations=PACKAGED_DECLARATIONS
    )

    assert created is False
    assert replay == first
    assert provider.list_configuration_versions(first.config_id) == (first,)


def test_create_configuration_raises_a_typed_error_on_a_config_id_collision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ``config_id`` uniqueness violation must not let the raw driver ``IntegrityError``
    escape a public API, like every sibling method (``DuplicateRunError``,
    ``DuplicateArtifactError``, ``DuplicatePrefectExecutionError``)."""
    store = SQLiteRunStore(tmp_path / "records.sqlite3")
    # The raw store holds no stored credential, so the sync configurations of this test name none.
    first = store.create_configuration(_sync_configuration(credentials=False), declarations=PACKAGED_DECLARATIONS)
    monkeypatch.setattr(product_store_store, "_generate_config_id", lambda: first.config_id)

    with pytest.raises(DuplicateConfigurationError, match=re.escape(first.config_id)):
        store.create_configuration(
            _sync_configuration(credentials=False, verify_ssl=False), declarations=PACKAGED_DECLARATIONS
        )


def test_add_configuration_version_on_unknown_configuration_is_refused(provider: ProductProjection) -> None:
    with pytest.raises(ConfigurationNotFoundError, match="unavailable"):
        provider.add_configuration_version(
            "missing-configuration", _sync_configuration(), declarations=PACKAGED_DECLARATIONS
        )


def test_unknown_configuration_lookup_and_list_are_explicit(provider: ProductProjection) -> None:
    missing = provider.lookup_configuration("missing-configuration")
    assert not missing.available
    assert missing.reason == "configuration-not-found"
    assert provider.list_configuration_versions("missing-configuration") == ()
    assert provider.lookup_configuration_version("missing-configuration", 1).reason == "configuration-version-not-found"


def test_registration_rejects_an_inline_credential_value_before_any_persistence(tmp_path: Path) -> None:
    database = tmp_path / "local.sqlite3"
    # The store holds the credential that the destination names, so only the inline value is refused.
    projection = _with_named_credentials(
        ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    )
    canary = "inline-credential-canary-649"
    hostile = SyncConfiguration.model_validate(_configuration_declaration(token=canary))

    with pytest.raises(CredentialConfigurationError):
        projection.create_configuration(hostile, declarations=PACKAGED_DECLARATIONS)

    assert canary.encode() not in database.read_bytes()
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM configurations").fetchone() == (0,)


def test_registration_rejects_an_inline_credential_value_on_an_existing_configuration(
    provider: ProductProjection,
) -> None:
    first = provider.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)
    canary = "inline-credential-canary-existing-649"
    hostile = SyncConfiguration.model_validate(_configuration_declaration(token=canary))

    with pytest.raises(CredentialConfigurationError):
        provider.add_configuration_version(first.config_id, hostile, declarations=PACKAGED_DECLARATIONS)

    assert provider.list_configuration_versions(first.config_id) == (first,)


def test_concurrent_new_checksums_allocate_distinct_sequential_versions_on_sqlite_and_emulated_postgresql(
    provider: ProductProjection,
) -> None:
    first = provider.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)

    def add(position: int) -> ConfigurationVersion:
        version, _ = provider.add_configuration_version(
            first.config_id,
            _sync_configuration(url=f"https://demo.netbox.dev/{position}"),
            declarations=PACKAGED_DECLARATIONS,
        )
        return version

    # Two racers is enough to exercise sequential allocation cheaply; the higher fan-out
    # this budget is actually measured to support is covered separately below.
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(add, position) for position in range(2, 4)]
        results = [future.result(timeout=30) for future in futures]

    versions = sorted(version.registry_version for version in results)
    assert versions == [2, 3]
    assert len(provider.list_configuration_versions(first.config_id)) == 3


def test_concurrent_new_checksums_allocate_distinct_versions_at_eight_writers_on_sqlite_and_emulated_postgresql(
    provider: ProductProjection,
) -> None:
    """The measured, supported concurrency degree for ``add_configuration_version``: 8
    concurrent distinct-checksum callers (see the comment on
    ``_CONFIGURATION_VERSION_ATTEMPTS``). Runs reliably; not flaky across repeated runs.
    """
    first = provider.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)

    def add(position: int) -> ConfigurationVersion:
        version, _ = provider.add_configuration_version(
            first.config_id,
            _sync_configuration(url=f"https://demo.netbox.dev/{position}"),
            declarations=PACKAGED_DECLARATIONS,
        )
        return version

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(add, position) for position in range(2, 10)]
        results = [future.result(timeout=30) for future in futures]

    versions = sorted(version.registry_version for version in results)
    assert versions == list(range(2, 10))
    assert len(provider.list_configuration_versions(first.config_id)) == 9


def test_configuration_version_allocation_exhaustion_raises_a_typed_error(tmp_path: Path) -> None:
    """Exhausting every allocation attempt raises a ``ValueError`` subclass, consistent with
    the store's ``DuplicateRunError`` / ``WriteAdmissionConflictError`` idiom, not a bare
    ``RuntimeError`` that a caller catching ``ValueError`` would not see."""
    database = tmp_path / "records.sqlite3"
    # The raw store holds no stored credential, so the sync configurations of this test name none.
    first = SQLiteRunStore(database).create_configuration(
        _sync_configuration(credentials=False), declarations=PACKAGED_DECLARATIONS
    )
    store = _AlwaysConflictingConfigurationVersionStore(database)

    with pytest.raises(ConfigurationVersionAllocationError):
        store.add_configuration_version(
            first.config_id,
            _sync_configuration(credentials=False, verify_ssl=False),
            declarations=PACKAGED_DECLARATIONS,
        )


@pytest.mark.parametrize("profile", ["local", "postgresql-emulated"])
def test_concurrent_identical_checksums_deduplicate_to_exactly_one_row_on_sqlite_and_emulated_postgresql(
    profile: str, tmp_path: Path
) -> None:
    """Every caller -- winner and losers alike -- must resolve in at most one insert round.

    The transaction reads the checksum under the lock of the configuration before it inserts
    (spec 031), so a caller that runs after the winner inserts nothing, and a caller that lost a
    race inserts once. A mutant that retries the insert loop without reading the checksum
    reaches the same outcome (one row, correct dedup) at three times the database work; only
    the round count distinguishes it, so that is what this asserts.
    """
    if profile == "local":
        records: _RoundCountingSQLiteStore | _RoundCountingPostgreSQLRunStore = _RoundCountingSQLiteStore(
            tmp_path / "records.sqlite3"
        )
        artifacts = FileArtifactStore(tmp_path / "objects")
    else:
        records = _RoundCountingPostgreSQLRunStore(_connect(tmp_path / "postgres-emulator.sqlite3"))
        artifacts = S3ArtifactStore(_FakeS3(), bucket="artifacts")
    provider = _with_named_credentials(ProductProjection(records, artifacts))
    first = provider.create_configuration(_sync_configuration(), declarations=PACKAGED_DECLARATIONS)
    sync_configuration = _sync_configuration(verify_ssl=False)

    def add(_: int) -> tuple[ConfigurationVersion, bool, int]:
        records.version_insert_rounds.count = 0
        version, created = provider.add_configuration_version(
            first.config_id, sync_configuration, declarations=PACKAGED_DECLARATIONS
        )
        return version, created, records.version_insert_rounds.count

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(add, position) for position in range(8)]
        results = [future.result(timeout=30) for future in futures]

    assert sum(created for _, created, _ in results) == 1
    versions = {version.registry_version for version, _, _ in results}
    assert versions == {2}
    assert len(provider.list_configuration_versions(first.config_id)) == 2
    rounds = [rounds for _, _, rounds in results]
    assert max(rounds) == 1, f"expected the winner to insert once, got {rounds}"
    assert sum(rounds) <= 8, f"expected every caller to resolve in at most one round, got {rounds}"


# --- Run-to-configuration binding columns (deliberately inert so far) -------------------------

_CONFIGURATION_BINDING_COLUMN_NAMES = ("config_id", "registry_version", "configuration_checksum")


def test_fresh_sqlite_database_gains_the_nullable_binding_columns(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(product_runs)")}

    assert set(_CONFIGURATION_BINDING_COLUMN_NAMES) <= columns


def test_product_run_model_declares_configuration_binding_fields() -> None:
    assert set(_CONFIGURATION_BINDING_COLUMN_NAMES) <= set(ProductRun.model_fields)


def test_repeated_store_construction_keeps_one_of_each_binding_column(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)
    SQLiteRunStore(database)
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        columns = [row[1] for row in connection.execute("PRAGMA table_info(product_runs)")]

    for name in _CONFIGURATION_BINDING_COLUMN_NAMES:
        assert columns.count(name) == 1


def test_existing_run_lifecycle_is_unaffected_by_the_new_binding_columns(provider: ProductProjection) -> None:
    provider.create_run(_run())
    _append_execution(provider, "run-001", PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1))
    provider.publish_artifact("run-001", artifact_id="plan", kind="plan", media_type="application/json", data=b"{}")

    provider.finish_run("run-001", phase="planned", outcome="succeeded", summary={"create": 1}, results={})

    loaded = provider.lookup_run("run-001").value
    assert loaded is not None
    assert loaded.phase == "planned"
    assert loaded.outcome == "succeeded"
    assert set(_CONFIGURATION_BINDING_COLUMN_NAMES) <= set(ProductRun.model_fields)


# The run-discovery columns and indexes, per table.
_RUN_DISCOVERY_COLUMNS = {
    "product_runs": frozenset({"destination_branch"}),
    "configuration_versions": frozenset({"registered_by", "registration_reason"}),
    "configurations": frozenset({"name"}),
}
_RUN_DISCOVERY_INDEXES = {
    "product_runs_started": ["started_at", "run_id"],
    "product_runs_config_started": ["config_id", "started_at", "run_id"],
    "product_runs_binding_started": ["config_id", "registry_version", "started_at", "run_id"],
    "product_runs_binding_applied": ["config_id", "registry_version", "finished_at", "run_id"],
    "configurations_name_unique": ["name"],
    "configurations_created": ["created_at", "config_id"],
}


def _sqlite_columns(database: Path, table: str) -> list[str]:
    with sqlite3.connect(database) as connection:
        return [str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")]


def _sqlite_index_columns(database: Path, index: str) -> list[str]:
    with sqlite3.connect(database) as connection:
        return [str(row[2]) for row in connection.execute(f"PRAGMA index_info({index})")]


def _sqlite_schema(database: Path) -> list[tuple[str, str, str | None]]:
    with sqlite3.connect(database) as connection:
        return list(connection.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name"))


def test_fresh_sqlite_database_gains_the_run_discovery_columns_and_indexes(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)

    for table, columns in _RUN_DISCOVERY_COLUMNS.items():
        assert columns <= set(_sqlite_columns(database, table)), table
    for index, columns in _RUN_DISCOVERY_INDEXES.items():
        assert _sqlite_index_columns(database, index) == columns
    definitions = {name: sql for kind, name, sql in _sqlite_schema(database) if kind == "index"}
    assert str(definitions["product_runs_binding_applied"]).endswith("WHERE phase = 'applied'")


def test_second_start_up_leaves_the_run_discovery_schema_unchanged(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)
    first = _sqlite_schema(database)

    SQLiteRunStore(database)

    assert _sqlite_schema(database) == first
    for table, columns in _RUN_DISCOVERY_COLUMNS.items():
        present = _sqlite_columns(database, table)
        for column in columns:
            assert present.count(column) == 1, (table, column)


def test_run_destination_branch_round_trips(provider: ProductProjection) -> None:
    expected = _run().model_copy(update={"destination_branch": "feature-x"})
    provider.create_run(expected)

    loaded = provider.lookup_run(expected.run_id).value

    assert loaded is not None
    assert loaded.destination_branch == "feature-x"


def test_postgresql_start_up_creates_each_run_discovery_index_once_and_alters_no_column() -> None:
    database = _FakePostgreSQLDatabase()

    PostgreSQLRunStore(database.connect)

    index_statements = [
        statement for statement in database.statements if statement.startswith(("CREATE INDEX", "CREATE UNIQUE INDEX"))
    ]
    for index, columns in _RUN_DISCOVERY_INDEXES.items():
        prefixes = (f"CREATE INDEX IF NOT EXISTS {index} ON ", f"CREATE UNIQUE INDEX IF NOT EXISTS {index} ON ")
        issued = [statement for statement in index_statements if statement.startswith(prefixes)]
        assert len(issued) == 1, index
        assert f"({', '.join(columns)})" in issued[0], issued[0]

    PostgreSQLRunStore(database.connect)

    assert not [statement for statement in database.statements if " COLUMN " in statement]


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql-emulated"])
def test_non_utc_started_at_is_stored_and_ordered_as_its_utc_instant(tmp_path: Path, dialect: str) -> None:
    database = tmp_path / "records.sqlite3"
    store = SQLiteRunStore(database) if dialect == "sqlite" else PostgreSQLRunStore(_connect(database))
    # 01:00 at UTC+02:00 is 23:00 UTC the previous day: earlier than 23:30 UTC, although its
    # local-time text sorts after it.
    plus_two = timezone(timedelta(hours=2))
    earlier = _run("run-earlier").model_copy(update={"started_at": datetime(2026, 1, 1, 1, tzinfo=plus_two)})
    later = _run("run-later").model_copy(update={"started_at": datetime(2025, 12, 31, 23, 30, tzinfo=UTC)})
    store.create(earlier)
    store.create(later)

    with sqlite3.connect(database) as connection:
        stored = dict(connection.execute("SELECT run_id, started_at FROM product_runs"))
        newest_first = [
            row[0]
            for row in connection.execute("SELECT run_id FROM product_runs ORDER BY started_at DESC, run_id DESC")
        ]

    assert stored["run-earlier"] == "2025-12-31T23:00:00+00:00"
    assert newest_first == ["run-later", "run-earlier"]
    loaded = store.lookup("run-earlier").value
    assert loaded is not None
    assert loaded.started_at == earlier.started_at
    assert loaded.started_at.utcoffset() == timedelta(0)


class _FakePostgreSQLDatabase:
    """In-memory PostgreSQL catalog modelling the three semantics a literal SQLite file
    cannot: transactional DDL, transaction abort on error, and ``ADD CONSTRAINT`` raising
    ``42710`` when the named constraint already exists. This is what proves the schema
    bootstrap itself; the general CRUD tests above use the real-SQLite-backed
    ``_ConnectionAdapter`` instead, which does not model those three semantics.
    """

    def __init__(
        self, *, tables: frozenset[str] = frozenset(), columns: Mapping[str, frozenset[str]] | None = None
    ) -> None:
        self.tables: set[str] = set(tables)
        # The columns of each existing table, for the start-up check of an earlier database.
        # A table that is not listed holds every column the check looks for.
        self.columns: dict[str, frozenset[str]] = dict(columns or {})
        self.constraints: set[str] = set()
        self.statements: list[str] = []

    def connect(self) -> _FakePostgreSQLConnection:
        return _FakePostgreSQLConnection(self)


class _FakePostgreSQLConnection:
    def __init__(self, database: _FakePostgreSQLDatabase) -> None:
        self.database = database
        self.pending_tables: set[str] = set()
        self.pending_constraints: set[str] = set()
        self.aborted = False

    def cursor(self) -> _FakePostgreSQLCursor:
        return _FakePostgreSQLCursor(self)

    def commit(self) -> None:
        self.database.tables |= self.pending_tables
        self.database.constraints |= self.pending_constraints
        self._discard_pending()

    def rollback(self) -> None:
        self._discard_pending()

    def _discard_pending(self) -> None:
        self.pending_tables = set()
        self.pending_constraints = set()
        self.aborted = False

    def close(self) -> None:
        pass


_FAKE_CREATE_TABLE = re.compile(r"^CREATE TABLE IF NOT EXISTS (\w+)")
_FAKE_ALTER_ADD_CONSTRAINT = re.compile(r"^ALTER TABLE \w+ ADD CONSTRAINT (\w+)")


class _FakePostgreSQLCursor:
    """Cursor covering only the statements ``_initialize()`` issues against this fake."""

    def __init__(self, connection: _FakePostgreSQLConnection) -> None:
        self._connection = connection
        self._rows: tuple[tuple[Any, ...], ...] = ()

    def execute(self, operation: str, parameters: Sequence[Any] = ()) -> _FakePostgreSQLCursor:
        connection = self._connection
        if connection.aborted:
            raise _FakeDriverError(sqlstate="25P02")  # current transaction is aborted
        connection.database.statements.append(operation.strip())
        try:
            self._rows = self._dispatch(operation.strip(), parameters)
        except _FakeDriverError:
            connection.aborted = True
            raise
        return self

    def _dispatch(self, operation: str, parameters: Sequence[Any]) -> tuple[tuple[Any, ...], ...]:
        connection = self._connection
        database = connection.database
        if operation.startswith("SELECT pg_advisory_xact_lock("):
            # One fake connection at a time: the schema-initialization lock is always free.
            return ((None,),)
        if match := _FAKE_CREATE_TABLE.match(operation):
            table = match.group(1)
            if table not in database.tables:
                connection.pending_tables.add(table)
            return ()
        if operation.startswith(
            (
                "CREATE UNIQUE INDEX IF NOT EXISTS",
                "CREATE INDEX IF NOT EXISTS",
                "DROP INDEX IF EXISTS",
                "INSERT INTO store_migrations ",
            )
        ):
            return ()
        if operation.startswith("SELECT name, config_id FROM configurations"):
            # The start-up check for configurations that share a name: this fake holds none.
            return ()
        if "information_schema." in operation:
            return self._catalog_rows(operation, parameters)
        if match := _FAKE_ALTER_ADD_CONSTRAINT.match(operation):
            name = match.group(1)
            visible = database.constraints | connection.pending_constraints
            if name in visible:
                msg = f'constraint "{name}" for relation "product_runs" already exists'
                raise _FakeDriverError(sqlstate="42710")
            connection.pending_constraints.add(name)
            return ()
        msg = f"the fake PostgreSQL database does not model this statement: {operation!r}"
        raise AssertionError(msg)

    def _catalog_rows(self, operation: str, parameters: Sequence[Any]) -> tuple[tuple[Any, ...], ...]:
        """Answer the two catalog reads of start-up: a table's columns, and a constraint by name."""
        connection = self._connection
        database = connection.database
        if "information_schema.columns" in operation:
            table = parameters[0]
            if table not in database.tables | connection.pending_tables:
                return ()
            if table == "schedules":
                return (("operation",),)
            current = frozenset(product_store_store._COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD.get(table, ()))
            return tuple((column,) for column in sorted(database.columns.get(table, current | {"created_at"})))
        if "information_schema.table_constraints" not in operation:
            msg = f"the fake PostgreSQL database does not model this catalog read: {operation!r}"
            raise AssertionError(msg)
        visible = database.constraints | connection.pending_constraints
        return ((1,),) if parameters[-1] in visible else ()

    @property
    def rowcount(self) -> int:
        return len(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> tuple[tuple[Any, ...], ...]:
        return self._rows

    def close(self) -> None:
        pass


def test_postgresql_initialize_succeeds_twice_on_a_fresh_catalog() -> None:
    database = _FakePostgreSQLDatabase()

    PostgreSQLRunStore(database.connect)
    assert {"configurations", "configuration_versions"} <= database.tables

    PostgreSQLRunStore(database.connect)
    assert {"configurations", "configuration_versions"} <= database.tables


def test_postgresql_dialect_binding_constraint_checks_existence_before_creating() -> None:
    database = _FakePostgreSQLDatabase(tables=frozenset({"product_runs"}))
    store = object.__new__(PostgreSQLRunStore)
    store._placeholder = "%s"
    store._dialect = "postgresql"

    first_connection = database.connect()
    store._ensure_configuration_binding_constraint(first_connection.cursor())
    first_connection.commit()

    assert product_store_store._CONFIGURATION_BINDING_CONSTRAINT in database.constraints

    # A second pass over the same catalog must check existence first, not attempt-and-catch:
    # a blind re-attempt would raise 42710 here.
    second_connection = database.connect()
    store._ensure_configuration_binding_constraint(second_connection.cursor())
    second_connection.commit()


def _reachable_postgresql_dsn() -> str | None:
    """Return a reachable PostgreSQL DSN from ``PRODUCT_STORE_TEST_POSTGRESQL_DSN``, or None.

    The service extra supplies ``psycopg``; an absent driver or unreachable endpoint still
    skips this opt-in test before it can contact a service.
    """
    dsn = os.environ.get("PRODUCT_STORE_TEST_POSTGRESQL_DSN")
    if not dsn:
        return None
    try:
        # pylint: disable-next=import-outside-toplevel,import-error
        import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency
    except ImportError:
        return None
    try:
        with psycopg.connect(dsn, connect_timeout=2) as connection:
            connection.execute("SELECT 1")
    except Exception:  # noqa: BLE001 - pylint: disable=broad-exception-caught
        return None  # any connectivity or driver failure means "skip".
    return dsn


@pytest.mark.integration
def test_postgresql_run_store_initializes_against_a_real_server() -> None:
    """Real-server confirmation of the schema bootstrap, and of the run-to-configuration
    binding columns and CHECK constraint that were otherwise only verified by hand.

    The case runs inside a generated schema it creates and drops, so a DSN aimed at the wrong
    database cannot destroy that database's records; see ``tests.product_store.postgresql_isolation``.

    Opt in with ``-m integration`` and a reachable ``PRODUCT_STORE_TEST_POSTGRESQL_DSN``, e.g.::

        docker run -d --rm --name cf002-pg-fix -e POSTGRES_PASSWORD=probe -e POSTGRES_DB=probe \\
            -p 55432:5432 postgres:18-alpine
        PRODUCT_STORE_TEST_POSTGRESQL_DSN="host=127.0.0.1 port=55432 user=postgres password=probe dbname=probe" \\
            uv run --with 'psycopg[binary]' python -m pytest -m integration \\
            tests/product_store/test_contract.py::test_postgresql_run_store_initializes_against_a_real_server

    Covers the construction the in-memory fake proves above, now against a real server: a
    fresh catalog, twice consecutively. Also asserts, against the real server, that construction
    leaves ``product_runs`` with its three binding columns and the binding CHECK constraint in place.
    """
    endpoint = _reachable_postgresql_dsn()
    if endpoint is None:
        pytest.skip("psycopg is not installed, or PRODUCT_STORE_TEST_POSTGRESQL_DSN is unset/unreachable")
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    schema = isolated_schema(endpoint)
    dsn = schema.dsn

    def connect() -> DBAPIConnection:
        return PsycopgConnectionFactory(psycopg.connect)(dsn)

    def committed_tables() -> set[str]:
        with psycopg.connect(dsn) as admin:
            rows = admin.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
            ).fetchall()
        return {row[0] for row in rows}

    def product_runs_columns() -> set[str]:
        with psycopg.connect(dsn) as admin:
            rows = admin.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'product_runs' AND table_schema = current_schema()"
            ).fetchall()
        return {row[0] for row in rows}

    def binding_constraint_exists() -> bool:
        with psycopg.connect(dsn) as admin:
            row = admin.execute(
                "SELECT 1 FROM information_schema.table_constraints "
                "WHERE table_name = 'product_runs' AND constraint_name = %s AND table_schema = current_schema()",
                (product_store_store._CONFIGURATION_BINDING_CONSTRAINT,),
            ).fetchone()
        return row is not None

    registry_tables = {"configurations", "configuration_versions"}
    binding_columns = {"config_id", "registry_version", "configuration_checksum"}

    try:
        # A fresh catalog, twice consecutively.
        schema.reset()
        PostgreSQLRunStore(connect)
        assert registry_tables <= committed_tables()
        assert binding_columns <= product_runs_columns()
        assert binding_constraint_exists()
        PostgreSQLRunStore(connect)
        assert registry_tables <= committed_tables()
        assert binding_columns <= product_runs_columns()
        assert binding_constraint_exists()

        # The CHECK constraint must actually enforce the binding invariant against a real server,
        # not merely exist by name.
        _assert_real_postgresql_refuses_partial_configuration_binding(dsn)
    finally:
        schema.drop()


_CONCURRENT_INITIALIZERS = 4
_CONCURRENT_INITIALIZATION_ROUNDS = 5


@pytest.mark.integration
def test_postgresql_run_store_initializes_concurrently_against_a_real_server() -> None:
    """Several processes starting at once must all initialize the same existing schema.

    Every service process runs the schema initialization on start-up, so two workers that
    start flow runs together initialize concurrently. The schema-initialization lock makes
    them run one after the other, so none of them fails on a catalog entry another one is
    creating or on a table lock another one holds.
    """
    endpoint = _reachable_postgresql_dsn()
    if endpoint is None:
        pytest.skip("psycopg is not installed, or PRODUCT_STORE_TEST_POSTGRESQL_DSN is unset/unreachable")
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    schema = isolated_schema(endpoint)
    dsn = schema.dsn

    def connect() -> DBAPIConnection:
        return PsycopgConnectionFactory(psycopg.connect)(dsn)

    try:
        schema.reset()
        PostgreSQLRunStore(connect)
        for _ in range(_CONCURRENT_INITIALIZATION_ROUNDS):
            start = Barrier(_CONCURRENT_INITIALIZERS)

            def initialize(_index: int, start: Barrier = start) -> None:
                start.wait()
                PostgreSQLRunStore(connect)

            with ThreadPoolExecutor(max_workers=_CONCURRENT_INITIALIZERS) as pool:
                list(pool.map(initialize, range(_CONCURRENT_INITIALIZERS)))
    finally:
        schema.drop()


@pytest.mark.integration
def test_postgresql_initialization_ignores_same_named_constraints_in_a_sibling_schema() -> None:
    """A sibling schema's constraints must not suppress the target's own constraints.

    A constraint lookup that omits ``table_schema`` sees the sibling's ``product_runs`` and
    ``mutation_receipts`` constraints, decides nothing is missing, and leaves the target's
    tables without them.
    """
    endpoint = _reachable_postgresql_dsn()
    if endpoint is None:
        pytest.skip("psycopg is not installed, or PRODUCT_STORE_TEST_POSTGRESQL_DSN is unset/unreachable")
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    target = isolated_schema(endpoint)
    sibling = isolated_schema(endpoint)

    def constraints_of(schema_name: str, dsn: str) -> set[tuple[str, str]]:
        with psycopg.connect(dsn) as admin:
            rows = admin.execute(
                "SELECT table_name, constraint_name FROM information_schema.table_constraints "
                "WHERE table_name IN ('product_runs', 'mutation_receipts') AND table_schema = %s",
                (schema_name,),
            ).fetchall()
        return {(row[0], row[1]) for row in rows}

    guards = {
        ("product_runs", product_store_store._CONFIGURATION_BINDING_CONSTRAINT),
        ("mutation_receipts", product_store_store._MUTATION_RECEIPT_RESOURCE_CONSTRAINT),
    }

    try:
        sibling.create()
        target.create()
        # The sibling is initialized first, so it carries both constraints.
        PostgreSQLRunStore(lambda: PsycopgConnectionFactory(psycopg.connect)(sibling.dsn))
        assert guards <= constraints_of(sibling.name, sibling.dsn)
        assert not guards & constraints_of(target.name, target.dsn)

        PostgreSQLRunStore(lambda: PsycopgConnectionFactory(psycopg.connect)(target.dsn))

        # A same-named constraint in the sibling must not satisfy the existence checks.
        assert guards <= constraints_of(target.name, target.dsn)
    finally:
        try:
            target.drop()
        finally:
            sibling.drop()


def _assert_real_postgresql_refuses_partial_configuration_binding(dsn: str) -> None:
    """Attempt every partial-binding combination on INSERT, then a partial UPDATE, against a
    real PostgreSQL server, and confirm the two legal (fully-unbound and fully-bound) states are
    still accepted. Factored out of the test above only to keep that test's statement count
    reasonable; it has exactly one caller.
    """
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    def raw_insert(
        run_id: str, *, config_id: str | None, registry_version: int | None, configuration_checksum: str | None
    ) -> None:
        with psycopg.connect(dsn) as admin:
            admin.execute(
                "INSERT INTO product_runs (run_id, operation, configuration_reference, actor, audit_links, "
                "started_at, finished_at, phase, outcome, summary, results, config_id, registry_version, "
                "configuration_checksum) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    run_id,
                    "plan",
                    "sha256:raw",
                    None,
                    "[]",
                    datetime.now(UTC).isoformat(),
                    None,
                    "planning",
                    None,
                    "{}",
                    "{}",
                    config_id,
                    registry_version,
                    configuration_checksum,
                ),
            )

    for index, (config_id, registry_version, configuration_checksum) in enumerate(
        _PARTIAL_CONFIGURATION_BINDING_TUPLES
    ):
        with pytest.raises(psycopg.Error):
            raw_insert(
                f"raw-partial-{index}",
                config_id=config_id,
                registry_version=registry_version,
                configuration_checksum=configuration_checksum,
            )

    raw_insert("raw-unbound", config_id=None, registry_version=None, configuration_checksum=None)
    raw_insert("raw-bound", config_id="20260101T0000-aaaaaaaa", registry_version=1, configuration_checksum="a" * 64)
    with psycopg.connect(dsn) as admin:
        accepted = {
            row[0]
            for row in admin.execute(
                "SELECT run_id FROM product_runs WHERE run_id IN (%s, %s)", ("raw-unbound", "raw-bound")
            ).fetchall()
        }
    assert accepted == {"raw-unbound", "raw-bound"}

    with pytest.raises(psycopg.Error), psycopg.connect(dsn) as admin:
        admin.execute(
            "UPDATE product_runs SET config_id = %s WHERE run_id = %s",
            ("20260101T0000-bbbbbbbb", "raw-unbound"),
        )

    with psycopg.connect(dsn) as admin:
        unchanged = admin.execute(
            "SELECT config_id, registry_version, configuration_checksum FROM product_runs WHERE run_id = %s",
            ("raw-unbound",),
        ).fetchone()
    assert unchanged == (None, None, None)


_PARTIAL_CONFIGURATION_BINDING_TUPLES: list[tuple[str | None, int | None, str | None]] = [
    ("20260101T0000-aaaaaaaa", None, None),
    (None, 1, None),
    (None, None, "a" * 64),
    ("20260101T0000-aaaaaaaa", 1, None),
    ("20260101T0000-aaaaaaaa", None, "a" * 64),
    (None, 1, "a" * 64),
]


def _raw_insert_product_run(
    connection: sqlite3.Connection,
    run_id: str,
    *,
    config_id: str | None,
    registry_version: int | None,
    configuration_checksum: str | None,
) -> None:
    connection.execute(
        "INSERT INTO product_runs (run_id, operation, configuration_reference, actor, audit_links, started_at, "
        "finished_at, phase, outcome, summary, results, config_id, registry_version, configuration_checksum) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            "plan",
            "sha256:raw",
            None,
            "[]",
            datetime.now(UTC).isoformat(),
            None,
            "planning",
            None,
            "{}",
            "{}",
            config_id,
            registry_version,
            configuration_checksum,
        ),
    )
    connection.commit()


_PARTIAL_CONFIGURATION_BINDING_COMBINATIONS = [
    pytest.param("20260101T0000-aaaaaaaa", None, None, id="only-config-id"),
    pytest.param(None, 1, None, id="only-registry-version"),
    pytest.param(None, None, "a" * 64, id="only-configuration-checksum"),
    pytest.param("20260101T0000-aaaaaaaa", 1, None, id="missing-configuration-checksum"),
    pytest.param("20260101T0000-aaaaaaaa", None, "a" * 64, id="missing-registry-version"),
    pytest.param(None, 1, "a" * 64, id="missing-config-id"),
]


@pytest.mark.parametrize(
    ("config_id", "registry_version", "configuration_checksum"), _PARTIAL_CONFIGURATION_BINDING_COMBINATIONS
)
def test_every_partial_configuration_binding_combination_is_refused_at_insert(
    config_id: str | None, registry_version: int | None, configuration_checksum: str | None, tmp_path: Path
) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection, pytest.raises(sqlite3.IntegrityError, match="configuration-binding"):
        _raw_insert_product_run(
            connection,
            "raw-run-001",
            config_id=config_id,
            registry_version=registry_version,
            configuration_checksum=configuration_checksum,
        )


def test_fully_unbound_and_fully_bound_rows_are_both_accepted(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        _raw_insert_product_run(
            connection, "unbound-run", config_id=None, registry_version=None, configuration_checksum=None
        )
        _raw_insert_product_run(
            connection,
            "bound-run",
            config_id="20260101T0000-aaaaaaaa",
            registry_version=1,
            configuration_checksum="a" * 64,
        )
        rows = connection.execute("SELECT run_id FROM product_runs ORDER BY run_id").fetchall()

    assert [row[0] for row in rows] == ["bound-run", "unbound-run"]


def test_partial_configuration_binding_is_refused_on_update_too(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    store = SQLiteRunStore(database)
    store.create(_run("update-target"))

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="configuration-binding"):
            connection.execute(
                "UPDATE product_runs SET config_id = ? WHERE run_id = ?",
                ("20260101T0000-aaaaaaaa", "update-target"),
            )
        connection.rollback()
        unchanged = connection.execute(
            "SELECT config_id, registry_version, configuration_checksum FROM product_runs WHERE run_id = ?",
            ("update-target",),
        ).fetchone()

    assert unchanged == (None, None, None)


def test_reconstructing_the_store_restores_a_dropped_update_trigger(tmp_path: Path) -> None:
    """Regression test: SQLite enforcement is a pair of triggers, and the existence check that
    guards recreating them must require both by name, not just the BEFORE INSERT one.

    Drop only the BEFORE UPDATE trigger, reconstruct the store, and confirm a partial UPDATE is
    still refused. Before the fix, the existence check saw the surviving INSERT trigger, reported
    the constraint as already present, and left the UPDATE trigger missing — silently accepting a
    partial UPDATE it should have refused.
    """
    database = tmp_path / "records.sqlite3"
    store = SQLiteRunStore(database)
    store.create(_run("update-target"))

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER product_runs_configuration_binding_update")
        connection.commit()

    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="configuration-binding"):
            connection.execute(
                "UPDATE product_runs SET config_id = ? WHERE run_id = ?",
                ("20260101T0000-aaaaaaaa", "update-target"),
            )
        connection.rollback()
        unchanged = connection.execute(
            "SELECT config_id, registry_version, configuration_checksum FROM product_runs WHERE run_id = ?",
            ("update-target",),
        ).fetchone()

    assert unchanged == (None, None, None)


@pytest.mark.parametrize(
    "dropped",
    list(product_store_store._SQLITE_MUTATION_RECEIPT_RESOURCE_TRIGGER_NAMES),
)
def test_reconstructing_the_store_restores_a_missing_receipt_trigger(tmp_path: Path, dropped: str) -> None:
    """SQLite commits each receipt trigger on its own, so a start-up can stop after the first.

    The next start-up must create the missing trigger and must not fail on the one that exists.
    """
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute(f"DROP TRIGGER {dropped}")
        connection.commit()

    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        triggers = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    assert set(product_store_store._SQLITE_MUTATION_RECEIPT_RESOURCE_TRIGGER_NAMES) <= triggers


def test_postgresql_dialect_binding_constraint_uses_a_check_constraint_not_a_trigger() -> None:
    database = _FakePostgreSQLDatabase()

    PostgreSQLRunStore(database.connect)

    assert product_store_store._CONFIGURATION_BINDING_CONSTRAINT in database.constraints


_CONFIGURATION_BINDING_COMBINATIONS_AND_LEGALITY = [
    pytest.param(None, None, None, True, id="fully-unbound"),
    pytest.param("20260101T0000-aaaaaaaa", 1, "a" * 64, True, id="fully-bound"),
    pytest.param("20260101T0000-aaaaaaaa", None, None, False, id="only-config-id"),
    pytest.param(None, 1, None, False, id="only-registry-version"),
    pytest.param(None, None, "a" * 64, False, id="only-configuration-checksum"),
    pytest.param("20260101T0000-aaaaaaaa", 1, None, False, id="missing-configuration-checksum"),
    pytest.param("20260101T0000-aaaaaaaa", None, "a" * 64, False, id="missing-registry-version"),
    pytest.param(None, 1, "a" * 64, False, id="missing-config-id"),
]


@pytest.mark.parametrize(
    ("config_id", "registry_version", "configuration_checksum", "legal"),
    _CONFIGURATION_BINDING_COMBINATIONS_AND_LEGALITY,
)
def test_configuration_binding_check_expression_permits_exactly_the_two_legal_states(
    config_id: str | None,
    registry_version: int | None,
    configuration_checksum: str | None,
    legal: bool,  # noqa: FBT001 - a parametrized case discriminator, not a caller-facing switch
) -> None:
    """Directly evaluate ``_CONFIGURATION_BINDING_CHECK_EXPRESSION`` -- the entire PostgreSQL
    enforcement of the run-to-configuration binding invariant -- against all eight NULL/NOT-NULL
    combinations of the three binding columns.

    This does not go through a real PostgreSQL server, nor through SQLite's independent trigger
    implementation of the same invariant (the triggers embed their own literal copy of this
    logic, so they cannot catch a defect in this expression string). It evaluates the exact
    string PostgreSQL's ``CHECK`` constraint is built from, in SQLite, by binding the three
    candidate values as columns of a one-row subquery.
    """
    connection = sqlite3.connect(":memory:")
    try:
        row = connection.execute(
            f"SELECT ({product_store_store._CONFIGURATION_BINDING_CHECK_EXPRESSION}) "  # noqa: S608
            "FROM (SELECT ? AS config_id, ? AS registry_version, ? AS configuration_checksum)",
            (config_id, registry_version, configuration_checksum),
        ).fetchone()
    finally:
        connection.close()

    assert bool(row[0]) is legal


# ---------------------------------------------------------------------------
# An audit reason is optional: absent is stored as NULL, never as a made-up text
# ---------------------------------------------------------------------------


def _audit_event(event_id: str, *, reason: str | None) -> AuditEvent:
    return AuditEvent(
        event_id=event_id,
        run_id="run-001",
        actor="operator@example.com",
        operation="plan",
        reason=reason,
        outcome="accepted",
        created_at=datetime(2026, 8, 10, 12, tzinfo=UTC),
    )


def test_absent_reason_round_trips_as_null(provider: ProductProjection) -> None:
    """A receipt and an audit event without a reason read back without one."""
    receipt = _receipt().model_copy(update={"reason": None})

    reserved, created = provider.reserve_mutation(receipt, run=_run())
    provider.record_audit(_audit_event("audit-no-reason", reason=None))

    assert created is True
    assert reserved.reason is None
    restored = provider.lookup_mutation(receipt.actor, receipt.key_digest).value
    assert restored is not None
    assert restored.reason is None
    assert [event.reason for event in provider.audit_events("run-001")] == [None]


def test_a_present_reason_must_not_be_empty() -> None:
    """Omitting the reason is allowed; storing an empty one is still refused."""
    with pytest.raises(ValidationError):
        _audit_event("audit-empty", reason="")
    with pytest.raises(ValidationError):
        _receipt(reason="")


@pytest.mark.parametrize(
    "build",
    [_receipt, lambda: _audit_event("audit-missing", reason="operator request")],
    ids=["mutation-receipt", "audit-event"],
)
def test_a_missing_reason_is_refused(build: Callable[[], BaseModel]) -> None:
    """A receipt or audit event must state its reason, even when that reason is null."""
    model = build()
    payload = model.model_dump()
    del payload["reason"]

    with pytest.raises(ValidationError) as caught:
        type(model).model_validate(payload)

    assert [(error["type"], error["loc"]) for error in caught.value.errors()] == [("missing", ("reason",))]


# The run list (US1): one store query over the binding columns, newest first, keyset paged.
_LIST_T0 = datetime(2026, 11, 4, 9, tzinfo=UTC)


def _listed_run(
    run_id: str, minutes: int, *, config_id: str | None = None, registry_version: int | None = None
) -> ProductRun:
    binding: dict[str, object] = {}
    if config_id is not None:
        binding = {
            "configuration_reference": f"{config_id}@{registry_version}",
            "config_id": config_id,
            "registry_version": registry_version,
            "configuration_checksum": "a" * 64,
        }
    return ProductRun.model_validate(
        {
            **_run(run_id).model_dump(),
            "started_at": _LIST_T0 + timedelta(minutes=minutes),
            **binding,
        }
    )


def _seed_run_list(projection: ProductProjection) -> None:
    for run in (
        _listed_run("run-legacy", 0),
        _listed_run("run-c1-a", 1, config_id="config-c", registry_version=1),
        _listed_run("run-c1-b", 2, config_id="config-c", registry_version=1),
        _listed_run("run-c2-a", 3, config_id="config-c", registry_version=2),
        _listed_run("run-d1-a", 4, config_id="config-d", registry_version=1),
    ):
        projection.create_run(run)


def _listed_ids(
    projection: ProductProjection, filters: RunFilters, *, after: tuple[datetime, str] | None = None
) -> list[str]:
    return [run.run_id for run in projection.list_runs(filters, after=after).items]


def test_run_list_is_newest_first_with_run_id_breaking_equal_start_times(
    listing_provider: ProductProjection,
) -> None:
    for run_id, minutes in (("run-a", 0), ("run-b", 5), ("run-c", 5), ("run-d", 10)):
        listing_provider.create_run(_listed_run(run_id, minutes))

    assert _listed_ids(listing_provider, RunFilters()) == ["run-d", "run-c", "run-b", "run-a"]


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        (RunFilters(), ["run-d1-a", "run-c2-a", "run-c1-b", "run-c1-a", "run-legacy"]),
        (RunFilters(config_id="config-c"), ["run-c2-a", "run-c1-b", "run-c1-a"]),
        (RunFilters(config_id="config-c", registry_version=1), ["run-c1-b", "run-c1-a"]),
        (RunFilters(config_id="config-unknown"), []),
    ],
    ids=["unfiltered-includes-legacy", "configuration", "configuration-version", "no-match"],
)
def test_run_list_filters_by_configuration_and_version(
    listing_provider: ProductProjection, filters: RunFilters, expected: list[str]
) -> None:
    _seed_run_list(listing_provider)

    assert _listed_ids(listing_provider, filters) == expected


def test_run_filters_refuse_a_version_without_a_configuration() -> None:
    with pytest.raises(ValidationError, match="registry_version requires config_id"):
        RunFilters(registry_version=1)


def test_run_list_after_key_excludes_the_key_and_every_newer_row(listing_provider: ProductProjection) -> None:
    for run_id, minutes in (("run-a", 0), ("run-b", 5), ("run-c", 5), ("run-d", 10)):
        listing_provider.create_run(_listed_run(run_id, minutes))
    # The same instant as run-c's start, written at another offset: the store compares instants.
    after = ((_LIST_T0 + timedelta(minutes=5)).astimezone(timezone(timedelta(hours=1))), "run-c")

    assert _listed_ids(listing_provider, RunFilters(), after=after) == ["run-b", "run-a"]
    _seed_run_list(listing_provider)
    filtered = RunFilters(config_id="config-c", registry_version=1)
    assert _listed_ids(listing_provider, filtered, after=(_LIST_T0 + timedelta(minutes=2), "run-c1-b")) == ["run-c1-a"]


@pytest.mark.parametrize(("limit", "expected_more"), [(2, True), (4, True), (5, False), (6, False)])
def test_run_list_respects_the_limit_and_reports_a_further_page(
    listing_provider: ProductProjection, *, limit: int, expected_more: bool
) -> None:
    _seed_run_list(listing_provider)

    page = listing_provider.list_runs(RunFilters(), limit=limit)

    assert len(page.items) == min(limit, 5)
    assert page.has_more is expected_more


def test_run_list_items_omit_artifacts_and_executions_but_keep_every_other_field(
    listing_provider: ProductProjection,
) -> None:
    listing_provider.create_run(_listed_run("run-001", 0, config_id="config-c", registry_version=1))
    link = PrefectExecutionLink(flow_run_id="flow-001", purpose="plan", attempt=1)
    _append_execution(listing_provider, "run-001", link)
    listing_provider.record_audit(
        AuditEvent(
            event_id="audit-001",
            run_id="run-001",
            actor="operator@example.com",
            operation="plan",
            reason="review",
            outcome="accepted",
            created_at=_LIST_T0,
        )
    )
    detail = listing_provider.lookup_run("run-001").value
    assert detail is not None
    assert detail.prefect_executions

    (listed,) = listing_provider.list_runs(RunFilters()).items

    assert listed == detail.model_copy(update={"artifact_refs": (), "prefect_executions": ()})
    assert "audit-001" in listed.audit_links


# The configuration and version lists (US2): keyset paged, with each version's latest runs.


def _phased_run(run_id: str, minutes: int, config_id: str, registry_version: int, phase: str) -> ProductRun:
    return _listed_run(run_id, minutes, config_id=config_id, registry_version=registry_version).model_copy(
        update={"phase": phase}
    )


def test_version_page_reads_each_versions_latest_run_and_latest_applied_run(
    listing_provider: ProductProjection,
) -> None:
    first = listing_provider.create_configuration(
        _sync_configuration(), registered_by="admin", secrets=(), declarations=PACKAGED_DECLARATIONS
    )
    config_id = first.config_id
    for url in ("https://second.netbox.test", "https://third.netbox.test"):
        listing_provider.add_configuration_version(
            config_id, _sync_configuration(url=url), declarations=PACKAGED_DECLARATIONS
        )
    other = listing_provider.create_configuration(
        _named_sync_configuration("other-inventory"), declarations=PACKAGED_DECLARATIONS
    )
    for run in (
        # Version 1: applied, then planned again later; equal start times break on run_id.
        _phased_run("run-v1-plan", 0, config_id, 1, "planned"),
        _phased_run("run-v1-apply-a", 1, config_id, 1, "applied"),
        _phased_run("run-v1-apply-b", 1, config_id, 1, "applied"),
        _phased_run("run-v1-replan", 2, config_id, 1, "planned"),
        # Version 2: planned only. Version 3: never run.
        _phased_run("run-v2-plan", 3, config_id, 2, "planned"),
        # Another configuration's newer runs must not leak into this one's versions.
        _phased_run("run-other-apply", 9, other.config_id, 1, "applied"),
    ):
        listing_provider.create_run(run)

    page = listing_provider.list_configuration_version_page(config_id)

    assert page.has_more is False
    assert [
        (
            item.registry_version,
            item.registered_by,
            None if item.latest_run is None else (item.latest_run.run_id, item.latest_run.phase),
            None if item.latest_applied_run is None else item.latest_applied_run.run_id,
        )
        for item in page.items
    ] == [
        (3, None, None, None),
        (2, None, ("run-v2-plan", "planned"), None),
        (1, "admin", ("run-v1-replan", "planned"), "run-v1-apply-b"),
    ]
    assert page.items[2].latest_run is not None
    assert page.items[2].latest_run.started_at == _LIST_T0 + timedelta(minutes=2)


def test_version_page_reports_the_most_recently_applied_run_not_the_most_recently_planned(
    listing_provider: ProductProjection,
) -> None:
    config_id = listing_provider.create_configuration(
        _sync_configuration(), declarations=PACKAGED_DECLARATIONS
    ).config_id
    # P1 planned at t1, P2 planned at t2; P2 applied at t3, then P1 applied at t4. An apply
    # advances the plan run in place, so P1 keeps the older start time but was applied last.
    listing_provider.create_run(_listed_run("run-p1", 1, config_id=config_id, registry_version=1))
    listing_provider.create_run(_listed_run("run-p2", 2, config_id=config_id, registry_version=1))
    for run_id, minutes in (("run-p2", 3), ("run-p1", 4)):
        listing_provider._records.finish(
            run_id,
            phase="applied",
            outcome="succeeded",
            finished_at=_LIST_T0 + timedelta(minutes=minutes),
            summary={},
            results={},
        )

    (item,) = listing_provider.list_configuration_version_page(config_id).items

    assert item.latest_run is not None
    assert item.latest_run.run_id == "run-p2"
    assert item.latest_applied_run is not None
    assert item.latest_applied_run.run_id == "run-p1"


def test_most_recently_applied_run_is_ranked_by_utc_instant_under_a_non_utc_clock(
    listing_provider: ProductProjection,
) -> None:
    config_id = listing_provider.create_configuration(
        _sync_configuration(), declarations=PACKAGED_DECLARATIONS
    ).config_id
    listing_provider.create_run(_listed_run("run-p1", 1, config_id=config_id, registry_version=1))
    listing_provider.create_run(_listed_run("run-p2", 2, config_id=config_id, registry_version=1))
    # P2's apply finished first, on a UTC+05:00 clock whose local-time text sorts after P1's
    # later UTC finish. Ranking by the stored text is correct only when both are stored in UTC.
    plus_five = timezone(timedelta(hours=5))
    for run_id, finished_at in (
        ("run-p2", (_LIST_T0 + timedelta(minutes=3)).astimezone(plus_five)),
        ("run-p1", _LIST_T0 + timedelta(minutes=4)),
    ):
        listing_provider._records.finish(
            run_id, phase="applied", outcome="succeeded", finished_at=finished_at, summary={}, results={}
        )

    (item,) = listing_provider.list_configuration_version_page(config_id).items

    assert item.latest_applied_run is not None
    assert item.latest_applied_run.run_id == "run-p1"


def test_version_page_respects_the_limit_and_continues_after_a_version(listing_provider: ProductProjection) -> None:
    config_id = listing_provider.create_configuration(
        _sync_configuration(), declarations=PACKAGED_DECLARATIONS
    ).config_id
    for url in ("https://second.netbox.test", "https://third.netbox.test"):
        listing_provider.add_configuration_version(
            config_id, _sync_configuration(url=url), declarations=PACKAGED_DECLARATIONS
        )

    first = listing_provider.list_configuration_version_page(config_id, limit=2)
    rest = listing_provider.list_configuration_version_page(config_id, after=2, limit=2)

    assert ([item.registry_version for item in first.items], first.has_more) == ([3, 2], True)
    assert ([item.registry_version for item in rest.items], rest.has_more) == ([1], False)


def test_configuration_page_is_newest_first_filters_by_name_and_continues_after_a_key(
    listing_provider: ProductProjection, monkeypatch: pytest.MonkeyPatch
) -> None:
    registrations = (
        ("config-a", datetime(2026, 8, 8, 12, 0, tzinfo=UTC)),
        ("config-c", datetime(2026, 8, 8, 12, 30, tzinfo=UTC)),
        ("config-b", datetime(2026, 8, 8, 12, 30, tzinfo=UTC)),
    )
    ids = iter([config_id for config_id, _ in registrations])
    clock = iter([created_at for _, created_at in registrations])
    monkeypatch.setattr(product_store_store, "_generate_config_id", lambda: next(ids))
    monkeypatch.setattr(product_store_store, "datetime", SimpleNamespace(now=lambda tz: next(clock)))  # noqa: ARG005
    for config_id, _ in registrations:
        name = "another-name" if config_id == "config-a" else config_id
        listing_provider.create_configuration(_named_sync_configuration(name), declarations=PACKAGED_DECLARATIONS)
    monkeypatch.undo()

    first = listing_provider.list_configuration_page(limit=2)
    last = first.items[-1]
    rest = listing_provider.list_configuration_page(after=(last.created_at, last.config_id), limit=2)

    assert ([item.config_id for item in first.items], first.has_more) == (["config-c", "config-b"], True)
    assert ([item.config_id for item in rest.items], rest.has_more) == (["config-a"], False)
    assert {(item.name, item.latest_version) for item in first.items} == {("config-c", 1), ("config-b", 1)}
    assert [item.config_id for item in listing_provider.list_configuration_page(name="another-name").items] == [
        "config-a"
    ]
    assert listing_provider.list_configuration_page(name="from-netbox").items == ()


# --- Scheduled runs (spec 021): the new columns, the receipt kind and the earlier database ------

_SCHEDULE_ID = "s-" + "0" * 31 + "1"
_OTHER_SCHEDULE_ID = "s-" + "0" * 31 + "2"
_SCHEDULED_START = datetime(2026, 11, 18, 2, tzinfo=UTC)
_TRIGGER_COLUMN_NAMES = ("trigger_type", "schedule_id", "scheduled_start_at")
_SCHEDULE_TABLE_COLUMNS = {
    "schedules": frozenset(
        {
            "schedule_id",
            "name",
            "config_id",
            "registry_version",
            "cron",
            "timezone",
            "operation",
            "write_target",
            "write_when_left_out",
            "left_out_set_by",
            "left_out_set_at",
            "overlap_policy",
            "start_late_by_at_most_seconds",
            "state",
            "state_reason",
            "owner",
            "consecutive_failures",
            "last_start_at",
            "prefect_schedule_id",
            "prefect_synced",
            "waiting_start_at",
            "created_at",
            "updated_at",
        }
    ),
    "schedule_branches": frozenset(
        {"schedule_id", "run_id", "branch", "proposed_change_id", "state", "replaced_by_run_id", "created_at"}
    ),
}
_SCHEDULE_INDEXES = {
    "product_runs_schedule_started": (["schedule_id", "started_at", "run_id"], False),
    "product_runs_schedule_start": (["schedule_id", "scheduled_start_at"], True),
    "schedules_name_not_deleted": (["name"], True),
    "schedules_config_not_deleted": (["config_id"], True),
}


def _scheduled_run(run_id: str = "run-scheduled", **overrides: object) -> ProductRun:
    values: dict[str, object] = {
        "trigger_type": "scheduled",
        "schedule_id": _SCHEDULE_ID,
        "scheduled_start_at": _SCHEDULED_START,
        **overrides,
    }
    return ProductRun.model_validate({**_run(run_id).model_dump(), **values})


def _schedule(**overrides: object) -> ScheduleRecord:
    values: dict[str, object] = {
        "schedule_id": _SCHEDULE_ID,
        "name": "nightly",
        "config_id": "20260101T0000-aaaaaaaa",
        "registry_version": 1,
        "cron": "0 2 * * *",
        "state": "active",
        "owner": "operator@example.com",
        "created_at": _SCHEDULED_START,
        "updated_at": _SCHEDULED_START,
    }
    values.update(overrides)
    return ScheduleRecord.model_validate(values)


def test_fresh_sqlite_database_has_the_schedule_tables_columns_and_indexes(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)

    assert set(_TRIGGER_COLUMN_NAMES) <= set(_sqlite_columns(database, "product_runs"))
    assert "details" in _sqlite_columns(database, "audit_events")
    for table, columns in _SCHEDULE_TABLE_COLUMNS.items():
        assert set(_sqlite_columns(database, table)) == columns, table
    with sqlite3.connect(database) as connection:
        unique = {
            str(row[1]): bool(row[2])
            for table in ("product_runs", "schedules")
            for row in connection.execute(f"PRAGMA index_list({table})")
        }
    for index, (columns, is_unique) in _SCHEDULE_INDEXES.items():
        assert _sqlite_index_columns(database, index) == columns, index
        assert unique[index] is is_unique, index
    definitions = {name: str(sql) for kind, name, sql in _sqlite_schema(database) if kind == "index"}
    for index in ("schedules_name_not_deleted", "schedules_config_not_deleted"):
        assert definitions[index].endswith("WHERE state <> 'deleted'"), index


def test_the_schedule_table_columns_are_the_stored_fields_of_their_models() -> None:
    """The next start time is computed, so the record and the table hold the same fields."""
    assert set(ScheduleRecord.model_fields) == _SCHEDULE_TABLE_COLUMNS["schedules"]
    assert "next_start_at" not in ScheduleRecord.model_fields
    assert set(ScheduleBranch.model_fields) == _SCHEDULE_TABLE_COLUMNS["schedule_branches"]
    assert set(ScheduleFilters.model_fields) == {"config_id", "operation", "prefect_synced", "state"}


def test_second_start_up_leaves_the_schedule_schema_unchanged(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)
    first = _sqlite_schema(database)

    SQLiteRunStore(database)

    assert _sqlite_schema(database) == first


def test_a_manual_run_round_trips_without_a_schedule(listing_provider: ProductProjection) -> None:
    listing_provider.create_run(_run())

    loaded = listing_provider.lookup_run("run-001").value

    assert loaded is not None
    assert (loaded.trigger_type, loaded.schedule_id, loaded.scheduled_start_at) == ("manual", None, None)


def test_two_manual_runs_do_not_conflict_on_the_start_index(listing_provider: ProductProjection) -> None:
    """Both runs hold no schedule and no start time; the unique index does not constrain them."""
    listing_provider.create_run(_run("run-001"))
    listing_provider.create_run(_run("run-002"))

    page = listing_provider.list_runs(RunFilters())

    assert {run.run_id for run in page.items} == {"run-001", "run-002"}


def test_a_scheduled_run_round_trips_with_its_schedule_and_start_time_in_utc(
    listing_provider: ProductProjection,
) -> None:
    plus_two = timezone(timedelta(hours=2))
    expected = _scheduled_run(scheduled_start_at=datetime(2026, 11, 18, 4, tzinfo=plus_two))
    listing_provider.create_run(expected)

    loaded = listing_provider.lookup_run(expected.run_id).value

    assert loaded is not None
    assert (loaded.trigger_type, loaded.schedule_id) == ("scheduled", _SCHEDULE_ID)
    assert loaded.scheduled_start_at == _SCHEDULED_START
    assert loaded.scheduled_start_at is not None
    assert loaded.scheduled_start_at.utcoffset() == timedelta(0)


def test_one_start_of_a_schedule_holds_one_run_whatever_offset_writes_it(listing_provider: ProductProjection) -> None:
    plus_two = timezone(timedelta(hours=2))
    listing_provider.create_run(_scheduled_run("run-first"))

    with pytest.raises(DuplicateRunError):
        listing_provider.create_run(
            _scheduled_run("run-second", scheduled_start_at=datetime(2026, 11, 18, 4, tzinfo=plus_two))
        )

    assert not listing_provider.lookup_run("run-second").available
    listing_provider.create_run(_scheduled_run("run-next", scheduled_start_at=_SCHEDULED_START + timedelta(days=1)))
    listing_provider.create_run(_scheduled_run("run-other", schedule_id=_OTHER_SCHEDULE_ID))


def test_run_list_filters_on_the_trigger_the_schedule_and_the_start_time(listing_provider: ProductProjection) -> None:
    listing_provider.create_run(_run("run-manual"))
    listing_provider.create_run(_scheduled_run("run-a1"))
    listing_provider.create_run(_scheduled_run("run-a2", scheduled_start_at=_SCHEDULED_START + timedelta(days=1)))
    listing_provider.create_run(_scheduled_run("run-b1", schedule_id=_OTHER_SCHEDULE_ID))

    def listed(**filters: object) -> set[str]:
        return {run.run_id for run in listing_provider.list_runs(RunFilters.model_validate(filters)).items}

    assert listed(trigger_type="manual") == {"run-manual"}
    assert listed(trigger_type="scheduled") == {"run-a1", "run-a2", "run-b1"}
    assert listed(schedule_id=_SCHEDULE_ID) == {"run-a1", "run-a2"}
    assert listed(schedule_id=_SCHEDULE_ID, trigger_type="manual") == set()
    assert listed(schedule_id=_SCHEDULE_ID, scheduled_start_at=_SCHEDULED_START) == {"run-a1"}
    assert listed() == {"run-manual", "run-a1", "run-a2", "run-b1"}


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        pytest.param({"schedule_id": None}, "a scheduled run requires", id="scheduled-without-schedule"),
        pytest.param({"scheduled_start_at": None}, "a scheduled run requires", id="scheduled-without-start"),
        pytest.param({"trigger_type": "manual"}, "a manual run cannot name", id="manual-with-schedule"),
        pytest.param({"trigger_type": "webhook"}, "trigger_type", id="unknown-trigger"),
        pytest.param({"schedule_id": "nightly"}, "schedule_id", id="not-a-schedule-id"),
        pytest.param(
            {"scheduled_start_at": datetime(2026, 11, 18, 2)},  # noqa: DTZ001 - the naive value under test.
            "must include a timezone",
            id="naive-start",
        ),
    ],
)
def test_product_run_refuses_an_inconsistent_trigger(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _scheduled_run(**overrides)


@pytest.mark.parametrize(
    ("filters", "message"),
    [
        ({"scheduled_start_at": _SCHEDULED_START}, "scheduled_start_at requires schedule_id"),
        ({"schedule_id": _SCHEDULE_ID, "scheduled_start_at": datetime(2026, 11, 18, 2)}, "must include a timezone"),  # noqa: DTZ001
        ({"trigger_type": "webhook"}, "trigger_type"),
    ],
)
def test_run_filters_refuse_an_incomplete_or_unknown_filter(filters: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        RunFilters.model_validate(filters)


def _schedule_receipt(**overrides: object) -> MutationReceipt:
    values: dict[str, object] = {
        **_receipt(operation="schedule-create").model_dump(),
        "resource_kind": "schedule",
        "resource_id": _SCHEDULE_ID,
        "run_id": None,
        "prefect_key": None,
    }
    values.update(overrides)
    return MutationReceipt.model_validate(values)


def test_a_schedule_receipt_is_reserved_and_replayed(listing_provider: ProductProjection) -> None:
    """The receipt constraint of both databases accepts the resource kind ``schedule``."""
    receipt = _schedule_receipt()

    reserved, created = listing_provider.reserve_mutation(receipt, run=None)
    replayed, created_again = listing_provider.reserve_mutation(receipt, run=None)

    assert created is True
    assert created_again is False
    assert reserved.resource_kind == replayed.resource_kind == "schedule"
    assert reserved.resource_id == _SCHEDULE_ID
    assert (reserved.run_id, reserved.prefect_key, reserved.flow_run_id) == (None, None, None)


@pytest.mark.parametrize(
    "identifiers",
    [
        {"run_id": "run-001"},
        {"prefect_key": "a" * 64},
        {"target_run_id": "run-001"},
        {"state": "accepted", "response_status": 201, "response_body": {}, "flow_run_id": "flow-001"},
    ],
)
def test_a_schedule_receipt_cannot_carry_run_or_prefect_identifiers(identifiers: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="a schedule mutation receipt cannot carry run or Prefect identifiers"):
        _schedule_receipt(**identifiers)


def test_a_receipt_refuses_an_unknown_resource_kind() -> None:
    with pytest.raises(ValidationError, match="resource_kind"):
        _schedule_receipt(resource_kind="deployment")


@pytest.mark.parametrize(
    ("resource_kind", "run_id", "accepted"),
    [
        pytest.param("schedule", None, True, id="schedule"),
        pytest.param("schedule", "run-001", False, id="schedule-with-a-run"),
        pytest.param("deployment", None, False, id="unknown-kind"),
    ],
)
def test_sqlite_receipt_triggers_accept_only_a_schedule_receipt_without_a_run(
    tmp_path: Path, resource_kind: str, run_id: str | None, *, accepted: bool
) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)
    statement = (
        "INSERT INTO mutation_receipts (receipt_id, actor, key_digest, operation, request_fingerprint, "
        "resource_kind, resource_id, run_id, state, created_at, updated_at) "
        "VALUES ('m-1', 'operator', 'digest', 'schedule-create', 'fingerprint', ?, ?, ?, 'reserved', 'now', 'now')"
    )

    with sqlite3.connect(database) as connection:
        if accepted:
            connection.execute(statement, (resource_kind, _SCHEDULE_ID, run_id))
        else:
            with pytest.raises(sqlite3.IntegrityError, match="mutation receipt resource identity is inconsistent"):
                connection.execute(statement, (resource_kind, _SCHEDULE_ID, run_id))


def test_the_postgresql_receipt_check_names_the_schedule_kind() -> None:
    assert "'schedule'" in product_store_store._MUTATION_RECEIPT_RESOURCE_CHECK
    assert "'schedule'" in product_store_store._SQLITE_MUTATION_RECEIPT_RESOURCE_CHECK


def test_an_adapter_install_receipt_is_reserved_and_replayed(listing_provider: ProductProjection) -> None:
    """The receipt check of both databases accepts the install kind of spec 031, phase 11 (T130)."""
    receipt = _schedule_receipt(
        resource_kind="adapter_install", resource_id="netbox@1.5.0", operation="adapter-install"
    )

    reserved, created = listing_provider.reserve_mutation(receipt, run=None)
    replayed, created_again = listing_provider.reserve_mutation(receipt, run=None)

    assert (created, created_again) == (True, False)
    assert reserved.resource_kind == replayed.resource_kind == "adapter_install"
    assert reserved.resource_id == "netbox@1.5.0"


def test_an_adapter_install_receipt_cannot_carry_a_run() -> None:
    with pytest.raises(ValidationError, match="an adapter version mutation receipt cannot carry run"):
        _schedule_receipt(resource_kind="adapter_install", resource_id="netbox@1.5.0", run_id="run-001")


def test_an_adapter_activation_receipt_is_refused_by_the_model_and_by_both_receipt_checks(tmp_path: Path) -> None:
    """FR-056 is removed (T215): no receipt has the kind ``adapter_activation``."""
    with pytest.raises(ValidationError):
        _schedule_receipt(resource_kind="adapter_activation", resource_id="netbox@1.4.0")
    assert "'adapter_activation'" not in product_store_store._MUTATION_RECEIPT_RESOURCE_CHECK
    assert "'adapter_activation'" not in product_store_store._SQLITE_MUTATION_RECEIPT_RESOURCE_CHECK
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)
    with (
        sqlite3.connect(database) as connection,
        pytest.raises(sqlite3.IntegrityError, match="mutation receipt resource identity is inconsistent"),
    ):
        connection.execute(
            "INSERT INTO mutation_receipts (receipt_id, actor, key_digest, operation, request_fingerprint, "
            "resource_kind, resource_id, state, created_at, updated_at) "
            "VALUES ('m-1', 'operator', 'digest', 'adapter-activate', 'fingerprint', 'adapter_activation', "
            "'netbox@1.4.0', 'reserved', 'now', 'now')"
        )


@pytest.mark.parametrize("run_id", [None, "run-001"])
def test_sqlite_receipt_triggers_accept_an_adapter_install_receipt_only_without_a_run(
    tmp_path: Path, run_id: str | None
) -> None:
    resource_kind = "adapter_install"
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)
    statement = (
        "INSERT INTO mutation_receipts (receipt_id, actor, key_digest, operation, request_fingerprint, "
        "resource_kind, resource_id, run_id, state, created_at, updated_at) "
        "VALUES ('m-1', 'operator', 'digest', 'adapter-install', 'fingerprint', ?, 'netbox@1.5.0', ?, "
        "'reserved', 'now', 'now')"
    )

    with sqlite3.connect(database) as connection:
        if run_id is None:
            connection.execute(statement, (resource_kind, run_id))
        else:
            with pytest.raises(sqlite3.IntegrityError, match="mutation receipt resource identity is inconsistent"):
                connection.execute(statement, (resource_kind, run_id))


def _schedule_event(**overrides: object) -> AuditEvent:
    values: dict[str, object] = {
        "event_id": "event-schedule",
        "actor": "operator@example.com",
        "operation": "schedule-start",
        "reason": None,
        "outcome": "skipped-run-in-progress",
        "created_at": datetime(2026, 11, 18, 2, 0, 5, tzinfo=UTC),
        "event_type": "infrahub_sync.schedule.start_skipped",
        "config_id": "20260101T0000-aaaaaaaa",
        "registry_version": 1,
        "related": (
            {"kind": "branch", "id": "main"},
            {"kind": "schedule", "id": _SCHEDULE_ID},
            {"kind": "config", "id": "20260101T0000-aaaaaaaa"},
        ),
        "details": {"start_at": _SCHEDULED_START, "cause": "run-in-progress"},
    }
    values.update(overrides)
    return AuditEvent.model_validate(values)


def test_an_event_with_details_round_trips_and_is_listed_by_its_schedule(listing_provider: ProductProjection) -> None:
    expected = _schedule_event()
    listing_provider.record_audit(expected)
    listing_provider.record_audit(_schedule_event(event_id="event-plain", related=(), details=None))

    page = listing_provider.list_events(EventFilters(related=(RelatedResource(kind="schedule", id=_SCHEDULE_ID),)))
    plain = listing_provider.list_events(EventFilters(event_types=("infrahub_sync.schedule.start_skipped",)))

    assert page.items == (expected,)
    assert page.items[0].details == EventDetails(start_at=_SCHEDULED_START, cause="run-in-progress")
    assert {event.event_id: event.details for event in plain.items}["event-plain"] is None


def test_an_event_lists_its_schedule_between_the_version_and_the_branch() -> None:
    assert [resource.kind for resource in _schedule_event().related] == ["config", "schedule", "branch"]


@pytest.mark.parametrize(
    ("overrides", "primary"),
    [
        pytest.param({"run_id": "run-001"}, ("run", "run-001"), id="run-first"),
        pytest.param({}, ("schedule", _SCHEDULE_ID), id="then-schedule"),
        pytest.param({"related": ()}, ("config", "20260101T0000-aaaaaaaa"), id="then-configuration"),
    ],
)
def test_the_primary_resource_is_the_run_then_the_schedule_then_the_configuration(
    overrides: dict[str, object], primary: tuple[str, str]
) -> None:
    resource = _schedule_event(**overrides).primary_resource

    assert resource is not None
    assert (resource.kind, resource.id) == primary


@pytest.mark.parametrize(
    "details",
    [
        pytest.param({"note": "free text"}, id="unknown-key"),
        pytest.param({"start_at": datetime(2026, 11, 18, 2)}, id="naive-start"),  # noqa: DTZ001
        pytest.param({"starts": -1}, id="negative-count"),
        pytest.param({"cause": ""}, id="empty-cause"),
    ],
)
def test_event_details_accept_only_their_closed_keys(details: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _schedule_event(details=details)


def test_event_type_accepts_the_schedule_segment_and_no_other_new_segment() -> None:
    assert _schedule_event(event_type="infrahub_sync.schedule.created").event_type == "infrahub_sync.schedule.created"
    with pytest.raises(ValidationError):
        _schedule_event(event_type="infrahub_sync.deployment.created")


def test_redaction_removes_a_secret_from_the_text_of_details_and_keeps_its_times() -> None:
    event = _schedule_event(
        details={"start_at": _SCHEDULED_START, "branch": "sync/hunter2/20261118", "cause": "hunter2", "left_out": 7}
    )

    redacted = product_store_store._redact_event(event, ("hunter2", "11-18"))

    assert redacted.details is not None
    assert "hunter2" not in redacted.details.model_dump_json()
    assert redacted.details.start_at == _SCHEDULED_START
    assert redacted.details.left_out == 7


def test_redaction_removes_a_secret_from_the_text_values_of_changes_and_keeps_names_and_numbers() -> None:
    event = _schedule_event(
        details={
            "changes": (
                {"field": "cron", "before": "0 2 * * * hunter2", "after": "hunter2 0 3 * * *"},
                {"field": "start_late_by_at_most_seconds", "before": 300, "after": 600},
            )
        }
    )

    redacted = product_store_store._redact_event(event, ("hunter2", "600", "cron"))

    assert redacted.details is not None
    assert redacted.details.changes is not None
    text_change, number_change = redacted.details.changes
    assert isinstance(text_change.before, str)
    assert isinstance(text_change.after, str)
    assert "hunter2" not in text_change.before
    assert "hunter2" not in text_change.after
    assert text_change.field == "cron"
    assert number_change.field == "start_late_by_at_most_seconds"
    assert number_change.before == 300
    assert number_change.after == 600


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        pytest.param({"state": "stopped"}, "state reason", id="stopped-without-reason"),
        pytest.param({"state_reason": "repeated-failures"}, "state reason", id="reason-outside-stopped"),
        pytest.param(
            {"write_when_left_out": True, "left_out_set_by": "alice", "left_out_set_at": _SCHEDULED_START},
            "always writes the remaining records",
            id="left-out-with-branch-review",
        ),
        pytest.param(
            {"write_target": "default-branch", "write_when_left_out": True},
            "requires the actor",
            id="left-out-without-actor",
        ),
        pytest.param({"left_out_set_by": "alice"}, "only while write_when_left_out is on", id="actor-while-off"),
        pytest.param({"start_late_by_at_most_seconds": 59}, "start_late_by_at_most_seconds", id="too-short"),
        pytest.param({"start_late_by_at_most_seconds": 604801}, "start_late_by_at_most_seconds", id="too-long"),
        pytest.param({"schedule_id": "nightly"}, "schedule_id", id="not-a-schedule-id"),
        pytest.param({"state": "running"}, "state", id="unknown-state"),
        pytest.param({"state": "stopped", "state_reason": "holiday"}, "state_reason", id="unknown-reason"),
        pytest.param({"overlap_policy": "replace"}, "overlap_policy", id="unknown-overlap-policy"),
        pytest.param({"consecutive_failures": -1}, "consecutive_failures", id="negative-failures"),
        pytest.param({"next_start_at": _SCHEDULED_START}, "next_start_at", id="next-start-is-not-stored"),
        pytest.param({"created_at": datetime(2026, 11, 18, 2)}, "must include a timezone", id="naive-time"),  # noqa: DTZ001
    ],
)
def test_schedule_record_refuses_an_inconsistent_schedule(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _schedule(**overrides)


def test_schedule_record_defaults_follow_the_data_model() -> None:
    schedule = _schedule()

    assert (schedule.timezone, schedule.write_target, schedule.overlap_policy) == ("UTC", "branch-review", "reject")
    assert (schedule.write_when_left_out, schedule.start_late_by_at_most_seconds) == (False, 3600)
    assert (schedule.consecutive_failures, schedule.prefect_synced, schedule.prefect_schedule_id) == (0, False, None)
    stopped = _schedule(state="stopped", state_reason="repeated-failures", consecutive_failures=5)
    assert stopped.state_reason == "repeated-failures"


@pytest.mark.parametrize(
    ("overrides", "valid"),
    [
        pytest.param({"state": "pending"}, True, id="pending"),
        pytest.param({"state": "open", "proposed_change_id": "pc-1"}, True, id="open"),
        pytest.param({"state": "replaced", "replaced_by_run_id": "run-002"}, True, id="replaced"),
        pytest.param({"state": "replaced"}, False, id="replaced-without-its-run"),
        pytest.param({"state": "kept", "replaced_by_run_id": "run-002"}, False, id="kept-with-a-replacing-run"),
        pytest.param({"state": "merged"}, False, id="unknown-state"),
    ],
)
def test_schedule_branch_states(overrides: dict[str, object], *, valid: bool) -> None:
    values: dict[str, object] = {
        "schedule_id": _SCHEDULE_ID,
        "run_id": "run-001",
        "branch": "sync/nightly/20261118T0200",
        "created_at": _SCHEDULED_START,
        **overrides,
    }

    if valid:
        assert ScheduleBranch.model_validate(values).state == overrides["state"]
    else:
        with pytest.raises(ValidationError):
            ScheduleBranch.model_validate(values)


_EARLIER_TABLES = {
    "product_runs": "CREATE TABLE product_runs (run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL)",
    "audit_events": "CREATE TABLE audit_events (event_id TEXT PRIMARY KEY, created_at TEXT NOT NULL)",
}
_EARLIER_MISSING = {
    "product_runs": ("trigger_type", "schedule_id", "scheduled_start_at", "configuration_checksum"),
    "audit_events": ("details",),
}


@pytest.mark.parametrize("table", sorted(_EARLIER_TABLES))
@pytest.mark.parametrize("dialect", ["sqlite", "postgresql-emulated"])
def test_start_up_refuses_a_database_of_an_earlier_build_and_creates_nothing(
    tmp_path: Path, dialect: str, table: str
) -> None:
    database = tmp_path / "records.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(_EARLIER_TABLES[table])
        connection.commit()
    before = [entry for entry in _sqlite_schema(database) if "_fake_" not in entry[1]]

    with pytest.raises(EarlierProductDatabaseError) as refusal:
        _ = SQLiteRunStore(database) if dialect == "sqlite" else PostgreSQLRunStore(_connect(database))

    message = str(refusal.value)
    assert refusal.value.missing == {table: _EARLIER_MISSING[table]}
    assert f"table {table!r} lacks {', '.join(_EARLIER_MISSING[table])}" in message
    assert "created by an earlier build" in message
    assert "Replace it with a new, empty database" in message
    assert [entry for entry in _sqlite_schema(database) if "_fake_" not in entry[1]] == before


def test_start_up_names_every_table_of_an_earlier_database(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    with sqlite3.connect(database) as connection:
        for statement in _EARLIER_TABLES.values():
            connection.execute(statement)
        connection.commit()

    with pytest.raises(EarlierProductDatabaseError) as refusal:
        SQLiteRunStore(database)

    assert refusal.value.missing == _EARLIER_MISSING


def test_postgresql_start_up_refuses_an_earlier_database_before_any_statement_changes_it() -> None:
    database = _FakePostgreSQLDatabase(
        tables=frozenset({"product_runs", "audit_events"}),
        columns={"product_runs": frozenset({"run_id", "started_at"}), "audit_events": frozenset({"event_id"})},
    )

    with pytest.raises(EarlierProductDatabaseError) as refusal:
        PostgreSQLRunStore(database.connect)

    assert refusal.value.missing == _EARLIER_MISSING
    assert database.tables == {"product_runs", "audit_events"}
    assert not database.constraints
    assert not [statement for statement in database.statements if statement.startswith(("CREATE", "ALTER"))]
    # The refusal has no SQLSTATE, so start-up does not try again.
    assert len([statement for statement in database.statements if "pg_advisory_xact_lock" in statement]) == 1


def test_the_refusal_of_an_earlier_database_is_not_a_provider_failure() -> None:
    """The service turns a provider failure into a message without a cause; this one keeps its text."""
    error = EarlierProductDatabaseError({"product_runs": ("trigger_type",)})

    assert isinstance(error, RuntimeError)
    assert not isinstance(error, product_store.ProductStoreProviderError)


# --- The removed plan approval columns of product_runs ----------------------------------------

_REMOVED_APPROVAL_COLUMN_NAMES = ("approved_by", "approved_at", "approved_checksum", "approval_reason")


def test_product_runs_has_no_approval_columns(tmp_path: Path) -> None:
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(product_runs)")}

    assert not set(_REMOVED_APPROVAL_COLUMN_NAMES) & columns


def test_earlier_database_with_approval_columns_is_refused(tmp_path: Path) -> None:
    """A database whose ``product_runs`` holds the plan approval columns is refused, not read."""
    database = tmp_path / "approval-columns.sqlite3"
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        for column in _REMOVED_APPROVAL_COLUMN_NAMES:
            connection.execute(f"ALTER TABLE product_runs ADD COLUMN {column} TEXT")

    with pytest.raises(EarlierProductDatabaseError) as refusal:
        SQLiteRunStore(database)

    message = str(refusal.value)
    assert refusal.value.removed == {"product_runs": _REMOVED_APPROVAL_COLUMN_NAMES}
    assert refusal.value.missing == {}
    assert f"table 'product_runs' holds the removed {', '.join(_REMOVED_APPROVAL_COLUMN_NAMES)}" in message
    assert "Replace it with a new, empty database" in message


@pytest.mark.parametrize("table", ["product_runs", "configuration_versions"])
def test_earlier_database_with_the_package_checksum_column_is_refused(tmp_path: Path, table: str) -> None:
    """A database of an earlier alpha stores ``package_checksum``, now ``configuration_checksum``: it is refused."""
    database = tmp_path / "package-checksum.sqlite3"
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute(f"ALTER TABLE {table} RENAME COLUMN configuration_checksum TO package_checksum")

    with pytest.raises(EarlierProductDatabaseError) as refusal:
        SQLiteRunStore(database)

    assert refusal.value.missing == {table: ("configuration_checksum",)}
    assert refusal.value.removed == {table: ("package_checksum",)}


# --- The read-only checks of a database, before the schema initialization (spec 041 FR-011) ---


@dataclass(frozen=True)
class _CheckedDatabase:
    """An empty database, the store that creates its schema, and the query that lists each table with its columns."""

    dialect: Literal["sqlite", "postgresql"]
    connect: Callable[[], DBAPIConnection]
    create_schema: Callable[[], object]
    columns_query: str

    def execute(self, *statements: str) -> None:
        connection = self.connect()
        try:
            cursor = connection.cursor()
            for statement in statements:
                cursor.execute(statement)
            cursor.close()
            connection.commit()
        finally:
            connection.close()

    def check(self) -> None:
        """Run the checks, then commit, so that a change they made would stay."""
        connection = self.connect()
        try:
            cursor = connection.cursor()
            try:
                refuse_unusable_database(cursor, self.dialect)
            finally:
                cursor.close()
                connection.commit()
        finally:
            connection.close()

    def content(self) -> tuple[list[tuple[Any, ...]], dict[str, list[str]]]:
        """Return each table with its columns, and the rows of each table."""
        connection = self.connect()
        try:
            cursor = connection.cursor()
            cursor.execute(self.columns_query)
            columns = sorted(tuple(row) for row in cursor.fetchall())
            rows = {}
            for table in sorted({str(column[0]) for column in columns}):
                cursor.execute(f"SELECT * FROM {table}")  # noqa: S608 - a name from the catalog.
                rows[table] = sorted(repr(tuple(row)) for row in cursor.fetchall())
            cursor.close()
        finally:
            connection.close()
        return columns, rows


@pytest.fixture(params=("sqlite", pytest.param("postgresql", marks=pytest.mark.integration)))
def checked_database(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[_CheckedDatabase]:
    if request.param == "sqlite":
        path = tmp_path / "records.sqlite3"
        yield _CheckedDatabase(
            dialect="sqlite",
            connect=lambda: cast("DBAPIConnection", sqlite3.connect(path)),
            create_schema=lambda: SQLiteRunStore(path),
            columns_query=(
                "SELECT entry.name, field.name FROM sqlite_master AS entry "
                "JOIN pragma_table_info(entry.name) AS field WHERE entry.type = 'table'"
            ),
        )
        return
    schema = isolated_schema(dsn_or_skip("the read-only checks' PostgreSQL parameter"))
    schema.create()
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    def connect() -> DBAPIConnection:
        return PsycopgConnectionFactory(psycopg.connect)(schema.dsn)

    try:
        yield _CheckedDatabase(
            dialect="postgresql",
            connect=connect,
            create_schema=lambda: PostgreSQLRunStore(connect),
            columns_query=(
                "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = current_schema()"
            ),
        )
    finally:
        schema.drop()


@pytest.mark.parametrize(
    ("changes", "error", "facts"),
    [
        pytest.param(
            ("ALTER TABLE audit_events DROP COLUMN details",),
            EarlierProductDatabaseError,
            {"missing": {"audit_events": ("details",)}, "removed": {}},
            id="missing-column",
        ),
        pytest.param(
            ("ALTER TABLE product_runs ADD COLUMN approved_by TEXT",),
            EarlierProductDatabaseError,
            {"missing": {}, "removed": {"product_runs": ("approved_by",)}},
            id="removed-column",
        ),
        pytest.param(
            (
                "DROP INDEX configurations_name_unique",
                "INSERT INTO configurations (config_id, created_at, name) VALUES "
                "('cfg-1', '2026-11-16', 'inventory'), ('cfg-2', '2026-11-16', 'inventory')",
            ),
            DuplicateConfigurationNamesError,
            {"duplicates": {"inventory": ("cfg-1", "cfg-2")}},
            id="two-configurations-with-one-name",
        ),
    ],
)
def test_refuse_unusable_database_raises_the_error_and_changes_nothing(
    checked_database: _CheckedDatabase, changes: tuple[str, ...], error: type[RuntimeError], facts: dict[str, object]
) -> None:
    checked_database.create_schema()
    checked_database.execute(*changes)
    before = checked_database.content()

    with pytest.raises(error) as refusal:
        checked_database.check()

    assert vars(refusal.value) == facts
    assert checked_database.content() == before


def test_refuse_unusable_database_accepts_an_empty_database_and_creates_nothing(
    checked_database: _CheckedDatabase,
) -> None:
    checked_database.check()

    assert checked_database.content() == ([], {})
