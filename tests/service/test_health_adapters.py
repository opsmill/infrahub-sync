"""The health check ``adapters`` and its log lines at start (spec 031, T144; FR-034, FR-034a, SC-015).

The check reports the active versions that cannot run under this Sync release, the newer
maintained versions that a start added, and the configurations that are not valid with the active
version of their adapter. It is degraded for the first and the third. A configuration whose adapter
has no active version is not reported: the report of FR-033 is removed (T138). It reads the product
database only, and it does not change the status of the report. Without sign-in, the route shows
only the status and the counts (decision 5).

The product store is the product's own. The provided libraries of "another Sync release" are the
packaged list with one value changed.
"""

from __future__ import annotations

import asyncio
import dataclasses
import threading
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.client.models import AdapterNewerVersionHealthResource, AdaptersHealthResource, HealthResource
from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.product_store import ProductProjection, local_product_projection
from infrahub_sync.product_store.adapter_health import AdapterHealthSummary
from infrahub_sync.product_store.store import SQLiteRunStore
from infrahub_sync.service import serve
from infrahub_sync.service.adapter_health import adapters_health, log_adapters_at_start
from infrahub_sync.service.app import create_app
from infrahub_sync.service.health import DEPENDENCY_NAMES, DependencyCheck, HealthChecker, adapters_check
from infrahub_sync.service.service import RunService
from infrahub_sync.service.settings import ADMIN_ACCOUNT_PASSWORD_ENV
from tests.configuration.validation_packages import name_source_adapter, package_data
from tests.declaration_sources import PROJECT_ADAPTER_NAMES
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    install_adapter_file,
    install_sample,
    install_samples,
    libraries_requiring,
    new_sample_version,
    register_sample,
    sample_content,
    sample_package_data,
)
from tests.product_store.test_configuration_adapters import _sample_as_packaged
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile
from tests.service.accounts import seed_accounts
from tests.service.health_fixtures import _pool, _up

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from infrahub_sync.adapter_files.libraries import ProvidedLibraries

NOW = datetime(2026, 11, 26, 10, 0, tzinfo=timezone.utc)
PROVIDED = packaged_provided_libraries()
MACHINE = "x86_64"
HTTPX = next(library for library in PROVIDED.libraries if library.name == "httpx")
OK = AdaptersHealthResource(
    status="ok",
    versions_that_cannot_run=0,
    newer_maintained_versions=0,
    configurations_not_valid=0,
    versions=[],
    newer_versions=[],
)
UNKNOWN = AdaptersHealthResource(status="unknown", versions=[], newer_versions=[])
CANNOT_RUN_LINE = "active adapter version cannot run under this Sync release"
NEWER_LINE = "a newer maintained adapter version is available"
NOT_VALID_LINE = "configurations are not valid with the active version of their adapter"


def _another_sync_release(sync_version: str = "99.0.0") -> ProvidedLibraries:
    """Return the provided libraries of a Sync release that no version of the test adapter supports."""
    return dataclasses.replace(PROVIDED, sync_version=sync_version)


def _another_httpx() -> ProvidedLibraries:
    """Return the provided libraries of a Sync release that provides another version of httpx."""
    libraries = tuple(
        dataclasses.replace(library, version="99.0.0") if library.name == "httpx" else library
        for library in PROVIDED.libraries
    )
    return dataclasses.replace(PROVIDED, libraries=libraries)


@pytest.fixture(name="store", params=_PROFILES_WITH_POSTGRESQL)
def _store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    """Each case runs on the three profiles of the store tests, so both dialects run the read of the check."""
    yield from _projection_profile(request.param, tmp_path, "the adapters health check's PostgreSQL parameter")


def _configuration(store: ProductProjection, name: str = "sample-prod") -> str:
    package = ConfigurationPackage.model_validate(sample_package_data(name))
    return store.create_configuration(package, registered_by=ADMIN).config_id


def _before_its_adapter_had_a_version(store: ProductProjection, name: str = "sample-before") -> str:
    """Store a configuration while the test adapter has no active version, with no validation."""
    package = ConfigurationPackage.model_validate(sample_package_data(name))
    return store.create_configuration(package, declarations=_sample_as_packaged()).config_id


def _configuration_of_another_adapter(store: ProductProjection) -> str:
    """Register a configuration whose source names NetBox, which has no active version here."""
    data = name_source_adapter(package_data("netbox-prod"), "netbox")
    return store.create_configuration(ConfigurationPackage.model_validate(data), registered_by=ADMIN).config_id


def _health(
    store: ProductProjection, provided: ProvidedLibraries = PROVIDED, machine: str = MACHINE
) -> AdaptersHealthResource:
    return adapters_health(store, provided=provided, machine=machine)


def _versions(health: AdaptersHealthResource) -> list[tuple[str, str, list[str], int]]:
    return [(item.name, item.version, item.causes, item.configurations) for item in health.versions or ()]


def _counts(health: AdaptersHealthResource) -> tuple[str, int | None, int | None, int | None]:
    return (
        health.status,
        health.versions_that_cannot_run,
        health.newer_maintained_versions,
        health.configurations_not_valid,
    )


def _summary(store: ProductProjection) -> list[tuple[str, str, int, list[str]]]:
    return [
        (
            item.active.adapter_name,
            item.active.adapter_version,
            item.configurations,
            sorted(item.not_valid_configurations),
        )
        for item in store.adapter_health_summary().adapters
    ]


def _add_image_version(store: ProductProjection, version: str, *, as_version: str | None = None) -> None:
    """Record a kept version of the test adapter as a start adds it, with the origin ``image``."""
    new = new_sample_version(version, as_version=as_version).model_copy(update={"origin": "image"})
    store.put_adapter_file(SAMPLE, new.adapter_version, sample_content(new.declaration))
    store.register_adapter_version(new, actor="sync:bootstrap", now=NOW)


# --- What the check reads from the product store ---------------------------------------------------


def test_the_summary_counts_the_configurations_of_the_active_version_of_each_adapter(
    store: ProductProjection,
) -> None:
    install_samples(store, "1.0.0")
    _configuration(store, "sample-prod")
    _configuration(store, "sample-lab")
    install_samples(store, "1.1.0")
    _configuration(store, "sample-dev")

    # Every run loads the active version: the three configurations count for 1.1.0.
    assert _summary(store) == [(SAMPLE, "1.1.0", 3, [])]


def test_the_summary_of_an_empty_store_is_empty(store: ProductProjection) -> None:
    assert store.adapter_health_summary() == AdapterHealthSummary()


def test_the_summary_holds_an_active_version_that_no_configuration_names(store: ProductProjection) -> None:
    install_samples(store, "1.0.0")

    assert _summary(store) == [(SAMPLE, "1.0.0", 0, [])]


def _infrahub_source_package(name: str) -> ConfigurationPackage:
    """A package whose source names the Infrahub adapter, which is part of Sync and never has an adapter version."""
    data = package_data(name)
    data["configuration"]["source"] = {"name": "infrahub", "settings": data["configuration"]["destination"]["settings"]}
    return ConfigurationPackage.model_validate(data)


def test_the_summary_counts_a_configuration_only_once_its_adapter_has_an_active_version(
    store: ProductProjection,
) -> None:
    """A configuration whose adapter has no active version, or whose source is Infrahub, is not counted (T138)."""
    _before_its_adapter_had_a_version(store, "sample-before")
    _before_its_adapter_had_a_version(store, "sample-before-2")
    store.create_configuration(_infrahub_source_package("infrahub-copy"))

    assert store.read_active_version(SAMPLE) is None
    assert store.adapter_health_summary() == AdapterHealthSummary()

    # A registered version that is not active does not count.
    register_sample(store, "1.0.0")
    assert store.adapter_health_summary() == AdapterHealthSummary()

    install_sample(store, "1.1.0")

    assert _summary(store) == [(SAMPLE, "1.1.0", 2, [])]


@pytest.mark.parametrize("name", PROJECT_ADAPTER_NAMES)
def test_the_summary_does_not_count_a_configuration_whose_adapter_has_no_version(
    store: ProductProjection, name: str
) -> None:
    """Every maintained source adapter left the Sync package; with no active version, nothing is counted (T138)."""
    data = name_source_adapter(package_data(f"{name}-prod"), name)
    store.create_configuration(ConfigurationPackage.model_validate(data))

    assert store.read_active_version(name) is None
    assert store.adapter_health_summary() == AdapterHealthSummary()


# --- The check --------------------------------------------------------------------------------------


def test_the_check_is_ok_when_every_adapter_version_in_use_fits(store: ProductProjection) -> None:
    assert _health(store) == OK
    install_samples(store)
    _configuration(store)

    assert _health(store) == OK


def test_an_adapter_version_in_use_that_does_not_support_this_sync_version_degrades_the_check(
    store: ProductProjection,
) -> None:
    install_samples(store, "1.0.0")
    _configuration(store, "sample-prod")
    _configuration(store, "sample-lab")

    health = _health(store, _another_sync_release())

    assert health.status == "degraded"
    assert _versions(health) == [(SAMPLE, "1.0.0", ["adapter-sync-version-unsupported"], 2)]


def test_an_adapter_version_in_use_whose_library_this_release_no_longer_provides_degrades_the_check(
    store: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    libraries = libraries_requiring(f"httpx=={HTTPX.version}")
    install_adapter_file(store, sample_adapter_files["1.0.0"], libraries=libraries)
    _configuration(store)
    assert _health(store) == OK

    health = _health(store, _another_httpx())

    assert health.status == "degraded"
    assert _versions(health) == [(SAMPLE, "1.0.0", ["adapter-library-version"], 1)]


def test_an_adapter_version_with_both_causes_reports_both(
    store: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    libraries = libraries_requiring(f"httpx=={HTTPX.version}", "a-library-that-nothing-provides>=1")
    install_adapter_file(store, sample_adapter_files["1.0.0"], libraries=libraries)
    _configuration(store)
    provided = dataclasses.replace(_another_httpx(), sync_version="99.0.0")

    health = _health(store, provided)

    assert _versions(health) == [
        (SAMPLE, "1.0.0", ["adapter-sync-version-unsupported", "adapter-library-version", "adapter-library-missing"], 1)
    ]


def test_a_version_that_is_not_active_is_not_reported(store: ProductProjection) -> None:
    install_samples(store, "1.0.0")
    _configuration(store)
    register_sample(store, "1.1.0", sync_versions=">=99")

    assert _health(store) == OK


def test_a_configuration_whose_adapter_has_no_active_version_does_not_degrade_the_check(
    store: ProductProjection,
) -> None:
    """The report of FR-033, configurations with no adapter version, is removed (T138)."""
    _before_its_adapter_had_a_version(store)

    assert _health(store) == OK

    install_samples(store)

    assert _health(store) == OK


def test_the_libraries_are_not_checked_on_a_processor_type_that_the_image_is_not_published_for(
    store: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    libraries = libraries_requiring(f"httpx=={HTTPX.version}")
    install_adapter_file(store, sample_adapter_files["1.0.0"], libraries=libraries)
    _configuration(store)

    assert _health(store, _another_httpx(), machine="riscv64") == OK
    assert _versions(_health(store, _another_sync_release(), machine="riscv64")) == [
        (SAMPLE, "1.0.0", ["adapter-sync-version-unsupported"], 1)
    ]


def test_a_newer_maintained_version_is_counted_and_named_and_does_not_degrade_the_check(
    store: ProductProjection,
) -> None:
    """Decision E: a kept version that a start added and that is newer than the active version."""
    install_samples(store, "1.0.0")
    _add_image_version(store, "1.1.0")
    _add_image_version(store, "1.0.0", as_version="0.9.0")

    health = _health(store)

    assert _counts(health) == ("ok", 0, 1, 0)
    assert health.newer_versions == [AdapterNewerVersionHealthResource(name=SAMPLE, active="1.0.0", available="1.1.0")]


def test_a_newer_version_that_an_administrator_installed_is_not_a_maintained_version(
    store: ProductProjection,
) -> None:
    install_samples(store, "1.0.0")
    register_sample(store, "1.1.0")

    assert _counts(_health(store)) == ("ok", 0, 0, 0)


def test_the_configurations_that_are_not_valid_with_the_active_version_are_counted_and_degrade_the_check(
    store: ProductProjection,
) -> None:
    """FR-034: 1.1.0 does not allow `encoding`, so the install listed the configuration as not valid."""
    install_samples(store, "1.0.0")
    _configuration(store, "sample-valid")
    package = ConfigurationPackage.model_validate(sample_package_data("sample-encoding", encoding="utf-8"))
    config_id = store.create_configuration(package, registered_by=ADMIN).config_id
    install_sample(store, "1.1.0")

    health = _health(store)

    assert _counts(health) == ("degraded", 0, 0, 1)
    assert _summary(store) == [(SAMPLE, "1.1.0", 2, [config_id])]


def test_a_fixed_configuration_version_ends_the_count_of_its_configuration(store: ProductProjection) -> None:
    """The repair that the reference names: register a configuration version that the active version accepts."""
    install_samples(store, "1.0.0")
    package = ConfigurationPackage.model_validate(sample_package_data("sample-encoding", encoding="utf-8"))
    config_id = store.create_configuration(package, registered_by=ADMIN).config_id
    install_sample(store, "1.1.0")
    assert _counts(_health(store)) == ("degraded", 0, 0, 1)

    fixed = ConfigurationPackage.model_validate(sample_package_data("sample-encoding"))
    store.add_configuration_version(config_id, fixed, registered_by=ADMIN)

    assert _counts(_health(store)) == ("ok", 0, 0, 0)


def test_an_active_version_that_cannot_run_is_reported_also_with_no_configuration(store: ProductProjection) -> None:
    install_samples(store, "1.0.0")

    health = _health(store, _another_sync_release())

    assert _counts(health) == ("degraded", 1, 0, 0)
    assert _versions(health) == [(SAMPLE, "1.0.0", ["adapter-sync-version-unsupported"], 0)]


class _NoObjectStore:
    """An object store that fails the test at any call."""

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401
        pytest.fail(f"the health check called the object store: {name}")


def test_the_check_reads_no_object_and_loads_no_adapter_code(
    tmp_path: Path, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = local_product_projection(tmp_path.resolve())
    install_adapter_file(store, sample_adapter_files["1.0.0"])
    _configuration(store)
    database = tmp_path.resolve() / "product-records.sqlite3"
    without_objects = ProductProjection(SQLiteRunStore(database), cast("Any", _NoObjectStore()))
    monkeypatch.setattr(
        "infrahub_sync.adapter_files.loading.load_registered_adapter",
        lambda *_arguments, **_named: pytest.fail("the health check loaded an adapter"),
    )

    health = _health(without_objects, _another_sync_release())

    assert _versions(health) == [(SAMPLE, "1.0.0", ["adapter-sync-version-unsupported"], 1)]


# --- The report ------------------------------------------------------------------------------------


def _checker(
    reader: Callable[[], AdaptersHealthResource] | None, *, check_timeout: float = 3, max_report_age: float = 0
) -> HealthChecker:
    return HealthChecker(
        checks=[DependencyCheck(name, _up) for name in DEPENDENCY_NAMES],
        pool_reader=_pool,
        minimum=1,
        check_timeout=check_timeout,
        max_report_age=max_report_age,
        wall_clock=lambda: NOW,
        adapters_reader=None if reader is None else adapters_check(reader),
    )


async def test_a_report_without_the_check_has_no_adapters_section() -> None:
    report = await _checker(None).report()

    assert (report.status, report.adapters) == ("healthy", None)


async def test_a_degraded_check_is_in_the_report_and_does_not_change_its_status(store: ProductProjection) -> None:
    _before_its_adapter_had_a_version(store)
    install_samples(store, "1.0.0")
    _configuration(store)
    _configuration_of_another_adapter(store)

    report = await _checker(lambda: _health(store, _another_sync_release())).report()

    assert report.status == "healthy"
    assert report.adapters is not None
    assert report.adapters.model_dump() == {
        "status": "degraded",
        "versions_that_cannot_run": 1,
        "newer_maintained_versions": 0,
        "configurations_not_valid": 0,
        "versions": [
            {
                "name": SAMPLE,
                "version": "1.0.0",
                "causes": ["adapter-sync-version-unsupported"],
                "configurations": 2,
            }
        ],
        "newer_versions": [],
    }


async def test_a_read_that_fails_gives_an_unknown_check_and_logs_its_type_only() -> None:
    def read() -> AdaptersHealthResource:
        msg = "adapters-canary db.internal 10.0.0.7"
        raise RuntimeError(msg)

    with capture_logs() as logs:
        report = await _checker(read).report()

    assert report.status == "healthy"
    assert report.adapters == UNKNOWN
    assert logs == [
        {
            "event": "health check failed",
            "log_level": "warning",
            "component": "adapters",
            "category": "unknown_error",
            "error_type": "RuntimeError",
        }
    ]


async def test_a_read_past_the_limit_gives_an_unknown_check_and_no_second_read_starts() -> None:
    release = threading.Event()
    started: list[int] = []

    def read() -> AdaptersHealthResource:
        started.append(1)
        release.wait(timeout=30)
        return OK

    checker = _checker(read, check_timeout=0.05)
    try:
        first = await checker.report()
        second = await checker.report()
    finally:
        release.set()

    assert first.adapters is not None
    assert second.adapters is not None
    assert (first.adapters.status, second.adapters.status) == ("unknown", "unknown")
    # The read of the first round has not returned, so the second round started none.
    assert started == [1]
    for _ in range(100):
        report = await checker.report()
        if report.adapters == OK:
            break
        await asyncio.sleep(0.02)
    assert report.adapters == OK


@pytest.fixture(name="route")
def _route(tmp_path: Path) -> tuple[TestClient, ProductProjection, str, dict[str, str]]:
    """A Sync API whose active version cannot run, with one configuration and one account that signs in."""
    store = local_product_projection(tmp_path.resolve())
    install_samples(store, "1.0.0")
    _add_image_version(store, "1.1.0")
    config_id = _configuration(store)
    seeded = seed_accounts(store, {"owner": {"token": "health-adapters-owner-token-0001"}})
    service = RunService(store, cast("Any", object()), secrets=seeded.resolver.secret_values)
    checker = _checker(lambda: _health(store, _another_sync_release()), max_report_age=1)
    client = TestClient(create_app(service, seeded.resolver, health_checker=checker))
    return client, store, config_id, {"Authorization": "Bearer health-adapters-owner-token-0001"}


PUBLIC_CHECK = {
    "status": "degraded",
    "versions_that_cannot_run": 1,
    "newer_maintained_versions": 1,
    "configurations_not_valid": 0,
}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer an-unknown-token-0001"}, {"Authorization": "Bearer "}],
    ids=["no-value", "unknown-value", "empty-value"],
)
def test_without_sign_in_the_route_shows_only_the_status_and_the_counts(
    route: tuple[TestClient, ProductProjection, str, dict[str, str]], headers: dict[str, str]
) -> None:
    """Decision 5, SC-015: no adapter name, version or cause code; a value that is not accepted is not refused."""
    client, store, config_id, _ = route
    events = store.audit_events()

    response = client.get("/health", headers=headers)

    assert response.status_code == 200, response.text
    assert HealthResource.model_validate(response.json()).status == "healthy"
    assert response.json()["adapters"] == PUBLIC_CHECK
    for hidden in (SAMPLE, "1.0.0", "1.1.0", "adapter-sync-version-unsupported", config_id, "acct_"):
        assert hidden not in response.text
    # A monitoring tool polls the route: a value that is not accepted writes no refusal.
    assert store.audit_events() == events


def test_with_sign_in_the_route_adds_the_names_the_versions_and_the_cause_codes(
    route: tuple[TestClient, ProductProjection, str, dict[str, str]],
) -> None:
    client, _, config_id, headers = route

    response = client.get("/health", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["adapters"] == {
        **PUBLIC_CHECK,
        "versions": [
            {"name": SAMPLE, "version": "1.0.0", "causes": ["adapter-sync-version-unsupported"], "configurations": 1}
        ],
        "newer_versions": [{"name": SAMPLE, "active": "1.0.0", "available": "1.1.0"}],
    }
    # Even with sign-in, the check names no configuration (FR-034a).
    assert config_id not in response.text
    assert "sample-prod" not in response.text


def test_a_head_request_answers_the_status_of_the_report(
    route: tuple[TestClient, ProductProjection, str, dict[str, str]],
) -> None:
    client, _, _, headers = route

    assert client.head("/health", headers=headers).status_code == 200


def test_the_openapi_document_declares_the_check(tmp_path: Path) -> None:
    store = local_product_projection(tmp_path.resolve())
    resolver = seed_accounts(store, {"owner": {"token": "health-adapters-owner-token-0002"}}).resolver
    service = RunService(store, cast("Any", object()), secrets=resolver.secret_values)
    client = TestClient(create_app(service, resolver, health_checker=_checker(None)))

    schemas = client.get("/openapi.json").json()["components"]["schemas"]

    assert "adapters" in schemas["HealthResource"]["properties"]
    assert "adapters" not in schemas["HealthResource"]["required"]
    assert set(schemas["AdaptersHealthResource"]["properties"]) == {
        "status",
        "versions_that_cannot_run",
        "newer_maintained_versions",
        "configurations_not_valid",
        "versions",
        "newer_versions",
    }


_REPORTED = {"name": SAMPLE, "version": "1.0.0", "causes": ["adapter-sync-version-unsupported"], "configurations": 1}
_COUNTS = {"versions_that_cannot_run": 1, "newer_maintained_versions": 0, "configurations_not_valid": 0}
_NONE = {"versions_that_cannot_run": 0, "newer_maintained_versions": 0, "configurations_not_valid": 0}


@pytest.mark.parametrize(
    "document",
    [
        {"status": "ok", **_COUNTS},
        {"status": "degraded", **_NONE},
        {"status": "ok", **_NONE, "configurations_not_valid": 2},
        {"status": "degraded", **_COUNTS, "versions": [], "newer_versions": []},
        {"status": "degraded", **_COUNTS, "versions": [_REPORTED]},
        {"status": "unknown", "versions": [_REPORTED], "newer_versions": []},
        {"status": "unknown", **_NONE},
        {"status": "ok"},
    ],
)
def test_the_client_refuses_a_check_whose_status_does_not_match_what_it_reports(document: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="adapters check"):
        AdaptersHealthResource.model_validate(document)


@pytest.mark.parametrize(
    "document",
    [
        {"status": "degraded", **_COUNTS},
        {"status": "degraded", **_COUNTS, "versions": [_REPORTED], "newer_versions": []},
        {"status": "unknown", "versions_that_cannot_run": None},
        {"status": "unknown", "versions": [], "newer_versions": []},
    ],
)
def test_the_client_reads_the_check_with_and_without_sign_in(document: dict[str, Any]) -> None:
    assert AdaptersHealthResource.model_validate(document).status == document["status"]


# --- The log lines at start -------------------------------------------------------------------------


def test_a_start_writes_one_line_for_each_adapter_version(
    store: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    libraries = libraries_requiring(f"httpx=={HTTPX.version}")
    install_adapter_file(store, sample_adapter_files["1.0.0"], libraries=libraries)
    _configuration(store, "sample-prod")
    _configuration(store, "sample-lab")
    store.create_configuration(_infrahub_source_package("infrahub-copy"))
    provided = dataclasses.replace(_another_httpx(), sync_version="99.0.0")

    with capture_logs() as logs:
        log_adapters_at_start(store, provided=provided, machine=MACHINE)

    assert [(line["event"], line["log_level"]) for line in logs] == [(CANNOT_RUN_LINE, "warning")]
    (line,) = logs
    assert (line["adapter"], line["version"], line["causes"], line["configurations"], line["sync_version"]) == (
        SAMPLE,
        "1.0.0",
        ["adapter-sync-version-unsupported", "adapter-library-version"],
        2,
        "99.0.0",
    )
    assert "infrahub-sync adapters install" in line["next_action"]
    assert "infrahub-sync adapters activate" in line["next_action"]
    assert "adapters move" not in line["next_action"]


def test_a_start_writes_no_line_for_configurations_whose_adapter_has_no_active_version(
    store: ProductProjection,
) -> None:
    """The report of FR-033 is removed (T138): no line counts the configurations with no adapter version."""
    _before_its_adapter_had_a_version(store, "sample-before")
    _before_its_adapter_had_a_version(store, "sample-before-2")

    with capture_logs() as logs:
        log_adapters_at_start(store, provided=PROVIDED, machine=MACHINE)

    assert logs == []


def test_a_start_with_nothing_to_report_writes_no_line(store: ProductProjection) -> None:
    install_samples(store)
    _configuration(store)

    with capture_logs() as logs:
        log_adapters_at_start(store, provided=PROVIDED, machine=MACHINE)

    assert logs == []


def test_a_start_writes_one_line_for_a_newer_version_and_one_with_the_configurations_not_valid(
    store: ProductProjection,
) -> None:
    install_samples(store, "1.0.0")
    package = ConfigurationPackage.model_validate(sample_package_data("sample-encoding", encoding="utf-8"))
    config_id = store.create_configuration(package, registered_by=ADMIN).config_id
    install_sample(store, "1.1.0")
    _add_image_version(store, "1.1.0", as_version="1.2.0")

    with capture_logs() as logs:
        log_adapters_at_start(store, provided=PROVIDED, machine=MACHINE)

    assert [(line["event"], line["log_level"]) for line in logs] == [
        (NEWER_LINE, "warning"),
        (NOT_VALID_LINE, "warning"),
    ]
    newer, not_valid = logs
    assert (newer["adapter"], newer["version"], newer["active_version"]) == (SAMPLE, "1.2.0", "1.1.0")
    assert "infrahub-sync adapters activate" in newer["next_action"]
    assert not_valid["configurations_not_valid"] == 1
    assert config_id not in str(logs)
    assert "sample-encoding" not in str(logs)


def test_a_store_that_cannot_be_read_does_not_stop_the_start() -> None:
    class Unreadable:
        def adapter_health_summary(self) -> AdapterHealthSummary:  # noqa: PLR6301 - the method of the stand-in
            msg = "adapters-canary db.internal 10.0.0.7"
            raise RuntimeError(msg)

    with capture_logs() as logs:
        log_adapters_at_start(Unreadable(), provided=PROVIDED, machine=MACHINE)

    assert logs == [
        {"event": "adapter versions not checked at start", "log_level": "warning", "error_type": "RuntimeError"}
    ]


async def test_build_app_reports_at_start_and_gives_the_check_to_the_health_checker(
    monkeypatch: pytest.MonkeyPatch, store: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    monkeypatch.setenv(ADMIN_ACCOUNT_PASSWORD_ENV, "health-adapters-password-0001")
    # An active version that requires a library that this Sync release does not provide.
    libraries = libraries_requiring("a-library-that-nothing-provides>=1")
    install_adapter_file(store, sample_adapter_files["1.0.0"], libraries=libraries)
    _configuration(store)
    received: dict[str, Any] = {}

    def app_factory(*_arguments: object, **named: object) -> object:
        received.update(named)
        return object()

    with capture_logs() as logs:
        serve.build_app(projection_factory=lambda: store, start_check=lambda _pool: None, app_factory=app_factory)

    reported = [line for line in logs if line["event"] == CANNOT_RUN_LINE]
    assert [(line["adapter"], line["causes"], line["configurations"]) for line in reported] == [
        (SAMPLE, ["adapter-library-missing"], 1)
    ]
    checker = received["health_checker"]
    assert isinstance(checker, HealthChecker)
    adapters = await checker._read_adapters()
    assert adapters is not None
    assert (adapters.status, _versions(adapters)) == ("degraded", [(SAMPLE, "1.0.0", ["adapter-library-missing"], 1)])
