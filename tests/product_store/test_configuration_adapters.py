"""What a configuration version is validated with: the active version of its adapter (spec 031, T134).

The tables ``configuration_version_adapters`` and ``run_adapter_uses`` of data-model.md, and the
rules of FR-022, FR-022a, FR-022b, FR-025 and FR-026b that the registration of a configuration
version and the validation of a stored version apply. A configuration holds no adapter version of
its own (decision A of 2026-11-30), so the table ``configuration_adapters`` of an earlier build of
this branch is gone (T138).

Each case of the ``projection`` fixture runs on three profiles, as the cases of
``test_adapter_versions.py`` do: ``local`` (SQLite), ``postgresql-emulated`` (the PostgreSQL store
class over a SQLite file) and ``postgresql`` (a real server, marked ``integration``).

The test adapter ``sample`` is installed. Version 1.1.0 no longer allows the setting ``encoding``,
so a sync configuration that sets it is valid with 1.0.0 only. ``netbox`` has no active version here.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.configuration import CredentialConfigurationError, SyncConfiguration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.product_store import EarlierProductDatabaseError, ProductProjection, ProductRun
from infrahub_sync.product_store.adapter_versions import (
    ConfigurationAdapterChangedError,
    RegistryDeclarationSource,
    ValidatedAdapter,
    declarations_of_configuration,
)
from infrahub_sync.product_store.models import AdapterVersionRef
from infrahub_sync.product_store.run_adapter_uses import DESTINATION_ROLE
from infrahub_sync.product_store.store import FileArtifactStore, PostgreSQLRunStore, SQLiteRunStore
from tests.configuration.validation_configurations import configuration_data
from tests.product_store.postgresql_isolation import dsn_or_skip, isolated_schema
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    SAMPLE_SOURCE,
    T0,
    install_sample,
    new_sample_version,
    register_sample,
    sample_configuration_data,
    sample_stored_source,
)
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_NEW_TABLES = ("configuration_version_adapters", "run_adapter_uses")
# The table of an earlier build of this branch, dropped by T138 (data-model.md, "Summary").
_DROPPED_TABLE = "configuration_adapters"
_V100 = AdapterVersionRef(name=SAMPLE, version="1.0.0")
_V110 = AdapterVersionRef(name=SAMPLE, version="1.1.0")


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the configuration adapter store's PostgreSQL parameter")


def _configuration(name: str = "sample-prod", *, encoding: str | None = None) -> SyncConfiguration:
    return SyncConfiguration.model_validate(sample_configuration_data(name, encoding=encoding))


def _netbox_configuration(name: str = "netbox-prod") -> SyncConfiguration:
    return SyncConfiguration.model_validate(configuration_data(name))


def _infrahub_source_configuration() -> SyncConfiguration:
    data = configuration_data("infrahub-copy")
    data["configuration"]["source"] = {
        "name": "infrahub",
        "settings": dict(data["configuration"]["destination"]["settings"]),
    }
    return SyncConfiguration.model_validate(data)


def _adapter(projection: ProductProjection, config_id: str) -> AdapterVersionRef | None:
    summary = projection.lookup_configuration(config_id).value
    assert summary is not None
    return summary.adapter


def _validated_with(projection: ProductProjection, config_id: str, registry_version: int) -> tuple[str, ...]:
    version = projection.lookup_configuration_version(config_id, registry_version).value
    assert version is not None
    return tuple(ref.version for ref in version.validated_with)


def _schedule_id(name: str) -> str:
    return "s-" + hashlib.sha256(name.encode()).hexdigest()[:32]


def _install(projection: ProductProjection, *versions: str) -> None:
    """Install versions of the test adapter in this order: the last one is the active version."""
    for version in versions:
        new = new_sample_version(version)
        projection.install_adapter_version(
            new, stored_source=sample_stored_source(version), actor=ADMIN, reason="a test install", source=SAMPLE_SOURCE
        )


# --- The tables ---------------------------------------------------------------------------------


def _tables(database: Path) -> set[str]:
    with sqlite3.connect(database) as connection:
        return {str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_a_sqlite_database_created_before_the_two_tables_opens_and_gains_them(tmp_path: Path) -> None:
    """The earlier database is one that this build created, with the two tables of this change dropped.

    Dropping them leaves what the build before this change creates: the tables are the only
    addition to the schema text, and no column is added to another table.
    """
    database = tmp_path / "earlier.sqlite3"
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        for table in _NEW_TABLES:
            connection.execute(f"DROP TABLE {table}")
        connection.commit()
    tables_before = _tables(database)
    assert tables_before.isdisjoint(_NEW_TABLES)

    try:
        projection = ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    except EarlierProductDatabaseError as error:  # pragma: no cover - the failure this test exists to catch
        pytest.fail(f"the earlier database was refused: {error}")

    assert _tables(database) == tables_before | set(_NEW_TABLES)
    _install(projection, "1.0.0", "1.1.0")
    version = projection.create_configuration(_configuration(), registered_by=ADMIN)
    assert _adapter(projection, version.config_id) == _V110


def test_a_new_sqlite_database_has_no_table_of_the_adapter_version_of_a_configuration(tmp_path: Path) -> None:
    """A configuration holds no adapter version of its own: the store creates no such table (T138)."""
    database = tmp_path / "records.sqlite3"
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        indexes = {str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}

    assert _DROPPED_TABLE not in _tables(database)
    assert not any(index.startswith(_DROPPED_TABLE) for index in indexes)


@pytest.mark.integration
def test_a_new_postgresql_database_has_no_table_of_the_adapter_version_of_a_configuration() -> None:
    """The same rule on a new PostgreSQL schema: no ``configuration_adapters`` and no index of it (T138)."""
    schema = isolated_schema(dsn_or_skip("the configuration adapter store's PostgreSQL parameter"))
    schema.create()
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    try:
        PostgreSQLRunStore(lambda: PsycopgConnectionFactory(psycopg.connect)(schema.dsn))
        with psycopg.connect(schema.dsn) as admin:
            tables = {
                str(row[0])
                for row in admin.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
                ).fetchall()
            }
            indexes = {
                str(row[0])
                for row in admin.execute(
                    "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"
                ).fetchall()
            }
    finally:
        schema.drop()

    assert set(_NEW_TABLES) <= tables
    assert _DROPPED_TABLE not in tables
    assert not any(index.startswith(_DROPPED_TABLE) for index in indexes)


def test_no_statement_of_the_store_updates_or_deletes_a_validation_or_a_use_of_a_run() -> None:
    """A row of ``configuration_version_adapters`` is never updated and never deleted (data-model.md)."""
    import re

    from infrahub_sync.product_store import adapter_versions, run_adapter_uses, store

    for module in (adapter_versions, run_adapter_uses, store):
        source = open(module.__file__, encoding="utf-8").read()  # noqa: PTH123, SIM115 - one read of a module file
        assert not re.search(
            r"\b(DELETE\s+FROM|UPDATE)\s+(configuration_version_adapters|run_adapter_uses)\b", source, re.IGNORECASE
        )
        # An insert that finds a row writes nothing: no row of the two tables is replaced.
        assert "DO UPDATE" not in source or module is store
        # No statement names the dropped table; a comment may still say that it is gone.
        assert not re.search(rf"\b(FROM|INTO|UPDATE|TABLE|JOIN|ON)\s+{_DROPPED_TABLE}\b", source, re.IGNORECASE)


# --- A new configuration (FR-022, FR-022b, FR-025) ----------------------------------------------


def test_a_new_configuration_is_validated_with_the_active_version_and_the_validation_is_recorded(
    projection: ProductProjection,
) -> None:
    _install(projection, "1.0.0", "1.1.0")

    version = projection.create_configuration(_configuration(), registered_by=ADMIN)

    assert version.validated_with == (_V110,)
    assert _validated_with(projection, version.config_id, 1) == ("1.1.0",)
    assert _adapter(projection, version.config_id) == _V110


def test_a_new_configuration_is_validated_with_an_earlier_version_that_an_install_made_active_again(
    projection: ProductProjection,
) -> None:
    _install(projection, "1.0.0", "1.1.0")
    install_sample(projection, "1.0.0", reason="1.1.0 drops encoding")

    version = projection.create_configuration(_configuration(encoding="utf-8"), registered_by=ADMIN)

    assert version.validated_with == (_V100,)
    assert _adapter(projection, version.config_id) == _V100


def test_a_new_configuration_is_refused_when_its_configuration_is_not_valid_for_the_active_version(
    projection: ProductProjection,
) -> None:
    _install(projection, "1.0.0", "1.1.0")

    with pytest.raises(CredentialConfigurationError, match="encoding"):
        projection.create_configuration(_configuration(encoding="utf-8"), registered_by=ADMIN)

    assert projection.list_configurations() == ()


def test_a_source_that_names_infrahub_gets_no_adapter_version(projection: ProductProjection) -> None:
    _install(projection, "1.0.0")

    version = projection.create_configuration(_infrahub_source_configuration(), registered_by=ADMIN)

    assert version.validated_with == ()
    assert _adapter(projection, version.config_id) is None


@pytest.mark.registered_declarations_only
def test_a_source_whose_adapter_has_no_active_version_is_refused_with_missing_adapter(
    projection: ProductProjection,
) -> None:
    """The Sync package holds no declaration of a source adapter to fall back on (spec 031, T073, FR-025)."""
    _install(projection, "1.0.0")

    with pytest.raises(CredentialConfigurationError, match="adapter 'netbox' has no configuration capability"):
        projection.create_configuration(_netbox_configuration(), registered_by=ADMIN)

    assert projection.list_configurations() == ()


@pytest.mark.registered_declarations_only
def test_a_registered_version_that_is_not_active_gives_no_declaration(projection: ProductProjection) -> None:
    """A version that an earlier build registered, with no install, is not an active version."""
    register_sample(projection)
    assert projection.read_active_version(SAMPLE) is None

    with pytest.raises(CredentialConfigurationError, match="adapter 'sample' has no configuration capability"):
        projection.create_configuration(_configuration(), registered_by=ADMIN)

    assert projection.list_configurations() == ()


# --- A new version of a configuration (FR-022, FR-022a) -----------------------------------------


def test_a_new_version_is_validated_with_the_version_that_is_active_when_it_is_registered(
    projection: ProductProjection,
) -> None:
    _install(projection, "1.0.0")
    first = projection.create_configuration(_configuration(encoding="utf-8"), registered_by=ADMIN)
    _install(projection, "1.1.0")

    second, created = projection.add_configuration_version(
        first.config_id, _configuration("renamed"), registered_by=ADMIN
    )

    assert created
    assert second.validated_with == (_V110,)
    # The first version keeps the record of the adapter version that it was validated with.
    assert _validated_with(projection, first.config_id, 1) == ("1.0.0",)
    assert _adapter(projection, first.config_id) == _V110


def test_a_new_version_that_is_not_valid_for_the_active_version_is_refused(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", "1.1.0")
    first = projection.create_configuration(_configuration(), registered_by=ADMIN)

    with pytest.raises(CredentialConfigurationError, match="encoding"):
        projection.add_configuration_version(first.config_id, _configuration(encoding="utf-8"), registered_by=ADMIN)

    assert len(projection.list_configuration_versions(first.config_id)) == 1


def test_a_new_version_may_name_another_adapter_than_the_earlier_version(projection: ProductProjection) -> None:
    """No `config-uses-another-adapter`: a configuration has no adapter of its own (FR-022)."""
    _install(projection, "1.0.0")
    first = projection.create_configuration(_configuration(), registered_by=ADMIN)

    second, created = projection.add_configuration_version(
        first.config_id, _netbox_configuration("sample-prod"), registered_by=ADMIN
    )

    assert created
    assert second.registry_version == 2
    # The adapter of the test, NetBox, has no active version: the declaration came from the fallback.
    assert second.validated_with == ()
    assert _adapter(projection, first.config_id) is None


def test_a_known_configuration_records_one_validation_for_each_active_version(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", "1.1.0")
    first = projection.create_configuration(_configuration(), registered_by=ADMIN)

    for _ in range(2):
        same, created = projection.add_configuration_version(first.config_id, _configuration(), registered_by=ADMIN)
        assert not created
        assert same.validated_with == (_V110,)
    install_sample(projection, "1.0.0", reason="back to 1.0.0")
    same, created = projection.add_configuration_version(first.config_id, _configuration(), registered_by=ADMIN)

    assert not created
    assert same.validated_with == (_V100, _V110)


def _sample_as_packaged() -> RegistryDeclarationSource:
    """Return declarations that hold the test adapter as the Sync package held a maintained adapter.

    A configuration registered with them is one that was stored while its adapter had no active
    version, as a release before spec 031 stored it: it has no validation.
    """
    import json

    from infrahub_sync.adapter_files.declaration import parse_declaration
    from tests.declaration_sources import packaged_with
    from tests.product_store.sample_adapters import sample_declaration

    declaration = parse_declaration(json.dumps(sample_declaration("1.0.0")).encode())
    return RegistryDeclarationSource(SAMPLE, fallback=packaged_with(declaration))


# --- The race between the validation and the registration (research R12) ------------------------


def test_an_install_after_the_validation_refuses_the_registration_with_config_adapter_changed(
    projection: ProductProjection,
) -> None:
    """The caller validated with 1.0.0; an install made 1.1.0 active before the transaction."""
    _install(projection, "1.0.0")
    first = projection.create_configuration(_configuration(), registered_by=ADMIN)
    validated_with_1_0_0 = projection.configuration_declarations(SAMPLE)
    new_configuration = projection.new_configuration_declarations(SAMPLE)
    _install(projection, "1.1.0")

    with pytest.raises(ConfigurationAdapterChangedError):
        projection.add_configuration_version(
            first.config_id, _configuration("renamed"), registered_by=ADMIN, declarations=validated_with_1_0_0
        )
    with pytest.raises(ConfigurationAdapterChangedError):
        projection.create_configuration(_configuration("another"), registered_by=ADMIN, declarations=new_configuration)

    assert len(projection.list_configurations()) == 1
    assert len(projection.list_configuration_versions(first.config_id)) == 1
    assert _validated_with(projection, first.config_id, 1) == ("1.0.0", "1.1.0")


def test_an_install_after_the_validation_refuses_the_registration(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", "1.1.0")
    first = projection.create_configuration(_configuration(), registered_by=ADMIN)
    validated_with_1_1_0 = projection.configuration_declarations(SAMPLE)
    install_sample(projection, "1.0.0", reason="back to 1.0.0")

    with pytest.raises(ConfigurationAdapterChangedError):
        projection.add_configuration_version(
            first.config_id, _configuration("renamed"), registered_by=ADMIN, declarations=validated_with_1_1_0
        )

    assert len(projection.list_configuration_versions(first.config_id)) == 1


def test_a_first_install_after_the_validation_refuses_the_registration(projection: ProductProjection) -> None:
    """The caller validated with its fallback, while the adapter had no active version; then an install."""
    first = projection.create_configuration(_configuration(), declarations=_sample_as_packaged(), registered_by=ADMIN)
    validated_before = _sample_as_packaged()
    _install(projection, "1.0.0")

    with pytest.raises(ConfigurationAdapterChangedError):
        projection.add_configuration_version(
            first.config_id, _configuration("renamed"), registered_by=ADMIN, declarations=validated_before
        )
    with pytest.raises(ConfigurationAdapterChangedError):
        projection.create_configuration(_configuration("another"), registered_by=ADMIN, declarations=validated_before)

    assert len(projection.list_configurations()) == 1
    assert len(projection.list_configuration_versions(first.config_id)) == 1


# --- The reads ----------------------------------------------------------------------------------


def test_the_lists_carry_the_active_version_and_the_validations(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", "1.1.0")
    first = projection.create_configuration(_configuration(), registered_by=ADMIN)
    install_sample(projection, "1.0.0", reason="back to 1.0.0")
    other = projection.create_configuration(_netbox_configuration(), registered_by=ADMIN)

    adapters = {item.config_id: item.adapter for item in projection.list_configuration_page().items}
    summaries = projection.list_configuration_version_page(first.config_id).items
    versions = projection.list_configuration_versions(first.config_id)

    # The install of 1.0.0 again validated the latest version of the configuration and recorded it.
    assert adapters == {first.config_id: _V100, other.config_id: None}
    assert [item.validated_with for item in summaries] == [(_V100, _V110)]
    assert [item.validated_with for item in versions] == [(_V100, _V110)]


# --- The validation of a stored version with the active version (FR-026a, FR-026b) ---------------


def _two_versions_then_1_1_0(projection: ProductProjection, *, encoding: str | None = None) -> str:
    """Register two versions under 1.0.0, then install 1.1.0, which validates the latest version only."""
    _install(projection, "1.0.0")
    first = projection.create_configuration(_configuration(encoding=encoding), registered_by=ADMIN)
    projection.add_configuration_version(first.config_id, _configuration("renamed"), registered_by=ADMIN)
    _install(projection, "1.1.0")
    assert _validated_with(projection, first.config_id, 1) == ("1.0.0",)
    return first.config_id


def test_a_stored_version_that_passes_is_recorded_once(projection: ProductProjection) -> None:
    config_id = _two_versions_then_1_1_0(projection)

    later = T0 + timedelta(hours=1)
    results = [projection.validate_version_for_adapter(config_id, 1, now=later) for _ in range(2)]

    assert all(result is not None and result.valid and result.findings == () for result in results)
    assert _validated_with(projection, config_id, 1) == ("1.0.0", "1.1.0")


def test_a_stored_version_with_an_error_finding_is_reported_and_not_recorded(projection: ProductProjection) -> None:
    config_id = _two_versions_then_1_1_0(projection, encoding="utf-8")

    result = projection.validate_version_for_adapter(config_id, 1)

    assert result is not None
    assert not result.valid
    assert [(finding.code, finding.location) for finding in result.errors] == [
        ("undeclared-setting", "/configuration/source/settings/encoding")
    ]
    assert _validated_with(projection, config_id, 1) == ("1.0.0",)


def test_a_stored_version_whose_adapter_has_no_active_version_is_not_validated(projection: ProductProjection) -> None:
    first = projection.create_configuration(_netbox_configuration(), declarations=PACKAGED_DECLARATIONS)

    assert projection.validate_version_for_adapter(first.config_id, 1) is None
    assert _validated_with(projection, first.config_id, 1) == ()


# --- The declarations that a run reads its settings with ----------------------------------------


def _allowed_settings(declaration: object) -> tuple[str, ...]:
    assert declaration is not None
    return tuple(declaration.allowed_settings)  # ty: ignore[unresolved-attribute]


def test_a_run_reads_the_declaration_of_the_active_version(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", "1.1.0")
    install_sample(projection, "1.0.0", reason="back to 1.0.0")

    declarations = declarations_of_configuration(projection, SAMPLE)

    assert declarations.validated == ValidatedAdapter(SAMPLE, "1.0.0")
    assert _allowed_settings(declarations.get(SAMPLE)) == ("records_path", "encoding")
    assert declarations.get("infrahub") is PACKAGED_DECLARATIONS.get("infrahub")


def test_a_run_of_an_adapter_with_no_active_version_reads_the_given_declarations_and_is_not_refused(
    projection: ProductProjection,
) -> None:
    given = _sample_as_packaged()
    register_sample(projection, "1.1.0")

    declarations = declarations_of_configuration(projection, SAMPLE, fallback=given)

    assert declarations.validated is None
    assert _allowed_settings(declarations.get(SAMPLE)) == ("records_path", "encoding")


def test_a_run_whose_stored_version_names_another_adapter_reads_the_given_declarations(
    projection: ProductProjection,
) -> None:
    _install(projection, "1.0.0")

    declarations = declarations_of_configuration(projection, "netbox")

    assert declarations.validated is None
    assert declarations.get("netbox") is PACKAGED_DECLARATIONS.get("netbox")


# --- What a run loaded, and the validation at run start (T044) ----------------------------------


def test_a_run_records_what_it_loaded_once_and_the_row_is_read_alone_and_in_a_batch(
    projection: ProductProjection,
) -> None:
    for run_id in ("run-uses-001", "run-uses-002"):
        projection.create_run(
            ProductRun(
                run_id=run_id,
                operation="plan",
                configuration_reference="sha256:configuration",
                actor=ADMIN,
                started_at=T0,
                phase="submitted",
            )
        )

    first = projection.record_run_adapter_use(
        "run-uses-001", adapter_name=SAMPLE, adapter_version="1.0.0", sha256_hex="a" * 64, now=T0
    )
    second = projection.record_run_adapter_use(
        "run-uses-001", adapter_name=SAMPLE, adapter_version="1.1.0", sha256_hex="b" * 64, now=T0 + timedelta(hours=1)
    )

    assert (first.adapter_name, first.adapter_version, first.sha256, first.recorded_at) == (
        SAMPLE,
        "1.0.0",
        "a" * 64,
        T0,
    )
    # A second record writes nothing and returns the row of the run.
    assert second == first
    assert projection.read_run_adapter_use("run-uses-001") == first
    assert projection.read_run_adapter_use("run-uses-002") is None
    assert projection.run_adapter_uses(["run-uses-001", "run-uses-002", "run-unknown"]) == {"run-uses-001": first}
    assert projection.run_adapter_uses([]) == {}


def test_a_run_records_its_destination_adapter_version_in_a_row_of_its_own_beside_the_source(
    projection: ProductProjection,
) -> None:
    """Spec 031 T278, decided on 2026-12-08: the role ``destination`` of ``run_adapter_uses``."""
    projection.create_run(
        ProductRun(
            run_id="run-uses-003",
            operation="plan",
            configuration_reference="sha256:configuration",
            actor=ADMIN,
            started_at=T0,
            phase="submitted",
        )
    )
    source = projection.record_run_adapter_use(
        "run-uses-003", adapter_name=SAMPLE, adapter_version="1.0.0", sha256_hex="a" * 64, now=T0
    )

    destination = projection.record_run_adapter_use(
        "run-uses-003",
        adapter_name="target",
        adapter_version="2.0.0",
        sha256_hex="c" * 64,
        role=DESTINATION_ROLE,
        now=T0,
    )
    again = projection.record_run_adapter_use(
        "run-uses-003", adapter_name="target", adapter_version="2.1.0", sha256_hex="d" * 64, role=DESTINATION_ROLE
    )

    assert (destination.role, destination.adapter_name, destination.adapter_version) == (
        DESTINATION_ROLE,
        "target",
        "2.0.0",
    )
    assert again == destination
    assert projection.read_run_adapter_use("run-uses-003", role=DESTINATION_ROLE) == destination
    # The source row and every reader of the source are unchanged.
    assert projection.read_run_adapter_use("run-uses-003") == source
    assert projection.run_adapter_uses(["run-uses-003"]) == {"run-uses-003": source}


def test_the_validation_of_a_run_is_made_only_while_the_expected_version_is_active(
    projection: ProductProjection,
) -> None:
    _install(projection, "1.0.0", "1.1.0")
    first = projection.create_configuration(_configuration(), registered_by=ADMIN)
    projection.add_configuration_version(first.config_id, _configuration("sample-renamed"), registered_by=ADMIN)
    # The install of 1.0.0 again validates the latest version only.
    install_sample(projection, "1.0.0", reason="back to 1.0.0")
    assert _validated_with(projection, first.config_id, 1) == ("1.1.0",)

    with pytest.raises(ConfigurationAdapterChangedError):
        projection.validate_version_for_adapter(first.config_id, 1, expected=_V110)
    assert _validated_with(projection, first.config_id, 1) == ("1.1.0",)

    validation = projection.validate_version_for_adapter(first.config_id, 1, expected=_V100)

    assert validation is not None
    assert validation.valid
    assert _validated_with(projection, first.config_id, 1) == ("1.0.0", "1.1.0")
