"""The client that the adapter builds carries the address and the credentials of its settings.

Moved from `tests/configuration/test_registered_adapter_authority.py` of the Sync repository, where it
built the ACI module of the Sync package. In a registered run, the settings are the whole authority:
the adapter reads no variable of the worker for an address, a credential or the TLS verification.
Without the mark of a registered run, the variables of the environment come first, as in Sync 2.
"""

from __future__ import annotations

import types
from typing import TYPE_CHECKING

import pytest

import infrahub_sync_aci.adapter as aci
from infrahub_sync import SyncAdapter, SyncConfig
from infrahub_sync_aci.adapter import AciAdapter, AciModel

if TYPE_CHECKING:
    from collections.abc import Iterator

REGISTERED_CONTEXT = "_infrahub_sync_registered_context"
SETTINGS: dict[str, object] = {
    "url": "https://registered-aci.invalid",
    "username": "registered-user",
    "password": "registered-pass",
}
AMBIENT = {
    "CISCO_APIC_URL": "https://ambient-aci.invalid",
    "CISCO_APIC_USERNAME": "ambient-user",
    "CISCO_APIC_PASSWORD": "ambient-pass",
}


@pytest.fixture(autouse=True)
def _ambient(monkeypatch: pytest.MonkeyPatch) -> None:
    """The worker holds a conflicting address and conflicting credentials in its environment."""
    monkeypatch.delenv("CISCO_APIC_VERIFY", raising=False)
    for name, value in AMBIENT.items():
        monkeypatch.setenv(name, value)


@pytest.fixture(autouse=True)
def _restore_device_mapping() -> Iterator[None]:
    """The constructor writes the mapping of the devices on the model class."""
    original = AciModel._device_mapping
    yield
    AciModel._device_mapping = original


@pytest.fixture
def observed(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    """Replace the APIC client with a recorder of its arguments; its reads return no object."""
    calls: list[dict[str, object]] = []

    def capture(**kwargs: object) -> object:
        calls.append(kwargs)
        return types.SimpleNamespace(get=lambda *_args, **_kwargs: types.SimpleNamespace(json=lambda: {"imdata": []}))

    monkeypatch.setattr(aci, "AciApiClient", capture)
    return calls


def _build(target: str, settings: dict[str, object]) -> AciAdapter:
    config = SyncConfig(
        name="aci-client-settings",
        source=SyncAdapter(name="aci", settings=settings),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        schema_mapping=[],
    )
    return AciAdapter(target=target, adapter=SyncAdapter(name="aci", settings=settings), config=config)


def _values(call: dict[str, object]) -> dict[str, object]:
    return {
        "url": str(call["base_url"]).removesuffix("/api/"),
        "username": call["username"],
        "password": call["password"],
    }


@pytest.mark.parametrize("target", ["source", "destination"])
def test_a_registered_run_builds_the_client_from_its_settings_only(
    observed: list[dict[str, object]], target: str
) -> None:
    _build(target, {**SETTINGS, REGISTERED_CONTEXT: True})

    assert [_values(call) for call in observed] == [
        {"url": "https://registered-aci.invalid", "username": "registered-user", "password": "registered-pass"}
    ]


def test_without_the_mark_of_a_registered_run_the_environment_comes_first(observed: list[dict[str, object]]) -> None:
    _build("source", dict(SETTINGS))

    assert [_values(call) for call in observed] == [
        {"url": "https://ambient-aci.invalid", "username": "ambient-user", "password": "ambient-pass"}
    ]


def test_a_registered_run_ignores_the_tls_verification_of_the_worker_environment(
    observed: list[dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`CISCO_APIC_VERIFY` cannot turn off the TLS verification of a registered package."""
    monkeypatch.setenv("CISCO_APIC_VERIFY", "false")

    _build("source", {**SETTINGS, "verify": True, REGISTERED_CONTEXT: True})
    _build("source", {**SETTINGS, REGISTERED_CONTEXT: True})

    assert [call["verify"] for call in observed] == [True, True]


def test_direct_use_keeps_the_environment_first_tls_verification(
    observed: list[dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Direct adapter use keeps its documented `CISCO_APIC_VERIFY` precedence."""
    monkeypatch.setenv("CISCO_APIC_VERIFY", "false")

    _build("source", {**SETTINGS, "verify": True})

    assert [call["verify"] for call in observed] == [False]
