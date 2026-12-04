"""The list of the adapter files of the Sync image (spec 031, FR-032a).

``image_adapters.json`` holds the name, the
version and the SHA-256 of each adapter file that the Sync image carries. The build of the image
writes it to :data:`IMAGE_ADAPTERS_LIST` (:mod:`infrahub_sync.adapter_files.image`), outside the Sync
package, and a start installs or adds no other file. Its names are the reserved names of an install
(FR-020). No setting changes where it is read (decision 4
of 2026-11-30). A Sync that does not run from its image has no such file, and its list is empty.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from collections.abc import Iterable

IMAGE_ADAPTERS_FILE_NAME: Final = "image_adapters.json"
# Where the build of the Sync image writes the list of its adapter files (`development/Dockerfile`).
IMAGE_ADAPTERS_LIST: Final = Path("/opt/infrahub-sync") / IMAGE_ADAPTERS_FILE_NAME
_IMAGE_KEY: Final = "image_adapters"
_IMAGE_FIELDS: Final = frozenset({"name", "version", "sha256"})
_SHA256: Final = re.compile(r"^[0-9a-f]{64}$")


class ImageAdaptersError(ValueError):
    """The list of the adapter files of the image does not have its shape."""


@dataclass(frozen=True)
class ImageAdapterFile:
    """One adapter file that the Sync image carries.

    ``version`` is the version that the declaration of the file states. ``sha256`` is the checksum
    of the bytes of the file, as 64 lower-case hexadecimal characters.
    """

    name: str
    version: str
    sha256: str


def _image_adapter_file(item: Any) -> ImageAdapterFile:
    if not isinstance(item, dict) or set(item) != _IMAGE_FIELDS:
        msg = "image adapters: each item must be an object with name, version and sha256"
        raise ImageAdaptersError(msg)
    name, version, sha256 = item["name"], item["version"], item["sha256"]
    if not isinstance(name, str) or not name or not isinstance(version, str) or not version:
        msg = "image adapters: a name and a version must be a text that is not empty"
        raise ImageAdaptersError(msg)
    if not isinstance(sha256, str) or _SHA256.fullmatch(sha256) is None:
        msg = "image adapters: sha256 must be 64 lower-case hexadecimal characters"
        raise ImageAdaptersError(msg)
    return ImageAdapterFile(name=name, version=version, sha256=sha256)


def parse_image_adapter_files(document: bytes | str) -> tuple[ImageAdapterFile, ...]:
    """Parse ``{"image_adapters": [{"name": "...", "version": "...", "sha256": "..."}]}``.

    The list may be empty: an image can carry no adapter file.

    Raises:
        ImageAdaptersError: the document is not JSON, has another shape, or holds a checksum or a
            name and version twice.
    """
    try:
        parsed = json.loads(document)
    except ValueError:
        msg = "image adapters: the document is not JSON"
        raise ImageAdaptersError(msg) from None
    listed = parsed.get(_IMAGE_KEY) if isinstance(parsed, dict) and set(parsed) == {_IMAGE_KEY} else None
    if not isinstance(listed, list):
        msg = "image adapters: the document must hold one list, image_adapters"
        raise ImageAdaptersError(msg)
    files = tuple(_image_adapter_file(item) for item in listed)
    if len({file.sha256 for file in files}) != len(files):
        msg = "image adapters: each checksum must be listed once"
        raise ImageAdaptersError(msg)
    if len({(file.name, file.version) for file in files}) != len(files):
        msg = "image adapters: each name and version must be listed once"
        raise ImageAdaptersError(msg)
    return files


def image_adapters_document(files: Iterable[ImageAdapterFile]) -> str:
    """Return the text of ``image_adapters.json`` for ``files``, ordered by name and then by version."""
    listed = [
        {"name": file.name, "version": file.version, "sha256": file.sha256}
        for file in sorted(files, key=lambda file: (file.name, file.version))
    ]
    return json.dumps({_IMAGE_KEY: listed}, indent=2) + "\n"


def image_adapter_files(path: Path = IMAGE_ADAPTERS_LIST) -> tuple[ImageAdapterFile, ...]:
    """Return the adapter files that the image of this Sync release carries, read from the list of the image.

    The list is read at each call. A ``path`` that does not exist gives an empty list: a Sync that
    does not run from its image carries no adapter file.

    Raises:
        ImageAdaptersError: the list does not have its shape.
        OSError: the list exists but cannot be read.
    """
    try:
        document = path.read_bytes()
    except FileNotFoundError:
        return ()
    return parse_image_adapter_files(document)
