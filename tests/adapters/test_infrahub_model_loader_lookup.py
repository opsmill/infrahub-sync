"""Tests for how `InfrahubAdapter.model_loader` finds the node of each loaded record.

After filters and transforms, `model_loader` stores each record's node in the SDK store,
under the record's unique id. The node is the first one, in read order, whose record is
equal to the loaded record. These tests pin that result, including the first match when
two records are equal.
"""

from __future__ import annotations

import copy
import logging
from typing import Any
from unittest.mock import MagicMock

import pytest
from diffsync import Adapter

from infrahub_sync import (
    SchemaMappingField,
    SchemaMappingModel,
    SchemaMappingTransform,
    SyncAdapter,
    SyncConfig,
)
from infrahub_sync.adapters import infrahub as infrahub_adapter
from infrahub_sync.adapters.infrahub import InfrahubAdapter, InfrahubModel


class InfraSite(InfrahubModel):
    """DiffSync model of a site, keyed on its name, with a description."""

    _modelname = "InfraSite"
    _identifiers = ("name",)
    _attributes = ("description",)

    name: str
    description: str | None = None


class InfraSiteCopyingTransform(InfraSite):
    """A site model whose transform step returns new dicts instead of the records it receives."""

    _modelname = "InfraSite"

    @classmethod
    def transform_records(cls, records: list[dict], schema_mapping: SchemaMappingModel) -> list[dict]:
        """Return a deep copy of each record, so no loaded record is the object read."""
        del schema_mapping
        return [copy.deepcopy(record) for record in records]


class InfraSiteAnyLocalId(InfraSite):
    """A site model that accepts any `local_id`, so a record whose `local_id` is a list still loads."""

    _modelname = "InfraSite"

    local_id: Any = None


class FakeNode:
    """A stand-in for an `InfrahubNodeSync`, carrying the record its conversion returns."""

    def __init__(self, label: str, payload: dict[str, Any]) -> None:
        self.label = label
        self.payload = payload

    def __repr__(self) -> str:
        return f"FakeNode({self.label})"


def _adapter(target: str, nodes: list[FakeNode], transforms: list[SchemaMappingTransform] | None = None) -> Any:  # noqa: ANN401
    """Build an adapter, without requests to Infrahub, whose read of `InfraSite` returns `nodes`."""
    infrahub, netbox = SyncAdapter(name="infrahub"), SyncAdapter(name="netbox")
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    adapter.target = target
    adapter.config = SyncConfig(
        name="t",
        source=infrahub if target == "source" else netbox,
        destination=netbox if target == "source" else infrahub,
        schema_mapping=[
            SchemaMappingModel(
                name="InfraSite",
                mapping="dcim.sites",
                identifiers=["name"],
                fields=[
                    SchemaMappingField(name="name", mapping="name"),
                    SchemaMappingField(name="description", mapping="description"),
                ],
                transforms=transforms,
            )
        ],
    )
    adapter.client = MagicMock()
    adapter.client.all.return_value = nodes
    adapter.schema = {}
    adapter.source_node = None
    adapter.owner_node = None
    adapter.continue_on_error = False
    adapter.InfraSite = InfraSite  # ty: ignore[missing-attribute]
    Adapter.__init__(adapter)  # noqa: PLC2801  # pylint: disable=non-parent-init-called
    # Each conversion returns a new dict, as the real conversion does.
    adapter.infrahub_node_to_diffsync = lambda node: dict(node.payload)  # ty: ignore[invalid-assignment,no-matching-overload]
    return adapter


def _stored(adapter: Any) -> list[tuple[str, FakeNode]]:  # noqa: ANN401
    """Return the (unique id, node) pairs the loader stored, in order."""
    return [(call.kwargs["key"], call.kwargs["node"]) for call in adapter.client.store.set.call_args_list]


TARGETS = pytest.mark.parametrize("target", ["destination", "source"])


def _site(label: str, local_id: str, name: str, description: str = "") -> FakeNode:
    return FakeNode(label, {"local_id": local_id, "name": name, "description": description})


@TARGETS
def test_each_record_is_stored_with_its_own_node(target: str) -> None:
    nodes = [_site(f"n{index}", f"id-{index}", f"site-{index}") for index in range(50)]
    adapter = _adapter(target, nodes)

    adapter.model_loader("InfraSite", InfraSite)

    assert _stored(adapter) == [(f"site-{index}", nodes[index]) for index in range(50)]


@TARGETS
def test_equal_records_are_both_stored_with_the_first_node(target: str) -> None:
    first = _site("first", "id-1", "paris")
    second = _site("second", "id-1", "paris")
    adapter = _adapter(target, [first, second])

    adapter.model_loader("InfraSite", InfraSite)

    assert _stored(adapter) == [("paris", first), ("paris", first)]


@TARGETS
def test_records_sharing_a_local_id_with_different_content_keep_their_own_node(target: str) -> None:
    first = _site("first", "id-1", "paris")
    second = _site("second", "id-1", "lyon")
    adapter = _adapter(target, [first, second])

    adapter.model_loader("InfraSite", InfraSite)

    assert _stored(adapter) == [("paris", first), ("lyon", second)]


def test_source_transform_keeps_each_record_with_its_own_node() -> None:
    nodes = [_site("a", "id-a", "paris", "dc"), _site("b", "id-b", "lyon", "dc")]
    transforms = [SchemaMappingTransform(field="description", expression="{{ description }}-{{ name }}")]
    adapter = _adapter("source", nodes, transforms)

    adapter.model_loader("InfraSite", InfraSite)

    assert _stored(adapter) == [("paris", nodes[0]), ("lyon", nodes[1])]
    descriptions = {item.get_unique_id(): item.description for item in adapter.get_all("InfraSite")}
    assert descriptions == {"paris": "dc-paris", "lyon": "dc-lyon"}


def test_source_transform_that_makes_two_records_equal_stores_both_with_the_first_node() -> None:
    """A transform that rewrites `local_id` and `name` makes the two records equal."""
    first = _site("first", "id-1", "paris")
    second = _site("second", "id-2", "lyon")
    transforms = [
        SchemaMappingTransform(field="local_id", expression="same"),
        SchemaMappingTransform(field="name", expression="merged"),
    ]
    adapter = _adapter("source", [first, second], transforms)

    adapter.model_loader("InfraSite", InfraSite)

    assert _stored(adapter) == [("merged", first), ("merged", first)]


def test_records_copied_by_the_transform_step_are_matched_by_content() -> None:
    nodes = [_site("a", "id-a", "paris"), _site("b", "id-b", "lyon")]
    adapter = _adapter("source", nodes)
    adapter.InfraSite = InfraSiteCopyingTransform

    adapter.model_loader("InfraSite", InfraSiteCopyingTransform)

    assert _stored(adapter) == [("paris", nodes[0]), ("lyon", nodes[1])]


@pytest.mark.parametrize(
    ("name_expression", "expected_names", "expected_nodes"),
    [
        pytest.param("merged", ["merged", "merged"], ["first", "first"], id="equal-records"),
        pytest.param("{{ name }}", ["paris", "lyon"], ["first", "second"], id="different-records"),
    ],
)
def test_records_whose_local_id_cannot_be_hashed_are_matched_by_content(
    name_expression: str, expected_names: list[str], expected_nodes: list[str]
) -> None:
    """A transform that turns `local_id` into a list still finds the first equal record's node."""
    first = _site("first", "id-1", "paris")
    second = _site("second", "id-2", "lyon")
    transforms = [
        SchemaMappingTransform(field="local_id", expression="{{ ['same'] }}"),
        SchemaMappingTransform(field="name", expression=name_expression),
    ]
    adapter = _adapter("source", [first, second], transforms)
    adapter.InfraSite = InfraSiteAnyLocalId

    adapter.model_loader("InfraSite", InfraSiteAnyLocalId)

    assert [(key, node.label) for key, node in _stored(adapter)] == list(
        zip(expected_names, expected_nodes, strict=True)
    )


class InfraSiteBytesLocalId(InfraSiteAnyLocalId):
    """A site model whose transform step gives equal records a `bytes` and a `bytearray` `local_id`."""

    _modelname = "InfraSite"

    @classmethod
    def transform_records(cls, records: list[dict], schema_mapping: SchemaMappingModel) -> list[dict]:
        """Set equal `local_id` values of two types and the same name on every record."""
        del schema_mapping
        for index, record in enumerate(records):
            record["local_id"] = b"same" if index == 0 else bytearray(b"same")
            record["name"] = "merged"
        return records


def test_equal_records_with_a_bytes_and_a_bytearray_local_id_are_both_stored_with_the_first_node() -> None:
    """`b"same" == bytearray(b"same")`, but only the `bytes` value can be hashed."""
    first = _site("first", "id-1", "paris")
    second = _site("second", "id-2", "lyon")
    adapter = _adapter("source", [first, second])
    adapter.InfraSite = InfraSiteBytesLocalId

    adapter.model_loader("InfraSite", InfraSiteBytesLocalId)

    assert [(key, node.label) for key, node in _stored(adapter)] == [("merged", "first"), ("merged", "first")]


def test_continue_on_error_skips_a_record_whose_local_id_transform_names_an_undefined_variable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The transform leaves a Jinja `StrictUndefined` in `local_id`; building the model then fails and is skipped.

    The skip warning cannot format a `StrictUndefined`, and pytest's log handler re-raises that
    error, so the test keeps the adapter's logger above the warning level.
    """
    caplog.set_level(logging.ERROR, logger=infrahub_adapter.__name__)
    adapter = _adapter(
        "source",
        [_site("only", "id-1", "paris")],
        [SchemaMappingTransform(field="local_id", expression="{{ missing }}")],
    )
    adapter.continue_on_error = True

    adapter.model_loader("InfraSite", InfraSite)

    assert _stored(adapter) == []
    assert adapter.get_all("InfraSite") == []
