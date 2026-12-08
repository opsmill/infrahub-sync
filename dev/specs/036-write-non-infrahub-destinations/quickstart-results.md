# Spec 036 test results

This file records the test runs of spec 036. The live quickstart against the Peering Manager demo
(T031 in [tasks.md](./tasks.md), steps in [quickstart.md](./quickstart.md)) has not been run: it
waits for PR #465. No result of the live quickstart is recorded here.

## T019: Infrahub fingerprints and the full unit tier after Phases 3 and 4

- Date and time: 2026-12-08T16:55:44Z (start) to 2026-12-08T16:57:54Z (end), UTC.
- Branch: `036-write-non-infrahub-destinations`, head `2a917faba44280de02c25effad5ffc93decd11eb`.
- Machine: macOS (Darwin 25.6.0), Python 3.11.8, run on the developer workstation.

### Full unit tier

- Command: `env -u FORCE_COLOR uv run invoke tests.tests-unit`. The task runs
  `pytest -m "not integration and not smoke and not docker and not compose" -n auto`.
- Result: 14250 passed, 5 skipped, 6 expected failures (xfail), 0 failed, in 127 seconds.

The first run, at 2026-12-08T16:52:49Z with the same command but without `env -u FORCE_COLOR`, had
7 failures in `tests/cli/test_adapters_command.py` and `tests/cli/test_convert_command.py`
(14243 passed, 5 skipped, 6 xfailed). The shell of that run sets `FORCE_COLOR=0`. The command line
library reads any value of `FORCE_COLOR` as a request for color, so the usage errors contain color
codes and the tests that compare the error text fail. This branch did not cause these failures:

- The same 7 tests fail at the base commit `6f4840351` with `FORCE_COLOR=0` set.
- The same 8 selected tests pass at the base commit and on this branch when `FORCE_COLOR` is unset.

### T001: Infrahub fingerprints unchanged

- Command: `uv run pytest tests/runtime_schema/test_infrahub_fingerprint_unchanged.py`.
- Result: 6 passed, at 2026-12-08T16:57:54Z. The tests also ran and passed inside the full unit
  tier above.

## Final check after the rebase onto `feat/adapter-runtime-and-browser-session`

This section replaces the T039 check at `48781d1da`, which ran before the rebase.

- Date: 2026-12-08, UTC.
- Branch: `036-write-non-infrahub-destinations`, rebased onto `55c8cbd90`
  (`origin/feat/adapter-runtime-and-browser-session`), head `8bcd64c9d`. This file and the report are
  committed after that head and change no code.
- Machine: macOS (Darwin 25.6.0), run on the developer workstation.

### Full unit tier

- Command: `env -u FORCE_COLOR uv run invoke tests.tests-unit`. The task runs
  `pytest -m "not integration and not smoke and not docker and not compose" -n auto`.
- Result: 16024 passed, 5 skipped, 6 expected failures (xfail), 0 failed, in 140.56 seconds.

### Lint

- Command: `uv run invoke lint`.
- Result: exit code 0. `rumdl`: "Success: No issues found in 211 files". Ruff: "All checks passed!".
  `ty` printed 38 warnings and no error: 36 `unused-ignore-comment` and 2 `possibly-missing-submodule`.
- `pyproject.toml` holds no `[[tool.ty.overrides]]` block (0 matches).

### T001: Infrahub fingerprints unchanged

- Command: `env -u FORCE_COLOR uv run pytest tests/runtime_schema/test_infrahub_fingerprint_unchanged.py -q`.
- Result: 6 passed. The six pinned values were not changed by the rebase.

### One change under `infrahub_sync/adapters/`

- `git diff --stat origin/feat/adapter-runtime-and-browser-session..HEAD -- infrahub_sync/adapters/`: 1 file
  changed, 2 insertions, 1 deletion. It is the edit that the product owner allowed for T017: the `peers`
  parameter of `apply_planned_operation` in `infrahub_sync/adapters/infrahub.py` is typed with the
  `PeerResolver` Protocol.

### Documents

- `uv run invoke docs.generate`: exit code 0, no change to the generated files.

The run through an installed destination adapter (T029, T030) and the live quickstart (T031)
wait for the adapter loader of spec 031 (T281, PR #465). The destination check as a worker job
(T027, T028, T032) waits for the product owner's decision on constitution Principle VI. None of
them was run.
