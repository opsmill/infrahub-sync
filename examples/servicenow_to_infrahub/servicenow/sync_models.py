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
class ServicenowApplicationService(_ModelBaseClass):
    _modelname = "ServicenowApplicationService"
    _identifiers = ("sys_id",)
    _attributes = ("support_group", "owner", "configuration_items", "environment", "criticality", "name", "status")
    environment: str | None = None
    criticality: str | None = None
    name: str
    status: str | None = None
    sys_id: str
    support_group: str | None = None
    owner: str | None = None
    configuration_items: list[str] | None = []

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowBusinessApplication(_ModelBaseClass):
    _modelname = "ServicenowBusinessApplication"
    _identifiers = ("sys_id",)
    _attributes = ("owner", "criticality", "version", "name", "status")
    criticality: str | None = None
    version: str | None = None
    name: str
    status: str | None = None
    sys_id: str
    owner: str | None = None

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

class ServicenowCompany(_ModelBaseClass):
    _modelname = "ServicenowCompany"
    _identifiers = ("sys_id",)
    _attributes = ("is_manufacturer", "name", "is_customer")
    is_manufacturer: bool | None = None
    name: str
    sys_id: str
    is_customer: bool | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowGroup(_ModelBaseClass):
    _modelname = "ServicenowGroup"
    _identifiers = ("sys_id",)
    _attributes = ("manager", "members", "description", "name")
    sys_id: str
    description: str | None = None
    name: str
    manager: str | None = None
    members: list[str] | None = []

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
    sys_id: str
    name: str | None = None
    prefix: str
    location: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowLocation(_ModelBaseClass):
    _modelname = "ServicenowLocation"
    _identifiers = ("sys_id",)
    _attributes = ("contact", "parent", "company", "location_type", "country", "street", "contact_email", "name", "contact_name", "longitude", "zip", "latitude", "city")
    location_type: str | None = None
    country: str | None = None
    street: str | None = None
    contact_email: str | None = None
    name: str
    contact_name: str | None = None
    sys_id: str
    longitude: str | None = None
    zip: str | None = None
    latitude: str | None = None
    city: str | None = None
    contact: str | None = None
    parent: str | None = None
    company: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowNetworkDevice(_ModelBaseClass):
    _modelname = "ServicenowNetworkDevice"
    _identifiers = ("sys_id",)
    _attributes = ("location", "model", "company", "support_group", "manufacturer", "serial_number", "environment", "firmware_version", "asset_tag", "description", "device_class", "management_ip", "name", "status")
    serial_number: str | None = None
    environment: str | None = None
    firmware_version: str | None = None
    asset_tag: str | None = None
    description: str | None = None
    device_class: str | None = None
    management_ip: str | None = None
    name: str
    status: str | None = None
    sys_id: str
    location: str | None = None
    model: str | None = None
    company: str | None = None
    support_group: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowProductModel(_ModelBaseClass):
    _modelname = "ServicenowProductModel"
    _identifiers = ("sys_id",)
    _attributes = ("manufacturer", "name", "model_number")
    name: str
    sys_id: str
    model_number: str | None = None
    manufacturer: str | None = None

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

class ServicenowServer(_ModelBaseClass):
    _modelname = "ServicenowServer"
    _identifiers = ("sys_id",)
    _attributes = ("model", "support_group", "location", "manufacturer", "cpu_count", "management_ip", "server_class", "serial_number", "operating_system_version", "is_virtual", "operating_system", "ram_mb", "name", "status")
    cpu_count: int | None = None
    management_ip: str | None = None
    server_class: str | None = None
    serial_number: str | None = None
    operating_system_version: str | None = None
    is_virtual: bool | None = None
    operating_system: str | None = None
    ram_mb: int | None = None
    name: str
    status: str | None = None
    sys_id: str
    model: str | None = None
    support_group: str | None = None
    location: str | None = None
    manufacturer: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowServiceOffering(_ModelBaseClass):
    _modelname = "ServicenowServiceOffering"
    _identifiers = ("sys_id",)
    _attributes = ("service", "support_group", "name", "status")
    name: str
    status: str | None = None
    sys_id: str
    service: str | None = None
    support_group: str | None = None

    local_id: str | None = None
    local_data: Any | None = None

class ServicenowUser(_ModelBaseClass):
    _modelname = "ServicenowUser"
    _identifiers = ("sys_id",)
    _attributes = ("active", "user_name", "name", "email")
    sys_id: str
    active: bool | None = None
    user_name: str | None = None
    name: str | None = None
    email: str | None = None

    local_id: str | None = None
    local_data: Any | None = None
