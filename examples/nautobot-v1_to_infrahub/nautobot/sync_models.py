from __future__ import annotations

from typing import Any

from infrahub_sync.plugin_loader import PluginLoader

# Load model class dynamically at runtime (honor adapters_path, safe fallback)
try:
    _loader = PluginLoader.from_env_and_args(adapter_paths=[])

    _spec = "nautobot"

    _ModelBaseClass = _loader.resolve(_spec, default_class_candidates=("Model",))
except Exception:
    # Fallback: use DiffSyncModel to avoid import-time failure
    from diffsync import DiffSyncModel as _FallbackModel

    _ModelBaseClass = _FallbackModel


# -------------------------------------------------------
# Generated file - do not edit.
# -------------------------------------------------------
class CoreStandardGroup(_ModelBaseClass):
    _modelname = "CoreStandardGroup"
    _identifiers = ("name",)
    _attributes = ("description",)
    name: str
    description: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class BuiltinTag(_ModelBaseClass):
    _modelname = "BuiltinTag"
    _identifiers = ("name",)
    _attributes = ("description",)
    name: str
    description: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraAutonomousSystem(_ModelBaseClass):
    _modelname = "InfraAutonomousSystem"
    _identifiers = ("name",)
    _attributes = ("organization", "description")
    name: str
    asn: int
    description: str | None = None
    organization: str

    local_id: str | None = None
    local_data: Any | None = None


class InfraCircuit(_ModelBaseClass):
    _modelname = "InfraCircuit"
    _identifiers = ("circuit_id",)
    _attributes = ("provider", "type", "tags", "description", "vendor_id")
    circuit_id: str
    description: str | None = None
    vendor_id: str | None = None
    provider: str
    type: str
    tags: list[str] | None

    local_id: str | None = None
    local_data: Any | None = None


class InfraDevice(_ModelBaseClass):
    _modelname = "InfraDevice"
    _identifiers = ("location", "organization", "name")
    _attributes = (
        "model",
        "rack",
        "role",
        "tags",
        "platform",
        "serial_number",
        "asset_tag",
    )
    name: str | None = None
    serial_number: str | None = None
    asset_tag: str | None = None
    location: str
    model: str
    rack: str | None = None
    role: str | None = None
    tags: list[str] | None
    platform: str | None = None
    organization: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraFrontPort(_ModelBaseClass):
    _modelname = "InfraFrontPort"
    _identifiers = ("name", "device")
    _attributes = ("rear_port", "description", "port_type")
    name: str
    description: str | None = None
    port_type: str | None = None
    rear_port: list[str] | None
    device: str

    local_id: str | None = None
    local_data: Any | None = None


class InfraIPAddress(_ModelBaseClass):
    _modelname = "InfraIPAddress"
    _identifiers = ("address", "vrf")
    _attributes = ("organization", "role", "description")
    address: str
    description: str | None = None
    organization: str | None = None
    vrf: str | None = None
    role: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraInterfaceL2L3(_ModelBaseClass):
    _modelname = "InfraInterfaceL2L3"
    _identifiers = ("name", "device")
    _attributes = (
        "tagged_vlan",
        "tags",
        "l2_mode",
        "description",
        "mgmt_only",
        "mac_address",
        "interface_type",
    )
    l2_mode: str | None = None
    name: str
    description: str | None = None
    mgmt_only: bool | None = False
    mac_address: str | None = None
    interface_type: str | None = None
    untagged_vlan: str | None = None
    tagged_vlan: list[str] | None
    device: str
    tags: list[str] | None

    local_id: str | None = None
    local_data: Any | None = None


class InfraPlatform(_ModelBaseClass):
    _modelname = "InfraPlatform"
    _identifiers = ("name", "manufacturer")
    _attributes = ("description", "napalm_driver")
    name: str
    description: str | None = None
    napalm_driver: str | None = None
    manufacturer: str

    local_id: str | None = None
    local_data: Any | None = None


class InfraPrefix(_ModelBaseClass):
    _modelname = "InfraPrefix"
    _identifiers = ("prefix", "vrf", "organization")
    _attributes = ("role", "vlan", "description")
    prefix: str
    description: str | None = None
    organization: str | None = None
    role: str | None = None
    vrf: str | None = None
    vlan: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraProviderNetwork(_ModelBaseClass):
    _modelname = "InfraProviderNetwork"
    _identifiers = ("name",)
    _attributes = ("provider", "tags", "description", "vendor_id")
    name: str
    description: str | None = None
    vendor_id: str | None = None
    provider: str
    tags: list[str] | None

    local_id: str | None = None
    local_data: Any | None = None


class InfraRack(_ModelBaseClass):
    _modelname = "InfraRack"
    _identifiers = ("name",)
    _attributes = (
        "location",
        "role",
        "tags",
        "height",
        "facility_id",
        "serial_number",
        "asset_tag",
    )
    name: str
    height: int | None = None
    facility_id: str | None = None
    serial_number: str | None = None
    asset_tag: str | None = None
    location: str
    role: str | None = None
    tags: list[str] | None

    local_id: str | None = None
    local_data: Any | None = None


class InfraRearPort(_ModelBaseClass):
    _modelname = "InfraRearPort"
    _identifiers = ("name", "device")
    _attributes = ("description", "port_type")
    name: str
    description: str | None = None
    port_type: str | None = None
    device: str

    local_id: str | None = None
    local_data: Any | None = None


class InfraRouteTarget(_ModelBaseClass):
    _modelname = "InfraRouteTarget"
    _identifiers = ("name", "organization")
    _attributes = ("description",)
    name: str
    description: str | None = None
    organization: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraVLAN(_ModelBaseClass):
    _modelname = "InfraVLAN"
    _identifiers = ("name", "vlan_id", "location", "organization")
    _attributes = ("role", "vlan_group", "description")
    name: str
    description: str | None = None
    vlan_id: int
    location: str | None = None
    organization: str | None = None
    role: str | None = None
    vlan_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class InfraVRF(_ModelBaseClass):
    _modelname = "InfraVRF"
    _identifiers = ("name",)
    _attributes = ("organization", "import_rt", "export_rt", "description", "vrf_rd")
    name: str
    description: str | None = None
    vrf_rd: str | None = None
    organization: str | None = None
    import_rt: list[str] | None
    export_rt: list[str] | None

    local_id: str | None = None
    local_data: Any | None = None


class LocationGeneric(_ModelBaseClass):
    _modelname = "LocationGeneric"
    _identifiers = ("name",)
    _attributes = ("organization", "location_type", "description", "type")
    name: str
    description: str | None = None
    type: str
    organization: str | None = None
    location_type: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class RoleGeneric(_ModelBaseClass):
    _modelname = "RoleGeneric"
    _identifiers = ("name",)
    _attributes = ("description",)
    name: str
    description: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class StatusGeneric(_ModelBaseClass):
    _modelname = "StatusGeneric"
    _identifiers = ("name",)
    _attributes = ("label", "description")
    name: str
    label: str | None = None
    description: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class ChoiceCircuitType(_ModelBaseClass):
    _modelname = "ChoiceCircuitType"
    _identifiers = ("name",)
    _attributes = ("description",)
    name: str
    description: str | None = None

    local_id: str | None = None
    local_data: Any | None = None


class ChoiceDeviceType(_ModelBaseClass):
    _modelname = "ChoiceDeviceType"
    _identifiers = ("name", "manufacturer")
    _attributes = ("tags", "part_number", "height", "full_depth")
    part_number: str | None = None
    height: int | None = None
    full_depth: bool | None = None
    name: str
    manufacturer: str
    tags: list[str] | None

    local_id: str | None = None
    local_data: Any | None = None


class ChoiceLocationType(_ModelBaseClass):
    _modelname = "ChoiceLocationType"
    _identifiers = ("name",)
    _attributes = ("description",)
    name: str
    description: str | None = None

    local_id: str | None = None
    local_data: Any | None = None
