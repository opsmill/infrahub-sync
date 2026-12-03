"""The one build code of an adapter file, and its callers outside the worker (spec 031, FR-045, FR-081).

``dev/specs/031-registered-adapters/contracts/adapter-file.md`` ("The build") states the rules, and
``contracts/cli.md`` the command ``infrahub-sync adapters build``. One build code turns a source into
an adapter file without running code of the project (decision D, fourth session of 2026-11-30):

1. the rules of a source (:func:`infrahub_sync.adapter_files.source_archive.check_source`): the three
   root files and the package that ``entry`` names, static ``[project]`` values, a lock that agrees
   with the project and takes every carried library from a package index, no compiled code in the
   package of the adapter, and no ``installer-arguments``;
2. the walk of ``uv.lock`` for the target (:meth:`infrahub_sync.adapter_files.lock.ProjectLock.libraries`);
3. the download step (:func:`infrahub_sync.adapter_files.worker_download.download_libraries`): ``uv``
   installs the locked wheels, each checked against the SHA-256 of the lock, from the main index and
   the additional indexes that the caller names;
4. the build process (:func:`infrahub_sync.adapter_files.worker_build.build_adapter_file`): a new
   Python process with an empty environment and no network copies the libraries and the package of
   the adapter into the archive.

:func:`build_source` runs steps 2 to 4. Its callers are the build job of a worker
(``infrahub_sync/service/adapter_build_flow.py``), which reads the source from the object store or
from Git and takes its indexes from its build network settings, and :func:`build_adapter_file`, which
reads the source from a project directory and takes its indexes from its caller. The callers of
:func:`build_adapter_file` are ``infrahub-sync adapters build``, the stage ``adapter-files`` of the
image build and ``invoke adapters.build-all`` (both through :mod:`infrahub_sync.adapter_files.image`),
CI, and the parity tests of the adapter projects.

Nothing here imports the adapter: there is no load check (FR-046). The first import of the adapter
happens in a run, through the loading checks; the project tests in CI import it too. The path
through ``uv export``, ``uv build`` and the build backend of the project, its load check, the
acceptance of ``installer-arguments`` and the option ``local-projects`` are removed (T148, T174).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform as host_platform
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, AdapterFileError, read_archive
from infrahub_sync.adapter_files.build_network import index_address_refusal, proxy_environment
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME, AdapterDeclarationError, parse_declaration
from infrahub_sync.adapter_files.libraries import (
    LibraryFinding,
    Target,
    check_libraries,
    check_sync_versions,
    packaged_provided_libraries,
    target_of,
)
from infrahub_sync.adapter_files.lock import LockError
from infrahub_sync.adapter_files.process_group import Deadline
from infrahub_sync.adapter_files.source_archive import SourceArchiveError, check_source, project_files
from infrahub_sync.adapter_files.worker_build import BuildProcessError, archive_bytes
from infrahub_sync.adapter_files.worker_build import build_adapter_file as run_build_process
from infrahub_sync.adapter_files.worker_download import (
    DownloadError,
    PackageIndex,
    PackageIndexSetting,
    download_libraries,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from infrahub_sync.adapter_files.archive import ArchiveLimits
    from infrahub_sync.adapter_files.libraries import ProvidedLibraries
    from infrahub_sync.adapter_files.source_archive import AdapterSource
    from infrahub_sync.adapter_files.worker_build import BuiltFile

__all__ = [
    "ADAPTER_FILE_SUFFIX",
    "DEFAULT_TIME_LIMIT_SECONDS",
    "PLATFORMS",
    "PUBLIC_PACKAGE_INDEX",
    "AdapterBuildError",
    "BuiltAdapterFile",
    "build_adapter_file",
    "build_source",
    "replace_version",
]

ADAPTER_FILE_SUFFIX: Final = ".adapter.zip"
PLATFORMS: Final = ("linux_x86_64", "linux_aarch64")
PUBLIC_PACKAGE_INDEX: Final = "https://pypi.org/simple/"
"""The main index of a caller that names none: the public Python Package Index (FR-068)."""
DEFAULT_TIME_LIMIT_SECONDS: Final = 600
"""The time limit of one build outside a worker: the default of ``INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS``."""
_CPYTHON_TAG = re.compile(r"^cp3(\d{1,2})$")
_CERTIFICATES_VARIABLE: Final = "SSL_CERT_FILE"


class AdapterBuildError(Exception):
    """The build made no adapter file.

    ``code`` is a cause of a build job (contracts/http-api.md, "Build job causes") or a code of
    ``contracts/adapter-file.md``, or ``None`` when an option or the computer is the cause.
    ``findings`` holds each cause when the checks on the file found several. ``detail`` holds the
    output of ``uv`` when the download step failed, without a value of an index.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        findings: Sequence[LibraryFinding] = (),
        detail: str = "",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.findings: tuple[LibraryFinding, ...] = tuple(findings)
        self.detail = detail

    def lines(self) -> tuple[str, ...]:
        """Return the lines that the command prints: one for each cause, then the output of ``uv``."""
        if self.findings:
            causes = [f"{finding.code}: {finding.message}" for finding in self.findings]
        else:
            causes = [f"{self.code}: {self}" if self.code else str(self)]
        return (*causes, *([self.detail] if self.detail else []))


@dataclass(frozen=True)
class BuiltAdapterFile:
    """The adapter file that a build wrote: its path, its checksum and what its declaration states."""

    path: Path
    sha256: str
    name: str
    version: str
    python_tag: str
    platform: str


# --- The target and the indexes of a caller ------------------------------------------------------


def build_target(provided: ProvidedLibraries, platform: str | None = None, python_tag: str | None = None) -> Target:
    """Return the target of a build: the processor type of ``platform`` and the Python of ``python_tag``.

    ``platform`` is ``linux_x86_64`` or ``linux_aarch64``; the default is the processor type of this
    computer. ``python_tag`` is a CPython tag such as ``cp313``; the default is the tag of the Sync
    image. The download step installs the wheels for this target, so a build on macOS or on another
    processor type makes the file of the Sync image (FR-045).

    Raises:
        AdapterBuildError: an option names no target that an adapter file can be built for.
    """
    if platform is None:
        try:
            target = target_of(provided, host_platform.machine())
        except ValueError:
            msg = (
                "the processor type of this computer is not one that the Sync image is published for; "
                f"state --platform with one of {', '.join(PLATFORMS)}"
            )
            raise AdapterBuildError(msg) from None
    elif platform in PLATFORMS:
        target = target_of(provided, platform.removeprefix("linux_"))
    else:
        msg = f"--platform must be one of {', '.join(PLATFORMS)}"
        raise AdapterBuildError(msg)
    if python_tag is None or python_tag == target.python_tag:
        return target
    match = _CPYTHON_TAG.fullmatch(python_tag)
    if match is None:
        msg = f"--python-tag must be a CPython tag such as {provided.python_tag}"
        raise AdapterBuildError(msg)
    return Target(
        python_version=f"3.{match[1]}",
        python_tag=python_tag,
        glibc_version=target.glibc_version,
        machine=target.machine,
    )


def _checked_index(address: str, option: str) -> PackageIndex:
    """Return the index of an address that a caller names: ``https://`` with a host, no user and no password.

    Raises:
        AdapterBuildError: the address is refused; the message does not quote it.
    """
    refusal = index_address_refusal(address)
    if refusal is not None:
        msg = f"{option} {refusal}"
        raise AdapterBuildError(msg)
    return PackageIndex(address)


def caller_index_setting(
    index: str = PUBLIC_PACKAGE_INDEX, additional_indexes: Sequence[str] = ()
) -> PackageIndexSetting:
    """Return the indexes that a caller other than the worker names (FR-081): a main index and the additional ones.

    These indexes have no user name and no password; a build worker takes indexes with values from
    its build network settings instead.

    Raises:
        AdapterBuildError: an address is refused.
    """
    return PackageIndexSetting(
        _checked_index(index, "--index"),
        tuple(_checked_index(address, "--additional-index") for address in additional_indexes),
    )


# --- The one build code --------------------------------------------------------------------------


def build_source(  # pylint: disable=too-many-arguments
    source: AdapterSource,
    *,
    target: Target,
    provided: Collection[str],
    setting: PackageIndexSetting,
    work: Path,
    deadline: Deadline,
    limits: ArchiveLimits = DEFAULT_ARCHIVE_LIMITS,
    ca_bundle: Path | None = None,
    uv: str | None = None,
    python: str | None = None,
    proxy: Mapping[str, str] | None = None,
) -> BuiltFile:
    """Run the walk of the lock, the download step and the build process for a source that passed the rules.

    ``work`` is a new, empty directory that the caller removes. ``setting`` names the indexes of the
    download step, ``ca_bundle`` the certificates that ``uv`` trusts, ``uv`` the program and
    ``python`` the interpreter of the build process, which must have Sync installed. ``proxy`` holds
    the proxy variables of the caller, which the download step passes to ``uv`` (FR-073a); the build
    process gets none.

    Raises:
        LockError: the lock names no version of a library for the target.
        DownloadError: the download step failed (``adapter-library-*``, ``adapter-package-index-unavailable``,
            ``adapter-build-timeout``, ``adapter-build-failed``).
        BuildProcessError: the build process refused the source, passed the time limit or failed.
    """
    packages = source.lock.libraries(provided, target)
    download = work / "download"
    download.mkdir(parents=True)
    libraries = download_libraries(
        packages,
        target=target,
        setting=setting,
        directory=download,
        deadline=deadline,
        ca_bundle=ca_bundle,
        uv=uv,
        python=python,
        proxy=proxy,
    )
    return run_build_process(
        source,
        libraries,
        target=target,
        provided=provided,
        work=work / "build",
        deadline=deadline,
        limits=limits,
        python=python,
    )


# --- The caller that reads a project directory ---------------------------------------------------


def _checked_file(content: bytes, provided: ProvidedLibraries, target: Target) -> None:
    """Apply the checks of an install that need no Sync API to a built file (contracts/adapter-file.md).

    Raises:
        AdapterBuildError: with the code of each check that the file fails.
    """
    try:
        view = read_archive(content, DEFAULT_ARCHIVE_LIMITS)
        declaration = parse_declaration(view.declaration)
    except AdapterFileError as error:
        raise AdapterBuildError(str(error), code=error.code) from None
    except AdapterDeclarationError as error:
        raise AdapterBuildError(str(error), code=error.code) from None
    findings = (
        *check_sync_versions(declaration, provided.sync_version),
        *check_libraries(view, declaration, provided, target),
    )
    if findings:
        raise AdapterBuildError(findings[0].message, code=findings[0].code, findings=findings)


def _write_file(content: bytes, path: Path) -> None:
    """Write the adapter file. ``path`` holds the whole file or is left as it was."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    try:
        partial.write_bytes(content)
        partial.replace(path)
    except OSError as error:
        partial.unlink(missing_ok=True)
        msg = f"the adapter file cannot be written: {error.strerror or type(error).__name__}"
        raise AdapterBuildError(msg) from None


def _file_name(name: str, version: str, python_tag: str, platform: str) -> str:
    return f"{name}-{version}-{python_tag}-{platform}{ADAPTER_FILE_SUFFIX}"


def _environment_certificates() -> Path | None:
    """Return the file of certificates that ``SSL_CERT_FILE`` names in the environment of the caller, if any."""
    value = os.environ.get(_CERTIFICATES_VARIABLE)
    return Path(value) if value else None


def build_adapter_file(  # pylint: disable=too-many-arguments,too-many-locals
    project: Path,
    output: Path,
    *,
    platform: str | None = None,
    python_tag: str | None = None,
    index: str = PUBLIC_PACKAGE_INDEX,
    additional_indexes: Sequence[str] = (),
    provided: ProvidedLibraries | None = None,
    ca_bundle: Path | None = None,
    uv: str | None = None,
    python: str | None = None,
    time_limit_seconds: float = DEFAULT_TIME_LIMIT_SECONDS,
    proxy: Mapping[str, str] | None = None,
) -> BuiltAdapterFile:
    """Build the adapter file of the project directory ``project`` with the one build code, and write it into ``output``.

    The directory is read with the rules of the source archive (:func:`project_files`): the three
    root files and the package that ``entry`` names; nothing else is read and nothing of the project
    runs. ``platform`` and ``python_tag`` name the target (:func:`build_target`). ``index`` is the
    main index of the download step and ``additional_indexes`` the additional ones, in their order;
    a project cannot name an index (FR-066). ``provided`` is the list of the libraries that Sync
    provides; the default is the list of this Sync release. ``ca_bundle`` is the file of
    certificates that ``uv`` trusts; the default is the file that ``SSL_CERT_FILE`` names in the
    environment, when it is set. ``uv`` and ``python`` are the program and the interpreter of the
    build (the ``uv`` on the path and this interpreter by default). ``proxy`` holds the proxy
    variables that ``uv`` takes; the default is the proxy variables of the environment of the
    caller (FR-073a).

    The file is named ``<name>-<version>-<python tag>-<platform>.adapter.zip``; a file of that name in
    ``output`` is replaced. The checks of an install that need no Sync API are applied before the
    file is written, so a failure leaves no file (FR-046).

    Raises:
        AdapterBuildError: no file is written. ``code`` is the cause of the rule or of the step.
    """
    provided = provided or packaged_provided_libraries()
    if not (project / "pyproject.toml").is_file():
        msg = "the directory is not an adapter project: it has no pyproject.toml"
        raise AdapterBuildError(msg)
    target = build_target(provided, platform, python_tag)
    setting = caller_index_setting(index, additional_indexes)
    try:
        source = check_source(project_files(project), provided=provided.versions)
    except SourceArchiveError as error:
        raise AdapterBuildError(str(error), code=error.code) from None
    with tempfile.TemporaryDirectory(prefix="infrahub-sync-adapter-build-") as directory:
        try:
            built = build_source(
                source,
                target=target,
                provided=provided.versions,
                setting=setting,
                work=Path(directory),
                deadline=Deadline.after(time_limit_seconds),
                ca_bundle=ca_bundle or _environment_certificates(),
                uv=uv,
                python=python,
                proxy=proxy_environment(os.environ) if proxy is None else proxy,
            )
        except LockError as error:
            raise AdapterBuildError(str(error), code=error.code) from None
        except DownloadError as error:
            raise AdapterBuildError(str(error), code=error.code, detail=error.detail) from None
        except BuildProcessError as error:
            raise AdapterBuildError(str(error), code=error.code) from None
    _checked_file(built.content, provided, target)
    path = output / _file_name(built.name, built.version, built.python_tag, built.platform)
    _write_file(built.content, path)
    return BuiltAdapterFile(
        path=path,
        sha256=built.sha256,
        name=built.name,
        version=built.version,
        python_tag=built.python_tag,
        platform=built.platform,
    )


def replace_version(built: BuiltAdapterFile, version: str, output: Path) -> BuiltAdapterFile:
    """Write the adapter file ``built`` again into ``output``, with ``version`` in its declaration.

    Every other member keeps its bytes: the declaration is not listed in a ``RECORD``, so the new file
    holds the libraries that the build of ``built`` downloaded and checked, and no build runs again.
    The new file is named and written as :func:`build_adapter_file` names and writes it, and its
    archive is read again before it is written. The build of the adapter files of a development image
    uses it (:mod:`infrahub_sync.adapter_files.image`).

    Raises:
        AdapterBuildError: ``built`` cannot be read, ``version`` is not a version that a declaration
            accepts (code ``adapter-declaration-invalid``), or the new file cannot be written.
    """
    try:
        with zipfile.ZipFile(built.path) as archive:
            members = {name: archive.read(name) for name in archive.namelist()}
        document = json.loads(members[DECLARATION_FILE_NAME])
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        msg = "the adapter file that the build wrote cannot be read again"
        raise AdapterBuildError(msg) from None
    if not isinstance(document, dict):
        msg = "the adapter file that the build wrote holds a declaration that is not an object"
        raise AdapterBuildError(msg, code="adapter-declaration-invalid")
    document["version"] = version
    members[DECLARATION_FILE_NAME] = (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode()
    content = archive_bytes(members)
    try:
        declaration = parse_declaration(read_archive(content, DEFAULT_ARCHIVE_LIMITS).declaration)
    except AdapterFileError as error:
        raise AdapterBuildError(str(error), code=error.code) from None
    except AdapterDeclarationError as error:
        raise AdapterBuildError(str(error), code=error.code) from None
    path = output / _file_name(declaration.name, declaration.version, declaration.python_tag, declaration.platform)
    _write_file(content, path)
    return BuiltAdapterFile(
        path=path,
        sha256=hashlib.sha256(content).hexdigest(),
        name=declaration.name,
        version=declaration.version,
        python_tag=declaration.python_tag,
        platform=declaration.platform,
    )
