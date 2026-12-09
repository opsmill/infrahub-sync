# Implementation report: Maintained adapters are registered, not built into Sync

**Status**: INCOMPLETE. The run stopped on 2026-11-26 at the request of the product owner, with 68 of 102
tasks done, to hand the work to a new agent. [`handoff.md`](./handoff.md) is the entry point for that agent.
This file is the ledger of the run.

- Spec directory: `dev/specs/031-registered-adapters`
- Branch: `031-registered-adapters`, based on `feature/v3-develop` at `d222c4d3`
- Base commit of the implementation run: `50aa65ae`
- Last commit with code: `b4b7ee23`. The branch is about 118 commits ahead of `feature/v3-develop`
- Review mode: `/code-review` was chosen. NO REVIEW WAS PERFORMED, because the run stopped before its
  review phase
- Nothing is pushed and no pull request exists.

## Operating rules of this run

- **One agent edits the main worktree at a time.** Parallel agents work in isolated worktrees.
- **An isolated worktree is created from `main`.** The agent resets its own empty worktree to a commit of
  this branch as its first step, and commits early. A worktree with no change is removed when its agent stops.
- **A parallel track is brought in with `git cherry-pick <base>..<head>`**, only when the main worktree is
  clean and no agent is editing it.
- **Light checks in each chunk** (product owner, 2026-11-25): a chunk runs format, lint, `ruff check .` and
  only the test files it adds or changes, plus the test directories its change touches directly. It does
  not run the full unit tier or the PostgreSQL store tests.
- **The full unit tier runs at checkpoints only**, by the orchestrator, with no agent running: after a
  group of merges, before an adapter leaves the package, and before a pull request. The PostgreSQL store
  tests run once before a pull request.
- **At most two agents run at a time.** Six at once used a whole usage window in about 25 minutes.
- **The fallback until T073.** A source whose adapter has no registered version behaves exactly as before
  this work: no adapter row, nothing refused, the run loads the module of the package. Every existing test
  for the maintained adapters must keep passing unchanged.
- **Adapter moves are split in two.** A parallel step adds the project under `adapters/<name>/` next to the
  module. A later serial step removes the module, its packaged declaration and its vendor client.
- **Commits** carry only the trailer `Co-Authored-By`. No `Claude-Session` trailer.
- **Timing-sensitive tests** can fail when several agents load the computer and pass alone:
  `tests/test_benchmark_runner.py`, `tests/service/test_worker_termination.py`,
  `tests/service/test_service_worker_identity_recovery.py`.

## Chunk ledger

| Chunk | Tasks | Result | Commits (on this branch) |
| --- | --- | --- | --- |
| 1. Spike | T001 to T005 | Done. T004 measured with the Dockerfile without its `web` stage | `ca007db8`, `cc69e442` |
| 2. Scaffolding | T006 to T008 | Done | `87f26de6` |
| 3a. Declarations as data | T009 to T013 | Done | `036ed67b`, `fc26d239`, `94bf557e` |
| 3b. Readers use declarations | T014 to T016 | Done. Parity baseline unchanged | `d3e62e1e`, `c7aceb46`, `af2958ea`, `9e4d50ea` |
| 4a. Adapter file checks | T017 to T023 | Done. The shipped key list is empty on purpose | `2ed4a7f0`, `8661204f`, `73b31e23`, `4712702f` |
| 4b. `adapters build` | T024, T025 | Done | `fe85d527`, `f133fb26` |
| 5a. Registry store | T026 to T032 | Done. PostgreSQL exercised | `506a5d86`, `df9212ee` |
| 5b. Registration API and CLI | T033 to T038 | Done | `838b8c52`, `c9817b75`, `c79ade88`, `ecd64f11`, `9a736760` |
| 6a. Configurations use adapter versions | T039 to T043, T042a | Done. The decision record is `dev/adr/0058`. `destination.adapter` is still refused by the parser | `2a5b0f60`, `8cb335a1`, `be646ddc`, `c3fa2976`, `4fc4bf2b`, `15ca0830`, `807bb4b0` |
| B. Image and bootstrap | T057 to T060 | Done. The real `web` stage was not built | `ff661d28`, `2c700596`, `235cf3bc`, `37354484` |
| 6b. Runs load registered adapters | T044 to T049 | Done. The event for an adapter change through a new configuration version is still missing; a refused run counts as a failed run of a schedule (not tested) | `8b216596`, `30173c7c`, `62e23bd5`, `61c9693f`, `5677db00` |
| 7. Move configurations to another adapter version | T050 to T055 | Done. Also writes `adapter.moved` when a new configuration version changes the adapter version | `2c4d9051`, `ffc60c87`, `598664b9`, `599d7843`, `3f206c1d`, `f13021af` |
| 8. Removal, health check, refusal tests | T078 to T081, T061, T083 to T085 | Done. A refused scheduled run counts as a failed run of its schedule (research R14). A known race between a registration and a removal of the same file is documented, not fixed | `edb8de3b`, `94f87424`, `ca12d158`, `dcefec84`, `759b98db`, `5aa34130`, `2ad1b6b1` |
| E2E. End-to-end run in real stacks | Sections A to G of `quickstart-results.md`; fixes to the development stack | Done, with G partial (loading time). Test requests reached another running stack by mistake, see "Incident" | `0f798c72`, `c8f76744`, `650efc29`, `37bd5106`, `c5253207`, `20cc4ed9`, `216a177d`, `460708d7`, `b4b7ee23` |

Fix-up commits by the orchestrator: `585a6b32` (task text), `12e81473` (ticks for T057 to T060), and the
plan refinements after the spike.

## Adapter projects (first half of T063 to T072)

Each project is added next to the module of the package. No module is removed yet, so T063 to T072 are not
ticked.

| Adapter | State | Commits (on this branch) | Proof |
| --- | --- | --- | --- |
| `netbox` | In the branch | `e991e160` to `bc95e44a` (5) | 46 copied tests; plan fingerprint equal, module and file |
| `nautobot` | In the branch | `6caba45f`, `49d47cec`, `21693d45` | 25 copied tests; fingerprint equal |
| `genericrestapi` | In the branch | `d1f5a204`, `09b748e9`, `79512e91` | 3 copied tests; fingerprint equal |
| `aci` | In the branch | `5c171c7b`, `b2d6cb00`, `cc5a21b7` | 74 copied tests; fingerprint equal |
| `prometheus` | In the branch | `750a2415`, `981b0bfb`, `449ba207` | No test of its own; fingerprint equal in 4 cases |
| `slurpitsync` | In the branch | `1c1302cd`, `a95c6ab5`, `87b56f20` | 33 copied tests; loads from its file, plan of 7 rows |
| `ipfabricsync` | In the branch | `57f0e5c1` to `2d4a2bdf` (8) | 6 copied tests; loads in a Linux container, plan of 5 rows |
| `msgraphsync` | In the branch | `a6627694` to `22f240ec` (6) | 183 project tests; first declaration; credentials from settings |
| `peeringmanager` | In the branch | `28c1fe2b` (the `local-projects` mechanism), `34d827a4`, `72544188` | No test of its own; fingerprint equal, 9 exact actions; carries `genericrestapi` |
| `webex` | In the branch | `81a3791c`, `20c4d3a5`, `916db139`, `4b6903e6` | 146 project tests; first declaration; token only in a registered run; fingerprint equal on recorded pages |

## Remaining order

Main track, one chunk at a time:

1. Done: 6b.
2. Done, see `quickstart-results.md`: one real end-to-end run before anything is removed: build the image with all projects, start the
   development stack, register the test adapter, run `plan`. The development Compose file mounts the
   checkout over the installed package, so the stack reads the committed empty adapter list; this must be
   fixed before T073.
3. Done: US1, the move, T050 to T055. T056 belongs to the end-to-end run.
4. Done: US3, removal, T078 to T081. T082 is a quickstart run in a stack, not done.
5. Done: the health check T061 and the US4 tests T083 to T085. T086 is a quickstart run in a stack, not done.
6. The parity harness and the CI job for the adapter projects: T062.
7. The removal of each adapter from the package: the second half of T063 to T072, then T073 to T077.
8. US5, the release: T087 to T093. T087 needs the product owner.
9. Documentation and records: T094 to T101.

## Checks owed before a pull request

- Done on 2026-11-26 at commit `931fb533`, by one agent that changed no file:
    - The tests of each project (`uv run pytest` in `adapters/<name>/`): 516 passed, 2 skipped, 0 failed.
      Per project: `aci` 74, `genericrestapi` 3, `ipfabricsync` 6, `msgraphsync` 183, `nautobot` 25,
      `netbox` 46, `slurpitsync` 33, `webex` 146 passed and 2 skipped (both "Needs the Webex adapter ported
      to the V3 adapter contract"). `prometheus` and `peeringmanager` have no `tests/` directory:
      `prometheus` exits with code 5 (no tests collected); `peeringmanager` has no pytest table, so pytest
      reads the root `pyproject.toml` and exits with code 4 on the root `addopts`. T062 must handle both.
    - `uv run pytest -m network tests/adapters_parity/`: 90 passed, 2 skipped. The skips are the Linux
      `ipfabricsync` files, which a macOS computer cannot load.
    - One image built from this commit holds all ten adapter files (`peeringmanager` and `webex` for the
      first time), mode `0444`, and `image_adapters.json` lists the ten.
    - `uv run pytest -m docker tests/image tests/compose` on that image: 47 passed. The image must be built
      with the arguments `VERSION`, `REVISION` and `CREATED`, or three label tests fail.
- T062: no CI job runs the adapter project tests or the `network` tests yet.
- Before a module leaves the package, its parity test must assert literal expected rows, because the
  comparison "module equals file" disappears with the module.
- The adapter build ignores the project's `uv.lock` and resolves version ranges at build time. The
  Dockerfile states that the build stage resolves nothing. Decide: build from the project lock, or raise
  it with the product owner.
- Done at the final checkpoint: the search for a `Claude-Session` trailer (none found) and the full unit
  tier with no agent running.

## Open decisions for the product owner

- Loading time (SC-008). The Microsoft Graph file loads in 2.0 seconds and then 1.4 seconds on
  memory-backed space, and in 6.7 and 4.7 seconds on the development stack. The target for a later run is
  under 1 second. The product owner said on 2026-11-26 that this must be worked on.
- A refused scheduled run counts toward the stop of its schedule after five failures (research R14).
- The Webex service app cannot be used in a registered package: a stored credential holds one secret.
- The health check shows adapter names and versions on an endpoint that needs no sign-in.

- Which mount allows compiled code in Compose and Helm. The IP Fabric and Microsoft Graph files carry
  compiled libraries (research R23).
- The owner of the signing key (T087).
- The two departures from the brief listed in `alignment-check.md`.
- `msgraphsync`: `auth` is not an allowed setting; the Azure library still reads two environment
  variables that select the Microsoft cloud; the upper bounds of the client version ranges.
- A project's own `[tool.uv]` settings also reach the installer of the build, next to the new table.

## Local-pass evidence

Collected from each chunk report. Environment: macOS arm64, Python 3.11.8, unless stated.

Checkpoint of 2026-11-26 at commit `e290dbcc` (after Phase 9, T062, T076, T086, T109 and the removal of
`netbox`, `nautobot`, `prometheus` and `aci`), with Python 3.13.5: `uv run invoke tests.tests-unit` gave
`2 failed, 14150 passed, 12 skipped, 2 xfailed`. The two failures are
`tests/service/test_released_value_redaction.py::test_a_value_released_to_a_run_is_redacted_in_the_run_log_and_the_failure_cause`
and
`tests/runtime_schema/test_stored_credential_execution.py::test_an_error_raised_after_the_release_and_before_the_stage_collects_its_secrets_is_redacted`.
They fail the same way at `d222c4d3`, the base of this branch on `feature/v3-develop`, with Python 3.13.5 on this
computer, and pass at `e290dbcc` with Python 3.11.8. The expected log line of the test is missing from the
captured run log; the value is redacted in what is captured. So this branch did not cause them. Whether
they fail in CI on Python 3.13 is not known.

| Test | Type | Run command | Passed at (UTC) | Verbatim pass line |
| --- | --- | --- | --- | --- |
| `tests/service/test_settings_adapters.py` | unit | `uv run pytest tests/service/test_settings_adapters.py -v -p no:cacheprovider` | 2026-11-24T23:43:48Z | `104 passed in 6.91s` |
| `tests/adapter_files/test_declaration.py`, `test_packaged_declarations.py`, `tests/configuration/test_declaration_parity.py`, `tests/service/test_declared_request_error_modules.py` | unit | `uv run pytest <4 files> -q` | 2026-11-25T00:05:16Z | `569 passed in 0.77s` |
| Unit tier after chunk 3b | unit | `uv run invoke tests.tests-unit` | 2026-11-25T00:39:26Z | `13225 passed, 12 skipped, 2 xfailed, 186 warnings in 108.41s` |
| `tests/adapter_files/test_archive.py`, `test_libraries.py`, `test_signature.py`, `tests/test_provided_libraries.py` | unit | `uv run --isolated --python 3.13 --extra dev --extra service pytest <4 files> -q` | 2026-11-25T01:07:35Z | `178 passed in 4.49s` |
| `tests/adapter_files/test_build.py` | unit | `uv run pytest tests/adapter_files/test_build.py -q -o addopts=""` | 2026-11-25T01:30:48Z | `25 passed in 11.30s` |
| `tests/product_store/test_adapter_versions.py` | unit | `uv run pytest -q -p no:cacheprovider <file>` | 2026-11-25T10:33:50Z | `96 passed, 22 skipped in 2.51s` |
| Same, PostgreSQL 16 in Docker | integration | same with `PRODUCT_STORE_TEST_POSTGRESQL_DSN` and `-m integration` | 2026-11-25T10:34:26Z | `22 passed, 96 deselected in 9.50s` |
| `tests/product_store/test_receipt_kinds.py` | unit | `uv run pytest -q -p no:cacheprovider <file>` | 2026-11-25T10:33:54Z | `6 passed, 1 skipped in 6.20s` |
| `tests/service/test_adapter_events.py` | unit | same | 2026-11-25T10:34:02Z | `18 passed in 0.17s` |
| `tests/adapter_files/test_names.py` | unit | same | 2026-11-25T10:34:04Z | `13 passed in 0.11s` |
| Product store on PostgreSQL | integration | `uv run invoke tests.tests-product-store-postgresql` | 2026-11-25T10:34:40Z | `536 passed, 1683 deselected, 1 warning in 195.15s` |
| `tests/service/test_adapter_registration.py`, `tests/cli/test_parity_and_closure.py` | unit | `uv run pytest <files> -q -p no:cacheprovider -n 4` | 2026-11-25T11:17Z | `111 passed, 4 warnings in 13.23s` |
| `tests/client/test_adapters.py` | unit | `uv run pytest <file> -q -p no:cacheprovider` | 2026-11-25T11:13:36Z | `31 passed in 0.24s` |
| `tests/cli/test_adapters_command.py` | unit | same | 2026-11-25T11:13:38Z | `23 passed in 6.42s` |
| `tests/adapter_files/test_signature.py` | unit | same | 2026-11-25T11:13:46Z | `42 passed in 0.39s` |
| Unit tier after chunk 6a, new files `test_adapter_override.py`, `test_configuration_adapters.py`, `test_schedules_adapter_validation.py`, `test_config_adapter_version.py` | unit | `uv run invoke tests.tests-unit` | 2026-11-25T13:36:05Z | `1 failed, 13829 passed, 12 skipped, 2 xfailed`; the failure is the timing test `test_interrupted_v2_sync_kills_session_and_reaps_process`, which passes alone (`174 passed`) |
| Product store on PostgreSQL after chunk 6a | integration | `uv run invoke tests.tests-product-store-postgresql` | 2026-11-25T13:40:37Z | `566 passed, 1746 deselected` |
| `tests/adapter_files/test_image.py` | unit | `uv run pytest tests/adapter_files/test_image.py -q -p no:cacheprovider` | 2026-11-25T11:55:33Z | `37 passed in 13.06s` |
| `tests/service/test_bootstrap_adapters.py` | unit | same pattern | 2026-11-25T11:55:48Z | `34 passed, 1 warning in 3.48s` |
| `tests/image/test_build_context.py` | docker | `uv run pytest tests/image/test_build_context.py -q -p no:cacheprovider -m docker` | 2026-11-25T11:55:56Z | `1 passed in 7.61s` |
| Parity tests, unit tier, for `netbox`, `nautobot`, `genericrestapi`, `aci`, `prometheus`, `slurpitsync`, `ipfabricsync`, `msgraphsync` | unit | `uv run pytest -m "not network" tests/adapters_parity/test_<name>_project.py` | 2026-11-25, in each track's worktree | 5, 5, 6, 5, 5, 6, 7 and 11 passed |
| Parity tests with the `network` marker, same eight | network | `uv run pytest -m network tests/adapters_parity/test_<name>_project.py` | 2026-11-25, in each track's worktree | 12, 12, 6, 6, 14, 6, 9 (2 skipped) and 12 passed. Not run on the combined tip yet |
| Project test suites `adapters/<name>/tests` | unit | `uv run pytest` from each project | 2026-11-25, in each track's worktree | netbox 46, nautobot 25, genericrestapi 3, aci 74, slurpitsync 33, ipfabricsync 6, msgraphsync 183 passed. Not run on the combined tip yet |
| IP Fabric file in a Linux container, `--network none` | manual proof | scratch script, commands in the track report | 2026-11-25T14:15:17Z | `RESULT: the adapter loaded from the file and the plan has the 5 expected rows` |
| Unit tier on the combined branch, before chunk 6b and the last three adapter merges | unit | `uv run invoke tests.tests-unit` | 2026-11-25 (about 14:50 CET) | `13927 passed, 12 skipped, 2 xfailed, 186 warnings in 101.72s` |
| `tests/adapter_files/test_loading.py`, `tests/service/test_flow_adapter_loading.py`, `tests/product_store/test_configuration_adapters.py`, `tests/runtime_schema` | unit | `uv run pytest -q -n 6 <paths>` | 2026-11-25T18:49:09Z | `432 passed, 32 skipped, 6 warnings in 34.12s` |
| Unit tier after chunk 6b, on the combined branch with eight adapter projects | unit | `uv run invoke tests.tests-unit` | 2026-11-25T18:51:07Z | `14076 passed, 12 skipped, 2 xfailed, 186 warnings in 86.17s` |
| Product store on PostgreSQL after chunk 6b | integration | `uv run invoke tests.tests-product-store-postgresql` | 2026-11-25T18:54:34Z | `568 passed, 1752 deselected, 1 warning in 199.22s` |

| Move, registration, events, client and CLI test files after chunk 7 | unit | `uv run pytest <17 files> -q -n auto` | 2026-11-25T23:10:44Z | `1415 passed, 78 skipped, 18 warnings in 37.92s` |
| Checkpoint: unit tier on the combined branch with the move and ten adapter projects | unit | `uv run invoke tests.tests-unit` | 2026-11-26 (about 00:20 CET) | `1 failed, 14240 passed, 12 skipped, 2 xfailed`. The failure was `tests/product_store/test_contract.py::test_no_public_configuration_method_deletes_or_updates_a_version`: the guard pins the public configuration methods and did not list `move_configuration` and `configurations_of_adapter`. Fixed by the orchestrator; the test passes alone afterwards |

| Removal, health and refusal test files after chunk 8 | unit | the list of the chunk brief, `-n auto` | 2026-11-25T23:50:34Z | `1651 passed, 140 skipped, 18 warnings in 41.82s` |
| `tests/service/test_health_adapters.py`, `tests/service/test_health.py` | unit | `uv run pytest <2 files> -q -n auto` | 2026-11-25T23:54:43Z | `114 passed, 18 skipped, 18 warnings in 6.24s` |
| Final checkpoint: unit tier on the tip `b4b7ee23`, with no agent running | unit | `uv run invoke tests.tests-unit` | 2026-11-26 (about 01:00 CET) | `14398 passed, 12 skipped, 2 xfailed, 186 warnings in 158.42s` |
| Final checkpoint: removal, move, adapter versions and configuration adapters on PostgreSQL 16 in Docker | integration | `uv run pytest tests/product_store/test_adapter_removal.py tests/product_store/test_adapter_move.py tests/product_store/test_adapter_versions.py tests/product_store/test_configuration_adapters.py -m integration -q` with `PRODUCT_STORE_TEST_POSTGRESQL_DSN` | 2026-11-26 (about 01:05 CET) | `90 passed, 237 deselected in 38.02s` |
| End-to-end, real image and stacks | manual | commands in `quickstart-results.md` | 2026-11-25 and 2026-11-26 | Sections A to F pass; G partial |

At the final checkpoint: format, lint and `ruff check .` are clean; no commit of the branch carries a
`Claude-Session` trailer; every commit carries `Co-Authored-By`.

## Incident

On 2026-11-26 the end-to-end agent ran `pytest tests/dev_stack` twice, and that suite sent requests to a
stack that was already running on this computer (`infrahub-sync-dev`, port 8001), not to the stack the agent
had started. It left 24 audit events there: 18 refused adapter registrations and 6 refused schedule
requests. No configuration, run or schedule was created. Whether anything was written to the Infrahub
instance of that stack is not verified. Nothing was repaired. Rule for later runs: before running
`tests/dev_stack`, check which address the suite targets.

Corrections of 2026-11-26, after a read-only analysis (details in `quickstart-results.md`, section
"Corrections after a read-only analysis"):

- The runs took place on 2026-11-25, and the command ran three times in that window, not twice.
- The stack was reached three more times that day, for 45 events in total. One of those came from this
  worktree; the origin of two is not known.
- Every write request was refused, and the Infrahub instance recorded no event: no test wrote to it.
- The product owner then asked for that stack to be destroyed. It was destroyed on 2026-11-26 and built
  again from this worktree, so the events and the rows that were not verified no longer exist.
- `AGENTS.md` now states that a bare `pytest` command does not exclude the live tests. A guard in the
  code is a proposal in `handoff.md`, not decided.

## Checkpoint findings

- 2026-11-26: the light checks of chunk 7 missed a guard test in `tests/product_store/test_contract.py`
  that pins the set of public configuration methods. A chunk that adds a public method to the product
  store must run `tests/product_store/test_contract.py`.
- 2026-11-29: [`handoff.md`](./handoff.md) was rewritten for the state of this day. It replaces the
  header, "Remaining order", "Open decisions for the product owner" and "Review findings" of this file,
  which describe 2026-11-26. "Checks owed before a pull request" records the checks that ran at
  `931fb533`; the checks owed today are in the handoff.
    - Head: `fa06c0c42`, 307 commits ahead of `origin/feature/v3-develop`, not pushed, no pull request.
    - Tasks: 99 of 109 done. Open: T064, T087 to T093, T099 and T101.
    - Last full unit tier that a file records: at `80ccc1515`, Python 3.13.5, 13,886 passed and 3 failed
      (`tasks.md`, T100). A later full run gave 14,097 passed and 2 failed, before the last two commits of
      the lock-based build; the session that led the work reported it, and its commit is not known. No
      full run was made on the head.
    - A code review was performed after 2026-11-26, in five parts plus one on the lock-based build, as the
      session that led the work reported. No file records its findings; its fixes are among the commits
      `7b47fd361` to `fa06c0c42`.
- 2026-11-29, later the same day: the image build, the Docker tests of `tests/image`, the Compose
  suite and one Nautobot plan ran on `ae4bf9668`
  ([`quickstart-results.md`](./quickstart-results.md), "Fifth run"). T064 is done at `5eecb521f`, so
  100 of 109 tasks are done. Open: T087 to T093, T099 and T101. The full unit tier, the Python 3.10
  legs, the project tests and the parity tests ran on `50c23d230`; the results are in
  [`handoff.md`](./handoff.md), "Checks owed".

## Review findings

Review mode: none — NO REVIEW WAS PERFORMED. The run stopped before its review phase. The handoff lists
the review as owed before a pull request.

## Autonomous decisions

- The shipped signing key list is empty, and tests generate their own key. The task text asked for a test
  key in the shipped file.
- The reader of the maintained adapter names is in `infrahub_sync/adapter_files/names.py`, not in
  `__init__.py`.
- After the spike: the namespace rule of the library checks was refined, the file takes the interpreter
  tag of the image, the member limit was doubled to 40,000, and the loading step unpacks under a path
  that a setting names.
- Parallel tracks in isolated worktrees, against the rule of the implementation skill, at the request of
  the product owner.
- Each adapter move is split into "add the project" and "remove the module".
- A project states installer arguments and local projects in `[tool.infrahub-sync.adapter-build]`.

## Phase 11 run (2026-11-30 to 2026-12-01)

- Scope: Phase 11 of [tasks.md](./tasks.md), T130 to T180. T114 to T120 are obsolete (replaced by Phase 11) and
  T175 was merged into T174 before the run.
- Base commit `178dcabc4`; head commit `4925c4c57` for the code and the checks; the records of this section are
  committed after it. Nothing is pushed, tagged or published, and no pull request exists.
- The run was unattended overnight. Every question that was not a blocker went to the advisor; each question,
  answer and action is in [overnight-log.md](./overnight-log.md), and the summary for the product owner is in
  [overnight-report.md](./overnight-report.md).
- No commit of the range carries a `Claude-Session` trailer (counted over `178dcabc4..HEAD`).

### Chunk ledger of Phase 11

| Chunk | Tasks | Outcome | Commits |
| --- | --- | --- | --- |
| 1 | T130 to T133 | 4 done | `44af5afea` to `3de2e01f3` |
| 2 | T134 to T137 | 4 done | `850ee7746` to `ebfe7b4ca` |
| 3 | T138 to T140 | 3 done | `e8b3d8ea2` to `f34d17a42` |
| 4 | T141 to T145 | 5 done | `5e0948917` to `ae1bf11eb` |
| 5 | T149, T176 | 2 done | `83ca9f02d`, `950d9306f` |
| 6 | T150 to T152 | 3 done | `56cb252de` to `34c58a146` |
| 7 | T153 to T155 | 3 done | `06e06c275` to `e16b96607` |
| 8 | T156, T157 | 2 done | `d31780319` to `ce25e4db4`, `6807c71a4` |
| 9 | T158, T146, T159 to T161 | 5 done | `97451b6a9` to `5d40ff5f4`, `b95a9f0a4` |
| 10 | T162, T163 | 2 done | `4da4eab7e`, `9ba28dbb7`, `30b4817ca`, `f2e2a4071` |
| 11 | T177 to T180 | 4 done | `df61f4fbf` to `89d6b9771` |
| 12 | T147, T148, T174 | 3 done | `c2cfaaf9b`, `51ef31bef`, `baa0d33c8`, `139dfed34` |
| 13 | T166 to T168 | 3 done | `2c38f9d8e` to `98509028f` |
| 14 | T164, T165 | 2 done | `1faee047a`, `4e934d2ee`, `bab0c6518`, `a4dbe291f`, `5c3c42bca` |
| 15 | T169 to T171 | 3 done | `f69179397` to `c006bf24b`, `fb98d8887`, `79f3870f2` |
| 16 | T172, T173 | T173 done; T172 partial | `8bbd4a6ea`, `0cb7dd485`, `4925c4c57` |
| Review fixes | findings 0 to 3 | 4 done | `beeea089d`, `00e4f6df1`, `35d27a427`, `d9362eedc` |
| 17 | T181 (option B of "Blocked" item 1, decided by the product owner on 2026-12-01) | 1 done | `d362ab92a`, `022e1eecb`, `902573173` |

What each chunk decided or found is in the section "Chunks" of [overnight-log.md](./overnight-log.md).

### Tasks of Phase 11 not completed

- T172: partial. The results are in [quickstart-results.md](./quickstart-results.md), section "Phase 11,
  2026-12-01", with a re-run after the PostgreSQL fix. Not run: 4.8 (install at an OpsMill tag), 4.9 and 5.4
  (no OpsMill tag holds `adapters/` before the branch is on GitHub), 6.5 (database of the earlier release), 6.8
  (release Compose file), 8.1 and 8.3 (GitHub runs of the release workflows). Partial: 5.3. Step 8.2 was refused
  in the live run, as the code required before T181; T181 changed the expected result and its tests cover it, but
  8.2 was not run again in a live stack.

### Local-pass evidence of Phase 11

Each chunk agent returned the test identifiers, commands, times and pass lines of every test it added or
changed; the orchestrator checked each report against the commit and ran the full unit tier after each chunk.
The table lists the runs that cover each chunk; the per-test identifiers are in the chunk reports summarized in
the log.

| Test set | Type | Run command | Passed at (UTC) | Environment | Pass line |
| --- | --- | --- | --- | --- | --- |
| Chunk 9 follow-up and guards | unit, integration | `uv run pytest <chunk files>` with a PostgreSQL address | 2026-12-01T02:35:27Z | SQLite and PostgreSQL 16 container | `1747 passed, 6 warnings` |
| Chunk 10 and follow-up | unit, integration | `uv run pytest <15 chunk files> tests/product_store/test_adapter_access_store.py` | 2026-12-01T04:44:49Z | PostgreSQL 16 container `t163-product-store-pg` | `786 passed, 1 warning` |
| Chunk 11 | unit | `uv run pytest tests/compose/test_package_index_profile.py tests/tasks/test_adapters_publish_local.py tests/dev_stack/test_profiles.py` | 2026-12-01T05:28:25Z | Docker Compose 5.5.0 | `36 passed` |
| Chunk 12 | unit, network | `uv run pytest <21 files> -m "not network" -n 6`; `uv run pytest tests/adapters_parity -m network -n 6` | 2026-12-01T06:40:11Z, 06:47:41Z | macOS; network to PyPI | `1313 passed`; `72 passed, 2 skipped` |
| Chunk 13 | unit | `uv run pytest tests/tasks/test_adapters_lock.py tests/test_provided_libraries.py tests/test_unit_tier.py tests/test_workflow_contracts.py tests/dev_stack/test_dev_tasks.py -n 6` | 2026-12-01T07:54:30Z | fake Docker runner | `448 passed` |
| Chunk 14 and follow-ups | unit | `uv run pytest tests/tasks/test_adapter_release.py tests/test_workflow_contracts.py -q` | 2026-12-01T09:02:10Z | Python 3.13 and 3.10.21 | `314 passed`; `309 passed, 5 skipped` on 3.10 |
| Chunk 15 follow-up | unit, docs | `uv run pytest tests/cli/test_parity_and_closure.py -q`; `uv run invoke docs.docusaurus` | 2026-12-01T09:43:28Z | n/a | `74 passed`; `[SUCCESS] Generated static files` |
| Decision 6 | unit | `uv run pytest tests/test_no_pinned_candidate_version.py -q` | 2026-12-01T10:05:03Z | n/a | `64 passed` |
| Review fixes 0 to 3 | unit, integration | `uv run pytest <8 files> -m ""` with a PostgreSQL address | 2026-12-01T11:04:13Z | PostgreSQL 16 container `tfix-product-store-pg` | `387 passed, 1 warning` |
| PostgreSQL tier | integration | `uv run invoke tests.tests-product-store-postgresql` | 2026-12-01T11:10:21Z | PostgreSQL 16 container `tfinal-product-store-pg` | `669 passed, 1972 deselected` |
| T173: unit tier | unit | `uv run invoke tests.tests-unit` | 2026-12-01T11:17:08Z | macOS, Python 3.13 | `14718 passed, 5 skipped, 2 xfailed`; 2 failed (the redaction tests that also fail on the base commit on this computer) |
| T173: Python 3.10 | unit | `uv run invoke tests.check-310` | 2026-12-01T11:24Z | `.dev/check-310-venv` | `10130 passed, 114 skipped`; `9741 passed, 151 skipped` |
| T173: other checks | lint, docs, CLI | `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`, `uv run invoke docs.docusaurus`, the three `--help` commands | 2026-12-01T11:11Z | n/a | no change; `Pylint passed (0 diagnostics, score 10.0)`; `All checks passed!`; exit 0; exit 0 |
| Chunk 17 (T181) | unit, integration | `uv run pytest <7 touched test files> -n 8` | 2026-12-01T14:01:55Z | n/a (reported by the agent) | `513 passed, 8 warnings` |
| After chunk 17: unit tier | unit | `uv run invoke tests.tests-unit` | 2026-12-01 (afternoon) | macOS, Python 3.13 | `14748 passed, 5 skipped, 2 xfailed`; 2 failed (the same two redaction tests) |
| After chunk 17: PostgreSQL tier | integration | `uv run invoke tests.tests-product-store-postgresql` | 2026-12-01 (afternoon) | PostgreSQL 16 container `pg-chunk17-check`, removed after the run | `670 passed, 1977 deselected` |

The two failing redaction tests, `tests/service/test_released_value_redaction.py::test_a_value_released_to_a_run_is_redacted_in_the_run_log_and_the_failure_cause`
and `tests/runtime_schema/test_stored_credential_execution.py::test_an_error_raised_after_the_release_and_before_the_stage_collects_its_secrets_is_redacted`,
fail on the base commit too on this computer (a stale level cache of the Prefect logger `prefect.flow_runs`).
Since chunk 13, a local `pytest` without `-m` deselects the real PostgreSQL cases (marker `integration`); CI
selects them with `pytest -m integration`, and the PostgreSQL tier above ran them.

### Review findings of Phase 11

Review mode: command (/code-review), effort high, over `178dcabc4..5c3c42bca`.

| Severity | File | Finding | Outcome |
| --- | --- | --- | --- |
| high (found by T172) | `infrahub_sync/product_store/adapter_installs.py` | `adapters list` and `adapters show` answer 503 on PostgreSQL (`SELECT DISTINCT` with `ORDER BY ... COLLATE`) | fixed in `beeea089d` |
| high | `infrahub_sync/service/adapter_build_flow.py` | the OpsMill clone address with `.git`, a trailing `/` or another letter case never counts as the OpsMill repository | fixed in `00e4f6df1` |
| high | `infrahub_sync/service/flow.py` | a bad worker setting leaves the job `waiting` until `adapter-build-not-taken` | fixed in `35d27a427` (`adapter-build-worker-settings-invalid`) |
| high | `infrahub_sync/adapter_files/git_source.py` | the root files are read into memory before the size limits | fixed in `d9362eedc` |
| low | `infrahub_sync/adapter_files/worker_build.py` | an `AdapterFileError` of the build process is reported without its code | recorded |
| low | `infrahub_sync/adapter_files/worker_build.py` | a library with a top-level `bin/__init__.py` skips the clean-up of installer files | recorded |
| low | `infrahub_sync/adapter_files/git_source.py` | a failed `git fetch` of a commit is reported as not found | recorded |
| low | `infrahub_sync/client/client.py` | stale docstring of `remove_adapter_version`, stale CLI parsing, stale `types.generated.ts` | recorded |
| low | `infrahub_sync/adapter_files/worker_download.py` | type-check suppressions without a TODO | recorded |
| low | `infrahub_sync/service/adapter_build_flow.py` | broad `except Exception` | recorded |

### Autonomous decisions of Phase 11

Seven questions went to the advisor; one item is blocked for the product owner. Both lists are in
[overnight-log.md](./overnight-log.md), sections "Advisor decisions" and "Blocked".
