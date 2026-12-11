"""Check, live, which relationship changes move `node_metadata.updated_at` (spec 038, FR-015).

A warm plan reads from an Infrahub destination only the nodes whose `updated_at` is after a saved
cursor (`node_metadata__updated_at__after`). A node whose only change is a relationship must
therefore get a new `updated_at`, or the warm plan keeps its old peers. One live check on
Infrahub 1.12.5 showed that adding a member to a `CoreStandardGroup` moved `updated_at` on the
group and on the member. Each test below checks one more case and asserts that `updated_at`
moved on every node whose relationship changed:

- a peer added to a cardinality-many relationship: the node and the peer;
- a peer removed from it: the node and the peer;
- a cardinality-one relationship changed: the node, the old peer and the new peer;
- a peer deleted: the node that held it;
- a peer renamed: the node that holds it;
- a relationship added on a branch, then merged: the node and the peer, on main, after a change
  made on main between the branch change and the merge.

A test that fails names every node whose `updated_at` did not move. Record the results in
`dev/specs/038-infrahub-incremental-read/infrahub-request.md`.

On Infrahub 1.11.9 and 1.12.5 (2026-12-11), four cases do not move `updated_at` on every node, and are
marked `xfail(strict=True)` with what was seen: an Infrahub version that starts moving it turns
the mark into a failure, which says to update the request and the warm read. `updated_at` is
the latest time among the node's current attributes and edges, so removing an edge can move it
back in time. These results are for changes made on a branch. On main of Infrahub 1.12.5, with
built-in kinds, every change of an edge moves `updated_at` on both ends, and only a renamed peer
leaves the node that holds it unchanged
(`dev/specs/038-infrahub-incremental-read/checks/updated_at_main_and_branch.py`).

The first five tests write to a branch each test creates and deletes. The merge test cannot: it
creates a `BuiltinTag` and a `CoreStandardGroup` on main, merges a branch into main, and deletes
the nodes it created on main at teardown. It uses built-in kinds so that no test schema reaches
main. Run it only against a disposable Infrahub. The module skips itself without a configured
destination. Run with::

    INFRAHUB_ADDRESS=http://127.0.0.1:8000 \\
    INFRAHUB_API_TOKEN=<token> \\
    uv run pytest -m integration tests/integration/test_infrahub_updated_at_relationships.py
"""

from __future__ import annotations

import os
import time
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

import pytest
import requests
from infrahub_sdk.node.attribute import Attribute

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sdk import InfrahubClientSync
    from infrahub_sdk.node import InfrahubNodeSync

pytestmark = pytest.mark.integration

TAG_KIND = "TestUpdatedAtTag"
RACK_KIND = "TestUpdatedAtRack"
SITE_KIND = "TestUpdatedAtSite"

# Wait longer than one second between the read before a change and the change, so that a
# timestamp of one-second resolution cannot hide a move. The resolution of `updated_at` is not known.
_RESOLUTION_WAIT = 1.1

_SCHEMA = {
    "version": "1.0",
    "nodes": [
        {
            "name": "UpdatedAtTag",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            "relationships": [
                {
                    "name": "racks",
                    "peer": RACK_KIND,
                    "identifier": "updatedat_rack__tag",
                    "cardinality": "many",
                    "kind": "Generic",
                    "optional": True,
                }
            ],
        },
        {
            "name": "UpdatedAtSite",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            "relationships": [
                {
                    "name": "racks",
                    "peer": RACK_KIND,
                    "identifier": "updatedat_rack__site",
                    "cardinality": "many",
                    "kind": "Generic",
                    "optional": True,
                }
            ],
        },
        {
            "name": "UpdatedAtRack",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            "relationships": [
                {
                    "name": "tags",
                    "peer": TAG_KIND,
                    "identifier": "updatedat_rack__tag",
                    "cardinality": "many",
                    "kind": "Generic",
                    "optional": True,
                },
                {
                    "name": "site",
                    "peer": SITE_KIND,
                    "identifier": "updatedat_rack__site",
                    "cardinality": "one",
                    "kind": "Generic",
                    "optional": True,
                },
            ],
        },
    ],
}


def _env_or_skip() -> tuple[str, str]:
    address = os.environ.get("INFRAHUB_ADDRESS")
    token = os.environ.get("INFRAHUB_API_TOKEN")
    if not address or not token:
        pytest.skip("INFRAHUB_ADDRESS and INFRAHUB_API_TOKEN must be set")
    return address, token


def _await_schema_kinds(address: str, token: str, kinds: tuple[str, ...], branch: str, timeout: float = 90.0) -> None:
    """Block until the destination serves every one of `kinds` on `branch`."""
    deadline = time.monotonic() + timeout
    while True:
        response = requests.get(f"{address}/api/schema?branch={branch}", headers={"X-INFRAHUB-KEY": token}, timeout=30)
        response.raise_for_status()
        missing = set(kinds) - {node["kind"] for node in response.json().get("nodes", [])}
        if not missing:
            return
        if time.monotonic() >= deadline:
            msg = f"Destination did not serve {sorted(missing)} within {timeout:.0f}s of a successful schema load."
            raise AssertionError(msg)
        time.sleep(1.0)


def _await_sdk_schema(client: InfrahubClientSync, kinds: tuple[str, ...], branch: str, timeout: float = 90.0) -> None:
    """Block until the SDK client's schema of `branch` holds every one of `kinds`.

    The REST schema can list a kind before every Infrahub process serves it, so the first test
    could fail with `SchemaNotFoundError`.
    """
    from infrahub_sdk.exceptions import SchemaNotFoundError

    deadline = time.monotonic() + timeout
    while True:
        try:
            for kind in kinds:
                client.schema.get(kind=kind, branch=branch, refresh=True)
        except SchemaNotFoundError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1.0)
        else:
            return


def _make_client(address: str, token: str, branch: str | None = None) -> InfrahubClientSync:
    from infrahub_sdk import Config, InfrahubClientSync

    settings: dict[str, Any] = {"address": address, "api_token": token}
    if branch is not None:
        settings["default_branch"] = branch
    return InfrahubClientSync(config=Config(**settings))


def _create(client: InfrahubClientSync, kind: str, data: dict[str, Any]) -> InfrahubNodeSync:
    node = client.create(kind=kind, data=data)
    node.save()
    assert node.id is not None
    return node


def _updated_at(client: InfrahubClientSync, kind: str, node_id: str) -> datetime:
    """Read the `node_metadata.updated_at` of one node, without the SDK's store."""
    node = client.get(kind=kind, id=node_id, include_metadata=True, populate_store=False)
    metadata = node.get_node_metadata()
    assert metadata is not None, f"{kind} {node_id} returned no node_metadata"
    assert metadata.updated_at is not None, f"{kind} {node_id} returned no updated_at"
    return datetime.fromisoformat(metadata.updated_at)


def _snapshot(client: InfrahubClientSync, nodes: dict[str, tuple[str, str]]) -> dict[str, datetime]:
    """Read `updated_at` for each `label -> (kind, node_id)`."""
    return {label: _updated_at(client, kind, node_id) for label, (kind, node_id) in nodes.items()}


def _not_moved(client: InfrahubClientSync, nodes: dict[str, tuple[str, str]], before: dict[str, datetime]) -> list[str]:
    """Name each node whose `updated_at` is not after its value in `before`."""
    after = _snapshot(client, nodes)
    return [
        f"{label}: {before[label].isoformat()} -> {after[label].isoformat()}"
        for label in nodes
        if after[label] <= before[label]
    ]


@pytest.fixture
def live_branch() -> Iterator[tuple[InfrahubClientSync, str]]:
    """A branch that holds the test schema. Yields `(client, prefix)`. Deleting the branch is the teardown."""
    address, token = _env_or_skip()
    prefix = f"updated-at-{uuid.uuid4().hex[:8]}"
    branch = prefix
    lifecycle_client = _make_client(address, token)
    lifecycle_client.branch.create(branch_name=branch, sync_with_git=False)
    try:
        response = requests.post(
            f"{address}/api/schema/load?branch={branch}",
            headers={"X-INFRAHUB-KEY": token, "Content-Type": "application/json"},
            json={"schemas": [_SCHEMA]},
            timeout=60,
        )
        response.raise_for_status()
        _await_schema_kinds(address, token, (TAG_KIND, RACK_KIND, SITE_KIND), branch=branch)
        client = _make_client(address, token, branch=branch)
        _await_sdk_schema(client, (TAG_KIND, RACK_KIND, SITE_KIND), branch=branch)
        yield client, prefix
    finally:
        lifecycle_client.branch.delete(branch)


def test_adding_a_peer_moves_updated_at_on_the_node_and_the_peer(
    live_branch: tuple[InfrahubClientSync, str],
) -> None:
    client, prefix = live_branch
    tag = _create(client, TAG_KIND, {"name": f"{prefix}-tag"})
    rack = _create(client, RACK_KIND, {"name": f"{prefix}-rack"})
    nodes = {"rack": (RACK_KIND, str(rack.id)), "tag": (TAG_KIND, str(tag.id))}
    before = _snapshot(client, nodes)
    time.sleep(_RESOLUTION_WAIT)

    rack.add_relationships("tags", [str(tag.id)])

    assert _not_moved(client, nodes, before) == []


@pytest.mark.xfail(
    strict=True,
    reason="Infrahub 1.11.9 and 1.12.5, on a branch: neither the node nor the removed peer moves; the peer's updated_at moves back",
)
def test_removing_a_peer_moves_updated_at_on_the_node_and_the_peer(
    live_branch: tuple[InfrahubClientSync, str],
) -> None:
    client, prefix = live_branch
    tag = _create(client, TAG_KIND, {"name": f"{prefix}-tag"})
    rack = _create(client, RACK_KIND, {"name": f"{prefix}-rack", "tags": [tag]})
    nodes = {"rack": (RACK_KIND, str(rack.id)), "tag": (TAG_KIND, str(tag.id))}
    before = _snapshot(client, nodes)
    time.sleep(_RESOLUTION_WAIT)

    rack.remove_relationships("tags", [str(tag.id)])

    assert _not_moved(client, nodes, before) == []


@pytest.mark.xfail(
    strict=True,
    reason="Infrahub 1.11.9 and 1.12.5, on a branch: the node and the new peer move; the old peer does not, and its updated_at moves back",
)
def test_changing_a_one_peer_relationship_moves_updated_at_on_the_node_and_both_peers(
    live_branch: tuple[InfrahubClientSync, str],
) -> None:
    client, prefix = live_branch
    old_site = _create(client, SITE_KIND, {"name": f"{prefix}-site-old"})
    new_site = _create(client, SITE_KIND, {"name": f"{prefix}-site-new"})
    rack = _create(client, RACK_KIND, {"name": f"{prefix}-rack", "site": old_site})
    nodes = {
        "rack": (RACK_KIND, str(rack.id)),
        "old site": (SITE_KIND, str(old_site.id)),
        "new site": (SITE_KIND, str(new_site.id)),
    }
    before = _snapshot(client, nodes)
    time.sleep(_RESOLUTION_WAIT)

    current = client.get(kind=RACK_KIND, id=str(rack.id), populate_store=False)
    current.site = new_site
    current.save()

    assert _not_moved(client, nodes, before) == []


@pytest.mark.xfail(
    strict=True,
    reason="Infrahub 1.11.9 and 1.12.5, on a branch: the node that held the deleted peer does not move",
)
def test_deleting_a_peer_moves_updated_at_on_the_node_that_held_it(
    live_branch: tuple[InfrahubClientSync, str],
) -> None:
    client, prefix = live_branch
    tag = _create(client, TAG_KIND, {"name": f"{prefix}-tag"})
    rack = _create(client, RACK_KIND, {"name": f"{prefix}-rack", "tags": [tag]})
    nodes = {"rack": (RACK_KIND, str(rack.id))}
    before = _snapshot(client, nodes)
    time.sleep(_RESOLUTION_WAIT)

    client.get(kind=TAG_KIND, id=str(tag.id), populate_store=False).delete()

    assert _not_moved(client, nodes, before) == []


@pytest.mark.xfail(
    strict=True,
    reason="Infrahub 1.11.9 and 1.12.5, on a branch: the node that holds the renamed peer does not move",
)
def test_renaming_a_peer_moves_updated_at_on_the_node_that_holds_it(
    live_branch: tuple[InfrahubClientSync, str],
) -> None:
    client, prefix = live_branch
    tag = _create(client, TAG_KIND, {"name": f"{prefix}-tag"})
    rack = _create(client, RACK_KIND, {"name": f"{prefix}-rack", "tags": [tag]})
    nodes = {"rack": (RACK_KIND, str(rack.id))}
    before = _snapshot(client, nodes)
    time.sleep(_RESOLUTION_WAIT)

    current = client.get(kind=TAG_KIND, id=str(tag.id), populate_store=False)
    name = current.name
    assert isinstance(name, Attribute)
    name.value = f"{prefix}-tag-renamed"
    current.save()

    assert _not_moved(client, nodes, before) == []


def test_merging_a_branch_moves_updated_at_on_main_after_a_later_change_on_main() -> None:
    """A relationship added on a branch must be stamped on main at the merge, not at the branch change.

    A plan that takes its cursor on main between the branch change and the merge must still read the
    merged nodes. The change to the marker tag on main stands in for that cursor.
    """
    address, token = _env_or_skip()
    prefix = f"updated-at-{uuid.uuid4().hex[:8]}"
    main = _make_client(address, token)
    created: list[InfrahubNodeSync] = []
    branch_created = False
    try:
        member = _create(main, "BuiltinTag", {"name": f"{prefix}-member"})
        created.append(member)
        group = _create(main, "CoreStandardGroup", {"name": f"{prefix}-group"})
        created.append(group)
        marker = _create(main, "BuiltinTag", {"name": f"{prefix}-marker"})
        created.append(marker)

        main.branch.create(branch_name=prefix, sync_with_git=False)
        branch_created = True
        on_branch = _make_client(address, token, branch=prefix)
        on_branch.get(kind="CoreStandardGroup", id=str(group.id), populate_store=False).add_relationships(
            "members", [str(member.id)]
        )
        time.sleep(_RESOLUTION_WAIT)

        current_marker = main.get(kind="BuiltinTag", id=str(marker.id), populate_store=False)
        description = current_marker.description
        assert isinstance(description, Attribute)
        description.value = "changed on main before the merge"
        current_marker.save()
        cursor = _updated_at(main, "BuiltinTag", str(marker.id))
        time.sleep(_RESOLUTION_WAIT)

        main.branch.merge(branch_name=prefix)

        nodes = {"group": ("CoreStandardGroup", str(group.id)), "member": ("BuiltinTag", str(member.id))}
        assert _not_moved(main, nodes, dict.fromkeys(nodes, cursor)) == []
    finally:
        if branch_created:
            main.branch.delete(prefix)
        for node in reversed(created):
            node.delete()
