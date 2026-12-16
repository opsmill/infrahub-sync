"""Regression tests for Invoke task registration."""

from __future__ import annotations

import pytest

from tasks import ns


@pytest.mark.parametrize(
    "task_name",
    ["lint", "format", "linter.lint", "linter.format", "linter.lint-pylint"],
)
def test_task_is_registered(task_name: str) -> None:
    assert task_name in ns.task_names
