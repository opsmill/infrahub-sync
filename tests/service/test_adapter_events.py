"""The events of the registered adapters (spec 031, contracts/http-api.md, "Events")."""

from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from infrahub_sync.product_store import AuditEvent, EventDetails, MutationReceipt, RelatedResource
from infrahub_sync.product_store.models import EVENT_TYPE_PATTERN
from infrahub_sync.service import events

_ADMIN = "acct_" + "a" * 32
_SHA256 = "c" * 64
_AT = datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)
_TYPES = {
    "ADAPTER_REGISTERED": "infrahub_sync.adapter.registered",
    "ADAPTER_REMOVED": "infrahub_sync.adapter.removed",
    "ADAPTER_REGISTRATION_REFUSED": "infrahub_sync.adapter.registration_refused",
    "ADAPTER_REMOVAL_REFUSED": "infrahub_sync.adapter.removal_refused",
    "ADAPTER_INSTALLED": "infrahub_sync.adapter.installed",
    "ADAPTER_INSTALL_REFUSED": "infrahub_sync.adapter.install_refused",
    "ADAPTER_SOURCE_CREATED": "infrahub_sync.adapter.source_created",
    "ADAPTER_SOURCE_TOKEN_CHANGED": "infrahub_sync.adapter.source_token_changed",
    "ADAPTER_SOURCE_DELETED": "infrahub_sync.adapter.source_deleted",
    "ADAPTER_SOURCE_REFUSED": "infrahub_sync.adapter.source_refused",
}


@pytest.mark.parametrize(("constant", "value"), sorted(_TYPES.items()))
def test_each_adapter_event_type_is_in_the_family_adapter_and_matches_the_pattern(constant: str, value: str) -> None:
    assert getattr(events, constant) == value
    assert re.fullmatch(EVENT_TYPE_PATTERN, value)


def test_the_module_defines_no_other_adapter_event_type() -> None:
    assert {name for name in vars(events) if name.startswith("ADAPTER_")} == set(_TYPES)


def test_an_activation_is_not_a_mutation_receipt_kind() -> None:
    """FR-056 is removed: no route activates a version, so no receipt has the kind ``adapter_activation``."""
    with pytest.raises(ValidationError):
        MutationReceipt(
            receipt_id="m-1",
            actor=_ADMIN,
            key_digest="a" * 64,
            operation="adapter-activate",
            request_fingerprint="b" * 64,
            reason="back to 1.4.0",
            resource_kind="adapter_activation",  # ty: ignore[invalid-argument-type]
            resource_id="netbox@1.4.0",
            created_at=_AT,
            updated_at=_AT,
        )


def test_package_index_is_not_an_audit_resource_kind() -> None:
    with pytest.raises(ValidationError):
        RelatedResource(kind="adapter_package_index", id="https://index.example.test/simple/")  # ty: ignore[invalid-argument-type]


def test_a_registration_names_the_account_and_the_adapter_version_with_its_checksum() -> None:
    event = events.adapter_event(
        events.ADAPTER_REGISTERED,
        actor=_ADMIN,
        operation="adapter-register",
        name="netbox",
        version="1.5.0",
        sha256=_SHA256,
        created_at=_AT,
    )

    assert event.event_type == "infrahub_sync.adapter.registered"
    assert (event.actor, event.operation, event.outcome, event.reason) == (_ADMIN, "adapter-register", "accepted", None)
    assert event.related == (
        RelatedResource(kind="account", id=_ADMIN),
        RelatedResource(kind="adapter_version", id="netbox@1.5.0"),
    )
    assert event.details == EventDetails(adapter_version="1.5.0", sha256=_SHA256)
    assert event.created_at == _AT
    assert event.run_id is None
    assert event.config_id is None


def test_an_install_names_the_earlier_active_version_the_source_and_the_number_of_configurations_not_valid() -> None:
    event = events.adapter_event(
        events.ADAPTER_INSTALLED,
        actor=_ADMIN,
        operation="adapter-install",
        name="netbox",
        version="1.5.0",
        sha256=_SHA256,
        from_version="1.4.0",
        reason="NetBox adapter fix",
        source_kind="adapter-source",
        git_commit="d" * 40,
        invalid_configurations=2,
        created_at=_AT,
    )

    assert event.event_type == "infrahub_sync.adapter.installed"
    assert event.reason == "NetBox adapter fix"
    assert event.details == EventDetails(
        adapter_version="1.5.0",
        sha256=_SHA256,
        from_adapter_version="1.4.0",
        source_kind="adapter-source",
        git_commit="d" * 40,
        invalid_configurations=2,
    )
    # The build job of an install is removed with the build worker (T247).
    assert "build_job_id" not in EventDetails.model_fields


def test_a_refusal_holds_its_code_and_names_no_adapter_version_before_the_declaration_is_read() -> None:
    event = events.adapter_event(
        events.ADAPTER_REGISTRATION_REFUSED,
        actor=_ADMIN,
        operation="adapter-register",
        outcome="rejected",
        cause="adapter-file-unreadable",
    )

    assert event.related == (RelatedResource(kind="account", id=_ADMIN),)
    assert event.details == EventDetails(cause="adapter-file-unreadable")


def test_an_event_with_no_fact_has_no_details() -> None:
    event = events.adapter_event(events.ADAPTER_INSTALL_REFUSED, actor=_ADMIN, operation="adapter-install")

    assert event.details is None


def test_an_adapter_event_reads_back_from_its_json_form() -> None:
    event = events.adapter_event(
        events.ADAPTER_INSTALLED,
        actor=_ADMIN,
        operation="adapter-install",
        name="netbox",
        version="1.5.0",
        sha256=_SHA256,
        reason="replaced",
    )

    assert AuditEvent.model_validate(event.model_dump(mode="json")) == event


@pytest.mark.parametrize(
    "details",
    [
        {"sha256": "C" * 64},
        {"sha256": "c" * 63},
        {"signature_state": "opsmill"},
        {"adapter_version": ""},
        {"from_adapter_version": "1" * 65},
        {"file": "bytes"},
    ],
)
def test_the_details_refuse_a_value_outside_their_closed_set(details: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        EventDetails.model_validate(details)


def test_the_removal_of_a_stored_source_is_recorded_by_the_expiry_task() -> None:
    """FR-021, FR-096, decision of T262: ``adapter.removed`` by ``sync:expiry``, with the name, version and checksum."""
    event = events.adapter_event(
        events.ADAPTER_REMOVED,
        actor="sync:expiry",
        operation="adapter-install",
        name="netbox",
        version="1.4.0",
        sha256=_SHA256,
    )

    assert event.related == (
        RelatedResource(kind="account", id="sync:expiry"),
        RelatedResource(kind="adapter_version", id="netbox@1.4.0"),
    )
    assert event.details == EventDetails(adapter_version="1.4.0", sha256=_SHA256)
    assert AuditEvent.model_validate(event.model_dump(mode="json")) == event


def test_an_event_type_with_a_hyphen_in_its_action_is_refused() -> None:
    with pytest.raises(ValidationError):
        events.adapter_event("infrahub_sync.adapter.registration-refused", actor=_ADMIN, operation="adapter-register")
