from __future__ import annotations

from typing import Any

from infrahub_sync.plugin_loader import PluginLoader

# Load model class dynamically at runtime (honor adapters_path, safe fallback)
try:
    _loader = PluginLoader.from_env_and_args(adapter_paths=[])
    _spec = "ipfabricsync"
    _ModelBaseClass = _loader.resolve(_spec, default_class_candidates=("Model",))
except Exception:  # noqa: BLE001 -- generated adapters need a safe import fallback
    # Fallback: use DiffSyncModel to avoid import-time failure
    from diffsync import DiffSyncModel as _FallbackModel

    _ModelBaseClass = _FallbackModel


# -------------------------------------------------------
# Generated file - do not edit.
# -------------------------------------------------------
class _GeneratedModelBase(_ModelBaseClass):
    if "local_id" not in getattr(_ModelBaseClass, "model_fields", {}):
        local_id: str | None = None
    if "local_data" not in getattr(_ModelBaseClass, "model_fields", {}):
        local_data: Any | None = None


class ChoiceDeviceType(_GeneratedModelBase):
    _modelname = "ChoiceDeviceType"
    _identifiers = ("name", "manufacturer")
    _attributes = ("description",)
    description: str | None = None
    name: str
    manufacturer: str | None = None


class InfraDevice(_GeneratedModelBase):
    _modelname = "InfraDevice"
    _identifiers = ("hostname",)
    _attributes = ("fqdn", "hardware_serial_number", "location", "model", "platform", "serial_number", "version")
    fqdn: str | None = None
    hardware_serial_number: str
    hostname: str
    serial_number: str
    location: str
    model: str | None = None
    platform: str | None = None
    version: str | None = None


class InfraIPAddress(_GeneratedModelBase):
    _modelname = "InfraIPAddress"
    _identifiers = ("interface", "address")
    _attributes = ("description", "prefix")
    address: str
    description: str | None = None
    interface: str | None = None
    prefix: str | None = None


class InfraInterfaceL3(_GeneratedModelBase):
    _modelname = "InfraInterfaceL3"
    _identifiers = ("device", "name")
    _attributes = ("description", "mac_address", "mtu", "speed")
    description: str | None = None
    mac_address: str | None = None
    mtu: int | None = 1500
    name: str
    speed: int | None = None
    device: str


class InfraNOSVersion(_GeneratedModelBase):
    _modelname = "InfraNOSVersion"
    _identifiers = ("manufacturer", "model", "version")
    _attributes = ("platform",)
    version: str
    manufacturer: str
    model: str | None = None
    platform: str | None = None


class InfraPartNumber(_GeneratedModelBase):
    _modelname = "InfraPartNumber"
    _identifiers = ("device", "name")
    _attributes = ("description", "manufacturer", "model", "part_id", "part_sn", "part_vid")
    description: str | None = None
    name: str
    part_id: str | None = None
    part_sn: str | None = None
    part_vid: str | None = None
    device: str
    manufacturer: str | None = None
    model: str | None = None


class InfraPlatform(_GeneratedModelBase):
    _modelname = "InfraPlatform"
    _identifiers = ("name",)
    _attributes = ("description",)
    description: str | None = None
    name: str


class InfraPrefix(_GeneratedModelBase):
    _modelname = "InfraPrefix"
    _identifiers = ("vrf", "prefix")
    _attributes = ("location", "vlan")
    prefix: str
    location: str | None = None
    vlan: str | None = None
    vrf: str | None = None


class InfraVLAN(_GeneratedModelBase):
    _modelname = "InfraVLAN"
    _identifiers = ("location", "vlan_id")
    _attributes = ("description", "name")
    description: str | None = None
    name: str | None = None
    vlan_id: int
    location: str


class InfraVRF(_GeneratedModelBase):
    _modelname = "InfraVRF"
    _identifiers = ("name",)
    _attributes = ("vrf_rd",)
    name: str
    vrf_rd: str | None = None


class LocationGeneric(_GeneratedModelBase):
    _modelname = "LocationGeneric"
    _identifiers = ("name",)
    _attributes = ("description", "type")
    description: str | None = None
    name: str
    type: str


class OrganizationGeneric(_GeneratedModelBase):
    _modelname = "OrganizationGeneric"
    _identifiers = ("name",)
    _attributes = ("type",)
    name: str
    type: str | None = None
