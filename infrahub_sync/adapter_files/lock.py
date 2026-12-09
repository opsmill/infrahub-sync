"""Read the ``uv.lock`` of an adapter project as data, and walk the requirements of the project.

``dev/specs/031-registered-adapters/contracts/adapter-file.md`` ("The build", step 2 of the download
step) states the rules. The Sync API reads a lock through this module to refuse a source before it
stores it (FR-075), and each worker reads it to install a stored source. It reads the lock as TOML and
runs no program: ``uv export`` can run the build backend of a directory that the lock names before it
refuses a lock, so the lock is not read with ``uv`` (research R25).

The walk (:meth:`ProjectLock.libraries`) starts at the package of the project, the one whose name
``[project] name`` states, and follows its plain requirements; it leaves out the groups of the project
and its own extras. For each requirement it evaluates the marker for the target and resolves the
package by its name, and by the version and the source when the requirement states them (a lock
records two versions of a library when two Python versions need two). The rules for provided
libraries and extras:

- ``infrahub-sync`` and each library that Sync provides are never carried, and their source in the
  lock is not read: the image provides them at its own versions.
- When a requirement names a provided library with an extra, the walk follows the requirements of
  that library and of the extra, so that the file carries what the extra needs and Sync may not
  provide. The provided library itself is still left out.

A package that the lock takes from a ``directory`` source is another directory of the same
repository, such as another adapter that the project subclasses (ADR 0073). It is no library to
download: :meth:`ProjectLock.libraries` leaves it out, and :meth:`ProjectLock.members` gives it with
its path, normalized, from the adapter directory. The walk still follows its requirements, which the
lock of the project records with the path of each directory from the adapter directory. A
``directory`` source is accepted only when its path is relative and leaves the adapter directory;
:meth:`DirectoryMember.repository_path` refuses a path that leaves the fetched repository. Every other
local source (``editable``, ``virtual``, ``path``) is refused, and so are a Git source and an address.

The module refuses no wheel: :meth:`LockedPackage.wheels_for` gives the wheels of the lock that a
target can load, each with its SHA-256, and the download step names the cause when it finds none.
"""

from __future__ import annotations

import importlib
import posixpath
import re
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING, Any, Final, Literal
from urllib.parse import unquote, urlsplit

from packaging.markers import InvalidMarker, Marker, UndefinedComparison, UndefinedEnvironmentName
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version

from infrahub_sync.adapter_files.libraries import SYNC_DISTRIBUTION_NAME

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from packaging.tags import Tag

    from infrahub_sync.adapter_files.libraries import Target

__all__ = [
    "LOCK_FILE_NAME",
    "DirectoryMember",
    "LockError",
    "LockRequirement",
    "LockedPackage",
    "LockedWheel",
    "ProjectLock",
    "read_lock",
]

LOCK_FILE_NAME: Final = "uv.lock"
LockErrorCode = Literal["adapter-source-lock-unreadable", "adapter-source-local-path"]
_UNREADABLE: Final = "adapter-source-lock-unreadable"
_LOCAL_PATH: Final = "adapter-source-local-path"
_REMEDY: Final = "run `uv lock` in the project directory"
_PUBLISH: Final = (
    "the build takes a library only from a package index: publish it to the package index, require it "
    "from there, and run `uv lock` again"
)
# The sources of a lock that name a directory or a file on the computer that wrote the lock.
_LOCAL_SOURCES: Final = ("editable", "directory", "virtual", "path")
# The one local source that a lock may hold: another directory of the fetched repository (ADR 0073).
_DIRECTORY: Final = "directory"
_PARENT: Final = ".."
_DIRECTORY_REMEDY: Final = (
    "a lock takes a library of the same repository only as a 'directory' source: a path dependency on "
    "another directory of the fetched repository, not editable and not a uv workspace member; otherwise "
    f"{_PUBLISH.removeprefix('the build takes a library only from a package index: ')}"
)
_REMOTE_SCHEMES: Final = frozenset({"http", "https"})
_SHA256_PREFIX: Final = "sha256:"
_SHA256_LENGTH: Final = 64
_HEXADECIMAL: Final = frozenset("0123456789abcdef")
# A marker of ``requires-dist`` that names an extra of the project.
_EXTRA_MARKER: Final = re.compile(r"\bextra\b")


class LockError(ValueError):
    """The lock cannot be read, does not agree with the project, or takes a library from a local path.

    ``code`` is ``adapter-source-lock-unreadable`` or ``adapter-source-local-path``
    (contracts/http-api.md, "Build job causes"). ``library`` names the library of a local path. The
    message holds names, versions and places that the lock states, and no other content.
    """

    def __init__(self, code: LockErrorCode, message: str, *, library: str | None = None) -> None:
        super().__init__(message)
        self.code: LockErrorCode = code
        self.library = library


def _unreadable(detail: str) -> LockError:
    return LockError(_UNREADABLE, f"the {LOCK_FILE_NAME} of the project cannot be read: {detail}; {_REMEDY}")


@dataclass(frozen=True)
class LockedWheel:
    """One wheel that the lock records for a package: its file name, its address or path, and its SHA-256.

    ``sha256`` is ``None`` when the lock records no SHA-256 for the wheel.
    """

    file_name: str
    url: str | None
    sha256: str | None

    @property
    def tags(self) -> frozenset[Tag]:
        """Return the tags of the wheel, or no tag when its file name is not the name of a wheel."""
        try:
            return frozenset(parse_wheel_filename(self.file_name)[3])
        except InvalidWheelFilename:
            return frozenset()


@dataclass(frozen=True)
class LockRequirement:
    """One requirement that a package of the lock states: a name, and what selects one package of the name."""

    name: str
    version: str | None = None
    source: Mapping[str, str] | None = None
    marker: str | None = None
    extras: tuple[str, ...] = ()


@dataclass(frozen=True)
class LockedPackage:  # pylint: disable=too-many-instance-attributes
    """One ``[[package]]`` table of the lock.

    ``name`` is normalized. ``source`` holds the one key of the source table and its value, for
    example ``{"registry": "https://pypi.org/simple"}`` or ``{"editable": "."}``. ``requirements``
    holds the plain requirements, ``extras`` the requirements of each extra.
    """

    name: str
    version: str | None
    source: Mapping[str, str]
    wheels: tuple[LockedWheel, ...]
    has_source_distribution: bool
    requirements: tuple[LockRequirement, ...]
    extras: Mapping[str, tuple[LockRequirement, ...]]
    resolution_markers: tuple[str, ...] = ()
    requires_dist: tuple[Mapping[str, Any], ...] | None = field(default=None, compare=False)

    @property
    def key(self) -> tuple[str, str | None, tuple[tuple[str, str], ...]]:
        """Return what tells two packages of one lock apart: the name, the version and the source."""
        return self.name, self.version, tuple(sorted(self.source.items()))

    @property
    def index(self) -> str | None:
        """Return the address of the package index that the lock records for the package, or ``None``.

        The download step uses this index when it is the main index or an additional index of the
        deployment's package indexes (FR-073); a package with a local source has none.
        """
        registry = self.source.get("registry")
        return registry if registry is not None and _is_remote(registry) else None

    def wheels_for(self, target: Target) -> tuple[LockedWheel, ...]:
        """Return the wheels of the package whose tags the target supports, in the order of the lock.

        The result may hold a wheel with no SHA-256: the download step refuses it. An empty result
        means that the lock records no wheel that the target can load.
        """
        supported = target.supported_tags
        return tuple(wheel for wheel in self.wheels if not wheel.tags.isdisjoint(supported))


def _is_remote(address: str) -> bool:
    try:
        return urlsplit(address).scheme in _REMOTE_SCHEMES
    except ValueError:
        return False


def _toml_reader() -> Any | None:
    """Return the module that reads TOML, or ``None`` when this interpreter has none."""
    for name in ("tomllib", "tomli"):
        with suppress(ModuleNotFoundError):
            return importlib.import_module(name)
    return None


def _text(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value:
        detail = f"{what} is not a text"
        raise _unreadable(detail)
    return value


def _source(value: Any, what: str) -> dict[str, str]:
    if not isinstance(value, dict) or not value or not all(isinstance(item, str) for item in value.values()):
        detail = f"the source of {what} is not a table of texts"
        raise _unreadable(detail)
    return {str(key): str(item) for key, item in value.items()}


def _requirement(value: Any, owner: str) -> LockRequirement:
    if not isinstance(value, dict):
        detail = f"a requirement of {owner} is not a table"
        raise _unreadable(detail)
    name = canonicalize_name(_text(value.get("name"), f"the name of a requirement of {owner}"))
    version = value.get("version")
    marker = value.get("marker")
    extras = value.get("extra", [])
    texts_or_none = all(item is None or isinstance(item, str) for item in (version, marker))
    if not texts_or_none or not isinstance(extras, list) or not all(isinstance(extra, str) for extra in extras):
        detail = f"the requirement {name!r} of {owner} has a field of another type"
        raise _unreadable(detail)
    source = value.get("source")
    return LockRequirement(
        name=name,
        version=version,
        source=None if source is None else _source(source, f"the requirement {name!r} of {owner}"),
        marker=marker,
        extras=tuple(canonicalize_name(extra) for extra in extras),
    )


def _requirements(values: Any, owner: str) -> tuple[LockRequirement, ...]:
    if not isinstance(values, list):
        detail = f"the requirements of {owner} are not a list"
        raise _unreadable(detail)
    return tuple(_requirement(value, owner) for value in values)


def _sha256(value: Any) -> str | None:
    if not isinstance(value, str) or not value.startswith(_SHA256_PREFIX):
        return None
    digest = value.removeprefix(_SHA256_PREFIX)
    return digest if len(digest) == _SHA256_LENGTH and set(digest) <= _HEXADECIMAL else None


def _wheel(value: Any, owner: str) -> LockedWheel:
    if not isinstance(value, dict):
        detail = f"a wheel of {owner} is not a table"
        raise _unreadable(detail)
    url = value.get("url")
    path = value.get("path")
    if isinstance(value.get("filename"), str):
        file_name = str(value["filename"])
    elif isinstance(url, str):
        file_name = PurePosixPath(unquote(urlsplit(url).path)).name
    elif isinstance(path, str):
        file_name = PurePosixPath(PureWindowsPath(path).as_posix()).name
    else:
        detail = f"a wheel of {owner} has no file name, address or path"
        raise _unreadable(detail)
    return LockedWheel(
        file_name=file_name,
        url=url if isinstance(url, str) else (path if isinstance(path, str) else None),
        sha256=_sha256(value.get("hash")),
    )


def _package(value: Any) -> LockedPackage:
    if not isinstance(value, dict):
        detail = "a [[package]] is not a table"
        raise _unreadable(detail)
    name = canonicalize_name(_text(value.get("name"), "the name of a package"))
    version = value.get("version")
    if version is not None and not isinstance(version, str):
        detail = f"the version of {name!r} is not a text"
        raise _unreadable(detail)
    owner = repr(name) if version is None else f"{name!r} {version}"
    optional = value.get("optional-dependencies", {})
    wheels = value.get("wheels", [])
    markers = value.get("resolution-markers", [])
    metadata = value.get("metadata", {})
    if (
        not isinstance(optional, dict)
        or not isinstance(wheels, list)
        or not isinstance(markers, list)
        or not all(isinstance(marker, str) for marker in markers)
        or not isinstance(metadata, dict)
    ):
        detail = f"the package {owner} has a table of another shape"
        raise _unreadable(detail)
    requires_dist = metadata.get("requires-dist")
    if requires_dist is not None and (
        not isinstance(requires_dist, list) or not all(isinstance(item, dict) for item in requires_dist)
    ):
        detail = f"the metadata of the package {owner} has a table of another shape"
        raise _unreadable(detail)
    source = _source(value.get("source"), f"the package {owner}")
    if _DIRECTORY in source and len(source) != 1:
        # A member is recognized by its `directory` key; a second key would make it both a member and a
        # library of another place.
        detail = f"the source of the package {owner} names a 'directory' and another place"
        raise _unreadable(detail)
    return LockedPackage(
        name=name,
        version=version,
        source=source,
        wheels=tuple(_wheel(wheel, owner) for wheel in wheels),
        has_source_distribution="sdist" in value,
        requirements=_requirements(value.get("dependencies", []), owner),
        extras={
            canonicalize_name(str(extra)): _requirements(listed, f"the extra {extra!r} of {owner}")
            for extra, listed in optional.items()
        },
        resolution_markers=tuple(markers),
        requires_dist=None if requires_dist is None else tuple(requires_dist),
    )


def _holds(marker: str | None, environment: Mapping[str, str] | None, library: str) -> bool:
    """Whether the marker of a requirement holds on the target. ``None`` for the target holds every marker.

    Raises:
        LockError: the marker cannot be evaluated for the target.
    """
    if marker is None or environment is None:
        return True
    try:
        return bool(Marker(marker).evaluate(dict(environment)))
    except (InvalidMarker, UndefinedComparison, UndefinedEnvironmentName):
        detail = f"the lock records the library {library!r} with a marker that cannot be evaluated: {marker!r}"
        raise _unreadable(detail) from None


def _resolution_applies(package: LockedPackage, environment: Mapping[str, str]) -> bool:
    """Whether one of the resolution markers of a package holds on the target. None, or one that cannot be read, holds."""
    if not package.resolution_markers:
        return True
    for text in package.resolution_markers:
        try:
            if Marker(text).evaluate(dict(environment)):
                return True
        except (InvalidMarker, UndefinedComparison, UndefinedEnvironmentName):
            return True
    return False


def _place(package: LockedPackage) -> str:
    """Name the place that a lock takes a package from, for the message of a refusal."""
    kind, value = next(iter(sorted(package.source.items())))
    if kind == "registry":
        return f"the package index {value!r}, which is a path on the computer that wrote the lock"
    if kind in _LOCAL_SOURCES:
        return f"the local path {value!r}"
    if kind == "git":
        return f"the Git repository {value!r}"
    if kind == "url":
        return f"the address {value!r}"
    return f"the source {kind!r}"


def _local_refusal(package: LockedPackage, condition: str) -> LockError:
    msg = f"the {LOCK_FILE_NAME} of the project takes the library {package.name!r} from {_place(package)}, which {condition}"
    return LockError(_LOCAL_PATH, msg, library=package.name)


def _member_path(package: LockedPackage) -> str:
    """Return the path of a ``directory`` source from the adapter directory, normalized.

    Raises:
        LockError: ``adapter-source-local-path``, when the path is not relative or does not leave the
            adapter directory, which holds only the package of the adapter.
    """
    value = package.source[_DIRECTORY]
    if "\\" in value or posixpath.isabs(value) or PureWindowsPath(value).drive:
        condition = f"is not a relative path with '/'; {_DIRECTORY_REMEDY}"
        raise _local_refusal(package, condition)
    path = posixpath.normpath(value)
    if path != _PARENT and not path.startswith(f"{_PARENT}/"):
        condition = (
            "is inside the adapter directory, which holds only the package of the adapter; move the library "
            f"to another directory of the repository. {_DIRECTORY_REMEDY}"
        )
        raise _local_refusal(package, condition)
    return path


@dataclass(frozen=True)
class DirectoryMember:
    """A package that the lock takes from a ``directory`` source, and its path from the adapter directory.

    ``path`` is normalized, uses ``/`` and starts with ``..``: the directory is never the adapter
    directory or inside it. The stored source holds its files below this path (ADR 0073).
    """

    package: LockedPackage
    path: str

    def repository_path(self, directory: str | None) -> str:
        """Return the path of the member from the root of the repository; ``""`` is the root itself.

        ``directory`` is the adapter directory from the root of the repository, ``None`` for the root.

        Raises:
            LockError: ``adapter-source-local-path``, when the path leaves the fetched repository.
        """
        joined = posixpath.normpath(posixpath.join(directory or ".", self.path))
        if joined == _PARENT or joined.startswith(f"{_PARENT}/"):
            condition = (
                "is outside the fetched repository: Sync reads only the repository of the adapter source. "
                f"{_DIRECTORY_REMEDY}"
            )
            raise _local_refusal(self.package, condition)
        return "" if joined == "." else joined


@dataclass(frozen=True)
class ProjectLock:
    """The ``uv.lock`` of one adapter project: the package of the project and every package of the lock."""

    project: LockedPackage
    packages: tuple[LockedPackage, ...]

    def _named(self, name: str) -> tuple[LockedPackage, ...]:
        return tuple(package for package in self.packages if package.name == name)

    def _resolve(
        self, requirement: LockRequirement, owner: LockedPackage, environment: Mapping[str, str] | None
    ) -> tuple[LockedPackage, ...]:
        """Return the package that one requirement names, or each candidate when the target is not given.

        Raises:
            LockError: the lock records no package for the requirement, or several for the target.
        """
        candidates = self._named(requirement.name)
        if requirement.version is not None:
            candidates = tuple(package for package in candidates if package.version == requirement.version)
        if requirement.source is not None:
            candidates = tuple(package for package in candidates if dict(package.source) == dict(requirement.source))
        if len(candidates) > 1 and environment is not None:
            candidates = tuple(package for package in candidates if _resolution_applies(package, environment))
        if not candidates:
            detail = f"the package {owner.name!r} requires {requirement.name!r}, which the lock does not record"
            raise _unreadable(detail)
        if len(candidates) > 1 and environment is not None:
            detail = f"the lock records more than one package {requirement.name!r} for the target"
            raise _unreadable(detail)
        return candidates

    def _walk(self, provided: Collection[str], environment: Mapping[str, str] | None) -> tuple[LockedPackage, ...]:
        left_out = {canonicalize_name(name) for name in provided} | {SYNC_DISTRIBUTION_NAME}
        carried: dict[tuple[str, str | None, tuple[tuple[str, str], ...]], LockedPackage] = {}
        followed: set[tuple[tuple[str, str | None, tuple[tuple[str, str], ...]], str | None]] = set()
        pending: list[tuple[LockedPackage, str | None]] = [(self.project, None)]
        while pending:
            package, extra = pending.pop()
            if (package.key, extra) in followed:
                continue
            followed.add((package.key, extra))
            stated = package.requirements if extra is None else package.extras.get(extra, ())
            for requirement in stated:
                if not _holds(requirement.marker, environment, requirement.name):
                    continue
                for found in self._resolve(requirement, package, environment):
                    if found.name in left_out:
                        # Sync provides the library. Its requirements are followed only for an extra
                        # that a requirement asks for, because Sync may not provide what it needs.
                        if not requirement.extras:
                            continue
                    elif found.key != self.project.key:
                        carried[found.key] = found
                    pending.append((found, None))
                    pending.extend((found, name) for name in requirement.extras)
        return tuple(sorted(carried.values(), key=lambda package: (package.name, package.version or "")))

    def _carried(self, provided: Collection[str], target: Target | None) -> tuple[LockedPackage, ...]:
        return self._walk(provided, None if target is None else target.marker_environment())

    def libraries(self, provided: Collection[str], target: Target | None) -> tuple[LockedPackage, ...]:
        """Return each library that the install downloads for the target, sorted by name and version.

        ``provided`` holds the names of the libraries that Sync provides; ``infrahub-sync`` is always
        left out too. ``target`` ``None`` holds every marker: the result is then each package that the
        file may carry on some target, which the Sync API reads before it knows the worker that builds.
        A package of a ``directory`` source is left out: it is a member (:meth:`members`).

        Raises:
            LockError: ``adapter-source-lock-unreadable``, when a requirement names no package of the
                lock or a marker cannot be evaluated for the target.
        """
        return tuple(package for package in self._carried(provided, target) if _DIRECTORY not in package.source)

    def members(self, provided: Collection[str], target: Target | None = None) -> tuple[DirectoryMember, ...]:
        """Return each package of a ``directory`` source that the project reaches, sorted by name (FR-010).

        The walk is the walk of :meth:`libraries`: a directory that no requirement of the project
        reaches, directly or through another member, is not a member.

        Raises:
            LockError: ``adapter-source-local-path``, when the path of a directory is not relative or
                does not leave the adapter directory, or ``adapter-source-lock-unreadable``.
        """
        return tuple(
            DirectoryMember(package, _member_path(package))
            for package in self._carried(provided, target)
            if _DIRECTORY in package.source
        )

    def check_sources(self, provided: Collection[str]) -> None:
        """Refuse a lock that takes a library that the file may carry from another place than a package index.

        Every target is read (FR-075): the request is refused when the file would carry the library
        on either processor type. ``infrahub-sync`` and the provided libraries are not carried, so
        their source is not read; the adapter projects of this repository name Sync by the path of
        the repository root. A ``directory`` source is accepted when its path leaves the adapter
        directory (:meth:`members`); the reader of the repository refuses one that leaves the
        repository (:meth:`DirectoryMember.repository_path`).

        Raises:
            LockError: ``adapter-source-local-path``, which names the first such library by name, or
                ``adapter-source-lock-unreadable``.
        """
        for package in self._carried(provided, None):
            if package.index is not None:
                continue
            if _DIRECTORY in package.source:
                _member_path(package)
                continue
            kind = next(iter(sorted(package.source)))
            if kind in _LOCAL_SOURCES:
                condition = f"is a local source of the kind {kind!r}; {_DIRECTORY_REMEDY}"
                raise _local_refusal(package, condition)
            msg = (
                f"the {LOCK_FILE_NAME} of the project takes the library {package.name!r} from {_place(package)}; "
                f"{_PUBLISH}"
            )
            raise LockError(_LOCAL_PATH, msg, library=package.name)

    def check_agreement(self, *, version: str, dependencies: Sequence[str]) -> None:
        """Refuse a lock that does not agree with the static ``[project]`` table of ``pyproject.toml``.

        The lock agrees when it records the version of the project (when it records one) and the
        same requirements by name and extras. A lock with no ``requires-dist`` records no
        requirement. Specifiers and markers are not compared: ``uv`` writes
        the specifier of a requirement whose source ``[tool.uv.sources]`` names as that source, and
        writes markers in another form.

        Raises:
            LockError: ``adapter-source-lock-unreadable``, which names the first difference.
        """
        stated_version = self.project.version
        with suppress(InvalidVersion):
            if stated_version is not None and Version(stated_version) != Version(version):
                msg = (
                    f"the {LOCK_FILE_NAME} of the project records the version {stated_version} of the project, and "
                    f"pyproject.toml states {version}; {_REMEDY}"
                )
                raise LockError(_UNREADABLE, msg)
        # `uv` writes no `requires-dist` for a project with no requirement, such as the test adapter.
        locked = _named_requirements(self.project.requires_dist or ())
        try:
            stated = {_requirement_key(Requirement(text)) for text in dependencies}
        except InvalidRequirement:
            msg = "pyproject.toml states a requirement that cannot be read"
            raise LockError(_UNREADABLE, msg) from None
        differences = sorted(locked ^ stated)
        if differences:
            shown = ", ".join(repr(f"{name}[{','.join(extras)}]" if extras else name) for name, extras in differences)
            msg = (
                f"the {LOCK_FILE_NAME} of the project does not agree with pyproject.toml: only one of them requires "
                f"{shown}; {_REMEDY}"
            )
            raise LockError(_UNREADABLE, msg)


def _requirement_key(requirement: Requirement) -> tuple[str, tuple[str, ...]]:
    return canonicalize_name(requirement.name), tuple(sorted(canonicalize_name(extra) for extra in requirement.extras))


def _named_requirements(values: Iterable[Mapping[str, Any]]) -> set[tuple[str, tuple[str, ...]]]:
    """Return the name and the extras of each plain requirement of ``requires-dist``.

    ``uv`` writes the requirements of an extra of the project there too, with a marker that names the
    extra; ``[project] dependencies`` does not hold them, so they are left out.
    """
    keys: set[tuple[str, tuple[str, ...]]] = set()
    for value in values:
        name = value.get("name")
        extras = value.get("extras", [])
        marker = value.get("marker")
        if isinstance(marker, str) and _EXTRA_MARKER.search(marker):
            continue
        if not isinstance(name, str) or not isinstance(extras, list):
            detail = "a requirement of the project has a field of another type"
            raise _unreadable(detail)
        keys.add((canonicalize_name(name), tuple(sorted(canonicalize_name(str(extra)) for extra in extras))))
    return keys


def read_lock(content: bytes | str, project_name: str) -> ProjectLock:
    """Read the ``uv.lock`` of the project whose ``[project] name`` is ``project_name``.

    Raises:
        LockError: ``adapter-source-lock-unreadable``, when the content is not TOML, does not have the
            shape of a lock, records no package for the project, or this interpreter cannot read TOML.
    """
    reader = _toml_reader()
    if reader is None:
        msg = f"reading the {LOCK_FILE_NAME} of the project needs Python 3.11 or later"
        raise LockError(_UNREADABLE, msg)
    try:
        text = content.decode("utf-8") if isinstance(content, bytes) else content
        document: Any = reader.loads(text)
    except ValueError:
        detail = "it is not TOML text"
        raise _unreadable(detail) from None
    listed = document.get("package", []) if isinstance(document, dict) else None
    if not isinstance(listed, list):
        detail = "it holds no list of packages"
        raise _unreadable(detail)
    packages = tuple(_package(value) for value in listed)
    name = canonicalize_name(project_name)
    projects = [package for package in packages if package.name == name and package.index is None]
    if len(projects) != 1:
        detail = f"it records no package {name!r} from the directory of the project"
        raise _unreadable(detail)
    return ProjectLock(project=projects[0], packages=packages)
