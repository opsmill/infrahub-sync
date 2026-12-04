"""An adapter version after an upgrade of Sync (spec 031, User Story 4 scenario 10; FR-027, FR-034).

An adapter version is registered under the provided libraries of one Sync release. A later release
provides another version of a library that the adapter requires. The start of the Sync API then
reports the adapter version with the configurations that use it, the health check is degraded, and
a run is refused at its start, before any read and before the request for a credential.

The two releases are two lists of provided libraries: the packaged list, and the same list with
another version of ``httpx``. The health check and the loading step of a run each take the list
that they check against. The test adapter requires no library, so its row records a requirement on
``httpx`` as a file built against the first list would state it.
"""

from __future__ import annotations

import dataclasses
from functools import partial
from typing import TYPE_CHECKING

import pytest

pytest.importorskip("prefect")

from structlog.testing import capture_logs

from infrahub_sync.adapter_files.libraries import check_stored_libraries, packaged_provided_libraries, target_of
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.adapter_health import adapters_health, log_adapters_at_start
from tests.product_store.sample_adapters import ADMIN, SAMPLE, install_adapter_file, libraries_requiring
from tests.service import test_flow_adapter_loading as flow_tests
from tests.service.test_flow_adapter_loading import Site, _CountedCredentials, _flow, _refused

if TYPE_CHECKING:
    from infrahub_sync.adapter_files.libraries import ProvidedLibraries
    from infrahub_sync.product_store import AdapterVersion, ConfigurationVersion

MACHINE = "x86_64"
FIRST_RELEASE = packaged_provided_libraries()
HTTPX = next(library for library in FIRST_RELEASE.libraries if library.name == "httpx")
# The later release provides another version of one library, and nothing else differs.
LATER_RELEASE = dataclasses.replace(
    FIRST_RELEASE,
    libraries=tuple(
        dataclasses.replace(library, version="99.0.0") if library.name == "httpx" else library
        for library in FIRST_RELEASE.libraries
    ),
)

# The fixtures of the flow tests: a site whose worker reads a stand-in destination, and a throwaway Prefect backend.
flow_site = flow_tests.site
prefect_harness = flow_tests.prefect_harness


def _registered_under_the_first_release(site: Site) -> tuple[AdapterVersion, ConfigurationVersion]:
    """Register the test adapter with a requirement that the first release meets, and a configuration that uses it."""
    row = install_adapter_file(
        site.projection, site.files["1.0.0"], libraries=libraries_requiring(f"httpx=={HTTPX.version}")
    ).version
    assert row is not None
    return row, site.configuration()


def _run_under(monkeypatch: pytest.MonkeyPatch, provided: ProvidedLibraries) -> None:
    """Make the loading step of a run check against the provided libraries of one release."""
    monkeypatch.setattr(
        service_flow, "load_registered_adapter", partial(service_flow.load_registered_adapter, provided=provided)
    )


def test_the_requirement_of_the_adapter_version_is_met_by_the_first_release_only(flow_site: Site) -> None:
    row, _version = _registered_under_the_first_release(flow_site)

    under_first = check_stored_libraries(row.libraries, FIRST_RELEASE, target_of(FIRST_RELEASE, MACHINE))
    under_later = check_stored_libraries(row.libraries, LATER_RELEASE, target_of(LATER_RELEASE, MACHINE))

    assert under_first == ()
    assert [finding.code for finding in under_later] == ["adapter-library-version"]


@pytest.mark.usefixtures("prefect_harness")
def test_under_the_release_of_its_registration_nothing_is_reported_and_a_run_completes(
    flow_site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    _row, version = _registered_under_the_first_release(flow_site)
    _run_under(monkeypatch, FIRST_RELEASE)

    with capture_logs() as logs:
        log_adapters_at_start(flow_site.projection, provided=FIRST_RELEASE, machine=MACHINE)
    health = adapters_health(flow_site.projection, provided=FIRST_RELEASE, machine=MACHINE)
    state = _flow(flow_site, monkeypatch, version, "run-first-release")

    assert logs == []
    assert (health.status, health.versions) == ("ok", [])
    assert state.is_completed(), state.message
    assert _CountedCredentials.requests == 1


def test_a_start_under_the_later_release_reports_the_adapter_version_with_its_configurations(
    flow_site: Site,
) -> None:
    _registered_under_the_first_release(flow_site)
    flow_site.projection.create_configuration(flow_site.package("sample-lab"), registered_by=ADMIN)

    with capture_logs() as logs:
        log_adapters_at_start(flow_site.projection, provided=LATER_RELEASE, machine=MACHINE)
    health = adapters_health(flow_site.projection, provided=LATER_RELEASE, machine=MACHINE)

    (line,) = logs
    assert (line["event"], line["log_level"]) == (
        "active adapter version cannot run under this Sync release",
        "warning",
    )
    assert (line["adapter"], line["version"], line["causes"], line["configurations"]) == (
        SAMPLE,
        "1.0.0",
        ["adapter-library-version"],
        2,
    )
    assert health.status == "degraded"
    assert [(item.name, item.version, item.causes, item.configurations) for item in health.versions or ()] == [
        (SAMPLE, "1.0.0", ["adapter-library-version"], 2)
    ]


@pytest.mark.usefixtures("prefect_harness")
def test_a_run_under_the_later_release_is_refused_at_its_start_before_any_read_and_any_credential(
    flow_site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    _row, version = _registered_under_the_first_release(flow_site)
    _run_under(monkeypatch, LATER_RELEASE)

    state = _flow(flow_site, monkeypatch, version, "run-later-release")

    assert state.is_failed()
    # `_refused` checks the failure type, that neither side began a read, and that no credential was requested.
    failure = _refused(flow_site, "run-later-release", "adapter-library-version")
    assert failure["adapter"] == {"name": SAMPLE, "version": "1.0.0"}
    assert failure["cause"] == (
        "The adapter sample 1.0.0 requires a version of a library that this Sync release does not provide"
    )
    assert "`infrahub-sync adapters install`" in failure["next_action"]
    assert "`infrahub-sync adapters activate sample <version>`" in failure["next_action"]
    assert flow_site.projection.read_run_adapter_use("run-later-release") is None
    stored = flow_site.projection.lookup_run("run-later-release").value
    assert stored is not None
    assert stored.phase == "plan-failed"
    # The health check and the refusal of the run give the same cause.
    health = adapters_health(flow_site.projection, provided=LATER_RELEASE, machine=MACHINE)
    assert [item.causes for item in health.versions or ()] == [[failure["reason"]]]
