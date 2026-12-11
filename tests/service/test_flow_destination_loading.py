"""Each stage of a run loads the installed destination adapter version of its plan (spec 031, T280 and T281).

A plan loads the active version of the destination adapter that the configuration names and
records it with the role ``destination``. An apply, a ``verify`` and a resume load the version that
the plan recorded, also after a newer install, and are refused before any credential request when
that version was removed or does not run on this Sync version. An Infrahub destination loads
nothing.

The source is the test adapter ``sample`` and the destination a test adapter that the test writes
(``tests.adapter_files.destination_adapters``). The stage tests stop where the stage builds its
runtime model plan: ``build_runtime_model_plan`` is replaced by a stand-in that records what it was
given. The read of a destination schema through ``read_destination_schema`` is tested in
``tests/runtime_schema/test_registered_destination.py`` (spec 036).

The check that delays a scheduled start loads the active destination version with no run and reads
its schema through the adapter class (spec 036, T030).
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("prefect")

from infrahub_sync.adapter_files import loading as loading_module
from infrahub_sync.adapter_files.loading import AdapterLoadError, release_loaded_adapters
from infrahub_sync.configuration import SyncConfiguration
from infrahub_sync.product_store.models import AdapterVersionRef
from infrahub_sync.product_store.run_adapter_uses import DESTINATION_ROLE
from infrahub_sync.service import flow as service_flow
from tests.adapter_files.destination_adapters import (
    SCHEMA_READ_LOG,
    SCHEMA_READ_REASON,
    TARGET,
    TARGET_MODULE,
    RegistrationDeclarations,
    declare_destination_role,
    destination_adapter_file,
)
from tests.product_store.sample_adapters import ADMIN, SAMPLE, install_adapter_file
from tests.service.test_flow_adapter_loading import Site, _CountedCredentials, _flow
from tests.service.test_flow_adapter_loading import prefect_harness as prefect_harness  # noqa: PLC0414 - the fixture
from tests.service.test_flow_adapter_loading import site as site  # noqa: PLC0414 - the fixture of the flow tests

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from infrahub_sync.product_store import ConfigurationVersion, ScheduleRecord

RUN_ID = "run-destination-flow"
_SAMPLE_MODULE = "infrahub_sync_sample"


class _PlanBuiltError(Exception):
    """Raised by the stand-in of `build_runtime_model_plan` after it recorded its arguments."""


@pytest.fixture
def built(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Record the arguments of each runtime model plan that a stage builds, and stop the stage there."""
    calls: list[dict[str, Any]] = []

    def build(**arguments: Any) -> None:  # noqa: ANN401
        calls.append(arguments)
        raise _PlanBuiltError

    monkeypatch.setattr(service_flow, "build_runtime_model_plan", build)
    return calls


def _install_target(site: Site, version: str) -> None:
    project = site.root / "projects" / version
    install_adapter_file(site.projection, destination_adapter_file(project, version=version))


def _configuration(site: Site) -> ConfigurationVersion:
    """Register a configuration whose source is `sample` and whose destination is the test adapter."""
    site.register("1.0.0")
    data = site.sync_configuration().model_dump(mode="json", exclude_none=True)
    data["configuration"]["destination"] = {"name": TARGET, "settings": {"url": "https://target.example.com"}}
    return site.projection.create_configuration(
        SyncConfiguration.model_validate(data),
        registered_by=ADMIN,
        declarations=cast("Any", RegistrationDeclarations()),
    )


def _stage(site: Site, version: ConfigurationVersion, stage: str, **arguments: Any) -> None:  # noqa: ANN401
    with pytest.raises(_PlanBuiltError):
        site.context(version, RUN_ID, stage, **arguments)


def _loaded_version(call: dict[str, Any]) -> str:
    registered = call["registered_destination"]
    return sys.modules[registered.adapter_class.__module__].VERSION


@pytest.fixture
def destination_site(site: Site, monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:  # pylint: disable=redefined-outer-name
    """The site of the flow tests, with nothing of either test adapter left in the process afterwards.

    The declaration of the test destination adapter states the role `destination` too, as spec 036
    step 1 allows, so a plan validates its configuration version with it.
    """
    declare_destination_role(monkeypatch)
    yield site
    release_loaded_adapters()
    assert not [name for name in sys.modules if name.split(".")[0] in {TARGET_MODULE, _SAMPLE_MODULE}]


def test_a_plan_loads_the_active_destination_version_and_gives_its_classes_and_declaration_to_the_run(
    destination_site: Site, built: list[dict[str, Any]]
) -> None:
    site = destination_site
    _install_target(site, "1.0.0")
    version = _configuration(site)
    site.run(version, RUN_ID)

    _stage(site, version, "plan")

    (call,) = built
    registered = call["registered_destination"]
    assert (registered.adapter_class.__name__, registered.declaration.name, _loaded_version(call)) == (
        "TargetAdapter",
        TARGET,
        "1.0.0",
    )
    # The run reads the settings of the destination with the declaration of the installed version.
    assert call["declarations"].get(TARGET) == registered.declaration
    assert call["registered_source"].adapter_class.__name__ == "SampleAdapter"
    used = site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE)
    assert used is not None
    assert (used.adapter_name, used.adapter_version) == (TARGET, "1.0.0")
    source = site.projection.read_run_adapter_use(RUN_ID)
    assert source is not None
    assert source.adapter_name == SAMPLE


@pytest.mark.parametrize("stage", ["apply", "resume", "verify"])
def test_a_saved_plan_stage_loads_the_version_that_the_plan_recorded_after_a_newer_install(
    destination_site: Site, built: list[dict[str, Any]], stage: str
) -> None:
    site = destination_site
    _install_target(site, "1.0.0")
    version = _configuration(site)
    site.run(version, RUN_ID)
    _stage(site, version, "plan")
    release_loaded_adapters()
    _install_target(site, "1.1.0")

    # Apply and resume build their plan under the write guard, verify in its destination checks.
    _stage(site, version, stage, model_scope="destination")

    call = built[-1]
    assert call["scope"] == "destination"
    assert call["registered_source"] is None
    assert _loaded_version(call) == "1.0.0"
    used = site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE)
    assert used is not None
    assert used.adapter_version == "1.0.0"


def test_the_two_contexts_of_a_verify_load_the_destination_once(
    destination_site: Site, built: list[dict[str, Any]]
) -> None:
    """The file checks of a verify build no plan; its destination checks get the result of the first load."""
    site = destination_site
    _install_target(site, "1.0.0")
    version = _configuration(site)
    site.run(version, RUN_ID)
    _stage(site, version, "plan")
    release_loaded_adapters()
    path_before = list(sys.path)

    site.context(version, RUN_ID, "verify")
    loaded_path = list(sys.path)
    _stage(site, version, "verify", model_scope="destination")

    assert loaded_path[: len(path_before)] == path_before
    assert len(loaded_path) == len(path_before) + 1
    assert sys.path == loaded_path
    assert built[-1]["registered_destination"] is not None


@pytest.mark.parametrize("stage", ["apply", "resume", "verify"])
def test_a_saved_plan_stage_whose_destination_version_was_removed_is_refused_before_any_credential_request(
    destination_site: Site, built: list[dict[str, Any]], stage: str
) -> None:
    site = destination_site
    _install_target(site, "1.0.0")
    version = _configuration(site)
    site.run(version, RUN_ID)
    _stage(site, version, "plan")
    release_loaded_adapters()
    _install_target(site, "1.1.0")
    assert site.projection.remove_adapter_version(TARGET, "1.0.0", actor=ADMIN).outcome == "removed"
    _CountedCredentials.requests = 0
    count = len(built)

    with pytest.raises(AdapterLoadError) as refused:
        site.context(version, RUN_ID, stage)

    assert (refused.value.code, refused.value.adapter_name, refused.value.adapter_version) == (
        "adapter-version-removed",
        TARGET,
        "1.0.0",
    )
    assert _CountedCredentials.requests == 0
    assert len(built) == count


def test_an_infrahub_destination_loads_nothing_and_records_no_destination_row(
    destination_site: Site, built: list[dict[str, Any]]
) -> None:
    site = destination_site
    site.register("1.0.0")
    version = site.configuration()
    site.run(version, RUN_ID)

    _stage(site, version, "plan")

    (call,) = built
    assert call["registered_destination"] is None
    assert site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE) is None


# --- The failure record of a run whose destination adapter cannot be loaded -----------------------


@pytest.mark.usefixtures("prefect_harness")
def test_a_run_whose_destination_adapter_version_cannot_load_records_the_destination_as_the_system(
    destination_site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = destination_site
    _install_target(site, "1.0.0")
    version = _configuration(site)
    # The active version stops supporting this Sync version, as after an upgrade of Sync.
    monkeypatch.setattr(loading_module, "installed_sync_version", lambda: "4.0.0")
    monkeypatch.setattr(service_flow, "load_registered_adapter", lambda *_args, **_kwargs: None)
    _CountedCredentials.requests = 0

    state = _flow(site, monkeypatch, version, RUN_ID)

    assert state.is_failed()
    failure = site.failure(RUN_ID)
    assert (failure["failure_type"], failure["reason"]) == ("adapter_unavailable", "adapter-sync-version-unsupported")
    assert failure["adapter"] == {"name": TARGET, "version": "1.0.0"}
    assert failure["system"] == {"role": "destination", "adapter": TARGET}
    assert f"The destination adapter {TARGET} 1.0.0" in failure["cause"]
    assert "plan again" in failure["next_action"]
    assert _CountedCredentials.requests == 0
    assert site.projection.read_run_adapter_use(RUN_ID, role=DESTINATION_ROLE) is None


def test_a_plan_validates_its_configuration_version_with_the_destination_version(
    destination_site: Site, built: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The row with the role `destination` is tested in `tests/product_store/test_destination_validation.py`."""
    site = destination_site
    _install_target(site, "1.0.0")
    version = _configuration(site)
    site.run(version, RUN_ID)
    calls: list[tuple[str, int, AdapterVersionRef, bool]] = []
    validate = site.projection.validate_version_for_destination

    def counted(config_id: str, registry_version: int, **keywords: Any) -> Any:  # noqa: ANN401
        result = validate(config_id, registry_version, **keywords)
        calls.append((config_id, registry_version, keywords["adapter"], result.valid))
        return result

    monkeypatch.setattr(site.projection, "validate_version_for_destination", counted)

    _stage(site, version, "plan")
    release_loaded_adapters()
    _stage(site, version, "apply", model_scope="destination")

    assert built
    # The plan validates once; the apply loads the version that the plan validated.
    assert calls == [
        (version.config_id, version.registry_version, AdapterVersionRef(name=TARGET, version="1.0.0"), True)
    ]
    rows = site.projection.lookup_configuration_version(version.config_id, version.registry_version).value
    assert rows is not None
    # The source rows that a configuration version shows are unchanged.
    assert [ref.name for ref in rows.validated_with] == [SAMPLE]


# --- The check that delays a scheduled start loads the destination (spec 036, T030, FR-018) ---------


def _schedule(version: ConfigurationVersion) -> ScheduleRecord:
    """An active schedule of ``version`` whose start can still wait one recheck."""
    record = SimpleNamespace(
        schedule_id="schedule-to-target",
        config_id=version.config_id,
        registry_version=version.registry_version,
        state="active",
        write_target="default-branch",
        start_late_by_at_most_seconds=3600,
    )
    return cast("ScheduleRecord", record)


def _held_destination(site: Site, monkeypatch: pytest.MonkeyPatch) -> ConfigurationVersion:
    """Install a destination version that reads its schema, and let the worker install it with a plan.

    The check of a scheduled start has no claimed execution, so it installs nothing (T241): it
    loads a version that the worker already holds, as after an earlier run, in the directory of
    the deployment (``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``).
    """
    monkeypatch.setenv("INFRAHUB_SYNC_ADAPTER_UNPACK_DIR", str(site.root / "adapters"))
    install_adapter_file(
        site.projection, destination_adapter_file(site.root / "projects" / "1.0.0", version="1.0.0", schema_read=True)
    )
    version = _configuration(site)
    site.run(version, RUN_ID)
    site.context(version, RUN_ID, "plan", build_models=False)
    release_loaded_adapters()
    return version


def _not_ready(site: Site, version: ConfigurationVersion) -> str | None:
    start = datetime(2026, 12, 8, 2, 0, tzinfo=UTC)
    return service_flow._destination_not_ready(site.projection, _schedule(version), start, start + timedelta(seconds=5))


@pytest.mark.parametrize(
    ("reason", "waits_for"),
    [
        pytest.param("unreachable", "unreachable", id="does-not-answer"),
        pytest.param("timeout", "timeout", id="does-not-answer-in-time"),
        pytest.param("unauthorized", None, id="refuses-the-missing-token"),
        pytest.param(None, None, id="answers"),
    ],
)
def test_the_check_of_a_scheduled_start_reads_an_installed_destination_through_its_class_with_no_branch(
    destination_site: Site, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reason: str | None, waits_for: str | None
) -> None:
    """The check loads the active destination version with no run, and reads its schema with no branch.

    Only a destination that does not answer, or not in time, makes the start wait. Nothing that the
    check loaded stays in the process, and no run records an adapter version.
    """
    site = destination_site
    version = _held_destination(site, monkeypatch)
    reads = tmp_path / "schema-reads.txt"
    monkeypatch.setenv(SCHEMA_READ_LOG, str(reads))
    if reason is None:
        monkeypatch.delenv(SCHEMA_READ_REASON, raising=False)
    else:
        monkeypatch.setenv(SCHEMA_READ_REASON, reason)

    assert _not_ready(site, version) == waits_for
    assert reads.read_text(encoding="utf-8").splitlines() == ["None"]
    assert not [name for name in sys.modules if name.split(".")[0] == TARGET_MODULE]


def test_the_check_of_a_scheduled_start_does_not_wait_for_a_destination_that_cannot_be_loaded(
    destination_site: Site, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A destination version that this Sync version does not run fails the run, which records it; the start waits for nothing."""
    site = destination_site
    version = _held_destination(site, monkeypatch)
    reads = tmp_path / "schema-reads.txt"
    monkeypatch.setenv(SCHEMA_READ_LOG, str(reads))
    monkeypatch.setenv(SCHEMA_READ_REASON, "unreachable")
    monkeypatch.setattr(loading_module, "installed_sync_version", lambda: "4.0.0")

    assert _not_ready(site, version) is None
    assert not reads.exists()


def test_the_check_of_a_scheduled_start_installs_nothing_and_does_not_wait_for_a_version_the_worker_lacks(
    destination_site: Site, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    site = destination_site
    install_adapter_file(
        site.projection, destination_adapter_file(site.root / "projects" / "1.0.0", version="1.0.0", schema_read=True)
    )
    version = _configuration(site)
    reads = tmp_path / "schema-reads.txt"
    monkeypatch.setenv(SCHEMA_READ_LOG, str(reads))
    monkeypatch.setenv(SCHEMA_READ_REASON, "unreachable")

    assert _not_ready(site, version) is None
    assert not reads.exists()
