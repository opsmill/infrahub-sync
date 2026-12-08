"""Real bearer credentials captured before the role changes under test."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.service.auth import apply_worker_account
from infrahub_sync.service.credentials import new_api_token
from tests.service.account_api import ADMIN_TOKEN, AccountApi, bearer, build_account_api

if TYPE_CHECKING:
    from pathlib import Path


@dataclass
class RoleAccounts:
    """The service and each actor's already-issued headers, omitted from failure output."""

    api: AccountApi = field(repr=False)
    sessions: dict[str, dict[str, str]] = field(repr=False)
    tokens: dict[str, dict[str, str]] = field(repr=False)


@pytest.fixture(name="role_accounts")
def role_accounts_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RoleAccounts:
    """Create independent manager candidates. Each policy test grants the rights its scenario requires."""
    api = build_account_api(tmp_path, monkeypatch)
    worker = new_api_token()
    apply_worker_account(api.store, worker)
    sessions: dict[str, dict[str, str]] = {}
    tokens = {"admin": bearer(ADMIN_TOKEN), "worker": bearer(worker)}
    for name in ("alice", "manager-one", "manager-two", "disabled", "deleted"):
        if name != "alice":
            api.add(name)
        sessions[name] = api.session_headers(name)
        response = api.call("POST", "/me/tokens", sessions[name], json={"name": "role-test"})
        assert response.status_code == 201
        tokens[name] = bearer(response.json()["token"])

    assert api.call("PATCH", "/accounts/disabled", tokens["admin"], json={"disabled": True}).status_code == 200
    assert api.call("DELETE", "/accounts/deleted", tokens["admin"]).status_code == 200
    return RoleAccounts(api, sessions, tokens)
