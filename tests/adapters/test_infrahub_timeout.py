"""The `timeout` setting of the Infrahub destination sets the SDK request timeout."""

from __future__ import annotations

import pytest

from infrahub_sync.adapters.infrahub import DEFAULT_SDK_TIMEOUT, sdk_timeout


def test_timeout_defaults_to_60_seconds() -> None:
    assert sdk_timeout({}) == DEFAULT_SDK_TIMEOUT == 60


def test_timeout_setting_overrides_the_default() -> None:
    assert sdk_timeout({"timeout": 600}) == 600


@pytest.mark.parametrize("value", [0, -5, "600", 1.5, True])
def test_timeout_rejects_values_that_are_not_positive_integers(value: object) -> None:
    with pytest.raises(ValueError, match="timeout must be a positive integer"):
        sdk_timeout({"timeout": value})
