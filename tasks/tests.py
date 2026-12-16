import importlib.util
import os
import re
import shlex
import tempfile
from pathlib import Path

from invoke import Context, Exit, task

NAMESPACE = "INFRAHUB-SYNC-TEST"
CURRENT_DIRECTORY = Path(__file__).parent.resolve()
MAIN_DIRECTORY = CURRENT_DIRECTORY.parent
# The tests that need nothing outside this computer: the unit tier. `addopts` in `pyproject.toml`
# holds the same expression, so a bare `pytest` runs the same tests (spec 031, FR-070).
OFFLINE_MARKERS = "not integration and not smoke and not docker and not compose"
# The runtimes of the `service` extra. The base install has none of them, so the tests of the Sync
# service, which import them at the top of each module, are not collected there.
SERVICE_RUNTIMES = ("boto3", "fastapi", "prefect", "psycopg", "uvicorn")


def _service_runtimes_installed() -> bool:
    """Return whether every runtime of the `service` extra can be imported."""
    return all(importlib.util.find_spec(name) is not None for name in SERVICE_RUNTIMES)


# ----------------------------------------------------------------------------
# Tests tasks
# ----------------------------------------------------------------------------


@task(
    help={
        "workers": "Number of pytest-xdist worker processes, or `auto` for one per CPU, or `0` to run in one process."
    }
)
def tests_unit(context: Context, workers: str = "auto") -> None:  # noqa: PT028 - an Invoke task, not a test
    """Run tests excluding the integration, smoke, Docker and Compose markers.

    The tests run in parallel through pytest-xdist, one worker per CPU by default, so that the
    unit tier of CI stays well inside its time limit as the suite grows. Pass `--workers 0` to run
    them in one process, for example to debug a test that depends on another. Without the runtimes
    of the `service` extra (the base install), the tests of the Sync service are not collected.
    """
    command = f'pytest -m "{OFFLINE_MARKERS}" -n {shlex.quote(workers)}'
    if not _service_runtimes_installed():
        command += " --ignore=tests/service --ignore=tests/runtime_schema/test_worker_path.py"
    with context.cd(MAIN_DIRECTORY):
        context.run(command, pty=True)


@task
def tests_integration(context: Context) -> None:
    """Run integration tests against a live Infrahub.

    Each test family skips when its settings are missing; see
    dev/guidelines/testing-tiers.md#integration.
    """
    with context.cd(MAIN_DIRECTORY):
        context.run("pytest -m integration", pty=True)


@task
def tests_product_store_postgresql(context: Context) -> None:
    """Run the PostgreSQL integration tests of the product store, the admission race, the write lock and the pre-heat.

    Requires ``PRODUCT_STORE_TEST_POSTGRESQL_DSN`` and ``APPLY_GUARD_TEST_POSTGRESQL_DSN``; both may
    name the same disposable server. Plain ``pytest -m integration`` skips these tests when the
    driver or server is missing; this task turns every skip, an unset DSN, and an empty selection
    into a failure. See dev/guidelines/testing-tiers.md.
    """
    for name in ("PRODUCT_STORE_TEST_POSTGRESQL_DSN", "APPLY_GUARD_TEST_POSTGRESQL_DSN"):
        if not os.environ.get(name):
            print(f"{name} is not set; refusing to run without a PostgreSQL server.")
            raise Exit(code=1)
    _run_integration_without_skips(
        context,
        "tests/product_store tests/service/test_apply_versus_verify_race.py "
        "tests/integration/test_apply_guard_integration.py tests/integration/test_adapter_preheat_postgresql.py",
        "PostgreSQL product-store check",
    )


@task
def tests_maintained_adapters(context: Context) -> None:
    """Run the release check over the list of maintained adapters (`infrahub_sync/maintained_adapters.json`).

    The check reads each listed adapter from GitHub and the requirements of its locked wheels from the
    default package index, and fails when this Sync release would refuse a run of a listed version. It
    reads and writes nothing else. A skip, for example of a missing runtime of the `service` extra,
    and an empty selection fail the task. See RELEASING.md, step 3 of a release.
    """
    _run_integration_without_skips(
        context, "tests/test_maintained_adapters_release_check.py", "Maintained adapters release check"
    )


def _run_integration_without_skips(context: Context, paths: str, label: str) -> None:
    """Run the `integration` tests of ``paths``; fail on a failed test, a skip or an empty selection."""
    with tempfile.TemporaryDirectory() as directory:
        report = Path(directory) / "junit.xml"
        with context.cd(MAIN_DIRECTORY):
            result = context.run(
                f"pytest -m integration {paths} "
                f"-p no:cacheprovider -q --no-cov -rs --junitxml={shlex.quote(str(report))}",
                warn=True,
                pty=True,
            )
        if result is None or not result.ok:
            raise Exit(code=result.return_code if result else 1)
        # The report is our own pytest's; read the suite counters from its first element.
        suite = re.search(r"<testsuite\b[^>]*>", report.read_text(encoding="utf-8"))
        attributes = dict(re.findall(r'(\w+)="(\d+)"', suite.group(0))) if suite else {}
        tests = int(attributes.get("tests", 0))
        skipped = int(attributes.get("skipped", 0))
    if tests == 0 or skipped:
        print(f"{label} selected {tests} tests and skipped {skipped}; a run needs at least one test and no skips.")
        raise Exit(code=1)


@task(name="all")
def tests_all(context: Context) -> None:
    """Run the unit tests, then the integration tests."""
    tests_unit(context)
    tests_integration(context)
