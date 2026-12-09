from __future__ import annotations

from infrahub_sync.plugin_loader import PluginLoader

from .sync_models import (
    BuiltinTag,
    DcimCircuit,
    DcimDevice,
    DcimDeviceType,
    DcimPlatform,
    InterfaceLag,
    InterfacePhysical,
    InterfaceVirtual,
    IpamAggregate,
    IpamIPAddress,
    IpamNamespace,
    IpamPrefix,
    IpamRouteTarget,
    IpamVLAN,
    IpamVLANGroup,
    IpamVRF,
    LocationRack,
    LocationSite,
    OrganizationManufacturer,
    OrganizationProvider,
    OrganizationRIR,
)

# Load adapter class dynamically at runtime
_loader = PluginLoader.from_env_and_args(adapter_paths=[])
_AdapterBaseClass = _loader.resolve("infrahub")


# -------------------------------------------------------
# Generated file - do not edit.
# -------------------------------------------------------
class InfrahubSync(_AdapterBaseClass):
    BuiltinTag = BuiltinTag
    DcimCircuit = DcimCircuit
    DcimDevice = DcimDevice
    DcimDeviceType = DcimDeviceType
    DcimPlatform = DcimPlatform
    InterfaceLag = InterfaceLag
    InterfacePhysical = InterfacePhysical
    InterfaceVirtual = InterfaceVirtual
    IpamAggregate = IpamAggregate
    IpamIPAddress = IpamIPAddress
    IpamNamespace = IpamNamespace
    IpamPrefix = IpamPrefix
    IpamRouteTarget = IpamRouteTarget
    IpamVLAN = IpamVLAN
    IpamVLANGroup = IpamVLANGroup
    IpamVRF = IpamVRF
    LocationRack = LocationRack
    LocationSite = LocationSite
    OrganizationManufacturer = OrganizationManufacturer
    OrganizationProvider = OrganizationProvider
    OrganizationRIR = OrganizationRIR
