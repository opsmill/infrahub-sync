"""The loading step of a run (spec 031, research R10): `infrahub_sync.adapter_files.loading`.

Each test uses a product store on SQLite and the adapter files of the test adapter `sample` that the
build command made. Each version is installed as a Git install records it, with the digest of the
directory that its file unpacks to, and the run recovers that directory with
`recover_sample_directory`, which stands for the fetch from Git. No version is an adapter file
(T222). The step changes the import path and the loaded modules of the process, so each test
releases what it loaded. The test of two versions at the same time runs two new Python processes
(FR-028).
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
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.adapter_files import loading
from infrahub_sync.adapter_files.libraries import LibraryFinding
from infrahub_sync.adapter_files.loading import (
    AdapterLoadError,
    AdapterLoadSettings,
    load_registered_adapter,
    release_loaded_adapters,
)
from infrahub_sync.adapter_files.worker_download import DownloadError
from infrahub_sync.configuration import SyncConfiguration, parse_stored_sync_configuration
from infrahub_sync.product_store import ProductProjection, ProductRun
from infrahub_sync.product_store.adapter_sources_stored import StoredSource, pack_source
from infrahub_sync.product_store.pending_installs import PendingInstall
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore
from tests.adapter_files.archives import adapter_members, zip_bytes
from tests.configuration.validation_configurations import configuration_data, name_source_adapter
from tests.declaration_sources import PROJECT_ADAPTER_NAMES
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    SAMPLE_SOURCE,
    T0,
    install_adapter_file,
    new_sample_version,
    recover_sample_directory,
    sample_configuration_data,
    sample_stored_source,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sync.product_store import AdapterVersion, ConfigurationVersion

RUN_ID = "run-load-001"
SAMPLE_MODULE = "infrahub_sync_sample"


LOADED_LINE = "adapter loaded for the run"
NOT_LOADED_LINE = "adapter not loaded for the run"


class Site:
    """One product store, a scratch directory, and the recovery of the directory of a version."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.projection = ProductProjection(
            SQLiteRunStore(root / "records.sqlite3"), FileArtifactStore(root / "objects")
        )
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        # The checksum of each version whose directory a run recovered, in order.
        self.recovered: list[str] = []
        self.settings = AdapterLoadSettings(install=self.recover)

    def recover(self, version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        """Install the directory of a version from its stored source, as a worker does, and record it."""
        self.recovered.append(version.sha256)
        return recover_sample_directory(version, stored, work)

    def run(self, run_id: str = RUN_ID) -> str:
        """Create an unfinished run, which the row of `run_adapter_uses` refers to."""
        self.projection.create_run(
            ProductRun(
                run_id=run_id,
                operation="plan",
                configuration_reference="sha256:configuration",
                actor=ADMIN,
                started_at=datetime(2026, 11, 25, 9, 0, tzinfo=UTC),
                phase="submitted",
            )
        )
        return run_id

    def configuration(self, **changes: Any) -> ConfigurationVersion:  # noqa: ANN401
        """Register a configuration whose source names the test adapter."""
        return self.projection.create_configuration(_configuration(**changes), registered_by=ADMIN)

    def load(self, version: ConfigurationVersion, *, run_id: str = RUN_ID, **changes: Any) -> Any:  # noqa: ANN401
        """Call the loading step for one configuration version."""
        arguments: dict[str, Any] = {
            "run_id": run_id,
            "config_id": version.config_id,
            "registry_version": version.registry_version,
            "sync_configuration": parse_stored_sync_configuration(version.declared_content).sync_configuration,
            "scratch": self.scratch,
            "settings": self.settings,
        }
        arguments.update(changes)
        return load_registered_adapter(self.projection, **arguments)


def _installed(projection: ProductProjection, content: bytes | Path) -> AdapterVersion:
    """Install the version of an adapter file from Git, which makes it the active version, and return its row."""
    action = install_adapter_file(projection, content)
    assert action.version is not None
    return action.version


def _configuration(name: str = "sample-prod", **changes: Any) -> SyncConfiguration:  # noqa: ANN401
    return SyncConfiguration.model_validate(sample_configuration_data(name, **changes))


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


# --- A run loads the directory of its version ---------------------------------------------------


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


def test_releasing_removes_the_path_entry_and_the_modules_and_keeps_the_directory(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    """The directory of an installed version outlives the stage, for a later run (T222)."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    site.run()
    before = list(sys.path)
    loaded = site.load(site.configuration())

    release_loaded_adapters()

    assert sys.path == before
    assert loaded.directory.is_dir()
    assert not [name for name in sys.modules if name.split(".")[0] == SAMPLE_MODULE]


def test_a_stage_that_leases_the_directory_of_a_removed_version_finishes_and_the_directory_goes_later(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    """Decision of 2026-12-08: a removal by an administrator does not reach a stage that holds its lease.

    The worker removes the directory of an inactive version only once no stage leases it, as for any
    inactive version (FR-030c).
    """
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.settings = replace(site.settings, unpack_directory=site.root / "exec" / "adapters")
    loaded = site.load(version)
    _installed(site.projection, sample_adapter_files["1.1.0"])
    assert site.projection.remove_adapter_version(SAMPLE, "1.0.0", actor=ADMIN).outcome == "removed"
    assert site.projection.read_stored_source(SAMPLE, "1.0.0") is None

    loading.remove_inactive_versions(site.settings, {(SAMPLE, "1.1.0")})

    # The stage keeps its directory and its classes, and a later call of the stage returns them.
    assert loaded.directory.is_dir()
    assert Path(sys.modules[loaded.adapter_class.__module__].__file__ or "").is_file()
    assert site.load(version) is loaded
    release_loaded_adapters()
    loading.remove_inactive_versions(site.settings, {(SAMPLE, "1.1.0")})
    assert not loaded.directory.exists()


def test_the_directory_is_kept_below_the_directory_that_the_setting_names_and_reused(
    site: Site, sample_adapter_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    """The directory outlives the stage, the import writes no byte code into it, a later run reuses it."""
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.settings = replace(site.settings, unpack_directory=site.root / "exec" / "adapters")
    caplog.set_level(logging.INFO, logger=loading.__name__)

    loaded = site.load(version)

    # T229: `<name>/<version>/<sha256 of the stored source>`, below the directory of installed versions.
    assert loaded.directory == site.root / "exec" / "adapters" / "installed" / SAMPLE / "1.0.0" / row.sha256
    assert list(site.scratch.iterdir()) == []
    release_loaded_adapters()
    assert loaded.directory.is_dir()
    assert not list(loaded.directory.rglob("__pycache__"))
    site.run("run-load-002")
    again = site.load(version, run_id="run-load-002")
    assert again.directory == loaded.directory
    assert again.adapter_class.__name__ == "SampleAdapter"
    (_, first), (_, second) = _timing_lines(caplog)
    # FR-030b: the install is a step of the run that installed the version, and the line says whether it was ready.
    assert _steps(first) == {"check", "install", "verify", "record", "import"}
    assert _steps(second) == {"check", "verify", "record", "import"}
    assert (first["ready"], second["ready"]) == ("False", "True")
    assert site.recovered == [row.sha256]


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


def test_a_version_that_is_not_a_git_install_fails_with_no_cause_code(site: Site) -> None:
    """T222: the file path is removed, so a version that an earlier build recorded from a file cannot load."""
    site.projection.install_adapter_version(
        new_sample_version("1.0.0"),
        stored_source=sample_stored_source("1.0.0"),
        actor=ADMIN,
        reason="an earlier build",
        source=SAMPLE_SOURCE,
        now=T0,
    )
    version = site.configuration()
    site.run()
    before = list(sys.path)

    with pytest.raises(loading.AdapterLoadStepError) as failed:
        site.load(version)

    assert not isinstance(failed.value, AdapterLoadError)
    assert (failed.value.adapter_name, failed.value.error_type) == (SAMPLE, "AdapterDirectoryUnavailableError")
    assert site.recovered == []
    _nothing_was_loaded(site, before)


def test_a_worker_with_no_recovery_fails_with_no_cause_code(site: Site, sample_adapter_files: dict[str, Path]) -> None:
    """`adapter-file-unavailable` is removed (T222): a process that cannot recover a directory fails (FR-030f)."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    site.settings = replace(site.settings, install=None)

    with pytest.raises(loading.AdapterLoadStepError) as failed:
        site.load(version)

    assert failed.value.error_type == "AdapterDirectoryUnavailableError"


def test_a_directory_that_differs_from_its_manifest_while_another_stage_leases_it_is_refused(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    """T230: a directory that differs is installed again only when no other stage leases it."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    first = site.load(version)
    # The first stage still leases the directory; adapter code changes a file of it.
    for current, _directories, _files in os.walk(first.directory):
        Path(current).chmod(0o700)
    (first.directory / "an-added-file.txt").write_text("not in the install", encoding="utf-8")
    site.run("run-load-002")

    refused = _refusal(site, version, run_id="run-load-002")

    assert (refused.code, refused.adapter_name, refused.adapter_version) == (
        "adapter-checksum-mismatch",
        SAMPLE,
        "1.0.0",
    )
    assert len(site.recovered) == 1


def test_a_directory_that_differs_from_its_manifest_and_that_no_stage_leases_is_installed_again(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    first = site.load(version)
    release_loaded_adapters()
    for current, _directories, _files in os.walk(first.directory):
        Path(current).chmod(0o700)
    (first.directory / "an-added-file.txt").write_text("not in the install", encoding="utf-8")
    site.run("run-load-002")

    again = site.load(version, run_id="run-load-002")

    assert not (again.directory / "an-added-file.txt").exists()
    assert site.recovered == [row.sha256, row.sha256]


def test_a_stored_source_that_differs_from_the_version_is_refused_before_the_install(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker checks the SHA-256 of the stored source against the version row (T240, T241)."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    other = pack_source({"another-file.txt": b"not the source of the version\n"})
    monkeypatch.setattr(site.projection, "read_stored_source", lambda *_arguments: other)
    before = list(sys.path)

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_version) == ("adapter-checksum-mismatch", "1.0.0")
    assert site.recovered == []
    _nothing_was_loaded(site, before)


def test_a_version_whose_stored_source_was_removed_is_refused_with_adapter_version_removed(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-096, T230: the expiry task removed the stored source between the read of the version and its install."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    monkeypatch.setattr(site.projection, "read_stored_source", lambda *_arguments: None)

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_version) == ("adapter-version-removed", "1.0.0")
    assert site.recovered == []


@pytest.mark.parametrize(
    "code", ["adapter-package-index-unavailable", "adapter-library-hash-mismatch", "adapter-library-no-wheel"]
)
def test_a_failed_install_by_the_run_is_refused_with_the_code_of_the_download_step(
    site: Site, sample_adapter_files: dict[str, Path], code: str
) -> None:
    """T230: a failed install by a run reuses the codes of `worker_download.py`, and publishes nothing."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()

    def failing(*_arguments: object) -> Path:
        raise DownloadError(code, "the install of the libraries failed")  # ty: ignore[invalid-argument-type]

    site.settings = replace(site.settings, install=failing)

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_version) == (code, "1.0.0")
    assert not list(site.scratch.rglob("*.manifest.json"))


def test_the_installed_directory_states_the_tags_and_a_directory_of_another_target_does_not_load(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    """The install writes the `python_tag` and the `platform` of the worker into the directory only (T241)."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()

    def other_target(row: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        directory = recover_sample_directory(row, stored, work)
        declaration = json.loads((directory / "infrahub-sync-adapter.json").read_bytes())
        declaration.update(python_tag="cp39", platform="linux_s390x")
        (directory / "infrahub-sync-adapter.json").write_text(json.dumps(declaration), encoding="utf-8")
        return directory

    site.settings = replace(site.settings, install=other_target)

    with pytest.raises(loading.AdapterLoadStepError) as failed:
        site.load(version)

    assert failed.value.error_type == "AdapterPlatformError"


def test_the_causes_of_the_adapter_file_are_removed() -> None:
    """T222: these causes described the adapter file, its object, its cache and its unpacked copy."""
    from typing import get_args

    causes = set(get_args(loading.AdapterLoadCause))

    for removed in (
        "adapter-platform-mismatch",
        "adapter-file-unavailable",
        "adapter-file-too-large",
        "adapter-file-unreadable",
        "adapter-entry-outside-file",
    ):
        assert removed not in causes, removed
    assert {"adapter-checksum-mismatch", "adapter-unpack-dir-noexec", "adapter-unpack-dir-error"} <= causes


# --- The Infrahub adapter, which is part of Sync -------------------------------------------------


def test_a_source_that_names_infrahub_loads_nothing(site: Site) -> None:
    data = configuration_data("infrahub-copy")
    data["configuration"]["source"] = {"name": "infrahub", "settings": data["configuration"]["destination"]["settings"]}
    version = site.projection.create_configuration(SyncConfiguration.model_validate(data), registered_by=ADMIN)
    site.run()

    assert site.load(version) is None
    assert site.projection.read_run_adapter_use(RUN_ID) is None


def test_a_source_that_names_genericrestapi_needs_an_installed_version(site: Site) -> None:
    """The generic REST API adapter left the Sync package (T282): a run of it loads its installed version.

    With no installed version, the loading step refuses the run with `adapter-not-installed`, as for
    every other source adapter.
    """
    data = configuration_data("generic-rest")
    data["configuration"]["source"] = {
        "name": "genericrestapi",
        "settings": {"url": "https://rest.example", "api_endpoint": "/api"},
    }
    version = site.projection.create_configuration(SyncConfiguration.model_validate(data), registered_by=ADMIN)
    site.run()

    refused = _refusal(site, version)

    assert refused.code == "adapter-not-installed"
    assert refused.adapter_name == "genericrestapi"


# --- One refusal for each cause -----------------------------------------------------------------


def _nothing_was_loaded(site: Site, before: list[str]) -> None:
    assert sys.path == before
    assert not [name for name in sys.modules if name.split(".")[0] == SAMPLE_MODULE]
    assert site.projection.read_run_adapter_use(RUN_ID) is None


def test_a_stored_configuration_that_sets_source_adapter_is_refused(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    data = sample_configuration_data()
    data["configuration"]["source"]["adapter"] = "infrahub_sync_sample.adapter:SampleAdapter"
    before = list(sys.path)

    refused = _refusal(site, version, sync_configuration=SyncConfiguration.model_validate(data))

    assert (refused.code, refused.adapter_name, refused.adapter_version) == (
        "adapter-override-not-supported",
        SAMPLE,
        None,
    )
    _nothing_was_loaded(site, before)


def test_source_adapter_is_refused_also_when_the_source_names_infrahub(site: Site) -> None:
    """The Infrahub adapter loads no file, and the override is refused before that check (FR-024a)."""
    data = configuration_data("infrahub-copy")
    data["configuration"]["source"] = {"name": "infrahub", "settings": data["configuration"]["destination"]["settings"]}
    version = site.projection.create_configuration(SyncConfiguration.model_validate(data), registered_by=ADMIN)
    site.run()
    data["configuration"]["source"]["adapter"] = "acme_adapter.adapter:AcmeAdapter"

    refused = _refusal(site, version, sync_configuration=SyncConfiguration.model_validate(data))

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
    data = name_source_adapter(configuration_data(f"{name}-prod"), name)
    version = site.projection.create_configuration(SyncConfiguration.model_validate(data), registered_by=ADMIN)
    site.run()
    before = list(sys.path)

    assert site.projection.read_active_version(name) is None
    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_name, refused.adapter_version) == ("adapter-not-installed", name, None)
    stored = site.projection.lookup_configuration_version(version.config_id, 1).value
    assert stored is not None
    assert stored.validated_with == ()
    _nothing_was_loaded(site, before)


def test_a_run_refused_while_an_install_of_its_adapter_is_pending_carries_the_cause(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    """T267, T273: the cause code stays `adapter-not-installed`; the pending install adds its cause (FR-097)."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    name = PROJECT_ADAPTER_NAMES[0]
    site.projection.record_pending_install(
        PendingInstall(
            adapter_name=name,
            kind="install",
            adapter_version="1.2.0",
            tag=f"{name}/v1.2.0",
            git_commit="c" * 40,
            cause="adapter-git-unavailable",
            recorded_at=datetime(2026, 12, 7, 12, 0, tzinfo=UTC),
        )
    )
    data = name_source_adapter(configuration_data(f"{name}-prod"), name)
    version = site.projection.create_configuration(SyncConfiguration.model_validate(data), registered_by=ADMIN)
    site.run()

    refused = _refusal(site, version)

    assert (refused.code, refused.adapter_name, refused.pending_cause) == (
        "adapter-not-installed",
        name,
        "adapter-git-unavailable",
    )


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


def test_a_processor_type_that_no_version_is_made_for_fails_with_no_cause_code(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """T222: `adapter-platform-mismatch` is removed with the adapter file; the check stays (FR-030f)."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    monkeypatch.setattr(loading.host_platform, "machine", lambda: "riscv64")
    before = list(sys.path)

    with pytest.raises(loading.AdapterLoadStepError) as failed:
        site.load(version)

    assert not isinstance(failed.value, AdapterLoadError)
    assert (failed.value.adapter_name, failed.value.error_type) == (SAMPLE, "AdapterPlatformError")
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
    # The stored declaration states the target since the version row holds neither (T233).
    version = types.SimpleNamespace(declaration={"python_tag": python_tag, "platform": platform})

    assert loading._fits_this_process(version, machine) is fits  # ty: ignore[invalid-argument-type]


def test_a_configuration_version_with_no_validation_row_is_validated_and_recorded_when_it_passes(
    site: Site, sample_adapter_files: dict[str, Path]
) -> None:
    for number in ("1.0.0", "1.1.0"):
        _installed(site.projection, sample_adapter_files[number])
    first = site.configuration()
    # An install of the earlier version again, which validates the latest version of each configuration.
    site.projection.add_configuration_version(first.config_id, _configuration("sample-renamed"), registered_by=ADMIN)
    _installed(site.projection, sample_adapter_files["1.0.0"])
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
        first.config_id, _configuration("sample-renamed"), registered_by=ADMIN
    )
    site.run("run-load-002")
    loaded = site.load(second, run_id="run-load-002")
    assert (loaded.name, loaded.version) == (SAMPLE, "1.1.0")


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


def test_each_run_logs_one_line_with_the_time_of_each_step(
    site: Site, sample_adapter_files: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    """FR-030b: the loading time of a run is read from the log of its worker (quickstart scenario 6)."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    caplog.set_level(logging.INFO, logger=loading.__name__)
    site.load(version)
    release_loaded_adapters()
    site.run("run-load-002")
    site.load(version, run_id="run-load-002")

    (first_event, first), (second_event, second) = _timing_lines(caplog)

    assert (first_event, second_event) == (LOADED_LINE, LOADED_LINE)
    assert (first["run_id"], second["run_id"]) == (RUN_ID, "run-load-002")
    # FR-030b: the install, when the run installed the version itself, the check of the digest and the import.
    assert _steps(first) == {"check", "install", "verify", "record", "import"}
    assert _steps(second) == {"check", "verify", "record", "import"}
    assert (first["ready"], second["ready"]) == ("False", "True")
    assert "file_source" not in first
    assert "size_bytes" not in first
    assert (second["adapter"], second["adapter_version"]) == ("sample", "1.0.0")
    times = {key: float(value) for key, value in second.items() if key.endswith("_seconds")}
    assert all(value >= 0 for value in times.values())
    assert times["load_seconds"] >= max(value for key, value in times.items() if key != "load_seconds")


def test_a_run_refused_before_its_directory_is_used_logs_its_cause_and_no_step(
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
    assert _steps(pairs) == {"check", "install", "verify", "record"}
    assert adapter_text not in caplog.text


def test_compiled_code_on_a_mount_that_does_not_allow_loading_it_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    compiled = types.SimpleNamespace(
        adapter_name=SAMPLE, adapter_version="2.0.0", declaration={"platform": "linux_x86_64"}
    )
    pure = types.SimpleNamespace(adapter_name=SAMPLE, adapter_version="2.0.0", declaration={"platform": "any"})
    monkeypatch.setattr(loading.os, "ST_NOEXEC", 8, raising=False)
    monkeypatch.setattr(loading.os, "statvfs", lambda _path: types.SimpleNamespace(f_flag=8 | 2))

    with pytest.raises(AdapterLoadError) as refused:
        loading._require_loadable_mount(tmp_path, compiled)  # ty: ignore[invalid-argument-type]
    loading._require_loadable_mount(tmp_path, pure)  # ty: ignore[invalid-argument-type]

    assert (refused.value.code, refused.value.adapter_version) == ("adapter-unpack-dir-noexec", "2.0.0")
    monkeypatch.setattr(loading.os, "statvfs", lambda _path: types.SimpleNamespace(f_flag=2))
    loading._require_loadable_mount(tmp_path, compiled)  # ty: ignore[invalid-argument-type]


def test_the_refusal_for_a_noexec_mount_names_the_setting_to_change() -> None:
    refused = AdapterLoadError("adapter-unpack-dir-noexec", adapter_name="msgraphsync", adapter_version="1.0.0")
    other = AdapterLoadError("adapter-checksum-mismatch", adapter_name="msgraphsync", adapter_version="1.0.0")

    assert loading.ADAPTER_UNPACK_DIR_SETTING == "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR"
    assert "INFRAHUB_SYNC_ADAPTER_UNPACK_DIR" in str(refused)
    assert str(refused).startswith(
        "the adapter msgraphsync 1.0.0 cannot be loaded for the run: adapter-unpack-dir-noexec"
    )
    assert str(other) == "the adapter msgraphsync 1.0.0 cannot be loaded for the run: adapter-checksum-mismatch"


def test_a_module_that_was_not_loaded_from_the_directory_fails_with_no_cause_code(
    site: Site, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A module with the name of the entry is loaded already, from another place.

    T222: `adapter-entry-outside-file` is removed with the adapter file. The check stays, and it is
    not `adapter-load-failed`: the loading step fails with no cause code (FR-030f).
    """
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()
    elsewhere = site.root / "elsewhere" / SAMPLE_MODULE
    elsewhere.mkdir(parents=True)
    (elsewhere / "__init__.py").write_text("", encoding="utf-8")
    (elsewhere / "adapter.py").write_text("class SampleAdapter: ...\n\n\nclass SampleModel: ...\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(elsewhere.parent))

    with pytest.raises(loading.AdapterLoadStepError) as failed:
        site.load(version)

    assert not isinstance(failed.value, AdapterLoadError)
    assert failed.value.error_type == "AdapterEntryOutsideDirectoryError"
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


# --- The cause codes of decision 3 (FR-030d to FR-030f) -----------------------------------------

_MARKER = "loading-marker-db.internal-10.0.0.7"


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EACCES, errno.EROFS, errno.EIO])
def test_a_disk_error_of_the_unpack_directory_is_refused_with_its_class_and_no_text(
    site: Site,
    sample_adapter_files: dict[str, Path],
    caplog: pytest.LogCaptureFixture,
    number: int,
) -> None:
    """FR-030d: a full disk, for example, is a condition of the deployment: ``adapter-unpack-dir-error``."""
    _installed(site.projection, sample_adapter_files["1.0.0"])
    version = site.configuration()
    site.run()

    def refuse(*_arguments: object) -> Path:
        raise OSError(number, os.strerror(number), f"/scratch/{_MARKER}/files/module.py")

    site.settings = replace(site.settings, install=refuse)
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

    def fail(*_arguments: object, **_named: object) -> object:
        message = f"connection to {_MARKER} refused"
        raise _DatabaseError(message)

    monkeypatch.setattr(site.projection, "read_adapter_install_source", fail)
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


# --- Two runs at the same time, with two versions (FR-028) --------------------------------------

_PROCESS = """
import json, sys, time
from pathlib import Path

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, unpack
from infrahub_sync.adapter_files.loading import AdapterLoadSettings, load_registered_adapter
from infrahub_sync.configuration import parse_stored_sync_configuration
from infrahub_sync.product_store import ProductProjection
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore

root, run_id, config_id, ready, go = sys.argv[1:6]
root = Path(root)
projection = ProductProjection(SQLiteRunStore(root / "records.sqlite3"), FileArtifactStore(root / "objects"))
version = projection.lookup_configuration_version(config_id, 1).value
sync_configuration = parse_stored_sync_configuration(version.declared_content).sync_configuration
scratch = root / ("scratch-" + run_id)
scratch.mkdir()


def recover(version, _stored, work):
    directory = work / "runtime"
    unpack((root / "staged" / (version.sha256 + ".zip")).read_bytes(), directory, DEFAULT_ARCHIVE_LIMITS)
    return directory


started = time.perf_counter()
loaded = load_registered_adapter(
    projection, run_id=run_id, config_id=config_id, registry_version=1, sync_configuration=sync_configuration, scratch=scratch,
    settings=AdapterLoadSettings(install=recover),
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
    staged = site.root / "staged"
    staged.mkdir()
    row = _installed(site.projection, sample_adapter_files["1.0.0"])
    (staged / f"{row.sha256}.zip").write_bytes(sample_adapter_files["1.0.0"].read_bytes())
    old = site.configuration(name="sample-old")
    new = site.configuration(name="sample-new")
    go = site.root / "go"
    processes = []
    for run_id, version, install in (("run-old", old, None), ("run-new", new, "1.1.0")):
        if install is not None:
            row = _installed(site.projection, sample_adapter_files[install])
            (staged / f"{row.sha256}.zip").write_bytes(sample_adapter_files[install].read_bytes())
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


# --- Nothing comes from Prefect (FR-029) --------------------------------------------------------


def test_the_loading_step_imports_no_prefect_and_no_service_module() -> None:
    """The step reads the product store only; the worker admission is not involved."""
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
