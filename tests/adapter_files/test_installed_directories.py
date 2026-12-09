"""The directories of installed versions that a worker keeps (spec 031, T240; FR-030, FR-030c, SC-005).

`unpacked_copies.acquire_git_directory` leases the directory of a version, named
`<name>/<version>/<sha256 of the stored source>` (T229). A missing directory is installed in a scratch
location, and the directory and its manifest are published by atomic rename. Each lease computes the
digest of the directory again and compares it with the manifest (FR-027). A directory that differs from
its manifest is installed again only when no other stage leases it; otherwise the run is refused
(T230). An install removes no other directory: the pre-heat removes the directories of versions that are
no longer active and that no stage leases, and never an active version (FR-030c, T259).
"""

from __future__ import annotations

import fcntl
import os
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.adapter_files import manifest, unpacked_copies
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS
from infrahub_sync.adapter_files.git_runtime import directory_digest

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

VERSION = "1.0.0"


def _sha(letter: str) -> str:
    return letter * 64


def _content(name: str) -> str:
    return f"the content of {name}\n"


def _prepare(name: str, installed: list[str], seen: list[Path] | None = None) -> Callable[[Path], Path]:
    def prepare(work: Path) -> Path:
        installed.append(name)
        if seen is not None:
            seen.append(work)
        directory = work / "runtime"
        directory.mkdir()
        (directory / "module.py").write_text(_content(name), encoding="utf-8")
        return directory

    return prepare


def _acquire(root: Path, name: str, installed: list[str]) -> unpacked_copies.AcquiredDirectory:
    return unpacked_copies.acquire_git_directory(
        root, name, VERSION, _sha(name), limits=DEFAULT_ARCHIVE_LIMITS, prepare=_prepare(name, installed)
    )


def _present(root: Path) -> set[str]:
    return {
        entry.name
        for version in root.glob(f"*/{VERSION}")
        for entry in version.iterdir()
        if unpacked_copies.COPY_NAME.fullmatch(entry.name)
    }


def _writable(root: Path) -> None:
    for current, _directories, _files in os.walk(root):
        os.chmod(current, 0o700)  # noqa: PTH101 - the tree of a test, made writable for its removal


def _change(directory: Path) -> None:
    _writable(directory)
    (directory / "module.py").chmod(0o600)
    (directory / "module.py").write_text("changed by adapter code\n", encoding="utf-8")


def test_a_directory_is_installed_once_under_its_name_and_its_manifest_and_then_reused(tmp_path: Path) -> None:
    installed: list[str] = []
    root = tmp_path / "installed"

    first = _acquire(root, "a", installed)
    os.close(first.lease)
    again = _acquire(root, "a", installed)
    os.close(again.lease)

    # T229: `<name>/<version>/<sha256 of the stored source>`.
    assert first.path == again.path == (root / "a" / VERSION / _sha("a")).resolve()
    assert (first.installed, again.installed) == (True, False)
    assert installed == ["a"]
    assert (first.path / "module.py").stat().st_mode & 0o777 == 0o444
    # The manifest next to the directory holds the digest of the directory (T229).
    recorded = manifest.read_manifest(manifest.manifest_path(first.path))
    assert recorded == directory_digest(first.path, DEFAULT_ARCHIVE_LIMITS)
    _writable(root)


def test_the_directory_is_built_in_a_scratch_location_and_published_by_rename(tmp_path: Path) -> None:
    root = tmp_path / "installed"
    seen: list[Path] = []

    acquired = unpacked_copies.acquire_git_directory(
        root,
        "a",
        VERSION,
        _sha("a"),
        limits=DEFAULT_ARCHIVE_LIMITS,
        prepare=_prepare("a", [], seen),
    )
    os.close(acquired.lease)

    (work,) = seen
    assert work.parent == root / "a" / VERSION
    assert work.name.startswith(".unpacking-")
    assert not work.exists()
    _writable(root)


def test_a_changed_directory_that_no_stage_leases_is_installed_again(tmp_path: Path) -> None:
    installed: list[str] = []
    root = tmp_path / "installed"
    first = _acquire(root, "a", installed)
    os.close(first.lease)
    _change(first.path)

    again = _acquire(root, "a", installed)
    os.close(again.lease)

    assert installed == ["a", "a"]
    assert again.installed is True
    assert (again.path / "module.py").read_text(encoding="utf-8") == _content("a")
    _writable(root)


def test_a_changed_directory_that_another_stage_leases_is_refused_and_kept(tmp_path: Path) -> None:
    """T230: the directory is installed again only when no other stage leases it."""
    installed: list[str] = []
    root = tmp_path / "installed"
    held = _acquire(root, "a", installed)
    try:
        _change(held.path)
        with pytest.raises(unpacked_copies.InstalledDirectoryMismatchError):
            _acquire(root, "a", installed)
        assert (held.path / "module.py").read_text(encoding="utf-8") == "changed by adapter code\n"
    finally:
        os.close(held.lease)

    assert installed == ["a"]
    _writable(root)


def test_a_directory_without_its_manifest_is_installed_again(tmp_path: Path) -> None:
    installed: list[str] = []
    root = tmp_path / "installed"
    first = _acquire(root, "a", installed)
    os.close(first.lease)
    manifest.manifest_path(first.path).unlink()

    again = _acquire(root, "a", installed)
    os.close(again.lease)

    assert installed == ["a", "a"]
    _writable(root)


def test_a_stopped_install_leaves_no_published_directory_and_no_manifest(tmp_path: Path) -> None:
    root = tmp_path / "installed"

    def stopped(work: Path) -> Path:
        (work / "runtime").mkdir()
        (work / "runtime" / "module.py").write_text("half of an install\n", encoding="utf-8")
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        unpacked_copies.acquire_git_directory(
            root, "a", VERSION, _sha("a"), limits=DEFAULT_ARCHIVE_LIMITS, prepare=stopped
        )

    assert _present(root) == set()
    assert not manifest.manifest_path(root / "a" / VERSION / _sha("a")).exists()
    assert [entry.name for entry in (root / "a" / VERSION).iterdir() if entry.name.startswith(".unpacking-")] == []


def test_an_install_removes_no_other_directory(tmp_path: Path) -> None:
    """T259: the eviction by size is removed; only the pre-heat removes a directory (FR-030c)."""
    installed: list[str] = []
    root = tmp_path / "installed"
    for name in ("a", "b", "c"):
        acquired = _acquire(root, name, installed)
        os.close(acquired.lease)

    assert _present(root) == {_sha("a"), _sha("b"), _sha("c")}
    _writable(root)


def test_the_removal_keeps_every_active_version_and_removes_the_others(tmp_path: Path) -> None:
    installed: list[str] = []
    root = tmp_path / "installed"
    for name in ("a", "b", "c"):
        acquired = _acquire(root, name, installed)
        os.close(acquired.lease)

    unpacked_copies.remove_inactive_directories(root, {("a", VERSION), ("c", VERSION)})

    assert _present(root) == {_sha("a"), _sha("c")}
    assert not manifest.manifest_path(root / "b" / VERSION / _sha("b")).exists()
    # The lock files stay: a process that waits on one keeps the same file as the next one (FR-030c).
    assert (root / "b" / VERSION / f"{_sha('b')}{unpacked_copies.USE_SUFFIX}").exists()
    _writable(root)


def test_the_removal_keeps_a_directory_that_a_stage_leases(tmp_path: Path) -> None:
    installed: list[str] = []
    root = tmp_path / "installed"
    held = _acquire(root, "a", installed)
    try:
        unpacked_copies.remove_inactive_directories(root, set())
        assert _present(root) == {_sha("a")}
    finally:
        os.close(held.lease)

    unpacked_copies.remove_inactive_directories(root, set())

    assert _present(root) == set()


def test_the_removal_keeps_a_directory_while_its_install_turns_its_lock_into_a_shared_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Linux, `flock` releases an exclusive lock before it takes the shared one.

    A pre-heat that removes directories in that moment finds `<sha256>.use` free. It must still
    keep the directory, because the install holds `<sha256>.make` until the lease is shared.
    """
    installed: list[str] = []
    root = tmp_path / "installed"
    real_share = unpacked_copies.share

    def share_with_a_removal_between(descriptor: int) -> None:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        unpacked_copies.remove_inactive_directories(root, set())
        real_share(descriptor)

    monkeypatch.setattr(unpacked_copies, "share", share_with_a_removal_between)

    acquired = _acquire(root, "a", installed)
    try:
        assert acquired.installed
        assert _present(root) == {_sha("a")}
        assert manifest.matches(acquired.path, DEFAULT_ARCHIVE_LIMITS)
    finally:
        os.close(acquired.lease)


def test_the_removal_removes_what_a_stopped_install_left_unless_its_maker_still_works(tmp_path: Path) -> None:
    root = tmp_path / "installed"
    version = root / "d" / VERSION
    version.mkdir(parents=True)
    abandoned = version / f".unpacking-{_sha('d')}-1-0000"
    (abandoned / "pkg").mkdir(parents=True)
    (abandoned / "pkg").chmod(0o555)
    removing = version / f".removing-{_sha('e')}-1-0000"
    removing.mkdir(mode=0o555)
    working = version / f".unpacking-{_sha('f')}-2-0000"
    working.mkdir()
    maker = unpacked_copies.lock(version / f"{_sha('f')}.make", exclusive=True)
    try:
        unpacked_copies.remove_inactive_directories(root, {("d", VERSION)})
    finally:
        os.close(maker)

    assert not abandoned.exists()
    assert not removing.exists()
    assert working.exists()
    _writable(root)


def test_what_a_stopped_run_left_is_removed_unless_its_maker_still_works(tmp_path: Path) -> None:
    root = tmp_path / "installed"
    version = root / "d" / VERSION
    version.mkdir(parents=True)
    abandoned = version / f".unpacking-{_sha('d')}-1-0000"
    (abandoned / "pkg").mkdir(parents=True)
    (abandoned / "pkg").chmod(0o555)
    removing = version / f".removing-{_sha('e')}-1-0000"
    removing.mkdir(mode=0o555)
    working = version / f".unpacking-{_sha('f')}-2-0000"
    working.mkdir()
    maker = unpacked_copies.lock(version / f"{_sha('f')}.make", exclusive=True)
    try:
        acquired = _acquire(root, "a", [])
        os.close(acquired.lease)
    finally:
        os.close(maker)

    assert not abandoned.exists()
    assert not removing.exists()
    assert working.exists()
    _writable(root)


def test_what_a_stopped_install_of_the_same_directory_left_is_removed(tmp_path: Path) -> None:
    root = tmp_path / "installed"
    version = root / "a" / VERSION
    version.mkdir(parents=True)
    left = version / f".unpacking-{_sha('a')}-1-0000"
    (left / "pkg").mkdir(parents=True)
    (left / "pkg").chmod(0o555)

    acquired = _acquire(root, "a", [])
    os.close(acquired.lease)

    assert not left.exists()
    _writable(root)


def test_the_copy_check_of_an_adapter_file_is_removed() -> None:
    """T222: `make_copy`, `copy_mismatch` and the private directories of a run go with the adapter file."""
    for name in (
        "make_copy",
        "copy_mismatch",
        "private_directory",
        "private_lock_path",
        "sweep_private_directories",
        "COPIES_NAME",
    ):
        assert not hasattr(unpacked_copies, name), name
