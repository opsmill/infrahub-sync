"""The one build code, called on a project directory (spec 031, T174, T148; FR-045, FR-046, FR-081).

`infrahub_sync.adapter_files.build.build_adapter_file` reads a project directory with the rules of a
source archive, runs the download step with the indexes that its caller names, runs the build process,
applies the checks of an install that need no Sync API, and writes the file. Every test here runs
offline: the test adapter has no library to download, and the other projects take their wheels from a
package index served over HTTPS on 127.0.0.1 (`package_index.py`).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

# The local HTTPS index of the tests makes its certificates with `cryptography`, a library of the service profile.
pytest.importorskip("cryptography")

from infrahub_sync.adapter_files import build as build_module
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive
from infrahub_sync.adapter_files.build import (
    PUBLIC_PACKAGE_INDEX,
    AdapterBuildError,
    BuiltAdapterFile,
    build_adapter_file,
    replace_version,
)
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME, parse_declaration
from infrahub_sync.adapter_files.libraries import (
    check_libraries,
    check_sync_versions,
    packaged_provided_libraries,
    target_of,
)

from .package_index import LockedLibrary, PackageIndexServer, TestAuthority, lock_text, make_wheel, sha256_of
from .test_worker_build import marker_library_wheel

_UV = os.environ.get("INFRAHUB_SYNC_TEST_UV") or shutil.which("uv")
pytestmark = [
    pytest.mark.skipif(
        sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None,
        reason="reading a pyproject.toml and a lock needs tomllib (Python 3.11) or tomli",
    ),
    pytest.mark.skipif(_UV is None, reason="the download step runs the program uv"),
]

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects"
_SAMPLE = _FIXTURES / "sample"
_MARKER = _FIXTURES / "marker"
_PROVIDED = packaged_provided_libraries()


@pytest.fixture(name="authority", scope="module")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


def _copy(source: Path, destination: Path) -> Path:
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__", "MARKER-*"))
    return destination


def _project_with(tmp_path: Path, libraries: tuple[LockedLibrary, ...], *, pyproject_extra: str = "") -> Path:
    """Return a copy of the marker project that requires ``libraries``, with a lock that records them."""
    project = _copy(_MARKER, tmp_path / "project")
    dependencies = ", ".join(f'"{library.name}=={library.version}"' for library in libraries)
    (project / "pyproject.toml").write_text(
        "[project]\n"
        'name = "infrahub-sync-marker"\n'
        'version = "1.0.0"\n'
        'requires-python = ">=3.11,<3.14"\n'
        f"dependencies = [{dependencies}]\n" + pyproject_extra,
        encoding="utf-8",
    )
    (project / "uv.lock").write_text(lock_text("infrahub-sync-marker", "1.0.0", libraries), encoding="utf-8")
    return project


def _build(project: Path, output: Path, **options: Any) -> BuiltAdapterFile:  # noqa: ANN401 - the options of the build
    options.setdefault("uv", _UV)
    return build_adapter_file(project, output, **options)


def _refusal(project: Path, output: Path, **options: Any) -> AdapterBuildError:  # noqa: ANN401 - the options of the build
    with pytest.raises(AdapterBuildError) as refused:
        _build(project, output, **options)
    assert not output.exists() or list(output.iterdir()) == [], "a refused build left a file"
    return refused.value


def _markers(*roots: Path) -> list[Path]:
    return sorted(path for root in roots for path in root.rglob("MARKER-*"))


# --- The two versions of the test adapter ---------------------------------------------------------


@pytest.mark.parametrize("version", ["1.0.0", "1.1.0"])
def test_the_build_writes_the_file_of_each_version_of_the_test_adapter(tmp_path: Path, version: str) -> None:
    built = _build(_SAMPLE / version, tmp_path / "out")

    assert built.path == tmp_path / "out" / f"sample-{version}-py3-any.adapter.zip"
    assert (built.name, built.version, built.python_tag, built.platform) == ("sample", version, "py3", "any")
    assert built.sha256 == hashlib.sha256(built.path.read_bytes()).hexdigest()
    view = read_archive(built.path.read_bytes(), DEFAULT_ARCHIVE_LIMITS)
    declaration = parse_declaration(view.declaration)
    assert declaration.version == version
    assert check_sync_versions(declaration, _PROVIDED.sync_version) == ()
    for machine in ("x86_64", "aarch64"):
        assert check_libraries(view, declaration, _PROVIDED, target_of(_PROVIDED, machine)) == ()
    with zipfile.ZipFile(built.path) as archive:
        members = archive.namelist()
    assert members == [
        DECLARATION_FILE_NAME,
        f"infrahub_sync_sample-{version}.dist-info/METADATA",
        f"infrahub_sync_sample-{version}.dist-info/RECORD",
        f"infrahub_sync_sample-{version}.dist-info/WHEEL",
        "infrahub_sync_sample/__init__.py",
        "infrahub_sync_sample/adapter.py",
    ]


def test_a_second_build_gives_the_same_sha256(tmp_path: Path) -> None:
    first = _build(_SAMPLE / "1.0.0", tmp_path / "first")
    second = _build(_SAMPLE / "1.0.0", tmp_path / "second")

    assert first.sha256 == second.sha256
    assert first.path.read_bytes() == second.path.read_bytes()


def test_the_two_versions_give_two_files(tmp_path: Path) -> None:
    first = _build(_SAMPLE / "1.0.0", tmp_path / "out")
    second = _build(_SAMPLE / "1.1.0", tmp_path / "out")

    assert first.sha256 != second.sha256
    assert sorted(path.name for path in (tmp_path / "out").iterdir()) == [
        "sample-1.0.0-py3-any.adapter.zip",
        "sample-1.1.0-py3-any.adapter.zip",
    ]


# --- No code of the project runs (T154, SC-012) ---------------------------------------------------


def test_a_build_of_the_marker_project_writes_no_marker_file(tmp_path: Path, authority: TestAuthority) -> None:
    """The build backend, the modules and the library of the marker project write a file when they run; none runs."""
    project = _copy(_MARKER, tmp_path / "project")
    wheel = marker_library_wheel(tmp_path / "wheels")
    with PackageIndexServer(authority) as index:
        index.add(wheel)
        built = _build(project, tmp_path / "out", index=index.address, ca_bundle=authority.bundle(tmp_path / "ca.pem"))

    assert _markers(_MARKER, tmp_path) == []
    with zipfile.ZipFile(built.path) as archive:
        members = archive.namelist()
    assert "marker_lib/__init__.py" in members
    assert "infrahub_sync_marker/_build_backend.py" in members
    assert not [name for name in members if name.endswith(".pth") or name.startswith("bin/")]


# --- The indexes that the caller names -----------------------------------------------------------


def test_an_additional_index_gives_a_library_that_the_main_index_does_not_hold(
    tmp_path: Path, authority: TestAuthority
) -> None:
    """The caller names the index, as the image stage and CI do for `urllib3-future` (FR-082)."""
    wheel = marker_library_wheel(tmp_path / "wheels")
    project = _project_with(tmp_path, (LockedLibrary("marker-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)),))
    bundle = authority.bundle(tmp_path / "ca.pem")
    with PackageIndexServer(authority) as main, PackageIndexServer(authority, host="localhost") as additional:
        main.add_project("marker-lib")
        additional.add(wheel)
        refused = _refusal(project, tmp_path / "none", index=main.address, ca_bundle=bundle)
        built = _build(
            project,
            tmp_path / "out",
            index=main.address,
            additional_indexes=(additional.address,),
            ca_bundle=bundle,
        )

    assert refused.code == "adapter-library-no-wheel"
    assert "marker-lib 1.0.0" in str(refused)
    with zipfile.ZipFile(built.path) as archive:
        assert "marker_lib/__init__.py" in archive.namelist()


def test_a_wheel_with_another_sha256_than_the_lock_is_refused(tmp_path: Path, authority: TestAuthority) -> None:
    wheel = marker_library_wheel(tmp_path / "wheels")
    project = _project_with(tmp_path, (LockedLibrary("marker-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)),))
    with PackageIndexServer(authority) as index:
        index.add(wheel, content=wheel.read_bytes() + b"\0")
        refused = _refusal(project, tmp_path / "out", index=index.address, ca_bundle=authority.bundle(tmp_path / "a"))

    assert refused.code == "adapter-library-hash-mismatch"


def test_the_default_main_index_is_the_public_python_package_index() -> None:
    assert PUBLIC_PACKAGE_INDEX == "https://pypi.org/simple/"
    assert build_module.caller_index_setting().main.address == PUBLIC_PACKAGE_INDEX
    assert build_module.caller_index_setting().additional == ()


@pytest.mark.parametrize(
    ("option", "address", "cause"),
    [
        pytest.param("index", "http://mirror.example/simple/", "https:// address with a host", id="index-http"),
        pytest.param(
            "index", "https://user:pw@mirror.example/simple/", "no user name and no password", id="index-user"
        ),
        pytest.param("index", "https://mirror.example/simple/?a=1", "no query and no fragment", id="index-query"),
        pytest.param("additional", "https:///simple/", "https:// address with a host", id="additional-host"),
        pytest.param("additional", "https://u@mirror.example/", "no user name and no password", id="additional-user"),
    ],
)
def test_an_index_with_a_user_a_password_or_another_scheme_is_refused(
    tmp_path: Path, option: str, address: str, cause: str
) -> None:
    options: dict[str, object] = {"index": address} if option == "index" else {"additional_indexes": (address,)}

    refused = _refusal(_SAMPLE / "1.0.0", tmp_path / "out", **options)

    assert cause in str(refused)
    assert "pw" not in str(refused)
    assert refused.code is None


# --- A target other than the computer ---------------------------------------------------------------


def _native_wheel(directory: Path, machine: str) -> Path:
    """A wheel of `native-lib` with compiled code for CPython 3.13 on Linux, for one processor type."""
    directory.mkdir(parents=True, exist_ok=True)
    return make_wheel(
        directory,
        "native-lib",
        "1.0.0",
        tag=f"cp313-cp313-manylinux_2_17_{machine}",
        files={
            "native_lib/__init__.py": b"from ._speed import VALUE\n",
            f"native_lib/_speed.cpython-313-{machine}-linux-gnu.so": b"\x7fELF compiled code of the test\n",
        },
    )


@pytest.mark.parametrize(("platform", "machine"), [("linux_x86_64", "x86_64"), ("linux_aarch64", "aarch64")])
def test_the_build_makes_the_file_of_the_target_that_the_caller_names(
    tmp_path: Path, authority: TestAuthority, platform: str, machine: str
) -> None:
    """The download step installs the wheels of the target, whatever computer runs the build (FR-045)."""
    wheels = tuple(_native_wheel(tmp_path / "wheels", name) for name in ("x86_64", "aarch64"))
    project = _project_with(
        tmp_path, (LockedLibrary("native-lib", "1.0.0", wheels=tuple((wheel, sha256_of(wheel)) for wheel in wheels)),)
    )
    with PackageIndexServer(authority) as index:
        for wheel in wheels:
            index.add(wheel)
        built = _build(
            project,
            tmp_path / "out",
            platform=platform,
            index=index.address,
            ca_bundle=authority.bundle(tmp_path / "ca.pem"),
        )

    assert (built.python_tag, built.platform) == ("cp313", platform)
    assert built.path.name == f"marker-1.0.0-cp313-{platform}.adapter.zip"
    with zipfile.ZipFile(built.path) as archive:
        assert f"native_lib/_speed.cpython-313-{machine}-linux-gnu.so" in archive.namelist()
        assert json.loads(archive.read(DECLARATION_FILE_NAME))["platform"] == platform


def test_a_target_with_no_wheel_in_the_lock_is_refused(tmp_path: Path, authority: TestAuthority) -> None:
    wheel = _native_wheel(tmp_path / "wheels", "x86_64")
    project = _project_with(tmp_path, (LockedLibrary("native-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)),))
    with PackageIndexServer(authority) as index:
        index.add(wheel)
        refused = _refusal(
            project,
            tmp_path / "out",
            platform="linux_aarch64",
            index=index.address,
            ca_bundle=authority.bundle(tmp_path / "ca.pem"),
        )

    assert refused.code == "adapter-library-no-wheel"
    assert "native-lib 1.0.0" in str(refused)


@pytest.mark.parametrize(
    ("options", "cause"),
    [
        pytest.param({"platform": "linux_armv7l"}, "--platform must be one of", id="platform"),
        pytest.param({"python_tag": "py3"}, "--python-tag must be a CPython tag", id="python-tag"),
    ],
)
def test_a_target_that_no_file_can_be_built_for_is_refused(
    tmp_path: Path, options: dict[str, object], cause: str
) -> None:
    refused = _refusal(_SAMPLE / "1.0.0", tmp_path / "out", **options)

    assert cause in str(refused)


# --- Each refusal of the rules of a source --------------------------------------------------------


def _sample_copy(tmp_path: Path) -> Path:
    return _copy(_SAMPLE / "1.0.0", tmp_path / "project")


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_a_directory_with_no_pyproject_is_refused(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()

    refused = _refusal(tmp_path / "empty", tmp_path / "out")

    assert "it has no pyproject.toml" in str(refused)


def test_a_project_with_no_lock_is_refused(tmp_path: Path) -> None:
    project = _sample_copy(tmp_path)
    (project / "uv.lock").unlink()

    assert _refusal(project, tmp_path / "out").code == "adapter-source-lock-missing"


def test_a_lock_that_does_not_agree_with_pyproject_is_refused(tmp_path: Path) -> None:
    project = _sample_copy(tmp_path)
    _edit(project / "pyproject.toml", "dependencies = []", 'dependencies = ["requests>=2"]')

    refused = _refusal(project, tmp_path / "out")

    assert refused.code == "adapter-source-lock-unreadable"
    assert "requests" in str(refused)


@pytest.mark.parametrize(
    ("pyproject_extra", "source"),
    [
        pytest.param("", 'source = { directory = "../acme-base" }', id="directory"),
        # T148, FR-081: `local-projects` is gone; a project that still states it is refused all the same.
        pytest.param(
            '\n[tool.infrahub-sync.adapter-build]\nlocal-projects = ["../acme-base"]\n',
            'source = { editable = "../acme-base" }',
            id="editable-with-local-projects",
        ),
    ],
)
def test_a_local_path_dependency_is_refused(tmp_path: Path, pyproject_extra: str, source: str) -> None:
    project = _project_with(tmp_path, (), pyproject_extra=pyproject_extra)
    _edit(project / "pyproject.toml", "dependencies = []", 'dependencies = ["acme-base"]')
    (project / "uv.lock").write_text(
        lock_text("infrahub-sync-marker", "1.0.0", (LockedLibrary("acme-base", "1.0.0"),)).replace(
            'source = { registry = "https://pypi.org/simple" }', source
        ),
        encoding="utf-8",
    )

    refused = _refusal(project, tmp_path / "out")

    assert refused.code == "adapter-source-local-path"
    assert "acme-base" in str(refused)


def test_installer_arguments_are_refused(tmp_path: Path) -> None:
    project = _sample_copy(tmp_path)
    with (project / "pyproject.toml").open("a", encoding="utf-8") as stream:
        stream.write(
            '\n[tool.infrahub-sync.adapter-build]\ninstaller-arguments = ["--extra-index-url", "https://x/"]\n'
        )

    refused = _refusal(project, tmp_path / "out")

    assert refused.code == "adapter-source-installer-arguments"
    assert "INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS" in str(refused)
    assert not hasattr(build_module, "project_installer_arguments")


def test_compiled_code_in_the_package_of_the_adapter_is_refused(tmp_path: Path) -> None:
    project = _sample_copy(tmp_path)
    (project / "infrahub_sync_sample" / "_speed.cpython-313-x86_64-linux-gnu.so").write_bytes(b"\x7fELF")

    assert _refusal(project, tmp_path / "out").code == "adapter-source-compiled-code"


def test_a_dynamic_version_is_refused(tmp_path: Path) -> None:
    project = _sample_copy(tmp_path)
    _edit(project / "pyproject.toml", 'version = "1.0.0"', 'dynamic = ["version"]')

    refused = _refusal(project, tmp_path / "out")

    assert refused.code == "adapter-source-invalid"
    assert "dynamic" in str(refused)


def test_a_declaration_for_another_sync_version_is_refused(tmp_path: Path) -> None:
    project = _sample_copy(tmp_path)
    declaration = json.loads((project / DECLARATION_FILE_NAME).read_text(encoding="utf-8"))
    declaration["sync_versions"] = ">=99,<100"
    (project / DECLARATION_FILE_NAME).write_text(json.dumps(declaration), encoding="utf-8")

    assert _refusal(project, tmp_path / "out").code == "adapter-sync-version-unsupported"


def test_a_missing_uv_is_refused_before_anything_is_written(tmp_path: Path) -> None:
    project = _copy(_MARKER, tmp_path / "project")

    refused = _refusal(project, tmp_path / "out", uv=str(tmp_path / "no-uv"))

    assert refused.code == "adapter-build-failed"


# --- The build reads the project as a source archive ----------------------------------------------


def test_the_build_reads_only_the_files_of_a_source_archive(tmp_path: Path) -> None:
    """Tests, a changelog and byte code of the directory are not read, so they change nothing (FR-060)."""
    plain = _build(_SAMPLE / "1.0.0", tmp_path / "plain")
    project = _sample_copy(tmp_path)
    (project / "tests").mkdir()
    (project / "tests" / "test_sample.py").write_text("raise SystemExit\n", encoding="utf-8")
    (project / "infrahub_sync_sample" / "__pycache__").mkdir()
    (project / "infrahub_sync_sample" / "__pycache__" / "adapter.cpython-313.pyc").write_bytes(b"byte code")

    other = _build(project, tmp_path / "other")

    assert other.sha256 == plain.sha256


# --- The file of a development image -------------------------------------------------------------


def test_replace_version_changes_the_declaration_only(tmp_path: Path) -> None:
    built = _build(_SAMPLE / "1.0.0", tmp_path / "first")

    again = replace_version(built, "1.0.0.dev0+gabcdef12", tmp_path / "second")

    assert again.path.name == "sample-1.0.0.dev0+gabcdef12-py3-any.adapter.zip"
    assert again.version == "1.0.0.dev0+gabcdef12"
    with zipfile.ZipFile(built.path) as first, zipfile.ZipFile(again.path) as second:
        assert first.namelist() == second.namelist()
        for name in first.namelist():
            if name != DECLARATION_FILE_NAME:
                assert first.read(name) == second.read(name), name
        assert json.loads(second.read(DECLARATION_FILE_NAME))["version"] == "1.0.0.dev0+gabcdef12"
    assert again.sha256 == hashlib.sha256(again.path.read_bytes()).hexdigest()
