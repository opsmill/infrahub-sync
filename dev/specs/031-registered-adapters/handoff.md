# Handoff: specification 031, registered adapters

Written on 2026-11-29 and updated on 2026-11-30. It replaces the handoff of 2026-11-26. It is the entry
point for the agent that continues this work, and for the product owner. Read this file first, then the
files it names.

Where the statements of this file come from:

- A statement with no mark was checked on 2026-11-29 against `tasks.md`, `spec.md`, `contracts/`,
  `research.md`, `quickstart-results.md`, `opsmill-implement-report.md`, the commit history or the code.
- The parts that name 2026-11-30 (step 1 of the retirement of the direct Prefect flow, and the saved-plan
  tests) were written on that day by the agent that did the work, from what it ran and observed.
- A statement followed by "(session record)" comes from the conversation between the product owner and
  the session that led the work. No other file of the repository records it, and it was not checked.
- A statement followed by "(earlier handoff)" comes only from the handoff that this file replaces, as it
  was on 2026-11-28. It was not checked. To read that file:
  `git show fa06c0c42:dev/specs/031-registered-adapters/handoff.md`.
- The commits of each chunk are in [`opsmill-implement-report.md`](./opsmill-implement-report.md), and
  what was observed in real stacks is in [`quickstart-results.md`](./quickstart-results.md). This file
  links to them and does not repeat them.

## Summary of the state on 2026-11-30

- The feature is built: the ten maintained source adapters are adapter files that an administrator
  registers and that a run loads. Of 120 tasks, 103 are done, 7 are cancelled and 10 are open.
- Nothing is pushed, and no pull request exists. Both wait for the word of the product owner.
- Three checks ran on 2026-11-29 on the commit `ae4bf9668` and passed
  ([`quickstart-results.md`](./quickstart-results.md), "Fifth run"):
    - the image build and the Docker tests;
    - the Compose suite;
    - one Nautobot plan in a real stack (T064).
- More checks ran later on 2026-11-29 on the commit `50c23d230` and passed, except two tests that also
  fail on the base branch on this computer ("Checks owed"):
    - format, lint and `ruff check .`;
    - the full unit tier and the three Python 3.10 legs;
    - the tests of the ten adapter projects and the parity tests that need the network.
- The live tiers ran on 2026-11-29 on the commits `876adfbd4` and `1be136f8f`
  ([`quickstart-results.md`](./quickstart-results.md), "Sixth run"):
    - a plan, an apply and a resume through the registered NetBox adapter file passed: the demo import
      planned and applied 1,687 operations, an interrupted apply was resumed, and the v2 gate passed;
    - one integration test still assumed a NetBox adapter in the Sync package and is fixed (`1be136f8f`);
    - the seven saved-plan integration tests could not run since the adapters left the Sync package
      ("Known defects and gaps", number 14); T112 changed them on 2026-11-30;
    - the nightly script cannot start the development stack as it is written, on the base branch too
      (number 15), so its five suites ran with one variable removed, in two forms;
    - the other failures are also on the base branch or come from the set-up of the run.
- The product owner decided on 2026-11-29 that the direct Prefect flow is retired, in two steps
  ("Decisions taken"). Step 1 belongs to this branch and is done on 2026-11-30:
    - the flow refuses every request (T110, `4c745d0a2`);
    - the documentation says that it is retired (T111, `8002abd68`);
    - the saved-plan integration tests plan and apply through the Sync API (T112, `590c02ae3`). Three
      of the seven tests remain and pass on a real stack; what the change lost is in gaps 21 to 25 of
      "Known defects and gaps".

  Step 2 is a later pull request (T113).
- The product owner took more decisions on 2026-11-29 and 2026-11-30 ("Decisions taken"; session
  record):
    - ten decisions on the points that waited, numbered 1 to 10. They created the open tasks T114 to
      T120;
    - eleven decisions on a new model, lettered A to K: one active version for each adapter, an
      adapter built from its source by a worker, no file signature in 3.0, and this model and 031 as
      one feature in one branch and one pull request.
- Done on 2026-11-30: the revision of specification 031 for the new model (decision H), its
  clarification with the product owner, the critique, Phase 11 of `tasks.md` and the analysis. The
  clarification changed decisions F, I and J; `spec.md`, "Clarifications", holds the final answers.
- Not started: the implementation of Phase 11.
- Two decisions wait for the product owner.
- Cancelled on 2026-11-30: the release of one adapter as a signed file (T087 to T093; decision F).
- Not started: specification 2.

## Where the work is

- Repository: `opsmill/infrahub-sync`
- Worktree: `/Users/bkohler/automation/opsmill/infrahub-sync/.claude/worktrees/adapter-contract`
- Branch: `031-registered-adapters`, based on `feature/v3-develop`, not on `main`.
- Head before this rewrite: `fa06c0c42`, 307 commits ahead of `origin/feature/v3-develop`. The commits
  of this rewrite follow it, and they change only this file and `opsmill-implement-report.md`.
- Base: `feature/v3-develop` was merged into the branch twice (`cf01b01e1` on 2026-11-26, `c3d323198` on
  2026-11-28). On 2026-11-29 the tip of `feature/v3-develop` on the remote is `7013bdf6e`, and the branch
  holds it, so no merge is owed today.
- Nothing is pushed: the remote has no branch `031-registered-adapters`. No pull request exists.
- Head when the checks of 2026-11-29 ran: `ae4bf9668`, 311 commits ahead of the local copy of
  `origin/feature/v3-develop` (`7013bdf6e`). The commits that record these checks follow it and change
  only files of `dev/specs/031-registered-adapters/`.
- Head when the live tiers ran: `876adfbd4`, then `1be136f8f`, which changes one integration test
  (`tests/integration/test_isolated_worker_handoff_integration.py`) and is 317 commits ahead of
  `origin/feature/v3-develop` (`7013bdf6e`). The commits that record the live tiers follow it and change
  only files of `dev/specs/031-registered-adapters/`. The second pass of the five suites ran on one of
  them, `9abdcbb12`.
- Tasks: [`tasks.md`](./tasks.md) holds 120 tasks. 103 are done. Seven are cancelled: T087 to T093
  (decision F). Ten are open: T099, T101, T113, and T114 to T120.
    - The decision of 2026-11-29 on the direct Prefect flow added T110 to T113; T110 to T112 are done.
    - The decisions 3 to 7 and 9 of 2026-11-29 and 2026-11-30 added T114 to T120.
    - The agent that revises the specification numbers its tasks from T130 (session record).
- Head after step 1 of the retirement, on 2026-11-30: `590c02ae3`, then the commit that records it.
  `4c745d0a2` changes code and tests, `590c02ae3` changes one integration test and the testing guide;
  the other commits change documentation and the files of this directory.
- Commits: each of the 307 commits carries `Co-Authored-By`, and none carries a `Claude-Session` trailer.
- Tests: the full unit tier ran on 2026-11-29 at `50c23d230` with Python 3.13.5 and gave 14,100 passed
  and 2 failed (session record; "Checks owed" names the two tests). The unit tier gave the same totals
  again on 2026-11-29 at `1be136f8f`. An earlier full run gave 14,097
  passed and 2 failed, before the last two commits of the work on the lock-based build (session
  record); its commit is not recorded. The run that `tasks.md` records (T100) is at `80ccc1515`: 13,886
  passed, 3 failed, of which one timing test passed alone.
- Code review: done in five parts, plus one part on the lock-based build (session record). No file
  records the findings; its fixes are among the commits `7b47fd361` to `fa06c0c42`.
  `opsmill-implement-report.md` still says in its header that no review was performed.
- Docker: OrbStack runs (Docker 29.8.2). The product owner started it on 2026-11-29 (session record).
  The image of the checks, `infrahub-sync-lock-check:3.0.0a6`, is kept. See "Checks owed" and "State of
  this computer".

## What to read, in this order

1. [`spec.md`](./spec.md): what the product owner asked for. The section "Clarifications" lists each
   decision and who took it. The section "Open Questions" lists what is not decided.
2. [`alignment-check.md`](./alignment-check.md): where the specification departs from the brief.
3. [`plan.md`](./plan.md) and [`research.md`](./research.md): the design. R10 (loading), R11 and R12 (the
   move), R14 (earlier configurations), R17 (the build), R23 (the spike) and R24 (the unpacked copy)
   matter most.
4. [`contracts/`](./contracts/) and [`data-model.md`](./data-model.md): the shapes that the code follows.
5. [`tasks.md`](./tasks.md): each task, with a note of its state. Two notes are out of date:
    - T064 names `MOVED_ADAPTER_NAMES`, which T073 removed.
    - T087 names the record `0059-an-adapter-file-is-signed-with-an-offline-key.md`. The number 0059 is
      taken on `feature/v3-develop`. T087 is cancelled (decision F).
6. [`opsmill-implement-report.md`](./opsmill-implement-report.md): the ledger of the run.
    - Its header, its "Remaining order", its "Open decisions for the product owner" and its "Review
      findings" describe 2026-11-26. This file replaces them.
    - Its "Checks owed before a pull request" records the checks that ran at `931fb533`. The checks owed
      today are in this file.
    - Its chunk ledger, its test evidence and its "Incident" section are still right.
7. [`quickstart-results.md`](./quickstart-results.md): what was observed in real stacks, in five runs
   (sections A to S).
8. [`adapters/README.md`](../../../adapters/README.md): the recipe for an adapter project. T094 brought
   it up to date.

## What the feature is

The source adapters that OpsMill maintains are no longer modules of the Sync package. Each is a project
under `adapters/<name>/`, built into an adapter file: a zip archive with the adapter code, a JSON
declaration, and the libraries that Sync does not provide. The build installs those libraries at the
versions and with the SHA-256 values of the project's `uv.lock`. An administrator registers a file
through the Sync API. A configuration uses one adapter version, and a run loads that version after it
verified the checksum of the file. An administrator moves configurations to another adapter version in
one action. The image carries the files of the maintained adapters, and bootstrap registers them.

The ten projects are `aci`, `genericrestapi`, `ipfabricsync`, `msgraphsync`, `nautobot`, `netbox`,
`peeringmanager`, `prometheus`, `slurpitsync` and `webex`. The Infrahub adapter stays in the Sync
package (`infrahub_sync/adapters/`), and it has no adapter version.

## What is built, and the proof of each part

"Section" names a section of `quickstart-results.md`. The real stack runs of sections A to Q used images
built at `80ccc151` or earlier. Sections R and S used an image built at `ae4bf9668`.

| Capability | Where | Proof |
| --- | --- | --- |
| Declarations as data; the Sync package holds one declaration, of the Infrahub adapter | `infrahub_sync/adapter_files/declaration.py`, `adapters/<name>/infrahub-sync-adapter.json`, `infrahub_sync/adapters/infrahub.adapter.json` | `tests/configuration/test_declaration_parity.py` |
| Adapter file: archive rules, library checks, signature check | `infrahub_sync/adapter_files/`, `infrahub_sync/service/adapter_checks.py` | Unit tests; refusals in a real stack (sections F and J) |
| `infrahub-sync adapters build`, from the `uv.lock` of the project | `infrahub_sync/adapter_files/build.py`, `infrahub_sync/cli_adapters.py` | Unit tests; the ten projects built for `linux_x86_64` and `linux_aarch64` (research R17) |
| Register, list and view through the API, the client and the CLI | `infrahub_sync/service/adapter_*.py` | Unit tests; real stack (sections D and J) |
| A configuration uses one adapter version; validations are recorded | `infrahub_sync/product_store/adapter_versions.py`, `store.py` | Unit tests; PostgreSQL at `b4b7ee23` |
| A run loads the registered file, and reuses a verified unpacked copy | `infrahub_sync/adapter_files/loading.py`, `unpacked_copies.py`, `infrahub_sync/service/flow.py` | Unit tests; real worker (sections D, K and P) |
| Move configurations to another adapter version | `infrahub_sync/product_store/adapter_moves.py`, `infrahub_sync/service/adapter_move.py` | Unit tests; PostgreSQL at `b4b7ee23`; real stack (section H) |
| Remove an adapter version | `infrahub_sync/product_store/adapter_versions.py`, `infrahub_sync/service/adapter_removal.py` | Unit tests; PostgreSQL at `b4b7ee23`; real stack (section I) |
| Health check `adapters` | `infrahub_sync/service/health.py`, `adapter_health.py` | Unit tests |
| The image builds the adapter files in a stage of its own; bootstrap registers the listed ones | `development/Dockerfile`, `infrahub_sync/adapter_files/image.py`, `infrahub_sync/service/adapter_bootstrap.py` | Real image and both Compose files (sections M, N and Q). At `ae4bf9668`: the image and Compose suites (section R, session record), and bootstrap in a release project (section S) |
| Ten adapter projects, and no source adapter module in the Sync package | `adapters/<name>/`, `tests/adapters_parity/` | Project tests; parity tests that assert literal plan rows; NetBox plan of 1,688 operations before and after (sections K and O); NetBox demo import of 1,687 operations planned, applied and resumed on the pinned dataset (sections V and X); Nautobot plan of 1,430 operations with no `pynautobot` in the image (section S) |
| CI job `adapters`: installs, tests and builds each project | `.github/workflows/workflow-tests.yml` | `tests/test_workflow_contracts.py`. The job has never run: nothing is pushed |
| The worker has one directory that allows compiled code | `docker-compose.yml`, `infrahub_sync/adapter_files/loading.py` | Unit and Compose tests; real stack (sections J and P) |
| A run refused for its adapter does not stop its schedule; the schedule shows the reason | `infrahub_sync/product_store/store.py`, `infrahub_sync/service/schedules.py`, `infrahub_sync/service/failure_cause.py` | Unit tests |
| `configs convert` reads the declaration from the Sync API or from `--adapter-file` | `infrahub_sync/configuration/conversion.py`, `infrahub_sync/cli.py` | Unit tests |
| Documentation and decision records | `docs/docs/adapters/`, `docs/docs/development/`, `dev/adr/0058`, `0060`, `0061` | `docs.docusaurus` built with no broken link at `cd7963cc5` (T100) |

### Where a source gets its adapter since the fallback was removed (T073)

- A source whose adapter has no registered version is refused at registration with `missing-adapter`.
- A configuration registered before this release uses no adapter version. Its runs are refused with
  `adapter-version-not-recorded` until an administrator moves it.
- A source that names `infrahub` uses the Infrahub adapter of the Sync package (FR-022b).

The note of T073 in `tasks.md` states the rest, with the test fixtures that give the tests the
declarations of the projects.

## What changed since the handoff of 2026-11-26

The commits are `931fb533..HEAD` without the commits that the two merges brought in. The table above
names where each part is.

- The checks that the first handoff owed ran at `931fb533` and passed
  (`opsmill-implement-report.md`, "Checks owed before a pull request").
- T062: the CI job `adapters` runs, for each project, `uv sync --locked`, the unit tests of the
  project, `adapters build`, and its parity test with the marker `network`.
- Phase 9, T103 to T109: the three decisions of 2026-11-26 are in the specification and in the code.
- T063 to T072: the ten adapters left the Sync package. T064 (`nautobot`) was closed on 2026-11-29 by a
  Nautobot plan in a real stack (`quickstart-results.md`, section S). For each adapter:
    - the parity test asserts literal plan rows;
    - the tests moved to the project;
    - the module, its declaration and its vendor client were removed from the Sync package.
- T073 to T077: the fallback is removed, and quickstart scenarios 1, 2 and 6 ran (sections M to Q).
- The quickstart runs that were owed: T056 (the move, section H), T082 (removal, section I) and T086
  (refusals, section J).
- Documentation, T094 to T098 and T100. The deployment pages of T099 are written; its question to
  the owners of the Helm chart is not asked.
- The release workflows refresh the files that depend on the root lock (`0848df232`).
  `trigger-push-stable.yml` runs `invoke adapters.lock` and `invoke adapters.provided-libraries`.
  `update-infrahub-sdk.yml` runs `invoke adapters.provided-libraries` only; its comment says why the
  adapter locks need no refresh there.
- The bootstrap logger fix (`3fa491131`): bootstrap logs its progress lines when it runs with
  `python -m`. The Compose test fixes (`f44fe19b2`): the tests expect the registrations of the image
  adapters and unique configuration names.
- The code review and its fixes. The notable ones:
    - Registration refuses an adapter file whose `RECORD` does not match the hashes of its members, and
      a file that holds byte code (`7b47fd361`).
    - The text of an error that adapter code raises at import does not reach the run log (`cc5ce9db6`).
    - The races between an adapter move and a schedule write are closed (`da38dca8f`), and
      `configs version --adapter-version` validates the versions that schedules name (`e015af5d3`).
    - The image builds the adapter files in a stage of its own, away from the Python environment of
      Sync (`d3152a716`).
- The lock-based build (`4185e2cca` to `fa06c0c42`, research R17). After its own review, the build:
    - reads the lock before any build backend runs, and refuses a lock source that is not a package
      index;
    - installs the libraries of the lock with a new cache that no build backend has used;
    - carries only the libraries that the project requires;
    - refuses a symbolic link whose target is outside the project.

## What remains, in the order to do it

1. Decide what to do with what the live tiers found (next section, and numbers 6 and 15 to 25 of "Known
   defects and gaps"). Two of the findings come from this branch, and one stops the nightly run on
   both branches:
    - four saved-plan checks are lost, and one changed, since the tests plan and apply through the
      Sync API (numbers 21 to 25, this branch);
    - no handoff test covers a source that needs an adapter file any more (number 16, this branch);
    - the nightly script cannot start the development stack (number 15, the base branch too).

   The image build, the Docker tests, the Compose suite, the Nautobot plan of T064, the full unit tier,
   the Python 3.10 legs, the project tests, the parity tests and the live tiers ran on 2026-11-29.
2. Step 1 of the retirement of the direct Prefect flow is done (T110 to T112; `spec.md`,
   "Clarifications", session 2026-11-29). Nothing of it remains on this branch.
3. The revision of specification 031 for the new model is done (commits `4bc5311af` to `df846850f`,
   merged from the worktree of the agent that wrote it). The product owner answered the clarification
   in three sessions of 2026-11-30, recorded in `spec.md`, "Clarifications"; `spec.md` has no open
   question left. The critique is in [`critique-2026-11-30.md`](./critique-2026-11-30.md), and the
   analysis findings are fixed. Records 0062 (one active version, with history and activation;
   supersedes 0060) and 0063 (a worker builds an adapter from its source, and no project code runs)
   are new; 0061 has no signature rules any more.
4. The implementation of Phase 11 of [`tasks.md`](./tasks.md) (T130 to T173), chunk by chunk, with
   `speckit-opsmill-implement`. None is started. T114 to T120 are obsolete: each names the Phase 11
   task that replaces it. Points still open, none of which blocks the start:
    - T148: whether the option `local-projects` of `adapters build` stays (a product owner choice);
    - PyPI publishing of the maintained adapters needs an administrator to set up each package name
      (critique E12);
    - ten recommendations of the critique (P2, P5, E2 to E9, E11), most of them now parts of tasks;
    - phases 1 to 10 of `tasks.md` keep the story numbering of the first version of `spec.md`.
5. Push the branch and open the draft pull request, after the product owner says so. Decision G: the
   new model and 031 go in one branch and one pull request, with no merge in between. Then follow the
   pull request process of "Standing instructions". T101 belongs to the pull request description.
6. T099: ask the owners of the Helm chart the question of the task, and record the answer in
   research R22.
7. Step 2 of the retirement of the direct Prefect flow (T113), in a pull request of its own after this
   one: remove `infrahub_sync/orchestration/`, its reference page, its example, its tests and the
   Python 3.10 profile. Do not start it on this branch.
8. Specification 2. It is not written. Its inputs are the section "Inputs for specification 2" and
   the direction of 2026-11-28 in "Decisions taken". Decisions C and D of 2026-11-30 decide how an
   adapter is built from its source, and decision G names "032" as part of this feature. What remains
   for a specification 2 after that is not known.

Cancelled on 2026-11-30: T087 to T093, the release of one adapter as a signed file (decision F).

## Checks owed

### Checks that ran on 2026-11-29 on the commit `ae4bf9668`

[`quickstart-results.md`](./quickstart-results.md), "Fifth run", records them. The session that led the
work ran the two test suites and reported their results; no other file records them (session record). The
commits that record the checks change only files under `dev/specs/`, and no `COPY` of
`development/Dockerfile` names `dev/`. A later commit that changes code is not covered by these results.

- The image build and the Docker tests of `tests/image`: `60 passed, 48 deselected` (session record).
    - The image `infrahub-sync-lock-check:3.0.0a6` (`60197cad73d7...`) is kept. Its `revision` label is
      `ae4bf9668909738c0aa9fd60442f79e041cc81de`.
    - To run them again, run from the repository root, on the commit that is checked out.
      `tests/image/test_image_artifact.py` asserts that the `revision` label equals
      `git rev-parse HEAD`. The kept image has the label of `ae4bf9668`, so build the image again on a
      later commit:

        ```bash
        docker build --file development/Dockerfile \
          --build-arg VERSION=3.0.0a6 \
          --build-arg REVISION="$(git rev-parse HEAD)" \
          --build-arg CREATED="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
          --tag infrahub-sync-lock-check:3.0.0a6 .
        INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync-lock-check VERSION=3.0.0a6 uv run pytest -m docker tests/image
        docker run --rm infrahub-sync-lock-check:3.0.0a6 sh -c \
          'ls /opt/infrahub-sync/adapters && cat /opt/infrahub-sync/image_adapters.json'
        ```

    - The third command listed ten adapter files, and the list named the same ten adapters
      (`quickstart-results.md`, section R).
- The Compose lifecycle suite: `68 passed, 322 deselected` (session record). The 322 other tests of
  `tests/compose` need no Docker and passed with `-m "not docker and not compose"` (session record).
    - Before this run, the suite last passed at `f44fe19b2` with 128 passed (session record). The
      selection `-m "docker or compose" tests/image tests/compose` collects 128 tests on the head, and
      today 60 of them passed in `tests/image` and 68 in `tests/compose`. The selection of the run at
      `f44fe19b2` is not recorded.
    - It uses the host ports 8061 (API), 4261 (Prefect) and 8081 (the fixture Infrahub). Another stack
      of this computer, `hivemind-rc2-auth-waf-1`, held port 8081 (session record). Do not run the
      suite while a stack holds one of the three ports.
    - To run it again, use the image of the check above and a project prefix of its own:

        ```bash
        INFRAHUB_SYNC_COMPOSE_PROJECT_PREFIX=check031 INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync-lock-check \
          VERSION=3.0.0a6 uv run pytest -m "docker or compose" tests/compose
        ```

    - When the image is no longer needed: `docker image rm infrahub-sync-lock-check:3.0.0a6`.
- T064, the Nautobot plan in a real stack: a plan of 1,430 operations was built through the registered
  file `nautobot 1.0.0.dev0+g36706d98`, with an image that holds no `pynautobot`
  (`quickstart-results.md`, section S).

### Checks that ran on 2026-11-29 on the commit `50c23d230`

The four commits between `ae4bf9668` and `50c23d230` change only files of
`dev/specs/031-registered-adapters/`. All the results below are session records: the session that led
the work ran the commands on this computer (macOS arm64) and no other file records them.

- `uv run invoke format`, `uv run invoke lint` and `uv run ruff check .` exited with 0. `format`
  changed no file. The type checker of `lint` printed 34 warnings and no error: 32
  `unused-ignore-comment` and 2 `possibly-missing-submodule`, all in files under `tests/`. The branch
  adds no `ty: ignore` comment to `tests/product_store/test_contract.py` or `tests/test_unit_tier.py`,
  the only two of those files that it changes.
- `uv run invoke tests.tests-unit` with Python 3.13.5: 14,100 passed, 5 skipped, 2 xfailed and 2
  failed. The two failed tests are:
    - `tests/service/test_released_value_redaction.py::test_a_value_released_to_a_run_is_redacted_in_the_run_log_and_the_failure_cause`
    - `tests/runtime_schema/test_stored_credential_execution.py::test_an_error_raised_after_the_release_and_before_the_stage_collects_its_secrets_is_redacted`
    - Both failed in the same way on the base branch on this computer with Python 3.13, and passed
      with Python 3.11 and in CI on the base branch (session record of an earlier day). They were
      not run again on the base branch on 2026-11-29.
- `uv run invoke tests.check-310` ran twice.
    - First run: the type check passed; the tests with the `dev` and `prefect` extras gave 9,702
      passed and 1 failed. The failed test is the timing test
      `tests/test_benchmark_runner.py::test_real_invoke_deadline_kills_grandchild_in_command_group[uv-run]`,
      which took 4.2 seconds against a limit of 4. The task stopped there.
    - Second run: `check-310 passed all three Python 3.10 legs`. The tests with the `dev` and
      `prefect` extras gave 9,703 passed, and the tests of the base install gave 9,400 passed.
- `uv run --locked pytest` from each of the ten directories `adapters/<name>/`: 689 passed and no
  failure (`aci` 83, `genericrestapi` 41, `ipfabricsync` 16, `msgraphsync` 183, `nautobot` 66, `netbox`
  88, `peeringmanager` 13, `prometheus` 10, `slurpitsync` 43, `webex` 146 with 2 skipped).
- `uv run pytest -m network tests/adapters_parity/`: 78 passed and 2 skipped. The two skipped tests
  are the load of the compiled `ipfabricsync` file for `cp313` on `linux_x86_64` and on
  `linux_aarch64`, which this computer cannot load.
- `git fetch origin feature/v3-develop`: the tip is still `7013bdf6e`, which the branch holds.

### Checks that ran on 2026-11-29 on the commits `876adfbd4` and `1be136f8f`: the live tiers

[`quickstart-results.md`](./quickstart-results.md), "Sixth run", records them, with each command, each
failure and its cause. An agent ran them in Compose projects of its own (`t031live`, `t031live-netbox`) and
removed the projects afterwards. Totals:

| Check | Commit | Result |
| --- | --- | --- |
| `dev.smoke` after `dev.infrahub` | `876adfbd4` | 21 passed, 5 failed |
| `nightly_e2e.py suite integration`, as written | `876adfbd4` | the stack did not start |
| Suite `integration`, one variable removed | `876adfbd4` | 727 passed, 1 failed, 4 errors, 12 skipped |
| `tests.tests-integration`, settings of the guide | `876adfbd4` with the fix | 726 passed, 2 failed, 2 errors, 12 skipped |
| Suite `smoke`, one variable removed | `1be136f8f` | 23 passed, 3 failed |
| Suite `saved-plan`, one variable removed | `1be136f8f` | 7 errors, none passed |
| Suite `from-netbox`, one variable removed | `1be136f8f` | passed: 1,687 operations planned and applied |
| Suite `v2-gate`, one variable removed | `1be136f8f` | passed |
| Resume of an interrupted apply (`test_resume_interrupted_apply.py`) | `1be136f8f` | 1 passed |
| Lineage tests with the default-branch test | `1be136f8f` | 14 passed, 2 skipped |
| Remote run (`test_remote_run_live.py`) | `1be136f8f` | 1 failed, with the base code too |
| Suite `integration`, variable removed for `dev.start` only | `9abdcbb12` | 728 passed, 2 errors, 12 skipped |
| Suite `smoke`, variable removed for `dev.start` only | `9abdcbb12` | 20 passed, 6 failed |
| Suite `saved-plan`, variable removed for `dev.start` only | `9abdcbb12` | 7 errors, none passed |
| Suites `from-netbox` and `v2-gate`, variable removed for `dev.start` only | `9abdcbb12` | both passed |
| `uv run invoke tests.tests-unit` | `1be136f8f` | 14,100 passed, 2 failed, 5 skipped, 2 xfailed |
| `uv run invoke tests.check-310` | `1be136f8f` | the three legs passed: 9,703 passed, then 9,400 passed |

- "One variable removed" means: a script outside the worktree imported the nightly script, removed
  `INFRAHUB_SYNC_S3_ENDPOINT_URL` from the environment that the script builds, and called the script's own
  `suite(name)`. Without that, no suite starts the stack ("Known defects and gaps", number 15). These
  results are not a pass of the nightly script as it is written.
- The five suites ran in two forms: with the variable removed for every command, and with the variable
  removed only for `invoke dev.start`, which is the nearer to the script. In the second form the smoke
  suite has three more failures, which are a second effect of number 15.
- The fix `1be136f8f` was committed after `uv run invoke format`, `uv run invoke lint` and
  `uv run ruff check .` exited with 0.
- The two failed unit tests are the two redaction tests that fail on this computer with Python 3.13
  ("State of this computer"). The totals equal those of `50c23d230`.
- After `1be136f8f`, the `integration` suite ran again as a whole in the second form: the fixed test
  passed, and the 2 errors are the two of number 16.
- Not covered by any of these runs:
    - the two lineage tests that need `INFRAHUB_SYNC_LINEAGE_REPOSITORY_LOCATION`, a Git location that the
      Infrahub server can clone;
    - the saved-plan family: its seven tests end in the fixture before they reach NetBox or Infrahub.

To run the tiers again on this computer without touching the stacks of other sessions, set
`COMPOSE_PROJECT_NAME` and `SYNC_IMAGE` on every command that touches the development stack, and put the
project name of NetBox in `development/netbox/netbox.local.env` before any task. `tasks/netbox.py` reads the
project name of NetBox from that file and not from the shell. "Sixth run", "Set-up and isolation", gives the
details and one side effect on the worker of `infrahub-sync-dev`.

### Checks that ran on 2026-11-30 on the commits `4c745d0a2` and `8002abd68`: the retirement of the direct flow

An agent ran them on this computer with Python 3.13.5 and no Docker container; no other file records
them.

- On the working tree that became `4c745d0a2` (the direct flow refuses every request):
    - `uv run invoke format`, `uv run invoke lint` and `uv run ruff check .` exited with 0; the type
      checker printed the same 34 warnings.
    - `uv run invoke tests.tests-unit`: 14,097 passed, 2 failed, 5 skipped, 2 xfailed. The two failed
      tests are the two redaction tests of "State of this computer". The total is 3 lower than at
      `1be136f8f`, because the commit removes 13 tests of the flow and adds 10.
    - `uv run invoke tests.check-310`: the three legs passed, with 9,700 passed and then 9,400 passed.
    - `infrahub-sync --help`, `configs --help` and `runs --help` exited with 0.
- On the working tree that became `8002abd68` (documentation):
    - `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .` and `uv run rumdl check .`
      exited with 0.
    - `uv run invoke docs.docusaurus` built the site.
    - Vale on the 20 changed pages under `docs/docs/`: 1 error and 1 warning, both in text that the
      commit does not change (the error is number 12 of "Known defects and gaps").
    - The tests that read the pages and the examples passed.
- No CLI text changed, so `uv run invoke docs.generate` did not run.
- Not run after these commits: any live tier. The refusal is tested with the Prefect test harness
  only; no served deployment was started.

### Checks that ran on 2026-11-30 on the commit `590c02ae3`: the saved-plan tests through the Sync API

[`quickstart-results.md`](./quickstart-results.md), "Seventh run", records them. An agent ran them in the
Compose projects `t031live` and `t031live-netbox`, which are removed.

- The rewritten module on a new stack, with the environment of the nightly script: 3 passed.
- The suite `saved-plan` of the nightly script, with the variable removed for `dev.start` only: 3 passed.
- The module with the commands and the six variables of the testing guide: 3 passed.
- `uv run invoke format`, `uv run invoke lint` and `uv run ruff check .` exited with 0.
- `uv run invoke tests.tests-unit`: 14,097 passed, 2 failed (the two redaction tests), 5 skipped, 2
  xfailed. `uv run invoke tests.check-310`: the three legs passed.
- Not run on this commit: the other suites of the nightly script, and `dev.smoke`.

### Checks that are still owed

- The live tiers ran (above). What they leave owed:
    - a run of the nightly script as it is written, once it can start the stack (number 15).
- Before any live suite, check which stack the suite targets (`opsmill-implement-report.md`, "Incident").
- The load of the compiled `ipfabricsync` and `msgraphsync` files on Linux x86_64 waits for the
  first run of CI. Linux arm64 was checked in a container on 2026-11-27 (session record).
- After any commit that changes code, run the full unit tier and the Python 3.10 legs again. They ran
  on `1be136f8f`, the last commit that changes a file outside `dev/specs/`:

    ```bash
    uv run invoke format
    uv run invoke lint
    uv run ruff check .
    uv run invoke tests.tests-unit
    uv run invoke tests.check-310
    ```

- CI runs the project tests and the parity tests in the job `adapters` after the first push. To run
  them here: `uv run --locked pytest` from each `adapters/<name>/`, and
  `uv run pytest -m network tests/adapters_parity/` from the root.
- Merge `feature/v3-develop` again if it moved after `7013bdf6e`.

## Decisions taken since 2026-11-26

- 2026-11-26, three decisions from the results of the quickstart (`spec.md`, "Clarifications"). All
  three are implemented.
    - The worker has one directory that allows compiled code (T104, T105). The Helm part is outside this
      branch: decision 1 of "Decisions that wait".
    - The loading time is measured before the loading step changes (T106, T109). No mechanism keeps the
      process of a run from writing the unpacked copy, so the worker verifies the copy before each run
      (research R24). SC-008 is met on the release Compose file: 0.535 and 0.518 seconds for later
      loads of `msgraphsync` (section P).
    - A run refused for its adapter does not stop its schedule (T107, T108; FR-026c, FR-041a). One part
      was open and is closed by decision 1 of 2026-11-29 and 2026-11-30, below.
- 2026-11-26, a Git repository as the source of an adapter is for later (`spec.md`). The worker
  loads only a registered file.
- 2026-11-26, the two departures from the brief (`alignment-check.md`): the adapter version belongs
  to the configuration, and a move also validates the configuration versions that schedules name. The
  product owner confirmed both in words on that day (earlier handoff). `spec.md`, "Open Questions",
  still says that the product owner did not decide the first one.
- 2026-11-26, the image test allows `prometheus-client`, because Prefect requires it (T075).
- 2026-11-26, a registered Webex adapter takes an access token only. A stored credential holds one
  secret, so the service app credential cannot be used. The product owner accepts it; no action now
  (earlier handoff).
- 2026-11-26, two Jira tickets were created in the project SYNC, under the epic SYNC-283, in
  Backlog, assigned to the product owner (session record):
    - SYNC-303: a `client_secret` beside a stored credential is refused only at validation.
    - SYNC-304: `configs convert` does not carry the `MSGRAPH_*` variables.
- 2026-11-28, `adapters build` installs from the project's `uv.lock` (research R17,
  `contracts/cli.md`). Done. The installer reads no `[tool.uv]` table and no `uv.toml`. This closes the
  two earlier open points on the lock and on the `[tool.uv]` settings.
- 2026-11-28, the direction for specification 2 (session record). The product owner compared this
  work with a brainstorm that another agent wrote against `feature/v3-develop`; that agent could not
  view this branch, which is not pushed.
    - Accepted: the brainstorm is an input for specification 2, on top of specification 031. It is not
      a restart.
    - Accepted: a source archive with its `uv.lock`, a Git reference, and a file on a volume are each
      one more way to produce the same registered adapter file.
    - Held: a virtual environment for each run, with the Sync engine as a subprocess. First register
      the Forward Networks adapter of pull request 445 as an adapter file, and find out whether the
      library checks accept it.
    - Liked by the product owner: the deployment prepares the adapter from the source and the lock,
      through an import request that the API hands to a worker. It suits Git better.
    - Proposed, not specified:
        - the API never builds;
        - the worker downloads the locked wheels, checks each hash and unpacks them;
        - wheels only in the first version;
        - the operator names the package index or the proxy that is allowed;
        - the import is a job with states;
        - the adapter version records its origin: the checksum of the source or the Git commit, and the
          checksum of the lock;
        - `adapters build` and the registration of a prebuilt file stay, for sites with no network, for
          CI and for the files that OpsMill signs.
- Pull request 445 and issue #444 of the partner: the decision is to not merge and to answer with
  the direction (earlier handoff). No answer is posted.
- 2026-11-29, the direct Prefect flow is retired (session record; `spec.md`, "Clarifications", session
  2026-11-29). This was decision 2 of "Decisions that wait": how the direct Prefect flow gets its
  adapters. It never loaded a registered adapter file: it found its classes through the plugin loader
  (`import_adapter`, `infrahub_sync/utils.py`), and the Sync package holds no source adapter module any
  more.
    - The decision: nobody runs a source adapter through Prefect without the Sync API. An adapter is
      registered first, and a run finds it in the registry.
    - Step 1, on this branch (T110 to T112): the direct flow refuses every request and names the
      registered run through the Sync API; the documentation says that the flow is retired; the
      saved-plan integration tests no longer find `netbox` in the test process.
    - Step 2, in a later pull request (T113): the package `infrahub_sync/orchestration/`, its reference
      page, its example, its tests and the Python 3.10 profile are removed.
    - Python 3.10 is not supported overall. Until step 2, the Python 3.10 checks and the CI stay as
      they are.
- 2026-11-29 and 2026-11-30, ten decisions of the product owner on the points that waited (session
  record). The session that led the work reported them to the agent on 2026-11-30; no other file of
  the repository records them. For 1 and 3 to 9 the product owner accepted the recommendation. 2 and
  10 are in the product owner's own words: "Agree accept and warns" for 2, and "Delete both indeed"
  for 10. The number in brackets is the number that the point had under "Decisions that wait" on
  2026-11-29.
    1. Adapter refusals and schedules (was 1). No adapter refusal counts toward stopping a schedule. The
       list of nine causes that show "waits for an adapter move" (`ADAPTER_CAUSES_A_MOVE_REPAIRS`)
       stays as built. No code change.
    2. `configs version --adapter-version` (was 2). The decision was that the command succeeds and warns,
       in 031: it stores the new configuration version and the new adapter version, and the answer and
       the CLI list each schedule that names a configuration version not validated with the new adapter
       version, with the command `schedules change NAME --version N`. Until then a firing of such a
       schedule is refused with `adapter-version-not-validated`, which does not count. This replaces the
       refusal `config-schedule-version-not-valid` of `e015af5d3`; `adapters move` keeps its refusal;
       FR-022 and the HTTP and CLI contracts change. **Replaced by decision G, below**: this
       change is not built, and it has no task.
    3. Cause codes (was 3), in 031 (T114). A disk error on the unpack directory gets its own cause code:
       it is a condition of the deployment and is not in the list of causes that a move repairs. A
       stored declaration that cannot be read gets its own cause code, in that list. Store, database and
       internal Sync errors stay ordinary failures, and their failure record and run log hold the class
       of the error, not its message. The task starts by checking what text reaches the log today.
    4. `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST` is removed (was 6), in 031 (T115). Bootstrap reads the one
       list at `/opt/infrahub-sync/image_adapters.json` in every image, and FR-032a says "the list that
       the image build wrote". The task first confirms that the copy inside the Sync package protects
       nothing more than that file.
    5. The health check (was 7), in 031 (T116). `GET /api/health` without sign-in shows only the status
       and the counts of the `adapters` check. With sign-in the same endpoint adds the adapter names,
       the versions and the cause codes.
    6. Two guards for live tests (was 10), in 031 (T117, T118):
        - `addopts` in `pyproject.toml` gains the marker expression that `invoke tests.tests-unit` uses,
          so that a bare `pytest` runs only offline tests. Each CI command is checked: it must still
          select what it must.
        - The smoke tests skip, with a message, when the container that publishes the API port belongs
          to another Compose project than the one that `invoke dev.smoke` names.
    7. Labels in `AGENTS.md` (was 11), in 031 (T119). `adapters register` needs human approval;
       `adapters move --check` is safe; the other labels stay.
    8. Dependabot (was 4). The refresh of the adapter locks and of `provided_libraries.json` on a
       Dependabot pull request is automated in a separate pull request after 031. It needs a repository
       administrator to store the bot token as a Dependabot secret; who does it is not decided. The
       manual step stays until then. It is not a task of 031 ("Things outside this branch").
    9. The adapter locks (was 5), in 031 (T120). The ten adapter projects declare Python 3.11 to 3.13,
       and `invoke adapters.lock` holds each library that Sync provides at the version that Sync
       provides. The task tries all ten projects first and reports any project that still has no
       solution. The root project keeps Python 3.10 until the pull request of T113.
    10. The two news fragments about the direct Prefect flow are deleted (product owner, 2026-11-30):
        `changelog/+prefect-remote-run.added.md` and `changelog/+direct-prefect-flow-retired.removed.md`.
        Done in `87d84e198`. The direct flow never shipped in a final release, so the session that led
        the work then asked for every mention of it to leave the news fragments (number 20 of "Known
        defects and gaps").
- 2026-11-30, eleven decisions of the product owner on a new model (session record). The session that
  led the work reported them to the agent on that day; no other file of the repository records them
  yet. For A to F and I to K, the product owner accepted the recommendation. G and H are the product
  owner's own decisions; G is in the product owner's words. Before these decisions the product owner reconsidered whether a configuration
  names an adapter version, as decision record 0060 says, or an adapter that uses its active version.
    - A. One active version for each adapter. A configuration names an adapter, not an adapter version,
      and every run uses the active version.
        - An install validates every configuration that uses the adapter, and each configuration
          version that a schedule names. It succeeds and warns: it lists the configurations that are
          not valid, with their findings.
        - Runs of those configurations are refused with `adapter-version-not-validated` until a fixed
          configuration version is registered. That refusal does not stop schedules.
        - `--check` shows the same list and stores nothing.
        - A rollback makes an earlier version active again for every configuration, validated and
          warned in the same way.
    - B. History and kept files. Each install and each rollback is recorded with the version, the
      checksum, who, when, the reason and the source. The files of the last five versions of each
      adapter stay in the object store. An administrator can remove a kept version that is not active;
      older ones are removed automatically; the history lines stay. A rollback makes a kept file active
      again without building. Each run still records the adapter name, the version and the checksum
      that it loaded.
    - C. Source. First an upload of a source archive (`adapters install ./dir`: `pyproject.toml`,
      `uv.lock`, package code), then a Git reference (an address with a tag or a commit, recorded as the
      commit SHA). A project without `uv.lock` is refused. The API stores the source and never builds;
      a worker builds it as a job with states (waiting, building, built, failed). A prebuilt adapter
      file stays accepted through the same install and the same history.
    - D. No project code runs during a build.
        - Libraries come only as wheels that are checked against `uv.lock`, from the package index that
          the operator sets. A project cannot add an index or a file location.
        - The adapter's own code is copied as files, and its build backend never runs. An adapter with
          compiled code of its own must be installed prebuilt.
        - The build process gets an empty environment and reaches only the operator's index. Its time
          limit ends every process that it started. The build imports nothing.
    - E. The start rule. A start installs the version of the image and makes it active when an adapter
      has no active version, or when the active version cannot run under this Sync release; this is
      validated and warned as in A, and recorded as an action of the start. Otherwise a start adds the
      version of the image as available and does not make it active, and the adapter list and the
      health check say that a newer maintained version is available. A start never adds again a
      version that an administrator removed.
    - F. File signatures are dropped from 3.0. The adapter list shows the origin of the active version:
      "from the Sync image", or "installed by an administrator" with its source. No name is reserved.
      T087 to T093 are cancelled. The signature check, the key list and
      `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS` are removed.
    - G. The new model and 031 are one feature for v3, in one branch and one pull request, with no merge
      in between. The product owner's words: "031 and 032 are together, it's one big feature for v3 so
      keep together no in between". So the change to `configs version --adapter-version` of decision 2
      above is not built.
    - H. 031 is revised in place:
        - `spec.md` gets a clarification session of 2026-11-30 and rewritten requirements;
        - a new decision record replaces 0060, which becomes Superseded; 0061 loses its signature
          rules; a new record holds the build rule of D;
        - the plan, the research, the data model and the contracts are updated, and `tasks.md` gets a
          new phase;
        - then `/speckit-analyze` and `/speckit-critique-run`, before any code;
        - then the implementation chunk by chunk, with the checkpoints and the checks in real stacks
          repeated at the end.
    - I. A worker setting names the package index of a build. Its default is the public Python Package
      Index. The credentials of a mirror come from a stored credential that the setting names. The
      value "none" refuses source builds, with a message that names the prebuilt adapter file.
    - J. A Git reference uses HTTPS. The token of a private repository comes from a stored credential
      that the install request names. The Sync API releases it to the worker for that build job only.
      No answer, log or history entry holds it. SSH is not in 3.0.
    - K. No separate check of the adapters before a Sync upgrade in 3.0. The release notes of each Sync
      release name the maintained adapter versions that its image carries and the earlier versions
      that it no longer runs. A ticket records the check for after 3.0; it is not created yet ("Things
      outside this branch"). This closes the question of a check before an upgrade.

  A to K are in `spec.md`, the contracts and the decision records since the revision of 2026-11-30, as
  the clarification changed them: the names of maintained adapters are reserved (changes F); the
  package index is a Sync API setting with its own access values (changes I); a Git token belongs to
  an adapter source (changes J). None is in the code yet.

## Decisions that wait for the product owner

Two points wait. On 2026-11-29 this section held twelve; "Decisions taken" names what became of the
other ten: decisions 1 to 9 of 2026-11-29 and 2026-11-30 closed nine of them, and decision F cancels
T087 to T093, so the point on the owner of the signing key no longer needs an answer.

1. The question to the owners of the Helm chart (T099): whether the memory-backed volumes set a
   size and allow compiled code. Also the Helm follow-up on pull request 129 of `opsmill/infrahub-helm`:
   one `emptyDir` with a size limit for the unpack directory, and one end-to-end test that loads an
   adapter file with compiled code.
2. Pushing the branch, opening the draft pull request, and the reply on issue #444 and on pull
   request 445. Each needs the explicit word of the product owner. Decision G: the new model and 031
   go in one branch and one pull request.

Open points that were never put to the product owner (earlier handoff):

- `msgraphsync` (`adapters/msgraphsync/README.md`):
    - `auth` is not an allowed setting;
    - the Azure library still reads two environment variables that select the Microsoft cloud;
    - an agent chose the upper bounds of the client version ranges.
- The naming rule for adapters that OpsMill does not maintain. It belongs to specification 2.
  `ipfabricsync` and `slurpitsync` keep their names. Decision F says that no name is reserved.
- The other open questions of `spec.md`:
    - a check of the registered versions before an upgrade: closed by decision K;
    - the withdrawal of a signing key or of a signed version: decision F drops file signatures from
      3.0;
    - the list of supported platforms: still open.

  The revision of 2026-11-30 carried these into `spec.md`; the list of supported platforms stays as it
  was (clarification of 2026-11-30, point 9).

## Known defects and gaps

Each was checked on 2026-11-29 unless the line says otherwise. Numbers 1 to 12 are ordered by how much
each affects a deployment. Number 13 was found on 2026-11-29 and is not placed in that order. Numbers 14
to 19 were found by the live tiers on 2026-11-29 (`quickstart-results.md`, "Sixth run") and are not
placed in that order either; each states whether this branch causes it. Number 20 was found on
2026-11-30. Numbers 21 to 25 are what the saved-plan integration tests lost on 2026-11-30 (T112);
this branch causes them.

1. A registration and a removal of the same file at the same moment can leave a registered version
   with no stored object. Its runs are refused with `adapter-file-unavailable`. Documented in
   `contracts/http-api.md`, not fixed.
2. After a Sync upgrade, module name collisions are not checked again. The stored library data of an
   adapter version holds versions and requirements, not module names. The adapter list shows the same
   gap: after `pynetbox` left the image, the NetBox file registered before still showed `registered` and
   `supported`, and its runs were refused with `adapter-library-missing` (section K).
3. `destination.adapter` is refused by the parser with `400`, not by the finding
   `adapter-override-not-supported` (`infrahub_sync/configuration/models.py`). FR-024 and
   `contracts/http-api.md` say that it gives the finding. Only `source.adapter` does.
4. The files that depend on the root lock are refreshed by hand for a Dependabot pull request, and
   `invoke adapters.lock` can write a lock that the build refuses. See decisions 8 and 9 of 2026-11-29
   and 2026-11-30 in "Decisions taken".
5. No page for adapters exists in the web interface. The generated API types
   (`frontend/src/api/types.generated.ts`) changed. They were never type-checked (earlier handoff); no
   later record says they were.
6. Three tests of the smoke suite fail: two of `test_config_lifecycle.py` and one of
   `test_netbox_package.py`. Each expects the response of a registration to hold the stored package
   (`declared_content`); the response holds a reference without it.
    - Observed again on 2026-11-29 with `netbox-token` stored: 3 failed, 23 passed.
    - The cause is not this branch. The branch does not change the tests. It adds the field
      `validated_with` to the two response classes and does not add or remove `declared_content`. The
      tests were not run on the base branch.
    - The tests are not fixed.
7. Small points from the real stack (`quickstart-results.md`, "Defects and limits found"):
    - `adapters list` prints nothing when no adapter version is registered;
    - `runs show` prints the cause of an adapter refusal as a sentence, without its code (recorded on
      2026-11-26, not checked again);
    - with `dev.deps`, bootstrap has no adapter file to register (read from the code on 2026-11-26,
      not checked again).
8. `examples/custom_adapter/package.yml` still sets `source.adapter`. The parity test filters the
   finding for it.
9. Code with no production caller remains: `run_remote_request` and `_bind_remote_secret_values`
   (`infrahub_sync/execution.py`), since the direct Prefect flow refuses every request (T110), with
   the tests of `tests/test_execution_surface.py` and `tests/test_sync_store_policy.py`; step 2 of the
   retirement (T113) decides on them. Also `resolve_installed_adapter_class` and
   `resolve_installed_model_base`: T073 did not remove these two, nor the installed-only mode of
   `PluginLoader`.
10. Two decision records are not written: the one on the signature (T087, cancelled by decision F of
    2026-11-30), and the one on the
    adapter file and its declaration (research R21). Record 0061 states the signature rules that the
    code applies.
11. The developer guide was not followed end to end: the flow from build to plan in a development
    deployment was not run for the guide (T094).
12. Vale reports one error in `docs/docs/development/knowledge/orchestration-prefect.md`, a file
    that this branch does not change (T100).
13. The example `examples/nautobot-v2_to_infrahub` cannot be planned: its mapping and its schema do not
    meet the identity rule of V3. Observed on 2026-11-29 (`quickstart-results.md`, section S):
    - the example directory holds no schema file. The schema that was loaded is the one that
      `docs/docs/adapters/nautobot.mdx` names: `models/examples/nautobot/nautobot-v2.yml` of
      `opsmill/infrahub`, from the copy at `frontend/vendor/infrahub/`, which is identical to the file
      of the branch `stable` on that day;
    - after `configs convert`, `configs validate --branch` lists five errors with the code
      `destination-schema-mismatch`: three kinds have no writable identity (`InfraRack`, `InfraDevice`,
      `InfraIPAddress`), and two kinds have no `status` (`InfraFrontPort`, `InfraRearPort`);
    - the plan loads the Nautobot adapter file and is refused with `UnwritableConvergenceIdentityError`
      before the source read;
    - `runs show` prints `failure type: internal_error` and no cause line for it;
    - this branch changes neither the example nor `infrahub_sync/plan/keying.py`, which holds the
      message: `git diff --stat origin/feature/v3-develop...HEAD` for the two paths prints nothing;
    - the same plan was not run on `feature/v3-develop` in a stack, so whether it is refused there was
      not observed. The example for Nautobot 1.x was not tried.
14. Closed on 2026-11-30 (T112, `590c02ae3`). The seven saved-plan integration tests
    (`tests/integration/test_saved_plan_apply_integration.py`) ran the plan in the test process and found
    the source adapter `netbox` by its name, so every test ended in the fixture with `PluginLoadError`
    since the adapters left the Sync package. The module now plans and applies through the Sync API of
    the development stack. Three tests remain and pass on a real stack (`quickstart-results.md`,
    "Seventh run"). What the change lost is in numbers 21 to 25.
15. The nightly script `.github/scripts/nightly_e2e.py` cannot start the development stack. The base
    branch has the same defect.
    - `environment()` passes `INFRAHUB_SYNC_S3_ENDPOINT_URL=http://127.0.0.1:9010` to `dev.start`.
      `development/docker-compose.yml` reads the variable, the Sync containers get the host address, and
      `sync-bootstrap` exits with `refused: bundled-object-store-not-left-out`.
    - Observed for the suite `integration`. The four other suites start the stack the same way (read).
    - A second effect, observed when the variable is removed only for `dev.start`: the smoke test
      `test_scheduled_run.py` recreates `sync-api` and `sync-worker` from the test process, which has
      the variable. The containers get the host address, the worker cannot reach the object store, and
      the three smoke tests that run afterwards fail.
    - GitHub lists the last run of the workflow on 2026-10-15. The line of the development file and the
      refusal appear on the base branch in `8080e42ba` of 2026-11-14.
    - Not fixed: the cause is not this branch.
16. The worker handoff integration tests (`tests/integration/test_isolated_worker_handoff_integration.py`):
    - Since `1be136f8f` the fixture names the source `infrahub`, so that the run loads no adapter
      file. No handoff test now covers a source whose run must load a registered adapter file on each
      worker. Whether one is wanted is not decided.
    - Two of the three tests end in the fixture with `ConfigurationNameInUseError`, because the three
      tests register the same configuration name in one database. The base branch has it too (run with
      the base code). Each test passes when it runs alone in an empty database.
17. Closed on 2026-11-30. The remote-run integration test (`tests/integration/test_remote_run_live.py`)
    failed with `no bridged infrahub_sync log lines`, with the code of the head and with the code of
    the base branch. The direct Prefect flow is retired and refuses every request, so the test is
    removed with the behaviour that it checked (T110).
18. `dev.smoke` after `dev.infrahub` alone fails three NetBox tests with `credential-not-found`, when no
    local NetBox runs and `INFRAHUB_SYNC_DEV_NETBOX_TOKEN` is not set: the stack then stores no
    `netbox-token`. The "Smoke" section of `testing-tiers.md` gives the two commands and does not name the
    condition. The branch changes neither the tests, nor the task, nor that section.
19. In one of two runs of the integration tests, Infrahub 1.11.9 answered `500` to `BranchDelete` in the
    teardown of two tests, after it had removed the branch. Its log shows an unhandled `404` from its own
    task manager. The cause inside Infrahub is not known.
20. Closed on 2026-11-30. The news fragment `changelog/+prefect-remote-run.added.md` of the base
    branch announced the direct Prefect deployment as added, and
    `+direct-prefect-flow-retired.removed.md` of this branch announced its retirement. The product
    owner decided to delete both (decision 10, `87d84e198`). The direct flow never shipped in a final
    release, so no news fragment mentions it any more:
    - deleted: `+sync-50-direct-flow-log-redaction.fixed.md`, whose whole content was about the direct
      flow;
    - one sentence, clause or list item removed: `+credential-env-provider.removed.md`,
      `+docs-v3-reference-drift.changed.md`, `+remove-unsupported-paths.removed.md`,
      `+service-sync-http-api.added.md` and `+source-adapter-fallback.removed.md`.

    `+upgrade-steps.changed.md` names "the worker's Prefect deployment", which is the deployment of
    the Sync service; it is not changed.
21. No live test checks any more that an apply of a saved plan calls no extraction and no comparison
    (SC-001). The test patched `Adapter.diff_from`, `Adapter.sync_from` and `DiffSyncMixin.load` in the
    test process; the apply now runs in the worker's container. A unit test checks that an apply
    constructs no source adapter (`tests/configuration/test_registered_adapter_authority.py`); no test
    checks it against a live destination.
22. No live test injects a crash before or after the write of one chosen operation and checks that a
    new apply converges (SC-003, three cases). The test patched `InfrahubAdapter.apply_planned_operation`
    in the test process. `tests/dev_stack/smoke/test_resume_interrupted_apply.py` kills the worker during
    an apply and resumes it, at a point that the test does not choose.
23. No live test records the query that the peer resolver sends to the destination (part of SC-008).
    The peer-set comparison stays, and the fixture requires a peer that the plan does not create, which
    the worker can find only by a query.
24. The live half of SC-016, the refusal of an ambiguous peer, is removed. On the keyed slice it skipped
    for a reason in the schema, so it never ran in this work. The offline check of its precondition
    stays (`tests/test_live_fixture_preconditions.py`).
25. No live test applies the same NetBox plan a second time (SC-002 as it was). The Sync API refuses a
    second apply of one run with `409 run-execution-conflict`, so the test now requires that a second
    plan, made after the apply, holds no create and no update. Two other live tests apply single
    operations with the Infrahub adapter in the test process, and one of them applies a create again
    (`tests/integration/test_infrahub_keyed_write_integration.py`,
    `test_a_relationship_crossing_create_converges_instead_of_duplicating`); neither uses a plan made
    from NetBox.

    Why numbers 21 to 23 and 25 are lost: an apply in the test process is not possible with a plan
    that the worker made. Two findings of a check on 2026-11-30, before any stack was started
    (`quickstart-results.md`, "Seventh run"):
    - The Sync API returns no plan that an apply can use. `GET /runs/{id}/plan` and the public
      artifact `saved-plan-review` hold a review document: the checksum, the summary and the operations
      as JSON (`_review_document` and `_publish_plan` in `infrahub_sync/service/flow.py`). An apply
      reads the files of the plan directory and checks the checksum over their bytes
      (`PlanApplier.apply_plan` in `infrahub_sync/utils.py`, `read_plan_artifact_bytes` in
      `infrahub_sync/plan/reader.py`). Those files are only in the internal checkpoint
      `run-bundle-v1-plan` of the product store (`infrahub_sync/service/checkpoints.py`). Read from
      the code; not tried on a stack.
    - The destination binding refuses another address of the same Infrahub. A plan records the
      address that its adapter connected to, and an apply compares it with its own
      (`destination_binding_failure` in `infrahub_sync/plan/verify.py`, called from
      `PlanApplier._require_recorded_destination`; the code says that no caller can override the
      refusal). The worker names Infrahub `http://infrahub-server:8000`; a test process on the host
      reaches it at `http://127.0.0.1:8000`. Observed by calling the function with a manifest that
      records the first address: `http://infrahub-server:8000` was accepted, and
      `http://127.0.0.1:8000` and `http://localhost:8000` were refused. Neither `infrahub-server` nor
      `host.docker.internal` resolves on this computer outside a container.

    Two ways to bring the instruments of numbers 21 to 23 and 25 back later. Neither was tried:
    - run the Sync API and the worker as host processes (`dev.deps`, `dev.api`, `dev.worker`), so that
      the plan and the apply name the same address of Infrahub. In that mode bootstrap has no adapter
      file to register (number 7), and the plan files would still have to come from the store;
    - let the test process run the stages of the worker itself, as
      `tests/integration/isolated_worker_program.py` does, with a package that names host addresses.

Fixed since 2026-11-26, and removed from this list:

- compiled adapter files on the release Compose file (T104, T105);
- the loading time (T106, T109);
- schedules stopped by refused runs (T107, T108);
- the build that ignored `uv.lock`, and the `[tool.uv]` settings that reached the installer;
- the missing CI job for the project tests and the `network` parity tests (T062);
- the recipe `adapters/README.md` (T094);
- the refresh of `provided_libraries.json` in the release workflows.

## Inputs for specification 2: building in the deployment

Specification 2 lets a deployment build an adapter file from a source archive or a Git reference. The
build of this branch runs on the computer of an author, or in the build of the Sync image, on projects
of this repository. A review of 2026-11-29 found points that are acceptable there and are not in a
deployment. None is fixed. `contracts/cli.md` and research R17 state what the build does today.

- **`installer-arguments` can name any address.** A project states `--index-url`, `--extra-index-url` or
  `--find-links` in its `pyproject.toml`, and the installer sends requests there. The reviewer made the
  build request paths of an address on the local network that way. The SHA-256 values of the lock stop
  another file from being installed; they do not stop the request. A deployment needs a setting of
  the operator for the hosts that a build may read, and the project must not be able to add one.
  Left for specification 2 on purpose: that setting does not exist in this branch.
- **The whole environment of the process reaches `uv` and each build backend.** The build removes one
  variable (`UV_COMPILE_BYTECODE`). In a deployment the environment holds settings and may hold
  secrets, and a build backend is code of the project.
- **A build backend is code of the project, and it runs as the user of the build.** It can read any
  file that this user can read, and write into the cache of `uv` and into the temporary directory of
  the build. The build of this branch protects the libraries of the lock: it installs them first, with
  a cache of its own, and reads them into memory before a build backend runs. It does not confine the
  build backend. The load check also runs the code of the adapter. A deployment needs a boundary
  around these steps, for example another user or a container with no network and no secret.
- **`uv export --locked` can run a build backend before the lock is refused,** for a local project or
  for the directory that the lock names for `infrahub-sync`, when the `pyproject.toml` there does not
  state its version and its requirements. The lock may name any directory for `infrahub-sync`: the
  adapter projects of this repository name the repository root.
- **The rule "beside the project" for local projects.** A local project is any directory with the same
  parent directory as the project. In this repository that is `adapters/`. For a source archive or a
  Git reference, the specification must say what the parent directory is and which directories of it
  a project may name.
- **A timeout ends `uv` only.** When `uv` does not finish in time, the build ends the `uv` process. A
  process that a build backend started can keep running. The load check has the same limit for the
  Python process that it starts.
- **The symbolic link rule leaves out a virtual environment** (a directory that holds `pyvenv.cfg`),
  because `uv sync` creates one in each adapter project of an author. A source archive can hold such
  a directory. A deployment should accept no link whose target is outside the project, and should
  decide how it unpacks links at all.
- **A lock may name a directory of the computer as a package index** (`registry = "<path>"`). The
  export reads it. The unit tests use this. A deployment should accept the addresses of package
  indexes that the operator allows, and no directory.
- **The build backend and what it requires are not locked.** `[build-system] requires` pins
  `hatchling` in the projects of this repository, but not what `hatchling` requires, and `uv build`
  takes them from the package index with the cache of the user. Research R17 names the alternative:
  assemble the distribution of the project without a build backend.
- **For a provided library that is required with an extra, the build takes the word of the lock** for
  what that library requires, because the file does not hold its metadata. A lock that names one more
  library there puts it into the file.
- **The Python version for requirement markers is the first release of the series** (`3.13.0`), not the
  release of the image (`contracts/adapter-file.md`, `provided_libraries.json`).

## Operating rules that worked

[`opsmill-implement-report.md`](./opsmill-implement-report.md), "Operating rules of this run", holds the
rules on worktrees, parallel agents, light checks and timing-sensitive tests. Two of its rules ended with
T073: "The fallback until T073" and "Adapter moves are split in two". Rules that it does not hold:

- A chunk that adds a public method to the product store must run
  `tests/product_store/test_contract.py`, which pins the set of public configuration methods.
- Before running `tests/dev_stack`, check which address the suite targets.
- Build an image with the arguments `VERSION`, `REVISION` and `CREATED`, or three label tests fail.
- Commit by explicit path when another agent may have staged files.
- No column is added to an existing table. The product store refuses a database that lacks a later
  column. New facts go in new tables.
- After a change of the version or the requirements in the root `pyproject.toml`, run `uv lock`,
  `uv run invoke adapters.lock` and `uv run invoke adapters.provided-libraries`. Otherwise the CI job
  `adapters`, the build of each adapter file and the build of the Sync image are refused, and
  `tests/test_provided_libraries.py` fails.

## Standing instructions of the product owner

These were given in the conversation of this work and exist nowhere else.

How to work:

- Keep using subagents and the advisor.
- When the usage limit is reached, continue after the reset without waiting for the product owner. The
  first session used an hourly scheduled prompt for that. The product owner cancelled that prompt on
  2026-11-29 (session record), so none is scheduled. Whether the product owner wants a new agent to set
  up its own is not known.
- Run at most two agents at a time.
- Keep the checks light in each chunk, and run the full unit tier at checkpoints (given on 2026-11-25).
- Commits carry only the trailer `Co-Authored-By`. No `Claude-Session` trailer.
- Post nothing on issue #444 or on pull request 445 unless the product owner says so.
- The product owner decides in place of the person named in older tickets (SYNC-193, decision D-40).

The pull request process, when the product owner asks for the pull request (given on 2026-11-25):

1. Open the pull request as a draft, against `feature/v3-develop`.
2. Watch the CI checks until they all finish.
3. If a check fails, read the logs, fix the cause, push, and watch again. If the same check fails three
   times for the same reason, stop and record it in a "Blocked" section of the report.
4. When all checks pass, mark the pull request as ready for review.
5. After that, check for review comments regularly. Fix each comment and push the fix. Reply to each
   comment to say what changed. On a disagreement, reply with the reason and do not change the code.
6. After every push, watch CI again until all checks pass. Do not start the next round of fixes while
   checks are failing.
7. Repeat 5 and 6 until there are no open comments and all checks pass, or until the time limit. The
   product owner left the time limit as a placeholder ("for example 07:00") and never set it.

Rules for the pull request:

- Do not merge, and do not force push.
- Do not skip, disable or edit a CI check to make it pass.
- Do not mark resolved a comment that was not addressed. The product owner resolves threads.
- Questions that are not critical blockers go to the advisor.
- The report then gains the pull request link, the state of each check, the review comments addressed,
  and each open comment with the reason.
- `AGENTS.md` asks for a news fragment under `changelog/` (many exist on this branch) and for exactly
  one `changes/*` label; it states the label rule for pull requests into `main`. Use the pull request
  skill `opsmill-product-pr`.

## State of this computer

- Docker (OrbStack) runs, with Docker 29.8.2. It was stopped on 2026-11-28, and the product owner
  started it on 2026-11-29 (session record).
    - After the checks of 2026-11-29, every container of this computer is stopped. They belong to seven
      Compose projects: `hivemind`, `hivemind-rc2-auth`, `hivemind-rc2-local`, `hivemind-rc2-s3`,
      `infrahub-sync-dev`, `infrahub-sync-netbox` and `sync-a6`.
    - This work must not start, change or remove these projects or their volumes, and must not run
      `invoke dev.destroy` (session record).
    - The live tiers of 2026-11-29 ran `invoke dev.destroy`, `netbox.seed` and `netbox.destroy` only
      with a project of their own, on the instruction of the session that led the work. Without it,
      these tasks act on `infrahub-sync-dev` and `infrahub-sync-netbox`. The development stack takes its
      project from `COMPOSE_PROJECT_NAME`, and NetBox from `development/netbox/netbox.local.env`
      (`quickstart-results.md`, "Set-up and isolation of the sixth run").
    - The checks of 2026-11-29 and of 2026-11-30 left no container, volume or network: none has
      `check031` (session record), `t064` or `t031live` in its name.
    - The live tiers of 2026-11-29 and the saved-plan tests of 2026-11-30 ran in the projects `t031live`
      and `t031live-netbox`, which were created three times and are removed. After them, the eight volumes `infrahub-sync-dev_*` and the volume
      `infrahub-sync-netbox_netbox-postgres-data` have the same creation time as before, and the worker
      container of `infrahub-sync-dev` is on the network `infrahub-sync-dev_default` only. During the run
      `netbox.seed` had connected that stopped container to the NetBox network of the run;
      `netbox.destroy` disconnected it.
- Two redaction tests fail on this computer with Python 3.13. They pass with Python 3.11
  (`opsmill-implement-report.md`, "Local-pass evidence") and in CI on the base branch (session record).
  They fail the same way at `d222c4d3`, before this work:
    - `tests/service/test_released_value_redaction.py::test_a_value_released_to_a_run_is_redacted_in_the_run_log_and_the_failure_cause`
    - `tests/runtime_schema/test_stored_credential_execution.py::test_an_error_raised_after_the_release_and_before_the_stage_collects_its_secrets_is_redacted`
- The development stack `infrahub-sync-dev` belongs to another session. That session took it over on
  2026-11-26 from the worktree `.worktrees/demo-prepare-branch`, and its Sync API had exited with code 1
  (section "Set-up of the fourth run"). The error was `ServiceStorageStartupError` (session record).
  This work did not touch its Sync containers afterwards.
    - Its database still holds the configurations and the removed adapter versions of the quickstart
      runs (`quickstart-results.md`, "State left by the second run" and "State left by the third run").
    - The image version `aci 1.0.0.dev0+gcce0bd17` was removed there by scenario 4 and cannot be
      registered again on that stack.
- Images of this work:
    - `infrahub-sync-lock-check:3.0.0a6` (`60197cad73d7...`), built from `ae4bf9668`, is kept.
    - `infrahub-sync-mrg031:cfx` was removed on 2026-11-29; no container used it.
    - `infrahub-sync:t031live`, built for the live tiers from `876adfbd4`, was removed after them.
    - `infrahub-sync:t077-80ccc151`, which the fourth run kept, is not on this computer on 2026-11-29.
      Who removed it is not known.
- Worktrees and branches. The agent worktrees of this work and their branches are removed. Other
  worktrees belong to other work; do not touch them. Three are under `.claude/worktrees/`:
    - `agent-a7d63e2d172601a04` (branch `test/cli-api-parity`);
    - `agent-afb54e371db5834b3` (branch `fix/write-guard-names-active-run`);
    - `renumber-specs` (branch `docs/renumber-specs`).
- A local branch `pr-445` holds the pull request of the partner, fetched for reading.
- Tools. The Hivemind memory server did not connect during the whole work, so no shared note was
  written after 2026-11-26 (session record); it did not connect on 2026-11-29 either. The context-mode
  tool `ctx_execute` fails with a schema error (`context.db schema is version 7, expected 6`). The error
  names `ctx_doctor` as the fix; the session that led the work named `ctx_upgrade`. Neither was run.

## Things outside this branch

- A draft pull request, number 5 in `opsmill/infrahub-sync-process`, adds `product/release-scope.md`
  (earlier handoff). The product owner's uncommitted rewrite of
  `product/path-to-3.0.md` in that checkout is not in it.
- The Helm follow-up on pull request 129 of `opsmill/infrahub-helm` (decision 1 of "Decisions that
  wait").
- The automation of the refresh of the adapter locks and of `provided_libraries.json` on a Dependabot
  pull request, in a separate pull request after 031 (decision 8 of 2026-11-29 and 2026-11-30). A
  repository administrator must store the bot token as a Dependabot secret; who does it is not
  decided.
- A ticket for a check of the adapters before a Sync upgrade, for after 3.0 (decision K). It is not
  created yet.
- The Jira tickets SYNC-303 and SYNC-304 (session record).
- Specifications 2 and 3 of INFP-654 are not written: team and partner adapters with the naming rule,
  and the conformance suite.
