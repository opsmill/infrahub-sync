"""A schedule names a configuration version that is valid with the active version of its adapter (spec 031, FR-026b).

Creating a schedule, or changing the configuration version that it names, validates that version
with the active version of the adapter that its source names, and records the validation. A
version with an error finding is refused with ``422 schedule-version-not-valid-for-adapter`` and
the findings. The transaction that writes the schedule locks the active version and checks again,
so an install between the check and the write is seen (T134).

The test adapter ``sample`` has two versions. Version 1.1.0 no longer allows the setting
``encoding``. Each case registers two configuration versions while 1.0.0 is active, and then
installs 1.1.0. The install validates the latest version only, so the first version was validated
with 1.0.0 only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from infrahub_sync.configuration import PACKAGED_DECLARATIONS, SyncConfiguration
from tests.helpers.installed_destination import PEERINGMANAGER, install_peeringmanager
from tests.product_store.sample_adapters import ADMIN, install_samples, sample_configuration_data
from tests.service.schedule_fixtures import OWNER_TOKEN, ScheduleApi, headers, schedule_api

if TYPE_CHECKING:
    from pathlib import Path

    from httpx import Response

REFUSED = "schedule-version-not-valid-for-adapter"
# The value of the setting that version 1.1.0 does not allow. No answer and no event may repeat it.
SETTING_VALUE = "setting-value-marker-5d1e"


@pytest.fixture(name="api")
def _api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ScheduleApi:
    return schedule_api(monkeypatch, tmp_path)


def _configuration(name: str, *, encoding: str | None = None) -> SyncConfiguration:
    return SyncConfiguration.model_validate(sample_configuration_data(name, encoding=encoding))


def _installed_configuration(api: ScheduleApi, *, first_version_sets_encoding: bool) -> str:
    """Register two versions of a configuration while 1.0.0 is active, then install 1.1.0; return its identifier."""
    install_samples(api.projection, "1.0.0")
    encoding = SETTING_VALUE if first_version_sets_encoding else None
    config_id = api.projection.create_configuration(
        _configuration("sample-prod", encoding=encoding), registered_by=ADMIN
    ).config_id
    version, created = api.projection.add_configuration_version(
        config_id, _configuration("sample-prod-second"), registered_by=ADMIN
    )
    assert (created, version.registry_version) == (True, 2)
    install_samples(api.projection, "1.1.0")
    return config_id


def _validated_with(api: ScheduleApi, config_id: str, registry_version: int) -> list[str]:
    version = api.projection.lookup_configuration_version(config_id, registry_version).value
    assert version is not None
    return [ref.version for ref in version.validated_with]


def _error(response: Response) -> dict[str, Any]:
    return response.json()["error"]


def _schedules(api: ScheduleApi) -> list[dict[str, Any]]:
    listed = api.client.get("/schedules", headers={"Authorization": f"Bearer {OWNER_TOKEN}"})
    return listed.json()["items"]


def _refusals(api: ScheduleApi) -> list[str]:
    return [event.outcome for event in api.projection.audit_events() if event.outcome == f"refused-{REFUSED}"]


# --- Create -------------------------------------------------------------------------------------


def test_create_refuses_a_version_with_an_error_finding_for_the_active_version(api: ScheduleApi) -> None:
    config_id = _installed_configuration(api, first_version_sets_encoding=True)

    response = api.client.post("/schedules", json=api.body(config_id=config_id, registry_version=1), headers=headers())

    assert response.status_code == 422, response.text
    error = _error(response)
    assert error["code"] == REFUSED
    assert [
        (finding["code"], finding["severity"], finding["location"]) for finding in error["details"]["findings"]
    ] == [("undeclared-setting", "error", "/configuration/source/settings/encoding")]
    assert SETTING_VALUE not in response.text
    assert _schedules(api) == []
    assert _validated_with(api, config_id, 1) == ["1.0.0"]
    assert _refusals(api) == [f"refused-{REFUSED}"]
    assert SETTING_VALUE not in repr(api.projection.audit_events())


def test_a_refused_create_can_be_sent_again_with_the_same_key_for_a_valid_version(api: ScheduleApi) -> None:
    config_id = _installed_configuration(api, first_version_sets_encoding=True)
    sent = headers()

    refused = api.client.post("/schedules", json=api.body(config_id=config_id, registry_version=1), headers=sent)
    accepted = api.client.post("/schedules", json=api.body(config_id=config_id, registry_version=2), headers=headers())

    assert refused.status_code == 422
    assert accepted.status_code == 201, accepted.text
    assert [item["registry_version"] for item in _schedules(api)] == [2]


def test_create_is_refused_when_an_install_commits_between_the_check_and_the_write(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The write validates again under the lock of the active version, and releases the receipt."""
    install_samples(api.projection, "1.0.0")
    config_id = api.projection.create_configuration(
        _configuration("sample-prod", encoding=SETTING_VALUE), registered_by=ADMIN
    ).config_id
    api.projection.add_configuration_version(config_id, _configuration("sample-prod-second"), registered_by=ADMIN)
    check = api.projection.validate_version_for_adapter

    def check_then_install(*arguments: Any, **named: Any) -> Any:  # noqa: ANN401
        checked = check(*arguments, **named)
        # No schedule exists yet, so the install validates the latest version only.
        install_samples(api.projection, "1.1.0")
        return checked

    monkeypatch.setattr(api.projection, "validate_version_for_adapter", check_then_install)
    sent = headers()

    response = api.client.post("/schedules", json=api.body(config_id=config_id, registry_version=1), headers=sent)

    assert response.status_code == 422, response.text
    assert _error(response)["code"] == REFUSED
    assert [finding["code"] for finding in _error(response)["details"]["findings"]] == ["undeclared-setting"]
    assert SETTING_VALUE not in response.text
    assert _schedules(api) == []
    assert _refusals(api) == [f"refused-{REFUSED}"]
    # The receipt was released: the same request with the same key is checked again, not replayed as in progress.
    monkeypatch.setattr(api.projection, "validate_version_for_adapter", check)
    again = api.client.post("/schedules", json=api.body(config_id=config_id, registry_version=1), headers=sent)
    assert again.status_code == 422, again.text
    assert _error(again)["code"] == REFUSED


def test_change_is_refused_when_an_install_commits_between_the_check_and_the_write(
    api: ScheduleApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_samples(api.projection, "1.0.0")
    config_id = api.projection.create_configuration(
        _configuration("sample-prod", encoding=SETTING_VALUE), registered_by=ADMIN
    ).config_id
    api.projection.add_configuration_version(config_id, _configuration("sample-prod-second"), registered_by=ADMIN)
    schedule = api.create(config_id=config_id, registry_version=2)
    check = api.projection.validate_version_for_adapter

    def check_then_install(*arguments: Any, **named: Any) -> Any:  # noqa: ANN401
        checked = check(*arguments, **named)
        install_samples(api.projection, "1.1.0")
        return checked

    monkeypatch.setattr(api.projection, "validate_version_for_adapter", check_then_install)

    response = api.post(schedule["schedule_id"], "change", registry_version=1)

    assert response.status_code == 422, response.text
    assert _error(response)["code"] == REFUSED
    assert api.stored(schedule["schedule_id"]).registry_version == 2
    assert _refusals(api) == [f"refused-{REFUSED}"]


def test_create_validates_and_records_a_version_that_has_no_validation_with_the_active_version(
    api: ScheduleApi,
) -> None:
    config_id = _installed_configuration(api, first_version_sets_encoding=False)
    assert _validated_with(api, config_id, 1) == ["1.0.0"]

    response = api.client.post("/schedules", json=api.body(config_id=config_id, registry_version=1), headers=headers())

    assert response.status_code == 201, response.text
    assert _validated_with(api, config_id, 1) == ["1.0.0", "1.1.0"]
    assert _refusals(api) == []


def test_create_for_a_version_that_is_validated_already_records_nothing_new(api: ScheduleApi) -> None:
    config_id = _installed_configuration(api, first_version_sets_encoding=False)

    response = api.client.post("/schedules", json=api.body(config_id=config_id, registry_version=2), headers=headers())

    assert response.status_code == 201, response.text
    # Validated with 1.0.0 at its registration, and with 1.1.0 by the install; nothing new.
    assert _validated_with(api, config_id, 2) == ["1.0.0", "1.1.0"]


def test_create_for_an_adapter_with_no_active_version_validates_nothing(api: ScheduleApi) -> None:
    """The configuration of the fixture names ``netbox``, which has no active version here: its runs are refused."""
    install_samples(api.projection)

    created = api.create()

    assert created["config_id"] == api.config_id
    assert _validated_with(api, api.config_id, 1) == []


# --- Change -------------------------------------------------------------------------------------


def test_change_refuses_a_version_with_an_error_finding_and_keeps_the_schedule(api: ScheduleApi) -> None:
    config_id = _installed_configuration(api, first_version_sets_encoding=True)
    schedule = api.create(config_id=config_id, registry_version=2)

    response = api.post(schedule["schedule_id"], "change", registry_version=1)

    assert response.status_code == 422, response.text
    error = _error(response)
    assert error["code"] == REFUSED
    assert [finding["code"] for finding in error["details"]["findings"]] == ["undeclared-setting"]
    assert SETTING_VALUE not in response.text
    assert api.stored(schedule["schedule_id"]).registry_version == 2
    assert _validated_with(api, config_id, 1) == ["1.0.0"]
    assert _refusals(api) == [f"refused-{REFUSED}"]


def test_change_validates_and_records_the_version_that_it_names(api: ScheduleApi) -> None:
    config_id = _installed_configuration(api, first_version_sets_encoding=False)
    schedule = api.create(config_id=config_id, registry_version=2)

    response = api.post(schedule["schedule_id"], "change", registry_version=1)

    assert response.status_code == 200, response.text
    assert api.stored(schedule["schedule_id"]).registry_version == 1
    assert _validated_with(api, config_id, 1) == ["1.0.0", "1.1.0"]


def test_a_change_that_names_no_configuration_version_validates_nothing(api: ScheduleApi) -> None:
    """The schedule names a version that is not valid with the active version; another setting still changes.

    The install of 1.1.0 makes it active with a warning that names the scheduled version (FR-053).
    """
    install_samples(api.projection, "1.0.0")
    config_id = api.projection.create_configuration(
        _configuration("sample-prod", encoding=SETTING_VALUE), registered_by=ADMIN
    ).config_id
    schedule = api.create(config_id=config_id, registry_version=1)
    install_samples(api.projection, "1.1.0")

    response = api.post(schedule["schedule_id"], "change", cron="0 3 * * *")

    assert response.status_code == 200, response.text
    assert api.stored(schedule["schedule_id"]).cron == "0 3 * * *"
    assert _validated_with(api, config_id, 1) == ["1.0.0"]


# --- A destination adapter that is installed (spec 036, FR-010) ---------------------------------


def _sync_configuration_to_installed_destination(name: str) -> SyncConfiguration:
    data = sample_configuration_data(name)
    data["configuration"]["destination"] = {
        "name": PEERINGMANAGER,
        "settings": {"url": "https://peering-manager.example", "auth_method": "none"},
    }
    return SyncConfiguration.model_validate(data)


def _configuration_to_installed_destination(api: ScheduleApi) -> str:
    """Register two versions whose destination is the installed `peeringmanager` while 1.0.0 is active, then install 1.1.0.

    The install validates the latest version only, so the first version has no validation with 1.1.0.
    """
    install_samples(api.projection, "1.0.0")
    install_peeringmanager(api.projection)
    config_id = api.projection.create_configuration(
        _sync_configuration_to_installed_destination("sample-to-peering"), registered_by=ADMIN
    ).config_id
    api.projection.add_configuration_version(
        config_id, _sync_configuration_to_installed_destination("sample-to-peering-second"), registered_by=ADMIN
    )
    install_samples(api.projection, "1.1.0")
    return config_id


def test_the_install_validates_a_version_whose_destination_is_an_installed_adapter(api: ScheduleApi) -> None:
    config_id = _configuration_to_installed_destination(api)

    assert _validated_with(api, config_id, 2) == ["1.0.0", "1.1.0"]
    assert _validated_with(api, config_id, 1) == ["1.0.0"]


def test_create_accepts_a_version_whose_destination_is_an_installed_adapter(api: ScheduleApi) -> None:
    config_id = _configuration_to_installed_destination(api)

    response = api.client.post(
        "/schedules",
        json=api.body(config_id=config_id, registry_version=1, write_target="default-branch"),
        headers=headers(),
    )

    assert response.status_code == 201, response.text
    assert _validated_with(api, config_id, 1) == ["1.0.0", "1.1.0"]
    assert _refusals(api) == []


def test_change_accepts_a_version_whose_destination_is_an_installed_adapter(api: ScheduleApi) -> None:
    config_id = _configuration_to_installed_destination(api)
    schedule = api.create(config_id=config_id, registry_version=2, write_target="default-branch")

    response = api.post(schedule["schedule_id"], "change", registry_version=1)

    assert response.status_code == 200, response.text
    assert api.stored(schedule["schedule_id"]).registry_version == 1
    assert _validated_with(api, config_id, 1) == ["1.0.0", "1.1.0"]


def test_the_worker_validation_reads_the_active_version_of_an_installed_destination(api: ScheduleApi) -> None:
    """The loading step of a run validates with the declarations of the Sync package, as the worker passes them."""
    config_id = _configuration_to_installed_destination(api)

    validation = api.projection.validate_version_for_adapter(config_id, 1, declarations=PACKAGED_DECLARATIONS)

    assert validation is not None
    assert validation.findings == ()
    assert _validated_with(api, config_id, 1) == ["1.0.0", "1.1.0"]
