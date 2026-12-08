"""The peer resolver Protocol of `infrahub_sync/plan/peer_resolver.py` (spec 036, FR-005, T017).

Two resolvers implement it: the one of the Infrahub adapter of Sync and the one of the test
destination `peeringmanager`. `ty` checks the two functions below, which return each resolver as a
`PeerResolver`, when it checks the tests (`uv run invoke lint`). At run time the `isinstance` check of
a `runtime_checkable` Protocol tests only that the members exist, so the signatures are compared too.
"""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.adapters.infrahub import PeerResolver as InfrahubPeerResolver
from infrahub_sync.plan.peer_resolver import PeerResolver
from infrahub_sync.plan.write_surface import PlannedWriteDestination
from tests.helpers.external_destination import InMemoryPeerResolver, InMemoryStore, PeeringmanagerAdapter

if TYPE_CHECKING:
    from infrahub_sync.adapters.infrahub import InfrahubAdapter

RESOLVERS = (
    pytest.param(InfrahubPeerResolver, id="infrahub"),
    pytest.param(InMemoryPeerResolver, id="peeringmanager"),
)


def infrahub_resolver_is_a_peer_resolver(adapter: InfrahubAdapter) -> PeerResolver:
    """Checked by `ty`: the Infrahub resolver satisfies the Protocol."""
    return InfrahubPeerResolver(adapter)


def destination_resolver_is_a_peer_resolver(store: InMemoryStore) -> PeerResolver:
    """Checked by `ty`: the test destination's resolver satisfies the Protocol."""
    return InMemoryPeerResolver(store)


def test_the_infrahub_resolver_satisfies_the_protocol_at_run_time() -> None:
    resolver = InfrahubPeerResolver.__new__(InfrahubPeerResolver)

    assert isinstance(resolver, PeerResolver)


def test_the_test_destination_resolver_satisfies_the_protocol_at_run_time() -> None:
    assert isinstance(destination_resolver_is_a_peer_resolver(InMemoryStore()), PeerResolver)
    assert isinstance(PeeringmanagerAdapter().new_peer_resolver(), PeerResolver)


@pytest.mark.parametrize("resolver_class", RESOLVERS)
@pytest.mark.parametrize("method", ["remember", "resolve"])
def test_each_resolver_has_the_signatures_of_the_protocol(resolver_class: type, method: str) -> None:
    expected = inspect.signature(getattr(PeerResolver, method))
    found = inspect.signature(getattr(resolver_class, method))

    assert [(p.name, p.kind) for p in found.parameters.values()] == [
        (p.name, p.kind) for p in expected.parameters.values()
    ]


def test_an_object_without_the_methods_is_not_a_peer_resolver() -> None:
    assert not isinstance(object(), PeerResolver)


def test_the_test_destination_is_a_planned_write_destination() -> None:
    assert isinstance(PeeringmanagerAdapter(), PlannedWriteDestination)
