"""The check of the list of maintained adapters before a Sync release (spec 031, T274; FR-098, SC-006, SC-021).

For each listed adapter, the check reads the adapter at its listed commit, reads the requirements of
each locked wheel from the package index (T235), and runs ``version_causes`` under the libraries of
``infrahub_sync/provided_libraries.json``, for each processor type of the Sync image. A release whose
list gives a cause cannot be published (step 3 of a release, `RELEASING.md`).

The offline cases check the shape of the shipped list without the network, and run the check over a
list of the test, a local Git repository served over HTTPS and a local package index. The case
marked ``integration`` runs the check over the shipped list: it reads each listed adapter from GitHub
and the requirements of its locked wheels from the default package index (PyPI). The unit tier does
not select it; ``invoke tests.tests-maintained-adapters`` runs it and fails on a skip, and the job
``maintained-adapters`` of ``workflow-tests.yml`` runs that task.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.adapter_files.declaration import SYNC_ADAPTER_NAMES
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.adapter_files.source_archive import project_files
from infrahub_sync.execution import redaction_scope
from infrahub_sync.service.adapter_actions import process_adapter_settings
from infrahub_sync.service.maintained_adapters import (
    MaintainedAdapter,
    listed_version_causes,
    normalized_address,
    packaged_maintained_adapters,
)
from infrahub_sync.service.settings import RUNTIME_INDEX_URL_ENV
from tests.adapter_files.git_server import GIT, GitServer, TestRepository
from tests.adapter_files.package_index import PackageIndexServer, TestAuthority, marker_library_wheel
from tests.service.test_adapter_install_adapter_source import _MARKER_PROJECT, TOKEN, marker_project

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


OPSMILL_REPOSITORY = "https://github.com/opsmill/infrahub-sync-adapters"
FULL_COMMIT = re.compile(r"[0-9a-f]{40}")


def test_the_shipped_list_names_adapters_of_the_opsmill_repository() -> None:
    """Each entry reads an adapter of `opsmill/infrahub-sync-adapters`, in its own `adapters/<name>` directory."""
    listed = packaged_maintained_adapters()

    assert listed, "the shipped list names no adapter"
    for entry in listed:
        assert normalized_address(entry.repository) == OPSMILL_REPOSITORY, entry
        assert entry.directory == f"adapters/{entry.name}", entry
        assert FULL_COMMIT.fullmatch(entry.commit), entry


def test_the_shipped_list_names_no_adapter_that_is_part_of_sync() -> None:
    """A start skips a listed `infrahub` while its name is reserved, so an entry for it would do nothing."""
    assert not {entry.name for entry in packaged_maintained_adapters()} & SYNC_ADAPTER_NAMES


@pytest.mark.integration
def test_every_version_of_the_shipped_list_runs_under_this_release() -> None:
    """Step 3 of a release: the check reads each listed adapter from GitHub and PyPI and gives no cause.

    The settings are the defaults, so a package index set in the environment of the run is not used.
    """
    with redaction_scope():
        causes = listed_version_causes(packaged_maintained_adapters(), settings=process_adapter_settings(environ={}))

    assert causes == {}


@pytest.fixture(name="authority", scope="module")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


@pytest.fixture(name="git_server")
def _git_server(
    authority: TestAuthority, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[GitServer, TestRepository]]:
    if GIT is None:
        pytest.skip("the check reads an adapter with the program git")
    repository = TestRepository(tmp_path / "repositories")
    with PackageIndexServer(authority) as index, GitServer(authority, repository.root) as server:
        index.add(marker_library_wheel(tmp_path / "wheels"))
        monkeypatch.setenv("SSL_CERT_FILE", str(authority.bundle(tmp_path / "bundle.pem")))
        monkeypatch.setenv(RUNTIME_INDEX_URL_ENV, index.address)
        yield server, repository


def _marker_with(**declared: object) -> dict[str, bytes]:
    files = project_files(_MARKER_PROJECT)
    declaration = json.loads(files["infrahub-sync-adapter.json"])
    files["infrahub-sync-adapter.json"] = json.dumps({**declaration, **declared}).encode()
    return {f"adapters/marker/{path}": content for path, content in files.items()}


def _entry(server: GitServer, commit: str, version: str = "1.0.0") -> MaintainedAdapter:
    return MaintainedAdapter(
        name="marker",
        repository=server.address(),
        directory="adapters/marker",
        tag=f"marker/v{version}",
        commit=commit,
    )


def test_a_listed_version_that_runs_under_the_release_gives_no_cause(
    git_server: tuple[GitServer, TestRepository],
) -> None:
    server, repository = git_server
    commit = repository.commit(marker_project())

    with redaction_scope():
        causes = listed_version_causes([_entry(server, commit)], settings=process_adapter_settings())

    assert causes == {}
    assert TOKEN not in json.dumps(causes)


def test_a_listed_version_outside_the_sync_versions_of_the_release_gives_its_cause(
    git_server: tuple[GitServer, TestRepository],
) -> None:
    """SC-021: the declaration does not include the version of this Sync release."""
    server, repository = git_server
    commit = repository.commit(_marker_with(sync_versions="<1"))

    with redaction_scope():
        causes = listed_version_causes([_entry(server, commit)], settings=process_adapter_settings())

    assert causes == {"marker": ("adapter-sync-version-unsupported",)}


def test_a_list_that_names_another_version_than_the_listed_commit_gives_a_cause(
    git_server: tuple[GitServer, TestRepository],
) -> None:
    server, repository = git_server
    commit = repository.commit(marker_project())

    with redaction_scope():
        causes = listed_version_causes([_entry(server, commit, "2.0.0")], settings=process_adapter_settings())

    assert causes == {"marker": ("adapter-declaration-invalid",)}


def test_the_check_uses_the_libraries_of_the_sync_package() -> None:
    """The libraries are those of `provided_libraries.json`, the file that step 1 of a release fixes."""
    assert process_adapter_settings().provided.versions == packaged_provided_libraries().versions


def test_a_listed_version_in_another_spelling_of_the_declared_version_gives_no_cause(
    git_server: tuple[GitServer, TestRepository],
) -> None:
    """The tag ``marker/v1.0.0-rc1`` names the version ``1.0.0rc1`` that the declaration ``1.0.0-rc1`` records."""
    server, repository = git_server
    commit = repository.commit(_marker_with(version="1.0.0-rc1"))

    with redaction_scope():
        causes = listed_version_causes([_entry(server, commit, "1.0.0-rc1")], settings=process_adapter_settings())

    assert causes == {}
