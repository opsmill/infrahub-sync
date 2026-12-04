"""ACI reference conversion without a provider client or optional provider SDKs."""

from __future__ import annotations

from typing import Any

import pytest
from diffsync.store.local import LocalStore

from infrahub_sync import PeerNotFoundError, SchemaMappingField, SchemaMappingModel, not_in_source_placeholder
from infrahub_sync_aci.adapter import AciAdapter, AciModel


class AciPeer(AciModel):
    """A stored model that source records can reference."""

    _modelname = "AciPeer"
    _identifiers = ("name",)
    name: str


class AciRecord(AciModel):
    """An ACI-shaped model with scalar and list reference fields."""

    _modelname = "AciRecord"
    _identifiers = ("name",)
    _attributes = ("primary_peer", "peers")
    name: str
    primary_peer: str | None = None
    peers: list[str] | None = []  # noqa: RUF012 - `is_list` reads this default


SCALAR_FIELD = SchemaMappingField(
    name="primary_peer",
    mapping="attributes.primary",
    reference=AciPeer._modelname,
)
LIST_FIELD = SchemaMappingField(
    name="peers",
    mapping="attributes.peers",
    reference=AciPeer._modelname,
)


def _adapter(peers: dict[str, str]) -> AciAdapter:
    """Build an offline adapter backed by a real DiffSync `LocalStore`."""
    adapter = object.__new__(AciAdapter)
    adapter.store = LocalStore()
    for local_id, name in peers.items():
        peer = AciPeer(name=name)
        peer.local_id = local_id
        adapter.store.add(obj=peer)
    return adapter


def _convert(
    *,
    adapter: AciAdapter,
    fields: list[SchemaMappingField],
    attributes: dict[str, Any],
) -> dict[str, Any]:
    """Run the real ACI converter against its ordinary nested source shape."""
    mapping = SchemaMappingModel(name=AciRecord._modelname, fields=fields)
    source = {"id": "record-1", "attributes": attributes}
    return adapter.record_to_data(source, mapping, AciRecord)


def test_empty_store_preserves_an_absent_scalar_reference() -> None:
    """An absent scalar reference remains `None` when the store is empty."""
    adapter = _adapter({})

    data = _convert(adapter=adapter, fields=[SCALAR_FIELD], attributes={})

    assert type(adapter.store.get_all(model=AciPeer._modelname)) is list
    assert data == {"local_id": "record-1", "primary_peer": None}


@pytest.mark.parametrize(
    "peers",
    [
        pytest.param({}, id="empty-store"),
        pytest.param({"other": "unrelated"}, id="peer-absent"),
    ],
)
def test_missing_optional_list_peer_is_a_placeholder(peers: dict[str, str]) -> None:
    """An unresolved item of an optional list is a placeholder and a load report entry (spec 007 R5).

    Before spec 007 the adapter raised `ValueError`.
    """
    adapter = _adapter(peers)

    data = _convert(
        adapter=adapter,
        fields=[LIST_FIELD],
        attributes={"peers": ["missing"]},
    )

    assert data["peers"] == [not_in_source_placeholder("AciPeer", "missing")]
    assert [(entry.reason, entry.field, entry.loaded) for entry in adapter.load_report.entries] == [
        ("peer_not_found_in_source", "peers", True)
    ]


class AciRequiredRecord(AciModel):
    """An ACI-shaped model whose scalar reference needs a peer: its annotation does not accept `None`."""

    _modelname = "AciRequiredRecord"
    _identifiers = ("name",)
    _attributes = ("primary_peer",)
    name: str
    primary_peer: str


def test_missing_optional_scalar_peer_is_a_placeholder() -> None:
    """A one-peer optional reference whose peer the source does not return keeps the record (spec 007 R5).

    Moved from the ACI case of `tests/adapters/test_peer_not_found_in_source.py` of the Sync
    repository, at the level of `record_to_data`: the plan problem is the same for every adapter.
    """
    adapter = _adapter({"other": "unrelated"})

    data = _convert(adapter=adapter, fields=[SCALAR_FIELD], attributes={"primary": "missing"})

    assert data["primary_peer"] == not_in_source_placeholder("AciPeer", "missing")
    assert [(entry.reason, entry.field, entry.loaded) for entry in adapter.load_report.entries] == [
        ("peer_not_found_in_source", "primary_peer", True)
    ]


def test_missing_required_scalar_peer_refuses_the_record() -> None:
    """A required reference whose peer the source does not return leaves the record out.

    The admission step of the read loop catches the error, records the record in the load report and
    leaves it out; the recorded plan of `tests/adapters_parity/test_aci_project.py` of the Sync
    repository shows that outcome for an interface of a device the source does not return.
    """
    adapter = _adapter({"other": "unrelated"})
    mapping = SchemaMappingModel(name=AciRequiredRecord._modelname, fields=[SCALAR_FIELD])
    source = {"id": "record-1", "attributes": {"primary": "missing"}}

    with pytest.raises(PeerNotFoundError):
        adapter.record_to_data(source, mapping, AciRequiredRecord)


def test_scalar_reference_resolves_to_the_matching_peer_unique_id() -> None:
    """A scalar reference resolves by local id and emits the peer unique id."""
    adapter = _adapter({"peer-1": "zulu"})

    data = _convert(
        adapter=adapter,
        fields=[SCALAR_FIELD],
        attributes={"primary": "peer-1"},
    )

    assert data["primary_peer"] == "zulu"


def test_list_references_skip_falsy_items_and_sort_resolved_unique_ids() -> None:
    """List conversion skips falsy entries and sorts contrary to source order."""
    adapter = _adapter({"peer-1": "zulu", "peer-2": "alpha"})

    data = _convert(
        adapter=adapter,
        fields=[LIST_FIELD],
        attributes={
            "peers": [
                None,
                "",
                "peer-1",
                False,
                0,
                "peer-2",
            ]
        },
    )

    assert data["peers"] == ["alpha", "zulu"]
