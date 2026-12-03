"""The credential of a registered run: taken from the settings that Sync released, never from the environment.

These tests are for the code that the project added to its copy of the Webex client. The module
`infrahub_sync/adapters/webex_client.py` of the Sync package did not have it; it left the Sync package
with T069.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import Mock

import pytest
import requests

from infrahub_sync import SyncConfig
from infrahub_sync.configuration.credentials import is_registered_context
from infrahub_sync_webex import client as webex_client
from infrahub_sync_webex.adapter import WebexAdapter
from infrahub_sync_webex.client import WebexClient

REGISTERED_MARKER = "_infrahub_sync_registered_context"
RELEASED_TOKEN = "released-access-value"  # noqa: S105 - a fake value
AMBIENT = {
    "WEBEX_TOKEN": "ambient-access-value",
    "WEBEX_CLIENT_ID": "ambient-client-value",
    "WEBEX_CLIENT_SECRET": "ambient-secret-value",
    "WEBEX_REFRESH_TOKEN": "ambient-refresh-value",
    "WEBEX_ORG_ID": "ambient-org-value",
}


def registered(**settings: Any) -> dict[str, Any]:  # noqa: ANN401 - any setting value
    """The settings of a registered run: Sync adds the marker and the released credential setting."""
    assert is_registered_context({REGISTERED_MARKER: True})
    return {REGISTERED_MARKER: True, **settings}


def response(payload: object, status: int = 200) -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(payload).encode()
    return result


@pytest.fixture(name="ambient")
def _ambient_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    """The environment of the worker holds other credentials: a registered run must not take them."""
    for name, value in AMBIENT.items():
        monkeypatch.setenv(name, value)


@pytest.fixture(name="no_environment_read")
def _no_environment_read_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test when the client reads an environment variable."""

    def refuse(name: str) -> str:
        pytest.fail(f"the client read the environment variable {name}")

    monkeypatch.setattr(webex_client, "environment_value", refuse)


@pytest.fixture(name="http")
def _http_fixture(monkeypatch: pytest.MonkeyPatch) -> Mock:
    mock = Mock(return_value=response({"items": []}))
    monkeypatch.setattr(requests, "request", mock)
    monkeypatch.setattr(webex_client.time, "sleep", Mock())
    return mock


@pytest.mark.usefixtures("ambient", "no_environment_read")
def test_registered_run_sends_the_released_token(http: Mock) -> None:
    client = WebexClient(registered(token=RELEASED_TOKEN))

    client.get("/v1/devices")

    assert http.call_args.kwargs["headers"]["Authorization"] == f"Bearer {RELEASED_TOKEN}"
    assert client.options.auth_method == "token"
    assert not [value for value in AMBIENT.values() if value in str(http.call_args)]


@pytest.mark.usefixtures("ambient", "no_environment_read")
def test_registered_run_does_not_renew_the_token_after_401(http: Mock) -> None:
    """The method is `token`: no request goes to the token endpoint."""
    http.return_value = response({}, 401)
    client = WebexClient(registered(token=RELEASED_TOKEN))

    with pytest.raises(ValueError, match="HTTP 401: authentication failed"):
        client.get("/v1/devices")

    assert [call.args[0] for call in http.call_args_list] == ["GET"]


@pytest.mark.usefixtures("ambient", "no_environment_read")
def test_registered_run_redacts_the_released_token(http: Mock) -> None:
    http.return_value = response({"message": f"bad value {RELEASED_TOKEN}"}, 400)
    client = WebexClient(registered(token=RELEASED_TOKEN))

    with pytest.raises(ValueError) as error:
        client.get("/v1/devices")

    assert RELEASED_TOKEN not in str(error.value)
    assert "[redacted]" in str(error.value)


@pytest.mark.usefixtures("ambient", "no_environment_read")
@pytest.mark.parametrize(
    "settings",
    [
        pytest.param({}, id="absent"),
        pytest.param({"token": ""}, id="empty"),
        pytest.param({"token": 7}, id="another-type"),
        pytest.param({"token": None}, id="null"),
    ],
)
def test_registered_run_names_the_setting_that_has_no_value_and_takes_none_from_the_environment(
    settings: dict[str, Any], http: Mock
) -> None:
    with pytest.raises(ValueError, match="gives no value for the setting token") as error:
        WebexClient(registered(**settings))

    assert not [value for value in AMBIENT.values() if value in str(error.value)]
    http.assert_not_called()


@pytest.mark.usefixtures("ambient", "no_environment_read")
@pytest.mark.parametrize(
    "settings",
    [
        pytest.param({"auth_method": "service_app"}, id="no-value"),
        pytest.param({"auth_method": "service_app", "token": RELEASED_TOKEN}, id="with-a-released-token"),
        pytest.param(
            {
                "auth_method": "service_app",
                "client_id": "stated-client-value",
                "client_secret": "stated-secret-value",
                "refresh_token": "stated-refresh-value",
            },
            id="with-the-three-values",
        ),
    ],
)
def test_registered_run_refuses_the_service_app(settings: dict[str, Any], http: Mock) -> None:
    """A stored credential cannot hold the three values, and the environment is not a source."""
    with pytest.raises(ValueError, match="auth_method service_app is not available in a registered") as error:
        WebexClient(registered(**settings))

    assert not [value for value in (*AMBIENT.values(), RELEASED_TOKEN) if value in str(error.value)]
    assert "stated-" not in str(error.value)
    http.assert_not_called()


@pytest.mark.usefixtures("ambient", "no_environment_read")
@pytest.mark.parametrize("name", ["token_env", "client_id_env", "client_secret_env", "refresh_token_env"])
def test_registered_run_refuses_a_setting_that_names_an_environment_variable(name: str, http: Mock) -> None:
    with pytest.raises(ValueError, match="not available in a registered configuration package") as error:
        WebexClient(registered(token=RELEASED_TOKEN, **{name: "WEBEX_ORG_ID"}))

    assert name in str(error.value)
    assert "WEBEX_ORG_ID" not in str(error.value)
    http.assert_not_called()


@pytest.mark.usefixtures("ambient", "no_environment_read")
@pytest.mark.parametrize(
    "settings",
    [
        pytest.param({"org_id": {"env": "WEBEX_ORG_ID"}}, id="org-id"),
        pytest.param({"params": {"orgId": {"env": "WEBEX_ORG_ID"}}}, id="source-parameter"),
        pytest.param({"params": {"type": [{"env": "WEBEX_ORG_ID"}]}}, id="parameter-list"),
        pytest.param({"resources": {"Record": {"params": {"orgId": {"env": "WEBEX_ORG_ID"}}}}}, id="resource"),
    ],
)
def test_registered_run_refuses_an_environment_reference(settings: dict[str, Any], http: Mock) -> None:
    with pytest.raises(ValueError, match="an env reference is not available in a registered") as error:
        WebexClient(registered(token=RELEASED_TOKEN, **settings))

    assert AMBIENT["WEBEX_ORG_ID"] not in str(error.value)
    http.assert_not_called()


@pytest.mark.usefixtures("ambient", "no_environment_read")
def test_registered_run_keeps_the_other_settings_and_a_parent_reference() -> None:
    client = WebexClient(
        registered(
            token=RELEASED_TOKEN,
            org_id="invented-org-a",
            page_size=50,
            resources={"Record": {"parent": "Site", "params": {"locationId": {"parent": "id"}}}},
        )
    )

    assert client.options.org_id == "invented-org-a"
    assert client.options.page_size == 50
    assert client.options.resources["Record"].params == {"locationId": {"parent": "id"}}


@pytest.mark.usefixtures("ambient", "no_environment_read")
@pytest.mark.parametrize(
    "settings",
    [
        pytest.param({"unknown": 1}, id="unknown-setting"),
        pytest.param({"auth_method": "basic"}, id="unknown-method"),
        pytest.param({"client_id": "stated-client-value"}, id="service-app-setting"),
    ],
)
def test_registered_run_refuses_what_direct_use_refuses(settings: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="invalid source settings"):
        WebexClient(registered(token=RELEASED_TOKEN, **settings))


@pytest.mark.usefixtures("ambient", "no_environment_read")
def test_registered_run_builds_the_adapter_from_the_settings_that_sync_gives(http: Mock) -> None:
    config = SyncConfig.model_validate(
        {
            "name": "registered-webex",
            "source": {"name": "webex", "settings": registered(token=RELEASED_TOKEN)},
            "destination": {"name": "infrahub"},
            "schema_mapping": [
                {"name": "Record", "mapping": "/v1/example", "fields": [{"name": "name", "mapping": "displayName"}]}
            ],
        }
    )

    adapter = WebexAdapter("source", config.source, config)
    adapter.client.get("/v1/example")

    assert http.call_args.kwargs["headers"]["Authorization"] == f"Bearer {RELEASED_TOKEN}"


@pytest.mark.usefixtures("ambient")
def test_direct_use_still_reads_the_environment_and_refuses_a_credential_setting(http: Mock) -> None:
    """Outside a registered run nothing changes."""
    client = WebexClient({"org_id": {"env": "WEBEX_ORG_ID"}})
    client.get("/v1/devices")

    assert http.call_args.kwargs["headers"]["Authorization"] == f"Bearer {AMBIENT['WEBEX_TOKEN']}"
    assert client.options.org_id == AMBIENT["WEBEX_ORG_ID"]
    for name in ("token", "client_id", "client_secret", "refresh_token"):
        with pytest.raises(ValueError, match="invalid source settings"):
            WebexClient({name: "stated-in-the-settings"})
    # The marker must be the value `True`: any other value is an unknown setting.
    with pytest.raises(ValueError, match="invalid source settings"):
        WebexClient({REGISTERED_MARKER: "yes", "token": RELEASED_TOKEN})


@pytest.mark.usefixtures("ambient")
def test_direct_use_still_refreshes_a_service_app_from_the_environment(http: Mock) -> None:
    http.side_effect = [
        response({"access_token": "refreshed-access-value", "expires_in": 3600}),
        response({"items": []}),
    ]
    client = WebexClient({"auth_method": "service_app"})

    client.get("/v1/devices")

    refresh, read = http.call_args_list
    assert refresh.kwargs["data"]["client_id"] == AMBIENT["WEBEX_CLIENT_ID"]
    assert read.kwargs["headers"]["Authorization"] == "Bearer refreshed-access-value"
