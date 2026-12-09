# Overnight run of 2026-12-07: implementation of the Git-only adapter model

The product owner asked for an unattended run on the evening of 2026-12-07. The run implements spec 031 as it was
written after the sessions of 2026-12-05 and 2026-12-07. Then it opens a draft pull request, follows CI and handles
review comments.

## Advisor decisions

Each entry gives the question, the options, the advisor's answer, and what was done next.

1. Question: which base branch for the pull request, which branch to work on beside the Codex session, and how to
   treat steps 31 and 32, which need tags in `opsmill/infrahub-sync-adapters`. Answer:
    - The base follows the CI triggers.
    - Nothing is written in the other repository tonight. Steps 31 and 32 are split into the mechanism, built
      tonight against a local Git fixture, and the cut-over, which is blocked.
    - Work stays on `feat/git-only-adapter-alpha`, with a fetch and a status check before each chunk.
    - Run a baseline first, and strip session trailers before the first push.

   Done next: `trigger-pr-develop.yml` runs only for pull requests based on `develop` or `feature/v3-develop`.
   Pull request #463 (`feat/adapter-runtime-and-browser-session`) is open, so a pull request stacked on it would run
   no CI. The base is therefore `feature/v3-develop`. The body says that the diff holds the commits of #463 until it
   merges.

2. Question: the 25 "Decide ... with the product owner" tasks of Phase 14 of tasks.md, each sent with a
   recommended answer. Answer: 23 decided, with these changes to the recommendations:
    - reuse existing codes, events and triggers (T225, T230, T262, T267, T278);
    - no new route or flag for a listed install (T267);
    - readiness rows are refreshed every 60 seconds by the pre-heat thread, never by the alive-file loop (T251);
    - no new screen layout (T252);
    - check `uv cache prune` before relying on it (T258);
    - no refusal on deleting an adapter source, if a test shows that an active version still runs (T270);
    - the development stack serves this repository's own `adapters/` (T285);
    - the release list ships empty tonight (T265);
    - no migration for 3.0.0a6, verified by a test (T268).

   The answers do not cover T276, T278, T279, or how the four uses of the Infrahub module would load an installed
   version: they are Blocked.

   Done next: each decision is written under its task in tasks.md and marked "decided by the advisor during the
   unattended run, not confirmed by the product owner". A check of the tag showed that `3.0.0a6` has no
   `adapter_versions` table (`git grep` of `infrahub_sync/product_store/` at the tag).

3. Question: the spike (T213) measured the digest of each run at 0.6 s with a warm page cache and up to 1.3 s with
   the page cache cleared, for `msgraphsync`. Does SC-008 (less than 1 second to load a pre-heated version) give way,
   or does the check of each run? Answer: neither tonight. Build the check of each run as the product owner chose
   it. A faster check of the same files is allowed only if SC-008 is really missed. SC-008 was drafted on
   2026-12-07, so a miss goes under Risks, not Blocked.

   Done next: the earlier model measured 0.535 s in total for `msgraphsync` (0.37 s check, 0.13 s import;
   quickstart-results.md, scenario 6). The chunk of step 26 measures the digest and the import together on native
   arm64. The advisor also asked to find where 3.0.0a7 came from: it is on PyPI and in the registry, built from
   `a14806269` (pull request #464), with no Git tag and no adapter tables. The open question in spec.md and the
   spike text in plan.md were corrected.

4. Question: chunk 4 (T220 to T223) kept `adapter-checksum-mismatch`, removed five other causes while keeping their
   checks, and left the limits half of T220 undecided. Is the chunk sound, and which adapter limits stay? Answer: the
   chunk is sound; keeping `adapter-checksum-mismatch` follows the T230 decision. A limit stays only while shipped
   code reads it, and goes in the chunk that removes its last reader; no limit is renamed.
   `INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES` goes at step 27 with the build job.

   Done next:
    - `development/Dockerfile` changed no `LABEL` or `ARG` line, so the three failed image label tests come from the
      local build, which sets no version, revision or provenance.
    - The release reader of `tasks/release.py` reads the empty image list, but `image_list_refusal` refuses it because
      `adapters/` still holds nine projects. See Risks.
    - The defaults of `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` (256 MiB) and `INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS`
      (40000) are above the installed `msgraphsync` (141.7 MiB, 17,511 files).
    - The brief of chunk 5 asks T230 to correct `contracts/http-api.md`, which still lists
      `adapter-checksum-mismatch` as removed. The brief of the step 27 chunk asks to remove `check_adapter_file`,
      `INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES` and the exceptions that only the build job raises.

5. Question: the chunk 5 agent asked, before the T233 commit: after T233, `adapter_versions.sha256` holds the SHA-256
   of the stored source while `loading.py` still compares it with the directory digest, and `size_bytes` leaves the
   row. A run of a new install then ends with `adapter-checksum-mismatch` until T241 and T243. Add a temporary
   bridge, or apply T233 as written? Answer: T233 as written, with no bridge. A bridge is code that no task asks for.
   Nothing is pushed until every chunk is done. Conditions: the tests that go red are left untouched (no skip, xfail,
   deletion or edit); the chunk reports each failing test with the task that owns it (T240, T242 or T246); a failure
   with any other cause is a regression and is fixed; in `loading.py`, only the argument that used `size_bytes`
   changes. Chunks 5 to 7 are one unit: the full unit tier must pass after chunk 7, and the push waits for it.

   Done next: T233 and `data-model.md` (lines 64 and 85) were checked; both say so. The conditions were sent to the
   chunk 5 agent. The list of red tests is added when chunk 5 reports.

6. Question: chunk 5 (T224 to T235) changed four places of `loading.py` and three existing tests, against the
   conditions of decision 5; it added the cause code `adapter-library-metadata-unreadable`; it edited
   `types.generated.ts` by hand; and the unit tier shows 43 failures, four of them in tests that no task names. Is
   the chunk sound? Answer: yes. Condition 4 of decision 5 was too narrow, because T233 also removes `python_tag` and
   `platform`. The breaks are accepted if `loading.py` only changes reads of the removed columns, and if no test is
   skipped or deleted. The expectation of a passing unit tier after chunk 7 is dropped, because three red tests
   belong to T263; the push still waits for a passing tree. Docker is not restarted.

   Done next:
    - The `loading.py` diff changes only the reads of `size_bytes`, `python_tag` and `platform`. No test file is
      deleted. The one new `skipif` is the Python 3.10 guard of a new test file.
    - Docker gave no answer to `docker version` within 20 seconds. The next chunks use no Docker and list the tests
      they could not run.
    - CI neither regenerates nor compares `types.generated.ts`. `tsc --noEmit` exits 0 and the frontend tests of
      `src/domain`, `src/features/adapters` and `src/api` pass (441 tests).
    - `contracts/http-api.md` lists `adapter-library-metadata-unreadable`, and FR-101 covers the read of the
      metadata.
    - T256 moves only the sync workers to a disk volume, so `sync-api` stays on the tmpfs that T224 gave it.
    - The four failing tests that no task names (`test_adapter_upgrade_checks`, `test_earlier_configurations`,
      `test_stored_adapter_override`, `runtime_schema/test_registered_execution`) fail with `AdapterLoadError` and
      go to chunk 6.

7. Question: chunk 6 (T236 to T245) measured the digest of each run at 1.01 to 1.15 s for `msgraphsync`, so SC-008
   looks missed; it fixed the fetch time limit at 600 s, and left the adapter source unlocked during the fetch. Does
   the check of each run change, and is the chunk sound? Answer: the check does not change tonight. The chunk is
   sound if the install does not block the Sync API, if the CLI waits long enough, if the contracts match the code,
   and if every removed test has an equivalent.

   Done next:
    - SC-008: the spike measured 0.59 to 0.67 s warm in a `linux/arm64` container on a Docker volume (R34). Chunk 6
      measured 1.01 to 1.15 s warm on the macOS file system, over a 180 MB directory. `directory_digest` has not
      changed since the spike (`git log -S`), so the difference comes from the machine. See Risks.
    - The route runs the install in a thread pool (`adapter_routes.py:157`), so the Sync API keeps answering during
      a fetch.
    - The CLI waited 30 seconds, the default of the client, while the fetch may take 600 seconds and
      `contracts/cli.md` says that the command waits for the answer. Fixed under T237 in `bb95b99e4`: the install
      request waits 660 seconds, with a test that failed first.
    - `contracts/http-api.md` states the answers 200, 201, 422 and 502 and the fixed 600 seconds, with no setting.
    - The 29 removed test names have equivalents for the security cases: an `http` address, an account that is not
      an administrator, the name `infrahub`, a refused token, a library from a local path, and a repeated key. The
      others followed the removed build job. The rewritten `test_private_git_install…` counts every request that
      reaches the Git server, so it fails when a run fetches from Git.
    - For chunk 11 (T270): an install whose adapter source is deleted during the fetch must end with a defined
      answer, with a test.

8. Question: chunk 8 (T250 to T257) mounts one named volume shared by all `sync-worker` replicas, where T256 says
   "each sync worker"; is that safe, and does a version that a run installs get the FR-102 check? Answer: keep the
   shared volume only if the temporary install directory, the removal of leftovers and the leases work across
   containers; otherwise give each replica its own volume, with no new locking code.

   Done next:
    - The install builds in `.unpacking-<sha256>-<pid>-<random>`, publishes the directory and then its manifest by
      rename, and holds the lock `<sha256>.make`. A leftover is removed only when no process holds that lock;
      directories set aside for removal are removed by whoever finds them. Leases are `flock` locks, not process
      numbers. `flock` works across containers that share a volume on one host, so the shared volume stays. This
      is a deviation from T256: one volume for the replicas of one host, and readiness counts replicas, not copies.
    - The FR-102 check runs in `prepare_directory`, which both the run and the pre-heat call.
    - CI runs `tests-product-store-postgresql` (`workflow-tests.yml:127`), which now includes the pre-heat test on
      PostgreSQL. No PostgreSQL is installed on this machine.
    - The three Compose files set `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` on `sync-worker`.
    - The readiness row of the Sync API (T251) waits for T281, which is blocked. T267 adds the pending install
      field, and chunk 11 shows it on the page (the rest of T257).

9. Question: after chunk 12, the CI job `adapters` (`workflow-tests.yml:266`) still calls `adapters build`, which
   chunk 7 removed, and `genericrestapi` is no longer in `SYNC_ADAPTER_NAMES` (commit `43e1c591e`, older than this
   run), so a registered run of it needs an installed version that cannot exist. Edit the workflow, or bring the
   command back? Answer: do not edit the workflow; the job tests the projects under `adapters/`, which stay until
   T284, and the rule forbids editing a CI check to make it pass. Bring `adapters build` back until T284.
   `genericrestapi` goes back into `SYNC_ADAPTER_NAMES` if a blocked task owns its removal.

   Done next:
    - T282 (blocked) removes `SYNC_ADAPTER_NAMES`, so `genericrestapi` goes back in, with a test.
    - The full unit tier ran once after chunk 12: 12 failed, 14353 passed. 10 fail in the loading step
      (`test_worker_path.py`, `test_stage_stored_credentials.py`), 1 on the bootstrap actor, 1 benchmark test on
      a permission error.
    - No other workflow names a removed command, service or setting, and no workflow names a deleted test file.
    - No commit since `origin/feature/v3-develop` carries a `Claude-Session` trailer (75 commits).
    - One agent restores `adapters build`, puts `genericrestapi` back, fixes the 12 failures, and runs the unit
      tier, the Python 3.10 checks and the frontend checks.

## Blocked

Each entry gives the critical question for the product owner and the recommended answer.

1. The cut-over of plan step 32 and the real entries of the release list. It needs projects, commits and
   `<name>/v<version>` tags in `opsmill/infrahub-sync-adapters`. Tags that a release list pins are hard to
   withdraw, and the product owner moved the work on that repository to another session. Tonight's work leaves
   these in place:
    - the Infrahub module and `genericrestapi` in `infrahub_sync/adapters/`;
    - the projects under `adapters/`;
    - an empty `infrahub_sync/maintained_adapters.json`.

   T222 also leaves the empty `image_adapters.json` of `development/Dockerfile` in place, because
   `ci-docker-image.yml` and `workflow-publish.yml` copy it for the release notes (T284).

   Recommended answer: once the workspace session has tagged `infrahub/v<version>` and `genericrestapi/v<version>`,
   fill the list with their commits, remove the modules and `adapters/` in one pull request, and move the parity
   tests to the adapters repository (T279).
2. How the four uses of the Infrahub module get their code from an installed version (T276, T278, FR-092, FR-093):
    - `PeerResolver` in `plan/write_surface.py`;
    - the SDK configuration in `service/branch_review.py`, which runs in the Sync API;
    - `InfrahubAdapter` in `potenda`;
    - the destination module in `runtime_schema/worker.py`.

   Plan step 32 names these uses but not the interface. Recommended answer:
    - a loader function returns the module of the Infrahub adapter version that a run recorded (for apply,
      verify and resume) or the active version (for a plan and for branch review);
    - the loader appends that version's installed directory to `sys.path`, as `loading.py` does for a source;
    - the four call sites import through that function and no longer import `infrahub_sync.adapters.infrahub`
      directly;
    - Sync recognizes the version by the name `infrahub` and the role `destination` in its declaration;
    - a plan records it in `run_adapter_uses` with the role `destination`.

   Until it is decided, an install named `infrahub` stays refused.

## Progress

- Baseline at `d2f327c60` (2026-12-07, 17:30):
    - The unit tier ran 14835 tests: they passed, with 27 errors. All 27 errors are in
      `tests/service/test_flow_adapter_loading.py`, where the temporary Prefect server timed out under parallel
      workers. Run alone (`pytest -n 0`), the file gave 67 passed and 4 expected failures.
    - `invoke lint` passed. ty reports 36 warnings, 34 of them unused ignore comments.
    - `ruff check .` passed.

Chunk ledger (implementation starts at `9f4028fd6`):

| Chunk | Tasks | Outcome | Commits |
| --- | --- | --- | --- |
| 1, spike | T213 | done | `697138fe0` |
| 2, step 23 | T214, T215 | done | `df6a48510` |
| 3, step 24 | T216 to T219 | done | `3d7c8f796` |
| 4, step 25 | T220 to T223 | T222 partial: the empty image list stays until T284 | `1ce962fca`, `411b01fe6`, `3a9a2bcaa` |
| 5, step 26 first half | T224 to T235 | done; 43 unit tests red on purpose until T243, T246 and T263 | `e6c4e3ff2`, `0eb59482e`, `1def98500`, `f2a38ddd3`, `363a44309` |
| 6, step 26 second half | T236 to T245, T239a | done; 4 unit tests red until T246 and T263 | `c3accff64`, `05f5b7b06`, `bb95b99e4` (mine) |
| 7, step 27 | T246 to T249 | T246 and T248 partial: the build code stays for the release tooling until T284 | `d2d8513ac` |
| 8, step 28 | T250 to T257 | T257 partial: the pending install waits for the field of T267 | `e656ba811`, `0796b1c4d` |
| 9, step 29 | T258 to T260 | done | `a0159a676`, `480eee292` |
| 10, step 30 | T261 to T264 | done; the three red tests of T263 are rewritten or removed by name | `37338b2d8`, `2ff6cd2e8` |
| 11, step 31 | T265 to T275, rest of T257 | T274 partial: the CI job of the list belongs to the blocked cut-over | `d313ab042`, `b4d399b5f`, `ba942abed` |
| 12, step 33 | T285 to T294 | T291 partial (no Docker to run the quickstart); T294 left for the final check | `d1c09294d`, `cd00d23d4` |
| final fixes | decision 9 | done | `50975b707`, `1ad0334ec`, `2b0323d75`, `142294e0d`, `af10d07c5` |

Unit tier after chunk 4: 14410 passed, 5 skipped, 6 expected failures. After chunk 5: 43 failed, 14412 passed.
The red tests at chunk 5:
- the digest comparison, 42 tests: `test_loading.py` (17) and `test_flow_adapter_loading.py` (17) for T242;
  `test_adapter_install_adapter_source.py` (1) for T236; `test_adapter_removal_route.py` (3) for T263; and the four
  tests of decision 6 for chunk 6;
- a build flow assertion, 1 test: `test_adapter_build_flow` for T246.

After chunk 6: 4 failed, 14524 passed, 5 skipped, 6 expected failures. The 4 red tests are `test_adapter_build_flow`
(T246) and the three of `test_adapter_removal_route.py` (T263).

From chunk 7 on, at the user's request (22:40), chunks run only the tests they touch; the full unit tier runs
once after the last chunk. Chunk 7 ran 83 touched files: 3 failed (the T263 tests), 3755 passed.

Final check on `af10d07c5` (2026-12-08, about 02:10):
- unit tier: 14376 passed, 5 skipped, 6 expected failures;
- `invoke tests.check-310`: 9545 passed, 159 skipped, 2 expected failures, on all three Python 3.10 legs;
- frontend: 647 tests passed, `tsc --noEmit` and `biome check` clean;
- `invoke lint` and `ruff check .` clean; the netbox parity tests passed (6), and the CI step of the job `adapters`
  built a `netbox` file whose checksum matched.

Causes found by the final fixes: the 10 failures of the loading step came from test stubs that lacked
`read_pending_installs`, which chunk 11 added; the bootstrap actor test was flaky (two events with the same time),
and now finds the event by its reason. `genericrestapi` is back in `SYNC_ADAPTER_NAMES`, its module is back in the
wheel and the image, and 7 tests that `43e1c591e` had changed are restored.

Notes from chunk 7:
- `adapter_files/build.py`, the build process of `worker_build.py` and `check_adapter_file` stay: the image build of
  `tasks/image_adapters.py`, `tasks/adapters.py`, `tests/adapters_parity/` and the `sample_adapter_files` fixture use
  them until blocked T284.
- `INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES` is removed. `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` and
  `INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS` stay, read by the install on the Sync API and on each worker.
- A database whose `adapter_history` has `build_job_id` is refused at start. No release has that table.
- `types.generated.ts` was regenerated from the OpenAPI document; it was stale from earlier chunks. The install form
  now asks for the directory, which the API requires.

Notes from chunk 2:
- The removal of kept versions after an install is deleted, so T262 to T264 add the trigger of `sync:expiry` again.
- `adapters remove` stays until T261.
- The history model accepts `install` and `start` only. A database of an earlier build of this branch with an
  `activate` row fails to read its history (no release has that table).

## Review comments

## Risks

- SC-008: the digest of each run for `msgraphsync` takes 0.6 s with a warm page cache and up to 1.3 s with the page
  cache cleared (R34). The import time is still to be measured in step 26.
- 3.0.0a7 is published with no Git tag (built from `a14806269`). The release process left no tag to point at.
- A release from this branch fails before T284: `invoke release.adapter-notes-section` refuses the empty image list
  while `adapters/` holds nine projects (`tasks/release.py`, `image_list_refusal`). Pull request CI does not run it.
- A product store row whose origin or source kind is `image` fails to read. No release has the adapter tables.
- After chunk 4, a failed platform, directory or entry check fails the loading step with no cause code (FR-030f),
  so it no longer stops a schedule and is not shown as `refused_for_adapter`.
- T221 asked for each test to fail before the change; the ported tests of chunk 4 first ran after the code changed.
- The build code moved to `tasks/image_adapters.py` has no test until T284 removes it.
- Between T233 and T246, the branch does not run a newly installed version, and some unit tests fail on purpose.
  Nothing is pushed in that state.
- The redefined tables ran on a real PostgreSQL for `test_adapter_sources_stored.py` only, before a refactor of its
  fixtures. `-m integration` on `tests/product_store` runs before the pull request is marked ready, or the report
  says that only CI covers it.
- Docker stopped answering during chunk 5; the container `chunk5-pg` on port 55432 may still run.
- `sync-api` keeps a tmpfs for installed versions; T256 gives a disk volume only to the sync workers.
- SC-008 is not shown met or missed on a worker. The digest alone took 1.01 to 1.15 s on the macOS file system
  (chunk 6) and 0.59 to 0.67 s in a `linux/arm64` container (R34); there was no cold run on macOS, and the import
  was timed outside `load_registered_adapter`. After T256 the directory is on a disk, so the first run after a
  restart reads it cold (0.80 to 1.30 s in R34).
- Until T256, two versions of 180 MB and the `uv` cache share the 512 MiB tmpfs of a worker, because eviction runs
  after an install.
- An adapter source is not locked during a fetch, so it can be deleted during an install (T270 adds a test).
- A content finding on a worker fails the run with no cause code.
- The compose, image and PostgreSQL tiers have not run since Docker stopped; CI is their first run.
- A version counts as ready when its directory and manifest exist; readiness does not compare the digest.
- The FR-102 check accepts installed requirements that are within the stored ones, not equal to them, because the
  stored requirements cover both processor types.
- The Compose files need an image built from the new `development/Dockerfile`, which creates the mount directory.
- One shared volume holds the versions of all `sync-worker` replicas of a host; the leases rely on `flock`, which
  does not hold across hosts on a network file system.
- The `uv` cache of a worker is never pruned: `uv cache prune` kept a wheel whose install target was deleted, so no
  pruner was written (T258). The cache grows on the worker volume with each new library version.
- With a SQLite product store there is no pre-heat notification, so the refresh removes the previous version and a
  run installs the new one itself.
- The removal of installed versions runs only in a process with a pre-heat; the Sync API removes none.
- `compose-deployment.mdx` and `managing-adapters.mdx` still describe removal by size until T288 and T289.
- A stored source is removed only by the next install that makes a version active (the `sync:expiry` trigger that
  chunk 10 added back). With no new install, sources of earlier versions stay.
- The SQL of the source removal ran on SQLite and emulated PostgreSQL only; CI runs it on PostgreSQL.
- `changelog/+adapters-remove.added.md`, the user docs and `AGENTS.md` still describe `adapters remove` until chunk 12.
- Chunk 11 deviations, not confirmed by the product owner: the bootstrap actor is stored as `sync:bootstrap` and
  shown as `Sync (start)`, not `start` (T266), because an account can be named `start`; a refused run keeps
  `adapter-not-installed` with a `pending_install.cause`, not `missing-adapter`, which is a registration finding.
- A pending install of an adapter with no version (the Infrahub adapter of a new deployment) shows only in the
  health check.
- The CI job that checks the release list against `version_causes` is not added; it belongs to the blocked cut-over.
- `tests/test_benchmark_runner.py::test_setup_interrupt_stops_sleeping_grandchild_and_records_reason[False]` can
  fail with a permission error from `os.killpg` on macOS under load; it passes alone and did not change in this run.
- `tests/cli/test_demo_prepare.py`, `tests/test_development_stack_docs.py` and `tests/cli/test_adapters_command.py`,
  run together in that order, give fixture errors on `sync_api`; this happens at `9f4028fd6` too.
- `tests/image/test_build_context.py` (the `genericrestapi` files in the image) did not run here; CI runs it.

## Decisions of 2026-12-08

Advisor decision 10, and the four decisions that the product owner made on 2026-12-08.

10. Question: where does the work of Phase 14 go, now that pull request #465 already exists? Advisor answer: push it
    to a new branch, because #465 already existed. The product owner then chose to update #465 with all the work.

    Done next: the work of Phase 14 is on `feat/git-only-adapter-alpha`, the branch of #465, after the merge of
    `feature/v3-develop` (`2a3690e06`).

Decisions of the product owner:

1. `adapters remove` stays. It refuses only the active version, with `409 adapter-version-active`. A plan that is
   not applied does not stop the removal; a later apply of that plan is refused with `adapter-version-removed`. A
   stage that runs at that moment finishes. The automatic expiry still keeps the stored sources that plans not yet
   applied need.

   Done next:
    - `426ef0f1e` records the decision in the spec;
    - `d7d2d6217` restores `adapters remove`, the route and the refusal of the active version;
    - `c8b55a5cb` refuses only a plan whose version an administrator removed.
2. The reason of an adapter install, a check or a removal is optional. `--reason` of the CLI is optional, the forms
   of the web interface no longer require it, an install without a reason sends `null`, and `adapters history`
   shows an empty reason.

   Done next:
    - `01bec54b4` makes the reason optional in the CLI, the client and the Sync API;
    - `97847ae35` makes it optional in the install forms;
    - `a243b278e` keeps the reason of a check for the install that follows.

   Known gap: `adapter_history.reason` accepts `NULL` with no migration, because the adapter tables are new on this
   branch. A database created by an earlier build of this branch must be created again, or altered with
   `ALTER TABLE adapter_history ALTER COLUMN reason DROP NOT NULL`.
3. Pull request #465 carries all the Phase 14 work, in place of a new branch, and the adapters are removed from this
   repository. They are in `opsmill/infrahub-sync-adapters` (private; branch `001-adapters-workspace`): `aci`,
   `genericrestapi`, `ipfabricsync`, `msgraphsync`, `nautobot`, `netbox`, `peeringmanager`, `prometheus`,
   `slurpitsync` and `webex`. That repository has no tags yet.

   Done next:
    - `6468342bd` keeps the example adapters of the tests in `tests/fixtures/`;
    - `5a3a995a4` removes `adapters/`, `genericrestapi` of the Sync package, the parity tests, the CI job
      `adapters`, the release steps of the adapters and the build code with `adapters build`;
    - `c8fc6c771`, `87854928c` and the commit that adds this section update the documentation;
    - `1e1b6f251` and `4cb75273e` change the tests that read the adapters.

   The Infrahub adapter stays in `infrahub_sync/adapters/infrahub.py`. T282, which moves it, is open. T276 to T278,
   T280, T281 and T283 are blocked until the interface of the Infrahub module is decided.
4. A wheel link whose file name is percent-encoded (`%2B` for the `+` of a local version) is matched to the locked
   wheel. Before the fix, the install of `ipfabricsync` was refused with `adapter-library-no-wheel`, because the
   index of `urllib3-future` `2.25.907+isolation` writes `%2B` in its link. A deployment adds indexes with
   `INFRAHUB_SYNC_RUNTIME_INDEX_URL` and `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`.

   Done next: `bfd0bb7ec` fixes `infrahub_sync/adapter_files/wheel_metadata.py`.
