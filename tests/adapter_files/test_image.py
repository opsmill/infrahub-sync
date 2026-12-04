"""The adapter files of the image (T057): the build of every project, the development version and the list.

Each build test builds real adapter files with the one build code (T174), from copies of the test
adapter project of `tests/fixtures/adapter_projects/sample/`, as `tests/adapter_files/test_build.py`
does. The test adapter has no library to download, so no index is read.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest

import infrahub_sync
from infrahub_sync.adapter_files import image as image_module
from infrahub_sync.adapter_files.archive import read_archive
from infrahub_sync.adapter_files.build import (
    PUBLIC_PACKAGE_INDEX,
    AdapterBuildError,
    build_adapter_file,
    replace_version,
)
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME, parse_declaration
from infrahub_sync.adapter_files.image import (
    URLLIB3_FUTURE_ISOLATION_INDEX,
    adapter_projects,
    build_image_adapter_files,
    development_version,
    main,
)
from infrahub_sync.adapter_files.names import (
    IMAGE_ADAPTERS_FILE_NAME,
    IMAGE_ADAPTERS_LIST,
    ImageAdapterFile,
    ImageAdaptersError,
    image_adapter_files,
    image_adapters_document,
    parse_image_adapter_files,
)
from infrahub_sync.product_store.models import normalized_adapter_version
from infrahub_sync.product_store.store import adapter_file_key
from tasks import ns
from tests.adapter_files.archives import LIMITS

REPO_ROOT = Path(__file__).parents[2]
SAMPLE_PROJECTS = Path(__file__).parents[1] / "fixtures" / "adapter_projects" / "sample"
DEVELOPMENT_VERSION = re.compile(r"^1\.0\.0\.dev0\+g[0-9a-f]{8}$")
SHA256 = "0123456789abcdef" * 4


def _projects(tmp_path: Path, *names: str) -> Path:
    """Return a directory of adapter projects that holds one copy of the test adapter project for each name."""
    directory = tmp_path / "adapters"
    directory.mkdir()
    for name in names:
        shutil.copytree(SAMPLE_PROJECTS / "1.0.0", directory / name, ignore=shutil.ignore_patterns("__pycache__"))
    return directory


# --- The list of the Sync package ----------------------------------------------------------------


def test_the_sync_package_holds_no_list_and_the_image_holds_it_outside_the_package() -> None:
    """Decision 4 of 2026-11-30: one list, at one path, in every image."""
    assert not (Path(infrahub_sync.__file__).parent / IMAGE_ADAPTERS_FILE_NAME).exists()
    assert Path("/opt/infrahub-sync") / IMAGE_ADAPTERS_FILE_NAME == IMAGE_ADAPTERS_LIST


def test_a_list_that_does_not_exist_is_an_empty_list(tmp_path: Path) -> None:
    assert image_adapter_files(tmp_path / "absent.json") == ()


def test_the_list_is_read_from_the_path_it_is_given(tmp_path: Path) -> None:
    files = (ImageAdapterFile(name="netbox", version="1.0.0", sha256=SHA256),)
    listing = tmp_path / IMAGE_ADAPTERS_FILE_NAME
    listing.write_text(image_adapters_document(files), encoding="utf-8")

    assert image_adapter_files(listing) == files


def test_a_list_at_the_path_that_does_not_have_its_shape_is_refused(tmp_path: Path) -> None:
    listing = tmp_path / IMAGE_ADAPTERS_FILE_NAME
    listing.write_text("[]", encoding="utf-8")

    with pytest.raises(ImageAdaptersError):
        image_adapter_files(listing)


def test_the_command_writes_the_list_of_the_image_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    written: list[Path] = []

    def build(_projects: Path, _output: Path, listing: Path, **_settings: object) -> tuple[ImageAdapterFile, ...]:
        written.append(listing)
        return ()

    monkeypatch.setattr("infrahub_sync.adapter_files.image.build_image_adapter_files", build)

    assert main([str(tmp_path / "absent"), str(tmp_path / "output")]) == 0
    assert written == [IMAGE_ADAPTERS_LIST]


def test_the_release_lock_of_signed_files_is_removed() -> None:
    """Decision F of 2026-11-30: no signed release, so no list of released files."""
    assert not (REPO_ROOT / "adapters" / "release-lock.json").exists()


def test_a_written_list_is_read_back_ordered_by_name_and_version() -> None:
    files = (
        ImageAdapterFile(name="netbox", version="1.0.0.dev0+g00000000", sha256="b" * 64),
        ImageAdapterFile(name="aci", version="2.0.0", sha256="a" * 64),
    )

    document = image_adapters_document(files)

    assert parse_image_adapter_files(document) == (files[1], files[0])
    assert document.endswith("}\n")


@pytest.mark.parametrize(
    "document",
    [
        "not json",
        "[]",
        "{}",
        '{"image_adapters": {}}',
        '{"image_adapters": [], "other": []}',
        '{"image_adapters": ["netbox"]}',
        json.dumps({"image_adapters": [{"name": "netbox", "version": "1.0.0"}]}),
        json.dumps({"image_adapters": [{"name": "netbox", "version": "1.0.0", "sha256": SHA256, "path": "x"}]}),
        json.dumps({"image_adapters": [{"name": "", "version": "1.0.0", "sha256": SHA256}]}),
        json.dumps({"image_adapters": [{"name": "netbox", "version": 1, "sha256": SHA256}]}),
        json.dumps({"image_adapters": [{"name": "netbox", "version": "1.0.0", "sha256": SHA256.upper()}]}),
        json.dumps({"image_adapters": [{"name": "netbox", "version": "1.0.0", "sha256": SHA256[:-1]}]}),
        json.dumps(
            {
                "image_adapters": [
                    {"name": "netbox", "version": "1.0.0", "sha256": SHA256},
                    {"name": "aci", "version": "1.0.0", "sha256": SHA256},
                ]
            }
        ),
        json.dumps(
            {
                "image_adapters": [
                    {"name": "netbox", "version": "1.0.0", "sha256": "a" * 64},
                    {"name": "netbox", "version": "1.0.0", "sha256": "b" * 64},
                ]
            }
        ),
    ],
)
def test_a_list_with_another_shape_is_refused(document: str) -> None:
    with pytest.raises(ImageAdaptersError, match=r"^image adapters: "):
        parse_image_adapter_files(document)


# --- The development version ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("project_version", "expected"),
    [
        ("1.5.0", "1.5.0.dev0+g01234567"),
        ("v1.5", "1.5.dev0+g01234567"),
        ("2.0.0a1", "2.0.0a1.dev0+g01234567"),
        ("1.0.0.post2", "1.0.0.post2.dev0+g01234567"),
    ],
)
def test_the_development_version_holds_the_first_eight_characters_of_the_checksum(
    project_version: str, expected: str
) -> None:
    version = development_version(project_version, SHA256)

    assert version == expected
    # The store records the version as it is, and the object store accepts it in a key.
    assert normalized_adapter_version(version) == version
    assert adapter_file_key("sample", version, SHA256).split("/")[2] == version


@pytest.mark.parametrize("project_version", ["1.0.0.dev1", "1.0.0+local", "not a version"])
def test_a_project_version_that_cannot_take_the_development_version_is_refused(project_version: str) -> None:
    with pytest.raises(AdapterBuildError):
        development_version(project_version, SHA256)


# --- The projects --------------------------------------------------------------------------------


def test_a_project_is_a_directory_with_a_pyproject(tmp_path: Path) -> None:
    directory = _projects(tmp_path, "netbox", "aci")
    (directory / "notes.json").write_text("{}", encoding="utf-8")
    (directory / "notes").mkdir()

    assert [path.name for path in adapter_projects(directory)] == ["aci", "netbox"]
    assert adapter_projects(tmp_path / "absent") == ()


def test_the_repository_directory_of_adapter_projects_can_be_read() -> None:
    for project in adapter_projects(REPO_ROOT / "adapters"):
        assert (project / "pyproject.toml").is_file()


# --- The build -----------------------------------------------------------------------------------


@pytest.mark.parametrize("directory_state", ["present", "absent"])
def test_a_build_of_no_project_creates_the_directory_and_writes_an_empty_list(
    tmp_path: Path, directory_state: str
) -> None:
    directory = tmp_path / "adapters"
    if directory_state == "present":
        directory.mkdir()
        (directory / "notes.json").write_text("{}", encoding="utf-8")
    listing = tmp_path / "image_adapters.json"
    listing.write_text("stale", encoding="utf-8")

    files = build_image_adapter_files(directory, tmp_path / "output" / "adapters", listing)

    assert files == ()
    assert list((tmp_path / "output" / "adapters").iterdir()) == []
    assert parse_image_adapter_files(listing.read_bytes()) == ()


def test_the_build_runs_when_the_environment_asks_uv_for_byte_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Sync image sets `UV_COMPILE_BYTECODE` for its adapter files stage, and the build states the opposite option."""
    monkeypatch.setenv("UV_COMPILE_BYTECODE", "1")

    built = build_adapter_file(SAMPLE_PROJECTS / "1.0.0", tmp_path)

    assert built.path.is_file()
    assert not [name for name in read_archive(built.path, LIMITS).members if name.endswith(".pyc")]


def test_replace_version_refuses_a_text_that_is_not_a_version(tmp_path: Path) -> None:
    own = build_adapter_file(SAMPLE_PROJECTS / "1.0.0", tmp_path / "own")

    with pytest.raises(AdapterBuildError) as error:
        replace_version(own, "not a version", tmp_path / "image")

    assert error.value.code == "adapter-declaration-invalid"
    assert not (tmp_path / "image").exists()


def test_each_file_gets_a_development_version_and_the_list_names_it(tmp_path: Path) -> None:
    directory = _projects(tmp_path, "sample")
    output = tmp_path / "output"
    listing = tmp_path / "image_adapters.json"

    files = build_image_adapter_files(directory, output, listing)

    assert len(files) == 1
    file = files[0]
    assert file.name == "sample"
    assert DEVELOPMENT_VERSION.fullmatch(file.version)
    written = sorted(output.iterdir())
    assert [path.name for path in written] == [f"sample-{file.version}-py3-any.adapter.zip"]
    assert file.sha256 == hashlib.sha256(written[0].read_bytes()).hexdigest()
    # The eight characters are those of the file that the project gives with its own version.
    with_own_version = build_adapter_file(directory / "sample", tmp_path / "own")
    assert file.version == f"1.0.0.dev0+g{with_own_version.sha256[:8]}"
    assert file.sha256 != with_own_version.sha256
    declaration = parse_declaration(read_archive(written[0], LIMITS).declaration)
    assert (declaration.name, declaration.version) == ("sample", file.version)
    assert parse_image_adapter_files(listing.read_bytes()) == files
    # The file of the image is the file with the project's own version, with the declaration changed only.
    with zipfile.ZipFile(written[0]) as shipped, zipfile.ZipFile(with_own_version.path) as own:
        changed = {name for name in own.namelist() if own.read(name) != shipped.read(name)}
        assert shipped.namelist() == own.namelist()
    assert changed == {DECLARATION_FILE_NAME}
    # And it holds the bytes of the file with the project's own version, with the development version written in.
    rebuilt = replace_version(with_own_version, file.version, tmp_path / "rebuilt")
    assert rebuilt.sha256 == file.sha256


def test_unchanged_source_gives_the_same_version_and_bytes_and_changed_source_another_version(tmp_path: Path) -> None:
    directory = _projects(tmp_path, "sample")
    listing = tmp_path / "image_adapters.json"

    first = build_image_adapter_files(directory, tmp_path / "first", listing)
    first_list = listing.read_bytes()
    second = build_image_adapter_files(directory, tmp_path / "second", listing)

    assert second == first
    assert listing.read_bytes() == first_list
    assert [path.read_bytes() for path in sorted((tmp_path / "first").iterdir())] == [
        path.read_bytes() for path in sorted((tmp_path / "second").iterdir())
    ]

    module = directory / "sample" / "infrahub_sync_sample" / "adapter.py"
    module.write_text(module.read_text(encoding="utf-8") + "\nCHANGED = True\n", encoding="utf-8")
    changed = build_image_adapter_files(directory, tmp_path / "changed", listing)

    assert changed[0].name == "sample"
    assert DEVELOPMENT_VERSION.fullmatch(changed[0].version)
    assert changed[0].version != first[0].version
    assert changed[0].sha256 != first[0].sha256


def test_two_projects_with_one_adapter_name_are_refused_and_the_list_stays(tmp_path: Path) -> None:
    directory = _projects(tmp_path, "one", "two")
    listing = tmp_path / "image_adapters.json"
    listing.write_text(image_adapters_document(()), encoding="utf-8")

    with pytest.raises(AdapterBuildError, match="two adapter projects state the adapter name 'sample'"):
        build_image_adapter_files(directory, tmp_path / "output", listing)

    assert parse_image_adapter_files(listing.read_bytes()) == ()


def test_the_build_of_the_image_passes_the_target_and_the_indexes_of_its_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one build code gets the processor type and the indexes that the image stage names (FR-081, FR-082)."""
    directory = _projects(tmp_path, "sample")
    calls: list[dict[str, object]] = []
    real = image_module.build_adapter_file

    def record(project: Path, output: Path, **options: Any) -> object:  # noqa: ANN401 - the options of the build
        calls.append(options)
        return real(project, output, **options)

    monkeypatch.setattr(image_module, "build_adapter_file", record)

    build_image_adapter_files(
        directory,
        tmp_path / "output",
        tmp_path / "image_adapters.json",
        platform="linux_aarch64",
        additional_indexes=(URLLIB3_FUTURE_ISOLATION_INDEX,),
    )

    assert calls == [
        {
            "platform": "linux_aarch64",
            "provided": None,
            "index": PUBLIC_PACKAGE_INDEX,
            "additional_indexes": (URLLIB3_FUTURE_ISOLATION_INDEX,),
        }
    ]


def test_the_command_passes_its_platform_and_its_indexes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`development/Dockerfile` runs the module with `--platform` and `--additional-index`."""
    calls: list[dict[str, object]] = []

    def record(*_arguments: object, **options: object) -> tuple[ImageAdapterFile, ...]:
        calls.append(options)
        return ()

    monkeypatch.setattr(image_module, "build_image_adapter_files", record)

    code = main(
        [
            str(tmp_path / "adapters"),
            str(tmp_path / "output"),
            "--list",
            str(tmp_path / "list.json"),
            "--platform",
            "linux_x86_64",
            "--additional-index",
            URLLIB3_FUTURE_ISOLATION_INDEX,
        ]
    )

    assert code == 0
    assert calls == [
        {
            "platform": "linux_x86_64",
            "index": PUBLIC_PACKAGE_INDEX,
            "additional_indexes": (URLLIB3_FUTURE_ISOLATION_INDEX,),
        }
    ]


def test_the_isolation_index_is_the_one_that_the_lock_of_ipfabricsync_names() -> None:
    """The index that the callers pass is the index of `urllib3-future` in the lock (FR-082)."""
    lock = (REPO_ROOT / "adapters" / "ipfabricsync" / "uv.lock").read_text(encoding="utf-8")

    assert f'source = {{ registry = "{URLLIB3_FUTURE_ISOLATION_INDEX}" }}' in lock


# --- The command and the task --------------------------------------------------------------------


def test_the_command_writes_the_list_it_is_given(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    listing = tmp_path / "list.json"

    code = main([str(tmp_path / "absent"), str(tmp_path / "output"), "--list", str(listing)])

    assert code == 0
    assert (tmp_path / "output").is_dir()
    assert parse_image_adapter_files(listing.read_bytes()) == ()
    assert "0 adapter files" in capsys.readouterr().out


def test_the_command_exits_1_and_names_the_cause_when_a_project_gives_no_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = tmp_path / "adapters"
    (directory / "broken").mkdir(parents=True)
    (directory / "broken" / "pyproject.toml").write_text("[project]\nname = 'broken'\nversion = '1.0.0'\n")
    listing = tmp_path / "list.json"

    code = main([str(directory), str(tmp_path / "output"), "--list", str(listing)])

    assert code == 1
    assert "adapter-source-lock-missing" in capsys.readouterr().err
    assert not listing.exists()


def test_the_invoke_task_exists() -> None:
    assert "build-all" in ns.collections["adapters"].tasks
