"""The run folder's record of how each side read, and the count of plans since a full plan (spec 038, FR-018)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.cache.incremental import READ_MODES_FILE, plans_since_full_read, record_read_modes

if TYPE_CHECKING:
    from pathlib import Path

FULL = {"A": "full", "B": "full"}
WARM = {"A": "full", "B": "incremental"}


def _run(cache_root: Path, name: str, *, status: str = "dry-run", modes: object = None) -> Path:
    run_dir = cache_root / name
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({"status": status}), encoding="utf-8")
    if modes is not None:
        (run_dir / READ_MODES_FILE).write_text(json.dumps(modes), encoding="utf-8")
    return run_dir


def test_record_read_modes_writes_both_sides(tmp_path: Path) -> None:
    record_read_modes(tmp_path / "run", {"A": True, "B": False})

    assert json.loads((tmp_path / "run" / READ_MODES_FILE).read_text(encoding="utf-8")) == WARM


def test_record_read_modes_refuses_a_missing_side(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must name sides"):
        record_read_modes(tmp_path, {"A": True})


def test_no_successful_plan_counts_zero(tmp_path: Path) -> None:
    assert plans_since_full_read(tmp_path / "missing") == 0


def test_the_plans_after_the_last_full_plan_are_counted(tmp_path: Path) -> None:
    _run(tmp_path, "r1", modes=WARM)
    _run(tmp_path, "r2", modes=FULL)
    _run(tmp_path, "r3", modes=WARM)
    _run(tmp_path, "r4", modes={"A": "incremental", "B": "full"})

    assert plans_since_full_read(tmp_path) == 2


def test_a_run_that_did_not_succeed_is_not_counted(tmp_path: Path) -> None:
    _run(tmp_path, "r1", modes=FULL)
    _run(tmp_path, "r2", status="failed", modes=WARM)
    _run(tmp_path, "r3", status="applied", modes=WARM)

    assert plans_since_full_read(tmp_path) == 1


@pytest.mark.parametrize(
    "modes",
    [
        pytest.param(None, id="no-file"),
        pytest.param({"A": "full"}, id="one-side"),
        pytest.param([], id="not-a-mapping"),
        pytest.param({"A": "full", "B": "warm"}, id="unknown-mode"),
        pytest.param({"A": "full", "B": None}, id="null-mode"),
    ],
)
def test_a_newer_run_without_both_read_modes_makes_the_count_unknown(tmp_path: Path, modes: object) -> None:
    _run(tmp_path, "r1", modes=FULL)
    _run(tmp_path, "r2", modes=modes)

    assert plans_since_full_read(tmp_path) is None


def test_a_run_older_than_the_last_full_plan_does_not_matter(tmp_path: Path) -> None:
    _run(tmp_path, "r1")
    _run(tmp_path, "r2", modes=FULL)

    assert plans_since_full_read(tmp_path) == 0
