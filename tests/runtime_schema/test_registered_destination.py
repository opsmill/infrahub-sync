"""The run parameter `registered_destination` of `build_runtime_model_plan` (spec 036, T012).

FR-003, FR-008: for a destination outside the Sync package, the run reads the schema through the
class method `read_destination_schema` of the destination class it was given, with `branch=None`
for a destination without branches, and refuses a class without that method before any read.
FR-014: the plan's schema fingerprint comes from that snapshot and changes when it changes.
Without the parameter, an Infrahub run is unchanged; `test_infrahub_fingerprint_unchanged.py`
holds its fingerprints.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any, ClassVar

import pytest

from infrahub_sync.configuration import parse_sync_configuration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS, DestinationSchemaReadError
from infrahub_sync.configuration.runtime import resolve_runtime_instance
from infrahub_sync.runtime_schema import (
    DestinationBranchNotFoundError,
    DestinationSchemaUnavailableError,
    ExternalDestinationSchemaUnavailableError,
    UnsupportedDestinationProfileError,
    build_runtime_model_plan,
)
from infrahub_sync.runtime_schema import worker as worker_module
from infrahub_sync.runtime_schema.worker import RegisteredDestinationClasses, RegisteredSourceClasses
from tests.configuration.validation_configurations import configuration_data
from tests.helpers.external_destination import SCHEMA_SNAPSHOT, PeeringmanagerAdapter
from tests.helpers.installed_destination import parsed_destination_declaration
from tests.helpers.registered_destination import (
    SCHEMA_MAPPING,
    PeeringmanagerModel,
    peeringmanager_configuration,
    peeringmanager_declarations,
    peeringmanager_instance,
    registered_destination,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration
    from infrahub_sync.configuration import SyncConfiguration
    from infrahub_sync.runtime_schema import RuntimeModelPlan, RuntimeModelScope


class _RecordingDestination(PeeringmanagerAdapter):
    """The test destination, recording the branch of each schema read."""

    branches: ClassVar[list[str | None]] = []
    snapshot: ClassVar[Mapping[str, Any]] = SCHEMA_SNAPSHOT

    @classmethod
    def read_destination_schema(cls, sync_configuration: SyncConfiguration, branch: str | None) -> Mapping[str, Any]:
        del sync_configuration
        cls.branches.append(branch)
        return copy.deepcopy(dict(cls.snapshot))


class _NoSchemaReadDestination:
    """A destination class that does not implement `read_destination_schema`."""


@pytest.fixture(name="recording")
def _recording() -> type[_RecordingDestination]:
    _RecordingDestination.branches = []
    _RecordingDestination.snapshot = SCHEMA_SNAPSHOT
    return _RecordingDestination


@pytest.fixture(name="no_infrahub_resolution")
def _no_infrahub_resolution(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fail on any use of the Infrahub destination path: its classes and its schema read."""
    calls: list[str] = []

    def _classes(*_args: object, **_kwargs: object) -> Any:  # noqa: ANN401 - fails the test
        calls.append("_infrahub_classes")
        msg = "a registered destination must not resolve the Infrahub destination classes"
        raise AssertionError(msg)

    def _read(*_args: object, **_kwargs: object) -> Any:  # noqa: ANN401 - fails the test
        calls.append("read_destination_schema_snapshot")
        msg = "a registered destination must not read through the Infrahub accessor"
        raise AssertionError(msg)

    monkeypatch.setattr(worker_module, "_infrahub_classes", _classes)
    monkeypatch.setattr(worker_module, "read_destination_schema_snapshot", _read)
    return calls


def _plan(
    tmp_path: Path,
    adapter_class: type[Any],
    *,
    scope: RuntimeModelScope = "destination",
    run_branch: str | None = None,
    registered_source: RegisteredSourceClasses | None = None,
) -> RuntimeModelPlan:
    sync_configuration = peeringmanager_configuration()
    return build_runtime_model_plan(
        sync_configuration=sync_configuration,
        instance=peeringmanager_instance(sync_configuration, tmp_path),
        run_branch=run_branch,
        scope=scope,
        declarations=peeringmanager_declarations(),
        registered_source=registered_source,
        registered_destination=registered_destination(adapter_class),
    )


@pytest.mark.usefixtures("no_infrahub_resolution")
@pytest.mark.parametrize("run_branch", [None, "review"])
def test_the_schema_is_read_through_the_class_method_with_no_branch(
    tmp_path: Path, recording: type[_RecordingDestination], run_branch: str | None
) -> None:
    plan = _plan(tmp_path, recording, run_branch=run_branch)

    assert recording.branches == [None]
    assert plan.branch is None
    assert plan.destination.adapter_class is recording
    assert set(plan.destination.models) == {"InfraBGPCommunity", "InfraAutonomousSystem"}
    assert all(issubclass(model, PeeringmanagerModel) for model in plan.destination.models.values())
    assert plan.source is None


@pytest.mark.usefixtures("no_infrahub_resolution")
def test_a_plan_and_sync_build_both_sides_from_the_one_read(
    tmp_path: Path, recording: type[_RecordingDestination]
) -> None:
    class _Source:
        pass

    plan = _plan(
        tmp_path,
        recording,
        scope="both",
        registered_source=RegisteredSourceClasses(adapter_class=_Source, model_base=PeeringmanagerModel),
    )

    assert recording.branches == [None]
    assert plan.source is not None
    assert plan.source.adapter_class is _Source
    assert set(plan.source.models) == set(plan.destination.models)


@pytest.mark.usefixtures("no_infrahub_resolution")
def test_the_run_keeps_the_snapshot_of_a_registered_destination(
    tmp_path: Path, recording: type[_RecordingDestination]
) -> None:
    plan = _plan(tmp_path, recording)

    snapshot = plan.registered_destination_snapshot
    assert snapshot is not None
    assert snapshot.kinds["InfraBGPCommunity"].human_friendly_id == ("name__value",)


@pytest.mark.usefixtures("no_infrahub_resolution")
def test_the_fingerprint_changes_when_the_snapshot_changes(
    tmp_path: Path, recording: type[_RecordingDestination]
) -> None:
    first = _plan(tmp_path, recording).schema_fingerprint
    assert _plan(tmp_path, recording).schema_fingerprint == first

    changed = copy.deepcopy(SCHEMA_SNAPSHOT)
    changed["InfraAutonomousSystem"]["attributes"]["name"]["optional"] = True
    recording.snapshot = changed

    assert _plan(tmp_path, recording).schema_fingerprint != first


def test_a_class_without_the_schema_read_is_refused_before_any_read(
    tmp_path: Path, no_infrahub_resolution: list[str]
) -> None:
    with pytest.raises(UnsupportedDestinationProfileError) as refused:
        _plan(tmp_path, _NoSchemaReadDestination)

    assert "peeringmanager" in str(refused.value)
    assert "read_destination_schema" in str(refused.value)
    assert no_infrahub_resolution == []


@pytest.mark.usefixtures("no_infrahub_resolution")
@pytest.mark.parametrize("reason", ["nobranch", "timeout"])
def test_a_failed_read_is_a_schema_unavailable_error_without_a_branch(tmp_path: Path, reason: str) -> None:
    class _FailingDestination(PeeringmanagerAdapter):
        @classmethod
        def read_destination_schema(
            cls, sync_configuration: SyncConfiguration, branch: str | None
        ) -> Mapping[str, Any]:
            del sync_configuration, branch
            msg = "the destination schema could not be read"
            raise DestinationSchemaReadError(msg, reason=reason)

    with pytest.raises(DestinationSchemaUnavailableError) as refused:
        _plan(tmp_path, _FailingDestination)

    assert not isinstance(refused.value, DestinationBranchNotFoundError)
    assert isinstance(refused.value, ExternalDestinationSchemaUnavailableError)
    assert refused.value.reason == reason
    assert refused.value.message == (
        f"The destination adapter `peeringmanager` could not provide the destination schema ({reason})."
    )
    assert str(refused.value) == refused.value.message
    assert refused.value.next_action == (
        "Check the destination settings, its stored credential and that the destination is reachable, "
        "then start the run again."
    )
    for text in (refused.value.message, refused.value.next_action):
        assert "Infrahub" not in text
        assert "branch `" not in text


@pytest.mark.usefixtures("no_infrahub_resolution")
def test_a_refused_token_names_the_reason_and_not_what_the_destination_adapter_reports(tmp_path: Path) -> None:
    """The text of an adapter outside Sync reaches neither the message nor the failure record of the run."""

    class _RefusingDestination(PeeringmanagerAdapter):
        @classmethod
        def read_destination_schema(
            cls, sync_configuration: SyncConfiguration, branch: str | None
        ) -> Mapping[str, Any]:
            del sync_configuration, branch
            msg = "the destination schema could not be read"
            raise DestinationSchemaReadError(msg, reason="unauthorized", detail="the token has expired")

    with pytest.raises(ExternalDestinationSchemaUnavailableError) as refused:
        _plan(tmp_path, _RefusingDestination)

    assert refused.value.message == (
        "The destination adapter `peeringmanager` could not provide the destination schema (unauthorized)."
    )
    assert refused.value.detail is None
    assert "expired" not in str(refused.value)


def _plan_with_declaration(tmp_path: Path, declaration: AdapterDeclaration) -> RuntimeModelPlan:
    sync_configuration = peeringmanager_configuration()
    return build_runtime_model_plan(
        sync_configuration=sync_configuration,
        instance=peeringmanager_instance(sync_configuration, tmp_path),
        run_branch=None,
        scope="destination",
        declarations=peeringmanager_declarations(),
        registered_destination=RegisteredDestinationClasses(
            adapter_class=_RecordingDestination, model_base=PeeringmanagerModel, declaration=declaration
        ),
    )


@pytest.mark.usefixtures("no_infrahub_resolution")
def test_the_declaration_of_another_adapter_is_refused_with_its_name(tmp_path: Path) -> None:
    declaration = parsed_destination_declaration().model_copy(update={"name": "netbox"})

    with pytest.raises(UnsupportedDestinationProfileError) as refused:
        _plan_with_declaration(tmp_path, declaration)

    assert str(refused.value) == (
        "destination adapter 'peeringmanager' is outside the supported runtime-model profile: "
        "the run was given the declaration of the adapter 'netbox' for it"
    )


@pytest.mark.usefixtures("no_infrahub_resolution")
def test_a_declaration_without_the_schema_read_is_refused_for_it(tmp_path: Path) -> None:
    declaration = parsed_destination_declaration().model_copy(update={"destination_schema_read": False})

    with pytest.raises(UnsupportedDestinationProfileError) as refused:
        _plan_with_declaration(tmp_path, declaration)

    assert str(refused.value) == (
        "destination adapter 'peeringmanager' is outside the supported runtime-model profile: "
        "its declaration does not state destination_schema_read"
    )


def test_without_the_parameter_an_infrahub_run_reads_through_the_accessor_with_its_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infrahub_sync.adapters.infrahub import InfrahubAdapter

    branches: list[str] = []

    def _read(sync_configuration: SyncConfiguration, branch: str, **_declarations: object) -> dict[str, Any]:
        del sync_configuration
        branches.append(branch)
        return copy.deepcopy(SCHEMA_SNAPSHOT)

    monkeypatch.setattr(worker_module, "read_destination_schema_snapshot", _read)
    data = configuration_data()
    data["configuration"]["schema_mapping"] = copy.deepcopy(SCHEMA_MAPPING)
    sync_configuration = parse_sync_configuration(data)

    plan = build_runtime_model_plan(
        sync_configuration=sync_configuration,
        instance=resolve_runtime_instance(
            sync_configuration, directory=str(tmp_path), declarations=PACKAGED_DECLARATIONS
        ),
        run_branch=None,
        scope="destination",
        declarations=PACKAGED_DECLARATIONS,
    )

    assert branches == ["main"]
    assert plan.branch == "main"
    assert plan.destination.adapter_class is InfrahubAdapter
    assert plan.registered_destination_snapshot is None


def test_the_schema_read_of_a_destination_outside_sync_drops_what_the_adapter_reports() -> None:
    """The destination check job reads through the same function: its finding holds the reason only."""

    class _RefusingDestination(PeeringmanagerAdapter):
        @classmethod
        def read_destination_schema(
            cls, sync_configuration: SyncConfiguration, branch: str | None
        ) -> Mapping[str, Any]:
            del sync_configuration, branch
            msg = "the token of alice expired"
            raise DestinationSchemaReadError(msg, reason="unauthorized", detail="the token of alice expired")

    sync_configuration = peeringmanager_configuration()
    read = worker_module.registered_destination_schema_read(
        sync_configuration.configuration.destination, registered_destination(_RefusingDestination)
    )

    with pytest.raises(DestinationSchemaReadError) as refused:
        read(sync_configuration, None)

    assert (refused.value.reason, refused.value.detail) == ("unauthorized", None)
    assert refused.value.describe() == "unauthorized"
    assert "alice" not in str(refused.value)
