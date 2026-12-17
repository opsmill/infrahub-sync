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

from infrahub_sync.account_roles import EVERY_ACCOUNT_PERMISSIONS
from infrahub_sync.client import RoleChangeRequest, SyncClient
from infrahub_sync.product_store.models import RelatedResource
from infrahub_sync.service import account_actions
from infrahub_sync.service.auth import StoreAccountResolver
from infrahub_sync.service.permissions import Permission, Role
from infrahub_sync.service.service import ServiceAPIError
from tests.product_store.test_contract import _projection_profile
from tests.service.account_api import ADMIN_TOKEN, NEW_PASSWORD, PASSWORD, WRONG_PASSWORD, bearer, build_account_api
from tests.service.role_fixtures import role_accounts_fixture  # noqa: F401 - registers the named fixture.

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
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

    assert identity()["permissions"] == sorted(EVERY_ACCOUNT_PERMISSIONS)
    assert api.store.set_account_role(account_id, Role.CREDENTIAL_MANAGER, granted=True)
    assert api.store.set_account_role(account_id, Role.ADAPTER_MANAGER, granted=True)
    current = identity()
    assert current["roles"] == ["adapter-manager", "credential-manager"]
    assert current["permissions"] == sorted(EVERY_ACCOUNT_PERMISSIONS | {"manage-adapters", "manage-credentials"})
    assert api.store.set_account_role(account_id, Role.ADAPTER_MANAGER, granted=False)
    assert identity()["permissions"] == sorted(EVERY_ACCOUNT_PERMISSIONS | {"manage-credentials"})


def test_background_actor_uses_the_same_live_rights(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    resolver = StoreAccountResolver(api.store, idle_seconds=600)
    actor = api.identifier("alice")
    assert api.store.set_account_role(actor, Role.CREDENTIAL_MANAGER, granted=True)
    principal = resolver.principal_of(actor)
    assert principal is not None
    assert principal.name == "alice"
    assert Permission.MANAGE_CREDENTIALS in principal.permissions
    assert api.store.set_account_role(actor, Role.CREDENTIAL_MANAGER, granted=False)
    principal = resolver.principal_of(actor)
    assert principal is not None
    assert principal.permissions == EVERY_ACCOUNT_PERMISSIONS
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
    grant = {"action": "grant", "role": "configuration-manager"}
    revoke = {"action": "revoke", "role": "configuration-manager"}

    def validate() -> int:
        return api.call("POST", "/configs/validate", subject, json={}).status_code

    assert validate() == 403
    answer = api.call("POST", url, {**admin, "Idempotency-Key": "first"}, json=grant)
    assert answer.status_code == 200
    assert answer.json() == {"name": "alice", "state": "applied", **grant}
    assert validate() == 400
    assert api.call("GET", "/accounts/alice", admin).json()["roles"] == ["configuration-manager"]
    assert api.call("POST", url, {**admin, "Idempotency-Key": "first"}, json=revoke).status_code == 409
    assert api.call("POST", url, {**admin, "Idempotency-Key": "second"}, json=revoke).status_code == 200
    assert api.call("POST", url, {**admin, "Idempotency-Key": "first"}, json=grant).json() == answer.json()
    assert validate() == 403
    assert api.call("GET", "/me", subject).json()["permissions"] == sorted(EVERY_ACCOUNT_PERMISSIONS)
    changes = [e for e in api.events() if e.event_type == "infrahub_sync.account.role_changed"]
    assert sorted(e.operation for e in changes) == ["grant-configuration-manager", "revoke-configuration-manager"]
    assert all(e.actor == api.identifier("admin") for e in changes)


@pytest.mark.parametrize("target", ["admin", "worker", "root", "disabled"])
def test_direct_role_decision_protects_accounts(role_accounts: RoleAccounts, target: str) -> None:
    answer = role_accounts.api.call(
        "POST",
        f"/accounts/{target}/role-changes",
        {**role_accounts.tokens["admin"], "Idempotency-Key": "refuse"},
        json={"action": "grant", "role": "credential-manager"},
    )
    assert answer.status_code == 403
    assert not role_accounts.api.call("GET", f"/accounts/{target}", role_accounts.tokens["admin"]).json()["roles"]


def test_custody_checked_for_grants_and_promotions(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    admin = role_accounts.tokens["admin"]
    manager = api.identifier("manager-one")
    target = api.store.create_account(name="provisioned", password_hash=None, custodian_id=manager)
    request = {"action": "grant", "role": "credential-manager"}
    path = "/accounts/provisioned/role-changes"
    headers = {**admin, "Idempotency-Key": "delegate"}
    for answer in (
        api.call("POST", path, headers, json=request),
        api.call("PATCH", "/accounts/provisioned", admin, json={"administrator": True, "disabled": True}),
    ):
        assert answer.status_code == 409
        assert answer.json()["error"]["code"] == "account-handoff-required"
    assert api.store.lookup_account(target.account_id) == target
    assert api.store.set_account_role(manager, Role.CREDENTIAL_MANAGER, granted=True)
    assert api.call("POST", path, headers, json=request).status_code == 200
    assert api.store.disable_account(manager)
    assert api.call("POST", path, headers, json=request).status_code == 409


def test_a_held_role_applies_at_once_to_an_account_that_holds_a_role_the_manager_lacks(
    role_accounts: RoleAccounts,
) -> None:
    """A role change needs only the role itself (FR-06); the subset rule is for lifecycle changes and resets."""
    api = role_accounts.api
    manager = api.identifier("manager-one")
    assert api.store.set_account_role(manager, Role.ACCOUNT_MANAGER, granted=True)
    assert api.store.set_account_role(manager, Role.CREDENTIAL_MANAGER, granted=True)
    assert api.store.set_account_role(api.identifier("alice"), Role.ADAPTER_MANAGER, granted=True)
    headers = role_accounts.tokens["manager-one"]
    grant = {"action": "grant", "role": "credential-manager"}

    answer = api.call("POST", "/accounts/alice/role-changes", {**headers, "Idempotency-Key": "held"}, json=grant)

    assert answer.status_code == 200
    assert answer.json() == {"name": "alice", "state": "applied", **grant}
    roles = api.call("GET", "/accounts/alice", role_accounts.tokens["admin"]).json()["roles"]
    assert roles == ["adapter-manager", "credential-manager"]
    disable = api.call("PATCH", "/accounts/alice", headers, json={"disabled": True, "reason": "leaving"})
    assert disable.status_code == 403
    # When the manager set the account's password, its resulting roles must all be the manager's.
    provisioned = api.store.create_account(name="provisioned", password_hash=None, custodian_id=manager)
    assert api.store.set_account_role(manager, Role.ADAPTER_MANAGER, granted=True)
    assert api.store.set_account_role(provisioned.account_id, Role.ADAPTER_MANAGER, granted=True)
    assert api.store.set_account_role(manager, Role.ADAPTER_MANAGER, granted=False)
    path = "/accounts/provisioned/role-changes"
    refused = api.call("POST", path, {**headers, "Idempotency-Key": "custody"}, json=grant)
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "account-handoff-required"


def test_denials_precede_key_or_secret_dependent_checks(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    subject = role_accounts.tokens["alice"]
    path = "/configs/secret-in-path/versions/1/validate"
    answer = api.call("POST", path, subject, params={"branch": "untrusted"})
    assert answer.status_code == 403
    assert api.call("POST", "/accounts/alice/role-changes", subject, json={}).status_code == 403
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
                    assert set(alice.me().permissions) == EVERY_ACCOUNT_PERMISSIONS
                    grant = RoleChangeRequest(role=Role.CONFIGURATION_MANAGER, action="grant")
                    assert admin.change_account_role("alice", grant, idempotency_key="first").state == "applied"
                    assert Permission.MANAGE_CONFIGURATIONS in alice.me().permissions
                    assert admin.get_account("alice").roles == (Role.CONFIGURATION_MANAGER,)
                    revoke = RoleChangeRequest(role=Role.CONFIGURATION_MANAGER, action="revoke")
                    assert admin.change_account_role("alice", revoke).state == "applied"
                    assert set(alice.me().permissions) == EVERY_ACCOUNT_PERMISSIONS
        finally:
            server.should_exit = True
            thread.join(timeout=10)
        assert not thread.is_alive()


@pytest.mark.parametrize("entry", ["administrator", "manager", "approval", "promotion"])
@pytest.mark.parametrize("custody", ["create", "reset"])
def test_handoff_then_retry_each_elevation(role_accounts: RoleAccounts, entry: str, custody: str) -> None:
    api = role_accounts.api
    admin = role_accounts.tokens["admin"]
    manager = role_accounts.tokens["manager-one"]
    delegate = role_accounts.tokens["manager-two"]
    for name in ("manager-one", "manager-two"):
        api.store.set_account_role(api.identifier(name), Role.ACCOUNT_MANAGER, granted=True)
    api.store.set_account_role(api.identifier("manager-two"), Role.CREDENTIAL_MANAGER, granted=True)
    if custody == "create":
        created = api.call("POST", "/accounts", manager, json={"name": "subject", "password": PASSWORD})
        assert created.status_code == 201
        assert created.json()["roles"] == []
    else:
        api.add("subject")
        assert (
            api.call("PUT", "/accounts/subject/password", manager, json={"new_password": PASSWORD}).status_code == 204
        )
    old_session = api.session_headers("subject")
    for resource in (api.call("GET", "/me", old_session), api.call("GET", "/accounts/subject", admin)):
        assert "credential-manager" in resource.json()["handoff_required_for"]
        assert "administrator" in resource.json()["handoff_required_for"]
        assert "account-manager" not in resource.json()["handoff_required_for"]
    old_token = bearer(api.call("POST", "/me/tokens", old_session, json={"name": "prior"}).json()["token"])
    role = {"role": "credential-manager", "action": "grant"}
    if entry == "promotion":
        method, path, headers, body = "PATCH", "/accounts/subject", admin, {"administrator": True}
    else:
        method, path, body = "POST", "/accounts/subject/role-changes", role
        headers = {**(delegate if entry == "manager" else admin), "Idempotency-Key": "grant"}
        if entry == "approval":
            pending = api.call("POST", path, {**manager, "Idempotency-Key": "ask"}, json=role)
            assert pending.status_code == 202
            path = f"/role-requests/{pending.json()['request_id']}/decision"
            body = {"decision": "approve"}
    refused = api.call(method, path, headers, json=body)
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "account-handoff-required"
    assert (
        api.call("POST", "/accounts/subject/handoff", manager, json={"new_password": NEW_PASSWORD}).status_code == 403
    )
    assert api.call("POST", "/accounts/subject/handoff", admin, json={"new_password": PASSWORD}).status_code == 409
    assert api.call("POST", "/accounts/subject/handoff", admin, json={"new_password": NEW_PASSWORD}).status_code == 204
    assert api.call(method, path, headers, json=body).status_code == 200
    assert api.call("POST", "/auth/sign-in", json={"name": "subject", "password": PASSWORD}).status_code == 401
    for old in (old_session, old_token):
        assert api.call("GET", "/me", old).status_code == 401
    new = api.call("POST", "/auth/sign-in", json={"name": "subject", "password": NEW_PASSWORD})
    assert new.status_code == 200
    assert (
        Permission.MANAGE_CREDENTIALS.value in api.call("GET", "/me", bearer(new.json()["token"])).json()["permissions"]
    )


def test_manager_role_requests_visibility_decisions_and_self_changes(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    admin = role_accounts.tokens["admin"]
    manager = role_accounts.tokens["manager-one"]
    other = role_accounts.tokens["manager-two"]
    for name in ("manager-one", "manager-two"):
        api.store.set_account_role(api.identifier(name), Role.ACCOUNT_MANAGER, granted=True)
    api.store.set_account_role(api.identifier("manager-one"), Role.CREDENTIAL_MANAGER, granted=True)
    for action in ("grant", "revoke"):
        answer = api.call(
            "POST",
            "/accounts/alice/role-changes",
            {**manager, "Idempotency-Key": action},
            json={"action": action, "role": "credential-manager"},
        )
        assert answer.status_code == 200
        assert bool(api.store.lookup_accounts([api.identifier("alice")])[api.identifier("alice")].roles) == (
            action == "grant"
        )
    ids = []
    for name, role, action in (
        ("alice", "configuration-manager", "grant"),
        ("manager-one", "credential-manager", "revoke"),
    ):
        path = f"/accounts/{name}/role-changes"
        headers = {**manager, "Idempotency-Key": name}
        body = {"action": action, "role": role}
        answer = api.call("POST", path, headers, json=body)
        assert answer.status_code == 202
        assert api.call("POST", path, headers, json=body).json() == answer.json()
        ids.append(answer.json()["request_id"])
    assert api.call("GET", "/role-requests", other).json()["items"] == []
    for actor in (manager, admin):
        first = api.call("GET", "/role-requests", actor, params={"limit": 1}).json()
        second = api.call("GET", "/role-requests", actor, params={"limit": 1, "cursor": first["next_cursor"]}).json()
        assert second["next_cursor"] is None
        rows = first["items"] + second["items"]
        assert {r["request_id"] for r in rows} == set(ids)
        assert {r["requester"] for r in rows} == {"manager-one"}
        assert {r["state"] for r in rows} == {"pending"}
    for request_id, decision, state in ((ids[0], "decline", "declined"), (ids[1], "approve", "approved")):
        path = f"/role-requests/{request_id}/decision"
        assert (
            api.call("POST", path, {**manager, "Idempotency-Key": "review"}, json={"decision": decision}).status_code
            == 403
        )
        result = api.call("POST", path, {**admin, "Idempotency-Key": request_id}, json={"decision": decision})
        assert result.status_code == 200
        assert result.json()["state"] == state
        assert result.json()["decider"] == "admin"
    assert api.call("GET", "/accounts/alice", manager).json()["roles"] == []
    assert api.call("GET", "/accounts/manager-one", manager).json()["roles"] == ["account-manager"]


@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    [
        ("PATCH", "", {"administrator": False}),
        ("PATCH", "", {"disabled": True}),
        ("DELETE", "", None),
        ("PUT", "/password", {"new_password": NEW_PASSWORD}),
        ("POST", "/unlock", {}),
        ("GET", "/tokens", None),
        ("DELETE", "/tokens/missing", None),
    ],
)
def test_managers_cannot_recover_or_mutate_a_more_privileged_account(
    role_accounts: RoleAccounts, method: str, suffix: str, body: dict[str, object] | None
) -> None:
    api = role_accounts.api
    api.store.set_account_role(api.identifier("manager-one"), Role.ACCOUNT_MANAGER, granted=True)
    api.store.set_account_role(api.identifier("alice"), Role.CONFIGURATION_MANAGER, granted=True)
    assert (
        api.call(method, f"/accounts/alice{suffix}", role_accounts.tokens["manager-one"], json=body).status_code == 403
    )


def test_manager_provisioning_cannot_carry_administrator_privileges(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    api.store.set_account_role(api.identifier("manager-one"), Role.ACCOUNT_MANAGER, granted=True)
    manager = role_accounts.tokens["manager-one"]
    assert (
        api.call(
            "POST", "/accounts", manager, json={"name": "new", "password": PASSWORD, "administrator": True}
        ).status_code
        == 403
    )
    assert api.call("PATCH", "/accounts/alice", manager, json={"administrator": True}).status_code == 403
    assert api.store.lookup_account_by_name("new") is None


def test_an_administrator_creates_an_account_with_roles(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    admin = role_accounts.tokens["admin"]

    created = api.call(
        "POST",
        "/accounts",
        admin,
        json={
            "name": "new",
            "password": PASSWORD,
            "roles": ["credential-manager", "adapter-manager", "adapter-manager"],
        },
    )

    assert created.status_code == 201, created.text
    assert created.json()["roles"] == ["adapter-manager", "credential-manager"]
    assert api.call("GET", "/accounts/new", admin).json()["roles"] == ["adapter-manager", "credential-manager"]


def test_an_account_manager_creates_an_account_with_a_role_it_holds(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    api.store.set_account_role(api.identifier("manager-one"), Role.ACCOUNT_MANAGER, granted=True)
    api.store.set_account_role(api.identifier("manager-one"), Role.CREDENTIAL_MANAGER, granted=True)

    created = api.call(
        "POST",
        "/accounts",
        role_accounts.tokens["manager-one"],
        json={"name": "new", "password": PASSWORD, "roles": ["credential-manager"]},
    )

    assert created.status_code == 201, created.text
    assert created.json()["roles"] == ["credential-manager"]


def test_an_account_manager_requests_at_creation_a_role_it_does_not_hold(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    admin = role_accounts.tokens["admin"]
    api.store.set_account_role(api.identifier("manager-one"), Role.ACCOUNT_MANAGER, granted=True)

    created = api.call(
        "POST",
        "/accounts",
        role_accounts.tokens["manager-one"],
        json={"name": "new", "password": PASSWORD, "roles": ["adapter-manager", "account-manager"]},
    )

    assert created.status_code == 201, created.text
    assert created.json()["roles"] == ["account-manager"]
    assert created.json()["requested_roles"] == ["adapter-manager"]
    (request,) = api.call("GET", "/role-requests", admin).json()["items"]
    assert (request["name"], request["role"], request["action"], request["state"], request["requester"]) == (
        "new",
        "adapter-manager",
        "grant",
        "pending",
        "manager-one",
    )
    requested = [e for e in api.account_events() if e.event_type == "infrahub_sync.account.role_requested"]
    assert [(e.operation, e.outcome) for e in requested] == [("grant-adapter-manager", "pending")]
    path = f"/role-requests/{request['request_id']}/decision"
    # The creator knows the password: approval waits for an administrator's credential handoff.
    before = api.call("POST", path, {**admin, "Idempotency-Key": "approve"}, json={"decision": "approve"})
    assert before.json()["error"]["code"] == "account-handoff-required"
    assert api.call("POST", "/accounts/new/handoff", admin, json={"new_password": NEW_PASSWORD}).status_code == 204
    decided = api.call("POST", path, {**admin, "Idempotency-Key": "approve"}, json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    assert api.call("GET", "/accounts/new", admin).json()["roles"] == ["account-manager", "adapter-manager"]


def test_an_administrator_creates_with_every_role_granted_and_none_requested(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    admin = role_accounts.tokens["admin"]

    created = api.call(
        "POST", "/accounts", admin, json={"name": "new", "password": PASSWORD, "roles": ["adapter-manager"]}
    )

    assert created.json()["requested_roles"] == []
    assert api.call("GET", "/role-requests", admin).json()["items"] == []


def test_a_repeated_role_counts_once_against_the_role_limit(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    every = [role.value for role in Role]

    created = api.call(
        "POST",
        "/accounts",
        role_accounts.tokens["admin"],
        json={"name": "new", "password": PASSWORD, "roles": [*every, every[0]]},
    )

    assert created.status_code == 201, created.text
    assert created.json()["roles"] == sorted(every)


def test_creating_an_administrator_with_roles_is_refused(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api

    refused = api.call(
        "POST",
        "/accounts",
        role_accounts.tokens["admin"],
        json={"name": "new", "password": PASSWORD, "administrator": True, "roles": ["adapter-manager"]},
    )

    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "administrator-with-roles"
    assert api.store.lookup_account_by_name("new") is None


def test_changing_a_personal_password_preserves_the_delegated_custodian(role_accounts: RoleAccounts) -> None:
    api = role_accounts.api
    admin = role_accounts.tokens["admin"]
    manager = role_accounts.tokens["manager-one"]
    api.store.set_account_role(api.identifier("manager-one"), Role.ACCOUNT_MANAGER, granted=True)
    assert api.call("PUT", "/accounts/alice/password", manager, json={"new_password": NEW_PASSWORD}).status_code == 204
    session = api.call("POST", "/auth/sign-in", json={"name": "alice", "password": NEW_PASSWORD})
    assert session.status_code == 200
    assert (
        api.call(
            "PUT",
            "/me/password",
            bearer(session.json()["token"]),
            json={"current_password": NEW_PASSWORD, "new_password": WRONG_PASSWORD},
        ).status_code
        == 204
    )
    assert api.call("PATCH", "/accounts/alice", admin, json={"administrator": True}).status_code == 409


def test_an_administrator_who_demotes_and_disables_itself_is_refused_before_any_change(
    role_accounts: RoleAccounts,
) -> None:
    api = role_accounts.api
    api.add("root-two", administrator=True)
    headers = bearer(api.token("root-two"))

    answer = api.call("PATCH", "/accounts/root-two", headers, json={"administrator": False, "disabled": True})

    assert answer.status_code == 403
    assert answer.json()["error"]["code"] == "forbidden"
    account = api.store.lookup_account_by_name("root-two")
    assert account is not None
    assert (account.administrator, account.disabled) == (True, False)
    assert not [e for e in api.account_events() if e.operation == "set-account-level"]
    assert [e.operation for e in api.account_events() if e.outcome == "refused-forbidden"] == ["update-account"]


_DELEGATED_ACTIONS: dict[str, Callable[..., object]] = {
    "disable-account": lambda service, principal: account_actions.update_account(
        service, principal, "alice", account_actions.UpdateAccountRequest(disabled=True)
    ),
    "delete-account": lambda service, principal: account_actions.delete_account(service, principal, "alice", None),
    "delete-account-token": lambda service, principal: account_actions.delete_account_token(
        service, principal, "alice", "missing", None
    ),
    "set-account-password": lambda service, principal: account_actions.set_account_password(
        service, principal, "alice", account_actions.SetPasswordRequest(new_password=NEW_PASSWORD)
    ),
    "unlock-account": lambda service, principal: account_actions.unlock_account(service, principal, "alice", None),
}


@pytest.mark.parametrize("operation", sorted(_DELEGATED_ACTIONS))
def test_a_delegated_action_refused_in_its_transaction_records_the_target(
    role_accounts: RoleAccounts, operation: str
) -> None:
    api = role_accounts.api
    manager_id = api.identifier("manager-one")
    api.store.set_account_role(manager_id, Role.ACCOUNT_MANAGER, granted=True)
    principal = StoreAccountResolver(api.store, idle_seconds=600).principal_of(manager_id)
    assert principal is not None
    # The role ends after the request was authorized, so only the store's recheck refuses it.
    api.store.set_account_role(manager_id, Role.ACCOUNT_MANAGER, granted=False)
    alice = api.store.lookup_account_by_name("alice")

    with pytest.raises(ServiceAPIError) as refused:
        _DELEGATED_ACTIONS[operation](api.service, principal)

    assert (refused.value.status, refused.value.code) == (403, "forbidden")
    assert api.store.lookup_account_by_name("alice") == alice
    (refusal,) = [e for e in api.account_events() if e.outcome == "refused-forbidden"]
    assert (refusal.actor, refusal.operation) == (manager_id, operation)
    assert {resource.id for resource in refusal.related} == {manager_id, api.identifier("alice")}


def test_a_refused_role_decision_is_recorded_against_the_account_of_the_request(role_accounts: RoleAccounts) -> None:
    """The refusal names the account whose role the request changes, not the administrator who decided."""
    api = role_accounts.api
    admin = role_accounts.tokens["admin"]
    manager = role_accounts.tokens["manager-one"]
    api.store.set_account_role(api.identifier("manager-one"), Role.ACCOUNT_MANAGER, granted=True)
    asked = api.call(
        "POST",
        "/accounts/alice/role-changes",
        {**manager, "Idempotency-Key": "ask"},
        json={"action": "grant", "role": "configuration-manager"},
    )
    assert asked.status_code == 202
    path = f"/role-requests/{asked.json()['request_id']}/decision"
    assert (
        api.call("POST", path, {**admin, "Idempotency-Key": "approve"}, json={"decision": "approve"}).status_code == 200
    )

    refused = api.call("POST", path, {**admin, "Idempotency-Key": "decline"}, json={"decision": "decline"})

    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "role-request-conflict")
    (event,) = api.refusals("refused-role-request-conflict")
    assert event.actor == api.identifier("admin")
    assert RelatedResource(kind="account", id=api.identifier("alice")) in event.related
