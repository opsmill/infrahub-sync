"""The rules of the source of an adapter project, and the files of a project directory.

``dev/specs/031-registered-adapters/contracts/adapter-file.md`` ("The source archive") states the rules.
The files of an adapter source, read from the tree of a commit, and the files of a project directory
(:func:`project_files`, which the tests read) pass :func:`check_source`. No command packs a project
and no route takes an uploaded source archive (FR-060 removed, T217). The size limits of a source
(:func:`source_archive_limits`, ``INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES``) apply to the tree that the
Git reader reads.

The rules, in the order in which they are applied:

1. The root holds ``uv.lock`` (``adapter-source-lock-missing``), ``pyproject.toml`` and
   ``infrahub-sync-adapter.json`` (``adapter-source-invalid``).
2. The declaration can be read (``adapter-source-invalid``), then the ``reserved`` callable of the
   caller refuses the name of an adapter that is part of Sync (``adapter-name-reserved``).
3. The root holds the three files and one directory, the top-level package that ``entry`` names, and
   nothing else; no byte code, ``.pth``, ``sitecustomize.py`` or ``usercustomize.py``
   (``adapter-source-invalid``). The package holds no compiled code (``adapter-source-compiled-code``,
   FR-067).
4. ``pyproject.toml`` states ``[project] name``, ``version`` and ``dependencies`` as static values
   (``adapter-source-invalid``), and no ``installer-arguments`` in
   ``[tool.infrahub-sync.adapter-build]`` (``adapter-source-installer-arguments``, FR-066). Every other
   table, ``[build-system]`` and ``[tool.uv]`` among them, is not read.
5. ``uv.lock`` can be read and agrees with ``pyproject.toml`` (``adapter-source-lock-unreadable``), and
   takes no library that the file may carry from a local path, a Git repository or an address
   (``adapter-source-local-path``, FR-075), except a ``directory`` source whose path leaves the
   adapter directory. ``infrahub-sync`` and the provided libraries are not carried, so their source
   is not read.
6. Each ``directory`` source that the project reaches is a member (ADR 0073). The source holds its
   ``pyproject.toml``, its ``infrahub-sync-adapter.json`` and the regular files of the one top-level
   package that ``entry`` of that declaration names, below the path of the member from the adapter
   directory, for example ``../genericrestapi/pyproject.toml``; nothing else below that path, and no
   file below a path that is not a member (``adapter-source-invalid``). A member has no build step of
   its own: no ``setup.py``, and ``name``, ``version`` and ``dependencies`` as static values of
   ``[project]`` (``adapter-source-local-path``, which names the library). Its name, version and
   requirements agree with the lock of the project (``adapter-source-lock-unreadable``), and its
   package follows the member rules of the package of the adapter (rule 3) and is not the package of
   the adapter or of another member. Its own ``uv.lock`` is not read: the lock of the project records
   every member, with its path from the adapter directory.

Nothing here imports or runs code of the project: the files are read as data.
"""

from __future__ import annotations

import dataclasses
import importlib
import json
import os
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

from packaging.utils import canonicalize_name

from infrahub_sync.adapter_files.archive import (
    DEFAULT_ARCHIVE_LIMITS,
    ArchiveLimits,
)
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME, AdapterDeclarationError, parse_declaration
from infrahub_sync.adapter_files.libraries import (
    BYTE_CODE_DIRECTORY,
    BYTE_CODE_SUFFIXES,
    COMPILED_SUFFIXES,
    PURE_PLATFORM,
    PURE_PYTHON_TAG,
    STARTUP_MODULES,
    adapter_packages,
)
from infrahub_sync.adapter_files.lock import LOCK_FILE_NAME, LockError, ProjectLock, read_lock

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration
    from infrahub_sync.adapter_files.lock import DirectoryMember

__all__ = [
    "MEMBER_BUILD_SCRIPT",
    "MEMBER_ROOT_FILE_NAMES",
    "PROJECT_FILE_NAME",
    "ROOT_FILE_NAMES",
    "SOURCE_ARCHIVE_MAX_BYTES",
    "AdapterSource",
    "MemberProject",
    "SourceArchiveError",
    "check_source",
    "is_member_path",
    "is_package_file",
    "lock_members",
    "member_package",
    "project_files",
    "project_package",
    "source_archive_limits",
]

SourceErrorCode = Literal[
    "adapter-source-invalid",
    "adapter-source-too-large",
    "adapter-source-lock-missing",
    "adapter-source-lock-unreadable",
    "adapter-source-local-path",
    "adapter-source-installer-arguments",
    "adapter-source-compiled-code",
]

PROJECT_FILE_NAME: Final = "pyproject.toml"
_MEBIBYTE: Final = 1024 * 1024
SOURCE_ARCHIVE_MAX_BYTES: Final = 16 * _MEBIBYTE
"""The default size limit of a source archive as a file (``INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES``)."""

_INVALID: Final = "adapter-source-invalid"
_TOO_LARGE: Final = "adapter-source-too-large"
_LOCK_MISSING: Final = "adapter-source-lock-missing"
_INSTALLER_ARGUMENTS: Final = "adapter-source-installer-arguments"
_COMPILED_CODE: Final = "adapter-source-compiled-code"
_ROOT_FILES: Final = (PROJECT_FILE_NAME, LOCK_FILE_NAME, DECLARATION_FILE_NAME)
ROOT_FILE_NAMES: Final = _ROOT_FILES
_BUILD_TABLE: Final = ("tool", "infrahub-sync", "adapter-build")
_INSTALLER_ARGUMENTS_KEY: Final = "installer-arguments"
_STATIC_FIELDS: Final = ("name", "version", "dependencies")
_LOCK_REMEDY: Final = "run `uv lock` in the project directory"
_SHOWN_NAMES: Final = 5
_LOCAL_PATH: Final = "adapter-source-local-path"
_LOCK_UNREADABLE: Final = "adapter-source-lock-unreadable"
MEMBER_ROOT_FILE_NAMES: Final = (PROJECT_FILE_NAME, DECLARATION_FILE_NAME)
"""The files of the root of a member that a source holds, beside the files of its package (ADR 0073)."""
MEMBER_BUILD_SCRIPT: Final = "setup.py"
"""A file at the root of a member that only a build would run: the reader takes it so that the check refuses it."""
_MEMBER_PREFIX: Final = "../"


class SourceArchiveError(ValueError):
    """A source breaks a rule of "The source archive" (contracts/adapter-file.md).

    ``code`` is the code of the refusal (contracts/http-api.md, "Build job causes"). ``details`` holds
    what a client shows without the message: ``field`` (the member or the rule) for
    ``adapter-source-invalid``, ``limit`` and ``maximum`` for
    ``adapter-source-too-large``, ``library`` for ``adapter-source-local-path``. A message holds the
    names and paths that the source states, and no other content of a file.
    """

    def __init__(self, code: SourceErrorCode, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code: SourceErrorCode = code
        self.details: dict[str, Any] = dict(details or {})


@dataclass(frozen=True)
class MemberProject:
    """Another directory of the repository that the lock takes as a ``directory`` source (ADR 0073).

    ``path`` is the path of the directory from the adapter directory, normalized, as the stored
    source keys its files. ``files`` maps the path of each file of its package, below the directory,
    to its bytes: the install writes them as it writes the package of the adapter.
    """

    path: str
    project_name: str
    project_version: str
    dependencies: tuple[str, ...]
    package: str
    files: Mapping[str, bytes] = dataclasses.field(repr=False)


@dataclass(frozen=True)
class AdapterSource:  # pylint: disable=too-many-instance-attributes
    """A source that passed the rules: its files, its declaration, its project and its lock.

    ``files`` maps the path of each file, relative to the root of the project, to its bytes; the
    files of a member are below the path of the member, which starts with ``../``.
    ``declaration_document`` is the source of the declaration with ``python_tag`` and ``platform``
    set to the values of a file with no compiled library when the source leaves them out; the build
    writes the values that the carried libraries give. ``package`` is the top-level package that
    ``entry`` names. ``members`` holds each directory that the project reaches through the lock,
    sorted by the name of its library, and is empty for a lock with no ``directory`` source.
    """

    files: Mapping[str, bytes]
    declaration_document: Mapping[str, Any]
    declaration: AdapterFileDeclaration
    package: str
    project_name: str
    project_version: str
    dependencies: tuple[str, ...]
    lock: ProjectLock
    members: tuple[MemberProject, ...] = ()

    @property
    def installed_paths(self) -> tuple[str, ...]:
        """Return the paths of the files in the layout of the install: the files of the project, then of each member."""
        own = [path for path in self.files if not is_member_path(path)]
        return tuple(sorted({*own, *(path for member in self.members for path in member.files)}))


def source_archive_limits(max_bytes: int = SOURCE_ARCHIVE_MAX_BYTES) -> ArchiveLimits:
    """Return the limits of a source archive: ``max_bytes`` as a file, and the unpacked limits of an adapter file."""
    return ArchiveLimits(
        max_file_bytes=max_bytes,
        max_unpacked_bytes=DEFAULT_ARCHIVE_LIMITS.max_unpacked_bytes,
        max_members=DEFAULT_ARCHIVE_LIMITS.max_members,
    )


def _invalid(message: str, field: str) -> SourceArchiveError:
    return SourceArchiveError(_INVALID, message, details={"field": field})


def _shown(paths: Collection[str]) -> str:
    listed = sorted(paths)
    shown = ", ".join(repr(path) for path in listed[:_SHOWN_NAMES])
    return shown + (f" and {len(listed) - _SHOWN_NAMES} more" if len(listed) > _SHOWN_NAMES else "")


def _toml_reader() -> Any | None:
    """Return the module that reads TOML, or ``None`` when this interpreter has none."""
    for name in ("tomllib", "tomli"):
        with suppress(ModuleNotFoundError):
            return importlib.import_module(name)
    return None


# --- The rules ------------------------------------------------------------------------------------


def _source_declaration(content: bytes) -> tuple[dict[str, Any], AdapterFileDeclaration]:
    """Read the source of the declaration, which may leave out ``python_tag`` and ``platform``.

    Raises:
        SourceArchiveError: ``adapter-source-invalid``, with the field of the declaration when one
            field breaks a rule.
    """
    document: dict[str, Any] = {}
    loaded: Any = None
    with suppress(ValueError):
        loaded = json.loads(content)
    source: bytes = content
    if isinstance(loaded, dict):
        document = dict(loaded)
        document.setdefault("python_tag", PURE_PYTHON_TAG)
        document.setdefault("platform", PURE_PLATFORM)
        source = json.dumps(document).encode()
    try:
        declaration = parse_declaration(source)
    except AdapterDeclarationError as error:
        field = DECLARATION_FILE_NAME if error.field is None else f"{DECLARATION_FILE_NAME}:{error.field}"
        msg = f"the declaration of the source cannot be used: {error}"
        raise _invalid(msg, field) from None
    return document, declaration


def _require_root_files(files: Mapping[str, bytes]) -> None:
    if LOCK_FILE_NAME not in files:
        msg = f"the project has no {LOCK_FILE_NAME}: the build takes each library at the version and the SHA-256 that "
        msg += f"the lock records; {_LOCK_REMEDY}"
        raise SourceArchiveError(_LOCK_MISSING, msg)
    for name in (PROJECT_FILE_NAME, DECLARATION_FILE_NAME):
        if name not in files:
            msg = f"the source has no {name} at its root"
            raise _invalid(msg, name)


def _package_of(declaration: AdapterFileDeclaration) -> str:
    packages = adapter_packages(declaration)
    if len(packages) != 1:
        msg = f"entry of the declaration names more than one top-level package: {_shown(packages)}"
        raise _invalid(msg, f"{DECLARATION_FILE_NAME}:entry")
    return next(iter(packages))


def _is_startup_file(path: str) -> bool:
    file_name = path.rsplit("/", 1)[-1]
    return file_name.endswith(".pth") or file_name.split(".", 1)[0] in STARTUP_MODULES


def _is_byte_code(path: str) -> bool:
    return path.endswith(BYTE_CODE_SUFFIXES) or BYTE_CODE_DIRECTORY in path.split("/")[:-1]


def _require_members(files: Mapping[str, bytes], declaration: AdapterFileDeclaration, package: str) -> None:
    """Apply the member rules: the root files and the package of the adapter only, no startup file, no byte code.

    The files of a member, below a path that starts with ``../``, are checked with the lock (rule 6).
    """
    files = {path: content for path, content in files.items() if not is_member_path(path)}
    other = [path for path in files if path not in _ROOT_FILES and not path.startswith(f"{package}/")]
    if other:
        msg = (
            f"the source holds a member that is not {', '.join(_ROOT_FILES)} or a file of the package {package!r} "
            f"that entry names: {_shown(other)}"
        )
        raise _invalid(msg, min(other))
    _require_package_rules(files)
    for module in sorted({declaration.entry.adapter.partition(":")[0], declaration.entry.model.partition(":")[0]}):
        path = module.replace(".", "/")
        if f"{path}.py" not in files and f"{path}/__init__.py" not in files:
            msg = f"the module {module!r} that entry of the declaration names is not in the source"
            raise _invalid(msg, f"{DECLARATION_FILE_NAME}:entry")


def _require_package_rules(files: Mapping[str, bytes]) -> None:
    """Refuse a startup file, byte code and compiled code among ``files``."""
    startup = [path for path in files if _is_startup_file(path)]
    if startup:
        msg = f"the source holds a file that Python would run or import by itself: {_shown(startup)}"
        raise _invalid(msg, min(startup))
    byte_code = [path for path in files if _is_byte_code(path)]
    if byte_code:
        msg = f"the source holds Python byte code or a __pycache__ directory: {_shown(byte_code)}"
        raise _invalid(msg, min(byte_code))
    compiled = [path for path in files if path.endswith(COMPILED_SUFFIXES)]
    if compiled:
        msg = (
            "the package of the adapter holds compiled code, and an adapter with compiled code of its own is not "
            f"supported in Sync 3.0: {_shown(compiled)}"
        )
        raise SourceArchiveError(_COMPILED_CODE, msg, details={"field": min(compiled)})


def project_package(root_files: Mapping[str, bytes]) -> str:
    """Return the top-level package that ``entry`` of the declaration names, from the three root files.

    The reader of an adapter source selects, from the tree of a commit, the same files that
    :func:`project_files` selects from a directory: the root files and the files of this package.

    Raises:
        SourceArchiveError: ``adapter-source-lock-missing`` when ``uv.lock`` is missing, or
            ``adapter-source-invalid`` when another root file is missing, the declaration cannot be
            read, or ``entry`` names more than one top-level package.
    """
    _require_root_files(root_files)
    _, declaration = _source_declaration(root_files[DECLARATION_FILE_NAME])
    return _package_of(declaration)


def is_member_path(path: str) -> bool:
    """Return whether ``path``, relative to the project, is below the directory of a member (ADR 0073)."""
    return path.startswith(_MEMBER_PREFIX)


def member_package(declaration: bytes) -> str | None:
    """Return the one top-level package that ``entry`` of the declaration of a member names, or ``None``.

    Only ``entry`` is read: the member is installed as files, and its declaration is no declaration of
    an installed adapter version.
    """
    loaded: Any = None
    with suppress(ValueError):
        loaded = json.loads(declaration)
    entry = loaded.get("entry") if isinstance(loaded, dict) else None
    if not isinstance(entry, dict):
        return None
    texts = [entry.get("adapter"), entry.get("model")]
    if not all(isinstance(text, str) and ":" in text for text in texts):
        return None
    packages = {str(text).partition(":")[0].partition(".")[0] for text in texts}
    package = next(iter(packages))
    return package if len(packages) == 1 and package.isidentifier() else None


def lock_members(root_files: Mapping[str, bytes], provided: Collection[str]) -> tuple[DirectoryMember, ...]:
    """Return the members that the lock of the root files names, for the reader of a repository (ADR 0073).

    The result is empty when ``pyproject.toml`` or the lock cannot be read, or when a path breaks a
    rule of the lock: :func:`check_source` refuses the source then, with the code of the rule.
    """
    try:
        name, _, _ = _project_table(root_files[PROJECT_FILE_NAME])
        return read_lock(root_files[LOCK_FILE_NAME], name).members(provided)
    except (KeyError, LockError, SourceArchiveError):
        return ()


def is_package_file(path: str, package: str) -> bool:
    """Return whether ``path``, relative to the project, is a file of ``package`` that a source holds: no byte code."""
    return path.startswith(f"{package}/") and not _is_byte_code(path)


def _table(document: Any, keys: tuple[str, ...]) -> Any:
    for key in keys:
        document = document.get(key) if isinstance(document, dict) else None
    return document


def _project_table(content: bytes) -> tuple[str, str, tuple[str, ...]]:
    """Return the static name, version and requirements of ``pyproject.toml``.

    Raises:
        SourceArchiveError: ``adapter-source-invalid`` or ``adapter-source-installer-arguments``.
    """
    reader = _toml_reader()
    if reader is None:
        msg = f"reading the {PROJECT_FILE_NAME} of the source needs Python 3.11 or later"
        raise _invalid(msg, PROJECT_FILE_NAME)
    try:
        document: Any = reader.loads(content.decode("utf-8"))
    except ValueError:
        msg = f"the {PROJECT_FILE_NAME} of the source is not TOML text"
        raise _invalid(msg, PROJECT_FILE_NAME) from None
    build_table = _table(document, _BUILD_TABLE)
    if isinstance(build_table, dict) and _INSTALLER_ARGUMENTS_KEY in build_table:
        msg = (
            f"the {PROJECT_FILE_NAME} of the project states {_INSTALLER_ARGUMENTS_KEY} in the table "
            f"[{'.'.join(_BUILD_TABLE)}], which a build does not accept: a project cannot name a package index. "
            "The deployment sets additional indexes for every adapter with "
            "INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS; remove the key"
        )
        raise SourceArchiveError(
            _INSTALLER_ARGUMENTS, msg, details={"field": f"{'.'.join(_BUILD_TABLE)}.{_INSTALLER_ARGUMENTS_KEY}"}
        )
    project = _table(document, ("project",))
    if not isinstance(project, dict):
        msg = f"the {PROJECT_FILE_NAME} of the source has no [project] table"
        raise _invalid(msg, "project")
    dynamic = project.get("dynamic", [])
    for field in _STATIC_FIELDS:
        if isinstance(dynamic, list) and field in dynamic:
            msg = (
                f"the {PROJECT_FILE_NAME} of the source lists {field} in [project] dynamic: only a build backend could "
                f"compute it, and a build runs none; state {field} as a static value"
            )
            raise _invalid(msg, f"project.{field}")
    name = project.get("name")
    version = project.get("version")
    dependencies = project.get("dependencies", [])
    if not isinstance(name, str) or not name:
        msg = f"the {PROJECT_FILE_NAME} of the source states no [project] name"
        raise _invalid(msg, "project.name")
    if not isinstance(version, str) or not version:
        msg = f"the {PROJECT_FILE_NAME} of the source states no [project] version"
        raise _invalid(msg, "project.version")
    if not isinstance(dependencies, list) or not all(isinstance(item, str) for item in dependencies):
        msg = f"the {PROJECT_FILE_NAME} of the source states [project] dependencies that are not a list of texts"
        raise _invalid(msg, "project.dependencies")
    return name, version, tuple(dependencies)


def _checked_lock(
    content: bytes, name: str, version: str, dependencies: tuple[str, ...], provided: Collection[str]
) -> ProjectLock:
    """Read the lock, and refuse one that does not agree with the project or takes a library from a local path."""
    try:
        lock = read_lock(content, name)
        lock.check_agreement(version=version, dependencies=dependencies)
        lock.check_sources(provided)
    except LockError as error:
        details = {"library": error.library} if error.library is not None else None
        raise SourceArchiveError(error.code, str(error), details=details) from None
    return lock


def _member_refusal(member: DirectoryMember, condition: str) -> SourceArchiveError:
    name = member.package.name
    msg = f"the directory {member.path!r} of the library {name!r} {condition}"
    return SourceArchiveError(_LOCAL_PATH, msg, details={"library": name})


def _member_project(files: Mapping[str, bytes], member: DirectoryMember) -> tuple[str, str, tuple[str, ...]]:
    """Return the static name, version and requirements of the ``pyproject.toml`` of a member.

    Raises:
        SourceArchiveError: ``adapter-source-local-path`` when the member has a build step of its own,
            or the code of the rule of ``pyproject.toml`` that it breaks.
    """
    try:
        return _project_table(files[f"{member.path}/{PROJECT_FILE_NAME}"])
    except SourceArchiveError as error:
        field_name = str(error.details.get("field", ""))
        if field_name.startswith("project.") and "dynamic" in str(error):
            condition = (
                f"has a build step of its own: its {PROJECT_FILE_NAME} lists {field_name.removeprefix('project.')} in "
                "[project] dynamic, which only a build backend computes; state it as a static value"
            )
            raise _member_refusal(member, condition) from None
        msg = f"the directory {member.path!r} of the library {member.package.name!r}: {error}"
        raise SourceArchiveError(error.code, msg, details=error.details) from None


def _checked_member(files: Mapping[str, bytes], member: DirectoryMember, lock: ProjectLock) -> MemberProject:
    """Apply rule 6 to one member and return it.

    Raises:
        SourceArchiveError: the first condition of rule 6 that the member fails.
    """
    root = member.path
    if f"{root}/{MEMBER_BUILD_SCRIPT}" in files:
        condition = (
            f"has a build step of its own: it holds {MEMBER_BUILD_SCRIPT}, which only a build runs; Sync installs "
            "the directory as files and runs no build"
        )
        raise _member_refusal(member, condition)
    for name in MEMBER_ROOT_FILE_NAMES:
        if f"{root}/{name}" not in files:
            condition = (
                f"holds no {name}: Sync installs another directory of the repository as the files of the package "
                f"that entry of its {DECLARATION_FILE_NAME} names"
            )
            raise _member_refusal(member, condition)
    package = member_package(files[f"{root}/{DECLARATION_FILE_NAME}"])
    if package is None:
        condition = f"holds a {DECLARATION_FILE_NAME} whose entry names no one top-level package"
        raise _member_refusal(member, condition)
    name, version, dependencies = _member_project(files, member)
    library = member.package.name
    if canonicalize_name(name) != library:
        msg = (
            f"the {LOCK_FILE_NAME} of the project records the directory {root!r} as the library {library!r}, and "
            f"its {PROJECT_FILE_NAME} names {name!r}; {_LOCK_REMEDY}"
        )
        raise SourceArchiveError(_LOCK_UNREADABLE, msg)
    try:
        ProjectLock(project=member.package, packages=lock.packages).check_agreement(
            version=version, dependencies=dependencies
        )
    except LockError as error:
        msg = f"the library {library!r} of the directory {root!r}: {error}"
        raise SourceArchiveError(error.code, msg) from None
    package_files = {
        path.removeprefix(f"{root}/"): content
        for path, content in files.items()
        if path.startswith(f"{root}/{package}/")
    }
    _require_package_rules({f"{root}/{path}": content for path, content in package_files.items()})
    return MemberProject(
        path=root,
        project_name=name,
        project_version=version,
        dependencies=dependencies,
        package=package,
        files=dict(sorted(package_files.items())),
    )


def _checked_members(
    files: Mapping[str, bytes], lock: ProjectLock, provided: Collection[str], package: str
) -> tuple[MemberProject, ...]:
    """Apply rule 6: each member that the project reaches, and no other file below ``../``.

    Raises:
        SourceArchiveError: the first condition of rule 6 that the source fails.
    """
    try:
        listed = lock.members(provided)
    except LockError as error:
        details = {"library": error.library} if error.library is not None else None
        raise SourceArchiveError(error.code, str(error), details=details) from None
    members: list[MemberProject] = []
    owners = {package: "the adapter"}
    expected: set[str] = set()
    for member in listed:
        checked = _checked_member(files, member, lock)
        if checked.package in owners:
            msg = (
                f"the directory {member.path!r} of the library {member.package.name!r} holds the package "
                f"{checked.package!r}, which {owners[checked.package]} holds too"
            )
            raise _invalid(msg, f"{member.path}/{DECLARATION_FILE_NAME}")
        owners[checked.package] = f"the directory {member.path!r}"
        expected.update(f"{member.path}/{name}" for name in MEMBER_ROOT_FILE_NAMES)
        expected.update(f"{member.path}/{path}" for path in checked.files)
        members.append(checked)
    other = [path for path in files if is_member_path(path) and path not in expected]
    if other:
        msg = (
            "the source holds a file outside the adapter directory that is not the pyproject.toml, the declaration "
            f"or a file of the package of a directory that the {LOCK_FILE_NAME} of the project names as a "
            f"dependency, or the lock does not name its directory: {_shown(other)}"
        )
        raise _invalid(msg, min(other))
    return tuple(members)


def check_source(
    files: Mapping[str, bytes],
    *,
    provided: Collection[str],
    reserved: Callable[[str, str], None] | None = None,
) -> AdapterSource:
    """Apply the rules of a source to its files, in the order of the module docstring, and return the source.

    ``files`` maps each path, relative to the root of the project, to its bytes. ``provided`` holds
    the names of the libraries that Sync provides. ``reserved`` refuses a name with the name and the
    version of the declaration: the install from an adapter source
    (``infrahub_sync/service/adapter_source_install.py``) passes ``check_sync_adapter_name`` of
    ``infrahub_sync/service/adapter_checks.py``, which raises its own error.

    Raises:
        SourceArchiveError: the first rule that the source breaks.
    """
    _require_root_files(files)
    document, declaration = _source_declaration(files[DECLARATION_FILE_NAME])
    if reserved is not None:
        reserved(declaration.name, declaration.version)
    package = _package_of(declaration)
    _require_members(files, declaration, package)
    name, version, dependencies = _project_table(files[PROJECT_FILE_NAME])
    lock = _checked_lock(files[LOCK_FILE_NAME], name, version, dependencies, provided)
    members = _checked_members(files, lock, provided, package)
    return AdapterSource(
        files=dict(files),
        declaration_document=document,
        declaration=declaration,
        package=package,
        project_name=name,
        project_version=version,
        dependencies=dependencies,
        lock=lock,
        members=members,
    )


# --- The files of a project directory ------------------------------------------------------------


def _package_files(directory: Path, package: str) -> dict[str, bytes]:
    """Read the regular files of the package, with no byte code and no symbolic link, keyed by their path."""
    root = directory / package
    if root.is_symlink() or not root.is_dir():
        msg = f"the project has no directory {package!r}, the package that entry of the declaration names"
        raise _invalid(msg, package)
    files: dict[str, bytes] = {}
    # ``os.walk`` does not enter a symbolic link to a directory; a link to a file is left out below.
    for current, directories, names in os.walk(root):
        directories[:] = [name for name in directories if name != BYTE_CODE_DIRECTORY]
        for name in names:
            path = Path(current) / name
            relative = path.relative_to(directory).as_posix()
            if path.is_symlink() or not path.is_file() or _is_byte_code(relative):
                continue
            files[relative] = path.read_bytes()
    return dict(sorted(files.items()))


def project_files(directory: Path) -> dict[str, bytes]:
    """Return the files of a project directory that a source archive holds, keyed by their path.

    These are ``pyproject.toml``, ``uv.lock``, ``infrahub-sync-adapter.json`` and the regular files
    of the package that ``entry`` names. Nothing else is read: no virtual environment, no test, no
    byte code and no symbolic link.

    Raises:
        SourceArchiveError: ``adapter-source-lock-missing`` when the project has no ``uv.lock``, or
            ``adapter-source-invalid`` when a root file is missing or cannot be read, or the
            declaration cannot be read.
    """
    files: dict[str, bytes] = {}
    for name in _ROOT_FILES:
        path = directory / name
        if path.is_symlink() or not path.is_file():
            continue
        try:
            files[name] = path.read_bytes()
        except OSError:
            msg = f"the file {name} of the project cannot be read"
            raise _invalid(msg, name) from None
    _require_root_files(files)
    _, declaration = _source_declaration(files[DECLARATION_FILE_NAME])
    package = _package_of(declaration)
    try:
        files.update(_package_files(directory, package))
    except OSError:
        msg = f"a file of the package {package!r} of the project cannot be read"
        raise _invalid(msg, package) from None
    return files
