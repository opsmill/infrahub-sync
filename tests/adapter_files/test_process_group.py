"""The time limit of a build ends the whole process group of a program (spec 031, FR-067a)."""

from __future__ import annotations

import os
import sys
import time
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.adapter_files.process_group import (
    Deadline,
    ProgramNotStartedError,
    TimeLimitPassedError,
    run_in_process_group,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="process groups are POSIX")

# Starts a child that writes its process identifier and sleeps, then sleeps itself.
_PARENT = """
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
open(sys.argv[1], "w").write(str(child.pid))
time.sleep(60)
"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A child that was ended but not yet reaped by its parent still answers; read its state.
    try:
        waited, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return True
    return waited == 0


def test_the_time_limit_ends_the_program_and_its_children(tmp_path: Path) -> None:
    pid_file = tmp_path / "child.pid"

    with pytest.raises(TimeLimitPassedError):
        run_in_process_group(
            [sys.executable, "-c", _PARENT, str(pid_file)], env={}, cwd=tmp_path, deadline=Deadline.after(3)
        )

    child = int(pid_file.read_text())
    for _ in range(50):
        if not _alive(child):
            break
        time.sleep(0.1)
    assert not _alive(child)


def test_the_program_gets_only_the_given_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFRAHUB_SYNC_API_TOKEN", "a-setting-of-the-worker")

    finished = run_in_process_group(
        [sys.executable, "-I", "-c", "import os, json; print(json.dumps(sorted(os.environ)))"],
        env={"ONLY": "this"},
        cwd=tmp_path,
        deadline=Deadline.after(30),
    )

    assert finished.returncode == 0
    assert "INFRAHUB_SYNC_API_TOKEN" not in finished.stdout
    assert '"ONLY"' in finished.stdout


def test_a_passed_deadline_starts_nothing(tmp_path: Path) -> None:
    with pytest.raises(TimeLimitPassedError):
        run_in_process_group([sys.executable, "-c", "pass"], env={}, cwd=tmp_path, deadline=Deadline(0.0))


def test_a_missing_program_is_named(tmp_path: Path) -> None:
    with pytest.raises(ProgramNotStartedError, match="no-such-program"):
        run_in_process_group([str(tmp_path / "no-such-program")], env={}, cwd=tmp_path, deadline=Deadline.after(5))


def test_output_that_is_not_utf8_is_read_with_replacement_characters(tmp_path: Path) -> None:
    """A message of git or uv in another encoding must not raise: the install refuses it as a program failure."""
    program = "import sys; sys.stdout.buffer.write(b'out \\xff'); sys.stderr.buffer.write(b'fatal: \\xe9chec')"

    finished = run_in_process_group([sys.executable, "-c", program], env={}, cwd=tmp_path, deadline=Deadline.after(30))

    assert finished.stdout == "out �"
    assert finished.stderr == "fatal: �chec"
