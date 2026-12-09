"""The download step of the one build code: install the wheels of the lock with ``uv`` (FR-065, FR-068, FR-073).

``dev/specs/031-registered-adapters/contracts/adapter-file.md`` ("The build", "The download step")
states the rules. The step reaches the network and runs no code of the project:

- Each library of the lock comes as a wheel of the version that the lock records, which the target
  can load, and whose SHA-256 the lock records. A library with no such wheel in the lock is refused
  before ``uv`` runs (``adapter-library-no-wheel``, ``adapter-library-no-hash``).
- ``uv pip install --target`` installs the wheels into a new directory, with ``--no-config``,
  ``--no-deps``, ``--only-binary :all:``, ``--require-hashes`` and one ``--hash`` for each wheel of the
  version that the target can load, so ``uv`` refuses any other file. The target is given as
  ``--python-version`` and ``--python-platform`` (``<machine>-manylinux_<glibc>``, the C library of
  the image). Installing a wheel runs no code; ``uv`` writes the console scripts of a wheel into
  ``bin/`` and copies a ``.pth`` file, and the build process removes both.
- Every install downloads its wheels into a cache of its own, ``<directory>/cache``, and ``uv`` checks
  each downloaded wheel against the SHA-256 of the lock (``--require-hashes``). No install reads a
  cache that another install or an adapter can write, and no install runs with ``--offline``:
  ``uv`` does not hash the unpacked files of its cache again, so a file changed in a shared cache
  would be installed as it is.
- The package index of each library (FR-068, research R25, fifth session): the index that its
  ``uv.lock`` entry names, when that address is the main index or an additional index of the setting;
  otherwise the main index, and when the main index does not hold the locked file, each additional
  index in its order. The step does not rely on the order in which ``uv`` reads indexes: each run of
  ``uv`` names one index only, as its default index, so ``uv`` reads no other. The libraries of one
  index are installed by one run; when that run finds a library missing, each library of the run is
  installed by a run of its own to learn which one the index does not hold.
- The user name and the password of an index reach ``uv`` through the variables that ``uv`` reads for
  a named index (``UV_INDEX_BUILD_USERNAME``, ``UV_INDEX_BUILD_PASSWORD``), never in the address, the
  command line or a file (critique E6). ``uv`` sends them to the host of that index only, not to the
  file host that the pages of the index name.
- The environment of ``uv`` is built here from nothing, and holds only: the certificates to trust
  (``SSL_CERT_FILE``, the bundle that holds the certificates of ``INFRAHUB_SYNC_CA_CERTIFICATES`` in a
  worker), the proxy variables that the caller passes (``HTTPS_PROXY``, ``HTTP_PROXY``, ``NO_PROXY``
  and their lower-case forms, copied from the caller's environment, FR-073a), and the user name and
  the password of the one index of the run. No other variable of the caller is copied: no
  ``ALL_PROXY``, no setting and no credential of the worker. ``uv`` reads no ``netrc`` and no
  keyring: a worker reads the netrc file of the deployment itself and gives one index its values.
- The output of ``uv`` is kept only redacted with the user names and the passwords of the setting and
  the proxy addresses and their passwords. An error of the step carries a fixed message with the
  name and the version of a library, or the address of an index, and the redacted output apart, for
  a log line; it never names the proxy.
- Each run of ``uv`` starts in a process group of its own, which the time limit of the build ends
  (:mod:`infrahub_sync.adapter_files.process_group`).
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import os
import shutil
import sys
from dataclasses import dataclass, field
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal
from urllib.parse import quote

from packaging.utils import canonicalize_name

from infrahub_sync.adapter_files.archive import DIST_INFO_SUFFIX
from infrahub_sync.adapter_files.build_network import PROXY_VARIABLES, index_address_key, proxy_secret_values
from infrahub_sync.adapter_files.libraries import BYTE_CODE_DIRECTORY, BYTE_CODE_SUFFIXES
from infrahub_sync.adapter_files.process_group import (
    ProgramNotStartedError,
    TimeLimitPassedError,
    run_in_process_group,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from infrahub_sync.adapter_files.libraries import Target
    from infrahub_sync.adapter_files.lock import LockedPackage
    from infrahub_sync.adapter_files.process_group import Deadline
    from infrahub_sync.adapter_files.source_archive import AdapterSource

__all__ = [
    "BuildErrorCode",
    "BuildProcessError",
    "DownloadError",
    "PackageIndex",
    "PackageIndexSetting",
    "download_libraries",
    "python_platform",
    "regular_files",
    "runtime_members",
    "uv_environment",
]

DownloadErrorCode = Literal[
    "adapter-library-no-wheel",
    "adapter-library-no-hash",
    "adapter-library-hash-mismatch",
    "adapter-package-index-unavailable",
    "adapter-build-timeout",
    "adapter-build-failed",
]

# The causes of the step (contracts/http-api.md, "Build job causes").
NO_WHEEL: Final = "adapter-library-no-wheel"
NO_HASH: Final = "adapter-library-no-hash"
HASH_MISMATCH: Final = "adapter-library-hash-mismatch"
INDEX_UNAVAILABLE: Final = "adapter-package-index-unavailable"
BUILD_TIMEOUT: Final = "adapter-build-timeout"
BUILD_FAILED: Final = "adapter-build-failed"
# The name of the one index of each run of `uv`, and the variables that `uv` reads for its credentials.
_INDEX_NAME: Final = "build"
USERNAME_VARIABLE: Final = "UV_INDEX_BUILD_USERNAME"
PASSWORD_VARIABLE: Final = "UV_INDEX_BUILD_PASSWORD"
CERTIFICATES_VARIABLE: Final = "SSL_CERT_FILE"
_REDACTED: Final = "***"
# What `uv` 0.9 writes, lower case, for each kind of failure. The first kind that matches decides.
_HASH_MISMATCH: Final = ("hash mismatch",)
_UNAVAILABLE: Final = (
    "401 unauthorized",
    "403 forbidden",
    "authentication",
    "failed to fetch",
    "error sending request",
    "client error (connect)",
    "tcp connect error",
    "dns error",
    "invalid peer certificate",
    "certificate",
    "timed out",
)
_NOT_HELD: Final = (
    "was not found in the package registry",
    "was not found in the provided package locations",
    "there is no version of",
    "there are no versions of",
    "no matching distribution",
    "has no usable wheels",
    "no wheels with a matching",
    "only has source distribution",
)


class DownloadError(Exception):
    """The download step did not install the libraries of the lock.

    ``code`` is a cause of a build job (contracts/http-api.md, "Build job causes"). The message is a
    fixed text with the name and the version of a library (``library``, ``version``) or the address
    of an index (``address``), never a value of the setting or output of a process. ``detail`` is the
    output of ``uv``, redacted with the user names and the passwords of the setting, for a log line.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        code: DownloadErrorCode,
        message: str,
        *,
        library: str | None = None,
        version: str | None = None,
        address: str | None = None,
        detail: str = "",
    ) -> None:
        super().__init__(message)
        self.code: DownloadErrorCode = code
        self.library = library
        self.version = version
        self.address = address
        self.detail = detail


@dataclass(frozen=True)
class PackageIndex:
    """One package index of the setting: an HTTPS address with no user and no password, and its own values.

    ``username`` and ``password`` go to this address only. Neither appears in the text of the object.
    """

    address: str
    username: str | None = field(default=None, repr=False)
    password: str | None = field(default=None, repr=False)

    @property
    def key(self) -> str:
        """Return the address in a form that compares equal for ``.../simple`` and ``.../simple/``."""
        return _address_key(self.address)


@dataclass(frozen=True)
class PackageIndexSetting:
    """The package index setting of a build: a main index and the additional indexes in their order.

    The Sync API and the sync worker read it from INFRAHUB_SYNC_RUNTIME_INDEX_URL and
    INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS.
    """

    main: PackageIndex
    additional: tuple[PackageIndex, ...] = ()

    @property
    def indexes(self) -> tuple[PackageIndex, ...]:
        """Return the main index, then the additional indexes in their order."""
        return (self.main, *self.additional)

    @property
    def secret_values(self) -> tuple[str, ...]:
        """Return the user names and the passwords of the setting, the values that the output of ``uv`` loses."""
        values: set[str] = set()
        for index in self.indexes:
            values.update(value for value in (index.username, index.password) if value is not None and value)
        return tuple(sorted(values, key=lambda value: (len(value), value), reverse=True))


def _address_key(address: str) -> str:
    return index_address_key(address)


def python_platform(target: Target) -> str:
    """Return the value of ``--python-platform`` for the target: ``<machine>-manylinux_<major>_<minor>``."""
    major, _, minor = target.glibc_version.partition(".")
    return f"{target.machine}-manylinux_{major}_{minor}"


def uv_environment(
    index: PackageIndex, ca_bundle: Path | None, *, proxy: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Return the whole environment of one run of ``uv``: the certificates, the proxy, and the values of ``index``.

    The environment is built from nothing. ``proxy`` holds the proxy variables of the caller
    (:func:`~infrahub_sync.adapter_files.build_network.proxy_environment`); only the six standard
    names are copied from it, with their values unchanged. Nothing else of the environment of this
    process is copied.
    """
    environment: dict[str, str] = {name: value for name, value in (proxy or {}).items() if name in PROXY_VARIABLES}
    if ca_bundle is not None:
        environment[CERTIFICATES_VARIABLE] = str(ca_bundle)
    if index.username is not None:
        environment[USERNAME_VARIABLE] = index.username
    if index.password is not None:
        environment[PASSWORD_VARIABLE] = index.password
    return environment


def _redacted(text: str, secrets: Sequence[str]) -> str:
    """Replace each secret value, and its form in an address, with ``***``, longest first."""
    forms: set[str] = set()
    for value in secrets:
        forms.update((value, quote(value, safe="")))
    redacted: str = text
    for form in sorted(forms, key=lambda value: (len(value), value), reverse=True):
        redacted = redacted.replace(form, _REDACTED)
    return redacted


def _requirement_line(package: LockedPackage, target: Target) -> str:
    """Return the line of ``uv`` for one library: its one version and the SHA-256 of each wheel for the target.

    Raises:
        DownloadError: ``adapter-library-no-wheel`` when the lock records no wheel that the target
            can load, ``adapter-library-no-hash`` when such a wheel has no SHA-256 in the lock.
    """
    wheels = package.wheels_for(target)
    if not wheels:
        msg = (
            f"the lock records no wheel of {package.name} {package.version} for {target.python_tag} on "
            f"{target.platform}; a build installs wheels only, and runs no build backend"
        )
        raise DownloadError(NO_WHEEL, msg, library=package.name, version=package.version)
    if any(wheel.sha256 is None for wheel in wheels):
        msg = f"the lock records a wheel of {package.name} {package.version} with no SHA-256; run `uv lock` again"
        raise DownloadError(NO_HASH, msg, library=package.name, version=package.version)
    hashes = " ".join(f"--hash=sha256:{wheel.sha256}" for wheel in wheels)
    return f"{package.name}=={package.version} {hashes}"


def _candidates(package: LockedPackage, setting: PackageIndexSetting) -> tuple[PackageIndex, ...]:
    """Return the indexes to read for one library, in order (module docstring)."""
    locked = package.index
    if locked is not None:
        named = next((index for index in setting.indexes if index.key == _address_key(locked)), None)
        if named is not None:
            return (named,)
    return setting.indexes


def _classify(output: str) -> Literal["hash-mismatch", "unavailable", "not-held", "other"]:
    text = output.lower()
    for kind, texts in (("hash-mismatch", _HASH_MISMATCH), ("unavailable", _UNAVAILABLE), ("not-held", _NOT_HELD)):
        if any(item in text for item in texts):
            return kind  # type: ignore[return-value]
    return "other"


@dataclass
class _Run:
    """What every run of ``uv`` of one download step shares."""

    uv: str
    python: str
    target: Target
    directory: Path
    ca_bundle: Path | None
    deadline: Deadline
    secrets: tuple[str, ...]
    proxy: Mapping[str, str] = field(default_factory=dict)
    count: int = 0

    def install(self, index: PackageIndex, packages: Sequence[LockedPackage]) -> bool:
        """Install ``packages`` from ``index`` alone. Return ``False`` when the index does not hold one of them.

        Raises:
            DownloadError: a wheel with another SHA-256, an index that cannot be reached or refuses
                the values, the time limit, or another failure of ``uv``.
        """
        self.count += 1
        requirements = self.directory / f"requirements-{self.count}.txt"
        requirements.write_text("".join(f"{_requirement_line(p, self.target)}\n" for p in packages), encoding="utf-8")
        arguments = [
            self.uv,
            "pip",
            "install",
            "--no-config",
            "--no-progress",
            "--quiet",
            "--python",
            self.python,
            "--target",
            str(self.directory / "libraries"),
            "--cache-dir",
            str(self.directory / "cache"),
            "--python-version",
            self.target.python_version,
            "--python-platform",
            python_platform(self.target),
            "--only-binary",
            ":all:",
            "--no-deps",
            "--require-hashes",
            "--no-compile-bytecode",
            "--default-index",
            f"{_INDEX_NAME}={index.address}",
            "--requirement",
            str(requirements),
        ]
        env = uv_environment(index, self.ca_bundle, proxy=self.proxy)
        try:
            finished = run_in_process_group(
                arguments,
                env=env,
                cwd=self.directory,
                deadline=self.deadline,
            )
        except TimeLimitPassedError:
            msg = "the build passed its time limit while uv installed the libraries; every process was ended"
            raise DownloadError(BUILD_TIMEOUT, msg) from None
        except ProgramNotStartedError as error:
            raise DownloadError(BUILD_FAILED, str(error)) from None
        if finished.returncode == 0:
            return True
        detail = _redacted(finished.stderr.strip(), self.secrets)
        kind = _classify(finished.stderr)
        if kind == "not-held":
            return False
        if kind == "hash-mismatch":
            package = _named_in(detail, packages)
            msg = (
                f"a wheel of {package.name} {package.version} has another SHA-256 than the lock records"
                if package is not None
                else "a wheel has another SHA-256 than the lock records"
            )
            raise DownloadError(
                HASH_MISMATCH,
                msg,
                library=None if package is None else package.name,
                version=None if package is None else package.version,
                detail=detail,
            )
        if kind == "unavailable":
            msg = f"the package index {index.address} cannot be reached, or refuses the user name and password"
            raise DownloadError(INDEX_UNAVAILABLE, msg, address=index.address, detail=detail)
        msg = "uv could not install the libraries of the lock"
        raise DownloadError(BUILD_FAILED, msg, detail=detail)


def _named_in(output: str, packages: Sequence[LockedPackage]) -> LockedPackage | None:
    """Return the library that the output of ``uv`` names as ``name==version``, or the only library."""
    for package in packages:
        if f"{package.name}=={package.version}" in output:
            return package
    return packages[0] if len(packages) == 1 else None


def _install_from(run: _Run, index: PackageIndex, packages: Sequence[LockedPackage]) -> list[LockedPackage]:
    """Install what ``index`` holds of ``packages``, and return the libraries that it does not hold."""
    if run.install(index, packages):
        return []
    if len(packages) == 1:
        return list(packages)
    return [package for package in packages if not run.install(index, [package])]


def download_libraries(  # pylint: disable=too-many-arguments
    packages: Iterable[LockedPackage],
    *,
    target: Target,
    setting: PackageIndexSetting,
    directory: Path,
    deadline: Deadline,
    ca_bundle: Path | None = None,
    uv: str | None = None,
    python: str | None = None,
    proxy: Mapping[str, str] | None = None,
) -> Path:
    """Install the wheels of ``packages`` into ``directory/libraries``, and return that directory.

    ``packages`` are the libraries that the file carries (:meth:`ProjectLock.libraries`). ``directory``
    is a new, empty directory of the step, private to this install; the step also writes its
    requirement files there, and ``uv`` downloads the wheels into ``directory/cache``, a cache that
    no other install reads (module docstring). ``ca_bundle`` is the file of certificates to trust, ``uv`` the program (the
    ``uv`` on the path by default) and ``python`` the interpreter that ``uv`` reads the layout of the
    target directory from (this interpreter by default). ``proxy`` holds the proxy variables of the
    caller, which each run of ``uv`` takes (FR-073a).

    Raises:
        DownloadError: the cause of the failure (module docstring).
    """
    listed = sorted(packages, key=lambda package: (package.name, package.version or ""))
    for package in listed:
        _requirement_line(package, target)
    program = uv or shutil.which("uv")
    if program is None:
        msg = "the build needs the program uv, and it is not on the path"
        raise DownloadError(BUILD_FAILED, msg)
    (directory / "libraries").mkdir(parents=True, exist_ok=True)
    run = _Run(
        uv=program,
        python=python or sys.executable,
        target=target,
        directory=directory,
        ca_bundle=ca_bundle,
        deadline=deadline,
        secrets=tuple(
            sorted(
                {*setting.secret_values, *proxy_secret_values(proxy or {})},
                key=lambda value: (len(value), value),
                reverse=True,
            )
        ),
        proxy=dict(proxy or {}),
    )
    pending: list[tuple[LockedPackage, tuple[PackageIndex, ...]]] = [
        (package, _candidates(package, setting)) for package in listed
    ]
    while pending:
        # One run for each index that is the next candidate of a library, in the order of the setting.
        by_index: dict[str, list[tuple[LockedPackage, tuple[PackageIndex, ...]]]] = {}
        for item in pending:
            by_index.setdefault(item[1][0].key, []).append(item)
        pending = []
        for index in setting.indexes:
            group = by_index.get(index.key, [])
            if not group:
                continue
            missing = {package.key for package in _install_from(run, index, [item[0] for item in group])}
            for package, candidates in group:
                if package.key not in missing:
                    continue
                if len(candidates) == 1:
                    msg = (
                        f"no package index of the setting holds a wheel of {package.name} {package.version} "
                        f"for {target.python_tag} on {target.platform} with the SHA-256 that the lock records"
                    )
                    raise DownloadError(NO_WHEEL, msg, library=package.name, version=package.version)
                pending.append((package, candidates[1:]))
    return directory / "libraries"


# --- The members of an installed directory (moved from worker_build.py, T241) -----------------------

_INVALID_SOURCE: Final = "adapter-source-invalid"
_INSTALLER_FILES: Final = frozenset({"INSTALLER", "REQUESTED", "direct_url.json"})
_SCRIPTS_DIRECTORY: Final = "bin"
_GENERATOR: Final = "infrahub-sync"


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


def record_line(path: str, content: bytes) -> tuple[str, str, str]:
    digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
    return (path, f"sha256={digest}", str(len(content)))


def record_text(lines: Sequence[tuple[str, str, str]]) -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(sorted(lines))
    return buffer.getvalue().encode()


def regular_files(root: Path) -> dict[str, bytes]:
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


def library_members(libraries: Path) -> dict[str, bytes]:
    """Copy the installed libraries without the leftovers of the installer, and write each ``RECORD`` again."""
    installed = regular_files(libraries)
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
        lines = [record_line(path, members[path]) for path in paths]
        lines.append((record, "", ""))
        members[record] = record_text(lines)
    return members


def _distribution_members(  # pylint: disable=too-many-arguments
    package: Mapping[str, bytes], *, name: str, version: str, dependencies: Sequence[str]
) -> dict[str, bytes]:
    """Return the files of a package, and the ``*.dist-info`` that Sync writes for it from ``pyproject.toml``."""
    distribution = canonicalize_name(name).replace("-", "_")
    directory = f"{distribution}-{version}{DIST_INFO_SUFFIX}"
    metadata = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    metadata += "".join(f"Requires-Dist: {requirement}\n" for requirement in dependencies)
    wheel = f"Wheel-Version: 1.0\nGenerator: {_GENERATOR}\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    info = {f"{directory}/METADATA": metadata.encode(), f"{directory}/WHEEL": wheel.encode()}
    record = f"{directory}/RECORD"
    lines = list(starmap(record_line, {**package, **info}.items()))
    lines.append((record, "", ""))
    return {**package, **info, record: record_text(lines)}


def adapter_members(source: AdapterSource) -> dict[str, bytes]:
    """Return the files of the package of the adapter and of each member, each with its ``*.dist-info``.

    A member is another directory of the repository that the lock takes as a ``directory`` source
    (ADR-0072): it is installed as files, as the package of the adapter is.
    """
    package = {path: content for path, content in source.files.items() if path.startswith(f"{source.package}/")}
    members = _distribution_members(
        package, name=source.project_name, version=source.project_version, dependencies=source.dependencies
    )
    for member in source.members:
        members.update(
            _distribution_members(
                member.files, name=member.project_name, version=member.project_version, dependencies=member.dependencies
            )
        )
    return members


def runtime_members(source: AdapterSource, installed: Path) -> dict[str, bytes]:
    """Collect importable project files and checked wheel metadata for a worker environment."""
    libraries = library_members(installed)
    adapter = adapter_members(source)
    packages = (source.package, *(member.package for member in source.members))
    shared = sorted(
        {path for path in adapter if path in libraries}
        | {path for path in libraries if path.split("/", 1)[0] in packages}
    )
    if shared:
        msg = (
            f"a carried library installs files of the package {source.package!r} of the adapter, of the package of "
            f"a directory that its lock names, or of their *.dist-info: {', '.join(repr(path) for path in shared[:5])}"
        )
        raise BuildProcessError(_INVALID_SOURCE, msg, details={"field": shared[0]})
    return {**libraries, **adapter}
