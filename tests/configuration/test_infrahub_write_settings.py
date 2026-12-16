"""Validate the write settings of the Infrahub destination at registration (spec 039, task T032).

Each row of contracts/infrahub-write-settings.md: the value refused, and the finding code.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

from infrahub_sync.configuration import collect_findings
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.infrahub_write_settings import (
    infrahub_backoff_max_setting,
    infrahub_positive_number_setting,
)
from tests.configuration.validation_configurations import credential_configuration, credential_configuration_data


def _findings(settings: dict[str, Any]) -> dict[str, list[str]]:
    """The error codes of the destination's settings, by setting."""
    data = credential_configuration_data()
    config = data["configuration"]
    config["schema_mapping"] = [{"name": "DcimDevice", "mapping": "dcim.devices"}]
    config["destination"]["name"] = "infrahub"
    config["destination"]["settings"].update(settings)
    findings = collect_findings(credential_configuration(data), declarations=PACKAGED_DECLARATIONS)
    prefix = "/configuration/destination/settings/"
    result: dict[str, list[str]] = {}
    for finding in findings:
        if finding.location.startswith(prefix) and finding.location.removeprefix(prefix) in settings:
            assert finding.severity == "error"
            result.setdefault(finding.location.removeprefix(prefix), []).append(finding.code)
    return result


@pytest.mark.parametrize("setting", ["write_batch_size", "write_concurrency"])
@pytest.mark.parametrize(
    ("value", "valid"),
    [(1, True), (20, True), (0, False), (-1, False), (True, False), (False, False), ("20", False), (2.5, False)],
)
def test_a_write_group_limit_is_an_integer_of_at_least_1(setting: str, value: object, *, valid: bool) -> None:
    code = f"invalid-{setting.replace('_', '-')}"
    assert _findings({setting: value}) == ({} if valid else {setting: [code]})


@pytest.mark.parametrize(
    ("value", "valid"), [(True, True), (False, True), (1, False), ("true", False), (0, False), (None, True)]
)
def test_rate_limit_retry_enabled_is_a_boolean(value: object, *, valid: bool) -> None:
    setting = "rate_limit_retry_enabled"
    assert _findings({setting: value}) == ({} if valid else {setting: ["invalid-rate-limit-retry-enabled"]})


@pytest.mark.parametrize(
    ("value", "valid"), [(0, True), (1, True), (30, True), (-1, False), (True, False), ("30", False), (2.5, False)]
)
def test_rate_limit_max_retries_is_an_integer_of_at_least_0(value: object, *, valid: bool) -> None:
    setting = "rate_limit_max_retries"
    assert _findings({setting: value}) == ({} if valid else {setting: ["invalid-rate-limit-max-retries"]})


@pytest.mark.parametrize(
    ("value", "valid"),
    [(0.5, True), (1, True), (0.01, True), (0, False), (-0.5, False), (True, False), ("0.5", False)],
)
def test_rate_limit_backoff_base_is_a_number_above_0(value: object, *, valid: bool) -> None:
    setting = "rate_limit_backoff_base"
    assert _findings({setting: value}) == ({} if valid else {setting: ["invalid-rate-limit-backoff-base"]})


@pytest.mark.parametrize(
    ("settings", "valid"),
    [
        ({"rate_limit_backoff_max": 60}, True),
        ({"rate_limit_backoff_max": 0.5}, True),
        # Without a base, the maximum is compared with the SDK's base, 0.5.
        ({"rate_limit_backoff_max": 0.4}, False),
        ({"rate_limit_backoff_max": 0}, False),
        ({"rate_limit_backoff_max": -1}, False),
        ({"rate_limit_backoff_max": True}, False),
        ({"rate_limit_backoff_max": "60"}, False),
        ({"rate_limit_backoff_max": 2, "rate_limit_backoff_base": 2}, True),
        ({"rate_limit_backoff_max": 1, "rate_limit_backoff_base": 2}, False),
        ({"rate_limit_backoff_max": 0.2, "rate_limit_backoff_base": 0.1}, True),
    ],
)
def test_rate_limit_backoff_max_is_above_0_and_not_below_the_base(settings: dict[str, Any], *, valid: bool) -> None:
    setting = "rate_limit_backoff_max"
    assert _findings(settings).get(setting, []) == ([] if valid else ["invalid-rate-limit-backoff-max"])


# A declared configuration refuses a non-finite number before these checks run, but a file
# configuration hands its settings to the adapter as YAML loads them, `.nan` and `.inf` included.
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_a_backoff_base_that_is_not_finite_is_refused(value: float) -> None:
    with pytest.raises(ValueError, match="must be a finite number above 0"):
        infrahub_positive_number_setting("rate_limit_backoff_base", value)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("base", [None, 0.5])
def test_a_backoff_max_that_is_not_finite_is_refused(value: float, base: float | None) -> None:
    with pytest.raises(ValueError, match="'rate_limit_backoff_max' must be a finite number above 0"):
        infrahub_backoff_max_setting(value, base)


@pytest.mark.parametrize("base", [math.nan, math.inf])
def test_a_backoff_max_with_a_base_that_is_not_finite_is_checked_alone(base: float) -> None:
    assert infrahub_backoff_max_setting(1, base) == pytest.approx(1.0)


@pytest.mark.parametrize("base", ["2", 0, True])
def test_an_invalid_base_is_one_finding_and_the_maximum_is_checked_alone(base: object) -> None:
    findings = _findings({"rate_limit_backoff_base": base, "rate_limit_backoff_max": 1})

    assert findings == {"rate_limit_backoff_base": ["invalid-rate-limit-backoff-base"]}


def test_every_write_setting_at_its_documented_value_registers() -> None:
    settings = {
        "max_concurrent_execution": 5,
        "write_batch_size": 20,
        "write_concurrency": 5,
        "rate_limit_retry_enabled": True,
        "rate_limit_max_retries": 30,
        "rate_limit_backoff_base": 0.5,
        "rate_limit_backoff_max": 60,
    }

    assert _findings(settings) == {}
