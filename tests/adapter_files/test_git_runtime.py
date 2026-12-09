"""The Git runtime directory of a version: the metadata of the installed wheels (spec 031)."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from infrahub_sync.adapter_files import git_runtime
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, AdapterFileError

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.adapter_files.archive import ArchiveLimits


def test_an_installed_wheel_whose_metadata_is_not_text_is_refused_as_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    members = {
        "vendor/__init__.py": b"",
        "vendor-1.0.dist-info/METADATA": b"Name: vendor\nVersion: \xff\xfe\n",
    }
    monkeypatch.setattr(git_runtime, "download_libraries", lambda *_args, **_kwargs: tmp_path / "wheels")
    monkeypatch.setattr(git_runtime, "runtime_members", lambda *_args: members)
    source = SimpleNamespace(lock=SimpleNamespace(libraries=lambda *_args: ()), project_name="adapter")

    with pytest.raises(AdapterFileError) as error:
        git_runtime.prepare_directory(
            cast("Any", source),
            target=cast("Any", None),
            provided={},
            setting=cast("Any", None),
            work=tmp_path,
            limits=DEFAULT_ARCHIVE_LIMITS,
            deadline=cast("Any", None),
        )

    assert error.value.code == "adapter-file-unreadable"


@pytest.mark.parametrize(
    "limits",
    [
        pytest.param(replace(DEFAULT_ARCHIVE_LIMITS, max_members=2), id="members"),
        pytest.param(replace(DEFAULT_ARCHIVE_LIMITS, max_unpacked_bytes=8), id="unpacked-bytes"),
    ],
)
def test_a_runtime_tree_over_the_limits_is_refused_before_any_file_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limits: ArchiveLimits
) -> None:
    members = {"vendor/__init__.py": b"0123456789", "vendor/core.py": b""}
    monkeypatch.setattr(git_runtime, "download_libraries", lambda *_args, **_kwargs: tmp_path / "wheels")
    monkeypatch.setattr(git_runtime, "runtime_members", lambda *_args: members)
    source = SimpleNamespace(lock=SimpleNamespace(libraries=lambda *_args: ()), project_name="adapter")

    with pytest.raises(AdapterFileError) as error:
        git_runtime.prepare_directory(
            cast("Any", source),
            target=cast("Any", None),
            provided={},
            setting=cast("Any", None),
            work=tmp_path,
            limits=limits,
            deadline=cast("Any", None),
        )

    assert error.value.code == "adapter-file-unreadable"
    assert not (tmp_path / "runtime").exists()


# --- The members of a source: other directories of the repository (ADR-0072) ----------------------


def _chain_source() -> Any:  # noqa: ANN401 - the checked source of the chain
    from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
    from infrahub_sync.adapter_files.source_archive import check_source
    from tests.adapter_files.chain_projects import chain_source

    return check_source(chain_source(), provided=packaged_provided_libraries().versions)


def test_the_package_of_each_member_is_installed_with_a_dist_info_of_its_own(tmp_path: Path) -> None:
    from infrahub_sync.adapter_files.worker_download import runtime_members

    installed = tmp_path / "libraries"
    installed.mkdir()

    members = runtime_members(_chain_source(), installed)

    assert {path for path in members if not path.endswith(("METADATA", "WHEEL", "RECORD"))} == {
        "infrahub_sync_peering/__init__.py",
        "infrahub_sync_peering/adapter.py",
        "infrahub_sync_django/__init__.py",
        "infrahub_sync_django/adapter.py",
        "infrahub_sync_generic/__init__.py",
        "infrahub_sync_generic/adapter.py",
    }
    metadata = members["infrahub_sync_django-1.0.0.dist-info/METADATA"].decode()
    assert "Name: infrahub-sync-django\nVersion: 1.0.0\n" in metadata
    assert "Requires-Dist: infrahub-sync-generic\n" in metadata
    record = members["infrahub_sync_generic-1.1.0.dist-info/RECORD"].decode()
    assert "infrahub_sync_generic/adapter.py,sha256=" in record
    assert "infrahub_sync_django/adapter.py" not in record


def test_a_carried_library_that_installs_files_of_the_package_of_a_member_is_refused(tmp_path: Path) -> None:
    from infrahub_sync.adapter_files.worker_download import BuildProcessError, runtime_members

    installed = tmp_path / "libraries"
    (installed / "infrahub_sync_generic").mkdir(parents=True)
    (installed / "infrahub_sync_generic" / "adapter.py").write_bytes(b"")

    with pytest.raises(BuildProcessError) as refused:
        runtime_members(_chain_source(), installed)

    assert refused.value.details == {"field": "infrahub_sync_generic/adapter.py"}


def test_the_metadata_that_sync_writes_for_a_member_is_not_compared_with_the_stored_libraries() -> None:
    """FR-102 compares installed wheels; a member, like the project, is written by Sync from its files."""
    from infrahub_sync.adapter_files.archive import CarriedDistribution
    from infrahub_sync.adapter_files.libraries import stored_libraries_of

    member = CarriedDistribution(
        directory="infrahub_sync_generic-1.1.0.dist-info",
        name="infrahub-sync-generic",
        version="1.1.0",
        requires=("something-else",),
        wheel_tags=None,
        record=None,
        entry_point_groups=frozenset(),
    )
    stored = stored_libraries_of([("infrahub-sync-peering", "1.2.0", [], [])])

    git_runtime.check_installed_requirements(
        [member], stored, project="infrahub-sync-peering", members=("infrahub-sync-generic",)
    )
    with pytest.raises(git_runtime.InstalledRequirementsMismatchError):
        git_runtime.check_installed_requirements([member], stored, project="infrahub-sync-peering")
