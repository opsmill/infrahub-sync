"""The directories of installed adapter versions that a worker keeps (spec 031, FR-030c, T241).

:mod:`infrahub_sync.adapter_files.loading` uses this module for each version that a run loads. It
leases the directory of a version, compares its digest with its manifest, and installs it when it is
absent or differs and no other stage leases it. The pre-heat of a worker removes the directories of
versions that are no longer active and that no stage leases (:func:`remove_inactive_directories`). It
imports nothing from an adapter.
"""

from __future__ import annotations

import fcntl
import os
import re
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex
from shutil import rmtree
from time import perf_counter
from typing import TYPE_CHECKING, Final

from infrahub_sync.adapter_files import manifest
from infrahub_sync.adapter_files.git_runtime import directory_digest

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

    from infrahub_sync.adapter_files.archive import ArchiveLimits

# Below the root of the installed directories, ``<name>/<version>/`` holds, for each checksum of a
# stored source (T229):
#
# - ``<sha256>``: the directory of the version, files 0444 and directories 0555, so that an import
#   cannot write byte code into it. The mode does not protect it from adapter code, which runs as
#   the same user: each run compares its digest with the manifest.
# - ``<sha256>.manifest.json``: the digest of the directory when it was installed (T229).
# - ``<sha256>.use``: a run that uses the directory holds a shared lock on it until its stage ends.
#   A directory is removed or installed again only under an exclusive lock taken without waiting,
#   so a directory in use is never removed.
# - ``<sha256>.make``: a run that installs the directory holds an exclusive lock on it, so two runs
#   that need it at the same time install it once. The removal of the pre-heat takes it too, without
#   waiting, before ``<sha256>.use``: an install turns its exclusive lease into a shared one under
#   it, and on Linux ``flock`` releases the exclusive lock before it takes the shared one.
# - ``.unpacking-<sha256>-*`` and ``.removing-*``: a directory being installed or being removed. One
#   that a process left when it was stopped is removed by the next install of a directory, and by the
#   pre-heat.
#
# The lock files are never removed: a process that waits on one must hold the same file as the next
# process that opens it.

USE_SUFFIX: Final = ".use"
_MAKE_SUFFIX: Final = ".make"
# The size of a directory, which an install wrote until the eviction by size was removed (T260).
_BYTES_SUFFIX: Final = ".bytes"
_MAKING_PREFIX: Final = ".unpacking-"
_REMOVING_PREFIX: Final = ".removing-"
COPY_NAME: Final = re.compile(r"[0-9a-f]{64}")
_MAKING_NAME: Final = re.compile(r"\.unpacking-([0-9a-f]{64})-")
_LOCK_FLAGS: Final = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC


class InstalledDirectoryMismatchError(Exception):
    """The directory differs from its manifest, and another stage leases it, so it is not installed again (T230)."""


@dataclass(frozen=True)
class AcquiredDirectory:
    """The leased directory of a version.

    ``lease`` is the open lock file whose shared lock keeps the directory until the stage ends.
    ``installed`` says whether this call installed the directory, and ``install_seconds`` how long
    the install took, ``0.0`` when the directory was ready (FR-030b).
    """

    path: Path
    lease: int
    installed: bool
    install_seconds: float = 0.0


def lock(path: Path, *, exclusive: bool) -> int:
    """Open ``path``, created when absent, and wait for a shared or an exclusive lock on it.

    The kernel releases the lock when the descriptor is closed or the process ends, also when the
    process is stopped with SIGKILL.
    """
    descriptor = os.open(path, _LOCK_FLAGS, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
    except OSError:
        os.close(descriptor)
        raise
    return descriptor


def try_exclusive(descriptor: int) -> bool:
    """Take an exclusive lock on an open lock file without waiting; ``False`` when another holds one."""
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def share(descriptor: int) -> None:
    """Turn the exclusive lock on an open lock file into a shared one."""
    fcntl.flock(descriptor, fcntl.LOCK_SH)


def _lock_without_waiting(path: Path) -> int | None:
    """Return a descriptor with an exclusive lock on ``path``, or ``None`` when another holds a lock."""
    try:
        descriptor = os.open(path, _LOCK_FLAGS, 0o600)
    except OSError:
        return None
    if try_exclusive(descriptor):
        return descriptor
    os.close(descriptor)
    return None


def acquire_git_directory(  # pylint: disable=too-many-arguments
    root: Path,
    name: str,
    version: str,
    sha256: str,
    *,
    limits: ArchiveLimits,
    prepare: Callable[[Path], Path],
) -> AcquiredDirectory:
    """Lease the directory ``<root>/<name>/<version>/<sha256>``, installed and checked against its manifest.

    A directory that matches its manifest is leased as it is. A missing directory is installed:
    ``prepare`` builds it in a scratch location, its digest is written to the manifest, and both are
    published by atomic rename. A directory that differs from its manifest is installed again only
    when no other stage leases it (T230). An install removes what a stopped install or removal left,
    and no other directory (FR-030c).

    Raises:
        InstalledDirectoryMismatchError: the directory differs from its manifest and another stage
            leases it.
    """
    copies = root / name / version
    copies.mkdir(parents=True, exist_ok=True)
    directory = copies / sha256
    making = lock(copies / f"{sha256}{_MAKE_SUFFIX}", exclusive=True)
    try:
        use = copies / f"{sha256}{USE_SUFFIX}"
        lease = lock(use, exclusive=False)
        try:
            installed, seconds = False, 0.0
            if not manifest.matches(directory, limits):
                published = directory.exists() or manifest.manifest_path(directory).exists()
                os.close(lease)
                lease = -1
                if published:
                    taken = _lock_without_waiting(use)
                    if taken is None:
                        raise InstalledDirectoryMismatchError
                    lease = taken
                else:
                    lease = lock(use, exclusive=True)
                started = perf_counter()
                _install(copies, sha256, limits=limits, prepare=prepare)
                seconds = perf_counter() - started
                installed = True
                share(lease)
                for version_directory in _version_directories(root):
                    _remove_leftovers(version_directory, keep=directory)
            os.utime(lease)
            result = AcquiredDirectory(directory.resolve(), lease, installed, round(seconds, 3))
            lease = -1
            return result
        finally:
            if lease >= 0:
                os.close(lease)
    finally:
        os.close(making)


def _install(copies: Path, sha256: str, *, limits: ArchiveLimits, prepare: Callable[[Path], Path]) -> None:
    """Install the directory ``sha256`` below ``copies`` and its manifest.

    The caller holds the exclusive lock of the directory. The directory is built in a scratch
    location, made read-only, and published by rename, then its manifest by rename. A process that
    is stopped before the end leaves no published directory with a manifest.
    """
    remove_copy(copies, sha256)
    work = copies / f"{_MAKING_PREFIX}{sha256}-{os.getpid()}-{token_hex(4)}"
    work.mkdir(mode=0o700)
    try:
        prepared = prepare(work)
        digest = directory_digest(prepared, limits)
        staged = copies / f"{_MAKING_PREFIX}{sha256}-{token_hex(8)}"
        prepared.rename(staged)
        try:
            _make_read_only(staged)
            staged.rename(copies / sha256)
        finally:
            _remove_tree(staged)
        manifest.write_manifest(manifest.manifest_path(copies / sha256), digest)
    finally:
        _remove_tree(work)


def _make_read_only(root: Path) -> None:
    """Give each file of the tree mode 0444 and each directory mode 0555, the root last."""
    for current, directories, files in os.walk(root, topdown=False):
        for name in files:
            (Path(current) / name).chmod(0o444)
        for name in directories:
            # Read and search only, for the owner and the others: the mode the copy is checked for.
            (Path(current) / name).chmod(0o555)
    root.chmod(0o555)


def _remove_tree(path: Path) -> None:
    """Remove a tree that may be read-only. A symbolic link is removed, never followed."""
    if path.is_symlink() or not path.is_dir():
        with suppress(OSError):
            path.unlink()
        return
    for current, _directories, _files in os.walk(path):
        with suppress(OSError):
            Path(current).chmod(0o700)
    rmtree(path, ignore_errors=True)


def remove_copy(copies: Path, name: str) -> None:
    """Remove the copy ``name`` and its size; the caller holds the exclusive lock of ``name``."""
    aside = copies / f"{_REMOVING_PREFIX}{name}-{os.getpid()}-{token_hex(4)}"
    try:
        (copies / name).rename(aside)
    except FileNotFoundError:
        with suppress(OSError):
            manifest.manifest_path(copies / name).unlink()
        return
    with suppress(OSError):
        manifest.manifest_path(copies / name).unlink()
    _remove_tree(aside)
    with suppress(OSError):
        (copies / f"{name}{_BYTES_SUFFIX}").unlink()


def _version_directories(root: Path) -> list[Path]:
    """Return each ``<name>/<version>`` directory below ``root``."""
    found: list[Path] = []
    for adapter in sorted(root.iterdir()) if root.is_dir() else ():
        if adapter.is_symlink() or not adapter.is_dir():
            continue
        found.extend(version for version in sorted(adapter.iterdir()) if version.is_dir() and not version.is_symlink())
    return found


def _remove_leftovers(copies: Path, *, keep: Path | None = None) -> None:
    """Remove what a stopped process left in ``copies`` while it installed or removed a directory.

    A directory being installed is kept while its maker holds the lock ``<sha256>.make``. ``keep`` is
    the directory that the caller installed under that lock: what is left for it was left by a
    stopped process.
    """
    for entry in list(copies.iterdir()):
        if entry.name.startswith(_REMOVING_PREFIX):
            _remove_tree(entry)
            continue
        making = _MAKING_NAME.search(entry.name)
        if making is None:
            continue
        if keep is not None and copies == keep.parent and making.group(1) == keep.name:
            _remove_tree(entry)
        else:
            _remove_abandoned(copies, entry, making.group(1))


def remove_inactive_directories(root: Path, active: Collection[tuple[str, str]]) -> None:
    """Remove each installed directory below ``root`` whose version is not in ``active`` and that no stage leases.

    ``active`` holds the ``(adapter name, version)`` of each active version: nothing below the
    directory of an active version is removed, whatever its size (FR-030c, T258). A directory is
    removed only under exclusive locks on ``<sha256>.make`` and then ``<sha256>.use``, both taken
    without waiting, so a directory that a running stage leases, or that an install is making or
    leasing, stays until a later call. The ``.make`` lock covers the moment when an install turns its
    exclusive lease into a shared one: on Linux, ``flock`` releases the first lock before it takes
    the second. What a stopped install or removal left is
    removed as well. The lock files stay.
    """
    kept = set(active)
    for copies in _version_directories(root):
        _remove_leftovers(copies)
        if (copies.parent.name, copies.name) in kept:
            continue
        for entry in sorted(copies.iterdir()):
            if not COPY_NAME.fullmatch(entry.name):
                continue
            making = _lock_without_waiting(copies / f"{entry.name}{_MAKE_SUFFIX}")
            if making is None:
                continue
            try:
                lease = _lock_without_waiting(copies / f"{entry.name}{USE_SUFFIX}")
                if lease is None:
                    continue
                try:
                    remove_copy(copies, entry.name)
                finally:
                    os.close(lease)
            finally:
                os.close(making)


def _remove_abandoned(copies: Path, entry: Path, name: str) -> None:
    """Remove a copy being made whose maker no longer holds the lock ``<sha256>.make``."""
    making = _lock_without_waiting(copies / f"{name}{_MAKE_SUFFIX}")
    if making is None:
        return
    try:
        _remove_tree(entry)
    finally:
        os.close(making)
