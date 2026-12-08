# Implementation report: spec 031, Phase 14 (adapters installed from Git)

- Spec directory: `dev/specs/031-registered-adapters`
- Branch: `feat/git-only-adapter-alpha`
- Base commit: `9f4028fd6`. Head commit: the commit that adds this report.
- Run: unattended, from 2026-12-07 about 17:30 to 2026-12-08 about 04:10 (Europe/Paris).
- Status: done, except the tasks of plan step 32 (blocked) and the parts listed in section 3.
- The earlier runs of this spec are in [opsmill-implement-report.md](./opsmill-implement-report.md). The full log of
  this run, with the advisor decisions, the blocked items and the risks, is
  [overnight-2026-12-07.md](./overnight-2026-12-07.md).

## 1. What this phase changes for an administrator

An administrator installs an adapter from a Git repository with `infrahub-sync adapters install --source NAME --ref
REFERENCE --directory PATH`. The Sync API fetches the source during the request, checks it, reads the metadata of
each locked wheel, and stores the source in the product store. No build job, uploaded adapter file or image adapter
remains. Each sync worker installs the version from the stored source and the package index, before a run or when
the Sync API notifies it (pre-heat), and reports which versions are ready. A run checks the installed directory
against its manifest. Workers remove versions that are no longer active and that no stage uses. The expiry task
removes stored sources that no unfinished run needs. At start, the Sync API creates the OpsMill adapter source and
installs the versions of the release list, which ships empty in this pull request.

## 2. Chunk ledger

| Chunk | Tasks | Outcome | Commits | Flagged |
| --- | --- | --- | --- | --- |
| 1, spike | T213 | done | `697138fe0` | First install of `msgraphsync` about 6 s on arm64; digest 0.6 s warm, up to 1.3 s cold (R34). |
| 2, step 23 | T214, T215 | done | `df6a48510` | The `sync:expiry` trigger was removed here and added back in chunk 10. |
| 3, step 24 | T216 to T219 | done | `3d7c8f796` | `infrahub` is refused as an install name. |
| 4, step 25 | T220 to T223 | 3 done, T222 partial | `1ce962fca`, `411b01fe6`, `3a9a2bcaa` | The empty `image_adapters.json` stays for the release workflows (T284). `adapter-checksum-mismatch` stays (T230). |
| 5, step 26a | T224 to T235 | done | `e6c4e3ff2`, `0eb59482e`, `1def98500`, `f2a38ddd3`, `363a44309` | 43 unit tests failed on purpose until chunk 6; new cause `adapter-library-metadata-unreadable`. |
| 6, step 26b | T236 to T245, T239a | done | `c3accff64`, `05f5b7b06`, `bb95b99e4` | SC-008 measurement; the CLI waits 660 s for an install (fixed by the orchestrator). |
| 7, step 27 | T246 to T249 | 2 done, T246 and T248 partial | `d2d8513ac` | The build code stays for the image and release tooling until T284. |
| 8, step 28 | T250 to T257 | 7 done, T257 finished in chunk 11 | `e656ba811`, `0796b1c4d` | One shared volume for the replicas of a host (deviation from T256). |
| 9, step 29 | T258 to T260 | done | `a0159a676`, `480eee292` | The `uv` cache is not pruned. |
| 10, step 30 | T261 to T264 | done | `37338b2d8`, `2ff6cd2e8` | `adapters remove` removed; the expiry task runs on each install that makes a version active. |
| 11, step 31 | T265 to T275, rest of T257 | 11 done, T274 partial | `d313ab042`, `b4d399b5f`, `ba942abed` | Actor `sync:bootstrap`; `adapter-not-installed` kept with the cause of the pending install. |
| 12, step 33 | T285 to T294 | 8 done, T291 partial, T294 done in the final check | `d1c09294d`, `cd00d23d4`, `07904cfe8` | No Docker, so the quickstart was not run. |
| Final fixes | advisor decision 9 | done | `50975b707`, `1ad0334ec`, `2b0323d75`, `142294e0d`, `af10d07c5` | `adapters build` and `genericrestapi` kept until the cut-over. |
| Review fixes | 3 findings | done | `760393f87`, `f1fa582f6`, `f79ebebf8` | See section 5. |

The orchestrator's other commits record the log and the decisions.

## 3. Tasks not completed

| Task | Reason |
| --- | --- |
| T222 | The empty `image_adapters.json` of `development/Dockerfile` stays: `ci-docker-image.yml` and `workflow-publish.yml` copy it for the release notes. Their change is T284 (blocked). |
| T246, T248 | `adapter_files/build.py`, `worker_build.py`, `check_adapter_file` and `infrahub-sync adapters build` stay: the CI job `adapters`, the image build of `tasks/image_adapters.py` and the parity tests use them until T284. |
| T274 | The check of the release list and its test exist; the CI job that runs it belongs to the cut-over (T265 decision). |
| T276 to T284 | Blocked: the cut-over of plan step 32 needs tags in `opsmill/infrahub-sync-adapters`, and the interface of the four uses of the Infrahub module is not decided. See the log, section Blocked. |
| T291 | `quickstart.md` is rewritten but was not run: Docker did not answer on this machine from about 21:00. |

## 4. Local-pass evidence

Each chunk ran the tests it added or changed and the test files that import a changed module. The rows below
group the tests by file; the chunk reports in the log name each test. Environment for every row: macOS arm64,
Python 3.13.5, full development profile, SQLite and the PostgreSQL emulation, no Docker after about 21:00.

| Tests | Type | Run command | Passed at | Pass line |
| --- | --- | --- | --- | --- |
| Whole unit tier, after the review fixes (`f79ebebf8`) | unit | `uv run invoke tests.tests-unit` | 2026-12-08T02:56Z | `14385 passed, 5 skipped, 6 xfailed, 168 warnings in 146.30s` |
| Python 3.10 legs (`af10d07c5`) | unit | `uv run invoke tests.check-310` | 2026-12-08T02:10Z | `9545 passed, 159 skipped, 2 xfailed`; "check-310 passed all three Python 3.10 legs" |
| Frontend (`af10d07c5`) | unit | `pnpm exec vitest run` in `frontend/` | 2026-12-08T02:10Z | `Test Files 27 passed (27)`, `Tests 647 passed (647)` |
| Chunk 4: installed directories, loading, bootstrap, health, settings, convert | unit | `uv run invoke tests.tests-unit` | 2026-12-07T18:45:56Z | `14410 passed, 5 skipped, 6 xfailed` |
| Chunk 4: Compose startup | integration | `pytest -m compose -n 0 tests/compose/test_configuration_free_startup.py` | 2026-12-07T18:40:06Z | `5 passed in 105.89s` |
| Chunk 5: `test_adapter_sources_stored.py`, `test_wheel_metadata.py`, store refusal | unit | `uv run pytest -q -n 0 <files>` | 2026-12-07T20:07:46Z | `34 passed, 9 deselected` |
| Chunk 5: product store and changed store files | unit | `uv run pytest -q -n 4 tests/product_store ...` | 2026-12-07T20:10:05Z | `1963 passed, 1 skipped` |
| Chunk 6: 22 touched test files | unit | `uv run pytest -q -n 4 <files>` | 2026-12-07T21:04:12Z | `1443 passed` |
| Chunk 6: `tests/service/test_flow_adapter_loading.py` | unit | `uv run pytest -q -n 0 <file>` | 2026-12-07T21:05:06Z | `63 passed, 4 xfailed` |
| Chunk 7: 83 touched or importing files | unit | `uv run pytest -q -n 4 -p no:randomly <files>` | 2026-12-07T21:52:32Z | `3755 passed`, and the 3 expected failures of T263 |
| Chunk 8: pre-heat, manifest, health | unit | `uv run pytest -q --no-cov -n 0 <files>` | 2026-12-07T23:16:25Z | `130 passed, 30 deselected` |
| Chunk 8: compose contract and testcontainers files | unit | `uv run pytest -q --no-cov -n 0 tests/compose tests/testcontainers` | 2026-12-07T23:15Z | `379 passed, 68 deselected` |
| Chunk 9: removal of inactive versions and pre-heat | unit | `uv run pytest -q -n 0 <4 files>` | 2026-12-07T23:34:32Z | `125 passed in 55.14s` |
| Chunk 10: removal of stored sources, events, 15 changed files | unit | `uv run pytest -q -n 0 <17 files>` | 2026-12-08T00:25:36Z | `1206 passed, 115 deselected, 4 xfailed` |
| Chunk 11: bootstrap, list, store columns, install route | unit | `uv run pytest -q <9 files>` | 2026-12-08T01:13:16Z | `627 passed` |
| Chunk 11: list check, CLI, client, health | unit | `uv run pytest -q <files>` | 2026-12-08T01:18:35Z | `657 passed, 31 deselected` |
| Chunk 12: development stack and Git server | unit | `uv run pytest -q -n 0 tests/dev_stack/... tests/tasks/test_adapters_publish_local.py` | 2026-12-08T01:49:19Z | `237 passed in 5.66s` |
| Final fixes: netbox parity | integration | `uv run pytest -m network -n 0 tests/adapters_parity/test_netbox_project.py` | 2026-12-08T02:08Z | `6 passed, 5 deselected` |
| Review fixes: list, readiness, metadata | unit | `uv run pytest -q -n 0 <files>` | 2026-12-08T02:43Z to 02:49Z | `38 passed`, `1 passed`, `3 passed` |
| PostgreSQL product store, including `tests/integration/test_adapter_preheat_postgresql.py` | integration | `uv run invoke tests.tests-product-store-postgresql` (CI, `workflow-tests.yml:127`) | deferred: no PostgreSQL or Docker on this machine | CI is the first run |
| Compose tier, including `test_bootstrap_idempotence.py` | e2e | `pytest -m compose tests/compose --compose-zero-skip` (CI) | deferred: Docker did not answer | CI is the first run |
| Image tier, including `tests/image/test_build_context.py` | e2e | `pytest -m docker tests/image/...` (CI) | deferred: Docker did not answer | CI is the first run |

Tests that were written after the code, and so were not seen failing first, are listed in the chunk notes of the
log.

## 5. Review findings

Review mode: command (/code-review), at the level `high`, on `9f4028fd6..af10d07c5`.

| Severity | File | Finding | Outcome |
| --- | --- | --- | --- |
| important | `infrahub_sync/service/maintained_adapters.py:68` | A listed version was compared with the normalized fetched version as text, so `netbox/v1.2.0-rc1` was never installed. | Fixed in `760393f87` |
| important | `infrahub_sync/service/adapter_preheat.py:219` | The readiness row was written only after a pass; an install of up to 600 s outlived the 180 s after which a row is ignored. | Fixed in `f1fa582f6` |
| important | `infrahub_sync/adapter_files/wheel_metadata.py:330` | The METADATA version was compared with the lock version as text. | Fixed in `f79ebebf8`, also in `check_installed_requirements` |
| low | `infrahub_sync/product_store/worker_readiness.py:157` | A restarted worker is counted twice for up to 180 s; old rows are deleted with the clock of the process that writes. | Deferred |
| low | `infrahub_sync/service/adapter_preheat.py:225` | Without `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`, the pre-heat does nothing and reports no error. | Deferred |
| low | `infrahub_sync/service/app.py:573` | If the start fails, the task that installs listed adapters is not cancelled. | Deferred |
| low | `infrahub_sync/service/serve.py:306` | A malformed `maintained_adapters.json` stops the Sync API from starting. | Deferred |
| low | `infrahub_sync/adapter_files/wheel_metadata.py:190` | A package index on `http://` ignores `HTTP_PROXY`. | Deferred |
| low | `infrahub_sync/service/adapter_preheat.py:190` and the start code | Broad `except Exception` in the pre-heat and start code, against `AGENTS.md`. | Deferred |

## 6. Autonomous decisions

- The 25 Decide tasks of Phase 14 were answered by the advisor during the run; the product owner has confirmed
  none of them. Each answer is written under its task in `tasks.md`.
- Nine further advisor decisions are in the log (decisions 1 to 9). Among them: tests left failing on purpose
  between T233 and T243; one shared worker volume per host; `adapters build` and `genericrestapi` kept until the
  cut-over rather than a change to the CI job.
- Chunks kept the order of `tasks.md`; plan step 32 was skipped as blocked.
- From chunk 7 on, at the request of the product owner, chunks ran only their own tests. The full unit tier ran
  after the last chunk and again after the review fixes.
- The review ran in `command` mode, because the agents of the `pr-review-toolkit` plugin are not available in this
  harness. High findings were fixed; low findings are deferred.

## 7. Suggested next steps

1. Answer the two blocked items of the log: the cut-over of step 32, and the interface of the four uses of the
   Infrahub module.
2. Confirm or change the advisor decisions written under the Decide tasks.
3. Run the quickstart in a development stack (T291), and check the compose, image and PostgreSQL tiers in CI.
4. Address the six deferred review findings.
