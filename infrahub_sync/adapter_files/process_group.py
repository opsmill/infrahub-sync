"""Run one program of a build in a process group of its own, within the time limit of the build.

The download step runs ``uv`` and the build process runs Python; each starts in a new session, so it
leads a process group of its own. When the time limit of the build passes, the whole group is ended
with ``SIGKILL``, so a program that started another program leaves none behind (FR-067a, contracts
``adapter-file.md``, "The build"). The time limit is one :class:`Deadline` for the whole build: each
program gets the time that is left, so several programs together never pass it.
"""

from __future__ import annotations

import os
import signal
import subprocess  # noqa: S404 -- argument lists only, no shell
import time
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import IO, TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = ["Deadline", "Finished", "ProgramNotStartedError", "TimeLimitPassedError", "run_in_process_group"]


class TimeLimitPassedError(Exception):
    """The time limit of the build passed; every process of the group was ended."""


class ProgramNotStartedError(Exception):
    """The program could not be started. The message names the program and the class of the error."""


@dataclass(frozen=True)
class Deadline:
    """The end of the time limit of one build, on the monotonic clock of this process."""

    end: float

    @classmethod
    def after(cls, seconds: float) -> Deadline:
        """Return the deadline ``seconds`` from now."""
        return cls(time.monotonic() + seconds)

    def remaining(self) -> float:
        """Return the seconds left, never below zero."""
        return max(0.0, self.end - time.monotonic())


@dataclass(frozen=True)
class Finished:
    """A program that ended: its exit code and what it wrote, as text."""

    returncode: int
    stdout: str
    stderr: str


def _end_group(process: subprocess.Popen[str]) -> None:
    """End every process of the group that ``process`` leads, and wait for ``process``."""
    with suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
    with suppress(subprocess.TimeoutExpired):
        process.communicate(timeout=5)


def run_in_process_group(
    arguments: Sequence[str],
    *,
    env: Mapping[str, str],
    cwd: Path,
    deadline: Deadline,
    stdin_path: Path | None = None,
    stdout_path: Path | None = None,
) -> Finished:
    """Run ``arguments`` with exactly ``env`` in ``cwd``, in a new process group, until ``deadline``.

    Standard input is closed, or read from ``stdin_path``. With ``stdout_path``, the program writes
    its standard output to that file as bytes, and ``Finished.stdout`` is empty: the reader of an
    adapter source reads the content of files that way, unchanged. The program gets ``env`` and
    nothing else of this process.

    Raises:
        TimeLimitPassedError: the deadline passed, before or while the program ran. The group was ended.
        ProgramNotStartedError: the program could not be started.
    """
    remaining = deadline.remaining()
    if remaining <= 0:
        raise TimeLimitPassedError
    with ExitStack() as files:
        stdin: IO[bytes] | int = (
            subprocess.DEVNULL if stdin_path is None else files.enter_context(stdin_path.open("rb"))
        )
        stdout: IO[bytes] | int = (
            subprocess.PIPE if stdout_path is None else files.enter_context(stdout_path.open("wb"))
        )
        return _run(arguments, env=env, cwd=cwd, remaining=remaining, stdin=stdin, stdout=stdout)


def _run(
    arguments: Sequence[str],
    *,
    env: Mapping[str, str],
    cwd: Path,
    remaining: float,
    stdin: IO[bytes] | int,
    stdout: IO[bytes] | int,
) -> Finished:
    try:
        # The `with process` block below ends the process in every case.
        process = subprocess.Popen(  # noqa: S603  # pylint: disable=consider-using-with
            list(arguments),
            cwd=cwd,
            env=dict(env),
            stdin=stdin,
            stdout=stdout,
            stderr=subprocess.PIPE,
            # git and uv may write a message in another encoding: a byte that is not UTF-8 becomes
            # U+FFFD, so the caller refuses the program's failure instead of raising here.
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
    except OSError as error:
        msg = f"the program {Path(arguments[0]).name!r} cannot be started ({type(error).__name__})"
        raise ProgramNotStartedError(msg) from None
    with process:
        try:
            output, errors = process.communicate(timeout=remaining)
        except subprocess.TimeoutExpired:
            _end_group(process)
            raise TimeLimitPassedError from None
        except BaseException:
            _end_group(process)
            raise
        # A program that ended may leave a child behind in its group; end the group in every case.
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    return Finished(process.returncode, output or "", errors or "")
