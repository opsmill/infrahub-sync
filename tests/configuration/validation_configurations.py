"""Declared-configuration builders shared by the accumulating-validation tests."""

from __future__ import annotations

import copy
from typing import Any

from infrahub_sync.configuration import SyncConfiguration

# Each block names a stored credential and declares no credential setting (spec 027).
SOURCE_CREDENTIAL = "netbox-token"
DESTINATION_CREDENTIAL = "infrahub-token"
_VALID_CONTENT: dict[str, Any] = {
    "format_version": 1,
    "configuration": {
        "name": "from-netbox",
        "source": {
            "name": "netbox",
            "credential": SOURCE_CREDENTIAL,
            "settings": {"url": "https://demo.netbox.dev"},
        },
        "destination": {
            "name": "infrahub",
            "credential": DESTINATION_CREDENTIAL,
            "settings": {"url": "http://localhost:8000"},
        },
    },
}


def credential_configuration_data(name: str | None = None) -> dict[str, Any]:
    """Return one valid declared sync configuration whose blocks each name a stored credential, as mutable content.

    ``name`` replaces the configuration name, since a name is unique among configurations.
    """
    data = copy.deepcopy(_VALID_CONTENT)
    if name is not None:
        data["configuration"]["name"] = name
    return data


def credential_configuration(data: dict[str, Any] | None = None, *, name: str | None = None) -> SyncConfiguration:
    """Parse declared content into a sync configuration, defaulting to the valid one that names stored credentials."""
    return SyncConfiguration.model_validate(credential_configuration_data(name) if data is None else data)


def configuration_data(name: str | None = None) -> dict[str, Any]:
    """Return one valid declared sync configuration whose blocks name no stored credential, as mutable content.

    Such a sync configuration registers in a store that holds no stored credential. ``name`` replaces the
    configuration name, since a name is unique among configurations.
    """
    data = credential_configuration_data(name)
    for block in ("source", "destination"):
        del data["configuration"][block]["credential"]
    return data


def sync_configuration(data: dict[str, Any] | None = None, *, name: str | None = None) -> SyncConfiguration:
    """Parse declared content into a sync configuration, defaulting to the valid one that names no stored credential."""
    return SyncConfiguration.model_validate(configuration_data(name) if data is None else data)


# The source settings of `_VALID_CONTENT` that an adapter does not allow, by adapter name. The
# Microsoft Graph adapter has no setting `url`; it names its tenant and its application instead. The
# IP Fabric adapter names its address `base_url`.
_SOURCE_SETTINGS: dict[str, dict[str, Any]] = {
    "ipfabricsync": {"base_url": "https://ipfabric.invalid"},
    "msgraphsync": {
        "tenant_id": "00000000-0000-0000-0000-000000000000",
        "client_id": "11111111-1111-1111-1111-111111111111",
    },
}


def name_source_adapter(data: dict[str, Any], adapter: str) -> dict[str, Any]:
    """Make the source of ``data`` name the source adapter ``adapter``, with settings it allows."""
    source = data["configuration"]["source"]
    source["name"] = adapter
    if adapter in _SOURCE_SETTINGS:
        source["settings"] = dict(_SOURCE_SETTINGS[adapter])
    return data
