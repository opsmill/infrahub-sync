"""Exercise the existing sessions and API tokens used in role tests through the served API."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from infrahub_sync.service.auth import StoreAccountResolver
from infrahub_sync.service.permissions import Permission, Role
from tests.service.role_fixtures import role_accounts_fixture  # noqa: F401 - registers the named fixture.

if TYPE_CHECKING:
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
