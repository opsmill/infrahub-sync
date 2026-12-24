from __future__ import annotations

from infrahub_sync.plugin_loader import PluginLoader

from .sync_models import (
    ServicenowApplicationService,
    ServicenowBusinessApplication,
    ServicenowBusinessService,
    ServicenowCompany,
    ServicenowGroup,
    ServicenowInterface,
    ServicenowIpAddress,
    ServicenowIpNetwork,
    ServicenowLocation,
    ServicenowNetworkDevice,
    ServicenowProductModel,
    ServicenowRelationship,
    ServicenowServer,
    ServicenowServiceOffering,
    ServicenowUser,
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
    ServicenowNetworkDevice = ServicenowNetworkDevice
    ServicenowServer = ServicenowServer
    ServicenowInterface = ServicenowInterface
    ServicenowIpNetwork = ServicenowIpNetwork
    ServicenowIpAddress = ServicenowIpAddress
    ServicenowBusinessService = ServicenowBusinessService
    ServicenowApplicationService = ServicenowApplicationService
    ServicenowServiceOffering = ServicenowServiceOffering
    ServicenowBusinessApplication = ServicenowBusinessApplication
    ServicenowRelationship = ServicenowRelationship
