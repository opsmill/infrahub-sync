"""The routing of build jobs to the dedicated build worker (spec 031, T208; FR-068c, FR-074).

Build jobs are flow runs of a second deployment of the service flow, bound to the work pool of
``INFRAHUB_SYNC_BUILD_WORK_POOL`` (default ``infrahub-sync-build``): bootstrap creates that pool, the
deploy step applies the deployment, the Sync API submits each build job and each check to it, and the
liveness reconciler reads the workers of that pool for build jobs. A worker started with
``--role sync`` refuses to start when its environment sets a build network setting. The admission
rules of each role are tested in ``tests/service/test_service_worker_admission.py``.
"""

from __future__ import annotations

from asyncio import sleep
from datetime import datetime, timedelta, timezone
from functools import partial
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")

from infrahub_sync.product_store import WORKER_LOST_CAUSE, NewBuildJob, local_product_projection
from infrahub_sync.service import bootstrap, deploy, worker
from infrahub_sync.service.liveness import LivenessPolicy, RunLivenessReconciler
from infrahub_sync.service.orchestration import (
    BUILD_DEFINITION,
    SERVICE_DEFINITION,
    PoolStatus,
    PoolWorker,
    PrefectOrchestration,
    build_job_parameters,
)
from infrahub_sync.service.settings import BUILD_WORK_POOL_ENV, AdapterSettingsError, build_work_pool
from infrahub_sync.service.start_check import StartRefusedError, check_bootstrap_record

if TYPE_CHECKING:
    from pathlib import Path

    from typing_extensions import Self

    from infrahub_sync.product_store import ProductProjection
    from infrahub_sync.service.orchestration import ServiceOrchestration

_T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
_BUILD_WORKER = "6d1f6f7e-0000-4000-8000-0000000000b1"
_SYNC_WORKER = "6d1f6f7e-0000-4000-8000-0000000000a1"


# --- The build deployment ---------------------------------------------------------------------------


def test_the_build_deployment_is_a_second_deployment_of_the_service_flow() -> None:
    assert (BUILD_DEFINITION.flow_name, BUILD_DEFINITION.entrypoint) == (
        SERVICE_DEFINITION.flow_name,
        SERVICE_DEFINITION.entrypoint,
    )
    assert BUILD_DEFINITION.deployment_name == "build"
    assert BUILD_DEFINITION.key != SERVICE_DEFINITION.key


@pytest.mark.parametrize(
    ("value", "expected"), [(None, "infrahub-sync-build"), ("", "infrahub-sync-build"), ("b", "b")]
)
def test_the_build_work_pool_has_a_default(value: str | None, expected: str) -> None:
    assert build_work_pool({} if value is None else {BUILD_WORK_POOL_ENV: value}) == expected


@pytest.mark.parametrize("configured", [None, " ", "infrahub-sync-build"])
def test_deploy_refuses_a_shared_work_pool_before_contacting_prefect(
    monkeypatch: pytest.MonkeyPatch, configured: str | None
) -> None:
    monkeypatch.setenv(deploy.WORK_POOL_ENV, "infrahub-sync-build")
    if configured is None:
        monkeypatch.delenv(BUILD_WORK_POOL_ENV, raising=False)
    else:
        monkeypatch.setenv(BUILD_WORK_POOL_ENV, configured)
    with pytest.raises(AdapterSettingsError, match="must name different Prefect work pools"):
        deploy.main()


class _Executor:
    """Records the definition of each submission in ``submitted``, without Prefect."""

    def __init__(self, submitted: list[tuple[str, dict[str, object]]]) -> None:
        self.submitted = submitted

    async def submit(self, definition: Any, parameters: dict[str, object], *, idempotency_key: str) -> Any:  # noqa: ANN401
        del idempotency_key
        await sleep(0)
        self.submitted.append((definition.key, parameters))
        return SimpleNamespace(id="11111111-1111-1111-1111-111111111111", status=_scheduled)


async def _scheduled() -> str:
    await sleep(0)
    return "scheduled"


@pytest.mark.parametrize(
    ("parameters", "definition"),
    [
        (build_job_parameters("build-1"), BUILD_DEFINITION.key),
        ({"run_id": "run-1", "stage": "plan", "config_id": "c", "registry_version": 1}, SERVICE_DEFINITION.key),
        ({"schedule_id": "s-1", "stage": "sync"}, SERVICE_DEFINITION.key),
    ],
    ids=["build-job", "stage", "schedule"],
)
async def test_the_sync_api_submits_a_build_job_to_the_build_deployment_and_a_run_to_the_service_one(
    parameters: dict[str, object], definition: str
) -> None:
    submitted: list[tuple[str, dict[str, object]]] = []
    gateway = PrefectOrchestration(cast("Any", object()), lambda _client: cast("Any", _Executor(submitted)))

    await gateway.submit(parameters, idempotency_key="key-1")

    assert submitted == [(definition, parameters)]


# --- Deploy and bootstrap ---------------------------------------------------------------------------


class _Deployments:
    """A Prefect client with one deployment for each name, and no pull step."""

    def __init__(self) -> None:
        self.read: list[str] = []

    async def read_deployment_by_name(self, name: str) -> Any:  # noqa: ANN401 - Prefect model stand-in
        self.read.append(name)
        return SimpleNamespace(id=name, pull_steps=[])

    async def update_deployment(self, *_args: object, **_kwargs: object) -> None:  # noqa: PLR6301
        msg = "an empty pull step list is not rewritten"
        raise AssertionError(msg)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


@pytest.mark.parametrize(("value", "pool"), [(None, "infrahub-sync-build"), ("builds", "builds")])
async def test_the_deploy_step_applies_the_build_deployment_on_the_build_pool(
    monkeypatch: pytest.MonkeyPatch, value: str | None, pool: str
) -> None:
    applied: list[tuple[list[str], str]] = []

    async def apply(definitions: Any, *, work_pool_name: str) -> Any:  # noqa: ANN401
        await sleep(0)
        applied.append(([definition.key for definition in definitions], work_pool_name))
        return SimpleNamespace(is_successful=True)

    client = _Deployments()
    monkeypatch.setenv(deploy.WORK_POOL_ENV, "service-pool")
    if value is None:
        monkeypatch.delenv(BUILD_WORK_POOL_ENV, raising=False)
    else:
        monkeypatch.setenv(BUILD_WORK_POOL_ENV, value)
    monkeypatch.setattr(deploy, "apply_deployments", apply)
    monkeypatch.setattr(deploy, "get_client", lambda: client)

    assert await deploy._deploy() == 0

    assert applied == [([SERVICE_DEFINITION.key], "service-pool"), ([BUILD_DEFINITION.key], pool)]
    assert sorted(client.read) == sorted([SERVICE_DEFINITION.key, BUILD_DEFINITION.key])


async def test_bootstrap_creates_the_service_pool_and_the_build_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    converged: list[str] = []

    async def converge(_client: Any, name: str) -> bool:  # noqa: ANN401
        await sleep(0)
        converged.append(name)
        return True

    monkeypatch.setattr(bootstrap, "converge_work_pool", converge)
    monkeypatch.setattr(bootstrap, "get_client", _Deployments)

    assert await bootstrap._converge_pool("service-pool", "infrahub-sync-build") is True
    assert converged == ["service-pool", "infrahub-sync-build"]


def test_bootstrap_names_the_build_pool_of_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pools: list[tuple[str, ...]] = []

    def record(*names: str) -> Any:  # noqa: ANN401 - the coroutine that `asyncio.run` receives
        pools.append(names)
        return SimpleNamespace(close=lambda: None)

    monkeypatch.setenv(BUILD_WORK_POOL_ENV, "builds")
    monkeypatch.setattr(bootstrap.boto3, "client", lambda *_arguments, **_settings: object())
    monkeypatch.setattr(bootstrap, "s3_client_arguments", lambda _environ: {"endpoint_url": None, "region_name": None})
    monkeypatch.setattr(bootstrap, "s3_key_prefix", lambda _environ: "")
    monkeypatch.setattr(bootstrap, "converge_bucket", lambda *_arguments: False)
    monkeypatch.setattr(bootstrap, "check_store_settings", lambda *_arguments, **_settings: None)
    monkeypatch.setattr(bootstrap, "check_create_only", lambda *_arguments: None)
    monkeypatch.setattr(bootstrap, "_required", lambda _name: "service-pool")
    monkeypatch.setattr(bootstrap, "apply_deployment", lambda: 0)
    monkeypatch.setattr(bootstrap, "service_product_projection", lambda: local_product_projection(tmp_path))
    monkeypatch.setattr(bootstrap, "_converge_pool", record)

    def finish(coroutine: Any) -> bool:  # noqa: ANN401 - a coroutine or the record above
        coroutine.close()
        return False

    monkeypatch.setattr(bootstrap.asyncio, "run", finish)

    assert bootstrap.main() == 0

    assert pools == [("service-pool", "builds")]


# --- The roles of the worker ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "variable",
    ["INFRAHUB_SYNC_BUILD_INDEX_URL", "INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS", "INFRAHUB_SYNC_BUILD_NETRC_FILE"],
)
def test_a_sync_worker_with_a_build_network_setting_refuses_to_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], variable: str
) -> None:
    value = "/run/secrets/value-of-the-setting-4e1b"
    monkeypatch.setenv(variable, value)
    monkeypatch.setattr(worker, "install_custom_ca_bundle", lambda: None)
    checked: list[str] = []

    assert worker.main(["--pool", "service-pool"], start_check=checked.append) == 1

    error = capsys.readouterr().err
    assert variable in error
    assert value not in error
    assert checked == [], "the worker refuses before it reads the bootstrap record"


def test_a_build_worker_starts_with_the_build_network_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFRAHUB_SYNC_BUILD_NETRC_FILE", "/run/secrets/build-netrc")
    monkeypatch.setattr(worker, "install_custom_ca_bundle", lambda: None)

    def refuse(_pool: str) -> None:
        # Stops the start after the check of the role, before a worker is built.
        raise StartRefusedError

    assert worker.main(["--pool", "infrahub-sync-build", "--role", "build"], start_check=refuse) == 1


def test_an_empty_build_network_setting_does_not_stop_a_sync_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFRAHUB_SYNC_BUILD_INDEX_URL", "")
    monkeypatch.setattr(worker, "install_custom_ca_bundle", lambda: None)
    checked: list[str] = []

    def refuse(pool: str) -> None:
        checked.append(pool)
        raise StartRefusedError

    assert worker.main(["--pool", "service-pool", "--role", "sync"], start_check=refuse) == 1
    assert checked == ["service-pool"]


def test_the_role_is_sync_or_build(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        worker.main(["--pool", "p", "--role", "other"])
    assert "--role" in capsys.readouterr().err


def test_a_build_worker_checks_the_version_of_the_bootstrap_record_and_not_its_pool() -> None:
    check = worker.start_check_of("build")
    assert isinstance(check, partial)
    assert check.func is check_bootstrap_record
    assert check.keywords == {"pool_checked": False}
    assert worker.start_check_of("sync") is check_bootstrap_record


def test_a_record_of_the_service_pool_lets_a_build_worker_start(tmp_path: Path) -> None:
    projection = local_product_projection(tmp_path)
    projection.write_bootstrap_record("3.0.0a5", "service-pool")

    def connect(_environ: object) -> Any:  # noqa: ANN401
        import sqlite3

        return sqlite3.connect(tmp_path / "product-records.sqlite3")

    check_bootstrap_record(
        "infrahub-sync-build", environ={}, connect=connect, sync_version=lambda: "3.0.0a5", pool_checked=False
    )
    with pytest.raises(StartRefusedError):
        check_bootstrap_record("infrahub-sync-build", environ={}, connect=connect, sync_version=lambda: "3.0.0a5")
    with pytest.raises(StartRefusedError):
        check_bootstrap_record(
            "infrahub-sync-build", environ={}, connect=connect, sync_version=lambda: "3.0.0a6", pool_checked=False
        )


# --- The liveness of build jobs ---------------------------------------------------------------------


class _Pools:
    def __init__(self, pools: dict[str, PoolStatus]) -> None:
        self.pools = pools
        self.read: list[str] = []

    async def pool_status(self, work_pool_name: str, _now: datetime) -> PoolStatus:
        self.read.append(work_pool_name)
        return self.pools[work_pool_name]


def _pool(*workers: str, now: datetime) -> PoolStatus:
    return PoolStatus(
        detail_available=True,
        queue_depth=0,
        observed_at=now,
        workers=tuple(
            PoolWorker(worker_id=identity, status="online", last_heartbeat=now, heartbeat_interval_seconds=30)
            for identity in workers
        ),
    )


def _building(projection: ProductProjection, worker_identity: str) -> str:
    projection.create_build_job(
        NewBuildJob(
            build_job_id="build-1",
            source_kind="archive",
            reason="the liveness of build jobs",
            requested_by="account-admin",
            archive_sha256="a" * 64,
        ),
        now=_T0,
    )
    projection.take_build_job("build-1", worker_identity=worker_identity, time_limit_seconds=600, now=_T0)
    return "build-1"


@pytest.mark.parametrize(
    ("build_pool_workers", "state"),
    [((_BUILD_WORKER,), "building"), ((), "failed")],
    ids=["build-worker-live", "build-worker-gone"],
)
async def test_the_reconciler_reads_the_workers_of_the_build_pool_for_build_jobs(
    tmp_path: Path, build_pool_workers: tuple[str, ...], state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    projection = local_product_projection(tmp_path)
    build_job_id = _building(projection, _BUILD_WORKER)
    now = _T0 + timedelta(seconds=60)
    monkeypatch.setattr("infrahub_sync.product_store.store.SQLiteRunStore._build_time", lambda *_: now)
    # The service pool holds a live worker with the identity of the build worker: it is not read for builds.
    pools = _Pools(
        {
            "service-pool": _pool(_SYNC_WORKER, _BUILD_WORKER, now=now),
            "infrahub-sync-build": _pool(*build_pool_workers, now=now),
        }
    )
    reconciler = RunLivenessReconciler(
        projection,
        cast("ServiceOrchestration", pools),
        LivenessPolicy(admission_ttl_seconds=300, stall_threshold_seconds=30.0, cadence_seconds=5.0),
        "service-pool",
        clock=lambda: now,
        build_waiting_limit=1800,
        build_work_pool_name="infrahub-sync-build",
    )

    await reconciler.reconcile_once()

    job = projection.read_build_job(build_job_id)
    assert job is not None
    assert job.state == state
    if state == "failed":
        assert job.cause == WORKER_LOST_CAUSE
    assert pools.read == ["service-pool", "infrahub-sync-build"]
