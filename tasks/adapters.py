"""The task that writes the libraries that Sync provides to the adapters.

`invoke adapters.provided-libraries` writes `infrahub_sync/provided_libraries.json`
(`dev/specs/031-registered-adapters/contracts/adapter-file.md`). The list is the service profile of
`uv.lock`, installed for the Sync image (Linux, CPython 3.13) into a temporary directory. It is not
read from the environment of the developer: on another operating system or Python version the
markers of the lock select other distributions.

The adapter projects, their locks and their release are in `opsmill/infrahub-sync-adapters`
(spec 031, T284).
"""

from __future__ import annotations

import csv
import json
import re
import shlex
import tempfile
from email.parser import HeaderParser
from pathlib import Path
from typing import Any, Final

from invoke import Context, task
from packaging.utils import canonicalize_name

from infrahub_sync.adapter_files.libraries import top_level_name

from .utils import REPO_BASE

PROVIDED_LIBRARIES_PATH: Final = REPO_BASE / "infrahub_sync" / "provided_libraries.json"

# The Sync image is `python:3.13-slim-bookworm` (`development/Dockerfile`), published for two
# processor types. Debian bookworm has version 2.36 of the GNU C library.
IMAGE_PYTHON_VERSION: Final = "3.13"
IMAGE_PYTHON_TAG: Final = "cp313"
IMAGE_GLIBC_VERSION: Final = "2.36"
IMAGE_MACHINES: Final = ("x86_64", "aarch64")
# The oldest C library that `uv` selects binary distributions for. It is older than the one of the
# image, so every distribution that is selected loads in the image.
_INSTALL_PLATFORM: Final = "{machine}-manylinux_2_28"
# `uv pip install --target` writes console scripts and C headers below these two names. In the
# image they are outside the directory that Python imports from.
_NOT_IMPORTED: Final = frozenset({"bin", "include"})
_PROJECT_VERSION = re.compile(r'^version = "([^"]+)"$', re.MULTILINE)


def service_profile_requirements(context: Context, output: Path) -> None:
    """Write the pinned requirements of the service profile of `uv.lock` to `output`.

    The command reads the lock only: `--frozen` does not resolve again and `--offline` does not
    use the network.
    """
    context.run(
        "uv export --frozen --offline --extra service --no-dev --no-emit-project --no-hashes "
        f"--project {shlex.quote(str(REPO_BASE))} -o {shlex.quote(str(output))}",
        hide="out",
    )


def _module_name(path: str) -> str | None:
    """Return the top-level name that `path` gives when Python can import it, or `None`.

    A directory such as `psycopg_binary.libs` holds shared libraries under names that differ for
    each processor type. Its name is not an identifier, so no import statement reaches it.
    """
    name = top_level_name(path)
    if name is None or not name.isidentifier() or name in _NOT_IMPORTED:
        return None
    return name


def provided_libraries_document(site: Path, *, sync_version: str) -> dict[str, Any]:
    """Return the content of `provided_libraries.json` for the libraries installed in `site`.

    Each library has its name, its version and its top-level module names, read from its `RECORD`.
    A name is a namespace package when no library of `site` installs `<name>/__init__.py` or the
    module `<name>`; the paths that the library installs below it are then listed.
    """
    installed: dict[str, tuple[str, list[str]]] = {}
    for directory in sorted(site.glob("*.dist-info")):
        metadata = HeaderParser().parsestr((directory / "METADATA").read_text(encoding="utf-8"))
        with (directory / "RECORD").open(encoding="utf-8", newline="") as record:
            paths = [row[0] for row in csv.reader(record) if row]
        installed[canonicalize_name(metadata["Name"])] = (metadata["Version"], paths)

    regular = {
        name
        for _, paths in installed.values()
        for path in paths
        if (name := _module_name(path)) is not None and ("/" not in path or path == f"{name}/__init__.py")
    }
    libraries = []
    for library in sorted(installed):
        version, paths = installed[library]
        below: dict[str, list[str]] = {}
        for path in paths:
            name = _module_name(path)
            if name is not None:
                below.setdefault(name, []).append(path)
        modules: list[dict[str, Any]] = []
        for name in sorted(below):
            if name in regular:
                modules.append({"name": name, "namespace": False})
            else:
                modules.append({"name": name, "namespace": True, "paths": sorted(below[name])})
        libraries.append({"name": library, "version": version, "modules": modules})
    return {
        "sync_version": sync_version,
        "python_tag": IMAGE_PYTHON_TAG,
        "python_version": IMAGE_PYTHON_VERSION,
        "glibc_version": IMAGE_GLIBC_VERSION,
        "libraries": libraries,
    }


@task(name="provided-libraries")
def provided_libraries(context: Context) -> None:
    """Write infrahub_sync/provided_libraries.json from the service profile of uv.lock.

    Installs the profile for Linux and CPython 3.13, once for each processor type of the image,
    into a temporary directory. Needs access to the package index. Stops when the two processor
    types do not give the same list.
    """
    match = _PROJECT_VERSION.search((REPO_BASE / "pyproject.toml").read_text(encoding="utf-8"))
    if match is None:
        msg = "pyproject.toml states no version"
        raise SystemExit(msg)
    documents: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as temporary:
        requirements = Path(temporary) / "service-requirements.txt"
        service_profile_requirements(context, requirements)
        for machine in IMAGE_MACHINES:
            site = Path(temporary) / f"site-{machine}"
            context.run(
                f"uv pip install --target {shlex.quote(str(site))} --python-version {IMAGE_PYTHON_VERSION} "
                f"--python-platform {_INSTALL_PLATFORM.format(machine=machine)} "
                f"--only-binary :all: --no-deps -r {shlex.quote(str(requirements))}",
                hide="both",
            )
            documents.append(provided_libraries_document(site, sync_version=match[1]))
    if len({json.dumps(document, sort_keys=True) for document in documents}) != 1:
        msg = f"the processor types {', '.join(IMAGE_MACHINES)} do not give the same provided libraries"
        raise SystemExit(msg)
    PROVIDED_LIBRARIES_PATH.write_text(json.dumps(documents[0], indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {PROVIDED_LIBRARIES_PATH.relative_to(REPO_BASE)}: {len(documents[0]['libraries'])} libraries")
