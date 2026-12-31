from __future__ import annotations

from infrahub_sync.plugin_loader import PluginLoader

from .sync_models import (
    ServicenowApplication,
    ServicenowApplicationService,
    ServicenowBusinessApplication,
    ServicenowBusinessService,
    ServicenowCluster,
    ServicenowClusterNode,
    ServicenowCompany,
    ServicenowComputer,
    ServicenowComputerRoom,
    ServicenowDataCenter,
    ServicenowDatabase,
    ServicenowGroup,
    ServicenowInterface,
    ServicenowIpAddress,
    ServicenowIpNetwork,
    ServicenowLocation,
    ServicenowMassStorageDevice,
    ServicenowNetworkDevice,
    ServicenowPrinter,
    ServicenowProductModel,
    ServicenowRack,
    ServicenowRelationship,
    ServicenowRouterInterface,
    ServicenowServer,
    ServicenowService,
    ServicenowServiceOffering,
    ServicenowStorageDevice,
    ServicenowSwitchPort,
    ServicenowUps,
    ServicenowUser,
    ServicenowVirtualMachine,
)

# Load adapter class dynamically at runtime

_AdapterBaseClass = PluginLoader().resolve("servicenow")


# -------------------------------------------------------
# AUTO-GENERATED FILE, DO NOT MODIFY
#  This file has been generated with the command `infrahub-sync generate`
#  All modifications will be lost the next time you reexecute this command
# -------------------------------------------------------
class ServicenowSync(_AdapterBaseClass):
    ServicenowCompany = ServicenowCompany
    ServicenowUser = ServicenowUser
    ServicenowGroup = ServicenowGroup
    ServicenowLocation = ServicenowLocation
    ServicenowProductModel = ServicenowProductModel
    ServicenowDataCenter = ServicenowDataCenter
    ServicenowComputerRoom = ServicenowComputerRoom
    ServicenowRack = ServicenowRack
    ServicenowNetworkDevice = ServicenowNetworkDevice
    ServicenowServer = ServicenowServer
    ServicenowComputer = ServicenowComputer
    ServicenowStorageDevice = ServicenowStorageDevice
    ServicenowMassStorageDevice = ServicenowMassStorageDevice
    ServicenowUps = ServicenowUps
    ServicenowPrinter = ServicenowPrinter
    ServicenowVirtualMachine = ServicenowVirtualMachine
    ServicenowCluster = ServicenowCluster
    ServicenowClusterNode = ServicenowClusterNode
    ServicenowDatabase = ServicenowDatabase
    ServicenowApplication = ServicenowApplication
    ServicenowInterface = ServicenowInterface
    ServicenowSwitchPort = ServicenowSwitchPort
    ServicenowRouterInterface = ServicenowRouterInterface
    ServicenowIpNetwork = ServicenowIpNetwork
    ServicenowIpAddress = ServicenowIpAddress
    ServicenowService = ServicenowService
    ServicenowBusinessService = ServicenowBusinessService
    ServicenowApplicationService = ServicenowApplicationService
    ServicenowServiceOffering = ServicenowServiceOffering
    ServicenowBusinessApplication = ServicenowBusinessApplication
    ServicenowRelationship = ServicenowRelationship
