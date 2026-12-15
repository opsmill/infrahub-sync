"""A configuration version stored with ``source.adapter`` (spec 031, FR-024a; User Story 4 scenario 8).

A release before spec 031 accepted a sync configuration that sets ``source.adapter``. Such a version stays
stored. This module shows what a user of this release views and does with it: the version stays
readable through the API, its run is refused at its start with ``adapter-override-not-supported``
and a message that says what to do, and a new version without the setting plans.

Covered elsewhere and not repeated here:

- a registration, a new version and a sync configuration check refuse a sync configuration that sets the field
  (``test_config_adapter_version.py``, ``tests/runtime_schema/override_refusals.py``);
- the refusal of a run reads no store, imports nothing and comes before the request for a
  credential, also for an adapter with no registered version
  (``test_flow_adapter_loading.py``, ``tests/runtime_schema/override_refusals.py``);
- an install lists such a configuration as not valid, with the finding
  (``tests/service/test_adapter_install.py``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from tests.product_store.sample_adapters import SAMPLE
from tests.service import test_flow_adapter_loading as flow_tests
from tests.service.account_api import AccountApi, build_account_api
from tests.service.adapter_sites import OVERRIDE, run_adapter, site_over, stored_before_this_release
from tests.service.test_flow_adapter_loading import Site, _flow, _refused

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.configuration import SyncConfiguration
    from infrahub_sync.product_store import ConfigurationVersion

_REASON = "the configuration no longer sets source.adapter"

# The fixtures of the flow tests: a site whose worker reads a stand-in destination, and a throwaway Prefect backend.
flow_site = flow_tests.site
prefect_harness = flow_tests.prefect_harness


@pytest.fixture(name="api")
def _api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AccountApi:
    return build_account_api(tmp_path, monkeypatch)


def _configuration_with_override(site: Site) -> SyncConfiguration:
    data = site.sync_configuration().model_dump(mode="json")
    data["configuration"]["source"]["adapter"] = OVERRIDE
    return type(site.sync_configuration()).model_validate(data)


def _stored_with_override(api: AccountApi, site: Site) -> ConfigurationVersion:
    """Store a version that sets ``source.adapter``, then register the test adapter as this release does."""
    site = site_over(api, site)
    version = stored_before_this_release(site, _configuration_with_override(site))
    site.register("1.0.0")
    return version


def _get(api: AccountApi, path: str) -> Any:  # noqa: ANN401
    response = api.client.get(path, headers=api.token_headers("alice"))
    assert response.status_code == 200, response.text
    return response.json()


def test_the_stored_version_stays_readable_through_the_api(
    api: AccountApi,
    flow_site: Site,
) -> None:
    version = _stored_with_override(api, flow_site)
    config_id = version.config_id

    summary = _get(api, f"/configs/{config_id}")
    shown = _get(api, f"/configs/{config_id}/versions/1")
    listed = _get(api, f"/configs/{config_id}/versions")["items"]

    assert (summary["name"], summary["latest_version"], summary["adapter"]) == ("sample-prod", 1, None)
    assert shown["configuration_checksum"] == version.configuration_checksum
    # The sync configuration is returned as it was stored, with the setting.
    assert shown["declared_content"]["configuration"]["source"]["name"] == SAMPLE
    assert shown["declared_content"]["configuration"]["source"]["adapter"] == OVERRIDE
    assert shown["validated_with"] == []
    assert [(item["registry_version"], item["configuration_checksum"]) for item in listed] == [
        (1, version.configuration_checksum)
    ]


def test_the_validation_of_the_stored_version_reports_the_finding(
    api: AccountApi,
    flow_site: Site,
) -> None:
    version = _stored_with_override(api, flow_site)
    headers = {**api.token_headers("root"), "Idempotency-Key": "stored-override-validate"}

    response = api.client.post(f"/configs/{version.config_id}/versions/1/validate", headers=headers, json={})

    assert response.status_code == 200, response.text
    assert ("error", "adapter-override-not-supported", "/configuration/source/adapter") in [
        (finding["severity"], finding["code"], finding["location"]) for finding in response.json()["findings"]
    ]


@pytest.mark.usefixtures("prefect_harness")
def test_a_run_of_the_stored_version_is_refused_and_the_message_says_that_a_new_version_is_needed(
    api: AccountApi,
    flow_site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    version = _stored_with_override(api, flow_site)

    state = _flow(flow_site, monkeypatch, version, "run-stored-override")

    assert state.is_failed()
    # `_refused` checks the failure type, that neither side began a read, and that no credential was requested.
    failure = _refused(flow_site, "run-stored-override", "adapter-override-not-supported", None)
    assert failure["adapter"] == {"name": SAMPLE, "version": None}
    assert failure["cause"] == (
        "The configuration version of the run sets `source.adapter` for the adapter sample, which Sync does not support"
    )
    assert failure["next_action"] == (
        "Register a new version of the configuration without `source.adapter`, then plan with the new version."
    )
    assert OVERRIDE not in str(failure)
    # The run resource shows the same failure, and no adapter version: the run loaded none.
    assert run_adapter(api, "run-stored-override") is None
    shown = api.client.get("/runs/run-stored-override", headers=api.token_headers("root")).json()
    assert shown["run"]["phase"] == "plan-failed"
    assert OVERRIDE not in str(shown)
    # The stored version is still readable after the refusal.
    assert _get(api, f"/configs/{version.config_id}/versions/1")["declared_content"]["configuration"]["source"][
        "adapter"
    ] == (OVERRIDE)


@pytest.mark.usefixtures("prefect_harness")
def test_a_new_version_without_the_setting_plans(
    api: AccountApi,
    flow_site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    version = _stored_with_override(api, flow_site)
    headers = {**api.token_headers("root"), "Idempotency-Key": "stored-override-new-version"}
    body = {
        "configuration": flow_site.sync_configuration().model_dump(mode="json"),
        "reason": _REASON,
    }

    created = api.client.post(f"/configs/{version.config_id}/versions", headers=headers, json=body)

    assert created.status_code == 201, created.text
    second = api.store.lookup_configuration_version(version.config_id, 2).value
    assert second is not None
    assert _get(api, f"/configs/{version.config_id}")["adapter"] == {"name": SAMPLE, "version": "1.0.0"}
    state = _flow(flow_site, monkeypatch, second, "run-without-override")
    assert state.is_completed(), state.message
    row = api.store.read_adapter_version(SAMPLE, "1.0.0")
    assert row is not None
    # T245: the commit SHA and the SHA-256 of the lock of the version that the run loaded.
    assert run_adapter(api, "run-without-override") == {
        "name": SAMPLE,
        "version": "1.0.0",
        "sha256": row.sha256,
        "commit": row.git_commit,
        "lock_sha256": row.lock_sha256,
    }
    # The first version is unchanged, and a run of it is still refused.
    assert _flow(flow_site, monkeypatch, version, "run-first-version-again").is_failed()
    assert flow_site.failure("run-first-version-again")["reason"] == "adapter-override-not-supported"
