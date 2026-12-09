from __future__ import annotations

from infrahub_sync.plugin_loader import PluginLoader

from .sync_models import (
    BuiltinTag,
    ChoiceCircuitType,
    ChoiceDeviceType,
    ChoiceLocationType,
    CoreStandardGroup,
    InfraAutonomousSystem,
    InfraCircuit,
    InfraDevice,
    InfraFrontPort,
    InfraIPAddress,
    InfraInterfaceL2L3,
    InfraPlatform,
    InfraPrefix,
    InfraProviderNetwork,
    InfraRack,
    InfraRearPort,
    InfraRouteTarget,
    InfraVLAN,
    InfraVRF,
    LocationGeneric,
    NautobotNamespace,
    OrganizationGeneric,
    RoleGeneric,
    StatusGeneric,
)

# Load adapter class dynamically at runtime
_loader = PluginLoader.from_env_and_args(adapter_paths=[])
_AdapterBaseClass = _loader.resolve("nautobot")


# -------------------------------------------------------
# Generated file - do not edit.
# -------------------------------------------------------
class NautobotSync(_AdapterBaseClass):
    BuiltinTag = BuiltinTag
    ChoiceCircuitType = ChoiceCircuitType
    ChoiceDeviceType = ChoiceDeviceType
    ChoiceLocationType = ChoiceLocationType
    CoreStandardGroup = CoreStandardGroup
    InfraAutonomousSystem = InfraAutonomousSystem
    InfraCircuit = InfraCircuit
    InfraDevice = InfraDevice
    InfraFrontPort = InfraFrontPort
    InfraIPAddress = InfraIPAddress
    InfraInterfaceL2L3 = InfraInterfaceL2L3
    InfraPlatform = InfraPlatform
    InfraPrefix = InfraPrefix
    InfraProviderNetwork = InfraProviderNetwork
    InfraRack = InfraRack
    InfraRearPort = InfraRearPort
    InfraRouteTarget = InfraRouteTarget
    InfraVLAN = InfraVLAN
    InfraVRF = InfraVRF
    LocationGeneric = LocationGeneric
    NautobotNamespace = NautobotNamespace
    OrganizationGeneric = OrganizationGeneric
    RoleGeneric = RoleGeneric
    StatusGeneric = StatusGeneric
