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
