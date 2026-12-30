"""The lock of the setup on a PostgreSQL server (spec 041, FR-007, FR-008, FR-009, FR-012).

The product database, its sessions, its locks and the schema step are real. The object store and
Prefect are replaced. Each step is recorded, so a test can hold a setup in the middle of one. Two
processes are two threads here: each one has a PostgreSQL session of its own, and PostgreSQL grants
the lock to a session.

Every case needs a server at ``PRODUCT_STORE_TEST_POSTGRESQL_DSN`` (``-m integration``), and works in a
generated schema; see ``tests/product_store/postgresql_isolation``. The number of the lock contains
the name of the schema, so a lock of these tests blocks no other test.
"""

from __future__ import annotations

import contextvars
import subprocess  # noqa: S404 - a fixed interpreter runs a fixed inline script.
import sys
import threading
import time
from contextlib import closing
from functools import partial
from itertools import starmap
from typing import TYPE_CHECKING, Any, NamedTuple

import pytest

pytest.importorskip("boto3")
pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("psycopg")

import psycopg
from prefect.settings import PREFECT_API_URL, temporary_settings
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from infrahub_sync.product_store import (
    ProductStoreProviderError,
    read_bootstrap_record,
    read_setup_hash,
    write_bootstrap_record,
)
from infrahub_sync.product_store.models import BootstrapRecord
from infrahub_sync.service import bootstrap
from infrahub_sync.service.bootstrap import BootstrapError, compute_setup_hash, connect_for_setup, ensure_setup
from infrahub_sync.service.compatibility import installed_server_version
from infrahub_sync.service.storage import service_product_projection
from tests.product_store.postgresql_isolation import postgresql_schema_fixture

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from tests.product_store.postgresql_isolation import IsolatedSchema

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]

_postgresql_schema = postgresql_schema_fixture("the lock of the setup")

POOL = "team-pool"
PREFECT_URL = "http://127.0.0.1:1/api"
SETTINGS = {
    "INFRAHUB_SYNC_SERVICE_WORK_POOL": POOL,
    "INFRAHUB_SYNC_S3_BUCKET": "artifacts",
    # Prefect reads its address from the environment only in a process of its own.
    "PREFECT_API_URL": PREFECT_URL,
    # The projection builds a client with these, and sends no request.
    "INFRAHUB_SYNC_S3_ENDPOINT_URL": "http://127.0.0.1:1",
    "INFRAHUB_SYNC_S3_REGION": "eu-west-1",
    "AWS_ACCESS_KEY_ID": "setup-key",
    "AWS_SECRET_ACCESS_KEY": "setup-secret",
}
STEPS = ["object store", "work pool", "product schema", "deployment", "scheduled runs"]
# How long a test waits for another thread, in seconds.
TIME_LIMIT = 30.0
SHORT_WAIT = 0.5

# The sessions that hold the lock of the setup of the current schema, or wait for it.
_LOCK_SESSIONS = """
SELECT a.pid, l.granted, a.state, a.xact_start IS NOT NULL
FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid
WHERE l.locktype = 'advisory' AND l.objsubid = 1
  AND l.database = (SELECT oid FROM pg_database WHERE datname = current_database())
  AND ((l.classid::bigint << 32) | l.objid::bigint)
    = hashtextextended('infrahub_sync.service.setup.' || current_schema(), 0)
"""


class _LockSession(NamedTuple):
    pid: int
    granted: bool
    state: str
    in_transaction: bool


class _Deployment:
    """One product database, with the steps of each setup that ran on it.

    `during` holds, by step, a function that the step calls, for example to hold the setup there.
    """

    def __init__(self, schema: IsolatedSchema) -> None:
        self.dsn = schema.dsn
        self.steps: list[str] = []
        self.during: dict[str, Callable[[], None]] = {}

    def step(self, name: str) -> None:
        self.steps.append(name)
        if name in self.during:
            self.during[name]()

    def lock_sessions(self) -> list[_LockSession]:
        """Return the sessions that hold the lock of the setup, or wait for it."""
        with psycopg.connect(self.dsn, autocommit=True) as observer:
            return list(starmap(_LockSession, observer.execute(_LOCK_SESSIONS).fetchall()))

    def holder(self) -> _LockSession:
        (session,) = [session for session in self.lock_sessions() if session.granted]
        return session

    def wait_for_a_waiting_session(self) -> _LockSession:
        """Return the session that waits for the lock, once one does."""
        deadline = time.monotonic() + TIME_LIMIT
        while time.monotonic() < deadline:
            waiting = [session for session in self.lock_sessions() if not session.granted]
            if waiting:
                return waiting[0]
            time.sleep(0.02)
        pytest.fail("no session waited for the lock of the setup")

    def end_the_session(self, session: _LockSession) -> None:
        """Let PostgreSQL end one session, as a restart of the server does."""
        with psycopg.connect(self.dsn, autocommit=True) as administrator:
            administrator.execute("SELECT pg_terminate_backend(%s, 5000)", (session.pid,))

    def end_the_session_of_the_lock(self) -> None:
        self.end_the_session(self.holder())

    def stored(self) -> tuple[str, str, str | None] | None:
        """Return the version, the work pool and the hash that the database holds, or None without a record."""
        with closing(connect_for_setup(self.dsn)) as connection:
            record = read_bootstrap_record(connection)
            setup_hash = read_setup_hash(connection)
        return None if record is None else (record.sync_version, record.work_pool, setup_hash)

    def set_up(self) -> None:
        """Complete one setup, and forget its steps."""
        ensure_setup(POOL)
        self.steps.clear()


@pytest.fixture(name="deployment")
def _deployment(_postgresql_schema: IsolatedSchema, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Deployment]:
    """An empty product database, and the replaced object store and Prefect."""
    _postgresql_schema.reset()
    deployment = _Deployment(_postgresql_schema)
    monkeypatch.setenv("INFRAHUB_SYNC_DATABASE_URL", deployment.dsn)
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)

    def request(step: str) -> Callable[..., Any]:
        async def answer(*_arguments: object) -> bool:  # noqa: RUF029 - replaces a coroutine function.
            deployment.step(step)
            return False

        return answer

    def converge_product_schema(**connect: Any) -> object:  # noqa: ANN401 - the arguments of the replaced function.
        projection = service_product_projection(**connect)
        deployment.step("product schema")
        return projection

    monkeypatch.setattr(bootstrap, "service_product_projection", converge_product_schema)
    monkeypatch.setattr(bootstrap, "_s3_client", lambda _arguments: object())
    monkeypatch.setattr(bootstrap, "check_store_settings", lambda *_arguments: None)
    monkeypatch.setattr(bootstrap, "converge_bucket", lambda *_arguments: deployment.step("object store") or False)
    monkeypatch.setattr(bootstrap, "check_create_only", lambda *_arguments: None)
    monkeypatch.setattr(bootstrap, "_converge_pool", request("work pool"))
    monkeypatch.setattr(bootstrap, "apply_deployment", lambda **_limit: deployment.step("deployment") or 0)
    monkeypatch.setattr(bootstrap, "_create_scheduled_runs", request("scheduled runs"))
    monkeypatch.setattr(bootstrap, "_match_schedules", request("schedules"))
    with temporary_settings({PREFECT_API_URL: PREFECT_URL}):
        yield deployment


class _Process:
    """One start of the Sync API, or one bootstrap command, in a thread of its own."""

    def __init__(self, run: Callable[[], object]) -> None:
        self.result: object = None
        self.failure: Exception | None = None
        self._run = run
        self._thread = threading.Thread(target=contextvars.copy_context().run, args=(self._start,), daemon=True)
        self._thread.start()

    def _start(self) -> None:
        try:
            self.result = self._run()
        except Exception as failure:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            self.failure = failure

    def ended(self) -> _Process:
        """Wait until the process ended, and return it."""
        self._thread.join(TIME_LIMIT)
        assert not self._thread.is_alive(), "the process did not end in time"
        return self


def _sync_api() -> _Process:
    return _Process(lambda: ensure_setup(POOL))


def _command() -> _Process:
    return _Process(bootstrap.main)


class _Gate:
    """Hold one setup in a step, until the test opens the gate."""

    def __init__(self) -> None:
        self.reached = threading.Event()
        self._opened = threading.Event()

    def __call__(self) -> None:
        if not self.reached.is_set():
            self.reached.set()
            assert self._opened.wait(TIME_LIMIT), "the test did not open the gate"

    def open(self) -> None:
        self._opened.set()

    def wait(self) -> None:
        assert self.reached.wait(TIME_LIMIT), "no setup reached the gate"


def _shorten_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bootstrap, "connect_for_setup", partial(connect_for_setup, lock_wait_limit=SHORT_WAIT))


# --- The limits of a session (FR-008) --------------------------------------------------------------


def test_a_blocked_statement_ends_at_its_limit(deployment: _Deployment) -> None:
    deployment.set_up()

    with (
        psycopg.connect(deployment.dsn) as other,
        closing(connect_for_setup(deployment.dsn, statement_limit=0.5)) as connection,
    ):
        other.execute("LOCK TABLE bootstrap_record IN ACCESS EXCLUSIVE MODE")
        started = time.monotonic()
        with pytest.raises(ProductStoreProviderError) as refusal:
            read_bootstrap_record(connection)
        duration = time.monotonic() - started

    assert refusal.value.sqlstate == "57014"
    assert 0.4 < duration < 5


def test_the_limits_stay_set_after_a_read(deployment: _Deployment) -> None:
    """Each read is rolled back, and a rollback takes back a setting that was not committed."""
    with closing(connect_for_setup(deployment.dsn)) as connection:
        read_bootstrap_record(connection)
        cursor = connection.cursor()
        settings = {}
        for name in (
            "statement_timeout",
            "lock_timeout",
            "tcp_keepalives_idle",
            "tcp_keepalives_interval",
            "tcp_keepalives_count",
        ):
            cursor.execute("SELECT current_setting(%s)", (name,))
            (settings[name],) = cursor.fetchone() or ()

    assert settings == {
        "statement_timeout": "40s",
        "lock_timeout": "35s",
        "tcp_keepalives_idle": "10",
        "tcp_keepalives_interval": "5",
        "tcp_keepalives_count": "3",
    }


def test_a_low_limit_of_the_server_for_idle_sessions_does_not_end_the_setup(
    deployment: _Deployment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The session of the lock is idle while a step runs on another connection, here for longer than the limit."""
    options = f"{conninfo_to_dict(deployment.dsn)['options']} -cidle_session_timeout=200ms"
    deployment.dsn = make_conninfo(deployment.dsn, options=options)
    monkeypatch.setenv("INFRAHUB_SYNC_DATABASE_URL", deployment.dsn)
    with psycopg.connect(deployment.dsn) as other:
        assert other.execute("SELECT current_setting('idle_session_timeout')").fetchone() == ("200ms",)
    deployment.during["object store"] = partial(time.sleep, 0.8)

    assert _sync_api().ended().failure is None

    assert deployment.steps == STEPS
    assert deployment.stored() is not None


def test_a_server_that_does_not_know_the_limit_for_idle_sessions_accepts_the_other_limits(
    deployment: _Deployment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PostgreSQL has this limit since version 14, and refuses `set_config` for a name that it does not know."""
    statement = bootstrap._SET_SESSION_LIMITS
    assert "idle_session_timeout" in statement
    monkeypatch.setattr(
        bootstrap, "_SET_SESSION_LIMITS", statement.replace("idle_session_timeout", "limit_that_no_server_knows")
    )

    with closing(connect_for_setup(deployment.dsn)) as connection:
        cursor = connection.cursor()
        cursor.execute("SELECT current_setting('statement_timeout'), current_setting('lock_timeout')", ())
        assert cursor.fetchone() == ("40s", "35s")


def test_no_transaction_stays_open_on_the_session_of_the_lock_between_two_steps(deployment: _Deployment) -> None:
    """An open transaction would keep its locks on the tables, and the schema step changes these tables."""
    observed: list[tuple[str, bool]] = []

    def observe() -> None:
        session = deployment.holder()
        observed.append((session.state, session.in_transaction))

    deployment.during = dict.fromkeys(STEPS, observe)

    ensure_setup(POOL)

    assert observed == [("idle", False)] * len(STEPS)


# --- A session that PostgreSQL ends (FR-009, FR-012) -----------------------------------------------


@pytest.mark.parametrize("step", STEPS)
def test_a_session_that_postgresql_ends_is_reported_at_the_next_step(
    step: str, deployment: _Deployment, caplog: pytest.LogCaptureFixture
) -> None:
    """The process that lost its session sends no further request, and writes no record."""
    deployment.during[step] = deployment.end_the_session_of_the_lock

    with caplog.at_level("DEBUG"), pytest.raises(BootstrapError) as refusal:
        ensure_setup(POOL)

    assert refusal.value.family == "setup-lock-not-held"
    assert deployment.steps == STEPS[: STEPS.index(step) + 1]
    assert deployment.stored() is None
    assert "the PostgreSQL session of the setup lock was lost" in caplog.text
    assert "terminating connection" not in caplog.text
    assert "Traceback" not in caplog.text


def test_a_session_that_postgresql_ends_during_the_write_writes_no_record(
    deployment: _Deployment, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The write fails, and the rollback after it fails too."""

    def write(*arguments: Any) -> None:  # noqa: ANN401 - the arguments of the replaced function.
        deployment.end_the_session_of_the_lock()
        write_bootstrap_record(*arguments)

    monkeypatch.setattr(bootstrap, "write_bootstrap_record", write)

    with caplog.at_level("DEBUG"), pytest.raises(BootstrapError) as refusal:
        ensure_setup(POOL)

    assert refusal.value.family == "setup-lock-not-held"
    assert deployment.stored() is None
    assert "terminating connection" not in caplog.text
    assert "Traceback" not in caplog.text


@pytest.mark.parametrize("waiting_process", ["sync-api", "command"])
def test_a_session_that_postgresql_ends_during_the_wait_for_the_lock_ends_the_process(
    waiting_process: str, deployment: _Deployment, caplog: pytest.LogCaptureFixture
) -> None:
    """The process reports its lost session, and not a wait that ended because another process holds the lock."""
    gate = _Gate()
    deployment.during["object store"] = gate

    with caplog.at_level("DEBUG"):
        first = _sync_api()
        gate.wait()
        waiting = _sync_api() if waiting_process == "sync-api" else _command()
        deployment.end_the_session(deployment.wait_for_a_waiting_session())
        waiting.ended()
        gate.open()
        first.ended()

    if waiting_process == "sync-api":
        assert isinstance(waiting.failure, BootstrapError)
        assert waiting.failure.family == "setup-lock-not-held"
    else:
        assert waiting.result == 1
        assert "setup-lock-not-held" in caplog.text
    assert caplog.text.count("the PostgreSQL session of the setup lock was lost") == 1
    assert "because another process holds it" not in caplog.text
    assert "terminating connection" not in caplog.text
    assert "Traceback" not in caplog.text
    # The setup of the first process is not disturbed.
    assert first.failure is None
    assert deployment.steps == STEPS


_KILLED_SETUP = """
import sys, time
from infrahub_sync.service import bootstrap

def hold(*_arguments):
    print("in a step", flush=True)
    time.sleep(120)

bootstrap._s3_client = lambda _arguments: object()
bootstrap.check_store_settings = lambda *_arguments: None
bootstrap.converge_bucket = hold
bootstrap.ensure_setup(sys.argv[1])
"""


def test_a_process_that_is_killed_during_a_step_releases_the_lock(deployment: _Deployment) -> None:
    """The next start gets the lock and runs the whole setup, because no record was written."""
    with subprocess.Popen(  # noqa: S603 - a fixed interpreter runs a fixed inline script.
        [sys.executable, "-c", _KILLED_SETUP, POOL], stdout=subprocess.PIPE, text=True
    ) as killed:
        try:
            assert killed.stdout is not None
            assert killed.stdout.readline() == "in a step\n"
            assert deployment.holder().granted
        finally:
            killed.kill()
    assert deployment.stored() is None

    ensure_setup(POOL)

    assert deployment.steps == STEPS
    assert deployment.stored() is not None


# --- Two processes (FR-007, FR-009) ----------------------------------------------------------------


def test_two_setups_that_start_together_give_one_setup(
    deployment: _Deployment, caplog: pytest.LogCaptureFixture
) -> None:
    """The second process waits during the whole setup of the first one, and matches after its second read."""
    gate = _Gate()
    deployment.during["object store"] = gate

    with caplog.at_level("INFO"):
        first = _sync_api()
        gate.wait()
        second = _sync_api()
        waiting = deployment.wait_for_a_waiting_session()
        gate.open()

        assert [process.ended().failure for process in (first, second)] == [None, None]

    assert waiting.state == "active"
    assert deployment.steps == STEPS
    assert deployment.stored() == (installed_server_version(), POOL, compute_setup_hash())
    assert caplog.text.count("another process holds the setup lock; this process waits for it") == 1
    assert caplog.text.count("bootstrap recorded for") == 1
    assert caplog.text.count("bootstrap record matches") == 1


def test_a_waiting_process_holds_no_lock_on_a_table(deployment: _Deployment) -> None:
    """The setup that runs can change every table, whatever the waiting process read before."""
    deployment.set_up()
    with psycopg.connect(deployment.dsn, autocommit=True) as administrator:
        administrator.execute("DELETE FROM setup_hash")
    gate = _Gate()
    deployment.during["object store"] = gate
    first = _sync_api()
    gate.wait()
    second = _sync_api()
    waiting = deployment.wait_for_a_waiting_session()

    with psycopg.connect(deployment.dsn, autocommit=True) as observer:
        tables = observer.execute(
            "SELECT count(*) FROM pg_locks WHERE pid = %s AND locktype = 'relation'", (waiting.pid,)
        ).fetchone()
    gate.open()

    assert tables == (0,)
    assert [process.ended().failure for process in (first, second)] == [None, None]
    assert deployment.steps == STEPS


def test_a_wait_that_ends_before_the_other_setup_ends_the_process(
    deployment: _Deployment, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The setup of the first process continues, and the next start finds its record."""
    _shorten_the_wait(monkeypatch)
    gate = _Gate()
    deployment.during["work pool"] = gate

    with caplog.at_level("INFO"):
        first = _sync_api()
        gate.wait()
        started = time.monotonic()
        with pytest.raises(BootstrapError) as refusal:
            ensure_setup(POOL)
        duration = time.monotonic() - started
        gate.open()

    assert refusal.value.family == "setup-lock-not-held"
    assert SHORT_WAIT <= duration < SHORT_WAIT + 5
    assert "because another process holds it" in caplog.text
    assert first.ended().failure is None
    assert deployment.steps == STEPS
    ensure_setup(POOL)
    assert deployment.steps == STEPS


def test_a_wait_that_ends_without_the_lock_serves_when_the_record_matches(
    deployment: _Deployment, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first process writes its record after the wait of the second one ended, and before its last read."""
    _shorten_the_wait(monkeypatch)
    gate = _Gate()
    deployment.during["work pool"] = gate
    first = _sync_api()
    gate.wait()
    read = bootstrap.read_setup_state
    reads: list[object] = []

    def read_after_the_first_process(connection: Any) -> Any:  # noqa: ANN401 - replaces the function of the setup.
        if reads:
            gate.open()
            first.ended()
        reads.append(connection)
        return read(connection)

    monkeypatch.setattr(bootstrap, "read_setup_state", read_after_the_first_process)

    ensure_setup(POOL)

    assert first.failure is None
    assert len(reads) == 2
    assert deployment.steps == STEPS


# --- The bootstrap command (FR-015) ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "second", "setups"),
    [
        # The Sync API skips the setup that the command completed. The command always runs its own.
        pytest.param(_command, _sync_api, 1, id="command-first"),
        pytest.param(_sync_api, _command, 2, id="sync-api-first"),
    ],
)
def test_the_command_and_a_sync_api_that_run_together_both_complete(
    first: Callable[[], _Process], second: Callable[[], _Process], setups: int, deployment: _Deployment
) -> None:
    """Both take the same lock, so their steps do not mix."""
    gate = _Gate()
    deployment.during["object store"] = gate

    earlier = first()
    gate.wait()
    later = second()
    deployment.wait_for_a_waiting_session()
    gate.open()
    processes = [earlier.ended(), later.ended()]

    assert [process.failure for process in processes] == [None, None]
    assert sorted(str(process.result) for process in processes) == ["0", "None"]
    assert [step for step in deployment.steps if step != "schedules"] == STEPS * setups
    assert deployment.steps.count("schedules") == 1
    assert deployment.lock_sessions() == []


def test_the_command_replaces_the_record_of_a_later_version(deployment: _Deployment) -> None:
    deployment.set_up()
    later = BootstrapRecord.model_validate(
        {"sync_version": "99.0.0", "work_pool": POOL, "completed_at": "2026-12-01T00:00:00+00:00"}
    )
    with closing(connect_for_setup(deployment.dsn)) as connection:
        write_bootstrap_record(connection, later, compute_setup_hash())

    assert bootstrap.main() == 0

    assert deployment.stored() == (installed_server_version(), POOL, compute_setup_hash())
