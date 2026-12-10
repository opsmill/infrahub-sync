"""A configuration version is validated once with the destination adapter version it runs with (spec 031, T278).

Decided by the product owner on 2026-12-08: the destination gets a row in
``configuration_version_adapters`` with the role ``destination``, as the source does with the role
``source``. The destination adapter is a project that the test writes, installed as a Git install
records it (``tests.adapter_files.destination_adapters``).
"""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any, cast

import pytest

from infrahub_sync.configuration import SyncConfiguration
from infrahub_sync.product_store import ProductProjection
from infrahub_sync.product_store.models import AdapterVersionRef
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore
from tests.adapter_files.destination_adapters import (
    TARGET,
    RegistrationDeclarations,
    declare_destination_role,
    destination_adapter_file,
)
from tests.configuration.validation_configurations import configuration_data
from tests.product_store.sample_adapters import ADMIN, install_adapter_file

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.product_store import ConfigurationVersion

_V100 = AdapterVersionRef(name=TARGET, version="1.0.0")


@pytest.fixture
def projection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ProductProjection:
    declare_destination_role(monkeypatch)
    return ProductProjection(SQLiteRunStore(tmp_path / "records.sqlite3"), FileArtifactStore(tmp_path / "objects"))


def _install(projection: ProductProjection, root: Path, version: str = "1.0.0", **changes: Any) -> None:  # noqa: ANN401
    install_adapter_file(projection, destination_adapter_file(root / version, version=version, **changes))


def _configuration(projection: ProductProjection, **settings: Any) -> ConfigurationVersion:  # noqa: ANN401
    data = configuration_data("to-target")
    data["configuration"]["destination"] = {
        "name": TARGET,
        "settings": {"url": "https://target.example.com", **settings},
    }
    return projection.create_configuration(
        SyncConfiguration.model_validate(data),
        registered_by=ADMIN,
        declarations=cast("Any", RegistrationDeclarations()),
    )


def _rows(tmp_path: Path, config_id: str) -> list[tuple[str, str, str]]:
    with sqlite3.connect(tmp_path / "records.sqlite3") as connection:
        return connection.execute(
            "SELECT role, adapter_name, adapter_version FROM configuration_version_adapters "
            "WHERE config_id = ? ORDER BY role",
            (config_id,),
        ).fetchall()


def test_a_configuration_version_valid_for_the_destination_version_gets_one_destination_row(
    projection: ProductProjection, tmp_path: Path
) -> None:
    _install(projection, tmp_path)
    version = _configuration(projection)
    before = _rows(tmp_path, version.config_id)

    first = projection.validate_version_for_destination(version.config_id, 1, adapter=_V100)
    second = projection.validate_version_for_destination(version.config_id, 1, adapter=_V100)

    assert first.valid
    assert second.findings == ()
    assert _rows(tmp_path, version.config_id) == [*before, ("destination", TARGET, "1.0.0")]
    # The source rows and every reader of them are unchanged.
    stored = projection.lookup_configuration_version(version.config_id, 1).value
    assert stored is not None
    assert all(ref.name != TARGET for ref in stored.validated_with)


def test_a_recorded_pair_is_not_validated_again(projection: ProductProjection, tmp_path: Path) -> None:
    _install(projection, tmp_path)
    version = _configuration(projection)
    projection.validate_version_for_destination(version.config_id, 1, adapter=_V100)

    def refuse(*_arguments: object, **_keywords: object) -> None:
        raise AssertionError

    validation = projection.validate_version_for_destination(
        version.config_id, 1, adapter=_V100, declarations=cast("Any", type("_Refuse", (), {"get": refuse})())
    )

    assert validation.findings == ()


def test_a_setting_that_the_destination_version_does_not_allow_is_an_error_and_writes_no_row(
    projection: ProductProjection, tmp_path: Path
) -> None:
    # Registration validates with the active version of an installed destination (spec 036,
    # FR-010): the configuration is registered with a version that declares `verify_ssl`, and
    # 1.0.0, which does not, is installed after it. Not `branch`: a destination without branches
    # refuses it at registration (FR-012).
    _install(projection, tmp_path, "0.9.0", allowed_settings=("url", "verify_ssl"))
    version = _configuration(projection, verify_ssl=False)
    _install(projection, tmp_path, allowed_settings=("url",))
    before = _rows(tmp_path, version.config_id)

    validation = projection.validate_version_for_destination(version.config_id, 1, adapter=_V100)

    assert not validation.valid
    assert {finding.location for finding in validation.errors} == {"/configuration/destination/settings/verify_ssl"}
    assert _rows(tmp_path, version.config_id) == before


def test_a_configuration_whose_source_and_destination_name_the_same_adapter_is_valid_for_the_destination(
    projection: ProductProjection, tmp_path: Path
) -> None:
    """The declaration of the destination version also answers for the source, which has the same name."""
    _install(projection, tmp_path)
    data = configuration_data("to-target")
    data["configuration"]["source"] = {"name": TARGET, "settings": {"url": "https://source.example.com"}}
    data["configuration"]["destination"] = {"name": TARGET, "settings": {"url": "https://target.example.com"}}
    version = projection.create_configuration(
        SyncConfiguration.model_validate(data),
        registered_by=ADMIN,
        declarations=cast("Any", RegistrationDeclarations()),
    )
    before = _rows(tmp_path, version.config_id)

    validation = projection.validate_version_for_destination(version.config_id, 1, adapter=_V100)

    assert validation.errors == ()
    assert _rows(tmp_path, version.config_id) == sorted([*before, ("destination", TARGET, "1.0.0")])


def test_a_destination_version_that_does_not_state_the_role_destination_is_an_error(
    tmp_path: Path,
) -> None:
    """A test destination installed without `declare_destination_role` states the role `source` only."""
    projection = ProductProjection(
        SQLiteRunStore(tmp_path / "records.sqlite3"), FileArtifactStore(tmp_path / "objects")
    )
    # Registration validates with the active installed destination (spec 036, FR-010), so the
    # configuration is registered with a version that states the role, before 1.0.0 is installed.
    with pytest.MonkeyPatch.context() as patch:
        declare_destination_role(patch)
        _install(projection, tmp_path, "0.9.0")
        version = _configuration(projection)
    _install(projection, tmp_path)

    validation = projection.validate_version_for_destination(version.config_id, 1, adapter=_V100)

    assert [(finding.code, finding.location) for finding in validation.errors] == [
        ("adapter-role-mismatch", "/configuration/destination")
    ]
