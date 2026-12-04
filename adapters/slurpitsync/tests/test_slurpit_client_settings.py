"""The client that the adapter builds carries the address and the API key of its settings.

Moved from `tests/configuration/test_registered_adapter_authority.py` of the Sync repository, where it
built the Slurp'it module of the Sync package against a stub of `slurpit`. The adapter reads no
variable of the environment: with or without the mark of a registered run, the settings are the
whole authority. `slurpit.api` accepts no other keyword, so the mark of a registered run must not
reach it; the recorder binds each call to the signature of the installed client.
"""

from __future__ import annotations

import asyncio
import inspect
import types

import pytest

import infrahub_sync_slurpitsync.adapter as slurpit_adapter
from infrahub_sync import SyncAdapter, SyncConfig
from infrahub_sync_slurpitsync.adapter import SlurpitsyncAdapter

REGISTERED_CONTEXT = "_infrahub_sync_registered_context"
SETTINGS: dict[str, object] = {"url": "https://registered-slurpit.invalid", "api_key": "registered-token"}
CLIENT_SIGNATURE = inspect.signature(slurpit_adapter.slurpit.api)


@pytest.fixture
def observed(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    """Replace the Slurp'it client with a recorder of its arguments; its device read returns no device."""
    calls: list[dict[str, object]] = []

    def capture(**kwargs: object) -> object:
        CLIENT_SIGNATURE.bind(**kwargs)
        calls.append(kwargs)

        async def get_devices() -> list[object]:
            await asyncio.sleep(0)
            return []

        return types.SimpleNamespace(device=types.SimpleNamespace(get_devices=get_devices))

    monkeypatch.setattr(slurpit_adapter.slurpit, "api", capture)
    return calls


def _build(target: str, settings: dict[str, object]) -> None:
    config = SyncConfig(
        name="slurpitsync-client-settings",
        source=SyncAdapter(name="slurpitsync", settings=settings),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        schema_mapping=[],
    )
    adapter = SlurpitsyncAdapter(
        target=target, adapter=SyncAdapter(name="slurpitsync", settings=settings), config=config
    )
    adapter.close()


@pytest.mark.parametrize("target", ["source", "destination"])
def test_a_registered_run_builds_the_client_from_its_settings_only(
    observed: list[dict[str, object]], target: str
) -> None:
    _build(target, {**SETTINGS, REGISTERED_CONTEXT: True})

    assert observed == [{"verify": True, "url": "https://registered-slurpit.invalid", "api_key": "registered-token"}]


def test_without_the_mark_of_a_registered_run_the_settings_are_used_too(observed: list[dict[str, object]]) -> None:
    """The adapter reads no variable of the environment, so the values are the same as in a registered run."""
    _build("source", dict(SETTINGS))

    assert observed == [{"verify": True, "url": "https://registered-slurpit.invalid", "api_key": "registered-token"}]


def test_the_setting_verify_ssl_reaches_the_client_as_verify(observed: list[dict[str, object]]) -> None:
    _build("source", {**SETTINGS, "verify_ssl": False, REGISTERED_CONTEXT: True})

    assert [call["verify"] for call in observed] == [False]
