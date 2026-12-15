"""Configuration publishing, catalog reads and current authorization through the Sync API."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from infrahub_sync.account_roles import Role
from tests.adapter_files.archives import adapter_members, zip_bytes
from tests.configuration.validation_configurations import credential_configuration_data, sync_configuration
from tests.declaration_sources import project_declaration, use_adapter_code
from tests.helpers.stored_credentials import create_stored_credential_names
from tests.product_store.sample_adapters import install_adapter_file, install_samples
from tests.product_store.test_contract import _projection_profile
from tests.service.account_api import build_account_api

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service.account_api import AccountApi


@pytest.fixture(params=["local", pytest.param("postgresql", marks=pytest.mark.integration)])
def role_api(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[AccountApi]:
    for store in _projection_profile(request.param, tmp_path, "configuration publishing"):
        yield build_account_api(tmp_path, monkeypatch, projection=store, alice_roles=(Role.CONFIGURATION_MANAGER,))


@pytest.mark.registered_declarations_only
def test_manager_publishes_two_configurations_and_an_account_without_a_role_reads_their_attribution(
    role_api: AccountApi,
) -> None:
    api = role_api
    alice = api.session_headers("alice")
    api.add("reviewer")
    viewer = api.token_headers("reviewer")
    for adapter in ("netbox", "nautobot"):
        declaration = project_declaration(adapter)
        install_adapter_file(api.store, zip_bytes(adapter_members(**declaration.model_dump(mode="json"))))
        data = credential_configuration_data(f"from-{adapter}")
        source = data["configuration"]["source"]
        source.update(name=adapter, credential=f"{adapter}-read")
        source["settings"]["url"] = f"https://{adapter}.example.test"
        create_stored_credential_names(api.store, source["credential"], "infrahub-token")
        check = api.client.post("/configs/validate", headers=alice, json={"configuration": data})
        assert check.status_code == 200
        assert check.json()["configuration_checksum"] == sync_configuration(data).checksum()
        assert check.json()["declared_content"] == sync_configuration(data).declared_content()
        headers = {**alice, "Idempotency-Key": f"register-{adapter}"}
        body = {"configuration": data, "reason": "first import"}
        published = api.client.post("/configs", headers=headers, json=body)
        assert published.status_code == 201
        assert published.json()["version"]["validated_with"] == [{"name": adapter, "version": declaration.version}]
        assert api.client.post("/configs", headers=headers, json=body).json() == published.json()
        versions = f"/configs/{published.json()['configuration']['config_id']}/versions"
        source["settings"]["url"] += "/v2"
        revised = api.client.post(versions, headers={**alice, "Idempotency-Key": f"update-{adapter}"}, json=body)
        assert revised.status_code == 201
        assert api.client.post(f"{versions}/2/validate", headers=alice).status_code == 200
        assert (
            api.client.get(f"{versions}/2", headers=viewer).json()["declared_content"]
            == sync_configuration(data).declared_content()
        )
        summaries = api.client.get(versions, headers=viewer).json()["items"]
        assert [(item["registry_version"], item["registered_by"]) for item in summaries] == [(2, "alice"), (1, "alice")]
    assert {item["name"] for item in api.client.get("/configs", headers=viewer).json()["items"]} == {
        "from-netbox",
        "from-nautobot",
    }


@pytest.mark.parametrize("role", [None, Role.CONFIGURATION_MANAGER])
def test_every_account_reads_configurations_with_or_without_a_role(role_api: AccountApi, role: Role | None) -> None:
    api = role_api
    operator = api.add("operator")
    token = api.token_headers("operator")
    if role:
        api.store.set_account_role(operator.account_id, role, granted=True)
    install_samples(api.store)
    create_stored_credential_names(api.store, "netbox-read")
    version = api.register()
    assert api.create_run(api.token_headers("root")).status_code == 202
    path = f"/configs/{version['config_id']}"
    me = api.call("GET", "/me", token).json()
    assert me["actor"] == "operator"
    assert me["roles"] == ([role.value] if role else [])
    # Every signed-in account views configurations, adapters, stored credentials and runs, with or without a role.
    for endpoint in (
        "/configs",
        path,
        f"{path}/versions",
        f"{path}/versions/1",
        "/adapters",
        "/adapters/sample",
        "/adapters/sample/history",
        "/adapters/sample/versions/1.1.0",
        "/credentials",
        "/credentials/netbox-read",
        "/runs",
    ):
        assert api.client.get(endpoint, headers=token).status_code == 200, endpoint
    assert api.client.get(f"{path}/versions", headers=token).json()["items"][0]["latest_run"] is not None


def test_revocation_precedes_validation_and_idempotent_replay(
    role_api: AccountApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = role_api
    schema_read = Mock()
    use_adapter_code(monkeypatch, "infrahub", destination_schema_accessor=schema_read, destination_access_accessor=None)
    session, token = api.session_headers("alice"), api.token_headers("alice")
    data = credential_configuration_data()
    create_stored_credential_names(api.store, "netbox-token", "infrahub-token")
    body = {"configuration": data, "reason": "publish"}
    key = {"Idempotency-Key": "stale-session"}
    published = api.client.post("/configs", headers={**session, **key}, json=body)
    assert published.status_code == 201
    versions = f"/configs/{published.json()['configuration']['config_id']}/versions"
    api.store.set_account_role(api.identifier("alice"), Role.CONFIGURATION_MANAGER, granted=False)
    for actor in (session, token):
        for endpoint in ("/configs", versions, "/configs/validate?branch=main", f"{versions}/1/validate?branch=main"):
            assert api.client.post(endpoint, headers={**actor, **key}, json=body).status_code == 403
    schema_read.assert_not_called()


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/adapters/install/adapter-source", {}),
        ("PUT", "/credentials/netbox-read/value", {"token": "unused"}),
    ],
)
def test_publishing_does_not_authorize_other_work(
    role_api: AccountApi, method: str, path: str, body: dict[str, str]
) -> None:
    headers = {**role_api.token_headers("alice"), "Idempotency-Key": "denied"}
    assert role_api.client.request(method, path, headers=headers, json=body).status_code == 403
