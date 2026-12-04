"""Resolve the adapter and its model in an environment with the IP Fabric project installed."""

from infrahub_sync.plugin_loader import PluginLoader
from infrahub_sync_ipfabricsync import IpfabricsyncAdapter, IpfabricsyncModel


def test_local_loader_finds_the_ip_fabric_adapter_and_model() -> None:
    assert PluginLoader().resolve("ipfabricsync") is IpfabricsyncAdapter
    assert PluginLoader().resolve("ipfabricsync", default_class_candidates=("Model",)) is IpfabricsyncModel
