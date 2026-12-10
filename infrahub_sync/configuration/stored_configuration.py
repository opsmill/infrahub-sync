"""Reading the declared content of a stored configuration version (spec 027, FR-021).

New input goes through :func:`~infrahub_sync.configuration.models.parse_sync_configuration`.
Content read from the product store goes through :func:`parse_stored_sync_configuration`,
which accepts what the build before the removal of the credential format wrote into every
version: an empty ``credentials`` block.
"""

from __future__ import annotations

from hashlib import sha256
from typing import NamedTuple

from infrahub_sync.plan.canonical import canonical_json_bytes

from .models import SyncConfiguration, parse_sync_configuration
from .removed_credential_format import with_empty_credentials_block, without_empty_credentials_block


class StoredSyncConfiguration(NamedTuple):
    """A sync configuration read from a stored configuration version, and the checksum of the content as stored."""

    sync_configuration: SyncConfiguration
    checksum: str
    """The digest of the stored content. Compare this, not ``sync_configuration.checksum()``, with the stored checksum."""


def parse_stored_sync_configuration(value: object) -> StoredSyncConfiguration:
    """Parse the declared content of a stored configuration version.

    Use this for content read from the product store, and :func:`parse_sync_configuration`
    for new input. The build before the removal of the credential format wrote an empty
    ``credentials`` block into every version, and the stored checksum of such a version digests
    that block. This function ignores the empty block and returns the checksum of the content
    with it, so the version keeps the checksum that its runs and its saved plans
    hold. For any other content the checksum is ``sync_configuration.checksum()``.

    Raises:
        RemovedCredentialFormatError: the content holds a ``credentials`` block that is not
            empty, or a ``$credential`` reference.
        SyncConfigurationParseError: the content is not a sync configuration.
    """
    content, held_empty_block = without_empty_credentials_block(value)
    sync_configuration = parse_sync_configuration(content)
    if not held_empty_block:
        return StoredSyncConfiguration(sync_configuration, sync_configuration.checksum())
    stored_content = with_empty_credentials_block(sync_configuration.declared_content())
    checksum = sha256(canonical_json_bytes(stored_content, kind="sync configuration")).hexdigest()
    return StoredSyncConfiguration(sync_configuration, checksum)
