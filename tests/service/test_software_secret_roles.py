"""Software and credential management use independent, additive permissions on both stores."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from infrahub_sync.account_roles import Role
from tests.configuration.validation_configurations import credential_configuration_data
from tests.helpers.stored_credentials import TEST_ENCRYPTION_KEY, create_stored_credential_names
from tests.product_store.test_contract import _projection_profile
from tests.service.account_api import build_account_api

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service.account_api import AccountApi


@pytest.fixture(params=["local", pytest.param("postgresql", marks=pytest.mark.integration)])
def api(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[AccountApi]:
    for store in _projection_profile(request.param, tmp_path, "delegated adapter and credential operations"):
        yield build_account_api(tmp_path, monkeypatch, projection=store, credential_key=TEST_ENCRYPTION_KEY)


def test_manager_creates_rotates_describes_and_deletes_without_receiving_values(api: AccountApi) -> None:
    actor = api.identifier("alice")
    api.store.set_account_role(actor, Role.CREDENTIAL_MANAGER, granted=True)
    session = api.session_headers("alice")
    marker = "delegation-canary-value"
    path = "/credentials/netbox-token"
    changes = [
        ("POST", "/credentials", {"name": "netbox-token", "token": marker}, 201),
        ("PUT", f"{path}/value", {"token": marker + "-rotated"}, 200),
        ("PATCH", path, {"description": "Lab import"}, 200),
    ]
    for method, route, body, status in changes:
        response = api.client.request(method, route, headers={**session, "Idempotency-Key": method}, json=body)
        assert response.status_code == status
        assert marker not in response.text
    for route in (path, "/credentials"):
        metadata = api.client.get(route, headers=session)
        assert metadata.status_code == 200
        assert marker not in metadata.text
    assert api.client.get(path, headers=session).json()["revision"] == 2
    for route in ("/worker/runs/known/credentials",):
        refused = api.client.post(route, headers=session, json={})
        assert refused.status_code == 403
        assert marker not in refused.text
    assert api.client.post("/configs", headers={**session, "Idempotency-Key": "publish"}, json={}).status_code == 403
    create_stored_credential_names(api.store, "infrahub-token")
    root = api.token_headers("root")
    sync_configuration = credential_configuration_data()
    created = api.client.post(
        "/configs", headers={**root, "Idempotency-Key": "create"}, json={"configuration": sync_configuration}
    )
    assert created.status_code == 201
    version = created.json()["version"]
    delete_headers = {**session, "Idempotency-Key": "delete"}
    in_use = api.client.delete(path, headers=delete_headers)
    assert in_use.status_code == 409
    assert in_use.json()["error"]["details"]["configurations"] == [version["config_id"]]
    create_stored_credential_names(api.store, "replacement")
    sync_configuration["configuration"]["source"]["credential"] = "replacement"
    revised = api.client.post(
        f"/configs/{version['config_id']}/versions",
        headers={**root, "Idempotency-Key": "revise"},
        json={"configuration": sync_configuration, "reason": "replace credential"},
    )
    assert revised.status_code == 201
    assert api.client.delete(path, headers=delete_headers).status_code == 204
    assert marker not in str(api.events())


def test_independent_grants_allow_install_and_keep_removal_and_adapter_sources_for_administrators(
    api: AccountApi,
) -> None:
    actor = api.identifier("alice")
    token = api.token_headers("alice")
    install = "/adapters/install/adapter-source"
    key = {**token, "Idempotency-Key": "install"}
    body = {"adapter_source": "acme", "reference": "v1.0.0", "directory": "adapters/acme", "reason": "new"}
    api.store.set_account_role(actor, Role.CREDENTIAL_MANAGER, granted=True)
    refused = api.client.post(install, headers=key, json=body)
    assert refused.status_code == 403
    assert refused.json()["error"]["details"] == {"permission": "manage-adapters"}
    api.store.set_account_role(actor, Role.CREDENTIAL_MANAGER, granted=False)
    api.store.set_account_role(actor, Role.ADAPTER_MANAGER, granted=True)
    # The permission check passes; the install then names an adapter source that does not exist.
    passed = api.client.post(install, headers=key, json=body)
    assert (passed.status_code, passed.json()["error"]["code"]) == (404, "adapter-source-not-found")
    cred = {"name": "selected", "token": "test-field-value"}
    assert api.client.post("/credentials", headers=key, json=cred).status_code == 403
    assert api.client.post("/configs", headers=key, json={}).status_code == 403
    # Adapter sources hold repository tokens: their routes stay with administrators.
    assert api.client.get("/adapter-sources", headers=token).status_code == 403
    assert api.client.post("/adapter-sources", headers=key, json={}).status_code == 403
    removal = api.client.delete("/adapters/sample/versions/1.0.0", headers=key, params={"reason": "remove"})
    assert removal.status_code == 403
    assert removal.json()["error"]["details"] == {"permission": "delete-adapter-versions"}
    api.store.set_account_role(actor, Role.CREDENTIAL_MANAGER, granted=True)
    assert api.client.post("/credentials", headers={**token, "Idempotency-Key": "cred"}, json=cred).status_code == 201
    api.store.set_account_role(actor, Role.ADAPTER_MANAGER, granted=False)
    assert api.client.post(install, headers={**token, "Idempotency-Key": "again"}, json=body).status_code == 403
