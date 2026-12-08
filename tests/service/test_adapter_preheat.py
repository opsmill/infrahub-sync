"""The pre-heat of the active adapter versions on a sync worker, and its readiness record (spec 031, T253).

Each sync worker installs every active version before a run needs it (FR-094). The install transaction
sends a PostgreSQL notification on the channel ``infrahub_sync_adapters`` (T250), and the pre-heat of each
worker listens on one connection. It reads every active version at its start and after each reconnection;
with SQLite, at its start only. A pre-heat that fails never stops the worker and is recorded as its last
error. Each worker records the versions it has ready in ``adapter_worker_readiness`` (T251, FR-095).

The listening connection of PostgreSQL is replaced here by :class:`FakeListener`; the opt-in test
``tests/integration/test_adapter_preheat_postgresql.py`` runs the real one.
"""

from __future__ import annotations

import asyncio
import os
import queue
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.adapter_files import unpacked_copies
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, ArchiveLimits
from infrahub_sync.adapter_files.loading import AdapterLoadSettings, load_registered_adapter, release_loaded_adapters
from infrahub_sync.adapter_files.worker_download import DownloadError
from infrahub_sync.configuration import ConfigurationPackage, parse_stored_configuration_package
from infrahub_sync.product_store import ProductProjection, ProductRun
from infrahub_sync.product_store.adapter_installs import ActiveVersion
from infrahub_sync.product_store.store import FileArtifactStore, PostgreSQLRunStore, SQLiteRunStore
from infrahub_sync.product_store.worker_readiness import (
    READINESS_STALE_SECONDS,
    ReadyVersion,
    WorkerReadiness,
)
from infrahub_sync.service import adapter_preheat, worker
from infrahub_sync.service.adapter_preheat import ADAPTERS_CHANNEL, AdapterPreheat
from infrahub_sync.service.worker_alive import ALIVE_FILE_NAME
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    SAMPLE_GIT_SOURCE,
    install_adapter_file,
    recover_sample_directory,
    sample_package_data,
)
from tests.product_store.test_contract import _ConnectionAdapter

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from infrahub_sync.product_store import AdapterVersion
    from infrahub_sync.product_store.adapter_installs import InstallSource
    from infrahub_sync.product_store.adapter_sources_stored import StoredSource

HOST = "sync-worker-1"
STARTED = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
_LONG_AGO = datetime(2000, 1, 1, tzinfo=timezone.utc)


def _eventually(condition: Callable[[], bool], timeout: float = 10.0) -> None:
    """Wait until ``condition`` holds, or fail after ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail("the condition did not hold in time")
        time.sleep(0.01)


class FakeListener:
    """Stands for the ``LISTEN`` connection: each item of ``queue`` is a notification or an error."""

    def __init__(self) -> None:
        self.queue: queue.Queue[str | BaseException] = queue.Queue()
        self.connections = 0

    @contextmanager
    def __call__(self) -> Iterator[FakeListener]:
        self.connections += 1
        yield self

    def wait(self, timeout: float) -> tuple[str, ...]:
        try:
            item = self.queue.get(timeout=timeout)
        except queue.Empty:
            return ()
        if isinstance(item, BaseException):
            raise item
        return (item,)


class PreheatSite:
    """One SQLite product store, the unpack directory of one worker, and its pre-heat."""

    def __init__(self, root: Path, files: dict[str, Path]) -> None:
        self.root = root
        self.files = files
        self.projection = ProductProjection(
            SQLiteRunStore(root / "records.sqlite3"), FileArtifactStore(root / "objects")
        )
        self.unpack = root / "unpack"
        self.installed: list[str] = []

    def install(self, version: str) -> AdapterVersion:
        """Install a version of the test adapter as an administrator does: it becomes active."""
        action = install_adapter_file(self.projection, self.files[version])
        assert action.version is not None
        return action.version

    def recover(self, version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        self.installed.append(version.adapter_version)
        return recover_sample_directory(version, stored, work)

    def settings(self, install: Callable[..., Path] | None = None) -> AdapterLoadSettings:
        return AdapterLoadSettings(cache_directory=None, unpack_directory=self.unpack, install=install or self.recover)

    def pre_heat(
        self,
        *,
        install: Callable[..., Path] | None = None,
        listen: Callable[[], Any] | None = None,
        refresh_seconds: float = 60,
    ) -> AdapterPreheat:
        return AdapterPreheat(
            self.projection,
            self.settings(install),
            host_name=HOST,
            started_at=STARTED,
            listen=listen,
            refresh_seconds=refresh_seconds,
            reconnect_seconds=0.01,
        )

    def directory(self, version: AdapterVersion) -> Path:
        return self.unpack / "installed" / SAMPLE / version.adapter_version / version.sha256

    def readiness(self) -> tuple[WorkerReadiness, ...]:
        return self.projection.read_worker_readiness(fresh_after=_LONG_AGO)


@pytest.fixture
def site(tmp_path: Path, sample_adapter_files: dict[str, Path]) -> PreheatSite:
    return PreheatSite(tmp_path.resolve(), sample_adapter_files)


@contextmanager
def _running(pre_heat: AdapterPreheat) -> Iterator[AdapterPreheat]:
    pre_heat.start()
    try:
        yield pre_heat
    finally:
        pre_heat.stop()


# --- The pre-heat -------------------------------------------------------------------------------


def test_the_worker_installs_every_active_version_at_its_start_and_keeps_no_lease(site: PreheatSite) -> None:
    version = site.install("1.0.0")

    site.pre_heat().run_pass()

    directory = site.directory(version)
    assert directory.is_dir()
    assert directory.with_name(f"{version.sha256}.manifest.json").is_file()
    # The pre-heat holds no lease, so a later install again or an eviction is not blocked (T230, step 29).
    use = directory.with_name(f"{version.sha256}{unpacked_copies.USE_SUFFIX}")
    descriptor = os.open(use, os.O_RDWR)
    try:
        assert unpacked_copies.try_exclusive(descriptor)
    finally:
        os.close(descriptor)
    (row,) = site.readiness()
    assert (row.host_name, row.started_at, row.role) == (HOST, STARTED, "sync-worker")
    assert row.ready_versions == (ReadyVersion(SAMPLE, "1.0.0", version.sha256),)
    assert row.last_error_code is None


def test_a_version_that_is_ready_is_not_installed_again(site: PreheatSite) -> None:
    site.install("1.0.0")
    pre_heat = site.pre_heat()

    pre_heat.run_pass()
    pre_heat.run_pass()

    assert site.installed == ["1.0.0"]


def test_a_notification_starts_a_pre_heat_of_the_new_active_version(site: PreheatSite) -> None:
    site.install("1.0.0")
    listener = FakeListener()
    pre_heat = site.pre_heat(listen=listener)

    with _running(pre_heat):
        _eventually(lambda: pre_heat.passes == 1)
        newer = site.install("1.1.0")
        listener.queue.put(SAMPLE)
        _eventually(lambda: pre_heat.passes == 2)

    assert site.directory(newer).is_dir()
    assert listener.connections == 1
    (row,) = site.readiness()
    assert row.ready_versions == (ReadyVersion(SAMPLE, "1.1.0", newer.sha256),)


def test_a_reconnection_reads_every_active_version_again(site: PreheatSite) -> None:
    """A notification sent while the worker was disconnected is not lost (FR-094, SC-020)."""
    site.install("1.0.0")
    listener = FakeListener()
    pre_heat = site.pre_heat(listen=listener)

    with _running(pre_heat):
        _eventually(lambda: pre_heat.passes == 1)
        newer = site.install("1.1.0")
        # The connection is lost before the notification of the install reaches the worker.
        listener.queue.put(ConnectionError("the connection was lost"))
        _eventually(lambda: pre_heat.passes == 2)

    assert listener.connections == 2
    assert site.directory(newer).is_dir()


def test_with_sqlite_the_worker_reads_the_active_versions_at_its_start_only(site: PreheatSite) -> None:
    site.install("1.0.0")
    pre_heat = site.pre_heat(refresh_seconds=0.01)

    with _running(pre_heat):
        _eventually(lambda: pre_heat.passes == 1)
        newer = site.install("1.1.0")
        first = site.readiness()[0].refreshed_at
        # The row is written again on the timer, but the active versions are not read again.
        _eventually(lambda: site.readiness()[0].refreshed_at > first)

    assert pre_heat.passes == 1
    assert not site.directory(newer).exists()


def test_a_failed_pre_heat_does_not_stop_the_worker_and_is_recorded_as_its_last_error(site: PreheatSite) -> None:
    site.install("1.0.0")
    failures = [DownloadError("adapter-package-index-unavailable", "the package index does not answer")]

    def install(version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        if failures:
            raise failures.pop()
        return site.recover(version, stored, work)

    listener = FakeListener()
    pre_heat = site.pre_heat(install=install, listen=listener)

    with _running(pre_heat):
        _eventually(lambda: pre_heat.passes == 1)
        (row,) = site.readiness()
        assert (row.last_error_code, row.last_error_adapter, row.last_error_version) == (
            "adapter-package-index-unavailable",
            SAMPLE,
            "1.0.0",
        )
        assert row.ready_versions == ()
        assert pre_heat.alive
        listener.queue.put(SAMPLE)
        _eventually(lambda: pre_heat.passes == 2)

    # A pass with no error clears the last error.
    (row,) = site.readiness()
    assert row.last_error_code is None
    assert [ready.version for ready in row.ready_versions] == ["1.0.0"]


def test_the_error_of_a_version_that_a_run_installed_since_is_cleared_at_the_next_refresh(site: PreheatSite) -> None:
    site.install("1.0.0")

    def refuse(version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        del version, stored, work
        code, msg = "adapter-package-index-unavailable", "the package index does not answer"
        raise DownloadError(code, msg)

    failing = site.pre_heat(install=refuse)
    failing.run_pass()
    assert site.readiness()[0].last_error_code == "adapter-package-index-unavailable"
    # A run installs the version itself; the next refresh of the row finds it ready.
    site.pre_heat().run_pass()
    failing._record()

    (row,) = site.readiness()
    assert row.last_error_code is None
    assert [ready.version for ready in row.ready_versions] == ["1.0.0"]


def test_an_error_that_is_not_a_refusal_is_recorded_by_its_class_name_only(site: PreheatSite) -> None:
    site.install("1.0.0")

    def install(version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        del version, stored, work
        msg = "postgresql://user:secret@db/sync"
        raise RuntimeError(msg)

    site.pre_heat(install=install).run_pass()

    (row,) = site.readiness()
    assert row.last_error_code == "RuntimeError"
    assert "secret" not in repr(row)


def test_a_store_that_cannot_be_read_does_not_stop_the_pre_heat(site: PreheatSite) -> None:
    class Broken:
        def __getattr__(self, name: str) -> Any:  # noqa: ANN401
            raise sqlite3.OperationalError(name)

    pre_heat = AdapterPreheat(
        Broken(),  # ty: ignore[invalid-argument-type]
        site.settings(),
        host_name=HOST,
        started_at=STARTED,
        listen=FakeListener(),
        reconnect_seconds=0.01,
    )

    with _running(pre_heat):
        time.sleep(0.1)
        assert pre_heat.alive


def test_the_pre_heat_runs_outside_the_event_loop_and_the_alive_file_keeps_its_timer(
    site: PreheatSite, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An install waits without giving control back (`run_in_process_group`); the event loop never waits for it."""
    site.install("1.0.0")
    release = threading.Event()
    started = threading.Event()

    def install(version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        started.set()
        release.wait(10)
        return site.recover(version, stored, work)

    monkeypatch.setenv("TMPDIR", str(tmp_path))
    alive = tmp_path / ALIVE_FILE_NAME
    pre_heat = site.pre_heat(install=install, listen=FakeListener())
    seen: list[bool] = []

    async def start() -> None:
        await asyncio.sleep(0.1)
        seen.append(alive.exists())

    with _running(pre_heat):
        assert started.wait(10)
        began = time.monotonic()
        asyncio.run(worker.run_with_alive_file(start, 10))
        elapsed = time.monotonic() - began
        release.set()
        _eventually(lambda: pre_heat.passes == 1)

    assert seen == [True]
    assert elapsed < 5


def test_the_worker_starts_the_pre_heat_beside_the_alive_file_and_stops_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(worker, "install_custom_ca_bundle", lambda: None)
    monkeypatch.setattr(worker, "_heartbeat_interval_seconds", lambda: 10)
    events: list[str] = []

    class Started:
        def stop(self) -> None:  # noqa: PLR6301 - the method of the stand-in
            events.append("pre-heat stopped")

    def start_pre_heat(environ: object) -> Started:
        del environ
        events.append("pre-heat started")
        return Started()

    class Worker:
        def __init__(self, **_arguments: object) -> None:
            pass

        async def start(self) -> None:  # noqa: PLR6301 - the method of the stand-in
            events.append("worker ran")

    monkeypatch.setattr(worker, "start_adapter_preheat", start_pre_heat)
    monkeypatch.setattr(worker, "ServiceProcessWorker", Worker)

    assert worker.main(["--pool", "team-pool"], start_check=lambda _pool: None) == 0
    assert events == ["pre-heat started", "worker ran", "pre-heat stopped"]


def test_a_run_whose_version_is_not_ready_installs_it_itself(site: PreheatSite) -> None:
    """The pre-heat failed, so the version is not ready: the run installs it (FR-094)."""
    site.install("1.0.0")

    def refuse(version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        del version, stored, work
        code, msg = "adapter-package-index-unavailable", "the package index does not answer"
        raise DownloadError(code, msg)

    site.pre_heat(install=refuse).run_pass()
    configuration = site.projection.create_configuration(
        ConfigurationPackage.model_validate(sample_package_data()), registered_by=ADMIN
    )
    site.projection.create_run(
        ProductRun(
            run_id="run-preheat-001",
            operation="plan",
            configuration_reference="sha256:configuration",
            actor=ADMIN,
            started_at=STARTED,
            phase="submitted",
        )
    )
    try:
        loaded = load_registered_adapter(
            site.projection,
            run_id="run-preheat-001",
            config_id=configuration.config_id,
            registry_version=configuration.registry_version,
            package=parse_stored_configuration_package(configuration.declared_content).package,
            scratch=site.root,
            settings=site.settings(),
        )
        assert loaded is not None
        assert loaded.directory.parent.parent.parent == site.unpack / "installed"
    finally:
        release_loaded_adapters()
    assert site.installed == ["1.0.0"]


def test_the_pre_heat_of_a_worker_with_no_unpack_directory_installs_nothing(site: PreheatSite) -> None:
    site.install("1.0.0")
    pre_heat = AdapterPreheat(
        site.projection,
        AdapterLoadSettings(cache_directory=None, install=site.recover),
        host_name=HOST,
        started_at=STARTED,
    )

    pre_heat.run_pass()

    assert site.installed == []
    (row,) = site.readiness()
    assert row.ready_versions == ()


# --- The removal of the versions that are no longer active (T259, FR-030c) ---------------------


def test_the_pre_heat_removes_a_version_that_is_no_longer_active(site: PreheatSite) -> None:
    older = site.install("1.0.0")
    pre_heat = site.pre_heat()
    pre_heat.run_pass()
    newer = site.install("1.1.0")

    pre_heat.run_pass()

    assert not site.directory(older).exists()
    assert not site.directory(older).with_name(f"{older.sha256}.manifest.json").exists()
    assert site.directory(newer).is_dir()
    (row,) = site.readiness()
    assert row.ready_versions == (ReadyVersion(SAMPLE, "1.1.0", newer.sha256),)


def test_the_pre_heat_keeps_a_version_that_a_stage_leases_until_the_stage_ends(site: PreheatSite) -> None:
    older = site.install("1.0.0")
    pre_heat = site.pre_heat()
    pre_heat.run_pass()
    lease = unpacked_copies.lock(
        site.directory(older).with_name(f"{older.sha256}{unpacked_copies.USE_SUFFIX}"), exclusive=False
    )
    try:
        site.install("1.1.0")
        pre_heat.run_pass()
        assert site.directory(older).is_dir()
    finally:
        os.close(lease)

    # The refresh of the readiness removes it, with no notification.
    pre_heat.refresh()

    assert not site.directory(older).exists()


def test_the_pre_heat_removes_what_a_stopped_install_left(site: PreheatSite) -> None:
    version = site.install("1.0.0")
    pre_heat = site.pre_heat()
    # The version is ready, so the next pass installs nothing and only the pre-heat removes what was left.
    pre_heat.run_pass()
    copies = site.directory(version).parent
    left = copies / f".unpacking-{version.sha256}-1-0000"
    (left / "pkg").mkdir(parents=True)
    (left / "pkg").chmod(0o555)
    inactive = site.unpack / "installed" / "other" / "0.1.0"
    removing = inactive / f".removing-{'e' * 64}-1-0000"
    removing.mkdir(parents=True, mode=0o755)

    pre_heat.run_pass()

    assert site.installed == ["1.0.0"]
    assert not left.exists()
    assert not removing.exists()
    assert site.directory(version).is_dir()


def _registered(version: AdapterVersion | None) -> AdapterVersion | None:
    if version is None:
        return None
    return version.model_copy(update={"state": "registered", "removed_by": None, "removed_at": None})


class _TwoAdapters:
    """Two adapters, each with an active version, made from the two versions of the test adapter."""

    def __init__(self, site: PreheatSite, size: int, sources: dict[str, StoredSource]) -> None:
        self._site = site
        self._size = size
        # The stored source of each version, read after its install: the install of 1.1.0 removes the
        # source of 1.0.0 from the store (FR-096), and here each version is the active version of an adapter.
        self._sources = sources
        self._source = SAMPLE_GIT_SOURCE
        # Each row is the row of an active version, which the expiry task never removes.
        self.versions = {
            name: _registered(site.projection.read_adapter_version(SAMPLE, number))
            for name, number in (("alpha", "1.0.0"), ("beta", "1.1.0"))
        }
        self.readiness: list[WorkerReadiness] = []

    def read_active_versions(self) -> tuple[ActiveVersion, ...]:
        return tuple(
            ActiveVersion(name, version.adapter_version, f"history-{name}", STARTED)
            for name, version in self.versions.items()
            if version is not None
        )

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> AdapterVersion | None:
        version = self.versions.get(adapter_name)
        if version is None or version.adapter_version != adapter_version:
            return None
        return version.model_copy(update={"adapter_name": adapter_name})

    def read_adapter_install_source(self, version: AdapterVersion) -> InstallSource:
        del version
        return self._source

    def read_stored_source(self, adapter_name: str, adapter_version: str) -> StoredSource | None:
        del adapter_name
        return self._sources.get(adapter_version)

    def record_worker_readiness(self, readiness: WorkerReadiness, *, now: datetime | None = None) -> None:
        del now
        self.readiness.append(readiness)

    def install(self, version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        del version, stored
        directory = work / "runtime"
        directory.mkdir()
        (directory / "module.py").write_bytes(b"#" * self._size)
        return directory


def test_two_active_versions_larger_than_the_size_limit_both_stay_installed_and_ready(site: PreheatSite) -> None:
    """No active version is removed to meet INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES (T258, FR-030c)."""
    sources: dict[str, StoredSource] = {}
    for number in ("1.0.0", "1.1.0"):
        site.install(number)
        stored = site.projection.read_stored_source(SAMPLE, number)
        assert stored is not None
        sources[number] = stored
    size = 1000
    store = _TwoAdapters(site, size, sources)
    # Each version fits the limit; both together do not.
    limits = ArchiveLimits(
        max_file_bytes=DEFAULT_ARCHIVE_LIMITS.max_file_bytes,
        max_unpacked_bytes=size + size // 2,
        max_members=DEFAULT_ARCHIVE_LIMITS.max_members,
    )
    pre_heat = AdapterPreheat(
        store,
        AdapterLoadSettings(limits=limits, cache_directory=None, unpack_directory=site.unpack, install=store.install),
        host_name=HOST,
        started_at=STARTED,
    )

    pre_heat.run_pass()
    pre_heat.refresh()

    for name, version in store.versions.items():
        assert version is not None
        assert (site.unpack / "installed" / name / version.adapter_version / version.sha256).is_dir(), name
    assert {ready.name for ready in store.readiness[-1].ready_versions} == {"alpha", "beta"}
    assert store.readiness[-1].last_error_code is None


def test_an_install_longer_than_the_stale_time_keeps_the_row_of_the_worker_fresh(site: PreheatSite) -> None:
    """A pass refreshes the readiness row after each version and while an install runs (T251, FR-095).

    One install may run for up to 600 seconds, and a row older than 180 seconds is ignored: the
    worker and the version it already has ready stay counted while it installs another version.
    """
    sources: dict[str, StoredSource] = {}
    for number in ("1.0.0", "1.1.0"):
        site.install(number)
        stored = site.projection.read_stored_source(SAMPLE, number)
        assert stored is not None
        sources[number] = stored
    store = _TwoAdapters(site, 10, sources)
    now = [STARTED]
    later = STARTED + timedelta(seconds=READINESS_STALE_SECONDS + 20)
    installing = threading.Event()
    release = threading.Event()

    def install(version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        if version.adapter_name == "beta":
            installing.set()
            release.wait(10)
        return store.install(version, stored, work)

    pre_heat = AdapterPreheat(
        store,
        AdapterLoadSettings(cache_directory=None, unpack_directory=site.unpack, install=install),
        host_name=HOST,
        started_at=STARTED,
        refresh_seconds=0.02,
        clock=lambda: now[0],
    )
    passing = threading.Thread(target=pre_heat.run_pass)
    passing.start()
    try:
        assert installing.wait(10)
        # The install of beta runs past the stale time of the row.
        now[0] = later

        def fresh_with_alpha() -> bool:
            return any(
                row.refreshed_at == later and {ready.name for ready in row.ready_versions} == {"alpha"}
                for row in list(store.readiness)
            )

        _eventually(fresh_with_alpha, timeout=1.0)
    finally:
        release.set()
        passing.join(10)

    assert {ready.name for ready in store.readiness[-1].ready_versions} == {"alpha", "beta"}


# --- The notification of the install transaction -------------------------------------------------


def _emulated_postgresql(path: Path, notified: list[tuple[str, str]]) -> ProductProjection:
    def connect() -> _ConnectionAdapter:
        adapter = _ConnectionAdapter(path)
        adapter._connection.create_function(
            "pg_notify", 2, lambda channel, payload: notified.append((channel, payload))
        )
        return adapter

    return ProductProjection(PostgreSQLRunStore(connect), FileArtifactStore(path.parent / "objects"))


def test_the_install_transaction_notifies_the_channel_with_the_adapter_name(
    tmp_path: Path, sample_adapter_files: dict[str, Path]
) -> None:
    notified: list[tuple[str, str]] = []
    projection = _emulated_postgresql(tmp_path / "emulated.sqlite3", notified)

    install_adapter_file(projection, sample_adapter_files["1.0.0"])
    # The same version again changes nothing and sends nothing.
    install_adapter_file(projection, sample_adapter_files["1.0.0"])

    assert notified == [(ADAPTERS_CHANNEL, SAMPLE)]
    assert ADAPTERS_CHANNEL == "infrahub_sync_adapters"


# --- The readiness record ------------------------------------------------------------------------


def _row(host: str, *, refreshed_at: datetime, role: str = "sync-worker", **changes: Any) -> WorkerReadiness:  # noqa: ANN401
    values: dict[str, Any] = {
        "host_name": host,
        "started_at": STARTED,
        "role": role,
        "ready_versions": (ReadyVersion(SAMPLE, "1.0.0", "a" * 64),),
        "last_error_code": None,
        "last_error_adapter": None,
        "last_error_version": None,
        "last_error_at": None,
        "refreshed_at": refreshed_at,
    }
    values.update(changes)
    return WorkerReadiness(**values)


@pytest.fixture(params=["local", "postgresql-emulated"])
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> ProductProjection:
    if request.param == "local":
        return ProductProjection(SQLiteRunStore(tmp_path / "local.sqlite3"), FileArtifactStore(tmp_path / "objects"))
    return _emulated_postgresql(tmp_path / "emulated.sqlite3", [])


def test_a_worker_row_is_written_again_in_place(projection: ProductProjection) -> None:
    now = STARTED + timedelta(minutes=5)
    projection.record_worker_readiness(_row(HOST, refreshed_at=now - timedelta(seconds=60)), now=now)
    later = _row(HOST, refreshed_at=now, last_error_code="adapter-library-no-wheel", last_error_at=now)
    projection.record_worker_readiness(later, now=now)

    assert projection.read_worker_readiness(fresh_after=_LONG_AGO) == (later,)


def test_rows_older_than_the_limit_are_removed_by_a_write_and_ignored_by_a_read(projection: ProductProjection) -> None:
    now = STARTED + timedelta(minutes=10)
    stale = now - timedelta(seconds=READINESS_STALE_SECONDS + 1)
    projection.record_worker_readiness(_row("sync-worker-2", refreshed_at=stale), now=stale)

    # No worker wrote since: a read ignores the row.
    assert projection.read_worker_readiness(fresh_after=now - timedelta(seconds=READINESS_STALE_SECONDS)) == ()
    assert len(projection.read_worker_readiness(fresh_after=_LONG_AGO)) == 1

    projection.record_worker_readiness(_row(HOST, refreshed_at=now), now=now)

    assert [row.host_name for row in projection.read_worker_readiness(fresh_after=_LONG_AGO)] == [HOST]


def test_a_restarted_worker_has_a_row_of_its_own(projection: ProductProjection) -> None:
    now = STARTED + timedelta(minutes=1)
    projection.record_worker_readiness(_row(HOST, refreshed_at=now), now=now)
    projection.record_worker_readiness(
        _row(HOST, refreshed_at=now, started_at=STARTED + timedelta(seconds=30)), now=now
    )

    assert len(projection.read_worker_readiness(fresh_after=_LONG_AGO)) == 2


def test_the_pre_heat_module_names_its_channel_and_its_timers() -> None:
    assert adapter_preheat.ADAPTERS_CHANNEL == "infrahub_sync_adapters"
    assert adapter_preheat.READINESS_REFRESH_SECONDS == 60
    assert READINESS_STALE_SECONDS == 180
