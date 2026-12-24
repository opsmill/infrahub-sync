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
    _identifiers = ("sys_id",)
    _attributes = ("name", "is_manufacturer", "is_customer")
    sys_id: str
    name: str
    is_manufacturer: bool | None = None
    is_customer: bool | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowUser(_ModelBaseClass):
    _modelname = "ServicenowUser"
    _identifiers = ("sys_id",)
    _attributes = ("name", "user_name", "email", "active")
    sys_id: str
    name: str | None = None
    user_name: str | None = None
    email: str | None = None
    active: bool | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowGroup(_ModelBaseClass):
    _modelname = "ServicenowGroup"
    _identifiers = ("sys_id",)
    _attributes = ("members", "manager", "name", "description")
    name: str
    description: str | None = None
    sys_id: str
    members: list[str] | None = []
    manager: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowLocation(_ModelBaseClass):
    _modelname = "ServicenowLocation"
    _identifiers = ("sys_id",)
    _attributes = ("contact", "company", "parent", "city", "latitude", "contact_email", "longitude", "country", "name", "zip", "street", "contact_name", "location_type")
    city: str | None = None
    latitude: str | None = None
    contact_email: str | None = None
    longitude: str | None = None
    country: str | None = None
    name: str
    zip: str | None = None
    street: str | None = None
    contact_name: str | None = None
    location_type: str | None = None
    sys_id: str
    contact: str | None = None
    company: str | None = None
    parent: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowProductModel(_ModelBaseClass):
    _modelname = "ServicenowProductModel"
    _identifiers = ("sys_id",)
    _attributes = ("manufacturer", "name", "model_number")
    name: str
    model_number: str | None = None
    sys_id: str
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowNetworkDevice(_ModelBaseClass):
    _modelname = "ServicenowNetworkDevice"
    _identifiers = ("sys_id",)
    _attributes = ("model", "company", "location", "support_group", "manufacturer", "firmware_version", "serial_number", "device_class", "asset_tag", "environment", "description", "management_ip", "name", "status")
    firmware_version: str | None = None
    serial_number: str | None = None
    device_class: str | None = None
    asset_tag: str | None = None
    environment: str | None = None
    description: str | None = None
    management_ip: str | None = None
    name: str
    status: str | None = None
    sys_id: str
    model: str | None = None
    company: str | None = None
    location: str | None = None
    support_group: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowServer(_ModelBaseClass):
    _modelname = "ServicenowServer"
    _identifiers = ("sys_id",)
    _attributes = ("model", "manufacturer", "location", "support_group", "operating_system_version", "is_virtual", "serial_number", "server_class", "operating_system", "cpu_count", "management_ip", "ram_mb", "name", "status")
    operating_system_version: str | None = None
    is_virtual: bool | None = None
    serial_number: str | None = None
    server_class: str | None = None
    operating_system: str | None = None
    cpu_count: int | None = None
    management_ip: str | None = None
    ram_mb: int | None = None
    name: str
    status: str | None = None
    sys_id: str
    model: str | None = None
    manufacturer: str | None = None
    location: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowInterface(_ModelBaseClass):
    _modelname = "ServicenowInterface"
    _identifiers = ("sys_id",)
    _attributes = ("device", "mac_address", "name", "status")
    mac_address: str | None = None
    name: str
    status: str | None = None
    sys_id: str
    device: str | None = None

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

class ServicenowIpAddress(_ModelBaseClass):
    _modelname = "ServicenowIpAddress"
    _identifiers = ("sys_id",)
    _attributes = ("interface", "address")
    sys_id: str
    address: str
    interface: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowBusinessService(_ModelBaseClass):
    _modelname = "ServicenowBusinessService"
    _identifiers = ("sys_id",)
    _attributes = ("owner", "support_group", "criticality", "name", "status")
    criticality: str | None = None
    name: str
    status: str | None = None
    sys_id: str
    owner: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowApplicationService(_ModelBaseClass):
    _modelname = "ServicenowApplicationService"
    _identifiers = ("sys_id",)
    _attributes = ("owner", "support_group", "configuration_items", "criticality", "environment", "name", "status")
    criticality: str | None = None
    environment: str | None = None
    name: str
    status: str | None = None
    sys_id: str
    owner: str | None = None
    support_group: str | None = None
    configuration_items: list[str] | None = []

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowServiceOffering(_ModelBaseClass):
    _modelname = "ServicenowServiceOffering"
    _identifiers = ("sys_id",)
    _attributes = ("support_group", "service", "name", "status")
    name: str
    status: str | None = None
    sys_id: str
    support_group: str | None = None
    service: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowBusinessApplication(_ModelBaseClass):
    _modelname = "ServicenowBusinessApplication"
    _identifiers = ("sys_id",)
    _attributes = ("owner", "number", "criticality", "name", "status")
    number: str | None = None
    criticality: str | None = None
    name: str
    status: str | None = None
    sys_id: str
    owner: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowRelationship(_ModelBaseClass):
    _modelname = "ServicenowRelationship"
    _identifiers = ("sys_id",)
    _attributes = ("child_item", "parent_item", "type")
    sys_id: str
    type: str | None = None
    child_item: str
    parent_item: str

    local_id: str | None = None
    local_data: Any | None = None
