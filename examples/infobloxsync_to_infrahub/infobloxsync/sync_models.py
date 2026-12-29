from __future__ import annotations

from typing import Any, List

from infrahub_sync.plugin_loader import PluginLoader
# Load model class dynamically at runtime (honor adapters_path, safe fallback)
try:

    _loader = PluginLoader.from_env_and_args()


    _spec = "infobloxsync"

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
class IpamNamespace(_ModelBaseClass):
    _modelname = "IpamNamespace"
    _identifiers = ("name",)
    _attributes = ()
    name: str

    local_id: str | None = None
    local_data: Any | None = None

class LocationSite(_ModelBaseClass):
    _modelname = "LocationSite"
    _identifiers = ("name",)
    _attributes = ()
    name: str

    local_id: str | None = None
    local_data: Any | None = None

class IpamPrefix(_ModelBaseClass):
    _modelname = "IpamPrefix"
    _identifiers = ("ip_namespace", "prefix")
    _attributes = ("site", "source_parent", "member_type")
    source_parent: str | None = None
    prefix: str
    member_type: str
    site: str | None = None
    ip_namespace: str

    local_id: str | None = None
    local_data: Any | None = None

class IpamIPAddress(_ModelBaseClass):
    _modelname = "IpamIPAddress"
    _identifiers = ("ip_namespace", "address")
    _attributes = ("mac",)
    mac: str | None = None
    address: str
    ip_namespace: str

    local_id: str | None = None
    local_data: Any | None = None

class IpamRange(_ModelBaseClass):
    _modelname = "IpamRange"
    _identifiers = ("ip_namespace", "start", "end")
    _attributes = ("source_network",)
    start: str
    end: str
    ip_namespace: str
    source_network: str

    local_id: str | None = None
    local_data: Any | None = None

class InfobloxAttribute(_ModelBaseClass):
    _modelname = "InfobloxAttribute"
    _identifiers = ("name",)
    _attributes = ("value_type",)
    name: str
    value_type: str

    local_id: str | None = None
    local_data: Any | None = None
