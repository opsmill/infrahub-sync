"""The unpacked copies of adapter files that a worker keeps (spec 031, research R24, FR-030c).

:mod:`infrahub_sync.adapter_files.loading` uses this module when ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``
is set. It makes a copy, compares a copy with the archive, and removes copies that no run uses. It
imports nothing from an adapter file, and returns differences as categories, never as paths.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import re
import stat
import zlib
from contextlib import suppress
from pathlib import Path
from secrets import token_hex
from shutil import rmtree
from typing import TYPE_CHECKING, Final

from infrahub_sync.adapter_files.archive import AdapterFileError, unpack

if TYPE_CHECKING:
    from infrahub_sync.adapter_files.archive import ArchiveLimits, ExpectedFile, ExpectedTree

# Below ``<unpack dir>/copies``, for each checksum:
#
# - ``<sha256>``: the unpacked copy, files 0444 and directories 0555, so that an import cannot write
#   byte code into it. The mode does not protect the copy from adapter code, which runs as the same
#   user: each run verifies the copy against the file that it has just verified.
# - ``<sha256>.use``: a run that uses the copy holds a shared lock on it until its stage ends. A copy
#   is removed only under an exclusive lock taken without waiting, so a copy in use is never removed.
# - ``<sha256>.make``: a run that makes the copy holds an exclusive lock on it, so two runs that use
#   the file for the first time at the same time unpack it once.
# - ``<sha256>.bytes``: the unpacked size, for the bound on the copies.
# - ``.unpacking-<sha256>-*`` and ``.removing-*``: a copy being made or being removed. One that a
#   process left when it was stopped is removed by the next run that makes a copy.
#
# Beside ``copies``, directly below the unpack directory, a run that cannot use a copy unpacks the
# file into a private directory ``<prefix><token>`` (:func:`private_directory`). The run holds an
# exclusive lock on ``.<prefix><token>.lock``, taken before the directory is created, until its
# stage ends. A private directory whose lock no process holds was left by a stopped process, and
# the next run removes it (:func:`sweep_private_directories`).

COPIES_NAME: Final = "copies"
_UNREADABLE: Final = "adapter-file-unreadable"
USE_SUFFIX: Final = ".use"
_MAKE_SUFFIX: Final = ".make"
_BYTES_SUFFIX: Final = ".bytes"
_MAKING_PREFIX: Final = ".unpacking-"
_REMOVING_PREFIX: Final = ".removing-"
_PRIVATE_LOCK_SUFFIX: Final = ".lock"
_EXISTING_LOCK_FLAGS: Final = os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC
COPY_NAME: Final = re.compile(r"[0-9a-f]{64}")
_MAKING_NAME: Final = re.compile(r"\.unpacking-([0-9a-f]{64})-")
_FILE_MODE: Final = stat.S_IFREG | 0o444
_DIRECTORY_MODE: Final = stat.S_IFDIR | 0o555
_HASH_CHUNK_BYTES: Final = 1024 * 1024
_LOCK_FLAGS: Final = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC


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


def private_lock_path(directory: Path) -> Path:
    """Return the lock file of a private directory made by :func:`private_directory`."""
    return directory.parent / f".{directory.name}{_PRIVATE_LOCK_SUFFIX}"


def private_directory(base: Path, prefix: str) -> tuple[Path, int]:
    """Create a new directory ``<prefix><token>`` below ``base``, and return it with its lock.

    The exclusive lock on its lock file is taken before the directory exists, so
    :func:`sweep_private_directories` never removes a directory that a run is making. The caller
    keeps the descriptor open until it removes the directory, then removes the lock file and
    closes the descriptor; the kernel releases the lock when the process is stopped.
    """
    while True:
        directory = base / f"{prefix}{token_hex(8)}"
        lock_path = private_lock_path(directory)
        descriptor = os.open(lock_path, _LOCK_FLAGS | os.O_EXCL, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            # A sweep can take the lock between the open and the lock above, and remove the file:
            # this lock then protects nothing, so the run starts again with another name.
            if not _still_named(lock_path, descriptor):
                os.close(descriptor)
                continue
            directory.mkdir(mode=0o700)
        except OSError:
            with suppress(OSError):
                lock_path.unlink()
            os.close(descriptor)
            raise
        return directory, descriptor


def _still_named(path: Path, descriptor: int) -> bool:
    """Whether ``path`` still names the file that ``descriptor`` has open."""
    try:
        return os.lstat(path).st_ino == os.fstat(descriptor).st_ino
    except FileNotFoundError:
        return False


def sweep_private_directories(base: Path, prefix: str) -> None:
    """Remove each private directory below ``base`` whose lock no process holds, and its lock file.

    Only a directory with a lock file is removed: one without it was not made by
    :func:`private_directory`. A lock file whose directory is gone is removed too. Nothing that
    cannot be read or removed stops the sweep.
    """
    lock_prefix = f".{prefix}"
    try:
        entries = [entry.name for entry in base.iterdir()]
    except OSError:
        return
    for name in entries:
        if not (name.startswith(lock_prefix) and name.endswith(_PRIVATE_LOCK_SUFFIX)):
            continue
        lock_path = base / name
        try:
            descriptor = os.open(lock_path, _EXISTING_LOCK_FLAGS)
        except OSError:
            continue
        try:
            if not try_exclusive(descriptor):
                continue
            _remove_tree(base / name[1 : -len(_PRIVATE_LOCK_SUFFIX)])
            with suppress(OSError):
                lock_path.unlink()
        finally:
            os.close(descriptor)


def make_copy(  # pylint: disable=too-many-arguments
    data: bytes, name: str, copies: Path, expected: ExpectedTree, *, limits: ArchiveLimits, max_bytes: int
) -> bool:
    """Unpack the file into the copy ``name``: under a temporary name, made read-only, then renamed.

    The run holds the lock ``<sha256>.make`` while it does so, so that two runs do not unpack the
    same file at once. Returns ``False``, and unpacks nothing, when another run made the copy while
    this run waited for that lock. Unused copies are removed first, so that the copies stay within
    ``max_bytes`` while no run uses them. The temporary copy is compared with ``expected`` before
    it is renamed, and a copy that differs is refused with ``adapter-file-unreadable``: a member
    that differs from the SHA-256 of a ``RECORD`` line, which registration also refuses.

    Raises:
        AdapterFileError: with the code ``adapter-file-unreadable`` or ``adapter-file-too-large``.
    """
    directory = copies / name
    making = lock(copies / f"{name}{_MAKE_SUFFIX}", exclusive=True)
    try:
        if os.path.lexists(directory):
            return False
        _evict_copies(copies, keep=name, incoming=expected.unpacked_bytes, max_bytes=max_bytes)
        temporary = copies / f"{_MAKING_PREFIX}{name}-{os.getpid()}-{token_hex(4)}"
        try:
            unpack(data, temporary, limits)
            _make_read_only(temporary)
            # The run imports a copy that it made without verifying it again, so the copy is
            # verified here, before any code of it can run: a later run verifies the copy against
            # the same values, and a copy that matched them only after adapter code changed it
            # would pass.
            if copy_mismatch(temporary, expected) is not None:
                msg = "the unpacked adapter file differs from the sizes, CRC-32 and SHA-256 that it states"
                raise AdapterFileError(_UNREADABLE, msg)
            (copies / f"{name}{_BYTES_SUFFIX}").write_text(str(expected.unpacked_bytes), encoding="ascii")
            # The same parent directory: the rename needs no write access to the copy itself.
            temporary.rename(directory)
        finally:
            if os.path.lexists(temporary):
                _remove_tree(temporary)
    finally:
        os.close(making)
    return True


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
        return
    _remove_tree(aside)
    with suppress(OSError):
        (copies / f"{name}{_BYTES_SUFFIX}").unlink()


def _copy_bytes(copies: Path, name: str) -> int:
    """Return the recorded unpacked size of a copy; a size that cannot be read adds up the files."""
    try:
        return int((copies / f"{name}{_BYTES_SUFFIX}").read_text(encoding="ascii"))
    except (OSError, ValueError):
        total = 0
        for current, _directories, files in os.walk(copies / name):
            for file_name in files:
                with suppress(OSError):
                    total += (Path(current) / file_name).lstat().st_size
        return total


def _evict_copies(copies: Path, *, keep: str, incoming: int, max_bytes: int) -> None:
    """Remove unused copies, the one used least recently first, until ``incoming`` more bytes fit.

    A copy that a run uses holds a shared lock and is never removed, so the copies can exceed
    ``max_bytes`` while runs use them. What a stopped process left while it made or removed a copy
    is removed as well. The caller holds the lock ``<keep>.make``, so a copy of ``keep`` being made
    was left by a stopped process.
    """
    candidates: list[tuple[float, str, int]] = []
    for entry in copies.iterdir():
        if entry.name.startswith(_REMOVING_PREFIX):
            _remove_tree(entry)
            continue
        making = _MAKING_NAME.search(entry.name)
        if making is not None and making.group(1) == keep:
            _remove_tree(entry)
            continue
        if making is not None:
            _remove_abandoned(copies, entry, making.group(1))
            continue
        if entry.name == keep or not COPY_NAME.fullmatch(entry.name):
            continue
        try:
            used = (copies / f"{entry.name}{USE_SUFFIX}").stat().st_mtime
        except OSError:
            used = 0.0
        candidates.append((used, entry.name, _copy_bytes(copies, entry.name)))
    total = sum(size for _, _, size in candidates)
    for _, name, size in sorted(candidates):
        if total + incoming <= max_bytes:
            return
        lease = _lock_without_waiting(copies / f"{name}{USE_SUFFIX}")
        if lease is None:
            continue
        try:
            remove_copy(copies, name)
            total -= size
        finally:
            os.close(lease)


def _remove_abandoned(copies: Path, entry: Path, name: str) -> None:
    """Remove a copy being made whose maker no longer holds the lock ``<sha256>.make``."""
    making = _lock_without_waiting(copies / f"{name}{_MAKE_SUFFIX}")
    if making is None:
        return
    try:
        _remove_tree(entry)
    finally:
        os.close(making)


def copy_mismatch(directory: Path, expected: ExpectedTree) -> str | None:
    """Compare an unpacked copy with the file, and return the first difference found, or ``None``.

    The result is a category, never a path: ``type`` for an entry that is not a regular file or a
    directory, ``added``, ``missing``, ``mode``, ``size`` and ``content``. ``None`` when the copy
    holds exactly the files and directories of the file, with their content and modes.
    """
    files: list[tuple[str, str]] = []
    try:
        difference = _tree_mismatch(directory, expected, files)
    except OSError:
        difference = "missing"
    for path, absolute in files if difference is None else ():
        difference = _file_mismatch(absolute, expected.files[path])
        if difference is not None:
            break
    return difference


def _entry_mismatch(mode: int, known: bool) -> str | None:
    """Compare the type and the mode of one entry of the copy with what the file holds."""
    if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
        return "type"
    if not known:
        return "added"
    if mode != (_DIRECTORY_MODE if stat.S_ISDIR(mode) else _FILE_MODE):
        return "mode"
    return None


def _tree_mismatch(directory: Path, expected: ExpectedTree, files: list[tuple[str, str]]) -> str | None:
    """Compare the entries of the copy with the file, without reading a file; add each file to ``files``.

    Raises:
        OSError: an entry cannot be read, for example because it was removed meanwhile.
    """
    top = os.lstat(directory).st_mode
    if not stat.S_ISDIR(top):
        return "type"
    difference = _entry_mismatch(top, known=True)
    directories = 0
    pending = [("", str(directory))]
    while pending and difference is None:
        relative, absolute = pending.pop()
        with os.scandir(absolute) as entries:
            for entry in entries:
                path = f"{relative}{entry.name}"
                mode = entry.stat(follow_symlinks=False).st_mode
                if stat.S_ISDIR(mode):
                    known = path in expected.directories
                    directories += 1
                    pending.append((f"{path}/", entry.path))
                else:
                    known = path in expected.files
                    files.append((path, entry.path))
                difference = _entry_mismatch(mode, known)
                if difference is not None:
                    break
    if difference is None and (len(files) != len(expected.files) or directories != len(expected.directories)):
        difference = "missing"
    return difference


def _file_mismatch(absolute: str, expected: ExpectedFile) -> str | None:
    """Compare one file of the copy with its size, CRC-32 and SHA-256 in the file."""
    try:
        # Without waiting: a FIFO would block the open, and the type check below refuses it.
        descriptor = os.open(absolute, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError:
        return "missing"
    with os.fdopen(descriptor, "rb") as source:
        status = os.fstat(source.fileno())
        if not stat.S_ISREG(status.st_mode):
            return "type"
        if status.st_size != expected.size:
            return "size"
        digest = hashlib.sha256()
        checksum = 0
        while chunk := source.read(_HASH_CHUNK_BYTES):
            digest.update(chunk)
            checksum = zlib.crc32(chunk, checksum)
    if digest.digest() != expected.sha256 or checksum != expected.crc32:
        return "content"
    return None
