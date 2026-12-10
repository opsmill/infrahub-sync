"""Prepare and verify Python import directories from a pinned Git project and its locked wheels."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass, replace
from importlib.metadata import PathDistribution
from pathlib import Path
from typing import TYPE_CHECKING, Final

from packaging.markers import InvalidMarker
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from infrahub_sync.adapter_files.archive import (
    DIST_INFO_SUFFIX,
    AdapterFileError,
    ArchiveView,
    carried_distribution,
    check_member_names,
)
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME
from infrahub_sync.adapter_files.libraries import PURE_PLATFORM, PURE_PYTHON_TAG, derived_tags, stored_requirements
from infrahub_sync.adapter_files.worker_download import download_libraries, runtime_members

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from infrahub_sync.adapter_files.archive import ArchiveLimits, CarriedDistribution
    from infrahub_sync.adapter_files.libraries import Target
    from infrahub_sync.adapter_files.process_group import Deadline
    from infrahub_sync.adapter_files.source_archive import AdapterSource
    from infrahub_sync.adapter_files.worker_download import PackageIndexSetting


METADATA_MISMATCH_CODE: Final = "adapter-library-metadata-mismatch"


class InstalledRequirementsMismatchError(RuntimeError):
    """The ``METADATA`` of an installed wheel differs from the requirements that the Sync API stored (FR-102).

    The version is refused on this worker, and the pre-heat records ``code`` as its last error
    (FR-095). ``library`` is the name of the installed library, as its ``METADATA`` states it, or
    ``None`` when the stored libraries cannot be read. The message holds no requirement text.
    """

    code = METADATA_MISMATCH_CODE

    def __init__(self, library: str | None) -> None:
        shown = "the stored libraries" if library is None else f"the library {library!r}"
        super().__init__(f"the installed metadata of {shown} differs from the stored requirements")
        self.library = library


def _by_version(stored: dict[tuple[str, str], frozenset[str]]) -> dict[tuple[str, Version], frozenset[str]]:
    """Key the stored requirements by name and parsed version; a stored version that cannot be read matches nothing."""
    result: dict[tuple[str, Version], frozenset[str]] = {}
    for (name, text), requires in stored.items():
        try:
            version = Version(text)
        except InvalidVersion:
            continue
        result[name, version] = result.get((name, version), frozenset()) | requires
    return result


def check_installed_requirements(
    distributions: Iterable[CarriedDistribution],
    libraries: str,
    *,
    project: str | None = None,
    members: Iterable[str] = (),
) -> None:
    """Compare the ``METADATA`` of the installed wheels with the stored requirements of the version (FR-102).

    The installed wheels match the hashes of the lock. The Sync API read the requirements of each
    locked wheel from the package index for every processor type of the image, and stored their
    union (FR-101). So each installed library must be stored with its version, and each of its
    ``Requires-Dist`` entries must be one of the stored requirements of that library. A stored
    requirement that the installed wheel does not state is accepted: it is the requirement of the
    wheel of another processor type. ``project`` is the name of the project of the adapter: Sync
    writes its ``*.dist-info`` from ``pyproject.toml``, so it is no installed wheel and is not compared.
    ``members`` holds the names of the libraries that the lock takes from a ``directory`` source
    (ADR 0073): Sync writes their ``*.dist-info`` too, and they are not compared either.

    Raises:
        InstalledRequirementsMismatchError: a library, a version or a requirement is not stored.
    """
    skipped = {canonicalize_name(name) for name in (*([] if project is None else [project]), *members)}
    try:
        stored = _by_version(stored_requirements(libraries))
    except ValueError:
        raise InstalledRequirementsMismatchError(None) from None
    for distribution in distributions:
        if not distribution.name or not distribution.version or canonicalize_name(distribution.name) in skipped:
            continue
        try:
            installed_version = Version(distribution.version)
        except InvalidVersion:
            raise InstalledRequirementsMismatchError(distribution.name) from None
        # The lock records the normalized version; the METADATA of a wheel may state another spelling of it.
        expected = stored.get((canonicalize_name(distribution.name), installed_version))
        if expected is None:
            raise InstalledRequirementsMismatchError(distribution.name)
        try:
            installed = {str(Requirement(text)) for text in distribution.requires}
        except (InvalidRequirement, InvalidMarker):
            raise InstalledRequirementsMismatchError(distribution.name) from None
        if not installed <= expected:
            raise InstalledRequirementsMismatchError(distribution.name)


@dataclass(frozen=True)
class PreparedDirectory:
    """A verified target directory and the metadata needed to register it."""

    directory: Path
    digest: str
    view: ArchiveView


def _unreadable() -> AdapterFileError:
    return AdapterFileError("adapter-file-unreadable", "the Git adapter directory cannot be verified")


def _raise(error: OSError) -> None:
    raise error


def directory_digest(directory: Path, limits: ArchiveLimits) -> str:
    """Hash regular files, names and directory entries with unambiguous length boundaries."""
    if directory.is_symlink() or not directory.is_dir():
        raise _unreadable()
    digest = hashlib.sha256()
    count = total = 0
    for root, dirs, names in os.walk(directory, onerror=_raise):
        dirs.sort()
        for name in sorted([*dirs, *names]):
            path = Path(root) / name
            info = path.lstat()
            encoded = path.relative_to(directory).as_posix().encode()
            count += 1
            if count > limits.max_members:
                raise _unreadable()
            digest.update(len(encoded).to_bytes(4, "big"))
            digest.update(encoded)
            if stat.S_ISDIR(info.st_mode):
                digest.update(b"D")
                continue
            if not stat.S_ISREG(info.st_mode):
                raise _unreadable()
            total += info.st_size
            if total > limits.max_unpacked_bytes:
                raise _unreadable()
            digest.update(b"F")
            with path.open("rb") as stream:
                content = hashlib.sha256()
                while chunk := stream.read(1024 * 1024):
                    content.update(chunk)
            digest.update(content.digest())
    return digest.hexdigest()


def prepare_directory(  # pylint: disable=too-many-arguments,too-many-locals
    source: AdapterSource,
    *,
    target: Target,
    provided: Mapping[str, str],
    setting: PackageIndexSetting,
    work: Path,
    limits: ArchiveLimits,
    deadline: Deadline,
    ca_bundle: Path | None = None,
    proxy: Mapping[str, str] | None = None,
    uv: str | None = None,
    python: str | None = None,
    libraries: str | None = None,
) -> PreparedDirectory:
    """Install verified binary dependencies and stage the Git files without invoking a project build backend.

    ``libraries`` is the text of the stored libraries of the version: when it is given, the
    ``METADATA`` of the installed wheels is compared with it (:func:`check_installed_requirements`).

    Raises:
        InstalledRequirementsMismatchError: an installed wheel states what the stored libraries do not.
    """
    wheels = download_libraries(
        source.lock.libraries(provided, target),
        target=target,
        setting=setting,
        directory=work / "download",
        deadline=deadline,
        ca_bundle=ca_bundle,
        proxy=proxy,
        uv=uv,
        python=python,
    )
    members = runtime_members(source, wheels)
    check_member_names([*members, DECLARATION_FILE_NAME])
    # Refuse an over-limit tree before writing it; ``directory_digest`` checks the written tree again.
    if len(members) + 1 > limits.max_members or sum(map(len, members.values())) > limits.max_unpacked_bytes:
        raise _unreadable()
    directory = work / "runtime"
    directory.mkdir()
    for name, content in members.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    names = frozenset({*members, DECLARATION_FILE_NAME})
    distributions = tuple(
        carried_distribution(PathDistribution(item), item.name, names)
        for item in sorted(directory.iterdir())
        if item.is_dir() and item.name.endswith(DIST_INFO_SUFFIX)
    )
    if libraries is not None:
        check_installed_requirements(
            distributions,
            libraries,
            project=source.project_name,
            members=[member.project_name for member in source.members],
        )
    view = ArchiveView(tuple(sorted(names)), None, distributions, sum(map(len, members.values())))
    python_tag, platform = derived_tags(view, target) or (PURE_PYTHON_TAG, PURE_PLATFORM)
    declaration = json.dumps(
        {**source.declaration_document, "python_tag": python_tag, "platform": platform},
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    (directory / DECLARATION_FILE_NAME).write_bytes(declaration)
    view = replace(view, declaration=declaration, unpacked_bytes=view.unpacked_bytes + len(declaration))
    return PreparedDirectory(directory, directory_digest(directory, limits), view)
