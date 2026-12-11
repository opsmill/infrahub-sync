"""Live-read exercise for the bundled Infrahub destination-schema accessor.

The unit tests inject snapshots through the capability seam; this is the one opt-in
exercise against a real server, proving the live accessor returns the snapshot shape the
schema checks judge. Skipped automatically when ``INFRAHUB_ADDRESS`` +
``INFRAHUB_API_TOKEN`` are not set. Run locally with::

    INFRAHUB_ADDRESS=http://localhost:8000 \\
    INFRAHUB_API_TOKEN=<token> \\
    pytest tests/integration/test_destination_schema_live_read.py -m integration
"""

from __future__ import annotations

import os
from typing import Any

import pytest

from infrahub_sync.configuration import capabilities as capabilities_module
from infrahub_sync.configuration import parse_sync_configuration
from infrahub_sync.runtime_schema import CARDINALITIES, normalize_destination_schema

INFRAHUB_ADDRESS = os.environ.get("INFRAHUB_ADDRESS")
INFRAHUB_API_TOKEN = os.environ.get("INFRAHUB_API_TOKEN")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (INFRAHUB_ADDRESS and INFRAHUB_API_TOKEN),
        reason="INFRAHUB_ADDRESS and INFRAHUB_API_TOKEN are required for live schema reads",
    ),
]


def _live_configuration_data() -> dict[str, Any]:
    return {
        "format_version": 1,
        "configuration": {
            "name": "live-schema-read",
            "source": {"name": "netbox", "settings": {"url": "https://demo.netbox.dev"}},
            "destination": {
                "name": "infrahub",
                "credential": "infrahub-token",
                "settings": {"url": INFRAHUB_ADDRESS},
            },
        },
    }


def _live_snapshot() -> Any:  # noqa: ANN401 - the snapshot of the accessor.
    """Read the schema with the exported token, given as the code that holds a stored value gives it."""
    sync_configuration = parse_sync_configuration(_live_configuration_data())
    with capabilities_module.destination_token(INFRAHUB_API_TOKEN):
        return capabilities_module._read_infrahub_destination_schema(sync_configuration, "main")


def test_the_live_accessor_returns_a_judgeable_snapshot() -> None:
    """The live read delivers every property the consumed-semantics projection reads.

    `human_friendly_id` and `uniqueness_constraints` are part of that projection — a
    change to either invalidates a saved plan — so a snapshot carrying only attributes and
    relationships would leave the plan guard comparing less than it claims to.
    """
    snapshot = _live_snapshot()

    assert snapshot
    for entry in snapshot.values():
        base_keys = {"human_friendly_id", "uniqueness_constraints", "attributes", "relationships"}
        # Only generic entries carry `used_by`: the concrete kinds that implement the generic.
        assert set(entry) in (base_keys, base_keys | {"used_by"})
        if "used_by" in entry:
            assert isinstance(entry["used_by"], list)
            assert all(isinstance(kind, str) for kind in entry["used_by"])
        assert all(isinstance(component, str) for component in entry["human_friendly_id"])
        for constraint in entry["uniqueness_constraints"]:
            assert all(isinstance(component, str) for component in constraint)
        for attribute in entry["attributes"].values():
            # A Dropdown attribute also carries its choice names when the schema states them (spec 007).
            extra = {"choices"} if attribute["kind"] == "Dropdown" else set()
            assert set(attribute) - extra == {"kind", "optional", "default_value", "unique", "read_only"}
            assert isinstance(attribute["kind"], str)
            assert isinstance(attribute["optional"], bool)
            assert isinstance(attribute["unique"], bool)
            assert isinstance(attribute["read_only"], bool)
        for relationship in entry["relationships"].values():
            assert set(relationship) == {"peer", "cardinality", "optional", "kind", "read_only"}
            assert isinstance(relationship["peer"], str)
            assert relationship["cardinality"] in CARDINALITIES
            assert isinstance(relationship["optional"], bool)
            assert isinstance(relationship["kind"], str)
            assert isinstance(relationship["read_only"], bool)


def test_the_live_snapshot_normalizes_into_the_closed_domain() -> None:
    """The property the guard depends on: a live read is consumable without coercion."""
    snapshot = _live_snapshot()
    normalized = normalize_destination_schema(snapshot)

    assert set(normalized.kinds) == set(snapshot)
