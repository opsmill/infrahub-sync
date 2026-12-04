"""Verify the historical accounts, authentication material and tombstone in the upgrade fixture."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sync.service.credentials import digest

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sync.product_store import ProductProjection


def test_pre_role_store_preserves_accounts_and_credentials(old_account_store: Callable[[], ProductProjection]) -> None:
    store = old_account_store()
    for name, administrator, environment, disabled in [
        ("admin", True, True, False),
        ("root", True, False, False),
        ("worker", False, True, False),
        ("ordinary", False, False, False),
        ("disabled", False, False, True),
    ]:
        account = store.lookup_account_by_name(name)
        assert account is not None
        assert (account.administrator, account.environment_managed, account.disabled) == (
            administrator,
            environment,
            disabled,
        )

    deleted = store.lookup_account("acct_00000000000000000000000000000006")
    assert deleted is not None
    assert deleted.name is None
    assert deleted.deleted_at is not None
    for kind in ("session", "token"):
        resolved = store.resolve_digest(digest(f"legacy-{kind}-fixture"))
        assert resolved is not None
        assert (resolved.account.name, resolved.kind) == ("ordinary", kind)
