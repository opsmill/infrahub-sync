"""The deployment bootstrap converges durable objects and repeats safely.

Every case here drives the real convergence functions against fakes that answer
the way the providers do. What is being checked is the decision each one makes —
create, leave alone, or refuse — because that decision is what makes a second
`start` a no-op instead of a second set of objects.

Registering a configuration is not one of those objects: a deployment starts
empty and an operator registers through the API.
"""

from __future__ import annotations

import asyncio
import logging
import runpy
import socket
import sqlite3
import time
import warnings
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")

import httpx
from botocore.exceptions import ClientError
from opsmill_prefect_extras import deployments as deployment_library
from prefect.client.orchestration import get_client as prefect_client
from prefect.exceptions import ObjectNotFound
from prefect.settings import PREFECT_API_URL, temporary_settings

from infrahub_sync.product_store import (
    DuplicateArtifactError,
    configs,
    local_product_projection,
    read_bootstrap_record,
)
from infrahub_sync.service import bootstrap, deploy
from infrahub_sync.service.bootstrap import (
    PROCESS_POOL_TYPE,
    BootstrapError,
    check_create_only,
    check_store_settings,
    converge_bucket,
    converge_work_pool,
)
from infrahub_sync.service.compatibility import installed_server_version
from tests.configuration.validation_configurations import configuration_data
from tests.service.setup_database import PREFECT_URL, SetupDatabase, replace_setup_database

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Iterator
    from typing import NoReturn, Self

    from prefect.client.schemas.actions import WorkPoolCreate

    from infrahub_sync.product_store import BootstrapRecord, DBAPIConnection, ProductProjection

_REQUEST = httpx.Request("GET", "http://prefect-server:4200/api/work_pools/infrahub-sync")
_RESPONSE = httpx.Response(404, request=_REQUEST)

BUCKET = "infrahub-sync"
POOL = "infrahub-sync"

# A credential and an endpoint the fakes render into their failure text, so a
# family that leaked provider detail would carry one of them.
ENDPOINT_CANARY = "http://object-store.internal:9000"
CREDENTIAL_CANARY = "bootstrap-object-store-canary"
PROVIDER_CANARY = "provider-endpoint-and-secret-canary"


@pytest.fixture(name="database", autouse=True)
def _database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[SetupDatabase]:
    """The settings that a setup requires, and its sessions on the product database of `_projection`."""
    with temporary_settings({PREFECT_API_URL: PREFECT_URL}):
        yield replace_setup_database(monkeypatch, tmp_path / "product" / "product-records.sqlite3")


class _Bucket:
    """A minimal S3 client that answers head_bucket and create_bucket the way the SDK does.

    By default the bucket is absent: `head_bucket` answers 404 and `create_bucket` succeeds.
    """

    def __init__(
        self,
        *,
        response: dict[str, Any] | None = None,
        head: dict[str, Any] | None = None,
        present: bool = False,
    ) -> None:
        self.created: list[tuple[str, dict[str, Any]]] = []
        self.calls: list[str] = []
        self._response = response
        self._head = head if head is not None else (None if present else _client_error("404", 404))

    def head_bucket(self, *, Bucket: str) -> None:  # noqa: N803 -- the SDK's own keyword
        self.calls.append(f"head {Bucket}")
        if self._head is not None:
            raise ClientError(self._head, "HeadBucket")

    def create_bucket(self, *, Bucket: str, **settings: object) -> None:  # noqa: N803 -- the SDK's own keyword
        self.calls.append(f"create {Bucket}")
        if self._response is not None:
            raise ClientError(self._response, "CreateBucket")
        self.created.append((Bucket, settings))


def _client_error(code: str, status: int = 403) -> dict[str, Any]:
    return {
        "Error": {
            "Code": code,
            "Message": f"{code} at {ENDPOINT_CANARY} using {CREDENTIAL_CANARY}",
        },
        "ResponseMetadata": {"HTTPStatusCode": status},
    }


class _Pool:
    """Enough of the Prefect client for the read-then-create the bootstrap does."""

    def __init__(self, *, existing_type: str | None = None) -> None:
        self._existing_type = existing_type
        self.created: list[tuple[str, str]] = []

    async def read_work_pool(self, name: str) -> object:
        if self._existing_type is None:
            raise ObjectNotFound(httpx.HTTPStatusError("404", request=_REQUEST, response=_RESPONSE))
        return type("WorkPool", (), {"name": name, "type": self._existing_type})()

    async def create_work_pool(self, work_pool: WorkPoolCreate) -> None:
        self.created.append((work_pool.name, work_pool.type))


def _projection(tmp_path: Path) -> ProductProjection:
    return local_product_projection(tmp_path / "product")


# ---------------------------------------------------------------------------
# The artifact bucket
# ---------------------------------------------------------------------------


def test_an_absent_bucket_is_created() -> None:
    client = _Bucket()

    assert converge_bucket(client, BUCKET) is True
    assert client.calls == [f"head {BUCKET}", f"create {BUCKET}"]
    assert client.created == [(BUCKET, {})]


def test_an_existing_bucket_is_found_and_never_created() -> None:
    """A credential that may not create buckets still completes (FR-003)."""
    client = _Bucket(present=True, response=_client_error("AccessDenied"))

    assert converge_bucket(client, BUCKET) is False
    assert client.calls == [f"head {BUCKET}"]


@pytest.mark.parametrize(
    ("region", "expected"),
    [(None, {}), ("us-east-1", {}), ("eu-west-1", {"CreateBucketConfiguration": {"LocationConstraint": "eu-west-1"}})],
)
def test_an_absent_bucket_is_created_in_its_region(region: str | None, expected: dict[str, Any]) -> None:
    """The S3 API takes a location constraint for every region but its default one."""
    client = _Bucket()

    assert converge_bucket(client, BUCKET, region) is True
    assert client.created == [(BUCKET, expected)]


def test_a_refused_bucket_check_names_the_access_refusal() -> None:
    client = _Bucket(head=_client_error("Forbidden", 403))

    with pytest.raises(BootstrapError) as refusal:
        converge_bucket(client, BUCKET)

    assert refusal.value.family == "object-store-access-refused"
    assert client.calls == [f"head {BUCKET}"]
    rendered = repr(refusal.value) + str(refusal.value)
    assert ENDPOINT_CANARY not in rendered
    assert CREDENTIAL_CANARY not in rendered


@pytest.mark.parametrize("code", ["BucketAlreadyOwnedByYou", "BucketAlreadyExists"])
def test_a_bucket_that_is_already_there_is_left_alone(code: str) -> None:
    """A bucket another writer created between the check and the create is not a failure."""
    client = _Bucket(response=_client_error(code))

    assert converge_bucket(client, BUCKET) is False


def test_an_object_store_failure_carries_no_endpoint_or_credential() -> None:
    """Its inputs are an endpoint and a key pair, and the SDK renders both into its text."""
    client = _Bucket(response=_client_error("InternalError", 500))

    with pytest.raises(BootstrapError) as refusal:
        converge_bucket(client, BUCKET)

    assert refusal.value.family == "object-store-unavailable"
    rendered = repr(refusal.value) + str(refusal.value)
    assert ENDPOINT_CANARY not in rendered
    assert CREDENTIAL_CANARY not in rendered


# ---------------------------------------------------------------------------
# The store settings and the create-only check
# ---------------------------------------------------------------------------


def _resolves(*names: str) -> Callable[[str], bool]:
    return lambda host: host in names


@pytest.mark.parametrize("endpoint", ["https://s3.example.test", "http://10.0.0.5:9000", None])
def test_an_external_endpoint_with_the_bundled_store_running_is_refused(endpoint: str | None) -> None:
    """The bundled store has then received the external store's credential (FR-002)."""
    with pytest.raises(BootstrapError) as refusal:
        check_store_settings(endpoint, resolves=_resolves("object-store"))

    assert refusal.value.family == "bundled-object-store-not-left-out"


def test_the_bundled_store_left_out_with_the_default_endpoint_is_refused() -> None:
    with pytest.raises(BootstrapError) as refusal:
        check_store_settings("http://object-store:9000", resolves=_resolves())

    assert refusal.value.family == "object-store-endpoint-not-set"


@pytest.mark.parametrize(
    ("endpoint", "running"),
    [("http://object-store:9000", ("object-store",)), ("https://s3.example.test", ())],
    ids=["bundled", "external"],
)
def test_matching_store_settings_pass(endpoint: str, running: tuple[str, ...]) -> None:
    check_store_settings(endpoint, resolves=_resolves(*running))


def test_the_bundled_store_name_is_looked_up_without_search_domains(monkeypatch: pytest.MonkeyPatch) -> None:
    """A site record `object-store.<search domain>` must not read as the bundled store running."""
    looked_up: list[str] = []

    def getaddrinfo(host: str, *_arguments: object) -> list[object]:
        looked_up.append(host)
        return []

    monkeypatch.setattr(bootstrap.socket, "getaddrinfo", getaddrinfo)

    assert bootstrap._resolves("object-store") is True
    assert looked_up == ["object-store."]


class _Objects:
    """The create-only protocol of `Boto3S3Client`: put, with or without `if_absent`, and delete."""

    def __init__(
        self,
        *,
        honors_create_only: bool = True,
        put_error: Exception | None = None,
        delete_error: Exception | None = None,
    ) -> None:
        self.honors_create_only = honors_create_only
        self.put_error = put_error
        self.delete_error = delete_error
        self.keys: set[str] = set()
        self.deleted: list[str] = []

    def put(self, *, bucket: str, key: str, data: bytes, if_absent: bool = False) -> None:
        del bucket, data
        if self.put_error is not None:
            raise self.put_error
        if if_absent and self.honors_create_only and key in self.keys:
            raise DuplicateArtifactError(key)
        self.keys.add(key)

    def delete(self, *, bucket: str, key: str) -> None:
        del bucket
        self.deleted.append(key)
        if self.delete_error is not None:
            raise self.delete_error
        self.keys.discard(key)


def test_a_store_that_refuses_a_second_create_only_write_passes_and_leaves_nothing() -> None:
    objects = _Objects()

    check_create_only(objects, BUCKET, "infrahub-sync")

    (key,) = objects.deleted
    assert key.startswith("infrahub-sync/.infrahub-sync/bootstrap-check/")
    assert objects.keys == set()


def test_a_store_that_accepts_a_second_create_only_write_is_refused_and_cleaned_up() -> None:
    """Sync's artifact store relies on that refusal (FR-004)."""
    objects = _Objects(honors_create_only=False)

    with pytest.raises(BootstrapError) as refusal:
        check_create_only(objects, BUCKET, "infrahub-sync")

    assert refusal.value.family == "object-store-unsupported"
    assert objects.keys == set()
    assert len(objects.deleted) == 1


def test_a_store_that_refuses_the_first_create_only_write_is_refused() -> None:
    """The key is new, so such a store would refuse every artifact Sync writes create-only."""
    objects = _Objects(put_error=DuplicateArtifactError("S3 object already exists"))

    with pytest.raises(BootstrapError) as refusal:
        check_create_only(objects, BUCKET, "infrahub-sync")

    assert refusal.value.family == "object-store-unsupported"
    assert len(objects.deleted) == 1


def test_a_failed_check_write_stays_behind_the_object_store_family() -> None:
    objects = _Objects(put_error=ClientError(_client_error("InternalError", 500), "PutObject"))

    with pytest.raises(BootstrapError) as refusal:
        check_create_only(objects, BUCKET, "infrahub-sync")

    assert refusal.value.family == "object-store-unavailable"
    assert len(objects.deleted) == 1


@pytest.mark.parametrize(
    "endpoint",
    ["http://user@s3.example.test", f"https://user:{CREDENTIAL_CANARY}@s3.example.test", "not-a-url"],
)
def test_an_invalid_endpoint_stops_bootstrap_before_any_s3_request(
    endpoint: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The refusal names the setting and the family, never the value (FR-005)."""
    monkeypatch.setenv("INFRAHUB_SYNC_S3_ENDPOINT_URL", endpoint)

    def no_client(*_arguments: object, **_settings: object) -> NoReturn:
        message = "an S3 client was built"
        raise AssertionError(message)

    monkeypatch.setattr(bootstrap, "_limited_session", no_client)

    with caplog.at_level("ERROR"):
        assert bootstrap.main() == 1

    assert "refused: object-store-endpoint-invalid" in caplog.text
    assert "INFRAHUB_SYNC_S3_ENDPOINT_URL must be an absolute http or https URL without userinfo" in caplog.text
    assert CREDENTIAL_CANARY not in caplog.text
    assert endpoint not in caplog.text


def test_the_steps_run_in_the_order_of_the_contract(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database: SetupDatabase
) -> None:
    """The object store, the work pool and the product schema come before the apply, which deletes scheduled runs.

    The request to create the scheduled runs follows the apply directly. The lock covers these steps,
    and not the match of the schedules.
    """
    events = database.events

    def schema(**_connect: object) -> ProductProjection:
        events.append("schema")
        return _projection(tmp_path)

    monkeypatch.setattr(bootstrap, "_s3_client", lambda _arguments: _Bucket())
    monkeypatch.setattr(bootstrap, "check_store_settings", lambda *_arguments, **_settings: events.append("settings"))
    monkeypatch.setattr(bootstrap, "converge_bucket", lambda *_arguments: events.append("bucket") or False)
    monkeypatch.setattr(bootstrap, "check_create_only", lambda *_arguments: events.append("create-only"))
    monkeypatch.setattr(bootstrap, "_required", lambda _name: "present")
    monkeypatch.setattr(bootstrap, "apply_deployment", lambda **_limit: events.append("deployment") or 0)
    monkeypatch.setattr(bootstrap, "service_product_projection", schema)

    def prefect_step(event: str) -> Callable[..., Coroutine[object, object, bool]]:
        async def answer(*_arguments: object) -> bool:  # noqa: RUF029 - replaces a coroutine function.
            events.append(event)
            return False

        return answer

    monkeypatch.setattr(bootstrap, "_converge_pool", prefect_step("pool"))
    monkeypatch.setattr(bootstrap, "_create_scheduled_runs", prefect_step("scheduled runs"))
    monkeypatch.setattr(bootstrap, "_match_schedules", prefect_step("schedules"))

    assert bootstrap.main() == 0
    assert events == [
        "settings",
        "locked",
        "bucket",
        "create-only",
        "pool",
        "schema",
        "deployment",
        "scheduled runs",
        "closed",
        "schedules",
    ]


# ---------------------------------------------------------------------------
# The work pool
# ---------------------------------------------------------------------------


async def test_an_absent_work_pool_is_created_as_a_process_pool() -> None:
    """The worker joins a process pool; any other type it could never poll."""
    client = _Pool()

    assert await converge_work_pool(client, POOL) is True
    assert client.created == [(POOL, PROCESS_POOL_TYPE)]


async def test_an_existing_process_pool_is_left_alone() -> None:
    client = _Pool(existing_type=PROCESS_POOL_TYPE)

    assert await converge_work_pool(client, POOL) is False
    assert client.created == []


async def test_a_pool_of_another_type_is_refused_before_anything_is_created() -> None:
    """Creating regardless and reading a conflict as success would hide this until the worker failed."""
    client = _Pool(existing_type="docker")

    with pytest.raises(BootstrapError) as refusal:
        await converge_work_pool(client, POOL)

    assert refusal.value.family == "work-pool-conflict"
    assert client.created == []


# ---------------------------------------------------------------------------
# The registry a bootstrap must leave alone
# ---------------------------------------------------------------------------


def _converged(monkeypatch: pytest.MonkeyPatch, projection: ProductProjection) -> None:
    """Replace every provider a successful convergence reaches, and nothing else."""
    monkeypatch.setattr(bootstrap, "_s3_client", lambda _arguments: _Bucket())
    monkeypatch.setattr(bootstrap, "converge_bucket", lambda *_arguments: True)
    monkeypatch.setattr(bootstrap, "check_store_settings", lambda *_arguments, **_settings: None)
    monkeypatch.setattr(bootstrap, "check_create_only", lambda *_arguments: None)
    monkeypatch.setattr(bootstrap, "_required", lambda _name: "present")
    monkeypatch.setattr(bootstrap, "apply_deployment", lambda **_limit: 0)
    monkeypatch.setattr(bootstrap, "service_product_projection", lambda **_connect: projection)

    async def finish(*_arguments: object) -> bool:  # noqa: RUF029 - replaces a coroutine function.
        return False

    for step in ("_converge_pool", "_create_scheduled_runs", "_match_schedules"):
        monkeypatch.setattr(bootstrap, step, finish)


def test_a_cold_bootstrap_leaves_the_registry_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No configuration and no registration event: a start registers nothing."""
    projection = _projection(tmp_path)
    _converged(monkeypatch, projection)

    assert bootstrap.main() == 0
    assert len(projection.list_configurations()) == 0
    assert len(projection.audit_events()) == 0


def test_bootstrap_reports_its_progress_at_info_whatever_the_root_level(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Prefect leaves the root logger at a level that drops INFO; the job still reports each step."""
    _converged(monkeypatch, _projection(tmp_path))
    logging.getLogger("infrahub_sync").setLevel("WARNING")

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0

    assert "bucket created" in caplog.text
    assert "object store refuses a second create-only write" in caplog.text


def test_a_repeated_bootstrap_changes_nothing_an_operator_registered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Registered explicitly first: an empty registry is also what a wipe leaves."""
    projection = _projection(tmp_path)
    registered = configs.register(sync_configuration=configuration_data(), projection=projection)
    _converged(monkeypatch, projection)

    assert bootstrap.main() == 0
    assert bootstrap.main() == 0

    versions = projection.list_configuration_versions(registered.version.config_id)
    assert [version.registry_version for version in versions] == [registered.version.registry_version]
    assert [version.configuration_checksum for version in versions] == [registered.version.configuration_checksum]
    assert len(projection.list_configurations()) == 1
    assert len(projection.audit_events()) == 0


# ---------------------------------------------------------------------------
# The bootstrap record (spec 018 FR-007b)
# ---------------------------------------------------------------------------


def _record(tmp_path: Path) -> BootstrapRecord | None:
    """Read the record the way the start check does: a plain connection, no schema step."""
    connection = sqlite3.connect(tmp_path / "product" / "product-records.sqlite3")
    try:
        return read_bootstrap_record(cast("DBAPIConnection", connection))
    finally:
        connection.close()


def test_a_completed_bootstrap_records_its_version_and_work_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _converged(monkeypatch, _projection(tmp_path))
    monkeypatch.setattr(bootstrap, "installed_server_version", lambda: "3.0.0a5")

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0

    record = _record(tmp_path)
    assert record is not None
    assert (record.sync_version, record.work_pool) == ("3.0.0a5", "present")
    assert "bootstrap recorded for Sync version 3.0.0a5 and work pool present" in caplog.text


def test_the_record_names_the_installed_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The same function the Sync API reports its version with, so the start check compares like with like."""
    _converged(monkeypatch, _projection(tmp_path))

    assert bootstrap.main() == 0

    record = _record(tmp_path)
    assert record is not None
    assert record.sync_version == installed_server_version()


def test_a_repeated_bootstrap_of_the_same_version_keeps_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second run on a converged deployment changes nothing, the record included (FR-010)."""
    _converged(monkeypatch, _projection(tmp_path))
    assert bootstrap.main() == 0
    first = _record(tmp_path)

    assert bootstrap.main() == 0

    assert first is not None
    assert _record(tmp_path) == first


def test_a_bootstrap_of_another_version_replaces_the_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _converged(monkeypatch, _projection(tmp_path))
    monkeypatch.setattr(bootstrap, "installed_server_version", lambda: "3.0.0a5")
    assert bootstrap.main() == 0
    monkeypatch.setattr(bootstrap, "installed_server_version", lambda: "3.0.0a6")
    assert bootstrap.main() == 0

    record = _record(tmp_path)
    assert record is not None
    assert record.sync_version == "3.0.0a6"


def test_a_bootstrap_that_fails_before_the_last_step_writes_no_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _converged(monkeypatch, _projection(tmp_path))
    monkeypatch.setattr(bootstrap, "apply_deployment", lambda **_limit: 1)

    assert bootstrap.main() == 1
    assert _record(tmp_path) is None


def test_a_record_that_cannot_be_written_is_a_bootstrap_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _converged(monkeypatch, _projection(tmp_path))

    def refuse(*_arguments: object, **_settings: object) -> NoReturn:
        raise RuntimeError(PROVIDER_CANARY)

    monkeypatch.setattr(bootstrap, "write_bootstrap_record", refuse)

    with caplog.at_level("ERROR"):
        assert bootstrap.main() == 1

    assert "refused: bootstrap-record-failed" in caplog.text
    assert PROVIDER_CANARY not in caplog.text


def test_an_unknown_installed_version_is_a_bootstrap_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _converged(monkeypatch, _projection(tmp_path))

    def unknown() -> NoReturn:
        raise RuntimeError(PROVIDER_CANARY)

    monkeypatch.setattr(bootstrap, "installed_server_version", unknown)

    with caplog.at_level("ERROR"):
        assert bootstrap.main() == 1

    assert "refused: bootstrap-record-failed" in caplog.text
    assert _record(tmp_path) is None


def test_no_registration_path_is_retained_for_a_configured_deployment() -> None:
    """Registration is deleted, not made optional: no setting can switch it back on."""
    source = Path(bootstrap.__file__).read_text(encoding="utf-8")

    retained = [
        name
        for name in ("configs.register", "load_configuration_content", "parse_sync_configuration")
        if name in source
    ]
    assert retained == [], f"the bootstrap still carries the registration surface: {retained}"


def _bootstrap_before_deployment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Replace the successful steps before deployment without leaking a coroutine."""
    monkeypatch.setattr(bootstrap, "service_product_projection", lambda **_connect: _projection(tmp_path))
    monkeypatch.setattr(bootstrap, "_s3_client", lambda _arguments: _Bucket())
    monkeypatch.setattr(bootstrap, "converge_bucket", lambda *_arguments: False)
    monkeypatch.setattr(bootstrap, "check_store_settings", lambda *_arguments, **_settings: None)
    monkeypatch.setattr(bootstrap, "check_create_only", lambda *_arguments: None)
    monkeypatch.setattr(bootstrap, "_required", lambda _name: "present")

    def finish(coroutine: Coroutine[object, object, bool]) -> bool:
        coroutine.close()
        return False

    monkeypatch.setattr(bootstrap.asyncio, "run", finish)


def test_a_deployment_provider_exception_stays_behind_its_fixed_family(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Provider exception text can contain endpoints and credentials."""
    _bootstrap_before_deployment(monkeypatch, tmp_path)

    def fail_deployment(**_limit: float) -> int:
        raise RuntimeError(PROVIDER_CANARY)

    monkeypatch.setattr(bootstrap, "apply_deployment", fail_deployment)

    with caplog.at_level("ERROR"):
        result = bootstrap.main()

    assert result == 1
    assert "deployment-failed" in caplog.text
    assert PROVIDER_CANARY not in caplog.text


def test_a_failure_running_the_pool_coroutine_stays_behind_the_work_pool_family(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The loop `asyncio.run` owns is part of the provider boundary too.

    The asynchronous context's own entry and exit are driven for real at the end of this
    module; this case covers what the stub stands in for, the run call itself.
    """
    _bootstrap_before_deployment(monkeypatch, tmp_path)

    def fail(coroutine: Coroutine[object, object, bool]) -> bool:
        coroutine.close()
        raise RuntimeError(PROVIDER_CANARY)

    monkeypatch.setattr(bootstrap.asyncio, "run", fail)

    with caplog.at_level("ERROR"):
        result = bootstrap.main()

    assert result == 1
    assert "work-pool-unavailable" in caplog.text
    assert PROVIDER_CANARY not in caplog.text


class _FailsOnEntry:
    """A real asynchronous context manager whose entry raises a provider exception.

    Entering and leaving the Prefect client context are provider calls like any other: the
    client is built from an endpoint and a credential, and both are rendered into the
    exception text a failure carries.
    """

    async def __aenter__(self) -> _Pool:
        raise RuntimeError(PROVIDER_CANARY)

    async def __aexit__(self, *_details: object) -> None:
        """Unreachable: entry never returns."""


class _FailsOnExit:
    """A real asynchronous context manager whose exit raises after a successful pool read."""

    async def __aenter__(self) -> _Pool:
        return _Pool(existing_type=PROCESS_POOL_TYPE)

    async def __aexit__(self, *_details: object) -> None:
        raise RuntimeError(PROVIDER_CANARY)


def _bootstrap_before_the_work_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the steps before the pool, leaving `asyncio.run` and the context real."""
    monkeypatch.setattr(bootstrap, "_s3_client", lambda _arguments: _Bucket())
    monkeypatch.setattr(bootstrap, "converge_bucket", lambda *_arguments: False)
    monkeypatch.setattr(bootstrap, "check_store_settings", lambda *_arguments, **_settings: None)
    monkeypatch.setattr(bootstrap, "check_create_only", lambda *_arguments: None)
    monkeypatch.setattr(bootstrap, "_required", lambda _name: "present")


@pytest.mark.parametrize("context", [_FailsOnEntry, _FailsOnExit], ids=["entering the context", "leaving it"])
def test_a_real_client_context_failure_stays_behind_the_work_pool_family(
    context: type, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The asynchronous context is driven for real, not stubbed at `asyncio.run`."""
    _bootstrap_before_the_work_pool(monkeypatch)
    monkeypatch.setattr(bootstrap, "get_client", context)

    with caplog.at_level("ERROR"):
        result = bootstrap.main()

    assert result == 1
    assert "work-pool-unavailable" in caplog.text
    assert PROVIDER_CANARY not in caplog.text


@pytest.mark.parametrize(
    ("status", "code", "family"),
    [
        (403, "AccessDenied", "object-store-access-refused"),
        (501, "NotImplemented", "object-store-unsupported"),
        (500, "InternalError", "object-store-unavailable"),
    ],
)
def test_a_refused_bucket_creation_names_its_family(status: int, code: str, family: str) -> None:
    client = _Bucket(response=_client_error(code, status))

    with pytest.raises(BootstrapError) as refusal:
        converge_bucket(client, BUCKET)

    assert refusal.value.family == family
    rendered = repr(refusal.value) + str(refusal.value)
    assert ENDPOINT_CANARY not in rendered
    assert CREDENTIAL_CANARY not in rendered


@pytest.mark.parametrize(
    ("status", "code", "family"),
    [(403, "AccessDenied", "object-store-access-refused"), (501, "NotImplemented", "object-store-unsupported")],
)
def test_a_refused_check_write_names_its_family(status: int, code: str, family: str) -> None:
    objects = _Objects(put_error=ClientError(_client_error(code, status), "PutObject"))

    with pytest.raises(BootstrapError) as refusal:
        check_create_only(objects, BUCKET, "infrahub-sync")

    assert refusal.value.family == family
    assert len(objects.deleted) == 1


@pytest.mark.parametrize(
    ("status", "code", "family"),
    [(403, "AccessDenied", "object-store-access-refused"), (500, "InternalError", "object-store-unavailable")],
)
def test_a_check_key_that_cannot_be_deleted_stops_bootstrap(
    status: int, code: str, family: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Sync deletes objects it no longer needs, so a store that refuses deletes is refused here."""
    objects = _Objects(delete_error=ClientError(_client_error(code, status), "DeleteObject"))

    with caplog.at_level("ERROR"), pytest.raises(BootstrapError) as refusal:
        check_create_only(objects, BUCKET, "infrahub-sync")

    assert refusal.value.family == family
    assert "the create-only check could not delete its key under .infrahub-sync/bootstrap-check" in caplog.text
    assert CREDENTIAL_CANARY not in caplog.text


def test_an_earlier_refusal_is_kept_when_the_delete_also_fails() -> None:
    objects = _Objects(
        honors_create_only=False,
        delete_error=ClientError(_client_error("AccessDenied", 403), "DeleteObject"),
    )

    with pytest.raises(BootstrapError) as refusal:
        check_create_only(objects, BUCKET, "infrahub-sync")

    assert refusal.value.family == "object-store-unsupported"


@pytest.mark.parametrize(
    ("name", "value"),
    [("INFRAHUB_SYNC_S3_ADDRESSING_STYLE", "sideways"), ("INFRAHUB_SYNC_S3_REGION", "not a region!")],
)
def test_another_refused_s3_setting_is_not_reported_as_the_endpoint(
    name: str, value: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("INFRAHUB_SYNC_S3_ENDPOINT_URL", raising=False)
    monkeypatch.setenv(name, value)

    with caplog.at_level("ERROR"):
        assert bootstrap.main() == 1

    assert "refused: object-store-setting-invalid" in caplog.text
    assert value not in caplog.text
    if name == "INFRAHUB_SYNC_S3_ADDRESSING_STYLE":
        assert "INFRAHUB_SYNC_S3_ADDRESSING_STYLE must be path or virtual" in caplog.text


def test_another_s3_client_refusal_is_not_reported_as_the_region(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A partial key pair or an absent profile is not the region's fault."""
    from botocore.exceptions import PartialCredentialsError

    def refuse(*_arguments: object, **_settings: object) -> NoReturn:
        raise PartialCredentialsError(provider="env", cred_var=PROVIDER_CANARY)

    monkeypatch.setattr(bootstrap, "_limited_session", lambda: SimpleNamespace(client=refuse))

    with caplog.at_level("ERROR"):
        assert bootstrap.main() == 1

    assert "refused: object-store-setting-invalid" in caplog.text
    assert "the S3 client refused its settings (PartialCredentialsError)" in caplog.text
    assert "INFRAHUB_SYNC_S3_REGION" not in caplog.text
    assert PROVIDER_CANARY not in caplog.text


def test_an_absent_aws_profile_is_reported_as_a_refused_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The session refuses the profile before a client exists, and names it in its own text (spec 041, T008)."""
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "credentials"))
    monkeypatch.setenv("AWS_PROFILE", "absent-profile")

    with caplog.at_level("ERROR"):
        assert bootstrap.main() == 1

    assert "refused: object-store-setting-invalid" in caplog.text
    assert "the S3 client refused its settings (ProfileNotFound)" in caplog.text
    assert "absent-profile" not in caplog.text


@pytest.mark.parametrize("endpoint", ["http://bad_host:9000", "http://[::1"])
def test_an_endpoint_the_s3_client_refuses_is_reported_without_its_value(
    endpoint: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """botocore's own message quotes the endpoint; only a fixed line and the family are logged."""
    monkeypatch.setenv("INFRAHUB_SYNC_S3_ENDPOINT_URL", endpoint)

    with caplog.at_level("ERROR"):
        assert bootstrap.main() == 1

    assert "refused: object-store-endpoint-invalid" in caplog.text
    assert endpoint not in caplog.text
    assert "bad_host" not in caplog.text


def test_run_as_a_module_the_bootstrap_logs_under_the_configuration_logger(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """`python -m` names the module `__main__`, and its lines still come from the package logger.

    The Compose file runs the bootstrap that way. A logger named `__main__` is outside the
    `infrahub_sync` logger that `configure_service_logging` sets to INFO, so every progress
    line of a bootstrap that completed, `bucket present` among them, was dropped.
    """
    monkeypatch.setenv("INFRAHUB_SYNC_S3_ENDPOINT_URL", "http://bad_host:9000")

    with warnings.catch_warnings(), caplog.at_level("ERROR"):
        # The module is imported already; running it again as `__main__` is the point.
        warnings.simplefilter("ignore", RuntimeWarning)
        with pytest.raises(SystemExit) as exited:
            runpy.run_module("infrahub_sync.service.bootstrap", run_name="__main__", alter_sys=False)

    assert exited.value.code == 1
    refusals = [record for record in caplog.records if record.getMessage().startswith("refused: ")]
    assert [record.name for record in refusals] == ["infrahub_sync.service.bootstrap"]


# ---------------------------------------------------------------------------
# The limits of the Prefect steps (spec 041, FR-008)
# ---------------------------------------------------------------------------


def test_the_prefect_steps_have_the_limits_of_the_contract() -> None:
    assert (bootstrap.WORK_POOL_LIMIT, bootstrap.DEPLOYMENT_LIMIT, bootstrap.SCHEDULED_RUNS_LIMIT) == (10, 30, 20)


class _NeverAnswers:
    """A Prefect client whose requests do not end; it records that it was closed."""

    def __init__(self) -> None:
        self.closed = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_details: object) -> None:
        self.closed = True

    async def read_work_pool(self, _name: str) -> None:  # noqa: PLR6301 - the method of the Prefect client.
        await asyncio.Event().wait()

    async def read_deployment_by_name(self, _name: str) -> None:  # noqa: PLR6301 - the method of the Prefect client.
        await asyncio.Event().wait()


def _refused_in_time() -> bool:
    """Run the bootstrap to its refusal, and return whether the shortened limit ended the step."""
    started = time.monotonic()
    assert bootstrap.main() == 1
    return time.monotonic() - started < 5


def _bootstrap_lines(caplog: pytest.LogCaptureFixture, level: str) -> list[str]:
    """Return the lines of one level that the bootstrap itself logged."""
    records = [record for record in caplog.records if record.name == bootstrap.LOGGER_NAME]
    return [record.getMessage() for record in records if record.levelname == level]


def _refusal_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return _bootstrap_lines(caplog, "ERROR")


def test_a_work_pool_step_that_does_not_end_is_ended_at_its_limit(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    client = _NeverAnswers()
    _bootstrap_before_the_work_pool(monkeypatch)
    monkeypatch.setattr(bootstrap, "get_client", lambda: client)
    monkeypatch.setattr(bootstrap, "WORK_POOL_LIMIT", 0.05)

    with caplog.at_level("DEBUG"):
        assert _refused_in_time()

    assert _refusal_lines(caplog) == [
        "the work pool step did not end within its limit of 0.05 s",
        "refused: work-pool-unavailable",
    ]
    assert client.closed


@pytest.mark.parametrize("step", ["apply", "pull steps"])
def test_a_deployment_step_that_does_not_end_is_ended_at_its_limit(
    step: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """One limit covers the apply and the update of the pull steps, which follows it with a client of its own."""
    client = _NeverAnswers()
    _bootstrap_before_the_work_pool(monkeypatch)
    monkeypatch.setattr(bootstrap, "get_client", lambda: _Context(_Pool(existing_type=PROCESS_POOL_TYPE)))
    monkeypatch.setattr(bootstrap, "service_product_projection", lambda **_connect: _projection(tmp_path))
    monkeypatch.setattr(bootstrap, "DEPLOYMENT_LIMIT", 0.05)
    monkeypatch.setenv(deploy.WORK_POOL_ENV, POOL)
    if step == "apply":
        monkeypatch.setattr(deployment_library, "get_client", lambda: client)
    else:

        async def apply(*_arguments: object, **_settings: object) -> SimpleNamespace:  # noqa: RUF029
            return SimpleNamespace(is_successful=True)

        monkeypatch.setattr(deploy, "apply_deployments", apply)
        monkeypatch.setattr(deploy, "get_client", lambda: client)

    with caplog.at_level("DEBUG"):
        assert _refused_in_time()

    assert _refusal_lines(caplog) == [
        "the deployment step did not end within its limit of 0.05 s",
        "refused: deployment-failed",
    ]
    assert client.closed


def test_the_deploy_command_has_no_limit_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    """`python -m infrahub_sync.service.deploy` calls `main` without an argument, as before."""
    limits: list[float | None] = []

    async def deployed() -> int:  # noqa: RUF029 - replaces a coroutine function.
        return 0

    async def wait_for(awaitable: Coroutine[object, object, int], timeout: float | None) -> int:  # noqa: ASYNC109
        limits.append(timeout)
        return await awaitable

    monkeypatch.setattr(deploy, "_deploy", deployed)
    monkeypatch.setattr(deploy.asyncio, "wait_for", wait_for)

    assert deploy.main() == 0
    assert limits in ([], [None])


class _Context:
    """The asynchronous context of one given client."""

    def __init__(self, client: object) -> None:
        self._client = client

    async def __aenter__(self) -> object:
        return self._client

    async def __aexit__(self, *_details: object) -> None:
        return None


@pytest.mark.parametrize(
    ("step", "limit", "family"),
    [
        ("work pool", "WORK_POOL_LIMIT", "work-pool-unavailable"),
        ("deployment", "DEPLOYMENT_LIMIT", "deployment-failed"),
    ],
)
def test_the_real_prefect_client_is_closed_at_the_limit_of_its_step(  # noqa: PLR0913, PLR0917 - three values and three fixtures.
    step: str,
    limit: str,
    family: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Prefect's own client retries for minutes against a server that accepts connections and never answers."""
    clients: list[Any] = []

    def client() -> Any:  # noqa: ANN401 - the client that Prefect returns.
        clients.append(prefect_client())
        return clients[-1]

    _bootstrap_before_the_work_pool(monkeypatch)
    monkeypatch.setattr(bootstrap, "service_product_projection", lambda **_connect: _projection(tmp_path))
    monkeypatch.setattr(bootstrap, limit, 0.5)
    monkeypatch.setenv(deploy.WORK_POOL_ENV, POOL)
    if step == "work pool":
        monkeypatch.setattr(bootstrap, "get_client", client)
    else:
        monkeypatch.setattr(bootstrap, "get_client", lambda: _Context(_Pool(existing_type=PROCESS_POOL_TYPE)))
        monkeypatch.setattr(deployment_library, "get_client", client)

    # The system accepts the connection for the listener, and nothing answers the request.
    with socket.create_server(("127.0.0.1", 0)) as listener:
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/api"
        with temporary_settings({PREFECT_API_URL: url}), caplog.at_level("INFO"):
            assert _refused_in_time()
        listener.settimeout(5)
        connection, _address = listener.accept()

    assert _refusal_lines(caplog) == [f"the {step} step did not end within its limit of 0.5 s", f"refused: {family}"]
    assert url not in caplog.text
    # The step sent its request, and left neither the client nor its connection open.
    assert [each._client.is_closed for each in clients] == [True]
    with connection:
        connection.settimeout(5)
        received = b"".join(iter(lambda: connection.recv(65536), b""))
    assert b"/api/" in received


# ---------------------------------------------------------------------------
# The line of each step (spec 041, FR-011)
# ---------------------------------------------------------------------------

_LINES = [
    "bucket created",
    "object store refuses a second create-only write",
    "work pool present",
    "product schema converged; the configuration registry is the operator's to fill",
    "deployment applied",
    "scheduled runs requested from the task manager",
]


def _step_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return _bootstrap_lines(caplog, "INFO")


def test_each_step_logs_its_line_in_the_order_of_the_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _converged(monkeypatch, _projection(tmp_path))

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0

    *steps, record, held, schedules = _step_lines(caplog)
    assert steps == _LINES
    assert record == f"bootstrap recorded for Sync version {installed_server_version()} and work pool present"
    assert held.startswith("the setup lock was held for ")
    assert schedules == "schedules handed to the task manager"


def _failing_step(monkeypatch: pytest.MonkeyPatch, projection: ProductProjection, step: str) -> None:
    """Let one step fail with a provider text that holds an address and a credential."""
    _converged(monkeypatch, projection)
    refused = ClientError(_client_error("InternalError", 500), "HeadBucket")

    def fail(*_arguments: object, **_settings: object) -> NoReturn:
        message = f"{PROVIDER_CANARY} at {ENDPOINT_CANARY} using {CREDENTIAL_CANARY}"
        raise RuntimeError(message)

    async def fail_request(*_arguments: object) -> NoReturn:  # noqa: RUF029 - replaces a coroutine function.
        fail()

    if step == "bucket":
        monkeypatch.setattr(bootstrap, "converge_bucket", converge_bucket)
        monkeypatch.setattr(bootstrap, "_s3_client", lambda _arguments: _Bucket(head=refused.response))
    elif step == "create-only check":
        objects = _Objects(put_error=refused, delete_error=refused)
        monkeypatch.setattr(bootstrap, "check_create_only", check_create_only)
        monkeypatch.setattr(bootstrap, "Boto3S3Client", lambda _client: objects)
    elif step == "record":
        monkeypatch.setattr(bootstrap, "write_bootstrap_record", fail)
    else:
        name, failure = {
            "work pool": ("_converge_pool", fail_request),
            "product schema": ("service_product_projection", fail),
            "deployment": ("apply_deployment", fail),
            "scheduled runs": ("_create_scheduled_runs", fail_request),
            "schedules": ("_match_schedules", fail_request),
        }[step]
        monkeypatch.setattr(bootstrap, name, failure)


@pytest.mark.parametrize(
    ("step", "completed"),
    [
        ("bucket", 0),
        ("create-only check", 1),
        ("work pool", 2),
        ("product schema", 3),
        ("deployment", 4),
        ("record", 6),
    ],
)
def test_a_failed_step_leaves_the_lines_of_the_completed_steps_in_the_log(
    step: str, completed: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The last line before the refusal shows how far a setup came."""
    _failing_step(monkeypatch, _projection(tmp_path), step)

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 1

    assert _step_lines(caplog) == _LINES[:completed]


@pytest.mark.parametrize(
    "step",
    [
        "bucket",
        "create-only check",
        "work pool",
        "product schema",
        "deployment",
        "scheduled runs",
        "schedules",
        "record",
    ],
)
def test_the_lines_of_a_failed_step_hold_no_credential_address_or_provider_text(
    step: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _failing_step(monkeypatch, _projection(tmp_path), step)

    with caplog.at_level("DEBUG"):
        bootstrap.main()

    assert [record for record in caplog.records if record.levelno >= logging.WARNING]
    for canary in (PROVIDER_CANARY, ENDPOINT_CANARY, CREDENTIAL_CANARY):
        assert canary not in caplog.text


def test_a_failed_request_for_temporary_keys_logs_no_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """botocore logs this failure itself, with a traceback whose text holds the address of the sign-in server."""
    (tmp_path / "token").write_text("web-identity-token", encoding="utf-8")
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    # Port 1 on loopback refuses at once, and one attempt needs no wait.
    settings = {
        "AWS_CONFIG_FILE": str(tmp_path / "config"),
        "AWS_SHARED_CREDENTIALS_FILE": str(tmp_path / "credentials"),
        "AWS_WEB_IDENTITY_TOKEN_FILE": str(tmp_path / "token"),
        "AWS_ROLE_ARN": "arn:aws:iam::123456789012:role/infrahub-sync",
        "AWS_ENDPOINT_URL_STS": "http://127.0.0.1:1",
        "INFRAHUB_SYNC_S3_ENDPOINT_URL": "http://127.0.0.1:1",
        "INFRAHUB_SYNC_S3_REGION": "eu-west-1",
        "INFRAHUB_SYNC_S3_BUCKET": BUCKET,
    }
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(bootstrap, "OBJECT_STORE_ATTEMPTS", 1)
    monkeypatch.setattr(bootstrap, "check_store_settings", lambda *_arguments, **_settings: None)

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 1

    assert "Refreshing temporary credentials failed" in caplog.text
    assert "refused: object-store-unavailable" in caplog.text
    assert "127.0.0.1" not in caplog.text
    assert "Traceback" not in caplog.text
    assert logging.getLogger("botocore.credentials").filters == []


def test_a_failed_schema_step_sends_no_apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An apply deletes the scheduled runs of the deployment, so a failure that can come first does (research R14)."""
    _failing_step(monkeypatch, _projection(tmp_path), "product schema")
    monkeypatch.setattr(bootstrap, "apply_deployment", lambda **_limit: pytest.fail("the deployment was applied"))

    assert bootstrap.main() == 1
