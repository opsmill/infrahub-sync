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
    ServicenowApplication = ServicenowApplication
    ServicenowApplicationService = ServicenowApplicationService
    ServicenowBusinessApplication = ServicenowBusinessApplication
    ServicenowBusinessService = ServicenowBusinessService
    ServicenowCluster = ServicenowCluster
    ServicenowClusterNode = ServicenowClusterNode
    ServicenowCompany = ServicenowCompany
    ServicenowComputer = ServicenowComputer
    ServicenowComputerRoom = ServicenowComputerRoom
    ServicenowDataCenter = ServicenowDataCenter
    ServicenowDatabase = ServicenowDatabase
    ServicenowGroup = ServicenowGroup
    ServicenowInterface = ServicenowInterface
    ServicenowIpAddress = ServicenowIpAddress
    ServicenowIpNetwork = ServicenowIpNetwork
    ServicenowLocation = ServicenowLocation
    ServicenowMassStorageDevice = ServicenowMassStorageDevice
    ServicenowNetworkDevice = ServicenowNetworkDevice
    ServicenowPrinter = ServicenowPrinter
    ServicenowProductModel = ServicenowProductModel
    ServicenowRack = ServicenowRack
    ServicenowRelationship = ServicenowRelationship
    ServicenowRouterInterface = ServicenowRouterInterface
    ServicenowServer = ServicenowServer
    ServicenowService = ServicenowService
    ServicenowServiceOffering = ServicenowServiceOffering
    ServicenowStorageDevice = ServicenowStorageDevice
    ServicenowSwitchPort = ServicenowSwitchPort
    ServicenowUps = ServicenowUps
    ServicenowUser = ServicenowUser
    ServicenowVirtualMachine = ServicenowVirtualMachine
