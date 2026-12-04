"""Writes that race a change of the active version of an adapter (spec 031, research R12, T134).

A schedule names a configuration version, and every run of the schedule loads the active version
of its adapter. So a schedule must never name a version that is not valid with the active version:
the transaction that writes a schedule validates its version under the lock of the active version,
so an install or an activation that commits between an earlier validation and the write is seen
(FR-026b).

A registration of a configuration version that read that the adapter has no active version takes
the lock of the adapter name, so the first install of that adapter waits for it.

Each case runs on SQLite, on the PostgreSQL emulation and, when
``PRODUCT_STORE_TEST_POSTGRESQL_DSN`` names a server, on PostgreSQL. The test adapter ``sample``
has the versions 1.0.0 and 1.1.0; version 1.1.0 no longer allows the setting ``encoding``.
"""

from __future__ import annotations

import hashlib
import threading
import time
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.product_store import ScheduleFilters, ScheduleRecord, ScheduleVersionNotValidForAdapterError
from infrahub_sync.product_store import adapter_installs as install_statements
from tests.product_store.sample_adapters import ADMIN, SAMPLE, T0, install_sample, sample_package_data
from tests.product_store.test_configuration_adapters import _sample_as_packaged
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection

# The time that a blocked thread is given to show that it waits.
_WAIT_SECONDS = 0.5


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the adapter version race store's PostgreSQL parameter")


def _package(name: str = "sample-prod", *, encoding: str | None = None) -> ConfigurationPackage:
    return ConfigurationPackage.model_validate(sample_package_data(name, encoding=encoding))


def _schedule(config_id: str, registry_version: int, *, name: str = "nightly") -> ScheduleRecord:
    return ScheduleRecord.model_validate(
        {
            "schedule_id": "s-" + hashlib.sha256(name.encode()).hexdigest()[:32],
            "name": name,
            "config_id": config_id,
            "registry_version": registry_version,
            "cron": "0 2 * * *",
            "state": "active",
            "owner": ADMIN,
            "created_at": T0,
            "updated_at": T0,
        }
    )


def _two_versions_on_1_0_0(projection: ProductProjection, *, first_encoding: str | None = None) -> str:
    """Register two versions of a configuration while 1.0.0 is active; return its identifier.

    Version 1 sets ``encoding`` when ``first_encoding`` is given, so it is not valid with 1.1.0.
    Version 2, the latest, is valid with both adapter versions.
    """
    install_sample(projection, "1.0.0")
    first = projection.create_configuration(_package(encoding=first_encoding), registered_by=ADMIN)
    projection.add_configuration_version(first.config_id, _package("sample-renamed"), registered_by=ADMIN)
    return first.config_id


def _validated_with(projection: ProductProjection, config_id: str, registry_version: int) -> tuple[str, ...]:
    version = projection.lookup_configuration_version(config_id, registry_version).value
    assert version is not None
    return tuple(ref.version for ref in version.validated_with)


def _schedule_versions(projection: ProductProjection, config_id: str) -> list[int]:
    page = projection.list_schedules(ScheduleFilters(config_id=config_id))
    return [schedule.registry_version for schedule in page.items]


# --- A schedule written after an install that it did not see -----------------------------------------


def test_a_schedule_is_refused_for_a_version_that_an_install_made_not_valid_after_its_check(
    projection: ProductProjection,
) -> None:
    # Version 1 sets `encoding`: valid with 1.0.0 only. Version 2 is valid with both.
    config_id = _two_versions_on_1_0_0(projection, first_encoding="utf-8")
    # The check of the schedule service, in its own transaction.
    checked = projection.validate_version_for_adapter(config_id, 1)
    assert checked is not None
    assert checked.valid
    # An install commits before the schedule exists, so it validates version 2 only.
    install_sample(projection, "1.1.0")

    with pytest.raises(ScheduleVersionNotValidForAdapterError) as refused:
        projection.create_schedule(_schedule(config_id, 1))

    assert not refused.value.validation.valid
    assert [finding.severity for finding in refused.value.validation.errors] != []
    assert _schedule_versions(projection, config_id) == []
    assert _validated_with(projection, config_id, 1) == ("1.0.0",)


def test_a_change_of_a_schedule_is_refused_for_a_version_that_an_activation_made_not_valid(
    projection: ProductProjection,
) -> None:
    config_id = _two_versions_on_1_0_0(projection, first_encoding="utf-8")
    install_sample(projection, "1.1.0")
    projection.activate_adapter_version(SAMPLE, "1.0.0", actor=ADMIN, reason="back to 1.0.0")
    schedule = _schedule(config_id, 2)
    projection.create_schedule(schedule)
    # The schedule service checked version 1 with 1.0.0; an activation of 1.1.0 committed before the write.
    projection.activate_adapter_version(SAMPLE, "1.1.0", actor=ADMIN, reason="1.1.0 again")
    changed = schedule.model_copy(update={"registry_version": 1, "updated_at": T0 + timedelta(hours=3)})

    with pytest.raises(ScheduleVersionNotValidForAdapterError):
        projection.update_schedule(changed, expected_updated_at=schedule.updated_at)

    assert _schedule_versions(projection, config_id) == [2]


def test_a_schedule_validates_a_version_with_no_recorded_validation_and_records_the_pass(
    projection: ProductProjection,
) -> None:
    config_id = _two_versions_on_1_0_0(projection)
    # The install validates the latest version only: version 1 has no validation with 1.1.0.
    install_sample(projection, "1.1.0")
    assert _validated_with(projection, config_id, 1) == ("1.0.0",)

    projection.create_schedule(_schedule(config_id, 1))

    assert _schedule_versions(projection, config_id) == [1]
    assert _validated_with(projection, config_id, 1) == ("1.0.0", "1.1.0")


def test_a_change_that_keeps_the_version_of_a_schedule_validates_nothing(projection: ProductProjection) -> None:
    config_id = _two_versions_on_1_0_0(projection, first_encoding="utf-8")
    schedule = _schedule(config_id, 1)
    projection.create_schedule(schedule)
    install_sample(projection, "1.1.0")
    # A pause keeps the version: the worker that stops a schedule must never be refused for it.
    paused = schedule.model_copy(update={"state": "paused", "updated_at": T0 + timedelta(hours=1)})

    stored = projection.update_schedule(paused, expected_updated_at=schedule.updated_at)

    assert stored.state == "paused"
    assert _validated_with(projection, config_id, 1) == ("1.0.0",)


# --- The first install of an adapter, during a registration of a configuration -----------------------


def test_the_first_install_of_an_adapter_waits_for_a_registration_that_read_that_it_has_no_active_version(
    projection: ProductProjection, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    if "postgresql-emulated" in request.node.callspec.id:
        pytest.skip("the PostgreSQL emulation runs on SQLite and has no lock for the transaction")
    read = install_statements.lock_active_version
    installed = threading.Event()
    waited: list[bool] = []

    def install() -> None:
        install_sample(projection, "1.0.0")
        installed.set()

    def read_then_install_elsewhere(*args: object, **kwargs: object) -> object:
        found = read(*args, **kwargs)  # ty: ignore[invalid-argument-type]
        if not waited:
            thread = threading.Thread(target=install)
            thread.start()
            # The install must wait for this transaction, which read that the adapter has no active version.
            waited.append(not installed.wait(_WAIT_SECONDS))
        return found

    monkeypatch.setattr(install_statements, "lock_active_version", read_then_install_elsewhere)

    configuration = projection.create_configuration(_package(), registered_by=ADMIN, declarations=_sample_as_packaged())

    assert waited == [True]
    deadline = time.monotonic() + 10
    while not installed.is_set() and time.monotonic() < deadline:
        installed.wait(0.1)
    assert installed.is_set()
    # The registration committed first, with no validation: the install then validated its latest version.
    assert _validated_with(projection, configuration.config_id, 1) == ("1.0.0",)
