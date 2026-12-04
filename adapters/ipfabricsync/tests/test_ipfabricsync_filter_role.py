"""Filters and transforms run only for the adapter instance built with `target="source"` (SYNC-103).

Moved from `tests/adapters/test_same_type_sync_filter_role.py` of the Sync repository, where it built
the IP Fabric module of the Sync package against a stub of `ipfabric`. The engine passes the role
explicitly; comparing the configured adapter name with the adapter type breaks when both sides of a
sync use the same adapter type, because the comparison is then true for both instances. The adapter
reads through the base-class read loop: `DiffSyncMixin.model_loader` filters through
`filter_source_records`, on the source side only.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from infrahub_sync import SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync_ipfabricsync.adapter import IpfabricsyncAdapter

ELEMENT_NAME = "InfraDevice"


def _run_model_loader(*, target: str, source_name: str, dest_name: str) -> MagicMock:
    """Build the adapter for `target`, load one element, and return the filter step that the loop called."""
    config = SyncConfig(
        name="t",
        source=SyncAdapter(name=source_name),
        destination=SyncAdapter(name=dest_name),
        schema_mapping=[SchemaMappingModel(name=ELEMENT_NAME, mapping="dcim.devices", fields=[])],
    )
    client = MagicMock()
    client.fetch_all.return_value = []
    with patch.object(IpfabricsyncAdapter, "_create_ipfabric_client", return_value=client):
        adapter = IpfabricsyncAdapter(
            target=target,
            adapter=SyncAdapter(name="ipfabricsync", settings={"base_url": "https://example.invalid", "auth": "x"}),
            config=config,
        )
    filter_step = MagicMock(side_effect=adapter.filter_source_records)
    adapter.filter_source_records = filter_step  # ty: ignore[invalid-assignment]
    adapter.model_loader(ELEMENT_NAME, MagicMock())
    return filter_step


@pytest.mark.parametrize("other_side", ["ipfabricsync", "infrahub"])
def test_filters_and_transforms_run_only_for_the_source_role(other_side: str) -> None:
    """Same-type sync (both sides `ipfabricsync`) and heterogeneous sync: only the source instance filters."""
    source = _run_model_loader(target="source", source_name="ipfabricsync", dest_name=other_side)
    destination = _run_model_loader(target="destination", source_name=other_side, dest_name="ipfabricsync")

    assert source.called
    assert not destination.called
