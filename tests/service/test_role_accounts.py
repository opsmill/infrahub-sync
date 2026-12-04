"""Exercise the existing sessions and API tokens used in role tests through the served API."""

from __future__ import annotations

import socket
from threading import Thread
from typing import TYPE_CHECKING

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

import uvicorn
from fastapi import FastAPI

from infrahub_sync.client import RoleChangeRequest, SyncClient
from infrahub_sync.service.auth import StoreAccountResolver
from infrahub_sync.service.permissions import Permission, Role
from tests.product_store.test_contract import _projection_profile
from tests.service.account_api import ADMIN_TOKEN, PASSWORD, build_account_api
from tests.service.role_fixtures import role_accounts_fixture  # noqa: F401 - registers the named fixture.

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection
    from tests.service.role_fixtures import RoleAccounts


@pytest.mark.parametrize("kind", ["sessions", "tokens"])
def test_existing_credentials_identify_independent_actors(role_accounts: RoleAccounts, kind: str) -> None:
    headers = role_accounts.sessions if kind == "sessions" else role_accounts.tokens
    for name in ("alice", "manager-one", "manager-two"):
        response = role_accounts.api.call("GET", "/me", headers[name])
        assert response.status_code == 200
        assert response.json()["actor"] == name
        assert response.json()["administrator"] is False
    for name in ("disabled", "deleted"):
        assert role_accounts.api.call("GET", "/me", headers[name]).status_code == 401


def test_environment_account_headers_resolve_independently(role_accounts: RoleAccounts) -> None:
    admin = role_accounts.api.call("GET", "/me", role_accounts.tokens["admin"])
    assert admin.status_code == 200
    assert admin.json()["actor"] == "admin"
    assert admin.json()["roles"] == []
    assert admin.json()["permissions"] == sorted(Permission)
    assert admin.json()["administrator"] is True
    worker = role_accounts.api.call("GET", "/me", role_accounts.tokens["worker"])
    assert worker.status_code == 403


@pytest.mark.parametrize("kind", ["sessions", "tokens"])
def test_already_issued_credentials_report_live_assignments(role_accounts: RoleAccounts, kind: str) -> None:
    api = role_accounts.api
    headers = (role_accounts.sessions if kind == "sessions" else role_accounts.tokens)["alice"]
    account_id = api.identifier("alice")

    def identity() -> dict[str, object]:
        response = api.call("GET", "/me", headers)
        assert response.status_code == 200
        assert response.json()["actor"] == "alice"
        return response.json()

    assert identity()["permissions"] == []
    assert api.store.set_account_role(account_id, Role.CREDENTIAL_MANAGER, granted=True)
    assert api.store.set_account_role(account_id, Role.ADAPTER_MANAGER, granted=True)
    current = identity()
    assert current["roles"] == ["adapter-manager", "credential-manager"]
    assert current["permissions"] == [
        "manage-adapters",
        "manage-credentials",
        "read-adapter-builds",
        "read-adapters",
        "read-credentials",
    ]
    assert api.store.set_account_role(account_id, Role.ADAPTER_MANAGER, granted=False)
    assert identity()["permissions"] == ["manage-credentials", "read-credentials"]


def test_background_actor_uses_the_same_live_rights(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    resolver = StoreAccountResolver(api.store, idle_seconds=600)
    actor = api.identifier("alice")
    assert api.store.set_account_role(actor, Role.APPLIER, granted=True)
    principal = resolver.principal_of(actor)
    assert principal is not None
    assert principal.name == "alice"
    assert Permission.APPLY in principal.permissions
    assert api.store.set_account_role(actor, Role.APPLIER, granted=False)
    principal = resolver.principal_of(actor)
    assert principal is not None
    assert not principal.permissions
    assert api.store.disable_account(actor)
    assert resolver.principal_of(actor) is None
    worker = resolver.principal_of(api.identifier("worker"))
    assert worker is not None
    assert worker.worker
    assert not worker.permissions


@pytest.mark.parametrize("kind", ["sessions", "tokens"])
def test_direct_role_decision_changes_existing_http_access(role_accounts: RoleAccounts, kind: str) -> None:
    api = role_accounts.api
    subject = getattr(role_accounts, kind)["alice"]
    admin = role_accounts.tokens["admin"]
    url = "/accounts/alice/role-changes"
    grant = {"action": "grant", "role": "viewer"}
    revoke = {"action": "revoke", "role": "viewer"}

    assert api.call("GET", "/configs", subject).status_code == 403
    answer = api.call("POST", url, {**admin, "Idempotency-Key": "first"}, json=grant)
    assert answer.status_code == 200
    assert answer.json() == {"name": "alice", "state": "applied", **grant}
    assert api.call("GET", "/configs", subject).status_code == 200
    assert api.call("GET", "/accounts/alice", admin).json()["roles"] == ["viewer"]
    assert api.call("GET", "/events", subject).status_code == 403
    assert api.call("POST", url, {**admin, "Idempotency-Key": "first"}, json=revoke).status_code == 409
    assert api.call("POST", url, {**admin, "Idempotency-Key": "second"}, json=revoke).status_code == 200
    assert api.call("POST", url, {**admin, "Idempotency-Key": "first"}, json=grant).json() == answer.json()
    assert api.call("GET", "/configs", subject).status_code == 403
    assert api.call("GET", "/me", subject).json()["permissions"] == []
    changes = [e for e in api.events() if e.event_type == "infrahub_sync.account.role_changed"]
    assert sorted(e.operation for e in changes) == ["grant-viewer", "revoke-viewer"]
    assert all(e.actor == api.identifier("admin") for e in changes)


@pytest.mark.parametrize("target", ["admin", "worker", "root", "disabled"])
def test_direct_role_decision_protects_accounts(role_accounts: RoleAccounts, target: str) -> None:
    answer = role_accounts.api.call(
        "POST",
        f"/accounts/{target}/role-changes",
        {**role_accounts.tokens["admin"], "Idempotency-Key": "refuse"},
        json={"action": "grant", "role": "viewer"},
    )
    assert answer.status_code == 403
    assert not role_accounts.api.call("GET", f"/accounts/{target}", role_accounts.tokens["admin"]).json()["roles"]


def test_custody_checked_for_grants_and_promotions(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    admin = role_accounts.tokens["admin"]
    manager = api.identifier("manager-one")
    target = api.store.create_account(name="provisioned", password_hash=None, custodian_id=manager)
    request = {"action": "grant", "role": "planner"}
    path = "/accounts/provisioned/role-changes"
    headers = {**admin, "Idempotency-Key": "delegate"}
    for answer in (
        api.call("POST", path, headers, json=request),
        api.call("PATCH", "/accounts/provisioned", admin, json={"administrator": True, "disabled": True}),
    ):
        assert answer.status_code == 409
        assert answer.json()["error"]["code"] == "account-handoff-required"
    assert api.store.lookup_account(target.account_id) == target
    assert api.store.set_account_role(manager, Role.PLANNER, granted=True)
    assert api.call("POST", path, headers, json=request).status_code == 200
    assert api.store.disable_account(manager)
    assert api.call("POST", path, headers, json=request).status_code == 409


def test_denials_precede_key_or_secret_dependent_checks(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    subject = role_accounts.tokens["alice"]
    path = "/configs/secret-in-path/versions/1/validate"
    answer = api.call("POST", path, subject, params={"branch": "untrusted"})
    assert answer.status_code == 403
    assert api.call("POST", "/runs", subject, json={}).status_code == 403
    assert api.call("POST", "/accounts/alice/role-changes", subject, json={}).status_code == 403
    assert api.call("GET", "/runs/foo/logs", subject).status_code == 403
    assert "secret-in-path" not in api.stored_text()
    assert all(e.actor == api.identifier("alice") for e in api.refusals("refused-authorization"))


def test_unclassified_route_fails_closed_even_without_local_dependencies(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    application = api.client.app

    assert isinstance(application, FastAPI)

    @application.get("/undeclared")
    def undeclared() -> str:
        pytest.fail("the undeclared handler ran")

    assert api.call("GET", "/undeclared").status_code == 401
    assert api.call("GET", "/undeclared", role_accounts.tokens["admin"]).status_code == 403
    assert api.refusals("refused-authorization")[-1].operation == "unclassified-operation"


@pytest.fixture(params=["local", "postgresql"])
def grant_projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "role decisions through real HTTP")


@pytest.mark.integration
def test_grant_and_revoke_over_loopback_http(
    grant_projection: ProductProjection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = build_account_api(tmp_path, monkeypatch, projection=grant_projection)
    site = FastAPI()
    site.mount("/api", api.client.app)
    server = uvicorn.Server(uvicorn.Config(site, log_config=None, access_log=False))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        address = f"http://127.0.0.1:{listener.getsockname()[1]}"
        try:
            with SyncClient(address, ADMIN_TOKEN) as admin:
                session = admin.sign_in("alice", PASSWORD)
                with SyncClient(address, session.token) as alice:
                    assert alice.me().permissions == ()
                    grant = RoleChangeRequest(role=Role.VIEWER, action="grant")
                    assert admin.change_account_role("alice", grant, idempotency_key="first").state == "applied"
                    assert Permission.READ_RUNS in alice.me().permissions
                    assert admin.get_account("alice").roles == (Role.VIEWER,)
                    revoke = RoleChangeRequest(role=Role.VIEWER, action="revoke")
                    assert admin.change_account_role("alice", revoke).state == "applied"
                    assert alice.me().permissions == ()
        finally:
            server.should_exit = True
            thread.join(timeout=10)
        assert not thread.is_alive()
