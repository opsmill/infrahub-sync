"""Matching interface addresses to routing-table prefixes in the Slurp'it adapter."""

from __future__ import annotations

import importlib
import ipaddress
import sys
from types import ModuleType
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable


@pytest.fixture
def is_subnet_of(monkeypatch: pytest.MonkeyPatch) -> Callable[..., bool]:
    """Import the adapter with a stand-in `slurpit` module, since the SDK is an optional dependency."""
    monkeypatch.setitem(sys.modules, "slurpit", ModuleType("slurpit"))
    monkeypatch.delitem(sys.modules, "infrahub_sync.adapters.slurpitsync", raising=False)
    module = importlib.import_module("infrahub_sync.adapters.slurpitsync")
    return module._is_subnet_of


@pytest.mark.parametrize(
    ("network", "prefix", "expected"),
    [
        pytest.param("10.0.0.1/32", "10.0.0.0/24", True, id="ipv4-inside"),
        pytest.param("10.0.1.1/32", "10.0.0.0/24", False, id="ipv4-outside"),
        pytest.param("2001:db8::1/128", "2001:db8::/32", True, id="ipv6-inside"),
        pytest.param("10.0.0.1/32", "2001:db8::/32", False, id="ipv4-address-ipv6-prefix"),
        pytest.param("2001:db8::1/128", "10.0.0.0/8", False, id="ipv6-address-ipv4-prefix"),
    ],
)
def test_is_subnet_of(is_subnet_of: Callable[..., bool], network: str, prefix: str, *, expected: bool) -> None:
    assert is_subnet_of(ipaddress.ip_network(network), ipaddress.ip_network(prefix)) is expected
