"""`infrahub_sync/provided_libraries.json` states the service profile of `uv.lock` for the Sync image.

The file is written by `invoke adapters.provided-libraries`. These tests read `uv.lock` through
`uv export --frozen --offline`, which resolves nothing and uses no network.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess  # noqa: S404 - fixed argv, `uv export` reads the lock
import sys
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from infrahub_sync.adapter_files.libraries import (
    ProvidedLibraries,
    packaged_provided_libraries,
    parse_provided_libraries,
    target_of,
)
from infrahub_sync.adapter_files.lock import read_lock
from tasks import adapters

REPO_ROOT = Path(__file__).resolve().parents[1]
PROVIDED_PATH = REPO_ROOT / "infrahub_sync" / "provided_libraries.json"
REGENERATE = "run `uv run invoke adapters.provided-libraries` and commit the result"


@pytest.fixture(scope="module")
def provided() -> ProvidedLibraries:
    return parse_provided_libraries(PROVIDED_PATH.read_bytes())


@pytest.fixture(scope="module")
def locked_requirements() -> list[Requirement]:
    """Every pinned requirement of the service profile of `uv.lock`, with its marker."""
    uv = shutil.which("uv")
    assert uv is not None, "uv is not on the path; the lock cannot be read"
    result = subprocess.run(  # noqa: S603
        [
            uv,
            "export",
            "--frozen",
            "--offline",
            "--extra",
            "service",
            "--no-dev",
            "--no-emit-project",
            "--no-hashes",
            "--project",
            str(REPO_ROOT),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    lines = [line.strip() for line in result.stdout.splitlines()]
    return [Requirement(line) for line in lines if line and not line.startswith("#")]


@pytest.mark.parametrize("machine", adapters.IMAGE_MACHINES)
def test_the_file_states_the_distributions_and_versions_of_the_lock(
    machine: str, provided: ProvidedLibraries, locked_requirements: list[Requirement]
) -> None:
    environment = target_of(provided, machine).marker_environment()
    locked: dict[str, str] = {}
    for requirement in locked_requirements:
        if requirement.marker is None or requirement.marker.evaluate(environment):
            name = canonicalize_name(requirement.name)
            assert name not in locked, f"the lock selects {name} twice for the image"
            locked[name] = str(requirement.specifier).removeprefix("==")

    stated = {library.name: library.version for library in provided.libraries}

    assert len(locked) > 100
    assert stated == locked, f"provided_libraries.json differs from uv.lock: {REGENERATE}"


def test_the_file_states_the_python_of_the_image(provided: ProvidedLibraries) -> None:
    dockerfile = (REPO_ROOT / "development" / "Dockerfile").read_text(encoding="utf-8")
    image = re.search(r"^FROM python:(\d+\.\d+)-slim-(\w+)@", dockerfile, re.MULTILINE)

    assert image is not None
    assert image[1] == provided.python_version == adapters.IMAGE_PYTHON_VERSION
    assert provided.python_tag == adapters.IMAGE_PYTHON_TAG == f"cp{image[1].replace('.', '')}"
    # Debian bookworm has version 2.36 of the GNU C library. Another Debian release changes it.
    assert (image[2], provided.glibc_version, adapters.IMAGE_GLIBC_VERSION) == ("bookworm", "2.36", "2.36")


def test_the_file_is_written_as_the_generator_writes_it() -> None:
    text = PROVIDED_PATH.read_text(encoding="utf-8")

    assert text == json.dumps(json.loads(text), indent=2) + "\n"


def test_every_library_states_its_modules_and_namespaces_have_paths(provided: ProvidedLibraries) -> None:
    names = [library.name for library in provided.libraries]

    assert names == sorted(names)
    assert "infrahub-sync" not in names
    for library in provided.libraries:
        for module in library.modules:
            assert module.name.isidentifier()
            assert bool(module.paths) == module.namespace
            assert all(path.startswith(f"{module.name}/") for path in module.paths)
    assert provided.namespace_paths.keys().isdisjoint(provided.regular_modules)


def test_the_sync_package_carries_the_file() -> None:
    assert packaged_provided_libraries().libraries == parse_provided_libraries(PROVIDED_PATH.read_bytes()).libraries


def _installed(site: Path, name: str, version: str, paths: list[str]) -> None:
    directory = site / f"{name}-{version}.dist-info"
    directory.mkdir(parents=True)
    (directory / "METADATA").write_text(f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n", encoding="utf-8")
    listed = [*paths, f"{directory.name}/METADATA", f"{directory.name}/RECORD"]
    (directory / "RECORD").write_text("".join(f"{path},,\n" for path in listed), encoding="utf-8")


def test_the_generator_reads_names_versions_modules_and_namespaces_from_record(tmp_path: Path) -> None:
    _installed(tmp_path, "Vendor.Client", "2.0", ["vendor_client/__init__.py", "vendor_client/api.py", "bin/vendor"])
    _installed(tmp_path, "single", "1.0", ["single.py", "_speed.cpython-313-x86_64-linux-gnu.so", "single.libs/a.so"])
    _installed(tmp_path, "space-api", "1.1", ["space/api/__init__.py", "space/py.typed"])
    _installed(tmp_path, "space-sdk", "1.2", ["space/sdk/__init__.py", "../../bin/space"])
    _installed(tmp_path, "meta", "3.0", [])

    document = adapters.provided_libraries_document(tmp_path, sync_version="9.9.9")

    assert document == {
        "sync_version": "9.9.9",
        "python_tag": "cp313",
        "python_version": "3.13",
        "glibc_version": "2.36",
        "libraries": [
            {"name": "meta", "version": "3.0", "modules": []},
            {
                "name": "single",
                "version": "1.0",
                "modules": [{"name": "_speed", "namespace": False}, {"name": "single", "namespace": False}],
            },
            {
                "name": "space-api",
                "version": "1.1",
                "modules": [{"name": "space", "namespace": True, "paths": ["space/api/__init__.py", "space/py.typed"]}],
            },
            {
                "name": "space-sdk",
                "version": "1.2",
                "modules": [{"name": "space", "namespace": True, "paths": ["space/sdk/__init__.py"]}],
            },
            {"name": "vendor-client", "version": "2.0", "modules": [{"name": "vendor_client", "namespace": False}]},
        ],
    }
    parse_provided_libraries(json.dumps(document))


# Each adapter project declares the Python versions of the Sync service, and its lock holds each
# library that Sync provides at the version that Sync provides (spec 031, FR-048a, decision 8), so that
# the tests of a project run against the libraries of the Sync image. `invoke adapters.lock` writes the
# locks that way; run it after `invoke adapters.provided-libraries`.
ADAPTER_PYTHON = ">=3.11,<3.14"
RELOCK = "run `uv run invoke adapters.provided-libraries adapters.lock` and commit the result"
_PROJECT_NAME = re.compile(r'^name = "([^"]+)"$', re.MULTILINE)
_REQUIRES_PYTHON = re.compile(r'^requires-python = "([^"]+)"$', re.MULTILINE)
_TY_PYTHON = re.compile(r'^python-version = "([^"]+)"$', re.MULTILINE)


def test_the_task_finds_every_adapter_project() -> None:
    """The cases below would pass on a repository whose `adapters/` holds no project."""
    assert len(adapters.adapter_projects()) >= 9


@pytest.mark.parametrize("project", adapters.adapter_projects(), ids=lambda project: project.name)
def test_each_adapter_project_declares_the_python_versions_of_the_service(project: Path) -> None:
    text = (project / "pyproject.toml").read_text(encoding="utf-8")

    assert _REQUIRES_PYTHON.findall(text) == [ADAPTER_PYTHON]
    # The type check of the project checks the oldest Python that the project declares.
    assert _TY_PYTHON.findall(text) == ["3.11"]


@pytest.mark.skipif(
    sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None,
    reason="reading a lock needs tomllib (Python 3.11) or tomli",
)
@pytest.mark.parametrize("project", adapters.adapter_projects(), ids=lambda project: project.name)
def test_each_adapter_lock_holds_the_provided_libraries_at_the_provided_versions(
    project: Path, provided: ProvidedLibraries
) -> None:
    name = _PROJECT_NAME.search((project / "pyproject.toml").read_text(encoding="utf-8"))
    assert name is not None
    lock = read_lock((project / "uv.lock").read_bytes(), name[1])
    versions = {library.name: library.version for library in provided.libraries}

    held = [package for package in lock.packages if package.name in versions]
    other = sorted(f"{package.name} {package.version}" for package in held if package.version != versions[package.name])

    assert held, f"the lock of {project.name} holds no library that Sync provides"
    assert other == [], f"the lock of {project.name} holds other versions than Sync provides: {RELOCK}"
