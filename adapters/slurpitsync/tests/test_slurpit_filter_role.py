"""Filters and transforms run only for the adapter instance built with `target="source"` (SYNC-103).

Moved from `tests/adapters/test_same_type_sync_filter_role.py` of the Sync repository, where it built
the Slurp'it module of the Sync package. The engine passes the role explicitly; comparing the
configured adapter name with the adapter type breaks when both sides of a sync use the same adapter
type, because the comparison is then true for both instances. The adapter reads through the
base-class read loop: `DiffSyncMixin.model_loader` filters through `filter_source_records`, on the
source side only.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from infrahub_sync import SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync_slurpitsync.adapter import SlurpitsyncAdapter

ELEMENT_NAME = "InfraDevice"


def _run_model_loader(*, target: str, source_name: str, dest_name: str) -> MagicMock:
    """Build the adapter for `target`, load one element, and return the filter step that the loop called."""
    # A plain mapping (with no dot) names a method of the adapter: `fake_resource` returns no record.
    config = SyncConfig(
        name="t",
        source=SyncAdapter(name=source_name),
        destination=SyncAdapter(name=dest_name),
        schema_mapping=[SchemaMappingModel(name=ELEMENT_NAME, mapping="fake_resource", fields=[])],
    )
    with patch.object(SlurpitsyncAdapter, "_create_slurpit_client", return_value=MagicMock()):
        adapter = SlurpitsyncAdapter(
            target=target,
            adapter=SyncAdapter(name="slurpitsync", settings={"url": "https://example.invalid", "token": "x"}),
            config=config,
        )
    try:
        adapter.fake_resource = list  # ty: ignore[unresolved-attribute]
        filter_step = MagicMock(side_effect=adapter.filter_source_records)
        adapter.filter_source_records = filter_step  # ty: ignore[invalid-assignment]
        adapter.model_loader(ELEMENT_NAME, MagicMock())
    finally:
        adapter.close()
    return filter_step


@pytest.mark.parametrize("other_side", ["slurpitsync", "infrahub"])
def test_filters_and_transforms_run_only_for_the_source_role(other_side: str) -> None:
    """Same-type sync (both sides `slurpitsync`) and heterogeneous sync: only the source instance filters."""
    source = _run_model_loader(target="source", source_name="slurpitsync", dest_name=other_side)
    destination = _run_model_loader(target="destination", source_name=other_side, dest_name="slurpitsync")

    assert source.called
    assert not destination.called
