"""The install of the listed adapter versions by a start of the Sync API (spec 031, FR-031, FR-032, FR-057, FR-097).

The list of maintained adapters of the Sync package (``maintained_adapters.json``, T272) names, for
each adapter that OpsMill maintains, the version that this Sync release installs. At each start, and
every :data:`~infrahub_sync.product_store.pending_installs.PENDING_RETRY_SECONDS` while an install is
pending, :func:`converge_listed_adapters` installs a listed version in two cases:

- ``install`` (bootstrap, FR-031): the Infrahub adapter has no active version. Bootstrap installs only
  the Infrahub adapter (decision of T266). While its name is reserved (``SYNC_ADAPTER_NAMES``), a
  listed ``infrahub`` is skipped with a warning and records no pending install, until the cut-over
  (T283);
- ``migration`` (FR-032): the active version was installed from the listed repository and directory,
  and ``version_causes`` gives a cause for it under this Sync release. An active version from another
  repository or directory, a fork included, and an active version that can run are never changed.

Before an install, the pass finds the adapter source of the listed repository by its normalized
address, or creates it with the name :data:`OFFICIAL_SOURCE_NAME` (decision of T266). The install is
the install of an administrator, with the reserved actor :data:`BOOTSTRAP_ACTOR`
(``AdapterActions.install_listed``). When it is refused, or cannot reach Git or the package index, the
pass records a pending install with the cause code, writes a warning line, and goes on: a start never
stops on it. The list of this release names no ``infrahub``, so a start installs no adapter in a new
deployment; it only replaces an active version of a listed adapter in the ``migration`` case. An
empty list reads and writes nothing.

The Sync API runs the pass after its start. The pass is not a step of the setup, because the bootstrap
command runs the setup too: the install needs the encryption key of the tokens and the package index
settings, which only the Sync API requires.

The actor is no account: the Sync API refuses a request whose credential resolves to it, and shows
it as :data:`BOOTSTRAP_DISPLAY_NAME`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Protocol

import structlog

from infrahub_sync.adapter_files.declaration import INFRAHUB_ADAPTER_NAME, SYNC_ADAPTER_NAMES
from infrahub_sync.adapter_files.libraries import target_of
from infrahub_sync.product_store.adapter_sources import AdapterSourceExistsError
from infrahub_sync.product_store.pending_installs import PendingInstall, PendingKind

from .maintained_adapters import normalized_address

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import datetime

    from infrahub_sync.adapter_files.libraries import ProvidedLibraries, Target
    from infrahub_sync.product_store import AdapterSource, AdapterVersion, AuditEvent
    from infrahub_sync.product_store.adapter_installs import ActiveVersion

    from .maintained_adapters import MaintainedAdapter

logger = structlog.get_logger(__name__)

# The actor of the actions of a start; never an account. The Sync API refuses a request whose
# credential resolves to it, and shows it as `BOOTSTRAP_DISPLAY_NAME` (data-model.md).
BOOTSTRAP_ACTOR: Final = "sync:bootstrap"
BOOTSTRAP_DISPLAY_NAME: Final = "Sync (start)"
OFFICIAL_SOURCE_NAME: Final = "opsmill"
"""The name of the adapter source that a start creates for the listed repository (decision of T266)."""
START_REASON: Final = "install of the version that the list of maintained adapters of this Sync release names"
_SOURCE_CREATE_OPERATION: Final = "adapter-source-create"
# The cause of a pending install when `opsmill` names an adapter source of another address (T266).
_SOURCE_NAME_TAKEN: Final = "adapter-source-exists"


class ListedInstallError(Exception):
    """An install by a start was refused. ``code`` is the cause code that the pending install records."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"the install of the listed version was refused: {code}")


class StartStore(Protocol):
    """What the pass reads and writes; ``ProductProjection`` provides it."""

    def read_active_version(self, adapter_name: str) -> ActiveVersion | None:
        """Return the active version of an adapter, or ``None``."""
        ...

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> AdapterVersion | None:
        """Return the row of one adapter version in any state, or ``None``."""
        ...

    def list_adapter_sources(self) -> tuple[AdapterSource, ...]:
        """Return every adapter source, by name."""
        ...

    def create_adapter_source(  # pylint: disable=too-many-arguments
        self,
        *,
        name: str,
        address: str,
        token: None,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterSource], AuditEvent] | None = None,
    ) -> AdapterSource:
        """Create an adapter source with no token, and its event."""
        ...

    def read_pending_installs(self) -> tuple[PendingInstall, ...]:
        """Return every pending install, by adapter name."""
        ...

    def record_pending_install(self, pending: PendingInstall) -> None:
        """Record the pending install of one adapter."""
        ...

    def clear_pending_install(self, adapter_name: str) -> None:
        """Remove the pending install of one adapter."""
        ...


class ListedInstaller(Protocol):
    """What installs a listed version; ``AdapterActions`` provides it."""

    def install_listed(self, listed: MaintainedAdapter, adapter_source: AdapterSource, *, reason: str) -> object:
        """Install the listed version from the adapter source, or raise :class:`ListedInstallError`."""
        ...


def _needed(
    store: StartStore, listed: MaintainedAdapter, provided: ProvidedLibraries, target: Target | None
) -> PendingKind | None:
    """Return why the start installs the listed version, or ``None`` when it changes nothing."""
    # Imported here: `adapter_health` imports the client models, which the pass needs only now.
    from .adapter_health import version_causes  # pylint: disable=import-outside-toplevel

    active = store.read_active_version(listed.name)
    if active is None:
        return "install" if listed.name == INFRAHUB_ADAPTER_NAME else None
    version = store.read_adapter_version(listed.name, active.adapter_version)
    if version is None:
        return None
    same_repository = normalized_address(version.adapter_source_address) == normalized_address(listed.repository)
    if not same_repository or version.directory.strip("/") != listed.directory.strip("/"):
        return None
    return "migration" if version_causes(version, provided, target) else None


def _official_source(store: StartStore, listed: MaintainedAdapter, now: datetime) -> AdapterSource:
    """Return the adapter source of the listed repository, found by its normalized address or created.

    Raises:
        ListedInstallError: ``adapter-source-exists`` when no adapter source has the address and the
            name :data:`OFFICIAL_SOURCE_NAME` belongs to an adapter source of another address.
    """
    # Imported here: `events` imports the client models, which the pass needs only now.
    from .events import (  # pylint: disable=import-outside-toplevel
        ADAPTER_SOURCE_CREATED,
        adapter_access_event,
    )

    wanted = normalized_address(listed.repository)
    for source in store.list_adapter_sources():
        if normalized_address(source.address) == wanted:
            return source
    try:
        created = store.create_adapter_source(
            name=OFFICIAL_SOURCE_NAME,
            address=listed.repository,
            token=None,
            actor=BOOTSTRAP_ACTOR,
            now=now,
            event_for=lambda source: adapter_access_event(
                ADAPTER_SOURCE_CREATED,
                actor=BOOTSTRAP_ACTOR,
                operation=_SOURCE_CREATE_OPERATION,
                sources=(source.name,),
                created_at=now,
            ),
        )
    except AdapterSourceExistsError:
        raise ListedInstallError(_SOURCE_NAME_TAKEN) from None
    logger.info("adapter source created at start", adapter_source=created.name, address=created.address)
    return created


def converge_listed_adapters(  # pylint: disable=too-many-arguments
    store: StartStore,
    installer: ListedInstaller,
    listed: Sequence[MaintainedAdapter],
    *,
    provided: ProvidedLibraries,
    machine: str,
    now: Callable[[], datetime],
) -> tuple[PendingInstall, ...]:
    """Install each listed version that the start needs, and return the installs that stay pending.

    Never raises for an adapter: a refusal, an unreachable Git server or package index, or an error of
    the product database is recorded as a pending install when it can be, and written as a warning
    line with its cause code, or the class name of the error, and no text of it. An empty list reads
    and writes nothing.
    """
    if not listed:
        return ()
    try:
        target: Target | None = target_of(provided, machine)
    except ValueError:
        target = None
    try:
        earlier = {row.adapter_name for row in store.read_pending_installs()}
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # a start never stops here
        logger.warning("listed adapter versions not checked at start", error_type=type(error).__name__)
        return ()
    pending: list[PendingInstall] = []
    for entry in listed:
        row = _converge_one(store, installer, entry, provided=provided, target=target, now=now)
        if row is not None:
            pending.append(row)
        elif entry.name in earlier:
            _clear(store, entry.name)
    return tuple(pending)


def _converge_one(  # pylint: disable=too-many-arguments
    store: StartStore,
    installer: ListedInstaller,
    entry: MaintainedAdapter,
    *,
    provided: ProvidedLibraries,
    target: Target | None,
    now: Callable[[], datetime],
) -> PendingInstall | None:
    """Install one listed version when the start needs it. Return the pending install, or ``None``."""
    if entry.name in SYNC_ADAPTER_NAMES:
        # The install of an adapter that is part of Sync is refused with `adapter-name-reserved`, so
        # a pending install would only be refused again every 300 seconds. The cut-over of the
        # Infrahub adapter (T283) removes this guard.
        logger.warning(
            "listed adapter version skipped: its name is reserved for an adapter that is part of Sync",
            adapter=entry.name,
            version=entry.version,
        )
        return None
    kind: PendingKind | None = None
    try:
        kind = _needed(store, entry, provided, target)
        if kind is None:
            return None
        source = _official_source(store, entry, now())
        installer.install_listed(entry, source, reason=START_REASON)
    except ListedInstallError as error:
        cause = error.code
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # a start never stops here
        cause = type(error).__name__
    else:
        logger.info("listed adapter version installed", adapter=entry.name, version=entry.version, kind=kind)
        return None
    row = PendingInstall(
        adapter_name=entry.name,
        kind=kind or "install",
        adapter_version=entry.version,
        tag=entry.tag,
        git_commit=entry.commit,
        cause=cause,
        recorded_at=now(),
    )
    logger.warning(
        "listed adapter version not installed; the Sync API tries again",
        adapter=entry.name,
        version=entry.version,
        kind=row.kind,
        cause=cause,
        next_action="check the cause, or install the listed version with `infrahub-sync adapters install`",
    )
    try:
        store.record_pending_install(row)
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # a start never stops here
        logger.warning("pending install not recorded", adapter=entry.name, error_type=type(error).__name__)
    return row


def _clear(store: StartStore, adapter_name: str) -> None:
    try:
        store.clear_pending_install(adapter_name)
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # a start never stops here
        logger.warning("pending install not removed", adapter=adapter_name, error_type=type(error).__name__)
