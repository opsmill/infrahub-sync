"""The refusal of a sync configuration that names the code of its adapter (spec 031, FR-024, FR-024a)."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from infrahub_sync.configuration import SyncConfiguration, collect_findings, validate_configuration_credentials
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.credentials import CredentialConfigurationError
from infrahub_sync.configuration.validation import ADAPTER_OVERRIDE_NOT_SUPPORTED
from tests.configuration.validation_configurations import credential_configuration_data

_SETTING_VALUE = "installed_adapters.netbox"


def _configuration(*, source_adapter: str | None = None) -> SyncConfiguration:
    data: dict[str, Any] = copy.deepcopy(credential_configuration_data())
    if source_adapter is not None:
        data["configuration"]["source"]["adapter"] = source_adapter
    return SyncConfiguration.model_validate(data)


def test_a_configuration_without_the_setting_has_no_such_finding() -> None:
    findings = collect_findings(_configuration(), declarations=PACKAGED_DECLARATIONS)

    assert ADAPTER_OVERRIDE_NOT_SUPPORTED not in {finding.code for finding in findings}


def test_a_source_that_sets_adapter_gives_one_error_finding_at_the_setting() -> None:
    findings = collect_findings(_configuration(source_adapter=_SETTING_VALUE), declarations=PACKAGED_DECLARATIONS)

    found = [finding for finding in findings if finding.code == ADAPTER_OVERRIDE_NOT_SUPPORTED]
    assert [(finding.severity, finding.location) for finding in found] == [("error", "/configuration/source/adapter")]


def test_the_finding_names_the_setting_and_not_its_value() -> None:
    findings = collect_findings(_configuration(source_adapter=_SETTING_VALUE), declarations=PACKAGED_DECLARATIONS)

    (found,) = [finding for finding in findings if finding.code == ADAPTER_OVERRIDE_NOT_SUPPORTED]
    assert "source.adapter" in found.message
    assert _SETTING_VALUE not in found.message


def test_the_check_before_a_registration_refuses_the_configuration() -> None:
    with pytest.raises(CredentialConfigurationError, match=r"source\.adapter is not supported"):
        validate_configuration_credentials(
            _configuration(source_adapter=_SETTING_VALUE), declarations=PACKAGED_DECLARATIONS
        )


def test_a_configuration_that_sets_adapter_still_parses_with_the_setting_in_its_content() -> None:
    """A version stored before this rule stays readable (FR-024a): the refusal is a finding, not a parse error."""
    parsed = _configuration(source_adapter=_SETTING_VALUE)

    assert parsed.configuration.source.adapter == _SETTING_VALUE
    assert parsed.declared_content()["configuration"]["source"]["adapter"] == _SETTING_VALUE
