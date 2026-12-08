"""The pre-heat of the active adapter versions on a sync worker (spec 031, T254; FR-094, FR-095, FR-102).

Each sync worker installs every active version before a run needs it. The install transaction of the Sync
API sends a PostgreSQL notification on :data:`ADAPTERS_CHANNEL` (T250). The pre-heat keeps one
connection that listens on that channel, in a thread of the worker process:

- it reads every active version from the product store, and installs each one that is not ready, after
  each connection, so a notification sent while it was disconnected is not lost;
- it does the same when a notification arrives; the notification carries the adapter name, and the
  pre-heat trusts nothing in it;
- with no listening connection (a SQLite product store), it reads the active versions at its start only.

The install is the one of a run (:func:`infrahub_sync.adapter_files.loading.preheat_version`): it runs
``uv`` through ``run_in_process_group``, which waits without giving control back. The pre-heat therefore
runs in a thread, outside the event loop of the worker, and the alive file of ``run_with_alive_file`` keeps
its timer.

The pre-heat removes the installed directories of versions that are no longer active and that no running
stage leases, and what a stopped install left; it never removes an active version, whatever its size
(FR-030c, T260). It does so after each pass and every :data:`READINESS_REFRESH_SECONDS` while it waits, so
a directory that a stage leased during a pass is removed once the stage ends.

The pre-heat records the readiness of the worker in ``adapter_worker_readiness`` (T251): after each version
that a pass installs, after each pass, and every :data:`READINESS_REFRESH_SECONDS` while it waits or while an
install runs. One install may run longer than :data:`READINESS_STALE_SECONDS`, so a pass refreshes the row from
a timer thread; the worker and the versions it has ready stay counted. The alive-file loop never writes it. A pre-heat
that fails never stops the worker: the cause code, or the class name of the error, is recorded as the last
error of the worker, and the text of the error is never kept or logged.
"""

from __future__ import annotations

import functools
import socket
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Final, Protocol

import psycopg
import structlog
from psycopg import sql

from infrahub_sync.adapter_files.loading import (
    AdapterDirectoryUnavailableError,
    AdapterLoadError,
    installed_ready,
    preheat_version,
    remove_inactive_versions,
)
from infrahub_sync.adapter_files.worker_download import DownloadError
from infrahub_sync.product_store.adapter_installs import ADAPTERS_CHANNEL
from infrahub_sync.product_store.worker_readiness import (
    READINESS_REFRESH_SECONDS,
    ReadyVersion,
    WorkerReadiness,
)

from .storage import service_database_url, service_product_projection
from .worker_install import adapter_load_settings, with_stored_source_install

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from contextlib import AbstractContextManager

    from infrahub_sync.adapter_files.loading import AdapterLoadSettings
    from infrahub_sync.product_store.adapter_installs import ActiveVersion, InstallSource
    from infrahub_sync.product_store.adapter_sources_stored import StoredSource
    from infrahub_sync.product_store.models import AdapterVersion

__all__ = [
    "ADAPTERS_CHANNEL",
    "READINESS_REFRESH_SECONDS",
    "AdapterPreheat",
    "StartedPreheat",
    "postgresql_listener",
    "start_adapter_preheat",
]

logger = structlog.get_logger(__name__)

RECONNECT_SECONDS: Final = 5.0
"""How long the pre-heat waits before it opens its listening connection again, or builds its store again."""


class PreheatStore(Protocol):
    """What the pre-heat reads and writes; ``ProductProjection`` provides it."""

    def read_active_versions(self) -> tuple[ActiveVersion, ...]:
        """Return the active version of every adapter."""
        ...

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> AdapterVersion | None:
        """Return the row of one version, or ``None``."""
        ...

    def read_adapter_install_source(self, version: AdapterVersion) -> InstallSource:
        """Return the provenance of a version."""
        ...

    def read_stored_source(self, adapter_name: str, adapter_version: str) -> StoredSource | None:
        """Return the stored source of a version, or ``None``."""
        ...

    def record_worker_readiness(self, readiness: WorkerReadiness, *, now: datetime | None = None) -> None:
        """Write the readiness row of this worker."""
        ...


class Notifications(Protocol):
    """An open listening connection."""

    def wait(self, timeout: float) -> tuple[str, ...]:
        """Return the payloads that arrived within ``timeout`` seconds; empty when none arrived.

        Raises any error of the connection; the pre-heat then opens a new one.
        """
        ...


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _error_code(error: BaseException) -> str:
    """Return the cause code of a refusal, or the class name of any other error. Never its text."""
    code = getattr(error, "code", None)
    if isinstance(error, (AdapterLoadError, DownloadError)) or (isinstance(code, str) and code.startswith("adapter-")):
        return str(code)
    return type(error).__name__


class AdapterPreheat:  # pylint: disable=too-many-instance-attributes
    """The pre-heat of one worker process. :meth:`start` runs it in a daemon thread until :meth:`stop`."""

    def __init__(  # pylint: disable=too-many-arguments
        self,
        store: PreheatStore,
        settings: AdapterLoadSettings,
        *,
        host_name: str,
        started_at: datetime,
        listen: Callable[[], AbstractContextManager[Notifications]] | None = None,
        refresh_seconds: float = READINESS_REFRESH_SECONDS,
        reconnect_seconds: float = RECONNECT_SECONDS,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._store = store
        self._settings = settings
        self._host_name = host_name
        self._started_at = started_at
        self._listen = listen
        self._refresh_seconds = refresh_seconds
        self._reconnect_seconds = reconnect_seconds
        self._clock = clock
        self._stop = threading.Event()
        self._recording = threading.Lock()
        self._thread: threading.Thread | None = None
        self._ready: tuple[ReadyVersion, ...] = ()
        self._error: tuple[str, str, str, datetime] | None = None
        self.passes = 0
        """The number of pre-heat passes that ended, with or without an error."""

    @property
    def alive(self) -> bool:
        """Whether the thread of the pre-heat runs."""
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start the pre-heat in a daemon thread, which never stops the process when it ends."""
        self._thread = threading.Thread(target=self.run, name="adapter-preheat", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Ask the thread to stop, and wait for it at most ``timeout`` seconds.

        An install that runs goes on until it ends; the daemon thread does not keep the process.
        """
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def run(self) -> None:
        """Pre-heat until :meth:`stop`. Never raises: every error is recorded or logged by its class."""
        if self._listen is None:
            self._guarded(self.run_pass)
            while not self._stop.wait(self._refresh_seconds):
                self._guarded(self.refresh)
            return
        while not self._stop.is_set():
            try:
                self._listening(self._listen)
            except Exception as error:  # noqa: BLE001 # pylint: disable=broad-exception-caught
                # A lost connection, or a store that cannot be read: connect again and read everything.
                logger.warning("adapter pre-heat connection lost", error_type=type(error).__name__)
                self._stop.wait(self._reconnect_seconds)

    def _listening(self, listen: Callable[[], AbstractContextManager[Notifications]]) -> None:
        with listen() as notifications:
            # After `LISTEN`: a notification sent from now on waits on the connection.
            self.run_pass()
            while not self._stop.is_set():
                if notifications.wait(self._refresh_seconds):
                    self.run_pass()
                else:
                    self.refresh()

    def _guarded(self, action: Callable[[], None]) -> None:
        try:
            action()
        except Exception as error:  # noqa: BLE001 # pylint: disable=broad-exception-caught
            logger.warning("adapter pre-heat failed", error_type=type(error).__name__)

    def run_pass(self) -> None:
        """Read every active version, install each one that is not ready, remove the others, and record the readiness.

        An error of one version is recorded as the last error, and the pass goes on with the other
        versions. A pass with no error clears the last error. An error of the store is raised.
        """
        error: tuple[str, str, str, datetime] | None = None
        try:
            with self._refreshed_while_installing():
                for active in self._store.read_active_versions():
                    version = self._store.read_adapter_version(active.adapter_name, active.adapter_version)
                    if version is None or version.state != "registered":
                        continue
                    try:
                        installed = preheat_version(self._store, version, self._settings)
                    except AdapterDirectoryUnavailableError:
                        continue
                    except Exception as failure:  # noqa: BLE001 # pylint: disable=broad-exception-caught
                        code = _error_code(failure)
                        error = (code, version.adapter_name, version.adapter_version, self._clock())
                        logger.warning(
                            "adapter version not pre-heated",
                            adapter=version.adapter_name,
                            version=version.adapter_version,
                            cause=code,
                        )
                        continue
                    if installed:
                        logger.info(
                            "adapter version pre-heated", adapter=version.adapter_name, version=version.adapter_version
                        )
                        # The version counts as ready at once, before the next install of the pass.
                        self._record()
            self._error = error
            self._remove_inactive()
            self._record()
        finally:
            self.passes += 1

    @contextmanager
    def _refreshed_while_installing(self) -> Iterator[None]:
        """Record the readiness every ``refresh_seconds`` from a timer thread while the block runs.

        One install may run up to ``FETCH_TIME_LIMIT_SECONDS``, longer than :data:`READINESS_STALE_SECONDS`:
        without these writes the row of the worker would be removed and ignored during the install.
        An error of the store is logged by its class name, and the timer goes on.
        """
        done = threading.Event()

        def keep_fresh() -> None:
            while not done.wait(self._refresh_seconds):
                self._guarded(self._record)

        timer = threading.Thread(target=keep_fresh, name="adapter-preheat-readiness", daemon=True)
        timer.start()
        try:
            yield
        finally:
            done.set()
            timer.join()

    def refresh(self) -> None:
        """Remove the versions that are no longer active and that no stage leases, and record the readiness.

        Installs nothing: an active version that is not ready is installed by the next pass, or by a run.
        An error of the store is raised.
        """
        self._remove_inactive()
        self._record()

    def _remove_inactive(self) -> None:
        """Remove every installed version that is not active now and that no stage leases (FR-030c).

        The active versions are read again here, after the installs of a pass. A disk error is logged by
        its class name, and the readiness is still recorded.
        """
        if self._settings.unpack_directory is None:
            return
        active = {(item.adapter_name, item.adapter_version) for item in self._store.read_active_versions()}
        try:
            remove_inactive_versions(self._settings, active)
        except OSError as error:
            logger.warning("inactive adapter versions not removed", error_type=type(error).__name__)

    def _ready_versions(self) -> tuple[ReadyVersion, ...]:
        ready: list[ReadyVersion] = []
        for active in self._store.read_active_versions():
            version = self._store.read_adapter_version(active.adapter_name, active.adapter_version)
            if version is None:
                continue
            if installed_ready(self._settings, version.adapter_name, version.adapter_version, version.sha256):
                ready.append(ReadyVersion(version.adapter_name, version.adapter_version, version.sha256))
        return tuple(ready)

    def _record(self) -> None:
        """Write the readiness row of this worker: the active versions it has ready, and the last error.

        A pass and its timer thread both write the row; one write runs at a time.
        """
        with self._recording:
            self._write_readiness()

    def _write_readiness(self) -> None:
        now = self._clock()
        ready = self._ready_versions()
        error = self._error
        if error is not None and any((item.name, item.version) == (error[1], error[2]) for item in ready):
            # A run installed the version since: the error no longer holds on this worker.
            self._error = error = None
        self._store.record_worker_readiness(
            WorkerReadiness(
                host_name=self._host_name,
                started_at=self._started_at,
                role="sync-worker",
                ready_versions=ready,
                last_error_code=None if error is None else error[0],
                last_error_adapter=None if error is None else error[1],
                last_error_version=None if error is None else error[2],
                last_error_at=None if error is None else error[3],
                refreshed_at=now,
            ),
            now=now,
        )


class _PsycopgNotifications:
    """The listening connection of PostgreSQL."""

    def __init__(self, connection: Any) -> None:
        self._connection = connection

    def wait(self, timeout: float) -> tuple[str, ...]:
        """Return the payload of the first notification within ``timeout`` seconds, with those that came with it."""
        return tuple(item.payload for item in self._connection.notifies(timeout=timeout, stop_after=1))


@contextmanager
def postgresql_listener(database_url: str) -> Iterator[Notifications]:
    """Open one connection that listens on :data:`ADAPTERS_CHANNEL`, and close it on the way out.

    The connection is in autocommit, so ``LISTEN`` takes effect at once and no transaction stays open.
    """
    connection = psycopg.connect(database_url, autocommit=True)
    try:
        connection.execute(sql.SQL("LISTEN {}").format(sql.Identifier(ADAPTERS_CHANNEL)))
        yield _PsycopgNotifications(connection)
    finally:
        connection.close()


class StartedPreheat(Protocol):
    """What :func:`start_adapter_preheat` returns to the worker."""

    def stop(self) -> None:
        """Stop the pre-heat."""
        ...


class _NoPreheat:
    def stop(self) -> None:
        return None


class _StoreBuilder:
    """The pre-heat of a worker whose store is built in the thread, again after each failure."""

    def __init__(self, environ: Mapping[str, str], started_at: datetime) -> None:
        self._environ = environ
        self._started_at = started_at
        self._stop = threading.Event()
        self._pre_heat: AdapterPreheat | None = None
        self._thread = threading.Thread(target=self._run, name="adapter-preheat", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._pre_heat is not None:
            self._pre_heat.stop()
        self._thread.join(5.0)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                store = service_product_projection(environ=self._environ)
                settings = with_stored_source_install(adapter_load_settings())
                address = service_database_url(self._environ)
            except Exception as error:  # noqa: BLE001 # pylint: disable=broad-exception-caught
                logger.warning("adapter pre-heat not started", error_type=type(error).__name__)
                self._stop.wait(RECONNECT_SECONDS)
                continue
            self._pre_heat = AdapterPreheat(
                store,
                settings,
                host_name=socket.gethostname(),
                started_at=self._started_at,
                listen=functools.partial(postgresql_listener, address),
            )
            if not self._stop.is_set():
                self._pre_heat.run()
            return


def start_adapter_preheat(environ: Mapping[str, str]) -> StartedPreheat:
    """Start the pre-heat of this sync worker in a daemon thread, beside the alive file (FR-094).

    The worker reads the PostgreSQL product store of the Sync service. Nothing that the pre-heat
    raises stops the worker: a store that cannot be built is built again after
    :data:`RECONNECT_SECONDS`.
    """
    try:
        started = _StoreBuilder(environ, _utc_now())
        started.start()
    except RuntimeError as error:
        logger.warning("adapter pre-heat not started", error_type=type(error).__name__)
        return _NoPreheat()
    return started
