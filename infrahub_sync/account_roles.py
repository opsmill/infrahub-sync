"""Wire values shared by the Sync client, account store and authorization policy."""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


class Role(str, Enum):
    """An assignable human role with a stable wire key."""

    VIEWER = "viewer"
    CONFIGURATION_MANAGER = "configuration-manager"
    ADAPTER_MANAGER = "adapter-manager"
    CREDENTIAL_MANAGER = "credential-manager"
    PLANNER = "planner"
    APPROVER = "approver"
    APPLIER = "applier"
    ACCOUNT_MANAGER = "account-manager"

    @property
    def label(self) -> str:
        """Return the role's name for an operator."""
        return self.value.replace("-", " ").title()


class Permission(str, Enum):
    """A working permission checked by the service and advertised to human clients."""

    READ_CONFIGURATIONS = "read-configurations"
    READ_RUNS = "read-runs"
    READ_PLANS = "read-plans"
    READ_RESULTS = "read-results"
    READ_LOGS = "read-logs"
    READ_ARTIFACTS = "read-artifacts"
    READ_PLAN_SCHEDULES = "read-plan-schedules"
    READ_WRITE_SCHEDULES = "read-write-schedules"
    READ_ADAPTERS = "read-adapters"
    READ_CREDENTIALS = "read-credentials"
    MANAGE_CONFIGURATIONS = "manage-configurations"
    READ_ADAPTER_BUILDS = "read-adapter-builds"
    MANAGE_ADAPTERS = "manage-adapters"
    MANAGE_CREDENTIALS = "manage-credentials"
    PLAN = "plan"
    CANCEL_PLAN = "cancel-plan"
    MANAGE_PLAN_SCHEDULES = "manage-plan-schedules"
    VERIFY = "verify"
    APPROVE = "approve"
    CANCEL_VERIFY = "cancel-verify"
    SYNC = "sync"
    APPLY = "apply"
    RESUME = "resume"
    CANCEL_WRITE = "cancel-write"
    MANAGE_WRITE_SCHEDULES = "manage-write-schedules"
    MANAGE_ACCOUNTS = "manage-accounts"
    REQUEST_ROLES = "request-roles"
    READ_EVENTS = "read-events"
    DECIDE_ROLE_REQUESTS = "decide-role-requests"
    PROMOTE_ADMINISTRATORS = "promote-administrators"
    MANAGE_ADAPTER_SOURCES = "manage-adapter-sources"
    DELETE_ADAPTER_VERSIONS = "delete-adapter-versions"
    HANDOFF_ACCOUNT = "handoff-account"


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


# Every signed-in human account views the adapters, their versions, history and build jobs, with
# or without a role, as before roles existed. The ``worker`` account is not a human account.
EVERY_ACCOUNT_PERMISSIONS: frozenset[Permission] = frozenset({Permission.READ_ADAPTERS, Permission.READ_ADAPTER_BUILDS})


def schedule_permission(operation: str) -> Permission:
    """Return the authority needed to enable a schedule of this operation."""
    return Permission.MANAGE_PLAN_SCHEDULES if operation == "plan" else Permission.MANAGE_WRITE_SCHEDULES


def effective_permissions(
    roles: Iterable[Role], *, administrator: bool = False, worker: bool = False
) -> frozenset[Permission]:
    """Return all human working permissions of this identity. Worker access is checked separately."""
    if worker:
        return frozenset()
    if administrator:
        return frozenset(Permission)
    return EVERY_ACCOUNT_PERMISSIONS | {permission for role in roles for permission in _ROLE_PERMISSIONS[role]}


def permission_requirement(permissions: Iterable[Permission]) -> str:
    """Name the human roles that can perform any of the requested operations."""
    required = frozenset(permissions)
    roles = [role.label for role, grants in _ROLE_PERMISSIONS.items() if not required.isdisjoint(grants)]
    return "this operation requires " + (", ".join(roles) + " or " if roles else "") + "an administrator"
