"""Opt-in proof of the pre-heat against PostgreSQL: ``NOTIFY``, ``LISTEN`` and a reconnection (spec 031, T253).

The install transaction sends the notification on ``infrahub_sync_adapters`` when it commits; a pre-heat
that listens installs the new active version; a pre-heat whose connection is ended reads every active
version again after it connects again (FR-094, SC-020). Each case runs in its own dropped schema of the
server that ``PRODUCT_STORE_TEST_POSTGRESQL_DSN`` names (``invoke tests.tests-product-store-postgresql``).
"""

from __future__ import annotations

import sys
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import pytest

if sys.version_info < (3, 11):
    pytest.skip("the Sync service supports Python 3.11 to 3.13 only", allow_module_level=True)
pytest.importorskip("psycopg")
pytest.importorskip("boto3")

from infrahub_sync.adapter_files.loading import AdapterLoadSettings
from infrahub_sync.product_store import ProductProjection
from infrahub_sync.product_store.store import FileArtifactStore, PostgreSQLRunStore
from infrahub_sync.service.adapter_preheat import ADAPTERS_CHANNEL, AdapterPreheat, postgresql_listener
from tests.product_store.postgresql_isolation import dsn_or_skip, isolated_schema
from tests.product_store.sample_adapters import SAMPLE, install_adapter_file, recover_sample_directory

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from tests.product_store.postgresql_isolation import IsolatedSchema

pytestmark = pytest.mark.integration

_STARTED = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)


def _eventually(condition: Callable[[], bool], timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail("the condition did not hold in time")
        time.sleep(0.05)


@pytest.fixture
def schema() -> Iterator[IsolatedSchema]:
    created = isolated_schema(dsn_or_skip("the pre-heat against PostgreSQL"))
    created.create()
    try:
        yield created
    finally:
        created.drop()


def _projection(schema: IsolatedSchema, tmp_path: Path) -> ProductProjection:
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    return ProductProjection(
        PostgreSQLRunStore(lambda: PsycopgConnectionFactory(psycopg.connect)(schema.dsn)),
        FileArtifactStore(tmp_path / "objects"),
    )


def test_the_install_transaction_notifies_the_listening_connection_when_it_commits(
    schema: IsolatedSchema, tmp_path: Path, sample_adapter_files: dict[str, Path]
) -> None:
    projection = _projection(schema, tmp_path)

    with postgresql_listener(schema.dsn) as notifications:
        install_adapter_file(projection, sample_adapter_files["1.0.0"])
        payloads = notifications.wait(10)

    assert payloads == (SAMPLE,)
    assert ADAPTERS_CHANNEL == "infrahub_sync_adapters"


def test_the_pre_heat_installs_on_a_notification_and_reads_everything_again_after_a_reconnection(
    schema: IsolatedSchema, tmp_path: Path, sample_adapter_files: dict[str, Path]
) -> None:
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    projection = _projection(schema, tmp_path)
    unpack = tmp_path / "unpack"
    first = install_adapter_file(projection, sample_adapter_files["1.0.0"]).version
    assert first is not None
    pre_heat = AdapterPreheat(
        projection,
        AdapterLoadSettings(cache_directory=None, unpack_directory=unpack, install=recover_sample_directory),
        host_name="sync-worker-postgresql",
        started_at=_STARTED,
        listen=lambda: postgresql_listener(schema.dsn),
        reconnect_seconds=0.2,
    )

    def ready(version: str, sha256: str) -> bool:
        return (unpack / "installed" / SAMPLE / version / sha256).is_dir()

    pre_heat.start()
    try:
        _eventually(lambda: pre_heat.passes >= 1)
        assert ready("1.0.0", first.sha256)
        # End the listening connection from the server, as a restart of PostgreSQL does.
        with psycopg.connect(schema.dsn, autocommit=True) as admin:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = current_database() AND pid <> pg_backend_pid() AND query LIKE 'LISTEN %'"
            )
        newer = install_adapter_file(projection, sample_adapter_files["1.1.0"]).version
        assert newer is not None
        _eventually(lambda: ready("1.1.0", newer.sha256))
    finally:
        pre_heat.stop()

    (row,) = projection.read_worker_readiness()
    assert [item.version for item in row.ready_versions] == ["1.1.0"]
