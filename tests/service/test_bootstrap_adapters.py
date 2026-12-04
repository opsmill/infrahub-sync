"""The start rule for the adapter files of the image (spec 031, T059, T141, T142; FR-031, FR-032, FR-032a).

Each case has a local product store (SQLite and an object store in a directory) and a directory of
adapter files that stands for `/opt/infrahub-sync/adapters`. The list of the image and the
processor type are given to the step, so no case reads `/opt/infrahub-sync/image_adapters.json`.
The two files of the test adapter are those that the build command makes; the other archives are
built in memory from fake content.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")

from fastapi.testclient import TestClient
from packaging.version import Version
from structlog.testing import capture_logs

from infrahub_sync.account_roles import Role
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.adapter_files.names import (
    IMAGE_ADAPTERS_LIST,
    ImageAdapterFile,
    image_adapter_files,
    image_adapters_document,
)
from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.configuration.credentials import CredentialConfigurationError
from infrahub_sync.product_store import AdapterFileUnavailableError, InstallSource, local_product_projection
from infrahub_sync.product_store.adapter_installs import (
    EXPIRY_ACTOR,
    EXPIRY_REASON,
    START_REASON_ACTIVE_CANNOT_RUN,
    START_REASON_NO_ACTIVE_VERSION,
)
from infrahub_sync.service import adapter_bootstrap, bootstrap
from infrahub_sync.service.adapter_bootstrap import (
    BOOTSTRAP_ACTOR,
    BOOTSTRAP_DISPLAY_NAME,
    BOOTSTRAP_START_OPERATION,
    IMAGE_ADAPTERS_DIRECTORY,
    ImageAdaptersResult,
    register_image_adapters,
)
from infrahub_sync.service.adapter_checks import check_adapter_file
from infrahub_sync.service.adapter_health import newer_image_versions
from infrahub_sync.service.app import create_app
from infrahub_sync.service.auth import Principal, Resolution
from infrahub_sync.service.presentation import RESERVED_ACTORS, account_identifiers, present_accounts
from tests.adapter_files.archives import adapter_members, zip_bytes
from tests.product_store.sample_adapters import new_sample_version, sample_content, sample_package_data
from tests.service.account_api import build_account_api
from tests.service.schedule_fixtures import ScheduleApi, schedule_api

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Mapping, Sequence

    from infrahub_sync.product_store import AuditEvent, ProductProjection

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLED = "infrahub_sync.adapter.installed"
REMOVED = "infrahub_sync.adapter.removed"
NOW = datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)
ADMINISTRATOR = "acct_" + "a" * 32
# A text that only the content of a member holds. No log line may repeat it.
CONTENT_MARKER = "adapter-file-content-marker-7be2"
NOT_LISTED_LINE = "adapter file of the image skipped: its checksum is not listed"
OTHER_CHECKSUM_LINE = "adapter file of the image skipped: its version is recorded with another checksum"
FAILED_LINE = "adapter file of the image not installed"
NOT_VALID_LINE = "configurations are not valid with the adapter version that the start made active"
NEWER_LINE = "a newer maintained adapter version is available"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _listed(name: str, version: str, data: bytes) -> ImageAdapterFile:
    return ImageAdapterFile(name=name, version=version, sha256=_sha256(data))


def _memory_file(**changes: object) -> bytes:
    """Return a valid adapter file of ``sample`` whose adapter module holds the content marker."""
    members = adapter_members(**changes)
    members["infrahub_sync_sample/adapter.py"] = (
        f'MARKER = "{CONTENT_MARKER}"\n\n\nclass SampleAdapter: ...\n\n\nclass SampleModel: ...\n'
    )
    return zip_bytes(members)


class Image:
    """The adapter directory of one image, the list of its Sync package and the store of the deployment."""

    def __init__(self, root: Path, projection: ProductProjection | None = None) -> None:
        self.directory = root / "image" / "adapters"
        self.directory.mkdir(parents=True)
        self.projection = projection or local_product_projection((root / "store").resolve())
        self.listed: list[ImageAdapterFile] = []

    def add(self, file_name: str, data: bytes, *, name: str = "sample", version: str, listed: bool = True) -> Path:
        """Write one adapter file into the directory, and list it unless ``listed`` is false."""
        path = self.directory / file_name
        path.write_bytes(data)
        if listed:
            self.listed.append(_listed(name, version, data))
        return path

    def add_samples(self, files: dict[str, Path]) -> None:
        """Add the two files of the test adapter that the build command made, both listed."""
        for version, path in files.items():
            self.add(path.name, path.read_bytes(), version=version)

    def start(self, **changes: Any) -> ImageAdaptersResult:  # noqa: ANN401
        """Run the step as one start of the bootstrap job does."""
        arguments: dict[str, Any] = {
            "directory": self.directory,
            "listed": self.listed,
            "machine": "x86_64",
            "now": NOW,
        } | changes
        return register_image_adapters(self.projection, **arguments)

    def events(self) -> list[AuditEvent]:
        return [
            event
            for event in self.projection.audit_events()
            if (event.event_type or "").startswith("infrahub_sync.adapter.")
        ]

    def rows(self) -> list[tuple[str, str, str, str]]:
        """Return the name, the version, the state and the checksum of every adapter version, in any state."""
        page = self.projection.list_adapter_versions(include_removed=True, limit=100)
        return [(row.adapter_name, row.adapter_version, row.state, row.sha256) for row in page.items]


@pytest.fixture(name="image")
def _image(tmp_path: Path) -> Image:
    return Image(tmp_path)


def _lines(logs: Sequence[Mapping[str, Any]], event: str) -> list[Mapping[str, Any]]:
    return [line for line in logs if line["event"] == event]


# --- A new deployment ----------------------------------------------------------------------------


def _active(image: Image) -> str | None:
    active = image.projection.read_active_version("sample")
    return None if active is None else active.adapter_version


def test_an_empty_database_gets_the_highest_version_active_and_the_other_kept(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """FR-031, FR-032: one active version of each adapter of the image, with no action of an administrator."""
    image.add_samples(sample_adapter_files)

    result = image.start()

    assert result == ImageAdaptersResult(registered=("sample@1.1.0", "sample@1.0.0"), activated=("sample@1.1.0",))
    assert _active(image) == "1.1.0"
    for version, path in sample_adapter_files.items():
        data = path.read_bytes()
        row = image.projection.read_adapter_version("sample", version)
        assert row is not None
        assert (row.state, row.origin) == ("registered", "image")
        assert (row.registered_by, row.registered_at) == (BOOTSTRAP_ACTOR, NOW)
        assert (row.sha256, row.size_bytes) == (_sha256(data), len(data))
        assert (row.python_tag, row.platform) == ("py3", "any")
        assert row.declaration["entry"]["adapter"] == "infrahub_sync_sample.adapter:SampleAdapter"
        stored = image.projection.read_adapter_file(
            "sample", version, row.sha256, size_bytes=row.size_bytes, limit=DEFAULT_ARCHIVE_LIMITS.max_file_bytes
        )
        assert stored == data
    (entry,) = image.projection.read_adapter_history("sample").items
    assert (entry.adapter_version, entry.action, entry.actor, entry.reason, entry.source_kind) == (
        "1.1.0",
        "start",
        BOOTSTRAP_ACTOR,
        START_REASON_NO_ACTIVE_VERSION,
        "image",
    )
    assert (entry.previous_version, entry.invalid_configurations) == (None, 0)


def test_a_configuration_can_be_registered_after_the_first_start(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """Before the start the adapter has no active version, so a registration is refused (FR-025)."""
    image.add_samples(sample_adapter_files)
    package = ConfigurationPackage.model_validate(sample_package_data())
    with pytest.raises(CredentialConfigurationError):
        image.projection.create_configuration(package)

    image.start()

    stored = image.projection.create_configuration(package)
    assert stored.registry_version == 1


def test_an_activation_by_a_start_writes_one_event_with_the_bootstrap_actor(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """The kept version that the start adds writes no event: `adapter.registered` is no longer written."""
    image.add_samples(sample_adapter_files)

    image.start()

    (event,) = image.events()
    assert (event.event_type, event.actor, event.operation) == (INSTALLED, BOOTSTRAP_ACTOR, BOOTSTRAP_START_OPERATION)
    assert event.details is not None
    assert (event.details.adapter_version, event.details.source_kind, event.details.from_adapter_version) == (
        "1.1.0",
        "image",
        None,
    )
    assert event.details.invalid_configurations == 0


def test_the_record_of_a_file_is_the_one_that_the_route_would_make(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """Bootstrap applies the checks of the install route, so both record the same facts of a file."""
    image.add_samples(sample_adapter_files)
    data = sample_adapter_files["1.0.0"].read_bytes()
    checked = check_adapter_file(
        data,
        _sha256(data),
        limits=DEFAULT_ARCHIVE_LIMITS,
        provided=packaged_provided_libraries(),
        machine="x86_64",
    )
    expected = checked.new_version(origin="image")

    image.start()

    row = image.projection.read_adapter_version("sample", "1.0.0")
    assert row is not None
    assert row.model_dump(include=set(type(expected).model_fields)) == expected.model_dump()


# --- A database of an earlier start --------------------------------------------------------------


def _record_from_the_image(image: Image, path: Path) -> None:
    """Record a file of the image with no active version, as the start of an alpha release did."""
    data = path.read_bytes()
    checked = check_adapter_file(
        data, _sha256(data), limits=DEFAULT_ARCHIVE_LIMITS, provided=packaged_provided_libraries(), machine="x86_64"
    )
    image.projection.put_adapter_file(checked.name, checked.version, data)
    image.projection.register_adapter_version(
        checked.new_version(origin="image"),
        actor=BOOTSTRAP_ACTOR,
        now=NOW,
    )


def test_an_alpha_database_gets_its_recorded_version_active_validated_and_warned(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """FR-032: no active version, so the start activates the recorded version of the image as it is.

    The configuration sets `encoding`, which 1.1.0 does not allow: the start lists it as not valid,
    with one warning line, and makes 1.1.0 active all the same (FR-053).
    """
    image.add_samples(sample_adapter_files)
    for path in sample_adapter_files.values():
        _record_from_the_image(image, path)
    package = ConfigurationPackage.model_validate(sample_package_data("alpha-config", encoding="utf-8"))
    config = image.projection._records.create_configuration(package, declarations=_PermissiveDeclarations())
    rows = image.rows()

    with capture_logs() as logs:
        result = image.start()

    assert result == ImageAdaptersResult(activated=("sample@1.1.0",), present=1)
    assert image.rows() == rows
    assert _active(image) == "1.1.0"
    (entry,) = image.projection.read_adapter_history("sample").items
    assert (entry.action, entry.reason, entry.invalid_configurations) == ("start", START_REASON_NO_ACTIVE_VERSION, 1)
    (item,) = image.projection.read_not_valid_configurations("sample")
    assert (item.config_id, item.registry_version) == (config.config_id, 1)
    (line,) = _lines(logs, NOT_VALID_LINE)
    assert (line["log_level"], line["adapter"], line["version"], line["configurations_not_valid"]) == (
        "warning",
        "sample",
        "1.1.0",
        1,
    )
    assert "utf-8" not in json.dumps(logs)


def test_an_alpha_database_with_configurations_and_no_adapter_row_gets_the_image_version_active(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """The upgrade of research R25: the configurations exist, the adapter has no row, the start validates them."""
    image.add_samples(sample_adapter_files)
    valid = ConfigurationPackage.model_validate(sample_package_data("alpha-valid"))
    image.projection._records.create_configuration(valid, declarations=_PermissiveDeclarations())

    result = image.start()

    assert result == ImageAdaptersResult(registered=("sample@1.1.0", "sample@1.0.0"), activated=("sample@1.1.0",))
    (entry,) = image.projection.read_adapter_history("sample").items
    assert (entry.action, entry.invalid_configurations) == ("start", 0)
    assert image.projection.read_not_valid_configurations("sample") == ()


class _PermissiveDeclarations:
    """The declarations of a release that stored a package with no active adapter version."""

    def get(self, name: str) -> Any:  # noqa: ANN401, PLR6301 - the method of a declaration source
        """Return no declaration: the store records the package as an earlier release did."""
        del name


# --- A second start, an upgrade, and a removed version -------------------------------------------


def test_a_second_start_changes_nothing(image: Image, sample_adapter_files: dict[str, Path]) -> None:
    image.add_samples(sample_adapter_files)
    image.start()
    rows = [image.projection.read_adapter_version("sample", version) for version in sample_adapter_files]
    events = image.projection.audit_events()
    history = image.projection.read_adapter_history("sample").items

    with capture_logs() as logs:
        second = image.start(now=datetime(2026, 6, 1, tzinfo=timezone.utc))

    assert second == ImageAdaptersResult(present=2)
    assert [image.projection.read_adapter_version("sample", version) for version in sample_adapter_files] == rows
    assert image.projection.audit_events() == events
    assert image.projection.read_adapter_history("sample").items == history
    assert logs == []


def test_a_newer_image_version_is_added_as_a_kept_version_and_not_activated(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """Decision E: the active version can run, so the start adds the new version and says that it is available."""
    older, newer = sample_adapter_files["1.0.0"], sample_adapter_files["1.1.0"]
    image.add(older.name, older.read_bytes(), version="1.0.0")
    image.start()
    image.add(newer.name, newer.read_bytes(), version="1.1.0")
    events = image.events()

    with capture_logs() as logs:
        result = image.start(now=datetime(2026, 6, 1, tzinfo=timezone.utc))

    assert result == ImageAdaptersResult(registered=("sample@1.1.0",), present=1)
    assert _active(image) == "1.0.0"
    row = image.projection.read_adapter_version("sample", "1.1.0")
    assert row is not None
    assert (row.state, row.origin, row.registered_by) == ("registered", "image", BOOTSTRAP_ACTOR)
    assert len(image.projection.read_adapter_history("sample").items) == 1
    assert image.events() == events
    page = image.projection.list_adapter_versions(adapter_name="sample", limit=10)
    assert newer_image_versions(page.items, "1.0.0") == ("1.1.0",)
    (line,) = _lines(logs, NEWER_LINE)
    assert (line["log_level"], line["version"], line["active_version"]) == ("warning", "1.1.0", "1.0.0")
    assert "infrahub-sync adapters activate" in line["next_action"]


def test_an_active_version_that_cannot_run_is_replaced_by_the_image_version(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """FR-032: the active version does not support this Sync version, so the start activates the image's."""
    installed = new_sample_version("1.0.0", as_version="0.9.0", sync_versions="<0.0.1")
    image.projection.put_adapter_file("sample", "0.9.0", sample_content(installed.declaration))
    image.projection.install_adapter_version(
        installed, actor=ADMINISTRATOR, reason="an earlier install", source=InstallSource(kind="file"), now=NOW
    )
    path = sample_adapter_files["1.1.0"]
    image.add(path.name, path.read_bytes(), version="1.1.0")

    result = image.start(now=datetime(2026, 6, 1, tzinfo=timezone.utc))

    assert result == ImageAdaptersResult(registered=("sample@1.1.0",), activated=("sample@1.1.0",))
    assert _active(image) == "1.1.0"
    entry = image.projection.read_adapter_history("sample").items[0]
    assert (entry.action, entry.reason, entry.previous_version, entry.actor) == (
        "start",
        START_REASON_ACTIVE_CANNOT_RUN,
        "0.9.0",
        BOOTSTRAP_ACTOR,
    )
    kept = image.projection.read_adapter_version("sample", "0.9.0")
    assert kept is not None
    assert kept.state == "registered"


def test_an_active_version_that_can_run_stays_active(image: Image, sample_adapter_files: dict[str, Path]) -> None:
    installed = new_sample_version("1.0.0", as_version="0.9.0")
    image.projection.put_adapter_file("sample", "0.9.0", sample_content(installed.declaration))
    image.projection.install_adapter_version(
        installed, actor=ADMINISTRATOR, reason="an earlier install", source=InstallSource(kind="file"), now=NOW
    )
    path = sample_adapter_files["1.0.0"]
    image.add(path.name, path.read_bytes(), version="1.0.0")

    result = image.start(now=datetime(2026, 6, 1, tzinfo=timezone.utc))

    assert result == ImageAdaptersResult(registered=("sample@1.0.0",))
    assert _active(image) == "0.9.0"


def test_a_version_that_an_administrator_removed_is_not_added_again(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """FR-032: the file has the same bytes, which an install by the route would accept again."""
    image.add_samples(sample_adapter_files)
    image.start()
    removed_at = datetime(2026, 5, 2, tzinfo=timezone.utc)
    image.projection.remove_adapter_version("sample", "1.0.0", actor=ADMINISTRATOR, now=removed_at)
    events = image.projection.audit_events()

    with capture_logs() as logs:
        result = image.start(now=datetime(2026, 6, 1, tzinfo=timezone.utc))

    assert result == ImageAdaptersResult(present=2)
    row = image.projection.read_adapter_version("sample", "1.0.0")
    assert row is not None
    assert (row.state, row.removed_by, row.removed_at) == ("removed", ADMINISTRATOR, removed_at)
    assert (row.registered_by, row.registered_at, row.origin) == (BOOTSTRAP_ACTOR, NOW, "image")
    assert image.projection.audit_events() == events
    assert logs == []


def test_a_start_removes_the_files_that_are_no_longer_kept(image: Image, sample_adapter_files: dict[str, Path]) -> None:
    """FR-058: the start counts the version that it adds, and removes the oldest file with its event."""
    for minor in range(6):
        installed = new_sample_version("1.0.0", as_version=f"0.{minor}.0")
        image.projection.put_adapter_file("sample", f"0.{minor}.0", sample_content(installed.declaration))
        image.projection.install_adapter_version(
            installed,
            actor=ADMINISTRATOR,
            reason="an earlier install",
            source=InstallSource(kind="file"),
            now=NOW + timedelta(minutes=minor),
        )
    kept = [row[1] for row in image.rows() if row[2] == "registered"]
    path = sample_adapter_files["1.1.0"]
    image.add(path.name, path.read_bytes(), version="1.1.0")

    result = image.start(now=NOW + timedelta(days=1))

    assert result == ImageAdaptersResult(registered=("sample@1.1.0",))
    assert _active(image) == "0.5.0"
    (oldest,) = [version for version in kept if version == min(kept, key=Version)]
    removed = [event for event in image.events() if event.event_type == REMOVED and event.operation == "adapter-start"]
    assert [
        (event.actor, event.reason, event.details.adapter_version if event.details else None) for event in removed
    ] == [(EXPIRY_ACTOR, EXPIRY_REASON, oldest)]
    row = image.projection.read_adapter_version("sample", oldest)
    assert row is not None
    assert (row.state, row.removed_by) == ("removed", EXPIRY_ACTOR)


# --- Files that are not registered ---------------------------------------------------------------


def test_a_file_that_the_sync_package_does_not_list_is_skipped_with_one_log_line(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """FR-032a: a derived image or a mounted directory can add a file; the list decides."""
    listed, added = sample_adapter_files["1.0.0"], sample_adapter_files["1.1.0"]
    image.add(listed.name, listed.read_bytes(), version="1.0.0")
    image.add(added.name, added.read_bytes(), version="1.1.0", listed=False)

    with capture_logs() as logs:
        result = image.start()

    assert result == ImageAdaptersResult(registered=("sample@1.0.0",), activated=("sample@1.0.0",), not_listed=1)
    assert image.projection.read_adapter_version("sample", "1.1.0") is None
    assert image.rows() == [("sample", "1.0.0", "registered", _sha256(listed.read_bytes()))]
    (line,) = _lines(logs, NOT_LISTED_LINE)
    assert (line["file"], line["sha256"]) == (added.name, _sha256(added.read_bytes()))
    assert len(image.events()) == 1


def test_a_file_that_is_not_an_archive_and_is_not_listed_is_skipped_without_a_failure(image: Image) -> None:
    image.add("notes-1.0.0-py3-any.adapter.zip", b"not an archive", version="1.0.0", listed=False)

    result = image.start()

    assert result == ImageAdaptersResult(not_listed=1)
    assert image.rows() == []


def test_a_version_recorded_with_another_checksum_is_skipped_and_logged(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    """FR-014: a registered version does not change, so the file of the image is not stored."""
    recorded = _memory_file()
    checked = check_adapter_file(
        recorded,
        _sha256(recorded),
        limits=DEFAULT_ARCHIVE_LIMITS,
        provided=packaged_provided_libraries(),
        machine="x86_64",
    )
    image.projection.put_adapter_file("sample", "1.0.0", recorded)
    image.projection.register_adapter_version(checked.new_version(origin="api"), actor=ADMINISTRATOR, now=NOW)
    path = sample_adapter_files["1.0.0"]
    image.add(path.name, path.read_bytes(), version="1.0.0")
    assert _sha256(path.read_bytes()) != _sha256(recorded)

    with capture_logs() as logs:
        result = image.start()

    assert result == ImageAdaptersResult(present=1)
    row = image.projection.read_adapter_version("sample", "1.0.0")
    assert row is not None
    assert (row.sha256, row.origin, row.registered_by) == (_sha256(recorded), "api", ADMINISTRATOR)
    (line,) = _lines(logs, OTHER_CHECKSUM_LINE)
    assert (line["adapter"], line["version"], line["state"]) == ("sample", "1.0.0", "registered")
    assert line["log_level"] == "warning"
    assert image.events() == []
    with pytest.raises(AdapterFileUnavailableError):
        image.projection.read_adapter_file(
            "sample",
            "1.0.0",
            _sha256(path.read_bytes()),
            size_bytes=path.stat().st_size,
            limit=DEFAULT_ARCHIVE_LIMITS.max_file_bytes,
        )


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"sync_versions": ">=99"}, "adapter-sync-version-unsupported"),
        ({"name": "infrahub"}, "adapter-name-reserved"),
        ({"format_version": 2}, "adapter-format-unsupported"),
    ],
)
def test_a_listed_file_that_fails_a_check_is_counted_and_does_not_stop_the_others(
    image: Image, sample_adapter_files: dict[str, Path], changes: dict[str, Any], code: str
) -> None:
    refused = _memory_file(**changes)
    # The name of the refused file sorts first, so the step meets it before the file that it registers.
    image.add("a-refused-1.0.0-py3-any.adapter.zip", refused, version="1.0.0")
    valid = sample_adapter_files["1.1.0"]
    image.add(valid.name, valid.read_bytes(), version="1.1.0")

    with capture_logs() as logs:
        result = image.start()

    assert result == ImageAdaptersResult(registered=("sample@1.1.0",), activated=("sample@1.1.0",), failed=1)
    assert [row[:3] for row in image.rows()] == [("sample", "1.1.0", "registered")]
    (line,) = _lines(logs, FAILED_LINE)
    assert (line["file"], line["code"], line["log_level"]) == ("a-refused-1.0.0-py3-any.adapter.zip", code, "error")
    assert CONTENT_MARKER not in json.dumps(logs)


def test_a_listed_file_that_is_no_archive_is_counted_with_its_code(image: Image) -> None:
    image.add("broken-1.0.0-py3-any.adapter.zip", b"not an archive", version="1.0.0")

    with capture_logs() as logs:
        result = image.start()

    assert result == ImageAdaptersResult(failed=1)
    assert [line["code"] for line in _lines(logs, FAILED_LINE)] == ["adapter-file-unreadable"]
    assert image.rows() == []


def test_a_file_listed_under_another_name_or_version_is_counted_and_not_registered(
    image: Image, sample_adapter_files: dict[str, Path]
) -> None:
    path = sample_adapter_files["1.0.0"]
    image.add(path.name, path.read_bytes(), name="netbox", version="1.0.0")

    with capture_logs() as logs:
        result = image.start()

    assert result == ImageAdaptersResult(failed=1)
    assert [line["code"] for line in _lines(logs, FAILED_LINE)] == ["image-adapter-list-mismatch"]
    assert image.rows() == []


def test_a_failure_of_the_object_store_is_counted_and_records_nothing(
    image: Image, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    image.add_samples(sample_adapter_files)

    def fail(*_arguments: object, **_settings: object) -> None:
        message = "https://object-store.internal:9000 refused the write"
        raise OSError(message)

    monkeypatch.setattr(image.projection._artifacts, "put_object_if_absent", fail)

    with capture_logs() as logs:
        result = image.start()

    assert result == ImageAdaptersResult(failed=2)
    assert {line["code"] for line in _lines(logs, FAILED_LINE)} == {"object-store-unavailable"}
    assert "object-store.internal" not in json.dumps(logs)
    assert image.rows() == []
    assert image.events() == []


# --- The directory -------------------------------------------------------------------------------


@pytest.mark.parametrize("directory_state", ["empty", "absent", "other-files"])
def test_a_directory_with_no_adapter_file_registers_nothing(
    image: Image, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, directory_state: str
) -> None:
    directory = image.directory if directory_state != "absent" else tmp_path / "absent"
    if directory_state == "other-files":
        (directory / "README.txt").write_text("no adapter file", encoding="utf-8")
        (directory / "nested.adapter.zip").mkdir()

    def unread() -> tuple[ImageAdapterFile, ...]:
        pytest.fail("the list of the Sync package is read only when the directory holds an adapter file")

    monkeypatch.setattr(adapter_bootstrap, "image_adapter_files", unread)

    result = register_image_adapters(image.projection, directory=directory)

    assert result == ImageAdaptersResult()
    assert image.rows() == []


def test_the_directory_of_the_image_is_the_one_that_the_dockerfile_fills() -> None:
    assert str(IMAGE_ADAPTERS_DIRECTORY) == "/opt/infrahub-sync/adapters"


def test_a_sync_that_does_not_run_from_its_image_has_an_empty_list(
    image: Image, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No list at the path of the image: a Sync that does not run from a built image registers nothing."""
    monkeypatch.setattr(adapter_bootstrap, "image_adapter_files", partial(image_adapter_files, tmp_path / "absent"))
    image.add_samples(sample_adapter_files)

    result = register_image_adapters(image.projection, directory=image.directory)

    assert result == ImageAdaptersResult(not_listed=2)
    assert image.rows() == []


# --- The one list of the image (decision 4) ------------------------------------------------------


def test_the_list_of_the_image_is_outside_the_package_and_outside_the_directory_of_the_files() -> None:
    assert str(IMAGE_ADAPTERS_LIST) == "/opt/infrahub-sync/image_adapters.json"
    assert IMAGE_ADAPTERS_DIRECTORY not in IMAGE_ADAPTERS_LIST.parents


def test_the_image_build_writes_the_list_to_that_path_only() -> None:
    dockerfile = (REPO_ROOT / "development" / "Dockerfile").read_text(encoding="utf-8")
    copies = [line for line in dockerfile.splitlines() if line.startswith("COPY") and "image_adapters.json" in line]
    assert copies == [
        f"COPY --from=adapter-files --chown=0:0 {IMAGE_ADAPTERS_LIST} {IMAGE_ADAPTERS_LIST}",
    ]
    assert f"--list {IMAGE_ADAPTERS_LIST}" in dockerfile
    assert "site-packages/infrahub_sync/image_adapters.json" not in dockerfile


def test_no_compose_file_sets_a_setting_of_the_list() -> None:
    """The development setting is removed: every deployment reads the same list (FR-032a)."""
    compose_files = [
        REPO_ROOT / "docker-compose.yml",
        REPO_ROOT / "development" / "docker-compose.yml",
        *sorted((REPO_ROOT / "charts").rglob("*.yaml")),
    ]
    for path in compose_files:
        assert "INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST" not in path.read_text(encoding="utf-8"), path


def test_the_step_reads_the_list_of_the_image_by_default(
    image: Image, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample_adapter_files: dict[str, Path]
) -> None:
    """With no list given, the step reads the list that the image build wrote, in every deployment."""
    image.add_samples(sample_adapter_files)
    listing = tmp_path / "image_adapters.json"
    listing.write_text(image_adapters_document(image.listed[:1]), encoding="utf-8")
    monkeypatch.setattr(adapter_bootstrap, "image_adapter_files", partial(image_adapter_files, listing))

    result = register_image_adapters(image.projection, directory=image.directory, machine="x86_64")

    assert result.failed == 0
    assert result.not_listed == 1
    assert [row[:2] for row in image.rows()] == [("sample", "1.0.0")]


# --- No configuration changes --------------------------------------------------------------------


@pytest.fixture(name="api")
def _api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ScheduleApi:
    return schedule_api(monkeypatch, tmp_path)


def test_the_step_changes_no_configuration_version(
    api: ScheduleApi, tmp_path: Path, sample_adapter_files: dict[str, Path]
) -> None:
    """FR-032: the start activates a version and registers no configuration version, with one event."""
    image = Image(tmp_path, api.projection)
    image.add_samples(sample_adapter_files)
    configurations = api.projection.list_configurations()
    versions = api.projection.list_configuration_versions(api.config_id)
    events = api.projection.audit_events()
    assert configurations

    result = image.start()

    assert len(result.registered) == 2
    assert api.projection.list_configurations() == configurations
    assert api.projection.list_configuration_versions(api.config_id) == versions
    added = [event for event in api.projection.audit_events() if event not in events]
    assert [event.event_type for event in added] == [INSTALLED]


# --- The bootstrap job ---------------------------------------------------------------------------


class _Bucket:
    """An S3 client that the replaced store checks never call."""


def _job(api: ScheduleApi, monkeypatch: pytest.MonkeyPatch, image: Image) -> list[str]:
    """Replace every provider of the bootstrap job, and make its adapter step read ``image``.

    Return the list that receives the Sync version of each bootstrap record that the job writes.
    """
    records: list[str] = []
    write = api.projection.write_bootstrap_record

    def write_record(sync_version: str, work_pool: str) -> Any:  # noqa: ANN401
        records.append(sync_version)
        return write(sync_version, work_pool)

    async def converge_pool(*_names: str) -> bool:  # noqa: RUF029 - replaces a coroutine function.
        return False

    @asynccontextmanager
    async def get_client() -> AsyncIterator[object]:  # noqa: RUF029 - replaces Prefect's client context.
        yield object()

    monkeypatch.setattr(api.projection, "write_bootstrap_record", write_record)
    monkeypatch.setattr(bootstrap.boto3, "client", lambda *_arguments, **_settings: _Bucket())
    monkeypatch.setattr(bootstrap, "converge_bucket", lambda *_arguments: False)
    monkeypatch.setattr(bootstrap, "check_store_settings", lambda *_arguments, **_settings: None)
    monkeypatch.setattr(bootstrap, "check_create_only", lambda *_arguments: None)
    monkeypatch.setattr(bootstrap, "_required", lambda _name: "present")
    monkeypatch.setattr(bootstrap, "_converge_pool", converge_pool)
    monkeypatch.setattr(bootstrap, "apply_deployment", lambda: 0)
    monkeypatch.setattr(bootstrap, "service_product_projection", lambda: api.projection)
    monkeypatch.setattr(bootstrap, "get_client", get_client)
    monkeypatch.setattr(bootstrap, "PrefectOrchestration", lambda _client: api.orchestration)
    monkeypatch.setattr(
        bootstrap,
        "register_image_adapters",
        partial(register_image_adapters, directory=image.directory, listed=image.listed, machine="x86_64"),
    )
    return records


def test_the_bootstrap_job_registers_the_files_and_a_second_job_changes_nothing(
    api: ScheduleApi,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sample_adapter_files: dict[str, Path],
    caplog: pytest.LogCaptureFixture,
) -> None:
    image = Image(tmp_path, api.projection)
    image.add_samples(sample_adapter_files)
    records = _job(api, monkeypatch, image)

    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0
    rows = image.rows()
    events = api.projection.audit_events()
    with caplog.at_level("INFO"):
        assert bootstrap.main() == 0

    assert [row[:3] for row in rows] == [("sample", "1.0.0", "registered"), ("sample", "1.1.0", "registered")]
    assert image.rows() == rows
    assert api.projection.audit_events() == events
    assert len(records) == 2
    assert "adapter files of the image: 2 added, 1 made active, 0 present already, 0 not listed" in caplog.text
    assert "adapter files of the image: 0 added, 0 made active, 2 present already, 0 not listed" in caplog.text


def test_the_bootstrap_job_fails_with_its_own_code_when_a_listed_file_is_not_registered(
    api: ScheduleApi,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sample_adapter_files: dict[str, Path],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The other files are registered, and no bootstrap record is written, so the services do not start."""
    image = Image(tmp_path, api.projection)
    image.add("a-refused-1.0.0-py3-any.adapter.zip", _memory_file(sync_versions=">=99"), version="1.0.0")
    valid = sample_adapter_files["1.1.0"]
    image.add(valid.name, valid.read_bytes(), version="1.1.0")
    records = _job(api, monkeypatch, image)

    with caplog.at_level("ERROR"):
        result = bootstrap.main()

    assert result == 1
    assert "refused: image-adapters-not-registered" in caplog.text
    assert CONTENT_MARKER not in caplog.text
    assert records == []
    assert [row[:3] for row in image.rows()] == [("sample", "1.1.0", "registered")]


def test_the_bootstrap_job_fails_with_its_own_code_when_the_step_raises(
    api: ScheduleApi, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    records = _job(api, monkeypatch, Image(tmp_path, api.projection))

    def fail(_projection: object) -> ImageAdaptersResult:
        message = "postgresql://sync:database-password@database/sync"
        raise RuntimeError(message)

    monkeypatch.setattr(bootstrap, "register_image_adapters", fail)

    with caplog.at_level("ERROR"):
        result = bootstrap.main()

    assert result == 1
    assert "refused: image-adapters-not-registered" in caplog.text
    assert "image-adapters-not-registered: RuntimeError" in caplog.text
    assert "database-password" not in caplog.text
    assert records == []


def test_the_bootstrap_job_completes_where_the_image_directory_does_not_exist(
    api: ScheduleApi, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    records = _job(api, monkeypatch, Image(tmp_path, api.projection))
    monkeypatch.setattr(
        bootstrap, "register_image_adapters", partial(register_image_adapters, directory=tmp_path / "absent")
    )

    assert bootstrap.main() == 0
    assert len(records) == 1


# --- The reserved actor --------------------------------------------------------------------------


class _BootstrapActorResolver:
    """A resolver that answers every value with the actor of bootstrap, as a faulty provider might."""

    secret_values: tuple[str, ...] = ()

    def resolve(self, token: str) -> Resolution:  # noqa: PLR6301
        del token
        return Resolution.accepted(Principal(actor=BOOTSTRAP_ACTOR, administrator=True))

    def principal_of(self, actor: str) -> Principal | None:  # noqa: PLR6301
        del actor
        return None


def test_the_actor_of_bootstrap_is_reserved_and_is_no_account_identifier() -> None:
    assert BOOTSTRAP_ACTOR == "sync:bootstrap"
    assert BOOTSTRAP_ACTOR in RESERVED_ACTORS


def test_an_http_request_cannot_act_as_the_actor_of_bootstrap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api = build_account_api(tmp_path, monkeypatch, alice_roles=(Role.ADAPTER_MANAGER,))
    client = TestClient(create_app(api.service, _BootstrapActorResolver()))

    listed = client.get("/adapters", headers={"Authorization": "Bearer any"})
    registered = client.post(
        "/adapters/install/file",
        headers={"Authorization": "Bearer any", "Idempotency-Key": "k"},
        params={"reason": "an install"},
        content=_memory_file(),
    )

    for response in (listed, registered):
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthenticated"
    assert any(event.reason == "reserved-actor" for event in api.store.audit_events())
    assert api.store.list_adapter_versions(include_removed=True).items == ()


def test_an_answer_shows_the_actor_of_bootstrap_by_its_name_without_an_account_read() -> None:
    calls: list[list[str]] = []

    def read(identifiers: Sequence[str]) -> dict[str, Any]:
        calls.append(list(identifiers))
        return {}

    body = {
        "items": [{"name": "netbox", "registered_by": BOOTSTRAP_ACTOR}],
        "related": [{"kind": "account", "id": BOOTSTRAP_ACTOR}],
        "reason": BOOTSTRAP_ACTOR,
    }

    presented = present_accounts(body, read)

    assert presented == {
        "items": [{"name": "netbox", "registered_by": BOOTSTRAP_DISPLAY_NAME}],
        "related": [{"kind": "account", "id": BOOTSTRAP_DISPLAY_NAME}],
        "reason": BOOTSTRAP_ACTOR,
    }
    assert calls == []
    assert account_identifiers(body) == set()


def test_the_adapter_version_shows_the_actor_of_bootstrap_by_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample_adapter_files: dict[str, Path]
) -> None:
    api = build_account_api(tmp_path, monkeypatch, alice_roles=(Role.ADAPTER_MANAGER,))
    image = Image(tmp_path, api.store)
    image.add_samples(sample_adapter_files)
    image.start()

    headers = api.token_headers("alice")
    responses = [
        api.client.get(f"/adapters/sample/versions/{version}", headers=headers) for version in ("1.0.0", "1.1.0")
    ]

    assert [response.status_code for response in responses] == [200, 200]
    items = [response.json() for response in responses]
    assert [(item["name"], item["version"], item["origin"]) for item in items] == [
        ("sample", "1.0.0", "image"),
        ("sample", "1.1.0", "image"),
    ]
    assert {item["registered_by"] for item in items} == {BOOTSTRAP_DISPLAY_NAME}
