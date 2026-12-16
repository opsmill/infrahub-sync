"""Bootstrap, the migration and the adapters (spec 031, T221, T271; FR-004, FR-031, FR-032, FR-097, FR-099).

The Sync image carries no adapter, so the bootstrap job reads no list of the image and installs
nothing from the image (T222). The actor of bootstrap stays: it is reserved, no request can act
as it, and an answer shows it by its name. Each case of the job replaces every provider of the
job, as the earlier cases of the start rule did.

The Sync API installs the versions that the list of maintained adapters names when bootstrap or the
migration needs them (T273). The case of the shipped list uses a store of a new deployment, which needs
no install; the other cases use a list of the test, a local Git repository served over HTTPS with a
token, and a local package index. Nothing reaches another computer.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import platform
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")
pytest.importorskip("cryptography")

from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from infrahub_sync.account_roles import Role
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.adapter_files.source_archive import project_files
from infrahub_sync.execution import redaction_scope
from infrahub_sync.product_store.pending_installs import PENDING_RETRY_SECONDS, PendingInstall
from infrahub_sync.service import adapter_actions, adapter_bootstrap, bootstrap
from infrahub_sync.service import app as app_module
from infrahub_sync.service.adapter_actions import AdapterActions, process_adapter_settings
from infrahub_sync.service.adapter_bootstrap import (
    BOOTSTRAP_ACTOR,
    BOOTSTRAP_DISPLAY_NAME,
    OFFICIAL_SOURCE_NAME,
    START_REASON,
)
from infrahub_sync.service.app import create_app
from infrahub_sync.service.auth import Principal, Resolution
from infrahub_sync.service.credential_crypto import CredentialCipher
from infrahub_sync.service.maintained_adapters import MaintainedAdapter, packaged_maintained_adapters
from infrahub_sync.service.presentation import RESERVED_ACTORS, account_identifiers, present_accounts
from tests.adapter_files.git_server import GIT, GitServer, TestRepository
from tests.adapter_files.package_index import PackageIndexServer, TestAuthority, marker_library_wheel
from tests.helpers.stored_credentials import TEST_ENCRYPTION_KEY
from tests.product_store.sample_adapters import new_sample_version
from tests.service.account_api import build_account_api
from tests.service.adapter_access_api import admin_headers
from tests.service.schedule_fixtures import ScheduleApi, schedule_api
from tests.service.test_adapter_install_adapter_source import _MARKER_PROJECT, TOKEN, Site, marker_project
from tests.service.test_adapter_install_adapter_source import _marker_project_at as marker_project_at
from tests.service.test_adapter_install_adapter_source import _new_site as new_site

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)


# --- No adapter of the image ---------------------------------------------------------------------


def test_bootstrap_has_no_step_that_installs_the_adapters_of_the_image() -> None:
    """FR-004, FR-099: the start rule and the list of the image are removed with the adapters of the image."""
    for name in (
        "register_image_adapters",
        "ImageAdaptersResult",
        "IMAGE_ADAPTERS_DIRECTORY",
        "image_adapter_files",
    ):
        assert not hasattr(adapter_bootstrap, name), name
    for name in ("register_image_adapters", "_register_image_adapters", "IMAGE_ADAPTERS_NOT_REGISTERED"):
        assert not hasattr(bootstrap, name), name


def test_the_sync_package_reads_no_list_of_the_image() -> None:
    """No module of the Sync package names `image_adapters.json` or the directory of the files of the image."""
    package = REPO_ROOT / "infrahub_sync"
    for path in sorted(package.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "image_adapters.json" not in text, path
        assert "/opt/infrahub-sync/adapters" not in text, path
    assert not (package / "adapter_files" / "names.py").exists()
    assert not (package / "adapter_files" / "image.py").exists()


# --- The bootstrap job ---------------------------------------------------------------------------


@pytest.fixture(name="api")
def _api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ScheduleApi:
    return schedule_api(monkeypatch, tmp_path)


class _Bucket:
    """An S3 client that the replaced store checks never call."""


def _job(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace every provider of the bootstrap job.

    Return the list that receives the Sync version of each bootstrap record that the job writes.
    """
    records: list[str] = []
    write = api.projection.write_bootstrap_record

    def write_record(sync_version: str, work_pool: str) -> Any:  # noqa: ANN401
        records.append(sync_version)
        return write(sync_version, work_pool)

    async def converge_pool(*_names: str) -> bool:  # noqa: RUF029 - replaces a coroutine function.
        return False

    @asynccontextmanager
    async def get_client() -> AsyncIterator[object]:  # noqa: RUF029 - replaces Prefect's client context.
        yield object()

    monkeypatch.setattr(api.projection, "write_bootstrap_record", write_record)
    monkeypatch.setattr(bootstrap.boto3, "client", lambda *_arguments, **_settings: _Bucket())
    monkeypatch.setattr(bootstrap, "converge_bucket", lambda *_arguments: False)
    monkeypatch.setattr(bootstrap, "check_store_settings", lambda *_arguments, **_settings: None)
    monkeypatch.setattr(bootstrap, "check_create_only", lambda *_arguments: None)
    monkeypatch.setattr(bootstrap, "_required", lambda _name: "present")
    monkeypatch.setattr(bootstrap, "_converge_pool", converge_pool)
    monkeypatch.setattr(bootstrap, "apply_deployment", lambda: 0)
    monkeypatch.setattr(bootstrap, "service_product_projection", lambda: api.projection)
    monkeypatch.setattr(bootstrap, "get_client", get_client)
    monkeypatch.setattr(bootstrap, "PrefectOrchestration", lambda _client: api.orchestration)
    return records


def test_the_bootstrap_job_installs_no_adapter_and_changes_no_configuration(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    records = _job(api, monkeypatch)
    configurations = api.projection.list_configurations()
    versions = api.projection.list_adapter_versions(include_removed=True, limit=100).items
    events = api.projection.audit_events()

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0

    assert len(records) == 1
    assert api.projection.list_configurations() == configurations
    assert api.projection.list_adapter_versions(include_removed=True, limit=100).items == versions
    assert [event for event in api.projection.audit_events() if event not in events] == []
    assert "adapter files of the image" not in caplog.text


# --- The reserved actor --------------------------------------------------------------------------


class _BootstrapActorResolver:
    """A resolver that answers every value with the actor of bootstrap, as a faulty provider might."""

    secret_values: tuple[str, ...] = ()

    def resolve(self, token: str) -> Resolution:  # noqa: PLR6301
        del token
        return Resolution.accepted(Principal(actor=BOOTSTRAP_ACTOR, administrator=True))

    def principal_of(self, actor: str) -> Principal | None:  # noqa: PLR6301
        del actor
        return None


def test_the_actor_of_bootstrap_is_reserved_and_is_no_account_identifier() -> None:
    assert BOOTSTRAP_ACTOR == "sync:bootstrap"
    assert BOOTSTRAP_ACTOR in RESERVED_ACTORS


def test_an_http_request_cannot_act_as_the_actor_of_bootstrap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api = build_account_api(tmp_path, monkeypatch, alice_roles=(Role.ADAPTER_MANAGER,))
    client = TestClient(create_app(api.service, _BootstrapActorResolver()))

    listed = client.get("/adapters", headers={"Authorization": "Bearer any"})
    registered = client.post(
        "/adapters/install/adapter-source",
        headers={"Authorization": "Bearer any", "Idempotency-Key": "k"},
        json={"adapter_source": "acme", "reference": "v1.0.0", "reason": "an install"},
    )

    for response in (listed, registered):
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthenticated"
    assert any(event.reason == "reserved-actor" for event in api.store.audit_events())
    assert api.store.list_adapter_versions(include_removed=True).items == ()


def test_an_answer_shows_the_actor_of_bootstrap_by_its_name_without_an_account_read() -> None:
    calls: list[list[str]] = []

    def read(identifiers: Sequence[str]) -> dict[str, Any]:
        calls.append(list(identifiers))
        return {}

    body = {
        "items": [{"name": "netbox", "registered_by": BOOTSTRAP_ACTOR}],
        "related": [{"kind": "account", "id": BOOTSTRAP_ACTOR}],
        "reason": BOOTSTRAP_ACTOR,
    }

    presented = present_accounts(body, read)

    assert presented == {
        "items": [{"name": "netbox", "registered_by": BOOTSTRAP_DISPLAY_NAME}],
        "related": [{"kind": "account", "id": BOOTSTRAP_DISPLAY_NAME}],
        "reason": BOOTSTRAP_ACTOR,
    }
    assert calls == []
    assert account_identifiers(body) == set()


def test_the_adapter_version_shows_the_actor_of_bootstrap_by_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A version that bootstrap records, as the install of the Infrahub adapter will (FR-031), shows its name."""
    api = build_account_api(tmp_path, monkeypatch)
    api.store.register_adapter_version(new_sample_version("1.0.0"), actor=BOOTSTRAP_ACTOR, now=NOW)

    response = api.client.get("/adapters/sample/versions/1.0.0", headers=api.token_headers("alice"))

    assert response.status_code == 200
    item = response.json()
    assert (item["name"], item["version"], item["origin"]) == ("sample", "1.0.0", "api")
    assert item["registered_by"] == BOOTSTRAP_DISPLAY_NAME


# --- The install of the listed versions by a start (T271, T273) ----------------------------------


class _Untouchable:
    """A store and an installer that fail on any call."""

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - any attribute of the stand-in
        pytest.fail(f"the pass called {name}")


class _NewDeployment(_Untouchable):
    """The store of a new deployment: no active version and no pending install; any other call fails."""

    def __init__(self) -> None:
        self.active_reads: list[str] = []

    @staticmethod
    def read_pending_installs() -> tuple[PendingInstall, ...]:
        return ()

    def read_active_version(self, adapter_name: str) -> None:
        self.active_reads.append(adapter_name)


def test_an_empty_list_reads_writes_and_fetches_nothing() -> None:
    """An empty list is no write, no read and no fetch."""
    untouchable = cast("Any", _Untouchable())

    pending = adapter_bootstrap.converge_listed_adapters(
        untouchable,
        untouchable,
        (),
        provided=packaged_provided_libraries(),
        machine="x86_64",
        now=lambda: NOW,
    )

    assert pending == ()


def test_the_shipped_list_installs_nothing_in_a_new_deployment() -> None:
    """The shipped list names no `infrahub`: a start creates no adapter source, installs nothing, fetches nothing."""
    listed = packaged_maintained_adapters()
    store = _NewDeployment()

    pending = adapter_bootstrap.converge_listed_adapters(
        cast("Any", store),
        cast("Any", _Untouchable()),
        listed,
        provided=packaged_provided_libraries(),
        machine="x86_64",
        now=lambda: NOW,
    )

    assert listed
    assert pending == ()
    assert store.active_reads == [entry.name for entry in listed]


@pytest.fixture(name="authority", scope="module")
def _start_authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


@pytest.fixture(name="index")
def _start_index(authority: TestAuthority, tmp_path: Path) -> Iterator[PackageIndexServer]:
    with PackageIndexServer(authority) as server:
        server.add(marker_library_wheel(tmp_path / "wheels"))
        yield server


@pytest.fixture(name="repository")
def _start_repository(tmp_path: Path) -> TestRepository:
    return TestRepository(tmp_path / "repositories")


@pytest.fixture(name="git_server")
def _start_git_server(authority: TestAuthority, repository: TestRepository) -> Iterator[GitServer]:
    with GitServer(authority, repository.root, token=TOKEN) as server:
        yield server


@pytest.fixture(name="site")
def _start_site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, authority: TestAuthority, index: PackageIndexServer
) -> Site:
    if GIT is None:
        pytest.skip("the Sync API reads an adapter source with the program git")
    return new_site(tmp_path, monkeypatch, authority, index)


def _start(site: Site, listed: Sequence[MaintainedAdapter], *, sync_version: str | None = None) -> Any:  # noqa: ANN401
    """Run one pass of the start over the Sync API of ``site``.

    ``sync_version`` stands for a later Sync release, under which the active version cannot run; the
    install itself still checks the listed version under the release of the Sync API.
    """
    settings = process_adapter_settings()
    provided = settings.provided
    if sync_version is not None:
        provided = dataclasses.replace(provided, sync_version=sync_version)
    with redaction_scope():
        return adapter_bootstrap.converge_listed_adapters(
            site.api.store,
            AdapterActions(site.api.service, settings, CredentialCipher(TEST_ENCRYPTION_KEY)),
            listed,
            provided=provided,
            machine=platform.machine(),
            now=lambda: NOW,
        )


def marker_project_named(name: str) -> dict[str, bytes]:
    """Return the marker project below `adapters/<name>/`, whose declaration states the adapter name ``name``."""
    files = project_files(_MARKER_PROJECT)
    declaration = json.loads(files["infrahub-sync-adapter.json"])
    files["infrahub-sync-adapter.json"] = json.dumps({**declaration, "name": name}).encode()
    return {f"adapters/{name}/{path}": content for path, content in files.items()}


def _two_versions(repository: TestRepository) -> tuple[str, str]:
    """Commit the marker adapter at 1.0.0 (tag `v1.0.0`), then at 1.1.0; return both commits."""
    first = repository.commit(marker_project())
    repository.tag("v1.0.0")
    second = repository.commit(marker_project_at("1.1.0"))
    return first, second


def _listed(
    address: str, commit: str, *, name: str = "marker", directory: str = "adapters/marker"
) -> MaintainedAdapter:
    return MaintainedAdapter(name=name, repository=address, directory=directory, tag=f"{name}/v1.1.0", commit=commit)


def _active(site: Site, name: str = "marker") -> str | None:
    active = site.api.store.read_active_version(name)
    return None if active is None else active.adapter_version


def test_a_start_replaces_an_active_version_from_the_listed_repository_that_cannot_run(
    site: Site, repository: TestRepository, git_server: GitServer, caplog: pytest.LogCaptureFixture
) -> None:
    """FR-032, FR-057: the listed commit is installed with the actor of a start; the tag is recorded."""
    _first, second = _two_versions(repository)
    site.create_source("acme", git_server.address(), TOKEN)
    assert site.install().status_code == 201
    # Another spelling of the same repository: the scheme and host in capitals and a trailing `.git/`.
    address = git_server.address().replace("https://", "HTTPS://") + "/"
    listed = _listed(address, second)

    with caplog.at_level("INFO"):
        pending = _start(site, [listed], sync_version="99.0.0")

    assert pending == ()
    assert _active(site) == "1.1.0"
    version = site.api.store.read_adapter_version("marker", "1.1.0")
    assert version is not None
    assert (version.git_reference, version.git_commit, version.adapter_source_name) == ("marker/v1.1.0", second, "acme")
    (latest,) = [
        entry for entry in site.api.store.read_adapter_history("marker").items if entry.adapter_version == "1.1.0"
    ]
    assert (latest.actor, latest.reason, latest.source["reference"]) == (BOOTSTRAP_ACTOR, START_REASON, "marker/v1.1.0")
    installed = [event for event in site.api.events() if event.event_type == "infrahub_sync.adapter.installed"]
    # Both installs have the same `created_at` (NOW), and events of one instant have no order, so the
    # event of the start is found by its reason, not by its place in the list.
    assert len(installed) == 2
    assert [event.actor for event in installed if event.reason == START_REASON] == [BOOTSTRAP_ACTOR]
    assert site.api.store.read_pending_installs() == ()
    assert TOKEN not in caplog.text
    shown = site.api.client.get("/adapters/marker", headers=admin_headers()).json()
    assert shown["active"]["activated_by"] == BOOTSTRAP_DISPLAY_NAME
    assert shown["pending_install"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"address": "https://github.com/someone/infrahub-sync-adapters"},
        {"directory": "adapters/marker-fork"},
    ],
    ids=["another-repository", "another-directory"],
)
def test_a_start_never_replaces_an_adapter_from_another_repository_or_directory(
    site: Site,
    repository: TestRepository,
    git_server: GitServer,
    monkeypatch: pytest.MonkeyPatch,
    change: dict[str, str],
) -> None:
    """SC-023: a fork keeps its active version, even when it cannot run; nothing is fetched or recorded."""
    _first, second = _two_versions(repository)
    site.create_source("acme", git_server.address(), TOKEN)
    assert site.install().status_code == 201
    listed = _listed(
        change.get("address", git_server.address()), second, directory=change.get("directory", "adapters/marker")
    )
    monkeypatch.setattr(adapter_actions, "read_repository", lambda *_a, **_k: pytest.fail("the start fetched"))

    assert _start(site, [listed], sync_version="99.0.0") == ()

    assert _active(site) == "1.0.0"
    assert site.api.store.read_pending_installs() == ()
    assert [source.name for source in site.api.store.list_adapter_sources()] == ["acme"]


def test_a_start_never_changes_an_active_version_that_can_run_and_reports_no_newer_listed_version(
    site: Site, repository: TestRepository, git_server: GitServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-032, decision of T269: the list names 1.1.0, the active 1.0.0 can run, and nothing is reported."""
    _first, second = _two_versions(repository)
    site.create_source("acme", git_server.address(), TOKEN)
    assert site.install().status_code == 201
    monkeypatch.setattr(adapter_actions, "read_repository", lambda *_a, **_k: pytest.fail("the start fetched"))

    assert _start(site, [_listed(git_server.address(), second)]) == ()

    assert _active(site) == "1.0.0"
    assert site.api.store.read_pending_installs() == ()
    item = site.api.client.get("/adapters/marker", headers=admin_headers()).json()
    assert item["pending_install"] is None
    assert not any("newer" in key for key in item)


def test_a_start_that_git_refuses_completes_shows_the_pending_install_and_succeeds_on_a_retry(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    """SC-022, FR-097, T267: the cause is recorded and shown; a later pass with the token installs and clears it."""
    _first, second = _two_versions(repository)
    site.create_source("acme", git_server.address(), TOKEN)
    assert site.install().status_code == 201
    removed = site.api.client.post(
        "/adapter-sources/acme/token", headers=admin_headers("remove-token"), json={"token": None}
    )
    assert removed.status_code == 200, removed.text
    listed = _listed(git_server.address(), second)

    with capture_logs() as logs:
        (pending,) = _start(site, [listed], sync_version="99.0.0")

    assert (pending.adapter_name, pending.kind, pending.adapter_version) == ("marker", "migration", "1.1.0")
    assert pending.cause.startswith("adapter-git")
    assert site.api.store.read_pending_installs() == (pending,)
    (line,) = [line for line in logs if line["event"].startswith("listed adapter version not installed")]
    assert (line["adapter"], line["cause"]) == ("marker", pending.cause)
    assert _active(site) == "1.0.0"
    shown = site.api.client.get("/adapters", headers=admin_headers()).json()["items"][0]["pending_install"]
    assert shown == {
        "kind": "migration",
        "version": "1.1.0",
        "tag": "marker/v1.1.0",
        "commit": second,
        "cause": pending.cause,
        "recorded_at": "2026-05-01T12:00:00Z",
    }
    refused = [event for event in site.api.events() if event.event_type == "infrahub_sync.adapter.install_refused"]
    details = refused[-1].details
    assert details is not None
    assert (refused[-1].actor, details.cause) == (BOOTSTRAP_ACTOR, pending.cause)

    restored = site.api.client.post(
        "/adapter-sources/acme/token", headers=admin_headers("restore-token"), json={"token": TOKEN}
    )
    assert restored.status_code == 200, restored.text

    assert _start(site, [listed], sync_version="99.0.0") == ()
    assert _active(site) == "1.1.0"
    assert site.api.store.read_pending_installs() == ()


def test_a_listed_adapter_with_a_reserved_name_is_skipped_and_not_retried(
    site: Site, repository: TestRepository, git_server: GitServer, caplog: pytest.LogCaptureFixture
) -> None:
    """The install of `infrahub` is refused while it is part of Sync, so a start skips it instead of retrying.

    A pending install would be tried again every 300 seconds and refused each time with
    `adapter-name-reserved`. The install of the Infrahub adapter at bootstrap comes with the cut-over
    (T283), which removes this guard. A pending install that an earlier start recorded is removed.
    """
    commit = repository.commit(marker_project_named("infrahub"))
    listed = MaintainedAdapter(
        name="infrahub",
        repository=git_server.address(),
        directory="adapters/infrahub",
        tag="infrahub/v1.0.0",
        commit=commit,
    )
    site.api.store.record_pending_install(
        PendingInstall(
            adapter_name="infrahub",
            kind="install",
            adapter_version="1.0.0",
            tag="infrahub/v1.0.0",
            git_commit=commit,
            cause="adapter-name-reserved",
            recorded_at=NOW,
        )
    )

    with caplog.at_level(logging.WARNING):
        pending = _start(site, [listed])

    assert pending == ()
    assert site.api.store.read_pending_installs() == ()
    assert site.api.store.list_adapter_sources() == ()
    assert _active(site, "infrahub") is None
    assert "its name is reserved" in caplog.text


def test_bootstrap_records_a_pending_install_when_the_name_opsmill_has_another_address(
    site: Site, git_server: GitServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision of T266: no adapter source has the listed address, and `opsmill` names another repository.

    Only a listed `infrahub` with no active version needs an install at start, and its name stays
    reserved until the cut-over (T283); the test removes the reservation as the cut-over will.
    """
    monkeypatch.setattr(adapter_bootstrap, "SYNC_ADAPTER_NAMES", frozenset())
    site.create_source(OFFICIAL_SOURCE_NAME, "https://git.example.com/someone/adapters.git")
    listed = MaintainedAdapter(
        name="infrahub",
        repository=git_server.address(),
        directory="adapters/infrahub",
        tag="infrahub/v1.0.0",
        commit="c" * 40,
    )

    (pending,) = _start(site, [listed])

    assert pending.cause == "adapter-source-exists"
    assert [source.address for source in site.api.store.list_adapter_sources()] == [
        "https://git.example.com/someone/adapters.git"
    ]


def test_an_install_by_an_administrator_ends_the_pending_install_of_the_adapter(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    """T267: no new route; the ordinary install of the adapter removes its pending install in its transaction."""
    _first, second = _two_versions(repository)
    site.create_source("acme", git_server.address(), TOKEN)
    site.api.store.record_pending_install(
        PendingInstall(
            adapter_name="marker",
            kind="install",
            adapter_version="1.1.0",
            tag="marker/v1.1.0",
            git_commit=second,
            cause="adapter-git-unavailable",
            recorded_at=NOW,
        )
    )

    assert site.install().status_code == 201

    assert site.api.store.read_pending_installs() == ()


# --- The pass in the Sync API -----------------------------------------------------------------------


async def test_the_sync_api_runs_the_pass_at_start_and_again_while_an_install_is_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T267: the pass runs in a thread at start, then every `PENDING_RETRY_SECONDS` until nothing is pending."""
    results = [("pending",), ("pending",), ()]
    calls: list[int] = []
    waits: list[float] = []

    def adapter_start() -> tuple[str, ...]:
        calls.append(len(calls))
        return results[len(calls) - 1]

    async def no_wait(seconds: float) -> None:  # noqa: RUF029 - replaces the sleep of the loop.
        waits.append(seconds)

    monkeypatch.setattr(app_module, "sleep", no_wait)

    await app_module._adapter_start_loop(adapter_start)

    assert calls == [0, 1, 2]
    assert waits == [PENDING_RETRY_SECONDS, PENDING_RETRY_SECONDS]
    assert PENDING_RETRY_SECONDS == 300


def test_create_app_starts_the_pass_only_with_a_listed_adapter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api = build_account_api(tmp_path, monkeypatch)
    passes: list[tuple[str, ...]] = []

    def converge(
        _store: object, _installer: object, listed: Sequence[MaintainedAdapter], **_named: object
    ) -> tuple[()]:
        passes.append(tuple(item.name for item in listed))
        return ()

    monkeypatch.setattr(app_module, "converge_listed_adapters", converge)
    listed = MaintainedAdapter(
        name="netbox",
        repository="https://github.com/opsmill/infrahub-sync-adapters",
        directory="adapters/netbox",
        tag="netbox/v1.0.0",
        commit="c" * 40,
    )

    resolver = _BootstrapActorResolver()
    with TestClient(create_app(api.service, resolver)):
        pass
    with TestClient(create_app(api.service, resolver, listed_adapters=[listed])) as client:
        client.get("/version")

    assert passes == [("netbox",)]
