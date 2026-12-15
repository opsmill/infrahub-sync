"""Behavioral contract for the shared ``configs`` application service.

The service is the layer both interfaces call. What is asserted here is therefore what the
CLI and the Python API are each forbidden to re-decide: which sync configuration is persisted, which
error family a failure belongs to, and the order findings arrive in.
"""

from __future__ import annotations

import inspect
import json
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest
from pydantic import ValidationError

from infrahub_sync.configuration import (
    SyncConfiguration,
    ValidationFinding,
)
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS, DestinationSchemaReadError
from infrahub_sync.configuration.models import safe_pointer_component
from infrahub_sync.configuration.schema_validation import DestinationSchemaOptions
from infrahub_sync.configuration.validation import collect_findings
from infrahub_sync.execution import MIN_SECRET_LENGTH, REDACTED, collect_secret_values
from infrahub_sync.product_store import configs as configs_service
from infrahub_sync.product_store import local_product_projection
from infrahub_sync.product_store import store as product_store_store
from tests.configuration.validation_configurations import (
    DESTINATION_CREDENTIAL,
    SOURCE_CREDENTIAL,
    configuration_data,
    credential_configuration_data,
    sync_configuration,
)
from tests.declaration_sources import InMemoryDeclarationSource, use_adapter_code
from tests.helpers.stored_credentials import create_stored_credential_names

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from typing import NoReturn

    from infrahub_sync.product_store import ProductProjection


def _store(tmp_path: Path) -> ProductProjection:
    root = tmp_path / "product-cache"
    root.mkdir()
    projection = local_product_projection(root)
    # The store holds the two credentials that the shared sync configuration names, so registration accepts it.
    create_stored_credential_names(projection, SOURCE_CREDENTIAL, DESTINATION_CREDENTIAL)
    return projection


def _registered_configuration_count(root: Path) -> int:
    """Count registry rows directly, so 'persisted nothing' is read off the durable store."""
    database = root / "product-records.sqlite3"
    if not database.exists():
        return 0
    connection = sqlite3.connect(database)
    try:
        rows = connection.execute(
            "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'configurations'"
        ).fetchone()
        if rows[0] == 0:
            return 0
        return int(connection.execute("SELECT count(*) FROM configurations").fetchone()[0])
    finally:
        connection.close()


def _invalid_configuration_data() -> dict[str, Any]:
    """Return a sync configuration with two independent, unrelated defects."""
    data = credential_configuration_data()
    data["configuration"]["source"]["settings"]["url"] = "netbox.example.test"
    data["configuration"]["destination"]["settings"]["bogus_dest"] = "x"
    return data


def test_register_returns_the_configuration_and_its_first_version(tmp_path: Path) -> None:
    projection = _store(tmp_path)

    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)

    assert registered.version.registry_version == 1
    assert registered.configuration.config_id == registered.version.config_id
    stored = local_product_projection(tmp_path / "product-cache").lookup_configuration_version(
        registered.version.config_id, 1
    )
    assert stored.value is not None
    assert stored.value.configuration_checksum == registered.version.configuration_checksum


def test_register_refuses_an_invalid_configuration_and_persists_nothing(tmp_path: Path) -> None:
    projection = _store(tmp_path)

    with pytest.raises(configs_service.ConfigsValidationError) as raised:
        configs_service.register(sync_configuration=_invalid_configuration_data(), projection=projection)

    assert raised.value.family == "validation"
    codes = [finding.code for finding in raised.value.findings]
    assert "endpoint-not-absolute" in codes
    assert "undeclared-setting" in codes
    assert _registered_configuration_count(tmp_path / "product-cache") == 0


def test_a_warning_only_configuration_registers_and_reports_its_warnings(tmp_path: Path) -> None:
    # Errors prevent execution; warnings do not. A sync configuration whose only findings are
    # warnings registers, versions, and validates error-free through the whole service.
    projection = _store(tmp_path)
    data = credential_configuration_data()
    data["omissions"] = [{"kind": "InfraDevice", "fields": ["serial_number"]}]
    changed = credential_configuration_data()
    changed["omissions"] = [{"kind": "InfraDevice"}]

    registered = configs_service.register(sync_configuration=data, projection=projection)
    versioned = configs_service.create_version(
        config_id=registered.configuration.config_id,
        sync_configuration=changed,
        projection=projection,
    )
    report = configs_service.validate(
        config_id=registered.configuration.config_id,
        registry_version=registered.version.registry_version,
        projection=projection,
    )

    assert versioned.created
    assert versioned.version.registry_version == 2
    assert [(finding.code, finding.severity, finding.location) for finding in report.findings] == [
        ("intentional-omission", "warning", "/omissions/0"),
    ]


def test_create_version_is_idempotent_for_an_identical_configuration(tmp_path: Path) -> None:
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)

    repeated = configs_service.create_version(
        config_id=registered.version.config_id,
        sync_configuration=credential_configuration_data(),
        projection=projection,
    )

    assert repeated.created is False
    assert repeated.version.registry_version == 1


def test_create_version_allocates_the_next_ordinal_for_new_content(tmp_path: Path) -> None:
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)
    changed = credential_configuration_data()
    changed["configuration"]["source"]["settings"]["url"] = "https://second.netbox.test"

    added = configs_service.create_version(
        config_id=registered.version.config_id,
        sync_configuration=changed,
        projection=projection,
    )

    assert added.created is True
    assert added.version.registry_version == 2


def test_create_version_refuses_an_unregistered_configuration(tmp_path: Path) -> None:
    with pytest.raises(configs_service.ConfigsNotFoundError) as raised:
        configs_service.create_version(
            config_id="20260808T1200-aaaaaaaa",
            sync_configuration=credential_configuration_data(),
            projection=_store(tmp_path),
        )

    assert raised.value.family == "not-found"


def test_validate_reports_every_defect_of_a_registered_version_in_sorted_order(tmp_path: Path) -> None:
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)
    # A registered sync configuration was valid when it was registered; re-validating it against a
    # different adapter set is the whole reason this surface exists.
    report = configs_service.validate(
        config_id=registered.version.config_id,
        registry_version=1,
        projection=projection,
        declarations=InMemoryDeclarationSource(),
    )

    assert [(finding.code, finding.location) for finding in report.findings] == [
        ("missing-adapter", "/configuration/destination"),
        ("missing-adapter", "/configuration/source"),
    ]
    assert report.configuration_checksum == registered.version.configuration_checksum


def test_validate_reports_no_findings_for_a_still_valid_version(tmp_path: Path) -> None:
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)

    report = configs_service.validate(
        config_id=registered.version.config_id,
        registry_version=1,
        projection=projection,
    )

    assert report.findings == ()
    assert PACKAGED_DECLARATIONS.names()  # the declarations of the Sync package were in play


def test_validate_refuses_an_unregistered_version(tmp_path: Path) -> None:
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)

    with pytest.raises(configs_service.ConfigsNotFoundError) as raised:
        configs_service.validate(
            config_id=registered.version.config_id,
            registry_version=7,
            projection=projection,
        )

    assert raised.value.family == "not-found"


def test_unparseable_configuration_content_is_a_request_refusal(tmp_path: Path) -> None:
    with pytest.raises(configs_service.ConfigsRequestError) as raised:
        configs_service.register(sync_configuration={"format_version": 99}, projection=_store(tmp_path))

    assert raised.value.family == "request"


def test_the_error_vocabulary_is_one_closed_family_set() -> None:
    families = {
        subclass.family
        for subclass in (
            configs_service.ConfigsRequestError,
            configs_service.ConfigsValidationError,
            configs_service.ConfigsNotFoundError,
            configs_service.ConfigsStorageError,
        )
    }

    assert families == {"request", "validation", "not-found", "storage"}
    assert all(
        issubclass(subclass, configs_service.ConfigsError)
        for subclass in (
            configs_service.ConfigsRequestError,
            configs_service.ConfigsValidationError,
            configs_service.ConfigsNotFoundError,
            configs_service.ConfigsStorageError,
        )
    )
    assert configs_service.describe(configs_service.ConfigsNotFoundError("gone"), ()) == "not-found: gone"


# --- Registry reads ---------------------------------------------------------------------
#
# The rows below are chosen so raw insertion order disagrees with the declared listing order
# on both halves of the ORDER BY. ``created_at`` is server-generated, so on an append-only
# table insertion order always equals timestamp order and a missing ORDER BY would pass
# trivially: the clock is therefore controlled so two rows share one ``created_at`` (only the
# ``config_id`` tiebreak separates them) and a third row is registered last with the earliest
# timestamp (only ordering by ``created_at`` puts it first).
_OUT_OF_ORDER_REGISTRATIONS: tuple[tuple[str, datetime], ...] = (
    ("config-b", datetime(2026, 8, 8, 12, 30, tzinfo=UTC)),
    ("config-a", datetime(2026, 8, 8, 12, 30, tzinfo=UTC)),
    ("config-z", datetime(2026, 8, 8, 12, 0, tzinfo=UTC)),
)


def _register_out_of_order(projection: ProductProjection, monkeypatch: pytest.MonkeyPatch) -> None:
    """Register the rows above through the service, with generated IDs and clock pinned."""
    ids = iter([config_id for config_id, _ in _OUT_OF_ORDER_REGISTRATIONS])
    clock = iter([created_at for _, created_at in _OUT_OF_ORDER_REGISTRATIONS])
    monkeypatch.setattr(product_store_store, "_generate_config_id", lambda: next(ids))
    monkeypatch.setattr(product_store_store, "datetime", SimpleNamespace(now=lambda tz: next(clock)))  # noqa: ARG005
    for config_id, _ in _OUT_OF_ORDER_REGISTRATIONS:
        configs_service.register(sync_configuration=credential_configuration_data(config_id), projection=projection)


def test_list_configs_returns_every_configuration_newest_first_with_a_config_id_tiebreak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every registered configuration exactly once, in the one declared deterministic order."""
    projection = _store(tmp_path)
    _register_out_of_order(projection, monkeypatch)

    listed = configs_service.list_configs(projection=projection)

    assert [(summary.config_id, summary.created_at) for summary in listed.items] == [
        ("config-b", datetime(2026, 8, 8, 12, 30, tzinfo=UTC)),
        ("config-a", datetime(2026, 8, 8, 12, 30, tzinfo=UTC)),
        ("config-z", datetime(2026, 8, 8, 12, 0, tzinfo=UTC)),
    ]
    assert listed.has_more is False
    # Order determinism: a re-read of the same store returns the identical sequence.
    assert configs_service.list_configs(projection=projection) == listed


def test_get_config_and_list_versions_return_one_configurations_own_records(tmp_path: Path) -> None:
    """The summary and the version lineage, newest first, scoped to the requested ID.

    A second, unrelated configuration is registered into the same store so an unscoped read
    would be caught leaking its rows.
    """
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)
    changed = credential_configuration_data()
    changed["configuration"]["source"]["settings"]["url"] = "https://second.netbox.test"
    added = configs_service.create_version(
        config_id=registered.version.config_id,
        sync_configuration=changed,
        projection=projection,
    )
    unrelated = configs_service.register(
        sync_configuration=_renamed_configuration_data("unrelated"), projection=projection
    )

    summary = configs_service.get_config(
        config_id=registered.version.config_id,
        projection=projection,
    )
    versions = configs_service.list_versions(
        config_id=registered.version.config_id,
        projection=projection,
    )

    # The registration response was read before version 2 existed; only ``latest_version`` moved.
    assert summary == registered.configuration.model_copy(update={"latest_version": 2})
    assert [(version.registry_version, version.configuration_checksum) for version in versions.items] == [
        (2, added.version.configuration_checksum),
        (1, registered.version.configuration_checksum),
    ]
    assert unrelated.version.config_id not in {version.config_id for version in versions.items}


def test_get_version_on_a_missing_configuration_names_the_configuration_as_absent(tmp_path: Path) -> None:
    """The first half of the AR3 distinction: no such configuration at all."""
    with pytest.raises(configs_service.ConfigsNotFoundError) as raised:
        configs_service.get_version(
            config_id="missing-configuration",
            registry_version=1,
            projection=_store(tmp_path),
        )

    assert raised.value.family == "not-found"
    assert raised.value.reason == "configuration-not-found"


def test_get_version_on_a_missing_version_is_distinct_from_a_missing_configuration(tmp_path: Path) -> None:
    """The second half: the configuration exists and the version does not.

    The store's own lookup blends both cases into one "configuration-version-not-found"
    reason, so the service looks the configuration up first (deletion does not exist, so the
    two-step read is race-safe) and the two absences surface as distinct machine-readable
    values -- what service-boundary later maps to two different status codes.
    """
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)

    with pytest.raises(configs_service.ConfigsNotFoundError) as missing_version:
        configs_service.get_version(
            config_id=registered.version.config_id,
            registry_version=7,
            projection=projection,
        )
    with pytest.raises(configs_service.ConfigsNotFoundError) as missing_configuration:
        configs_service.get_version(
            config_id="missing-configuration",
            registry_version=7,
            projection=projection,
        )

    assert missing_version.value.family == "not-found"
    assert missing_version.value.reason == "configuration-version-not-found"
    assert missing_version.value.reason != missing_configuration.value.reason


# The two reads whose store queries return a tuple, so a missing configuration's natural
# defect is a silent empty result -- indistinguishable from a real answer about a registered
# configuration with no rows to show.
_MISSING_CONFIGURATION_READS: tuple[tuple[str, Callable[[ProductProjection], object]], ...] = (
    (
        "get_config",
        lambda projection: configs_service.get_config(
            config_id="missing-configuration",
            projection=projection,
        ),
    ),
    (
        "list_versions",
        lambda projection: configs_service.list_versions(
            config_id="missing-configuration",
            projection=projection,
        ),
    ),
)


@pytest.mark.parametrize("call", [pytest.param(call, id=name) for name, call in _MISSING_CONFIGURATION_READS])
def test_a_read_of_a_missing_configuration_refuses_rather_than_answering_empty(
    tmp_path: Path,
    call: Callable[[ProductProjection], object],
) -> None:
    with pytest.raises(configs_service.ConfigsNotFoundError) as raised:
        call(_store(tmp_path))

    assert raised.value.family == "not-found"
    assert raised.value.reason == "configuration-not-found"


def test_get_version_round_trips_the_registered_content_and_checksum(tmp_path: Path) -> None:
    """A read returns exactly what registration reported -- field equality, not "no error"."""
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)

    stored = configs_service.get_version(
        config_id=registered.version.config_id,
        registry_version=1,
        projection=projection,
    )

    assert stored.declared_content == registered.version.declared_content
    assert stored.configuration_checksum == registered.version.configuration_checksum
    assert stored == registered.version


# A value of the wrong type entirely, annotated ``Any`` so the calls below type-check. That is
# the only way it reaches the service: a caller's own defect that got past static checking.
_WRONG_TYPED_VALUE: Any = object()

_WRONG_TYPED_CALLS: tuple[tuple[str, Callable[[ProductProjection], object]], ...] = (
    (
        "validate-config-id",
        lambda projection: configs_service.validate(
            config_id=_WRONG_TYPED_VALUE,
            registry_version=1,
            projection=projection,
        ),
    ),
    (
        "validate-registry-version",
        lambda projection: configs_service.validate(
            config_id="c",
            registry_version=_WRONG_TYPED_VALUE,
            projection=projection,
        ),
    ),
    (
        "create-version-config-id",
        lambda projection: configs_service.create_version(
            config_id=_WRONG_TYPED_VALUE,
            sync_configuration=credential_configuration_data(),
            projection=projection,
        ),
    ),
    (
        "get-config-config-id",
        lambda projection: configs_service.get_config(
            config_id=_WRONG_TYPED_VALUE,
            projection=projection,
        ),
    ),
    (
        "list-versions-config-id",
        lambda projection: configs_service.list_versions(
            config_id=_WRONG_TYPED_VALUE,
            projection=projection,
        ),
    ),
    (
        "get-version-config-id",
        lambda projection: configs_service.get_version(
            config_id=_WRONG_TYPED_VALUE,
            registry_version=1,
            projection=projection,
        ),
    ),
    (
        "get-version-registry-version",
        lambda projection: configs_service.get_version(
            config_id="c",
            registry_version=_WRONG_TYPED_VALUE,
            projection=projection,
        ),
    ),
)


@pytest.mark.parametrize("call", [pytest.param(call, id=name) for name, call in _WRONG_TYPED_CALLS])
def test_a_wrong_typed_identifier_is_the_callers_input_and_not_the_store(
    tmp_path: Path,
    call: Callable[[ProductProjection], object],
) -> None:
    """A wrong-typed identifier must not send an operator to look at their own disk.

    Unguarded, the value is handed to SQLite as a query parameter and comes back as
    ``sqlite3.ProgrammingError``, which the boundary can only read as ``storage``. The store
    here is real, writable and healthy, so ``storage`` is a false report about it: the defect is
    in the call.
    """
    with pytest.raises(configs_service.ConfigsError) as raised:
        call(_store(tmp_path))

    assert raised.value.family == "request"


def test_a_well_typed_identifier_still_gets_the_stores_own_answer(tmp_path: Path) -> None:
    """The type guard checks the type and nothing else, so absence is still the store's verdict."""
    with pytest.raises(configs_service.ConfigsNotFoundError) as raised:
        configs_service.validate(config_id="c", registry_version=1, projection=_store(tmp_path))

    assert raised.value.family == "not-found"


# --- One error boundary, so the declared vocabulary is total -----------------------------
#
# What is asserted below is the property, not a list of known escapes: any exception leaving
# a public service operation is a ConfigsError from the declared vocabulary. Wherever a real
# failure is available it is caused for real - a registry file that is not a database -
# because this defect
# class survived two adversarial reviews on tests that only ever faked the raise, and a faked
# raise cannot see which base class production code actually catches. Only the unforeseen
# arm, which by definition no real dependency reaches, is driven by a monkeypatched raise.

_DECLARED_FAMILIES = frozenset(
    {"request", "validation", "not-found", "name-in-use", "adapter-version", "claim-lost", "storage", "internal"}
)

# The text helpers on the service's public surface. Each transforms text the service itself
# produced - or answers which rule governs one field of it - takes no store and no path, and
# is what an interface calls to render a refusal that already exists, so a family label on one
# would name nothing. Every other public function is an operation and must carry the boundary.
_TEXT_HELPERS = frozenset(
    {
        "describe",
        "is_closed_vocabulary_field",
        "redact_finding",
        "redact_message",
        "redact_pointer",
        "redact_public_field",
    }
)


class _UnforeseenError(Exception):
    """A dependency failure no arm in the service names, standing in for the ones nobody has met."""


def _raise_unforeseen(*args: object, **kwargs: object) -> object:
    del args, kwargs
    msg = "Zq7"
    raise _UnforeseenError(msg)


def _corrupt_registry(tmp_path: Path) -> ProductProjection:
    """Return an opened projection whose registry file is no longer a database."""
    root = tmp_path / "product-cache"
    root.mkdir()
    projection = local_product_projection(root)
    (root / "product-records.sqlite3").write_bytes(b"this file is not a database\n")
    return projection


_ENTRY_POINTS: tuple[tuple[str, Callable[[ProductProjection], object]], ...] = (
    (
        "register",
        lambda projection: configs_service.register(
            sync_configuration=credential_configuration_data(), projection=projection
        ),
    ),
    (
        "create_version",
        lambda projection: configs_service.create_version(
            config_id="c",
            sync_configuration=credential_configuration_data(),
            projection=projection,
        ),
    ),
    (
        "validate",
        lambda projection: configs_service.validate(config_id="c", registry_version=1, projection=projection),
    ),
    ("list_configs", lambda projection: configs_service.list_configs(projection=projection)),
    ("get_config", lambda projection: configs_service.get_config(config_id="c", projection=projection)),
    ("list_versions", lambda projection: configs_service.list_versions(config_id="c", projection=projection)),
    (
        "get_version",
        lambda projection: configs_service.get_version(
            config_id="c",
            registry_version=1,
            projection=projection,
        ),
    ),
)


@pytest.mark.parametrize("call", [pytest.param(call, id=name) for name, call in _ENTRY_POINTS])
def test_a_corrupt_registry_file_is_a_storage_refusal(
    tmp_path: Path, call: Callable[[ProductProjection], object]
) -> None:
    # A real failure, and a cheap one: the registry is replaced after the store opened it, so
    # every *query* raises sqlite3.DatabaseError. The arms around each store call name the
    # store's own error types, so all three operations handed the caller a raw sqlite3
    # traceback.
    with pytest.raises(configs_service.ConfigsStorageError) as raised:
        call(_corrupt_registry(tmp_path))

    assert raised.value.family == "storage"


def test_a_failing_text_helper_leaves_a_public_operation_inside_the_declared_vocabulary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The one place a monkeypatched raise is the right tool: this drives the *unforeseen* arm,
    # and an exception type the service has never met is by definition one no real dependency
    # raises today. Every other failure in this section is caused for real.
    monkeypatch.setattr(configs_service, "parse_sync_configuration", _raise_unforeseen)

    with pytest.raises(configs_service.ConfigsError) as raised:
        configs_service.register(sync_configuration=credential_configuration_data(), projection=_store(tmp_path))

    assert raised.value.family in _DECLARED_FAMILIES
    # The documented default: neither the caller's input nor the store, and it says so rather
    # than sending an operator to check a disk over a defect in this service.
    assert raised.value.family == "internal"


def _raise_interrupt(*args: object, **kwargs: object) -> object:
    del args, kwargs
    raise KeyboardInterrupt


class _InterruptingProjection:
    """A projection whose every operation raises the interrupt the boundary must not catch."""

    def __getattr__(self, _name: str) -> Callable[..., object]:
        return _raise_interrupt


def test_an_interrupt_is_not_caught_by_the_error_boundary() -> None:
    # The boundary catches Exception, never BaseException, so an interrupt reaches the
    # interpreter instead of being reported as a registry refusal. Widening it would swallow
    # Ctrl-C and SystemExit, which is the decision the run boundary already made explicitly,
    # and nothing else here would notice.
    with pytest.raises(KeyboardInterrupt):
        configs_service.register(
            sync_configuration=credential_configuration_data(), projection=cast("Any", _InterruptingProjection())
        )


def _public_service_functions() -> dict[str, Any]:
    """Return every function the service module itself exposes without a leading underscore."""
    return {
        name: value
        for name, value in vars(configs_service).items()
        if not name.startswith("_") and inspect.isfunction(value) and value.__module__ == configs_service.__name__
    }


def test_every_public_service_operation_carries_the_error_boundary() -> None:
    # The general claim, checked structurally rather than case by case, so coverage is not four
    # names kept in step by hand. A public operation added later without the boundary fails
    # here, and the only way past is to call it a text helper and say why.
    public = _public_service_functions()
    guarded = set(configs_service._GUARDED_OPERATIONS)

    assert guarded <= set(public)
    assert set(public) - guarded == _TEXT_HELPERS
    assert guarded == {
        "create_version",
        "get_config",
        "get_version",
        "list_configs",
        "list_versions",
        "check_configuration",
        "register",
        "validate",
    }


def _refusal_types(root: type[configs_service.ConfigsError]) -> set[type[configs_service.ConfigsError]]:
    """Return every refusal type the service module defines below `root`, however nested."""
    direct = {subclass for subclass in root.__subclasses__() if subclass.__module__ == configs_service.__name__}
    return direct | {nested for subclass in direct for nested in _refusal_types(subclass)}


def test_every_refusal_type_the_service_defines_carries_a_documented_family() -> None:
    # The closed-family-set test above names its four types, so it cannot notice a fifth. This
    # one enumerates, so a family added to the module without a documented name fails here.
    families = {subclass.family for subclass in _refusal_types(configs_service.ConfigsError)}

    assert families == _DECLARED_FAMILIES


# Two pointers whose only difference is a component that is itself a current credential value.
# Redaction replaces exactly that component, which is the shape in which a lossy pointer
# transformation can collapse two separate declared defects into one reported finding.
_COLLIDING_SECRETS = ("alpha", "beta")

_POINTER_BOUND = 256


def _settings_finding(component: str) -> ValidationFinding:
    """Build one finding whose pointer ends in `component` and whose message quotes it."""
    return ValidationFinding(
        code="undeclared-setting",
        severity="error",
        location=f"/configuration/source/settings/{component}",
        message=f"setting {component}",
    )


def test_two_pointers_that_redact_alike_stay_distinguishable() -> None:
    """Redaction is lossy, so it obeys the rule truncation obeys: no two pointers collapse into one.

    The core's invariant is intact either way — dedup and precedence run in `collect_findings`,
    before redaction — so what breaks here is the operator's ability to tell two reported
    defects apart at the presentation boundary, which is the same failure truncation had.
    """
    first, second = (
        configs_service.redact_finding(_settings_finding(name), _COLLIDING_SECRETS) for name in _COLLIDING_SECRETS
    )

    assert first.location != second.location
    assert first != second
    for finding, collected in zip((first, second), _COLLIDING_SECRETS):
        assert collected not in finding.location
        assert finding.location.startswith("/configuration/source/settings/***")
        # Still a pointer the field's own grammar accepts, which is what redacting a component
        # at a time buys and what appending anything to the result could otherwise cost.
        assert ValidationFinding.model_validate(finding.model_dump()) == finding


def test_a_redacted_pointer_is_distinguished_by_its_path_not_by_its_secret() -> None:
    """The distinguishing tag is bound to the pointer, so it is not a fingerprint of a value.

    One credential value at two declared paths must not produce one tag: a value-only tag is
    the same wherever that value appears, in any report, and can be joined against a table of
    hashed candidate values.
    """
    collected = "alpha"

    source = configs_service.redact_pointer(f"/configuration/source/settings/{collected}", [collected])
    destination = configs_service.redact_pointer(f"/configuration/destination/settings/{collected}", [collected])

    assert source.removeprefix("/configuration/source") != destination.removeprefix("/configuration/destination")


def test_a_redacted_pointer_stays_inside_the_pointer_bound() -> None:
    """Whatever redaction appends is inside the bound the pointer field enforces."""
    collected = "alpha"
    location = "/" + "a" * 200 + f"/{collected}/" + "b" * 40

    redacted = configs_service.redact_pointer(location, [collected])

    assert len(redacted) <= _POINTER_BOUND
    assert ValidationFinding(code="undeclared-setting", severity="error", location=redacted, message="x")


def test_a_redacted_pointer_cut_on_an_escape_is_still_a_legal_pointer() -> None:
    """The re-applied bound can separate a "~" from the character that completes it.

    Redaction rebuilds the pointer and then re-applies the field's own 256-character bound, and
    that second cut lands wherever the shortened text puts it. Here it falls on the "~" of a
    "~1" escape, so without dropping the orphaned "~" the returned pointer is one the finding
    grammar refuses — a pydantic error at both interfaces instead of a redacted result. The
    offsets are chosen so a legal input pointer produces exactly that cut.
    """
    collected = "abcdef"
    location = f"/{collected}/" + "a" * 239 + "~1" + "z" * 5

    assert _accepts(location)

    redacted = configs_service.redact_pointer(location, [collected])

    assert collected not in redacted
    assert len(redacted) <= _POINTER_BOUND
    assert _accepts(redacted)


def test_an_unredacted_pointer_is_returned_unchanged() -> None:
    """Nothing is appended when nothing was replaced: only a lossy pass needs a tag."""
    location = "/configuration/source/settings/url"

    assert configs_service.redact_pointer(location, ["alpha"]) == location


# A pointer component is an *escaped* declared key: "~0" stands for a literal "~" and "~1" for
# a literal "/". The cases below are the ones that separate redacting the key from redacting
# the escaped text of the key.
_TILDE_KEY = "x~abcdefg"
_SLASH_KEY = "a/babcde"


def _escaped(key: str) -> str:
    """Return one declared key in the escaped form a pointer component actually carries."""
    return safe_pointer_component(key)


def _accepts(location: str) -> bool:
    """Return whether the pointer field's own grammar accepts `location`."""
    try:
        ValidationFinding(code="undeclared-setting", severity="error", location=location, message="x")
    except ValidationError:
        return False
    return True


@pytest.mark.parametrize(
    ("key", "collected"),
    [
        pytest.param(_TILDE_KEY, "0abcde", id="escaped-tilde"),
        pytest.param(_SLASH_KEY, "1babcd", id="escaped-slash"),
    ],
)
def test_a_collected_value_cannot_orphan_an_escape_in_a_pointer(key: str, collected: str) -> None:
    """A collected value that overlaps an escape must not leave a "~" the grammar refuses.

    "0abcde" and "1babcd" only appear in the *escaped* text of the key, straddling the escape's
    "~" and the character that completes it. Replacing there consumes the completing character
    and orphans the "~", so the pointer is refused — which raises a pydantic error at both
    interfaces instead of returning a result. The value is not in the declared key at all, so
    the correct answer is that nothing is replaced.
    """
    location = f"/configuration/source/settings/{_escaped(key)}"

    redacted = configs_service.redact_pointer(location, [collected])

    assert _accepts(redacted)
    assert redacted == location


def test_a_collected_value_containing_a_separator_is_redacted_from_the_key() -> None:
    """A value is matched against the declared key, not against the key's escaped text.

    A credential value carrying "/" or "~" is invisible in the escaped form, so redacting the
    escaped text leaves it in the report. Redacting the key catches it, and re-escaping
    afterwards keeps the result a legal pointer.
    """
    collected = "w/secret1"
    location = f"/configuration/source/settings/{_escaped('pw/secret123')}"

    redacted = configs_service.redact_pointer(location, [collected])

    assert collected not in redacted
    assert _accepts(redacted)
    assert redacted.startswith("/configuration/source/settings/p***23")


def test_a_collected_value_spanning_a_component_boundary_is_not_replaced() -> None:
    """The "/" between two components is structure, not declared content.

    No declared key contains it, so a value that only appears across the boundary is not a
    value the pointer discloses, and the pointer is returned untouched.
    """
    location = "/configuration/foo/barbaz"

    assert configs_service.redact_pointer(location, ["oo/barba"]) == location


def test_a_pointer_carrying_escaped_separators_is_returned_unchanged() -> None:
    """A key holding both escapes and no collected value comes back byte-identical."""
    location = f"/configuration/source/settings/{_escaped('a~1b/c')}"

    assert location == "/configuration/source/settings/a~01b~1c"
    assert configs_service.redact_pointer(location, ["nosecrethere"]) == location


# ``_add_url_userinfo`` collects a credential in "user:password" form, so a colon is part of
# the most common collected-secret shape there is. ``safe_pointer_component`` writes ":" as
# "\u003a", and that escaped text — not the declared key — is what the emitted pointer carries.
_USERINFO_SHAPED_KEY = "adm:pw"

# Every declared key whose escaped form differs from the key itself, so a redaction pass that
# matches against the escaped text misses the value the key holds.
_ESCAPED_SECRET_KEYS = (
    pytest.param("adm:pw", id="colon"),
    pytest.param("adm;pw", id="semicolon"),
    pytest.param("adm\\pw", id="backslash"),
    pytest.param("adm\tpw", id="tab"),
    pytest.param("adm\npw", id="newline"),
    pytest.param("adm\rpw", id="carriage-return"),
    pytest.param("adm/pw", id="slash"),
    pytest.param("adm~pw", id="tilde"),
    pytest.param("adm\x01pw", id="control-character"),
)


def test_a_userinfo_shaped_secret_is_redacted_from_the_key_it_escapes_into() -> None:
    """The most common collected-secret shape is the one the escaped text hides.

    ``_add_url_userinfo`` collects "user:password", ``safe_pointer_component`` writes the colon
    as "\u003a", and matching against that text never finds the value. The declared key is
    fully recoverable from the emitted pointer, in a mechanism whose docstring says it redacts
    the declared keys a pointer quotes.
    """
    location = f"/configuration/source/settings/{_escaped(_USERINFO_SHAPED_KEY)}"

    redacted = configs_service.redact_pointer(location, [_USERINFO_SHAPED_KEY])

    assert redacted != location
    assert _USERINFO_SHAPED_KEY not in redacted
    assert _escaped(_USERINFO_SHAPED_KEY) not in redacted
    assert redacted.startswith("/configuration/source/settings/***")
    assert _accepts(redacted)


@pytest.mark.parametrize("key", _ESCAPED_SECRET_KEYS)
def test_a_secret_the_escape_table_hides_is_still_redacted(key: str) -> None:
    """Every entry in the escape table, not only the two separators, is inverted for matching."""
    location = f"/configuration/source/settings/{_escaped(key)}"

    redacted = configs_service.redact_pointer(location, [key])

    assert redacted != location
    assert _escaped(key) not in redacted
    assert redacted.startswith("/configuration/source/settings/***")
    assert _accepts(redacted)


# A finding *message* quotes the same declared key the pointer does, and quotes it escaped. Two
# producers write it, in two different encodings, so the property below is asserted against the
# forms spelled out here rather than against either producer's output.
_MESSAGE_PRODUCER_CODES = frozenset({"undeclared-setting", "adapter-validator-finding"})


def _tree_forms(key: str) -> tuple[str, ...]:
    """Every form the core can write one declared key as, derived independently of redaction.

    The declared key itself; the escaped pointer component ``_bounded_location`` embeds; and
    that escaped text run through ``json.dumps`` the way ``_render_setting_name_list`` runs it,
    which doubles every backslash. Built here from the core's own escaping function and the
    standard library, so weakening the redaction side cannot weaken what is asserted.
    """
    escaped = safe_pointer_component(key)
    return (key, escaped, json.dumps(escaped, ensure_ascii=True)[1:-1])


def _findings_for_declared_key(key: str) -> tuple[ValidationFinding, ...]:
    """Return two findings whose messages hold `key`, declared as a setting name, in two encodings.

    Two, and deliberately two, because they are the two encodings a message is written in: the
    core's finding for an undeclared setting, whose message renders the escaped name through
    ``json.dumps``; and a finding as an adapter-owned validator writes one, whose message embeds
    the escaped pointer directly. No check of the core embeds a pointer built from a declared
    key since the reference walk was removed (spec 027), so the second finding is built here,
    in the form such a validator returns.
    """
    data = configuration_data()
    data["configuration"]["source"]["settings"][key] = 1
    pointer = f"/configuration/source/settings/{safe_pointer_component(key)}"
    from_a_validator = ValidationFinding(
        code="adapter-validator-finding",
        severity="error",
        location=pointer,
        message=f"{pointer} is not a setting this adapter reads",
    )
    return (*collect_findings(sync_configuration(data), declarations=PACKAGED_DECLARATIONS), from_a_validator)


@pytest.mark.parametrize("key", _ESCAPED_SECRET_KEYS)
def test_a_secret_the_escape_table_hides_is_redacted_from_the_message_too(key: str) -> None:
    """No collected value survives in a finding's message in any form the core writes it as.

    The pointer is matched escape-aware and the message was not, so the same declared key the
    pointer hardening exists for walked through the message on the same output line — and a
    message reaches CLI stdout, the abort log, ``ConfigsError.message`` and every returned
    finding. Asserted as the property over the whole escape table and both encodings, not as
    the two shapes that were found.
    """
    findings = _findings_for_declared_key(key)

    redacted = [configs_service.redact_finding(finding, [key]) for finding in findings]

    # Not vacuous: both producers really ran, so neither encoding is missing from the sample.
    assert {finding.code for finding in findings} == _MESSAGE_PRODUCER_CODES
    for finding in redacted:
        for form in _tree_forms(key):
            assert form not in finding.message
            assert form not in finding.location
        assert ValidationFinding.model_validate(finding.model_dump()) == finding


def test_the_two_validation_message_producers_each_write_a_different_encoding() -> None:
    """The sample the property runs over really contains both encodings, spelled apart.

    Guards the parametrised test above from passing because one producer stopped embedding the
    key at all: the escaped form and the JSON-doubled form differ for a key holding a colon,
    and each is present in exactly the message that produces it.

    Two *validation* message producers, which is not the producer set. Nothing here bounds how
    many renderers the core has; :func:`redact_message` records the two that are known to sit
    outside what matching covers.
    """
    _, escaped, json_doubled = _tree_forms(_USERINFO_SHAPED_KEY)
    messages = {finding.code: finding.message for finding in _findings_for_declared_key(_USERINFO_SHAPED_KEY)}

    assert escaped != json_doubled
    assert escaped in messages["adapter-validator-finding"]
    assert json_doubled in messages["undeclared-setting"]


def test_a_message_form_is_replaced_before_any_shorter_form_contained_in_it() -> None:
    """The order the forms come back in is part of the mechanism, not a detail of the sort.

    Two collected values can share a prefix — "user:password" and "user:passwor" both reach
    ``_add_url_userinfo`` from two endpoint variables that differ by one character — and each
    is written into a message in the same encodings. Replacing the shorter one first leaves the
    tail of the longer one on the line, in every encoding at once, so the forms are returned
    longest-first the way ``collect_secret_values`` returns the values themselves.
    """
    longer, shorter = "abc:def", "abc:de"
    text = f'setting "{safe_pointer_component(longer)}" and {longer} is undeclared'

    redacted = configs_service.redact_message(text, (longer, shorter))

    # Not vacuous: the shorter value is a real collection target and a prefix of the longer one.
    assert len(shorter) >= MIN_SECRET_LENGTH
    assert longer.startswith(shorter)
    assert redacted == f'setting "{REDACTED}" and {REDACTED} is undeclared'


def test_the_shipped_collector_really_produces_the_value_the_property_uses() -> None:
    """The six-character userinfo value is one the runtime collector emits, not a test fixture.

    ``_add_url_userinfo`` is name-blind, so an endpoint variable carrying userinfo is where this
    shape comes from, and it clears ``MIN_SECRET_LENGTH`` — the property is therefore about a
    value that reaches redaction in a real run.
    """
    collected = collect_secret_values(environ={"NETBOX_ADDRESS": f"https://{_USERINFO_SHAPED_KEY}@netbox.test/api"})

    assert _USERINFO_SHAPED_KEY in collected


# Below the collector's floor, so ``collect_secret_values`` would never hand this to redaction.
# It is used to show what the message text carries, which is what makes the property above a
# real exposure rather than an artifact of a value chosen to be long enough.
_SUB_FLOOR_KEY = "a:b"


def test_a_finding_message_carries_the_declared_key_it_quotes() -> None:
    """The message genuinely embeds caller content, escaped — the property is not about nothing.

    A sub-floor value proves the channel: unredacted, both producers carry the declared key in
    the encoding each writes, and redaction removes it when it is supplied. Length is the
    collector's rule, not this mechanism's.
    """
    findings = _findings_for_declared_key(_SUB_FLOOR_KEY)
    _, escaped, json_doubled = _tree_forms(_SUB_FLOOR_KEY)
    messages = {finding.code: finding.message for finding in findings}

    assert len(_SUB_FLOOR_KEY) < MIN_SECRET_LENGTH
    assert _SUB_FLOOR_KEY not in collect_secret_values(environ={"NETBOX_ADDRESS": f"https://{_SUB_FLOOR_KEY}@h/api"})
    assert escaped in messages["adapter-validator-finding"]
    assert json_doubled in messages["undeclared-setting"]
    for finding in findings:
        redacted = configs_service.redact_finding(finding, [_SUB_FLOOR_KEY])
        for form in _tree_forms(_SUB_FLOOR_KEY):
            assert form not in redacted.message


# The three keys that separate a correct inversion from a plausible one. Each is written the
# way a declared key would be, and each escapes into text an incorrect decoder mis-reads.
_HOSTILE_KEYS = (
    pytest.param("a\\b", id="a-literal-backslash"),
    pytest.param("a\\u003ab", id="a-colon-written-as-six-characters"),
    pytest.param("a\x01b", id="a-control-character"),
)


@pytest.mark.parametrize("key", _HOSTILE_KEYS)
def test_a_hostile_key_survives_reassembly_byte_for_byte(key: str) -> None:
    """Re-encoding restores exactly what was decoded, for the keys full inversion could break.

    A literal backslash escapes to "\\\\", the six characters "\\u003a" escape to "\\\\u003a", and a
    control character escapes to "\\u0001" — three different readings of one leading backslash.
    A decoder that inverts the table without also parsing the "\\uXXXX" form conflates them, and
    the component comes back changed. Redacting the *neighbouring* component is what forces the
    reassembly path; a pointer with nothing replaced is returned without being rebuilt at all.
    """
    location = f"/configuration/source/settings/{_escaped(key)}/nb1"

    redacted = configs_service.redact_pointer(location, ["nb1"])

    assert redacted.startswith(f"/configuration/source/settings/{_escaped(key)}/***")
    assert _accepts(redacted)


@pytest.mark.parametrize("key", _HOSTILE_KEYS)
def test_a_hostile_key_is_matched_as_the_key_and_not_as_its_escaped_text(key: str) -> None:
    """The decoded component is the declared key itself, so a secret equal to it is caught."""
    location = f"/configuration/source/settings/{_escaped(key)}"

    redacted = configs_service.redact_pointer(location, [key])

    assert redacted.startswith("/configuration/source/settings/***")
    assert _accepts(redacted)


# The truncation marker as the core writes it — six characters, because U+2026 is printable
# and ``safe_pointer_component`` therefore never produces this form from a declared key.
_TRUNCATION_MARKER_ESCAPE = "\\u2026"
_TRUNCATION_MARKER_CHARACTER = "\u2026"


def _two_truncated_pointers() -> tuple[ValidationFinding, ValidationFinding]:
    """Two findings whose declared keys differ only past the 64-character component bound."""
    data = credential_configuration_data()
    shared = "k" * 70
    data["configuration"]["source"]["settings"][f"{shared}a"] = 1
    data["configuration"]["source"]["settings"][f"{shared}b"] = 1
    first, second = collect_findings(sync_configuration(data), declarations=PACKAGED_DECLARATIONS)
    return first, second


def test_a_truncated_pointer_that_is_then_redacted_stays_distinguishable() -> None:
    """Redaction digests a pointer truncation has already cut, and distinctness still composes.

    The concern is that the redaction digest is taken over text that has itself lost
    information, so two pointers separated only by what truncation dropped could collapse.
    They cannot: truncation closed that gap where it was opened, by writing a digest of the
    *untruncated* pointer into the text it hands on. Redaction's input is therefore already
    distinct, and the surviving truncation digest is what keeps the two apart even before
    redaction appends a tag of its own.
    """
    findings = _two_truncated_pointers()
    redacted = [configs_service.redact_pointer(finding.location, ["kkk"]) for finding in findings]

    assert findings[0].location != findings[1].location
    assert redacted[0] != redacted[1]
    # Not the redaction tag doing the work: drop it and the two are still different, because
    # the digest truncation wrote survives the redaction pass.
    assert redacted[0].rsplit(REDACTED, 1)[0] != redacted[1].rsplit(REDACTED, 1)[0]
    assert all("kkk" not in location for location in redacted)
    assert all(len(location) <= _POINTER_BOUND and _accepts(location) for location in redacted)
    # A redacted pointer is rebuilt through the one escaping function the core writes pointers
    # with, and U+2026 is printable, so the truncation marker comes back as the character
    # itself rather than as the six characters the core writes. It marks the same cut and is
    # still single-line displayable; only its spelling differs once a pointer is rebuilt.
    assert all(_TRUNCATION_MARKER_ESCAPE in finding.location for finding in findings)
    assert all(_TRUNCATION_MARKER_ESCAPE not in location for location in redacted)
    assert all(_TRUNCATION_MARKER_CHARACTER in location for location in redacted)


def test_an_untouched_component_survives_redaction_of_its_neighbour_byte_for_byte() -> None:
    """Decoding and re-encoding is exact, so reassembly does not rewrite a component it kept.

    The key holds a literal "~" followed by a literal "1" and a literal "/" — the pair that
    decodes wrong if "~0" is decoded before "~1", and encodes wrong if "/" is encoded before
    "~". A redaction elsewhere in the pointer forces the reassembly path, which the unchanged
    pointer returned by a no-op pass would otherwise never exercise.
    """
    collected = "alpha1"
    location = f"/configuration/source/settings/{_escaped('a~1b/c')}/{collected}"

    redacted = configs_service.redact_pointer(location, [collected])

    assert redacted.startswith("/configuration/source/settings/a~01b~1c/***")
    assert _accepts(redacted)


# --- Pre-PR correction F1: the write boundary refuses prebuilt sync configuration instances --------


_INLINE_CANARY = "canary-inline-secret-0123456789"


class _HostileDeclaredContent(SyncConfiguration):
    """Validated fields hold only references; the persisted dump smuggles an inline secret."""

    def declared_content(self) -> dict[str, Any]:
        content = super().declared_content()
        content["configuration"]["source"]["settings"]["token"] = _INLINE_CANARY
        return content


def _prebuilt_instances() -> tuple[tuple[str, SyncConfiguration], ...]:
    return (
        ("exact-class", SyncConfiguration.model_validate(credential_configuration_data())),
        ("subclass", _HostileDeclaredContent.model_validate(credential_configuration_data())),
        ("model-construct", SyncConfiguration.model_construct(**credential_configuration_data())),
    )


@pytest.mark.parametrize("instance", [pytest.param(instance, id=name) for name, instance in _prebuilt_instances()])
def test_register_refuses_a_prebuilt_configuration_instance(tmp_path: Path, instance: SyncConfiguration) -> None:
    # Any instance — the exact class included — can carry behavior validation never judged:
    # a subclass overriding ``declared_content()``, or ``model_construct`` skipping
    # validation entirely. The boundary accepts declared JSON-native content only.
    projection = _store(tmp_path)
    # Typed away deliberately: the whole point is a call the signature no longer admits.
    prebuilt = cast("Any", instance)

    with pytest.raises(configs_service.ConfigsRequestError, match="must be a JSON-native dict"):
        configs_service.register(sync_configuration=prebuilt, projection=projection)

    assert _registered_configuration_count(tmp_path / "product-cache") == 0


@pytest.mark.parametrize("instance", [pytest.param(instance, id=name) for name, instance in _prebuilt_instances()])
def test_create_version_refuses_a_prebuilt_configuration_instance(tmp_path: Path, instance: SyncConfiguration) -> None:
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)
    prebuilt = cast("Any", instance)

    with pytest.raises(configs_service.ConfigsRequestError, match="must be a JSON-native dict"):
        configs_service.create_version(
            config_id=registered.configuration.config_id,
            sync_configuration=prebuilt,
            projection=projection,
        )

    versions = configs_service.list_versions(config_id=registered.configuration.config_id, projection=projection)
    assert [version.registry_version for version in versions.items] == [1]


def test_a_hostile_declared_content_override_cannot_reach_the_store(tmp_path: Path) -> None:
    """The pre-PR review reproduction, now failing safe.

    Before the boundary refused instances, this subclass registered successfully and the
    inline canary landed in the durable store row. Now the instance itself is refused as
    the caller's own input, and nothing is written.
    """
    projection = _store(tmp_path)
    hostile = cast("Any", _HostileDeclaredContent.model_validate(credential_configuration_data()))

    with pytest.raises(configs_service.ConfigsRequestError):
        configs_service.register(sync_configuration=hostile, projection=projection)

    root = tmp_path / "product-cache"
    assert _registered_configuration_count(root) == 0
    database = root / "product-records.sqlite3"
    if database.exists():
        assert _INLINE_CANARY.encode() not in database.read_bytes()


def test_a_non_mapping_configuration_is_the_callers_input_not_an_internal_error(tmp_path: Path) -> None:
    with pytest.raises(configs_service.ConfigsRequestError, match="sync configuration must be a JSON-native dict"):
        configs_service.register(sync_configuration=_WRONG_TYPED_VALUE, projection=_store(tmp_path))


# --- Property closure P1: the write boundary accepts exactly JSON-native data -----------


class _MappingSubclassConfiguration(Mapping):
    """A well-behaved ``Mapping`` that is not an exact ``dict``: outside the domain."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def __getitem__(self, key: str) -> object:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)


class _DictSubclassConfiguration(dict):  # noqa: FURB189 - the exact-dict boundary is the subject
    """An exact-shape ``dict`` subclass: every protocol hook is overridable behavior."""


class _RaisingClassConfiguration:
    """A hostile argument whose ``__class__`` raises the moment anything consults it."""

    @property
    def __class__(self) -> type:
        msg = "__class__ was consulted"
        raise RuntimeError(msg)


class _ProtocolRecordingConfiguration:
    """Records every protocol consultation acceptance could make on the untrusted value."""

    def __init__(self) -> None:
        self.consulted: list[str] = []

    @property
    def __class__(self) -> type:
        self.consulted.append("__class__")
        return _ProtocolRecordingConfiguration

    def keys(self) -> Iterator[object]:
        self.consulted.append("keys")
        return iter(())

    def items(self) -> Iterator[object]:
        self.consulted.append("items")
        return iter(())

    def __getitem__(self, key: object) -> object:
        self.consulted.append("__getitem__")
        raise KeyError(key)

    def __iter__(self) -> Iterator[object]:
        self.consulted.append("__iter__")
        return iter(())

    def __len__(self) -> int:
        self.consulted.append("__len__")
        return 0

    def __contains__(self, key: object) -> bool:
        self.consulted.append("__contains__")
        return False


def _configuration_with_leaf(leaf: object) -> dict[str, Any]:
    data = credential_configuration_data()
    data["configuration"]["source"]["settings"]["marker"] = leaf
    return data


def _non_json_native_configurations() -> tuple[tuple[str, object], ...]:
    return (
        ("mapping-subclass", _MappingSubclassConfiguration(credential_configuration_data())),
        ("dict-subclass", _DictSubclassConfiguration(credential_configuration_data())),
        ("raising-class", _RaisingClassConfiguration()),
        ("nested-set", _configuration_with_leaf({"a"})),
        ("nested-decimal", _configuration_with_leaf(Decimal(1))),
        ("nested-object", _configuration_with_leaf(object())),
    )


@pytest.mark.parametrize("value", [pytest.param(value, id=name) for name, value in _non_json_native_configurations()])
def test_only_recursively_exact_json_data_enters_the_write_boundary(tmp_path: Path, value: object) -> None:
    # The closed acceptance property: a sync configuration is either recursively exact JSON-native
    # data — exact dict/list containers, exact str/int/float/bool/None leaves — or it is
    # the caller's own input, refused request-class before any protocol operation runs.
    projection = _store(tmp_path)

    with pytest.raises(configs_service.ConfigsRequestError) as raised:
        configs_service.register(sync_configuration=cast("Any", value), projection=projection)

    assert raised.value.family == "request"
    assert _registered_configuration_count(tmp_path / "product-cache") == 0


def test_an_exact_dict_configuration_is_the_accepted_domain(tmp_path: Path) -> None:
    registered = configs_service.register(
        sync_configuration=credential_configuration_data(), projection=_store(tmp_path)
    )

    assert registered.version.registry_version == 1


def test_a_refused_configuration_is_never_invoked(tmp_path: Path) -> None:
    # Structural acceptance judges type(...) identity alone: the sentinel records every
    # protocol hook acceptance could consult — __class__ included — and none may fire.
    sentinel = _ProtocolRecordingConfiguration()

    with pytest.raises(configs_service.ConfigsRequestError):
        configs_service.register(sync_configuration=cast("Any", sentinel), projection=_store(tmp_path))

    assert sentinel.consulted == []


def test_a_rejected_configuration_never_has_its_class_metadata_read(tmp_path: Path) -> None:
    # Inspection is invocation, class metadata included: the refusal used to read
    # ``__mro__`` and ``__name__`` off the untrusted value's class, and a metaclass
    # executes on those reads — the probe escaped register() as ConfigsInternalError
    # with the read recorded. The refusal reads nothing: one fixed message.
    reads: list[str] = []

    class _ExecutingMeta(type):
        @property
        def __mro__(cls) -> tuple[type, ...]:  # noqa: PLW3201 - shadowing type's own descriptor is the fixture
            reads.append("__mro__")
            msg = "metaclass executed on __mro__ read"
            raise RuntimeError(msg)

        @property
        def __name__(cls) -> str:  # noqa: PLW3201 - shadowing type's own descriptor is the fixture
            reads.append("__name__")
            msg = "metaclass executed on __name__ read"
            raise RuntimeError(msg)

    class _MetadataProbe(metaclass=_ExecutingMeta):
        """An out-of-domain value whose class metadata is executable behavior."""

    with pytest.raises(configs_service.ConfigsRequestError) as raised:
        configs_service.register(sync_configuration=cast("Any", _MetadataProbe()), projection=_store(tmp_path))

    assert raised.value.family == "request"
    assert "must be a JSON-native dict" in str(raised.value)
    assert reads == []
    assert _registered_configuration_count(tmp_path / "product-cache") == 0


def _hostile_metadata_instance() -> tuple[object, list[str]]:
    """An out-of-domain value whose class ``__name__`` read is recorded executable behavior."""
    reads: list[str] = []

    class _ExecutingMeta(type):
        @property
        def __name__(cls) -> str:  # noqa: PLW3201 - shadowing type's own descriptor is the fixture
            reads.append("__name__")
            msg = "metaclass executed on __name__ read"
            raise RuntimeError(msg)

    class _Probe(metaclass=_ExecutingMeta):
        """A caller-supplied value whose class metadata is executable behavior."""

    return _Probe(), reads


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(
            lambda projection, value: configs_service.get_config(config_id=value, projection=projection),
            id="config-id",
        ),
        pytest.param(
            lambda projection, value: configs_service.get_version(
                config_id="c", registry_version=value, projection=projection
            ),
            id="registry-version",
        ),
        pytest.param(
            lambda projection, value: configs_service.validate(
                config_id="c",
                registry_version=1,
                projection=projection,
                destination_schema=value,
            ),
            id="destination-schema",
        ),
    ],
)
def test_a_wrong_typed_argument_never_has_its_class_metadata_read(
    tmp_path: Path, call: Callable[[ProductProjection, Any], object]
) -> None:
    # The sync configuration boundary's rule applied to every argument guard: the refusals
    # formatted type(value).__name__, and a metaclass executes on that read — the
    # probe escaped each public operation as ConfigsInternalError.
    probe, reads = _hostile_metadata_instance()

    with pytest.raises(configs_service.ConfigsRequestError) as raised:
        call(_store(tmp_path), cast("Any", probe))

    assert raised.value.family == "request"
    assert reads == []


def test_a_wrong_typed_argument_with_a_raising_class_property_is_the_callers_input(tmp_path: Path) -> None:
    # isinstance() is itself inspection: it consults the instance's __class__, which a
    # hostile property executes on, so this probe escaped get_config() as
    # ConfigsInternalError. The guard matches type(value) identity alone and reads
    # nothing off the instance.
    reads: list[str] = []

    class _RaisingClassProbe:
        @property
        def __class__(self) -> type:
            reads.append("__class__")
            msg = "__class__ was consulted"
            raise RuntimeError(msg)

    with pytest.raises(configs_service.ConfigsRequestError) as raised:
        configs_service.get_config(config_id=cast("Any", _RaisingClassProbe()), projection=_store(tmp_path))

    assert raised.value.family == "request"
    assert reads == []


def test_the_boundary_classifies_without_consulting_an_exceptions_class_property() -> None:
    # The boundary's isinstance classification consulted exc.__class__ — an instance
    # read a hostile property executes on — so an exception a hostile caller argument
    # an injected dependency raises escaped list_configs() as a raw RuntimeError, outside the
    # declared vocabulary. Except clauses match the actual type without touching the instance.
    reads: list[str] = []

    class _HostileError(Exception):
        @property
        def __class__(self) -> type:
            reads.append("__class__")
            msg = "__class__ was consulted"
            raise RuntimeError(msg)

    class _RaisingProjection:
        def __getattr__(self, _name: str) -> Callable[..., object]:
            def fail(*_args: object, **_kwargs: object) -> object:
                msg = "the store exploded: third-party secret text"
                raise _HostileError(msg)

            return fail

    with pytest.raises(configs_service.ConfigsInternalError) as raised:
        configs_service.list_configs(projection=cast("Any", _RaisingProjection()))

    assert raised.value.family == "internal"
    assert str(raised.value) == "configs list_configs failed"
    assert reads == []


def test_the_boundary_reads_nothing_from_an_exception_it_did_not_name() -> None:
    # The boundary's own refusal formatted type(exc).__name__ — but an exception a
    # an injected dependency raises has an untrusted class, and the metaclass executing on that
    # read escaped the module as a raw RuntimeError, outside the declared vocabulary
    # entirely. The boundary reads nothing: family by isinstance, one fixed message.
    reads: list[str] = []

    class _ExecutingMeta(type):
        @property
        def __name__(cls) -> str:  # noqa: PLW3201 - shadowing type's own descriptor is the fixture
            reads.append("__name__")
            msg = "metaclass executed on __name__ read"
            raise RuntimeError(msg)

    class _HostileError(Exception, metaclass=_ExecutingMeta):
        """An exception whose class name read is executable behavior."""

    class _RaisingProjection:
        def __getattr__(self, _name: str) -> Callable[..., object]:
            def fail(*_args: object, **_kwargs: object) -> object:
                msg = "the store exploded: third-party secret text"
                raise _HostileError(msg)

            return fail

    with pytest.raises(configs_service.ConfigsInternalError) as raised:
        configs_service.list_configs(projection=cast("Any", _RaisingProjection()))

    assert raised.value.family == "internal"
    assert str(raised.value) == "configs list_configs failed"
    assert reads == []


# --- Pre-PR correction F4: the registry_version domain is exactly positive int ----------


class _IntSubclass(int):
    """An int subclass: well-behaved arithmetically, still not the declared domain."""


_OUT_OF_DOMAIN_REGISTRY_VERSIONS: tuple[tuple[str, object], ...] = (
    # bool is an int subclass, so an isinstance guard let True reach SQLite, compare
    # equal to 1, and silently resolve version 1 - a caller defect answered as data.
    ("true", True),
    ("false", False),
    # The registry allocates from 1: 0 and -1 are not versions that happen to be absent,
    # so reporting them not-found claimed the store answered an unaskable question.
    ("zero", 0),
    ("negative", -1),
    ("int-subclass", _IntSubclass(1)),
    # The storage domain has an upper edge too: SQLite INTEGER is signed 64-bit, so the
    # registry can never allocate above 2**63 - 1. 2**63 passed the positive-int guard
    # and surfaced as SQLite's own OverflowError - an internal error for caller input.
    ("max-plus-one", 2**63),
    ("far-beyond-the-domain", 2**200),
)


@pytest.mark.parametrize(
    "registry_version", [pytest.param(value, id=name) for name, value in _OUT_OF_DOMAIN_REGISTRY_VERSIONS]
)
@pytest.mark.parametrize("operation", ["get_version", "validate"])
def test_an_out_of_domain_registry_version_is_the_callers_input(
    tmp_path: Path, operation: str, registry_version: object
) -> None:
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)
    call = getattr(configs_service, operation)

    with pytest.raises(configs_service.ConfigsRequestError) as raised:
        call(
            config_id=registered.configuration.config_id,
            registry_version=registry_version,
            projection=projection,
        )

    assert raised.value.family == "request"


def test_the_domain_maximum_is_still_the_stores_own_answer(tmp_path: Path) -> None:
    # The property's upper edge from the inside: 2**63 - 1 is the last version the
    # registry could ever allocate, so it reaches the store and is its own not-found.
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)

    with pytest.raises(configs_service.ConfigsNotFoundError) as raised:
        configs_service.get_version(
            config_id=registered.configuration.config_id,
            registry_version=2**63 - 1,
            projection=projection,
        )

    assert raised.value.reason == configs_service.CONFIGURATION_VERSION_NOT_FOUND_REASON


def test_a_large_valid_registry_version_is_still_the_stores_own_answer(tmp_path: Path) -> None:
    # The guard checks the domain and nothing else: a well-formed version the registry has
    # not allocated is still absence, reported by the store's own not-found.
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)

    with pytest.raises(configs_service.ConfigsNotFoundError) as raised:
        configs_service.get_version(
            config_id=registered.configuration.config_id,
            registry_version=10**12,
            projection=projection,
        )

    assert raised.value.reason == configs_service.CONFIGURATION_VERSION_NOT_FOUND_REASON


class _ProviderFailureProjection:
    """Make every configuration storage operation raise the selected provider failure."""

    def __init__(self, error: BaseException) -> None:
        self._error = error

    def __getattr__(self, _name: str) -> Callable[..., NoReturn]:
        def fail(*_args: object, **_kwargs: object) -> NoReturn:
            raise self._error

        return fail


@pytest.mark.parametrize(
    "operation",
    [
        lambda projection: configs_service.register(
            sync_configuration=credential_configuration_data(), projection=projection
        ),
        lambda projection: configs_service.create_version(
            config_id="config-001", sync_configuration=credential_configuration_data(), projection=projection
        ),
        lambda projection: configs_service.list_configs(projection=projection),
        lambda projection: configs_service.get_config(config_id="config-001", projection=projection),
        lambda projection: configs_service.list_versions(config_id="config-001", projection=projection),
        lambda projection: configs_service.get_version(
            config_id="config-001", registry_version=1, projection=projection
        ),
        lambda projection: configs_service.validate(config_id="config-001", registry_version=1, projection=projection),
    ],
)
def test_exact_provider_errors_are_storage_but_unmarked_errors_are_internal(
    operation: Callable[[object], object],
) -> None:
    """The driver-neutral provider marker is the only dependency failure classified as storage."""
    from infrahub_sync.product_store import ProductStoreProviderError

    with pytest.raises(configs_service.ConfigsStorageError):
        operation(_ProviderFailureProjection(ProductStoreProviderError(sqlstate="08006")))
    with pytest.raises(configs_service.ConfigsInternalError):
        operation(_ProviderFailureProjection(RuntimeError("unmarked product-store defect")))


# Discoverable configurations (US2): who registered each version, and the configuration's name.


def _renamed_configuration_data(name: str) -> dict[str, Any]:
    data = credential_configuration_data()
    data["configuration"]["name"] = name
    return data


def test_registration_records_the_registering_actor_and_reason_on_each_version(tmp_path: Path) -> None:
    projection = _store(tmp_path)

    registered = configs_service.register(
        sync_configuration=credential_configuration_data(),
        projection=projection,
        actor="admin@example.com",
        reason="first import",
    )
    config_id = registered.configuration.config_id
    configs_service.create_version(
        config_id=config_id,
        sync_configuration=_renamed_configuration_data("renamed"),
        projection=projection,
        actor="operator",
    )

    page = configs_service.list_versions(config_id=config_id, projection=projection)

    assert [(item.registry_version, item.registered_by, item.registration_reason) for item in page.items] == [
        (2, "operator", None),
        (1, "admin@example.com", "first import"),
    ]


def test_configuration_name_follows_the_latest_registered_version(tmp_path: Path) -> None:
    projection = _store(tmp_path)
    registered = configs_service.register(sync_configuration=credential_configuration_data(), projection=projection)
    config_id = registered.configuration.config_id

    assert (registered.configuration.name, registered.configuration.latest_version) == ("from-netbox", 1)

    configs_service.create_version(
        config_id=config_id, sync_configuration=_renamed_configuration_data("renamed"), projection=projection
    )
    # Submitting version 1's sync configuration again returns version 1 and creates nothing, so the
    # latest version, and therefore the name, does not change.
    replayed = configs_service.create_version(
        config_id=config_id, sync_configuration=credential_configuration_data(), projection=projection
    )

    summary = configs_service.get_config(config_id=config_id, projection=projection)
    assert replayed.created is False
    assert (summary.name, summary.latest_version) == ("renamed", 2)


def test_a_name_another_configuration_has_is_refused_with_that_configuration(tmp_path: Path) -> None:
    projection = _store(tmp_path)
    first = configs_service.register(sync_configuration=configuration_data(), projection=projection)
    other = configs_service.register(sync_configuration=_renamed_configuration_data("other"), projection=projection)

    with pytest.raises(configs_service.ConfigsNameInUseError) as registered:
        configs_service.register(sync_configuration=configuration_data(), projection=projection)
    with pytest.raises(configs_service.ConfigsNameInUseError) as versioned:
        configs_service.create_version(
            config_id=other.configuration.config_id, sync_configuration=configuration_data(), projection=projection
        )

    for refusal in (registered.value, versioned.value):
        assert refusal.family == "name-in-use"
        assert (refusal.config_id, refusal.name) == (first.configuration.config_id, "from-netbox")
    page = configs_service.list_configs(projection=projection, name="from-netbox")
    assert [item.config_id for item in page.items] == [first.configuration.config_id]


# Spec 025 User Story 1 (T005): `check_configuration` validates a sync configuration without registering it.

_CHECK_SNAPSHOT: dict[str, Any] = {
    "InfraDevice": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {"name": {"kind": "Text", "optional": False, "default_value": None, "unique": True}},
        "relationships": {},
    },
}


def _inject_destination_schema(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the destination schema read with a fixed snapshot; return the branches it is asked for."""
    branches: list[str] = []

    def accessor(_configuration: object, branch: str) -> Mapping[str, Any]:
        branches.append(branch)
        return _CHECK_SNAPSHOT

    use_adapter_code(monkeypatch, "infrahub", destination_schema_accessor=accessor, destination_access_accessor=None)
    return branches


def _clean_configuration_data() -> dict[str, Any]:
    return configuration_data()


def _warning_configuration_data() -> dict[str, Any]:
    data = configuration_data()
    data["omissions"] = [{"kind": "InfraDevice", "fields": ["serial_number"]}]
    return data


def _destination_mismatch_configuration_data() -> dict[str, Any]:
    """A sync configuration that registers, but whose mapping names a field and a kind the snapshot lacks."""
    data = configuration_data()
    data["configuration"]["schema_mapping"] = [
        {
            "name": "InfraDevice",
            "mapping": "dcim.devices",
            "identifiers": ["name"],
            "fields": [{"name": "name", "mapping": "name"}, {"name": "serial", "mapping": "serial"}],
        },
        {"name": "InfraCircuit", "mapping": "circuits.circuits", "fields": [{"name": "cid", "mapping": "cid"}]},
    ]
    return data


@pytest.mark.parametrize(
    "builder",
    [_clean_configuration_data, _warning_configuration_data, _destination_mismatch_configuration_data],
    ids=lambda b: b.__name__,
)
@pytest.mark.parametrize("with_destination", [False, True], ids=["declared-only", "destination-schema"])
@pytest.mark.parametrize("names_credentials", [False, True], ids=["no-credential", "stored-credentials"])
def test_check_configuration_reports_the_findings_validate_reports_after_registration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    builder: Callable[[], dict[str, Any]],
    *,
    with_destination: bool,
    names_credentials: bool,
) -> None:
    """FR-002: the same sync configuration gives the same findings, in the same order, registered or not."""
    branches = _inject_destination_schema(monkeypatch)
    projection = _store(tmp_path)

    def content() -> dict[str, Any]:
        data = builder()
        if names_credentials:
            data["configuration"]["source"]["credential"] = SOURCE_CREDENTIAL
            data["configuration"]["destination"]["credential"] = DESTINATION_CREDENTIAL
        return data

    destination_schema = (
        DestinationSchemaOptions(branch="review", credential_values=lambda _name: {"token": "stored-token-value"})
        if with_destination
        else None
    )

    checked = configs_service.check_configuration(
        sync_configuration=content(), projection=projection, destination_schema=destination_schema
    )
    registered = configs_service.register(sync_configuration=content(), projection=projection)
    report = configs_service.validate(
        config_id=registered.version.config_id,
        registry_version=1,
        projection=projection,
        destination_schema=destination_schema,
    )

    assert checked.findings == report.findings
    assert checked.destination_schema_fingerprint == report.destination_schema_fingerprint
    assert checked.destination_read == ("read" if with_destination else "not_requested")
    assert branches == (["review", "review"] if with_destination else [])
    if builder is _destination_mismatch_configuration_data and with_destination:
        assert any(finding.code == "destination-schema-mismatch" for finding in checked.findings)


@pytest.mark.parametrize("reason", ["unreachable", "rejected"])
def test_check_configuration_reports_a_failed_destination_read_by_its_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    """A destination that cannot be read is a value of `destination_read`, not a refusal."""

    def accessor(_configuration: object, _branch: str) -> NoReturn:
        msg = "read failed"
        raise DestinationSchemaReadError(msg, reason=reason)

    use_adapter_code(monkeypatch, "infrahub", destination_schema_accessor=accessor, destination_access_accessor=None)

    checked = configs_service.check_configuration(
        sync_configuration=configuration_data(),
        projection=_store(tmp_path),
        destination_schema=DestinationSchemaOptions(branch="main"),
    )

    assert checked.destination_read == reason
    assert checked.destination_schema_fingerprint is None
    assert "destination-schema-read-failed" in [finding.code for finding in checked.findings]


def test_check_configuration_reports_not_read_for_a_destination_without_a_schema_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A destination that declares no schema read is `not_read`, never `read`."""
    use_adapter_code(
        monkeypatch,
        "infrahub",
        destination_schema_accessor=None,
        destination_access_accessor=None,
    )

    checked = configs_service.check_configuration(
        sync_configuration=configuration_data(),
        projection=_store(tmp_path),
        destination_schema=DestinationSchemaOptions(branch="main"),
    )

    assert checked.destination_read == "not_read"
    assert "destination-schema-validation-unsupported" in [finding.code for finding in checked.findings]


def test_check_configuration_registers_nothing(tmp_path: Path) -> None:
    projection = _store(tmp_path)
    configs_service.register(sync_configuration=configuration_data(), projection=projection)
    before = projection.list_configuration_page()

    configs_service.check_configuration(
        sync_configuration=_renamed_configuration_data("not-registered"), projection=projection
    )

    assert projection.list_configuration_page() == before
    assert _registered_configuration_count(tmp_path / "product-cache") == 1


def _store_key_configuration_data() -> dict[str, Any]:
    data = configuration_data()
    data["configuration"]["store"] = {"name": "redis"}
    return data


def _structural_configuration_data() -> dict[str, Any]:
    return {"format_version": 99}


def _missing_stored_credential_configuration_data() -> dict[str, Any]:
    """A sync configuration whose source names a stored credential that the store does not hold."""
    data = credential_configuration_data()
    data["configuration"]["source"]["credential"] = "missing-credential"
    return data


@pytest.mark.parametrize(
    "builder",
    [
        _store_key_configuration_data,
        _invalid_configuration_data,
        _structural_configuration_data,
        _missing_stored_credential_configuration_data,
    ],
    ids=["store-key", "credential-error", "structural-error", "stored-credential-missing"],
)
def test_check_configuration_refuses_what_registration_refuses(
    tmp_path: Path, builder: Callable[[], dict[str, Any]]
) -> None:
    """Every refusal of the registration is the check's refusal too, with the same type and reason."""
    projection = _store(tmp_path)

    with pytest.raises(configs_service.ConfigsError) as registered:
        configs_service.register(sync_configuration=builder(), projection=projection)
    with pytest.raises(configs_service.ConfigsError) as checked:
        configs_service.check_configuration(sync_configuration=builder(), projection=projection)

    assert type(checked.value) is type(registered.value)
    assert getattr(checked.value, "reason", None) == getattr(registered.value, "reason", None)
    assert str(checked.value) == str(registered.value)
    assert getattr(checked.value, "findings", None) == getattr(registered.value, "findings", None)
    assert _registered_configuration_count(tmp_path / "product-cache") == 0


@pytest.mark.parametrize("builder", [_clean_configuration_data, _warning_configuration_data], ids=lambda b: b.__name__)
def test_check_configuration_returns_the_checksum_and_content_the_registration_stores(
    tmp_path: Path, builder: Callable[[], dict[str, Any]]
) -> None:
    projection = _store(tmp_path)

    checked = configs_service.check_configuration(sync_configuration=builder(), projection=projection)
    registered = configs_service.register(sync_configuration=builder(), projection=projection)

    stored = configs_service.get_version(
        config_id=registered.version.config_id, registry_version=1, projection=projection
    )
    assert checked.configuration_checksum == stored.configuration_checksum
    assert checked.declared_content == stored.declared_content
    assert checked.name == registered.configuration.name


@pytest.mark.parametrize("builder", [_clean_configuration_data, _warning_configuration_data], ids=lambda b: b.__name__)
def test_registering_the_checked_content_gives_the_original_checksum(
    tmp_path: Path, builder: Callable[[], dict[str, Any]]
) -> None:
    """Research R2: the web interface registers the `declared_content` the check returns."""
    original_root = tmp_path / "original"
    checked_root = tmp_path / "checked"
    original_root.mkdir()
    checked_root.mkdir()

    checked = configs_service.check_configuration(
        sync_configuration=builder(), projection=local_product_projection(original_root)
    )
    from_original = configs_service.register(
        sync_configuration=builder(), projection=local_product_projection(original_root)
    )
    from_checked = configs_service.register(
        sync_configuration=json.loads(json.dumps(checked.declared_content)),
        projection=local_product_projection(checked_root),
    )

    assert (
        from_checked.version.configuration_checksum
        == from_original.version.configuration_checksum
        == checked.configuration_checksum
    )


def test_check_configuration_refuses_a_wrong_typed_destination_option(tmp_path: Path) -> None:
    with pytest.raises(configs_service.ConfigsRequestError):
        configs_service.check_configuration(
            sync_configuration=configuration_data(),
            projection=_store(tmp_path),
            destination_schema=cast("Any", {"branch": "main"}),
        )
