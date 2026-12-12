"""Settings of the Infrahub adapter for the retry of requests that Infrahub sheds with HTTP 429.

Infrahub's API backpressure (enabled by default) answers a request it sheds with HTTP 429, a
`Retry-After` header and the header `X-Infrahub-Admission: shed`, before any handler runs. A shed
request did no work on the server, so sending it again is safe for queries and mutations alike.

infrahub-sdk retries every request that receives HTTP 429: `execute_graphql` (and so every query,
`filters`, `all`, `get` and `node.save`), the REST GET, POST and PUT requests. It waits the
`Retry-After` seconds when the header is present, clamped to `rate_limit_backoff_max`, and
otherwise a jittered exponential backoff (`rate_limit_backoff_base * 2**attempt`, clamped to
`rate_limit_backoff_max`). It logs a WARNING per retry on the `infrahub_sdk` logger, with the
URL and the retry number, and raises `infrahub_sdk.exceptions.RateLimitError` once the
retries are spent.

This module maps the adapter settings to that SDK configuration. The adapter changes one
default of the SDK: `rate_limit_max_retries` is 30 instead of 10. Infrahub advises a
`Retry-After` of 1, 5 or 10 seconds by load level, up to 30 seconds under sustained load, so the
SDK's 10 retries last only about 10 seconds at the mildest level, which is short for a sync that
writes thousands of nodes. With 30 retries, a request waits at most
`30 * min(Retry-After, rate_limit_backoff_max)` seconds in total: 30 seconds at the mildest level
and 15 minutes at Infrahub's maximum advice of 30 seconds. When the responses have no
`Retry-After` header, each wait is at most `rate_limit_backoff_max`, 60 seconds by default, so a
request waits at most 30 minutes in total with the default settings.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

DEFAULT_RATE_LIMIT_MAX_RETRIES = 30
"""Retries after the first attempt of a request that receives HTTP 429 (the SDK default is 10)."""


def _env_is_set(name: str) -> bool:
    """Return whether the environment sets `name`; the SDK matches its variables without regard to case."""
    return any(key.upper() == name for key in os.environ)


def _bool_setting(settings: Mapping[str, Any], name: str) -> bool | None:
    """Return the boolean setting `name`, or None when it is not set.

    Raises:
        ValueError: The setting is not a boolean.
    """
    value = settings.get(name)
    if value is None:
        return None
    if not isinstance(value, bool):
        msg = f"Infrahub adapter setting '{name}' must be true or false, got {value!r}"
        # A ValueError like the other settings of the adapter: the sync configuration is invalid.
        raise ValueError(msg)  # noqa: TRY004
    return value


def _non_negative_int_setting(settings: Mapping[str, Any], name: str) -> int | None:
    """Return the integer setting `name`, or None when it is not set.

    Raises:
        ValueError: The setting is not an integer of at least 0.
    """
    value = settings.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        msg = f"Infrahub adapter setting '{name}' must be an integer of at least 0, got {value!r}"
        raise ValueError(msg)
    return value


def _positive_number_setting(settings: Mapping[str, Any], name: str) -> float | None:
    """Return the number setting `name` as a float, or None when it is not set.

    Raises:
        ValueError: The setting is not a number greater than 0.
    """
    value = settings.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < float("inf"):
        msg = f"Infrahub adapter setting '{name}' must be a number greater than 0, got {value!r}"
        raise ValueError(msg)
    return float(value)


def rate_limit_config(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Return the SDK configuration of the retry of requests that receive HTTP 429.

    A setting takes precedence over the SDK's environment variable, which takes precedence over
    the adapter's default. The settings, in the adapter settings of a source or a destination:

    - `rate_limit_retry_enabled` (bool, default true): retry a request that receives HTTP 429.
    - `rate_limit_max_retries` (int, default 30): retries after the first attempt; the
      environment variable is `INFRAHUB_RATE_LIMIT_MAX_RETRIES`.
    - `rate_limit_backoff_base` (seconds, SDK default 0.5): base of the exponential backoff used
      when the response has no `Retry-After` header.
    - `rate_limit_backoff_max` (seconds, SDK default 60): longest wait before one retry; it also
      clamps `Retry-After`.

    Raises:
        ValueError: A setting has a value of the wrong type or out of range.
    """
    config: dict[str, Any] = {}

    enabled = _bool_setting(settings, "rate_limit_retry_enabled")
    if enabled is not None:
        config["rate_limit_retry_enabled"] = enabled

    max_retries = _non_negative_int_setting(settings, "rate_limit_max_retries")
    if max_retries is not None:
        config["rate_limit_max_retries"] = max_retries
    elif not _env_is_set("INFRAHUB_RATE_LIMIT_MAX_RETRIES"):
        config["rate_limit_max_retries"] = DEFAULT_RATE_LIMIT_MAX_RETRIES

    for name in ("rate_limit_backoff_base", "rate_limit_backoff_max"):
        value = _positive_number_setting(settings, name)
        if value is not None:
            config[name] = value

    return config
