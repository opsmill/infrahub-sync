"""Exercise the existing sessions and API tokens used in role tests through the served API."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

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
    assert admin.json()["administrator"] is True
    worker = role_accounts.api.call("GET", "/me", role_accounts.tokens["worker"])
    assert worker.status_code == 403
