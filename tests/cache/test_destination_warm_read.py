"""The warm read of a destination kind (spec 038)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub_sync import DiffSyncMixin

if TYPE_CHECKING:
    from collections.abc import Iterable


class _BareAdapter(DiffSyncMixin):
    """An adapter that keeps the default id-only read."""


class _IdOnlyAdapter(DiffSyncMixin):
    """An adapter that overrides the id-only read."""

    def list_existing_local_ids(self, model_name: str) -> Iterable[str]:  # noqa: ARG002, PLR6301
        return ["id-1", "id-2"]


def test_default_list_existing_local_ids_raises() -> None:
    """The default id-only read raises NotImplementedError and names the adapter."""
    with pytest.raises(NotImplementedError, match=r"_BareAdapter\.list_existing_local_ids"):
        list(_BareAdapter().list_existing_local_ids("InfraDevice"))


def test_implements_list_existing_local_ids_false_without_override() -> None:
    """A mixin subclass that keeps the default does not implement the id-only read."""
    assert _BareAdapter().implements_list_existing_local_ids() is False


def test_implements_list_existing_local_ids_true_with_override() -> None:
    """A mixin subclass that overrides the id-only read implements it."""
    adapter = _IdOnlyAdapter()
    assert adapter.implements_list_existing_local_ids() is True
    assert list(adapter.list_existing_local_ids("InfraDevice")) == ["id-1", "id-2"]
