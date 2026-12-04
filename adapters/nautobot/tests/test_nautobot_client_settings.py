"""The real `pynautobot` client that the adapter builds carries the url and the token of its settings.

Moved from `tests/compose/test_source_credentials.py` of the Sync repository, where it built the
Nautobot module of the Sync package. In a registered run, the settings are the whole authority: the
adapter reads no variable of the worker for an address or a credential.

`pynautobot.api()` asks for the API version while it builds the client and returns no client
without it. That one request is answered with a fixed document; any other request fails the test.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import requests

from infrahub_sync import SyncAdapter, SyncConfig
from infrahub_sync_nautobot.adapter import NautobotAdapter

if TYPE_CHECKING:
    from collections.abc import Mapping

DECLARED_URL = "https://nautobot.declared.invalid"
DECLARED_TOKEN = "declared-token-for-a-test-only"  # noqa: S105 - a value of this test, not a secret
AMBIENT_URL = "https://nautobot.ambient.invalid"
AMBIENT_TOKEN = "ambient-token-for-a-test-only"  # noqa: S105 - a value of this test, not a secret
REGISTERED_CONTEXT = "_infrahub_sync_registered_context"
VERSION_URL = f"{DECLARED_URL}/api/"


def _config(settings: dict[str, object]) -> SyncConfig:
    return SyncConfig(
        name="nautobot-client-settings",
        source=SyncAdapter(name="nautobot", settings=settings),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        schema_mapping=[],
    )


@pytest.fixture(autouse=True)
def _ambient(monkeypatch: pytest.MonkeyPatch) -> None:
    """The worker holds a conflicting address and token in its environment."""
    monkeypatch.setenv("NAUTOBOT_ADDRESS", AMBIENT_URL)
    monkeypatch.setenv("NAUTOBOT_URL", AMBIENT_URL)
    monkeypatch.setenv("NAUTOBOT_TOKEN", AMBIENT_TOKEN)


@pytest.fixture
def version_requests(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str | None]]:
    """Answer the version request of the client, and record the URL and the `Authorization` header of each request."""
    seen: list[tuple[str, str | None]] = []

    def version_only_get(
        session: requests.Session,
        url: str,
        *args: object,
        headers: Mapping[str, str] | None = None,
        **kwargs: object,
    ) -> requests.Response:
        del args, kwargs
        sent = {**dict(session.headers), **dict(headers or {})}
        seen.append((url, sent.get("Authorization")))
        if url != VERSION_URL:
            message = "the adapter requested something other than the declared version document"
            raise AssertionError(message)
        answer = requests.Response()
        answer.status_code = 200
        answer.url = url
        answer.headers["API-Version"] = "2.4"
        answer._content = b"{}"
        return answer

    monkeypatch.setattr(requests.Session, "get", version_only_get)
    return seen


def test_a_registered_run_builds_the_client_from_its_settings_only(
    version_requests: list[tuple[str, str | None]],
) -> None:
    settings: dict[str, object] = {"url": DECLARED_URL, "token": DECLARED_TOKEN, REGISTERED_CONTEXT: True}
    config = _config(settings)

    adapter = NautobotAdapter(target="source", adapter=config.source, config=config)

    assert adapter.client.base_url == f"{DECLARED_URL}/api"
    assert adapter.client.token == DECLARED_TOKEN
    assert version_requests == [(VERSION_URL, f"Token {DECLARED_TOKEN}")]


def test_a_registered_run_without_a_token_in_its_settings_is_refused(
    version_requests: list[tuple[str, str | None]],
) -> None:
    settings: dict[str, object] = {"url": DECLARED_URL, REGISTERED_CONTEXT: True}
    config = _config(settings)

    with pytest.raises(ValueError, match="Both url and token must be specified"):
        NautobotAdapter(target="source", adapter=config.source, config=config)
    assert version_requests == []
