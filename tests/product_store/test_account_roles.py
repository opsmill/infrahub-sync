"""Role storage and the upgrade of a store from before roles, on both supported database engines."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from threading import Barrier
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from infrahub_sync.product_store import MutationReceipt, ScheduleFilters
from infrahub_sync.product_store.accounts import AccountAuthority, AccountNotActiveError, RoleDecisionError
from infrahub_sync.service.events import ACCOUNT_ROLE_CHANGED, account_event
from infrahub_sync.service.permissions import Role
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "delegated account roles")


def test_upgrade_assigns_no_role(old_account_store: Callable[[], ProductProjection]) -> None:
    for _ in range(2):
        store = old_account_store()
        accounts = {account.name: account for account in store.list_accounts()}
        assert {name: account.roles for name, account in accounts.items()} == {
            "admin": (),
            "root": (),
            "worker": (),
            "ordinary": (),
            "disabled": (),
        }
        tombstone = store.lookup_account("acct_00000000000000000000000000000006")
        assert tombstone is not None
        assert tombstone.roles == ()
        assert accounts["admin"].administrator
        assert accounts["root"].administrator
        assert accounts["worker"].environment_managed
        assert not accounts["worker"].administrator


def test_pre_role_schedules_keep_both_sync_targets(old_account_store: Callable[[], ProductProjection]) -> None:
    for _ in range(2):
        store = old_account_store()
        assert {
            (item.operation, item.state, item.write_target) for item in store.list_schedules(ScheduleFilters()).items
        } == {("sync", "active", "branch-review"), ("sync", "paused", "default-branch")}


def test_fresh_accounts_start_empty_and_store_custody_and_assignments(projection: ProductProjection) -> None:
    manager = projection.create_account(name="manager", password_hash=None)
    account = projection.create_account(name="target", password_hash=None, custodian_id=manager.account_id)
    assert account.roles == ()
    assert projection.set_account_role(manager.account_id, Role.CONFIGURATION_MANAGER, granted=True)
    assert projection.set_account_role(manager.account_id, Role.CREDENTIAL_MANAGER, granted=True)
    assert projection.set_account_role(account.account_id, Role.CONFIGURATION_MANAGER, granted=True)
    assert not projection.set_account_role(account.account_id, Role.CONFIGURATION_MANAGER, granted=True)
    assert projection.set_account_role(account.account_id, Role.CREDENTIAL_MANAGER, granted=True)
    stored = projection.lookup_account_by_name("target")
    assert stored is not None
    assert stored.custodian_id == manager.account_id
    assert stored.roles == (Role.CONFIGURATION_MANAGER, Role.CREDENTIAL_MANAGER)


@pytest.mark.parametrize("name", ["admin", "worker"])
def test_environment_accounts_refuse_role_assignments(projection: ProductProjection, name: str) -> None:
    account = projection.create_account(
        name=name, password_hash=None, environment_managed=True, administrator=name == "admin"
    )
    assert not projection.set_account_role(account.account_id, Role.ADAPTER_MANAGER, granted=True)
    assert projection.lookup_account(account.account_id) == account


def _receipt(actor: str, resource: str, operation: str, key: str) -> MutationReceipt:
    now = datetime.now(timezone.utc)
    return MutationReceipt(
        receipt_id=f"m-{uuid4().hex}",
        actor=actor,
        key_digest=sha256(key.encode()).hexdigest(),
        operation=operation,
        resource_kind="account-role",
        resource_id=resource,
        request_fingerprint=sha256(f"{operation}:{resource}".encode()).hexdigest(),
        reason=None,
        state="accepted",
        response_status=200,
        response_body={},
        created_at=now,
        updated_at=now,
    )


def _pending(projection: ProductProjection) -> tuple[str, str, str, str]:
    manager = projection.create_account(name="manager", password_hash=None).account_id
    target = projection.create_account(name="target", password_hash=None).account_id
    admin = projection.create_account(name="root", password_hash=None, administrator=True).account_id
    projection.set_account_role(manager, Role.ACCOUNT_MANAGER, granted=True)
    event = account_event(
        ACCOUNT_ROLE_CHANGED, actor=manager, account_id=target, operation="grant-configuration-manager"
    )
    receipt = _receipt(manager, target, "grant-configuration-manager", "submission")
    first = projection.decide_account_role(receipt, Role.CONFIGURATION_MANAGER, granted=True, event=event)
    assert first.response_status == 202
    replay = projection.decide_account_role(receipt, Role.CONFIGURATION_MANAGER, granted=True, event=event)
    assert replay.response_body == first.response_body
    assert first.response_body is not None
    return manager, target, admin, first.response_body["request_id"]


def _decide(
    projection: ProductProjection, actor: str, request_id: str, *, approve: bool = True, key: str = "decision"
) -> None:
    receipt = _receipt(actor, request_id, "approve" if approve else "decline", key)
    projection.review_role_request(receipt, approve=approve)


def test_one_decision_and_one_audit_event_across_retries(projection: ProductProjection) -> None:
    _, target, admin, request_id = _pending(projection)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_decide, projection, admin, request_id) for _ in range(2)]
        for future in futures:
            future.result()
    _decide(projection, admin, request_id, key="another-retry")
    with pytest.raises(RoleDecisionError, match="role-request-conflict"):
        _decide(projection, admin, request_id, approve=False, key="opposite")
    assert projection.lookup_accounts([target])[target].roles == (Role.CONFIGURATION_MANAGER,)
    assert len([e for e in projection.audit_events() if e.operation == "approve-grant-configuration-manager"]) == 1


@pytest.mark.parametrize("participant", ["requester", "target", "decider"])
def test_decision_rechecks_disabled_participants(projection: ProductProjection, participant: str) -> None:
    requester, target, decider, request_id = _pending(projection)
    projection.disable_account({"requester": requester, "target": target, "decider": decider}[participant])
    with pytest.raises(RoleDecisionError, match="forbidden"):
        _decide(projection, decider, request_id)
    assert not projection.lookup_accounts([target])[target].roles


@pytest.mark.parametrize("change", ["requester-revoked", "requester-disabled", "target-disabled", "already-granted"])
def test_a_request_that_can_no_longer_be_approved_can_still_be_declined(
    projection: ProductProjection, change: str
) -> None:
    requester, target, admin, request_id = _pending(projection)
    if change == "requester-revoked":
        projection.set_account_role(requester, Role.ACCOUNT_MANAGER, granted=False)
    elif change == "requester-disabled":
        projection.disable_account(requester)
    elif change == "target-disabled":
        projection.disable_account(target)
    else:
        projection.set_account_role(target, Role.CONFIGURATION_MANAGER, granted=True)
    with pytest.raises(RoleDecisionError):
        _decide(projection, admin, request_id, key="approve")
    _decide(projection, admin, request_id, approve=False, key="decline")
    listed = projection.list_role_requests(admin, after="", limit=10)
    assert [(item.request_id, item.state, item.decider_id) for item in listed] == [(request_id, "declined", admin)]
    assert projection.lookup_accounts([target])[target].roles == (
        (Role.CONFIGURATION_MANAGER,) if change == "already-granted" else ()
    )


def test_reused_name_never_inherits_a_pending_request(projection: ProductProjection) -> None:
    _, target, admin, request_id = _pending(projection)
    event = account_event(ACCOUNT_ROLE_CHANGED, actor=admin, account_id=target, operation="delete-account")
    projection.delete_account(target, event=event)
    replacement = projection.create_account(name="target", password_hash=None)
    with pytest.raises(RoleDecisionError, match="account-not-found"):
        _decide(projection, admin, request_id)
    assert projection.lookup_account(replacement.account_id) == replacement


def test_requester_revocation_serializes_with_approval(projection: ProductProjection) -> None:
    requester, target, admin, request_id = _pending(projection)
    start = Barrier(2)

    def revoke() -> None:
        start.wait(timeout=10)
        projection.set_account_role(requester, Role.ACCOUNT_MANAGER, granted=False)

    with ThreadPoolExecutor(max_workers=1) as pool:
        revoked = pool.submit(revoke)
        start.wait(timeout=10)
        try:
            _decide(projection, admin, request_id)
        except RoleDecisionError as exc:
            refusal = str(exc)
            approved = False
        else:
            approved = True
            refusal = None
        revoked.result()
    assert refusal in {None, "forbidden"}
    assert bool(projection.lookup_accounts([target])[target].roles) == approved
    with pytest.raises(RoleDecisionError, match="forbidden"):
        _decide(projection, admin, request_id)


def test_handoff_serializes_with_password_verification_and_credential_issuance(projection: ProductProjection) -> None:
    admin = projection.create_account(name="root", administrator=True, password_hash=None)
    target = projection.create_account(name="target", password_hash=sha256(b"prior").hexdigest())
    prior = projection.create_account_token(target.account_id, name="old", digest="1" * 64)
    event = account_event(
        ACCOUNT_ROLE_CHANGED, actor=admin.account_id, account_id=target.account_id, operation="handoff-account"
    )
    projection.replace_account_password(
        target.account_id,
        password_hash=sha256(b"new").hexdigest(),
        event=event,
        managed_by=AccountAuthority(admin.account_id),
        handoff=True,
    )
    with pytest.raises(AccountNotActiveError):
        projection.create_account_session(target.account_id, digest="2" * 64, signed_in=target)
    with pytest.raises(AccountNotActiveError):
        projection.create_account_token(
            target.account_id, name="successor", digest="3" * 64, issuing_credential=prior.token_id
        )
    assert not projection.list_account_tokens(target.account_id)


def test_handoff_of_a_manager_preserves_custody_of_previously_provisioned_peers(projection: ProductProjection) -> None:
    first = projection.create_account(name="first", password_hash=None)
    middle = projection.create_account(name="middle", password_hash=None, custodian_id=first.account_id)
    for account in (first, middle):
        projection.set_account_role(account.account_id, Role.ACCOUNT_MANAGER, granted=True)
    leaf = projection.create_account(name="leaf", password_hash=None, managed_by=AccountAuthority(middle.account_id))
    admin = projection.create_account(name="root", administrator=True, password_hash=None)
    event = account_event(
        ACCOUNT_ROLE_CHANGED, actor=admin.account_id, account_id=middle.account_id, operation="handoff-account"
    )
    projection.replace_account_password(
        middle.account_id,
        password_hash=sha256(b"middle").hexdigest(),
        event=event,
        managed_by=AccountAuthority(admin.account_id),
        handoff=True,
    )
    projection.set_account_role(middle.account_id, Role.CONFIGURATION_MANAGER, granted=True)
    with pytest.raises(RoleDecisionError, match="account-handoff-required"):
        projection.set_account_role(leaf.account_id, Role.CONFIGURATION_MANAGER, granted=True)


def test_handoff_invalidates_in_flight_manager_provisioning(projection: ProductProjection) -> None:
    admin = projection.create_account(name="root", administrator=True, password_hash=None)
    manager = projection.create_account(name="manager", password_hash=None)
    projection.set_account_role(manager.account_id, Role.ACCOUNT_MANAGER, granted=True)
    prior = projection.create_account_session(manager.account_id, digest="f" * 64)
    event = account_event(
        ACCOUNT_ROLE_CHANGED, actor=admin.account_id, account_id=manager.account_id, operation="handoff-account"
    )
    projection.replace_account_password(
        manager.account_id,
        password_hash=sha256(b"new").hexdigest(),
        event=event,
        managed_by=AccountAuthority(admin.account_id),
        handoff=True,
    )
    with pytest.raises(AccountNotActiveError):
        projection.create_account(
            name="peer", password_hash=None, managed_by=AccountAuthority(manager.account_id, prior.session_id)
        )
    assert projection.lookup_account_by_name("peer") is None
