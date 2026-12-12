# ruff: noqa: INP001, PTH123, S404, S603, T201
"""Runs each measurement case several times and reports wall time, CPU time and peak memory.

Each case is a child process; os.wait4 gives its user and system CPU time and its peak
resident set size. The mock server is a separate process and is not counted.

Usage: run_bench.py <output.json> <runs> <case-name>=<command> ...
"""

import json
import os
import shlex
import statistics
import subprocess
import sys
import time


def run_once(command: list[str]) -> dict:
    started = time.monotonic()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if process.stdout is None or process.stderr is None:
        raise RuntimeError("the command was started without pipes")  # noqa: EM101, TRY003
    stdout, stderr = process.stdout.read(), process.stderr.read()
    _, status, usage = os.wait4(process.pid, 0)
    wall = time.monotonic() - started
    process.returncode = os.waitstatus_to_exitcode(status)
    return {
        "exit": process.returncode,
        "wall_s": wall,
        "user_s": usage.ru_utime,
        "sys_s": usage.ru_stime,
        "cpu_s": usage.ru_utime + usage.ru_stime,
        "peak_rss_mb": usage.ru_maxrss / 1024,
        "stdout": stdout.decode().strip(),
        "stderr": stderr.decode().strip()[-400:],
    }


def main() -> None:
    output, runs = sys.argv[1], int(sys.argv[2])
    results = {}
    for spec in sys.argv[3:]:
        name, _, command = spec.partition("=")
        samples = [run_once(shlex.split(command)) for _ in range(runs)]
        ok = all(s["exit"] == 0 for s in samples)
        summary = {
            "ok": ok,
            "runs": runs,
            "wall_s": statistics.median(s["wall_s"] for s in samples),
            "cpu_s": statistics.median(s["cpu_s"] for s in samples),
            "user_s": statistics.median(s["user_s"] for s in samples),
            "sys_s": statistics.median(s["sys_s"] for s in samples),
            "peak_rss_mb": statistics.median(s["peak_rss_mb"] for s in samples),
            "wall_min_max": [min(s["wall_s"] for s in samples), max(s["wall_s"] for s in samples)],
            "last_stdout": samples[-1]["stdout"],
            "last_stderr": samples[-1]["stderr"],
        }
        results[name] = summary
        print(
            f"{name:34s} ok={ok!s:5s} wall={summary['wall_s']:7.2f}s cpu={summary['cpu_s']:7.2f}s "
            f"(user {summary['user_s']:.2f} sys {summary['sys_s']:.2f}) peak={summary['peak_rss_mb']:8.1f}MB  "
            f"[{summary['wall_min_max'][0]:.2f}-{summary['wall_min_max'][1]:.2f}]  {summary['last_stdout'][:90]}",
            flush=True,
        )
        if not ok:
            print("   stderr:", summary["last_stderr"], flush=True)
    with open(output, "w", encoding="utf-8") as handle:
        json.dump(results, handle, indent=2)


if __name__ == "__main__":
    main()
