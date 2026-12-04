"""A stored authorizer for tests that construct worker write receipts directly."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sync.account_roles import Role
from infrahub_sync.product_store.accounts import AccountNameTakenError

if TYPE_CHECKING:
    from infrahub_sync.product_store import ProductProjection


def write_account(projection: ProductProjection) -> str:
    """Return the identifier used by fixture receipts, including concurrent submissions."""
    name = "execution-fixture"
    account = projection.lookup_account_by_name(name)
    if account is None:
        try:
            account = projection.create_account(name=name, password_hash=None)
        except AccountNameTakenError:
            account = projection.lookup_account_by_name(name)
            assert account is not None
    projection.set_account_role(account.account_id, Role.APPLIER, granted=True)
    return account.account_id
