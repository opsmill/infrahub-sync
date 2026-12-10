"""R2: a class-valued entry point resolves both the adapter class and the model base.

A distribution publishing `myplugin = myplugin.adapters:MyAdapter` is ordinary; the
entry point names the adapter, and the model base has to come from the module that
adapter is defined in.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from diffsync import Adapter, DiffSyncModel

from infrahub_sync import SyncAdapter, SyncInstance
from infrahub_sync.plugin_loader import (
    PluginLoadError,
    resolve_installed_adapter_class,
    resolve_installed_model_base,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

ENTRY_POINT = "class_valued_entry_point"


def _plugin_module(*, with_model: bool) -> types.ModuleType:
    """One installed plugin distribution's adapter module."""
    module = types.ModuleType("class_valued_plugin")

    class PluginAdapter(Adapter):
        type = "ClassValuedPlugin"

    PluginAdapter.__module__ = module.__name__
    module.PluginAdapter = PluginAdapter  # ty: ignore[unresolved-attribute]
    if with_model:

        class PluginModel(DiffSyncModel):
            _modelname = "PluginModel"
            _identifiers = ("name",)
            name: str

        PluginModel.__module__ = module.__name__
        module.PluginModel = PluginModel  # ty: ignore[unresolved-attribute]
    return module


class _EntryPoint:
    def __init__(self, name: str, target: object, module: str) -> None:
        self.name = name
        self._target = target
        self.module = module

    def load(self) -> object:
        return self._target


class _EntryPoints:
    def __init__(self, entry_point: _EntryPoint) -> None:
        self._entry_point = entry_point

    def select(self, *, group: str, name: str) -> tuple[_EntryPoint, ...]:
        if group == "infrahub_sync.adapters" and name == self._entry_point.name:
            return (self._entry_point,)
        return ()


def _publish(monkeypatch: pytest.MonkeyPatch, module: types.ModuleType, *, value: object) -> None:
    """Publish `value` under the plugin entry-point group, with its module importable."""
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(
        "infrahub_sync.plugin_loader.entry_points",
        lambda: _EntryPoints(_EntryPoint(ENTRY_POINT, value, module.__name__)),
    )
    monkeypatch.setattr(
        "infrahub_sync.plugin_loader.is_installed_distribution_module", lambda name: name == module.__name__
    )
    monkeypatch.setattr(
        "infrahub_sync.plugin_loader.module_origin_is_admitted",
        lambda loaded, name: loaded is module and name == module.__name__,
    )


@pytest.fixture(name="adapter")
def _adapter() -> SyncAdapter:
    return SyncAdapter(name="plugin", adapter=ENTRY_POINT)


def _instance(adapter: SyncAdapter) -> SyncInstance:
    return SyncInstance(
        name="entry-point-resolution", source=adapter, destination=SyncAdapter(name="infrahub"), directory="/none"
    )


def test_a_class_valued_entry_point_resolves_its_adapter_class(
    monkeypatch: pytest.MonkeyPatch, adapter: SyncAdapter
) -> None:
    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=module.PluginAdapter)

    assert resolve_installed_adapter_class(adapter) is module.PluginAdapter


def test_a_class_valued_entry_point_resolves_the_model_base_from_its_module(
    monkeypatch: pytest.MonkeyPatch, adapter: SyncAdapter
) -> None:
    # The entry point names the adapter; the model base is the DiffSync model its
    # defining module declares, not the adapter class itself.
    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=module.PluginAdapter)

    resolved = resolve_installed_model_base(adapter)

    assert resolved is module.PluginModel
    assert resolved is not module.PluginAdapter


def test_a_class_valued_entry_point_without_a_model_refuses(
    monkeypatch: pytest.MonkeyPatch, adapter: SyncAdapter
) -> None:
    module = _plugin_module(with_model=False)
    _publish(monkeypatch, module, value=module.PluginAdapter)

    with pytest.raises(PluginLoadError):
        resolve_installed_model_base(adapter)


def test_a_model_valued_entry_point_resolves_the_adapter_from_its_module(
    monkeypatch: pytest.MonkeyPatch, adapter: SyncAdapter
) -> None:
    # The mirror case: whichever class the entry point names, the other one comes from
    # the same module.
    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=module.PluginModel)

    assert resolve_installed_adapter_class(adapter) is module.PluginAdapter
    assert resolve_installed_model_base(adapter) is module.PluginModel


def test_a_module_valued_entry_point_still_resolves_both(monkeypatch: pytest.MonkeyPatch, adapter: SyncAdapter) -> None:
    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=module)

    assert resolve_installed_adapter_class(adapter) is module.PluginAdapter
    assert resolve_installed_model_base(adapter) is module.PluginModel


# --- an explicit :ClassName is the declaration, and it is honoured exactly ---------------


@pytest.mark.parametrize("value", ["class", "module"], ids=["class-valued", "module-valued"])
def test_an_explicit_class_name_resolves_that_exact_class(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=module.PluginAdapter if value == "class" else module)
    adapter = SyncAdapter(name="plugin", adapter=f"{ENTRY_POINT}:PluginAdapter")

    assert resolve_installed_adapter_class(adapter) is module.PluginAdapter


@pytest.mark.parametrize("value", ["class", "module"], ids=["class-valued", "module-valued"])
def test_an_explicit_class_name_the_distribution_does_not_declare_refuses(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    # The declared class is checksummed into the sync configuration, so resolving a different one
    # would let the executed identity differ from the reviewed one.
    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=module.PluginAdapter if value == "class" else module)
    adapter = SyncAdapter(name="plugin", adapter=f"{ENTRY_POINT}:DefinitelyNotTheAdapter")

    with pytest.raises(PluginLoadError, match="DefinitelyNotTheAdapter"):
        resolve_installed_adapter_class(adapter)


@pytest.mark.parametrize("value", ["class", "module"], ids=["class-valued", "module-valued"])
def test_an_explicit_class_name_of_the_wrong_base_refuses(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    # Naming the model where an adapter is required is a declaration error, not a hint
    # to go looking for the adapter.
    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=module.PluginAdapter if value == "class" else module)
    adapter = SyncAdapter(name="plugin", adapter=f"{ENTRY_POINT}:PluginModel")

    with pytest.raises(PluginLoadError, match="PluginModel"):
        resolve_installed_adapter_class(adapter)


def test_an_explicit_class_name_that_is_not_a_class_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _plugin_module(with_model=True)
    module.PluginAdapterFactory = lambda: None  # ty: ignore[unresolved-attribute]
    _publish(monkeypatch, module, value=module.PluginAdapter)
    adapter = SyncAdapter(name="plugin", adapter=f"{ENTRY_POINT}:PluginAdapterFactory")

    with pytest.raises(PluginLoadError, match="PluginAdapterFactory"):
        resolve_installed_adapter_class(adapter)


def test_an_explicit_class_name_still_resolves_the_model_base_by_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The model base is resolved from the module half of the spec, so naming the adapter
    # class does not make the model base the adapter.
    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=module.PluginAdapter)
    adapter = SyncAdapter(name="plugin", adapter=f"{ENTRY_POINT}:PluginAdapter")

    assert resolve_installed_model_base(adapter) is module.PluginModel


def test_without_an_explicit_name_the_requested_base_still_decides(
    monkeypatch: pytest.MonkeyPatch, adapter: SyncAdapter
) -> None:
    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=module.PluginAdapter)

    assert resolve_installed_adapter_class(adapter) is module.PluginAdapter
    assert resolve_installed_model_base(adapter) is module.PluginModel


def test_an_entry_point_naming_an_unusable_object_refuses(
    monkeypatch: pytest.MonkeyPatch, adapter: SyncAdapter
) -> None:
    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=object())

    with pytest.raises(PluginLoadError):
        resolve_installed_adapter_class(adapter)


def test_a_class_valued_entry_point_source_is_refused_for_a_registered_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The execution-level case, since spec 031: a published entry point serves no registered run.

    The loader above still resolves a class-valued entry point for the development loading. A
    registered run loads the adapter file of its configuration, and a sync configuration that names the
    entry point in `source.adapter` is refused at registration and at run start.
    """
    from infrahub_sync.configuration import parse_sync_configuration
    from tests.configuration.validation_configurations import credential_configuration_data
    from tests.runtime_schema.override_refusals import (
        assert_registration_refuses_the_override,
        assert_run_start_refuses_the_override,
    )

    module = _plugin_module(with_model=True)
    _publish(monkeypatch, module, value=module.PluginAdapter)
    content = credential_configuration_data()
    content["configuration"]["schema_mapping"] = [
        {"name": "BuiltinTag", "mapping": "extras.tags", "fields": [{"name": "name", "mapping": "name"}]}
    ]
    content["configuration"]["source"]["adapter"] = ENTRY_POINT
    sync_configuration = parse_sync_configuration(content)

    assert_registration_refuses_the_override(sync_configuration)
    assert_run_start_refuses_the_override(sync_configuration, tmp_path)


@pytest.fixture(autouse=True)
def _no_module_leak() -> Iterator[None]:
    yield
    sys.modules.pop("class_valued_plugin", None)
