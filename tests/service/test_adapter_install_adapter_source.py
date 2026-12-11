"""The install from an adapter source, in the request (spec 031, T236; FR-013, FR-015, FR-055, FR-061, FR-062).

``POST /adapters/install/adapter-source`` names an adapter source, a tag or a full commit and a required
directory, and never a token or an address. During the request the Sync API reads the repository with
``git`` at the address stored with the adapter source, with its token, checks the declaration, the lock
and the libraries as data, reads the metadata of each locked wheel from the package index, and writes the
stored source, the version row, the history entry and the event in one transaction. No build job is
created and no flow run starts. With ``check``, the Sync API fetches the source and runs every check, and
stores nothing (T231).

The repositories are served over HTTPS by ``git http-backend`` in a thread of the test, and the package
index by a thread of the test. Nothing reaches another computer.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.account_roles import Role
from infrahub_sync.adapter_files.process_group import Deadline
from infrahub_sync.adapter_files.source_archive import project_files
from infrahub_sync.configuration import SyncConfiguration
from infrahub_sync.execution import redaction_scope
from infrahub_sync.product_store.adapter_sources_stored import pack_source, unpack_source
from infrahub_sync.service import adapter_actions, adapter_source_install
from infrahub_sync.service.orchestration import Submission
from infrahub_sync.service.settings import ADAPTER_SOURCE_MAX_BYTES_ENV, RUNTIME_INDEX_URL_ENV
from tests.adapter_files.archives import adapter_members, declaration_bytes, zip_bytes
from tests.adapter_files.chain_projects import CHAIN_DIRECTORY, CHAIN_LOCK, chain_repository, chain_source
from tests.adapter_files.git_server import GIT, GitServer, TestRepository
from tests.adapter_files.package_index import PackageIndexServer, TestAuthority, marker_library_wheel, unused_address
from tests.product_store.sample_adapters import install_adapter_file, sample_configuration_data
from tests.service.account_api import Orchestration
from tests.service.adapter_access_api import admin_headers, build_access_api, store_dump

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from httpx import Response

    from tests.service.account_api import AccountApi

pytestmark = [
    pytest.mark.skipif(GIT is None, reason="the Sync API reads an adapter source with the program git"),
    pytest.mark.skipif(sys.version_info < (3, 11), reason="the Sync service supports Python 3.11 to 3.13 only"),
]

PATH = "/adapters/install/adapter-source"
# Test values only; they reach no system.
TOKEN = "marker-git-token-5a7c1e9d3b2f4608"  # noqa: S105 - a test value, not a secret.
REASON = "the fix of the adapter"
FORK = "https://github.com/someone/infrahub-sync"
_MARKER_PROJECT = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker"
_REFUSED = "infrahub_sync.adapter.install_refused"
_INSTALLED = "infrahub_sync.adapter.installed"


class _Orchestration(Orchestration):
    """Records each flow run that the Sync API starts: an install starts none."""

    def __init__(self) -> None:
        self.submitted: list[dict[str, object]] = []

    async def submit(self, parameters: dict[str, object], *, idempotency_key: str) -> Submission:
        del idempotency_key
        self.submitted.append(parameters)
        return Submission(flow_run_id=f"flow-{len(self.submitted)}", state="scheduled")


@dataclass
class Site:
    """The Sync API of one case, its orchestrator, its root, and the package index that it reads."""

    api: AccountApi
    root: Path
    index: PackageIndexServer
    orchestration: _Orchestration = field(default_factory=_Orchestration)

    def create_source(self, name: str, address: str, token: str | None = None) -> None:
        body: dict[str, Any] = {"name": name, "address": address}
        if token is not None:
            body["token"] = token
        response = self.api.client.post("/adapter-sources", headers=admin_headers(f"source-{name}"), json=body)
        assert response.status_code == 201, response.text

    def install(self, key: str = "install-1", **fields: Any) -> Response:  # noqa: ANN401 - fields of the body
        body = {
            "adapter_source": "acme",
            "reference": "v1.0.0",
            "directory": "adapters/marker",
            "reason": REASON,
            **fields,
        }
        return self.api.client.post(PATH, headers=admin_headers(key), json=body)

    def events(self, event_type: str) -> list[Any]:
        return [event for event in self.api.events() if event.event_type == event_type]

    def nothing_was_stored(self, name: str = "marker") -> None:
        """No version, no stored source and no history entry; the table of build jobs is removed (T247)."""
        dump = store_dump(self.root)
        assert self.api.store.read_adapter_version(name, "1.0.0") is None
        assert self.api.store.read_stored_source(name, "1.0.0") is None
        assert self.api.store.read_adapter_history(name).items == ()
        assert "adapter_build_jobs" not in dump
        assert "adapter_version_sources VALUES" not in dump
        assert self.orchestration.submitted == []


@pytest.fixture(name="authority", scope="module")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


@pytest.fixture(name="index")
def _index(authority: TestAuthority, tmp_path: Path) -> Iterator[PackageIndexServer]:
    with PackageIndexServer(authority) as server:
        server.add(marker_library_wheel(tmp_path / "wheels"))
        yield server


def _new_site(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    authority: TestAuthority,
    index: PackageIndexServer,
    *,
    index_address: str | None = None,
) -> Site:
    """Start a Sync API that reads ``index`` (or ``index_address``) and trusts the test authority."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    # The Sync API reads its package indexes and its certificates when it starts (T239).
    monkeypatch.setenv("SSL_CERT_FILE", str(authority.bundle(tmp_path / "bundle.pem")))
    monkeypatch.setenv(RUNTIME_INDEX_URL_ENV, index_address or index.address)
    api = build_access_api(tmp_path / "sync", monkeypatch)
    site = Site(api, tmp_path.resolve(), index)
    monkeypatch.setattr(api.service, "_orchestration", site.orchestration)
    return site


@pytest.fixture(name="site")
def _site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, authority: TestAuthority, index: PackageIndexServer) -> Site:
    return _new_site(tmp_path, monkeypatch, authority, index)


@pytest.fixture(name="repository")
def _repository(tmp_path: Path) -> TestRepository:
    return TestRepository(tmp_path / "repositories")


@pytest.fixture(name="git_server")
def _git_server(authority: TestAuthority, repository: TestRepository) -> Iterator[GitServer]:
    with GitServer(authority, repository.root, token=TOKEN) as server:
        yield server


def sample_project(prefix: str = "adapters/sample/") -> dict[str, bytes]:
    """Return a project of the adapter ``sample`` below ``prefix``, with files that a source does not hold."""
    files = {
        path: content
        for path, content in project_files(_MARKER_PROJECT).items()
        if not path.startswith("infrahub_sync_marker/")
    }
    files["infrahub-sync-adapter.json"] = declaration_bytes(allowed_settings=["records_path"])
    files["infrahub_sync_sample/__init__.py"] = b""
    files["infrahub_sync_sample/adapter.py"] = b"class SampleAdapter: ...\n\n\nclass SampleModel: ...\n"
    files["tests/test_sample.py"] = b"def test() -> None: ...\n"
    return {f"{prefix}{path}": content for path, content in files.items()}


def marker_project(prefix: str = "adapters/marker/", extra: Mapping[str, bytes] | None = None) -> dict[str, bytes]:
    """Return the marker project below ``prefix``: its code and its library write a file when something runs them."""
    files: dict[str, bytes] = {**project_files(_MARKER_PROJECT), **(extra or {})}
    files["CHANGELOG.md"] = b"not a file of the source\n"
    return {f"{prefix}{path}": content for path, content in files.items()}


def _markers(*roots: Path) -> list[Path]:
    return sorted(path for root in roots for path in root.rglob("MARKER-*"))


# --- The request ---------------------------------------------------------------------------------


def test_an_unknown_adapter_source_is_refused_and_nothing_is_stored(site: Site) -> None:
    response = site.install(adapter_source="missing")

    assert (response.status_code, response.json()["error"]["code"]) == (404, "adapter-source-not-found")
    site.nothing_was_stored()
    (refused,) = site.events(_REFUSED)
    assert refused.details.cause == "adapter-source-not-found"


@pytest.mark.parametrize(
    "new_address",
    [None, "https://git.example.com/other/adapters.git"],
    ids=["deleted", "deleted-and-created-at-another-address"],
)
def test_an_adapter_source_deleted_during_the_fetch_refuses_the_install_and_nothing_is_stored(
    site: Site,
    repository: TestRepository,
    git_server: GitServer,
    monkeypatch: pytest.MonkeyPatch,
    new_address: str | None,
) -> None:
    """T270: the install transaction locks the adapter source and reads it again before it stores anything.

    No store transaction is open during the fetch, so an administrator can delete the adapter source
    in the meantime, and create another with the same name. The install then ends as an install that
    names an unknown adapter source.
    """
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)
    real_read = adapter_actions.read_repository

    def reading_then_deleting(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401 - the arguments of the reader
        fetched = real_read(*arguments, **keywords)
        deleted = site.api.client.delete("/adapter-sources/acme", headers=admin_headers("delete-during-fetch"))
        assert deleted.status_code == 204, deleted.text
        if new_address is not None:
            created = site.api.client.post(
                "/adapter-sources",
                headers=admin_headers("create-during-fetch"),
                json={"name": "acme", "address": new_address},
            )
            assert created.status_code == 201, created.text
        return fetched

    monkeypatch.setattr(adapter_actions, "read_repository", reading_then_deleting)

    response = site.install()

    assert (response.status_code, response.json()["error"]["code"]) == (404, "adapter-source-not-found")
    site.nothing_was_stored()
    (refused,) = site.events(_REFUSED)
    assert refused.details.cause == "adapter-source-not-found"


@pytest.mark.parametrize(
    "fields",
    [
        {"reference": "--upload-pack=touch"},
        {"reference": "v1..2"},
        {"directory": "../outside"},
        {"directory": "/absolute"},
        {"directory": None},
        {"token": TOKEN},
        {"address": "https://evil.example.com/a.git"},
    ],
    ids=["option", "dots", "parent", "absolute", "no-directory", "token", "address"],
)
def test_a_request_with_a_value_outside_the_rules_is_refused(site: Site, fields: dict[str, str]) -> None:
    site.create_source("acme", "https://git.example.com/network/adapters.git")
    body = {"adapter_source": "acme", "reference": "v1.0.0", "directory": "adapters/marker", "reason": REASON}
    body.update(fields)
    if fields.get("directory", "") is None:
        del body["directory"]

    response = site.api.client.post(PATH, headers=admin_headers("outside"), json=body)

    assert response.status_code == 422, response.text
    site.nothing_was_stored()


def test_an_account_without_the_adapter_manager_role_is_refused_and_the_refusal_is_recorded(site: Site) -> None:
    site.create_source("acme", "https://git.example.com/network/adapters.git")
    site.api.store.set_account_role(site.api.identifier("alice"), Role.CREDENTIAL_MANAGER, granted=True)
    headers = {**site.api.token_headers("alice"), "Idempotency-Key": "alice-1"}

    response = site.api.client.post(
        PATH,
        headers=headers,
        json={"adapter_source": "acme", "reference": "v1.0.0", "directory": "adapters/marker", "reason": REASON},
    )

    assert (response.status_code, response.json()["error"]["code"]) == (403, "forbidden")
    assert response.json()["error"]["details"] == {"permission": "manage-adapters"}
    (refused,) = site.events(_REFUSED)
    assert (refused.operation, refused.outcome, refused.details.cause) == (
        "adapter-install",
        "refused-authorization",
        "manage-adapters",
    )
    assert refused.actor == site.api.identifier("alice")


def test_an_adapter_manager_installs_from_an_adapter_source_and_the_history_names_the_account(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    repository.commit(marker_project())
    repository.tag("adapter-marker/1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)
    site.api.store.set_account_role(site.api.identifier("alice"), Role.ADAPTER_MANAGER, granted=True)

    response = site.api.client.post(
        PATH,
        headers={**site.api.token_headers("alice"), "Idempotency-Key": "delegated-install"},
        json={
            "adapter_source": "acme",
            "reference": "adapter-marker/1.0.0",
            "directory": "adapters/marker",
            "reason": REASON,
        },
    )

    assert response.status_code == 201, response.text
    (entry,) = site.api.store.read_adapter_history("marker").items
    assert entry.actor == site.api.identifier("alice")
    # The adapter sources and their tokens stay with administrators.
    listed = site.api.client.get("/adapter-sources", headers=site.api.token_headers("alice"))
    assert (listed.status_code, listed.json()["error"]["code"]) == (403, "forbidden")
    assert TOKEN not in listed.text


def test_a_reason_that_holds_a_secret_is_refused_and_nothing_is_stored(site: Site) -> None:
    site.create_source("acme", "https://git.example.com/network/adapters.git")

    response = site.install(reason="pasted ifs_pat_value")

    assert (response.status_code, response.json()["error"]["code"]) == (422, "secret-parameter-refused")
    site.nothing_was_stored()
    (refused,) = site.events(_REFUSED)
    assert (refused.outcome, refused.details.cause) == ("refused-secret-parameter", "secret-parameter-refused")


@pytest.mark.parametrize("path", ["/adapters/install/file", "/adapters/install/source"])
def test_an_install_of_a_prebuilt_file_or_of_an_uploaded_source_archive_is_not_found(site: Site, path: str) -> None:
    """T217: an install names an adapter source only (FR-060 and FR-063 removed)."""
    response = site.api.client.post(
        path, headers=admin_headers("upload-1"), params={"reason": REASON}, content=zip_bytes(adapter_members())
    )

    assert response.status_code == 404, response.text
    assert site.api.store.list_adapter_versions(include_removed=True).items == ()
    assert site.events(_REFUSED) == []


def test_an_http_address_is_refused_when_the_adapter_source_is_created(site: Site) -> None:
    response = site.api.client.post(
        "/adapter-sources",
        headers=admin_headers("http"),
        json={"name": "opsmill", "address": "http://github.com/opsmill/infrahub-sync"},
    )

    assert (response.status_code, response.json()["error"]["code"]) == (422, "adapter-source-address-invalid")


# --- The install and its history (FR-013, FR-057, SC-001) --------------------------------------------


def test_an_install_at_a_tag_fetches_checks_and_stores_in_the_request_with_no_build_job(
    site: Site,
    repository: TestRepository,
    git_server: GitServer,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commit = repository.commit(marker_project())
    repository.tag("adapter-marker/1.0.0")
    repository.commit(marker_project(extra={"README.md": b"a later commit\n"}))
    site.create_source("acme", git_server.address(), TOKEN)
    real_read = adapter_actions.read_repository
    tokens: list[str | None] = []

    def reading(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401 - the arguments of the reader
        tokens.append(keywords.get("token"))
        return real_read(*arguments, **keywords)

    monkeypatch.setattr(adapter_actions, "read_repository", reading)

    with caplog.at_level(logging.DEBUG):
        response = site.install(reference="adapter-marker/1.0.0")

    assert response.status_code == 201, response.text
    body = response.json()
    version = site.api.store.read_adapter_version("marker", "1.0.0")
    assert version is not None
    stored = site.api.store.read_stored_source("marker", "1.0.0")
    assert stored is not None
    assert body["adapter"] == {"name": "marker", "version": "1.0.0", "sha256": version.sha256}
    assert (body["check"], body["libraries_checked"]) == (False, True)
    assert body["history_id"] is not None
    # The stored source is the tree of the commit below the directory, with the files of a source only.
    assert stored.sha256 == version.sha256
    assert sorted(unpack_source(stored.content)) == sorted(project_files(_MARKER_PROJECT))
    assert (version.git_commit, version.git_reference, version.directory) == (
        commit,
        "adapter-marker/1.0.0",
        "adapters/marker",
    )
    assert version.lock_sha256 is not None
    # The requirements of each locked wheel, read from the index of the Sync API (T235).
    libraries = {entry["name"]: entry for entry in json.loads(version.libraries)["libraries"]}
    assert libraries["marker-lib"]["version"] == "1.0.0"
    (entry,) = site.api.store.read_adapter_history("marker").items
    assert entry.source_kind == "adapter-source"
    assert dict(entry.source) == {
        "runtime": "git-directory",
        "adapter_source": "acme",
        "address": git_server.address(),
        "reference": "adapter-marker/1.0.0",
        "directory": "adapters/marker",
        "commit": commit,
    }
    (installed,) = site.events(_INSTALLED)
    assert installed.details.git_commit == commit
    # No build job and no flow run: the answer comes from the request (FR-062).
    assert site.orchestration.submitted == []
    assert "adapter_build_jobs" not in store_dump(site.root)
    # The token went to the git processes of the Sync API, and to nothing else (FR-069).
    assert tokens == [TOKEN]
    assert any(header is not None for header in git_server.authorizations)
    assert TOKEN not in response.text
    assert TOKEN not in caplog.text
    assert TOKEN not in store_dump(site.root)
    assert all(TOKEN not in repr(event) for event in site.api.events())


def test_no_code_of_the_project_or_of_a_library_runs_during_the_fetch_and_the_install(
    site: Site, repository: TestRepository, git_server: GitServer, tmp_path: Path
) -> None:
    """FR-064, SC-012: the marker code writes a file when something runs or imports it."""
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)

    response = site.install()

    assert response.status_code == 201, response.text
    assert _markers(tmp_path, Path(sys.prefix)) == []
    assert "marker_lib" not in sys.modules
    assert "infrahub_sync_marker" not in sys.modules


def test_a_repeat_with_the_same_key_answers_the_same_install_and_another_body_is_refused(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)

    first = site.install(key="same")
    second = site.install(key="same")
    other = site.install(key="same", reference="v2.0.0")

    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json() == second.json()
    assert len(site.api.store.read_adapter_history("marker").items) == 1
    assert (other.status_code, other.json()["error"]["code"]) == (409, "idempotency-conflict")


@pytest.mark.parametrize("body", [{"reason": None}, {}], ids=["null", "absent"])
def test_an_install_without_a_reason_records_no_reason_in_the_history_and_the_event(
    site: Site, repository: TestRepository, git_server: GitServer, body: dict[str, Any]
) -> None:
    """The reason is optional (product owner, 2026-12-08): nothing records a default text in its place."""
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)
    request = {"adapter_source": "acme", "reference": "v1.0.0", "directory": "adapters/marker", **body}

    response = site.api.client.post(PATH, headers=admin_headers("no-reason"), json=request)

    assert response.status_code == 201, response.text
    (entry,) = site.api.store.read_adapter_history("marker").items
    assert entry.reason is None
    (installed,) = site.events(_INSTALLED)
    assert installed.reason is None
    history = site.api.client.get("/adapters/marker/history", headers=admin_headers()).json()
    assert [item["reason"] for item in history["items"]] == [None]


def test_an_install_of_the_same_version_and_source_makes_it_active_again_and_another_source_is_refused(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    repository.commit(marker_project(extra={"infrahub_sync_marker/extra.py": b"VALUE = 1\n"}))
    repository.tag("v1.0.0-changed")
    site.create_source("acme", git_server.address(), TOKEN)
    assert site.install(key="first").status_code == 201

    again = site.install(key="again")
    changed = site.install(key="changed", reference="v1.0.0-changed")

    assert again.status_code == 200, again.text
    installed = site.api.store.read_adapter_version("marker", "1.0.0")
    assert installed is not None
    assert again.json()["adapter"]["sha256"] == installed.sha256
    assert (changed.status_code, changed.json()["error"]["code"]) == (409, "adapter-version-exists")
    (refused,) = site.events(_REFUSED)
    assert refused.details.cause == "adapter-version-exists"


def _marker_project_at(version: str) -> dict[str, bytes]:
    """Return the marker project with the adapter version ``version`` in its declaration, project and lock."""
    files = marker_project()
    changes = {
        "adapters/marker/infrahub-sync-adapter.json": (b'"version": "1.0.0"', f'"version": "{version}"'.encode()),
        "adapters/marker/pyproject.toml": (b'\nversion = "1.0.0"', f'\nversion = "{version}"'.encode()),
        "adapters/marker/uv.lock": (
            b'name = "infrahub-sync-marker"\nversion = "1.0.0"',
            f'name = "infrahub-sync-marker"\nversion = "{version}"'.encode(),
        ),
    }
    for path, (old, new) in changes.items():
        assert files[path].count(old) == 1, path
        files[path] = files[path].replace(old, new)
    return files


def test_an_install_removes_the_stored_source_of_the_version_that_it_replaces_and_records_it(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    """FR-021, FR-096, decisions of T261 and T262: the expiry task runs in the transaction of the install."""
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    repository.commit(_marker_project_at("1.1.0"))
    repository.tag("v1.1.0")
    site.create_source("acme", git_server.address(), TOKEN)
    assert site.install(key="first").status_code == 201
    first = site.api.store.read_adapter_version("marker", "1.0.0")
    assert first is not None

    second = site.install(key="second", reference="v1.1.0")

    assert second.status_code == 201, second.text
    assert site.api.store.read_stored_source("marker", "1.0.0") is None
    assert site.api.store.read_stored_source("marker", "1.1.0") is not None
    removed = site.api.store.read_adapter_version("marker", "1.0.0")
    assert removed is not None
    assert (removed.state, removed.removed_by) == ("removed", "sync:expiry")
    (event,) = site.events("infrahub_sync.adapter.removed")
    assert (event.actor, event.operation, event.reason) == ("sync:expiry", "adapter-install", None)
    assert (event.details.adapter_version, event.details.sha256) == ("1.0.0", first.sha256)


def test_the_size_limit_of_the_deployment_applies_to_the_stored_source(  # noqa: PLR0913, PLR0917 - local service fixtures
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    authority: TestAuthority,
    index: PackageIndexServer,
    repository: TestRepository,
    git_server: GitServer,
) -> None:
    """T237: the configured `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES` reaches the reader, the packing and the store."""
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    monkeypatch.setenv(ADAPTER_SOURCE_MAX_BYTES_ENV, "200")
    small = _new_site(tmp_path / "small", monkeypatch, authority, index)
    small.create_source("acme", git_server.address(), TOKEN)

    refused = small.install()

    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "adapter-source-too-large"
    small.nothing_was_stored()

    monkeypatch.setenv(ADAPTER_SOURCE_MAX_BYTES_ENV, "65536")
    large = _new_site(tmp_path / "large", monkeypatch, authority, index)
    large.create_source("acme", git_server.address(), TOKEN)
    received: list[int | None] = []
    real_install = large.api.store.install_adapter_version

    def installing(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401 - the arguments of the store
        received.append(keywords.get("max_source_bytes"))
        return real_install(*arguments, **keywords)

    monkeypatch.setattr(large.api.store, "install_adapter_version", installing)

    assert large.install().status_code == 201
    assert received == [65536]


# --- The refusals of FR-015, FR-075 and FR-101: nothing is stored ----------------------------------


@pytest.mark.parametrize(
    ("name", "cause"),
    [
        pytest.param("infrahub", "adapter-name-reserved", id="part-of-sync"),
        # The names of the image are not reserved since T217 (FR-020 removed).
        pytest.param("netbox", None, id="name-of-the-image"),
    ],
)
def test_only_the_name_of_the_adapter_that_is_part_of_sync_is_refused(
    site: Site, repository: TestRepository, git_server: GitServer, name: str, cause: str | None
) -> None:
    files = project_files(_MARKER_PROJECT)
    declaration = json.loads(files["infrahub-sync-adapter.json"])
    files["infrahub-sync-adapter.json"] = json.dumps({**declaration, "name": name}).encode()
    repository.commit({f"adapters/{name}/{path}": content for path, content in files.items()})
    repository.tag("v1.0.0")
    site.create_source("fork", git_server.address(), TOKEN)

    response = site.install(adapter_source="fork", directory=f"adapters/{name}")

    if cause is None:
        assert response.status_code == 201, response.text
        assert response.json()["adapter"]["name"] == name
    else:
        assert (response.status_code, response.json()["error"]["code"]) == (422, cause)
        site.nothing_was_stored(name)
        (refused,) = site.events(_REFUSED)
        assert refused.details.cause == cause


def test_a_library_from_a_local_path_is_refused_before_the_index_is_read(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    """FR-075: the lock is checked as data, before any read of the package index."""
    files = marker_project()
    files["adapters/marker/uv.lock"] = files["adapters/marker/uv.lock"].replace(
        b'source = { registry = "https://pypi.org/simple" }', b'source = { editable = "../marker-lib" }'
    )
    repository.commit(files)
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)

    response = site.install()

    assert (response.status_code, response.json()["error"]["code"]) == (422, "adapter-source-local-path")
    assert "marker-lib" in response.json()["error"]["message"]
    assert site.index.seen == []
    site.nothing_was_stored()
    (refused,) = site.events(_REFUSED)
    assert refused.details.cause == "adapter-source-local-path"


def test_a_project_with_no_lock_is_refused(site: Site, repository: TestRepository, git_server: GitServer) -> None:
    files = {path: content for path, content in marker_project().items() if not path.endswith("uv.lock")}
    repository.commit(files)
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)

    response = site.install()

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "adapter-source-lock-missing"
    site.nothing_was_stored()


def test_a_declaration_outside_the_sync_versions_is_refused(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    files = project_files(_MARKER_PROJECT)
    declaration = json.loads(files["infrahub-sync-adapter.json"])
    files["infrahub-sync-adapter.json"] = json.dumps({**declaration, "sync_versions": "<1"}).encode()
    repository.commit({f"adapters/marker/{path}": content for path, content in files.items()})
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)

    response = site.install()

    assert (response.status_code, response.json()["error"]["code"]) == (422, "adapter-sync-version-unsupported")
    site.nothing_was_stored()


def test_an_index_that_cannot_be_reached_refuses_the_install_and_changes_no_active_version(  # noqa: PLR0913, PLR0917 - local service fixtures
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    authority: TestAuthority,
    index: PackageIndexServer,
    repository: TestRepository,
    git_server: GitServer,
) -> None:
    """FR-015, T235: every locked file must exist for both processor types, so the index must answer."""
    earlier = zip_bytes(adapter_members(name="marker", version="0.9.0"))
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    site = _new_site(tmp_path / "unreachable", monkeypatch, authority, index, index_address=unused_address())
    install_adapter_file(site.api.store, earlier)
    site.create_source("acme", git_server.address(), TOKEN)

    response = site.install()

    assert response.status_code == 502, response.text
    assert response.json()["error"]["code"] == "adapter-package-index-unavailable"
    assert site.api.store.read_adapter_version("marker", "1.0.0") is None
    assert site.api.store.read_stored_source("marker", "1.0.0") is None
    active = site.api.store.read_active_version("marker")
    assert active is not None
    assert active.adapter_version == "0.9.0"


def test_the_package_index_reads_share_the_time_limit_of_the_install(
    site: Site,
    repository: TestRepository,
    git_server: GitServer,
    index: PackageIndexServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Git read and the package index reads end within one limit, so the CLI's wait outlasts the request."""
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)
    monkeypatch.setattr(adapter_source_install, "FETCH_TIME_LIMIT_SECONDS", 1.0)
    real_read = adapter_actions.read_repository

    def reading_the_whole_limit(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401 - the arguments of the reader
        keywords["deadline"] = Deadline.after(600)
        tree = real_read(*arguments, **keywords)
        time.sleep(1.2)
        return tree

    monkeypatch.setattr(adapter_actions, "read_repository", reading_the_whole_limit)
    index.seen.clear()

    response = site.install()

    assert (response.status_code, response.json()["error"]["code"]) == (502, "adapter-package-index-unavailable")
    assert index.seen == []
    site.nothing_was_stored()
    assert len(site.events(_REFUSED)) == 1


def test_a_refused_token_is_refused_with_the_git_cause_and_no_record_holds_it(
    site: Site, repository: TestRepository, git_server: GitServer, caplog: pytest.LogCaptureFixture
) -> None:
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    wrong = "marker-git-token-wrong-0c3b"
    site.create_source("acme", git_server.address(), wrong)

    with caplog.at_level(logging.DEBUG):
        response = site.install()

    assert (response.status_code, response.json()["error"]["code"]) == (502, "adapter-git-unavailable")
    assert wrong not in response.text
    assert wrong not in caplog.text
    assert wrong not in store_dump(site.root)
    site.nothing_was_stored()


# --- The check (FR-055, T231) ------------------------------------------------------------------------


def test_a_check_fetches_the_source_runs_every_check_and_stores_nothing(
    site: Site,
    repository: TestRepository,
    git_server: GitServer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    earlier = zip_bytes(adapter_members(version="0.9.0", allowed_settings=["records_path", "encoding"]))
    install_adapter_file(site.api.store, earlier)
    config = site.api.store.create_configuration(
        SyncConfiguration.model_validate(sample_configuration_data("sample-prod", encoding="utf-8"))
    )
    repository.commit(sample_project())
    repository.tag("adapter-sample/1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)
    history_before = len(site.api.store.read_adapter_history("sample").items)
    dump_before = store_dump(site.root)

    with caplog.at_level(logging.DEBUG):
        response = site.install(reference="adapter-sample/1.0.0", directory="adapters/sample", check=True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["check"], body["history_id"], body["libraries_checked"]) == (True, None, True)
    assert body["adapter"] == {"name": "sample", "version": "1.0.0", "sha256": None}
    assert body["summary"] == {"validated": 1, "not_valid": 1}
    (item,) = body["configurations_not_valid"]
    assert item["config_id"] == config.config_id
    # The check read the metadata of the locked wheels from the index.
    assert site.index.seen != []
    assert any(header is not None for header in git_server.authorizations)
    assert TOKEN not in caplog.text
    assert TOKEN not in response.text
    # Nothing was stored: no version, no source, no history entry, no job; only the receipt and the audit.
    active = site.api.store.read_active_version("sample")
    assert active is not None
    assert active.adapter_version == "0.9.0"
    assert site.api.store.read_adapter_version("sample", "1.0.0") is None
    assert site.api.store.read_stored_source("sample", "1.0.0") is None
    assert len(site.api.store.read_adapter_history("sample").items) == history_before
    assert "adapter_build_jobs" not in store_dump(site.root)
    assert dump_before.count("adapter_version_sources VALUES") == store_dump(site.root).count(
        "adapter_version_sources VALUES"
    )


def test_a_check_with_a_refusal_answers_it_and_stores_nothing(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    files = marker_project()
    files["adapters/marker/uv.lock"] = files["adapters/marker/uv.lock"].replace(
        b'source = { registry = "https://pypi.org/simple" }', b'source = { editable = "../marker-lib" }'
    )
    repository.commit(files)
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)

    response = site.install(check=True)

    assert (response.status_code, response.json()["error"]["code"]) == (422, "adapter-source-local-path")
    site.nothing_was_stored()


# --- A run loads the version on a worker that installs it from the stored source (T241, T243) -------


def test_private_git_install_recovers_on_a_new_worker_and_reuses_the_verified_copy(  # noqa: PLR0914, PLR0915 - one scenario
    site: Site,
    repository: TestRepository,
    git_server: GitServer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A worker installs the version from the stored source and the index, never from Git (FR-030, T244).

    The first run of a worker installs the version, the second reuses the verified directory, and a
    worker with an empty disk installs it again. No run reaches the Git server.
    """
    from infrahub_sync.adapter_files.loading import (
        AdapterLoadSettings,
        load_registered_adapter,
        release_loaded_adapters,
    )
    from infrahub_sync.product_store.claim_proof import worker_claim_scope
    from infrahub_sync.service import worker_install
    from infrahub_sync.service.settings import runtime_network

    assert not hasattr(site.api.store, "put_adapter_file")
    assert not hasattr(site.api.store, "read_adapter_file")
    repository.commit(sample_project())
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)
    installs: list[str] = []
    real_install = worker_install.install_version

    def counting(*arguments: Any, **keywords: Any) -> Path:  # noqa: ANN401 - the arguments of the install
        installs.append(arguments[0].sha256)
        return real_install(*arguments, **keywords)

    accepted = site.install(directory="adapters/sample")
    assert accepted.status_code == 201, accepted.text
    # Decision of T270: the deletion of the adapter source of the active version is not refused. The
    # version keeps running from its stored source, and its row keeps the name and the address.
    removal = site.api.client.delete("/adapter-sources/acme", headers=admin_headers("remove-used-source"))
    assert removal.status_code == 204, removal.text
    assert site.api.store.read_adapter_source("acme") is None
    sync_configuration = SyncConfiguration.model_validate(sample_configuration_data())
    version = site.api.store.create_configuration(sync_configuration, registered_by=site.api.identifier("admin"))
    adapter = site.api.store.read_adapter_version("sample", "1.0.0")
    assert adapter is not None
    requests_after_install = len(git_server.authorizations)
    network = runtime_network()
    with redaction_scope():
        for seq, disk in enumerate(("first", "first", "replacement")):
            created = site.api.client.post(
                "/runs",
                headers=admin_headers(f"plan-{seq}"),
                json={
                    "operation": "plan",
                    "config_id": version.config_id,
                    "registry_version": version.registry_version,
                    "reason": "exercise the install on a worker",
                },
            )
            assert created.status_code in {200, 201, 202}, created.text
            run_id = created.json()["run"]["run_id"]
            run = site.api.store.lookup_run(run_id).value
            assert run is not None
            flow_id = run.prefect_executions[-1].flow_run_id
            settings = AdapterLoadSettings(unpack_directory=tmp_path / disk / "imports")
            monkeypatch.setattr(worker_install, "install_version", counting)
            install = worker_install.stored_source_installer(settings, network=network)
            with worker_claim_scope() as proof:
                assert site.api.store.claim_execution(
                    run_id, flow_id, worker_id="6d1f6f7e-0000-4000-8000-000000000001", proof=proof
                )
                try:
                    loaded = load_registered_adapter(
                        site.api.store,
                        run_id=run_id,
                        config_id=version.config_id,
                        registry_version=version.registry_version,
                        sync_configuration=sync_configuration,
                        scratch=tmp_path,
                        settings=AdapterLoadSettings(
                            unpack_directory=settings.unpack_directory,
                            install=install,
                        ),
                    )
                    assert loaded is not None
                    assert loaded.sha256 == adapter.sha256
                    assert loaded.adapter_class.__name__ == "SampleAdapter"
                    assert settings.unpack_directory is not None
                    assert loaded.directory == (
                        settings.unpack_directory / "installed" / "sample" / "1.0.0" / adapter.sha256
                    )
                finally:
                    release_loaded_adapters()
    # The first worker installed once and reused its directory; the replacement installed again.
    assert installs == [adapter.sha256, adapter.sha256]
    # The adapter list and the adapter page still name the deleted adapter source and its address.
    shown = site.api.client.get("/adapters/sample", headers=admin_headers()).json()
    listed = site.api.client.get("/adapters", headers=admin_headers()).json()["items"]
    for item in (shown, *listed):
        assert (item["active"]["version"], item["active"]["source"]["adapter_source"]) == ("1.0.0", "acme")
        assert item["active"]["source"]["address"] == git_server.address()
    # No run reached the Git server (FR-030, T244).
    assert len(git_server.authorizations) == requests_after_install
    assert TOKEN not in store_dump(site.root)


class _Stopped(BaseException):
    """Stands in for a stop that is not an `Exception`, such as a cancellation or an interrupt."""


def test_a_stop_during_the_install_releases_its_retry_key(
    site: Site, repository: TestRepository, git_server: GitServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue 469: a receipt left in progress would answer the retry `409 idempotency-in-progress`."""
    repository.commit(marker_project())
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)
    real_fetch = adapter_actions.fetch_and_check
    stops = [_Stopped()]

    def stopping_once(**keywords: Any) -> Any:  # noqa: ANN401 - the arguments of the fetch
        if stops:
            raise stops.pop()
        return real_fetch(**keywords)

    monkeypatch.setattr(adapter_actions, "fetch_and_check", stopping_once)

    with pytest.raises(_Stopped):
        site.install(key="stopped")
    retried = site.install(key="stopped")

    assert retried.status_code == 201, retried.text


# --- An adapter that depends on other adapters of the same repository (ADR 0073) --------------------


def _load_on_a_worker(site: Site, tmp_path: Path, adapter: str, run_key: str) -> Any:  # noqa: ANN401 - the loaded adapter
    """Plan a run of a configuration whose source is ``adapter``, and load the adapter as a worker does."""
    from infrahub_sync.adapter_files.loading import AdapterLoadSettings, load_registered_adapter
    from infrahub_sync.product_store.claim_proof import worker_claim_scope
    from infrahub_sync.service import worker_install
    from infrahub_sync.service.settings import runtime_network

    data = sample_configuration_data(f"{adapter}-prod")
    data["configuration"]["source"]["name"] = adapter
    sync_configuration = SyncConfiguration.model_validate(data)
    version = site.api.store.create_configuration(sync_configuration, registered_by=site.api.identifier("admin"))
    created = site.api.client.post(
        "/runs",
        headers=admin_headers(run_key),
        json={
            "operation": "plan",
            "config_id": version.config_id,
            "registry_version": version.registry_version,
            "reason": "load the adapter on a worker",
        },
    )
    assert created.status_code in {200, 201, 202}, created.text
    run_id = created.json()["run"]["run_id"]
    run = site.api.store.lookup_run(run_id).value
    assert run is not None
    settings = AdapterLoadSettings(unpack_directory=tmp_path / "worker" / "imports")
    install = worker_install.stored_source_installer(settings, network=runtime_network())
    with redaction_scope(), worker_claim_scope() as proof:
        assert site.api.store.claim_execution(
            run_id,
            run.prefect_executions[-1].flow_run_id,
            worker_id="6d1f6f7e-0000-4000-8000-000000000002",
            proof=proof,
        )
        return load_registered_adapter(
            site.api.store,
            run_id=run_id,
            config_id=version.config_id,
            registry_version=version.registry_version,
            sync_configuration=sync_configuration,
            scratch=tmp_path,
            settings=AdapterLoadSettings(unpack_directory=settings.unpack_directory, install=install),
        )


def test_an_adapter_that_subclasses_two_adapters_of_its_repository_installs_and_loads_through_the_chain(
    site: Site, repository: TestRepository, git_server: GitServer, tmp_path: Path
) -> None:
    """FR-008, FR-010 of the adapters repository: the shape of `peeringmanager`, `djangorestapi` and `genericrestapi`."""
    from infrahub_sync.adapter_files.loading import release_loaded_adapters

    commit = repository.commit(chain_repository())
    repository.tag("peering/v1.2.0")
    site.create_source("acme", git_server.address(), TOKEN)

    response = site.install(reference="peering/v1.2.0", directory=CHAIN_DIRECTORY)

    assert response.status_code == 201, response.text
    version = site.api.store.read_adapter_version("peering", "1.2.0")
    stored = site.api.store.read_stored_source("peering", "1.2.0")
    assert version is not None
    assert stored is not None
    assert version.git_commit == commit
    # The stored source holds the members below their paths, and no other adapter of the commit (FR-010).
    assert unpack_source(stored.content) == chain_source()
    # The checksum of the version covers the files of the members.
    assert stored.sha256 == version.sha256 == pack_source(chain_source()).sha256
    libraries = {entry["name"] for entry in json.loads(version.libraries)["libraries"]}
    assert libraries == {"infrahub-sync-peering", "infrahub-sync-django", "infrahub-sync-generic", "marker-lib"}
    try:
        loaded = _load_on_a_worker(site, tmp_path, "peering", "plan-peering")
        assert loaded is not None
        assert loaded.adapter_class.chain == ("peering", "django", "generic")
        assert [base.__module__ for base in loaded.adapter_class.__mro__[1:3]] == [
            "infrahub_sync_django.adapter",
            "infrahub_sync_generic.adapter",
        ]
        installed = sorted(path.name for path in loaded.directory.iterdir())
        assert "infrahub_sync_generic" in installed
        assert "infrahub_sync_unused" not in installed
        assert "marker_lib" in installed
    finally:
        release_loaded_adapters()


def test_a_change_to_a_member_is_another_checksum_for_the_same_version(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    """A member is part of the stored source: a change to it needs a new version of the adapter (FR-016)."""
    repository.commit(chain_repository())
    repository.tag("peering/v1.2.0")
    changed = chain_repository()
    changed["adapters/generic/infrahub_sync_generic/adapter.py"] += b"# a fix of the base adapter\n"
    repository.commit(changed)
    repository.tag("peering/v1.2.0-fix")
    site.create_source("acme", git_server.address(), TOKEN)
    assert site.install(key="first", reference="peering/v1.2.0", directory=CHAIN_DIRECTORY).status_code == 201

    refused = site.install(key="fix", reference="peering/v1.2.0-fix", directory=CHAIN_DIRECTORY)

    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "adapter-version-exists")


@pytest.mark.parametrize(
    ("old", "new", "condition"),
    [
        pytest.param(
            'directory = "../generic"', 'directory = "../../../generic"', "outside the fetched repository", id="outside"
        ),
        pytest.param(
            'source = { directory = "../django" }', 'source = { editable = "../django" }', "'editable'", id="editable"
        ),
    ],
)
def test_a_directory_outside_the_repository_or_an_editable_source_is_refused_and_nothing_is_stored(  # noqa: PLR0913, PLR0917 - local service fixtures
    site: Site, repository: TestRepository, git_server: GitServer, old: str, new: str, condition: str
) -> None:
    files = chain_repository()
    files[f"{CHAIN_DIRECTORY}/uv.lock"] = CHAIN_LOCK.replace(old, new).encode()
    repository.commit(files)
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)

    response = site.install(directory=CHAIN_DIRECTORY)

    assert (response.status_code, response.json()["error"]["code"]) == (422, "adapter-source-local-path")
    assert condition in response.json()["error"]["message"]
    assert site.index.seen == []
    site.nothing_was_stored("peering")
    assert site.api.store.read_adapter_version("peering", "1.2.0") is None
    assert site.api.store.read_stored_source("peering", "1.2.0") is None


def test_an_adapter_with_no_directory_source_stores_the_same_source_as_before(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    """FR-011: other adapters in the commit change nothing in the stored source or the checksum of `marker`."""
    repository.commit({**marker_project(), **chain_repository()})
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)

    assert site.install().status_code == 201

    version = site.api.store.read_adapter_version("marker", "1.0.0")
    assert version is not None
    assert version.sha256 == pack_source(project_files(_MARKER_PROJECT)).sha256
