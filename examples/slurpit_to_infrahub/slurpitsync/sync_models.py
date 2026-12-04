from __future__ import annotations

from typing import Any

from infrahub_sync.plugin_loader import PluginLoader

# Load model class dynamically at runtime (honor adapters_path, safe fallback)
try:
    _loader = PluginLoader.from_env_and_args(adapter_paths=[])
    _spec = "slurpitsync"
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
    _identifiers = ("name",)
    _attributes = ("manufacturer",)
    name: str
    manufacturer: str | None = None


class InfraDevice(_GeneratedModelBase):
    _modelname = "InfraDevice"
    _identifiers = ("hostname",)
    _attributes = ("device_type", "fqdn", "location", "manufacturer", "platform")
    fqdn: str | None = None
    hostname: str
    device_type: str | None = None
    location: str | None = None
    manufacturer: str | None = None
    platform: str | None = None


class InfraHardwareInfo(_GeneratedModelBase):
    _modelname = "InfraHardwareInfo"
    _identifiers = ("device", "serial")
    _attributes = ("description", "name", "product", "version")
    description: str | None = None
    name: str
    product: str | None = None
    serial: str | None = None
    version: str | None = None
    device: str


class InfraIPAddress(_GeneratedModelBase):
    _modelname = "InfraIPAddress"
    _identifiers = ("address", "ip_prefix")
    _attributes = ("interface",)
    address: str
    interface: str | None = None
    ip_prefix: str | None = None


class InfraInterface(_GeneratedModelBase):
    _modelname = "InfraInterface"
    _identifiers = ("device", "name")
    _attributes = ("description", "mac_address")
    description: str | None = None
    mac_address: str | None = None
    name: str
    device: str


class InfraPlatform(_GeneratedModelBase):
    _modelname = "InfraPlatform"
    _identifiers = ("name",)
    _attributes = ()
    name: str


class InfraPrefix(_GeneratedModelBase):
    _modelname = "InfraPrefix"
    _identifiers = ("vrf", "prefix")
    _attributes = ()
    prefix: str
    vrf: str | None = None


class InfraVLAN(_GeneratedModelBase):
    _modelname = "InfraVLAN"
    _identifiers = ("vlan_id", "name")
    _attributes = ()
    name: str | None = None
    vlan_id: int


class InfraVRF(_GeneratedModelBase):
    _modelname = "InfraVRF"
    _identifiers = ("name",)
    _attributes = ()
    name: str


class InfraVersion(_GeneratedModelBase):
    _modelname = "InfraVersion"
    _identifiers = ("version",)
    _attributes = ("devices", "file")
    file: str | None = None
    version: str
    devices: list[str] | None = []


class LocationGeneric(_GeneratedModelBase):
    _modelname = "LocationGeneric"
    _identifiers = ("name",)
    _attributes = ("city", "country", "county", "description", "number", "phonenumber", "state", "street", "zipcode")
    city: str | None = None
    country: str | None = None
    county: str | None = None
    description: str | None = None
    name: str
    number: str | None = None
    phonenumber: str | None = None
    state: str | None = None
    street: str | None = None
    zipcode: str | None = None


class OrganizationGeneric(_GeneratedModelBase):
    _modelname = "OrganizationGeneric"
    _identifiers = ("name",)
    _attributes = ("type",)
    name: str
    type: str | None = None
