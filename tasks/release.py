"""Release tasks: keep the root `docker-compose.yml` pinned to the release version.

Every Sync-image service in the root Compose file, `prefect-server` included, names
its image as
`${INFRAHUB_SYNC_DOCKER_IMAGE:-registry.opsmill.io/opsmill/infrahub-sync}:${VERSION:-X}`.
Every other image, PostgreSQL and the Silo object store, is a third-party digest pin
that these tasks never rewrite.
`update-docker-compose` rewrites `X` on those lines, and `validate-docker-compose`
refuses a file where any of them names another version. Both edit or read the file
as text, line by line, so comments, ordering and third-party pins stay byte-for-byte.
Both also refuse an `image:` line that references the Sync image in any other form,
such as a hard-coded tag or `:latest`, rather than skip it.

The package ships a byte-equal copy of the root file,
`infrahub_sync/testcontainers/docker-compose.yml`, which the end-to-end test class
starts. Run without `--docker-file`, `update-docker-compose` writes the pinned root
file over that copy too, and `validate-docker-compose` also refuses a copy that differs
from the root file. With `--docker-file`, both tasks act on that one file only.

Unlike infrahub, which bumps only for stable releases, this runs for pre-releases
too: every tag in this repository publishes an image of the same version.
"""

from __future__ import annotations

import importlib
import json
import re
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog
from invoke import Context, task
from invoke.exceptions import Exit
from packaging.version import InvalidVersion, Version

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive
from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.adapter_files.git_references import reference_refusal
from infrahub_sync.adapter_files.libraries import (
    ProvidedLibraries,
    check_sync_versions,
    parse_provided_libraries,
    stored_libraries,
    target_of,
)
from infrahub_sync.adapter_files.names import parse_image_adapter_files
from infrahub_sync.service.adapter_health import SYNC_VERSION_CAUSE, library_causes

from .utils import REPO_BASE

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

log = structlog.get_logger(__name__)

DOCKER_COMPOSE_FILE = REPO_BASE / "docker-compose.yml"
# The copy the Python package ships for `infrahub_sync.testcontainers`; always byte-equal to the root file.
PACKAGED_COMPOSE_FILE = REPO_BASE / "infrahub_sync" / "testcontainers" / "docker-compose.yml"
# Only a line carrying this is a Sync image line; any other `${VERSION:-...}` is left alone.
SYNC_IMAGE_MARKER = "registry.opsmill.io/opsmill/infrahub-sync}:${VERSION:-"
# Any `image:` value that names the Sync image, in whatever form.
SYNC_IMAGE_REFERENCE = re.compile(r"^\s*(?:-\s*)?image:.*opsmill/infrahub-sync")
# The one form the tasks pin, optionally quoted and followed by a comment.
PINNED_SYNC_IMAGE = re.compile(
    r"^\s*(?:-\s*)?image:\s*(?P<quote>[\"']?)"
    r"\$\{INFRAHUB_SYNC_DOCKER_IMAGE:-registry\.opsmill\.io/opsmill/infrahub-sync\}"
    r":\$\{VERSION:-(?P<version>[^}\s\"']+)\}(?P=quote)\s*(?:#.*)?$"
)


def _canonical(version: str) -> str:
    """Return `version` if it is a canonical PEP 440 version, or stop the task.

    `v3.0.0` and `3.0.0-alpha6` parse, but they are not the string the image is tagged with,
    so only the normalized spelling is accepted rather than silently rewritten.
    """
    try:
        parsed = Version(version)
    except InvalidVersion:
        msg = f"'{version}' is not a valid PEP 440 version."
        raise Exit(msg, code=1) from None
    if str(parsed) != version:
        msg = f"'{version}' is not in canonical form; the release tag would be '{parsed}'."
        raise Exit(msg, code=1)
    if parsed.epoch or parsed.local is not None:
        msg = f"'{version}' carries an epoch or a local part, which a Docker image tag cannot hold."
        raise Exit(msg, code=1)
    return version


def _compose_path(docker_file: str | None) -> Path:
    path = Path(docker_file) if docker_file else DOCKER_COMPOSE_FILE
    if not path.is_file():
        msg = f"{path} does not exist."
        raise Exit(msg, code=1)
    return path


def _packaged_copy(docker_file: str | None, packaged_file: str | None) -> Path | None:
    """Return the packaged copy to keep in step, or None when the task acts on one named file."""
    if packaged_file:
        return Path(packaged_file)
    return None if docker_file else PACKAGED_COMPOSE_FILE


def _sync_image_pins(path: Path, lines: list[str]) -> list[tuple[int, re.Match[str]]]:
    """Return `(line index, pinned-form match)` for every Sync image line.

    The match's `version` group is the pinned version and its span is what the
    update rewrites. Stops the task when a line references the Sync image as its
    `image:` but not in pinned form, listing every such line: skipping it would
    leave it unpinned.
    """
    pins = []
    malformed = []
    for index, line in enumerate(lines):
        if not SYNC_IMAGE_REFERENCE.match(line):
            continue
        # Only the line ending is stripped, so the match's offsets index `line` itself.
        match = PINNED_SYNC_IMAGE.match(line.rstrip("\r\n"))
        if match:
            pins.append((index, match))
        else:
            malformed.append(f"line {index + 1}: {line.strip()}")
    if malformed:
        log.error("compose_image_line_not_pinned", file=str(path), offending=malformed)
        msg = (
            f"{path} references the Sync image outside the pinned form "
            f"'${{INFRAHUB_SYNC_DOCKER_IMAGE:-registry.opsmill.io/opsmill/infrahub-sync}}:${{VERSION:-X}}':\n  "
            + "\n  ".join(malformed)
        )
        raise Exit(msg, code=1)
    return pins


def _require_pins(path: Path, lines: list[str]) -> list[tuple[int, re.Match[str]]]:
    pins = _sync_image_pins(path, lines)
    if not pins:
        msg = f"{path} has no Sync image line containing '{SYNC_IMAGE_MARKER}'."
        raise Exit(msg, code=1)
    return pins


@task(
    help={
        "version": "Release version to pin, in canonical PEP 440 form (for example 3.0.0a6).",
        "docker_file": "Compose file to edit (default: the repository's root docker-compose.yml).",
        "packaged_file": (
            "Copy to overwrite with the pinned file (default: the packaged copy, "
            "infrahub_sync/testcontainers/docker-compose.yml, unless --docker-file is given)."
        ),
    }
)
def update_docker_compose(
    context: Context,  # noqa: ARG001  # pylint: disable=unused-argument
    version: str,
    docker_file: str | None = None,
    packaged_file: str | None = None,
) -> None:
    """Pin every Sync image line of the root Compose file to `version`, and copy it over the packaged copy."""
    version = _canonical(version)
    path = _compose_path(docker_file)
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    pins = _require_pins(path, lines)

    for index, match in pins:
        start, end = match.span("version")
        lines[index] = lines[index][:start] + version + lines[index][end:]

    changed = [index + 1 for index, match in pins if match["version"] != version]
    if changed:
        path.write_text("".join(lines), encoding="utf-8")
    log.info("compose_image_pinned", file=str(path), version=version, sync_lines=len(pins), changed_lines=changed)

    copy = _packaged_copy(docker_file, packaged_file)
    if copy is not None and (not copy.is_file() or copy.read_bytes() != path.read_bytes()):
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(path.read_bytes())
        log.info("compose_packaged_copy_written", file=str(copy), source=str(path))


@task(
    help={
        "version": "Release version every Sync image line must pin.",
        "docker_file": "Compose file to check (default: the repository's root docker-compose.yml).",
        "packaged_file": (
            "Copy that must be byte-equal to the checked file (default: the packaged copy, "
            "infrahub_sync/testcontainers/docker-compose.yml, unless --docker-file is given)."
        ),
    }
)
def validate_docker_compose(
    context: Context,  # noqa: ARG001  # pylint: disable=unused-argument
    version: str,
    docker_file: str | None = None,
    packaged_file: str | None = None,
) -> None:
    """Refuse a Compose file whose Sync image lines pin anything but `version`, or whose packaged copy differs."""
    path = _compose_path(docker_file)
    pins = _require_pins(path, path.read_text(encoding="utf-8").splitlines())

    offending = [f"line {index + 1}: pins {match['version']}" for index, match in pins if match["version"] != version]
    if offending:
        log.error("compose_image_pin_mismatch", file=str(path), expected=version, offending=offending)
        msg = f"{path} does not pin every Sync image to {version}:\n  " + "\n  ".join(offending)
        raise Exit(msg, code=1)

    copy = _packaged_copy(docker_file, packaged_file)
    if copy is not None and (not copy.is_file() or copy.read_bytes() != path.read_bytes()):
        log.error("compose_packaged_copy_differs", file=str(copy), source=str(path))
        msg = f"{copy} is not byte-equal to {path}; run release.update-docker-compose to copy it."
        raise Exit(msg, code=1)
    log.info("compose_image_pin_valid", file=str(path), version=version, sync_lines=len(pins))


# --- The release of one maintained adapter (spec 031, FR-047) and the adapter section of a Sync release (decision K)

# The release tag of one adapter: `adapters/<name>/<version>`, for example `adapters/netbox/1.5.0`. It never
# starts with a digit, so the bare tags of Sync (`3.0.0`) and the tags of the adapters are told apart by
# their first character, and the reference rule of an adapter source accepts it (`git_references.py`).
ADAPTER_TAG_PREFIX = "adapters/"
ADAPTER_PACKAGE_PREFIX = "infrahub-sync-"
ADAPTER_DECLARATION_FILE = "infrahub-sync-adapter.json"
ADAPTER_PROJECTS = REPO_BASE / "adapters"
PROVIDED_LIBRARIES_FILE = REPO_BASE / "infrahub_sync" / "provided_libraries.json"
# The processor type whose target checks a released file: a `py3-any` file runs on both, and a file with
# compiled libraries carries the same library versions for each processor type, from the same lock.
_MACHINE_OF_PLATFORM = {"any": "x86_64", "linux_x86_64": "x86_64", "linux_aarch64": "aarch64"}
ADAPTER_NOTES_HEADING = "## Maintained adapters"


def adapter_release_tag(name: str, version: str) -> str:
    """Return the release tag of one adapter version: `adapters/<name>/<version>`."""
    return f"{ADAPTER_TAG_PREFIX}{name}/{version}"


def _toml_reader() -> Any | None:  # noqa: ANN401 -- the module tomllib, or tomli on Python 3.10
    """Return the module that reads TOML, or None when this interpreter has none, as `adapter_files.lock` does."""
    for name in ("tomllib", "tomli"):
        with suppress(ModuleNotFoundError):
            return importlib.import_module(name)
    return None


def _version_refusal(version: str) -> str | None:
    """Return why `version` cannot be the version of an adapter release, or None."""
    try:
        parsed = Version(version)
    except InvalidVersion:
        return f"'{version}' is not a valid PEP 440 version."
    if str(parsed) != version or parsed.epoch or parsed.local is not None or parsed.dev is not None:
        return (
            f"'{version}' is not a canonical PEP 440 version without an epoch, a local part or a development "
            "part: the image gives its own files the development version `<version>.dev0+g<checksum>`."
        )
    return None


def _project_refusal(name: str, version: str, directory: Path) -> str | None:
    """Return why the project in `directory` does not state the package, the name and the version, or None."""
    reader = _toml_reader()
    if reader is None:
        return "the check of an adapter release needs tomllib (Python 3.11 or later) or tomli to read pyproject.toml."
    project = reader.loads((directory / "pyproject.toml").read_text(encoding="utf-8")).get("project", {})
    declaration = json.loads((directory / ADAPTER_DECLARATION_FILE).read_text(encoding="utf-8"))
    stated = {
        "pyproject.toml [project] name": (project.get("name"), f"{ADAPTER_PACKAGE_PREFIX}{name}"),
        "pyproject.toml [project] version": (project.get("version"), version),
        f"{ADAPTER_DECLARATION_FILE} name": (declaration.get("name"), name),
        f"{ADAPTER_DECLARATION_FILE} version": (declaration.get("version"), version),
    }
    wrong = [
        f"{field} is {value!r}, not {expected!r}" for field, (value, expected) in stated.items() if value != expected
    ]
    return f"adapters/{name}: " + "; ".join(wrong) + "." if wrong else None


def _adapter_release_refusal(name: str, version: str, projects: Path) -> str | None:
    """Return why `version` of the adapter `name` cannot be released from `projects`, or None."""
    directory = projects / name
    if "/" in name or not (directory / "pyproject.toml").is_file():
        return f"'{name}' is not an adapter project under adapters/."
    refusal = _version_refusal(version) or _project_refusal(name, version, directory)
    if refusal is None and (reference := reference_refusal(adapter_release_tag(name, version))) is not None:
        refusal = f"the tag {adapter_release_tag(name, version)!r} is refused as a reference of an adapter source: {reference}"
    return refusal


@task(
    help={
        "adapter": "Name of the adapter project under adapters/, for example netbox.",
        "version": "Version to release; it must equal the version of the project and of its declaration.",
        "output": "File that the lines tag=<tag> and prerelease=<true|false> are appended to (GITHUB_OUTPUT).",
    }
)
def check_adapter_release(
    context: Context,  # noqa: ARG001  # pylint: disable=unused-argument
    adapter: str,
    version: str,
    output: str | None = None,
) -> None:
    """Refuse an adapter release whose name is not a project of adapters/ or whose version is not the project's."""
    refusal = _adapter_release_refusal(adapter, version, ADAPTER_PROJECTS)
    if refusal is not None:
        log.error("adapter_release_refused", adapter=adapter, version=version, reason=refusal)
        raise Exit(refusal, code=1)
    lines = f"tag={adapter_release_tag(adapter, version)}\nprerelease={str(Version(version).is_prerelease).lower()}\n"
    if output:
        with Path(output).open("a", encoding="utf-8") as handle:
            handle.write(lines)
    log.info("adapter_release_checked", adapter=adapter, version=version, tag=adapter_release_tag(adapter, version))


@dataclass(frozen=True)
class RefusedAdapterVersion:
    """A released adapter version that a run under this Sync release refuses, with the causes of the refusal."""

    name: str
    version: str
    causes: tuple[str, ...]


# The image gives each of its files the version `<project version>.dev0+g<checksum>` (`adapter_files.image`).
IMAGE_VERSION_MARK = ".dev0+g"


def _is_image_build(version: str, project_version: str) -> bool:
    """Return whether `version` is the version that the image build gives to a file of `project_version`."""
    before, mark, checksum = version.partition(IMAGE_VERSION_MARK)
    return bool(mark and checksum) and before == project_version


def image_list_refusal(lists: Mapping[str, Path], projects: Path) -> str | None:
    """Return why the adapter lists of the image are not those of the adapter projects in `projects`, or None.

    Each list must name every project, and no other adapter, with a version that the image build gives to
    the version of the project. A list of the image of another Sync release states another adapter set or
    another version as soon as one adapter changed.
    """
    reader = _toml_reader()
    if reader is None:
        return "the check of the adapter lists needs tomllib (Python 3.11 or later) or tomli to read pyproject.toml."
    expected = {
        path.parent.name: reader.loads(path.read_text(encoding="utf-8"))["project"]["version"]
        for path in sorted(projects.glob("*/pyproject.toml"))
    }
    wrong: list[str] = []
    for platform, path in sorted(lists.items()):
        listed = {file.name: file.version for file in parse_image_adapter_files(path.read_bytes())}
        if set(listed) != set(expected):
            wrong.append(f"the list of {platform} names {sorted(listed)}, and adapters/ holds {sorted(expected)}")
        wrong.extend(
            f"the list of {platform} states {name} {version}, which is not a build of version {expected[name]}"
            for name, version in sorted(listed.items())
            if name in expected and not _is_image_build(version, expected[name])
        )
    return "; ".join(wrong) + "." if wrong else None


def image_adapter_versions(lists: Mapping[str, Path]) -> dict[str, dict[str, str]]:
    """Return, for each adapter that the image carries, its version for each processor type.

    `lists` maps a processor type of the image (`linux/amd64`) to the `image_adapters.json` that the image
    of that processor type holds.
    """
    versions: dict[str, dict[str, str]] = {}
    for platform, path in sorted(lists.items()):
        for file in parse_image_adapter_files(path.read_bytes()):
            versions.setdefault(file.name, {})[platform] = file.version
    return versions


def refused_adapter_versions(files: Iterable[Path], provided: ProvidedLibraries) -> list[RefusedAdapterVersion]:
    """Return each version among the adapter files `files` that a run under the release of `provided` refuses.

    The rule is the one of a run and of the health check (`adapter_health.version_causes`): the declaration
    does not include the Sync version, or the carried libraries require a library version that the release
    does not provide.

    Raises:
        AdapterFileError: a file is not an adapter file.
        AdapterDeclarationError: the declaration of a file is not valid.
    """
    causes: dict[tuple[str, str], dict[str, None]] = {}
    for path in sorted(files):
        view = read_archive(path, DEFAULT_ARCHIVE_LIMITS)
        declaration = parse_declaration(view.declaration)
        found = causes.setdefault((declaration.name, declaration.version), {})
        if check_sync_versions(declaration, provided.sync_version):
            found[SYNC_VERSION_CAUSE] = None
        target = target_of(provided, _MACHINE_OF_PLATFORM.get(declaration.platform, "x86_64"))
        found.update(dict.fromkeys(library_causes(stored_libraries(view), provided, target)))
    return [
        RefusedAdapterVersion(name=name, version=version, causes=tuple(found))
        for (name, version), found in sorted(causes.items(), key=lambda item: (item[0][0], Version(item[0][1])))
        if found
    ]


def adapter_notes(image: Mapping[str, Mapping[str, str]], refused: Sequence[RefusedAdapterVersion]) -> str:
    """Return the section of the release notes that names the adapter versions of the image and the refused ones."""
    lines = [
        ADAPTER_NOTES_HEADING,
        "",
        "The image of this release carries these adapter versions, which `/opt/infrahub-sync/image_adapters.json` lists:",
        "",
    ]
    for name in sorted(image):
        by_platform = image[name]
        if len(set(by_platform.values())) == 1:
            lines.append(f"- `{name}` {next(iter(by_platform.values()))}")
        else:
            shown = ", ".join(f"{version} ({platform})" for platform, version in sorted(by_platform.items()))
            lines.append(f"- `{name}` {shown}")
    if not image:
        lines.append("- None.")
    lines += ["", "### Released adapter versions that this release no longer runs", ""]
    if refused:
        lines += [
            "A run that uses one of these versions is refused under this release. When one of them is the active",
            "version of an adapter, install or activate another version before the upgrade, or let the start",
            "activate the version of the image.",
            "",
        ]
        lines += [
            f"- `{item.name}` {item.version}: {', '.join(f'`{cause}`' for cause in item.causes)}" for item in refused
        ]
    else:
        lines.append("This release runs every adapter version that an adapter release published.")
    return "\n".join(lines) + "\n"


@task(
    iterable=["image_list"],
    help={
        "image_list": "<processor type>=<path> of the image_adapters.json of the image for that processor type. Repeat it.",
        "released": "Directory that holds the files attached to the adapter releases, searched recursively.",
        "provided": "provided_libraries.json of the Sync release (default: infrahub_sync/provided_libraries.json).",
        "output": "File that the section of the release notes is written to.",
    },
)
def adapter_notes_section(
    context: Context,  # noqa: ARG001  # pylint: disable=unused-argument
    image_list: list[str],
    released: str,
    output: str,
    provided: str | None = None,
) -> None:
    """Write the section of the Sync release notes that names the adapter versions of the image (decision K)."""
    lists: dict[str, Path] = {}
    for item in image_list:
        platform, separator, path = item.partition("=")
        if not separator or not platform or not path:
            msg = f"--image-list takes <processor type>=<path>, not {item!r}."
            raise Exit(msg, code=1)
        lists[platform] = Path(path)
    if not lists:
        msg = "--image-list names no image_adapters.json."
        raise Exit(msg, code=1)
    refusal = image_list_refusal(lists, ADAPTER_PROJECTS)
    if refusal is not None:
        log.error("image_adapter_list_refused", reason=refusal)
        raise Exit(refusal, code=1)
    provided_libraries = parse_provided_libraries(
        (Path(provided) if provided else PROVIDED_LIBRARIES_FILE).read_bytes()
    )
    files = sorted(Path(released).rglob("*.adapter.zip"))
    refused = refused_adapter_versions(files, provided_libraries)
    Path(output).write_text(adapter_notes(image_adapter_versions(lists), refused), encoding="utf-8")
    log.info("adapter_notes_written", output=output, released_files=len(files), refused=len(refused))
