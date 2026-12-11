"""The findings of a destination check of a destination without branches name no branch (spec 036, FR-012)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub_sync.configuration.capabilities import DestinationSchemaReadError
from infrahub_sync.configuration.schema_validation import (
    DestinationSchemaOptions,
    collect_destination_schema_findings,
)
from infrahub_sync.runtime_schema.errors import UnsupportedSchemaSemanticsError
from tests.helpers.external_destination import SCHEMA_SNAPSHOT
from tests.helpers.registered_destination import peeringmanager_configuration, peeringmanager_declarations

if TYPE_CHECKING:
    from collections.abc import Mapping

    import pytest

    from infrahub_sync.configuration import SyncConfiguration


def _failing_read(sync_configuration: SyncConfiguration, branch: str | None) -> Mapping[str, Any]:
    del sync_configuration, branch
    msg = "the destination schema could not be read"
    raise DestinationSchemaReadError(msg, reason="timeout")


def _messages(read: Any) -> list[str]:  # noqa: ANN401 - a schema read of the test
    validation = collect_destination_schema_findings(
        peeringmanager_configuration(),
        DestinationSchemaOptions(schema_read=read),
        declarations=peeringmanager_declarations(),
    )
    return [finding.message for finding in validation.findings]


def test_a_failed_read_of_a_destination_without_branches_names_no_branch() -> None:
    messages = _messages(_failing_read)

    assert "destination schema could not be read: timeout" in messages
    assert not any("branch" in message for message in messages)


def test_unsupported_semantics_of_a_destination_without_branches_names_no_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unsupported(_snapshot: object) -> object:
        raise UnsupportedSchemaSemanticsError

    monkeypatch.setattr("infrahub_sync.configuration.schema_validation.normalize_destination_schema", unsupported)

    messages = _messages(lambda _sync_configuration, _branch: SCHEMA_SNAPSHOT)

    assert "destination schema declares semantics outside the supported schema domain" in messages
    assert not any("branch" in message for message in messages)
