# ruff: noqa: INP001, PLR2004, S404, S603, T201
"""Run bench.py three times for each code version, alternating, each run in a fresh process.

Usage: series.py ADDRESS. Writes results.jsonl next to this file. Takes no other argument.
"""

import os
import subprocess
import sys
from pathlib import Path

if len(sys.argv) != 2:
    sys.exit("usage: series.py ADDRESS")
HERE = Path(__file__).parent
ROOT = HERE.parent
PYTHON = "/Users/bkohler/automation/opsmill/infrahub-sync/.claude/worktrees/improve-grp-speed/.venv/bin/python"
OUT = HERE / "results.jsonl"
for repeat in range(3):
    for label in ("base", "head"):
        code = ROOT / f"{label}-code"
        env = {key: value for key, value in os.environ.items() if key not in {"INFRAHUB_ADDRESS", "INFRAHUB_URL"}}
        env["PYTHONPATH"] = str(code)
        print(f"run {repeat + 1} {label}", flush=True)
        done = subprocess.run(
            [PYTHON, str(HERE / "bench.py"), sys.argv[1], f"{label}-{repeat + 1}", str(code), str(OUT)],
            env=env,
            cwd=HERE,
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode:
            print(done.stdout[-2000:], done.stderr[-4000:], flush=True)
            sys.exit(f"{label} run {repeat + 1} failed")
print("done", flush=True)
