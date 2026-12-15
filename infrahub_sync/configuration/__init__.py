"""Public declared-configuration contracts for Infrahub Sync v3."""

from .capabilities import (
    PACKAGED_DECLARATIONS,
    AdapterConfigurationCapabilities,
    AdapterRole,
    ConfigurationValidator,
    DeclarationSource,
    PackagedDeclarationSource,
    UnknownAdapterCapabilitiesError,
    WriteOperation,
    get_adapter_capabilities,
)
from .credentials import (
    CredentialConfigurationError,
)
from .models import (
    RemovedCredentialFormatError,
    SyncConfiguration,
    SyncConfigurationMetadata,
    SyncConfigurationParseError,
    ValidationFinding,
    parse_sync_configuration,
    sort_findings,
)
from .stored_configuration import StoredSyncConfiguration, parse_stored_sync_configuration
from .validation import collect_findings, validate_configuration_credentials

__all__ = [
    "PACKAGED_DECLARATIONS",
    "AdapterConfigurationCapabilities",
    "AdapterRole",
    "ConfigurationValidator",
    "CredentialConfigurationError",
    "DeclarationSource",
    "PackagedDeclarationSource",
    "RemovedCredentialFormatError",
    "StoredSyncConfiguration",
    "SyncConfiguration",
    "SyncConfigurationMetadata",
    "SyncConfigurationParseError",
    "UnknownAdapterCapabilitiesError",
    "ValidationFinding",
    "WriteOperation",
    "collect_findings",
    "get_adapter_capabilities",
    "parse_stored_sync_configuration",
    "parse_sync_configuration",
    "sort_findings",
    "validate_configuration_credentials",
]
