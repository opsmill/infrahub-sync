"""The install from an adapter source (spec 031, T163; FR-020, FR-055, FR-057, FR-061, SC-001, SC-016).

``POST /adapters/install/adapter-source`` names an adapter source, a tag or a commit and an optional
directory, and never a token or an address. The Sync API records a ``waiting`` build job that copies
the address of the adapter source under its lock, and starts the flow run of the job; it reads no
repository. The worker reads the repository with ``git`` (T162), applies the rules of a source and
the reserved names, then builds and installs, or, for ``check``, validates the configurations with
the declaration only and stores no version, no file and no history entry.

The repositories are served over HTTPS by ``git http-backend`` in a thread of the test, the package
index by a thread of the test, and the worker receives its access values through the worker route of
the in-process Sync API, as a worker does. A reserved name is checked against the OpsMill address,
which no test can serve, with a reader that returns the files and says whether the reference is a tag.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.account_roles import Role
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.adapter_files.source_archive import project_files, source_archive_limits
from infrahub_sync.adapter_files.worker_download import PackageIndex, PackageIndexSetting
from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.execution import redaction_scope
from infrahub_sync.service.adapter_build_flow import (
    BuildAccess,
    BuildEnvironment,
    ReadSource,
    git_source_reader,
    released_build_access,
    run_build_job,
)
from infrahub_sync.service.adapter_checks import OPSMILL_REPOSITORY, is_opsmill_repository
from infrahub_sync.service.auth import apply_worker_account
from infrahub_sync.service.credential_client import release_build_access
from infrahub_sync.service.orchestration import Submission
from infrahub_sync.service.settings import WorkerSettings
from tests.adapter_files.archives import adapter_members, declaration_bytes, zip_bytes
from tests.adapter_files.git_server import GIT, GitServer, TestRepository
from tests.adapter_files.package_index import PackageIndexServer, TestAuthority, unused_address
from tests.adapter_files.test_worker_build import marker_library_wheel
from tests.product_store.sample_adapters import sample_package_data
from tests.service.account_api import Orchestration
from tests.service.adapter_access_api import API_URL, InProcessApi, admin_headers, build_access_api, store_dump

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from httpx import Response

    from infrahub_sync.adapter_files.process_group import Deadline
    from infrahub_sync.product_store import BuildJob
    from infrahub_sync.service.adapter_build_flow import GitSourceReader
    from tests.service.account_api import AccountApi

pytestmark = pytest.mark.skipif(GIT is None, reason="the reader of an adapter source runs the program git")

PATH = "/adapters/install/adapter-source"
WORKER = "6d1f6f7e-0000-4000-8000-000000000001"
WORKER_TOKEN = "worker-token-of-the-adapter-source-test"  # noqa: S105 - a test value, not a secret.
# Test values only; they reach no system.
TOKEN = "marker-git-token-5a7c1e9d3b2f4608"  # noqa: S105 - a test value, not a secret.
REASON = "the fix of the adapter"
FORK = "https://github.com/someone/infrahub-sync"
_MARKER_PROJECT = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker"
_UV = os.environ.get("INFRAHUB_SYNC_TEST_UV") or shutil.which("uv")
_BUILD_FAILED = "infrahub_sync.adapter.build_failed"
_REFUSED = "infrahub_sync.adapter.install_refused"


class _Orchestration(Orchestration):
    """Records each flow run that the Sync API starts."""

    def __init__(self) -> None:
        self.submitted: list[dict[str, object]] = []

    async def submit(self, parameters: dict[str, object], *, idempotency_key: str) -> Submission:
        del idempotency_key
        self.submitted.append(parameters)
        return Submission(flow_run_id=f"flow-{len(self.submitted)}", state="scheduled")


@dataclass
class Site:
    """The Sync API of one case, its orchestrator, its root, and the certificates of the test servers."""

    api: AccountApi
    root: Path
    bundle: Path
    orchestration: _Orchestration = field(default_factory=_Orchestration)

    def create_source(self, name: str, address: str, token: str | None = None) -> None:
        body: dict[str, Any] = {"name": name, "address": address}
        if token is not None:
            body["token"] = token
        response = self.api.client.post("/adapter-sources", headers=admin_headers(f"source-{name}"), json=body)
        assert response.status_code == 201, response.text

    def install(self, key: str = "install-1", **fields: Any) -> Response:  # noqa: ANN401 - fields of the body
        body = {"adapter_source": "acme", "reference": "v1.0.0", "reason": REASON, **fields}
        return self.api.client.post(PATH, headers=admin_headers(key), json=body)

    def environment(
        self,
        *,
        git_reader: GitSourceReader | None = None,
        access: Callable[[BuildJob], BuildAccess] | None = None,
        setting: PackageIndexSetting | None = None,
    ) -> BuildEnvironment:
        release = partial(
            release_build_access,
            settings=WorkerSettings(api_url=API_URL, token=WORKER_TOKEN),
            transport=InProcessApi(self.api),
        )
        return BuildEnvironment(
            projection=self.api.store,
            worker_identity=WORKER,
            provided=packaged_provided_libraries(),
            limits=DEFAULT_ARCHIVE_LIMITS,
            source_max_bytes=16 * 1024 * 1024,
            image_adapter_names=frozenset({"netbox"}),
            time_limit_seconds=120,
            scratch=self.root / "scratch",
            machine="x86_64",
            ca_bundle=self.bundle,
            # The build network of the worker; by default an index that answers nothing (FR-068).
            setting=setting or PackageIndexSetting(PackageIndex(unused_address())),
            access=access or partial(released_build_access, worker_identity=WORKER, release=release),
            git_reader=git_reader or git_source_reader(limits=source_archive_limits(), ca_bundle=self.bundle),
            uv=_UV,
        )

    @staticmethod
    def run(build_job_id: str, environment: BuildEnvironment) -> BuildJob:
        with redaction_scope() as registry:
            job = run_build_job(build_job_id, environment, secrets=registry)
        assert job is not None
        return job

    def events(self, event_type: str) -> list[Any]:
        return [event for event in self.api.events() if event.event_type == event_type]


@pytest.fixture(name="authority", scope="module")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


@pytest.fixture(name="site")
def _site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, authority: TestAuthority) -> Site:
    api = build_access_api(tmp_path / "sync", monkeypatch)
    apply_worker_account(api.store, WORKER_TOKEN)
    site = Site(api, tmp_path.resolve(), authority.bundle(tmp_path / "bundle.pem"))
    monkeypatch.setattr(api.service, "_orchestration", site.orchestration)
    return site


@pytest.fixture(name="repository")
def _repository(tmp_path: Path) -> TestRepository:
    return TestRepository(tmp_path / "repositories")


@pytest.fixture(name="git_server")
def _git_server(authority: TestAuthority, repository: TestRepository) -> Iterator[GitServer]:
    with GitServer(authority, repository.root, token=TOKEN) as server:
        yield server


def _sample_project(prefix: str = "adapters/sample/") -> dict[str, bytes]:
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


def _marker_project(prefix: str = "adapters/marker/", extra: Mapping[str, bytes] | None = None) -> dict[str, bytes]:
    files: dict[str, bytes] = {**project_files(_MARKER_PROJECT), **(extra or {})}
    files["CHANGELOG.md"] = b"not a file of the source\n"
    return {f"{prefix}{path}": content for path, content in files.items()}


def _reader(files: Mapping[str, bytes], *, tag: str | None) -> GitSourceReader:
    """Return a reader of the OpsMill repository, which no test can serve: the files, a commit and the tag."""

    def read(job: BuildJob, token: str | None, *, work: Path, deadline: Deadline) -> ReadSource:
        del job, token, work, deadline
        return ReadSource(files=files, commit="d" * 40, tag=tag)

    return read


def _no_token(_job: BuildJob) -> BuildAccess:
    return BuildAccess()


# --- The request ---------------------------------------------------------------------------------


def test_an_install_records_a_waiting_job_with_the_address_of_the_adapter_source(site: Site) -> None:
    site.create_source("acme", "https://git.example.com/network/adapters.git", TOKEN)

    site.api.store.set_account_role(site.api.identifier("alice"), Role.ADAPTER_MANAGER, granted=True)
    response = site.api.client.post(
        PATH,
        headers={**site.api.token_headers("alice"), "Idempotency-Key": "delegated-build"},
        json={
            "adapter_source": "acme",
            "reference": "adapter-acme/1.0.0",
            "directory": "adapters/acme",
            "reason": REASON,
        },
    )

    assert response.status_code == 202, response.text
    body = response.json()
    assert (body["state"], body["check"], body["adapter"], body["install"]) == ("waiting", False, None, None)
    assert body["source"] == {
        "kind": "adapter-source",
        "sha256": None,
        "adapter_source": "acme",
        "address": "https://git.example.com/network/adapters.git",
        "reference": "adapter-acme/1.0.0",
        "directory": "adapters/acme",
        "commit": None,
    }
    assert site.orchestration.submitted == [{"build_job_id": body["build_job_id"]}]
    job = site.api.store.read_build_job(body["build_job_id"])
    assert job is not None
    assert (job.adapter_source_address, job.requested_by) == (
        "https://git.example.com/network/adapters.git",
        site.api.identifier("alice"),
    )
    assert TOKEN not in response.text
    assert TOKEN not in store_dump(site.root)


def test_a_repeat_with_the_same_key_answers_the_same_job_and_starts_no_other(site: Site) -> None:
    site.create_source("acme", "https://git.example.com/network/adapters.git")

    first = site.install(key="same")
    second = site.install(key="same")
    other = site.install(key="same", reference="v2.0.0")

    assert (first.status_code, second.status_code) == (202, 202)
    assert first.json()["build_job_id"] == second.json()["build_job_id"]
    assert len(site.orchestration.submitted) == 1
    assert (other.status_code, other.json()["error"]["code"]) == (409, "idempotency-conflict")


def test_an_adapter_source_with_a_job_in_progress_is_not_deleted(site: Site) -> None:
    site.create_source("acme", "https://git.example.com/network/adapters.git")
    assert site.install().status_code == 202

    response = site.api.client.delete("/adapter-sources/acme", headers=admin_headers("delete-1"))

    assert (response.status_code, response.json()["error"]["code"]) == (409, "adapter-source-in-use")


def test_an_unknown_adapter_source_is_refused_and_nothing_is_stored(site: Site) -> None:
    response = site.install(adapter_source="missing")

    assert (response.status_code, response.json()["error"]["code"]) == (404, "adapter-source-not-found")
    assert "adapter_build_jobs VALUES" not in store_dump(site.root)
    assert site.orchestration.submitted == []
    (refused,) = site.events(_REFUSED)
    assert refused.details.cause == "adapter-source-not-found"


@pytest.mark.parametrize(
    "fields",
    [
        {"reference": "--upload-pack=touch"},
        {"reference": "v1..2"},
        {"directory": "../outside"},
        {"directory": "/absolute"},
        {"token": TOKEN},
        {"address": "https://evil.example.com/a.git"},
    ],
    ids=["option", "dots", "parent", "absolute", "token", "address"],
)
def test_a_request_with_a_value_outside_the_rules_is_refused(site: Site, fields: dict[str, str]) -> None:
    site.create_source("acme", "https://git.example.com/network/adapters.git")

    response = site.install(**fields)

    assert response.status_code == 422, response.text
    assert site.orchestration.submitted == []


def test_an_account_that_is_not_an_administrator_is_refused(site: Site) -> None:
    site.create_source("acme", "https://git.example.com/network/adapters.git")
    headers = {**site.api.token_headers("alice"), "Idempotency-Key": "alice-1"}

    response = site.api.client.post(
        PATH, headers=headers, json={"adapter_source": "acme", "reference": "v1.0.0", "reason": REASON}
    )

    assert (response.status_code, response.json()["error"]["code"]) == (403, "forbidden")


# --- The reserved names (FR-020, SC-016) ------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "tag", "cause"),
    [
        pytest.param(OPSMILL_REPOSITORY, "adapter-netbox/1.5.0", None, id="opsmill-at-a-tag"),
        pytest.param(OPSMILL_REPOSITORY, None, "adapter-name-reserved", id="opsmill-at-a-commit"),
        # The clone address and the other spellings of the OpsMill repository are the same repository.
        pytest.param(f"{OPSMILL_REPOSITORY}.git", "adapter-netbox/1.5.0", None, id="clone-address-at-a-tag"),
        pytest.param("HTTPS://GitHub.com/opsmill/infrahub-sync/", "adapter-netbox/1.5.0", None, id="case-and-slash"),
        pytest.param(f"{OPSMILL_REPOSITORY}.git", None, "adapter-name-reserved", id="clone-address-at-a-commit"),
        pytest.param(FORK, "adapter-netbox/1.5.0", "adapter-name-reserved", id="another-address-at-a-tag"),
    ],
)
def test_a_reserved_name_is_installed_only_from_the_opsmill_repository_at_a_tag(
    site: Site, address: str, tag: str | None, cause: str | None
) -> None:
    site.create_source("opsmill", address)
    files = project_files(_MARKER_PROJECT)
    declaration = json.loads(files["infrahub-sync-adapter.json"])
    files["infrahub-sync-adapter.json"] = json.dumps({**declaration, "name": "netbox"}).encode()
    reference = tag or "d" * 40
    # A check stops after the rule of a reserved name: a job that passes it ends built.
    accepted = site.install(adapter_source="opsmill", reference=reference, directory="adapters/netbox", check=True)
    assert accepted.status_code == 202, accepted.text

    job = site.run(
        accepted.json()["build_job_id"],
        site.environment(git_reader=_reader(files, tag=tag), access=_no_token),
    )

    if cause is None:
        assert (job.state, job.cause, job.git_commit) == ("built", None, "d" * 40)
        assert job.install_result is not None
        assert job.install_result["body"]["adapter"]["name"] == "netbox"
    else:
        assert (job.state, job.cause) == ("failed", cause)
        assert "https://github.com/opsmill/infrahub-sync" in (job.message or "")
        (failed,) = site.events(_BUILD_FAILED)
        assert failed.details.cause == cause
    assert site.api.store.read_adapter_version("netbox", "1.0.0") is None


def test_a_library_from_a_local_path_ends_the_job_failed_before_any_download(
    site: Site, repository: TestRepository, git_server: GitServer
) -> None:
    # The Sync API reads no repository, so the worker refuses the lock, before the download step (FR-075).
    files = _sample_project()
    files["adapters/sample/uv.lock"] = files["adapters/sample/uv.lock"].replace(
        b'source = { registry = "https://pypi.org/simple" }', b'source = { editable = "../marker-lib" }'
    )
    repository.commit(files)
    repository.tag("v1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)
    accepted = site.install(directory="adapters/sample")
    assert accepted.status_code == 202, accepted.text

    # The package index of the worker answers nothing: a download would end the job with another cause.
    job = site.run(accepted.json()["build_job_id"], site.environment())

    assert (job.state, job.cause, job.cause_library) == ("failed", "adapter-source-local-path", "marker-lib")
    assert "marker-lib" in (job.message or "")
    (failed,) = site.events(_BUILD_FAILED)
    assert failed.details.cause == "adapter-source-local-path"
    assert site.api.store.read_adapter_version("sample", "1.0.0") is None


# --- The check (FR-055) ----------------------------------------------------------------------------


def test_a_check_reads_the_repository_validates_and_stores_only_the_job(
    site: Site,
    repository: TestRepository,
    git_server: GitServer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    earlier = zip_bytes(adapter_members(version="0.9.0", allowed_settings=["records_path", "encoding"]))
    installed = site.api.client.post(
        "/adapters/install/file", headers=admin_headers("file-1"), params={"reason": REASON}, content=earlier
    )
    assert installed.status_code == 201, installed.text
    config = site.api.store.create_configuration(
        ConfigurationPackage.model_validate(sample_package_data("sample-prod", encoding="utf-8"))
    )
    commit = repository.commit(_sample_project())
    repository.tag("adapter-sample/1.0.0")
    site.create_source("acme", git_server.address(), TOKEN)
    history_before = len(site.api.store.read_adapter_history("sample").items)
    accepted = site.install(reference="adapter-sample/1.0.0", directory="adapters/sample", check=True)
    assert accepted.status_code == 202, accepted.text
    real = git_source_reader(limits=source_archive_limits(), ca_bundle=site.bundle)
    left: list[str] = []

    def scanning(job: BuildJob, token: str | None, *, work: Path, deadline: Any) -> ReadSource:  # noqa: ANN401
        read = real(job, token, work=work, deadline=deadline)
        # The work directory of the read, before the job removes it: no file holds the token.
        left.extend(str(path) for path in work.rglob("*") if path.is_file() and TOKEN.encode() in path.read_bytes())
        return read

    with caplog.at_level(logging.DEBUG):
        job = site.run(accepted.json()["build_job_id"], site.environment(git_reader=scanning))

    assert (job.state, job.cause, job.check, job.git_commit) == ("built", None, True, commit)
    assert job.sha256 is None
    assert job.install_result is not None
    body = job.install_result["body"]
    assert (body["check"], body["history_id"], body["libraries_checked"]) == (True, None, False)
    assert body["adapter"] == {"name": "sample", "version": "1.0.0", "sha256": None}
    assert body["summary"] == {"validated": 1, "not_valid": 1}
    (item,) = body["configurations_not_valid"]
    assert item["config_id"] == config.config_id
    # The token reached the server, and nothing that the job left holds it.
    assert any(header is not None for header in git_server.authorizations)
    assert left == []
    assert TOKEN not in caplog.text
    assert TOKEN not in store_dump(site.root)
    # Nothing but the job was stored: the active version and the history did not change.
    active = site.api.store.read_active_version("sample")
    assert active is not None
    assert active.adapter_version == "0.9.0"
    assert site.api.store.read_adapter_version("sample", "1.0.0") is None
    assert len(site.api.store.read_adapter_history("sample").items) == history_before
    answer = site.api.client.get(f"/adapter-builds/{job.build_job_id}", headers=admin_headers())
    assert answer.json()["install"]["libraries_checked"] is False


def test_a_refused_token_ends_the_job_with_the_git_cause_and_no_record_holds_it(
    site: Site, repository: TestRepository, git_server: GitServer, caplog: pytest.LogCaptureFixture
) -> None:
    repository.commit(_sample_project())
    repository.tag("v1.0.0")
    wrong = "marker-git-token-wrong-0c3b"
    site.create_source("acme", git_server.address(), wrong)
    accepted = site.install(directory="adapters/sample", check=True)

    with caplog.at_level(logging.DEBUG):
        job = site.run(accepted.json()["build_job_id"], site.environment())

    assert (job.state, job.cause) == ("failed", "adapter-git-unavailable")
    assert wrong not in (job.message or "")
    assert wrong not in caplog.text
    assert wrong not in store_dump(site.root)


# --- The install and its history (FR-057, SC-001) -----------------------------------------------------


@pytest.mark.skipif(_UV is None, reason="the download step runs the program uv")
def test_an_install_at_a_tag_builds_installs_and_records_the_adapter_source_in_the_history(
    site: Site, repository: TestRepository, git_server: GitServer, authority: TestAuthority, tmp_path: Path
) -> None:
    commit = repository.commit(_marker_project())
    repository.tag("adapter-marker/1.0.0")
    repository.commit(_marker_project(extra={"README.md": b"a later commit\n"}))
    site.create_source("acme", git_server.address(), TOKEN)
    with PackageIndexServer(authority) as index:
        index.add(marker_library_wheel(tmp_path / "wheels"))
        accepted = site.install(reference="adapter-marker/1.0.0", directory="adapters/marker")
        assert accepted.status_code == 202, accepted.text

        job = site.run(
            accepted.json()["build_job_id"], site.environment(setting=PackageIndexSetting(PackageIndex(index.address)))
        )

    assert (job.state, job.cause, job.git_commit) == ("built", None, commit)
    assert job.install_result is not None
    assert job.install_result["status"] == 201
    (entry,) = site.api.store.read_adapter_history("marker").items
    assert entry.source_kind == "adapter-source"
    assert dict(entry.source) == {
        "adapter_source": "acme",
        "address": git_server.address(),
        "reference": "adapter-marker/1.0.0",
        "directory": "adapters/marker",
        "commit": commit,
    }
    history = site.api.client.get("/adapters/marker/history", headers=admin_headers()).json()
    assert history["items"][0]["source"]["commit"] == commit
    assert TOKEN not in store_dump(site.root)


@pytest.mark.parametrize(
    ("address", "opsmill"),
    [
        pytest.param(OPSMILL_REPOSITORY, True, id="as-written"),
        pytest.param(f"{OPSMILL_REPOSITORY}.git", True, id="clone-address"),
        pytest.param(f"{OPSMILL_REPOSITORY}/", True, id="trailing-slash"),
        pytest.param(f"{OPSMILL_REPOSITORY}.git/", True, id="clone-address-and-slash"),
        pytest.param("HTTPS://GITHUB.COM/opsmill/infrahub-sync", True, id="case-of-scheme-and-host"),
        pytest.param(FORK, False, id="fork"),
        pytest.param("https://github.com/opsmill/infrahub-sync-fork", False, id="longer-name"),
        pytest.param("https://github.com/opsmill/infrahub-sync.github", False, id="another-suffix"),
        pytest.param("https://github.com.example/opsmill/infrahub-sync", False, id="another-host"),
        pytest.param("https://github.com/opsmill/infrahub-sync/adapters", False, id="extra-segment"),
        pytest.param("https://github.com/opsmill/infrahub-sync?x=1", False, id="query"),
        pytest.param("http://github.com/opsmill/infrahub-sync", False, id="http"),
        pytest.param("https://github.com/OpsMill/infrahub-sync", False, id="case-of-the-path"),
        pytest.param("https://github.com:8443/opsmill/infrahub-sync", False, id="port"),
        pytest.param("https://user@github.com/opsmill/infrahub-sync", False, id="user"),
        pytest.param(f"{OPSMILL_REPOSITORY}.git.git", False, id="two-git-suffixes"),
        pytest.param(f"{OPSMILL_REPOSITORY}//", False, id="two-slashes"),
        pytest.param(f"{OPSMILL_REPOSITORY}#main", False, id="fragment"),
    ],
)
def test_the_opsmill_repository_is_recognised_in_its_equivalent_spellings_only(address: str, opsmill: bool) -> None:  # noqa: FBT001
    assert is_opsmill_repository(address) is opsmill


def test_an_http_address_is_refused_when_the_adapter_source_is_created(site: Site) -> None:
    response = site.api.client.post(
        "/adapter-sources",
        headers=admin_headers("http"),
        json={"name": "opsmill", "address": "http://github.com/opsmill/infrahub-sync"},
    )

    assert (response.status_code, response.json()["error"]["code"]) == (422, "adapter-source-address-invalid")
