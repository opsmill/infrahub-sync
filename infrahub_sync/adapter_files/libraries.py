"""The libraries that Sync provides, and the checks of an adapter file against them.

``dev/specs/031-registered-adapters/contracts/adapter-file.md`` states the checks ("Checks on a file")
and the shape of ``provided_libraries.json``. Research R3 and R4 of the same specification give the
reasons.

Every check reads text that :func:`infrahub_sync.adapter_files.archive.read_archive` took from the
archive. Nothing here imports or runs code from an adapter file (FR-008).

The target of a check is the Sync image: its Python version, its interpreter tag and its C library
come from ``provided_libraries.json``, and the processor type is an argument. The computer that runs
the check gives none of them, so the build command on macOS gets the answer of the image. The one
exception is the list of standard library modules, which is the list of the running interpreter.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from functools import cached_property
from importlib import metadata, resources
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal

from packaging.markers import InvalidMarker
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.tags import Tag, compatible_tags, cpython_tags, parse_tag
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from infrahub_sync.adapter_files.archive import DIST_INFO_SUFFIX, ArchiveView
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration

LibraryFindingCode = Literal[
    "adapter-compiled-code-not-supported",
    "adapter-entry-outside-file",
    "adapter-file-record-mismatch",
    "adapter-file-unexpected-member",
    "adapter-library-missing",
    "adapter-library-provided",
    "adapter-library-version",
    "adapter-module-collision",
    "adapter-platform-mismatch",
    "adapter-sync-version-unsupported",
]

PROVIDED_LIBRARIES_FILE_NAME: Final = "provided_libraries.json"
ADAPTER_ENTRY_POINT_GROUP: Final = "infrahub_sync.adapters"
SYNC_DISTRIBUTION_NAME: Final = "infrahub-sync"
# The top-level packages that the Sync distribution installs. It is not one of its own provided
# libraries, so the list of provided modules does not hold them.
SYNC_MODULES: Final = frozenset({"infrahub_sync", "opsmill_prefect_extras"})
PURE_PYTHON_TAG: Final = "py3"
PURE_PLATFORM: Final = "any"

_PROVIDED: Final = "adapter-library-provided"
_VERSION: Final = "adapter-library-version"
_MISSING: Final = "adapter-library-missing"
_COLLISION: Final = "adapter-module-collision"
_UNEXPECTED: Final = "adapter-file-unexpected-member"
_RECORD_MISMATCH: Final = "adapter-file-record-mismatch"
_PLATFORM: Final = "adapter-platform-mismatch"
_ENTRY: Final = "adapter-entry-outside-file"
_COMPILED_CODE: Final = "adapter-compiled-code-not-supported"
_SYNC_VERSION: Final = "adapter-sync-version-unsupported"

STARTUP_MODULES: Final = frozenset({"sitecustomize", "usercustomize"})
_EXTENSION_SUFFIXES: Final = (".so", ".pyd")
COMPILED_SUFFIXES: Final = (".so", ".pyd", ".dylib", ".dll")
BYTE_CODE_SUFFIXES: Final = (".pyc", ".pyo")
BYTE_CODE_DIRECTORY: Final = "__pycache__"
_CPYTHON_TAG = re.compile(r"^cp(3)(\d{1,2})$")
_VERSION_NUMBER = re.compile(r"^(\d+)\.(\d+)$")
# The processor types of the Sync image, with the oldest C library that a `manylinux` tag names for
# each, and the earlier names of three `manylinux` tags.
_OLDEST_GLIBC_MINOR: Final = MappingProxyType({"x86_64": 5, "aarch64": 17})
_MACHINE_NAMES: Final = MappingProxyType(
    {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}
)
_LEGACY_MANYLINUX: Final = MappingProxyType({17: "manylinux2014", 12: "manylinux2010", 5: "manylinux1"})
_MAX_NAME_LENGTH: Final = 128
_MAX_NAMES: Final = 5


class ProvidedLibrariesError(ValueError):
    """``provided_libraries.json`` does not have the shape of the contract."""


@dataclass(frozen=True)
class LibraryFinding:
    """One cause for which an adapter file is refused: a code of the contract and a message."""

    code: LibraryFindingCode
    message: str


@dataclass(frozen=True)
class ProvidedModule:
    """One top-level module name of a provided library.

    ``namespace`` is true when no provided library has the name as a module or as a package with an
    ``__init__.py``. ``paths`` then holds the files that this library installs below the name.
    """

    name: str
    namespace: bool
    paths: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ProvidedLibrary:
    """One library that Sync provides: its normalized name, its version and its top-level modules."""

    name: str
    version: str
    modules: tuple[ProvidedModule, ...]


@dataclass(frozen=True)
class ProvidedLibraries:
    """The content of ``provided_libraries.json``: the libraries of the Sync image and its Python."""

    sync_version: str
    python_tag: str
    python_version: str
    glibc_version: str
    libraries: tuple[ProvidedLibrary, ...]

    @cached_property
    def versions(self) -> Mapping[str, str]:
        """The version of each provided library and of Sync, by normalized name."""
        versions = {library.name: library.version for library in self.libraries}
        versions[SYNC_DISTRIBUTION_NAME] = self.sync_version
        return MappingProxyType(versions)

    @cached_property
    def regular_modules(self) -> frozenset[str]:
        """The top-level names that Sync or a provided library has as a module or a regular package."""
        provided = {module.name for library in self.libraries for module in library.modules if not module.namespace}
        return frozenset(provided | SYNC_MODULES)

    @cached_property
    def namespace_paths(self) -> Mapping[str, frozenset[str]]:
        """For each namespace package of the provided libraries, the files that they install below it."""
        paths: dict[str, set[str]] = {}
        for library in self.libraries:
            for module in library.modules:
                if module.namespace:
                    paths.setdefault(module.name, set()).update(module.paths)
        return MappingProxyType({name: frozenset(found) for name, found in paths.items()})


@dataclass(frozen=True)
class Target:
    """The interpreter and the platform that an adapter file is checked for.

    ``python_version`` is ``3.13``, ``python_tag`` is ``cp313``, ``glibc_version`` is ``2.36`` and
    ``machine`` is ``x86_64`` or ``aarch64``.
    """

    python_version: str
    python_tag: str
    glibc_version: str
    machine: str

    @property
    def platform(self) -> str:
        """The platform that a file with compiled code states for this target."""
        return f"linux_{self.machine}"

    def marker_environment(self) -> dict[str, str]:
        """Return the values that a requirement marker reads, for this target and no extra.

        The patch release of the image is not recorded, so ``python_full_version`` is the first
        release of ``python_version``.
        """
        full_version = f"{self.python_version}.0"
        return {
            "implementation_name": "cpython",
            "implementation_version": full_version,
            "os_name": "posix",
            "platform_machine": self.machine,
            "platform_python_implementation": "CPython",
            "platform_release": "",
            "platform_system": "Linux",
            "platform_version": "",
            "python_full_version": full_version,
            "python_version": self.python_version,
            "sys_platform": "linux",
            "extra": "",
        }

    @cached_property
    def supported_tags(self) -> frozenset[Tag]:
        """The tags of a library that this target can load, as ``packaging.tags`` lists them."""
        version = _VERSION_NUMBER.fullmatch(self.python_version)
        glibc = _VERSION_NUMBER.fullmatch(self.glibc_version)
        if version is None or glibc is None or self.machine not in _OLDEST_GLIBC_MINOR:
            msg = "the target of the check is not one that Sync runs on"
            raise ProvidedLibrariesError(msg)
        python_version = (int(version[1]), int(version[2]))
        platforms: list[str] = []
        for minor in range(int(glibc[2]), _OLDEST_GLIBC_MINOR[self.machine] - 1, -1):
            platforms.append(f"manylinux_{glibc[1]}_{minor}_{self.machine}")
            if minor in _LEGACY_MANYLINUX:
                platforms.append(f"{_LEGACY_MANYLINUX[minor]}_{self.machine}")
        platforms.append(self.platform)
        tags = set(cpython_tags(python_version, [self.python_tag], platforms))
        tags.update(compatible_tags(python_version, self.python_tag, platforms))
        return frozenset(tags)


def target_of(provided: ProvidedLibraries, machine: str) -> Target:
    """Return the target that ``provided`` states, for one processor type.

    ``machine`` is the processor type as ``platform.machine()`` or a container platform names it:
    ``x86_64``, ``amd64``, ``aarch64`` or ``arm64``.

    Raises:
        ValueError: ``machine`` is not a processor type that the Sync image is published for.
    """
    name = _MACHINE_NAMES.get(machine.lower())
    if name is None:
        msg = f"{_shown(machine)} is not a processor type that the Sync image is published for"
        raise ValueError(msg)
    return Target(
        python_version=provided.python_version,
        python_tag=provided.python_tag,
        glibc_version=provided.glibc_version,
        machine=name,
    )


# --- provided_libraries.json ---------------------------------------------------------------------


def top_level_name(path: str) -> str | None:
    """Return the top-level module name that one installed path gives, or ``None`` when it gives none.

    ``path`` is relative to the directory that libraries are installed into, as a ``RECORD`` writes
    it. A file at the root gives a name when it is a Python module or a compiled module. A
    ``*.dist-info`` directory and a path that leaves the directory give none.
    """
    first, separator, _ = path.partition("/")
    if not first or first == ".." or first.endswith(DIST_INFO_SUFFIX) or first == "__pycache__":
        return None
    if separator:
        return first
    if first.endswith(".py"):
        return first.removesuffix(".py")
    if first.endswith(_EXTENSION_SUFFIXES):
        return first.split(".", 1)[0]
    return None


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value:
        msg = f"provided libraries: {field} must be a non-empty string"
        raise ProvidedLibrariesError(msg)
    return value


def _provided_module(document: Any) -> ProvidedModule:
    if not isinstance(document, dict) or not isinstance(document.get("namespace"), bool):
        msg = "provided libraries: a module must be an object with a name and a namespace flag"
        raise ProvidedLibrariesError(msg)
    paths = document.get("paths", [])
    if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
        msg = "provided libraries: the paths of a module must be a list of strings"
        raise ProvidedLibrariesError(msg)
    return ProvidedModule(
        name=_text(document.get("name"), "a module name"),
        namespace=document["namespace"],
        paths=frozenset(str(path) for path in paths),
    )


def _provided_library(document: Any) -> ProvidedLibrary:
    if not isinstance(document, dict) or not isinstance(document.get("modules"), list):
        msg = "provided libraries: a library must be an object with a name, a version and modules"
        raise ProvidedLibrariesError(msg)
    version = _text(document.get("version"), "a library version")
    try:
        Version(version)
    except InvalidVersion:
        msg = "provided libraries: a library version cannot be ordered"
        raise ProvidedLibrariesError(msg) from None
    return ProvidedLibrary(
        name=canonicalize_name(_text(document.get("name"), "a library name")),
        version=version,
        modules=tuple(_provided_module(module) for module in document["modules"]),
    )


def parse_provided_libraries(document: bytes | str) -> ProvidedLibraries:
    """Parse the content of a ``provided_libraries.json``.

    Raises:
        ProvidedLibrariesError: the document does not have the shape of the contract.
    """
    try:
        data = json.loads(document)
    except ValueError:
        msg = "provided libraries: the document is not JSON"
        raise ProvidedLibrariesError(msg) from None
    if not isinstance(data, dict) or not isinstance(data.get("libraries"), list):
        msg = "provided libraries: the document must be an object with a list of libraries"
        raise ProvidedLibrariesError(msg)
    libraries = tuple(_provided_library(library) for library in data["libraries"])
    if len({library.name for library in libraries}) != len(libraries):
        msg = "provided libraries: a library is listed twice"
        raise ProvidedLibrariesError(msg)
    provided = ProvidedLibraries(
        sync_version=_text(data.get("sync_version"), "sync_version"),
        python_tag=_text(data.get("python_tag"), "python_tag"),
        python_version=_text(data.get("python_version"), "python_version"),
        glibc_version=_text(data.get("glibc_version"), "glibc_version"),
        libraries=libraries,
    )
    if (
        _CPYTHON_TAG.fullmatch(provided.python_tag) is None
        or _VERSION_NUMBER.fullmatch(provided.python_version) is None
        or _VERSION_NUMBER.fullmatch(provided.glibc_version) is None
        or provided.python_tag != f"cp{provided.python_version.replace('.', '')}"
    ):
        msg = "provided libraries: python_tag, python_version and glibc_version do not name one CPython target"
        raise ProvidedLibrariesError(msg)
    return provided


def packaged_provided_libraries() -> ProvidedLibraries:
    """Return the provided libraries of this Sync release, read from the Sync package.

    ``sync_version`` is the version of the installed Sync distribution when there is one, because
    the file is generated before a release changes the version.

    Raises:
        ProvidedLibrariesError: the file of the package does not have the shape of the contract.
    """
    document = resources.files("infrahub_sync").joinpath(PROVIDED_LIBRARIES_FILE_NAME).read_bytes()
    provided = parse_provided_libraries(document)
    try:
        installed = metadata.version(SYNC_DISTRIBUTION_NAME)
    except metadata.PackageNotFoundError:
        return provided
    return ProvidedLibraries(
        sync_version=installed,
        python_tag=provided.python_tag,
        python_version=provided.python_version,
        glibc_version=provided.glibc_version,
        libraries=provided.libraries,
    )


# --- What the checks read from a file ------------------------------------------------------------


@dataclass(frozen=True)
class _Library:
    """One carried library: the name as its metadata states it, its version and its requirements."""

    name: str
    version: str
    requires: tuple[str, ...]
    tags: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        return canonicalize_name(self.name)


def _shown(value: str) -> str:
    """Return a name from a file for a message: quoted, and no longer than a bound."""
    return repr(value[:_MAX_NAME_LENGTH])


def _shown_names(values: Iterable[str]) -> str:
    """Return the first names of a sorted list for a message, with the count of the others."""
    names = sorted(values)
    shown = ", ".join(_shown(name) for name in names[:_MAX_NAMES])
    return shown if len(names) <= _MAX_NAMES else f"{shown} and {len(names) - _MAX_NAMES} more"


def _carried_libraries(view: ArchiveView) -> tuple[_Library, ...]:
    """Return the carried libraries whose ``METADATA`` states a name and a version, sorted by name."""
    libraries = [
        _Library(
            name=distribution.name,
            version=distribution.version,
            requires=distribution.requires,
            tags=distribution.wheel_tags or (),
        )
        for distribution in view.distributions
        if distribution.name and distribution.version
    ]
    return tuple(sorted(libraries, key=lambda library: (library.key, library.version)))


def stored_libraries(view: ArchiveView) -> str:
    """Return the JSON text that the column ``libraries`` of an adapter version holds, for an adapter file.

    It states each carried library with its version, its requirements and its tags, so that
    :func:`check_stored_libraries` runs against the provided libraries of another Sync release
    without the file.
    """
    return _stored_document(_carried_libraries(view))


def stored_libraries_of(entries: Iterable[tuple[str, str, Sequence[str], Sequence[str]]]) -> str:
    """Return the JSON text that the column ``libraries`` of an adapter version holds, from the metadata of wheels.

    Each entry is the name, the version, the requirements (``Requires-Dist``) and the tags of one
    library, as the install reads them from the package index without installing a wheel (research
    R33, ``adapter_files.wheel_metadata``). The text has the shape that :func:`stored_libraries`
    writes, so :func:`check_stored_libraries` reads both.
    """
    libraries = [
        _Library(name=name, version=version, requires=tuple(requires), tags=tuple(tags))
        for name, version, requires, tags in entries
    ]
    return _stored_document(tuple(sorted(libraries, key=lambda library: (library.key, library.version))))


def _stored_document(libraries: Sequence[_Library]) -> str:
    document = {
        "libraries": [
            {
                "name": library.name,
                "version": library.version,
                "requires": list(library.requires),
                "tags": list(library.tags),
            }
            for library in libraries
        ]
    }
    return json.dumps(document, sort_keys=True, separators=(",", ":"))


def _libraries_of_stored(stored: str) -> tuple[_Library, ...]:
    """Read back what :func:`stored_libraries` wrote.

    Raises:
        ValueError: the text is not what :func:`stored_libraries` writes.
    """
    msg = "the stored libraries of the adapter version cannot be read"
    try:
        document = json.loads(stored)
        entries = document["libraries"]
        libraries = tuple(
            _Library(
                name=entry["name"],
                version=entry["version"],
                requires=tuple(entry["requires"]),
                tags=tuple(entry.get("tags", ())),
            )
            for entry in entries
        )
    except (ValueError, KeyError, TypeError):
        raise ValueError(msg) from None
    for library in libraries:
        texts = (library.name, library.version, *library.requires, *library.tags)
        if not all(isinstance(text, str) for text in texts):
            raise ValueError(msg)
    return libraries


def stored_requirements(stored: str) -> dict[tuple[str, str], frozenset[str]]:
    """Return the requirements of each stored library, by its normalized name and its version.

    ``stored`` is the text of the column ``libraries`` of an adapter version. Each requirement is in
    the text form of :class:`packaging.requirements.Requirement`, so two spellings of one requirement
    compare equal. The install on a worker compares the ``METADATA`` of the installed wheels with it
    (FR-102).

    Raises:
        ValueError: the text, or a requirement of it, cannot be read.
    """
    result: dict[tuple[str, str], frozenset[str]] = {}
    for library in _libraries_of_stored(stored):
        try:
            texts = frozenset(str(Requirement(text)) for text in library.requires)
        except (InvalidRequirement, InvalidMarker):
            msg = "the stored libraries of the adapter version cannot be read"
            raise ValueError(msg) from None
        key = (library.key, library.version)
        result[key] = result.get(key, frozenset()) | texts
    return result


# --- Checks 1 and 2: provided libraries and requirements -----------------------------------------


def _parsed_requirements(
    libraries: Sequence[_Library],
) -> tuple[dict[str, list[Requirement]], list[LibraryFinding]]:
    """Parse the requirements of each library. One that cannot be read is a finding."""
    requirements: dict[str, list[Requirement]] = {}
    findings: list[LibraryFinding] = []
    for library in libraries:
        parsed = requirements.setdefault(library.key, [])
        for text in library.requires:
            try:
                parsed.append(Requirement(text))
            except (InvalidRequirement, InvalidMarker):
                message = f"the carried library {_shown(library.name)} states a requirement that cannot be read"
                findings.append(LibraryFinding(_UNEXPECTED, message))
    return requirements, findings


def _applies(requirement: Requirement, environment: Mapping[str, str], extras: Iterable[str]) -> bool:
    """Whether a requirement applies on the target, with none or with one of the requested extras."""
    marker = requirement.marker
    if marker is None:
        return True
    return any(marker.evaluate({**environment, "extra": extra}) for extra in extras)


def _requested_extras(
    requirements: Mapping[str, list[Requirement]], environment: Mapping[str, str]
) -> dict[str, set[str]]:
    """Return, for each carried library, the extras that the requirements of the file ask of it."""
    requested: dict[str, set[str]] = {name: {""} for name in requirements}
    changed = True
    while changed:
        changed = False
        for name, parsed in requirements.items():
            for requirement in parsed:
                wanted = requested.get(canonicalize_name(requirement.name))
                if wanted is None or not _applies(requirement, environment, requested[name]):
                    continue
                extras = {canonicalize_name(extra) for extra in requirement.extras} | set(requirement.extras)
                if not extras <= wanted:
                    wanted.update(extras)
                    changed = True
    return requested


def _satisfies(version: str, requirement: Requirement) -> bool:
    """Whether ``version`` meets the specifier. A pre-release is a version like any other here."""
    return requirement.specifier.contains(Version(version), prereleases=True)


def _requirement_findings(
    libraries: Sequence[_Library], provided: ProvidedLibraries, target: Target
) -> list[LibraryFinding]:
    """Run checks 1 and 2 of R3 on the names, versions and requirements of the carried libraries."""
    findings: list[LibraryFinding] = []
    carried: dict[str, _Library] = {}
    for library in libraries:
        try:
            Version(library.version)
        except InvalidVersion:
            message = f"the carried library {_shown(library.name)} states a version that cannot be ordered"
            findings.append(LibraryFinding(_UNEXPECTED, message))
            continue
        if library.key in carried:
            message = f"the file carries the library {_shown(library.name)} twice"
            findings.append(LibraryFinding(_UNEXPECTED, message))
            continue
        carried[library.key] = library
        if library.key in provided.versions:
            message = (
                f"the file carries the library {_shown(library.name)}, which Sync provides "
                f"in version {provided.versions[library.key]}"
            )
            findings.append(LibraryFinding(_PROVIDED, message))

    requirements, unreadable = _parsed_requirements(tuple(carried.values()))
    findings.extend(unreadable)
    environment = target.marker_environment()
    requested = _requested_extras(requirements, environment)
    for name, parsed in requirements.items():
        owner = _shown(carried[name].name)
        for requirement in parsed:
            if not _applies(requirement, environment, requested[name]):
                continue
            required = canonicalize_name(requirement.name)
            specifier = str(requirement.specifier) or "any version"
            if required in provided.versions:
                version = provided.versions[required]
                if not _satisfies(version, requirement):
                    message = (
                        f"the carried library {owner} requires {_shown(requirement.name)} {specifier}, "
                        f"and Sync provides version {version}"
                    )
                    findings.append(LibraryFinding(_VERSION, message))
            elif required in carried:
                version = carried[required].version
                if not _satisfies(version, requirement):
                    message = (
                        f"the carried library {owner} requires {_shown(requirement.name)} {specifier}, "
                        f"and the file carries version {_shown(version)}"
                    )
                    findings.append(LibraryFinding(_VERSION, message))
            else:
                message = (
                    f"the carried library {owner} requires {_shown(requirement.name)} {specifier}, "
                    "which Sync does not provide and the file does not carry"
                )
                findings.append(LibraryFinding(_MISSING, message))
    return findings


def libraries_not_required(
    view: ArchiveView,
    root: str,
    target: Target,
    *,
    also_required: Mapping[str, Sequence[Requirement]] | None = None,
) -> tuple[str, ...]:
    """Return the carried libraries that the carried library ``root`` does not require, sorted by name.

    A library is required when a requirement of ``root`` that applies on the target names it, or a
    requirement of a library that is required. The requirements are those that the ``METADATA``
    members of the file state, read as the checks of registration read them, with the extras that
    each requirement asks for.

    ``also_required`` holds requirements for libraries that the file does not carry, by normalized
    name. When a required library requires such a library, these requirements count too. The build
    command gives the requirements that a lock records for a library that Sync provides, because
    the file does not hold the ``METADATA`` of that library.

    This is no check of registration: a file is not refused for a library that nothing requires.
    The build command uses it to refuse a lock that puts such a library into a file.
    """
    carried = {library.key: library for library in _carried_libraries(view)}
    requirements, _ = _parsed_requirements(tuple(carried.values()))
    for name, stated in (also_required or {}).items():
        requirements.setdefault(name, list(stated))
    environment = target.marker_environment()
    requested: dict[str, set[str]] = {canonicalize_name(root): {""}}
    pending = [canonicalize_name(root)]
    while pending:
        name = pending.pop()
        for requirement in requirements.get(name, ()):
            if not _applies(requirement, environment, requested[name]):
                continue
            required = canonicalize_name(requirement.name)
            extras = {canonicalize_name(extra) for extra in requirement.extras} | set(requirement.extras) | {""}
            wanted = requested.setdefault(required, set())
            if not extras <= wanted:
                wanted.update(extras)
                pending.append(required)
    return tuple(sorted(library.name for key, library in carried.items() if key not in requested))


def check_stored_libraries(stored: str, provided: ProvidedLibraries, target: Target) -> tuple[LibraryFinding, ...]:
    """Run the checks on libraries and requirements from the stored JSON alone.

    ``stored`` is what :func:`stored_libraries` returned when the adapter version was registered.
    The result tells whether the adapter version can run with the provided libraries of this Sync
    release: ``adapter-library-provided``, ``adapter-library-version`` and
    ``adapter-library-missing``.

    Raises:
        ValueError: ``stored`` is not what :func:`stored_libraries` writes.
    """
    return _distinct(_requirement_findings(_libraries_of_stored(stored), provided, target))


# --- The member rules and check 3 ----------------------------------------------------------------


def _module_path_exists(module: str, members: frozenset[str]) -> bool:
    path = module.replace(".", "/")
    return f"{path}.py" in members or f"{path}/__init__.py" in members


def _entry_modules(declaration: AdapterFileDeclaration) -> tuple[str, ...]:
    modules = {declaration.entry.adapter.partition(":")[0], declaration.entry.model.partition(":")[0]}
    return tuple(sorted(modules))


def adapter_packages(declaration: AdapterFileDeclaration) -> frozenset[str]:
    """Return the top-level packages that ``entry`` names: the package of the adapter."""
    return frozenset(module.partition(".")[0] for module in _entry_modules(declaration))


def _metadata_findings(view: ArchiveView) -> list[LibraryFinding]:
    """Refuse a ``*.dist-info`` that cannot account for a library, and an adapter entry point."""
    findings: list[LibraryFinding] = []
    for distribution in view.distributions:
        directory = _shown(distribution.directory)
        if not distribution.name or not distribution.version:
            message = f"{directory} has no METADATA file that states a name and a version"
            findings.append(LibraryFinding(_UNEXPECTED, message))
        if distribution.record is None:
            findings.append(LibraryFinding(_UNEXPECTED, f"{directory} has no RECORD file"))
        if ADAPTER_ENTRY_POINT_GROUP in distribution.entry_point_groups:
            message = f"{directory} declares an entry point in the group {ADAPTER_ENTRY_POINT_GROUP}"
            findings.append(LibraryFinding(_UNEXPECTED, message))
    if view.record_mismatches:
        # A worker takes the SHA-256 of an unpacked file from `RECORD` (research R24), so a line
        # that differs from its member would let other content pass the check of the copy.
        message = (
            "a RECORD file of the file states a SHA-256 that differs from the content of the member: "
            f"{_shown_names(view.record_mismatches)}"
        )
        findings.append(LibraryFinding(_RECORD_MISMATCH, message))
    return findings


def _member_findings(view: ArchiveView, declaration: AdapterFileDeclaration) -> list[LibraryFinding]:
    """Apply the member rules of R3: startup files, and members that nothing accounts for."""
    findings: list[LibraryFinding] = []
    startup = [
        member
        for member in view.members
        if member.endswith(".pth")
        or top_level_name(member) in STARTUP_MODULES
        or member.rsplit("/", 1)[-1].split(".", 1)[0] in STARTUP_MODULES
    ]
    if startup:
        message = f"the file holds a file that Python would run or import by itself: {_shown_names(startup)}"
        findings.append(LibraryFinding(_UNEXPECTED, message))
    # Python imports byte code in place of source, and nothing checks the byte code against the
    # source that a reviewer reads; a build writes none.
    byte_code = [
        member
        for member in view.members
        if member.endswith(BYTE_CODE_SUFFIXES) or BYTE_CODE_DIRECTORY in member.split("/")[:-1]
    ]
    if byte_code:
        message = f"the file holds Python byte code or a __pycache__ directory: {_shown_names(byte_code)}"
        findings.append(LibraryFinding(_UNEXPECTED, message))

    listed: set[str] = set()
    for distribution in view.distributions:
        listed.update(distribution.record or ())
    packages = adapter_packages(declaration)
    unexpected = [
        member
        for member in view.members
        if member != DECLARATION_FILE_NAME
        and member not in listed
        and not member.partition("/")[0].endswith(DIST_INFO_SUFFIX)
        and top_level_name(member) not in packages
    ]
    if unexpected:
        message = (
            "the file holds a member that is not the declaration, a file of the adapter's package, "
            f"or a file that the RECORD of a carried library lists: {_shown_names(unexpected)}"
        )
        findings.append(LibraryFinding(_UNEXPECTED, message))
    return findings


def _collision_findings(view: ArchiveView, provided: ProvidedLibraries) -> list[LibraryFinding]:
    """Run check 3 of R3 on the top-level module names of the file."""
    names: dict[str, list[str]] = {}
    for member in view.members:
        name = top_level_name(member)
        if name is None and "/" not in member and member.endswith(BYTE_CODE_SUFFIXES):
            # Python imports a byte code file at the root as a module, as it does a source file.
            name = member.split(".", 1)[0]
        if name is not None:
            names.setdefault(name, []).append(member)
    findings: list[LibraryFinding] = []
    for name in sorted(names):
        if name in SYNC_MODULES:
            reason = "is a module of Sync"
        elif name in provided.regular_modules:
            reason = "is a module that a library of Sync provides"
        elif name in sys.stdlib_module_names:
            reason = "is a module of the Python standard library"
        else:
            reason = None
        if reason is not None:
            findings.append(LibraryFinding(_COLLISION, f"the top-level module {_shown(name)} of the file {reason}"))
            continue
        provided_paths = provided.namespace_paths.get(name)
        if provided_paths is None:
            continue
        # A module or a package with an `__init__.py` found later on the import path replaces a
        # namespace package, so the file may add to the namespace and may not make it a regular
        # package or a module.
        shared = [
            member
            for member in names[name]
            if member in provided_paths or member == f"{name}/__init__.py" or "/" not in member
        ]
        if shared:
            message = (
                f"the file holds a path below the namespace package {_shown(name)} that a library of Sync "
                f"installs, or makes it a regular package or a module: {_shown_names(shared)}"
            )
            findings.append(LibraryFinding(_COLLISION, message))
    return findings


def source_module_findings(members: Sequence[str], provided: ProvidedLibraries) -> tuple[LibraryFinding, ...]:
    """Run the check of the module names on the files of a stored source, as data (FR-015).

    A top-level module of the source must not have the name of a module of Sync, of a library
    that Sync provides, or of the standard library. The install from an adapter source runs it
    before it reads the package index; the installed directory of a worker is checked with
    :func:`check_libraries`.
    """
    view = ArchiveView(members=tuple(sorted(members)), declaration=None, distributions=(), unpacked_bytes=0)
    return _distinct(_collision_findings(view, provided))


def _compiled_code_findings(view: ArchiveView, declaration: AdapterFileDeclaration) -> list[LibraryFinding]:
    """Refuse compiled code in the package of the adapter (FR-067).

    A file of the package of the adapter is a member below a top-level package that ``entry``
    names, the rule of the member check. An adapter with compiled code of its own is not supported
    in 3.0; compiled code in a carried library is accepted.
    """
    packages = adapter_packages(declaration)
    compiled = [
        member for member in view.members if member.endswith(COMPILED_SUFFIXES) and top_level_name(member) in packages
    ]
    if not compiled:
        return []
    message = (
        "the package of the adapter holds compiled code, and an adapter with compiled code of its own "
        f"is not supported: {_shown_names(compiled)}"
    )
    return [LibraryFinding(_COMPILED_CODE, message)]


def _entry_findings(view: ArchiveView, declaration: AdapterFileDeclaration) -> list[LibraryFinding]:
    members = frozenset(view.members)
    return [
        LibraryFinding(
            _ENTRY, f"the module {_shown(module)} that the declaration field 'entry' names is not in the file"
        )
        for module in _entry_modules(declaration)
        if not _module_path_exists(module, members)
    ]


# --- The tag rule of R4 --------------------------------------------------------------------------


def _is_pure(tags: frozenset[Tag]) -> bool:
    return all(tag.platform == PURE_PLATFORM for tag in tags)


def _tag_findings(view: ArchiveView, target: Target) -> tuple[tuple[str, str] | None, list[LibraryFinding]]:
    """Derive the tag and the platform of the file, and refuse a library that the target cannot load.

    Returns the derived ``(python_tag, platform)``, or ``None`` when the file gives no one answer.
    """
    findings: list[LibraryFinding] = []
    supported = target.supported_tags
    compiled_platforms: set[str] = set()
    derivable = True
    for distribution in view.distributions:
        library = _shown(distribution.name or distribution.directory)
        if not distribution.wheel_tags:
            derivable = False
            message = f"the carried library {library} has no WHEEL file that states a tag"
            findings.append(LibraryFinding(_PLATFORM, message))
            continue
        tags: frozenset[Tag] = frozenset().union(*(parse_tag(text) for text in distribution.wheel_tags))
        if tags.isdisjoint(supported):
            message = (
                f"the carried library {library} states the tags {_shown_names(distribution.wheel_tags)}, "
                f"and none of them is one that {target.python_tag} on {target.platform} supports"
            )
            findings.append(LibraryFinding(_PLATFORM, message))
        if _is_pure(tags):
            continue
        machines = {machine for machine in _OLDEST_GLIBC_MINOR for tag in tags if tag.platform.endswith(f"_{machine}")}
        if len(machines) == 1:
            compiled_platforms.add(f"linux_{machines.pop()}")
        else:
            # Not a platform of the Sync image. The finding above names the tags.
            derivable = False
    if len(compiled_platforms) > 1:
        derivable = False
        message = f"the file carries compiled libraries for two platforms: {', '.join(sorted(compiled_platforms))}"
        findings.append(LibraryFinding(_PLATFORM, message))
    if not derivable:
        return None, findings
    if compiled_platforms:
        return (target.python_tag, compiled_platforms.pop()), findings
    compiled_members = [member for member in view.members if member.endswith(COMPILED_SUFFIXES)]
    if compiled_members:
        message = (
            f"the file holds compiled code and no carried library states a platform: {_shown_names(compiled_members)}"
        )
        findings.append(LibraryFinding(_PLATFORM, message))
        return None, findings
    return (PURE_PYTHON_TAG, PURE_PLATFORM), findings


def derived_tags(view: ArchiveView, target: Target) -> tuple[str, str] | None:
    """Return the ``python_tag`` and the ``platform`` that the carried libraries of a file give.

    ``("py3", "any")`` when every ``WHEEL`` file states a pure tag. Otherwise the interpreter tag
    of the target and the one platform of the compiled libraries. ``None`` when the file gives no
    one answer: a library with no ``WHEEL`` file, two compiled platforms, or compiled code that no
    library accounts for. :func:`check_libraries` reports the cause.
    """
    return _tag_findings(view, target)[0]


def _platform_findings(view: ArchiveView, declaration: AdapterFileDeclaration, target: Target) -> list[LibraryFinding]:
    derived, findings = _tag_findings(view, target)
    declared = (declaration.python_tag, declaration.platform)
    if derived is not None and derived != declared:
        message = (
            f"the declaration states the tag {_shown(declared[0])} and the platform {_shown(declared[1])}, "
            f"and the carried libraries give {derived[0]} and {derived[1]}"
        )
        findings.append(LibraryFinding(_PLATFORM, message))
    elif derived is not None and derived[1] != PURE_PLATFORM and derived != (target.python_tag, target.platform):
        message = (
            f"the file is for {derived[0]} on {derived[1]}, and this Sync runs {target.python_tag} on {target.platform}"
        )
        findings.append(LibraryFinding(_PLATFORM, message))
    return findings


def check_sync_versions(declaration: AdapterFileDeclaration, sync_version: str) -> tuple[LibraryFinding, ...]:
    """Check that the declaration field ``sync_versions`` includes one Sync version.

    ``sync_version`` is the version of the Sync release that checks the file:
    :attr:`ProvidedLibraries.sync_version`. A pre-release is a version like any other here, as it is
    for the requirements of a carried library. The result is empty, or holds one finding with the
    code ``adapter-sync-version-unsupported`` that names both.
    """
    try:
        included = SpecifierSet(declaration.sync_versions).contains(Version(sync_version), prereleases=True)
    except (InvalidSpecifier, InvalidVersion):
        included = False
    if included:
        return ()
    message = (
        f"the declaration states the Sync versions {_shown(declaration.sync_versions)}, "
        f"and this Sync has the version {_shown(sync_version)}"
    )
    return (LibraryFinding(_SYNC_VERSION, message),)


def _distinct(findings: Iterable[LibraryFinding]) -> tuple[LibraryFinding, ...]:
    """Return the findings once each, in the order they were found."""
    return tuple(dict.fromkeys(findings))


def check_libraries(
    view: ArchiveView, declaration: AdapterFileDeclaration, provided: ProvidedLibraries, target: Target
) -> tuple[LibraryFinding, ...]:
    """Run every check of the contract that needs the provided libraries or the target.

    The file is accepted when the result is empty. Each finding has one of these codes:
    ``adapter-library-provided``, ``adapter-library-version``, ``adapter-library-missing``,
    ``adapter-module-collision``, ``adapter-file-unexpected-member``, ``adapter-file-record-mismatch``,
    ``adapter-compiled-code-not-supported``, ``adapter-platform-mismatch`` and ``adapter-entry-outside-file``.
    Registration and the build command refuse on any finding.

    ``adapter-compiled-code-not-supported`` comes first: the refusal takes the code of the first
    finding, and a file whose adapter package holds compiled code may also give a platform finding.
    """
    return _distinct(
        [
            *_compiled_code_findings(view, declaration),
            *_metadata_findings(view),
            *_member_findings(view, declaration),
            *_requirement_findings(_carried_libraries(view), provided, target),
            *_collision_findings(view, provided),
            *_platform_findings(view, declaration, target),
            *_entry_findings(view, declaration),
        ]
    )
