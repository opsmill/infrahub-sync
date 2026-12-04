"""Build the adapter files that the Sync image carries, and write their list.

``dev/specs/031-registered-adapters/research.md`` (R8, R15) gives the decision, and
``contracts/adapter-file.md`` states the list, ``image_adapters.json``.

:func:`build_image_adapter_files` builds each adapter project of a directory, and writes the name,
the version and the SHA-256 of each file into the list. The build of the image writes the list to
``/opt/infrahub-sync/image_adapters.json`` only, and a start installs or adds a file of the image
only when that list holds its SHA-256 (FR-032a; decision 4 of 2026-11-30).

Each project is built with the one build code (:func:`infrahub_sync.adapter_files.build.build_adapter_file`,
FR-081), for the processor type that the caller names: the stage ``adapter-files`` of
``development/Dockerfile`` names the processor type of the image that it builds, so the image of each
processor type carries the files of that processor type. The caller names the package indexes; the
image stage, ``invoke adapters.build-all`` and CI pass :data:`URLLIB3_FUTURE_ISOLATION_INDEX` as an
additional index, from which the lock of ``ipfabricsync`` takes ``urllib3-future`` (FR-082).

Each file gets a development version, ``<version of the project>.dev0+g<eight characters>``. The
eight characters are the first ones of the SHA-256 of the file that the project gives with its own
version. The project is built once: the file of the image is that file, with the development
version in its declaration and every other member unchanged
(:func:`infrahub_sync.adapter_files.build.replace_version`). A project with the same source therefore
gives the same version and the same bytes at each build, and a project with changed source gives
another version. A deployment that starts an image
built from changed source registers a new adapter version, and never meets the refusal
``adapter-version-exists`` for a version that it registered from an earlier image.

Both the invoke task ``adapters.build-all`` and ``development/Dockerfile`` run this module. The
Sync image does not hold ``invoke``, so ``development/Dockerfile`` runs
``python -m infrahub_sync.adapter_files.image``.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

from packaging.version import InvalidVersion, Version

from infrahub_sync.adapter_files.build import (
    PLATFORMS,
    PUBLIC_PACKAGE_INDEX,
    AdapterBuildError,
    build_adapter_file,
    replace_version,
)
from infrahub_sync.adapter_files.names import IMAGE_ADAPTERS_LIST, ImageAdapterFile, image_adapters_document

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub_sync.adapter_files.libraries import ProvidedLibraries

DIGEST_CHARACTERS: Final = 8
URLLIB3_FUTURE_ISOLATION_INDEX: Final = "https://jawah.github.io/urllib3.future/isolation/simple/"
"""The package index of ``urllib3-future`` with the local version ``+isolation``, which the lock of
``ipfabricsync`` names. The image stage, ``invoke adapters.build-all`` and CI pass it as an additional
index (FR-082); a project cannot name an index (FR-066)."""


def adapter_projects(directory: Path) -> tuple[Path, ...]:
    """Return the adapter projects of ``directory``: each directory in it that holds a ``pyproject.toml``.

    The result is ordered by name. A directory that does not exist holds no project.
    """
    if not directory.is_dir():
        return ()
    return tuple(path for path in sorted(directory.iterdir()) if path.is_dir() and (path / "pyproject.toml").is_file())


def development_version(project_version: str, sha256: str) -> str:
    """Return the development version of a file: ``<project version>.dev0+g<first eight characters of sha256>``.

    ``sha256`` is the checksum of the file that the project gives with its own version.

    Raises:
        AdapterBuildError: the version of the project cannot be ordered, or is already a development
            version or a version with a local part.
    """
    try:
        version = Version(project_version)
    except InvalidVersion:
        msg = "the version of the project must be a version that can be ordered"
        raise AdapterBuildError(msg, code="adapter-declaration-invalid") from None
    if version.dev is not None or version.local is not None:
        msg = (
            f"the version {str(version)!r} of the project is a development version or has a local part, "
            "so the build cannot give it the development version of an image"
        )
        raise AdapterBuildError(msg)
    return f"{version}.dev0+g{sha256[:DIGEST_CHARACTERS]}"


def build_image_adapter_files(
    projects: Path,
    output: Path,
    listing: Path,
    *,
    platform: str | None = None,
    provided: ProvidedLibraries | None = None,
    index: str = PUBLIC_PACKAGE_INDEX,
    additional_indexes: Sequence[str] = (),
) -> tuple[ImageAdapterFile, ...]:
    """Build the adapter file of each project of ``projects`` into ``output``, and write ``listing``.

    ``platform`` is ``linux_x86_64`` or ``linux_aarch64``; the default is the processor type of this
    computer. ``provided``, ``index`` and ``additional_indexes`` are those of
    :func:`infrahub_sync.adapter_files.build.build_adapter_file`.

    ``output`` is created when it does not exist, also when ``projects`` holds no project.
    ``listing`` is written last, so a build that fails leaves the list as it was. A file that
    ``output`` held before stays; the list names the files of this build only.

    Raises:
        AdapterBuildError: a project gives no file, two projects state the same adapter name, or
            the list cannot be written.
    """
    built: dict[str, ImageAdapterFile] = {}
    output.mkdir(parents=True, exist_ok=True)
    for project in adapter_projects(projects):
        with tempfile.TemporaryDirectory(prefix="infrahub-sync-image-adapter-") as first_pass:
            first = build_adapter_file(
                project,
                Path(first_pass),
                platform=platform,
                provided=provided,
                index=index,
                additional_indexes=additional_indexes,
            )
            final = replace_version(first, development_version(first.version, first.sha256), output)
        if final.name in built:
            final.path.unlink(missing_ok=True)
            msg = f"two adapter projects state the adapter name {final.name!r}"
            raise AdapterBuildError(msg)
        built[final.name] = ImageAdapterFile(name=final.name, version=final.version, sha256=final.sha256)
    files = tuple(built[name] for name in sorted(built))
    try:
        listing.write_text(image_adapters_document(files), encoding="utf-8")
    except OSError as error:
        msg = f"the list of the adapter files cannot be written: {error.strerror or type(error).__name__}"
        raise AdapterBuildError(msg) from None
    return files


def main(argv: Sequence[str] | None = None) -> int:
    """Run the build from a command line, and return the exit code: 0, or 1 when a project gives no file."""
    parser = argparse.ArgumentParser(
        prog="python -m infrahub_sync.adapter_files.image",
        description="Build the adapter files that the Sync image carries, and write their list.",
    )
    parser.add_argument("projects", type=Path, help="the directory that holds the adapter projects")
    parser.add_argument("output", type=Path, help="the directory that the adapter files are written into")
    parser.add_argument("--platform", choices=PLATFORMS, default=None, help="default: this computer")
    parser.add_argument(
        "--index", default=PUBLIC_PACKAGE_INDEX, help="the main package index; default: the public Python Package Index"
    )
    parser.add_argument(
        "--additional-index",
        dest="additional_indexes",
        action="append",
        default=[],
        help="an additional package index, in order; repeat the option for several",
    )
    parser.add_argument(
        "--list",
        dest="listing",
        type=Path,
        default=IMAGE_ADAPTERS_LIST,
        help=f"the list to write; default: {IMAGE_ADAPTERS_LIST}, where a start of the image reads it",
    )
    arguments = parser.parse_args(argv)
    listing = arguments.listing
    try:
        files = build_image_adapter_files(
            arguments.projects,
            arguments.output,
            listing,
            platform=arguments.platform,
            index=arguments.index,
            additional_indexes=tuple(arguments.additional_indexes),
        )
    except AdapterBuildError as error:
        sys.stderr.write("\n".join(error.lines()) + "\n")
        return 1
    for file in files:
        sys.stdout.write(f"{file.name} {file.version} sha256:{file.sha256}\n")
    sys.stdout.write(f"Wrote {listing}: {len(files)} adapter files\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
