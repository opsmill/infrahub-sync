"""Test adapter search path parsing and resolution."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from infrahub_sync.plugin_loader import PluginLoader


@pytest.mark.parametrize(
    ("separator", "value", "expected"),
    [
        pytest.param(";", r"C:\adapters", [r"C:\adapters"], id="windows-single-drive"),
        pytest.param(";", r"C:\adapters;D:\plugins", [r"C:\adapters", r"D:\plugins"], id="windows-drive-list"),
        pytest.param(":", "/opt/adapters", ["/opt/adapters"], id="posix-single"),
        pytest.param(":", "/opt/adapters:relative", ["/opt/adapters", "relative"], id="posix-colon-list"),
        pytest.param(":", "/opt/a:b;relative", ["/opt/a:b", "relative"], id="posix-semicolon-list"),
    ],
)
def test_env_paths_precede_configured_paths(
    monkeypatch: pytest.MonkeyPatch, separator: str, value: str, expected: list[str]
) -> None:
    monkeypatch.setattr(os, "pathsep", separator)
    monkeypatch.setenv("INFRAHUB_SYNC_ADAPTER_PATHS", value)

    loader = PluginLoader.from_env_and_args(adapter_paths=["configured"])

    assert loader.adapter_paths == [str(Path(path).absolute()) for path in [*expected, "configured"]]


def test_later_failing_adapter_path_keeps_earlier_resolved_class(tmp_path: Path) -> None:
    working = tmp_path / "working"
    broken = tmp_path / "broken"
    working.mkdir()
    broken.mkdir()
    (working / "external_probe.py").write_text("class WorkingAdapter:\n    pass\n")
    (broken / "external_probe.py").write_text("import module_that_does_not_exist_anywhere\n")

    loader = PluginLoader(adapter_paths=[str(working), str(broken)])
    # Both probe modules, including the one whose import fails part-way, stay out of the
    # interpreter's module table once the test ends.
    with patch.dict(sys.modules):
        cls = loader._resolve_from_filesystem("external_probe", "WorkingAdapter", ())

    assert cls is not None
    assert cls.__name__ == "WorkingAdapter"
