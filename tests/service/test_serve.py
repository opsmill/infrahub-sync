"""What `build_app` checks first and gives the API, and the setup that `main()` runs (specs 029 and 041)."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess  # noqa: S404 - the start of a real process, with a fixed command.
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import pytest

pytest.importorskip("prefect")
pytest.importorskip("fastapi")

from infrahub_sync.product_store import local_product_projection
from infrahub_sync.service import serve
from infrahub_sync.service.bootstrap import OBJECT_STORE_ACCESS_REFUSED, BootstrapError
from infrahub_sync.service.compatibility import installed_server_version
from infrahub_sync.service.health import DEPENDENCY_NAMES, HealthChecker
from infrahub_sync.service.serve import HealthSettingMissingError, health_checks
from infrahub_sync.service.settings import (
    ADMIN_ACCOUNT_PASSWORD_ENV,
    ENCRYPTION_KEY_ENV,
    HEALTH_CHECK_TIMEOUT_ENV,
    HEALTH_MIN_WORKERS_ENV,
    SESSION_IDLE_SECONDS_ENV,
    WORKER_TOKEN_ENV,
    HealthSettingsError,
)
from infrahub_sync.service.storage import DATABASE_URL_ENV, S3_BUCKET_ENV, S3_ENDPOINT_ENV, S3_REGION_ENV
from tests.helpers.stored_credentials import TEST_ENCRYPTION_KEY_BASE64, set_process_start_settings
from tests.service.serve_process import RECORD_MATCHES, SETUP_NEEDED
from tests.service.setup_database import SETUP_SETTINGS

if TYPE_CHECKING:
    from infrahub_sync.service.health import Check

REPO_ROOT = Path(__file__).resolve().parents[2]
VERSION = installed_server_version()
CLOSED_PREFECT_URL = "http://127.0.0.1:1/api"


async def _run(check: Check) -> None:
    await check()


@pytest.mark.parametrize(("name", "value"), [(HEALTH_CHECK_TIMEOUT_ENV, "0"), (HEALTH_MIN_WORKERS_ENV, "0")])
def test_a_bad_health_setting_stops_build_app_before_the_start_check_and_the_projection(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    calls: list[str] = []

    def start_check(_pool: str) -> None:
        calls.append("start_check")

    def projection_factory() -> object:
        calls.append("projection")
        return object()

    with pytest.raises(HealthSettingsError, match=name):
        serve.build_app(projection_factory=projection_factory, start_check=start_check)

    assert calls == []


def test_main_turns_a_bad_health_setting_into_an_exit_that_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(HEALTH_CHECK_TIMEOUT_ENV, "-7")
    # A Sync API process refuses to start without the stored credential settings (spec 027).
    monkeypatch.setenv(ENCRYPTION_KEY_ENV, TEST_ENCRYPTION_KEY_BASE64)
    monkeypatch.setenv(WORKER_TOKEN_ENV, "worker-token-of-the-serve-test-01")
    monkeypatch.setattr(serve.uvicorn, "run", lambda *_args, **_kwargs: pytest.fail("the server started"))

    with pytest.raises(SystemExit) as stopped:
        serve.main()

    assert HEALTH_CHECK_TIMEOUT_ENV in str(stopped.value.code)
    assert "-7" not in str(stopped.value.code)


def test_build_app_passes_a_health_checker_to_the_api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(ADMIN_ACCOUNT_PASSWORD_ENV, "health-wiring-password-0001")
    projection = local_product_projection(tmp_path.resolve())
    received: dict[str, Any] = {}

    def app_factory(*_args: object, **kwargs: object) -> object:
        received.update(kwargs)
        return object()

    serve.build_app(projection_factory=lambda: projection, start_check=lambda _pool: None, app_factory=app_factory)

    assert isinstance(received["health_checker"], HealthChecker)


def test_a_component_without_a_usable_setting_reports_down_instead_of_stopping_start_up() -> None:
    """Only a test reaches this: in a served process the projection refuses the same settings first."""
    checks = health_checks({S3_ENDPOINT_ENV: "not a url"}, 3, None)

    assert tuple(check.name for check in checks) == DEPENDENCY_NAMES
    for check in checks:
        with pytest.raises(HealthSettingMissingError):
            asyncio.run(_run(check.check))


def test_usable_settings_build_a_check_for_each_component() -> None:
    environ = {DATABASE_URL_ENV: "postgresql://sync@db.invalid/sync", S3_BUCKET_ENV: "sync"}

    checks = health_checks(environ, 3, "http://prefect.invalid/api")

    assert tuple(check.name for check in checks) == DEPENDENCY_NAMES
    assert all(getattr(check.check, "__qualname__", "").split(".")[0] != "_missing_setting_check" for check in checks)


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Record the setup, the product store and the server of a start of `main()` on the real `build_app`."""
    events: list[str] = []
    build_app = serve.build_app

    def setup(work_pool: str) -> None:
        # As the steps of the real setup do: this call fails when an event loop already runs.
        asyncio.run(asyncio.sleep(0))
        events.append(f"setup of {work_pool}")

    def projection_factory() -> object:
        events.append("product store")
        return local_product_projection(tmp_path.resolve())

    def build(**options: Any) -> object:  # noqa: ANN401 - the factories that `build_service` passes on.
        return build_app(**{**options, "projection_factory": projection_factory})

    set_process_start_settings(monkeypatch)
    monkeypatch.setenv(ADMIN_ACCOUNT_PASSWORD_ENV, "start-of-main-password-0001")
    monkeypatch.setenv("INFRAHUB_SYNC_SERVICE_WORK_POOL", "team-pool")
    monkeypatch.setattr(serve, "ensure_setup", setup)
    monkeypatch.setattr(serve, "build_app", build)
    monkeypatch.setattr(serve.uvicorn, "run", lambda *_args, **_kwargs: events.append("server"))
    return events


def test_main_ends_the_setup_before_it_opens_the_product_store_and_serves(start: list[str]) -> None:
    serve.main()

    assert start == ["setup of team-pool", "product store", "server"]


def test_main_reports_a_failed_setup_in_one_line_and_starts_no_server(
    start: list[str], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(_work_pool: str) -> NoReturn:
        raise BootstrapError(OBJECT_STORE_ACCESS_REFUSED)

    monkeypatch.setattr(serve, "ensure_setup", refuse)
    # The Sync API gives no line to the root logger, where `caplog` reads.
    logging.getLogger("infrahub_sync").addHandler(caplog.handler)

    with pytest.raises(SystemExit) as stopped:
        serve.main()

    assert stopped.value.code == 1
    (line,) = [record for record in caplog.records if OBJECT_STORE_ACCESS_REFUSED in record.getMessage()]
    assert (line.levelname, line.getMessage(), line.exc_info) == ("ERROR", "refused: object-store-access-refused", None)
    assert start == []


def _start_process(arguments: list[str], home: Path, settings: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run one Sync API process that reaches no service, with no setting of the host."""
    environment = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "PREFECT_HOME": str(home / "prefect"),
        "PYTHONPATH": str(REPO_ROOT),
        **SETUP_SETTINGS,
        # Port 1 on loopback refuses at once.
        S3_ENDPOINT_ENV: "http://127.0.0.1:1",
        S3_REGION_ENV: "us-east-1",
        # Without keys, the S3 client asks the network for temporary ones.
        "AWS_ACCESS_KEY_ID": "process-test-access-key",
        "AWS_SECRET_ACCESS_KEY": "process-test-secret-key",
        ADMIN_ACCOUNT_PASSWORD_ENV: "start-of-process-password-0001",
        ENCRYPTION_KEY_ENV: TEST_ENCRYPTION_KEY_BASE64,
        WORKER_TOKEN_ENV: "worker-token-of-the-process-test-01",
        **settings,
    }
    return subprocess.run(  # noqa: S603 - a fixed command.
        [sys.executable, "-m", *arguments],
        env=environment,
        cwd=home,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def test_a_process_whose_setup_fails_prints_its_failure_family_once_and_ends_with_status_1(tmp_path: Path) -> None:
    ended = _start_process(["infrahub_sync.service.serve"], tmp_path, {"PREFECT_API_URL": CLOSED_PREFECT_URL})

    assert ended.returncode == 1
    assert ended.stdout + ended.stderr == "ERROR | infrahub-sync | refused: product-store-unavailable\n"


@pytest.mark.parametrize(
    ("kind", "settings", "first_lines"),
    [
        pytest.param(
            SETUP_NEEDED,
            {"PREFECT_API_URL": CLOSED_PREFECT_URL},
            [
                "INFO | infrahub-sync | bucket created",
                "INFO | infrahub-sync | object store refuses a second create-only write",
                "INFO | infrahub-sync | work pool created",
                "INFO | infrahub-sync | product schema converged; the configuration registry is the operator's to fill",
                "INFO | infrahub-sync | deployment applied",
                "INFO | infrahub-sync | scheduled runs requested from the task manager",
                f"INFO | infrahub-sync | bootstrap recorded for Sync version {VERSION} and work pool team-pool",
            ],
            id=SETUP_NEEDED,
        ),
        pytest.param(
            RECORD_MATCHES,
            # Without the address of Prefect, which only a setup requires, and without a server that Prefect starts.
            {"PREFECT_SERVER_ALLOW_EPHEMERAL_MODE": "false"},
            [
                f"INFO | infrahub-sync | bootstrap record matches Sync version {VERSION} and work pool team-pool",
                # The start module logs this one: under `python -m`, its module name is `__main__`.
                "WARNING | infrahub-sync | health check has no usable setting component=task_manager",
            ],
            id=RECORD_MATCHES,
        ),
    ],
)
def test_a_process_prints_each_line_once_in_the_documented_format(
    tmp_path: Path, kind: str, settings: dict[str, str], first_lines: list[str]
) -> None:
    """The format of `docs/docs/deploy/observe/logs.mdx` holds before, during and after the setup (spec 041)."""
    ended = _start_process(["tests.service.serve_process", kind, str(tmp_path / "product")], tmp_path, settings)

    assert ended.returncode == 0, ended.stderr
    lines = (ended.stdout + ended.stderr).splitlines()
    assert lines[: len(first_lines)] == first_lines
    assert any("health check failed component=database" in line for line in lines)
    assert [line for line in lines if not re.fullmatch(r"(INFO|WARNING|ERROR) \| infrahub-sync \| \S.*", line)] == []
    assert len(lines) == len(set(lines))


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        pytest.param(ENCRYPTION_KEY_ENV, None, id="encryption-key-unset"),
        pytest.param(WORKER_TOKEN_ENV, None, id="worker-token-unset"),
        pytest.param(HEALTH_CHECK_TIMEOUT_ENV, "0", id="health-check-limit"),
        pytest.param(ADMIN_ACCOUNT_PASSWORD_ENV, None, id="admin-password-unset"),
        pytest.param(SESSION_IDLE_SECONDS_ENV, "7", id="idle-period"),
    ],
)
def test_a_setting_that_is_refused_before_the_start_check_runs_no_setup(
    start: list[str], monkeypatch: pytest.MonkeyPatch, variable: str, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv(variable)
    else:
        monkeypatch.setenv(variable, value)

    with pytest.raises(SystemExit) as stopped:
        serve.main()

    assert variable in str(stopped.value.code)
    assert start == []
