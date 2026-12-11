"""The loading step of the destination adapter of a run (spec 031, T280 and T281).

A plan and a sync load the active version of the destination adapter that the configuration names
and record it with the role ``destination`` in ``run_adapter_uses``. An apply, a ``verify`` and a
resume load the version that the plan recorded, also after a newer install. A load with no run
records nothing. The Infrahub adapter is part of the Sync package: its destination loads nothing.

Each test uses a product store on SQLite. The destination adapter is a project that the test
writes (``tests.adapter_files.destination_adapters``), installed as a Git install records it; the
source adapter is the test adapter ``sample``.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from infrahub_sync.adapter_files.loading import (
    AdapterLoadError,
    AdapterLoadSettings,
    AdapterLoadStepError,
    load_destination_adapter,
    load_registered_adapter,
    release_loaded_adapters,
)
from infrahub_sync.configuration import SyncConfiguration, parse_stored_sync_configuration
from infrahub_sync.product_store import ProductProjection, ProductRun
from infrahub_sync.product_store.adapter_installs import EXPIRY_ACTOR
from infrahub_sync.product_store.run_adapter_uses import DESTINATION_ROLE, SOURCE_ROLE
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore
from tests.adapter_files.archives import project_adapter_file
from tests.adapter_files.destination_adapters import (
    TARGET,
    TARGET_MODULE,
    RegistrationDeclarations,
    declare_destination_role,
    destination_adapter_file,
)
from tests.conftest import SAMPLE_ADAPTER_PROJECTS
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    install_adapter_file,
    recover_sample_directory,
    sample_configuration_data,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sync.adapter_files.loading import LoadedAdapter
    from infrahub_sync.product_store import AdapterVersion

RUN_ID = "run-destination-001"
SAMPLE_MODULE = "infrahub_sync_sample"


class Site:
    """One product store, a scratch directory, and the projects of the test destination adapter."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.projection = ProductProjection(
            SQLiteRunStore(root / "records.sqlite3"), FileArtifactStore(root / "objects")
        )
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        self.projects = root / "projects"
        self.installs = 0
        self.settings = AdapterLoadSettings(install=recover_sample_directory)

    def install(self, version: str = "1.0.0", **changes: Any) -> AdapterVersion:  # noqa: ANN401
        """Install a version of a test destination adapter, which makes it active, and return its row."""
        self.installs += 1
        content = destination_adapter_file(self.projects / str(self.installs), version=version, **changes)
        action = install_adapter_file(self.projection, content)
        assert action.version is not None
        return action.version

    def run(self, run_id: str = RUN_ID) -> str:
        """Create an unfinished run, which the rows of `run_adapter_uses` refer to."""
        self.projection.create_run(
            ProductRun(
                run_id=run_id,
                operation="plan",
                configuration_reference="sha256:configuration",
                actor=ADMIN,
                started_at=datetime(2026, 12, 8, 9, 0, tzinfo=UTC),
                phase="submitted",
            )
        )
        return run_id

    def load(self, sync_configuration: SyncConfiguration, *, run_id: str | None = RUN_ID, **changes: Any) -> Any:  # noqa: ANN401
        """Call the loading step of the destination for one sync configuration."""
        arguments: dict[str, Any] = {
            "run_id": run_id,
            "sync_configuration": sync_configuration,
            "scratch": self.scratch,
            "settings": self.settings,
        }
        arguments.update(changes)
        return load_destination_adapter(self.projection, **arguments)


def _sync_configuration(destination: str = TARGET) -> SyncConfiguration:
    data = sample_configuration_data()
    data["configuration"]["destination"]["name"] = destination
    return SyncConfiguration.model_validate(data)


def _module_file(loaded: LoadedAdapter) -> Path:
    return Path(sys.modules[loaded.adapter_class.__module__].__file__ or "")


@pytest.fixture
def site(tmp_path: Path) -> Iterator[Site]:
    """A site, with everything that a test loaded released afterwards."""
    path_before = list(sys.path)
    yield Site(tmp_path.resolve())
    release_loaded_adapters()
    assert sys.path == path_before
    assert not [name for name in sys.modules if name.split(".")[0] in {TARGET_MODULE, SAMPLE_MODULE}]


def _refusal(site: Site, sync_configuration: SyncConfiguration, **changes: Any) -> AdapterLoadError:  # noqa: ANN401
    with pytest.raises(AdapterLoadError) as refused:
        site.load(sync_configuration, **changes)
    return refused.value


# --- The Infrahub adapter of the Sync package ----------------------------------------------------


@pytest.mark.parametrize("recorded", [False, True])
def test_an_infrahub_destination_loads_nothing_and_reads_nothing(site: Site, *, recorded: bool) -> None:
    class _NoStore:
        def __getattr__(self, name: str) -> Any:  # noqa: ANN401
            raise AssertionError(name)

    before = list(sys.path)

    loaded = load_destination_adapter(
        _NoStore(),  # ty: ignore[invalid-argument-type] - any read of the store fails the test
        run_id=RUN_ID,
        sync_configuration=_sync_configuration("infrahub"),
        scratch=site.scratch,
        settings=site.settings,
        recorded=recorded,
    )

    assert loaded is None
    assert sys.path == before
    assert list(site.scratch.iterdir()) == []


# --- A plan loads the active version and records it ----------------------------------------------


def test_a_plan_loads_the_active_destination_version_from_its_directory_and_records_it(site: Site) -> None:
    row = site.install("1.0.0")
    site.run()

    loaded = site.load(_sync_configuration())

    assert (loaded.name, loaded.version, loaded.sha256) == (TARGET, "1.0.0", row.sha256)
    assert (loaded.adapter_class.__name__, loaded.model_base.__name__) == ("TargetAdapter", "TargetModel")
    assert _module_file(loaded).is_relative_to(loaded.directory)
    assert sys.path[-1] == str(loaded.directory)
    used = site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE)
    assert used is not None
    assert (used.role, used.adapter_name, used.adapter_version, used.sha256) == (
        DESTINATION_ROLE,
        TARGET,
        "1.0.0",
        row.sha256,
    )
    assert (used.git_commit, used.lock_sha256) == (row.git_commit, row.lock_sha256)
    # The row of the source is not written by the destination.
    assert site.projection.read_run_adapter_use(RUN_ID, role=SOURCE_ROLE) is None


def test_a_second_call_for_the_run_returns_the_first_result(site: Site) -> None:
    site.install("1.0.0")
    site.run()

    first = site.load(_sync_configuration())
    path_after_first = list(sys.path)

    assert site.load(_sync_configuration()) is first
    assert sys.path == path_after_first


def test_a_load_with_no_run_loads_the_active_version_and_records_nothing(site: Site) -> None:
    """For a check that has no run, such as the scheduled-start check of spec 036."""
    site.install("1.0.0")
    site.run()

    loaded = site.load(_sync_configuration(), run_id=None)

    assert (loaded.name, loaded.version) == (TARGET, "1.0.0")
    assert site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE) is None


def test_a_destination_adapter_with_no_active_version_is_refused_with_adapter_not_installed(site: Site) -> None:
    site.run()

    refused = _refusal(site, _sync_configuration())

    assert (refused.code, refused.adapter_name, refused.adapter_version) == ("adapter-not-installed", TARGET, None)
    assert site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE) is None


def test_a_plan_records_its_destination_version_once_and_refuses_a_run_that_recorded_another(site: Site) -> None:
    site.install("1.0.0")
    site.run()
    site.projection.record_run_adapter_use(
        RUN_ID, adapter_name=TARGET, adapter_version="0.9.0", sha256_hex="d" * 64, role=DESTINATION_ROLE
    )

    refused = _refusal(site, _sync_configuration())

    assert (refused.code, refused.adapter_name, refused.adapter_version) == ("adapter-version-changed", TARGET, "1.0.0")
    assert not [name for name in sys.modules if name.split(".")[0] == TARGET_MODULE]


# --- Apply, verify and resume load the version that the plan recorded ------------------------------


def test_a_saved_plan_stage_loads_the_recorded_version_also_after_a_newer_install(site: Site) -> None:
    planned = site.install("1.0.0")
    site.run()
    site.load(_sync_configuration())
    release_loaded_adapters()
    site.install("1.1.0")

    loaded = site.load(_sync_configuration(), recorded=True)

    assert (loaded.version, loaded.sha256) == ("1.0.0", planned.sha256)
    assert sys.modules[loaded.adapter_class.__module__].VERSION == "1.0.0"
    assert _module_file(loaded).is_relative_to(loaded.directory)
    used = site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE)
    assert used is not None
    assert used.adapter_version == "1.0.0"


def test_a_saved_plan_stage_whose_recorded_version_was_removed_is_refused(site: Site) -> None:
    site.install("1.0.0")
    site.run()
    site.load(_sync_configuration())
    release_loaded_adapters()
    site.install("1.1.0")
    assert site.projection.remove_adapter_version(TARGET, "1.0.0", actor=ADMIN).outcome == "removed"

    refused = _refusal(site, _sync_configuration(), recorded=True)

    assert (refused.code, refused.adapter_name, refused.adapter_version) == ("adapter-version-removed", TARGET, "1.0.0")
    assert not [name for name in sys.modules if name.split(".")[0] == TARGET_MODULE]


def test_a_saved_plan_stage_whose_recorded_version_does_not_run_on_this_sync_is_refused(site: Site) -> None:
    site.install("1.0.0")
    site.run()
    site.load(_sync_configuration())
    release_loaded_adapters()

    refused = _refusal(site, _sync_configuration(), recorded=True, sync_version="4.0.0")

    assert (refused.code, refused.adapter_name, refused.adapter_version) == (
        "adapter-sync-version-unsupported",
        TARGET,
        "1.0.0",
    )


def test_a_saved_plan_stage_with_no_recorded_destination_version_is_refused(site: Site) -> None:
    """A plan of an installed destination always records its version; without the row, a new plan is needed."""
    site.install("1.0.0")
    site.run()

    refused = _refusal(site, _sync_configuration(), recorded=True)

    assert (refused.code, refused.adapter_name, refused.adapter_version) == ("adapter-version-changed", TARGET, None)
    assert site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE) is None


def test_a_saved_plan_stage_whose_recorded_row_names_another_adapter_is_refused(site: Site) -> None:
    site.install("1.0.0")
    site.run()
    site.projection.record_run_adapter_use(
        RUN_ID, adapter_name="other", adapter_version="1.0.0", sha256_hex="e" * 64, role=DESTINATION_ROLE
    )

    refused = _refusal(site, _sync_configuration(), recorded=True)

    assert (refused.code, refused.adapter_name) == ("adapter-version-changed", TARGET)


def test_a_saved_plan_stage_needs_a_run(site: Site) -> None:
    with pytest.raises(ValueError, match="run"):
        site.load(_sync_configuration(), run_id=None, recorded=True)


# --- A source and a destination outside Sync in one process ---------------------------------------


def _sample_configuration_with_destination(site: Site, destination: str) -> tuple[SyncConfiguration, Any]:
    """Install the test source adapter `sample`, register its configuration, and return the sync configuration and version."""
    install_adapter_file(site.projection, project_adapter_file(SAMPLE_ADAPTER_PROJECTS / "1.0.0"))
    version = site.projection.create_configuration(
        SyncConfiguration.model_validate(sample_configuration_data()), registered_by=ADMIN
    )
    sync_configuration = parse_stored_sync_configuration(version.declared_content).sync_configuration
    data = sync_configuration.model_dump(mode="json", exclude_none=True)
    data["configuration"]["destination"]["name"] = destination
    return SyncConfiguration.model_validate(data), version


def _load_source(site: Site, version: Any, sync_configuration: SyncConfiguration) -> LoadedAdapter:  # noqa: ANN401
    loaded = load_registered_adapter(
        site.projection,
        run_id=RUN_ID,
        config_id=version.config_id,
        registry_version=version.registry_version,
        sync_configuration=sync_configuration,
        scratch=site.scratch,
        settings=site.settings,
    )
    assert loaded is not None
    return loaded


def test_a_source_and_a_destination_outside_sync_load_in_one_process_each_from_its_own_directory(site: Site) -> None:
    site.run()
    sync_configuration, version = _sample_configuration_with_destination(site, TARGET)
    site.install("1.0.0")
    before = list(sys.path)

    source = _load_source(site, version, sync_configuration)
    destination = site.load(sync_configuration)

    assert source.directory != destination.directory
    assert _module_file(source).is_relative_to(source.directory)
    assert _module_file(destination).is_relative_to(destination.directory)
    assert not _module_file(destination).is_relative_to(source.directory)
    # Both directories are appended after every entry of Sync, in the order of the loads.
    assert sys.path == [*before, str(source.directory), str(destination.directory)]
    rows = {role: site.projection.read_run_adapter_use(RUN_ID, role=role) for role in (SOURCE_ROLE, DESTINATION_ROLE)}
    assert {role: (row.adapter_name if row else None) for role, row in rows.items()} == {
        SOURCE_ROLE: SAMPLE,
        DESTINATION_ROLE: TARGET,
    }
    release_loaded_adapters()
    assert sys.path == before
    assert not [name for name in sys.modules if name.split(".")[0] in {TARGET_MODULE, SAMPLE_MODULE}]


def test_one_adapter_that_is_both_the_source_and_the_destination_loads_once(site: Site) -> None:
    site.run()
    sync_configuration, version = _sample_configuration_with_destination(site, SAMPLE)

    source = _load_source(site, version, sync_configuration)
    destination = site.load(sync_configuration)

    assert destination.directory == source.directory
    assert destination.adapter_class is source.adapter_class
    destination_row = site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE)
    assert destination_row is not None
    assert (destination_row.adapter_name, destination_row.adapter_version) == (SAMPLE, "1.0.0")


def test_a_destination_whose_top_level_module_clashes_with_the_source_never_gets_the_source_class(
    site: Site,
) -> None:
    """Two adapters with the same top-level package: the second import finds the first module.

    The loading step checks that the module of each class is below the directory of its own
    version, so the destination fails with no cause code (FR-030f) instead of writing with the
    source class.
    """
    site.run()
    sync_configuration, version = _sample_configuration_with_destination(site, TARGET)
    site.install("1.0.0", module=SAMPLE_MODULE)
    source = _load_source(site, version, sync_configuration)

    with pytest.raises(AdapterLoadStepError) as failed:
        site.load(sync_configuration)

    assert not isinstance(failed.value, AdapterLoadError)
    assert failed.value.error_type == "AdapterEntryOutsideDirectoryError"
    assert sys.modules[source.adapter_class.__module__].__name__.startswith(SAMPLE_MODULE)


# --- The configuration version is validated with the destination version (T278, decided 2026-12-08) ---


def _registered(site: Site, **settings: Any) -> tuple[SyncConfiguration, Any]:  # noqa: ANN401
    """Register a configuration whose destination is the test adapter, and return its sync configuration and version."""
    install_adapter_file(site.projection, project_adapter_file(SAMPLE_ADAPTER_PROJECTS / "1.0.0"))
    data = sample_configuration_data("to-target")
    data["configuration"]["destination"] = {
        "name": TARGET,
        "settings": {"url": "https://target.example.com", **settings},
    }
    version = site.projection.create_configuration(
        SyncConfiguration.model_validate(data),
        registered_by=ADMIN,
        declarations=cast("Any", RegistrationDeclarations()),
    )
    return parse_stored_sync_configuration(version.declared_content).sync_configuration, version


def test_a_plan_validates_its_configuration_version_with_the_destination_version_once(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    declare_destination_role(monkeypatch)
    site.install("1.0.0")
    sync_configuration, version = _registered(site)
    site.run()
    validated: list[object] = []
    validate = site.projection.validate_version_for_destination

    def counted(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        result = validate(*arguments, **keywords)
        validated.append(result)
        return result

    monkeypatch.setattr(site.projection, "validate_version_for_destination", counted)

    loaded = site.load(sync_configuration, config_id=version.config_id, registry_version=version.registry_version)

    assert loaded.version == "1.0.0"
    assert len(validated) == 1
    # A saved-plan stage loads the version that the plan validated and validates nothing.
    release_loaded_adapters()
    site.load(sync_configuration, recorded=True, config_id=version.config_id, registry_version=version.registry_version)
    assert len(validated) == 1


def test_a_plan_whose_configuration_version_is_not_valid_for_the_destination_version_is_refused(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    declare_destination_role(monkeypatch)
    # Registration validates with the active version of an installed destination (spec 036,
    # FR-010), so the configuration is registered with a version that declares `verify_ssl`, and
    # 1.0.0, which does not, is installed after it. Not `branch`: a destination without branches
    # refuses it at registration (FR-012).
    site.install("0.9.0", allowed_settings=("url", "verify_ssl"))
    sync_configuration, version = _registered(site, verify_ssl=False)
    site.install("1.0.0", allowed_settings=("url",))
    site.run()

    refused = _refusal(site, sync_configuration, config_id=version.config_id, registry_version=version.registry_version)

    assert (refused.code, refused.adapter_name, refused.adapter_version, refused.role) == (
        "adapter-version-not-validated",
        TARGET,
        "1.0.0",
        DESTINATION_ROLE,
    )
    assert refused.findings == (("undeclared-setting", "/configuration/destination/settings/verify_ssl"),)
    assert site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE) is None
    assert not [name for name in sys.modules if name.split(".")[0] == TARGET_MODULE]


def test_a_saved_plan_stage_whose_recorded_checksum_differs_from_the_version_is_refused(site: Site) -> None:
    row = site.install("1.0.0")
    site.run()
    site.projection.record_run_adapter_use(
        RUN_ID, adapter_name=TARGET, adapter_version="1.0.0", sha256_hex="f" * 64, role=DESTINATION_ROLE
    )
    assert row.sha256 != "f" * 64

    refused = _refusal(site, _sync_configuration(), recorded=True)

    assert (refused.code, refused.adapter_name, refused.adapter_version) == (
        "adapter-checksum-mismatch",
        TARGET,
        "1.0.0",
    )


# --- A destination version that the expiry task removed (the behaviour of the source row) -----------


def _withdrawn_plan_with_an_expired_destination(site: Site) -> None:
    """Plan with 1.0.0, withdraw the plan, then install 1.1.0: the expiry task removes 1.0.0."""
    site.install("1.0.0")
    site.run()
    site.load(_sync_configuration())
    release_loaded_adapters()
    site.projection.finish_run(RUN_ID, phase="cancelled", outcome="cancelled", summary={}, results={})
    site.install("1.1.0")
    expired = site.projection.read_adapter_version(TARGET, "1.0.0")
    assert expired is not None
    assert (expired.state, expired.removed_by) == ("removed", EXPIRY_ACTOR)


def test_a_verify_of_a_withdrawn_plan_loads_a_destination_version_that_the_expiry_task_removed(site: Site) -> None:
    """As the Sync API admits that verify, the worker loads the directory that it still holds."""
    _withdrawn_plan_with_an_expired_destination(site)

    loaded = site.load(_sync_configuration(), recorded=True)

    assert loaded.version == "1.0.0"
    assert sys.modules[loaded.adapter_class.__module__].VERSION == "1.0.0"


def test_an_expired_destination_version_whose_directory_is_gone_is_refused_with_adapter_version_removed(
    site: Site,
) -> None:
    """The stored source went with the expiry, so a worker that no longer holds the directory cannot install it."""
    _withdrawn_plan_with_an_expired_destination(site)
    # The installed directory is read-only; moving it away stands for a worker that never held it.
    (site.scratch / "installed" / TARGET / "1.0.0").rename(site.root / "gone")

    refused = _refusal(site, _sync_configuration(), recorded=True)

    assert (refused.code, refused.adapter_name, refused.adapter_version) == ("adapter-version-removed", TARGET, "1.0.0")
