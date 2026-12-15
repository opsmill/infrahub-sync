"""The configuration routes validate with the active version of the adapter (spec 031, T134, contracts/http-api.md).

"Changes to existing routes": a configuration version is validated with the active version of the
adapter that its source names; the resources carry that active version and the validations; an
install between the validation and the registration answers
``409 config-adapter-changed``; a new version may name another adapter; a refused sync configuration carries
its findings. A request names no adapter version: ``adapter_version`` of
``POST /configs/{config_id}/versions`` is removed (T138).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.account_roles import Role
from infrahub_sync.product_store.adapter_versions import ConfigurationAdapterChangedError
from tests.configuration.validation_configurations import configuration_data
from tests.product_store.sample_adapters import SAMPLE, install_samples, sample_configuration_data
from tests.service.account_api import AccountApi, build_account_api

if TYPE_CHECKING:
    from pathlib import Path

    from httpx import Response

_V100 = {"name": SAMPLE, "version": "1.0.0"}
_V110 = {"name": SAMPLE, "version": "1.1.0"}
# The value of the setting that version 1.1.0 does not allow. No answer may repeat it.
SETTING_VALUE = "setting-value-marker-77aa"
_keys = iter(range(1_000_000))


@pytest.fixture(name="api")
def _api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AccountApi:
    return build_account_api(
        tmp_path,
        monkeypatch,
        alice_roles=(Role.CONFIGURATION_MANAGER,),
    )


def _post(
    api: AccountApi, path: str, body: dict[str, Any], *, account: str = "root", key: str | None = None
) -> Response:
    headers = {**api.token_headers(account), "Idempotency-Key": key or f"config-adapter-{next(_keys)}"}
    return api.client.post(path, headers=headers, json=body)


def _get(api: AccountApi, path: str) -> dict[str, Any]:
    response = api.client.get(path, headers=api.token_headers("alice"))
    assert response.status_code == 200, response.text
    return response.json()


def _register(api: AccountApi, sync_configuration: dict[str, Any]) -> dict[str, Any]:
    response = _post(api, "/configs", {"configuration": sync_configuration})
    assert response.status_code == 201, response.text
    return response.json()


def _version(api: AccountApi, config_id: str, sync_configuration: dict[str, Any], **body: Any) -> Response:  # noqa: ANN401
    return _post(api, f"/configs/{config_id}/versions", {"configuration": sync_configuration, **body})


def _versions(api: AccountApi, config_id: str) -> list[dict[str, Any]]:
    return _get(api, f"/configs/{config_id}/versions")["items"]


# --- The resources ------------------------------------------------------------------------------


def test_a_registered_configuration_shows_the_active_version_and_its_validation(api: AccountApi) -> None:
    install_samples(api.store)

    registered = _register(api, sample_configuration_data())

    config_id = registered["configuration"]["config_id"]
    assert registered["configuration"]["adapter"] == _V110
    assert registered["version"]["validated_with"] == [_V110]
    assert _get(api, f"/configs/{config_id}")["adapter"] == _V110
    assert _get(api, "/configs")["items"][0]["adapter"] == _V110
    assert _get(api, f"/configs/{config_id}/versions/1")["validated_with"] == [_V110]
    assert [item["validated_with"] for item in _versions(api, config_id)] == [[_V110]]


@pytest.mark.registered_declarations_only
@pytest.mark.parametrize("path", ["/configs", "/configs/validate"])
def test_a_configuration_whose_source_adapter_has_no_active_version_is_refused_with_missing_adapter(
    api: AccountApi, path: str
) -> None:
    """The Sync package holds no source adapter to fall back on (spec 031, FR-025, T073)."""
    install_samples(api.store)

    response = _post(api, path, {"configuration": configuration_data()})

    assert _findings(response) == [("missing-adapter", "/configuration/source")]
    assert "'netbox'" in response.json()["error"]["details"]["findings"][0]["message"]
    assert _get(api, "/configs")["items"] == []


# --- A new version ------------------------------------------------------------------------------


def test_a_new_version_is_validated_with_the_version_that_an_install_made_active(api: AccountApi) -> None:
    install_samples(api.store, "1.0.0")
    config_id = _register(api, sample_configuration_data(encoding="utf-8"))["configuration"]["config_id"]
    install_samples(api.store, "1.1.0")

    refused = _version(api, config_id, sample_configuration_data(encoding="utf-8"))
    accepted = _version(api, config_id, sample_configuration_data())

    assert _findings(refused) == [("undeclared-setting", "/configuration/source/settings/encoding")]
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["version"]["validated_with"] == [_V110]
    assert _get(api, f"/configs/{config_id}")["adapter"] == _V110


def test_a_new_version_whose_source_names_another_adapter_is_registered(api: AccountApi) -> None:
    """No `config-uses-another-adapter` (removed on 2026-11-30): the new version is validated for its own adapter."""
    install_samples(api.store)
    config_id = _register(api, sample_configuration_data())["configuration"]["config_id"]

    response = _version(api, config_id, configuration_data("sample-prod"))

    assert response.status_code == 201, response.text
    assert response.json()["version"]["registry_version"] == 2
    assert len(_versions(api, config_id)) == 2


def test_a_new_configuration_does_not_take_an_adapter_version(api: AccountApi) -> None:
    install_samples(api.store)

    response = _post(api, "/configs", {"configuration": sample_configuration_data(), "adapter_version": "1.0.0"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "request-invalid"
    assert _get(api, "/configs")["items"] == []


def test_a_new_version_does_not_take_an_adapter_version(api: AccountApi) -> None:
    """The field is removed (T138): the request is refused as invalid whatever version it names, and nothing is stored."""
    install_samples(api.store)
    config_id = _register(api, sample_configuration_data())["configuration"]["config_id"]

    response = _version(api, config_id, sample_configuration_data("renamed"), adapter_version="1.0.0")

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "request-invalid"
    assert len(_versions(api, config_id)) == 1


def test_an_install_during_the_request_answers_409_and_the_key_can_be_sent_again(
    api: AccountApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The service validated with 1.0.0; an install made 1.1.0 active before the transaction of the store."""
    install_samples(api.store, "1.0.0")
    config_id = _register(api, sample_configuration_data())["configuration"]["config_id"]
    records = api.store._records
    add = records.add_configuration_version
    calls: list[str] = []

    def install_first(*arguments: Any, **named: Any) -> Any:  # noqa: ANN401
        calls.append("add")
        if len(calls) == 1:
            install_samples(api.store, "1.1.0")
        return add(*arguments, **named)

    monkeypatch.setattr(records, "add_configuration_version", install_first)
    body = {"configuration": sample_configuration_data("renamed")}

    refused = _post(api, f"/configs/{config_id}/versions", body, key="config-adapter-race")
    accepted = _post(api, f"/configs/{config_id}/versions", body, key="config-adapter-race")

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "config-adapter-changed"
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["version"]["validated_with"] == [_V110]


def test_a_refused_change_during_the_request_answers_409_and_stores_nothing(
    api: AccountApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_samples(api.store)
    config_id = _register(api, sample_configuration_data())["configuration"]["config_id"]
    records = api.store._records

    def changed(*_arguments: Any, **_named: Any) -> Any:  # noqa: ANN401
        raise ConfigurationAdapterChangedError(config_id)

    monkeypatch.setattr(records, "add_configuration_version", changed)

    refused = _post(api, f"/configs/{config_id}/versions", {"configuration": sample_configuration_data("renamed")})

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "config-adapter-changed"
    assert "send the request again" in refused.json()["error"]["message"]
    assert len(_versions(api, config_id)) == 1


# --- The findings of a refused sync configuration (FR-024, FR-025) -----------------------------------------


def _findings(response: Response) -> list[tuple[str, str]]:
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "configs-validation"
    return [(finding["code"], finding["location"]) for finding in error["details"]["findings"]]


def test_a_refused_registration_carries_its_findings_and_no_value_of_a_setting(api: AccountApi) -> None:
    install_samples(api.store)

    response = _post(api, "/configs", {"configuration": sample_configuration_data(encoding=SETTING_VALUE)})

    assert _findings(response) == [("undeclared-setting", "/configuration/source/settings/encoding")]
    assert SETTING_VALUE not in response.text
    assert _get(api, "/configs")["items"] == []


@pytest.mark.parametrize("path", ["/configs", "/configs/validate"])
def test_a_configuration_that_sets_source_adapter_is_refused_with_the_finding(api: AccountApi, path: str) -> None:
    sync_configuration = configuration_data()
    sync_configuration["configuration"]["source"]["adapter"] = "installed_adapters.netbox"

    response = _post(api, path, {"configuration": sync_configuration})

    assert ("adapter-override-not-supported", "/configuration/source/adapter") in _findings(response)
    assert "installed_adapters.netbox" not in response.text
    assert _get(api, "/configs")["items"] == []


@pytest.mark.parametrize("path", ["/configs", "/configs/validate"])
def test_a_configuration_that_sets_destination_adapter_is_refused_when_it_is_read(api: AccountApi, path: str) -> None:
    """The parser refuses the setting on the destination, as before: no version can hold it."""
    sync_configuration = configuration_data()
    sync_configuration["configuration"]["destination"]["adapter"] = "installed_adapters.infrahub"

    response = _post(api, path, {"configuration": sync_configuration})

    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "configs-request"
    assert _get(api, "/configs")["items"] == []


def test_a_new_version_that_is_refused_carries_its_findings(api: AccountApi) -> None:
    install_samples(api.store)
    config_id = _register(api, sample_configuration_data())["configuration"]["config_id"]

    response = _version(api, config_id, sample_configuration_data(encoding=SETTING_VALUE))

    assert _findings(response) == [("undeclared-setting", "/configuration/source/settings/encoding")]
    assert SETTING_VALUE not in response.text


def test_the_check_of_a_configuration_uses_the_active_version(api: AccountApi) -> None:
    install_samples(api.store)

    refused = _post(api, "/configs/validate", {"configuration": sample_configuration_data(encoding="utf-8")})
    install_samples(api.store, "1.0.0")
    accepted = _post(api, "/configs/validate", {"configuration": sample_configuration_data(encoding="utf-8")})

    assert _findings(refused) == [("undeclared-setting", "/configuration/source/settings/encoding")]
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["findings"] == []


def test_the_validation_of_a_stored_version_uses_the_active_version(api: AccountApi) -> None:
    install_samples(api.store, "1.0.0")
    config_id = _register(api, sample_configuration_data(encoding="utf-8"))["configuration"]["config_id"]
    path = f"/configs/{config_id}/versions/1/validate"

    before = _post(api, path, {})
    install_samples(api.store, "1.1.0")
    after = _post(api, path, {})

    assert before.json()["findings"] == []
    assert [finding["code"] for finding in after.json()["findings"]] == ["undeclared-setting"]
