"""Live checks of how the Infrahub adapter reads and updates a large group.

The unit tests in ``tests/adapters/test_infrahub_group_members.py`` count requests against
a fake GraphQL server. These tests check, on a live Infrahub, the server behaviour those
counts rely on:

- a group read returns every member in one nested list, with no truncation;
- a read by ids with ``limit`` returns every node asked for;
- an upsert that carries only the id and the changed fields is accepted, including on a
  kind with a mandatory attribute it does not send, and leaves the other fields as they were;
- an upsert that carries the member list replaces the members with that list.

Skipped automatically when ``INFRAHUB_ADDRESS`` + ``INFRAHUB_API_TOKEN`` are not set. The
group gets ``INFRAHUB_SYNC_GROUP_MEMBERS`` members (default 1200, more than two pages of
500). Run locally with::

    INFRAHUB_ADDRESS=http://localhost:8000 \\
    INFRAHUB_API_TOKEN=<token> \\
    pytest tests/integration/test_infrahub_group_members_integration.py -m integration
"""

from __future__ import annotations

import os
import time
import uuid
from typing import TYPE_CHECKING, cast

import pytest
import requests
from diffsync import Adapter

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters.infrahub import InfrahubAdapter, InfrahubModel

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sdk import InfrahubClientSync
    from infrahub_sdk.node import Attribute, RelationshipManagerSync

pytestmark = pytest.mark.integration

_SCHEMA = {
    "version": "1.0",
    "nodes": [
        {
            "name": "GroupMemberProbe",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [
                {"name": "name", "kind": "Text", "unique": True},
                {"name": "serial", "kind": "Text", "optional": True},
                # Mandatory, and never sent by a partial upsert of `serial`.
                {"name": "role", "kind": "Text", "optional": False},
            ],
        },
    ],
}

_REPLACED = 10


class TestGroupMemberProbe(InfrahubModel):
    """DiffSync model of a probe node, keyed on its name."""

    __test__ = False
    _modelname = "TestGroupMemberProbe"
    _identifiers = ("name",)
    _attributes = ("serial",)

    name: str
    serial: str | None = None


class CoreStandardGroup(InfrahubModel):
    """DiffSync model of a standard group, whose members relationship points to the generic CoreNode."""

    _modelname = "CoreStandardGroup"
    _identifiers = ("name",)
    _attributes = ("members",)

    name: str
    members: list[str] = []  # noqa: RUF012  # a pydantic field, copied per instance


def _env_or_skip() -> tuple[str, str]:
    address = os.environ.get("INFRAHUB_ADDRESS")
    token = os.environ.get("INFRAHUB_API_TOKEN")
    if not address or not token:
        pytest.skip("INFRAHUB_ADDRESS and INFRAHUB_API_TOKEN must be set")
    return address, token


def _await_schema_kind(address: str, token: str, kind: str, timeout: float = 90.0) -> None:
    """Block until the destination serves `kind`: a schema load returns before its kinds can be queried."""
    deadline = time.monotonic() + timeout
    while True:
        response = requests.get(f"{address}/api/schema?branch=main", headers={"X-INFRAHUB-KEY": token}, timeout=30)
        response.raise_for_status()
        if any(node["kind"] == kind for node in response.json().get("nodes", [])):
            return
        if time.monotonic() >= deadline:
            msg = f"The destination did not serve {kind!r} within {timeout:.0f}s of a successful schema load."
            raise AssertionError(msg)
        time.sleep(1.0)


def _client(address: str, token: str) -> InfrahubClientSync:
    from infrahub_sdk import Config, InfrahubClientSync

    return InfrahubClientSync(config=Config(address=address, api_token=token, pagination_size=500))


@pytest.fixture
def live_group() -> Iterator[tuple[InfrahubClientSync, str, list[str]]]:
    """Create probe nodes and one group holding all but the last `_REPLACED` of them; tear them down."""
    address, token = _env_or_skip()
    response = requests.post(
        f"{address}/api/schema/load?branch=main",
        headers={"X-INFRAHUB-KEY": token, "Content-Type": "application/json"},
        json={"schemas": [_SCHEMA]},
        timeout=60,
    )
    response.raise_for_status()
    _await_schema_kind(address, token, "TestGroupMemberProbe")
    client = _client(address, token)
    prefix = uuid.uuid4().hex[:8]
    count = int(os.environ.get("INFRAHUB_SYNC_GROUP_MEMBERS", "1200")) + _REPLACED
    batch = client.create_batch()
    nodes = []
    for index in range(count):
        node = client.create(
            kind="TestGroupMemberProbe",
            name=f"{prefix}-{index:05d}",
            serial=f"SN{index}",
            role="leaf",
        )
        nodes.append(node)
        batch.add(task=node.save, node=node)
    for _ in batch.execute():
        pass
    names = [node.name.value for node in nodes]  # ty: ignore[missing-union-attribute]
    group = client.create(kind="CoreStandardGroup", name=f"{prefix}-group", members=nodes[:-_REPLACED])
    group.save()
    try:
        yield client, f"{prefix}-group", names
    finally:
        group.delete()
        batch = client.create_batch()
        for node in nodes:
            batch.add(task=node.delete, node=node)
        for _ in batch.execute():
            pass


def _adapter(client: InfrahubClientSync) -> InfrahubAdapter:
    """Build a destination adapter on `client`, mapping the probe nodes and standard groups."""
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    Adapter.__init__(adapter)  # noqa: PLC2801  # pylint: disable=non-parent-init-called
    adapter.target = "destination"
    adapter.config = SyncConfig(
        name="integration",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="infrahub"),
        schema_mapping=[
            SchemaMappingModel(
                name="TestGroupMemberProbe",
                mapping="probes",
                identifiers=["name"],
                fields=[SchemaMappingField(name=n, mapping=n) for n in ("name", "serial")],
            ),
            SchemaMappingModel(
                name="CoreStandardGroup",
                mapping="groups",
                identifiers=["name"],
                fields=[
                    SchemaMappingField(name="name", mapping="name"),
                    SchemaMappingField(name="members", mapping="members", reference="TestGroupMemberProbe"),
                ],
            ),
        ],
    )
    adapter.client = client
    adapter.schema = client.schema.all(branch="main")
    adapter.source_node = None
    adapter.owner_node = None
    adapter.continue_on_error = False
    adapter.TestGroupMemberProbe = TestGroupMemberProbe  # ty: ignore[missing-attribute]
    adapter.CoreStandardGroup = CoreStandardGroup  # ty: ignore[missing-attribute]
    return adapter


def _member_names(client: InfrahubClientSync, group_name: str) -> set[str]:
    group = client.get(kind="CoreStandardGroup", name__value=group_name, only=["members"], populate_store=False)
    ids = cast("RelationshipManagerSync", group.members).peer_ids
    nodes = client.filters(kind="TestGroupMemberProbe", ids=ids, limit=len(ids), only=["name"], populate_store=False)
    return {cast("Attribute", node.name).value for node in nodes}


def test_large_group_is_read_whole_and_its_members_are_replaced(
    live_group: tuple[InfrahubClientSync, str, list[str]],
) -> None:
    client, group_name, names = live_group
    adapter = _adapter(client)

    # The group is read before its members: every member comes from the nested list and is
    # then read by ids, in pages with `limit`.
    adapter.model_loader("CoreStandardGroup", CoreStandardGroup)
    group = adapter.get("CoreStandardGroup", group_name)
    assert group.get_attrs()["members"] == sorted(names[:-_REPLACED])

    # Replace the first `_REPLACED` members with the `_REPLACED` nodes outside the group.
    adapter.model_loader("TestGroupMemberProbe", TestGroupMemberProbe)
    wanted = sorted(names[_REPLACED:])
    group.update(attrs={"members": wanted})

    assert _member_names(client, group_name) == set(wanted)


def test_partial_upsert_keeps_the_fields_it_does_not_send(
    live_group: tuple[InfrahubClientSync, str, list[str]],
) -> None:
    client, _, names = live_group
    adapter = _adapter(client)
    adapter.model_loader("TestGroupMemberProbe", TestGroupMemberProbe)
    probe = adapter.get("TestGroupMemberProbe", names[0])

    probe.update(attrs={"serial": "NEW"})

    node = client.get(kind="TestGroupMemberProbe", name__value=names[0], populate_store=False)
    assert cast("Attribute", node.serial).value == "NEW"
    assert cast("Attribute", node.role).value == "leaf"
