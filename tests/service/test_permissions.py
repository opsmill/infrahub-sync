"""The contract's complete set of human operations per built-in role."""

import pytest

from infrahub_sync.account_roles import EVERY_ACCOUNT_PERMISSIONS
from infrahub_sync.service.permissions import Permission, Role, effective_permissions


@pytest.mark.parametrize(
    ("key", "allowed"),
    [
        ("configuration-manager", "manage-configurations"),
        ("adapter-manager", "manage-adapters"),
        ("credential-manager", "manage-credentials"),
        ("account-manager", "manage-accounts request-roles"),
    ],
    ids=[role.value for role in Role],
)
def test_role_grants_exactly_its_contract_operations(key: str, allowed: str) -> None:
    role = Role(key)
    assert role.label == key.replace("-", " ").title()
    assert effective_permissions([role]) == set(allowed.split()) | EVERY_ACCOUNT_PERMISSIONS


def test_every_account_views_everything_and_runs_syncs_without_a_role() -> None:
    assert effective_permissions([]) == EVERY_ACCOUNT_PERMISSIONS
    assert {
        "read-configurations",
        "read-runs",
        "read-plans",
        "read-results",
        "read-logs",
        "read-artifacts",
        "read-plan-schedules",
        "read-write-schedules",
        "read-adapters",
        "read-credentials",
        "read-events",
        "plan",
        "cancel-plan",
        "manage-plan-schedules",
        "verify",
        "approve",
        "cancel-verify",
        "sync",
        "apply",
        "resume",
        "cancel-write",
        "manage-write-schedules",
    } == EVERY_ACCOUNT_PERMISSIONS
    assert effective_permissions([Role.ADAPTER_MANAGER, Role.CREDENTIAL_MANAGER]) == EVERY_ACCOUNT_PERMISSIONS | {
        "manage-adapters",
        "manage-credentials",
    }


def test_worker_and_human_administrator_are_independent() -> None:
    delegated = effective_permissions(list(Role))
    assert set(Permission) - delegated == {
        "decide-role-requests",
        "promote-administrators",
        "manage-adapter-sources",
        "delete-adapter-versions",
        "handoff-account",
    }
    assert effective_permissions([], administrator=True) == set(Permission)
    assert effective_permissions([], worker=True) == set()
    assert effective_permissions(list(Role), administrator=True, worker=True) == set()
