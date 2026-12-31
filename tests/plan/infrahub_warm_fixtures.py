"""A test Infrahub destination that can be read warm, and a fake client that filters (spec 038, research R8).

No Infrahub server provides a safe lower bound for `node_metadata__updated_at__after` yet, so the
product `InfrahubAdapter` defines no `safe_cursor_before_load` (FR-016). `WarmDestination` defines
it, with a fixed time, so the tests can run a warm read of a destination kind. This module lives
under `tests/` only.

The node state (`WarmNodes`) is separate from the client (`WarmClient`): the SDK store of a client
keeps every node it read, so each plan uses a new client over the same state. The helpers of
`WarmNodes` change, rename, delete and add a node between two plans.
"""

from __future__ import annotations

import copy
import json
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any

from infrahub_sync.adapters.infrahub import IMPORT_ACCOUNT_QUERY
from infrahub_sync.cache.cursors import CursorState, CursorTier
from infrahub_sync.infrahub_relationship_input import RELATIONSHIP_INPUT_QUERY
from tests.adapters.test_infrahub_metadata_read import (
    ALICE,
    DEVICE_KIND,
    LOAD_ORDER,
    SCHEMAS,
    SITE_KIND,
    TAG_KIND,
    Destination,
    MetadataClient,
)

if TYPE_CHECKING:
    from infrahub_sdk.node import InfrahubNodeSync

__all__ = [
    "AFTER_CURSOR",
    "BEFORE_CURSOR",
    "DEVICE_KIND",
    "LOAD_ORDER",
    "SITE_KIND",
    "TAG_KIND",
    "WARM_CURSOR",
    "WarmClient",
    "WarmDestination",
    "WarmNodes",
    "device_row",
    "named_row",
    "seeded_nodes",
]

#: The fixed bound `WarmDestination.safe_cursor_before_load` returns for every kind.
WARM_CURSOR = "2026-11-01T00:00:00+00:00"
#: The time the seeded nodes were last changed: before the cursor.
BEFORE_CURSOR = "2026-10-01T08:00:00+00:00"
#: The time the helpers stamp a change with by default: after the cursor.
AFTER_CURSOR = "2026-11-02T08:00:00+00:00"

_TIMESTAMP_FILTER = "node_metadata__updated_at__after"


def _parse_time(value: str) -> datetime:
    """Parse an ISO 8601 time, so `Z` and `+00:00` compare as the same instant."""
    return datetime.fromisoformat(value)


def _attribute(value: object, at: str) -> dict[str, Any]:
    return {"value": value, "updated_at": at, "updated_by": ALICE}


def _peer(peer_id: str, peer_kind: str, at: str) -> dict[str, Any]:
    return {
        "node": {"id": peer_id, "__typename": peer_kind, "display_label": peer_id},
        "relationship_metadata": {"updated_at": at, "updated_by": ALICE},
    }


def named_row(node_id: str, name: str, at: str = BEFORE_CURSOR) -> dict[str, Any]:
    """The row of a site or a tag: a name only."""
    return {"id": node_id, "name": _attribute(name, at)}


def device_row(  # noqa: PLR0913 - one keyword per field of the device
    node_id: str,
    name: str,
    *,
    description: str | None = None,
    site: str | None = None,
    tags: tuple[str, ...] = (),
    at: str = BEFORE_CURSOR,
) -> dict[str, Any]:
    """The row of a device, with the ids of its site and its tags."""
    return {
        "id": node_id,
        "name": _attribute(name, at),
        "description": _attribute(description, at),
        "site": _peer(site, SITE_KIND, at) if site else {"node": None},
        "tags": {"count": len(tags), "edges": [_peer(tag, TAG_KIND, at) for tag in tags]},
    }


class WarmNodes:
    """The nodes of the destination, by kind and id, each with the time it last changed.

    The row is the node's data as Infrahub returns it with `include_metadata=True`. The node's
    `updated_at` is held next to the row, not in it, because the rows carry stamps per attribute
    only.
    """

    def __init__(self) -> None:
        self.nodes: dict[str, dict[str, tuple[str, dict[str, Any]]]] = {kind: {} for kind in SCHEMAS}

    def add(self, kind: str, row: dict[str, Any], at: str = AFTER_CURSOR) -> None:
        """Add a node, stamped `at`."""
        node_id = row["id"]
        if node_id in self.nodes[kind]:
            msg = f"{kind} {node_id} exists already"
            raise ValueError(msg)
        self.nodes[kind][node_id] = (at, copy.deepcopy(row))

    def change(self, kind: str, node_id: str, field: str, value: object, at: str = AFTER_CURSOR) -> None:
        """Set an attribute of a node to `value` and stamp the node `at`."""
        _, row = self.nodes[kind][node_id]
        row[field] = _attribute(value, at)
        self.nodes[kind][node_id] = (at, row)

    def rename(self, kind: str, node_id: str, name: str, at: str = AFTER_CURSOR) -> None:
        """Give a node another name, which is its identifier, keeping its id."""
        self.change(kind, node_id, "name", name, at)

    def delete(self, kind: str, node_id: str) -> None:
        """Remove a node; no read returns it afterwards."""
        del self.nodes[kind][node_id]

    def updated_at(self, kind: str, node_id: str) -> str:
        """The time the node last changed."""
        return self.nodes[kind][node_id][0]

    def ids(self, kind: str) -> list[str]:
        """The ids of the nodes of `kind`, in the order they were added."""
        return list(self.nodes[kind])

    def select(self, kind: str, *, ids: list[str] | None = None, after: str | None = None) -> list[dict[str, Any]]:
        """The rows of `kind` whose id is in `ids` and whose `updated_at` is strictly after `after`."""
        wanted = set(ids) if ids is not None else None
        bound = _parse_time(after) if after is not None else None
        return [
            row
            for node_id, (at, row) in self.nodes[kind].items()
            if (wanted is None or node_id in wanted) and (bound is None or _parse_time(at) > bound)
        ]


def seeded_nodes() -> WarmNodes:
    """One site, two tags and three devices, all stamped at or before `WARM_CURSOR`.

    `device-3` is stamped exactly at the cursor, so an exclusive bound leaves it out.
    """
    nodes = WarmNodes()
    nodes.add(SITE_KIND, named_row("site-1", "paris"), at=BEFORE_CURSOR)
    for index in (1, 2):
        nodes.add(TAG_KIND, named_row(f"tag-{index}", f"tag-{index}"), at=BEFORE_CURSOR)
    nodes.add(
        DEVICE_KIND,
        device_row("device-1", "edge-01", description="core", site="site-1", tags=("tag-1", "tag-2")),
        at=BEFORE_CURSOR,
    )
    nodes.add(DEVICE_KIND, device_row("device-2", "edge-02", site="site-1"), at=BEFORE_CURSOR)
    nodes.add(DEVICE_KIND, device_row("device-3", "edge-03", tags=("tag-1",), at=WARM_CURSOR), at=WARM_CURSOR)
    return nodes


class WarmClient(MetadataClient):
    """A real SDK client over `WarmNodes` that honours the filters a warm read sends.

    - `all` and `filters` honour `ids` and `node_metadata__updated_at__after` (an exclusive
      bound); they accept and ignore `limit`, `offset`, `parallel`, `include`, `exclude`, `only`
      and `prefetch_relationships`, and return every field of each node.
    - `execute_graphql` serves an id-only read: any query other than the account and version
      queries that names a kind of the schema. It reads `offset` and `limit` from the query
      text or from `variables`, and answers `{kind: {"count": <all nodes of the kind>,
      "edges": [{"node": {"id": ...}}]}}`. A query that names `ids` in its text is a
      confirmation read (`confirm_missing_local_ids`): it answers the ids of that list whose
      node exists, at most `limit`, and records the call as `id_confirm`. Set `id_read_error`
      to make either read raise instead.

    Counters, as plain attributes:

    - `nodes_with_values`: nodes returned by a value read, that is `all`, or `filters` without
      `ids`.
    - `peers_read`: nodes returned by `filters` with `ids`, the request `_load_missing_peers`
      sends to read peers absent from the store.
    - `ids_returned`: ids returned by the id-only read.
    - `ids_confirmed`: ids returned by the confirmation read.

    `calls` records every request, as in `MetadataClient`, with the name `id_only` for an
    id-only read.
    """

    def __init__(self, nodes: WarmNodes, *, version: str = "1.11.9", pagination_size: int | None = None) -> None:
        super().__init__(version=version, rows={})
        if pagination_size is not None:
            self.config.pagination_size = pagination_size
            self.pagination_size = pagination_size
        self.warm_nodes = nodes
        self.nodes_with_values = 0
        self.peers_read = 0
        self.ids_returned = 0
        self.ids_confirmed = 0
        self.id_read_error: Exception | None = None

    def execute_graphql(self, *args: Any, **kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
        query = kwargs["query"]
        if query in {IMPORT_ACCOUNT_QUERY, RELATIONSHIP_INPUT_QUERY} or "InfrahubInfo" in query:
            return super().execute_graphql(*args, **kwargs)
        kind = next((name for name in SCHEMAS if re.search(rf"\b{name}\s*[({{]", query)), None)
        if kind is None:
            msg = f"unexpected query {query!r}"
            raise AssertionError(msg)
        variables = kwargs.get("variables") or {}
        offset = _query_int(query, variables, "offset") or 0
        limit = _query_int(query, variables, "limit")
        asked = re.search(r"\bids\s*:\s*(\[[^\]]*\])", query)
        if asked is not None:
            return self._confirm_ids(kind, json.loads(asked.group(1)), limit)
        self.calls.append(("id_only", {"kind": kind, "offset": offset, "limit": limit}))
        if self.id_read_error is not None:
            raise self.id_read_error
        ids = self.warm_nodes.ids(kind)
        page = ids[offset : offset + limit] if limit is not None else ids[offset:]
        self.ids_returned += len(page)
        return {kind: {"count": len(ids), "edges": [{"node": {"id": node_id}} for node_id in page]}}

    def _confirm_ids(self, kind: str, ids: list[str], limit: int | None) -> dict[str, Any]:
        """Answer a confirmation read: the ids of `ids` whose node exists, at most `limit` of them."""
        self.calls.append(("id_confirm", {"kind": kind, "ids": ids, "limit": limit}))
        if self.id_read_error is not None:
            raise self.id_read_error
        found = [node_id for node_id in self.warm_nodes.ids(kind) if node_id in set(ids)][:limit]
        self.ids_confirmed += len(found)
        return {kind: {"edges": [{"node": {"id": node_id}} for node_id in found]}}

    def _warm_read(self, **kwargs: Any) -> list[InfrahubNodeSync]:  # noqa: ANN401
        kind = kwargs["kind"]
        rows = self.warm_nodes.select(kind, ids=kwargs.get("ids"), after=kwargs.get(_TIMESTAMP_FILTER))
        self.rows = {kind: rows}
        nodes = self._nodes(
            kind,
            include_metadata=kwargs.get("include_metadata", False),
            populate_store=kwargs.get("populate_store", True),
        )
        if kwargs.get("ids") is not None:
            self.peers_read += len(nodes)
        else:
            self.nodes_with_values += len(nodes)
        return nodes

    def all(self, **kwargs: Any) -> list[InfrahubNodeSync]:  # noqa: ANN401
        self.calls.append(("all", kwargs))
        return self._warm_read(**kwargs)

    def filters(self, **kwargs: Any) -> list[InfrahubNodeSync]:  # noqa: ANN401
        self.calls.append(("filters", kwargs))
        return self._warm_read(**kwargs)


def _query_int(query: str, variables: dict[str, Any], name: str) -> int | None:
    """Read an integer argument from the query text, or else from the query variables."""
    match = re.search(rf"\b{name}\s*:\s*(\d+)", query)
    if match:
        return int(match.group(1))
    value = variables.get(name)
    return int(value) if value is not None else None


class WarmDestination(Destination):
    """The Infrahub adapter of the tests, with a safe cursor for every kind.

    `safe_cursor_before_load` returns `WARM_CURSOR`, so the engine can read a destination kind
    warm. The product adapter does not define it (FR-016).
    """

    def safe_cursor_before_load(self, model_name: str) -> CursorState:  # noqa: ARG002, PLR6301
        """The fixed safe bound of the tests, for every kind."""
        return CursorState(tier=CursorTier.TIMESTAMP, value=WARM_CURSOR, safe=True)
