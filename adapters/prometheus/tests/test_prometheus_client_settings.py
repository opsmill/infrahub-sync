"""The client that the adapter builds carries the address and the credentials of its settings.

Moved from `tests/configuration/test_registered_adapter_authority.py` of the Sync repository, where it
built the Prometheus module of the Sync package. In a registered run, the settings are the whole
authority: the adapter reads no variable of the worker for an address or a credential. Without the
mark of a registered run, the variables of the environment come first, as in Sync 2.
"""

from __future__ import annotations

import pytest

from infrahub_sync import SyncAdapter, SyncConfig
from infrahub_sync_prometheus.adapter import PrometheusAdapter, PrometheusAPIClient, PrometheusScrapeClient

REGISTERED_CONTEXT = "_infrahub_sync_registered_context"
SETTINGS: dict[str, object] = {
    "url": "https://registered-prometheus.invalid",
    "username": "registered-user",
    "password": "registered-pass",
    "token": "registered-token",
    "auth_method": "bearer",
}
AMBIENT = {
    "PROM_URL": "https://ambient-prometheus.invalid",
    "PROM_USERNAME": "ambient-user",
    "PROM_PASSWORD": "ambient-pass",
    "PROM_TOKEN": "ambient-token",
}
MODES = {"scrape": PrometheusScrapeClient, "api": PrometheusAPIClient}


def _adapter(target: str, settings: dict[str, object]) -> PrometheusAdapter:
    config = SyncConfig(
        name="prometheus-client-settings",
        source=SyncAdapter(name="prometheus", settings=settings),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        schema_mapping=[],
    )
    return PrometheusAdapter(target=target, adapter=SyncAdapter(name="prometheus", settings=settings), config=config)


def _client_values(adapter: PrometheusAdapter) -> dict[str, object]:
    client = adapter.client
    return {
        "url": client.base_url,
        "username": client.username,
        "password": client.password,
        "token": client.api_token,
        "authorization": client.headers.get("Authorization"),
    }


@pytest.fixture(autouse=True)
def _ambient(monkeypatch: pytest.MonkeyPatch) -> None:
    """The worker holds a conflicting address and conflicting credentials in its environment."""
    for name, value in AMBIENT.items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize("target", ["source", "destination"])
@pytest.mark.parametrize("mode", sorted(MODES))
def test_a_registered_run_builds_the_client_from_its_settings_only(mode: str, target: str) -> None:
    adapter = _adapter(target, {**SETTINGS, "mode": mode, REGISTERED_CONTEXT: True})

    assert isinstance(adapter.client, MODES[mode])
    assert _client_values(adapter) == {
        "url": "https://registered-prometheus.invalid",
        "username": "registered-user",
        "password": "registered-pass",
        "token": "registered-token",
        "authorization": "Bearer registered-token",
    }


@pytest.mark.parametrize("mode", sorted(MODES))
def test_a_registered_run_without_a_url_in_its_settings_is_refused(mode: str) -> None:
    settings = {key: value for key, value in SETTINGS.items() if key != "url"}

    with pytest.raises(ValueError, match="Prometheus 'url' must be specified"):
        _adapter("source", {**settings, "mode": mode, REGISTERED_CONTEXT: True})


@pytest.mark.parametrize("mode", sorted(MODES))
def test_without_the_mark_of_a_registered_run_the_environment_comes_first(mode: str) -> None:
    adapter = _adapter("source", {**SETTINGS, "mode": mode})

    assert _client_values(adapter) == {
        "url": "https://ambient-prometheus.invalid",
        "username": "ambient-user",
        "password": "ambient-pass",
        "token": "ambient-token",
        "authorization": "Bearer ambient-token",
    }
