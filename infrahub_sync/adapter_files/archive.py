"""The zip archive of an adapter file: read as data, and unpacked for a run.

``dev/specs/031-registered-adapters/contracts/adapter-file.md`` states the rules. Nothing here
imports or runs code from an adapter file (FR-008): :func:`read_archive` reads the directory of the
archive, the declaration and the text files of each ``*.dist-info`` directory, and hashes each member
that a ``RECORD`` names with a SHA-256; :func:`unpack` writes bytes to a directory.

The directory of the archive is checked before any member is read, and the sizes it declares are not
trusted: the limits are enforced again on the bytes that are read and written.
"""

from __future__ import annotations

import csv
import hashlib
import stat
import zipfile
import zlib
from base64 import urlsafe_b64decode
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from importlib.metadata import PathDistribution
from io import BytesIO
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from typing import TYPE_CHECKING, Final, Literal

from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME

if TYPE_CHECKING:
    from collections.abc import Iterator

AdapterFileErrorCode = Literal["adapter-file-unreadable", "adapter-file-too-large"]
AdapterFileLimit = Literal["file-bytes", "unpacked-bytes", "members"]

DIST_INFO_SUFFIX: Final = ".dist-info"

_UNREADABLE: Final = "adapter-file-unreadable"
_TOO_LARGE: Final = "adapter-file-too-large"
_ENCRYPTED_FLAG: Final = 0x1
_ACCEPTED_COMPRESSION: Final = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_CHUNK_BYTES: Final = 1024 * 1024
_SHA256_BYTES: Final = 32
_FIRST_PRINTABLE: Final = 0x20
_DELETE: Final = 0x7F
_MAX_COMPONENT_BYTES: Final = 255
_MAX_PATH_BYTES: Final = 1024
# What `zipfile` and `zlib` raise for an archive they cannot read: a broken structure or checksum,
# broken compressed data, a compression method or feature they do not have, and a member that
# needs a password.
_READ_ERRORS: Final = (zipfile.BadZipFile, zlib.error, NotImplementedError, RuntimeError, EOFError)


class AdapterFileError(ValueError):
    """An adapter file is not a zip archive that follows the rules, or exceeds a limit.

    ``code`` is one of the codes of the contract. ``limit`` names the limit that is exceeded and is
    ``None`` for ``adapter-file-unreadable``. The message never holds a member name or content of
    the file.
    """

    def __init__(self, code: AdapterFileErrorCode, message: str, *, limit: AdapterFileLimit | None = None) -> None:
        super().__init__(message)
        self.code: AdapterFileErrorCode = code
        self.limit: AdapterFileLimit | None = limit


@dataclass(frozen=True)
class ArchiveLimits:
    """The three limits of an adapter file. The deployment settings give the values."""

    max_file_bytes: int
    max_unpacked_bytes: int
    max_members: int


_MEBIBYTE: Final = 1024 * 1024
DEFAULT_ARCHIVE_LIMITS: Final = ArchiveLimits(
    max_file_bytes=64 * _MEBIBYTE,
    max_unpacked_bytes=256 * _MEBIBYTE,
    max_members=40_000,
)
"""The limits of the contract. The build command applies them, and they are the defaults of the
deployment settings that the Sync API and the worker read."""


@dataclass(frozen=True)
class CarriedDistribution:
    """One ``*.dist-info`` directory of an adapter file, as text read from the archive.

    ``name`` and ``version`` are ``None`` when ``METADATA`` is absent or does not state them.
    ``wheel_tags`` is ``None`` when ``WHEEL`` is absent, and ``record`` is ``None`` when ``RECORD``
    is absent. ``record`` holds the paths that ``RECORD`` lists, as written.
    """

    directory: str
    name: str | None
    version: str | None
    requires: tuple[str, ...]
    wheel_tags: tuple[str, ...] | None
    record: frozenset[str] | None
    entry_point_groups: frozenset[str]


@dataclass(frozen=True)
class ArchiveView:
    """What Sync reads from an adapter file without unpacking it.

    ``members`` holds the path of each file of the archive, sorted. ``declaration`` is the bytes of
    ``infrahub-sync-adapter.json``, or ``None`` when the root has no such member.
    ``record_mismatches`` holds, sorted, each file whose content differs from the SHA-256 that a
    ``RECORD`` line states for it.
    """

    members: tuple[str, ...]
    declaration: bytes | None
    distributions: tuple[CarriedDistribution, ...]
    unpacked_bytes: int
    record_mismatches: tuple[str, ...] = ()


def _unreadable(message: str) -> AdapterFileError:
    return AdapterFileError(_UNREADABLE, message)


def _too_large(message: str, limit: AdapterFileLimit) -> AdapterFileError:
    return AdapterFileError(_TOO_LARGE, message, limit=limit)


def _require_file_size(file: bytes | Path, limits: ArchiveLimits) -> None:
    """Refuse a file above the size limit before the archive is opened."""
    try:
        size = len(file) if isinstance(file, bytes) else file.stat().st_size
    except OSError:
        msg = "the adapter file cannot be read"
        raise _unreadable(msg) from None
    if size > limits.max_file_bytes:
        msg = f"the adapter file is larger than the limit of {limits.max_file_bytes} bytes for one file"
        raise _too_large(msg, "file-bytes")


def _require_member_name(name: str) -> None:
    """Refuse a name that does not stay inside the directory it is unpacked into."""
    if not name or name.startswith("/") or "\\" in name or ":" in name:
        msg = "a member of the adapter file has an absolute path or a path with a separator that is not '/'"
        raise _unreadable(msg)
    if any(ord(character) < _FIRST_PRINTABLE or ord(character) == _DELETE for character in name):
        msg = "a member of the adapter file has a control character in its name"
        raise _unreadable(msg)
    if any(component in {"", ".", ".."} for component in name.split("/")):
        msg = "a member of the adapter file has an empty, '.' or '..' component in its path"
        raise _unreadable(msg)
    # The limits of common Linux file systems: a longer name cannot be unpacked on the worker.
    if len(name.encode("utf-8")) > _MAX_PATH_BYTES:
        msg = f"a member of the adapter file has a path longer than {_MAX_PATH_BYTES} bytes"
        raise _unreadable(msg)
    if any(len(component.encode("utf-8")) > _MAX_COMPONENT_BYTES for component in name.split("/")):
        msg = f"a member of the adapter file has a path component longer than {_MAX_COMPONENT_BYTES} bytes"
        raise _unreadable(msg)


def _require_sound_entry(entry: zipfile.ZipInfo) -> None:
    """Refuse an entry that is not a plain file or a directory entry, stored or deflated."""
    if entry.filename != entry.orig_filename:
        msg = "a member of the adapter file has a name that the archive format rewrites"
        raise _unreadable(msg)
    if entry.flag_bits & _ENCRYPTED_FLAG:
        msg = "a member of the adapter file is encrypted"
        raise _unreadable(msg)
    if entry.compress_type not in _ACCEPTED_COMPRESSION:
        msg = "a member of the adapter file uses a compression method other than stored or deflate"
        raise _unreadable(msg)
    # Type bits of zero mean that the producer recorded no Unix mode, which is usual for an entry
    # written on Windows. Anything else must be a regular file, or a directory for a directory entry.
    kind = stat.S_IFMT(entry.external_attr >> 16)
    expected = stat.S_IFDIR if entry.is_dir() else stat.S_IFREG
    if kind not in {0, expected}:
        msg = "a member of the adapter file is not a regular file"
        raise _unreadable(msg)
    if entry.is_dir() and entry.file_size:
        msg = "a directory entry of the adapter file has content"
        raise _unreadable(msg)


def _require_distinct_paths(files: list[str], directories: set[str]) -> None:
    """Refuse two names that would be one path, also on a file system that ignores case."""
    if len(set(files)) != len(files):
        msg = "two members of the adapter file have the same name"
        raise _unreadable(msg)
    parents = set(directories)
    for name in files:
        components = name.split("/")
        parents.update("/".join(components[:depth]) for depth in range(1, len(components)))
    if not parents.isdisjoint(files):
        msg = "a member of the adapter file is both a file and a directory"
        raise _unreadable(msg)
    paths = [*files, *parents]
    if len({path.casefold() for path in paths}) != len(paths):
        msg = "two members of the adapter file have names that differ only in case"
        raise _unreadable(msg)


def _checked_files(archive: zipfile.ZipFile, limits: ArchiveLimits) -> list[zipfile.ZipInfo]:
    """Check the directory of the archive, and return the entries that are files, sorted by name.

    No member is read. The number of entries is bounded first, because every later check builds a
    collection over them.
    """
    entries = archive.infolist()
    if len(entries) > limits.max_members:
        msg = f"the adapter file holds more than the limit of {limits.max_members} members"
        raise _too_large(msg, "members")
    files: list[zipfile.ZipInfo] = []
    directories: set[str] = set()
    total = 0
    for entry in entries:
        _require_sound_entry(entry)
        _require_member_name(entry.filename.removesuffix("/") if entry.is_dir() else entry.filename)
        if entry.is_dir():
            directories.add(entry.filename.removesuffix("/"))
            continue
        files.append(entry)
        total += entry.file_size
        if total > limits.max_unpacked_bytes:
            msg = f"the adapter file unpacks to more than the limit of {limits.max_unpacked_bytes} bytes"
            raise _too_large(msg, "unpacked-bytes")
    _require_distinct_paths([entry.filename for entry in files], directories)
    return sorted(files, key=lambda entry: entry.filename)


@contextmanager
def _reading() -> Iterator[None]:
    """Turn an error of the zip reader into ``adapter-file-unreadable``."""
    try:
        yield
    except _READ_ERRORS:
        msg = "the adapter file is not a zip archive that can be read"
        raise _unreadable(msg) from None


@contextmanager
def _open_checked(file: bytes | Path, limits: ArchiveLimits) -> Iterator[tuple[zipfile.ZipFile, list[zipfile.ZipInfo]]]:
    """Open the archive and check its directory before the caller reads a member."""
    _require_file_size(file, limits)
    with _reading():
        try:
            archive = zipfile.ZipFile(BytesIO(file) if isinstance(file, bytes) else file)
        except OSError:
            msg = "the adapter file cannot be read"
            raise _unreadable(msg) from None
        with archive:
            yield archive, _checked_files(archive, limits)


def _distribution(archive: zipfile.ZipFile, directory: str, present: frozenset[str]) -> CarriedDistribution:
    """Read the text files of one ``*.dist-info`` directory. This parses text and imports nothing."""
    distribution = PathDistribution(zipfile.Path(archive, f"{directory}/"))
    name: str | None = None
    version: str | None = None
    requires: tuple[str, ...] = ()
    if f"{directory}/METADATA" in present:
        metadata = distribution.metadata
        name = next(iter(metadata.get_all("Name") or ()), None)
        version = next(iter(metadata.get_all("Version") or ()), None)
        requires = tuple(metadata.get_all("Requires-Dist") or ())
    wheel_tags: tuple[str, ...] | None = None
    wheel = distribution.read_text("WHEEL") if f"{directory}/WHEEL" in present else None
    if wheel is not None:
        lines = (line.partition(":") for line in wheel.splitlines())
        wheel_tags = tuple(value.strip() for key, _, value in lines if key.strip().lower() == "tag")
    record: frozenset[str] | None = None
    listed = distribution.read_text("RECORD") if f"{directory}/RECORD" in present else None
    if listed is not None:
        record = frozenset(row[0] for row in csv.reader(listed.splitlines()) if row)
    groups: frozenset[str] = frozenset()
    if f"{directory}/entry_points.txt" in present:
        groups = frozenset(entry_point.group for entry_point in distribution.entry_points)
    return CarriedDistribution(
        directory=directory,
        name=name,
        version=version,
        requires=requires,
        wheel_tags=wheel_tags,
        record=record,
        entry_point_groups=groups,
    )


def read_archive(file: bytes | Path, limits: ArchiveLimits) -> ArchiveView:
    """Check an adapter file as a zip archive, and return what Sync reads from it.

    ``file`` is the bytes of the file or the path of the file. The size of the file is checked
    before the archive is opened, and the directory of the archive before any member is read.

    Raises:
        AdapterFileError: with the code ``adapter-file-unreadable`` or ``adapter-file-too-large``.
    """
    with _open_checked(file, limits) as (archive, entries):
        names = tuple(entry.filename for entry in entries)
        present = frozenset(names)
        declaration = archive.read(DECLARATION_FILE_NAME) if DECLARATION_FILE_NAME in present else None
        directories = sorted(
            {
                name.split("/", 1)[0]
                for name in names
                if "/" in name and name.split("/", 1)[0].endswith(DIST_INFO_SUFFIX)
            }
        )
        try:
            distributions = tuple(_distribution(archive, directory, present) for directory in directories)
        except (ValueError, csv.Error):
            # A metadata file that is not text, or that the metadata reader cannot parse.
            msg = "a metadata file of a carried library in the adapter file cannot be read"
            raise _unreadable(msg) from None
        return ArchiveView(
            members=names,
            declaration=declaration,
            distributions=distributions,
            unpacked_bytes=sum(entry.file_size for entry in entries),
            record_mismatches=_record_mismatches(archive, present),
        )


def read_members(file: bytes, limits: ArchiveLimits) -> dict[str, bytes]:
    """Check a zip archive with the archive rules of an adapter file, and return the content of each file.

    The source archive of an adapter project follows the same rules (contracts/adapter-file.md, "The
    source archive"). The limits are enforced on the directory of the archive and again on the bytes
    that are read. Nothing is written to a disk.

    Raises:
        AdapterFileError: with the code ``adapter-file-unreadable`` or ``adapter-file-too-large``.
    """
    with _open_checked(file, limits) as (archive, entries), _reading():
        members: dict[str, bytes] = {}
        read = 0
        for entry in entries:
            chunks: list[bytes] = []
            with archive.open(entry) as source:
                while chunk := source.read(_CHUNK_BYTES):
                    read += len(chunk)
                    if read > limits.max_unpacked_bytes:
                        msg = f"the adapter file unpacks to more than the limit of {limits.max_unpacked_bytes} bytes"
                        raise _too_large(msg, "unpacked-bytes")
                    chunks.append(chunk)
            members[entry.filename] = b"".join(chunks)
        return members


@dataclass(frozen=True)
class ExpectedFile:
    """What one file of an unpacked adapter file must hold: its size, its CRC-32 and its SHA-256."""

    size: int
    crc32: int
    sha256: bytes


@dataclass(frozen=True)
class ExpectedTree:
    """What :func:`unpack` writes for an adapter file, read from the archive (research R24).

    ``files`` maps the path of each file, with ``/`` as separator, to what it must hold.
    ``directories`` holds the path of each directory that :func:`unpack` creates below the
    directory it unpacks into: the parents of the files. A directory entry of the archive with no
    file below it is not created, so it is not listed.
    """

    files: dict[str, ExpectedFile]
    directories: frozenset[str]
    unpacked_bytes: int


_RECORD_HASH_PREFIX: Final = "sha256="
_RECORD_HASH_FIELD: Final = 1


def _record_lines(archive: zipfile.ZipFile, present: frozenset[str]) -> Iterator[tuple[str, bytes]]:
    """Yield each file of the archive that a ``RECORD`` names with a SHA-256, and that SHA-256.

    Only a ``RECORD`` of a ``*.dist-info`` directory at the root is read; its paths are relative to
    the root. A line with another algorithm, a hash that cannot be decoded, or a path that is not a
    file of the archive is skipped: that file is then hashed from the archive. A file that two
    lines name is yielded twice.
    """
    for name in sorted(present):
        directory, _, base = name.partition("/")
        if base != "RECORD" or not directory.endswith(DIST_INFO_SUFFIX):
            continue
        try:
            text = archive.read(name).decode("utf-8")
            rows = list(csv.reader(text.splitlines()))
        except (UnicodeDecodeError, csv.Error):
            continue
        for row in rows:
            if len(row) < _RECORD_HASH_FIELD + 1 or row[0] not in present:
                continue
            if not row[_RECORD_HASH_FIELD].startswith(_RECORD_HASH_PREFIX):
                continue
            encoded = row[_RECORD_HASH_FIELD].removeprefix(_RECORD_HASH_PREFIX)
            try:
                digest = urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
            except ValueError:
                continue
            if len(digest) == _SHA256_BYTES:
                yield row[0], digest


def _member_digest(archive: zipfile.ZipFile, name: str) -> bytes:
    """Return the SHA-256 of one member, decompressed in chunks."""
    digest = hashlib.sha256()
    with archive.open(name) as source:
        while chunk := source.read(_CHUNK_BYTES):
            digest.update(chunk)
    return digest.digest()


def _record_mismatches(archive: zipfile.ZipFile, present: frozenset[str]) -> tuple[str, ...]:
    """Return, sorted, each file whose SHA-256 differs from a ``RECORD`` line that names it.

    These are the lines that :func:`expected_tree` takes a SHA-256 from, so a file that passes
    this check gives :func:`expected_tree` the SHA-256 of its own content.
    """
    digests: dict[str, bytes] = {}
    mismatches: set[str] = set()
    for name, recorded in _record_lines(archive, present):
        if name not in digests:
            digests[name] = _member_digest(archive, name)
        if digests[name] != recorded:
            mismatches.add(name)
    return tuple(sorted(mismatches))


def expected_tree(file: bytes, limits: ArchiveLimits) -> ExpectedTree:
    """Return what :func:`unpack` writes for ``file``, without writing anything (research R24).

    The size and the CRC-32 of each file come from the directory of the archive. The SHA-256 comes
    from the ``RECORD`` of its ``*.dist-info`` directory when that names one, and otherwise from the
    member, which is decompressed. ``RECORD`` is not checked against the members here: registration
    and the build command refuse a file with a ``RECORD`` line that differs from its member
    (``adapter-file-record-mismatch``, :attr:`ArchiveView.record_mismatches`).

    Raises:
        AdapterFileError: with the code ``adapter-file-unreadable`` or ``adapter-file-too-large``.
    """
    with _open_checked(file, limits) as (archive, entries), _reading():
        present = frozenset(entry.filename for entry in entries)
        recorded = dict(_record_lines(archive, present))
        files: dict[str, ExpectedFile] = {}
        directories: set[str] = set()
        for entry in entries:
            name = entry.filename
            components = name.split("/")
            directories.update("/".join(components[:depth]) for depth in range(1, len(components)))
            digest = recorded.get(name)
            if digest is None:
                digest = hashlib.sha256(archive.read(entry)).digest()
            files[name] = ExpectedFile(size=entry.file_size, crc32=entry.CRC, sha256=digest)
    return ExpectedTree(
        files=files,
        directories=frozenset(directories),
        unpacked_bytes=sum(expected.size for expected in files.values()),
    )


def _write_members(
    archive: zipfile.ZipFile, entries: list[zipfile.ZipInfo], staging: Path, limits: ArchiveLimits
) -> None:
    """Write each file below ``staging``, and stop when the bytes written pass the unpacked limit."""
    written = 0
    for entry in entries:
        target = staging.joinpath(*entry.filename.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(entry) as source, target.open("xb") as sink:
            while chunk := source.read(_CHUNK_BYTES):
                written += len(chunk)
                if written > limits.max_unpacked_bytes:
                    msg = f"the adapter file unpacks to more than the limit of {limits.max_unpacked_bytes} bytes"
                    raise _too_large(msg, "unpacked-bytes")
                sink.write(chunk)


def unpack(file: bytes | Path, directory: Path, limits: ArchiveLimits) -> None:
    """Check an adapter file completely, then place every member under a new ``directory``.

    The members are written to a private directory beside ``directory``, which is renamed into
    place. ``directory`` therefore holds the whole file or does not exist. The limits are enforced
    on the directory of the archive and again on the bytes that are written.

    Raises:
        AdapterFileError: with the code ``adapter-file-unreadable`` or ``adapter-file-too-large``.
        FileExistsError: ``directory`` exists.
    """
    if directory.exists():
        msg = "the directory to unpack the adapter file into exists"
        raise FileExistsError(msg)
    with _open_checked(file, limits) as (archive, entries):
        directory.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(mkdtemp(prefix=f".{directory.name}-", dir=directory.parent))
        try:
            _write_members(archive, entries, staging, limits)
            staging.replace(directory)
        except BaseException:
            with suppress(OSError):
                rmtree(staging)
            raise
