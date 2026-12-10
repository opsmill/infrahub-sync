"""Builders of adapter files for the tests. Every archive is built in memory from fake content."""

from __future__ import annotations

import hashlib
import json
import stat
import zipfile
import zlib
from base64 import urlsafe_b64encode
from io import BytesIO
from typing import TYPE_CHECKING, Any

from infrahub_sync.adapter_files.archive import ArchiveLimits

if TYPE_CHECKING:
    from pathlib import Path

LIMITS = ArchiveLimits(max_file_bytes=1024 * 1024, max_unpacked_bytes=4 * 1024 * 1024, max_members=200)
FIXED_TIMESTAMP = (2020, 1, 1, 0, 0, 0)
REGULAR_FILE = stat.S_IFREG | 0o644


def declaration_document(**changes: object) -> dict[str, Any]:
    """Return a valid declaration of the test adapter ``sample``, with ``changes`` applied."""
    document: dict[str, Any] = {
        "format_version": 1,
        "name": "sample",
        "version": "1.0.0",
        "sync_versions": ">=3.0.0a1,<4",
        "python_tag": "py3",
        "platform": "any",
        "roles": ["source"],
        "allowed_settings": ["records_path"],
        "credential_setting_paths": [],
        "credential_fields": {"fixed": {}, "by_setting": None},
        "incremental_extraction": False,
        "rules": [],
        "entry": {
            "adapter": "infrahub_sync_sample.adapter:SampleAdapter",
            "model": "infrahub_sync_sample.adapter:SampleModel",
        },
        "request_error_modules": [],
    }
    document.update(changes)
    return document


def declaration_bytes(**changes: object) -> bytes:
    """Return the bytes of :func:`declaration_document`."""
    return json.dumps(declaration_document(**changes)).encode()


def entry(name: str, *, mode: int = REGULAR_FILE, compression: int = zipfile.ZIP_DEFLATED) -> zipfile.ZipInfo:
    """Return the directory entry of one member."""
    info = zipfile.ZipInfo(name, date_time=FIXED_TIMESTAMP)
    info.compress_type = compression
    info.external_attr = mode << 16
    return info


def zip_bytes(members: dict[str, bytes | str], *, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    """Return a zip archive that holds ``members`` as regular files."""
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(members):
            archive.writestr(entry(name, compression=compression), members[name])
    return buffer.getvalue()


def dist_info(  # noqa: PLR0913 - each option is one file of a `*.dist-info` directory
    name: str,
    version: str,
    files: dict[str, bytes | str],
    *,
    requires: tuple[str, ...] = (),
    tags: tuple[str, ...] = ("py3-none-any",),
    entry_points: str | None = None,
    record: bool = True,
) -> dict[str, bytes | str]:
    """Return ``files`` and the fake ``*.dist-info`` directory of a library that installs them."""
    directory = f"{name.replace('-', '_')}-{version}.dist-info"
    metadata = [f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n"]
    metadata.extend(f"Requires-Dist: {requirement}\n" for requirement in requires)
    wheel = "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\n" + "".join(f"Tag: {tag}\n" for tag in tags)
    members: dict[str, bytes | str] = dict(files)
    members[f"{directory}/METADATA"] = "".join(metadata)
    members[f"{directory}/WHEEL"] = wheel
    if entry_points is not None:
        members[f"{directory}/entry_points.txt"] = entry_points
    if record:
        listed = [*members, f"{directory}/RECORD"]
        members[f"{directory}/RECORD"] = "".join(f"{path},,\n" for path in sorted(listed))
    return members


def adapter_members(**changes: object) -> dict[str, bytes | str]:
    """Return the members of a valid adapter file of ``sample``: the declaration and its sync configuration."""
    return {
        "infrahub-sync-adapter.json": declaration_bytes(**changes),
        "infrahub_sync_sample/__init__.py": "",
        "infrahub_sync_sample/adapter.py": "class SampleAdapter: ...\n\n\nclass SampleModel: ...\n",
    }


def record_digest(content: bytes) -> str:
    """Return the hash field that a ``RECORD`` line states for ``content``."""
    return "sha256=" + urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")


_CRC_POLYNOMIAL = 0xEDB88320
_CRC_BYTE = 0xFF
_CRC_TOP_SHIFT = 24


def same_crc32(content: bytes, length: int) -> bytes:
    """Return other content of ``length`` bytes with the CRC-32 of ``content``.

    The first ``length - 4`` bytes are fixed, and four bytes that set the CRC-32 follow them, as an
    author of an adapter file can compute in a moment. ``length`` is at least 4.
    """
    table = []
    for index in range(256):
        value = index
        for _ in range(8):
            value = (value >> 1) ^ _CRC_POLYNOMIAL if value & 1 else value >> 1
        table.append(value)
    by_top_byte = {value >> _CRC_TOP_SHIFT: index for index, value in enumerate(table)}
    prefix = (b"# other content " * length)[: length - 4]
    remaining = zlib.crc32(content) ^ 0xFFFFFFFF
    indexes = []
    for _ in range(4):
        index = by_top_byte[remaining >> _CRC_TOP_SHIFT]
        indexes.append(index)
        remaining = ((remaining ^ table[index]) << 8) & 0xFFFFFFFF
    state = zlib.crc32(prefix) ^ 0xFFFFFFFF
    suffix = bytearray()
    for index in reversed(indexes):
        suffix.append((state ^ index) & _CRC_BYTE)
        state = (state >> 8) ^ table[index]
    forged = prefix + bytes(suffix)
    assert zlib.crc32(forged) == zlib.crc32(content)
    assert forged != content
    return forged


def project_adapter_file(project: Path) -> bytes:
    """Return the adapter file of a test adapter project, as the former build command wrote it.

    The file holds the declaration of the project, each sync configuration directory of the project, and the
    ``*.dist-info`` directory of the distribution ``infrahub-sync-<name>``, whose ``RECORD`` states
    the hash of each file. The members have a fixed date, so two calls give the same bytes. The
    project requires no library: no other library is in the file.
    """
    declaration = (project / "infrahub-sync-adapter.json").read_bytes()
    document = json.loads(declaration)
    name, version = document["name"], document["version"]
    files: dict[str, bytes] = {"infrahub-sync-adapter.json": declaration}
    for sync_configuration in sorted(path.parent for path in project.glob("*/__init__.py")):
        for path in sorted(sync_configuration.rglob("*.py")):
            files[path.relative_to(project).as_posix()] = path.read_bytes()
    directory = f"infrahub_sync_{name}-{version}.dist-info"
    files[f"{directory}/METADATA"] = (
        f"Metadata-Version: 2.1\nName: infrahub-sync-{name}\nVersion: {version}\n\n".encode()
    )
    files[f"{directory}/WHEEL"] = (
        b"Wheel-Version: 1.0\nGenerator: infrahub-sync\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    )
    listed = sorted(path for path in files if path != "infrahub-sync-adapter.json")
    record = [f"{path},{record_digest(files[path])},{len(files[path])}\n" for path in listed]
    files[f"{directory}/RECORD"] = "".join(sorted([*record, f"{directory}/RECORD,,\n"])).encode()
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path in sorted(files):
            info = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = REGULAR_FILE << 16
            archive.writestr(info, files[path])
    return buffer.getvalue()
