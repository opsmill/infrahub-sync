"""The loading step of a run (spec 031, research R10): `infrahub_sync.adapter_files.loading`.

Each test uses a product store on SQLite with a file object store, and the adapter files of the
test adapter `sample` that the build command made. The step changes the import path and the
loaded modules of the process, so each test releases what it loaded. The test of two versions
at the same time runs two new Python processes (FR-028).
"""

from __future__ import annotations

import errno
import json
import logging
import os
import subprocess  # noqa: S404 - a fixed argument list that starts this interpreter
import sys
import time
import types
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from structlog.testing import capture_logs

from infrahub_sync.adapter_files import loading
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, ArchiveLimits
from infrahub_sync.adapter_files.libraries import LibraryFinding
from infrahub_sync.adapter_files.loading import (
    AdapterLoadError,
    AdapterLoadSettings,
    load_registered_adapter,
    release_loaded_adapters,
)
from infrahub_sync.configuration import ConfigurationPackage, parse_stored_configuration_package
from infrahub_sync.product_store import InstallSource, NewAdapterVersion, ProductProjection, ProductRun
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore, adapter_file_key
from tests.adapter_files.archives import adapter_members, zip_bytes
from tests.configuration.validation_packages import name_source_adapter, package_data
from tests.declaration_sources import PROJECT_ADAPTER_NAMES
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    T0,
    install_adapter_file,
    sample_package_data,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sync.product_store import AdapterVersion, ConfigurationVersion

RUN_ID = "run-load-001"
SAMPLE_MODULE = "infrahub_sync_sample"


LOADED_LINE = "adapter loaded for the run"
NOT_LOADED_LINE = "adapter not loaded for the run"


class Site:
    """One product store with its object store, a cache directory and a scratch directory."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.objects = root / "objects"
        self.projection = ProductProjection(SQLiteRunStore(root / "records.sqlite3"), FileArtifactStore(self.objects))
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        self.settings = AdapterLoadSettings(cache_directory=root / "cache")

    def run(self, run_id: str = RUN_ID) -> str:
        """Create an unfinished run, which the row of `run_adapter_uses` refers to."""
        self.projection.create_run(
            ProductRun(
                run_id=run_id,
                operation="plan",
                configuration_reference="sha256:configuration",
                actor=ADMIN,
                started_at=datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc),
                phase="submitted",
            )
        )
        return run_id

    def configuration(self, **changes: Any) -> ConfigurationVersion:  # noqa: ANN401
        """Register a configuration whose source names the test adapter."""
        return self.projection.create_configuration(_package(**changes), registered_by=ADMIN)

    def load(self, version: ConfigurationVersion, *, run_id: str = RUN_ID, **changes: Any) -> Any:  # noqa: ANN401
        """Call the loading step for one configuration version."""
        arguments: dict[str, Any] = {
            "run_id": run_id,
            "config_id": version.config_id,
            "registry_version": version.registry_version,
            "package": parse_stored_configuration_package(version.declared_content).package,
            "scratch": self.scratch,
            "settings": self.settings,
        }
        arguments.update(changes)
        return load_registered_adapter(self.projection, **arguments)

    def object_path(self, version: str, checksum: str) -> Path:
        """Return the path of the object of one adapter file."""
        return self.objects.joinpath(*adapter_file_key(SAMPLE, version, checksum).split("/"))

    def cached(self) -> list[Path]:
        """Return the files of the cache, sorted."""
        directory = self.settings.cache_directory
        assert directory is not None
        return sorted(directory.glob("*.zip")) if directory.is_dir() else []


def _installed(projection: ProductProjection, content: bytes | Path) -> AdapterVersion:
    """Install an adapter file, which makes it the active version of its adapter, and return its row."""
    action = install_adapter_file(projection, content)
    assert action.version is not None
    return action.version


def _package(name: str = "sample-prod", **changes: Any) -> ConfigurationPackage:  # noqa: ANN401
    return ConfigurationPackage.model_validate(sample_package_data(name, **changes))


@pytest.fixture
def site(tmp_path: Path) -> Iterator[Site]:
    """A site, with everything that a test loaded released afterwards."""
    yield Site(tmp_path.resolve())
    release_loaded_adapters()
    assert not [name for name in sys.modules if name.split(".")[0] == SAMPLE_MODULE]


def _refusal(site: Site, version: ConfigurationVersion, **changes: Any) -> AdapterLoadError:  # noqa: ANN401
    with pytest.raises(AdapterLoadError) as refused:
        site.load(version, **changes)
    return refused.value


# --- A run loads the file -----------------------------------------------------------------------


def test_a_run_loads_the_classes_from_its_own_directory_and_records_what_it_loaded(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    before = list(sys.path)

    loaded = site.load(version)

    assert (loaded.name, loaded.version, loaded.sha256) == (SAMPLE, "1.0.0", row.sha256)
    assert (loaded.adapter_class.__name__, loaded.model_base.__name__) == ("SampleAdapter", "SampleModel")
    assert loaded.declaration.allowed_settings == ("records_path", "encoding")
    # The directory is the last entry of the import path, and every earlier entry is unchanged.
    assert sys.path == [*before, str(loaded.directory)]
    assert site.scratch in loaded.directory.parents
    assert Path(sys.modules[loaded.adapter_class.__module__].__file__ or "").is_relative_to(loaded.directory)
    used = site.projection.read_run_adapter_use(RUN_ID)
    assert used is not None
    assert (used.adapter_name, used.adapter_version, used.sha256) == (SAMPLE, "1.0.0", row.sha256)


def test_a_second_call_for_the_run_returns_the_first_result(site: Site, sample_adapter_files: dict[str, Path]) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()

    first = site.load(version)
    path_after_first = list(sys.path)
    second = site.load(version)

    assert second is first
    assert sys.path == path_after_first
    assert len(list(site.scratch.iterdir())) == 1


def test_releasing_removes_the_directory_the_path_entry_and_the_modules(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    site.run()
    before = list(sys.path)
    loaded = site.load(site.configuration())

    release_loaded_adapters()

    assert sys.path == before
    assert not loaded.directory.exists()
    assert not [name for name in sys.modules if name.split(".")[0] == SAMPLE_MODULE]


def test_the_file_is_kept_unpacked_below_the_directory_that_the_setting_names_and_reused(
    site: Site, sample_adapter_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    """Research R24: the copy outlives the stage, the import writes no byte code into it, a later run reuses it."""
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.settings = replace(site.settings, unpack_directory=site.root / "exec" / "adapters")
    caplog.set_level(logging.INFO, logger=loading.__name__)

    loaded = site.load(version)

    assert loaded.directory == site.root / "exec" / "adapters" / "copies" / row.sha256
    assert list(site.scratch.iterdir()) == []
    release_loaded_adapters()
    assert loaded.directory.is_dir()
    assert not list(loaded.directory.rglob("__pycache__"))
    site.run("run-load-002")
    again = site.load(version, run_id="run-load-002")
    assert again.directory == loaded.directory
    assert again.adapter_class.__name__ == "SampleAdapter"
    (_, first), (_, second) = _timing_lines(caplog)
    assert (first["copy_reused"], second["copy_reused"]) == ("False", "True")
    assert _steps(first) == {"check", "read", "cache_write", "unpack", "record", "import"}
    assert _steps(second) == {"check", "read", "hash", "verify", "record", "import"}


def test_the_row_of_a_run_is_never_changed_and_a_run_that_recorded_another_version_does_not_import(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    first = site.projection.record_run_adapter_use(
        RUN_ID, adapter_name=SAMPLE, adapter_version="0.9.0", sha256_hex="d" * 64, now=T0
    )
    second = site.projection.record_run_adapter_use(
        RUN_ID, adapter_name=SAMPLE, adapter_version="1.0.0", sha256_hex="e" * 64
    )
    assert second == first

    with pytest.raises(AdapterLoadError) as refused:
        site.load(version)

    # The safeguard: an earlier execution of the run recorded another adapter version.
    assert (refused.value.code, refused.value.adapter_name, refused.value.adapter_version) == (
        "adapter-version-changed",
        SAMPLE,
        "1.0.0",
    )
    assert not [name for name in sys.modules if name.split(".")[0] == SAMPLE_MODULE]
    assert site.projection.read_run_adapter_use(RUN_ID) == first
    assert site.projection.run_adapter_uses([RUN_ID, "run-unknown"]) == {RUN_ID: first}


# --- The Infrahub adapter, which is part of Sync -------------------------------------------------


def test_a_source_that_names_infrahub_loads_nothing(site: Site) -> None:
    data = package_data("infrahub-copy")
    data["configuration"]["source"] = {"name": "infrahub", "settings": data["configuration"]["destination"]["settings"]}
    version = site.projection.create_configuration(ConfigurationPackage.model_validate(data), registered_by=ADMIN)
    site.run()

    assert site.load(version) is None
    assert site.projection.read_run_adapter_use(RUN_ID) is None


def test_a_source_that_names_genericrestapi_records_and_loads_no_adapter_version(site: Site) -> None:
    """The generic REST API adapter is part of the Sync package again (FR-022b, FR-076).

    The configuration is validated with the declaration of the Sync package, no adapter version is
    read or recorded, and a run loads no file.
    """
    data = package_data("generic-rest")
    data["configuration"]["source"] = {
        "name": "genericrestapi",
        "settings": {"url": "https://rest.example", "api_endpoint": "/api"},
    }
    version = site.projection.create_configuration(ConfigurationPackage.model_validate(data), registered_by=ADMIN)
    site.run()
    before = list(sys.path)

    assert site.projection.read_active_version("genericrestapi") is None
    assert site.load(version) is None
    assert site.projection.read_run_adapter_use(RUN_ID) is None
    stored = site.projection.lookup_configuration_version(version.config_id, 1).value
    assert stored is not None
    assert stored.validated_with == ()
    assert sys.path == before


# --- One refusal for each cause -----------------------------------------------------------------


def _nothing_was_loaded(site: Site, before: list[str]) -> None:
    assert sys.path == before
    assert not [name for name in sys.modules if name.split(".")[0] == SAMPLE_MODULE]
    assert site.projection.read_run_adapter_use(RUN_ID) is None


def test_a_stored_package_that_sets_source_adapter_is_refused(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    data = sample_package_data()
    data["configuration"]["source"]["adapter"] = "infrahub_sync_sample.adapter:SampleAdapter"
    before = list(sys.path)

    refused = _refusal(site, version, package=ConfigurationPackage.model_validate(data))

    assert (refused.code, refused.adapter_name, refused.adapter_version) == (
        "adapter-override-not-supported",
        SAMPLE,
        None,
    )
    _nothing_was_loaded(site, before)


def test_source_adapter_is_refused_also_when_the_source_names_infrahub(site: Site) -> None:
    """The Infrahub adapter loads no file, and the override is refused before that check (FR-024a)."""
    data = package_data("infrahub-copy")
    data["configuration"]["source"] = {"name": "infrahub", "settings": data["configuration"]["destination"]["settings"]}
    version = site.projection.create_configuration(ConfigurationPackage.model_validate(data), registered_by=ADMIN)
    site.run()
    data["configuration"]["source"]["adapter"] = "acme_adapter.adapter:AcmeAdapter"

    refused = _refusal(site, version, package=ConfigurationPackage.model_validate(data))

    assert (refused.code, refused.adapter_name) == ("adapter-override-not-supported", "infrahub")


def test_a_run_loads_the_version_that_is_active_when_it_starts_and_records_its_validation(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    """The configuration was validated with 1.0.0; an install made 1.1.0 active before the run (FR-026, FR-026a)."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    assert [ref.version for ref in version.validated_with] == ["1.0.0"]
    _installed(site.projection, sample_adapter_files["1.1.0"])
    site.run()

    loaded = site.load(version)

    assert (loaded.name, loaded.version) == (SAMPLE, "1.1.0")
    stored = site.projection.lookup_configuration_version(version.config_id, 1).value
    assert stored is not None
    assert [ref.version for ref in stored.validated_with] == ["1.0.0", "1.1.0"]


@pytest.mark.parametrize("name", PROJECT_ADAPTER_NAMES)
def test_a_configuration_whose_adapter_has_no_active_version_is_refused_with_adapter_not_installed(
    site: Site, sample_adapter_files: dict[str, Path], name: str
) -> None:
    """The Sync package holds no source adapter, so there is no module to fall back on (spec 031, T073, T135).

    The active version of another adapter does not count. The refusal names the adapter and no
    version, and writes nothing.
    """
    _installed(site.projection, sample_adapter_files["1.0.0"])
    data = name_source_adapter(package_data(f"{name}-prod"), name)
    version = site.projection.create_configuration(ConfigurationPackage.model_validate(data), registered_by=ADMIN)
    site.run()
    before = list(sys.path)

    assert site.projection.read_active_version(name) is None
    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_name, refused.adapter_version) == ("adapter-not-installed", name, None)
    stored = site.projection.lookup_configuration_version(version.config_id, 1).value
    assert stored is not None
    assert stored.validated_with == ()
    _nothing_was_loaded(site, before)


def test_a_removed_adapter_version_is_refused(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file of the version was removed between the read of the active version and the read of its row.

    The removal refuses the active version, so the test gives the read of the row the state
    ``removed`` that such a race would give.
    """
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    removed = row.model_copy(update={"state": "removed"})
    monkeypatch.setattr(site.projection, "read_adapter_version", lambda *_arguments: removed)
    before = list(sys.path)

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_version) == ("adapter-version-removed", "1.0.0")
    _nothing_was_loaded(site, before)


def test_an_adapter_version_that_does_not_support_this_sync_version_is_refused(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    before = list(sys.path)

    refused = _refusal(site, version, sync_version="4.0.0")

    assert (refused.code, refused.adapter_version) == ("adapter-sync-version-unsupported", "1.0.0")
    _nothing_was_loaded(site, before)


@pytest.mark.parametrize("code", ["adapter-library-version", "adapter-library-provided", "adapter-library-missing"])
def test_an_adapter_version_whose_libraries_this_release_does_not_serve_is_refused(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    seen: list[str] = []

    def findings(stored: str, *_arguments: object) -> tuple[LibraryFinding, ...]:
        seen.append(stored)
        return (LibraryFinding(code, "a message that names a library"),)  # ty: ignore[invalid-argument-type]

    monkeypatch.setattr(loading, "check_stored_libraries", findings)
    before = list(sys.path)

    refused = _refusal(site, version)

    assert refused.code == code
    # The check reads the libraries that the row holds, without the file.
    row = site.projection.read_adapter_version(SAMPLE, "1.0.0")
    assert row is not None
    assert seen == [row.libraries]
    assert "library" not in str(refused).replace(code, "")
    _nothing_was_loaded(site, before)


def test_a_processor_type_that_no_file_is_made_for_is_refused(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    monkeypatch.setattr(loading.host_platform, "machine", lambda: "riscv64")
    before = list(sys.path)

    refused = _refusal(site, version)

    assert refused.code == "adapter-platform-mismatch"
    _nothing_was_loaded(site, before)


@pytest.mark.parametrize(
    ("python_tag", "platform", "machine", "system", "fits"),
    [
        ("py3", "any", "arm64", "darwin", True),
        ("cp313", "any", "x86_64", "linux", False),
        (f"cp{sys.version_info.major}{sys.version_info.minor}", "linux_x86_64", "AMD64", "linux", True),
        (f"cp{sys.version_info.major}{sys.version_info.minor}", "linux_aarch64", "arm64", "linux", True),
        (f"cp{sys.version_info.major}{sys.version_info.minor}", "linux_aarch64", "x86_64", "linux", False),
        (f"cp{sys.version_info.major}{sys.version_info.minor}", "linux_aarch64", "arm64", "darwin", False),
        ("cp39", "linux_x86_64", "x86_64", "linux", False),
    ],
)
def test_a_file_with_compiled_code_fits_only_its_interpreter_and_processor_type(  # noqa: PLR0913, PLR0917 - one case each
    monkeypatch: pytest.MonkeyPatch,
    python_tag: str,
    platform: str,
    machine: str,
    system: str,
    fits: bool,  # noqa: FBT001
) -> None:
    monkeypatch.setattr(loading.sys, "platform", system)
    version = types.SimpleNamespace(python_tag=python_tag, platform=platform)

    assert loading._fits_this_process(version, machine) is fits  # ty: ignore[invalid-argument-type]


def test_a_configuration_version_with_no_validation_row_is_validated_and_recorded_when_it_passes(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    for number in ("1.0.0", "1.1.0"):
        _installed(site.projection, sample_adapter_files[number])
    first = site.configuration()
    # An activation of the earlier version, which validates the latest version of each configuration.
    site.projection.add_configuration_version(first.config_id, _package("sample-renamed"), registered_by=ADMIN)
    site.projection.activate_adapter_version(SAMPLE, "1.0.0", actor=ADMIN, reason="back to 1.0.0")
    site.run()
    assert [ref.version for ref in first.validated_with] == ["1.1.0"]

    loaded = site.load(first)

    assert loaded.version == "1.0.0"
    stored = site.projection.lookup_configuration_version(first.config_id, 1).value
    assert stored is not None
    assert [ref.version for ref in stored.validated_with] == ["1.0.0", "1.1.0"]


def test_a_configuration_version_that_is_not_valid_for_the_adapter_version_is_refused_with_codes_and_locations(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    first = site.configuration(encoding="a-setting-value-that-no-record-holds")
    # 1.1.0 becomes active with a warning: the latest version of the configuration is not valid with it.
    _installed(site.projection, sample_adapter_files["1.1.0"])
    site.run()
    before = list(sys.path)

    refused = _refusal(site, first)

    assert (refused.code, refused.adapter_name, refused.adapter_version) == (
        "adapter-version-not-validated",
        SAMPLE,
        "1.1.0",
    )
    assert refused.findings
    assert all(location.startswith("/configuration/source") for _code, location in refused.findings)
    assert "a-setting-value-that-no-record-holds" not in repr((str(refused), refused.findings))
    # The refusal writes nothing (FR-026a): no validation row and no use of the run.
    stored = site.projection.lookup_configuration_version(first.config_id, 1).value
    assert stored is not None
    assert [ref.version for ref in stored.validated_with] == ["1.0.0"]
    _nothing_was_loaded(site, before)
    # The refusal is for this configuration version: a valid version of the same configuration loads.
    second, _created = site.projection.add_configuration_version(
        first.config_id, _package("sample-renamed"), registered_by=ADMIN
    )
    site.run("run-load-002")
    loaded = site.load(second, run_id="run-load-002")
    assert (loaded.name, loaded.version) == (SAMPLE, "1.1.0")


def test_a_missing_object_is_refused(site: Site, sample_adapter_files: dict[str, Path]) -> None:
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.object_path("1.0.0", row.sha256).unlink()
    before = list(sys.path)

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_version) == ("adapter-file-unavailable", "1.0.0")
    _nothing_was_loaded(site, before)


def _change_one_byte(path: Path) -> None:
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0x01
    path.write_bytes(bytes(data))


def test_a_changed_byte_in_the_object_is_refused(site: Site, sample_adapter_files: dict[str, Path]) -> None:
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    _change_one_byte(site.object_path("1.0.0", row.sha256))
    before = list(sys.path)

    refused = _refusal(site, version)

    assert refused.code == "adapter-checksum-mismatch"
    assert site.cached() == []
    _nothing_was_loaded(site, before)


def test_a_changed_byte_in_the_cache_is_refused_and_the_cached_file_is_removed(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.load(version)
    release_loaded_adapters()
    (cached,) = site.cached()
    assert cached.name == f"{row.sha256}.zip"
    _change_one_byte(cached)
    site.run("run-load-002")
    before = list(sys.path)

    refused = _refusal(site, version, run_id="run-load-002")

    assert refused.code == "adapter-checksum-mismatch"
    assert site.cached() == []
    assert sys.path == before
    assert site.projection.read_run_adapter_use("run-load-002") is None
    # The next run reads the object store again.
    site.run("run-load-003")
    assert site.load(version, run_id="run-load-003").sha256 == row.sha256
    assert [path.name for path in site.cached()] == [f"{row.sha256}.zip"]


def test_a_cached_file_of_another_size_is_refused_without_being_read(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.load(version)
    release_loaded_adapters()
    (cached,) = site.cached()
    cached.write_bytes(cached.read_bytes() + b"\x00")
    site.run("run-load-002")

    assert _refusal(site, version, run_id="run-load-002").code == "adapter-checksum-mismatch"


def test_a_second_run_reads_the_cache_and_not_the_object_store(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.load(version)
    release_loaded_adapters()
    site.object_path("1.0.0", row.sha256).unlink()
    site.run("run-load-002")

    assert site.load(version, run_id="run-load-002").sha256 == row.sha256


def test_the_log_gives_the_time_of_each_step_and_where_the_file_was_read(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    """The loading time of a run is read from the log of its worker (quickstart scenario 6)."""
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    with capture_logs() as first:
        site.load(version)
    release_loaded_adapters()
    site.run("run-load-002")
    with capture_logs() as second:
        site.load(version, run_id="run-load-002")

    assert [line["event"] for line in first] == ["adapter file read from the object store", LOADED_LINE]
    assert [line["event"] for line in second] == ["adapter file read from the cache of the worker", LOADED_LINE]
    loaded = second[-1]
    assert (loaded["run_id"], loaded["adapter"], loaded["adapter_version"]) == ("run-load-002", "sample", "1.0.0")
    assert loaded["size_bytes"] == row.size_bytes
    steps = [loaded[name] for name in ("check_seconds", "read_seconds", "unpack_seconds", "import_seconds")]
    assert all(isinstance(step, float) and step >= 0 for step in steps)
    assert loaded["load_seconds"] >= max(steps)


def _timing_lines(caplog: pytest.LogCaptureFixture) -> list[tuple[str, dict[str, str]]]:
    """Return the event and the key-value pairs of each line of the loading times, as `logging` received it."""
    lines = []
    for record in caplog.records:
        message = record.getMessage()
        for event in (LOADED_LINE, NOT_LOADED_LINE):
            if message.startswith(f"{event} "):
                pairs = dict(pair.split("=", 1) for pair in message.removeprefix(f"{event} ").split(" "))
                lines.append((event, pairs))
    return lines


def _steps(pairs: dict[str, str]) -> set[str]:
    return {key.removesuffix("_seconds") for key in pairs if key.endswith("_seconds") and key != "load_seconds"}


def test_each_run_logs_one_line_with_the_time_of_read_hash_unpack_and_import(
    site: Site, sample_adapter_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    """FR-030b: the hash is apart from the read for a file of the cache; the store hashes as it reads."""
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    caplog.set_level(logging.INFO, logger=loading.__name__)
    site.load(version)
    release_loaded_adapters()
    site.run("run-load-002")
    site.load(version, run_id="run-load-002")

    (first_event, first), (second_event, second) = _timing_lines(caplog)

    assert (first_event, second_event) == (LOADED_LINE, LOADED_LINE)
    assert (first["run_id"], first["file_source"]) == (RUN_ID, "object_store")
    assert _steps(first) == {"check", "read", "cache_write", "unpack", "record", "import"}
    assert (second["run_id"], second["file_source"]) == ("run-load-002", "cache")
    assert _steps(second) == {"check", "read", "hash", "unpack", "record", "import"}
    assert (second["adapter"], second["adapter_version"], second["size_bytes"]) == (
        "sample",
        "1.0.0",
        str(row.size_bytes),
    )
    times = {key: float(value) for key, value in second.items() if key.endswith("_seconds")}
    assert all(value >= 0 for value in times.values())
    assert times["load_seconds"] >= max(value for key, value in times.items() if key != "load_seconds")


def test_a_refused_run_logs_the_steps_that_completed_and_its_cause(
    site: Site, sample_adapter_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    """A file that passes the unpacked limit: read and hash completed, the unpack and the import did not."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.settings = replace(site.settings, limits=replace(DEFAULT_ARCHIVE_LIMITS, max_unpacked_bytes=10))
    caplog.set_level(logging.INFO, logger=loading.__name__)

    assert _refusal(site, version).code == "adapter-file-too-large"

    ((event, pairs),) = _timing_lines(caplog)
    assert event == NOT_LOADED_LINE
    assert (pairs["cause"], pairs["adapter"], pairs["adapter_version"]) == ("adapter-file-too-large", "sample", "1.0.0")
    assert _steps(pairs) == {"check", "read", "cache_write"}
    assert "load_seconds" in pairs


def test_a_run_refused_before_its_file_is_read_logs_its_cause_and_no_step(
    site: Site, sample_adapter_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    caplog.set_level(logging.INFO, logger=loading.__name__)

    refused = _refusal(site, version, sync_version="0.0.1")

    ((event, pairs),) = _timing_lines(caplog)
    assert (event, pairs["cause"]) == (NOT_LOADED_LINE, refused.code)
    assert _steps(pairs) == set()
    assert "file_source" not in pairs
    assert "size_bytes" not in pairs


def test_a_run_whose_adapter_does_not_import_logs_the_class_name_of_the_error_only(
    site: Site, sample_adapter_files: dict[str, Path], caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    adapter_text = "text-of-adapter-code-0f3c"

    def fail(_entry: str, _directory: Path) -> type[Any]:
        raise ValueError(adapter_text)

    monkeypatch.setattr(loading, "_imported_class", fail)
    caplog.set_level(logging.INFO, logger=loading.__name__)

    assert _refusal(site, version).code == "adapter-load-failed"

    ((event, pairs),) = _timing_lines(caplog)
    assert (event, pairs["cause"], pairs["error_type"]) == (NOT_LOADED_LINE, "adapter-load-failed", "ValueError")
    assert _steps(pairs) == {"check", "read", "cache_write", "unpack", "record"}
    assert adapter_text not in caplog.text


def test_a_recorded_size_over_the_file_limit_is_refused(site: Site, sample_adapter_files: dict[str, Path]) -> None:
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.settings = replace(site.settings, limits=replace(DEFAULT_ARCHIVE_LIMITS, max_file_bytes=row.size_bytes - 1))
    before = list(sys.path)

    refused = _refusal(site, version)

    assert refused.code == "adapter-file-too-large"
    _nothing_was_loaded(site, before)


@pytest.mark.parametrize(
    ("limits", "code"),
    [
        (replace(DEFAULT_ARCHIVE_LIMITS, max_unpacked_bytes=10), "adapter-file-too-large"),
        (replace(DEFAULT_ARCHIVE_LIMITS, max_members=1), "adapter-file-too-large"),
    ],
)
def test_the_unpack_applies_the_limits_again(
    site: Site, sample_adapter_files: dict[str, Path], limits: ArchiveLimits, code: str
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.settings = replace(site.settings, limits=limits)
    before = list(sys.path)

    refused = _refusal(site, version)

    assert refused.code == code
    _nothing_was_loaded(site, before)


def test_an_object_that_is_not_an_adapter_file_is_refused(site: Site, sample_adapter_files: dict[str, Path]) -> None:
    """A row whose object is not a zip archive: the checksum is right, and the unpack refuses the bytes."""
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    garbage = b"not a zip archive"
    checksum = site.projection.put_adapter_file(SAMPLE, "1.2.0", garbage)
    document = {**row.declaration, "version": "1.2.0"}
    site.projection.install_adapter_version(
        NewAdapterVersion.model_validate(
            {
                **row.model_dump(include={"python_tag", "platform", "sync_versions", "libraries"}),
                "adapter_name": SAMPLE,
                "adapter_version": "1.2.0",
                "sha256": checksum,
                "size_bytes": len(garbage),
                "declaration": document,
                "origin": "api",
            }
        ),
        actor=ADMIN,
        reason="a file that is not an archive",
        source=InstallSource(kind="file"),
        now=T0,
    )
    site.run()
    before = list(sys.path)

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_version) == ("adapter-file-unreadable", "1.2.0")
    _nothing_was_loaded(site, before)


def test_compiled_code_on_a_mount_that_does_not_allow_loading_it_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    compiled = types.SimpleNamespace(adapter_name=SAMPLE, adapter_version="2.0.0", platform="linux_x86_64")
    pure = types.SimpleNamespace(adapter_name=SAMPLE, adapter_version="2.0.0", platform="any")
    monkeypatch.setattr(loading.os, "ST_NOEXEC", 8, raising=False)
    monkeypatch.setattr(loading.os, "statvfs", lambda _path: types.SimpleNamespace(f_flag=8 | 2))

    with pytest.raises(AdapterLoadError) as refused:
        loading._require_loadable_mount(tmp_path, compiled)  # ty: ignore[invalid-argument-type]
    loading._require_loadable_mount(tmp_path, pure)  # ty: ignore[invalid-argument-type]

    assert (refused.value.code, refused.value.adapter_version) == ("adapter-unpack-dir-noexec", "2.0.0")
    monkeypatch.setattr(loading.os, "statvfs", lambda _path: types.SimpleNamespace(f_flag=2))
    loading._require_loadable_mount(tmp_path, compiled)  # ty: ignore[invalid-argument-type]


def test_the_mount_is_checked_before_the_unpack_and_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file with compiled code on a `noexec` mount is refused before any directory or member is written."""
    compiled = types.SimpleNamespace(adapter_name=SAMPLE, adapter_version="2.0.0", platform="linux_x86_64")
    base = tmp_path / "unpack"
    checked: list[Path] = []
    unpacked: list[Path] = []

    def statvfs(path: Path) -> types.SimpleNamespace:
        checked.append(Path(path))
        return types.SimpleNamespace(f_flag=8)

    monkeypatch.setattr(loading.os, "ST_NOEXEC", 8, raising=False)
    monkeypatch.setattr(loading.os, "statvfs", statvfs)
    monkeypatch.setattr(loading, "unpack", lambda _data, directory, _limits: unpacked.append(directory))
    holders = list(loading._RECORD.holders)
    settings = AdapterLoadSettings(unpack_directory=base)

    with pytest.raises(AdapterLoadError) as refused:
        loading._unpacked(b"", compiled, tmp_path / "scratch", settings)  # ty: ignore[invalid-argument-type]

    assert refused.value.code == "adapter-unpack-dir-noexec"
    assert checked == [base]
    assert unpacked == []
    assert list(base.iterdir()) == []
    assert loading._RECORD.holders == holders


def test_the_refusal_for_a_noexec_mount_names_the_setting_to_change() -> None:
    refused = AdapterLoadError("adapter-unpack-dir-noexec", adapter_name="msgraphsync", adapter_version="1.0.0")
    other = AdapterLoadError("adapter-file-unavailable", adapter_name="msgraphsync", adapter_version="1.0.0")

    assert loading.ADAPTER_UNPACK_DIR_SETTING == "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR"
    assert "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR" in str(refused)
    assert str(refused).startswith(
        "the adapter msgraphsync 1.0.0 cannot be loaded for the run: adapter-unpack-dir-noexec"
    )
    assert str(other) == "the adapter msgraphsync 1.0.0 cannot be loaded for the run: adapter-file-unavailable"


def test_a_module_that_was_not_loaded_from_the_file_is_refused(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A module with the name of the entry is loaded already, from another place."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    elsewhere = site.root / "elsewhere" / SAMPLE_MODULE
    elsewhere.mkdir(parents=True)
    (elsewhere / "__init__.py").write_text("", encoding="utf-8")
    (elsewhere / "adapter.py").write_text("class SampleAdapter: ...\n\n\nclass SampleModel: ...\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(elsewhere.parent))

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_version) == ("adapter-entry-outside-file", "1.0.0")
    for name in [name for name in sys.modules if name.split(".")[0] == SAMPLE_MODULE]:
        del sys.modules[name]


@pytest.mark.parametrize(
    "module",
    [
        'raise ImportError("a text of adapter code that no record holds")\n',
        "class SampleAdapter: ...\n",
        "name_that_no_record_holds\n",
        'raise KeyError("/srv/a path that no record holds")\n',
        'raise RuntimeError("a text of adapter code that no record holds")\n',
    ],
    ids=[
        "the module raises at import",
        "the module has no model class",
        "the module names an undefined name",
        "the module raises a key error",
        "the module raises a runtime error",
    ],
)
def test_an_adapter_that_does_not_import_is_refused_with_the_class_name_of_its_error_only(
    site: Site, module: str
) -> None:
    members = adapter_members()
    members["infrahub_sync_sample/adapter.py"] = module
    _installed(site.projection, zip_bytes(members))
    version = site.configuration()
    site.run()

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_version) == ("adapter-load-failed", "1.0.0")
    assert refused.error_type in {"ImportError", "AttributeError", "NameError", "KeyError", "RuntimeError"}
    assert "no record holds" not in str(refused)
    # Raised from nothing: no log and no failure record reaches the text of the error.
    assert refused.__cause__ is None
    assert refused.__suppress_context__
    # The row is written before the import (research R10, steps 8 and 9).
    assert site.projection.read_run_adapter_use(RUN_ID) is not None


def test_an_unpack_that_the_file_system_refuses_is_refused_without_the_path_of_the_member(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    member_path = "/scratch/infrahub-sync-adapter-x/files/a-member-name-that-no-record-holds.py"

    def refuse(_data: bytes, _directory: Path, _limits: ArchiveLimits) -> None:
        raise OSError(errno.ENAMETOOLONG, "File name too long", member_path)

    monkeypatch.setattr(loading, "unpack", refuse)
    caplog.set_level(logging.INFO, logger=loading.__name__)

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_version) == ("adapter-file-unreadable", "1.0.0")
    assert refused.__cause__ is None
    assert refused.__suppress_context__
    assert "no-record-holds" not in str(refused)
    assert "no-record-holds" not in caplog.text


# --- The cause codes of decision 3 (FR-030d to FR-030f) -----------------------------------------

_MARKER = "loading-marker-db.internal-10.0.0.7"


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EACCES, errno.EROFS, errno.EIO])
def test_a_disk_error_of_the_unpack_directory_is_refused_with_its_class_and_no_text(
    site: Site,
    sample_adapter_files: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    number: int,
) -> None:
    """FR-030d: a full disk, for example, is a condition of the deployment: ``adapter-unpack-dir-error``."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()

    def refuse(_data: bytes, _directory: Path, _limits: ArchiveLimits) -> None:
        raise OSError(number, os.strerror(number), f"/scratch/{_MARKER}/files/module.py")

    monkeypatch.setattr(loading, "unpack", refuse)
    caplog.set_level(logging.INFO, logger=loading.__name__)

    refused = _refusal(site, version)

    # The class of the error, such as `PermissionError` for `EACCES`: Python picks the subclass from the number.
    expected_class = type(OSError(number, os.strerror(number))).__name__
    assert (refused.code, refused.adapter_version, refused.error_type) == (
        "adapter-unpack-dir-error",
        "1.0.0",
        expected_class,
    )
    assert refused.__cause__ is None
    assert refused.__suppress_context__
    assert _MARKER not in str(refused)
    assert _MARKER not in caplog.text
    assert "adapter-unpack-dir-error" in caplog.text


def test_a_full_unpack_directory_refuses_the_run_after_the_copy_and_the_private_unpack_fail(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """With the setting, a copy that cannot be written falls back to a private unpack; when that fails too, the run is refused."""
    from infrahub_sync.adapter_files import unpacked_copies  # pylint: disable=import-outside-toplevel

    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    attempts: list[Path] = []

    def full(_data: bytes, directory: Path, _limits: ArchiveLimits) -> None:
        attempts.append(directory)
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), f"{directory}/{_MARKER}")

    monkeypatch.setattr(loading, "unpack", full)
    monkeypatch.setattr(unpacked_copies, "unpack", full)
    caplog.set_level(logging.INFO, logger=loading.__name__)
    unpack_directory = site.root / "unpack"

    refused = _refusal(site, version, settings=replace(site.settings, unpack_directory=unpack_directory))

    assert (refused.code, refused.error_type) == ("adapter-unpack-dir-error", "OSError")
    # The copy was tried first, then the private directory of the run.
    assert len(attempts) == 2
    assert unpack_directory / unpacked_copies.COPIES_NAME in attempts[0].parents
    assert "unpacked copy of the adapter file cannot be used" in caplog.text
    assert _MARKER not in str(refused)
    assert _MARKER not in caplog.text


def test_an_unpack_directory_that_cannot_be_created_is_refused_with_adapter_unpack_dir_error(
    site: Site, sample_adapter_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    """The directory named by the setting lies below a file: the worker cannot create it."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    blocker = site.root / f"a-file-{_MARKER}"
    blocker.write_text("not a directory", encoding="utf-8")
    caplog.set_level(logging.INFO, logger=loading.__name__)

    refused = _refusal(site, version, settings=replace(site.settings, unpack_directory=blocker / "unpack"))

    assert (refused.code, refused.error_type) == ("adapter-unpack-dir-error", "NotADirectoryError")
    assert refused.__cause__ is None
    assert _MARKER not in str(refused)
    assert _MARKER not in caplog.text


def test_a_stored_declaration_that_cannot_be_read_is_refused_before_the_validation(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-030e: ``adapter-declaration-unreadable``, with no field and no value of the document."""
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    broken = row.model_copy(update={"declaration": {"name": SAMPLE, "format_version": _MARKER}})
    monkeypatch.setattr(site.projection, "read_adapter_version", lambda *_arguments: broken)
    validated: list[object] = []
    monkeypatch.setattr(
        site.projection, "validate_version_for_adapter", lambda *arguments, **_named: validated.append(arguments)
    )
    before = list(sys.path)

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_name, refused.adapter_version) == (
        "adapter-declaration-unreadable",
        SAMPLE,
        "1.0.0",
    )
    assert refused.__cause__ is None
    assert refused.__suppress_context__
    assert _MARKER not in str(refused)
    assert validated == []
    _nothing_was_loaded(site, before)


def test_a_store_error_of_the_loading_step_keeps_its_class_and_not_its_text(
    site: Site,
    sample_adapter_files: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """FR-030f: an ordinary failure with no adapter cause code; neither the error nor the log holds the text."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()

    class _DatabaseError(Exception):
        pass

    def fail(*_arguments: object, **_named: object) -> bytes:
        message = f"connection to {_MARKER} refused"
        raise _DatabaseError(message)

    monkeypatch.setattr(site.projection, "read_adapter_file", fail)
    caplog.set_level(logging.INFO, logger=loading.__name__)

    with pytest.raises(loading.AdapterLoadStepError) as failed:
        site.load(version)

    assert not isinstance(failed.value, AdapterLoadError)
    assert (failed.value.adapter_name, failed.value.error_type) == (SAMPLE, "_DatabaseError")
    assert failed.value.__cause__ is None
    assert failed.value.__suppress_context__
    assert _MARKER not in str(failed.value)
    assert _MARKER not in caplog.text
    assert "_DatabaseError" in caplog.text


# --- The cache ----------------------------------------------------------------------------------


def test_the_cache_removes_the_file_used_least_recently_first(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    rows = {number: _installed(site.projection, sample_adapter_files[number]) for number in ("1.0.0", "1.1.0")}
    directory = site.settings.cache_directory
    assert directory is not None
    directory.mkdir()
    older, newer = directory / ("a" * 64 + ".zip"), directory / ("b" * 64 + ".zip")
    for path, age in ((older, 300), (newer, 100)):
        path.write_bytes(b"x" * 600)
        os.utime(path, (time.time() - age, time.time() - age))
    # Room for the new file and one of the two others.
    site.settings = replace(site.settings, cache_max_bytes=rows["1.1.0"].size_bytes + 700)
    site.run()

    site.load(site.configuration())

    assert [path.name for path in site.cached()] == sorted([f"{rows['1.1.0'].sha256}.zip", newer.name])


def test_a_file_larger_than_the_cache_is_loaded_and_not_kept(site: Site, sample_adapter_files: dict[str, Path]) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    site.settings = replace(site.settings, cache_max_bytes=16)
    site.run()

    assert site.load(site.configuration()).version == "1.0.0"
    assert site.cached() == []


def test_a_cache_that_cannot_be_written_does_not_refuse_the_run(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    blocked = site.root / "a-file"
    blocked.write_text("", encoding="utf-8")
    site.settings = replace(site.settings, cache_directory=blocked / "cache")
    site.run()

    assert site.load(site.configuration()).version == "1.0.0"


def test_a_file_at_a_name_that_another_process_could_write_does_not_keep_the_file_out_of_the_cache(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    """The temporary name is new for each write, so a file left at a name that was predictable changes nothing."""
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    directory = site.settings.cache_directory
    assert directory is not None
    directory.mkdir()
    (directory / f".writing-{os.getpid()}-{row.sha256}").write_bytes(b"left by another process")
    site.run()

    assert site.load(site.configuration()).version == "1.0.0"

    assert [path.name for path in site.cached()] == [f"{row.sha256}.zip"]
    assert (directory / f"{row.sha256}.zip").read_bytes() == sample_adapter_files["1.0.0"].read_bytes()


def test_no_cache_directory_means_no_cache(site: Site, sample_adapter_files: dict[str, Path]) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    site.settings = replace(site.settings, cache_directory=None)
    site.run()

    assert site.load(site.configuration()).version == "1.0.0"
    assert not (site.root / "cache").exists()


# --- Two runs at the same time, with two versions (FR-028) --------------------------------------

_PROCESS = """
import json, sys, time
from pathlib import Path

from infrahub_sync.adapter_files.loading import AdapterLoadSettings, load_registered_adapter
from infrahub_sync.configuration import parse_stored_configuration_package
from infrahub_sync.product_store import ProductProjection
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore

root, run_id, config_id, ready, go = sys.argv[1:6]
root = Path(root)
projection = ProductProjection(SQLiteRunStore(root / "records.sqlite3"), FileArtifactStore(root / "objects"))
version = projection.lookup_configuration_version(config_id, 1).value
package = parse_stored_configuration_package(version.declared_content).package
scratch = root / ("scratch-" + run_id)
scratch.mkdir()
started = time.perf_counter()
loaded = load_registered_adapter(
    projection, run_id=run_id, config_id=config_id, registry_version=1, package=package, scratch=scratch,
    settings=AdapterLoadSettings(cache_directory=root / "cache"),
)
seconds = time.perf_counter() - started
Path(ready).write_text("ready")
while not Path(go).exists():
    time.sleep(0.01)
module = sys.modules[loaded.adapter_class.__module__]
print(json.dumps({
    "version": loaded.version,
    "file": module.__file__,
    "directory": str(loaded.directory),
    "has_encoding": hasattr(module, "ENCODING_SETTING"),
    "last": sys.path[-1],
    "seconds": seconds,
}))
"""


def test_two_processes_load_two_versions_of_the_adapter_at_the_same_time(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    """Each process imports the module `infrahub_sync_sample` of its own version, from its own directory.

    The first run loads 1.0.0 and keeps it while an install makes 1.1.0 active; the second run
    then loads 1.1.0. Both processes hold their version until the end (FR-028).
    """
    _installed(site.projection, sample_adapter_files["1.0.0"])
    old = site.configuration(name="sample-old")
    new = site.configuration(name="sample-new")
    go = site.root / "go"
    processes = []
    for run_id, version, install in (("run-old", old, None), ("run-new", new, "1.1.0")):
        if install is not None:
            _installed(site.projection, sample_adapter_files[install])
        site.run(run_id)
        ready = site.root / f"ready-{run_id}"
        process = subprocess.Popen(  # noqa: S603 - this interpreter and a fixed program
            [sys.executable, "-c", _PROCESS, str(site.root), run_id, version.config_id, str(ready), str(go)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        processes.append((ready, process))
        deadline = time.monotonic() + 60
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
    go.write_text("go", encoding="utf-8")
    results = []
    for _, process in processes:
        output, errors = process.communicate(timeout=120)
        assert process.returncode == 0, errors
        results.append(json.loads(output.splitlines()[-1]))

    assert [result["version"] for result in results] == ["1.0.0", "1.1.0"]
    assert [result["has_encoding"] for result in results] == [True, False]
    assert results[0]["directory"] != results[1]["directory"]
    for result in results:
        assert Path(result["file"]).is_relative_to(result["directory"])
        assert result["last"] == result["directory"]
    used = {run_id: site.projection.read_run_adapter_use(run_id) for run_id in ("run-old", "run-new")}
    assert {run_id: use.adapter_version for run_id, use in used.items() if use is not None} == {
        "run-old": "1.0.0",
        "run-new": "1.1.0",
    }
    assert len(site.cached()) == 2


# --- Nothing comes from Prefect (FR-029) --------------------------------------------------------


def test_the_loading_step_imports_no_prefect_and_no_service_module() -> None:
    """The step reads the product store and the object store only; the worker admission is not involved."""
    import ast

    tree = ast.parse(Path(loading.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)

    assert not [name for name in imported if name.split(".")[0] == "prefect"]
    assert not [name for name in imported if name.startswith(("infrahub_sync.service", "infrahub_sync.orchestration"))]
