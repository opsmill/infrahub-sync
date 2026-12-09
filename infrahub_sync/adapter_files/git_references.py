"""The tag or commit and the directory of a request to install from an adapter source (spec 031, FR-061).

The route ``POST /api/adapters/install/adapter-source`` refuses a request whose reference or directory
breaks these rules, and the reader of the repository (:mod:`infrahub_sync.adapter_files.git_source`)
applies them again before it runs ``git``. A reference is never read as an option of ``git`` and holds
no character that a refspec or a pattern reads; a directory never leaves the tree of the commit. This
module imports nothing else of Sync, so the client models can use it.
"""

from __future__ import annotations

import re
from typing import Final

__all__ = ["COMMIT_PATTERN", "directory_refusal", "reference_refusal"]

# A full commit SHA of a repository that uses SHA-1.
COMMIT_PATTERN: Final = r"[0-9a-f]{40}"
_COMMIT: Final = re.compile(COMMIT_PATTERN)
# A tag name that `git check-ref-format` accepts, in a narrower alphabet: it starts with a letter or
# a digit, so it is never read as an option, and holds no character that a refspec or a pattern reads.
_TAG: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+/-]{0,254}")
_PATH_PART: Final = re.compile(r"[A-Za-z0-9_.+-]{1,255}")
_DIRECTORY_MAX_LENGTH: Final = 1024


def reference_refusal(reference: str) -> str | None:
    """Return why a tag or commit of a request is refused, or ``None``: a full commit SHA, or a tag name."""
    if _COMMIT.fullmatch(reference):
        return None
    if not _TAG.fullmatch(reference):
        return "a reference is a full commit SHA of 40 lower-case hexadecimal characters, or a tag name"
    if ".." in reference or "//" in reference or reference.endswith(("/", ".", ".lock")) or "/." in reference:
        return (
            "a tag name holds no '..', no '//', no part that starts with '.', and does not end with '/', '.' or '.lock'"
        )
    return None


def directory_refusal(directory: str) -> str | None:
    """Return why a directory of a request is refused, or ``None``: a relative path with no ``.`` or ``..`` part."""
    if len(directory) > _DIRECTORY_MAX_LENGTH:
        return f"a directory is at most {_DIRECTORY_MAX_LENGTH} characters"
    parts = directory.split("/")
    if any(part in {"", ".", ".."} or not _PATH_PART.fullmatch(part) for part in parts):
        return "a directory is a relative path of the repository, with no '.' or '..' part and no empty part"
    return None
