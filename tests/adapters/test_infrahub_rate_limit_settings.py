"""The four `rate_limit_*` settings reach the SDK `Config` of the Infrahub destination (spec 040, task T034).

The SDK's resend after HTTP 429 applies them to the reads; the adapter's own resend of group
requests applies the same values (research R8, R11). `retry_on_failure` is never set (FR-021).
"""

from __future__ import annotations

from typing import Any

import pytest
from infrahub_sdk import Config

from infrahub_sync.adapters.infrahub import DEFAULT_RATE_LIMIT_MAX_RETRIES, InfrahubAdapter, infrahub_sdk_config

REGISTERED_CONTEXT = "_infrahub_sync_registered_context"
URL = "http://infrahub.test"
TOKEN = "a-test-token"  # noqa: S105  # a test value


def _config(settings: dict[str, Any]) -> dict[str, Any]:
    return infrahub_sdk_config(settings, url=URL, token=TOKEN, branch="main")


@pytest.mark.parametrize("registered", [False, True])
def test_the_four_settings_are_passed_to_the_sdk_config(*, registered: bool) -> None:
    settings: dict[str, Any] = {
        "rate_limit_retry_enabled": False,
        "rate_limit_max_retries": 4,
        "rate_limit_backoff_base": 0.25,
        "rate_limit_backoff_max": 7,
    }
    if registered:
        settings[REGISTERED_CONTEXT] = True

    config = Config(**_config(settings))

    assert config.rate_limit_retry_enabled is False
    assert config.rate_limit_max_retries == 4
    assert (config.rate_limit_backoff_base, config.rate_limit_backoff_max) == (0.25, 7.0)


def test_without_settings_the_sdk_resends_thirty_times_with_its_other_defaults() -> None:
    sdk_config = _config({})
    config = Config(**sdk_config)

    assert sdk_config["rate_limit_max_retries"] == DEFAULT_RATE_LIMIT_MAX_RETRIES == 30
    assert "rate_limit_retry_enabled" not in sdk_config
    assert "rate_limit_backoff_base" not in sdk_config
    assert "rate_limit_backoff_max" not in sdk_config
    assert config.rate_limit_retry_enabled is True
    assert (config.rate_limit_backoff_base, config.rate_limit_backoff_max) == (0.5, 60.0)


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"rate_limit_retry_enabled": True, "rate_limit_max_retries": 30},
        {"write_batch_size": 20, "write_concurrency": 5},
    ],
)
def test_retry_on_failure_is_never_set(settings: dict[str, Any]) -> None:
    sdk_config = _config(settings)

    assert "retry_on_failure" not in sdk_config
    assert Config(**sdk_config).retry_on_failure is False


@pytest.mark.parametrize(
    "settings",
    [
        {"rate_limit_retry_enabled": "yes"},
        {"rate_limit_max_retries": -1},
        {"rate_limit_backoff_base": 0},
        {"rate_limit_backoff_max": 0.1},
    ],
)
def test_an_invalid_setting_is_refused_before_a_client_is_built(settings: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="Infrahub adapter setting 'rate_limit_"):
        _config(settings)


def test_the_adapters_own_resend_reads_the_same_four_settings() -> None:
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    adapter.write_settings = {
        "rate_limit_retry_enabled": False,
        "rate_limit_max_retries": 4,
        "rate_limit_backoff_base": 0.25,
        "rate_limit_backoff_max": 7,
    }

    policy = adapter._shed_resend_policy()

    assert (policy.enabled, policy.max_retries, policy.backoff_base, policy.backoff_max) == (False, 4, 0.25, 7.0)
