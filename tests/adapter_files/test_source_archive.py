"""The source archive of an adapter project: the rules, one refusal of each code, and the packing (spec 031, T151).

``contracts/adapter-file.md``, "The source archive", states the rules; ``contracts/http-api.md`` states
the codes of ``POST /api/adapters/install/source``. The test project ``sample`` requires Sync and
``pynetbox``; its lock records both, Sync from the path of the repository root as the maintained
projects do.
"""

from __future__ import annotations

import importlib.util
import json
import stat
import sys
import zipfile
from functools import partial
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.adapter_files.source_archive import (
    SOURCE_ARCHIVE_MAX_BYTES,
    SourceArchiveError,
    check_source,
    pack_project,
    project_files,
    read_source_archive,
    source_archive_limits,
)
from infrahub_sync.service.adapter_checks import AdapterFileRefusedError, check_reserved_name
from tests.adapter_files.archives import declaration_document, entry, zip_bytes

if TYPE_CHECKING:
    from infrahub_sync.adapter_files.archive import ArchiveLimits

pytestmark = pytest.mark.skipif(
    sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None,
    reason="reading a source needs tomllib (Python 3.11) or tomli",
)

_PROVIDED = packaged_provided_libraries().versions
_LIMITS = source_archive_limits()
_ADAPTERS = Path(__file__).resolve().parents[2] / "adapters"
_PACKAGE = "infrahub_sync_sample"
_PYPI = "https://pypi.org/simple"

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


def _archive(files: dict[str, bytes]) -> bytes:
    return zip_bytes(dict(files))


def _refusal(files: dict[str, bytes], *, limits: ArchiveLimits = _LIMITS) -> SourceArchiveError:
    with pytest.raises(SourceArchiveError) as refused:
        read_source_archive(_archive(files), limits=limits, provided=_PROVIDED)
    return refused.value


def test_a_valid_source_archive_passes() -> None:
    source = read_source_archive(_archive(_files()), limits=_LIMITS, provided=_PROVIDED)

    assert (source.declaration.name, source.package, source.project_name, source.project_version) == (
        "sample",
        _PACKAGE,
        "infrahub-sync-sample",
        "1.0.0",
    )
    assert (source.declaration_document["python_tag"], source.declaration_document["platform"]) == ("py3", "any")
    assert [package.name for package in source.lock.libraries(_PROVIDED, None)] == ["demo-helper", "pynetbox"]


def test_the_default_limit_of_a_source_archive_is_16_mebibytes() -> None:
    assert (_LIMITS.max_file_bytes, SOURCE_ARCHIVE_MAX_BYTES) == (16 * 1024 * 1024, 16 * 1024 * 1024)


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


@pytest.mark.parametrize(
    ("archive", "detail"),
    [
        pytest.param(b"not a zip archive", "not a zip archive", id="not-zip"),
        pytest.param(zip_bytes({"../uv.lock": b""}), "'..' component", id="parent-component"),
        pytest.param(zip_bytes({"/uv.lock": b""}), "absolute path", id="absolute-path"),
    ],
)
def test_an_archive_that_breaks_the_archive_rules_is_refused_as_invalid(archive: bytes, detail: str) -> None:
    with pytest.raises(SourceArchiveError) as refused:
        read_source_archive(archive, limits=_LIMITS, provided=_PROVIDED)

    assert (refused.value.code, refused.value.details) == ("adapter-source-invalid", {"field": "archive"})
    assert detail in str(refused.value)
    assert "source archive" in str(refused.value)


def test_an_archive_with_a_link_is_refused_as_invalid() -> None:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in _files().items():
            archive.writestr(entry(name), content)
        archive.writestr(entry(f"{_PACKAGE}/link.py", mode=stat.S_IFLNK | 0o777), "../../etc/passwd")

    with pytest.raises(SourceArchiveError) as refused:
        read_source_archive(buffer.getvalue(), limits=_LIMITS, provided=_PROVIDED)

    assert (refused.value.code, str(refused.value)) == (
        "adapter-source-invalid",
        "a member of the source archive is not a regular file",
    )


def test_an_archive_above_the_limit_is_refused_as_too_large() -> None:
    data = _archive(_files())

    refused = _refusal(_files(), limits=source_archive_limits(len(data) - 1))

    assert (refused.code, refused.details) == (
        "adapter-source-too-large",
        {"limit": "file-bytes", "maximum": len(data) - 1},
    )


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
        'name = "demo-helper"\nversion = "3.10"\nsource = { directory = "../demo-helper" }',
    )

    refused = _refusal(_files({"uv.lock": lock.encode()}))

    assert (refused.code, refused.details) == ("adapter-source-local-path", {"library": "demo-helper"})
    assert "publish it to the package index" in str(refused)


def test_the_path_to_sync_itself_is_accepted() -> None:
    source = read_source_archive(_archive(_files()), limits=_LIMITS, provided=_PROVIDED)

    assert source.lock.project.requirements[0].name == "infrahub-sync"


def test_a_project_that_states_installer_arguments_is_refused() -> None:
    pyproject = _PYPROJECT + '\n[tool.infrahub-sync.adapter-build]\ninstaller-arguments = ["--extra-index-url", "x"]\n'

    refused = _refusal(_files({"pyproject.toml": pyproject.encode()}))

    assert (refused.code, refused.details) == (
        "adapter-source-installer-arguments",
        {"field": "tool.infrahub-sync.adapter-build.installer-arguments"},
    )
    assert "installer-arguments" in str(refused)
    assert "INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS" in str(refused)


def test_a_project_whose_tool_tables_name_an_index_is_not_read_for_it() -> None:
    pyproject = _PYPROJECT + '\n[[tool.uv.index]]\nurl = "https://mirror.example/simple"\n'

    source = read_source_archive(
        _archive(_files({"pyproject.toml": pyproject.encode()})), limits=_LIMITS, provided=_PROVIDED
    )

    assert source.project_name == "infrahub-sync-sample"


@pytest.mark.parametrize("suffix", [".so", ".pyd", ".dylib", ".dll"])
def test_compiled_code_in_the_package_is_refused(suffix: str) -> None:
    name = f"{_PACKAGE}/_speedups.cpython-313-x86_64-linux-gnu{suffix}"

    refused = _refusal({**_files(), name: b"\x7fELF"})

    assert (refused.code, refused.details) == ("adapter-source-compiled-code", {"field": name})
    assert "not supported in Sync 3.0" in str(refused)


@pytest.mark.parametrize(
    ("name", "image_names"),
    [
        pytest.param("sample", frozenset({"sample"}), id="name-of-the-image-list"),
        pytest.param("infrahub", frozenset(), id="name-of-a-part-of-sync"),
        pytest.param("genericrestapi", frozenset(), id="genericrestapi"),
    ],
)
def test_a_reserved_name_is_refused(name: str, image_names: frozenset[str]) -> None:
    files = _files({"infrahub-sync-adapter.json": _declaration(name=name)})

    with pytest.raises(AdapterFileRefusedError) as refused:
        read_source_archive(
            _archive(files),
            limits=_LIMITS,
            provided=_PROVIDED,
            reserved=partial(check_reserved_name, image_names=image_names),
        )

    assert (refused.value.code, refused.value.details) == ("adapter-name-reserved", {"name": name})


def test_the_reserved_name_is_checked_right_after_the_declaration() -> None:
    files = _files({"infrahub-sync-adapter.json": _declaration(name="netbox"), "uv.lock": b"[broken"})

    with pytest.raises(AdapterFileRefusedError):
        check_source(files, provided=_PROVIDED, reserved=partial(check_reserved_name, image_names={"netbox"}))


# --- The packing of a project directory -----------------------------------------------------------


def _project(directory: Path, files: dict[str, bytes] | None = None) -> Path:
    for path, content in (files or _files()).items():
        target = directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return directory


def test_a_packed_project_passes_the_rules(tmp_path: Path) -> None:
    project = _project(tmp_path / "project")

    data = pack_project(project)

    assert read_source_archive(data, limits=_LIMITS, provided=_PROVIDED).files == _files()
    assert data == pack_project(project), "the same files give the same archive"


def test_packing_leaves_out_what_a_source_does_not_hold(tmp_path: Path) -> None:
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

    assert set(project_files(project)) == set(_files())


def test_packing_a_project_without_a_lock_is_refused_before_anything_is_sent(tmp_path: Path) -> None:
    project = _project(tmp_path / "project", _files({"uv.lock": None}))

    with pytest.raises(SourceArchiveError) as refused:
        pack_project(project)

    assert refused.value.code == "adapter-source-lock-missing"
    assert str(refused.value).startswith("the project has no uv.lock")


def test_packing_a_project_without_the_package_of_entry_is_refused(tmp_path: Path) -> None:
    project = _project(tmp_path / "project", _files({f"{_PACKAGE}/__init__.py": None, f"{_PACKAGE}/adapter.py": None}))

    with pytest.raises(SourceArchiveError) as refused:
        pack_project(project)

    assert (refused.value.code, refused.value.details) == ("adapter-source-invalid", {"field": _PACKAGE})


@pytest.mark.parametrize("name", ["netbox", "nautobot"])
def test_a_maintained_project_packs_into_a_source_that_passes(name: str) -> None:
    if not (_ADAPTERS / name).is_dir():
        pytest.skip(f"the project {name} is not in this repository")

    source = read_source_archive(pack_project(_ADAPTERS / name), limits=_LIMITS, provided=_PROVIDED)

    assert source.declaration.name == name
    assert all(
        path.startswith((f"{source.package}/", "pyproject.toml", "uv.lock", "infrahub")) for path in source.files
    )
