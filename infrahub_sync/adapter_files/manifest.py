"""The manifest of an installed directory of an adapter version (spec 031, T229, T241; FR-027, FR-030c).

A worker installs a version in a scratch location, computes the digest of the directory with
:func:`infrahub_sync.adapter_files.git_runtime.directory_digest`, and writes it to a manifest next to the
directory: ``<directory>.manifest.json``, the JSON text ``{"format": 1, "digest": "<64 hexadecimal
characters>"}``. Each run computes the digest again and compares it with the manifest before the import
(:func:`matches`). The manifest holds no name of a file and no content of the adapter.
"""

from __future__ import annotations

import json
import os
import re
from secrets import token_hex
from typing import TYPE_CHECKING, Final

from infrahub_sync.adapter_files.archive import AdapterFileError
from infrahub_sync.adapter_files.git_runtime import directory_digest

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.adapter_files.archive import ArchiveLimits

MANIFEST_FORMAT: Final = 1
MANIFEST_SUFFIX: Final = ".manifest.json"
_DIGEST: Final = re.compile(r"[0-9a-f]{64}")

__all__ = [
    "MANIFEST_FORMAT",
    "MANIFEST_SUFFIX",
    "manifest_bytes",
    "manifest_path",
    "matches",
    "read_manifest",
    "write_manifest",
]


def manifest_path(directory: Path) -> Path:
    """Return the path of the manifest of ``directory``: next to it, with the suffix ``.manifest.json``."""
    return directory.with_name(f"{directory.name}{MANIFEST_SUFFIX}")


def manifest_bytes(digest: str) -> bytes:
    """Return the text of the manifest of a directory whose digest is ``digest``."""
    return json.dumps({"format": MANIFEST_FORMAT, "digest": digest}, sort_keys=True).encode()


def write_manifest(path: Path, digest: str) -> None:
    """Write the manifest at ``path`` by atomic rename, so a reader finds the whole text or nothing."""
    staged = path.with_name(f".{path.name}-{os.getpid()}-{token_hex(4)}")
    try:
        staged.write_bytes(manifest_bytes(digest))
        staged.chmod(0o444)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def read_manifest(path: Path) -> str | None:
    """Return the digest that the manifest at ``path`` records, or ``None`` when it is missing or not read."""
    try:
        document = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict) or document.get("format") != MANIFEST_FORMAT:
        return None
    digest = document.get("digest")
    if not isinstance(digest, str) or _DIGEST.fullmatch(digest) is None:
        return None
    return digest


def matches(directory: Path, limits: ArchiveLimits) -> bool:
    """Whether ``directory`` exists, has a manifest, and has the digest that its manifest records."""
    recorded = read_manifest(manifest_path(directory))
    if recorded is None:
        return False
    try:
        return directory_digest(directory, limits) == recorded
    except (AdapterFileError, OSError):
        return False
