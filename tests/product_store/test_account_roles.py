"""Role storage and the one-time upgrade on both supported database engines."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub_sync.service.permissions import Role
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "delegated account roles")


def test_upgrade_assigns_only_viewer_once(old_account_store: Callable[[], ProductProjection]) -> None:
    store = old_account_store()
    accounts = {account.name: account for account in store.list_accounts()}
    assert {name: account.roles for name, account in accounts.items()} == {
        "admin": (),
        "root": (),
        "worker": (),
        "ordinary": (Role.VIEWER,),
        "disabled": (Role.VIEWER,),
    }
    tombstone = store.lookup_account("acct_00000000000000000000000000000006")
    assert tombstone is not None
    assert tombstone.roles == ()
    assert accounts["admin"].administrator
    assert accounts["root"].administrator
    assert accounts["worker"].environment_managed
    assert not accounts["worker"].administrator

    ordinary = accounts["ordinary"].account_id
    assert store.set_account_role(ordinary, Role.VIEWER, granted=False)
    for _ in range(2):
        restarted = old_account_store()
        account = restarted.lookup_account(ordinary)
        assert account is not None
        assert account.roles == ()


def test_fresh_accounts_start_empty_and_store_custody_and_assignments(projection: ProductProjection) -> None:
    manager = projection.create_account(name="manager", password_hash=None)
    account = projection.create_account(name="target", password_hash=None, custodian_id=manager.account_id)
    assert account.roles == ()
    assert projection.set_account_role(manager.account_id, Role.PLANNER, granted=True)
    assert projection.set_account_role(manager.account_id, Role.APPROVER, granted=True)
    assert projection.set_account_role(account.account_id, Role.PLANNER, granted=True)
    assert not projection.set_account_role(account.account_id, Role.PLANNER, granted=True)
    assert projection.set_account_role(account.account_id, Role.APPROVER, granted=True)
    stored = projection.lookup_account_by_name("target")
    assert stored is not None
    assert stored.custodian_id == manager.account_id
    assert stored.roles == (Role.APPROVER, Role.PLANNER)


@pytest.mark.parametrize("name", ["admin", "worker"])
def test_environment_accounts_refuse_role_assignments(projection: ProductProjection, name: str) -> None:
    account = projection.create_account(
        name=name, password_hash=None, environment_managed=True, administrator=name == "admin"
    )
    assert not projection.set_account_role(account.account_id, Role.APPLIER, granted=True)
    assert projection.lookup_account(account.account_id) == account
