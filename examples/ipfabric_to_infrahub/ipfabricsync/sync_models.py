from __future__ import annotations

from typing import Any

from infrahub_sync.plugin_loader import PluginLoader

# Load model class dynamically at runtime (honor adapters_path, safe fallback)
try:
    _loader = PluginLoader.from_env_and_args(adapter_paths=[])

    _spec = "ipfabricsync"

    _ModelBaseClass = _loader.resolve(_spec, default_class_candidates=("Model",))
except Exception:
    # Fallback: use DiffSyncModel to avoid import-time failure
    from diffsync import DiffSyncModel as _FallbackModel

    _ModelBaseClass = _FallbackModel


# -------------------------------------------------------
# Generated file - do not edit.
# -------------------------------------------------------
class InfraDevice(_ModelBaseClass):
    _modelname = "InfraDevice"
    _identifiers = ("hostname",)
    _attributes = (
        "model",
        "location",
        "platform",
        "version",
        "fqdn",
        "serial_number",
        "hardware_serial_number",
    )
    fqdn: str | None = None
    hostname: str
    serial_number: str
    hardware_serial_number: str
    model: str | None = None
    location: str
    platform: str | None = None
    version: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraIPAddress(_ModelBaseClass):
    _modelname = "InfraIPAddress"
    _identifiers = ("interface", "address")
    _attributes = ("prefix", "description")
    address: str
    description: str | None = None
    interface: str | None = None
    prefix: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraInterfaceL3(_ModelBaseClass):
    _modelname = "InfraInterfaceL3"
    _identifiers = ("device", "name")
    _attributes = ("description", "speed", "mtu", "mac_address")
    name: str
    description: str | None = None
    speed: int | None = None
    mtu: int | None = 1500
    mac_address: str | None = None
    device: str

    local_id: str | None = None
    local_data: Any | None = None


class InfraNOSVersion(_ModelBaseClass):
    _modelname = "InfraNOSVersion"
    _identifiers = ("manufacturer", "model", "version")
    _attributes = ("platform",)
    version: str
    manufacturer: str
    platform: str | None = None
    model: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraPartNumber(_ModelBaseClass):
    _modelname = "InfraPartNumber"
    _identifiers = ("device", "name")
    _attributes = (
        "model",
        "manufacturer",
        "part_vid",
        "part_id",
        "description",
        "part_sn",
    )
    name: str
    part_vid: str | None = None
    part_id: str | None = None
    description: str | None = None
    part_sn: str | None = None
    device: str
    model: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraPlatform(_ModelBaseClass):
    _modelname = "InfraPlatform"
    _identifiers = ("name",)
    _attributes = ("description",)
    description: str | None = None
    name: str

    local_id: str | None = None
    local_data: Any | None = None


class InfraPrefix(_ModelBaseClass):
    _modelname = "InfraPrefix"
    _identifiers = ("vrf", "prefix")
    _attributes = ("vlan", "location")
    prefix: str
    vlan: str | None = None
    vrf: str | None = None
    location: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraVLAN(_ModelBaseClass):
    _modelname = "InfraVLAN"
    _identifiers = ("location", "vlan_id")
    _attributes = ("description", "name")
    vlan_id: int
    description: str | None = None
    name: str | None = None
    location: str

    local_id: str | None = None
    local_data: Any | None = None


class InfraVRF(_ModelBaseClass):
    _modelname = "InfraVRF"
    _identifiers = ("name",)
    _attributes = ("vrf_rd",)
    name: str
    vrf_rd: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class LocationGeneric(_ModelBaseClass):
    _modelname = "LocationGeneric"
    _identifiers = ("name",)
    _attributes = ("type", "description")
    type: str
    description: str | None = None
    name: str

    local_id: str | None = None
    local_data: Any | None = None


class OrganizationGeneric(_ModelBaseClass):
    _modelname = "OrganizationGeneric"
    _identifiers = ("name",)
    _attributes = ("type",)
    name: str
    type: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class ChoiceDeviceType(_ModelBaseClass):
    _modelname = "ChoiceDeviceType"
    _identifiers = ("name", "manufacturer")
    _attributes = ("description",)
    description: str | None = None
    name: str
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None
