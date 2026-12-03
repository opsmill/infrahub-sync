"""The source archive of an adapter project: its rules, the refusals at send, and the packing of a directory.

``dev/specs/031-registered-adapters/contracts/adapter-file.md`` ("The source archive") states the rules.
``infrahub-sync adapters install DIRECTORY`` packs a project with :func:`pack_project` and sends the
archive (FR-060). The Sync API reads it with :func:`read_source_archive` before it stores anything, and
refuses it with the code of the first rule that it breaks. The files of an adapter source, read from
the tree of a commit, and the directory that ``adapters build`` reads pass :func:`check_source`, the
same rules without the archive.

The rules, in the order in which they are applied:

1. The archive rules of an adapter file and the limits: a source archive is at most 16 MiB
   (``INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES``) and at most the unpacked limits of an adapter file
   (``adapter-source-too-large``); any other break is ``adapter-source-invalid``.
2. The root holds ``uv.lock`` (``adapter-source-lock-missing``), ``pyproject.toml`` and
   ``infrahub-sync-adapter.json`` (``adapter-source-invalid``).
3. The declaration can be read (``adapter-source-invalid``), then its name is not reserved
   (``adapter-name-reserved``, through the ``reserved`` callable of the caller, FR-020).
4. The root holds the three files and one directory, the top-level package that ``entry`` names, and
   nothing else; no byte code, ``.pth``, ``sitecustomize.py`` or ``usercustomize.py``
   (``adapter-source-invalid``). The package holds no compiled code (``adapter-source-compiled-code``,
   FR-067).
5. ``pyproject.toml`` states ``[project] name``, ``version`` and ``dependencies`` as static values
   (``adapter-source-invalid``), and no ``installer-arguments`` in
   ``[tool.infrahub-sync.adapter-build]`` (``adapter-source-installer-arguments``, FR-066). Every other
   table, ``[build-system]`` and ``[tool.uv]`` among them, is not read.
6. ``uv.lock`` can be read and agrees with ``pyproject.toml`` (``adapter-source-lock-unreadable``), and
   takes no library that the file may carry from a local path, a Git repository or an address
   (``adapter-source-local-path``, FR-075). ``infrahub-sync`` and the provided libraries are not
   carried, so their source is not read.

Nothing here imports or runs code of the project: the files are read as data.
"""

from __future__ import annotations

import importlib
import io
import json
import os
import stat
import zipfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

from infrahub_sync.adapter_files.archive import (
    DEFAULT_ARCHIVE_LIMITS,
    AdapterFileError,
    ArchiveLimits,
    read_members,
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
from infrahub_sync.adapter_files.lock import LOCK_FILE_NAME, LockError, read_lock

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration
    from infrahub_sync.adapter_files.lock import ProjectLock

__all__ = [
    "PROJECT_FILE_NAME",
    "ROOT_FILE_NAMES",
    "SOURCE_ARCHIVE_MAX_BYTES",
    "AdapterSource",
    "SourceArchiveError",
    "check_source",
    "is_package_file",
    "pack_project",
    "project_files",
    "project_package",
    "read_source_archive",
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
# A fixed time and mode for each member, so that the same files give the same archive and the same
# SHA-256, which is the object key of a source archive.
_FIXED_TIMESTAMP: Final = (1980, 1, 1, 0, 0, 0)
_MEMBER_MODE: Final = (stat.S_IFREG | 0o644) << 16
_UNIX: Final = 3
_COMPRESSION_LEVEL: Final = 9


class SourceArchiveError(ValueError):
    """A source breaks a rule of "The source archive" (contracts/adapter-file.md).

    ``code`` is the code of the refusal (contracts/http-api.md, ``POST /api/adapters/install/source``
    and "Build job causes"). ``details`` holds what a client shows without the message: ``field`` (the
    member or the rule) for ``adapter-source-invalid``, ``limit`` and ``maximum`` for
    ``adapter-source-too-large``, ``library`` for ``adapter-source-local-path``. A message holds the
    names and paths that the source states, and no other content of a file.
    """

    def __init__(self, code: SourceErrorCode, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code: SourceErrorCode = code
        self.details: dict[str, Any] = dict(details or {})


@dataclass(frozen=True)
class AdapterSource:  # pylint: disable=too-many-instance-attributes
    """A source that passed the rules: its files, its declaration, its project and its lock.

    ``files`` maps the path of each file, relative to the root of the project, to its bytes.
    ``declaration_document`` is the source of the declaration with ``python_tag`` and ``platform``
    set to the values of a file with no compiled library when the source leaves them out; the build
    writes the values that the carried libraries give. ``package`` is the top-level package that
    ``entry`` names.
    """

    files: Mapping[str, bytes]
    declaration_document: Mapping[str, Any]
    declaration: AdapterFileDeclaration
    package: str
    project_name: str
    project_version: str
    dependencies: tuple[str, ...]
    lock: ProjectLock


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
    """Apply the member rules: the root files and the package of the adapter only, no startup file, no byte code."""
    other = [path for path in files if path not in _ROOT_FILES and not path.startswith(f"{package}/")]
    if other:
        msg = (
            f"the source holds a member that is not {', '.join(_ROOT_FILES)} or a file of the package {package!r} "
            f"that entry names: {_shown(other)}"
        )
        raise _invalid(msg, min(other))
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
    for module in sorted({declaration.entry.adapter.partition(":")[0], declaration.entry.model.partition(":")[0]}):
        path = module.replace(".", "/")
        if f"{path}.py" not in files and f"{path}/__init__.py" not in files:
            msg = f"the module {module!r} that entry of the declaration names is not in the source"
            raise _invalid(msg, f"{DECLARATION_FILE_NAME}:entry")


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
            "The deployment sets additional indexes on the build worker with "
            "INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS; remove the key"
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


def check_source(
    files: Mapping[str, bytes],
    *,
    provided: Collection[str],
    reserved: Callable[[str, str], None] | None = None,
) -> AdapterSource:
    """Apply the rules of a source to its files, in the order of the module docstring, and return the source.

    ``files`` maps each path, relative to the root of the project, to its bytes. ``provided`` holds
    the names of the libraries that Sync provides. ``reserved`` refuses a reserved name with the
    name and the version of the declaration: the Sync API and the build job pass
    ``check_reserved_name`` of ``infrahub_sync/service/adapter_checks.py`` (FR-020), which raises
    its own error; ``adapters build`` passes none.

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
    return AdapterSource(
        files=dict(files),
        declaration_document=document,
        declaration=declaration,
        package=package,
        project_name=name,
        project_version=version,
        dependencies=dependencies,
        lock=lock,
    )


def read_source_archive(
    data: bytes,
    *,
    limits: ArchiveLimits,
    provided: Collection[str],
    reserved: Callable[[str, str], None] | None = None,
) -> AdapterSource:
    """Check a source archive with the archive rules and the rules of a source, and return the source.

    ``limits`` are the limits of :func:`source_archive_limits`. The other arguments are those of
    :func:`check_source`.

    Raises:
        SourceArchiveError: the first rule that the archive breaks.
    """
    try:
        files = read_members(data, limits)
    except AdapterFileError as error:
        message = str(error).replace("adapter file", "source archive")
        if error.limit is not None:
            maximum = {
                "file-bytes": limits.max_file_bytes,
                "unpacked-bytes": limits.max_unpacked_bytes,
                "members": limits.max_members,
            }[error.limit]
            raise SourceArchiveError(_TOO_LARGE, message, details={"limit": error.limit, "maximum": maximum}) from None
        raise _invalid(message, "archive") from None
    return check_source(files, provided=provided, reserved=reserved)


# --- The packing of a project directory -----------------------------------------------------------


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
    byte code and no symbolic link (contracts/cli.md, ``adapters install``).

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


def _zip_bytes(files: Mapping[str, bytes]) -> bytes:
    """Write a zip archive that depends on the paths and the bytes of the files only."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(files):
            entry = zipfile.ZipInfo(name, date_time=_FIXED_TIMESTAMP)
            entry.create_system = _UNIX
            entry.external_attr = _MEMBER_MODE
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, files[name], compresslevel=_COMPRESSION_LEVEL)
    return buffer.getvalue()


def pack_project(directory: Path) -> bytes:
    """Pack a project directory into a source archive, for ``infrahub-sync adapters install DIRECTORY``.

    The members are sorted, with one timestamp and one file mode, so that the same files give the
    same bytes. The Sync API applies the rules; the command refuses only a project with no
    ``uv.lock`` before it sends anything (FR-060).

    Raises:
        SourceArchiveError: the errors of :func:`project_files`.
    """
    return _zip_bytes(project_files(directory))
