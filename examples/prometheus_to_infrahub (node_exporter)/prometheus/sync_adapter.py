from __future__ import annotations

from infrahub_sync.plugin_loader import PluginLoader

from .sync_models import (
    VirtualizationVirtualMachine,
    VirtualizationVMDisk,
    VirtualizationVMFilesystem,
    VirtualizationVMNetworkInterface,
)

# Load adapter class dynamically at runtime

_AdapterBaseClass = PluginLoader().resolve("prometheus")


# -------------------------------------------------------
# Generated file - do not edit.
# -------------------------------------------------------
class PrometheusSync(_AdapterBaseClass):
    VirtualizationVMDisk = VirtualizationVMDisk
    VirtualizationVMFilesystem = VirtualizationVMFilesystem
    VirtualizationVMNetworkInterface = VirtualizationVMNetworkInterface
    VirtualizationVirtualMachine = VirtualizationVirtualMachine
