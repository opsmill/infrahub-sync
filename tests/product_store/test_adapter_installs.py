"""The install of an adapter version in the product store (spec 031, T131, T214).

``ProductProjection.install_adapter_version`` locks the adapter name and the row of its active
version, validates the configurations whose source names the adapter, records the validations
that pass, and writes the history entry with its warning, the active version and the event, in
one transaction (FR-051 to FR-057, FR-041a). With ``check``, nothing is written. The version
installed most recently is the active version, also when its number is lower, and an install of
the same name, version and checksum makes that version active again (FR-014, FR-051). The expiry
task removes, in the same transaction, the stored source of each other version that no unfinished run
uses (FR-096); its cases are in ``test_adapter_removal.py``.

The test adapter ``sample``: a sync configuration that sets ``encoding`` is valid with 1.0.0 and has an error
finding with 1.1.0. Each case runs on three profiles, as the cases of ``test_adapter_versions.py``
do. SQLite lets one transaction write at a time, so the case with two actions at the same moment
proves the race only on the ``postgresql`` profile.
"""

from __future__ import annotations

import threading
from dataclasses import fields
from datetime import timedelta
from typing import TYPE_CHECKING, get_args

import pytest

from infrahub_sync.configuration import SyncConfiguration
from infrahub_sync.product_store import (
    AdapterAction,
    AdapterVersionExistsError,
    AuditEvent,
    EventDetails,
    InstallSource,
    RelatedResource,
    ScheduleRecord,
)
from infrahub_sync.product_store.adapter_installs import HistoryEntry, SourceKind
from infrahub_sync.product_store.adapter_versions import declaration_of_document
from tests.configuration.validation_configurations import configuration_data
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    T0,
    install_sample,
    new_sample_version,
    sample_configuration_data,
    sample_stored_source,
)
from tests.product_store.test_configuration_adapters import _schedule_id
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection

_INSTALLED = "infrahub_sync.adapter.installed"
_ROUNDS = 3


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the adapter install store's PostgreSQL parameter")


def _event_for(event_type: str) -> Callable[[AdapterAction], AuditEvent]:
    def build(action: AdapterAction) -> AuditEvent:
        return AuditEvent(
            event_id=f"a-{action.history_id}",
            actor=ADMIN,
            operation="adapter-install",
            reason="a test action",
            outcome="accepted",
            created_at=T0,
            event_type=event_type,
            related=(
                RelatedResource(kind="account", id=ADMIN),
                RelatedResource(kind="adapter_version", id=f"{action.adapter_name}@{action.adapter_version}"),
            ),
            details=EventDetails(
                adapter_version=action.adapter_version,
                sha256=action.sha256,
                from_adapter_version=action.previous_version,
                source_kind=action.source.kind,
                invalid_configurations=len(action.configurations_not_valid),
            ),
        )

    return build


_SOURCE = InstallSource(
    kind="adapter-source",
    details={"adapter_source": "acme", "address": "https://git.example.com/acme/adapters.git", "reference": "v1.0.0"},
)


def _install(projection: ProductProjection, version: str, *, check: bool = False, hours: int = 0) -> AdapterAction:
    new = new_sample_version(version)
    return projection.install_adapter_version(
        new,
        stored_source=sample_stored_source(version),
        actor=ADMIN,
        reason=f"install {version}",
        source=_SOURCE,
        check=check,
        now=T0 + timedelta(hours=hours),
        event_for=_event_for(_INSTALLED),
    )


def _configuration(name: str, *, encoding: str | None = None) -> SyncConfiguration:
    return SyncConfiguration.model_validate(sample_configuration_data(name, encoding=encoding))


def _schedule(config_id: str, name: str, registry_version: int) -> ScheduleRecord:
    return ScheduleRecord.model_validate(
        {
            "schedule_id": _schedule_id(name),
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


def _validated_with(projection: ProductProjection, config_id: str, registry_version: int) -> tuple[str, ...]:
    found = projection.lookup_configuration_version(config_id, registry_version).value
    assert found is not None
    return tuple(ref.version for ref in found.validated_with)


def _adapter_events(projection: ProductProjection) -> list[AuditEvent]:
    return [event for event in projection.audit_events() if event.event_type == _INSTALLED]


def _three_configurations(projection: ProductProjection) -> dict[str, str]:
    """Register, with 1.0.0 active, the configurations of the cases on which versions are validated.

    - ``prod``: two versions that set ``encoding``; a schedule names version 1, another schedule
      that is deleted names version 1 too.
    - ``lab``: one version without ``encoding``, valid with both versions of the adapter.
    - ``other``: a source that names another adapter; never validated with ``sample``.
    - ``paused``: one version that sets ``encoding``, named by a paused schedule, and a later
      version without it: its version 1 is validated because the schedule is not deleted.
    """
    prod = projection.create_configuration(
        _configuration("sample-prod", encoding="utf-8"), registered_by=ADMIN
    ).config_id
    projection.add_configuration_version(prod, _configuration("sample-prod-2", encoding="latin-1"), registered_by=ADMIN)
    lab = projection.create_configuration(_configuration("sample-lab"), registered_by=ADMIN).config_id
    other = projection.create_configuration(
        SyncConfiguration.model_validate(configuration_data("netbox-prod")), registered_by=ADMIN
    ).config_id
    paused = projection.create_configuration(
        _configuration("sample-paused", encoding="utf-8"), registered_by=ADMIN
    ).config_id
    projection.add_configuration_version(paused, _configuration("sample-paused-2"), registered_by=ADMIN)
    # A configuration has one schedule that is not deleted: the deleted one comes first.
    deleted = _schedule(prod, "old", 1)
    projection.create_schedule(deleted)
    projection.update_schedule(deleted.model_copy(update={"state": "deleted"}))
    projection.create_schedule(_schedule(prod, "nightly", 1))
    weekly = _schedule(paused, "weekly", 1)
    projection.create_schedule(weekly)
    projection.update_schedule(weekly.model_copy(update={"state": "paused"}))
    return {"prod": prod, "lab": lab, "other": other, "paused": paused}


# --- The first install ----------------------------------------------------------------------------


def test_the_first_install_makes_the_version_active_and_records_the_history(projection: ProductProjection) -> None:
    action = _install(projection, "1.0.0")

    assert (action.outcome, action.action, action.previous_version, action.check) == (
        "registered",
        "install",
        None,
        False,
    )
    assert action.history_id is not None
    assert (action.validated, action.configurations_not_valid) == (0, ())
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert (active.adapter_version, active.history_id, active.updated_at) == ("1.0.0", action.history_id, T0)
    (entry,) = projection.read_adapter_history(SAMPLE).items
    assert entry.history_id == action.history_id
    assert (entry.action, entry.adapter_version, entry.previous_version, entry.actor, entry.reason) == (
        "install",
        "1.0.0",
        None,
        ADMIN,
        "install 1.0.0",
    )
    assert (entry.sha256, entry.source_kind, entry.source) == (
        new_sample_version("1.0.0").sha256,
        "adapter-source",
        dict(_SOURCE.details),
    )
    # The build job of an install is removed with the build worker (T247).
    assert not hasattr(entry, "build_job_id")
    assert (entry.invalid_configurations, entry.recorded_at, entry.file_kept) == (0, T0, True)
    (event,) = _adapter_events(projection)
    assert event.event_type == _INSTALLED
    assert event.details is not None
    assert (event.details.adapter_version, event.details.from_adapter_version, event.details.source_kind) == (
        "1.0.0",
        None,
        "adapter-source",
    )


# --- Which versions an install validates, the warning and the rows of passing validations ----------


def test_an_install_without_a_reason_records_null_in_the_history(projection: ProductProjection) -> None:
    """The reason is optional (product owner, 2026-12-08): the history records none, never a default text."""
    action = projection.install_adapter_version(
        new_sample_version("1.0.0"),
        stored_source=sample_stored_source("1.0.0"),
        actor=ADMIN,
        reason=None,
        source=_SOURCE,
        now=T0,
    )

    assert action.history_id is not None
    (entry,) = projection.read_adapter_history(SAMPLE).items
    assert entry.reason is None


def test_an_install_validates_the_latest_version_and_each_version_that_a_schedule_not_deleted_names(
    projection: ProductProjection,
) -> None:
    _install(projection, "1.0.0")
    configurations = _three_configurations(projection)
    prod, lab, paused = configurations["prod"], configurations["lab"], configurations["paused"]

    action = _install(projection, "1.1.0", hours=1)

    # Three configurations name the adapter: prod, lab and paused. The other one is not validated.
    assert action.validated == 3
    assert action.previous_version == "1.0.0"
    # The warning: prod, whose two versions set encoding, and paused, whose version 1 a paused
    # schedule names. The deleted schedule is not listed. The highest version comes first.
    (warned_prod, warned_paused) = action.configurations_not_valid
    assert (warned_prod.config_id, warned_prod.name) == (prod, "sample-prod-2")
    assert [(item.registry_version, item.latest, item.schedules) for item in warned_prod.versions] == [
        (2, True, ()),
        (1, False, ((_schedule_id("nightly"), "nightly"),)),
    ]
    for item in warned_prod.versions:
        assert [(finding.severity, finding.code) for finding in item.findings if finding.severity == "error"]
        assert all(finding.location.startswith("/") for finding in item.findings)
    assert (warned_paused.config_id, [item.registry_version for item in warned_paused.versions]) == (paused, [1])
    # The validations that passed are recorded with 1.1.0; the others are not.
    assert _validated_with(projection, lab, 1) == ("1.0.0", "1.1.0")
    assert _validated_with(projection, paused, 2) == ("1.0.0", "1.1.0")
    assert _validated_with(projection, prod, 2) == ("1.0.0",)
    assert _validated_with(projection, prod, 1) == ("1.0.0",)
    assert _validated_with(projection, paused, 1) == ("1.0.0",)
    # The version is active whatever the findings (FR-053).
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert (active.adapter_version, active.history_id) == ("1.1.0", action.history_id)


def test_the_warning_is_stored_with_the_history_entry_without_a_message(projection: ProductProjection) -> None:
    _install(projection, "1.0.0")
    configurations = _three_configurations(projection)

    action = _install(projection, "1.1.0", hours=1)

    assert action.history_id is not None
    entry = projection.read_adapter_history_entry(SAMPLE, action.history_id)
    assert entry is not None
    assert (entry.invalid_configurations, entry.previous_version) == (2, "1.0.0")
    stored = projection.read_adapter_history_findings(action.history_id)
    assert [(item.config_id, item.registry_version, item.latest) for item in stored] == sorted(
        [(configurations["prod"], 2, True), (configurations["prod"], 1, False), (configurations["paused"], 1, False)],
        key=lambda item: (item[0], -item[1]),
    )
    for item in stored:
        assert item.findings
        assert all(set(finding) == {"severity", "code", "location"} for finding in item.findings)
    (event,) = [
        item for item in _adapter_events(projection) if item.details and item.details.adapter_version == "1.1.0"
    ]
    assert event.details is not None
    assert (event.details.invalid_configurations, event.details.from_adapter_version) == (2, "1.0.0")


def test_an_install_of_an_earlier_version_makes_it_active_again(projection: ProductProjection) -> None:
    """FR-014, FR-051: the same name, version and checksum, installed again, is the active version again."""
    _install(projection, "1.0.0")
    configurations = _three_configurations(projection)
    install = _install(projection, "1.1.0", hours=1)

    action = _install(projection, "1.0.0", hours=2)

    # Every version was registered with 1.0.0 active, so each has a validation row: none is listed.
    # The install of 1.1.0 removed the stored source of 1.0.0 (FR-096), so this install restores it.
    assert (action.action, action.outcome, action.previous_version) == ("install", "restored", "1.1.0")
    assert (action.validated, action.configurations_not_valid) == (3, ())
    assert _validated_with(projection, configurations["prod"], 2) == ("1.0.0",)
    entries = projection.read_adapter_history(SAMPLE).items
    assert [(entry.action, entry.adapter_version, entry.previous_version) for entry in entries] == [
        ("install", "1.0.0", "1.1.0"),
        ("install", "1.1.0", "1.0.0"),
        ("install", "1.0.0", None),
    ]
    assert entries[0].history_id == action.history_id != install.history_id
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert (active.adapter_version, active.history_id) == ("1.0.0", action.history_id)
    assert [event.event_type for event in _adapter_events(projection)] == [_INSTALLED] * 3


def test_the_version_installed_most_recently_is_active_also_when_its_number_is_lower(
    projection: ProductProjection,
) -> None:
    """FR-051: the order of the installs decides the active version, not the version number."""
    _install(projection, "1.1.0")

    action = _install(projection, "1.0.0", hours=1)

    assert (action.outcome, action.previous_version) == ("registered", "1.1.0")
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert (active.adapter_version, active.history_id) == ("1.0.0", action.history_id)


def test_an_install_of_a_removed_version_with_the_same_checksum_makes_it_active_again(
    projection: ProductProjection,
) -> None:
    """FR-014: the row of a removed version returns to ``registered`` and the version is active."""
    _install(projection, "1.0.0")
    _install(projection, "1.1.0", hours=1)
    removed = projection.read_adapter_version(SAMPLE, "1.0.0")
    assert removed is not None
    assert removed.state == "removed"

    action = _install(projection, "1.0.0", hours=3)

    assert (action.outcome, action.previous_version) == ("restored", "1.1.0")
    row = projection.read_adapter_version(SAMPLE, "1.0.0")
    assert row is not None
    assert row.state == "registered"
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"


def test_each_install_removes_the_stored_source_of_the_versions_that_no_run_uses(projection: ProductProjection) -> None:
    """FR-058 is removed and FR-096 replaces it: no number of versions is kept, only what a run needs."""
    versions = [f"1.{number}.0" for number in range(8)]
    for hours, version in enumerate(versions):
        action = projection.install_adapter_version(
            new_sample_version("1.1.0", as_version=version),
            stored_source=sample_stored_source("1.1.0", as_version=version),
            actor=ADMIN,
            reason=f"install {version}",
            source=_SOURCE,
            now=T0 + timedelta(hours=hours),
        )
        assert action.history_id is not None

    rows = [projection.read_adapter_version(SAMPLE, version) for version in versions]
    assert [row.state if row is not None else None for row in rows] == ["removed"] * 7 + ["registered"]
    assert [row.removed_by if row is not None else None for row in rows] == ["sync:expiry"] * 7 + [None]
    assert [projection.read_stored_source(SAMPLE, version) is not None for version in versions] == [False] * 7 + [True]


def test_an_install_never_starts_a_stopped_schedule(projection: ProductProjection) -> None:
    """FR-041a: the state of a schedule is not an input or an output of an adapter action."""
    _install(projection, "1.0.0")
    _three_configurations(projection)
    names = ("nightly", "old", "weekly")
    before = [projection.lookup_schedule(_schedule_id(name)).value for name in names]

    _install(projection, "1.1.0", hours=1)
    _install(projection, "1.0.0", hours=2)

    assert [projection.lookup_schedule(_schedule_id(name)).value for name in names] == before
    assert [schedule.state for schedule in before if schedule is not None] == ["active", "deleted", "paused"]


# --- The check form writes nothing ----------------------------------------------------------------


def test_an_install_with_check_returns_the_warning_and_writes_nothing(projection: ProductProjection) -> None:
    first = _install(projection, "1.0.0")
    configurations = _three_configurations(projection)
    events = projection.audit_events()

    action = _install(projection, "1.1.0", check=True, hours=1)

    assert (action.check, action.history_id, action.version, action.outcome) == (True, None, None, "unchanged")
    assert action.validated == 3
    assert [item.config_id for item in action.configurations_not_valid] == [
        configurations["prod"],
        configurations["paused"],
    ]
    # No version, no history entry, no active version change, no validation row and no event.
    assert projection.read_adapter_version(SAMPLE, "1.1.0") is None
    assert [entry.history_id for entry in projection.read_adapter_history(SAMPLE).items] == [first.history_id]
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"
    assert _validated_with(projection, configurations["lab"], 1) == ("1.0.0",)
    assert projection.audit_events() == events


def test_a_check_of_a_declaration_returns_the_warning_with_no_checksum_and_writes_nothing(
    projection: ProductProjection,
) -> None:
    """The check of a source (FR-055): the declaration only, as an install of 1.1.0 would validate it."""
    _install(projection, "1.0.0")
    configurations = _three_configurations(projection)
    events = projection.audit_events()
    declaration = declaration_of_document(new_sample_version("1.1.0").declaration)
    source = InstallSource(kind="adapter-source", details={"adapter_source": "acme", "reference": "v1.1.0"})

    action = projection.check_adapter_declaration(SAMPLE, "1.1.0", declaration, source=source)

    assert (action.check, action.history_id, action.sha256, action.version) == (True, None, None, None)
    assert (action.previous_version, action.validated, action.source) == ("1.0.0", 3, source)
    assert [item.config_id for item in action.configurations_not_valid] == [
        configurations["prod"],
        configurations["paused"],
    ]
    assert projection.read_adapter_version(SAMPLE, "1.1.0") is None
    assert len(projection.read_adapter_history(SAMPLE).items) == 1
    assert _validated_with(projection, configurations["lab"], 1) == ("1.0.0",)
    assert projection.audit_events() == events


# --- Installing a known version, and the refusals -------------------------------------------------


def test_installing_the_active_version_again_changes_nothing(projection: ProductProjection) -> None:
    first = _install(projection, "1.0.0")

    again = _install(projection, "1.0.0", hours=1)

    assert (again.outcome, again.history_id, again.previous_version) == ("unchanged", None, "1.0.0")
    assert again.version == first.version
    assert len(projection.read_adapter_history(SAMPLE).items) == 1
    assert len(_adapter_events(projection)) == 1


def test_installing_an_earlier_version_again_makes_it_active(projection: ProductProjection) -> None:
    _install(projection, "1.0.0")
    _install(projection, "1.1.0", hours=1)

    again = _install(projection, "1.0.0", hours=2)

    assert (again.outcome, again.previous_version, again.action) == ("restored", "1.1.0", "install")
    assert again.history_id is not None
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"


def test_another_checksum_for_a_known_version_is_refused_and_writes_nothing(projection: ProductProjection) -> None:
    _install(projection, "1.0.0")
    other = new_sample_version("1.1.0", as_version="1.0.0")

    for check in (False, True):
        with pytest.raises(AdapterVersionExistsError):
            projection.install_adapter_version(
                other,
                stored_source=sample_stored_source("1.1.0", as_version="1.0.0"),
                actor=ADMIN,
                reason="another file",
                source=_SOURCE,
                check=check,
                now=T0,
            )

    assert len(projection.read_adapter_history(SAMPLE).items) == 1


# --- The history ----------------------------------------------------------------------------------


def test_the_history_is_paged_newest_first(projection: ProductProjection) -> None:
    _install(projection, "1.0.0")
    _install(projection, "1.1.0", hours=1)
    _install(projection, "1.0.0", hours=2)

    first = projection.read_adapter_history(SAMPLE, limit=2)
    assert first.has_more
    last = first.items[-1]
    second = projection.read_adapter_history(SAMPLE, limit=2, after=(last.recorded_at, last.history_id))

    assert [entry.adapter_version for entry in (*first.items, *second.items)] == ["1.0.0", "1.1.0", "1.0.0"]
    assert not second.has_more
    assert projection.read_adapter_history("netbox").items == ()


def test_an_install_records_an_adapter_source_and_no_option_of_a_reserved_name() -> None:
    """T217, T222: the source kinds ``archive``, ``file`` and ``image`` and ``reserved_name_override`` are removed."""
    assert get_args(SourceKind) == ("adapter-source",)
    assert "reserved_name_override" not in {item.name for item in fields(InstallSource)}
    assert "reserved_name_override" not in {item.name for item in fields(HistoryEntry)}


# --- Two actions at the same moment ---------------------------------------------------------------


def _both_at_once(actions: dict[str, Callable[[], object]]) -> dict[str, object]:
    """Run the actions at the same moment, each in a thread, and return the result or the refusal of each."""
    barrier = threading.Barrier(len(actions))
    results: dict[str, object] = {}

    def act(name: str) -> None:
        barrier.wait(timeout=30)
        results[name] = actions[name]()

    threads = [threading.Thread(target=act, args=(name,)) for name in actions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    assert set(results) == set(actions)
    return results


def _install_as(projection: ProductProjection, version: str, *, hours: int, minutes: int = 0) -> AdapterAction:
    """Install the file of 1.1.0 under ``version``: the same version always has the same checksum."""
    return projection.install_adapter_version(
        new_sample_version("1.1.0", as_version=version),
        stored_source=sample_stored_source("1.1.0", as_version=version),
        actor=ADMIN,
        reason=f"install {version}",
        source=_SOURCE,
        now=T0 + timedelta(hours=hours, minutes=minutes),
    )


def test_two_installs_of_the_same_adapter_at_the_same_moment_are_serialized(projection: ProductProjection) -> None:
    """A new version and an earlier version installed again both succeed, one after the other.

    The second one names the version of the first as the previous one.
    """
    _install(projection, "1.0.0")
    _install(projection, "1.1.0", hours=1)

    for round_number in range(_ROUNDS):
        version = f"1.{round_number + 2}.0"
        hours = 2 + round_number
        if (active := projection.read_active_version(SAMPLE)) is not None and active.adapter_version == "1.0.0":
            _install_as(projection, f"1.{round_number + 1}.0", hours=hours)
        results = _both_at_once(
            {
                "install": lambda version=version, hours=hours: _install_as(
                    projection, version, hours=hours, minutes=1
                ),
                "again": lambda hours=hours: _install(projection, "1.0.0", hours=hours),
            }
        )

        install, again = results["install"], results["again"]
        assert isinstance(install, AdapterAction)
        assert isinstance(again, AdapterAction)
        active = projection.read_active_version(SAMPLE)
        assert active is not None
        # The install that committed last made its version active and saw the other one's version.
        last, first = (install, again) if active.history_id == install.history_id else (again, install)
        assert active.history_id == last.history_id
        assert active.adapter_version == last.adapter_version
        assert last.previous_version == first.adapter_version
        assert first.history_id is not None
        assert first.history_id != last.history_id


def test_the_history_entry_keeps_no_secret_of_the_process(projection: ProductProjection) -> None:
    secret = "s3cr3t-value-of-the-process"  # noqa: S105 - a stand-in for a value of the process.
    projection.install_adapter_version(
        new_sample_version("1.0.0"),
        stored_source=sample_stored_source("1.0.0"),
        actor=ADMIN,
        reason=f"install with {secret}",
        source=InstallSource(kind="adapter-source", details={"address": f"https://example.test/{secret}"}),
        secrets=(secret,),
        now=T0,
    )
    install_sample(projection, "1.1.0", now=T0 + timedelta(hours=1))

    projection.install_adapter_version(
        new_sample_version("1.0.0"),
        stored_source=sample_stored_source("1.0.0"),
        actor=ADMIN,
        reason=f"back {secret}",
        source=_SOURCE,
        secrets=(secret,),
        now=T0 + timedelta(hours=2),
    )

    entries = projection.read_adapter_history(SAMPLE).items
    assert all(secret not in str(entry.reason) and secret not in str(entry.source) for entry in entries)
    assert str(entries[0].reason).startswith("back ")


def test_the_names_of_the_adapters_are_listed_by_page_in_byte_order(projection: ProductProjection) -> None:
    """The read of `GET /adapters` and `GET /adapters/{name}`: one name per adapter, on SQLite and PostgreSQL."""
    for name, versions in (("sample", ("1.0.0", "1.1.0")), ("alpha", ("1.0.0",)), ("zeta", ("1.0.0", "1.1.0"))):
        for version in versions:
            new = new_sample_version(version).model_copy(update={"adapter_name": name})
            projection.install_adapter_version(
                new,
                stored_source=sample_stored_source(version),
                actor=ADMIN,
                reason=f"install {name} {version}",
                source=_SOURCE,
                now=T0,
            )

    first = projection.list_adapter_overviews(limit=2)
    second = projection.list_adapter_overviews(limit=2, after="sample")
    one = projection.list_adapter_overviews(name="sample")
    none_after = projection.list_adapter_overviews(name="sample", after="sample")

    assert ([item.name for item in first.items], first.has_more) == (["alpha", "sample"], True)
    assert ([item.name for item in second.items], second.has_more) == (["zeta"], False)
    assert ([item.name for item in one.items], one.has_more) == (["sample"], False)
    assert (none_after.items, none_after.has_more) == ((), False)
