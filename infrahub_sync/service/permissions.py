"""Built-in human roles and their instance-wide Sync operations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sync.account_roles import Permission, Role

__all__ = ["Permission", "Role", "effective_permissions"]

if TYPE_CHECKING:
    from collections.abc import Iterable


_ROLE_PERMISSIONS = {
    Role.VIEWER: frozenset(
        {
            Permission.READ_CONFIGURATIONS,
            Permission.READ_RUNS,
            Permission.READ_PLANS,
            Permission.READ_RESULTS,
            Permission.READ_LOGS,
            Permission.READ_ARTIFACTS,
            Permission.READ_PLAN_SCHEDULES,
            Permission.READ_WRITE_SCHEDULES,
        }
    ),
    Role.CONFIGURATION_MANAGER: frozenset(
        {
            Permission.READ_CONFIGURATIONS,
            Permission.READ_ADAPTERS,
            Permission.READ_CREDENTIALS,
            Permission.MANAGE_CONFIGURATIONS,
        }
    ),
    Role.ADAPTER_MANAGER: frozenset(
        {
            Permission.READ_ADAPTERS,
            Permission.READ_ADAPTER_BUILDS,
            Permission.MANAGE_ADAPTERS,
        }
    ),
    Role.CREDENTIAL_MANAGER: frozenset(
        {
            Permission.READ_CREDENTIALS,
            Permission.MANAGE_CREDENTIALS,
        }
    ),
    Role.PLANNER: frozenset(
        {
            Permission.READ_CONFIGURATIONS,
            Permission.READ_RUNS,
            Permission.READ_PLANS,
            Permission.READ_PLAN_SCHEDULES,
            Permission.PLAN,
            Permission.CANCEL_PLAN,
            Permission.MANAGE_PLAN_SCHEDULES,
        }
    ),
    Role.APPROVER: frozenset(
        {
            Permission.READ_RUNS,
            Permission.READ_PLANS,
            Permission.VERIFY,
            Permission.APPROVE,
            Permission.CANCEL_VERIFY,
        }
    ),
    Role.APPLIER: frozenset(
        {
            Permission.READ_CONFIGURATIONS,
            Permission.READ_RUNS,
            Permission.READ_PLANS,
            Permission.READ_RESULTS,
            Permission.READ_WRITE_SCHEDULES,
            Permission.VERIFY,
            Permission.SYNC,
            Permission.APPLY,
            Permission.RESUME,
            Permission.CANCEL_WRITE,
            Permission.CANCEL_VERIFY,
            Permission.MANAGE_WRITE_SCHEDULES,
        }
    ),
    Role.ACCOUNT_MANAGER: frozenset(
        {
            Permission.MANAGE_ACCOUNTS,
            Permission.REQUEST_ROLES,
        }
    ),
}


def effective_permissions(
    roles: Iterable[Role], *, administrator: bool = False, worker: bool = False
) -> frozenset[Permission]:
    """Return all human working permissions of this identity. Worker access is checked separately."""
    if worker:
        return frozenset()
    if administrator:
        return frozenset(Permission)
    return frozenset(permission for role in roles for permission in _ROLE_PERMISSIONS[role])
