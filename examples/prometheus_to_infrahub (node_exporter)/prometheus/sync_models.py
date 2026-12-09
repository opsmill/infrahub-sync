from __future__ import annotations

from typing import Any

from infrahub_sync.plugin_loader import PluginLoader

# Load model class dynamically at runtime (honor adapters_path, safe fallback)
try:
    _loader = PluginLoader.from_env_and_args(adapter_paths=[])

    _spec = "prometheus"

    _ModelBaseClass = _loader.resolve(_spec, default_class_candidates=("Model",))
except Exception:
    # Fallback: use DiffSyncModel to avoid import-time failure
    from diffsync import DiffSyncModel as _FallbackModel

    _ModelBaseClass = _FallbackModel


# -------------------------------------------------------
# Generated file - do not edit.
# -------------------------------------------------------
class VirtualizationVMDisk(_ModelBaseClass):
    _modelname = "VirtualizationVMDisk"
    _identifiers = ("virtual_machine", "device")
    _attributes = ("rotational",)
    device: str
    rotational: bool | None = None
    virtual_machine: str

    local_id: str | None = None
    local_data: Any | None = None


class VirtualizationVMFilesystem(_ModelBaseClass):
    _modelname = "VirtualizationVMFilesystem"
    _identifiers = ("virtual_machine", "mountpoint")
    _attributes = ("readonly", "fstype", "size_bytes", "device_error", "device")
    readonly: bool | None = None
    fstype: str | None = None
    size_bytes: int | None = None
    device_error: bool | None = None
    device: str | None = None
    mountpoint: str
    virtual_machine: str

    local_id: str | None = None
    local_data: Any | None = None


class VirtualizationVMNetworkInterface(_ModelBaseClass):
    _modelname = "VirtualizationVMNetworkInterface"
    _identifiers = ("virtual_machine", "name")
    _attributes = ("mtu", "mac_address", "carrier", "operational_status", "speed_bps", "duplex")
    mtu: int | None = None
    mac_address: str | None = None
    carrier: bool | None = None
    operational_status: str | None = None
    speed_bps: int | None = None
    duplex: str | None = None
    name: str
    virtual_machine: str

    local_id: str | None = None
    local_data: Any | None = None


class VirtualizationVirtualMachine(_ModelBaseClass):
    _modelname = "VirtualizationVirtualMachine"
    _identifiers = ("name",)
    _attributes = (
        "os_name",
        "ip_forwarding_enabled",
        "os_kernel",
        "status",
        "architecture",
        "conntrack_limit",
        "mem_total_bytes",
    )
    os_name: str | None = None
    ip_forwarding_enabled: bool | None = None
    os_kernel: str | None = None
    status: str | None = None
    architecture: str | None = None
    conntrack_limit: int | None = None
    name: str
    mem_total_bytes: int | None = None

    local_id: str | None = None
    local_data: Any | None = None
