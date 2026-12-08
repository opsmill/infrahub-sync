"""AR1/AR3/AR4/AR5/AR9: registered composition builds and binds runtime models."""

from __future__ import annotations

import copy
import sys
import types
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from infrahub_sync.configuration import ConfigurationPackage, parse_configuration_package
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS, DestinationSchemaReadError
from infrahub_sync.execution import RunResult, redaction_scope
from infrahub_sync.plan.models import PlanManifest
from infrahub_sync.plan.review import SavedPlan
from infrahub_sync.product_store.models import ConfigurationVersion, LookupResult, ProductRun
from infrahub_sync.runtime_schema import (
    DestinationSchemaUnavailableError,
    MissingMappedKindError,
    RuntimeModelPlan,
    RuntimeModelScope,
    RuntimeModelScopeError,
    UnsupportedDestinationProfileError,
    UnwritableConvergenceIdentityError,
    build_runtime_model_plan,
)
from infrahub_sync.runtime_schema import worker as worker_module
from infrahub_sync.utils import get_potenda_from_instance
from tests.configuration.validation_packages import DESTINATION_CREDENTIAL, credential_package_data
from tests.runtime_schema.override_refusals import (
    assert_registration_refuses_the_override,
    assert_run_start_refuses_the_override,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sync import SyncAdapter, SyncInstance
    from infrahub_sync.product_store import ProductProjection

pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")

from infrahub_sync.plan.ownership import WriteDispatchTracker
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.scratch import stage_scratch
from tests.service.execution_fixtures import bind_granting_guard, serve_released_credentials

# NetBox is only the example source here; the loading step is not under test (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("netbox_runs_without_adapter_row")

_SNAPSHOT: dict[str, Any] = {
    "BuiltinTag": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {
            "name": {"kind": "Text", "optional": False, "default_value": None, "unique": True},
            "description": {"kind": "Text", "optional": True, "default_value": None, "unique": False},
        },
        "relationships": {},
    },
    "LocationSite": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {"name": {"kind": "Text", "optional": False, "default_value": None, "unique": True}},
        "relationships": {"tags": {"peer": "BuiltinTag", "cardinality": "many", "optional": True, "kind": "Generic"}},
    },
}

_MAPPING = [
    {
        "name": "BuiltinTag",
        "mapping": "extras.tags",
        "fields": [{"name": "name", "mapping": "name"}, {"name": "description", "mapping": "description"}],
    },
    {
        "name": "LocationSite",
        "mapping": "dcim.sites",
        "fields": [{"name": "name", "mapping": "name"}, {"name": "tags", "mapping": "tags", "reference": "BuiltinTag"}],
    },
]


def _package_content(**overrides: object) -> dict[str, Any]:
    content = credential_package_data()
    content["configuration"]["schema_mapping"] = copy.deepcopy(_MAPPING)
    content["configuration"].update(overrides)
    return content


def _package(**overrides: object) -> ConfigurationPackage:
    return parse_configuration_package(_package_content(**overrides))


class _SnapshotSpy:
    """Records every destination schema read and returns a fixed snapshot."""

    def __init__(self, snapshot: dict[str, Any] | None = None) -> None:
        self.snapshot = _SNAPSHOT if snapshot is None else snapshot
        self.branches: list[str] = []

    def __call__(self, package: ConfigurationPackage, branch: str, **_declarations: object) -> dict[str, Any]:
        del package
        self.branches.append(branch)
        return self.snapshot


@pytest.fixture(name="spy")
def _spy(monkeypatch: pytest.MonkeyPatch) -> _SnapshotSpy:
    spy = _SnapshotSpy()
    monkeypatch.setattr(worker_module, "read_destination_schema_snapshot", spy)
    return spy


# The fields that the Sync API releases to a run for each block of the package.
_RELEASED = {"source": {"token": "netbox-worker-canary"}, "destination": {"token": "infrahub-worker-canary"}}


@pytest.fixture(name="credentials", autouse=True)
def _credentials(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Answer the worker's request for the stored credentials, inside the redaction list of a run."""
    serve_released_credentials(monkeypatch, service_flow, _RELEASED)
    # The flow binds the redaction list before its stage; the worker's client refuses without one.
    with redaction_scope():
        yield


def _run_credentials(run_id: str) -> Any:  # noqa: ANN401 - the holder of the flow.
    """The holder that the flow gives a stage: it asks the Sync API once for the stage execution."""
    return service_flow._RunCredentials(run_id, f"flow-{run_id}")


@pytest.fixture(name="netbox_driver", autouse=True)
def _netbox_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the NetBox adapter of its project a stand-in driver: `pynetbox` is not in the Sync environment.

    The fixture `netbox_runs_without_adapter_row` imports the module of the project again when the
    driver of `sys.modules` is not the one that the module bound.
    """
    driver = cast("Any", types.ModuleType("pynetbox"))
    driver.api = lambda *_args, **_kwargs: types.SimpleNamespace()
    monkeypatch.setitem(sys.modules, "pynetbox", driver)


def _instance(package: ConfigurationPackage, tmp_path: Path) -> SyncInstance:
    from infrahub_sync.configuration.runtime import resolve_runtime_instance

    return resolve_runtime_instance(
        package, directory=str(tmp_path), released=_RELEASED, declarations=PACKAGED_DECLARATIONS
    )


def _plan(
    package: ConfigurationPackage,
    tmp_path: Path,
    *,
    run_branch: str | None = None,
    scope: RuntimeModelScope = "both",
) -> RuntimeModelPlan:
    return build_runtime_model_plan(
        package=package,
        instance=_instance(package, tmp_path),
        run_branch=run_branch,
        scope=scope,
        declarations=PACKAGED_DECLARATIONS,
    )


# --- AR1: the registered worker has a real runtime-model consumer -----------------------


def test_the_plan_carries_fresh_model_classes_for_both_sides(spy: _SnapshotSpy, tmp_path: Path) -> None:
    plan = _plan(_package(), tmp_path)

    assert plan.source is not None
    assert set(plan.source.models) == {"BuiltinTag", "LocationSite"}
    assert set(plan.destination.models) == {"BuiltinTag", "LocationSite"}
    assert plan.source.models["BuiltinTag"] is not plan.destination.models["BuiltinTag"]
    assert plan.destination.models["LocationSite"]._attributes == ("tags",)
    assert spy.branches == ["main"]


def test_registered_plan_refuses_a_server_allocated_only_identity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    snapshot = copy.deepcopy(_SNAPSHOT)
    snapshot["BuiltinTag"]["attributes"]["name"]["read_only"] = True
    monkeypatch.setattr(worker_module, "read_destination_schema_snapshot", _SnapshotSpy(snapshot))

    with pytest.raises(UnwritableConvergenceIdentityError, match="name__value"):
        _plan(_package(), tmp_path)


def test_registered_composition_attaches_the_plan_to_the_runtime_instance(spy: _SnapshotSpy) -> None:
    package = _package()
    binding = ("cfg-runtime-models", 1, package.checksum())
    projection = _StubProjection(package, binding)

    _, instance, name = service_flow._worker_execution_context(
        "run-runtime-models",
        binding,
        projection=cast("ProductProjection", projection),
        run_branch=None,
        stage="plan",
        credentials=_run_credentials("run-runtime-models"),
    )

    assert name == package.configuration.name
    assert instance._runtime_models is not None
    assert set(instance._runtime_models.destination.models) == {"BuiltinTag", "LocationSite"}
    assert spy.branches == ["main"]


def test_registered_composition_carries_generic_peers_into_ordering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot = copy.deepcopy(_SNAPSHOT)
    snapshot["BuiltinLabel"] = {
        "used_by": ["BuiltinTag", "UnmappedKind"],
        "human_friendly_id": [],
        "uniqueness_constraints": [],
        "attributes": {},
        "relationships": {},
    }
    snapshot["LocationSite"]["relationships"]["tags"]["peer"] = "BuiltinLabel"
    spy = _SnapshotSpy(snapshot)
    monkeypatch.setattr(worker_module, "read_destination_schema_snapshot", spy)
    content = _package_content()
    content["configuration"]["schema_mapping"][1]["fields"][1]["reference"] = "BuiltinLabel"
    package = parse_configuration_package(content)
    binding = ("cfg-generic-order", 1, package.checksum())

    _, instance, _ = service_flow._worker_execution_context(
        "run-generic-order",
        binding,
        projection=cast("ProductProjection", _StubProjection(package, binding)),
        run_branch=None,
        stage="plan",
        credentials=_run_credentials("run-generic-order"),
    )

    assert instance._runtime_models is not None
    assert instance._runtime_models.generic_peers == {"BuiltinLabel": ("BuiltinTag", "UnmappedKind")}
    assert instance.compute_order_and_tiers(instance._runtime_models.generic_peers)[0] == ["BuiltinTag", "LocationSite"]
    assert spy.branches == ["main"]


def test_a_registered_stage_reaches_execution_with_its_models_bound(
    spy: _SnapshotSpy, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy.snapshot = copy.deepcopy(_SNAPSHOT)
    spy.snapshot["BuiltinLabel"] = {
        "used_by": ["BuiltinTag", "UnmappedKind"],
        "human_friendly_id": [],
        "uniqueness_constraints": [],
        "attributes": {},
        "relationships": {},
    }
    spy.snapshot["LocationSite"]["relationships"]["tags"]["peer"] = "BuiltinLabel"
    content = _package_content()
    content["configuration"]["schema_mapping"][1]["fields"][1]["reference"] = "BuiltinLabel"
    package = parse_configuration_package(content)
    binding = ("cfg-runtime-models", 1, package.checksum())
    projection = _StubProjection(package, binding)
    seen: list[SyncInstance] = []

    def _record(instance: SyncInstance, **kwargs: object) -> SavedPlan | RunResult:
        seen.append(instance)
        if kwargs.get("operation") == "apply":
            return _run_result(instance.name, tmp_path / "run-composed-sync")
        return _saved_plan()

    def _skip(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(service_flow, "execute_run", _record)
    monkeypatch.setattr(service_flow, "_publish_plan", _skip)
    # The stage reads only the plan's operation count, for the apply progress observer (spec 016).
    monkeypatch.setattr(service_flow, "_verify_registered_apply", lambda **_kwargs: SimpleNamespace(operations_count=1))
    monkeypatch.setattr(service_flow, "_require_planned_schema", _skip)
    # Checkpoint membership is asserted in tests/service/test_sync_checkpoint_order.py;
    # this test's subject is which models a registered stage binds.
    monkeypatch.setattr(service_flow, "publish_plan_checkpoint", _skip)
    monkeypatch.setattr(service_flow, "publish_final_checkpoint", _skip)
    bind_granting_guard(monkeypatch, service_flow)

    with stage_scratch("sync") as scratch:
        result, _ = service_flow._execute_stage(
            "run-composed-sync",
            "sync",
            *binding,
            None,
            None,
            confirm_writes=True,
            secrets=[],
            projection=cast("ProductProjection", projection),
            tracker=WriteDispatchTracker(),
            scratch=scratch,
            flow_run_id="flow-composed-sync",
        )

    assert result["operation"] == "sync"
    # Plan, verify and apply legs share the one instance the single schema read built.
    assert len({id(instance) for instance in seen}) == 1
    assert seen[0]._runtime_models is not None
    assert seen[0]._runtime_models.generic_peers == {"BuiltinLabel": ("BuiltinTag", "UnmappedKind")}
    assert seen[0].compute_order_and_tiers(seen[0]._runtime_models.generic_peers)[0] == ["BuiltinTag", "LocationSite"]
    assert spy.branches == ["main"]


# --- F1: runtime preparation is scoped to what the stage consumes -----------------------


@pytest.mark.parametrize(
    ("stage", "expected_reads"),
    [("plan", 1), ("sync", 1), ("apply", 1), ("verify", 0)],
)
def test_only_stages_that_construct_adapters_read_the_schema(
    spy: _SnapshotSpy, stage: str, expected_reads: int
) -> None:
    package = _package()
    binding = ("cfg-runtime-models", 1, package.checksum())
    projection = _StubProjection(package, binding)

    _, instance, _ = service_flow._worker_execution_context(
        f"run-{stage}",
        binding,
        projection=cast("ProductProjection", projection),
        run_branch=None,
        stage=stage,
        credentials=_run_credentials(f"run-{stage}"),
    )

    assert len(spy.branches) == expected_reads
    assert (instance._runtime_models is None) == (expected_reads == 0)


def test_a_saved_plan_apply_builds_no_source_requirements(spy: _SnapshotSpy) -> None:
    # Apply constructs the destination only, so requiring the source plugin would
    # reintroduce the source dependency a no-source apply exists to avoid.
    package = _package()
    binding = ("cfg-runtime-models", 1, package.checksum())
    projection = _StubProjection(package, binding)

    _, instance, _ = service_flow._worker_execution_context(
        "run-apply",
        binding,
        projection=cast("ProductProjection", projection),
        run_branch=None,
        stage="apply",
        credentials=_run_credentials("run-apply"),
    )

    plan = instance._runtime_models
    assert plan is not None
    assert plan.source is None
    assert set(plan.destination.models) == {"BuiltinTag", "LocationSite"}
    assert spy.branches == ["main"]


def _recording_resolution(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Record every class resolution of the plan in order, passing each one through.

    Recording rather than refusing: the destination is resolved first, so a resolver that
    always raises reports the destination call as though it were the source.
    """
    calls: list[tuple[str, str]] = []
    destination_classes = worker_module._destination_classes
    source_classes = worker_module._source_classes_of_sync

    def _destination(adapter: SyncAdapter, registered: Any) -> tuple[type, type]:  # noqa: ANN401
        calls.append(("destination", adapter.name))
        return destination_classes(adapter, registered)

    def _source(adapter: SyncAdapter) -> tuple[type, type]:
        calls.append(("source", adapter.name))
        return source_classes(adapter)

    monkeypatch.setattr(worker_module, "_destination_classes", _destination)
    monkeypatch.setattr(worker_module, "_source_classes_of_sync", _source)
    return calls


def test_an_apply_scoped_plan_resolves_only_destination_requirements(
    spy: _SnapshotSpy, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _recording_resolution(monkeypatch)

    plan = _plan(_package(), tmp_path, scope="destination")

    assert plan.source is None
    assert calls == [("destination", "infrahub")]
    assert spy.branches == ["main"]


def test_a_two_sided_plan_resolves_both_sides_so_the_oracle_can_tell_them_apart(
    spy: _SnapshotSpy, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Without this the apply case above would pass against a plan that resolves nothing.
    calls = _recording_resolution(monkeypatch)

    _plan(_package(), tmp_path, scope="both")

    assert calls == [("destination", "infrahub"), ("source", "netbox")]
    assert spy.branches == ["main"]


def test_engine_assembly_refuses_a_destination_only_plan(spy: _SnapshotSpy, tmp_path: Path) -> None:
    # Assembling a two-sided engine from an apply-scoped plan is a wrong-stage request,
    # refused where the classes are selected rather than by loading a source adapter.
    package = _package()
    instance = _instance(package, tmp_path)
    instance._runtime_models = _plan(package, tmp_path, scope="destination")

    with pytest.raises(RuntimeModelScopeError):
        get_potenda_from_instance(sync_instance=instance)

    assert spy.branches == ["main"]


# --- AR5: one snapshot decides one plan -------------------------------------------------


def test_one_read_feeds_both_sides_and_the_fingerprint(spy: _SnapshotSpy, tmp_path: Path) -> None:
    plan = _plan(_package(), tmp_path)

    assert len(spy.branches) == 1
    assert len(plan.schema_fingerprint) == 64


@pytest.mark.parametrize(
    ("declared", "run_branch", "expected"),
    [("staging", "review", "staging"), (None, "review", "review"), (None, None, "main")],
)
def test_discovery_and_the_destination_binding_use_the_same_branch(
    spy: _SnapshotSpy, tmp_path: Path, declared: str | None, run_branch: str | None, expected: str
) -> None:
    content = _package_content()
    if declared is not None:
        content["configuration"]["destination"]["settings"]["branch"] = declared
    plan = _plan(parse_configuration_package(content), tmp_path, run_branch=run_branch)

    assert spy.branches == [expected]
    assert plan.branch == expected


# --- AR4: schema acquisition is declared, bounded, and secret-safe -----------------------


def test_a_non_infrahub_destination_refuses_before_any_schema_read(spy: _SnapshotSpy, tmp_path: Path) -> None:
    content = _package_content()
    content["configuration"]["destination"] = {
        "name": "peeringmanager",
        "credential": DESTINATION_CREDENTIAL,
        "settings": {"url": "https://peering.example.net"},
    }

    with pytest.raises(UnsupportedDestinationProfileError):
        _plan(parse_configuration_package(content), tmp_path)

    assert spy.branches == []


@pytest.mark.parametrize(
    "source_adapter",
    [
        pytest.param("workerpkg.adapter", id="dotted-module"),
        pytest.param("workerpkg.adapter:WheelAdapter", id="dotted-module-and-class"),
        pytest.param("installed_source_entry_point", id="entry-point"),
    ],
)
def test_a_source_adapter_override_is_refused_at_registration_and_at_run_start(
    spy: _SnapshotSpy, tmp_path: Path, source_adapter: str
) -> None:
    """The installed dotted source and the entry-point source of earlier releases (spec 031, FR-024a).

    A registered run loads the registered adapter file of its configuration. The test of that
    route, with the adapter file of the test adapter, is `tests/service/test_flow_adapter_loading.py`.
    """
    content = _package_content()
    content["configuration"]["source"]["adapter"] = source_adapter
    package = parse_configuration_package(content)

    assert_registration_refuses_the_override(package)
    assert_run_start_refuses_the_override(package, tmp_path)
    # Refused before the destination schema is read.
    assert spy.branches == []


def test_the_worker_refuses_a_stored_version_that_sets_source_adapter_before_any_schema_read(
    spy: _SnapshotSpy, tmp_path: Path
) -> None:
    """The same refusal through the context of a stage, with the reads that the worker performs."""
    from infrahub_sync.adapter_files.loading import AdapterLoadError

    content = _package_content()
    content["configuration"]["source"]["adapter"] = "workerpkg.adapter:WheelAdapter"
    package = parse_configuration_package(content)
    binding = ("cfg-override", 1, package.checksum())

    with pytest.raises(AdapterLoadError) as refused:
        service_flow._worker_execution_context(
            "run-override",
            binding,
            projection=cast("Any", _StubProjection(package, binding)),
            run_branch=None,
            stage="plan",
            scratch=tmp_path,
        )

    assert refused.value.code == "adapter-override-not-supported"
    assert spy.branches == []


def test_a_failed_schema_read_becomes_a_typed_failure_carrying_only_its_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def _refuse(package: ConfigurationPackage, branch: str, **_declarations: object) -> dict[str, Any]:
        del package, branch
        msg = "third-party text with infrahub-worker-canary inside"
        raise DestinationSchemaReadError(msg, reason="timeout")

    monkeypatch.setattr(worker_module, "read_destination_schema_snapshot", _refuse)

    with pytest.raises(DestinationSchemaUnavailableError) as caught:
        _plan(_package(), tmp_path)

    assert caught.value.reason == "timeout"
    assert "third-party text" not in str(caught.value)
    assert "canary" not in str(caught.value)


def test_a_mapped_kind_the_schema_does_not_declare_refuses(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        worker_module,
        "read_destination_schema_snapshot",
        _SnapshotSpy({"BuiltinTag": _SNAPSHOT["BuiltinTag"]}),
    )

    with pytest.raises(MissingMappedKindError) as caught:
        _plan(_package(), tmp_path)

    assert "LocationSite" in str(caught.value)


# --- AR3: isolation is structural -------------------------------------------------------


def test_two_configurations_sharing_kinds_get_distinct_bound_classes(spy: _SnapshotSpy, tmp_path: Path) -> None:
    first = _plan(_package(), tmp_path)
    assert spy.branches == ["main"]
    second = _plan(_package(name="second-configuration"), tmp_path)

    assert spy.branches == ["main", "main"]
    assert first.destination.models["BuiltinTag"] is not second.destination.models["BuiltinTag"]
    assert first.schema_fingerprint == second.schema_fingerprint


def test_a_rebuild_after_a_schema_change_leaves_the_earlier_classes_untouched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spy = _SnapshotSpy()
    monkeypatch.setattr(worker_module, "read_destination_schema_snapshot", spy)
    before = _plan(_package(), tmp_path)

    grown = copy.deepcopy(_SNAPSHOT)
    grown["BuiltinTag"]["attributes"]["colour"] = {
        "kind": "Text",
        "optional": True,
        "default_value": None,
        "unique": False,
    }
    spy.snapshot = grown
    after = _plan(_package(), tmp_path)

    assert "colour" not in before.destination.models["BuiltinTag"].model_fields
    assert after.destination.models["BuiltinTag"] is not before.destination.models["BuiltinTag"]
    assert after.schema_fingerprint == before.schema_fingerprint


# --- AR9: generated Python is absent from the registered path ---------------------------


def test_the_plan_binds_onto_adapters_without_reading_generated_python(
    spy: _SnapshotSpy, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert spy.branches == []
    from infrahub_sync import utils as utils_module

    generated = tmp_path / "infrahub"
    generated.mkdir()
    (generated / "__init__.py").touch()
    (generated / "sync_adapter.py").write_text("raise AssertionError('generated adapter imported')\n")

    def _forbidden(*args: object, **kwargs: object) -> None:
        del args, kwargs
        msg = "registered execution rendered generated code"
        raise AssertionError(msg)

    monkeypatch.setattr(utils_module, "render_adapter", _forbidden)
    monkeypatch.setattr(utils_module, "import_adapter", _forbidden)

    plan = _plan(_package(), tmp_path)
    adapter = _RecordingAdapter()
    worker_module.bind_runtime_models(adapter, plan.destination.models)

    assert adapter.BuiltinTag is plan.destination.models["BuiltinTag"]
    assert adapter.LocationSite is plan.destination.models["LocationSite"]


def _saved_plan() -> SavedPlan:
    """The smallest real saved plan the service stage's assertions accept."""
    return SavedPlan(
        manifest=PlanManifest(
            format_version=1,
            run_id="run-composed-sync",
            created_at="2026-08-30T00:00:00+00:00",
            config_version="sha256:" + "0" * 64,
            source_snapshot=[],
            operations_count=0,
            delete_operations_computed=True,
            plan_checksum="a" * 64,
        ),
        operations=[],
        checksum_ok=True,
        verification_notes=[],
    )


def _run_result(sync_name: str, artifact_path: Path) -> RunResult:
    return RunResult(
        sync_name=sync_name,
        operation="apply",
        run_id="run-composed-sync",
        status="no-change",
        changed=False,
        summary={"create": 0, "update": 0, "delete": 0},
        artifact_path=str(artifact_path),
    )


class _RecordingAdapter:
    """Stands in for a constructed adapter instance the plan binds onto."""

    BuiltinTag: type
    LocationSite: type


class _StubProjection:
    """The two durable reads registered composition performs, without a store."""

    def __init__(
        self,
        package: ConfigurationPackage,
        binding: tuple[str, int, str],
    ) -> None:
        self._package = package
        self._binding = binding

    def lookup_run(self, run_id: str) -> LookupResult[ProductRun]:
        return LookupResult(
            value=ProductRun(
                run_id=run_id,
                operation="plan",
                configuration_reference=f"{self._binding[0]}@{self._binding[1]}",
                config_id=self._binding[0],
                registry_version=self._binding[1],
                package_checksum=self._binding[2],
                actor="owner",
                started_at=datetime.now(UTC),
                phase="reserved",
            )
        )

    def read_active_version(self, adapter_name: str) -> None:  # noqa: PLR6301 - a method of the projection
        """The adapter has no active version: the worker reads the declarations of the Sync package."""
        del adapter_name

    def has_registered_adapter_version(self, adapter_name: str) -> bool:  # noqa: PLR6301 - a method of the projection
        """The adapter has no registered version."""
        del adapter_name
        return False

    def read_run_adapter_use(self, run_id: str) -> None:  # noqa: PLR6301 - a method of the projection
        """The run recorded no adapter version."""
        del run_id

    def read_pending_installs(self) -> tuple[()]:  # noqa: PLR6301 - a method of the projection
        """No start left an install of the adapter pending (FR-097, T267): the adapter is not installed."""
        return ()

    def lookup_configuration_version(self, config_id: str, registry_version: int) -> LookupResult[ConfigurationVersion]:
        assert self._binding is not None
        return LookupResult(
            value=ConfigurationVersion(
                config_id=config_id,
                registry_version=registry_version,
                package_checksum=self._binding[2],
                declared_content=self._package.model_dump(mode="json"),
                created_at=datetime.now(UTC),
            )
        )


@pytest.mark.parametrize(("name", "classes"), [("infrahub", ("InfrahubAdapter", "InfrahubModel"))])
def test_a_source_of_the_sync_package_takes_its_classes_from_the_sync_package(
    name: str, classes: tuple[str, str]
) -> None:
    """`infrahub` is part of Sync (spec 031, FR-022b): no adapter is loaded for it."""
    from infrahub_sync import SyncAdapter

    adapter_class, model_base = worker_module._source_classes_of_sync(SyncAdapter(name=name, settings={}))

    assert (adapter_class.__name__, model_base.__name__) == classes
    assert adapter_class.__module__ == f"infrahub_sync.adapters.{name}"


@pytest.mark.parametrize("name", ["aci", "webex", "peeringmanager", "genericrestapi"])
def test_a_source_outside_the_sync_package_has_no_class_of_the_sync_package(name: str) -> None:
    from infrahub_sync import SyncAdapter
    from infrahub_sync.runtime_schema import UnsupportedSourceAdapterError

    with pytest.raises(UnsupportedSourceAdapterError):
        worker_module._source_classes_of_sync(SyncAdapter(name=name, settings={}))


# --- The destination classes: the Infrahub adapter of Sync, or the loaded classes (spec 031, T281) ---


def _loaded_destination(name: str) -> worker_module.RegisteredDestinationClasses:
    """Classes and a declaration that stand for a destination adapter version that a run loaded."""

    class _Adapter:
        pass

    class _Model:
        pass

    declaration = cast("Any", SimpleNamespace(name=name))
    return worker_module.RegisteredDestinationClasses(
        adapter_class=_Adapter, model_base=_Model, declaration=declaration
    )


def test_the_destination_infrahub_takes_its_classes_from_the_sync_package() -> None:
    from infrahub_sync import SyncAdapter

    adapter_class, model_base = worker_module._destination_classes(SyncAdapter(name="infrahub", settings={}), None)

    assert (adapter_class.__module__, adapter_class.__name__, model_base.__name__) == (
        "infrahub_sync.adapters.infrahub",
        "InfrahubAdapter",
        "InfrahubModel",
    )


def test_an_installed_destination_takes_the_classes_that_the_run_loaded() -> None:
    from infrahub_sync import SyncAdapter

    loaded = _loaded_destination("target")

    classes = worker_module._destination_classes(SyncAdapter(name="target", settings={}), loaded)

    assert classes == (loaded.adapter_class, loaded.model_base)


@pytest.mark.parametrize(
    ("name", "loaded"),
    [
        pytest.param("target", None, id="an-installed-destination-that-the-run-did-not-load"),
        pytest.param("target", "other", id="classes-of-another-adapter"),
        pytest.param("infrahub", "infrahub", id="loaded-classes-for-infrahub"),
    ],
)
def test_a_destination_without_the_classes_of_its_own_adapter_is_refused(name: str, loaded: str | None) -> None:
    from infrahub_sync import SyncAdapter

    registered = None if loaded is None else _loaded_destination(loaded)

    with pytest.raises(UnsupportedDestinationProfileError):
        worker_module._destination_classes(SyncAdapter(name=name, settings={}), registered)


def test_the_plan_writes_with_the_loaded_destination_classes(
    spy: _SnapshotSpy, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model classes of the destination are built over the model base that the run loaded."""
    package = _package()
    instance = _instance(package, tmp_path)
    loaded = _loaded_destination("infrahub")
    # The Infrahub adapter is part of Sync, so a run never loads it; the lookup alone is replaced here.
    monkeypatch.setattr(
        worker_module,
        "_destination_classes",
        lambda _adapter, registered: (registered.adapter_class, registered.model_base),
    )

    plan = build_runtime_model_plan(
        package=package,
        instance=instance,
        run_branch=None,
        scope="destination",
        declarations=PACKAGED_DECLARATIONS,
        registered_destination=loaded,
    )

    assert plan.destination.adapter_class is loaded.adapter_class
    assert all(issubclass(model, loaded.model_base) for model in plan.destination.models.values())
    assert spy.branches == ["main"]
