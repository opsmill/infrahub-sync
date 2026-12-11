"""Check, live, the server behaviour that the batched peer resolution of a planned write relies on.

A relationship with many peers is resolved in batches, and an update first reads the node's
current peers and resolves the planned peers it already holds from that read. Offline tests
count the queries against a fake server. This module checks what only a live Infrahub can
settle:

- an `<attr>__values` filter matches whole values: `tag-1` does not return `tag-10`;
- a relationship read with `only` returns each peer with its human-friendly ID;
- a planned create and update of a large relationship on a node that is not a group write
  exactly the planned peers, through the batched resolution.

Everything this module writes goes to a branch it creates at fixture start and deletes at
teardown. The module skips itself without a configured destination. Run with::

    INFRAHUB_ADDRESS=http://localhost:8000 \\
    INFRAHUB_API_TOKEN=<token> \\
    uv run pytest -m integration tests/integration/test_infrahub_large_relationship_integration.py
"""

from __future__ import annotations

import os
import time
import uuid
from typing import TYPE_CHECKING, Any, cast

import pytest
import requests

from infrahub_sync.adapters.infrahub import InfrahubAdapter
from infrahub_sync.configuration.infrahub_lineage import InfrahubLineageSettings
from infrahub_sync.plan.identity import canonical_identity, operation_id
from infrahub_sync.plan.models import PlanAction, PlannedOperation, RelationshipReference

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sdk import InfrahubClientSync
    from infrahub_sdk.node import RelationshipManagerSync

pytestmark = pytest.mark.integration

TAG_KIND = "TestLargeTag"
RACK_KIND = "TestLargeRack"
TAGS = 25

_SCHEMA = {
    "version": "1.0",
    "nodes": [
        {
            "name": "LargeTag",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
        },
        {
            # Not a group: matching the current peers applies to any cardinality-many relationship.
            "name": "LargeRack",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            "relationships": [
                {"name": "tags", "peer": TAG_KIND, "cardinality": "many", "kind": "Generic", "optional": True}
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


def _make_client(address: str, token: str, branch: str | None = None) -> InfrahubClientSync:
    from infrahub_sdk import Config, InfrahubClientSync

    settings: dict[str, Any] = {"address": address, "api_token": token}
    if branch is not None:
        settings["default_branch"] = branch
    return InfrahubClientSync(config=Config(**settings))


def _rack_operation(
    rack_name: str, tag_names: list[str], *, action: PlanAction, destination_id: str | None = None
) -> PlannedOperation:
    identity = canonical_identity({"name": rack_name}, kind=RACK_KIND)
    return PlannedOperation(
        operation_id=operation_id(action, RACK_KIND, identity),
        action=action,
        kind=RACK_KIND,
        identity=identity,
        tier=0,
        payload={"name": rack_name},
        destination_id=destination_id,
        relationships=[
            RelationshipReference(
                field="tags", peer_kind=TAG_KIND, cardinality="many", peers=[{"name": name} for name in tag_names]
            )
        ],
    )


@pytest.fixture
def live_tags() -> Iterator[tuple[InfrahubClientSync, InfrahubAdapter, dict[str, str], str]]:
    """A branch holding the throwaway schema and `TAGS` tags named `<prefix>-0` to `<prefix>-24`.

    Yields `(client, adapter, tag_ids_by_name, prefix)`. Deleting the branch is the teardown.
    """
    address, token = _env_or_skip()
    prefix = f"large-{uuid.uuid4().hex[:8]}"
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
        _await_schema_kinds(address, token, (TAG_KIND, RACK_KIND), branch=branch)
        client = _make_client(address, token, branch=branch)
        tag_ids: dict[str, str] = {}
        for index in range(TAGS):
            tag = client.create(kind=TAG_KIND, branch=branch, data={"name": f"{prefix}-{index}"})
            tag.save()
            assert tag.id is not None
            tag_ids[f"{prefix}-{index}"] = tag.id
        adapter = InfrahubAdapter.__new__(InfrahubAdapter)
        adapter.client = client
        adapter.schema = client.schema.all(branch=branch)
        adapter.lineage_settings = InfrahubLineageSettings()
        adapter.resolve_lineage()
        yield client, adapter, tag_ids, prefix
    finally:
        lifecycle_client.branch.delete(branch)


def test_a_values_filter_matches_whole_values(
    live_tags: tuple[InfrahubClientSync, InfrahubAdapter, dict[str, str], str],
) -> None:
    client, _, tag_ids, prefix = live_tags

    nodes = client.filters(kind=TAG_KIND, name__values=[f"{prefix}-1", f"{prefix}-2"], populate_store=False)

    assert {node.id for node in nodes} == {tag_ids[f"{prefix}-1"], tag_ids[f"{prefix}-2"]}


def test_a_large_relationship_is_written_exactly_and_its_references_carry_the_hfid(
    live_tags: tuple[InfrahubClientSync, InfrahubAdapter, dict[str, str], str],
) -> None:
    client, adapter, tag_ids, prefix = live_tags
    rack_name = f"{prefix}-rack"
    first = [f"{prefix}-{index}" for index in range(20)]

    rack_id = adapter.apply_planned_operation(
        operation=_rack_operation(rack_name, first, action="create"), peers=adapter.new_peer_resolver()
    )

    rack = client.get(kind=RACK_KIND, id=rack_id, only=["tags"], populate_store=False)
    references = cast("RelationshipManagerSync", rack.tags).peers
    assert {reference.id for reference in references} == {tag_ids[name] for name in first}
    name_by_id = {tag_id: name for name, tag_id in tag_ids.items()}
    assert all(reference.hfid == [name_by_id[str(reference.id)]] for reference in references)

    # Keep 15 of the current tags and add the 5 the rack does not hold.
    second = [f"{prefix}-{index}" for index in range(5, TAGS)]
    adapter.apply_planned_operation(
        operation=_rack_operation(rack_name, second, action="update", destination_id=rack_id),
        peers=adapter.new_peer_resolver(),
    )

    # The update wrote `tags` as a delta: the rack ends with exactly the planned tags, and each
    # added edge carries the source the upsert would have sent. Read with a query of its own,
    # because the SDK sets edge properties dynamically.
    query = (
        f'{{ {RACK_KIND}(ids: ["{rack_id}"]) {{ edges {{ node {{ tags {{ edges {{ node {{ id }} '
        "properties { source { id } } } } } } } }"
    )
    edges = client.execute_graphql(query=query)[RACK_KIND]["edges"][0]["node"]["tags"]["edges"]
    assert {edge["node"]["id"] for edge in edges} == {tag_ids[name] for name in second}
    assert adapter.lineage is not None
    sources = {edge["node"]["id"]: (edge["properties"]["source"] or {}).get("id") for edge in edges}
    assert set(sources.values()) == {adapter.lineage.source.id}
