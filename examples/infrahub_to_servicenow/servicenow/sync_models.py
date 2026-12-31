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
class ServicenowCompany(_ModelBaseClass):
    _modelname = "ServicenowCompany"
    _identifiers = ("name",)
    _attributes = ("is_customer", "is_manufacturer")
    is_customer: bool | None = None
    name: str
    is_manufacturer: bool | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowUser(_ModelBaseClass):
    _modelname = "ServicenowUser"
    _identifiers = ("user_name",)
    _attributes = ("active", "name", "email")
    active: bool | None = None
    name: str | None = None
    email: str | None = None
    user_name: str

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowGroup(_ModelBaseClass):
    _modelname = "ServicenowGroup"
    _identifiers = ("name",)
    _attributes = ("manager", "members", "description")
    description: str | None = None
    name: str
    manager: str | None = None
    members: list[str] | None = []

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowLocation(_ModelBaseClass):
    _modelname = "ServicenowLocation"
    _identifiers = ("name",)
    _attributes = ("parent", "company", "contact", "location_type", "city", "zip", "street", "latitude", "longitude", "country")
    location_type: str | None = None
    name: str
    city: str | None = None
    zip: str | None = None
    street: str | None = None
    latitude: str | None = None
    longitude: str | None = None
    country: str | None = None
    parent: str | None = None
    company: str | None = None
    contact: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowProductModel(_ModelBaseClass):
    _modelname = "ServicenowProductModel"
    _identifiers = ("name",)
    _attributes = ("manufacturer", "model_number")
    name: str
    model_number: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowDataCenter(_ModelBaseClass):
    _modelname = "ServicenowDataCenter"
    _identifiers = ("name",)
    _attributes = ("location", "status")
    name: str
    status: str | None = None
    location: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowComputerRoom(_ModelBaseClass):
    _modelname = "ServicenowComputerRoom"
    _identifiers = ("name",)
    _attributes = ("location", "floor_space", "status")
    floor_space: str | None = None
    name: str
    status: str | None = None
    location: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowRack(_ModelBaseClass):
    _modelname = "ServicenowRack"
    _identifiers = ("name",)
    _attributes = ("location", "model", "rack_units_in_use", "rack_units", "status")
    rack_units_in_use: int | None = None
    rack_units: int | None = None
    name: str
    status: str | None = None
    location: str | None = None
    model: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowNetworkDevice(_ModelBaseClass):
    _modelname = "ServicenowNetworkDevice"
    _identifiers = ("name",)
    _attributes = ("support_group", "location", "manufacturer", "model", "company", "device_class", "serial_number", "description", "firmware_version", "environment", "asset_tag", "management_ip", "status")
    device_class: str | None = None
    serial_number: str | None = None
    description: str | None = None
    firmware_version: str | None = None
    environment: str | None = None
    asset_tag: str | None = None
    management_ip: str | None = None
    name: str
    status: str | None = None
    support_group: str | None = None
    location: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    company: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowServer(_ModelBaseClass):
    _modelname = "ServicenowServer"
    _identifiers = ("name",)
    _attributes = ("location", "support_group", "model", "manufacturer", "management_ip", "cpu_count", "server_class", "ram_mb", "is_virtual", "operating_system_version", "serial_number", "operating_system", "status")
    management_ip: str | None = None
    cpu_count: int | None = None
    server_class: str | None = None
    ram_mb: int | None = None
    is_virtual: bool | None = None
    operating_system_version: str | None = None
    serial_number: str | None = None
    operating_system: str | None = None
    name: str
    status: str | None = None
    location: str | None = None
    support_group: str | None = None
    model: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowComputer(_ModelBaseClass):
    _modelname = "ServicenowComputer"
    _identifiers = ("name",)
    _attributes = ("model", "manufacturer", "location", "assigned_to", "operating_system_version", "ram_mb", "cpu_count", "operating_system", "serial_number", "status")
    operating_system_version: str | None = None
    ram_mb: int | None = None
    cpu_count: int | None = None
    operating_system: str | None = None
    serial_number: str | None = None
    name: str
    status: str | None = None
    model: str | None = None
    manufacturer: str | None = None
    location: str | None = None
    assigned_to: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowStorageDevice(_ModelBaseClass):
    _modelname = "ServicenowStorageDevice"
    _identifiers = ("name",)
    _attributes = ("device", "storage_type", "size_bytes", "device_id", "status")
    storage_type: str | None = None
    size_bytes: int | None = None
    device_id: str | None = None
    name: str
    status: str | None = None
    device: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowMassStorageDevice(_ModelBaseClass):
    _modelname = "ServicenowMassStorageDevice"
    _identifiers = ("name",)
    _attributes = ("location", "model", "support_group", "manufacturer", "capacity", "serial_number", "device_type", "status")
    capacity: str | None = None
    serial_number: str | None = None
    device_type: str | None = None
    name: str
    status: str | None = None
    location: str | None = None
    model: str | None = None
    support_group: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowUps(_ModelBaseClass):
    _modelname = "ServicenowUps"
    _identifiers = ("name",)
    _attributes = ("location", "support_group", "model", "manufacturer", "battery_status", "serial_number", "management_ip", "rated_output_power", "status")
    battery_status: str | None = None
    serial_number: str | None = None
    management_ip: str | None = None
    rated_output_power: str | None = None
    name: str
    status: str | None = None
    location: str | None = None
    support_group: str | None = None
    model: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowPrinter(_ModelBaseClass):
    _modelname = "ServicenowPrinter"
    _identifiers = ("name",)
    _attributes = ("model", "manufacturer", "location", "support_group", "management_ip", "serial_number", "status")
    management_ip: str | None = None
    serial_number: str | None = None
    name: str
    status: str | None = None
    model: str | None = None
    manufacturer: str | None = None
    location: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowVirtualMachine(_ModelBaseClass):
    _modelname = "ServicenowVirtualMachine"
    _identifiers = ("name",)
    _attributes = ("server", "disk_size_gb", "memory_mb", "instance_id", "state", "cpu_count", "status")
    disk_size_gb: int | None = None
    memory_mb: int | None = None
    instance_id: str | None = None
    state: str | None = None
    cpu_count: int | None = None
    name: str
    status: str | None = None
    server: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowCluster(_ModelBaseClass):
    _modelname = "ServicenowCluster"
    _identifiers = ("name",)
    _attributes = ("cluster_type", "cluster_status", "cluster_version", "status")
    cluster_type: str | None = None
    cluster_status: str | None = None
    cluster_version: str | None = None
    name: str
    status: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowClusterNode(_ModelBaseClass):
    _modelname = "ServicenowClusterNode"
    _identifiers = ("name",)
    _attributes = ("cluster", "server", "node_status", "status")
    node_status: str | None = None
    name: str
    status: str | None = None
    cluster: str | None = None
    server: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowDatabase(_ModelBaseClass):
    _modelname = "ServicenowDatabase"
    _identifiers = ("name",)
    _attributes = ("server", "support_group", "database_type", "version", "status")
    database_type: str | None = None
    version: str | None = None
    name: str
    status: str | None = None
    server: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowApplication(_ModelBaseClass):
    _modelname = "ServicenowApplication"
    _identifiers = ("name",)
    _attributes = ("support_group", "tcp_port", "application_class", "version", "used_for", "status")
    tcp_port: str | None = None
    application_class: str | None = None
    version: str | None = None
    used_for: str | None = None
    name: str
    status: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowInterface(_ModelBaseClass):
    _modelname = "ServicenowInterface"
    _identifiers = ("device", "name")
    _attributes = ("mac_address", "status")
    mac_address: str | None = None
    name: str
    status: str | None = None
    device: str

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowSwitchPort(_ModelBaseClass):
    _modelname = "ServicenowSwitchPort"
    _identifiers = ("device", "name")
    _attributes = ("mac_address", "port_number", "interface_name", "port_status", "status")
    mac_address: str | None = None
    port_number: int | None = None
    interface_name: str | None = None
    port_status: str | None = None
    name: str
    status: str | None = None
    device: str

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowRouterInterface(_ModelBaseClass):
    _modelname = "ServicenowRouterInterface"
    _identifiers = ("device", "name")
    _attributes = ("interface_ip", "mac_address", "status")
    interface_ip: str | None = None
    mac_address: str | None = None
    name: str
    status: str | None = None
    device: str

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowIpNetwork(_ModelBaseClass):
    _modelname = "ServicenowIpNetwork"
    _identifiers = ("prefix",)
    _attributes = ("location", "name")
    name: str | None = None
    prefix: str
    location: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowIpAddress(_ModelBaseClass):
    _modelname = "ServicenowIpAddress"
    _identifiers = ("address", "interface")
    _attributes = ()
    address: str
    interface: str

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowService(_ModelBaseClass):
    _modelname = "ServicenowService"
    _identifiers = ("name",)
    _attributes = ("support_group", "owner", "criticality", "status")
    criticality: str | None = None
    name: str
    status: str | None = None
    support_group: str | None = None
    owner: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowBusinessService(_ModelBaseClass):
    _modelname = "ServicenowBusinessService"
    _identifiers = ("name",)
    _attributes = ("support_group", "owner", "criticality", "status")
    criticality: str | None = None
    name: str
    status: str | None = None
    support_group: str | None = None
    owner: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowApplicationService(_ModelBaseClass):
    _modelname = "ServicenowApplicationService"
    _identifiers = ("name",)
    _attributes = ("owner", "support_group", "configuration_items", "environment", "criticality", "status")
    environment: str | None = None
    criticality: str | None = None
    name: str
    status: str | None = None
    owner: str | None = None
    support_group: str | None = None
    configuration_items: list[str] | None = []

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowServiceOffering(_ModelBaseClass):
    _modelname = "ServicenowServiceOffering"
    _identifiers = ("name",)
    _attributes = ("support_group", "service", "status")
    name: str
    status: str | None = None
    support_group: str | None = None
    service: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowBusinessApplication(_ModelBaseClass):
    _modelname = "ServicenowBusinessApplication"
    _identifiers = ("name",)
    _attributes = ("owner", "criticality", "number", "status")
    criticality: str | None = None
    number: str | None = None
    name: str
    status: str | None = None
    owner: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowRelationship(_ModelBaseClass):
    _modelname = "ServicenowRelationship"
    _identifiers = ("parent_item", "type", "child_item")
    _attributes = ()
    type: str
    child_item: str
    parent_item: str

    local_id: str | None = None
    local_data: Any | None = None
