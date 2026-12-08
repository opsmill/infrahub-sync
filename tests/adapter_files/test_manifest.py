"""The manifest of an installed directory and the install of a version on a worker (spec 031, T240).

A worker installs a version from its stored source and from the wheels of the package index, each
checked by ``uv --require-hashes`` against the lock. It writes the digest of the directory to a manifest
next to the directory, ``{"format": 1, "digest": "…"}`` (T229). The declaration of the directory holds
the ``python_tag`` and the ``platform`` of the worker; the version row holds neither (T233, T241). No
code of the project or of a library runs during the install (FR-064, SC-012).
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from infrahub_sync.adapter_files import manifest
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, CarriedDistribution
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME
from infrahub_sync.adapter_files.git_runtime import (
    InstalledRequirementsMismatchError,
    check_installed_requirements,
    directory_digest,
)
from infrahub_sync.adapter_files.libraries import stored_libraries_of

_UV = os.environ.get("INFRAHUB_SYNC_TEST_UV") or shutil.which("uv")
_MARKER_PROJECT = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker"


# --- The manifest --------------------------------------------------------------------------------


def test_the_manifest_holds_a_format_number_and_the_digest(tmp_path: Path) -> None:
    directory = tmp_path / "a"
    directory.mkdir()
    path = manifest.manifest_path(directory)

    manifest.write_manifest(path, "f" * 64)

    assert path == tmp_path / "a.manifest.json"
    assert json.loads(path.read_text(encoding="utf-8")) == {"format": 1, "digest": "f" * 64}
    assert manifest.read_manifest(path) == "f" * 64
    assert [entry.name for entry in tmp_path.iterdir() if entry.name.startswith(".")] == []


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not json",
        b'{"format": 2, "digest": "' + b"f" * 64 + b'"}',
        b'{"format": 1}',
        b'{"format": 1, "digest": "not-a-digest"}',
        b"[1]",
    ],
    ids=["empty", "not-json", "other-format", "no-digest", "bad-digest", "not-an-object"],
)
def test_a_manifest_that_cannot_be_read_gives_no_digest(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "a.manifest.json"
    path.write_bytes(content)

    assert manifest.read_manifest(path) is None


def test_a_missing_manifest_gives_no_digest(tmp_path: Path) -> None:
    assert manifest.read_manifest(tmp_path / "missing.manifest.json") is None


def test_a_directory_matches_its_manifest_only_with_the_same_digest(tmp_path: Path) -> None:
    directory = tmp_path / "a"
    directory.mkdir()
    (directory / "module.py").write_text("VALUE = 1\n", encoding="utf-8")
    manifest.write_manifest(manifest.manifest_path(directory), directory_digest(directory, DEFAULT_ARCHIVE_LIMITS))

    assert manifest.matches(directory, DEFAULT_ARCHIVE_LIMITS) is True
    (directory / "module.py").write_text("VALUE = 2\n", encoding="utf-8")
    assert manifest.matches(directory, DEFAULT_ARCHIVE_LIMITS) is False
    assert manifest.matches(tmp_path / "absent", DEFAULT_ARCHIVE_LIMITS) is False


# --- The install on a worker from the stored source ----------------------------------------------


@pytest.mark.skipif(_UV is None, reason="the install of the libraries runs the program uv")
@pytest.mark.skipif(sys.version_info < (3, 11), reason="the Sync service supports Python 3.11 to 3.13 only")
@pytest.mark.skipif(
    sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None,
    reason="reading a lock needs tomllib (Python 3.11) or tomli",
)
def test_a_worker_installs_the_stored_source_with_no_code_run_and_tags_only_the_directory(tmp_path: Path) -> None:
    """SC-012 (moved from the build of an adapter file): no marker file after the install on a worker."""
    pytest.importorskip("cryptography")
    from infrahub_sync.adapter_files.libraries import PURE_PLATFORM, PURE_PYTHON_TAG
    from infrahub_sync.adapter_files.source_archive import project_files
    from infrahub_sync.adapter_files.worker_download import PackageIndex, PackageIndexSetting
    from infrahub_sync.product_store.adapter_sources_stored import pack_source
    from infrahub_sync.service.settings import RuntimeNetwork
    from infrahub_sync.service.worker_install import install_version

    from .package_index import PackageIndexServer, TestAuthority, marker_library_wheel

    authority = TestAuthority(tmp_path / "authority")
    stored = pack_source(project_files(_MARKER_PROJECT))
    work = tmp_path / "work"
    work.mkdir()
    with PackageIndexServer(authority) as index:
        index.add(marker_library_wheel(tmp_path / "wheels"))
        network = RuntimeNetwork(
            setting=PackageIndexSetting(PackageIndex(index.address)),
            ca_bundle=authority.bundle(tmp_path / "bundle.pem"),
        )
        directory = install_version(stored, work, network=network, limits=DEFAULT_ARCHIVE_LIMITS, uv=_UV)

    assert directory.is_dir()
    assert (directory / "infrahub_sync_marker" / "adapter.py").is_file()
    assert (directory / "marker_lib" / "__init__.py").is_file()
    # FR-064, SC-012: nothing of the project or of the library ran.
    assert sorted(path.name for path in tmp_path.rglob("MARKER-*")) == []
    # The declaration of the directory states the tags of the worker; the version row holds none (T241).
    declaration = json.loads((directory / DECLARATION_FILE_NAME).read_text(encoding="utf-8"))
    assert (declaration["python_tag"], declaration["platform"]) == (PURE_PYTHON_TAG, PURE_PLATFORM)
    stored_declaration = json.loads(project_files(_MARKER_PROJECT)[DECLARATION_FILE_NAME])
    assert "python_tag" not in stored_declaration
    assert "platform" not in stored_declaration


def test_the_version_row_holds_no_python_tag_and_no_platform() -> None:
    from infrahub_sync.product_store.models import AdapterVersion

    assert {"python_tag", "platform", "size_bytes"}.isdisjoint(AdapterVersion.model_fields)


# --- The requirements of the installed wheels against the stored ones (T253, FR-102) -------------


def _distribution(name: str, version: str, *requires: str) -> CarriedDistribution:
    return CarriedDistribution(
        directory=f"{name.replace('-', '_')}-{version}.dist-info",
        name=name,
        version=version,
        requires=requires,
        wheel_tags=None,
        record=None,
        entry_point_groups=frozenset(),
    )


# The stored libraries of a version: the union of the requirements that the Sync API read for each
# processor type, and one row for the project of the adapter, which the directory does not carry.
_STORED = stored_libraries_of(
    (
        ("Marker_Lib", "1.0.0", ("idna>=3", "certifi; platform_machine == 'aarch64'"), ()),
        ("idna", "3.7", (), ()),
        ("infrahub-sync-marker", "1.0.0", ("marker-lib==1.0.0",), ()),
    )
)


@pytest.mark.parametrize(
    "distributions",
    [
        pytest.param((), id="no-library"),
        pytest.param((_distribution("marker-lib", "1.0.0", "idna >= 3"), _distribution("idna", "3.7")), id="same"),
        # The wheel of one processor type states only one part of the union.
        pytest.param((_distribution("marker_lib", "1.0.0", "idna>=3"),), id="part-of-the-union"),
    ],
)
def test_installed_requirements_that_the_stored_ones_hold_are_accepted(
    distributions: tuple[CarriedDistribution, ...],
) -> None:
    check_installed_requirements(distributions, _STORED)


@pytest.mark.parametrize(
    ("distributions", "library"),
    [
        pytest.param((_distribution("marker-lib", "1.0.0", "idna>=3", "urllib3"),), "marker-lib", id="requirement"),
        pytest.param((_distribution("marker-lib", "1.0.1", "idna>=3"),), "marker-lib", id="version"),
        pytest.param((_distribution("charset-normalizer", "3.3.2"),), "charset-normalizer", id="library"),
        pytest.param((_distribution("idna", "3.7", "not a requirement !"),), "idna", id="unreadable"),
    ],
)
def test_an_installed_wheel_whose_requirements_differ_from_the_stored_ones_refuses_the_version(
    distributions: tuple[CarriedDistribution, ...], library: str
) -> None:
    with pytest.raises(InstalledRequirementsMismatchError) as refused:
        check_installed_requirements(distributions, _STORED)

    assert refused.value.code == "adapter-library-metadata-mismatch"
    assert refused.value.library == library


@pytest.mark.parametrize(
    ("stored", "installed"),
    [pytest.param("1.0.post1", "1.0-1", id="normalized-stored"), pytest.param("1.0-1", "1.0.post1", id="raw-stored")],
)
def test_an_installed_version_in_another_spelling_of_the_stored_version_is_accepted(
    stored: str, installed: str
) -> None:
    """``uv.lock`` records ``1.0.post1``; the ``METADATA`` of the wheel may state ``1.0-1``."""
    libraries = stored_libraries_of((("legacy-lib", stored, ("idna>=3",), ()),))

    check_installed_requirements((_distribution("legacy-lib", installed, "idna>=3"),), libraries)


def test_an_installed_version_that_cannot_be_read_refuses_the_version() -> None:
    with pytest.raises(InstalledRequirementsMismatchError) as refused:
        check_installed_requirements((_distribution("idna", "not a version"),), _STORED)

    assert refused.value.library == "idna"


def test_stored_libraries_that_cannot_be_read_refuse_the_version() -> None:
    with pytest.raises(InstalledRequirementsMismatchError):
        check_installed_requirements((_distribution("idna", "3.7"),), "not json")


@pytest.mark.skipif(_UV is None, reason="the install of the libraries runs the program uv")
@pytest.mark.skipif(sys.version_info < (3, 11), reason="the Sync service supports Python 3.11 to 3.13 only")
@pytest.mark.skipif(
    importlib.util.find_spec("cryptography") is None, reason="the test index serves HTTPS with a test authority"
)
@pytest.mark.parametrize(("stored_version", "refused"), [("1.0.0", False), ("0.9.0", True)])
def test_a_worker_compares_the_metadata_of_the_installed_wheels_with_the_stored_requirements(
    tmp_path: Path, stored_version: str, *, refused: bool
) -> None:
    """The install reads ``METADATA`` of each installed wheel, which matches the hash of the lock (FR-102)."""
    from infrahub_sync.adapter_files.source_archive import project_files
    from infrahub_sync.adapter_files.worker_download import PackageIndex, PackageIndexSetting
    from infrahub_sync.product_store.adapter_sources_stored import pack_source
    from infrahub_sync.service.settings import RuntimeNetwork
    from infrahub_sync.service.worker_install import install_version

    from .package_index import PackageIndexServer, TestAuthority, marker_library_wheel

    authority = TestAuthority(tmp_path / "authority")
    stored = pack_source(project_files(_MARKER_PROJECT))
    libraries = stored_libraries_of((("marker-lib", stored_version, (), ()),))
    work = tmp_path / "work"
    work.mkdir()
    with PackageIndexServer(authority) as index:
        index.add(marker_library_wheel(tmp_path / "wheels"))
        network = RuntimeNetwork(
            setting=PackageIndexSetting(PackageIndex(index.address)),
            ca_bundle=authority.bundle(tmp_path / "bundle.pem"),
        )
        if refused:
            with pytest.raises(InstalledRequirementsMismatchError) as error:
                install_version(
                    stored, work, network=network, limits=DEFAULT_ARCHIVE_LIMITS, uv=_UV, libraries=libraries
                )
            assert error.value.library == "marker-lib"
            return
        directory = install_version(
            stored, work, network=network, limits=DEFAULT_ARCHIVE_LIMITS, uv=_UV, libraries=libraries
        )

    assert (directory / "marker_lib" / "__init__.py").is_file()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="the Sync service supports Python 3.11 to 3.13 only")
def test_a_difference_found_by_the_pre_heat_is_recorded_as_its_last_error(
    tmp_path: Path, sample_adapter_files: dict[str, Path]
) -> None:
    """A worker that refuses a version for its requirements records it as a pre-heat error (FR-095, FR-102)."""
    pytest.importorskip("prefect")
    pytest.importorskip("fastapi")
    from tests.service.test_adapter_preheat import PreheatSite

    site = PreheatSite(tmp_path, sample_adapter_files)
    site.install("1.0.0")

    def refuse(version: object, stored: object, work: Path) -> Path:
        del version, stored, work
        library = "marker-lib"
        raise InstalledRequirementsMismatchError(library)

    site.pre_heat(install=refuse).run_pass()

    (row,) = site.readiness()
    assert row.ready_versions == ()
    assert (row.last_error_code, row.last_error_adapter, row.last_error_version) == (
        "adapter-library-metadata-mismatch",
        "sample",
        "1.0.0",
    )
