"""A run loads the installed adapter version of its configuration (spec 031, research R10; T045, T046).

The product store, the loading step, the engine and the test adapter `sample` are the product's
own. The worker installs the directory of each version from its built file, in place of the install
from the stored source and the package index (`sample_installer`, T241). Only the Infrahub client and the schema read are stand-ins, so no test
reaches a network. The tests that end in a failure record run the whole service flow against a
throwaway Prefect backend.
"""

from __future__ import annotations

import errno
import json
import logging
import shutil
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, cast, get_args
from uuid import NAMESPACE_URL, uuid5

import pytest

pytest.importorskip("prefect")

from prefect.testing.utilities import prefect_test_harness

from infrahub_sync import DiffSyncMixin
from infrahub_sync.adapter_files import loading as loading_module
from infrahub_sync.adapter_files.declaration import AdapterDeclarationError
from infrahub_sync.adapter_files.loading import (
    AdapterLoadCause,
    AdapterLoadError,
    release_loaded_adapters,
)
from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.plan.ownership import WriteDispatchTracker
from infrahub_sync.plugin_loader import PluginLoader, PluginLoadError
from infrahub_sync.product_store import (
    ConfigurationVersion,
    LookupResult,
    PrefectExecutionLink,
    ProductRun,
    local_product_projection,
)
from infrahub_sync.product_store import adapter_versions as adapter_versions_module
from infrahub_sync.product_store.adapter_sources_stored import pack_source
from infrahub_sync.product_store.adapter_versions import declarations_of_configuration
from infrahub_sync.runtime_schema import worker as worker_module
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service import worker_install as service_worker_install
from infrahub_sync.service.flow import service_sync_run
from infrahub_sync.service.models import run_adapter_resource
from infrahub_sync.service.scratch import StageScratch
from infrahub_sync.utils import get_potenda_from_instance
from tests.adapter_files.archives import project_adapter_file
from tests.configuration.validation_packages import credential_package_data, name_source_adapter
from tests.conftest import SAMPLE_ADAPTER_PROJECTS
from tests.declaration_sources import PROJECT_ADAPTER_NAMES
from tests.helpers.stored_credentials import create_stored_credential_names
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    expire_versions,
    install_adapter_file,
    sample_installer,
    sample_package_data,
)
from tests.runtime_schema.test_registered_execution import MAPPING, SNAPSHOT, _InfrahubClient
from tests.service.execution_fixtures import append_execution

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection

_WORKER_ID = "8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0"
_SETTING_VALUE = "a-setting-value-that-no-record-holds"
_SAMPLE_MODULE = "infrahub_sync_sample"
_DESTINATION_CREDENTIAL = "infrahub-token"
_DESTINATION_MARKER = "released-value-0001"
_NO_LOADER = "the plugin loader was asked for a class of a registered run"
_NO_LOAD = "a stage that reads no source asked for the adapter file"
_CAUSES: tuple[str, ...] = get_args(AdapterLoadCause)
# One record that the destination does not have, and one whose description differs.
_RECORDS = {
    "extras.tags": [
        {"id": 1, "name": "blue", "description": "cool"},
        {"id": 2, "name": "green", "description": "fresh"},
    ]
}


class _CountedCredentials:
    """Stand in for the stored credential values of a stage: count the requests of every stage."""

    requests = 0

    def __init__(self, run_id: str = "", flow_run_id: str = "") -> None:
        self.run_id = run_id
        self.flow_run_id = flow_run_id

    def values(self) -> dict[str, dict[str, str]]:  # noqa: PLR6301 - the method of the stand-in
        _CountedCredentials.requests += 1
        return {"source": {"token": "released-source-value-0001"}, "destination": {"token": _DESTINATION_MARKER}}


class Site:
    """One product store with the test adapter, a configuration and the runs of a test."""

    def __init__(self, root: Path, files: dict[str, Path]) -> None:
        self.root = root
        self.files = files
        self.projection = local_product_projection(root / "store")
        self.records = root / "records.json"
        self.records.write_text(json.dumps(_RECORDS), encoding="utf-8")
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        create_stored_credential_names(self.projection, _DESTINATION_CREDENTIAL)

    def register(self, *versions: str) -> None:
        """Install adapter files of the test adapter, in this order: the last one is the active version."""
        for version in versions:
            install_adapter_file(self.projection, self.files[version])

    def package(self, name: str = "sample-prod", **settings: Any) -> ConfigurationPackage:  # noqa: ANN401
        """Return a package whose source is the test adapter and reads the records file of the site."""
        data = sample_package_data(name, **settings)
        data["configuration"]["source"]["settings"]["records_path"] = str(self.records)
        data["configuration"]["schema_mapping"] = MAPPING
        data["configuration"]["destination"]["credential"] = _DESTINATION_CREDENTIAL
        return ConfigurationPackage.model_validate(data)

    def configuration(self, name: str = "sample-prod", **settings: Any) -> ConfigurationVersion:  # noqa: ANN401
        """Register a configuration whose source names the test adapter."""
        return self.projection.create_configuration(self.package(name, **settings), registered_by=ADMIN)

    def run(self, version: ConfigurationVersion, run_id: str, *, operation: str = "plan") -> str:
        """Create a run of one configuration version with a claimed execution, and return its flow run identifier."""
        self.projection.create_run(
            ProductRun(
                run_id=run_id,
                operation=cast("Any", operation),
                configuration_reference=f"{version.config_id}@{version.registry_version}",
                config_id=version.config_id,
                registry_version=version.registry_version,
                package_checksum=version.package_checksum,
                actor=ADMIN,
                started_at=datetime.now(timezone.utc),
                phase="accepted",
                summary={"sync_name": "sample-prod"},
            )
        )
        flow_run_id = str(uuid5(NAMESPACE_URL, run_id))
        append_execution(
            self.projection, run_id, PrefectExecutionLink(flow_run_id=flow_run_id, purpose="plan", attempt=1)
        )
        assert self.projection.claim_execution(run_id, flow_run_id, worker_id=_WORKER_ID)
        return flow_run_id

    def context(self, version: ConfigurationVersion, run_id: str, stage: str, **arguments: Any) -> Any:  # noqa: ANN401
        """Resolve the runtime of one stage as the worker does, and return the instance."""
        _, instance, _ = service_flow._worker_execution_context(
            run_id,
            (version.config_id, version.registry_version, version.package_checksum),
            projection=self.projection,
            run_branch=None,
            stage=stage,
            scratch=self.scratch,
            credentials=cast("Any", _CountedCredentials()),
            **arguments,
        )
        return instance

    def failure(self, run_id: str, stage: str = "plan") -> dict[str, Any]:
        """Return the failure record of one stage of a run."""
        stored = self.projection.lookup_run(run_id).value
        assert stored is not None
        return stored.results[f"{stage}_failure"]

    def sides(self, run_id: str) -> tuple[Any, Any]:
        """Return what the execution of the run recorded for the read of each side."""
        stored = self.projection.lookup_run(run_id).value
        assert stored is not None
        (execution,) = stored.prefect_executions
        return execution.source_read, execution.destination_read


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample_adapter_files: dict[str, Path]) -> Iterator[Site]:
    """A site whose worker recovers each version from its built file and reads a stand-in destination."""
    monkeypatch.setattr(service_flow, "_ADAPTER_CACHE_DIRECTORY", tmp_path / "adapter-cache")
    monkeypatch.setattr(service_worker_install, "stored_source_installer", sample_installer)
    monkeypatch.setattr("infrahub_sync.adapters.infrahub.InfrahubClientSync", _InfrahubClient)
    monkeypatch.setattr(worker_module, "read_destination_schema_snapshot", lambda *_args, **_kwargs: SNAPSHOT)
    monkeypatch.setenv("INFRAHUB_SYNC_CACHE_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(service_flow, "_RunCredentials", _CountedCredentials)
    _CountedCredentials.requests = 0
    path_before = list(sys.path)
    yield Site(tmp_path.resolve(), sample_adapter_files)
    release_loaded_adapters()
    assert sys.path == path_before


@pytest.fixture(scope="module")
def prefect_harness(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Run flows against a throwaway Prefect backend, with Prefect's files in a temporary home."""
    home = tmp_path_factory.mktemp("prefect-home")
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setenv("PREFECT_HOME", str(home))
        patcher.setenv("PREFECT_LOCAL_STORAGE_PATH", str(home / "storage"))
        with prefect_test_harness():
            yield


def _flow(site: Site, monkeypatch: pytest.MonkeyPatch, version: ConfigurationVersion, run_id: str) -> Any:  # noqa: ANN401
    """Run the service flow of a plan of one run, and return its final state."""
    flow_run_id = site.run(version, run_id)
    monkeypatch.setattr(service_flow, "_runtime", lambda: site.projection)
    monkeypatch.setattr(
        service_flow, "_claim_current_execution", lambda _projection, _run_id: (flow_run_id, _WORKER_ID)
    )
    monkeypatch.setattr(service_flow, "create_markdown_artifact", lambda **_kwargs: None)
    return service_sync_run(  # ty: ignore[no-matching-overload] - TODO: ty cannot select prefect's ParamSpec return_state overload
        run_id, "plan", version.config_id, version.registry_version, version.package_checksum, return_state=True
    )


# --- A plan loads the file and records it -------------------------------------------------------


@pytest.mark.usefixtures("prefect_harness")
def test_a_plan_loads_the_adapter_file_reads_the_source_with_it_and_records_the_adapter_version(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.register("1.0.0")
    version = site.configuration()
    row = site.projection.read_adapter_version(SAMPLE, "1.0.0")
    assert row is not None

    state = _flow(site, monkeypatch, version, "run-plan-loads")

    assert state.is_completed(), state.message
    assert _CountedCredentials.requests == 1
    stored = site.projection.lookup_run("run-plan-loads").value
    assert stored is not None
    # The two records of the JSON file were read by the adapter of the file.
    assert stored.summary["by_action"] == {"create": 1, "update": 1}, stored.summary
    used = site.projection.read_run_adapter_use("run-plan-loads")
    assert used is not None
    assert (used.adapter_name, used.adapter_version, used.sha256) == (SAMPLE, "1.0.0", row.sha256)
    # FR-023, T245: the commit SHA and the SHA-256 of the lock of the version that the run loaded.
    assert (used.git_commit, used.lock_sha256) == (row.git_commit, row.lock_sha256)
    assert used.git_commit is not None
    assert used.lock_sha256 is not None
    shown = run_adapter_resource(used)
    assert (shown.commit, shown.lock_sha256) == (row.git_commit, row.lock_sha256)
    # The stage released what it loaded: nothing of the adapter stays in the process.
    assert not [name for name in sys.modules if name.split(".")[0] == _SAMPLE_MODULE]


def test_registered_source_constructor_excludes_destination_credential(site: Site) -> None:
    site.register("1.0.0")
    version = site.configuration()
    run_id = "run-constructor-isolation"
    site.run(version, run_id)
    instance = site.context(version, run_id, "plan")

    engine = get_potenda_from_instance(instance, run_id=run_id, base_directory=site.scratch)

    # The destination still needs its own credential during plan. Compare only marker booleans.
    assert isinstance(engine.destination, DiffSyncMixin)
    assert isinstance(engine.source, DiffSyncMixin)
    destination_received = (engine.destination.config.destination.settings or {}).get("token") == _DESTINATION_MARKER
    assert destination_received
    source_destination = getattr(engine.source.config, "destination", None)
    destination_settings = getattr(source_destination, "settings", None) or {}
    source_received = _DESTINATION_MARKER in destination_settings.values()
    assert not source_received, "destination credential reached the source constructor"


@pytest.mark.parametrize(
    "setting",
    ["INFRAHUB_SYNC_DATABASE_URL", "AWS_SECRET_ACCESS_KEY", "PREFECT_API_AUTH_STRING", "INFRAHUB_SYNC_WORKER_TOKEN"],
)
@pytest.mark.xfail(
    strict=True,
    raises=pytest.RaisesExc(AssertionError, match="deployment credential reached the adapter import"),
    reason="Worker isolation review (high): registered adapter imports inherit the worker environment",
)
def test_registered_source_import_excludes_deployment_credential(
    site: Site, monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    # Observe only the presence of the selected name at import time, before the constructor runs.
    project = site.root / "sample"
    shutil.copytree(SAMPLE_ADAPTER_PROJECTS / "1.0.0", project)
    module = project / _SAMPLE_MODULE / "adapter.py"
    with module.open("a", encoding="utf-8") as stream:
        stream.write(f"\nimport os\nSampleAdapter.worker_setting_present = {setting!r} in os.environ\n")
    install_adapter_file(site.projection, project_adapter_file(project))
    version = site.configuration()
    run_id = "run-environment-isolation"
    site.run(version, run_id)
    monkeypatch.setenv(setting, "synthetic-worker-setting")

    instance = site.context(version, run_id, "plan")

    present = instance._runtime_models.source.adapter_class.worker_setting_present
    assert present is False, "deployment credential reached the adapter import"


def test_the_classes_of_a_registered_run_come_from_the_file_and_from_the_sync_package_by_name(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No plugin loader and no entry point resolves a class of a registered run (T046)."""
    site.register("1.0.0")
    version = site.configuration()
    site.run(version, "run-classes")

    def refuse(*_arguments: object, **_keywords: object) -> None:
        raise PluginLoadError(_NO_LOADER)

    monkeypatch.setattr(PluginLoader, "resolve", refuse)

    instance = site.context(version, "run-classes", "plan")

    models = instance._runtime_models
    directory = sys.path[-1]
    assert site.scratch.as_posix() in directory
    assert (sys.modules[models.source.adapter_class.__module__].__file__ or "").startswith(directory)
    assert models.source.adapter_class.__name__ == "SampleAdapter"
    assert (models.destination.adapter_class.__module__, models.destination.adapter_class.__name__) == (
        "infrahub_sync.adapters.infrahub",
        "InfrahubAdapter",
    )


def test_a_sync_loads_at_its_first_context_before_its_write_lock_and_records_one_row(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.register("1.0.0")
    version = site.configuration()
    flow_run_id = site.run(version, "run-sync-loads", operation="sync")
    seen: dict[str, Any] = {}

    class _GuardReachedError(Exception):
        pass

    @contextmanager
    def guard(_configuration_id: str, run_id: str) -> Iterator[None]:
        seen["use"] = site.projection.read_run_adapter_use(run_id)
        seen["modules"] = [name for name in sys.modules if name.split(".")[0] == _SAMPLE_MODULE]
        seen["path"] = sys.path[-1]
        raise _GuardReachedError
        yield  # pylint: disable=unreachable

    monkeypatch.setattr(service_flow, "_configuration_write_guard", guard)

    with pytest.raises(_GuardReachedError):
        service_flow._execute_stage(
            "run-sync-loads",
            "sync",
            version.config_id,
            version.registry_version,
            version.package_checksum,
            None,
            None,
            confirm_writes=True,
            secrets=[],
            projection=site.projection,
            tracker=WriteDispatchTracker(),
            scratch=StageScratch(stage="sync", root=site.scratch),
            flow_run_id=flow_run_id,
        )

    # When the write lock was asked for, the file was loaded and the row was written.
    assert seen["use"] is not None
    assert seen["use"].adapter_version == "1.0.0"
    assert seen["modules"]
    assert site.scratch.as_posix() in seen["path"]
    # The second context of a sync, under the lock, gets the first result: one directory, one row.
    first = seen["use"].recorded_at
    instance = site.context(version, "run-sync-loads", "sync")
    assert instance._runtime_models.source.adapter_class.__name__ == "SampleAdapter"
    again_row = site.projection.read_adapter_version(SAMPLE, "1.0.0")
    assert again_row is not None
    # T229: `<name>/<version>/<sha256 of the stored source>` below the directory of installed versions.
    installed = site.scratch / "installed" / SAMPLE / "1.0.0"
    assert [entry.name for entry in installed.iterdir() if entry.is_dir()] == [again_row.sha256]
    again = site.projection.read_run_adapter_use("run-sync-loads")
    assert again is not None
    assert again.recorded_at == first


@pytest.mark.parametrize("stage", ["apply", "resume", "verify"])
def test_a_stage_that_reads_no_source_loads_no_adapter_file(
    site: Site, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    site.register("1.0.0")
    version = site.configuration()
    site.run(version, "run-no-source")

    def loaded(*_arguments: object, **_keywords: object) -> None:
        raise AssertionError(_NO_LOAD)

    monkeypatch.setattr(service_flow, "load_registered_adapter", loaded)
    path_before = list(sys.path)

    site.context(version, "run-no-source", stage)

    assert sys.path == path_before
    assert site.projection.read_run_adapter_use("run-no-source") is None
    assert list(site.scratch.iterdir()) == []


def test_a_later_stage_of_a_registered_run_imports_the_destination_class_by_name(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.register("1.0.0")
    version = site.configuration()
    site.run(version, "run-apply-registered")
    site.context(version, "run-apply-registered", "plan")
    release_loaded_adapters()

    def refuse(*_arguments: object, **_keywords: object) -> None:
        raise PluginLoadError(_NO_LOADER)

    monkeypatch.setattr(PluginLoader, "resolve", refuse)

    instance = site.context(version, "run-apply-registered", "apply")

    assert instance._runtime_models.source is None
    assert instance._runtime_models.destination.adapter_class.__name__ == "InfrahubAdapter"


@pytest.mark.parametrize("name", PROJECT_ADAPTER_NAMES)
def test_a_source_whose_adapter_has_no_active_version_is_refused_before_any_class_is_resolved(
    site: Site, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The Sync package holds no source adapter: no fallback, and no stored credential is requested (T073, T135)."""
    site.register("1.0.0")
    data = credential_package_data(f"{name}-prod")
    for block in ("source", "destination"):
        del data["configuration"][block]["credential"]
    name_source_adapter(data, name)
    data["configuration"]["schema_mapping"] = MAPPING
    version = site.projection.create_configuration(ConfigurationPackage.model_validate(data), registered_by=ADMIN)
    site.run(version, "run-netbox-no-row")
    resolved: list[str] = []

    def record(*arguments: object, **_keywords: object) -> None:
        resolved.append(str(arguments))

    monkeypatch.setattr(PluginLoader, "resolve", record)
    monkeypatch.setattr(worker_module, "_source_classes_of_sync", record)

    with pytest.raises(AdapterLoadError) as refused:
        site.context(version, "run-netbox-no-row", "plan")

    assert (refused.value.code, refused.value.adapter_name, refused.value.adapter_version) == (
        "adapter-not-installed",
        name,
        None,
    )
    assert resolved == []
    assert site.projection.read_run_adapter_use("run-netbox-no-row") is None


@pytest.mark.parametrize("stage", ["apply", "resume", "verify"])
def test_a_stage_that_reads_no_source_refuses_an_unreadable_declaration_with_its_cause_code(
    site: Site, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    """FR-030e: the declaration of the run cannot be read, so the stage is refused before any credential request."""
    site.register("1.0.0")
    version = site.configuration()
    site.run(version, "run-unreadable")
    site.context(version, "run-unreadable", "plan")
    _CountedCredentials.requests = 0

    def unreadable(_version: object) -> None:
        message = "declaration field 'entry' is invalid: unreadable-field-marker"
        raise AdapterDeclarationError("adapter-declaration-invalid", message, field="entry")  # noqa: EM101 - the code, not the message.

    monkeypatch.setattr(adapter_versions_module, "declaration_of", unreadable)

    with pytest.raises(AdapterLoadError) as refused:
        site.context(version, "run-unreadable", stage)

    assert (refused.value.code, refused.value.adapter_name, refused.value.adapter_version) == (
        "adapter-declaration-unreadable",
        SAMPLE,
        "1.0.0",
    )
    assert "unreadable-field-marker" not in str(refused.value)
    assert _CountedCredentials.requests == 0


# --- The declaration follows the run (research R12) ---------------------------------------------


def test_the_declaration_of_a_run_is_the_one_of_the_adapter_version_that_the_run_recorded(site: Site) -> None:
    site.register("1.0.0")
    version = site.configuration(encoding="utf-8")
    flow_run_id = site.run(version, "run-declaration")
    site.context(version, "run-declaration", "plan")
    # An install makes 1.1.0 the active version after the run loaded 1.0.0.
    site.register("1.1.0")

    of_run = declarations_of_configuration(site.projection, SAMPLE, run_id="run-declaration")
    of_configuration = declarations_of_configuration(site.projection, SAMPLE)
    of_another_run = declarations_of_configuration(site.projection, SAMPLE, run_id="run-other")

    assert cast("Any", of_run.get(SAMPLE)).allowed_settings == ("records_path", "encoding")
    assert cast("Any", of_configuration.get(SAMPLE)).allowed_settings == ("records_path",)
    assert cast("Any", of_another_run.get(SAMPLE)).allowed_settings == ("records_path",)
    # A removed adapter version still gives the declaration of the run that loaded it.
    # The run uses 1.0.0, so the expiry task keeps its stored source until the run is finished (FR-096).
    assert expire_versions(site.projection, SAMPLE, keep="1.1.0") == ()
    # The plan of the run is interrupted: a plan is planned again, never resumed, so the run is finished.
    assert site.projection.interrupt_execution("run-declaration", flow_run_id, terminal_at=datetime.now(timezone.utc))
    (removed,) = expire_versions(site.projection, SAMPLE, keep="1.1.0")
    assert removed.version.adapter_version == "1.0.0"
    kept = declarations_of_configuration(site.projection, SAMPLE, run_id="run-declaration")
    assert cast("Any", kept.get(SAMPLE)).allowed_settings == ("records_path", "encoding")


# --- A run that cannot load its adapter ---------------------------------------------------------


def _refused(site: Site, run_id: str, code: str, version: str | None = "1.0.0") -> dict[str, Any]:
    """Check what every refusal records, and return the failure record."""
    failure = site.failure(run_id)
    assert failure["failure_type"] == "adapter_unavailable"
    assert failure["reason"] == code
    assert failure["adapter"]["version"] == version
    assert failure["system"] == {"role": "source", "adapter": failure["adapter"]["name"]}
    assert failure["cause"]
    assert failure["next_action"]
    # No read of either side began: both sides are as the start of the stage recorded them.
    assert site.sides(run_id) == ({"state": "waiting"}, {"state": "waiting"})
    # The run asked for no stored credential value (FR-027).
    assert _CountedCredentials.requests == 0
    assert not [name for name in sys.modules if name.split(".")[0] == _SAMPLE_MODULE]
    return failure


@pytest.mark.usefixtures("prefect_harness")
def test_a_run_of_a_removed_adapter_version_fails_before_any_read(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    """The file was removed between the read of the active version and the read of its row: the row says so."""
    site.register("1.0.0")
    version = site.configuration()
    row = site.projection.read_adapter_version(SAMPLE, "1.0.0")
    assert row is not None
    removed = row.model_copy(update={"state": "removed"})
    monkeypatch.setattr(site.projection, "read_adapter_version", lambda *_arguments: removed)

    state = _flow(site, monkeypatch, version, "run-removed")

    assert state.is_failed()
    failure = _refused(site, "run-removed", "adapter-version-removed")
    assert failure["adapter"] == {"name": SAMPLE, "version": "1.0.0"}
    assert site.projection.read_run_adapter_use("run-removed") is None


@pytest.mark.usefixtures("prefect_harness")
def test_a_run_validates_a_configuration_version_that_has_no_validation_row_and_records_a_pass(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.register("1.0.0", "1.1.0")
    version = site.configuration()
    # The install of 1.0.0 again validates the latest version only: version 1 has no validation with 1.0.0.
    site.projection.add_configuration_version(version.config_id, site.package("sample-renamed"), registered_by=ADMIN)
    site.register("1.0.0")

    state = _flow(site, monkeypatch, version, "run-validates")

    assert state.is_completed(), state.message
    stored = site.projection.lookup_configuration_version(version.config_id, 1).value
    assert stored is not None
    assert [ref.version for ref in stored.validated_with] == ["1.0.0", "1.1.0"]
    used = site.projection.read_run_adapter_use("run-validates")
    assert used is not None
    assert used.adapter_version == "1.0.0"


@pytest.mark.usefixtures("prefect_harness")
def test_a_run_whose_validation_has_an_error_finding_is_refused_with_codes_and_locations_and_no_message(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.register("1.0.0")
    version = site.configuration(encoding=_SETTING_VALUE)
    # 1.1.0 becomes active with a warning: version 1 is not valid with it.
    site.register("1.1.0")

    state = _flow(site, monkeypatch, version, "run-not-valid")

    assert state.is_failed()
    failure = _refused(site, "run-not-valid", "adapter-version-not-validated", "1.1.0")
    assert failure["findings"]
    for finding in failure["findings"]:
        assert sorted(finding) == ["code", "location"]
        assert finding["location"].startswith("/configuration/source")
    stored = site.projection.lookup_run("run-not-valid").value
    assert stored is not None
    recorded = json.dumps(stored.model_dump(mode="json"))
    assert _SETTING_VALUE not in recorded
    assert _SETTING_VALUE not in str(state.message)
    validated = site.projection.lookup_configuration_version(version.config_id, 1).value
    assert validated is not None
    assert [ref.version for ref in validated.validated_with] == ["1.0.0"]


@pytest.mark.usefixtures("prefect_harness")
def test_a_stored_source_that_differs_from_its_version_fails_the_run_before_any_read(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker checks the SHA-256 of the stored source before it installs the version (T241; decision of T230)."""
    site.register("1.0.0")
    version = site.configuration()
    other = pack_source({"another-file.txt": b"not the source of the version\n"})
    monkeypatch.setattr(site.projection, "read_stored_source", lambda *_arguments: other)

    state = _flow(site, monkeypatch, version, "run-changed-directory")

    assert state.is_failed()
    _refused(site, "run-changed-directory", "adapter-checksum-mismatch")
    assert site.projection.read_run_adapter_use("run-changed-directory") is None


@pytest.mark.usefixtures("prefect_harness")
@pytest.mark.parametrize("code", _CAUSES)
def test_each_cause_gives_a_failure_record_with_its_code_and_the_adapter_and_no_read(
    site: Site, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    """The conditions of each cause are tested in `tests/adapter_files/test_loading.py`; this is the record."""
    site.register("1.0.0")
    version = site.configuration()
    findings = (("unknown-setting", "/configuration/source/settings/encoding"),)

    def refuse(*_arguments: object, **_keywords: object) -> None:
        raise AdapterLoadError(
            cast("Any", code),
            adapter_name=SAMPLE,
            adapter_version="1.0.0",
            findings=findings if code == "adapter-version-not-validated" else (),
            error_type="ImportError" if code == "adapter-load-failed" else None,
        )

    monkeypatch.setattr(service_flow, "load_registered_adapter", refuse)
    run_id = f"run-{code}"

    state = _flow(site, monkeypatch, version, run_id)

    assert state.is_failed()
    failure = _refused(site, run_id, code)
    assert SAMPLE in failure["cause"]
    assert "1.0.0" in failure["cause"] or code in {"adapter-override-not-supported", "adapter-not-installed"}
    assert failure.get("findings") == (
        [{"code": "unknown-setting", "location": "/configuration/source/settings/encoding"}]
        if code == "adapter-version-not-validated"
        else None
    )
    # The class name of the error of an import, and no text of it.
    assert failure.get("error_type_of_import") == ("ImportError" if code == "adapter-load-failed" else None)
    stored = site.projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.phase == "plan-failed"


_ADAPTER_TEXT = "a-text-of-adapter-code-that-no-record-holds"


@pytest.mark.usefixtures("prefect_harness")
@pytest.mark.parametrize(
    "error",
    [
        NameError(f"name {_ADAPTER_TEXT!r} is not defined"),
        KeyError(_ADAPTER_TEXT),
        OSError(errno.ENAMETOOLONG, "File name too long", f"/srv/infrahub-sync-adapter-x/files/{_ADAPTER_TEXT}.py"),
    ],
    ids=["name-error", "key-error", "os-error-with-a-path"],
)
def test_an_error_of_adapter_code_at_import_reaches_no_log_and_no_record_with_its_text(
    site: Site, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """Only the class name of the error is kept; the run fails with `adapter-load-failed`."""
    site.register("1.0.0")
    version = site.configuration()

    def fail(_entry: str, _directory: Path) -> type[Any]:
        raise error

    monkeypatch.setattr(loading_module, "_imported_class", fail)
    caplog.set_level(logging.DEBUG)

    state = _flow(site, monkeypatch, version, "run-import-error")

    assert state.is_failed()
    failure = site.failure("run-import-error")
    assert (failure["failure_type"], failure["reason"]) == ("adapter_unavailable", "adapter-load-failed")
    assert failure["error_type_of_import"] == type(error).__name__
    stored = site.projection.lookup_run("run-import-error").value
    assert stored is not None
    assert _ADAPTER_TEXT not in json.dumps(stored.model_dump(mode="json"))
    assert _ADAPTER_TEXT not in str(state.message)
    assert _ADAPTER_TEXT not in caplog.text


class _StoredVersion:
    """The durable reads of a stage for a package that names stored credentials, without a store."""

    def __init__(self, package: ConfigurationPackage) -> None:
        self.package = package
        self.binding = ("cfg-adapter-loading", 1, package.checksum())

    def lookup_run(self, run_id: str) -> LookupResult[ProductRun]:
        return LookupResult(
            value=ProductRun(
                run_id=run_id,
                operation="plan",
                configuration_reference=f"{self.binding[0]}@{self.binding[1]}",
                config_id=self.binding[0],
                registry_version=self.binding[1],
                package_checksum=self.binding[2],
                actor="owner",
                started_at=datetime.now(timezone.utc),
                phase="reserved",
            )
        )

    def lookup_configuration_version(self, config_id: str, registry_version: int) -> LookupResult[ConfigurationVersion]:
        return LookupResult(
            value=ConfigurationVersion(
                config_id=config_id,
                registry_version=registry_version,
                package_checksum=self.binding[2],
                declared_content=self.package.model_dump(mode="json"),
                created_at=datetime.now(timezone.utc),
            )
        )


@pytest.mark.parametrize("code", _CAUSES)
def test_a_refused_run_asked_for_no_credential_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: str
) -> None:
    """The load comes before the request for the stored credentials (FR-027)."""
    stored = _StoredVersion(ConfigurationPackage.model_validate(credential_package_data()))
    credentials = _CountedCredentials()
    _CountedCredentials.requests = 0

    def refuse(*_arguments: object, **_keywords: object) -> None:
        raise AdapterLoadError(cast("Any", code), adapter_name="netbox", adapter_version="1.5.0")

    monkeypatch.setattr(service_flow, "load_registered_adapter", refuse)

    with pytest.raises(AdapterLoadError):
        service_flow._worker_execution_context(
            "run-no-credential",
            stored.binding,
            projection=cast("ProductProjection", stored),
            run_branch=None,
            stage="plan",
            credentials=cast("Any", credentials),
            scratch=tmp_path,
        )

    assert _CountedCredentials.requests == 0


def test_a_stored_version_that_sets_source_adapter_is_refused_before_any_credential_request(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Also for an adapter with no registered version: no store is read for this refusal (FR-024a)."""
    data = credential_package_data()
    data["configuration"]["source"]["adapter"] = "acme_adapter.adapter:AcmeAdapter"
    stored = _StoredVersion(ConfigurationPackage.model_validate(data))
    credentials = _CountedCredentials()
    _CountedCredentials.requests = 0
    monkeypatch.setattr(service_flow, "_ADAPTER_CACHE_DIRECTORY", tmp_path / "adapter-cache")

    with pytest.raises(AdapterLoadError) as refused:
        service_flow._worker_execution_context(
            "run-override",
            stored.binding,
            projection=cast("ProductProjection", stored),
            run_branch=None,
            stage="plan",
            credentials=cast("Any", credentials),
            scratch=tmp_path,
        )

    assert (refused.value.code, refused.value.adapter_name) == ("adapter-override-not-supported", "netbox")
    assert _CountedCredentials.requests == 0
    release_loaded_adapters()
