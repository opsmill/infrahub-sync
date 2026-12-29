"""The parts of the setup that a start of the Sync API uses: the hash, the comparison and the limits (spec 041).

The hash covers what a setup depends on, so a start whose record and hash match can skip the
setup. No case here sends a request: the record comes from SQLite, and the clients of the
object store are built and never used.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess  # noqa: S404 - a fixed interpreter runs a fixed inline script.
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")

import boto3
from opsmill_prefect_extras.workflows import WorkflowDefinition
from prefect.settings import PREFECT_API_AUTH_STRING, PREFECT_API_KEY, PREFECT_API_URL, temporary_settings

from infrahub_sync.product_store import (
    BootstrapRecord,
    DBAPIConnection,
    ProductStoreProviderError,
    write_bootstrap_record,
)
from infrahub_sync.product_store.store import SQLiteRunStore
from infrahub_sync.service import bootstrap, deploy
from infrahub_sync.service.bootstrap import (
    BootstrapError,
    RecordComparison,
    compare_record,
    compute_setup_hash,
    read_setup_state,
)
from infrahub_sync.service.storage import s3_client_arguments

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Self

    from prefect.client.schemas.actions import DeploymentUpdate
    from prefect.settings import Setting

REPO_ROOT = Path(__file__).resolve().parents[2]
CREDENTIAL_CANARY = "setup-hash-credential-canary"
PREFECT_URL = "http://prefect.example.test:4200/api"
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
