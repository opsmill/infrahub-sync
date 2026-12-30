from __future__ import annotations

from infrahub_sync.plugin_loader import PluginLoader

from .sync_models import (
    InfobloxAttribute,
    IpamIPAddress,
    IpamNamespace,
    IpamPrefix,
    IpamRange,
    LocationSite,
)

# Load adapter class dynamically at runtime

_AdapterBaseClass = PluginLoader().resolve("infobloxsync")


# -------------------------------------------------------
# AUTO-GENERATED FILE, DO NOT MODIFY
#  This file has been generated with the command `infrahub-sync generate`
#  All modifications will be lost the next time you reexecute this command
# -------------------------------------------------------
class InfobloxsyncSync(_AdapterBaseClass):
    IpamNamespace = IpamNamespace
    LocationSite = LocationSite
    IpamPrefix = IpamPrefix
    IpamIPAddress = IpamIPAddress
    IpamRange = IpamRange
    InfobloxAttribute = InfobloxAttribute
