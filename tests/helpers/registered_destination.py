"""Give a run the test destination `peeringmanager` as its run parameter `registered_destination` (spec 036).

A run fills `registered_destination` from the destination adapter version that it loaded (spec 031,
T281). A test that does not install the adapter passes the destination classes to
`build_runtime_model_plan` directly::

    sync_configuration = peeringmanager_configuration()
    instance = peeringmanager_instance(sync_configuration, tmp_path)
    plan = build_runtime_model_plan(
        sync_configuration=sync_configuration,
        instance=instance,
        run_branch=None,
        scope="destination",
        declarations=peeringmanager_declarations(),
        registered_destination=registered_destination(),
    )

The destination adapter class defaults to the in-memory adapter of
`tests/helpers/external_destination.py`; a test that needs another class passes it.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from diffsync import DiffSyncModel

from infrahub_sync import DiffSyncModelMixin
from infrahub_sync.configuration import SyncConfiguration, parse_sync_configuration
from infrahub_sync.configuration.runtime import resolve_runtime_instance
from infrahub_sync.runtime_schema.worker import RegisteredDestinationClasses
from tests.configuration.validation_configurations import configuration_data
from tests.declaration_sources import InMemoryDeclarationSource, packaged_declaration, project_declaration
from tests.helpers.external_destination import ADAPTER_NAME, DESTINATION_URL, PeeringmanagerAdapter
from tests.helpers.installed_destination import parsed_destination_declaration

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync import SyncInstance

# The two kinds of the test destination's snapshot: an autonomous system refers to many BGP
# communities. The source paths are those of a NetBox-shaped source; no test reads them.
SCHEMA_MAPPING: list[dict[str, Any]] = [
    {
        "name": "InfraBGPCommunity",
        "mapping": "communities",
        "identifiers": ["name"],
        "fields": [{"name": "name", "mapping": "name"}, {"name": "value", "mapping": "value"}],
    },
    {
        "name": "InfraAutonomousSystem",
        "mapping": "asns",
        "identifiers": ["asn"],
        "fields": [
            {"name": "asn", "mapping": "asn"},
            {"name": "name", "mapping": "name"},
            {"name": "communities", "mapping": "communities", "reference": "InfraBGPCommunity"},
        ],
    },
]


class PeeringmanagerModel(DiffSyncModelMixin, DiffSyncModel):
    """The model base of the test destination, as the declaration's `entry.model` names one."""


def peeringmanager_configuration_data() -> dict[str, Any]:
    """Return a sync configuration whose destination is `peeringmanager`, with no stored credential, as mutable content."""
    data = configuration_data()
    data["configuration"]["name"] = "to-peering-manager"
    data["configuration"]["destination"] = {
        "name": ADAPTER_NAME,
        "settings": {"url": DESTINATION_URL, "auth_method": "none"},
    }
    data["configuration"]["schema_mapping"] = copy.deepcopy(SCHEMA_MAPPING)
    data["configuration"]["order"] = ["InfraBGPCommunity", "InfraAutonomousSystem"]
    return data


def peeringmanager_configuration() -> SyncConfiguration:
    """Parse :func:`peeringmanager_configuration_data`."""
    return parse_sync_configuration(peeringmanager_configuration_data())


def peeringmanager_declarations() -> InMemoryDeclarationSource:
    """The declarations of the run: the NetBox source, the packaged Infrahub adapter and the test destination."""
    return InMemoryDeclarationSource(
        [project_declaration("netbox"), packaged_declaration("infrahub"), parsed_destination_declaration()]
    )


def peeringmanager_instance(sync_configuration: SyncConfiguration, directory: Path) -> SyncInstance:
    """The run's configuration instance of ``sync_configuration``; no block names a stored credential."""
    return resolve_runtime_instance(
        sync_configuration, directory=str(directory), declarations=peeringmanager_declarations()
    )


def registered_destination(adapter_class: type[Any] = PeeringmanagerAdapter) -> RegisteredDestinationClasses:
    """The run parameter `registered_destination` for ``adapter_class``, with the destination declaration."""
    return RegisteredDestinationClasses(
        adapter_class=adapter_class,
        model_base=PeeringmanagerModel,
        declaration=parsed_destination_declaration(),
    )
