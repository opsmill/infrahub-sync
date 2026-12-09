"""The peer resolver of a saved-plan apply, as a type that names no adapter (spec 036, FR-005).

A destination builds one resolver for each apply (`PlannedWriteDestination.new_peer_resolver`)
and hands it to every `apply_planned_operation` call of that apply. The resolver turns the
identity of a peer that an operation refers to into the destination's node id, and remembers the
node id of each completed write, so a later operation that refers to that node resolves it.

Two classes implement it: the resolver of the Infrahub adapter of Sync
(`infrahub_sync.adapters.infrahub.PeerResolver`) and the resolver of a destination adapter
outside Sync. The `isinstance` check of a `runtime_checkable` Protocol tests only that the
members exist; `ty` checks the signatures where a resolver is typed as one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Mapping


@runtime_checkable
class PeerResolver(Protocol):
    """Resolve a plan's peer identities to destination node ids, for one apply."""

    def remember(self, kind: str, identity: Mapping[str, Any], node_id: str) -> None:
        """Remember the destination node id of a completed write of `kind` with `identity`."""

    def resolve(self, *, peer_kind: str, identity: Mapping[str, Any], referring_operation_id: str) -> str:
        """Resolve one peer identity to one destination node id.

        Raises:
            PeerNotFoundError: the identity matches no destination node
                (`infrahub_sync.plan.errors`).
            PeerAmbiguousError: it matches more than one.
        """
