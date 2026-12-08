# Implementation report: spec 037

## Baseline (T002)

- Base branch merged (T001): `origin/feat/adapter-runtime-and-browser-session` at
  `64a0079f0cc24ef88942d0fc8520d2018921e3b7`, merged without conflicts in merge commit
  `ce986613877ac734f7069fb3dde29398e41fe5ce`.
- After the merge, the project requires Python 3.11 to 3.13 (`requires-python = ">=3.11,<3.14"`),
  `invoke tests.check-310` no longer exists, and code uses `datetime.UTC` instead of `timezone.utc`.
- Date: 2026-12-08
- Commands: `uv sync --extra dev --extra prefect --extra service`, then `uv run invoke tests.tests-unit`
  (Python 3.11)
- Result: 14171 passed, 0 failed, 6 skipped, 6 xfailed, 168 warnings, in 125 seconds.
- Failing tests: none.

This count of 14171 passing tests is the baseline for SC-004.
