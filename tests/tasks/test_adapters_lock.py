"""`invoke adapters.lock`: each lock holds the libraries that Sync provides at their versions (spec 031, FR-048a).

A recording context stands in for `uv`, so the tests need neither `uv` nor the network.
`tests/test_provided_libraries.py` checks the locks that the task wrote.
"""

from __future__ import annotations

import json
import shlex
from typing import TYPE_CHECKING

from invoke import Context, Result

from tasks import adapters

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _provided(path: Path, libraries: dict[str, str]) -> Path:
    document = {"libraries": [{"name": name, "version": version, "modules": []} for name, version in libraries.items()]}
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_the_pins_state_each_provided_library_at_its_version(tmp_path: Path) -> None:
    path = _provided(tmp_path / "provided_libraries.json", {"anyio": "4.15.1", "infrahub-sdk": "1.20.0"})

    assert adapters.provided_library_pins(path) == ["anyio==4.15.1", "infrahub-sdk==1.20.0"]


def test_the_pins_of_the_repository_name_every_provided_library() -> None:
    document = json.loads(adapters.PROVIDED_LIBRARIES_PATH.read_text(encoding="utf-8"))

    pins = adapters.provided_library_pins()

    assert len(pins) == len(document["libraries"]) > 100
    assert {pin.partition("==")[0] for pin in pins} == {library["name"] for library in document["libraries"]}


def test_the_command_holds_each_pin_for_this_run_only() -> None:
    """`--upgrade-package` sets the version for the run; a constraint would be recorded in the project."""
    command = adapters.lock_command(["anyio==4.15.1", "certifi==2026.10.19"])

    assert shlex.split(command) == [
        "uv",
        "lock",
        "--upgrade-package",
        "anyio==4.15.1",
        "--upgrade-package",
        "certifi==2026.10.19",
    ]


def test_the_task_locks_every_project_with_the_pins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("beta", "alpha"):
        (tmp_path / "adapters" / name).mkdir(parents=True)
        (tmp_path / "adapters" / name / "pyproject.toml").write_text("", encoding="utf-8")
    (tmp_path / "adapters" / "notes").mkdir()
    provided = _provided(tmp_path / "provided_libraries.json", {"anyio": "4.15.1", "pydantic": "2.13.1"})
    monkeypatch.setattr(adapters, "ADAPTER_PROJECTS_PATH", tmp_path / "adapters")
    monkeypatch.setattr(adapters, "PROVIDED_LIBRARIES_PATH", provided)
    monkeypatch.setattr(adapters, "REPO_BASE", tmp_path)
    commands: list[tuple[str, str]] = []

    class Recording(Context):
        def run(self, command: str, **kwargs: object) -> Result:
            del kwargs
            commands.append((self.cwd, command))
            return Result(command=command)

    adapters.lock.body(Recording())

    expected = "uv lock --upgrade-package anyio==4.15.1 --upgrade-package pydantic==2.13.1"
    assert commands == [
        (str(tmp_path / "adapters" / "alpha"), expected),
        (str(tmp_path / "adapters" / "beta"), expected),
    ]
