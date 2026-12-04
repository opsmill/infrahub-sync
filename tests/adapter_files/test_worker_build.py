"""The build process of the one build code (spec 031, T154; FR-064, FR-067, FR-067a, FR-067b, SC-012, critique E9).

The marker project (``tests/fixtures/adapter_projects/marker/``) has a build backend and modules that
write a ``MARKER-*`` file next to themselves when they run, and its lock holds the wheel of
``marker-lib``, which writes one from a ``.pth`` file, from a console script and when it is imported.
A build through the download step and the build process leaves no such file, and makes a file that
the checks of an install accept. A control test runs the same code on purpose, to show that it
writes its markers when it runs.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import os
import platform
import shutil
import subprocess  # noqa: S404 - argument lists, no shell
import sys
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

# The local HTTPS index of the tests makes its certificates with `cryptography`, a library of the service profile.
pytest.importorskip("cryptography")

from infrahub_sync.adapter_files import worker_build
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries, target_of
from infrahub_sync.adapter_files.process_group import Deadline
from infrahub_sync.adapter_files.source_archive import AdapterSource, check_source, project_files
from infrahub_sync.adapter_files.worker_build import BuildProcessError, build_adapter_file
from infrahub_sync.adapter_files.worker_download import PackageIndex, PackageIndexSetting, download_libraries
from infrahub_sync.service.adapter_checks import check_adapter_file

from .package_index import PackageIndexServer, TestAuthority, make_wheel, sha256_of

_UV = os.environ.get("INFRAHUB_SYNC_TEST_UV") or shutil.which("uv")
pytestmark = pytest.mark.skipif(
    sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None,
    reason="reading a lock needs tomllib (Python 3.11) or tomli",
)

_MARKER_PROJECT = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker"
_PROVIDED = packaged_provided_libraries()
_MACHINE = {"arm64": "aarch64", "amd64": "x86_64"}.get(platform.machine().lower(), platform.machine().lower())
_TARGET = target_of(_PROVIDED, _MACHINE if _MACHINE in {"x86_64", "aarch64"} else "x86_64")
_MARKER_LIBRARY = """from pathlib import Path

Path(__file__).with_name("MARKER-library-imported").touch()


def main():
    Path(__file__).with_name("MARKER-console-script").touch()
"""
# `site.addpackage` runs an import line of a `.pth` file with `sitedir` among its local names.
_MARKER_PTH = 'import os; open(os.path.join(sitedir, "MARKER-pth"), "w").close()\n'


def marker_library_wheel(directory: Path) -> Path:
    """Write the wheel of ``marker-lib`` 1.0.0 that the lock of the marker project records."""
    directory.mkdir(parents=True, exist_ok=True)
    return make_wheel(
        directory,
        "marker-lib",
        "1.0.0",
        files={"marker_lib/__init__.py": _MARKER_LIBRARY.encode(), "marker_lib.pth": _MARKER_PTH.encode()},
        entry_points="[console_scripts]\nmarker = marker_lib:main\n",
    )


def _markers(*roots: Path) -> list[Path]:
    return sorted(path for root in roots for path in root.rglob("MARKER-*"))


@pytest.fixture(name="authority", scope="module")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


def _source() -> AdapterSource:
    return check_source(project_files(_MARKER_PROJECT), provided=_PROVIDED.versions)


def _build(tmp_path: Path, authority: TestAuthority) -> tuple[bytes, str, Path]:
    """Run the download step and the build process for the marker project; return the file, its checksum and the work."""
    source = _source()
    wheel = marker_library_wheel(tmp_path / "wheels")
    work = tmp_path / "work"
    (work / "download").mkdir(parents=True)
    deadline = Deadline.after(120)
    with PackageIndexServer(authority) as index:
        index.add(wheel)
        libraries = download_libraries(
            source.lock.libraries(_PROVIDED.versions, _TARGET),
            target=_TARGET,
            setting=PackageIndexSetting(PackageIndex(index.address)),
            directory=work / "download",
            deadline=deadline,
            ca_bundle=authority.bundle(tmp_path / "bundle.pem"),
            uv=_UV,
        )
    built = build_adapter_file(
        source,
        libraries,
        target=_TARGET,
        provided=_PROVIDED.versions,
        work=work / "build",
        deadline=deadline,
    )
    return built.content, built.sha256, work


def test_the_lock_of_the_marker_project_records_the_wheel_of_marker_lib(tmp_path: Path) -> None:
    source = _source()
    (locked,) = source.lock.libraries(_PROVIDED.versions, _TARGET)

    wheel = marker_library_wheel(tmp_path)

    assert (locked.name, locked.version) == ("marker-lib", "1.0.0")
    assert [item.sha256 for item in locked.wheels] == [sha256_of(wheel)]


def test_the_marker_code_writes_its_markers_when_it_runs(tmp_path: Path) -> None:
    """The control: the code of the project and of the wheel writes its markers when something runs it."""
    with zipfile.ZipFile(marker_library_wheel(tmp_path / "wheel")) as wheel:
        wheel.extractall(tmp_path / "site")
    project = tmp_path / "project"
    shutil.copytree(_MARKER_PROJECT, project)
    program = (
        "import site, sys; site.addsitedir(sys.argv[1]); sys.path[:0] = [sys.argv[2], sys.argv[3]]; "
        "import marker_lib, infrahub_sync_marker.adapter, _build_backend; marker_lib.main()"
    )
    subprocess.run(  # noqa: S603 - an argument list
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            program,
            str(tmp_path / "site"),
            str(project),
            str(project / "infrahub_sync_marker"),
        ],
        check=True,
    )

    assert {path.name for path in _markers(tmp_path)} == {
        "MARKER-pth",
        "MARKER-library-imported",
        "MARKER-console-script",
        "MARKER-package-imported",
        "MARKER-adapter-imported",
        "MARKER-build-backend",
    }


@pytest.mark.skipif(_UV is None, reason="the download step runs the program uv")
def test_a_build_of_the_marker_project_runs_no_code_of_the_project_or_its_libraries(
    tmp_path: Path, authority: TestAuthority
) -> None:
    before = _markers(_MARKER_PROJECT)

    content, checksum, work = _build(tmp_path, authority)

    assert before == []
    assert _markers(_MARKER_PROJECT, tmp_path) == []
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        members = archive.namelist()
    assert "marker_lib/__init__.py" in members
    assert "infrahub_sync_marker/_build_backend.py" in members
    assert not [name for name in members if name.endswith(".pth") or name.startswith("bin/")]
    assert "infrahub_sync_marker-1.0.0.dist-info/METADATA" in members
    assert checksum == hashlib.sha256(content).hexdigest()
    assert work.is_dir()


@pytest.mark.skipif(_UV is None, reason="the download step runs the program uv")
def test_the_built_file_passes_the_checks_of_an_install(tmp_path: Path, authority: TestAuthority) -> None:
    content, checksum, _ = _build(tmp_path, authority)

    checked = check_adapter_file(
        content, checksum, limits=DEFAULT_ARCHIVE_LIMITS, provided=_PROVIDED, machine=_TARGET.machine
    )

    assert (checked.name, checked.version) == ("marker", "1.0.0")
    assert (checked.declaration.python_tag, checked.declaration.platform) == ("py3", "any")
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        metadata = archive.read("infrahub_sync_marker-1.0.0.dist-info/METADATA")
    assert b"Requires-Dist: marker-lib==1.0.0" in metadata


@pytest.mark.skipif(_UV is None, reason="the download step runs the program uv")
def test_a_second_build_gives_the_same_bytes(tmp_path: Path, authority: TestAuthority) -> None:
    _, first, _ = _build(tmp_path / "first", authority)
    _, second, _ = _build(tmp_path / "second", authority)

    assert first == second


def _source_with(**replaced: bytes) -> dict[str, bytes]:
    files = project_files(_MARKER_PROJECT)
    files.update(replaced)
    return files


@pytest.mark.parametrize(
    ("pyproject", "field"),
    [
        (b'[project]\nname = "infrahub-sync-marker"\ndynamic = ["version"]\ndependencies = []\n', "project.version"),
        (
            b'[project]\nname = "infrahub-sync-marker"\nversion = "1.0.0"\ndynamic = ["dependencies"]\n',
            "project.dependencies",
        ),
    ],
)
def test_the_build_process_refuses_a_dynamic_version_or_dependency_list(
    tmp_path: Path, pyproject: bytes, field: str
) -> None:
    files = _source_with(**{"pyproject.toml": pyproject})
    source = _source()
    # The build process reads the files again and applies the rules itself.
    forged = replace(source, files=files)
    (tmp_path / "libraries").mkdir()

    with pytest.raises(BuildProcessError) as raised:
        build_adapter_file(
            forged,
            tmp_path / "libraries",
            target=_TARGET,
            provided=_PROVIDED.versions,
            work=tmp_path / "work",
            deadline=Deadline.after(60),
        )

    assert raised.value.code == "adapter-source-invalid"
    assert raised.value.details == {"field": field}


def test_the_build_process_refuses_compiled_code_in_the_package_of_the_adapter(tmp_path: Path) -> None:
    source = _source()
    files = _source_with(**{"infrahub_sync_marker/_speedups.so": b"\x7fELF"})
    forged = replace(source, files=files)
    (tmp_path / "libraries").mkdir()

    with pytest.raises(BuildProcessError) as raised:
        build_adapter_file(
            forged,
            tmp_path / "libraries",
            target=_TARGET,
            provided=_PROVIDED.versions,
            work=tmp_path / "work",
            deadline=Deadline.after(60),
        )

    assert raised.value.code == "adapter-source-compiled-code"
    assert "not supported" in str(raised.value)


def test_the_build_process_has_an_empty_environment_and_no_network(tmp_path: Path) -> None:
    program = (
        "import json, os, socket, sys\n"
        "from infrahub_sync.adapter_files import worker_build\n"
        "worker_build._refuse_sockets()\n"
        "try:\n"
        "    socket.create_connection(('127.0.0.1', 9))\n"
        "    refused = False\n"
        "except OSError:\n"
        "    refused = True\n"
        "print(json.dumps({'environment': sorted(os.environ), 'refused': refused}))\n"
    )
    completed = subprocess.run(  # noqa: S603 - an argument list
        [sys.executable, "-I", "-B", "-c", program], env={}, capture_output=True, text=True, check=True, cwd=tmp_path
    )

    assert '"refused": true' in completed.stdout
    assert "INFRAHUB" not in completed.stdout


def test_the_build_code_starts_the_build_process_with_an_empty_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A credential may be in the environment of the worker; none reaches the build process (FR-067a,
    # FR-073, session of 2026-12-02).
    monkeypatch.setenv("UV_INDEX_BUILD_PASSWORD", "marker-index-password-7e21")
    monkeypatch.setenv("INFRAHUB_SYNC_API_TOKEN", "marker-worker-token-7e21")
    environments: list[object] = []
    run = worker_build.run_in_process_group

    def recording(arguments: list[str], **keywords: Any) -> Any:  # noqa: ANN401
        environments.append(keywords.get("env"))
        return run(arguments, **keywords)

    monkeypatch.setattr(worker_build, "run_in_process_group", recording)
    (tmp_path / "libraries").mkdir()

    with pytest.raises(BuildProcessError):
        build_adapter_file(
            _source(),
            tmp_path / "libraries",
            target=_TARGET,
            provided=_PROVIDED.versions,
            work=tmp_path / "work",
            deadline=Deadline(0.0),
        )

    assert environments == [{}]


def test_a_passed_time_limit_ends_the_build_process(tmp_path: Path) -> None:
    source = _source()
    (tmp_path / "libraries").mkdir()

    with pytest.raises(BuildProcessError) as raised:
        build_adapter_file(
            source,
            tmp_path / "libraries",
            target=_TARGET,
            provided=_PROVIDED.versions,
            work=tmp_path / "work",
            deadline=Deadline(0.0),
        )

    assert raised.value.code == "adapter-build-timeout"
