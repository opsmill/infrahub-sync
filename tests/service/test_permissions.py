"""The contract's complete set of human operations per built-in role."""

import pytest

from infrahub_sync.account_roles import EVERY_ACCOUNT_PERMISSIONS
from infrahub_sync.service.permissions import Permission, Role, effective_permissions


@pytest.mark.parametrize(
    ("key", "allowed"),
    [
        (
            "viewer",
            "read-configurations read-runs read-plans read-results read-logs read-artifacts read-plan-schedules read-write-schedules",
        ),
        ("configuration-manager", "read-configurations read-adapters read-credentials manage-configurations"),
        ("adapter-manager", "read-adapters read-adapter-builds manage-adapters"),
        ("credential-manager", "read-credentials manage-credentials"),
        (
            "planner",
            "read-configurations read-runs read-plans read-plan-schedules plan cancel-plan manage-plan-schedules",
        ),
        ("approver", "read-runs read-plans verify approve cancel-verify"),
        (
            "applier",
            "read-configurations read-runs read-plans read-results read-write-schedules verify sync apply resume "
            "cancel-write cancel-verify manage-write-schedules",
        ),
        ("account-manager", "manage-accounts request-roles"),
    ],
    ids=[role.value for role in Role],
)
def test_role_grants_exactly_its_contract_operations(key: str, allowed: str) -> None:
    role = Role(key)
    assert role.label == key.replace("-", " ").title()
    assert effective_permissions([role]) == set(allowed.split()) | EVERY_ACCOUNT_PERMISSIONS


def test_independent_roles_combine_and_empty_assignments_only_view_adapters() -> None:
    assert effective_permissions([]) == {"read-adapters", "read-adapter-builds"}
    assert {"read-adapters", "read-adapter-builds"} == EVERY_ACCOUNT_PERMISSIONS
    assert effective_permissions([Role.ADAPTER_MANAGER, Role.CREDENTIAL_MANAGER]) == {
        "read-adapters",
        "read-adapter-builds",
        "manage-adapters",
        "read-credentials",
        "manage-credentials",
    }


def test_worker_and_human_administrator_are_independent() -> None:
    delegated = effective_permissions(list(Role))
    assert set(Permission) - delegated == {
        "read-events",
        "decide-role-requests",
        "promote-administrators",
        "manage-adapter-sources",
        "delete-adapter-versions",
        "handoff-account",
    }
    assert effective_permissions([], administrator=True) == set(Permission)
    assert effective_permissions(list(Role), administrator=True, worker=True) == set()
