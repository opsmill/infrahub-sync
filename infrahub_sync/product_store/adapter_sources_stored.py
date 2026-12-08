"""The stored source of an adapter version (spec 031, data-model.md, "The stored source", FR-091).

During an install, the Sync API fetches the source of an adapter version from Git and stores it in the
product store, in the table ``adapter_version_sources``: one row for each adapter version. The source is
the adapter directory, the root ``pyproject.toml`` and ``uv.lock``, and the workspace members that the
adapter uses. It holds no wheel and no token.

The bytes of a stored source depend only on the paths and the contents of its files
(:func:`pack_source`): the files are sorted by path, and each path and each content is written after its
length, with no compression and no time. The same commit therefore always gives the same bytes and the
same SHA-256, and a second install of the same name and version is not refused for another checksum
(FR-014). Their SHA-256 is ``adapter_versions.sha256``.

The store has no binary column, so the row holds the bytes as base64 text. The size limit applies to the
bytes before that encoding.

Every statement takes a cursor and the store's placeholder translator, so the caller owns the connection
and the transaction, as in ``product_store/adapter_versions.py``. ``store.py`` imports this module, never
the reverse at run time.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Final

from infrahub_sync.adapter_files.source_archive import SOURCE_ARCHIVE_MAX_BYTES

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from infrahub_sync.product_store.store import _Cursor

    # Turns the ``?`` placeholders of a statement into the placeholders of the store's driver.
    Sql = Callable[[str], str]

__all__ = [
    "STORED_SOURCE_FORMAT",
    "STORED_SOURCE_TOO_LARGE",
    "StoredSource",
    "StoredSourceChecksumError",
    "StoredSourceTooLargeError",
    "StoredSourceUnreadableError",
    "pack_source",
    "unpack_source",
]

STORED_SOURCE_FORMAT: Final = 1
"""The number of the format that :func:`pack_source` writes."""
STORED_SOURCE_TOO_LARGE: Final = "adapter-source-too-large"
"""The cause code of a source over the size limit (T225: the code of the alpha source archive)."""

_MAGIC: Final = b"infrahub-sync-adapter-source\x00"
_PATH_LENGTH_BYTES: Final = 4
_CONTENT_LENGTH_BYTES: Final = 8
_WHEEL_SUFFIX: Final = ".whl"

_FIELDS: Final = ("adapter_name", "adapter_version", "sha256", "size_bytes", "content", "stored_at")
_INSERT_SOURCE: Final = (
    f"INSERT INTO adapter_version_sources ({', '.join(_FIELDS)}) "  # noqa: S608 - module constants only.
    f"VALUES ({', '.join('?' for _ in _FIELDS)}) "
    "ON CONFLICT (adapter_name, adapter_version) DO NOTHING"
)
_SELECT_SOURCE: Final = (
    f"SELECT {', '.join(_FIELDS)} FROM adapter_version_sources "  # noqa: S608 - module constants only.
    "WHERE adapter_name = ? AND adapter_version = ?"
)
_DELETE_SOURCE: Final = "DELETE FROM adapter_version_sources WHERE adapter_name = ? AND adapter_version = ?"


class StoredSourceTooLargeError(ValueError):
    """The source is larger than the size limit of a stored source (FR-091). Nothing is stored.

    ``code`` is ``adapter-source-too-large``; ``limit`` and ``maximum`` are what a client shows, as for
    the refusal of a source archive of the alpha.
    """

    code: Final = STORED_SOURCE_TOO_LARGE

    def __init__(self, size: int, maximum: int) -> None:
        super().__init__(f"the source of the adapter holds {size} bytes, more than the limit of {maximum} bytes")
        self.size = size
        self.maximum = maximum
        self.details = {"limit": "source", "maximum": maximum}


class StoredSourceChecksumError(ValueError):
    """The SHA-256 of a stored source differs from the checksum of its adapter version (FR-013, FR-091)."""


class StoredSourceUnreadableError(ValueError):
    """The bytes are not a source that :func:`pack_source` wrote."""


@dataclass(frozen=True)
class StoredSource:
    """The bytes of one stored source and their SHA-256.

    ``content`` is what :func:`pack_source` wrote; ``sha256`` is the SHA-256 of ``content``, as 64
    lower-case hexadecimal characters.
    """

    content: bytes = field(repr=False)
    sha256: str

    @classmethod
    def of(cls, content: bytes) -> StoredSource:
        """Return the stored source of ``content``, with its SHA-256."""
        return cls(content=content, sha256=hashlib.sha256(content).hexdigest())

    @property
    def size_bytes(self) -> int:
        """Return the size of the source, in bytes before the base64 encoding of the row."""
        return len(self.content)

    def files(self) -> dict[str, bytes]:
        """Return each file of the source, by its path."""
        return unpack_source(self.content)


def pack_source(files: Mapping[str, bytes], *, max_bytes: int = SOURCE_ARCHIVE_MAX_BYTES) -> StoredSource:
    """Return the stored source of ``files``, which maps the path of each file to its bytes.

    Raises:
        StoredSourceTooLargeError: the bytes of the source are more than ``max_bytes``.
        ValueError: a path is empty, or names a wheel: a stored source holds no wheel (FR-091).
    """
    parts = [_MAGIC, STORED_SOURCE_FORMAT.to_bytes(1, "big")]
    for path in sorted(files):
        if not path:
            msg = "a file of a stored source must have a path"
            raise ValueError(msg)
        if path.endswith(_WHEEL_SUFFIX):
            msg = f"a stored source holds no wheel, and the source has {path!r}"
            raise ValueError(msg)
        encoded = path.encode("utf-8")
        content = files[path]
        parts.extend(
            (
                len(encoded).to_bytes(_PATH_LENGTH_BYTES, "big"),
                encoded,
                len(content).to_bytes(_CONTENT_LENGTH_BYTES, "big"),
                content,
            )
        )
    packed = b"".join(parts)
    require_size(len(packed), max_bytes)
    return StoredSource.of(packed)


def require_size(size: int, max_bytes: int) -> None:
    """Refuse a source of ``size`` bytes when it is larger than ``max_bytes``.

    Raises:
        StoredSourceTooLargeError: ``size`` is more than ``max_bytes``.
    """
    if size > max_bytes:
        raise StoredSourceTooLargeError(size, max_bytes)


def unpack_source(content: bytes) -> dict[str, bytes]:
    """Return each file of a stored source, by its path.

    Raises:
        StoredSourceUnreadableError: the bytes are not what :func:`pack_source` writes.
    """
    header = len(_MAGIC) + 1
    if content[: len(_MAGIC)] != _MAGIC or content[len(_MAGIC) : header] != STORED_SOURCE_FORMAT.to_bytes(1, "big"):
        msg = "the stored source does not start with the header of its format"
        raise StoredSourceUnreadableError(msg)
    files: dict[str, bytes] = {}
    position = header
    while position < len(content):
        path_length, position = _length(content, position, _PATH_LENGTH_BYTES)
        path_bytes, position = _slice(content, position, path_length)
        content_length, position = _length(content, position, _CONTENT_LENGTH_BYTES)
        data, position = _slice(content, position, content_length)
        try:
            path = path_bytes.decode("utf-8")
        except UnicodeDecodeError:
            msg = "a path of the stored source is not UTF-8 text"
            raise StoredSourceUnreadableError(msg) from None
        if not path or path in files:
            msg = "a path of the stored source is empty or appears twice"
            raise StoredSourceUnreadableError(msg)
        files[path] = data
    return files


def _length(content: bytes, position: int, width: int) -> tuple[int, int]:
    value, end = _slice(content, position, width)
    return int.from_bytes(value, "big"), end


def _slice(content: bytes, position: int, length: int) -> tuple[bytes, int]:
    end = position + length
    if end > len(content):
        msg = "the stored source ends inside a file"
        raise StoredSourceUnreadableError(msg)
    return content[position:end], end


def _utc_iso(value: datetime) -> str:
    if value.utcoffset() is None:
        msg = "the time of a stored source must include a timezone"
        raise ValueError(msg)
    return value.astimezone(timezone.utc).isoformat()


def store_source(
    cursor: _Cursor,
    sql: Sql,
    *,
    adapter_name: str,
    adapter_version: str,
    source: StoredSource,
    now: datetime,
) -> bool:
    """Store the source of an adapter version when the version has none. Return whether a row was written.

    The row of a version that has a source already stays: the caller compared the checksums before.
    """
    cursor.execute(
        sql(_INSERT_SOURCE),
        (
            adapter_name,
            adapter_version,
            source.sha256,
            source.size_bytes,
            base64.b64encode(source.content).decode("ascii"),
            _utc_iso(now),
        ),
    )
    return cursor.rowcount == 1


def read_source(cursor: _Cursor, sql: Sql, adapter_name: str, adapter_version: str) -> StoredSource | None:
    """Return the stored source of an adapter version, or ``None`` when it has none.

    Raises:
        StoredSourceChecksumError: the bytes of the row do not have the SHA-256 of the row.
    """
    cursor.execute(sql(_SELECT_SOURCE), (adapter_name, adapter_version))
    row = cursor.fetchone()
    if row is None:
        return None
    values = dict(zip(_FIELDS, row, strict=True))
    source = StoredSource.of(base64.b64decode(str(values["content"])))
    if source.sha256 != values["sha256"]:
        msg = "the stored source of the adapter version does not have the checksum of its row"
        raise StoredSourceChecksumError(msg)
    return source


def remove_source(cursor: _Cursor, sql: Sql, adapter_name: str, adapter_version: str) -> bool:
    """Remove the stored source of an adapter version. Return whether a row was removed.

    The version row and the history entries stay (FR-096).
    """
    cursor.execute(sql(_DELETE_SOURCE), (adapter_name, adapter_version))
    return cursor.rowcount == 1
