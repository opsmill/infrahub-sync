"""The checks of the numeric and write settings of the Infrahub destination (spec 039).

`write_batch_size` and `write_concurrency`, and the four `rate_limit_*` settings of the resend after
HTTP 429 (contracts/infrahub-write-settings.md). Each check returns the value, or `None` when the
setting is not set, and raises `ValueError` with the message of its finding. The configuration
check (`capabilities._validate_infrahub_settings`) and the adapter read the settings through them.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

# The checks of the write settings: the setting, the code of its finding, and the check.
WriteSettingCheck = tuple[str, str, Callable[[], object]]


def infrahub_positive_int_setting(name: str, value: object) -> int | None:
    """Return the integer setting `name` of the Infrahub adapter, or None when it is not set.

    Raises:
        ValueError: The setting is not an integer of at least 1.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        msg = f"Infrahub adapter setting '{name}' must be an integer of at least 1, got {value!r}"
        raise ValueError(msg)
    return value


# The SDK's base of the backoff after HTTP 429, which `rate_limit_backoff_max` may not be below when
# `rate_limit_backoff_base` is not set (spec 039, contracts/infrahub-write-settings.md).
SDK_RATE_LIMIT_BACKOFF_BASE = 0.5


def infrahub_bool_setting(name: str, value: object) -> bool | None:
    """Return the boolean setting `name` of the Infrahub adapter, or None when it is not set.

    Raises:
        ValueError: The setting is not a boolean.
    """
    if value is None:
        return None
    if not isinstance(value, bool):
        msg = f"Infrahub adapter setting '{name}' must be a boolean, got {value!r}"
        raise ValueError(msg)  # noqa: TRY004 -- the settings check reports a ValueError as a finding
    return value


def infrahub_non_negative_int_setting(name: str, value: object) -> int | None:
    """Return the integer setting `name` of the Infrahub adapter, or None when it is not set.

    Raises:
        ValueError: The setting is not an integer of at least 0.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        msg = f"Infrahub adapter setting '{name}' must be an integer of at least 0, got {value!r}"
        raise ValueError(msg)
    return value


def infrahub_positive_number_setting(name: str, value: object) -> float | None:
    """Return the number setting `name` of the Infrahub adapter, or None when it is not set.

    Raises:
        ValueError: The setting is not a finite number above 0.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        msg = f"Infrahub adapter setting '{name}' must be a finite number above 0, got {value!r}"
        raise ValueError(msg)
    return float(value)


def infrahub_backoff_max_setting(value: object, base: object) -> float | None:
    """Return `rate_limit_backoff_max`, or None when it is not set.

    The maximum may not be below `base`, the value of `rate_limit_backoff_base`, or the SDK's
    base when that setting is not set. A base that is not a finite number above 0 has its own finding,
    so the maximum is then checked alone.

    Raises:
        ValueError: The setting is not a finite number above 0, or is below the base.
    """
    maximum = infrahub_positive_number_setting("rate_limit_backoff_max", value)
    if maximum is None:
        return None
    try:
        checked_base = infrahub_positive_number_setting("rate_limit_backoff_base", base)
    except ValueError:
        return maximum
    floor = SDK_RATE_LIMIT_BACKOFF_BASE if checked_base is None else checked_base
    if maximum < floor:
        msg = f"Infrahub adapter setting 'rate_limit_backoff_max' must not be below the backoff base {floor!r}, got {value!r}"
        raise ValueError(msg)
    return maximum


def infrahub_write_setting_checks(settings: Mapping[str, Any]) -> tuple[WriteSettingCheck, ...]:
    """The checks of the six write settings of spec 039, each with the code of its finding.

    A check reads its setting from `settings` when it runs; the caller runs it only for a setting
    that is present.
    """
    return (
        (
            "write_batch_size",
            "invalid-write-batch-size",
            lambda: infrahub_positive_int_setting("write_batch_size", settings["write_batch_size"]),
        ),
        (
            "write_concurrency",
            "invalid-write-concurrency",
            lambda: infrahub_positive_int_setting("write_concurrency", settings["write_concurrency"]),
        ),
        (
            "rate_limit_retry_enabled",
            "invalid-rate-limit-retry-enabled",
            lambda: infrahub_bool_setting("rate_limit_retry_enabled", settings["rate_limit_retry_enabled"]),
        ),
        (
            "rate_limit_max_retries",
            "invalid-rate-limit-max-retries",
            lambda: infrahub_non_negative_int_setting("rate_limit_max_retries", settings["rate_limit_max_retries"]),
        ),
        (
            "rate_limit_backoff_base",
            "invalid-rate-limit-backoff-base",
            lambda: infrahub_positive_number_setting("rate_limit_backoff_base", settings["rate_limit_backoff_base"]),
        ),
        (
            "rate_limit_backoff_max",
            "invalid-rate-limit-backoff-max",
            lambda: infrahub_backoff_max_setting(
                settings["rate_limit_backoff_max"], settings.get("rate_limit_backoff_base")
            ),
        ),
    )
