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

## T039: final check after the documents of Phase 10

- Date and time: 2026-12-08T18:14:50Z (start of lint) to 2026-12-08T18:18:23Z (start of the
  T001 run, which took 8.10 seconds), UTC.
- Branch: `036-write-non-infrahub-destinations`, head `48781d1da9080760d0a51fd9910b267d74f78de4`.
- Machine: macOS (Darwin 25.6.0), run on the developer workstation.

### Lint

- Command: `uv run invoke lint`, from 2026-12-08T18:14:50Z to 2026-12-08T18:15:16Z.
- Result: exit code 0. `rumdl`: "Success: No issues found in 209 files". `ty` printed 40
  warnings and no error: 38 `unused-ignore-comment` and 2 `possibly-missing-submodule`.
- `pyproject.toml` holds no `[[tool.ty.overrides]]` block (0 matches).
- The first run, at 2026-12-08T18:14:43Z, failed in `rumdl` with 10 `MD007` findings in
  `docs/superpowers/specs/2026-12-08-write-non-infrahub-destinations-design.md`, a file that this
  run did not write. Commit `2fb70f4cc` indents those nested lists; the text is unchanged.

### Full unit tier

- Command: `env -u FORCE_COLOR uv run invoke tests.tests-unit`, from 2026-12-08T18:16:09Z to
  2026-12-08T18:18:18Z.
- Result: 15936 passed, 5 skipped, 6 expected failures (xfail), 0 failed, in 126.96 seconds.

### T001: Infrahub fingerprints unchanged

- Command: `env -u FORCE_COLOR uv run pytest tests/runtime_schema/test_infrahub_fingerprint_unchanged.py -q`,
  at 2026-12-08T18:18:23Z.
- Result: 6 passed in 8.10 seconds.

### No change under `infrahub_sync/adapters/`

- `git diff --stat 6f4840351..HEAD -- infrahub_sync/adapters/`: empty.
- `git diff --stat feat/git-only-adapter-alpha -- infrahub_sync/adapters/`: empty. The local
  `feat/git-only-adapter-alpha` is at `8afb5f6ee` and is not an ancestor of this head.

### Documents and command line

- `uv run invoke docs.generate`, at 2026-12-08T18:15:23Z: exit code 0, no change to the generated
  files.
- `uv run invoke docs.docusaurus`, from 2026-12-08T18:15:27Z to 2026-12-08T18:15:41Z: exit code 0,
  "[SUCCESS] Generated static files in "build"", no broken link or anchor reported.
- `uv run rumdl check .`, at 2026-12-08T18:15:45Z: "Success: No issues found in 209 files".
- `uv run infrahub-sync --help`, `configs --help` and `runs --help`, at 2026-12-08T18:15:50Z:
  exit code 0 each.

The run through an installed destination adapter (T029, T030) and the live quickstart (T031)
wait for the adapter loader of spec 031 (T281, PR #465). The destination check as a worker job
(T027, T028, T032) waits for the product owner's decision on constitution Principle VI. None of
them was run.
