"""Wire values shared by the Sync client, account store and authorization policy."""

from enum import Enum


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
