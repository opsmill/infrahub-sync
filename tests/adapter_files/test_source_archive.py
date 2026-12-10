"""The rules of the source of an adapter project and one refusal of each code (spec 031, T151, T216).

``contracts/adapter-file.md``, "The source archive", states the rules; ``contracts/http-api.md``,
"Build job causes", states the codes. No command packs a project and no route takes an uploaded
source archive (FR-060 removed, T217): :func:`check_source` applies the rules to the files of an
adapter source. The test project ``sample`` requires Sync and ``pynetbox``; its lock records both,
Sync from the path of the repository root as the maintained projects do.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.adapter_files import source_archive
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.adapter_files.source_archive import (
    SOURCE_ARCHIVE_MAX_BYTES,
    SourceArchiveError,
    check_source,
    project_files,
    source_archive_limits,
)
from infrahub_sync.service.adapter_checks import AdapterFileRefusedError, check_sync_adapter_name
from tests.adapter_files.archives import declaration_document
from tests.adapter_files.chain_projects import chain_source

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.skipif(
    sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None,
    reason="reading a source needs tomllib (Python 3.11) or tomli",
)

_PROVIDED = packaged_provided_libraries().versions
_LIMITS = source_archive_limits()
_PACKAGE = "infrahub_sync_sample"
_PYPI = "https://pypi.org/simple"
_SYNC = "infrahub-sync>=3.0.0a1,<4"

_PYPROJECT = """[project]
name = "infrahub-sync-sample"
version = "1.0.0"
requires-python = ">=3.11,<3.14"
dependencies = ["infrahub-sync>=3.0.0a1,<4", "pynetbox>=7,<8"]

[tool.uv.sources]
infrahub-sync = { path = "../..", editable = true }

[build-system]
requires = ["hatchling==1.33.0"]
build-backend = "hatchling.build"
"""

_LOCK = f"""version = 1
revision = 3
requires-python = ">=3.11, <3.14"

[[package]]
name = "infrahub-sync"
version = "3.0.0"
source = {{ editable = "../../" }}

[[package]]
name = "infrahub-sync-sample"
version = "1.0.0"
source = {{ editable = "." }}
dependencies = [
    {{ name = "infrahub-sync" }},
    {{ name = "pynetbox" }},
]

[package.metadata]
requires-dist = [
    {{ name = "infrahub-sync", editable = "../../" }},
    {{ name = "pynetbox", specifier = ">=2,<3" }},
]

[[package]]
name = "pynetbox"
version = "7.9.0"
source = {{ registry = "{_PYPI}" }}
dependencies = [{{ name = "demo-helper" }}]
wheels = [
    {{ url = "https://files.example/pynetbox-7.9.0-py3-none-any.whl", hash = "sha256:{"1" * 64}" }},
]

[[package]]
name = "demo-helper"
version = "3.10"
source = {{ registry = "{_PYPI}" }}
wheels = [
    {{ url = "https://files.example/demo_helper-3.10-py3-none-any.whl", hash = "sha256:{"2" * 64}" }},
]
"""


def _declaration(**changes: object) -> bytes:
    document = declaration_document(**changes)
    # A source may leave out the tag and the platform: the build writes them.
    del document["python_tag"], document["platform"]
    return (json.dumps(document, indent=2) + "\n").encode()


def _files(changes: dict[str, bytes | None] | None = None) -> dict[str, bytes]:
    """Return the files of a valid source of ``sample``, with ``changes``; a change of ``None`` removes the file."""
    files: dict[str, bytes] = {
        "pyproject.toml": _PYPROJECT.encode(),
        "uv.lock": _LOCK.encode(),
        "infrahub-sync-adapter.json": _declaration(),
        f"{_PACKAGE}/__init__.py": b"",
        f"{_PACKAGE}/adapter.py": b"class SampleAdapter: ...\n\n\nclass SampleModel: ...\n",
    }
    for path, content in (changes or {}).items():
        if content is None:
            files.pop(path, None)
        else:
            files[path] = content
    return files


def _refusal(files: dict[str, bytes]) -> SourceArchiveError:
    with pytest.raises(SourceArchiveError) as refused:
        check_source(files, provided=_PROVIDED)
    return refused.value


def test_a_valid_source_passes() -> None:
    source = check_source(_files(), provided=_PROVIDED)

    assert (source.declaration.name, source.package, source.project_name, source.project_version) == (
        "sample",
        _PACKAGE,
        "infrahub-sync-sample",
        "1.0.0",
    )
    assert (source.declaration_document["python_tag"], source.declaration_document["platform"]) == ("py3", "any")
    assert [package.name for package in source.lock.libraries(_PROVIDED, None)] == ["demo-helper", "pynetbox"]


def test_the_default_limit_of_a_source_is_16_mebibytes() -> None:
    assert (_LIMITS.max_file_bytes, SOURCE_ARCHIVE_MAX_BYTES) == (16 * 1024 * 1024, 16 * 1024 * 1024)


def test_no_function_packs_or_reads_an_uploaded_source_archive() -> None:
    """T217: the packing of a project and the read of an uploaded source archive are removed (FR-060)."""
    assert not hasattr(source_archive, "pack_project")
    assert not hasattr(source_archive, "read_source_archive")


# --- One refusal of each code ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "field", "detail"),
    [
        pytest.param({"README.md": b"x"}, "README.md", "holds a member that is not", id="other-root-file"),
        pytest.param({"tests/test_x.py": b""}, "tests/test_x.py", "holds a member that is not", id="tests"),
        pytest.param({"setup.py": b""}, "setup.py", "holds a member that is not", id="root-module"),
        pytest.param({f"{_PACKAGE}/adapter.pyc": b""}, f"{_PACKAGE}/adapter.pyc", "byte code", id="byte-code"),
        pytest.param(
            {f"{_PACKAGE}/__pycache__/adapter.cpython-313.pyc": b""},
            f"{_PACKAGE}/__pycache__/adapter.cpython-313.pyc",
            "byte code",
            id="pycache",
        ),
        pytest.param({f"{_PACKAGE}/x.pth": b""}, f"{_PACKAGE}/x.pth", "run or import by itself", id="pth"),
        pytest.param(
            {f"{_PACKAGE}/sitecustomize.py": b""},
            f"{_PACKAGE}/sitecustomize.py",
            "run or import by itself",
            id="sitecustomize",
        ),
        pytest.param({"pyproject.toml": None}, "pyproject.toml", "no pyproject.toml", id="no-pyproject"),
        pytest.param(
            {"infrahub-sync-adapter.json": None},
            "infrahub-sync-adapter.json",
            "no infrahub-sync-adapter.json",
            id="no-declaration",
        ),
        pytest.param(
            {"infrahub-sync-adapter.json": b"{"}, "infrahub-sync-adapter.json", "declaration", id="declaration"
        ),
        pytest.param(
            {f"{_PACKAGE}/adapter.py": None},
            "infrahub-sync-adapter.json:entry",
            f"'{_PACKAGE}.adapter' that entry",
            id="entry-module-missing",
        ),
        pytest.param({"pyproject.toml": b"[project"}, "pyproject.toml", "not TOML", id="pyproject-not-toml"),
        pytest.param(
            {"pyproject.toml": _PYPROJECT.replace('version = "1.0.0"', 'dynamic = ["version"]').encode()},
            "project.version",
            "dynamic",
            id="dynamic-version",
        ),
        pytest.param(
            {
                "pyproject.toml": _PYPROJECT.replace(
                    'dependencies = ["infrahub-sync>=3.0.0a1,<4", "pynetbox>=7,<8"]', 'dynamic = ["dependencies"]'
                ).encode()
            },
            "project.dependencies",
            "dynamic",
            id="dynamic-dependencies",
        ),
    ],
)
def test_a_source_that_breaks_a_rule_is_refused_as_invalid(
    changes: dict[str, bytes | None], field: str, detail: str
) -> None:
    refused = _refusal(_files(changes))

    assert (refused.code, refused.details["field"]) == ("adapter-source-invalid", field)
    assert detail in str(refused)


def test_a_source_without_a_lock_is_refused() -> None:
    refused = _refusal(_files({"uv.lock": None}))

    assert refused.code == "adapter-source-lock-missing"
    assert "run `uv lock`" in str(refused)


def test_a_lock_that_does_not_agree_with_pyproject_is_refused() -> None:
    refused = _refusal(_files({"pyproject.toml": _PYPROJECT.replace('"pynetbox>=7,<8"', '"httpx2"').encode()}))

    assert refused.code == "adapter-source-lock-unreadable"
    assert "'httpx2', 'pynetbox'" in str(refused)


def test_a_lock_that_takes_a_library_from_a_local_path_is_refused() -> None:
    lock = _LOCK.replace(
        f'name = "demo-helper"\nversion = "3.10"\nsource = {{ registry = "{_PYPI}" }}',
        'name = "demo-helper"\nversion = "3.10"\nsource = { editable = "../demo-helper" }',
    )

    refused = _refusal(_files({"uv.lock": lock.encode()}))

    assert (refused.code, refused.details) == ("adapter-source-local-path", {"library": "demo-helper"})
    assert "publish it to the package index" in str(refused)


def test_a_directory_source_whose_files_the_source_does_not_hold_is_refused() -> None:
    lock = _LOCK.replace(
        f'name = "demo-helper"\nversion = "3.10"\nsource = {{ registry = "{_PYPI}" }}',
        'name = "demo-helper"\nversion = "3.10"\nsource = { directory = "../demo-helper" }',
    )

    refused = _refusal(_files({"uv.lock": lock.encode()}))

    assert (refused.code, refused.details) == ("adapter-source-local-path", {"library": "demo-helper"})
    assert "the directory '../demo-helper' of the library 'demo-helper' holds no pyproject.toml" in str(refused)


# --- Another adapter of the same repository, through a directory source (ADR 0073) ----------------


def _chain(changes: dict[str, bytes | None] | None = None) -> dict[str, bytes]:
    files = chain_source()
    for path, content in (changes or {}).items():
        if content is None:
            files.pop(path, None)
        else:
            files[path] = content
    return files


def _chain_refusal(changes: dict[str, bytes | None]) -> SourceArchiveError:
    with pytest.raises(SourceArchiveError) as refused:
        check_source(_chain(changes), provided=_PROVIDED)
    return refused.value


def test_a_source_with_two_members_passes_and_names_each_member() -> None:
    source = check_source(_chain(), provided=_PROVIDED)

    assert [
        (member.path, member.project_name, member.project_version, member.package, member.dependencies)
        for member in source.members
    ] == [
        ("../django", "infrahub-sync-django", "1.0.0", "infrahub_sync_django", (_SYNC, "infrahub-sync-generic")),
        ("../generic", "infrahub-sync-generic", "1.1.0", "infrahub_sync_generic", (_SYNC, "marker-lib==1.0.0")),
    ]
    assert sorted(source.members[1].files) == ["infrahub_sync_generic/__init__.py", "infrahub_sync_generic/adapter.py"]
    assert [package.name for package in source.lock.libraries(_PROVIDED, None)] == ["marker-lib"]
    # The paths of the installed layout: the files of the adapter, then the package of each member.
    assert "infrahub_sync_generic/adapter.py" in source.installed_paths
    assert not any(path.startswith("..") for path in source.installed_paths)


def test_a_source_with_no_member_has_no_member() -> None:
    """FR-011: a lock with no directory source gives the source of today."""
    assert not check_source(_files(), provided=_PROVIDED).members


def test_a_file_of_a_directory_that_the_lock_does_not_name_is_refused() -> None:
    refused = _chain_refusal({"../unused/infrahub_sync_unused/adapter.py": b""})

    assert (refused.code, refused.details["field"]) == (
        "adapter-source-invalid",
        "../unused/infrahub_sync_unused/adapter.py",
    )
    assert "does not name" in str(refused)


def test_a_file_of_a_member_outside_its_package_is_refused() -> None:
    refused = _chain_refusal({"../generic/tests/test_generic.py": b""})

    assert (refused.code, refused.details["field"]) == ("adapter-source-invalid", "../generic/tests/test_generic.py")


@pytest.mark.parametrize(
    ("changes", "condition"),
    [
        pytest.param({"../generic/pyproject.toml": None}, "holds no pyproject.toml", id="no-pyproject"),
        pytest.param(
            {"../generic/infrahub-sync-adapter.json": None}, "holds no infrahub-sync-adapter.json", id="no-declaration"
        ),
        pytest.param(
            {"../generic/infrahub-sync-adapter.json": b'{"entry": {}}'},
            "names no one top-level package",
            id="no-entry",
        ),
        pytest.param({"../generic/setup.py": b""}, "has a build step of its own: it holds setup.py", id="setup-py"),
        pytest.param(
            {
                "../generic/pyproject.toml": chain_source()["../generic/pyproject.toml"].replace(
                    b'version = "1.1.0"', b'dynamic = ["version"]'
                )
            },
            "has a build step of its own",
            id="dynamic-version",
        ),
    ],
)
def test_a_member_that_cannot_be_installed_as_files_is_refused_with_its_name(
    changes: dict[str, bytes | None], condition: str
) -> None:
    refused = _chain_refusal(changes)

    assert (refused.code, refused.details) == ("adapter-source-local-path", {"library": "infrahub-sync-generic"})
    assert "'../generic'" in str(refused)
    assert condition in str(refused)


@pytest.mark.parametrize(
    ("change", "detail"),
    [
        pytest.param((b'version = "1.1.0"', b'version = "1.2.0"'), "records the version 1.1.0", id="version"),
        pytest.param((b'name = "infrahub-sync-generic"', b'name = "infrahub-sync-other"'), "names", id="name"),
        pytest.param((b', "marker-lib==1.0.0"', b""), "'marker-lib'", id="dependencies"),
    ],
)
def test_a_member_that_does_not_agree_with_the_lock_is_refused(change: tuple[bytes, bytes], detail: str) -> None:
    pyproject = chain_source()["../generic/pyproject.toml"].replace(*change)

    refused = _chain_refusal({"../generic/pyproject.toml": pyproject})

    assert refused.code == "adapter-source-lock-unreadable"
    assert "infrahub-sync-generic" in str(refused)
    assert detail in str(refused)


@pytest.mark.parametrize(
    ("name", "code"),
    [
        pytest.param("_speedups.cpython-313-x86_64-linux-gnu.so", "adapter-source-compiled-code", id="compiled"),
        pytest.param("adapter.pyc", "adapter-source-invalid", id="byte-code"),
        pytest.param("x.pth", "adapter-source-invalid", id="pth"),
    ],
)
def test_the_member_rules_of_the_package_apply_to_the_package_of_a_member(name: str, code: str) -> None:
    path = f"../generic/infrahub_sync_generic/{name}"

    refused = _chain_refusal({path: b"\x7fELF"})

    assert (refused.code, refused.details["field"]) == (code, path)


def test_a_member_whose_package_is_the_package_of_the_adapter_is_refused() -> None:
    files = _chain()
    declaration = json.loads(files["../generic/infrahub-sync-adapter.json"])
    declaration["entry"] = {key: value.replace("generic", "peering") for key, value in declaration["entry"].items()}
    files["../generic/infrahub-sync-adapter.json"] = json.dumps(declaration).encode()

    with pytest.raises(SourceArchiveError) as refused:
        check_source(files, provided=_PROVIDED)

    assert refused.value.code == "adapter-source-invalid"
    assert "infrahub_sync_peering" in str(refused.value)


def test_the_path_to_sync_itself_is_accepted() -> None:
    source = check_source(_files(), provided=_PROVIDED)

    assert source.lock.project.requirements[0].name == "infrahub-sync"


def test_a_project_that_states_installer_arguments_is_refused() -> None:
    pyproject = _PYPROJECT + '\n[tool.infrahub-sync.adapter-build]\ninstaller-arguments = ["--extra-index-url", "x"]\n'

    refused = _refusal(_files({"pyproject.toml": pyproject.encode()}))

    assert (refused.code, refused.details) == (
        "adapter-source-installer-arguments",
        {"field": "tool.infrahub-sync.adapter-build.installer-arguments"},
    )
    assert "installer-arguments" in str(refused)
    assert "INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS" in str(refused)


def test_a_project_whose_tool_tables_name_an_index_is_not_read_for_it() -> None:
    pyproject = _PYPROJECT + '\n[[tool.uv.index]]\nurl = "https://mirror.example/simple"\n'

    source = check_source(_files({"pyproject.toml": pyproject.encode()}), provided=_PROVIDED)

    assert source.project_name == "infrahub-sync-sample"


@pytest.mark.parametrize("suffix", [".so", ".pyd", ".dylib", ".dll"])
def test_compiled_code_in_the_package_is_refused(suffix: str) -> None:
    name = f"{_PACKAGE}/_speedups.cpython-313-x86_64-linux-gnu{suffix}"

    refused = _refusal({**_files(), name: b"\x7fELF"})

    assert (refused.code, refused.details) == ("adapter-source-compiled-code", {"field": name})
    assert "not supported in Sync 3.0" in str(refused)


def test_the_name_of_the_adapter_that_is_part_of_sync_is_refused() -> None:
    name = "infrahub"
    files = _files({"infrahub-sync-adapter.json": _declaration(name=name)})

    with pytest.raises(AdapterFileRefusedError) as refused:
        check_source(files, provided=_PROVIDED, reserved=check_sync_adapter_name)

    assert (refused.value.code, refused.value.details) == ("adapter-name-reserved", {"name": name})


def test_a_name_that_the_image_carries_passes() -> None:
    """T217: the reserved names of the image are removed (FR-020 removed): ``netbox`` installs from any source."""
    files = _files({"infrahub-sync-adapter.json": _declaration(name="netbox")})

    assert check_source(files, provided=_PROVIDED, reserved=check_sync_adapter_name).declaration.name == "netbox"


def test_the_name_is_checked_right_after_the_declaration() -> None:
    files = _files({"infrahub-sync-adapter.json": _declaration(name="infrahub"), "uv.lock": b"[broken"})

    with pytest.raises(AdapterFileRefusedError):
        check_source(files, provided=_PROVIDED, reserved=check_sync_adapter_name)


# --- The files of a project directory -------------------------------------------------------------


def _project(directory: Path, files: dict[str, bytes] | None = None) -> Path:
    for path, content in (files or _files()).items():
        target = directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return directory


def test_the_files_of_a_project_leave_out_what_a_source_does_not_hold(tmp_path: Path) -> None:
    project = _project(tmp_path / "project")
    outside = tmp_path / "outside.py"
    outside.write_text("secret = 1\n")
    for path, content in {
        ".venv/lib/site.py": b"",
        "tests/test_adapter.py": b"",
        "README.md": b"",
        f"{_PACKAGE}/__pycache__/adapter.cpython-313.pyc": b"",
        f"{_PACKAGE}/old.pyc": b"",
    }.items():
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        (project / path).write_bytes(content)
    (project / _PACKAGE / "linked.py").symlink_to(outside)
    (project / _PACKAGE / "linked_directory").symlink_to(tmp_path)

    assert project_files(project) == _files()


def test_the_files_of_a_project_without_a_lock_are_refused(tmp_path: Path) -> None:
    project = _project(tmp_path / "project", _files({"uv.lock": None}))

    with pytest.raises(SourceArchiveError) as refused:
        project_files(project)

    assert refused.value.code == "adapter-source-lock-missing"
    assert str(refused.value).startswith("the project has no uv.lock")
