from __future__ import annotations

from typing import Any, List

from infrahub_sync.plugin_loader import PluginLoader
# Load model class dynamically at runtime (honor adapters_path, safe fallback)
try:

    _loader = PluginLoader.from_env_and_args()


    _spec = "servicenow"

    _ModelBaseClass = _loader.resolve(_spec, default_class_candidates=("Model",))
except Exception:
    # Fallback: use DiffSyncModel to avoid import-time failure
    from diffsync import DiffSyncModel as _FallbackModel
    _ModelBaseClass = _FallbackModel

# -------------------------------------------------------
# AUTO-GENERATED FILE, DO NOT MODIFY
#  This file has been generated with the command `infrahub-sync generate`
#  All modifications will be lost the next time you reexecute this command
# -------------------------------------------------------
class ServicenowApplication(_ModelBaseClass):
    _modelname = "ServicenowApplication"
    _identifiers = ("sys_id",)
    _attributes = ("support_group", "version", "used_for", "tcp_port", "application_class", "name", "status")
    version: str | None = None
    used_for: str | None = None
    tcp_port: str | None = None
    application_class: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowApplicationService(_ModelBaseClass):
    _modelname = "ServicenowApplicationService"
    _identifiers = ("sys_id",)
    _attributes = ("support_group", "owner", "configuration_items", "criticality", "environment", "name", "status")
    criticality: str | None = None
    environment: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    support_group: str | None = None
    owner: str | None = None
    configuration_items: list[str] | None = []

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowBusinessApplication(_ModelBaseClass):
    _modelname = "ServicenowBusinessApplication"
    _identifiers = ("sys_id",)
    _attributes = ("owner", "criticality", "number", "name", "status")
    criticality: str | None = None
    number: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    owner: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowBusinessService(_ModelBaseClass):
    _modelname = "ServicenowBusinessService"
    _identifiers = ("sys_id",)
    _attributes = ("owner", "support_group", "criticality", "name", "status")
    criticality: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    owner: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowCluster(_ModelBaseClass):
    _modelname = "ServicenowCluster"
    _identifiers = ("sys_id",)
    _attributes = ("cluster_version", "cluster_status", "cluster_type", "name", "status")
    cluster_version: str | None = None
    cluster_status: str | None = None
    cluster_type: str | None = None
    name: str
    sys_id: str
    status: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowClusterNode(_ModelBaseClass):
    _modelname = "ServicenowClusterNode"
    _identifiers = ("sys_id",)
    _attributes = ("server", "cluster", "node_status", "name", "status")
    node_status: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    server: str | None = None
    cluster: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowCompany(_ModelBaseClass):
    _modelname = "ServicenowCompany"
    _identifiers = ("sys_id",)
    _attributes = ("name", "is_manufacturer", "is_customer")
    sys_id: str
    name: str
    is_manufacturer: bool | None = None
    is_customer: bool | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowComputer(_ModelBaseClass):
    _modelname = "ServicenowComputer"
    _identifiers = ("sys_id",)
    _attributes = ("manufacturer", "assigned_to", "location", "model", "operating_system", "ram_mb", "serial_number", "operating_system_version", "cpu_count", "name", "status")
    operating_system: str | None = None
    ram_mb: int | None = None
    serial_number: str | None = None
    operating_system_version: str | None = None
    cpu_count: int | None = None
    name: str
    sys_id: str
    status: str | None = None
    manufacturer: str | None = None
    assigned_to: str | None = None
    location: str | None = None
    model: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowComputerRoom(_ModelBaseClass):
    _modelname = "ServicenowComputerRoom"
    _identifiers = ("sys_id",)
    _attributes = ("location", "floor_space", "name", "status")
    floor_space: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    location: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowDataCenter(_ModelBaseClass):
    _modelname = "ServicenowDataCenter"
    _identifiers = ("sys_id",)
    _attributes = ("location", "name", "status")
    name: str
    sys_id: str
    status: str | None = None
    location: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowDatabase(_ModelBaseClass):
    _modelname = "ServicenowDatabase"
    _identifiers = ("sys_id",)
    _attributes = ("server", "support_group", "database_type", "version", "name", "status")
    database_type: str | None = None
    version: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    server: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowGroup(_ModelBaseClass):
    _modelname = "ServicenowGroup"
    _identifiers = ("sys_id",)
    _attributes = ("members", "manager", "description", "name")
    description: str | None = None
    name: str
    sys_id: str
    members: list[str] | None = []
    manager: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowInterface(_ModelBaseClass):
    _modelname = "ServicenowInterface"
    _identifiers = ("sys_id",)
    _attributes = ("device", "mac_address", "name", "status")
    mac_address: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    device: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowIpAddress(_ModelBaseClass):
    _modelname = "ServicenowIpAddress"
    _identifiers = ("sys_id",)
    _attributes = ("interface", "address")
    sys_id: str
    address: str
    interface: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowIpNetwork(_ModelBaseClass):
    _modelname = "ServicenowIpNetwork"
    _identifiers = ("sys_id",)
    _attributes = ("location", "name", "prefix")
    name: str | None = None
    sys_id: str
    prefix: str
    location: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowLocation(_ModelBaseClass):
    _modelname = "ServicenowLocation"
    _identifiers = ("sys_id",)
    _attributes = ("contact", "company", "parent", "location_type", "longitude", "contact_name", "latitude", "zip", "contact_email", "country", "city", "street", "name")
    location_type: str | None = None
    longitude: str | None = None
    contact_name: str | None = None
    latitude: str | None = None
    zip: str | None = None
    contact_email: str | None = None
    country: str | None = None
    sys_id: str
    city: str | None = None
    street: str | None = None
    name: str
    contact: str | None = None
    company: str | None = None
    parent: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowMassStorageDevice(_ModelBaseClass):
    _modelname = "ServicenowMassStorageDevice"
    _identifiers = ("sys_id",)
    _attributes = ("location", "model", "manufacturer", "support_group", "capacity", "device_type", "serial_number", "name", "status")
    capacity: str | None = None
    device_type: str | None = None
    serial_number: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    location: str | None = None
    model: str | None = None
    manufacturer: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowNetworkDevice(_ModelBaseClass):
    _modelname = "ServicenowNetworkDevice"
    _identifiers = ("sys_id",)
    _attributes = ("model", "location", "manufacturer", "company", "support_group", "environment", "serial_number", "description", "firmware_version", "management_ip", "asset_tag", "device_class", "name", "status")
    environment: str | None = None
    serial_number: str | None = None
    description: str | None = None
    firmware_version: str | None = None
    management_ip: str | None = None
    asset_tag: str | None = None
    device_class: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    model: str | None = None
    location: str | None = None
    manufacturer: str | None = None
    company: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowPrinter(_ModelBaseClass):
    _modelname = "ServicenowPrinter"
    _identifiers = ("sys_id",)
    _attributes = ("model", "support_group", "location", "manufacturer", "serial_number", "management_ip", "name", "status")
    serial_number: str | None = None
    management_ip: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    model: str | None = None
    support_group: str | None = None
    location: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowProductModel(_ModelBaseClass):
    _modelname = "ServicenowProductModel"
    _identifiers = ("sys_id",)
    _attributes = ("manufacturer", "name", "model_number")
    sys_id: str
    name: str
    model_number: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowRack(_ModelBaseClass):
    _modelname = "ServicenowRack"
    _identifiers = ("sys_id",)
    _attributes = ("model", "location", "rack_units_in_use", "rack_units", "name", "status")
    rack_units_in_use: int | None = None
    rack_units: int | None = None
    name: str
    sys_id: str
    status: str | None = None
    model: str | None = None
    location: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowRelationship(_ModelBaseClass):
    _modelname = "ServicenowRelationship"
    _identifiers = ("sys_id",)
    _attributes = ("parent_item", "child_item", "type")
    sys_id: str
    type: str | None = None
    parent_item: str
    child_item: str

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowRouterInterface(_ModelBaseClass):
    _modelname = "ServicenowRouterInterface"
    _identifiers = ("sys_id",)
    _attributes = ("device", "interface_ip", "mac_address", "name", "status")
    interface_ip: str | None = None
    mac_address: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    device: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowServer(_ModelBaseClass):
    _modelname = "ServicenowServer"
    _identifiers = ("sys_id",)
    _attributes = ("location", "model", "manufacturer", "support_group", "operating_system", "is_virtual", "ram_mb", "serial_number", "server_class", "cpu_count", "operating_system_version", "management_ip", "name", "status")
    operating_system: str | None = None
    is_virtual: bool | None = None
    ram_mb: int | None = None
    serial_number: str | None = None
    server_class: str | None = None
    cpu_count: int | None = None
    operating_system_version: str | None = None
    management_ip: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    location: str | None = None
    model: str | None = None
    manufacturer: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowService(_ModelBaseClass):
    _modelname = "ServicenowService"
    _identifiers = ("sys_id",)
    _attributes = ("support_group", "owner", "criticality", "name", "status")
    criticality: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    support_group: str | None = None
    owner: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowServiceOffering(_ModelBaseClass):
    _modelname = "ServicenowServiceOffering"
    _identifiers = ("sys_id",)
    _attributes = ("service", "support_group", "name", "status")
    name: str
    sys_id: str
    status: str | None = None
    service: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowStorageDevice(_ModelBaseClass):
    _modelname = "ServicenowStorageDevice"
    _identifiers = ("sys_id",)
    _attributes = ("device", "device_id", "storage_type", "size_bytes", "name", "status")
    device_id: str | None = None
    storage_type: str | None = None
    size_bytes: int | None = None
    name: str
    sys_id: str
    status: str | None = None
    device: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowSwitchPort(_ModelBaseClass):
    _modelname = "ServicenowSwitchPort"
    _identifiers = ("sys_id",)
    _attributes = ("device", "mac_address", "port_number", "port_status", "interface_name", "name", "status")
    mac_address: str | None = None
    port_number: int | None = None
    port_status: str | None = None
    interface_name: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    device: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowUps(_ModelBaseClass):
    _modelname = "ServicenowUps"
    _identifiers = ("sys_id",)
    _attributes = ("model", "support_group", "location", "manufacturer", "battery_status", "management_ip", "rated_output_power", "serial_number", "name", "status")
    battery_status: str | None = None
    management_ip: str | None = None
    rated_output_power: str | None = None
    serial_number: str | None = None
    name: str
    sys_id: str
    status: str | None = None
    model: str | None = None
    support_group: str | None = None
    location: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowUser(_ModelBaseClass):
    _modelname = "ServicenowUser"
    _identifiers = ("sys_id",)
    _attributes = ("name", "user_name", "active", "email")
    name: str | None = None
    sys_id: str
    user_name: str | None = None
    active: bool | None = None
    email: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowVirtualMachine(_ModelBaseClass):
    _modelname = "ServicenowVirtualMachine"
    _identifiers = ("sys_id",)
    _attributes = ("server", "cpu_count", "state", "instance_id", "disk_size_gb", "memory_mb", "name", "status")
    cpu_count: int | None = None
    state: str | None = None
    instance_id: str | None = None
    disk_size_gb: int | None = None
    memory_mb: int | None = None
    name: str
    sys_id: str
    status: str | None = None
    server: str | None = None

    local_id: str | None = None
    local_data: Any | None = None
