"""Registered settings win over the environment when the adapter builds its IP Fabric client (AR5).

Moved from `tests/configuration/test_registered_adapter_authority.py` of the Sync repository, where it
built the IP Fabric module of the Sync package against a stub of `ipfabric`. Here the installed
`IPFClient` is replaced by a recorder of its arguments, so no request leaves the process.

Without the mark of a registered run, the adapter reads `IPF_URL` and `IPF_TOKEN` only for a setting
that the file leaves empty. With the mark, the settings are the whole authority: the adapter refuses
settings without `base_url` or `auth`, and it sets the fields that `IPFClient` would otherwise read
from `IPF_*` variables or a `.env` file.
"""

from __future__ import annotations

import types
from collections.abc import Mapping
from typing import Any

import pytest

import infrahub_sync_ipfabricsync.adapter as ipfabric_adapter
from infrahub_sync import SyncAdapter, SyncConfig, SyncInstance
from infrahub_sync.utils import PlanApplier, get_potenda_from_instance
from infrahub_sync_ipfabricsync.adapter import IpfabricsyncAdapter

REGISTERED_CONTEXT = "_infrahub_sync_registered_context"
SETTINGS: dict[str, str] = {"base_url": "https://registered-ipfabric", "auth": "registered-token"}
AMBIENT: dict[str, str] = {"IPF_URL": "https://ambient-ipfabric", "IPF_TOKEN": "ambient-token"}
EXPECTED = {"url": "https://registered-ipfabric", "token": "registered-token"}


@pytest.fixture
def observed(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replace `IPFClient` with a recorder of its arguments."""
    calls: list[dict[str, Any]] = []

    def capture(**kwargs: Any) -> object:  # noqa: ANN401 - the arguments of `IPFClient`
        calls.append(kwargs)
        return types.SimpleNamespace()

    monkeypatch.setattr(ipfabric_adapter, "IPFClient", capture)
    return calls


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch, tmp_path: object) -> None:
    """Replace the sync engine and the run directory, and resolve every adapter name to this adapter."""

    class Engine:
        def __init__(self, **kwargs: object) -> None:
            self.__dict__.update(kwargs)

    monkeypatch.setattr("infrahub_sync.utils.Potenda", Engine)
    monkeypatch.setattr("infrahub_sync.utils.stored_run_dir", lambda *_args, **_kwargs: tmp_path)
    monkeypatch.setattr("infrahub_sync.utils.import_adapter", lambda **_kwargs: IpfabricsyncAdapter)


def _instance(settings: Mapping[str, object]) -> SyncInstance:
    return SyncInstance(
        name="ar5-ipfabricsync",
        directory="/registered-runtime",
        source=SyncAdapter(name="ipfabricsync", settings=dict(settings)),
        destination=SyncAdapter(name="ipfabricsync", settings=dict(settings)),
    )


def _url_and_token(kwargs: dict[str, Any]) -> dict[str, object]:
    return {"url": kwargs["base_url"], "token": kwargs["auth"]}


def _set_ambient(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in AMBIENT.items():
        monkeypatch.setenv(name, value)


@pytest.mark.usefixtures("engine")
def test_registered_values_win_over_ambient_through_get_potenda(
    monkeypatch: pytest.MonkeyPatch, observed: list[dict[str, Any]]
) -> None:
    """Both source and destination construction observe worker-resolved values."""
    _set_ambient(monkeypatch)

    get_potenda_from_instance(_instance({**SETTINGS, REGISTERED_CONTEXT: True}), run_id="ar5-registered")

    assert [_url_and_token(call) for call in observed] == [EXPECTED, EXPECTED]


@pytest.mark.usefixtures("engine")
def test_legacy_values_keep_committed_precedence(
    monkeypatch: pytest.MonkeyPatch, observed: list[dict[str, Any]]
) -> None:
    """No mark: the values of the file come before `IPF_URL` and `IPF_TOKEN`."""
    _set_ambient(monkeypatch)

    get_potenda_from_instance(_instance(SETTINGS), run_id="ar5-legacy")

    assert [_url_and_token(call) for call in observed] == [EXPECTED, EXPECTED]


@pytest.mark.usefixtures("engine")
def test_apply_constructs_only_registered_destination(
    monkeypatch: pytest.MonkeyPatch, observed: list[dict[str, Any]]
) -> None:
    """Plan apply constructs no source and its destination sees registered values."""
    _set_ambient(monkeypatch)
    calls: list[str] = []

    def adapter_factory(**kwargs: object) -> type[IpfabricsyncAdapter]:
        adapter = kwargs["adapter"]
        assert isinstance(adapter, SyncAdapter)
        calls.append(adapter.name)
        return IpfabricsyncAdapter

    monkeypatch.setattr("infrahub_sync.utils.import_adapter", adapter_factory)

    PlanApplier.open_existing(_instance({**SETTINGS, REGISTERED_CONTEXT: True}), run_id="ar5-apply")

    assert calls == ["ipfabricsync"]
    assert [_url_and_token(call) for call in observed] == [EXPECTED]


@pytest.mark.usefixtures("engine", "observed")
def test_registered_writebacks_never_copy_ambient_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """The two settings write-back paths cannot preserve ambient credentials."""
    _set_ambient(monkeypatch)
    instance = _instance({**SETTINGS, REGISTERED_CONTEXT: True})

    get_potenda_from_instance(instance, run_id="ar5-writeback")

    for adapter in (instance.source, instance.destination):
        assert adapter.settings is not None
        assert not any(value in AMBIENT.values() for value in adapter.settings.values())


@pytest.mark.parametrize("environment", ["declared", "namespaced"])
def test_ipfabric_resolves_into_local_settings_without_mutating_caller(
    monkeypatch: pytest.MonkeyPatch, observed: list[dict[str, Any]], environment: str
) -> None:
    """Environment fallback reaches IP Fabric without writing into SyncAdapter settings."""
    settings: dict[str, Any] = {"verify_ssl": False}
    if environment == "declared":
        settings.update({"base_url": "https://declared-ipfabric", "auth": "declared-token"})
    declared = SyncAdapter(name="ipfabricsync", settings=settings)
    caller_settings = declared.settings
    config = SyncConfig(name="ipfabric-environment", source=declared, destination=SyncAdapter(name="infrahub"))
    monkeypatch.setenv("IPF_URL", "https://namespaced-ipfabric")
    monkeypatch.setenv("IPF_TOKEN", "namespaced-token")

    IpfabricsyncAdapter(target="source", adapter=declared, config=config)

    assert observed == [
        {
            "verify": False,
            "base_url": "https://declared-ipfabric" if environment == "declared" else "https://namespaced-ipfabric",
            "auth": "declared-token" if environment == "declared" else "namespaced-token",
        }
    ]
    assert declared.settings is caller_settings
    assert caller_settings == settings


@pytest.mark.usefixtures("engine")
def test_registered_ipfabric_never_falls_back_to_ambient_url_or_token(
    monkeypatch: pytest.MonkeyPatch, observed: list[dict[str, Any]]
) -> None:
    """A registered package that declares no IP Fabric URL or token is refused, not completed."""
    _set_ambient(monkeypatch)

    with pytest.raises(ValueError, match="registered package"):
        get_potenda_from_instance(_instance({"verify_ssl": True, REGISTERED_CONTEXT: True}), run_id="ambient")
    assert observed == []


@pytest.mark.usefixtures("engine")
def test_registered_ipfabric_pins_the_sdk_settings_it_would_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, observed: list[dict[str, Any]]
) -> None:
    """``IPFClient`` reads ``IPF_*`` variables for unset fields, so a registered run sets them."""
    monkeypatch.setenv("IPF_VERIFY", "false")
    monkeypatch.setenv("IPF_SNAPSHOT", "ambient-snapshot")

    get_potenda_from_instance(_instance({**SETTINGS, REGISTERED_CONTEXT: True}), run_id="ambient")

    expected = {**SETTINGS, "verify": True, "snapshot_id": "$last"}
    assert observed == [expected, expected]
