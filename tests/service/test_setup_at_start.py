"""The setup that a start of the Sync API runs when its bootstrap record does not match (spec 041).

The hash covers what a setup depends on, so a start whose record and hash match can skip the
setup. No case here sends a request: the product database is a SQLite file, and the object store
and Prefect are replaced by clients that record each request. `tests/product_store/test_setup_lock.py`
covers the lock on a PostgreSQL server.
"""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess  # noqa: S404 - a fixed interpreter runs a fixed inline script.
import sys
from contextlib import closing, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")

import boto3
import httpx
import psycopg
from botocore.exceptions import ClientError, EndpointConnectionError
from opsmill_prefect_extras.workflows import WorkflowDefinition
from prefect.exceptions import ObjectNotFound
from prefect.settings import PREFECT_API_AUTH_STRING, PREFECT_API_KEY, PREFECT_API_URL, temporary_settings

from infrahub_sync.product_store import (
    BootstrapRecord,
    DBAPIConnection,
    ProductStoreProviderError,
    local_product_projection,
    write_bootstrap_record,
)
from infrahub_sync.product_store.store import SQLiteRunStore
from infrahub_sync.service import bootstrap, deploy
from infrahub_sync.service.bootstrap import (
    BootstrapError,
    RecordComparison,
    compare_record,
    compute_setup_hash,
    connect_for_setup,
    ensure_setup,
    read_setup_state,
)
from infrahub_sync.service.compatibility import installed_server_version
from infrahub_sync.service.start_check import StartRefusedError
from infrahub_sync.service.storage import s3_client_arguments
from tests.service.setup_database import DATABASE_PASSWORD_CANARY, PREFECT_URL, SetupDatabase, replace_setup_database

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from typing import NoReturn, Self

    from prefect.client.schemas.actions import DeploymentUpdate
    from prefect.settings import Setting

REPO_ROOT = Path(__file__).resolve().parents[2]
CREDENTIAL_CANARY = "setup-hash-credential-canary"
SETTINGS = {
    "INFRAHUB_SYNC_S3_ENDPOINT_URL": "https://s3.example.test",
    "INFRAHUB_SYNC_S3_BUCKET": "artifacts",
    "INFRAHUB_SYNC_S3_PREFIX": "team",
    "INFRAHUB_SYNC_S3_REGION": "eu-west-1",
    "INFRAHUB_SYNC_S3_ADDRESSING_STYLE": "virtual",
    "INFRAHUB_SYNC_SERVICE_WORK_POOL": "team-pool",
}


def _hash(settings: Mapping[str, str], *, prefect_url: str | None = PREFECT_URL) -> str:
    with temporary_settings({PREFECT_API_URL: prefect_url}):
        return compute_setup_hash(environ=settings)


@pytest.fixture(name="hashed")
def _hashed(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Collect the object behind each hash, as it was given to the canonical JSON encoder."""
    collected: list[dict[str, Any]] = []
    encode = bootstrap.canonical_json_bytes

    def record(value: dict[str, Any]) -> bytes:
        collected.append(value)
        return encode(value)

    monkeypatch.setattr(bootstrap, "canonical_json_bytes", record)
    return collected


# ---------------------------------------------------------------------------
# The setup hash (FR-003)
# ---------------------------------------------------------------------------


def test_the_hash_is_64_lower_case_hexadecimal_characters() -> None:
    value = _hash(SETTINGS)

    assert len(value) == 64
    assert set(value) <= set("0123456789abcdef")


def test_the_hash_does_not_depend_on_the_order_of_the_settings() -> None:
    assert _hash(dict(reversed(SETTINGS.items()))) == _hash(SETTINGS)


# The Sync API imports the module; `python -m` runs it under another module name.
_IN_THE_SYNC_API = "import infrahub_sync.service.serve; from infrahub_sync.service.bootstrap import compute_setup_hash"
_IN_THE_COMMAND = (
    "import runpy; compute_setup_hash = "
    "runpy.run_module('infrahub_sync.service.bootstrap', run_name='command')['compute_setup_hash']"
)


@pytest.mark.parametrize(
    ("script", "seed"), [(_IN_THE_SYNC_API, "1"), (_IN_THE_COMMAND, "2")], ids=["sync-api", "bootstrap-command"]
)
def test_the_hash_is_the_same_in_another_process(script: str, seed: str, tmp_path: Path) -> None:
    """Another working directory and another seed for the order of sets do not change it."""
    environment = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "PREFECT_HOME": str(tmp_path / "prefect"),
        "PREFECT_API_URL": PREFECT_URL,
        "PYTHONPATH": str(REPO_ROOT),
        "PYTHONHASHSEED": seed,
        **SETTINGS,
    }

    completed = subprocess.run(  # noqa: S603 - a fixed interpreter runs a fixed inline script.
        [sys.executable, "-c", f"{script}; print(compute_setup_hash())"],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
        env=environment,
    )

    assert completed.stdout.split() == [_hash(SETTINGS)]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("INFRAHUB_SYNC_S3_ENDPOINT_URL", "https://other.example.test"),
        ("INFRAHUB_SYNC_S3_BUCKET", "other"),
        ("INFRAHUB_SYNC_S3_PREFIX", "other"),
        ("INFRAHUB_SYNC_S3_REGION", "us-east-1"),
        ("INFRAHUB_SYNC_S3_ADDRESSING_STYLE", "path"),
        ("INFRAHUB_SYNC_SERVICE_WORK_POOL", "other-pool"),
    ],
)
def test_a_change_of_one_setting_changes_the_hash(name: str, value: str) -> None:
    assert _hash({**SETTINGS, name: value}) != _hash(SETTINGS)


def test_a_change_of_the_prefect_api_url_changes_the_hash() -> None:
    assert _hash(SETTINGS, prefect_url="http://other.example.test:4200/api") != _hash(SETTINGS)


_DEFINITION: dict[str, Any] = {
    "flow_name": deploy.SERVICE_DEFINITION.flow_name,
    "deployment_name": deploy.SERVICE_DEFINITION.deployment_name,
    "module": deploy.SERVICE_DEFINITION.module,
    "function": deploy.SERVICE_DEFINITION.function,
    "entrypoint": deploy.SERVICE_DEFINITION.entrypoint,
    "tags": deploy.SERVICE_DEFINITION.tags,
}


@pytest.mark.parametrize(
    "change",
    [
        {"flow_name": "other-flow"},
        {"deployment_name": "other"},
        {"entrypoint": "infrahub_sync.service.flow.other"},
        {"tags": ("infrahub-sync",)},
        {"concurrency_limit": 1},
    ],
    ids=lambda change: next(iter(change)),
)
def test_a_change_of_the_deployment_definition_changes_the_hash(
    change: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source checkout keeps its version when its code changes, so the version alone is not enough."""
    before = _hash(SETTINGS)
    monkeypatch.setattr(deploy, "SERVICE_DEFINITION", WorkflowDefinition(**{**_DEFINITION, **change}))

    assert _hash(SETTINGS) != before


def test_a_change_of_the_pull_steps_changes_the_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    before = _hash(SETTINGS)
    monkeypatch.setattr(deploy, "_NO_PULL_STEPS", [{"prefect.deployments.steps.set_working_directory": {}}])

    assert _hash(SETTINGS) != before


def test_the_hash_covers_the_deployment_that_the_setup_applies(
    monkeypatch: pytest.MonkeyPatch, hashed: list[dict[str, Any]]
) -> None:
    """The definition and the pull steps come from what `deploy.main` sends to Prefect."""
    applied: list[WorkflowDefinition] = []
    pull_steps: list[object] = []

    async def apply(definitions: Any, *, work_pool_name: str) -> SimpleNamespace:  # noqa: ANN401, RUF029
        assert work_pool_name == "team-pool"
        applied.extend(definitions)
        return SimpleNamespace(is_successful=True)

    class _Client:
        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *_details: object) -> None:
            return None

        async def read_deployment_by_name(self, _name: str) -> SimpleNamespace:  # noqa: PLR6301
            return SimpleNamespace(id="deployment", pull_steps=None)

        async def update_deployment(self, _deployment_id: str, deployment: DeploymentUpdate) -> None:  # noqa: PLR6301
            pull_steps.append(deployment.pull_steps)

    monkeypatch.setenv(deploy.WORK_POOL_ENV, "team-pool")
    monkeypatch.setattr(deploy, "apply_deployments", apply)
    monkeypatch.setattr(deploy, "get_client", _Client)

    assert deploy.main() == 0
    _hash(SETTINGS)

    (definition,) = applied
    assert hashed[0]["deployment"] == {
        "flow_name": definition.flow_name,
        "pull_steps": pull_steps[0],
        **definition.to_deployment_input(),
    }


@pytest.mark.parametrize(
    "name",
    [
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "INFRAHUB_SYNC_DATABASE_URL",
        "INFRAHUB_SYNC_SESSION_IDLE_SECONDS",
    ],
)
def test_a_credential_or_the_idle_period_does_not_change_the_hash(name: str) -> None:
    """A rotated key must not run the setup again, and must not be stored in any form."""
    assert _hash({**SETTINGS, name: CREDENTIAL_CANARY}) == _hash(SETTINGS)


@pytest.mark.parametrize("setting", [PREFECT_API_AUTH_STRING, PREFECT_API_KEY], ids=["auth-string", "api-key"])
def test_a_prefect_credential_does_not_change_the_hash(setting: Setting, hashed: list[dict[str, Any]]) -> None:
    """Prefect holds its credentials in its own settings, next to the address that the hash covers."""
    without = _hash(SETTINGS)

    with temporary_settings({setting: CREDENTIAL_CANARY}):
        assert _hash(SETTINGS) == without

    assert CREDENTIAL_CANARY not in repr(hashed)


@pytest.mark.parametrize(
    "url",
    [
        f"http://sync:{CREDENTIAL_CANARY}@prefect.example.test:4200/api",
        f"http://{CREDENTIAL_CANARY}@prefect.example.test:4200/api",
        f"http://sync:{CREDENTIAL_CANARY}@{CREDENTIAL_CANARY}@prefect.example.test:4200/api",
    ],
    ids=["user-and-password", "user", "password-with-an-at-sign"],
)
def test_a_user_name_or_a_password_in_the_prefect_api_url_does_not_change_the_hash(
    url: str, hashed: list[dict[str, Any]]
) -> None:
    assert _hash(SETTINGS, prefect_url=url) == _hash(SETTINGS)
    assert hashed[0]["prefect_api_url"] == PREFECT_URL


def test_a_prefect_api_url_without_a_scheme_is_hashed_without_its_password(hashed: list[dict[str, Any]]) -> None:
    """Prefect refuses the address later; the hash refuses nothing, and holds no password even then."""
    _hash(SETTINGS, prefect_url=f"sync:{CREDENTIAL_CANARY}@prefect.example.test/api")

    assert hashed[0]["prefect_api_url"] == "prefect.example.test/api"


def test_an_endpoint_that_holds_a_password_is_hashed_without_it(hashed: list[dict[str, Any]]) -> None:
    """The setup refuses this endpoint, so its hash differs from the one without a password: the setup then runs."""
    endpoint = f"https://sync:{CREDENTIAL_CANARY}@s3.example.test"

    assert _hash({**SETTINGS, "INFRAHUB_SYNC_S3_ENDPOINT_URL": endpoint}) != _hash(SETTINGS)
    assert CREDENTIAL_CANARY not in repr(hashed)
    assert "sync:" not in str(hashed[0]["s3_endpoint"])


def test_the_hash_covers_the_eight_fields_of_the_data_model(hashed: list[dict[str, Any]]) -> None:
    _hash(SETTINGS)

    assert hashed == [
        {
            "s3_endpoint": "https://s3.example.test",
            "s3_bucket": "artifacts",
            "s3_prefix": "team",
            "s3_region": "eu-west-1",
            "s3_addressing_style": "virtual",
            "prefect_api_url": PREFECT_URL,
            "work_pool": "team-pool",
            "deployment": deploy.deployment_definition(),
        }
    ]


@pytest.mark.parametrize(
    ("changes", "field", "expected"),
    [
        ({"INFRAHUB_SYNC_S3_PREFIX": None}, "s3_prefix", "infrahub-sync"),
        ({"INFRAHUB_SYNC_S3_PREFIX": "/team/"}, "s3_prefix", "team"),
        ({"INFRAHUB_SYNC_S3_ADDRESSING_STYLE": None}, "s3_addressing_style", "path"),
        (
            {"INFRAHUB_SYNC_S3_ADDRESSING_STYLE": None, "INFRAHUB_SYNC_S3_ENDPOINT_URL": None},
            "s3_addressing_style",
            "auto",
        ),
        ({"INFRAHUB_SYNC_SERVICE_WORK_POOL": None}, "work_pool", "default"),
    ],
    ids=["prefix-not-set", "prefix-with-slashes", "style-with-an-endpoint", "style-without-one", "work-pool-not-set"],
)
def test_the_hash_uses_the_value_that_takes_effect(
    changes: dict[str, str | None], field: str, expected: str, hashed: list[dict[str, Any]]
) -> None:
    """Setting a default by name changes nothing for the setup, so it must not run it again."""
    settings = {name: value for name, value in {**SETTINGS, **changes}.items() if value is not None}

    _hash(settings)

    assert hashed[0][field] == expected


@pytest.mark.parametrize(
    "settings",
    [
        {},
        dict.fromkeys(SETTINGS, ""),
        {**SETTINGS, "INFRAHUB_SYNC_S3_ENDPOINT_URL": "http://[::1"},
        {**SETTINGS, "INFRAHUB_SYNC_S3_ADDRESSING_STYLE": "sideways"},
    ],
    ids=["not-set", "empty", "malformed-endpoint", "unknown-style"],
)
def test_settings_that_are_not_set_or_refused_give_a_hash_and_no_error(settings: dict[str, str]) -> None:
    """The setup refuses them with a failure family of its own; a match never needs them."""
    assert len(_hash(settings, prefect_url=None)) == 64


# ---------------------------------------------------------------------------
# The comparison of the stored record with a start (FR-002, FR-004, FR-005)
# ---------------------------------------------------------------------------

VERSION = "3.0.0a8"
POOL = "team-pool"
HASH = "a" * 64
OTHER_HASH = "b" * 64


@pytest.fixture(name="connection")
def _connection(tmp_path: Path) -> Any:  # noqa: ANN401 - a generator fixture of a DB-API connection.
    SQLiteRunStore(tmp_path / "records.sqlite3")
    with closing(sqlite3.connect(tmp_path / "records.sqlite3")) as connection:
        yield connection


def _store(connection: sqlite3.Connection, version: str, pool: str, setup_hash: str | None) -> None:
    record = BootstrapRecord(sync_version=version, work_pool=pool, completed_at=datetime(2026, 12, 1, tzinfo=UTC))
    write_bootstrap_record(cast("DBAPIConnection", connection), record, setup_hash or "", placeholder="?")
    if setup_hash is None:
        connection.execute("DELETE FROM setup_hash")
        connection.commit()


def _compare(connection: sqlite3.Connection) -> RecordComparison:
    record, stored_hash = read_setup_state(cast("DBAPIConnection", connection))
    return compare_record(record, stored_hash, sync_version=VERSION, work_pool=POOL, setup_hash=HASH)


@pytest.mark.parametrize(
    ("version", "pool", "setup_hash", "expected"),
    [
        pytest.param(None, None, None, RecordComparison.SETUP_NEEDED, id="no-record"),
        pytest.param("99.0.0", POOL, HASH, RecordComparison.LATER_VERSION, id="later-version"),
        pytest.param("99.0.0", "other-pool", None, RecordComparison.LATER_VERSION, id="later-version-other-pool"),
        pytest.param(VERSION, POOL, HASH, RecordComparison.MATCH, id="match"),
        pytest.param(VERSION, POOL, None, RecordComparison.SETUP_NEEDED, id="no-hash"),
        pytest.param(VERSION, POOL, OTHER_HASH, RecordComparison.SETUP_NEEDED, id="other-hash"),
        pytest.param(VERSION, "other-pool", HASH, RecordComparison.SETUP_NEEDED, id="other-pool"),
        pytest.param("3.0.0a7", POOL, HASH, RecordComparison.SETUP_NEEDED, id="earlier-version"),
        # The text differs and the version is equal, so it is not later.
        pytest.param("3.0.0.alpha8", POOL, HASH, RecordComparison.SETUP_NEEDED, id="same-version-other-text"),
    ],
)
def test_a_start_compares_the_stored_record_with_itself(
    version: str | None,
    pool: str | None,
    setup_hash: str | None,
    expected: RecordComparison,
    connection: sqlite3.Connection,
) -> None:
    if version is not None and pool is not None:
        _store(connection, version, pool, setup_hash)

    assert _compare(connection) is expected


def test_versions_are_compared_as_versions_and_not_as_text(connection: sqlite3.Connection) -> None:
    """As text, 3.0.0a10 comes before 3.0.0a8, and the start would replace the setup of a later version."""
    _store(connection, "3.0.0a10", POOL, HASH)

    assert _compare(connection) is RecordComparison.LATER_VERSION


@pytest.mark.parametrize(
    ("column", "value"), [("sync_version", "not a version"), ("sync_version", ""), ("completed_at", "not a time")]
)
def test_a_record_that_cannot_be_read_is_refused_with_its_family(
    column: str, value: str, connection: sqlite3.Connection
) -> None:
    _store(connection, VERSION, POOL, HASH)
    connection.execute(f"UPDATE bootstrap_record SET {column} = ?", (value,))  # noqa: S608 - a fixed column name.

    with pytest.raises(BootstrapError) as refusal:
        _compare(connection)

    assert refusal.value.family == "bootstrap-record-failed"
    assert refusal.value.__suppress_context__


def test_a_database_failure_during_the_read_has_the_family_of_the_product_store() -> None:
    class _Refusing:
        def cursor(self) -> _Refusing:
            return self

        @staticmethod
        def execute(*_arguments: object) -> None:
            raise ProductStoreProviderError(sqlstate="57014")

        def rollback(self) -> None:
            """The read is rolled back in every case."""

        def close(self) -> None:
            """The cursor is closed in every case."""

    with pytest.raises(BootstrapError) as refusal:
        read_setup_state(cast("DBAPIConnection", _Refusing()))

    assert refusal.value.family == "product-store-unavailable"


# ---------------------------------------------------------------------------
# The limits of the object store requests (FR-008, SC-005)
# ---------------------------------------------------------------------------


@pytest.fixture(name="_object_store_keys")
def _keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Give boto3 a key pair and no file of the machine, so that no client asks a metadata service."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "setup-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "setup-secret")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "credentials"))
    monkeypatch.delenv("AWS_PROFILE", raising=False)


def _limits(client: Any) -> tuple[float, float, int | None]:  # noqa: ANN401 - boto3 clients have no static type.
    config = client.meta.config
    return config.connect_timeout, config.read_timeout, (config.retries or {}).get("total_max_attempts")


@pytest.mark.usefixtures("_object_store_keys")
def test_the_s3_client_of_the_setup_has_the_limits_and_its_own_settings() -> None:
    client = bootstrap._s3_client(s3_client_arguments(SETTINGS))

    assert _limits(client) == (3, 5, 3)
    assert client.meta.config.s3 == {"addressing_style": "virtual"}
    assert client.meta.endpoint_url == "https://s3.example.test"
    assert client.meta.region_name == "eu-west-1"


@pytest.mark.usefixtures("_object_store_keys")
def test_another_client_of_the_session_of_the_setup_has_the_limits() -> None:
    """The request for the temporary keys of a role comes from a client that botocore makes itself."""
    client = bootstrap._limited_session().client("sts", region_name="eu-west-1")

    assert _limits(client) == (3, 5, 3)


@pytest.mark.usefixtures("_object_store_keys")
def test_the_client_that_serves_runs_keeps_its_settings() -> None:
    before = _limits(boto3.client("s3", **s3_client_arguments(SETTINGS)))
    bootstrap._s3_client(s3_client_arguments(SETTINGS))

    after = _limits(boto3.client("s3", **s3_client_arguments(SETTINGS)))

    assert after == before
    assert after[:2] == (60, 60)


# ---------------------------------------------------------------------------
# The PostgreSQL session of the setup (FR-008)
# ---------------------------------------------------------------------------


class _Driver:
    """The connection that the PostgreSQL driver returns; it records its settings and the order of the calls."""

    def __init__(self, failure: psycopg.Error | None = None) -> None:
        self.settings: dict[str, Any] = {}
        self.calls: list[str] = []
        self.parameters: tuple[str, ...] = ()
        self._failure = failure

    def connect(self, _database_url: str, **settings: object) -> Self:
        self.settings = settings
        return self

    def cursor(self) -> SimpleNamespace:
        return SimpleNamespace(execute=self._execute, close=lambda: None)

    def _execute(self, statement: str, parameters: tuple[str, ...]) -> None:
        self.calls.append(statement)
        self.parameters = parameters
        if self._failure is not None:
            raise self._failure

    def commit(self) -> None:
        self.calls.append("commit")

    def close(self) -> None:
        self.calls.append("close")


def _driver(monkeypatch: pytest.MonkeyPatch, failure: psycopg.Error | None = None) -> _Driver:
    driver = _Driver(failure)
    monkeypatch.setattr(bootstrap.psycopg, "connect", driver.connect)
    return driver


def test_a_connection_of_the_setup_has_the_limits_of_the_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    driver = _driver(monkeypatch)

    connect_for_setup("dbname=sync")

    assert driver.settings == {
        "connect_timeout": 5,
        "tcp_user_timeout": 10000,
        "keepalives": 1,
        "keepalives_idle": 5,
        "keepalives_interval": 5,
        "keepalives_count": 2,
    }
    # 40 s for a statement and 35 s for the wait, in milliseconds.
    assert driver.parameters == ("40000", "35000")


def test_the_limits_of_a_session_are_committed(monkeypatch: pytest.MonkeyPatch) -> None:
    """PostgreSQL takes a setting back when its transaction is rolled back, and each read of the setup is."""
    driver = _driver(monkeypatch)

    connect_for_setup("dbname=sync")

    (limits, last) = driver.calls
    assert "set_config('statement_timeout'" in limits
    assert last == "commit"


def test_the_wait_for_the_lock_is_shorter_than_the_limit_of_a_statement() -> None:
    """PostgreSQL ends the wait at the lower of the two, and only the limit of the wait lets the start read again."""
    assert bootstrap.LOCK_WAIT_LIMIT < bootstrap.STATEMENT_LIMIT


def test_a_session_that_refuses_its_limits_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    driver = _driver(monkeypatch, psycopg.OperationalError(CREDENTIAL_CANARY))

    with pytest.raises(ProductStoreProviderError) as refusal:
        connect_for_setup("dbname=sync")

    assert driver.calls[-1] == "close"
    assert CREDENTIAL_CANARY not in str(refusal.value)


# ---------------------------------------------------------------------------
# The start of the Sync API (FR-002, FR-004, FR-005, FR-007, FR-009, FR-011, FR-012, FR-018)
# ---------------------------------------------------------------------------

PROVIDER_CANARY = "provider-endpoint-and-secret-canary"
NO_WORK_POOL = httpx.Response(404, request=httpx.Request("GET", PREFECT_URL))


class _Services:
    """The object store and Prefect of one start. `requests` receives each request, in order.

    `failures` holds, by request, the error that its service answers.
    """

    def __init__(self) -> None:
        self.requests: list[str] = []
        self.failures: dict[str, Exception] = {}
        self.accepts_a_second_write = False
        self.pool_type: str | None = None
        self.during: dict[str, Callable[[], None]] = {}
        self._keys: set[str] = set()

    def answer(self, request: str) -> None:
        self.requests.append(request)
        if request in self.during:
            self.during[request]()
        if request in self.failures:
            raise self.failures[request]

    # The object store.
    def head_bucket(self, **_bucket: str) -> None:
        self.answer("read bucket")

    def put_object(self, *, Key: str, **_object: object) -> None:  # noqa: N803 - the keyword of the SDK.
        self.answer("write object")
        if Key in self._keys and not self.accepts_a_second_write:
            refusal = _store_refusal("PreconditionFailed", 412)
            raise refusal
        self._keys.add(Key)

    def delete_object(self, *, Key: str, **_object: object) -> None:  # noqa: N803 - the keyword of the SDK.
        self.answer("delete object")
        self._keys.discard(Key)

    # Prefect.
    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_details: object) -> None:
        return None

    async def read_work_pool(self, name: str) -> SimpleNamespace:
        self.answer("read work pool")
        if self.pool_type is None:
            raise ObjectNotFound(httpx.HTTPStatusError("404", request=NO_WORK_POOL.request, response=NO_WORK_POOL))
        return SimpleNamespace(name=name, type=self.pool_type)

    async def create_work_pool(self, _work_pool: object) -> None:
        self.answer("create work pool")

    def apply_deployment(self, *, time_limit: float) -> int:
        assert time_limit > 0
        self.answer("apply deployment")
        return 0

    async def create_scheduled_runs(self) -> None:
        self.answer("create scheduled runs")


REQUESTS_OF_A_SETUP = [
    "read bucket",
    "write object",
    "write object",
    "delete object",
    "read work pool",
    "create work pool",
    "apply deployment",
    "create scheduled runs",
]


def _store_refusal(code: str, status: int) -> ClientError:
    answer = {"Error": {"Code": code, "Message": PROVIDER_CANARY}, "ResponseMetadata": {"HTTPStatusCode": status}}
    return ClientError(cast("Any", answer), "PutObject")


@pytest.fixture(name="database")
def _database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[SetupDatabase]:
    """An empty product database, with every setting of a setup."""
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    database = replace_setup_database(monkeypatch, tmp_path / "product" / "product-records.sqlite3")
    with temporary_settings({PREFECT_API_URL: PREFECT_URL}):
        yield database


@pytest.fixture(name="services")
def _services(database: SetupDatabase, monkeypatch: pytest.MonkeyPatch) -> _Services:
    """The object store and Prefect, and the names that resolve: none, so no bundled object store runs."""
    services = _Services()

    def lookup(host: str, *_arguments: object) -> NoReturn:
        services.requests.append(f"look up {host}")
        raise OSError(PROVIDER_CANARY)

    monkeypatch.setattr(bootstrap, "_limited_session", lambda: SimpleNamespace(client=lambda *_args, **_kw: services))
    monkeypatch.setattr(bootstrap.socket, "getaddrinfo", lookup)
    monkeypatch.setattr(bootstrap, "get_client", lambda: services)
    monkeypatch.setattr(bootstrap, "apply_deployment", services.apply_deployment)
    monkeypatch.setattr(bootstrap, "PrefectOrchestration", lambda _client: services)

    def converge_product_schema(**_connect: object) -> object:
        if "product schema" in services.during:
            services.during["product schema"]()
        return local_product_projection(database.path.parent)

    monkeypatch.setattr(bootstrap, "service_product_projection", converge_product_schema)
    return services


def _setup_requests(services: _Services) -> list[str]:
    """Return the requests to the object store and to Prefect, without the lookups of names."""
    return [request for request in services.requests if not request.startswith("look up")]


def _lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the lines of the start check and of the setup."""
    names = (bootstrap.LOGGER_NAME, "infrahub_sync.service.start_check")
    return [record.getMessage() for record in caplog.records if record.name in names]


def _set_up(database: SetupDatabase, version: str | None = None, setup_hash: str | None = None) -> None:
    """Create the product schema, and store the record of a completed setup."""
    local_product_projection(database.path.parent)
    database.store(version or installed_server_version(), "team-pool", setup_hash or compute_setup_hash())


def test_a_start_without_a_record_runs_the_setup_and_stores_the_record_and_the_hash(
    database: SetupDatabase, services: _Services
) -> None:
    ensure_setup("team-pool")

    assert _setup_requests(services) == REQUESTS_OF_A_SETUP
    assert database.stored() == (installed_server_version(), "team-pool", compute_setup_hash())


def test_the_start_after_a_setup_matches(database: SetupDatabase, services: _Services) -> None:
    ensure_setup("team-pool")
    stored = database.stored()
    services.requests.clear()

    ensure_setup("team-pool")

    assert services.requests == []
    assert database.stored() == stored


def test_the_lock_is_held_from_before_the_first_request_until_the_record_is_written(
    database: SetupDatabase, services: _Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    write = bootstrap.write_bootstrap_record

    def record(*arguments: Any) -> None:  # noqa: ANN401 - the arguments of the replaced function.
        database.events.append("record")
        write(*arguments)

    monkeypatch.setattr(bootstrap, "write_bootstrap_record", record)
    services.requests = database.events

    ensure_setup("team-pool")

    assert _setup_requests(services) == ["locked", *REQUESTS_OF_A_SETUP, "record", "closed"]


def test_the_schema_step_connects_with_the_limits_of_the_setup(
    database: SetupDatabase, services: _Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    del services

    def projection(*, database_connect: Callable[[], DBAPIConnection]) -> object:
        assert database.events == ["locked"]
        database_connect().close()
        return local_product_projection(database.path.parent)

    monkeypatch.setattr(bootstrap, "service_product_projection", projection)

    ensure_setup("team-pool")

    # The session of the schema step, and then the one that holds the lock.
    assert database.events == ["locked", "closed", "closed"]


def test_the_log_gives_the_time_for_which_the_lock_was_held_after_the_line_of_the_record(
    database: SetupDatabase, services: _Services, caplog: pytest.LogCaptureFixture
) -> None:
    del database, services

    with caplog.at_level("INFO"):
        ensure_setup("team-pool")

    recorded = f"bootstrap recorded for Sync version {installed_server_version()} and work pool team-pool"
    lines = _lines(caplog)
    assert lines[-2] == recorded
    assert re.fullmatch(r"the setup lock was held for \d+\.\d s", lines[-1])
    assert not [line for line in lines if "waits" in line]


def test_the_stored_hash_is_the_one_of_the_settings_at_the_beginning_of_the_setup(
    database: SetupDatabase, services: _Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One hash for each start: a setting that changes later was not used by the steps before it."""
    before = compute_setup_hash()
    services.during["apply deployment"] = lambda: monkeypatch.setenv("INFRAHUB_SYNC_S3_REGION", "us-east-1")

    ensure_setup("team-pool")

    stored = database.stored()
    assert stored is not None
    assert stored[2] == before != compute_setup_hash()


# --- A match -----------------------------------------------------------------


@pytest.mark.parametrize(
    "endpoint", ["https://s3.example.test", "http://object-store:9000"], ids=["external", "bundled"]
)
def test_a_match_closes_the_session_and_sends_no_request(
    endpoint: str, database: SetupDatabase, services: _Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While the bundled object store is stopped, its name does not resolve, and the start does not look it up."""
    monkeypatch.setenv("INFRAHUB_SYNC_S3_ENDPOINT_URL", endpoint)
    _set_up(database)

    ensure_setup("team-pool")

    assert services.requests == []
    assert database.events == ["closed"]


@pytest.mark.parametrize(
    "name", ["INFRAHUB_SYNC_SERVICE_WORK_POOL", "INFRAHUB_SYNC_S3_BUCKET", "PREFECT_API_URL"], ids=str.lower
)
def test_a_match_needs_none_of_the_settings_that_a_setup_requires(
    name: str, database: SetupDatabase, services: _Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the variable, the Sync API uses the work pool `default`, and passes it to the check of its start."""
    monkeypatch.delenv(name, raising=False)
    pool = os.environ.get("INFRAHUB_SYNC_SERVICE_WORK_POOL", "default")

    with temporary_settings({PREFECT_API_URL: None}) if name == "PREFECT_API_URL" else nullcontext():
        local_product_projection(database.path.parent)
        database.store(installed_server_version(), pool, compute_setup_hash())
        ensure_setup(pool)

    assert services.requests == []


def test_a_match_is_logged(database: SetupDatabase, services: _Services, caplog: pytest.LogCaptureFixture) -> None:
    del services
    _set_up(database)

    with caplog.at_level("INFO"):
        ensure_setup("team-pool")

    assert _lines(caplog) == [
        f"bootstrap record matches Sync version {installed_server_version()} and work pool team-pool"
    ]


# --- A later version ---------------------------------------------------------


def test_a_later_version_on_the_first_read_refuses_the_start_and_changes_nothing(
    database: SetupDatabase, services: _Services, caplog: pytest.LogCaptureFixture
) -> None:
    _set_up(database, "99.0.0")
    stored = database.stored()

    with caplog.at_level("INFO"), pytest.raises(StartRefusedError):
        ensure_setup("team-pool")

    assert services.requests == []
    assert database.stored() == stored
    assert database.events == ["closed"]
    (line,) = _lines(caplog)
    assert "the bootstrap record names Sync version 99.0.0" in line
    assert "python -m infrahub_sync.service.bootstrap" in line


def test_a_later_version_on_the_second_read_refuses_the_start_and_changes_nothing(
    database: SetupDatabase, services: _Services
) -> None:
    """A Sync API of a later version completed its setup while this one waited for the lock."""

    def other_process() -> bool:
        _set_up(database, "99.0.0", OTHER_HASH)
        return True

    database.other_process = other_process

    with pytest.raises(StartRefusedError):
        ensure_setup("team-pool")

    assert _setup_requests(services) == []
    assert database.stored() == ("99.0.0", "team-pool", OTHER_HASH)
    assert database.events == ["locked", "closed"]


# --- The wait for the lock ---------------------------------------------------


def test_a_start_that_waited_for_the_lock_matches_after_its_second_read(
    database: SetupDatabase, services: _Services, caplog: pytest.LogCaptureFixture
) -> None:
    def other_process() -> bool:
        _set_up(database)
        return True

    database.other_process = other_process

    with caplog.at_level("INFO"):
        ensure_setup("team-pool")

    assert _setup_requests(services) == []
    lines = _lines(caplog)
    assert lines[0] == "another process holds the setup lock; this process waits for it"
    assert "bootstrap record matches" in lines[1]
    assert len(lines) == 2


def test_a_wait_that_ends_without_the_lock_lets_the_start_continue_when_the_record_matches(
    database: SetupDatabase, services: _Services
) -> None:
    def other_process() -> bool:
        _set_up(database)
        return False

    database.other_process = other_process

    ensure_setup("team-pool")

    assert _setup_requests(services) == []
    assert database.events == ["closed"]


@pytest.mark.parametrize("version", [None, "3.0.0a7", "99.0.0"], ids=["no-record", "earlier-version", "later-version"])
def test_a_wait_that_ends_without_the_lock_and_without_a_match_ends_the_start(
    version: str | None, database: SetupDatabase, services: _Services, caplog: pytest.LogCaptureFixture
) -> None:
    def other_process() -> bool:
        if version is not None:
            _set_up(database, version)
        return False

    database.other_process = other_process

    with caplog.at_level("INFO"), pytest.raises(BootstrapError) as refusal:
        ensure_setup("team-pool")

    assert refusal.value.family == "setup-lock-not-held"
    assert _setup_requests(services) == []
    assert re.fullmatch(
        r"the setup lock was not obtained after \d+\.\d s, because another process holds it", _lines(caplog)[-1]
    )


# --- A session that PostgreSQL ended -----------------------------------------


@pytest.mark.parametrize(
    ("last_request", "sent"),
    [
        ("delete object", 4),
        ("create work pool", 6),
        # The step that comes next deletes the scheduled runs of the deployment.
        ("product schema", 6),
        ("apply deployment", 7),
        ("create scheduled runs", 8),
    ],
)
def test_a_lost_session_ends_the_setup_before_the_next_step(  # noqa: PLR0913, PLR0917 - two values and four fixtures.
    last_request: str,
    sent: int,
    database: SetupDatabase,
    services: _Services,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def end_the_session() -> None:
        database.lost = True

    services.during[last_request] = end_the_session
    monkeypatch.setattr(bootstrap, "write_bootstrap_record", lambda *_arguments: pytest.fail("the record was written"))

    with caplog.at_level("DEBUG"), pytest.raises(BootstrapError) as refusal:
        ensure_setup("team-pool")

    assert refusal.value.family == "setup-lock-not-held"
    assert _setup_requests(services) == REQUESTS_OF_A_SETUP[:sent]
    assert _lines(caplog)[-1] == "the PostgreSQL session of the setup lock was lost"
    assert "Traceback" not in caplog.text
    assert database.stored() is None


def test_a_session_that_is_lost_during_the_write_has_the_family_of_the_lock(
    database: SetupDatabase, services: _Services, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The rollback of the write fails too, and its error replaces the first one."""
    del services
    write = bootstrap.write_bootstrap_record

    def lose_the_session(*arguments: Any) -> None:  # noqa: ANN401 - the arguments of the replaced function.
        database.lost = True
        write(*arguments)

    monkeypatch.setattr(bootstrap, "write_bootstrap_record", lose_the_session)

    with caplog.at_level("DEBUG"), pytest.raises(BootstrapError) as refusal:
        ensure_setup("team-pool")

    assert refusal.value.family == "setup-lock-not-held"
    assert refusal.value.__suppress_context__
    assert _lines(caplog)[-1] == "the PostgreSQL session of the setup lock was lost"
    assert "Traceback" not in caplog.text


def test_a_fault_of_the_check_is_not_reported_as_a_lost_session(
    database: SetupDatabase, services: _Services, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The session gives each error of PostgreSQL as `ProductStoreProviderError`; another error is a fault of the code."""
    del database, services
    run_statement = bootstrap._run_statement

    def fail_the_check(connection: DBAPIConnection, statement: str) -> object:
        if statement == "SELECT 1":
            raise TypeError
        return run_statement(connection, statement)

    monkeypatch.setattr(bootstrap, "_run_statement", fail_the_check)

    with caplog.at_level("DEBUG"), pytest.raises(TypeError):
        ensure_setup("team-pool")

    assert "the PostgreSQL session of the setup lock was lost" not in caplog.text


# --- The settings of a setup -------------------------------------------------


@pytest.mark.parametrize("value", [None, "", " "], ids=["not-set", "empty", "blank"])
@pytest.mark.parametrize(
    "name",
    [
        "INFRAHUB_SYNC_DATABASE_URL",
        "INFRAHUB_SYNC_S3_BUCKET",
        "PREFECT_API_URL",
        "INFRAHUB_SYNC_SERVICE_WORK_POOL",
    ],
)
def test_a_setup_without_a_required_setting_ends_before_the_first_request(
    name: str,
    value: str | None,
    services: _Services,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Without an address, the client of Prefect starts a server of its own, and the setup would be made there."""
    if name != "PREFECT_API_URL":
        monkeypatch.setenv(name, value) if value is not None else monkeypatch.delenv(name)

    address = temporary_settings({PREFECT_API_URL: value}) if name == "PREFECT_API_URL" else nullcontext()
    with address, caplog.at_level("INFO"), pytest.raises(BootstrapError) as refusal:
        ensure_setup(os.environ.get("INFRAHUB_SYNC_SERVICE_WORK_POOL", "default"))

    assert refusal.value.family == "required-setting-missing"
    assert _lines(caplog) == [f"bootstrap setting {name} is missing"]
    assert services.requests == []


def _of_an_earlier_build(connection: sqlite3.Connection) -> None:
    connection.execute("CREATE TABLE product_runs (run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL)")


def _with_two_configurations_of_one_name(connection: sqlite3.Connection) -> None:
    connection.execute("CREATE TABLE configurations (config_id TEXT PRIMARY KEY, name TEXT)")
    connection.execute("INSERT INTO configurations VALUES ('config-a', 'from-netbox'), ('config-b', 'from-netbox')")


@pytest.mark.parametrize(
    ("change", "named"),
    [
        (_of_an_earlier_build, "table 'product_runs' lacks"),
        (_with_two_configurations_of_one_name, "'from-netbox' (config-a, config-b)"),
    ],
    ids=["earlier-build", "one-name-twice"],
)
def test_a_database_of_an_earlier_build_is_refused_before_the_first_request(  # noqa: PLR0913, PLR0917 - two values and four fixtures.
    change: Callable[[sqlite3.Connection], None],
    named: str,
    database: SetupDatabase,
    services: _Services,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(
        bootstrap, "service_product_projection", lambda **_connect: pytest.fail("the schema was changed")
    )
    database.path.parent.mkdir()
    with closing(sqlite3.connect(database.path)) as connection:
        change(connection)
        connection.commit()

    with caplog.at_level("INFO"), pytest.raises(BootstrapError) as refusal:
        ensure_setup("team-pool")

    assert refusal.value.family == "product-database-from-earlier-build"
    assert named in caplog.text
    assert _setup_requests(services) == []
    assert database.events == ["closed"]


# --- The failure families of the contract ------------------------------------


class _Failure:
    """What one case of the failure families changes: the settings, the services and the product database."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, database: SetupDatabase, services: _Services) -> None:
        self.monkeypatch = monkeypatch
        self.database = database
        self.services = services

    def setting(self, name: str, value: str) -> None:
        self.monkeypatch.setenv(name, value)

    def answer(self, request: str, error: Exception) -> None:
        self.services.failures[request] = error

    def fail(self, name: str, error: Exception) -> None:
        """Let one function of the setup raise the error."""

        def fail(*_arguments: object, **_settings: object) -> NoReturn:
            raise error

        self.monkeypatch.setattr(bootstrap, name, fail)

    def record(self, column: str, value: str) -> None:
        """Store a record that cannot be used."""
        _set_up(self.database)
        with closing(sqlite3.connect(self.database.path)) as connection:
            connection.execute(f"UPDATE bootstrap_record SET {column} = ?", (value,))  # noqa: S608 - a fixed column name.
            connection.commit()


def _bundled_store_runs(case: _Failure) -> None:
    case.monkeypatch.setattr(bootstrap.socket, "getaddrinfo", lambda *_arguments: [])


def _second_write_accepted(case: _Failure) -> None:
    case.services.accepts_a_second_write = True


def _pool_of_another_type(case: _Failure) -> None:
    case.services.pool_type = "docker"


_UNREACHABLE = EndpointConnectionError(endpoint_url=PROVIDER_CANARY)
_ENDPOINT = "INFRAHUB_SYNC_S3_ENDPOINT_URL"
_FAILURES: list[tuple[str, str, Callable[[_Failure], None]]] = [
    (
        "postgresql-refuses",
        "product-store-unavailable",
        lambda case: case.fail("connect_for_setup", ProductStoreProviderError()),
    ),
    (
        "malformed-database-url",
        "product-store-unavailable",
        lambda case: case.setting("INFRAHUB_SYNC_DATABASE_URL", f"not a url {PROVIDER_CANARY}"),
    ),
    (
        "failed-read",
        "product-store-unavailable",
        lambda case: case.fail("read_bootstrap_record", ProductStoreProviderError(sqlstate="57014")),
    ),
    (
        "failed-check-for-an-earlier-build",
        "product-store-unavailable",
        lambda case: case.fail("refuse_unusable_database", ProductStoreProviderError(sqlstate="57014")),
    ),
    (
        "failed-schema-step",
        "product-store-unavailable",
        lambda case: case.fail("service_product_projection", RuntimeError(PROVIDER_CANARY)),
    ),
    ("no-time", "bootstrap-record-failed", lambda case: case.record("completed_at", PROVIDER_CANARY)),
    ("no-version", "bootstrap-record-failed", lambda case: case.record("sync_version", PROVIDER_CANARY)),
    (
        "failed-write",
        "bootstrap-record-failed",
        lambda case: case.fail("write_bootstrap_record", ProductStoreProviderError(sqlstate="53100")),
    ),
    (
        "unknown-installed-version",
        "bootstrap-record-failed",
        lambda case: case.fail("installed_server_version", RuntimeError(PROVIDER_CANARY)),
    ),
    (
        "endpoint-with-a-password",
        "object-store-endpoint-invalid",
        lambda case: case.setting(_ENDPOINT, f"https://sync:{PROVIDER_CANARY}@s3.example.test"),
    ),
    (
        "bundled-store-does-not-resolve",
        "object-store-endpoint-not-set",
        lambda case: case.setting(_ENDPOINT, "http://object-store:9000"),
    ),
    ("bundled-store-resolves", "bundled-object-store-not-left-out", _bundled_store_runs),
    (
        "addressing-style",
        "object-store-setting-invalid",
        lambda case: case.setting("INFRAHUB_SYNC_S3_ADDRESSING_STYLE", PROVIDER_CANARY),
    ),
    ("store-does-not-answer", "object-store-unavailable", lambda case: case.answer("read bucket", _UNREACHABLE)),
    (
        "store-answers-403",
        "object-store-access-refused",
        lambda case: case.answer("read bucket", _store_refusal("Forbidden", 403)),
    ),
    (
        "store-answers-501",
        "object-store-unsupported",
        lambda case: case.answer("write object", _store_refusal("NotImplemented", 501)),
    ),
    ("store-accepts-a-second-write", "object-store-unsupported", _second_write_accepted),
    (
        "prefect-does-not-answer",
        "work-pool-unavailable",
        lambda case: case.answer("read work pool", RuntimeError(PROVIDER_CANARY)),
    ),
    ("pool-of-another-type", "work-pool-conflict", _pool_of_another_type),
    ("failed-apply", "deployment-failed", lambda case: case.answer("apply deployment", RuntimeError(PROVIDER_CANARY))),
]


@pytest.mark.parametrize(
    ("family", "change"), [case[1:] for case in _FAILURES], ids=[f"{family}-{case}" for case, family, _ in _FAILURES]
)
def test_a_start_that_fails_names_the_family_of_the_contract(  # noqa: PLR0913, PLR0917 - two values and four fixtures.
    family: str,
    change: Callable[[_Failure], None],
    database: SetupDatabase,
    services: _Services,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    change(_Failure(monkeypatch, database, services))

    with caplog.at_level("DEBUG"), pytest.raises(BootstrapError) as refusal:
        ensure_setup("team-pool")

    assert str(refusal.value) == refusal.value.family == family
    assert "bootstrap recorded for" not in caplog.text
    for canary in (PROVIDER_CANARY, DATABASE_PASSWORD_CANARY, "Traceback"):
        assert canary not in caplog.text


def test_a_refused_request_for_the_scheduled_runs_does_not_end_the_start(
    database: SetupDatabase, services: _Services
) -> None:
    services.failures["create scheduled runs"] = RuntimeError(PROVIDER_CANARY)

    ensure_setup("team-pool")

    assert database.stored() is not None
