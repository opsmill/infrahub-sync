from __future__ import annotations

from infrahub_sync.plugin_loader import PluginLoader

from .sync_models import (
    ChoiceDeviceType,
    InfraDevice,
    InfraIPAddress,
    InfraInterfaceL3,
    InfraNOSVersion,
    InfraPartNumber,
    InfraPlatform,
    InfraPrefix,
    InfraVLAN,
    InfraVRF,
    LocationGeneric,
    OrganizationGeneric,
)

# Load adapter class dynamically at runtime
_loader = PluginLoader.from_env_and_args(adapter_paths=[])
_AdapterBaseClass = _loader.resolve("ipfabricsync")


# -------------------------------------------------------
# Generated file - do not edit.
# -------------------------------------------------------
class IpfabricsyncSync(_AdapterBaseClass):
    ChoiceDeviceType = ChoiceDeviceType
    InfraDevice = InfraDevice
    InfraIPAddress = InfraIPAddress
    InfraInterfaceL3 = InfraInterfaceL3
    InfraNOSVersion = InfraNOSVersion
    InfraPartNumber = InfraPartNumber
    InfraPlatform = InfraPlatform
    InfraPrefix = InfraPrefix
    InfraVLAN = InfraVLAN
    InfraVRF = InfraVRF
    LocationGeneric = LocationGeneric
    OrganizationGeneric = OrganizationGeneric
