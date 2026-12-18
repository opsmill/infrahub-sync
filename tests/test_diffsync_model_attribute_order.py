"""The order of the peers of a cardinality-many relationship does not count in a diff.

The generator types such a relationship as `list[str]`, the DiffSync unique ids of its peers,
and a `List` attribute as `list[Any]`, whose order counts.
"""

from __future__ import annotations

from typing import Any, ClassVar

import pytest
from diffsync import Adapter, DiffSyncModel

from infrahub_sync import DiffSyncModelMixin, unordered_attributes


class Group(DiffSyncModelMixin, DiffSyncModel):
    """A model shaped as the generator writes it: a relationship and a `List` attribute."""

    _modelname = "Group"
    _identifiers = ("name",)
    _attributes = ("members", "tags", "servers", "description")

    name: str
    members: list[str] = []  # noqa: RUF012  # a pydantic field, copied per instance
    tags: list[str] | None = []  # noqa: RUF012
    servers: list[Any] | None = None
    description: str | None = None


class _Side(Adapter):
    Group = Group
    top_level: ClassVar[list[str]] = ["Group"]


def _diff(source: dict[str, Any], destination: dict[str, Any]) -> dict[str, Any]:
    src, dst = _Side(), _Side()
    src.add(Group(name="g1", **source))
    dst.add(Group(name="g1", **destination))
    return dst.diff_from(src).dict()


def test_only_the_list_of_str_attributes_are_unordered() -> None:
    assert unordered_attributes(Group) == frozenset({"members", "tags"})


@pytest.mark.parametrize("field", ["members", "tags"])
def test_the_same_peers_in_another_order_are_no_change(field: str) -> None:
    assert _diff({field: ["b", "a", "c"]}, {field: ["a", "b", "c"]}) == {}


def test_another_set_of_peers_is_a_change() -> None:
    diff = _diff({"members": ["b", "a"]}, {"members": ["a", "c"]})

    assert diff["Group"]["g1"]["+"]["members"] == ["a", "b"]
    assert diff["Group"]["g1"]["-"]["members"] == ["a", "c"]


def test_a_list_attribute_in_another_order_is_a_change() -> None:
    diff = _diff({"servers": ["b", "a"]}, {"servers": ["a", "b"]})

    assert diff["Group"]["g1"]["+"]["servers"] == ["b", "a"]


def test_an_unset_relationship_is_kept_as_none() -> None:
    assert Group(name="g1", tags=None).get_attrs()["tags"] is None
