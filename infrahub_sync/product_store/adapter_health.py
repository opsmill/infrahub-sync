"""What the health check ``adapters`` reads from the product store (spec 031, FR-034).

``store.py`` holds the read transaction (``adapter_health_summary``). This module holds its result.
The read takes no lock and changes nothing. It reads the tables of the product database only: no
object of the object store and no byte of an adapter file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub_sync.product_store.models import AdapterVersion


@dataclass(frozen=True)
class ActiveAdapterHealth:
    """The facts of one adapter that has an active version.

    ``active`` is the row of its active version, ``versions`` the row of each of its versions in
    any state, and ``configurations`` the number of configurations whose latest version has a
    source that names the adapter. ``not_valid_configurations`` holds the identifier of each
    configuration with a version that the history entry of the active version listed as not
    valid, that was not validated with the active version since then, and that is still the
    latest version of the configuration or a version that a schedule names.
    """

    active: AdapterVersion
    versions: tuple[AdapterVersion, ...]
    configurations: int
    not_valid_configurations: frozenset[str]


@dataclass(frozen=True)
class AdapterHealthSummary:
    """The adapters that have an active version, sorted by name. The Infrahub adapter never has one."""

    adapters: tuple[ActiveAdapterHealth, ...] = ()
