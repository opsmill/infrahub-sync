"""The client that the adapter builds carries the address and the credentials of its settings.

Moved from `tests/configuration/test_registered_adapter_authority.py` of the Sync repository, where it
built the generic REST module of the Sync package (spec 031, T065).

In a registered run, the settings are the whole authority: the adapter reads no variable of the worker
for an address or a credential. Without the mark of a registered run, the variables of the
environment come first, as in Sync 2: the `GENERICRESTAPI_*` names, then the settings. The bare names
`URL`, `ADDRESS`, `TOKEN`, `USERNAME` and `PASSWORD` are never read.
"""

from __future__ import annotations

from typing import Any

import pytest

import infrahub_sync.adapters.genericrestapi as generic_rest
from infrahub_sync import SyncAdapter, SyncConfig
from infrahub_sync.adapters.genericrestapi import GenericrestapiAdapter

REGISTERED_CONTEXT = "_infrahub_sync_registered_context"
SETTINGS = {"url": "https://registered-generic.invalid", "token": "registered-token"}
AMBIENT = {"GENERICRESTAPI_URL": "https://ambient-generic.invalid", "GENERICRESTAPI_TOKEN": "ambient-token"}
PREFIX = "GENERICRESTAPI"
BARE_NAMES = ("URL", "ADDRESS", "TOKEN", "USERNAME", "PASSWORD")
NAMESPACED_NAMES = tuple(f"{PREFIX}_{name}" for name in BARE_NAMES)


@pytest.fixture
def clients(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The arguments of each client that the adapter builds, in order."""
    built: list[dict[str, Any]] = []

    def capture(**kwargs: Any) -> object:  # noqa: ANN401 - the arguments of the client, as the adapter passes them
        built.append(kwargs)
        return object()

    monkeypatch.setattr(generic_rest, "RestApiClient", capture)
    for name in (*BARE_NAMES, *NAMESPACED_NAMES):
        monkeypatch.delenv(name, raising=False)
    return built


def _adapter(settings: dict[str, Any], target: str = "source") -> tuple[GenericrestapiAdapter, SyncAdapter]:
    block = SyncAdapter(name="genericrestapi", settings=settings)
    config = SyncConfig(
        name="genericrestapi-client-settings",
        source=block,
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
    )
    return GenericrestapiAdapter(target=target, adapter=block, config=config), block


def _observed(kwargs: dict[str, Any]) -> dict[str, object]:
    return {"url": str(kwargs["base_url"]).removesuffix("/api/v0"), "token": kwargs["api_token"]}


@pytest.mark.parametrize("target", ["source", "destination"])
def test_a_registered_run_builds_the_client_from_its_settings_only(
    clients: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    for name, value in AMBIENT.items():
        monkeypatch.setenv(name, value)

    _adapter({**SETTINGS, REGISTERED_CONTEXT: True}, target)

    assert [_observed(call) for call in clients] == [
        {"url": "https://registered-generic.invalid", "token": "registered-token"}
    ]


def test_without_the_mark_of_a_registered_run_the_environment_comes_first(
    clients: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in AMBIENT.items():
        monkeypatch.setenv(name, value)

    _adapter(dict(SETTINGS))

    assert [_observed(call) for call in clients] == [
        {"url": "https://ambient-generic.invalid", "token": "ambient-token"}
    ]


def test_registered_basic_authentication_wins_over_the_bare_names(
    clients: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("USERNAME", "ambient-basic-user")
    monkeypatch.setenv("PASSWORD", "ambient-basic-password")

    _adapter(
        {
            "url": "https://registered-generic.invalid",
            "auth_method": "basic",
            "username": "registered-basic-user",
            "password": "registered-basic-password",
            REGISTERED_CONTEXT: True,
        }
    )

    assert [(call["base_url"], call["username"], call["password"]) for call in clients] == [
        ("https://registered-generic.invalid/api/v0", "registered-basic-user", "registered-basic-password")
    ]


@pytest.mark.parametrize("auth_method", ["token", "basic"])
@pytest.mark.parametrize("environment", ["declared", "namespaced", "alias", "bare"])
def test_the_adapter_reads_only_its_own_names_of_the_environment(
    clients: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, auth_method: str, environment: str
) -> None:
    """Declared values survive the bare names; the `GENERICRESTAPI_*` names take precedence."""
    settings = {
        "url": "https://declared-rest.invalid",
        "auth_method": auth_method,
        "token": "declared-token",
        "username": "declared-user",
        "password": "declared-password",
    }
    if environment == "bare":
        for name in BARE_NAMES:
            value = "https://bare-rest.invalid" if name in {"URL", "ADDRESS"} else f"bare-{name.lower()}"
            monkeypatch.setenv(name, value)
    elif environment in {"namespaced", "alias"}:
        url_name = f"{PREFIX}_URL" if environment == "namespaced" else f"{PREFIX}_ADDRESS"
        monkeypatch.setenv(url_name, "https://namespaced-rest.invalid")
        for name in ("TOKEN", "USERNAME", "PASSWORD"):
            value = "namespaced-user" if name == "USERNAME" else f"namespaced-{name.lower()}"
            monkeypatch.setenv(f"{PREFIX}_{name}", value)

    adapter, block = _adapter(dict(settings))

    prefix = "namespaced" if environment in {"namespaced", "alias"} else "declared"
    assert len(clients) == 1
    assert clients[0]["base_url"] == f"https://{prefix}-rest.invalid/api/v0"
    if auth_method == "token":
        assert clients[0]["api_token"] == f"{prefix}-token"
    else:
        assert clients[0]["username"] == f"{prefix}-user"
        assert clients[0]["password"] == f"{prefix}-password"
    # The adapter keeps the settings of the block, and changes none of them.
    assert block.settings == settings
    assert adapter.settings is block.settings
