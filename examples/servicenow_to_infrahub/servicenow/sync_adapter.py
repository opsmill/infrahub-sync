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
    ServicenowApplicationService = ServicenowApplicationService
    ServicenowBusinessApplication = ServicenowBusinessApplication
    ServicenowBusinessService = ServicenowBusinessService
    ServicenowCompany = ServicenowCompany
    ServicenowGroup = ServicenowGroup
    ServicenowInterface = ServicenowInterface
    ServicenowIpAddress = ServicenowIpAddress
    ServicenowIpNetwork = ServicenowIpNetwork
    ServicenowLocation = ServicenowLocation
    ServicenowNetworkDevice = ServicenowNetworkDevice
    ServicenowProductModel = ServicenowProductModel
    ServicenowRelationship = ServicenowRelationship
    ServicenowServer = ServicenowServer
    ServicenowServiceOffering = ServicenowServiceOffering
    ServicenowUser = ServicenowUser
