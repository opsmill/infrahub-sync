# Morning report, Phase 11 of spec 031 (2026-12-01)

Branch `031-registered-adapters` in the worktree `.claude/worktrees/adapter-contract`, based on
`feature/v3-develop`. Nothing was pushed, tagged or published, and no pull request was opened. The full record of
each step, with every advisor question and answer, is in [overnight-log.md](overnight-log.md).

Status at 12:30: every task of Phase 11 is done except T172, which is partial (steps that need GitHub, a
database of the earlier release, or the decision under "Blocked"). The final review ran and its four important
findings are fixed. The checks of a pull request (T173) pass on `4925c4c57`. The record of the run, with the
evidence table and the review findings, is in [opsmill-implement-report.md](opsmill-implement-report.md),
section "Phase 11 run".

Update after the product owner's answers of 2026-12-01: option B of "Blocked" item 1 is implemented as T181
(commits `d362ab92a`, `022e1eecb`, `902573173`). The constitution 2.2.0, record 0064 and the workflow changes
were reviewed by the product owner with no change asked. The PyPI token change is acknowledged and stays with
the product owner. The seven quickstart volumes were removed.

## 1. Done

- Phase 11 tasks T130 to T171, T173, T174 and T176 to T180 are done and ticked in [tasks.md](tasks.md). T175 was
  merged into T174 before the work started. T172 is partial (see "Not done"). Base commit `178dcabc4`; 105
  commits since, none with a `Claude-Session` trailer.
- Checks on `4925c4c57`: format made no change, lint passed (Pylint 10.0), `ruff check .` passed, the CLI help
  commands exit 0, the unit tier gave 14,718 passed and 2 failed (the two redaction tests that also fail on the
  base commit on this computer), the Python 3.10 checks passed, the docs site builds, and the PostgreSQL tier
  gave 669 passed.
- Final review (`/code-review`, effort high): four important findings fixed, each first reproduced by a failing
  test. On PostgreSQL, `adapters list` and `adapters show` answered 503 (found by the quickstart run); the
  OpsMill clone address with `.git` did not count as the OpsMill repository; a bad worker setting showed as "no
  worker took the build job"; the source reader read the root files before the size limits. Six minor findings
  are recorded and not fixed.
- Quickstart (T172): scenarios 3 to 6 and 8 ran in a stack of their own; results in
  [quickstart-results.md](quickstart-results.md), section "Phase 11, 2026-12-01".
- What the work delivers, by chunk (commits in the log):
  - one active version per adapter, history, kept files and `adapters activate` (chunks 1 to 4);
  - the build of an adapter on a worker from a source archive, with the source rules, the `uv.lock` reading, a
    download step with wheels only, and a build process with no network and no credential (chunks 5 to 8);
  - the package index setting with additional indexes, adapter sources with an encrypted token, and the
    release of the access values of a build to its worker, under constitution 2.2.0 and record 0064 (chunk 9);
  - the install from an adapter source at a tag or a commit, with a check job (chunk 10);
  - a local package index in the development stack, `invoke adapters.publish-local`, and the presets `preview`
    and `demo` that use it (chunk 11);
  - `genericrestapi` back in the Sync package, one build code for the worker, `adapters build`, the image stage
    and CI, and no more `local-projects` (chunk 12);
  - adapter projects on Python 3.11 to 3.13, adapter locks that hold the provided library versions, a bare
    `pytest` that runs the offline tests only, and the approval labels of `AGENTS.md` (chunk 13);
  - the release workflow of one adapter (tag `adapters/<name>/<version>`, PyPI package, GitHub release with
    the prebuilt files) and the adapter section of each Sync release (chunk 14);
  - the guide for adapter authors, the page on managing adapters, the deployment pages, the HTTP API reference,
    and records 0062, 0063 and research R25 brought up to date (chunk 15);
  - after the product owner's decision of 2026-12-01 (T181, chunk 17): `adapters install --file FILE
    --allow-reserved-name` installs a prebuilt file under the name of an adapter of the image, so a site with no
    network can install a maintained adapter release. The Sync API checks the option, the history entry and the
    event record `reserved_name_override`, and the CLI warns. `infrahub` and `genericrestapi` stay refused.
- Each chunk was checked by me after the agent reported: clean worktree, commits with the one `Co-Authored-By`
  trailer, tasks ticked, disposable containers removed. The full unit tier ran after every chunk from chunk 4 on.
  The last run (after chunk 14) gave 14,671 passed and 3 failed: the two redaction tests that also fail on the
  base commit on this computer, and the known unstable benchmark test, which passed when run again.

## 2. Blocked

Nothing is blocked. Item 1 was decided by the product owner on 2026-12-01 (option B) and is implemented by T181.

1. Decided: a site with no network cannot install a new version of a maintained adapter. FR-020 refuses a prebuilt file
   under a reserved name, and every maintained adapter's name is reserved; FR-047 and decision C say a site with
   no network installs the prebuilt file attached to an adapter release. The code follows FR-020. Recommended
   answer: B, accept a prebuilt file under a reserved name only with an explicit option of `adapters install
   --file`, recorded in the history and the event. The options A, B and C are in the log, section "Blocked".

## 3. Advisor decisions

Seven questions went to the advisor; each is in the log with the options, the answer and what I did.

1. A build job that no worker takes ends `adapter-build-not-taken` after three times the build timeout; a
   building job has a deadline; columns added to `adapter_build_jobs`; T174 moved after T147.
2. The user names of the package index setting are encrypted with the passwords and never shown (FR-072a);
   contracts, data model, constitution text and record 0064 changed to match.
3. `--username` of the package index commands stays a command-line value, as in `credentials create`.
4. The test of retired V2 options allows `adapters install --source ... --directory` only; a release tag is any
   tag of the OpsMill repository.
5. A Sync release attaches the list of adapters of each of its two images; the contract changed to "one list for
   each processor type".
6. The test of pinned candidate versions allows the exact range `>=3.0.0a1,<4` that every adapter project
   stated before the night, and only while the projects state it.
7. Fix the four important review findings; the OpsMill address with `.git`, a trailing `/` or another letter
   case counts as the OpsMill repository, as the contract showed before the night (this reverses the exact
   address of decision 4).

## 4. Not done

- T172 steps not run: the install of a maintained adapter at an OpsMill tag (4.8, 4.9, 5.4) needs the branch
  and a tag on GitHub; 6.5 needs a database of the earlier release; 6.8 the release Compose file; 8.1 and 8.3
  GitHub runs of the release workflows; 5.3 is partial; 8.2 is covered by the tests of T181 but was not run
  again in a live stack. SC-001 is not shown.
- The six minor review findings (listed in the log under "Risks").
- The seven volumes of the quickstart stack (`t172-quickstart_*`) were removed on 2026-12-01 after the product
  owner's "ok"; nothing is left to clean up.
- No documentation page shows the list of adapters of each image, although the contract says one does.
- Pages not checked by chunk 15 still say "registered version" for adapters (`contributing.mdx`, `readme.mdx`,
  `configuration-package.mdx`, `creating-a-sync-project.mdx`, `v2-to-v3.mdx`).
- Open items from before the night, unchanged: the Helm question of T099, the PyPI setup of each
  `infrahub-sync-<name>` package (an administrator of PyPI), T113 as a separate pull request, the owner of the
  Dependabot secret, the stale `types.generated.ts`.

## 5. Risks

The full list is in the log, section "Risks to check in the morning". The ones that need a decision or a read
first:

- The amended constitution (principles VI and III, version 2.2.0) and record 0064: reviewed by the product
  owner on 2026-12-01, no change asked.
- No workflow changed by chunks 13 and 14 has run on GitHub: the adapter release workflow, the changes to
  `workflow-publish.yml`, `trigger-push-stable.yml`, `update-infrahub-sdk.yml`, `release-publish.yml`,
  `ci-docker-image.yml` and the job `adapters` of `workflow-tests.yml`. The product owner read them on
  2026-12-01; the first run on GitHub is still the first test.
- PyPI: the adapter packages use the secret `PYPI_TOKEN`, which must be able to upload each
  `infrahub-sync-<name>` project. Acknowledged on 2026-12-01; the token change is still to be made.
- T181: a development database of an earlier build of this branch is refused at start (new column). When an
  image later carries the same version as a file installed with the option but with another checksum, starts
  keep the installed file active. When the installed file is identical to the image's, `adapters show` names
  the source "from the Sync image", although the history records the override.
- The build process refuses network sockets itself; the operating system does not block its network. Checked
  on macOS only, not in the Linux image. The adapter source reader ran on git 2.55 and 2.50, not on the image's
  git 2.39. The `ipfabricsync` plan on x86_64 has never run.
- A development database created by an earlier build of this branch, or by another branch, is refused at
  start; a development stack of this branch needs empty volumes.
- Since chunk 13, a local `pytest` without `-m` deselects the real PostgreSQL cases; CI selects them. A query
  of this branch passed every unit test and failed on PostgreSQL; run `invoke tests.tests-product-store-postgresql`
  before relying on a PostgreSQL result.
- Three tests got an allowance overnight: the test of retired V2 options (`--directory`), the test of the schema
  attribute (`genericrestapi`), and the test of pinned candidates (the adapter range).
- Choices that the contract leaves open and that the agents made: `adapters build` has a fixed limit of 600
  seconds and accepts only `https://` indexes; a lock with no `requires-dist` counts as no dependencies; a
  branch is never read as a reference; the adapter source reader takes the root files and the package that
  `entry` names, not the whole directory.
