"""IP Fabric reference conversion.

Moved from `tests/adapters/test_reference_conversion_optional_sdk.py` of the repository root, which
imported the IP Fabric module of the Sync package against a stub of `ipfabric`, because its
environment does not have the client. The module and that file left the Sync package (spec 031,
T072). This project installs `ipfabric`, so the adapter module is imported as it is.
"""

from __future__ import annotations

import importlib
import types
from typing import Any

import pytest
from diffsync.store.local import LocalStore

from infrahub_sync import SchemaMappingField, SchemaMappingModel


@pytest.fixture
def ipfabricsync_module() -> types.ModuleType:
    """The adapter module of the project, with the real `ipfabric`."""
    return importlib.import_module("infrahub_sync_ipfabricsync.adapter")


def _holder(*, peer_model: type[Any], peers: dict[str, str], identifier_mapping: str):
    """Build a small holder carrying `store` and `config`, following the ACI reference-conversion test style.

    `identifier_mapping` is the source-object key that the peer model's `name` identifier
    resolves to, matching how `build_mapping` reads identifiers directly off the caller's
    top-level source object.
    """
    holder = types.SimpleNamespace()
    setattr(holder, peer_model._modelname, peer_model)
    holder.store = LocalStore(adapter=holder)
    for local_id, name in peers.items():
        peer = peer_model(name=name)
        peer.local_id = local_id
        holder.store.add(obj=peer)
    holder.config = types.SimpleNamespace(
        schema_mapping=[
            SchemaMappingModel(
                name=peer_model._modelname,
                fields=[SchemaMappingField(name="name", mapping=identifier_mapping)],
            ),
        ]
    )
    return holder


def _ipf_peer_model(module):
    """Build a minimal IP Fabric peer model referenced by `_ipf_record_model`."""

    class IpfPeer(module.IpfabricsyncModel):
        _modelname = "IpfPeer"
        _identifiers = ("name",)
        name: str

    return IpfPeer


def _ipf_record_model(module):
    """Build a minimal IP Fabric record model with scalar and list peer references."""

    class IpfRecord(module.IpfabricsyncModel):
        _modelname = "IpfRecord"
        _identifiers = ("name",)
        _attributes = ("peer",)
        name: str
        peer: str | None = None
        peers: list[str] | None = []  # noqa: RUF012 - `is_list` reads this default

    return IpfRecord


IPF_SCALAR_FIELD = SchemaMappingField(name="peer", mapping="peer_id", reference="IpfPeer")
IPF_LIST_FIELD = SchemaMappingField(name="peers", mapping="peer_ids", reference="IpfPeer")


def test_ipfabric_peer_found_resolves_to_unique_id(ipfabricsync_module) -> None:
    """A scalar reference resolves to the matching peer's unique id."""
    peer_model = _ipf_peer_model(ipfabricsync_module)
    record_model = _ipf_record_model(ipfabricsync_module)
    holder = _holder(peer_model=peer_model, peers={"peer-1": "zulu"}, identifier_mapping="peer_id")
    mapping = SchemaMappingModel(name=record_model._modelname, fields=[IPF_SCALAR_FIELD])

    data = ipfabricsync_module.IpfabricsyncAdapter.record_to_data(
        holder, record={"id": "record-1", "peer_id": "zulu"}, element=mapping, model=record_model
    )

    assert data["peer"] == "zulu"


def test_ipfabric_peer_missing_resolves_to_none_and_is_not_emptied(ipfabricsync_module) -> None:
    """An unresolved scalar reference is `None`, not an error, and it is recorded so the plan does not empty it.

    The source names a peer that its read did not store. The adapter records the reference in
    `filtered_peer_fields` (spec 019 research R7), so derivation leaves the relationship as it is.
    """
    from infrahub_sync import DiffSyncMixin

    class _ReadingHolder(DiffSyncMixin):
        """The read state of a real adapter, without a client: only `store` and `config` are set."""

    peer_model = _ipf_peer_model(ipfabricsync_module)
    record_model = _ipf_record_model(ipfabricsync_module)
    holder = object.__new__(_ReadingHolder)
    vars(holder).update(vars(_holder(peer_model=peer_model, peers={}, identifier_mapping="peer_id")))
    mapping = SchemaMappingModel(name=record_model._modelname, fields=[IPF_SCALAR_FIELD])

    data = ipfabricsync_module.IpfabricsyncAdapter.record_to_data(
        holder, record={"id": "record-1", "peer_id": "missing"}, element=mapping, model=record_model
    )

    assert data["peer"] is None
    assert holder.filtered_peer_fields == frozenset({("IpfRecord", "record-1", "peer")})


def test_ipfabric_list_valued_reference_field_is_left_unset(ipfabricsync_module) -> None:
    """A list-valued reference field is not populated; only the scalar branch is implemented."""
    peer_model = _ipf_peer_model(ipfabricsync_module)
    record_model = _ipf_record_model(ipfabricsync_module)
    holder = _holder(peer_model=peer_model, peers={"peer-1": "zulu", "peer-2": "alpha"}, identifier_mapping="peer_ids")
    mapping = SchemaMappingModel(name=record_model._modelname, fields=[IPF_LIST_FIELD])

    data = ipfabricsync_module.IpfabricsyncAdapter.record_to_data(
        holder, record={"id": "record-1", "peer_ids": ["zulu", "alpha"]}, element=mapping, model=record_model
    )

    assert "peers" not in data
