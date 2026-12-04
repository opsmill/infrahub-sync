"""Resolve the adapter and its model in an environment with the Nautobot project installed."""

from infrahub_sync.plugin_loader import PluginLoader
from infrahub_sync_nautobot import NautobotAdapter, NautobotModel


def test_local_loader_finds_the_nautobot_adapter_and_model() -> None:
    assert PluginLoader().resolve("nautobot") is NautobotAdapter
    assert PluginLoader().resolve("nautobot", default_class_candidates=("Model",)) is NautobotModel
