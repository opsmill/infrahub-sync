"""AR5: registered credentials win at the real adapter construction seams.

The adapters that left the Sync package (spec 031) test the same in their projects, for example
`adapters/prometheus/tests/test_prometheus_client_settings.py`,
`adapters/aci/tests/test_aci_client_settings.py`,
`adapters/slurpitsync/tests/test_slurpit_client_settings.py`,
`adapters/peeringmanager/tests/test_peeringmanager_client_settings.py` and
`adapters/ipfabricsync/tests/test_ipfabricsync_client_settings.py`. The generic REST API adapter is
part of the Sync package again (T147, FR-076); its case is `tests/adapters/test_genericrestapi_client_settings.py`.
The Infrahub adapter is the only row here.
"""

from __future__ import annotations

import importlib
import sys
import types
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

import pytest

from infrahub_sync import SyncAdapter, SyncInstance
from infrahub_sync.utils import PlanApplier, get_potenda_from_instance

_REGISTERED_CONTEXT = "_infrahub_sync_registered_context"


@dataclass(frozen=True)
class AdapterRow:
    """One bundled adapter's observable credential paths."""

    name: str
    settings: dict[str, str]
    ambient: dict[str, str]
    expected: dict[str, str]
    legacy: dict[str, str]


ROWS = (
    AdapterRow(
        "infrahub",
        {"url": "https://registered-infrahub", "token": "registered-token"},
        {"INFRAHUB_ADDRESS": "https://ambient-infrahub", "INFRAHUB_API_TOKEN": "ambient-token"},
        {"url": "https://registered-infrahub", "token": "registered-token"},
        {"url": "https://ambient-infrahub", "token": "ambient-token"},
    ),
)


def _adapter_module(monkeypatch: pytest.MonkeyPatch, row: AdapterRow) -> types.ModuleType:
    """Load the adapter module with isolated test dependencies."""
    sync_configuration = importlib.import_module("infrahub_sync.adapters")
    module_name = f"infrahub_sync.adapters.{row.name}"
    # Record both the prior sys.modules entry and sync configuration attribute. delitem
    # alone records nothing when the module was absent before this test.
    monkeypatch.setitem(sys.modules, module_name, types.ModuleType(module_name))
    monkeypatch.setattr(sync_configuration, row.name, types.ModuleType(module_name), raising=False)
    monkeypatch.delitem(sys.modules, module_name)
    return importlib.import_module(module_name)


def _class_name(row: AdapterRow) -> str:
    return "".join(part.title() for part in row.name.split("_")) + "Adapter"


def _instance(row: AdapterRow, settings: Mapping[str, object]) -> SyncInstance:
    return SyncInstance(
        name=f"ar5-{row.name}",
        directory="/registered-runtime",
        source=SyncAdapter(name=row.name, settings=dict(settings)),
        destination=SyncAdapter(name=row.name, settings=dict(settings)),
    )


def _capture_client(
    monkeypatch: pytest.MonkeyPatch, row: AdapterRow, module: types.ModuleType
) -> list[dict[str, object]]:
    """Capture the client constructed by the adapter."""
    observed: list[dict[str, object]] = []
    dynamic_module = cast("Any", module)

    def capture(**kwargs: object) -> object:
        observed.append(kwargs)
        return types.SimpleNamespace(
            get=lambda *_args, **_kwargs: None,
            schema=types.SimpleNamespace(all=lambda **_kwargs: {}),
        )

    class MissingNodeError(Exception):
        pass

    assert row.name == "infrahub"
    monkeypatch.setattr(dynamic_module, "NodeNotFoundError", MissingNodeError)
    monkeypatch.setattr(dynamic_module, "Config", lambda **kwargs: kwargs)
    monkeypatch.setattr(dynamic_module, "InfrahubClientSync", capture)
    return observed


def _observed(row: AdapterRow, kwargs: dict[str, Any]) -> dict[str, object]:
    assert row.name == "infrahub"
    return {"url": kwargs["address"], "token": kwargs["config"]["api_token"]}


def _patch_engine(monkeypatch: pytest.MonkeyPatch, tmp_path: object) -> None:
    class Engine:
        def __init__(self, **kwargs: object) -> None:
            self.__dict__.update(kwargs)

    monkeypatch.setattr("infrahub_sync.utils.Potenda", Engine)
    monkeypatch.setattr("infrahub_sync.utils.stored_run_dir", lambda *_args, **_kwargs: tmp_path)


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row.name)
def test_registered_values_win_over_ambient_through_get_potenda(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object, row: AdapterRow
) -> None:
    """Both source and destination construction observe worker-resolved values."""
    module = _adapter_module(monkeypatch, row)
    observed = _capture_client(monkeypatch, row, module)
    instance = _instance(row, {**row.settings, "_infrahub_sync_registered_context": True})
    for name, value in row.ambient.items():
        monkeypatch.setenv(name, value)
    _patch_engine(monkeypatch, tmp_path)
    monkeypatch.setattr("infrahub_sync.utils.import_adapter", lambda **_kwargs: getattr(module, _class_name(row)))
    get_potenda_from_instance(instance, run_id="ar5-registered")
    assert [_observed(row, call) for call in observed] == [row.expected, row.expected]


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row.name)
def test_legacy_values_keep_committed_precedence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object, row: AdapterRow
) -> None:
    """No marker preserves every accepted legacy lookup order."""
    module = _adapter_module(monkeypatch, row)
    observed = _capture_client(monkeypatch, row, module)
    instance = _instance(row, row.settings)
    for name, value in row.ambient.items():
        monkeypatch.setenv(name, value)
    _patch_engine(monkeypatch, tmp_path)
    monkeypatch.setattr("infrahub_sync.utils.import_adapter", lambda **_kwargs: getattr(module, _class_name(row)))
    get_potenda_from_instance(instance, run_id="ar5-legacy")
    assert [_observed(row, call) for call in observed] == [row.legacy, row.legacy]


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row.name)
def test_apply_constructs_only_registered_destination(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object, row: AdapterRow
) -> None:
    """Plan apply constructs no source and its destination sees registered values."""
    module = _adapter_module(monkeypatch, row)
    observed = _capture_client(monkeypatch, row, module)
    instance = _instance(row, {**row.settings, "_infrahub_sync_registered_context": True})
    for name, value in row.ambient.items():
        monkeypatch.setenv(name, value)
    _patch_engine(monkeypatch, tmp_path)
    calls: list[str] = []

    def adapter_factory(**kwargs: object) -> type[object]:
        calls.append(cast("SyncAdapter", kwargs["adapter"]).name)
        return getattr(module, _class_name(row))

    monkeypatch.setattr("infrahub_sync.utils.import_adapter", adapter_factory)
    PlanApplier.open_existing(instance, run_id="ar5-apply")
    assert calls == [row.name]
    assert [_observed(row, call) for call in observed] == [row.expected]


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row.name)
def test_registered_writebacks_never_copy_ambient_credentials(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object, row: AdapterRow
) -> None:
    """The two settings write-back paths cannot preserve ambient credentials."""
    module = _adapter_module(monkeypatch, row)
    _capture_client(monkeypatch, row, module)
    instance = _instance(row, {**row.settings, "_infrahub_sync_registered_context": True})
    for name, value in row.ambient.items():
        monkeypatch.setenv(name, value)
    _patch_engine(monkeypatch, tmp_path)
    monkeypatch.setattr("infrahub_sync.utils.import_adapter", lambda **_kwargs: getattr(module, _class_name(row)))
    get_potenda_from_instance(instance, run_id="ar5-writeback")
    for adapter in (instance.source, instance.destination):
        assert adapter.settings is not None
        assert not any(value in row.ambient.values() for value in adapter.settings.values())


def _construct(monkeypatch: pytest.MonkeyPatch, tmp_path: object, row: AdapterRow, instance: SyncInstance) -> None:
    """Construct both sides of ``instance`` through the real engine seam."""
    _patch_engine(monkeypatch, tmp_path)
    module = sys.modules[f"infrahub_sync.adapters.{row.name}"]
    monkeypatch.setattr("infrahub_sync.utils.import_adapter", lambda **_kwargs: getattr(module, _class_name(row)))
    get_potenda_from_instance(instance, run_id=f"ambient-{row.name}")


@pytest.mark.parametrize("execution", ["registered", "direct"])
def test_infrahub_sdk_config_takes_authority_only_from_a_registered_configuration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object, execution: str
) -> None:
    """The SDK's ``INFRAHUB_*`` settings cannot add credentials or disable TLS on a registered run."""
    from infrahub_sdk import Config

    row = next(candidate for candidate in ROWS if candidate.name == "infrahub")
    module = _adapter_module(monkeypatch, row)
    observed = _capture_client(monkeypatch, row, module)
    monkeypatch.setattr(cast("Any", module), "Config", Config)
    monkeypatch.setenv("INFRAHUB_USERNAME", "ambient-user")
    monkeypatch.setenv("INFRAHUB_PASSWORD", "ambient-password")
    monkeypatch.setenv("INFRAHUB_TLS_INSECURE", "true")
    registered = execution == "registered"
    settings: dict[str, object] = dict(row.settings)
    if registered:
        settings[_REGISTERED_CONTEXT] = True

    _construct(monkeypatch, tmp_path, row, _instance(row, settings))

    configs = [cast("Config", call["config"]) for call in observed]
    assert [config.api_token for config in configs] == ["registered-token", "registered-token"]
    assert [(config.username, config.password) for config in configs] == [(None, None), (None, None)]
    assert [config.tls_insecure for config in configs] == [not registered, not registered]
