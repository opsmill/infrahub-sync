"""Filters and transforms run only for the adapter instance built with `target="source"` (SYNC-103).

Moved from `tests/adapters/test_same_type_sync_filter_role.py` of the Sync repository, where it built
the ACI module of the Sync package. The engine passes the role explicitly; comparing the configured
adapter name with the adapter type breaks when both sides of a sync use the same adapter type,
because the comparison is then true for both instances. The adapter reads through the base-class
read loop: `DiffSyncMixin.model_loader` filters through `filter_source_records`, on the source side
only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock, patch

import pytest

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync_aci.adapter import AciAdapter, AciModel

if TYPE_CHECKING:
    from collections.abc import Iterator

ELEMENT_NAME = "InfraDevice"


@pytest.fixture(autouse=True)
def _restore_device_mapping() -> Iterator[None]:
    """The constructor writes the mapping of the devices on the model class."""
    original = AciModel._device_mapping
    yield
    AciModel._device_mapping = original


def _run_model_loader(*, target: str, source_name: str, dest_name: str) -> MagicMock:
    """Build the adapter for `target`, load one element, and return the filter step that the loop called."""
    # The read loop of the adapter skips an element with no `fields` entry.
    config = SyncConfig(
        name="t",
        source=SyncAdapter(name=source_name),
        destination=SyncAdapter(name=dest_name),
        schema_mapping=[
            SchemaMappingModel(
                name=ELEMENT_NAME,
                mapping="dcim.devices",
                fields=[SchemaMappingField(name="name", mapping="name")],
            )
        ],
    )
    with patch.object(AciAdapter, "_create_aci_client", return_value=MagicMock()):
        adapter = AciAdapter(
            target=target,
            adapter=SyncAdapter(
                name="aci", settings={"url": "https://example.invalid", "username": "u", "password": "p"}
            ),
            config=config,
        )
    cast("MagicMock", adapter.client).get.return_value = MagicMock(json=MagicMock(return_value={"imdata": []}))
    filter_step = MagicMock(side_effect=adapter.filter_source_records)
    adapter.filter_source_records = filter_step  # ty: ignore[invalid-assignment]
    adapter.model_loader(ELEMENT_NAME, MagicMock())
    return filter_step


@pytest.mark.parametrize(("other_side"), ["aci", "infrahub"])
def test_filters_and_transforms_run_only_for_the_source_role(other_side: str) -> None:
    """Same-type sync (both sides `aci`) and heterogeneous sync: only the source instance filters."""
    source = _run_model_loader(target="source", source_name="aci", dest_name=other_side)
    destination = _run_model_loader(target="destination", source_name=other_side, dest_name="aci")

    assert source.called
    assert not destination.called
