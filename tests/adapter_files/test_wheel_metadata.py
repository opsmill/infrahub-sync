"""The read of the metadata of each locked wheel during an install (spec 031, T234, research R33).

During the install request, the Sync API reads the requirements of each library of the lock from the package
index, for ``linux/amd64`` and ``linux/arm64`` at the Python version of the image:

- from the PEP 658 metadata file, checked against the hash that the index gives for that file;
- from the wheel itself when a mirror does not serve that file, checked against the hash of the lock, read as
  data and not kept.

It stores the requirements of each library with its version, so that ``version_causes`` checks the library cases
of FR-015 again without the source. No code of a library runs.

Every index here is a local HTTPS server on 127.0.0.1 (``package_index.py``); nothing reaches another computer.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

# The local HTTPS index of the tests makes its certificates with `cryptography`, a library of the service profile.
pytest.importorskip("cryptography")

from infrahub_sync.adapter_files.libraries import ProvidedLibrary, check_stored_libraries, packaged_provided_libraries
from infrahub_sync.adapter_files.lock import ProjectLock, read_lock
from infrahub_sync.adapter_files.process_group import Deadline
from infrahub_sync.adapter_files.wheel_metadata import (
    WheelMetadataError,
    image_targets,
    read_locked_libraries,
)
from infrahub_sync.adapter_files.worker_download import PackageIndex, PackageIndexSetting
from infrahub_sync.product_store.models import AdapterVersion
from infrahub_sync.service.adapter_health import version_causes
from tests.adapter_files.chain_projects import CHAIN_LOCK
from tests.product_store.sample_adapters import ADMIN, T0, new_sample_version

from .package_index import (
    LockedLibrary,
    PackageIndexServer,
    TestAuthority,
    lock_text,
    make_wheel,
    marker_library_wheel,
    sha256_of,
    unused_address,
)

if TYPE_CHECKING:
    from infrahub_sync.adapter_files.libraries import ProvidedLibraries

pytestmark = pytest.mark.skipif(
    sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None,
    reason="reading a lock needs tomllib (Python 3.11) or tomli",
)

_PROVIDED = packaged_provided_libraries()
_MARKER_PROJECT = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker"
_PROJECT = "infrahub-sync-acme"
# A library that Sync provides, and a version of it that Sync does not provide.
_PROVIDED_LIBRARY = _PROVIDED.libraries[0]
_OTHER_VERSION = "0.0.1"


@pytest.fixture(name="authority", scope="module")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


def _lock(*libraries: LockedLibrary) -> ProjectLock:
    return read_lock(lock_text(_PROJECT, "1.0.0", libraries), _PROJECT)


def _read(lock: ProjectLock, index: PackageIndexServer, authority: TestAuthority, tmp_path: Path) -> str:
    return read_locked_libraries(
        lock,
        provided=_PROVIDED.versions,
        targets=image_targets(_PROVIDED),
        setting=PackageIndexSetting(PackageIndex(index.address)),
        ca_bundle=authority.bundle(tmp_path / "bundle.pem"),
        timeout=10,
    )


def _entries(stored: str) -> dict[tuple[str, str], list[str]]:
    return {(entry["name"], entry["version"]): entry["requires"] for entry in json.loads(stored)["libraries"]}


def _wheel_paths(seen: list[str]) -> list[str]:
    return [path for path in seen if path.endswith(".whl")]


# --- Where the requirements are read from ----------------------------------------------------------


@pytest.mark.parametrize("attribute", ["data-core-metadata", "data-dist-info-metadata"])
def test_an_index_that_serves_the_metadata_file_gives_the_requirements_without_the_wheel(
    tmp_path: Path, authority: TestAuthority, attribute: str
) -> None:
    wheel = make_wheel(tmp_path, "alpha-lib", "1.0.0", requires=("beta-lib>=2",))
    beta = make_wheel(tmp_path, "beta-lib", "2.0.0")
    lock = _lock(
        LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)),
        LockedLibrary("beta-lib", "2.0.0", wheels=((beta, sha256_of(beta)),)),
    )

    with PackageIndexServer(authority) as index:
        index.add(wheel, metadata=True, metadata_attribute=attribute)
        index.add(beta, metadata=True, metadata_attribute=attribute)
        stored = _read(lock, index, authority, tmp_path)

    assert _entries(stored)["alpha-lib", "1.0.0"] == ["beta-lib>=2"]
    assert _entries(stored)["beta-lib", "2.0.0"] == []
    assert _wheel_paths([seen.path for seen in index.seen]) == []


def test_a_mirror_without_the_metadata_file_gives_the_requirements_of_the_wheel_and_keeps_no_file(
    tmp_path: Path, authority: TestAuthority
) -> None:
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    wheel = make_wheel(wheels, "alpha-lib", "1.0.0", requires=("beta-lib>=2",))
    beta = make_wheel(wheels, "beta-lib", "2.0.0")
    lock = _lock(
        LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)),
        LockedLibrary("beta-lib", "2.0.0", wheels=((beta, sha256_of(beta)),)),
    )
    work = tmp_path / "work"
    work.mkdir()

    with PackageIndexServer(authority) as index:
        index.add(wheel)
        index.add(beta)
        stored = _read(lock, index, authority, work)

    assert _entries(stored)["alpha-lib", "1.0.0"] == ["beta-lib>=2"]
    assert _wheel_paths([seen.path for seen in index.seen]) != []
    assert sorted(path.name for path in work.iterdir()) == ["bundle.pem"]


def test_the_requirements_of_the_adapter_come_from_the_lock(tmp_path: Path, authority: TestAuthority) -> None:
    lock = _lock()

    with PackageIndexServer(authority) as index:
        stored = _read(lock, index, authority, tmp_path)

    assert _entries(stored) == {(_PROJECT, "1.0.0"): []}


def test_the_requirements_of_each_directory_of_the_lock_come_from_the_lock_and_pass_the_checks(
    tmp_path: Path, authority: TestAuthority
) -> None:
    """ADR-0072: a member has no wheel; its row, like the row of the project, holds what the lock records."""
    lock = read_lock(CHAIN_LOCK, "infrahub-sync-peering")

    with PackageIndexServer(authority) as index:
        index.add(marker_library_wheel(tmp_path / "wheels"))
        stored = _read(lock, index, authority, tmp_path)

    entries = _entries(stored)
    assert entries["infrahub-sync-django", "1.0.0"] == ["infrahub-sync>=3.0.0a1,<4", "infrahub-sync-generic"]
    assert entries["infrahub-sync-generic", "1.1.0"] == ["infrahub-sync>=3.0.0a1,<4", "marker-lib==1.0.0"]
    assert entries["infrahub-sync-peering", "1.2.0"] == ["infrahub-sync>=3.0.0a1,<4", "infrahub-sync-django"]
    assert ("marker-lib", "1.0.0") in entries
    assert not any("infrahub_sync_" in seen.path or "infrahub-sync-" in seen.path for seen in index.seen)
    for target in image_targets(_PROVIDED):
        assert check_stored_libraries(stored, _PROVIDED, target) == ()


def test_a_metadata_version_in_another_spelling_of_the_locked_version_is_read(
    tmp_path: Path, authority: TestAuthority
) -> None:
    """The ``METADATA`` of a wheel states ``1.0-1`` where ``uv.lock`` records the normalized ``1.0.post1``."""
    wheel = make_wheel(tmp_path, "alpha-lib", "1.0.post1", requires=("idna>=3",))
    lock = _lock(LockedLibrary("alpha-lib", "1.0.post1", wheels=((wheel, sha256_of(wheel)),)))
    metadata = b"Metadata-Version: 2.1\nName: alpha-lib\nVersion: 1.0-1\nRequires-Dist: idna>=3\n"

    with PackageIndexServer(authority) as index:
        index.add(wheel, metadata=True, metadata_content=metadata)
        stored = _read(lock, index, authority, tmp_path)

    assert _entries(stored)["alpha-lib", "1.0-1"] == ["idna>=3"]


def test_a_metadata_version_that_cannot_be_read_is_refused(tmp_path: Path, authority: TestAuthority) -> None:
    wheel = make_wheel(tmp_path, "alpha-lib", "1.0.0")
    lock = _lock(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))
    metadata = b"Metadata-Version: 2.1\nName: alpha-lib\nVersion: not a version\n"

    with PackageIndexServer(authority) as index:
        index.add(wheel, metadata=True, metadata_content=metadata)
        with pytest.raises(WheelMetadataError) as refused:
            _read(lock, index, authority, tmp_path)

    assert (refused.value.code, refused.value.library, refused.value.version) == (
        "adapter-library-metadata-unreadable",
        "alpha-lib",
        "1.0.0",
    )


# --- The refusals ----------------------------------------------------------------------------------


def test_a_metadata_file_that_differs_from_the_hash_of_the_index_is_refused(
    tmp_path: Path, authority: TestAuthority
) -> None:
    wheel = make_wheel(tmp_path, "alpha-lib", "1.0.0")
    lock = _lock(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

    with PackageIndexServer(authority) as index:
        index.add(wheel, metadata=True, metadata_hash="0" * 64)
        with pytest.raises(WheelMetadataError) as refused:
            _read(lock, index, authority, tmp_path)

    assert (refused.value.code, refused.value.library, refused.value.version) == (
        "adapter-library-hash-mismatch",
        "alpha-lib",
        "1.0.0",
    )


def test_a_downloaded_wheel_that_differs_from_the_hash_of_the_lock_is_refused(
    tmp_path: Path, authority: TestAuthority
) -> None:
    wheel = make_wheel(tmp_path, "alpha-lib", "1.0.0")
    lock = _lock(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

    with PackageIndexServer(authority) as index:
        index.add(wheel, content=wheel.read_bytes() + b"changed")
        with pytest.raises(WheelMetadataError) as refused:
            _read(lock, index, authority, tmp_path)

    assert (refused.value.code, refused.value.library) == ("adapter-library-hash-mismatch", "alpha-lib")


def test_a_locked_file_that_is_missing_for_linux_arm64_is_refused_with_the_library_and_the_processor_type(
    tmp_path: Path, authority: TestAuthority
) -> None:
    amd64_only = make_wheel(
        tmp_path, "gamma-lib", "1.0.0", tag=f"{_PROVIDED.python_tag}-{_PROVIDED.python_tag}-manylinux_2_17_x86_64"
    )
    lock = _lock(LockedLibrary("gamma-lib", "1.0.0", wheels=((amd64_only, sha256_of(amd64_only)),)))

    with PackageIndexServer(authority) as index:
        index.add(amd64_only, metadata=True)
        with pytest.raises(WheelMetadataError) as refused:
            _read(lock, index, authority, tmp_path)

    assert (refused.value.code, refused.value.library, refused.value.processor) == (
        "adapter-library-no-wheel",
        "gamma-lib",
        "linux/arm64",
    )
    assert "gamma-lib" in str(refused.value)
    assert "linux/arm64" in str(refused.value)


def test_an_index_that_cannot_be_reached_is_refused(tmp_path: Path, authority: TestAuthority) -> None:
    wheel = make_wheel(tmp_path, "alpha-lib", "1.0.0")
    lock = _lock(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))
    address = unused_address()

    with pytest.raises(WheelMetadataError) as refused:
        read_locked_libraries(
            lock,
            provided=_PROVIDED.versions,
            targets=image_targets(_PROVIDED),
            setting=PackageIndexSetting(PackageIndex(address)),
            ca_bundle=authority.bundle(tmp_path / "bundle.pem"),
            timeout=5,
        )

    assert (refused.value.code, refused.value.address) == ("adapter-package-index-unavailable", address)


def test_a_deadline_that_passed_refuses_the_reads_before_any_request(tmp_path: Path, authority: TestAuthority) -> None:
    """The reads of an install stop at the deadline of the install, whatever the time limit of one request."""
    wheel = make_wheel(tmp_path, "alpha-lib", "1.0.0")
    lock = _lock(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

    with PackageIndexServer(authority) as index:
        index.add(wheel, metadata=True)
        with pytest.raises(WheelMetadataError) as refused:
            read_locked_libraries(
                lock,
                provided=_PROVIDED.versions,
                targets=image_targets(_PROVIDED),
                setting=PackageIndexSetting(PackageIndex(index.address)),
                ca_bundle=authority.bundle(tmp_path / "bundle.pem"),
                timeout=10,
                deadline=Deadline.after(0),
            )

    assert refused.value.code == "adapter-package-index-unavailable"
    assert "time limit" in str(refused.value)
    assert index.seen == []


def test_an_index_that_sends_its_answer_slowly_is_refused_at_the_deadline(
    tmp_path: Path, authority: TestAuthority
) -> None:
    """The time limit of one request bounds each read of the socket; the deadline bounds the whole answer."""
    wheel = make_wheel(tmp_path, "alpha-lib", "1.0.0")
    lock = _lock(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

    with PackageIndexServer(authority) as index:
        index.add(wheel, metadata=True)
        index.drip = 0.05
        started = time.monotonic()
        with pytest.raises(WheelMetadataError) as refused:
            read_locked_libraries(
                lock,
                provided=_PROVIDED.versions,
                targets=image_targets(_PROVIDED),
                setting=PackageIndexSetting(PackageIndex(index.address)),
                ca_bundle=authority.bundle(tmp_path / "bundle.pem"),
                timeout=10,
                deadline=Deadline.after(1),
            )
        elapsed = time.monotonic() - started

    assert refused.value.code == "adapter-package-index-unavailable"
    assert "time limit" in str(refused.value)
    assert elapsed < 5


def test_no_user_name_and_no_password_of_an_index_is_in_a_refusal(tmp_path: Path, authority: TestAuthority) -> None:
    wheel = make_wheel(tmp_path, "alpha-lib", "1.0.0")
    lock = _lock(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))
    password = "index-password-of-the-test"  # noqa: S105 - a stand-in for a value of the setting.

    with PackageIndexServer(authority, credentials=("reader", "another-password")) as index:
        index.add(wheel, metadata=True)
        with pytest.raises(WheelMetadataError) as refused:
            read_locked_libraries(
                lock,
                provided=_PROVIDED.versions,
                targets=image_targets(_PROVIDED),
                setting=PackageIndexSetting(PackageIndex(index.address, username="reader", password=password)),
                ca_bundle=authority.bundle(tmp_path / "bundle.pem"),
                timeout=10,
            )

    assert refused.value.code == "adapter-package-index-unavailable"
    assert password not in str(refused.value)
    assert password not in repr(refused.value.__dict__)


# --- The stored requirements and the checks of a run -----------------------------------------------


def _with_provided(provided: ProvidedLibraries, name: str, version: str) -> ProvidedLibraries:
    return replace(provided, libraries=(*provided.libraries, ProvidedLibrary(name=name, version=version, modules=())))


def _version_with(libraries: str, *, sync_versions: str | None = None) -> AdapterVersion:
    new = new_sample_version("1.0.0", sync_versions=sync_versions)
    return AdapterVersion.model_validate(
        {
            **new.model_dump(),
            "libraries": libraries,
            "state": "registered",
            "registered_by": ADMIN,
            "registered_at": T0,
        }
    )


def test_the_stored_requirements_give_the_library_cases_of_a_run(tmp_path: Path, authority: TestAuthority) -> None:
    """``version_causes`` reads the stored requirements: each library case of FR-015, and the Sync version."""
    requirement = f"{_PROVIDED_LIBRARY.name}=={_OTHER_VERSION}"
    wheel = make_wheel(tmp_path, "alpha-lib", "1.0.0", requires=(requirement, "missing-lib>=1"))
    lock = _lock(LockedLibrary("alpha-lib", "1.0.0", wheels=((wheel, sha256_of(wheel)),)))

    with PackageIndexServer(authority) as index:
        index.add(wheel, metadata=True)
        stored = _read(lock, index, authority, tmp_path)

    target = image_targets(_PROVIDED)[0]
    assert set(version_causes(_version_with(stored), _PROVIDED, target)) == {
        "adapter-library-version",
        "adapter-library-missing",
    }
    later = _with_provided(_PROVIDED, "alpha-lib", "1.0.0")
    assert "adapter-library-provided" in version_causes(_version_with(stored), later, target)
    assert "adapter-sync-version-unsupported" in version_causes(
        _version_with(stored, sync_versions=">=99"), _PROVIDED, target
    )


def test_the_read_of_the_marker_project_runs_no_code(tmp_path: Path, authority: TestAuthority) -> None:
    """SC-012: the wheel of ``marker-lib`` writes a marker when it is imported or installed; the read writes none."""
    lock = read_lock((_MARKER_PROJECT / "uv.lock").read_bytes(), "infrahub-sync-marker")
    wheel = marker_library_wheel(tmp_path / "wheels")
    work = tmp_path / "work"
    work.mkdir()

    with PackageIndexServer(authority) as index:
        index.add(wheel)
        stored = _read(lock, index, authority, work)

    assert ("marker-lib", "1.0.0") in _entries(stored)
    assert sorted(tmp_path.rglob("MARKER-*")) == []
    assert sorted(_MARKER_PROJECT.rglob("MARKER-*")) == []
    assert "marker_lib" not in sys.modules


def test_a_link_whose_file_name_is_percent_encoded_names_the_locked_wheel() -> None:
    """An index link writes `+` of a local version as `%2B`; the lock names the decoded file (ipfabricsync, urllib3-future)."""
    from infrahub_sync.adapter_files.wheel_metadata import _file_link  # noqa: PLC2701 - the match of one link

    link = {
        "href": "https://index.example/simple/urllib3-future/urllib3_future-2.25.907%2Bisolation-py3-none-any.whl#sha256=ab"
    }

    assert _file_link([link], "urllib3_future-2.25.907+isolation-py3-none-any.whl") == link
