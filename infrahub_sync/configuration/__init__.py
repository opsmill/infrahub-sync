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
    ConfigurationPackage,
    ConfigurationPackageMetadata,
    ConfigurationPackageParseError,
    RemovedCredentialFormatError,
    ValidationFinding,
    parse_configuration_package,
    sort_findings,
)
from .stored_package import StoredConfigurationPackage, parse_stored_configuration_package
from .validation import collect_findings, validate_package_credentials

__all__ = [
    "PACKAGED_DECLARATIONS",
    "AdapterConfigurationCapabilities",
    "AdapterRole",
    "ConfigurationPackage",
    "ConfigurationPackageMetadata",
    "ConfigurationPackageParseError",
    "ConfigurationValidator",
    "CredentialConfigurationError",
    "DeclarationSource",
    "PackagedDeclarationSource",
    "RemovedCredentialFormatError",
    "StoredConfigurationPackage",
    "UnknownAdapterCapabilitiesError",
    "ValidationFinding",
    "WriteOperation",
    "collect_findings",
    "get_adapter_capabilities",
    "parse_configuration_package",
    "parse_stored_configuration_package",
    "sort_findings",
    "validate_package_credentials",
]
