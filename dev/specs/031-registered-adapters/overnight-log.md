# Overnight log, Phase 11 of spec 031 (2026-11-30 to 2026-12-01)

The product owner runs this work unattended overnight. Questions that are not critical blockers go to the
advisor; each is recorded here with its answer and what was done next. Critical blockers are listed under
"Blocked" and stop only the item they concern.

Base commit of Phase 11: `178dcabc4`. Chunk ledger: the section "Chunks" below.

## Advisor decisions

1. 2026-12-01, after chunk 6. Question: chunk 6 left four gaps for the build job (a `waiting` job that no
   worker takes; a `building` job when the work pool gives no worker detail; no column for the install refusal
   of a `built` job or for the library name; wheels accepted up to glibc 2.36 instead of `manylinux_2_28`).
   Options: ask the product owner, or decide inside the spec. Recommended: decide, following the confirmed
   default for a lost worker (the job ends as failed, no takeover). Answer of the advisor:
   - a `waiting` job that no worker takes ends as `failed` with its own cause code after a limit derived from
     the existing build timeout setting; no new setting and no cancel endpoint;
   - a `building` job gets a deadline backstop (time taken plus build timeout plus grace) that does not depend
     on the work pool's worker detail, with a test for the case with no detail;
   - the missing columns are added to `adapter_build_jobs` (created on this branch), with `data-model.md` and
     the contract in the same commit;
   - glibc: check what `contracts/adapter-file.md` says before T153 builds on it, and confirm the `uv`
     subcommand and `--python-platform` values of the pinned `uv` 0.9.7.
   Also: the chunk order was wrong. T174 (with T175) builds every maintained project, and `webex` and
   `peeringmanager` pass the source rules only after T147. Chunk 8 becomes T156 and T157; T147, T148 and T174
   move to one later chunk, after chunk 9 (T158) and before T166 and T164.
   What I did: checked the contract (it states `glibc_version` 2.36, the image's value, so the code and the
   contract agree; no change); checked T174's text (it builds every maintained project); added the line
   "T174 also after T147" to the order of `tasks.md`; re-cut the chunks; gave the four decisions to chunk 7.
2. 2026-12-01, after chunk 9. Question: chunk 9 stored and showed the user names of the package index
   setting in plain, following the contracts and `data-model.md`, while FR-072a and the product owner's
   answer (default B: "a user name and password, encrypted like stored credentials") say they are encrypted
   and never shown. The constitution amendment of chunk 9 also said only "the token and each password".
   Options: keep the contracts, or follow FR-072a. Recommended: follow FR-072a. Answer of the advisor: follow
   FR-072a (hiding a value is cheap to undo later; showing a value that principle VI calls secret is the leak
   the amendment prevents). Store user names inside the encrypted fields; responses and the CLI say only
   whether access values are set; fix the contracts, `data-model.md`, the constitution text and record 0064;
   keep user names in the redaction list. Also check that an address with credentials in it
   (`https://user:pass@host/`) is refused, and that a marker test covers the new values in responses,
   events, build job records and the worker log. What I did: confirmed FR-072a and the constitution diff
   read as described; sent the fix and the two checks to the agent of chunk 9.
3. 2026-12-01, after the follow-up of chunk 9. Question: the agent of chunk 9 noted that `--username` of
   `adapters package-index set` and `add-index` takes the user name as a command-line value, although the user
   name now counts as secret. Options: keep it, or read it from a prompt or standard input. Recommended: keep
   it. Answer of the advisor: keep it tonight, with no code change and without interrupting chunk 10. The
   product owner's wording is "encrypted like stored credentials", and `credentials create` takes `--username`
   as a command-line value; the secrecy rule covers what Sync stores, returns, prints and logs. Two read-only
   checks decide it. What I did: ran both checks. (1) In `b95a9f0a4`, `infrahub_sync/cli_credentials.py` takes
   `--username` as an option ("A username is not a secret, so it is an option value"). (2) The CLI does not
   print the user name back: `_echo_setting` prints no user name and no password, error lines hold no value,
   and `tests/test_stored_credential_marker.py` runs `adapters package-index add-index --username <marker>` and
   `package-index show` (text and `--json`) and finds no marker. Nothing to fix; a risk line is added below.
4. 2026-12-01, after chunk 10. Question: (1) chunk 10 added an allowance for `adapters install --source ...
   --directory PATH` to the test that refuses retired V2 options (`tests/cli/test_parity_and_closure.py`); is
   that editing a check to make it pass? (2) The specification does not define "release tag"; chunk 10 accepts
   any tag of the OpsMill repository. Options: keep both, or rename the option and narrow the tag rule.
   Recommended: keep both. Answer of the advisor: keep both; both can be undone. The allowance extends the
   test as the allowances for `configs list --name` and `events --run-id` do, but its second part removed the
   whole `adapters install` section of the CLI reference, which is wider than those: narrow it to the
   `--directory` option and prove that another retired option in that section is still refused. Only someone
   with write access to the repository can create a tag, so "any tag" keeps the property the rule needs; the
   tag format belongs to the release workflow and goes to chunk 14 (T164; first written here as chunk 13,
   corrected after chunk 13). Also check that the reader asks the
   repository whether the reference is a tag and records the commit that an annotated tag points to, run the
   PostgreSQL cases, and run the full unit tier. What I did: confirmed that `contracts/cli.md` named
   `--directory` before chunk 10 (line 60 at `ee81ec43b`), so the option name is the contract's; confirmed that
   `infrahub-sync.git` appears in `docs/` only in `git clone` lines, not as an adapter source address; sent the
   narrowing, the tag check and the PostgreSQL run to the agent of chunk 10 (done in `f2e2a4071`).
5. 2026-12-01, after chunk 14. Question: (1) `contracts/adapter-file.md` says the list `image_adapters.json` is
   attached to each Sync release; a release has two images (linux/amd64 and linux/arm64), and an adapter with
   compiled libraries has another version on each. Chunk 14 attaches the list of each image. Options: one
   merged list (a new format), or the two lists unchanged with a contract change. (2) Should the reserved-name
   rule accept only tags `adapters/<name>/<version>`, the format that the release workflow of chunk 14 makes?
   Recommended: two lists; keep the rule. Answer of the advisor: accept the two lists and change the contract to
   "one list for each processor type" (the contract defines the file of one image; a merged file would be a new
   format). Before editing, look for other statements of one list, check that the release notes show both
   versions when they differ, and check what happens to a Sync release when `PYPI_TOKEN` cannot upload an
   adapter package. Also check who wrote "any tag" in the contract. What I did: no other statement of one
   attached list exists (`RELEASING.md` already names the two files); `adapter_notes` in `tasks/release.py`
   prints each version with its processor type when they differ; in `workflow-publish.yml` the job
   `publish_adapter_packages` depends on `publish_to_pypi` only, and nothing depends on it, so a refused upload
   fails that job after the `infrahub-sync` package is published and leaves the image jobs running; a second run
   uploads only what PyPI does not hold. The sentence "which is any tag of it" was written by chunk 10
   (`9ba28dbb7`), overnight, so it is not independent support; the reason that stands alone is that an adapter
   version published only by a Sync release exists only at that Sync tag, so the rule stays. Changed
   `contracts/adapter-file.md` and added two lines to the consistency note of `spec.md`. Open: which list the
   documentation renders (given to chunk 15).
6. 2026-12-01, during T173. Question: the full unit tier after chunk 15 failed
   `tests/test_no_pinned_candidate_version.py` on `authoring-adapters.mdx` and `sync-http-api.mdx`, which show
   `infrahub-sync>=3.0.0a1,<4`. Options: write the bound another way (`.dev0`) to pass the pattern, or allow the
   exact specifier. Recommended: allow it. Answer of the advisor: keep the range and allow only that exact
   specifier, if the adapter projects stated it before the night; reword the prose that names `3.0.0a6` and
   `3.0.0a1`; assert that the allowed specifier is what every adapter project states; a bare candidate, a
   pinned candidate and another range must still fail. What I did: `178dcabc4:adapters/netbox/pyproject.toml`
   already states `infrahub-sync>=3.0.0a1,<4`; reworded the guide; added the allowance, the equality test and
   six cases; the old page still fails on `3.0.0a6` with the allowance; 64 tests passed (`0db82e317`).
7. 2026-12-01, after the final review. Question: which findings of the review to fix now; finding 2 (the
   address `https://github.com/opsmill/infrahub-sync.git` never counts as the OpsMill repository) contradicts
   the exact address of chunk 10 (decision 4). Answer of the advisor: fix the three important findings, each
   first reproduced by a failing test ("not confirmed" otherwise), and record the six others without a fix. For
   finding 2, count the letter case of the scheme and host, one trailing `/` and one trailing `.git` as the same
   address, only where the reserved name is decided, if the contract before the night allowed it. The advisor
   also corrected its advice of decision 4: my search for `infrahub-sync.git` ran after chunk 10 had rewritten
   the examples. What I did: at `178dcabc4`, `contracts/http-api.md` showed
   `https://github.com/opsmill/infrahub-sync.git` (lines 29, 128 and 332) and `contracts/adapter-file.md` had no
   "exactly"; chunk 10 (`9ba28dbb7`) added it. So the fix restores the contract. The defect that T172 found
   (below) is fixed first, in the same set.

## Answers of the product owner, 2026-12-01

The product owner answered the five items of the morning status:

1. Blocked item 1: option B accepted. Implemented as T181 (chunk 17, below).
2. The amended constitution (version 2.2.0, principles VI and III) and record 0064: reviewed, no change asked.
3. The workflow changes of chunks 13 and 14: read, no change asked. They have still not run on GitHub.
4. PyPI: acknowledged. Giving `PYPI_TOKEN` the right to upload each `infrahub-sync-<name>` project stays with the
   product owner; nothing was done here.
5. The seven `t172-quickstart_*` volumes: I read "ok" as approval and removed them by exact name, after checking
   that no container used them. This cannot be undone.

## Blocked

Item 1 below was decided by the product owner on 2026-12-01 (option B) and is implemented by T181. It is kept
here as the record of the question.

1. A site with no network cannot install a new version of a maintained adapter. Found by chunk 15. Two
   decisions of the product owner conflict:
   - FR-020: "A source archive, a prebuilt file, or another adapter source under a reserved name MUST be
     refused", and the reserved names are those of the list of the image, so every maintained adapter;
   - FR-047 (and decision C, the assumption at the end of the specification, and line 451 "Decided by the
     product owner"): administrators "install the attached file at a site with no network".

   The code follows FR-020: `check_reserved_name` refuses a prebuilt file under a reserved name (test case
   `a-name-of-the-list-of-the-image`). So the prebuilt files that the release workflow of chunk 14 attaches to
   an adapter release can never be installed under their own name. The two readings give very different
   results (a site with no network gets fixes of maintained adapters, or it waits for the next image), so I
   treated this as a blocker and stopped this item only. Nothing was changed in the code or the specification.
   The user documentation (`managing-adapters.mdx`, `adding-an-adapter.md`) describes what the code does;
   `RELEASING.md` (sections "Releasing one maintained adapter" and "Installing a released adapter version")
   still says a site with no network installs the attached file. Options:
   - A. FR-020 wins: a site with no network keeps the version of its image until the next image; remove "install
     the attached file at a site with no network" from FR-047, decision C and `RELEASING.md`; the release
     workflow can still attach the files (for a site that builds its own image) or stop attaching them.
   - B. FR-047 wins with a guard: accept a prebuilt file under a reserved name only when the administrator gives
     an explicit option (for example `adapters install --file FILE --reserved-name`), record "prebuilt file
     under a reserved name" in the history entry and the event, and warn. The name stays protected against an
     install by mistake; an administrator who chooses it takes the file's origin on trust, as for any prebuilt
     file.
   - C. Accept a prebuilt file under a reserved name only when its SHA-256 is in a list that OpsMill publishes
     with each adapter release. A site with no network must carry that list by hand, so it adds a step without
     adding proof.

   Recommended answer: B. It keeps the protection of FR-020 against an install by mistake, gives sites with no
   network the fixes that FR-047 promises, and is a small change (one option, one history field, one test
   set) once decided.

## Chunks

- Analysis (read-only) before chunk 1: no critical finding, two high, five medium, two low (one withdrawn).
  Fixed in `21e3a2250`. Rule added by the specification agent: when the main index does not hold a file that
  `uv.lock` names, the download step tries each additional index in order.
- Chunk 1, T130 to T133: done. Commits `44af5afea` to `3de2e01f3`.
- Chunk 2, T134 to T137: done. Commits `850ee7746` to `ebfe7b4ca`.
- Chunk 3, T138 to T140: done. Commits `e8b3d8ea2` to `f34d17a42`.
- Chunk 4, T141 to T145: done. Commits `5e0948917` to `ae1bf11eb`.
- Checkpoint after chunk 4: full unit tier, 14,023 passed, 2 failed (the two known redaction tests, which also
  fail on the base commit on this machine).
- Chunk 5, T149 and T176: done. Commits `83ca9f02d`, `950d9306f`. T158 and T146 (constitution) moved to
  chunk 9, with T160, as T158 requires. Points to check: the image now carries `git` (with perl, libcurl and
  other Debian packages that the registry scan will see) and `uv`; the test that asserted no installer in the
  image is replaced; `adapters build` also refuses compiled adapter code.
- Chunk 6, T150 to T152: done. Commits `56cb252de` to `34c58a146`. 195 tests passed, real PostgreSQL
  included. The agent worked directly, without the `speckit-implement` skill. Until T147 and T174, the source
  rules refuse `ipfabricsync` (`installer-arguments`), `webex` and `peeringmanager` (local path).
- Chunk order after the advisor's answer: 7 = T153 to T155; 8 = T156, T157; 9 = T158, T146, T159 to T161;
  10 = T162, T163; 11 = T177 to T180; 12 = T147, T148, T174 (T175 merged); 13 = T166 to T168;
  14 = T164, T165; 15 = T169 to T171; 16 = T172, T173.
- Chunk 7, T153 to T155: done. Commits `06e06c275` to `e16b96607`. 279 tests passed with `uv` 0.9.7 and
  real PostgreSQL. `uv` 0.9.7 has no `uv pip download`: the download step runs `uv pip install --target` with
  one named index per run, its access values in `UV_INDEX_BUILD_USERNAME`/`PASSWORD` of that step only, and
  the platform `<machine>-manylinux_2_36`. The build process refuses socket creation (checked on macOS only).
  New columns on `adapter_build_jobs`; a database made since chunk 6 is refused at start. A waiting job ends
  `adapter-build-not-taken` after three times `INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS`. The install step had no
  deadline: given to chunk 8 to fix.
- Chunk 8, T156 and T157: done. Commits `d31780319` to `ce25e4db4`. 117 tests passed, real PostgreSQL
  included. The install step now renews the job's deadline. When the orchestrator does not confirm the flow
  run, the answer is `503 orchestration-unavailable` and the job ends `adapter-build-not-taken`. The check
  "source builds disabled" answers "enabled" until T159 stores the package index setting. The Sync API refuses
  to start when the build timeout or the source size setting holds a bad value.
- Checkpoint after chunk 8 (HEAD `ce25e4db4`): full unit tier, 14,363 passed, 6 failed: the two known
  redaction tests and four guard tests that list routes, response models or worker parameters and did not
  yet name the build job surface (`AdapterBuildResource.requested_by`, the worker parameter `build_job_id`,
  the reading route of build jobs). Sent back to the agent of chunk 8 to extend each guard with a real case.
  Fixed in `6807c71a4`: each guard now has a real case for the new item; 4 passed, and 700 tests of chunk 8 and
  the guard modules passed.
- Chunk 9, T158, T146, T159 to T161: done. Commits `97451b6a9` to `5d40ff5f4`. 415 tests passed, real
  PostgreSQL included; full unit tier 14,478 passed, 2 failed (the known redaction tests). Constitution
  2.2.0 and record 0064. Follow-up for advisor decision 2 done in `b95a9f0a4`: the user name and the password
  of each index are one encrypted value; answers and the CLI show only `access_values_set`; an address with
  user information (`user:pass@`, `:pass@`) is refused; the marker test plants a password, a user name and a
  source token, runs a build job through the worker route, and finds no marker in answers, events, the job
  record, the store dump or the logs. 1,747 tests passed on SQLite and PostgreSQL 16.
- Checkpoint after the follow-up of chunk 9 (HEAD `b95a9f0a4`): full unit tier, 14,484 passed, 2 failed (the
  two known redaction tests).
- Chunk 10, T162 and T163: done. Commits `4da4eab7e`, `9ba28dbb7`, `30b4817ca`, and the follow-up of advisor
  decision 4 in `f2e2a4071`. The reader asks the repository whether the reference is a tag
  (`git ls-remote --exit-code`) and records the commit that the tag points to; the token reaches `git` as a
  header in its environment, never on a command line, in an address or in a file. The job is created under
  the lock of the adapter source. A check job validates the configurations and stores no version, no file and
  no history entry. 786 tests passed with PostgreSQL 16 (no skip); the container is removed.
- Checkpoint after chunk 10 (HEAD `f2e2a4071`): full unit tier, 14,577 passed, 2 failed (the two known
  redaction tests).
- Chunk 11, T177 to T180: done. Commits `df61f4fbf` to `89d6b9771`. The `package-index` service uses
  `nginx:1.30.8-alpine` pinned by digest, with a read-only mount, and answers only under `/simple/` and
  `/files/`. `invoke adapters.publish-local` builds all 10 maintained projects (none skipped) and a second run
  writes the same bytes. Checked live by the agent under the Compose project `t177-package-index`, which is
  removed: `uv lock` against `https://localhost:8443/simple/` with `SSL_CERT_FILE` succeeds. Not run live:
  `dev.demo` and a worker download from the index. 36 and 324 tests passed (`tests/dev_stack`).
- Checkpoint after chunk 11 (HEAD `89d6b9771`): full unit tier, 14,610 passed, 2 failed (the two known
  redaction tests).
- Chunk 12, T147, T148 and T174: done. Commits `c2cfaaf9b`, `51ef31bef`, `baa0d33c8`. `genericrestapi` is in
  the Sync package with its declaration; `webex` and `peeringmanager` import it from there and were relocked.
  `infrahub_sync/adapter_files/build.py` is the one build code, used by the build job of the worker,
  `adapters build` (new `--index` and `--additional-index`), the image stage, `invoke adapters.build-all` and
  the CI job `adapters`; the last four pass the isolation index of `urllib3-future`. The old path (`uv export`,
  `uv build`, the build backend, the load check, `installer-arguments`, `local-projects`) is removed. The agent
  built the arm64 image and the amd64 stage (images removed); `uv` 0.12.9 and the image's `uv` 0.9.7 gave the
  same SHA-256 for all nine arm64 files. Parity tests with network: 72 passed, 2 skipped (the `ipfabricsync`
  plan on macOS); the arm64 `ipfabricsync` plan passed in a Linux container.
- Checkpoint after chunk 12 (HEAD `baa0d33c8`): full unit tier, 14,557 passed, 3 failed: the two known
  redaction tests and `tests/test_potenda_plan_artifact.py::test_only_the_infrahub_adapter_exposes_a_schema_attribute`,
  which now saw `genericrestapi` in the Sync package. Sent back to the agent: fix the cause, or extend the test
  only if the attribute provably cannot reach what it protects. The plan reads `schema` only from the
  destination adapter, `genericrestapi` is a source only and exposes no `schema`; the test now counts it as the
  source adapter of the Sync package without a schema, with a new test of that fact (`139dfed34`). Full unit
  tier at `139dfed34`: 14,559 passed, 2 failed (the two known redaction tests).
- Chunk 13, T166 to T168: done. Commits `2c38f9d8e` to `98509028f`. The 9 adapter projects declare Python
  `>=3.11,<3.14`; `invoke adapters.lock` holds each of the 120 provided libraries at the provided version and
  all 9 locks were made again (0 versions differ, `uv lock --check` passes, parity tests offline 68 and network
  72 passed). A bare `pytest` now selects 14,600 tests, the same set as the unit tier; each run that passes its
  own `-m` selects the same number as before. The smoke tests skip when another Compose project publishes the
  API port. `AGENTS.md` labels the new `adapters` commands. The Python 3.10 environment passes the parity and
  adapter tests (447 passed, 18 skipped). 448 tests of the chunk passed.
- Checkpoint after chunk 13 (HEAD `98509028f`): full unit tier, 14,598 passed, 2 failed (the two known
  redaction tests).
- Chunk 14, T164 and T165: done. Commits `1faee047a`, `4e934d2ee`, `bab0c6518`, and the follow-up of advisor
  decision 5 in `a4dbe291f`. `trigger-adapter-release.yml` is dispatched on `main` with an adapter and a
  version: it checks them, builds the linux_x86_64 and linux_aarch64 files with `adapters build` and the
  isolation index, publishes `infrahub-sync-<name>` through `workflow-publish.yml`, and creates the tag
  `adapters/<name>/<version>` and a GitHub release with the files. A Sync release also publishes each adapter
  package that PyPI does not hold, adds a section "Maintained adapters" to its notes (versions of the images
  and released versions it no longer runs), and attaches `provided_libraries.json` and the list of each image.
  435 and 314 tests passed; the task tests also on Python 3.10.
- Checkpoint after chunk 14 (HEAD `a4dbe291f`): full unit tier, 14,671 passed, 3 failed: the two known
  redaction tests and the known unstable benchmark test, which passed when run again.
- Chunk 15, T169 to T171: done. Commits `f69179397` to `c006bf24b`: the guide for adapter authors
  (`docs/docs/adapters/authoring-adapters.mdx`), `managing-adapters.mdx` written again from the CLI help, the
  addresses a build reaches on the Compose and Kubernetes pages, `git` and `uv` on the image page, and sections
  "How the decision is carried out" in records 0062 and 0063 and in research R25. I found that the eight
  pages of adapters, `ipfabric.mdx`, two tutorials and the HTTP API reference still taught `adapters register`
  and `POST /adapters`, which T137 removed, and that no test refused them. Sent back to the agent: fixed in
  `fb98d8887` (the reference now lists the 17 adapter routes of the code), and the test of removed commands now
  also refuses `adapters register`, `adapters move` and `configs move-adapter` (`79f3870f2`; 4 tests failed on
  the old pages). The docs site builds with no broken link; `rumdl` and Vale report nothing on the changed
  lines; 74 closure tests passed. The agent found the conflict listed under "Blocked".
- T173, first run (HEAD `bfa52f9f9`): format made no change, lint passed (Pylint 10.0), `ruff check .` passed.
  Unit tier: 14,683 passed, 4 failed: the two known redaction tests and the test of pinned candidates on two
  pages of chunk 15 (advisor decision 6, fixed in `0db82e317`). `invoke tests.check-310`: 10,114 passed, 6
  failed: the same two pages and four tests of chunk 14 whose step reads `tomllib`, absent on Python 3.10;
  fixed by the agent of chunk 14 in `5c3c42bca` (the test writes a one-line `tomllib.py` that re-exports
  `tomli` on Python 3.10; no assertion changed; 4 passed on 3.10.21 and 3.13). The 3.10 type check reports one
  unused suppression at `tests/test_unit_tier.py:92`, a warning; the command exits 0. T173 stays open until the
  checks run again on the final HEAD.
- Final review, `/code-review` at effort high over `178dcabc4..5c3c42bca` (review mode: command). Three
  important findings: (1) `service/flow.py`: a bad setting of the worker or an unreadable
  `image_adapters.json` ends the flow run before it takes the job, so the job ends `adapter-build-not-taken`
  and hides the cause; (2) `adapter_build_flow.py`: an adapter source with
  `https://github.com/opsmill/infrahub-sync.git`, a trailing `/` or another letter case never counts as the
  OpsMill repository, so a maintained adapter cannot be installed from the clone address; (3)
  `adapter_files/git_source.py`: the three root files are read into memory before the size limits. Six minor
  findings, recorded and not fixed (see "Risks").
- T172 (commits `8bbd4a6ea`, `0cb7dd485`): scenarios 3 to 6 and 8 in the stack `t172-quickstart` (profiles
  `sync` and `infrahub`, own image, ports on 127.0.0.1, an override in my scratch directory that adds an
  `egress` network and a helper service with Git over HTTPS and a test package index). Results in
  `quickstart-results.md`, section "Phase 11, 2026-12-01". Passed: 3.1 to 3.3, 3.5, 3.6, 3.8, 4.1 to 4.4, 4.6,
  4.7, 4.10, 4.8 (directory and fork refused), 5.1, 5.2, 6.1 to 6.3, 6.6, 6.7, 6.9, 6.10. Passed with a
  substitute: 3.7 (network disconnected), 4.5 (local Git server; the token was found in none of 21 places, the
  bucket not searched), 6.4 (derived image). Partial: 5.3. Failed: 3.4, because `adapters show` answers 503.
  Not run: 4.8 (OpsMill tag), 4.9, 5.4 (no OpsMill tag holds `adapters/`), 6.5, 6.8, 8.1, 8.3 (database of the
  earlier release, release Compose file, GitHub). 8.2 refused with `adapter-name-reserved`, as expected under
  "Blocked" item 1. SC-001 is not shown. T172 stays unticked.
- Defect found by T172: on PostgreSQL, `adapters list` and `adapters show` answer 503. `read_adapter_names`
  (`product_store/adapter_installs.py`) uses `SELECT DISTINCT ... ORDER BY adapter_name COLLATE "C"`, which
  PostgreSQL refuses (`InvalidColumnReference`) and SQLite accepts; no test runs that query on PostgreSQL. Last
  changed by `7be3be92a` (chunk 3). It goes first in the set of review fixes, with a PostgreSQL test; steps 3.4
  and 6.4 run again after the fix. The agent stopped the stack (`down` without `-v`) and removed its images;
  seven volumes `t172-quickstart_*` are left for the product owner to remove.
- Review fixes, by the agent of chunk 10, each first reproduced by a failing test: the 503 on PostgreSQL
  (`beeea089d`, `GROUP BY` with the same order; a new store test pages through the names on the three
  profiles); the OpsMill address (`00e4f6df1`: the letter case of scheme and host, one trailing `/` and one
  trailing `.git` count as the OpsMill repository; a fork, a longer name, `.github`, another host, an extra
  path segment, a query, `http`, another path case, a port, a user, `.git.git`, `//` and a fragment stay
  refused; chunk 10's `.git` case now passes); a bad worker setting (`35d27a427`: the job ends `failed` with
  the new cause `adapter-build-worker-settings-invalid`, and the log names the variable, never its value); the
  root files (`d9362eedc`: sizes from `git ls-tree` are checked before any content is read). 387 tests passed
  with real PostgreSQL. The agent also found that since chunk 13 a local `pytest` without `-m` deselects the
  real PostgreSQL cases (marker `integration`), so its chunk 10 claim of "0 skips" counted the emulated
  profile; CI selects them with `pytest -m integration`. I ran `invoke tests.tests-product-store-postgresql`
  on a disposable PostgreSQL: 669 passed.
- T172 re-run on `d9362eedc` (`4925c4c57`): 3.4 (`adapters show sample`) and 6.4 (`adapters list` on a derived
  image) passed, on the state at the end of the run. Stack down without `-v`, images removed.
- T173 on HEAD `4925c4c57`: format made no change; lint passed (Pylint 10.0); `ruff check .` passed; the
  three `--help` commands exit 0; unit tier 14,718 passed, 2 failed (the two known redaction tests);
  `invoke tests.check-310` exit 0 (10,130 and 9,741 passed; one type-check warning); `docs.docusaurus` exit 0.
  T173 ticked. The record of this run is in `opsmill-implement-report.md`, section "Phase 11 run".
- Chunk 17, T181 (option B of "Blocked" item 1, decided by the product owner on 2026-12-01): done. Commits
  `d362ab92a` (code and tests), `022e1eecb` and `902573173` (specification, contracts, records and documentation).
  - The CLI option is `adapters install --file FILE --allow-reserved-name`. The Sync API takes the query
    parameter `allow_reserved_name` on `POST /api/adapters/install/file` and checks it itself.
  - The history column `reserved_name_override` is on `adapter_history`, a table created on this branch. The
    event, the history and `adapters show` carry it, and the CLI warns when the override applied.
  - `infrahub` and `genericrestapi` stay refused with the option. A source archive, a directory and an adapter
    source other than the OpsMill repository at a tag stay refused with the option.
  - With a name that is not reserved, the option is accepted and changes nothing. With a directory or
    `--source`, the CLI refuses it with a usage error.
  - The request fingerprint of the install includes the option only when it is true. A retry of the same key
    with another value of the option answers 409.
  - An activation copies the override with the rest of the source.
  - The specification has a new clarification session of 2026-12-01; FR-015, FR-020, FR-047, SC-016 and US5
    agree with it. `RELEASING.md`, the guides, ADR 0062, `plan.md`, quickstart step 8.2 and the generated
    references were updated.
  - The agent reported 513 passed on the seven touched test files, with the new cases passing on PostgreSQL.
  - My checks after the chunk: clean worktree, three commits with the one `Co-Authored-By` trailer, the line
    "Three callers use it" of `spec.md` unchanged. Unit tier: 14,748 passed, 2 failed (the same two redaction
    tests). PostgreSQL tier on a disposable PostgreSQL 16 container, removed after the run: 670 passed.

## Risks to check in the morning

- The limit after which a `waiting` build job ends, derived from the build timeout setting (advisor
  decision 1).
- Wheels are accepted up to glibc 2.36, the value of the Sync image, as `contracts/adapter-file.md` states.
- The build process has no network by construction: it gets no address and no credential, and it refuses
  socket creation itself. The operating system does not block its network. This was checked on macOS only,
  not in the Linux image.
- Some new build tests skip when the `cryptography` library is not installed (commit `d218b7ed4`); check that
  CI installs it, so that they run there.
- A development database created on this branch before a schema change of chunks 1 to 7 is refused at
  start; a development stack of this branch needs an empty database.
- The amended constitution (principles VI and III, version 2.2.0) and record 0064 were written overnight from
  the clarification answers. The product owner reviewed them on 2026-12-01 and asked no change.
- The worker adds index user names to the redaction list, so a user name equal to an adapter name or version
  would be hidden in the install's history entry and event.
- A development database made by an earlier build of this branch that still has the plain user name column
  of the package index setting is refused at start (commit `b95a9f0a4`).
- The user name of a package index is entered as a command-line value, like `credentials create`, so it can
  stay in the operator's shell history (advisor decision 3). Recommended answer: keep it, or add a prompt or
  standard input option to both commands together in a later change.
- The test that refuses retired V2 options allows `--directory` for `adapters install` only, because the
  contract names it (advisor decision 4).
- Any tag of the OpsMill repository counts as a release tag; the specification does not define the format.
  Chunk 14 (T164, the release workflow) decides whether to narrow it.
- Reversed by advisor decision 7 and commit `00e4f6df1`: the letter case of the scheme and the host, one
  trailing `/` and one trailing `.git` of `https://github.com/opsmill/infrahub-sync` count as the OpsMill
  repository.
- The reader of an adapter source ran on git 2.55 and Apple git 2.50, not on the git 2.39 of the image.
- The reader takes only the root files and the package that `entry` names, as the source archive does, while
  T162 says "the tree of the commit below the directory". `adapters/netbox` also holds `tests/` and
  `changelog/`, which the source rules would refuse.
- A branch is never read: a reference of 40 hexadecimal characters is a commit, any other reference must be a
  tag, and a tag that contains `@` is refused.
- Development stack (chunk 11): once `development/package-index/ca-certificates/` exists, every `dev` Compose
  command, for every preset, sets `INFRAHUB_SYNC_CA_CERTIFICATES` to it, unless the shell or
  `development/.env` already sets the variable. `development/package-index/ca.pem` holds the public roots of
  `certifi` plus the development certificate authority, because `uv` with `SSL_CERT_FILE` trusts only that
  file and a lock also reads PyPI. The `nginx` container is not read-only (Compose refuses inline
  configuration on a read-only service); its mount is.
- `dev.demo` and a worker download from the local package index were not run live.
- Chunk 12 decided points that the contract leaves open: `adapters build` trusts `SSL_CERT_FILE`, accepts
  only `https://` indexes and has a fixed limit of 600 seconds; it does not refuse a project named `infrahub`
  or `genericrestapi` (every install refuses it). A `uv.lock` without `requires-dist` now matches an empty
  dependency list, which also applies to build jobs of the worker. The image stage builds files for the
  processor type of the image being built.
- Nine parity tests changed their expected requirement strings: the build writes each requirement as
  `pyproject.toml` states it.
- The `ipfabricsync` plan on x86_64 has not run anywhere; the first CI run will be the first.
- Three image tests on the OCI labels fail on a plain local `docker build` (no version and no commit given).
  The chunk changed neither those tests nor a label of the Dockerfile; not checked on an earlier commit.
- `test_workflow_contracts` failed for the agents of chunks 12 and 14 with "not a git repository"
  (`test_only_the_newest_stable_release_is_called_newest[no-tags]` and others). Cause found by chunk 14: the
  `bash` calls of the test inherited the standard input of the test runner; when it is a socket, `bash` reads
  `~/.bashrc` even with `-c`, and this computer's `~/.bashrc` puts another `git` first on `PATH`. Fixed in
  `a4dbe291f` (`stdin=subprocess.DEVNULL`, no assertion changed); 20 consecutive runs passed.
- Two tests "without path" fail when the repository is mounted at `/work` in a Linux container, because wheels
  of `cachebox`, `jh2` and `qh3` carry upstream SBOMs with `/home/runner/work/...`. The CI path does not
  contain those strings; not checked by a CI run.
- Nothing of chunks 1 to 12 was run on Python 3.10 (the direct Prefect profile); chunk 13 ran the parity and
  adapter tests there.
- Chunk 13 changed two release workflows, because the adapter locks now hold the provided versions:
  `trigger-push-stable.yml` runs `adapters.provided-libraries` before `adapters.lock`, and
  `update-infrahub-sdk.yml` gains a step `adapters.lock` and commits `adapters/*/uv.lock`. Read these before a
  release.
- Raising the adapter projects to Python 3.11 made `invoke format` rewrite four adapter files (`datetime.UTC`
  in `aci` and `webex`, `typing.Self` in `msgraphsync`, one ignore in a `nautobot` test), commit `f5375590e`.
- `invoke dev.smoke` now stops before it seeds when another Compose project publishes the API port. Two
  checkouts that both use the default project name `infrahub-sync-dev` cannot be told apart.
- No workflow changed by chunks 13 and 14 has run on GitHub. Nothing was pushed, tagged or published. The
  product owner read the changes on 2026-12-01 and asked no change.
- PyPI: the adapter packages are published with `uv publish` and the secret `PYPI_TOKEN`, as `infrahub-sync` is,
  not with trusted publishing. A PyPI administrator must create each `infrahub-sync-<name>` project and let that
  token upload to it; a token limited to `infrahub-sync` fails the job `publish_adapter_packages` (the Sync
  package and the image are still published). `RELEASING.md` states it. Acknowledged by the product owner on
  2026-12-01; the token change is still to be made.
- A Sync release can publish an adapter version to PyPI with no adapter tag; a later adapter release of that
  version then skips the upload, so the PyPI package was built by the Sync release.
- The release workflow of one adapter (`trigger-adapter-release.yml`) grants `contents: write` and
  `id-token: write` to its call of `workflow-publish.yml`, because GitHub refuses the call otherwise.
- The action that computes the next Sync version reads the newest GitHub release; after `adapters/netbox/1.5.0`
  it would propose Sync `1.5.1`. `trigger-push-stable.yml` now refuses that case and asks for the version.
- Commit `1faee047a` does not import alone; the function `library_causes` it needs arrives in `4e934d2ee`.
  Chunk 14 also moved the library check of `adapter_health.py` into `library_causes` without changing it.
- `tests/test_benchmark_runner.py::test_setup_interrupt_stops_sleeping_grandchild_and_records_reason[False]`
  failed once in the full run after chunk 14 and passed when run again (known as unstable before Phase 11).
- No documentation page shows the list of adapters of each image, although `contracts/adapter-file.md` says the
  list is rendered in the documentation; the release notes name the versions. No generator exists.
- The guide for adapter authors uses the Sync version range `>=3.0.0a1,<4`, because the install compares
  `3.0.0a6` as older than `3.0`; its example of extending a maintained adapter from PyPI was never built.
- Pages that chunk 15 did not check still say "registered version" for adapters: `contributing.mdx`,
  `readme.mdx`, `configuration-package.mdx`, `creating-a-sync-project.mdx` and `v2-to-v3.mdx` (for
  `configs convert`).
- Three tests got an allowance overnight; read them together: the test of retired V2 options (`--directory`
  of `adapters install`, chunk 10), the test of the schema attribute (`genericrestapi`, chunk 12), and the test
  of pinned candidates (the range of the adapter projects, decision 6).
- Minor findings of the final review, not fixed: an `AdapterFileError` of the build process is reported as
  `adapter-build-failed` without its code; a library with a top-level `bin/__init__.py` skips the clean-up of
  installer files for all libraries (two builds can differ); a failed `git fetch` of a commit is reported as
  `adapter-git-reference-not-found` even for a network or token failure; the docstring of
  `remove_adapter_version` and the CLI parsing of `adapter-version-in-use` are stale, and so is
  `frontend/src/api/types.generated.ts`; `# type: ignore` in `worker_download.py` and `# ty: ignore` in
  `worker_build.py` without a TODO; broad `except Exception` in `adapter_build_flow.py` and `loading.py`.
- The unit tier runs the product store on SQLite only, unless a PostgreSQL address is given; the defect of
  `read_adapter_names` shows that a query of this branch can pass every unit test and fail on PostgreSQL.
- The seven volumes of the T172 stack were removed on 2026-12-01, after the product owner's "ok".
- T181 adds `reserved_name_override` to the start-up check of the database, so a development database created
  by an earlier build of this branch is refused at start; it needs empty volumes.
- After T181: when an image later carries the same adapter version as a file installed with the option, but
  with another checksum, every start skips the image's file and the installed version stays active.
- After T181: when an administrator installs with the option a file identical to a version that the image
  already added, the history records the override, but `adapters show` names the source "from the Sync image".
- T181 added two inline Pylint suppressions: `too-many-lines` on `cli_adapters.py` and
  `too-many-positional-arguments` on the install route.
