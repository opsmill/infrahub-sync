"""`infrahub-sync apply` refuses a cached plan built against a different destination schema."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

from infrahub_sync.cli import app

if TYPE_CHECKING:
    import pytest

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"
RUN_ID = "test-run"


def _run_apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cached: str, current: str) -> tuple[int, MagicMock]:
    """Run `apply` against a run dir holding `cached`, with a live schema hashing to `current`."""
    monkeypatch.setenv("INFRAHUB_SYNC_CACHE_DIR", str(tmp_path))
    run_dir = tmp_path / "from-netbox" / RUN_ID
    run_dir.mkdir(parents=True)
    hash_path = run_dir / "schema-sub-hash.txt"
    if cached:
        hash_path.write_text(cached)

    ptd = MagicMock()
    ptd.run_dir = run_dir
    ptd.run_id = RUN_ID
    ptd.schema_subhash = current

    def build_potenda(**_kwargs: object) -> MagicMock:
        # get_potenda_from_instance stores the hash of the live schema in the run dir.
        if current:
            hash_path.write_text(current)
        return ptd

    with patch("infrahub_sync.cli.get_potenda_from_instance", side_effect=build_potenda):
        result = CliRunner().invoke(
            app,
            ["apply", "--name", "from-netbox", "--directory", str(EXAMPLES_DIR), "--run-id", RUN_ID],
        )
    return result.exit_code, ptd


def test_apply_refuses_plan_built_against_other_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exit_code, ptd = _run_apply(tmp_path, monkeypatch, cached="aaaaaaaaaaaa", current="bbbbbbbbbbbb")

    assert exit_code != 0
    ptd.apply_plan.assert_not_called()
    # The plan keeps its own hash, so a second apply is refused as well.
    assert (tmp_path / "from-netbox" / RUN_ID / "schema-sub-hash.txt").read_text() == "aaaaaaaaaaaa"
    assert not (tmp_path / "from-netbox" / RUN_ID / "run.json").exists()


def test_apply_runs_plan_built_against_same_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exit_code, ptd = _run_apply(tmp_path, monkeypatch, cached="aaaaaaaaaaaa", current="aaaaaaaaaaaa")

    assert exit_code == 0
    ptd.apply_plan.assert_called_once()


def test_apply_runs_plan_without_stored_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exit_code, ptd = _run_apply(tmp_path, monkeypatch, cached="", current="bbbbbbbbbbbb")

    assert exit_code == 0
    ptd.apply_plan.assert_called_once()
