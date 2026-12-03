"""The Slurp'it adapter turns a reference to a peer into the unique identifier of the peer, or skips it.

Moved from `tests/adapters/test_reference_conversion_optional_sdk.py` of the Sync repository, where it
imported the Slurp'it module of the Sync package against a stub of `slurpit`. This project installs
`slurpit-sdk`, so the tests import the adapter as it is.
"""

from __future__ import annotations

import types
from typing import Any

from diffsync.store.local import LocalStore

from infrahub_sync import SchemaMappingField, SchemaMappingModel
from infrahub_sync_slurpitsync.adapter import SlurpitsyncAdapter, SlurpitsyncModel


class SlurpitPeer(SlurpitsyncModel):
    _modelname = "SlurpitPeer"
    _identifiers = ("name",)
    name: str


class SlurpitRecord(SlurpitsyncModel):
    _modelname = "SlurpitRecord"
    _identifiers = ("name",)
    _attributes = ("peer",)
    name: str
    peer: str | None = None
    peers: list[str] | None = []  # noqa: RUF012 - `is_list` reads this default


SCALAR_FIELD = SchemaMappingField(name="peer", mapping="peer_id", reference="SlurpitPeer")
LIST_FIELD = SchemaMappingField(name="peers", mapping="peer_ids", reference="SlurpitPeer")


def _holder(*, peers: dict[str, str], identifier_mapping: str) -> Any:  # noqa: ANN401 - a stand-in for the adapter
    """A stand-in for the adapter: its store holds the peers, and it has the list `skipped`.

    `identifier_mapping` is the key of the source record that the identifier `name` of the peer
    model reads, as `build_mapping` reads identifiers from the top level of the source record.
    """
    holder = types.SimpleNamespace()
    setattr(holder, SlurpitPeer._modelname, SlurpitPeer)
    holder.store = LocalStore(adapter=holder)
    for local_id, name in peers.items():
        peer = SlurpitPeer(name=name)
        peer.local_id = local_id
        holder.store.add(obj=peer)
    holder.config = types.SimpleNamespace(
        schema_mapping=[
            SchemaMappingModel(
                name=SlurpitPeer._modelname,
                fields=[SchemaMappingField(name="name", mapping=identifier_mapping)],
            ),
        ]
    )
    holder.skipped = []
    return holder


def test_a_scalar_reference_to_a_peer_that_exists_gives_its_unique_id() -> None:
    holder = _holder(peers={"peer-1": "zulu"}, identifier_mapping="peer_id")
    mapping = SchemaMappingModel(name=SlurpitRecord._modelname, fields=[SCALAR_FIELD])

    data = SlurpitsyncAdapter.slurpit_obj_to_diffsync(
        holder, obj={"id": "record-1", "peer_id": "zulu"}, mapping=mapping, model=SlurpitRecord
    )

    assert data is not None
    assert data["peer"] == "zulu"
    assert holder.skipped == []


def test_a_scalar_reference_to_a_missing_peer_skips_the_record() -> None:
    """The adapter adds the value to `skipped` and returns `None`."""
    holder = _holder(peers={}, identifier_mapping="peer_id")
    mapping = SchemaMappingModel(name=SlurpitRecord._modelname, fields=[SCALAR_FIELD])

    data = SlurpitsyncAdapter.slurpit_obj_to_diffsync(
        holder, obj={"id": "record-1", "peer_id": "missing"}, mapping=mapping, model=SlurpitRecord
    )

    assert data is None
    assert holder.skipped == ["missing"]


def test_a_list_reference_gives_the_unique_id_of_the_matching_peer() -> None:
    holder = _holder(peers={"peer-1": "zulu", "peer-2": "alpha"}, identifier_mapping="peer_ids")
    mapping = SchemaMappingModel(name=SlurpitRecord._modelname, fields=[LIST_FIELD])

    data = SlurpitsyncAdapter.slurpit_obj_to_diffsync(
        holder, obj={"id": "record-1", "peer_ids": "alpha"}, mapping=mapping, model=SlurpitRecord
    )

    assert data is not None
    assert data["peers"] == ["alpha"]
    assert holder.skipped == []


def test_a_list_reference_to_a_missing_peer_is_skipped_and_the_record_is_kept() -> None:
    """The adapter adds the value to `skipped` and keeps the record with an empty list."""
    holder = _holder(peers={}, identifier_mapping="peer_ids")
    mapping = SchemaMappingModel(name=SlurpitRecord._modelname, fields=[LIST_FIELD])

    data = SlurpitsyncAdapter.slurpit_obj_to_diffsync(
        holder, obj={"id": "record-1", "peer_ids": "missing"}, mapping=mapping, model=SlurpitRecord
    )

    assert data is not None
    assert data["peers"] == []
    assert holder.skipped == ["missing"]
