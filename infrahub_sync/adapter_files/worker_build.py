"""The build process of the one build code: turn a source and its installed libraries into an adapter file.

``dev/specs/031-registered-adapters/contracts/adapter-file.md`` ("The build", "The build process")
states the rules (FR-064, FR-067, FR-067a, FR-067b). :func:`build_adapter_file` is the side of the
caller: it writes the request into the directory of the build and starts the build process, a new
Python process that runs :func:`main` of this module. The build process:

1. reads the files of the source as data and applies the rules of a source again
   (:func:`infrahub_sync.adapter_files.source_archive.check_source`): a ``dynamic`` version or
   dependency list is refused (``adapter-source-invalid``), and so is compiled code in the package of
   the adapter (``adapter-source-compiled-code``: not supported in Sync 3.0);
2. copies the libraries that the download step installed, without what the installer adds: the
   ``INSTALLER``, ``REQUESTED``, ``direct_url.json`` and ``uv_*.json`` files, the ``.lock`` file, the
   console scripts in ``bin/``, every ``.pth`` file and all byte code. Each ``RECORD`` is written
   again for the files that stay. A ``.pth`` file runs only from a site directory, and a worker puts
   the directory of an adapter file on the import path, never among its site directories, so the
   file loses nothing that a run reads;
3. copies the files of the package of the adapter from the source, and writes its ``*.dist-info``:
   ``METADATA`` with the name, the version and the requirements of ``pyproject.toml``, ``WHEEL`` with
   ``py3-none-any`` and ``RECORD``;
4. writes the declaration with the tag and the platform that the carried libraries give, and the
   archive with sorted members, one timestamp and one file mode, so the same input gives the same
   bytes.

The boundary of the build process (FR-067a, research R25) holds by construction, not by the
operating system: the process starts with an empty environment and ``python -I -B`` (no setting, no
credential, no user site directory, no byte code written), in a new empty working directory and a
process group of its own that the time limit ends; it receives no address and no credential; and it
replaces the creation of a socket with a refusal before it reads anything. It imports nothing from
the project and runs no build backend, no ``.pth`` file and no console script: no code of the project
runs during a build (FR-064, SC-012). Limiting the network of the computer is the job of the operator
(FR-080).

The process writes ``result.json`` and the adapter file, or ``refusal.json`` with the code of a rule,
into the directory of the request. Its output is never shown: an unexpected error leaves the class of
the error only.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import socket
import stat
import sys
import zipfile
from dataclasses import dataclass
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, NoReturn

from packaging.utils import canonicalize_name

from infrahub_sync.adapter_files.archive import (
    DEFAULT_ARCHIVE_LIMITS,
    DIST_INFO_SUFFIX,
    AdapterFileError,
    ArchiveLimits,
    read_archive,
)
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME, AdapterDeclarationError, parse_declaration
from infrahub_sync.adapter_files.libraries import (
    BYTE_CODE_DIRECTORY,
    BYTE_CODE_SUFFIXES,
    PURE_PLATFORM,
    PURE_PYTHON_TAG,
    Target,
    derived_tags,
)
from infrahub_sync.adapter_files.process_group import (
    ProgramNotStartedError,
    TimeLimitPassedError,
    run_in_process_group,
)
from infrahub_sync.adapter_files.source_archive import SourceArchiveError, check_source

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from infrahub_sync.adapter_files.process_group import Deadline
    from infrahub_sync.adapter_files.source_archive import AdapterSource

__all__ = ["BuildProcessError", "BuiltFile", "archive_bytes", "build_adapter_file", "main"]

BuildErrorCode = Literal[
    "adapter-source-invalid",
    "adapter-source-lock-missing",
    "adapter-source-lock-unreadable",
    "adapter-source-local-path",
    "adapter-source-installer-arguments",
    "adapter-source-compiled-code",
    "adapter-build-timeout",
    "adapter-build-failed",
]

_TIMEOUT: Final = "adapter-build-timeout"
_INVALID: Final = "adapter-source-invalid"
_FAILED: Final = "adapter-build-failed"
_REQUEST: Final = "request.json"
_RESULT: Final = "result.json"
_REFUSAL: Final = "refusal.json"
_OUTPUT: Final = "adapter.zip"
_REFUSED_EXIT: Final = 3
_INSTALLER_FILES: Final = frozenset({"INSTALLER", "REQUESTED", "direct_url.json"})
_SCRIPTS_DIRECTORY: Final = "bin"
_FIXED_TIMESTAMP: Final = (1980, 1, 1, 0, 0, 0)
_MEMBER_MODE: Final = (stat.S_IFREG | 0o644) << 16
_UNIX: Final = 3
_COMPRESSION_LEVEL: Final = 9
_GENERATOR: Final = "infrahub-sync"


class BuildProcessError(Exception):
    """The build process made no adapter file.

    ``code`` is a cause of a build job (contracts/http-api.md, "Build job causes"): the code of a rule
    of the source, ``adapter-build-timeout``, or ``adapter-build-failed`` for another error, whose
    message names the class of the error only. ``details`` holds what the rule names (``field``,
    ``library``).
    """

    def __init__(self, code: BuildErrorCode, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code: BuildErrorCode = code
        self.details: dict[str, Any] = dict(details or {})


@dataclass(frozen=True)
class BuiltFile:
    """The adapter file that a build made: its bytes, its checksum and what its declaration states."""

    content: bytes
    sha256: str
    name: str
    version: str
    python_tag: str
    platform: str


# --- The side of the caller ------------------------------------------------------------------------


def _write_files(root: Path, files: Mapping[str, bytes]) -> None:
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def build_adapter_file(  # pylint: disable=too-many-arguments
    source: AdapterSource,
    libraries: Path,
    *,
    target: Target,
    provided: Collection[str],
    work: Path,
    deadline: Deadline,
    limits: ArchiveLimits = DEFAULT_ARCHIVE_LIMITS,
    python: str | None = None,
) -> BuiltFile:
    """Run the build process for ``source`` and the libraries that the download step installed.

    ``libraries`` is the directory of the download step. ``target`` is the target of the build and
    ``provided`` the names of the libraries that Sync provides. ``work`` is a new, empty directory
    of the build, which the caller removes. ``python`` is the interpreter of the build process (this
    interpreter by default); it must have Sync installed.

    Raises:
        BuildProcessError: the source breaks a rule, the time limit passed, or the build failed.
    """
    request_directory = work / "request"
    source_directory = request_directory / "source"
    cwd = work / "cwd"
    for directory in (source_directory, cwd):
        directory.mkdir(parents=True)
    _write_files(source_directory, source.files)
    request = {
        "source": str(source_directory),
        "libraries": str(libraries),
        "provided": sorted(provided),
        "target": {
            "python_version": target.python_version,
            "python_tag": target.python_tag,
            "glibc_version": target.glibc_version,
            "machine": target.machine,
        },
        "limits": {
            "max_file_bytes": limits.max_file_bytes,
            "max_unpacked_bytes": limits.max_unpacked_bytes,
            "max_members": limits.max_members,
        },
    }
    (request_directory / _REQUEST).write_text(json.dumps(request), encoding="utf-8")
    arguments = [python or sys.executable, "-I", "-B", "-m", __name__, str(request_directory / _REQUEST)]
    try:
        finished = run_in_process_group(arguments, env={}, cwd=cwd, deadline=deadline)
    except TimeLimitPassedError:
        msg = "the build passed its time limit while it wrote the adapter file; every process was ended"
        raise BuildProcessError(_TIMEOUT, msg) from None
    except ProgramNotStartedError as error:
        raise BuildProcessError(_FAILED, str(error)) from None
    if finished.returncode == _REFUSED_EXIT and (request_directory / _REFUSAL).is_file():
        refusal = json.loads((request_directory / _REFUSAL).read_text(encoding="utf-8"))
        raise BuildProcessError(refusal["code"], refusal["message"], details=refusal.get("details"))
    if finished.returncode != 0 or not (request_directory / _RESULT).is_file():
        lines = [line for line in finished.stderr.splitlines() if line.strip()]
        error_class = lines[-1].split(":", 1)[0] if lines else f"exit code {finished.returncode}"
        msg = f"the build process failed ({error_class})"
        raise BuildProcessError(_FAILED, msg)
    result = json.loads((request_directory / _RESULT).read_text(encoding="utf-8"))
    content = (request_directory / _OUTPUT).read_bytes()
    return BuiltFile(
        content=content,
        sha256=hashlib.sha256(content).hexdigest(),
        name=result["name"],
        version=result["version"],
        python_tag=result["python_tag"],
        platform=result["platform"],
    )


# --- The build process -----------------------------------------------------------------------------


def _refuse_sockets() -> None:
    """Make every creation of a socket in this process fail, before anything is read."""

    def refused(*_arguments: object, **_keywords: object) -> NoReturn:
        msg = "the build process has no network"
        raise OSError(msg)

    class _RefusedSocket(socket.socket):
        def __init__(self, *_arguments: object, **_keywords: object) -> None:  # pylint: disable=super-init-not-called
            refused()

    # Replaced on purpose, in the build process only.
    socket.socket = _RefusedSocket  # ty: ignore[invalid-assignment]
    socket.create_connection = refused  # ty: ignore[invalid-assignment]
    socket.getaddrinfo = refused  # ty: ignore[invalid-assignment]


def _record_line(path: str, content: bytes) -> tuple[str, str, str]:
    digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
    return (path, f"sha256={digest}", str(len(content)))


def _record_text(lines: Sequence[tuple[str, str, str]]) -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(sorted(lines))
    return buffer.getvalue().encode()


def _zip_bytes(members: Mapping[str, bytes]) -> bytes:
    """Write a zip archive that depends on the names and the bytes of the members only."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(members):
            entry = zipfile.ZipInfo(name, date_time=_FIXED_TIMESTAMP)
            entry.create_system = _UNIX
            entry.external_attr = _MEMBER_MODE
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, members[name], compresslevel=_COMPRESSION_LEVEL)
    return buffer.getvalue()


def archive_bytes(members: Mapping[str, bytes]) -> bytes:
    """Return the archive of ``members`` as the build process writes it: sorted, one timestamp, one mode.

    The image build uses it to write a file again with another version in its declaration
    (:func:`infrahub_sync.adapter_files.build.replace_version`).
    """
    return _zip_bytes(members)


def _regular_files(root: Path) -> dict[str, bytes]:
    """Return the regular files below ``root``, by their path with ``/``; a symbolic link is left out."""
    files: dict[str, bytes] = {}
    for current, directories, names in os.walk(root):
        directories.sort()
        for name in sorted(names):
            path = Path(current) / name
            if path.is_symlink() or not path.is_file():
                continue
            files[path.relative_to(root).as_posix()] = path.read_bytes()
    return files


def _installer_leftover(path: str) -> bool:
    """Whether a path of the installed libraries is something the installer added, or never runs from a file."""
    parts = path.split("/")
    name = parts[-1]
    if path == ".lock" or parts[0] == _SCRIPTS_DIRECTORY or name.endswith(".pth"):
        return True
    if BYTE_CODE_DIRECTORY in parts[:-1] or name.endswith(BYTE_CODE_SUFFIXES):
        return True
    in_metadata = len(parts) == 2 and parts[0].endswith(DIST_INFO_SUFFIX)
    return in_metadata and (name in _INSTALLER_FILES or (name.startswith("uv_") and name.endswith(".json")))


def _library_members(libraries: Path) -> dict[str, bytes]:
    """Copy the installed libraries without the leftovers of the installer, and write each ``RECORD`` again."""
    installed = _regular_files(libraries)
    if "bin/__init__.py" in installed:
        # A package named `bin` is a library, not the console scripts of the installer.
        members = {path: content for path, content in installed.items() if not path.endswith(".pth")}
    else:
        members = {path: content for path, content in installed.items() if not _installer_leftover(path)}
    for directory in sorted(
        {path.split("/", 1)[0] for path in members if path.split("/", 1)[0].endswith(DIST_INFO_SUFFIX)}
    ):
        record = f"{directory}/RECORD"
        if record not in members:
            continue
        listed = [row[0] for row in csv.reader(members[record].decode("utf-8").splitlines()) if row]
        paths = {path for path in listed if path in members and path != record}
        paths.update(path for path in members if path.startswith(f"{directory}/") and path != record)
        lines = [_record_line(path, members[path]) for path in paths]
        lines.append((record, "", ""))
        members[record] = _record_text(lines)
    return members


def _adapter_members(source: AdapterSource) -> dict[str, bytes]:
    """Return the files of the package of the adapter and its ``*.dist-info``."""
    package = {path: content for path, content in source.files.items() if path.startswith(f"{source.package}/")}
    distribution = canonicalize_name(source.project_name).replace("-", "_")
    directory = f"{distribution}-{source.project_version}{DIST_INFO_SUFFIX}"
    metadata = f"Metadata-Version: 2.1\nName: {source.project_name}\nVersion: {source.project_version}\n"
    metadata += "".join(f"Requires-Dist: {requirement}\n" for requirement in source.dependencies)
    wheel = f"Wheel-Version: 1.0\nGenerator: {_GENERATOR}\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    info = {f"{directory}/METADATA": metadata.encode(), f"{directory}/WHEEL": wheel.encode()}
    record = f"{directory}/RECORD"
    lines = list(starmap(_record_line, {**package, **info}.items()))
    lines.append((record, "", ""))
    return {**package, **info, record: _record_text(lines)}


def _declaration_bytes(document: Mapping[str, Any], python_tag: str, platform: str) -> bytes:
    written = {**document, "python_tag": python_tag, "platform": platform}
    return (json.dumps(written, indent=2, ensure_ascii=False) + "\n").encode()


def _write_archive(
    members: dict[str, bytes], document: Mapping[str, Any], target: Target, limits: ArchiveLimits
) -> bytes:
    """Write the declaration with the derived tag and platform, and return the archive."""
    members[DECLARATION_FILE_NAME] = _declaration_bytes(document, PURE_PYTHON_TAG, PURE_PLATFORM)
    derived = derived_tags(read_archive(_zip_bytes(members), limits), target)
    if derived is not None:
        members[DECLARATION_FILE_NAME] = _declaration_bytes(document, *derived)
    return _zip_bytes(members)


def _build(request: Mapping[str, Any]) -> tuple[bytes, dict[str, str]]:
    """Make the adapter file of one request. Return its bytes and what its declaration states.

    Raises:
        SourceArchiveError: the source breaks a rule.
        BuildProcessError: a carried library installs a file of the package of the adapter.
    """
    source = check_source(_regular_files(Path(request["source"])), provided=request["provided"])
    target = Target(**request["target"])
    limits = ArchiveLimits(**request["limits"])
    libraries = _library_members(Path(request["libraries"]))
    adapter = _adapter_members(source)
    shared = sorted(
        {path for path in adapter if path in libraries}
        | {path for path in libraries if path.startswith(f"{source.package}/")}
    )
    if shared:
        msg = (
            f"a carried library installs files of the package {source.package!r} of the adapter, or its "
            f"*.dist-info: {', '.join(repr(path) for path in shared[:5])}"
        )
        raise BuildProcessError(_INVALID, msg, details={"field": shared[0]})
    content = _write_archive({**libraries, **adapter}, source.declaration_document, target, limits)
    declaration = parse_declaration(read_archive(content, limits).declaration)
    stated = {
        "name": declaration.name,
        "version": declaration.version,
        "python_tag": declaration.python_tag,
        "platform": declaration.platform,
    }
    return content, stated


def main(argv: Sequence[str] | None = None) -> int:
    """Run the build process for the request file that the first argument names, and return its exit code."""
    _refuse_sockets()
    arguments = list(sys.argv[1:] if argv is None else argv)
    request_file = Path(arguments[0])
    directory = request_file.parent
    request = json.loads(request_file.read_text(encoding="utf-8"))
    try:
        content, stated = _build(request)
    except (SourceArchiveError, BuildProcessError) as error:
        refusal = {"code": error.code, "message": str(error), "details": error.details}
        (directory / _REFUSAL).write_text(json.dumps(refusal), encoding="utf-8")
        return _REFUSED_EXIT
    except (AdapterFileError, AdapterDeclarationError) as error:
        sys.stderr.write(f"{type(error).__name__}\n")
        return 1
    (directory / _OUTPUT).write_bytes(content)
    (directory / _RESULT).write_text(json.dumps(stated), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
