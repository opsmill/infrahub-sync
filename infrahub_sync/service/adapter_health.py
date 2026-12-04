"""The health check ``adapters`` and its report at the start of the Sync API (spec 031, FR-034, FR-034a).

The check reports three facts:

- each active adapter version that cannot run under this Sync release: its declaration does not
  include this Sync version, or it requires a library version that this release does not provide.
  A run of a configuration whose adapter has such an active version is refused before any read;
- each adapter whose kept version that a start added is ordered after its active version: a newer
  maintained version is available (decision E);
- the configurations that are not valid with the active version of their adapter: those that the
  history entry of the active version listed, with no later validation with it.

An administrator repairs the first and the third with an install or an activation; a restart does
not. :func:`adapters_health` builds the check for ``GET /api/health``, which shows only the status
and the counts to a caller without sign-in (decision 5). :func:`log_adapters_at_start` writes the
warning lines of the check when the Sync API starts.

The checks are the ones that a run applies at its start (``adapter_files.loading``): the same
functions on the same stored facts, so the check and the refusal of a run agree. The check reads
the product database only. It reads no object of the object store and loads no adapter code. The
check on the processor type of a worker is left to the run: the Sync API can run on another
processor type than its workers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Protocol

import structlog
from packaging.version import InvalidVersion, Version

from infrahub_sync.adapter_files.libraries import check_stored_libraries, target_of
from infrahub_sync.client.models import (
    AdapterNewerVersionHealthResource,
    AdaptersHealthResource,
    AdapterVersionHealthResource,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from infrahub_sync.adapter_files.libraries import ProvidedLibraries, Target
    from infrahub_sync.product_store import AdapterVersion
    from infrahub_sync.product_store.adapter_health import AdapterHealthSummary

logger = structlog.get_logger(__name__)

REMOVED_CAUSE: Final = "adapter-version-removed"
SYNC_VERSION_CAUSE: Final = "adapter-sync-version-unsupported"
LIBRARY_VERSION_CAUSE: Final = "adapter-library-version"
# The causes that the check on the stored libraries gives, as a run reports them.
_LIBRARY_CAUSES: Final = frozenset({"adapter-library-provided", LIBRARY_VERSION_CAUSE, "adapter-library-missing"})


class AdapterHealthStore(Protocol):
    """What the check reads; ``ProductProjection`` provides it."""

    def adapter_health_summary(self) -> AdapterHealthSummary:
        """Return the facts of FR-034 for every adapter that has an active version."""
        ...


def is_ordered_after(version: str, other: str) -> bool:
    """Return whether ``version`` is ordered after ``other`` as versions are ordered; ``False`` for a text that is not one."""
    try:
        return Version(version) > Version(other)
    except InvalidVersion:
        return False


def newer_image_versions(versions: Iterable[AdapterVersion], active_version: str) -> tuple[str, ...]:
    """Return each kept version that a start added and that is ordered after the active version, lowest first.

    These are the newer maintained versions that the adapter list and the health check name
    (decision E). A version that an administrator installed is not one of them.
    """
    newer = [
        version.adapter_version
        for version in versions
        if version.state == "registered"
        and version.origin == "image"
        and is_ordered_after(version.adapter_version, active_version)
    ]
    return tuple(sorted(newer, key=Version))


def version_causes(version: AdapterVersion, provided: ProvidedLibraries, target: Target | None) -> tuple[str, ...]:
    """Return the causes for which a run of an adapter version is refused under this Sync release.

    ``target`` is ``None`` when the Sync API runs on a processor type that the Sync image is not
    published for: the libraries are then not checked, because no stored requirement can be
    evaluated for it. An adapter version with no cause gives an empty result.
    """
    if version.state != "registered":
        return (REMOVED_CAUSE,)
    causes: list[str] = []
    if not version.supports_sync_version(provided.sync_version):
        causes.append(SYNC_VERSION_CAUSE)
    if target is not None:
        causes.extend(library_causes(version.libraries, provided, target))
    return tuple(causes)


def library_causes(libraries: str, provided: ProvidedLibraries, target: Target) -> tuple[str, ...]:
    """Return the causes that the stored libraries of an adapter version give under this Sync release.

    ``libraries`` is the JSON text that ``adapter_files.libraries.stored_libraries`` wrote for the
    file. The release notes of a Sync release apply the same rule to the files of the released
    adapter versions (decision K), so the notes and the refusal of a run agree.
    """
    try:
        findings = check_stored_libraries(libraries, provided, target)
    except ValueError:
        # The stored libraries cannot be read: a run reports the same cause.
        return (LIBRARY_VERSION_CAUSE,)
    codes = [finding.code if finding.code in _LIBRARY_CAUSES else LIBRARY_VERSION_CAUSE for finding in findings]
    return tuple(dict.fromkeys(codes))


def adapters_health(store: AdapterHealthStore, *, provided: ProvidedLibraries, machine: str) -> AdaptersHealthResource:
    """Return the check ``adapters`` for the provided libraries and the processor type of this Sync API.

    The answer holds the counts and the lists; the health route removes the lists for a caller
    without sign-in. ``degraded`` when an active version has a cause of :func:`version_causes`, or
    when a configuration is not valid with the active version of its adapter. The lists are
    sorted by adapter name.
    """
    summary = store.adapter_health_summary()
    try:
        target: Target | None = target_of(provided, machine)
    except ValueError:
        target = None
    versions: list[AdapterVersionHealthResource] = []
    newer: list[AdapterNewerVersionHealthResource] = []
    not_valid: set[str] = set()
    for adapter in summary.adapters:
        active = adapter.active
        causes = version_causes(active, provided, target)
        if causes:
            versions.append(
                AdapterVersionHealthResource(
                    name=active.adapter_name,
                    version=active.adapter_version,
                    causes=list(causes),
                    configurations=adapter.configurations,
                )
            )
        available = newer_image_versions(adapter.versions, active.adapter_version)
        if available:
            newer.append(
                AdapterNewerVersionHealthResource(
                    name=active.adapter_name, active=active.adapter_version, available=available[-1]
                )
            )
        not_valid |= adapter.not_valid_configurations
    return AdaptersHealthResource(
        status="degraded" if versions or not_valid else "ok",
        versions_that_cannot_run=len(versions),
        newer_maintained_versions=len(newer),
        configurations_not_valid=len(not_valid),
        versions=versions,
        newer_versions=newer,
    )


def log_adapters_at_start(store: AdapterHealthStore, *, provided: ProvidedLibraries, machine: str) -> None:
    """Write the warning lines of the check ``adapters`` when the Sync API starts (FR-034).

    One line for each active version that cannot run under this Sync release, with its causes and
    the number of configurations; one line for each adapter with a newer maintained version; and
    one line with the number of configurations that are not valid. Nothing is written when there
    is nothing to report. No line names a configuration.

    The report never stops a start: when the product database cannot be read, one line says so
    with the type of the error, and no text of it.
    """
    try:
        health = adapters_health(store, provided=provided, machine=machine)
    # A report must not stop the start of the Sync API, whatever the store raises. The health
    # check reports the same failure as `unknown` at each request.
    except Exception as error:  # pylint: disable=broad-exception-caught  # noqa: BLE001
        logger.warning("adapter versions not checked at start", error_type=type(error).__name__)
        return
    for version in health.versions or ():
        logger.warning(
            "active adapter version cannot run under this Sync release",
            adapter=version.name,
            version=version.version,
            causes=version.causes,
            configurations=version.configurations,
            sync_version=provided.sync_version,
            next_action=(
                "install another version with `infrahub-sync adapters install`, or make a kept version active "
                "with `infrahub-sync adapters activate`"
            ),
        )
    for item in health.newer_versions or ():
        logger.warning(
            "a newer maintained adapter version is available",
            adapter=item.name,
            version=item.available,
            active_version=item.active,
            next_action="make it active with `infrahub-sync adapters activate`",
        )
    if health.configurations_not_valid:
        logger.warning(
            "configurations are not valid with the active version of their adapter",
            configurations_not_valid=health.configurations_not_valid,
            next_action="register a fixed configuration version with `infrahub-sync configs version`",
        )
