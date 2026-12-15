# Outline: How Infrahub Sync works

Page: `docs/docs/introduction/how-it-works.mdx` (new file). Page type: concept page, single page.
Plan entry: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), plan.txt lines 549-604.
Repository state read: branch `docs/v3-adapter-pages` at `24b945dac`. Paths below are repository paths at that commit.

## Decision

- Kind of work: new feature docs. The page does not exist, and it replaces the "How it works" section of `docs/docs/readme.mdx` (lines 39-90).
- Scope asked for: the eight statements of the plan entry. Scope this outline proposes: the same eight, with three corrections found in the code (listed under "What the research changed"). Nothing else is added.
- Left out on purpose: commands, options and output (task pages and the CLI reference), resuming in detail (a recovery page), the services (Architecture), the mapping syntax (Mapping section).
- Pull request scope: not decided here. The brief for this outline run covers outlines only; one pull request for the whole documentation section is the default to confirm.

## What the research changed

1. The plan asks whether the worker reads the source system and Infrahub at the same time (plan open question 19). The code answers it: `Potenda.load_both_sides` reads both sides on two threads unless `concurrent_load` is false, and the default is true (`infrahub_sync/potenda/__init__.py:399-404`, `787-826`). No caller outside that module passes false (searched `infrahub_sync/`). The diagram can show two reads that run together. Source to confirm with a maintainer: see the questions below.
2. Plan statement 2 says each sync reads both systems "in full". This holds for the supported service: `plan` and `sync` extract in full, and incremental extraction is not reachable (`docs/docs/reference/incremental-extraction.mdx:16-26`, `35-41`). The page says "in full" and links the reference page. It does not mention the incremental setting.
3. Plan statement 5 says "a sync that stopped because a change failed cannot be resumed". The runs documentation separates two cases. A run that ends `apply-failed` (the failed operation is known not to have written) cannot be resumed. A run that ends `apply-interrupted` or `sync-interrupted` (outcome unknown, or the worker stopped) can be resumed after a passing `verify` (`docs/docs/plan-and-apply/running-a-sync.mdx:743-763`, `765-812`, `838-860`). The page states both cases.
4. Plan statement 3 says apply "does not read the source again". Confirmed (`dev/knowledge/sync-architecture.md:64-69`, `running-a-sync.mdx:482-483`). Apply does read the destination schema again and refuses a field that can no longer be written (`running-a-sync.mdx:522-526`). The page says so in one sentence, because the reader may otherwise think apply makes no contact with Infrahub before writing.
5. The plan has no statement about a plan that leaves records out. A plan leaves out a record that cannot be written and every record that depends on it, and `apply` refuses until the reader confirms (`running-a-sync.mdx:169-173`, `499-515`). The plan entry's statement 2 already lists "the source records it left out"; this outline adds the confirmation step to the flow because it is the one place where apply stops waiting for a person.

## Reader and the situation

- Reader: a person who has read "What is Infrahub Sync?" or tried the demo and wants to know what happens during a sync before writing a configuration or deciding how their team reviews changes. Labelled as a recommendation in the plan (plan line 553).
- Question the page answers: what happens between reading the source system and writing to Infrahub?
- Situation, as the plan states it: a team that loads data into Infrahub needs to see what a sync will change before it changes anything, and to know that the applied changes are the ones reviewed. Sources named in the plan (Notion pages: capabilities page, roadmap INFP-653 and INFP-652, NetBox discovery brief). This outline did not open those pages. The claims about V2 (changes applied can differ from changes reviewed; regenerate-and-package step after a schema change) are therefore not verified here. See question 2.

## Pattern and placement

- Pattern: single page (concept). Model page: `events/overview.mdx` in the Infrahub documentation (named by the plan, line 552; not available in this repository, so its shape is taken from the plan's description: parts, a text diagram of the flow, example workflows).
- Placement: Introduction section, per the plan's structure and the navigation map ("Introduction: concept pages, each a single page", `docs-navigation-map.md`, Get started). Satellite repository: the canonical home of "how Infrahub Sync works" is this repository.
- Length: 80 to 110 lines, one text diagram, no commands, no output (plan line 600).

## Section by section

### Opening (no heading)

- States: a sync reads a source system and Infrahub, saves a plan of the changes, and writes exactly that plan to Infrahub. A person can review the plan before it is written.
- Situation sentence: a team that must see changes before they reach Infrahub. Labelled as in the plan; the V2 contrast is one sentence that links "Move from V2 to V3" (`docs/docs/deploy/maintain/v2-to-v3.mdx`, in the sidebar at `docs/sidebars.ts:114`).
- Sources: `running-a-sync.mdx:5-16`; `dev/knowledge/sync-architecture.md:7-9`.
- Flag: the V2 sentence depends on question 2.

### The parts of a sync (heading says what is below: "What a sync configuration names")

- A sync configuration names the source system and its adapter, the destination, the mapping, the stored credentials it uses, and optionally the order in which kinds are written. Sources: `docs/docs/readme.mdx:43-49`, `docs/docs/reference/config.mdx:29`; stored credentials: `docs/docs/integrations/credentials.mdx:9-14`.
- It is registered with Infrahub Sync. Each registration of an edited file is a new version of the configuration, and a registered version never changes. Every sync runs a registered version, not the file. Sources: `running-a-sync.mdx:949-957`, `readme.mdx:43-45`.
- Flag: the plan says "each new registration is a new version". The runs documentation says `configs register` for an edited file creates a separate configuration, and `configs version` adds a version to the same one (`running-a-sync.mdx:949-957`). The page says "a new version of the same configuration" and does not give the command.

### The stages of a sync (the diagram)

Text diagram, one line per stage, in this order. Each stage is followed by two or three sentences, below.

```text
configuration (registered version)
        |
        v
  plan:  read source  +  read Infrahub        (both at the same time, nothing written)
        |
        v
  saved plan  -->  review (a person)  -->  verify (optional)
        |
        v
  apply: write exactly the saved plan to Infrahub
        |
        v
  run record: result, plan and history
```

- Plan. The worker reads the source system and Infrahub in full, compares them, and saves a plan. Nothing is written. The plan lists the nodes to create and update, the relationships that change (one line for each peer), the deletions it records and does not apply, and the source records it left out with the reason. Sources: `running-a-sync.mdx:164-173`, `255-290`; `reference/incremental-extraction.mdx:16-26`; `potenda/__init__.py:787-826` for "at the same time"; deletions: `reference/incremental-extraction.mdx:43-49`, `deploy/install/platforms-and-limits.mdx:48`.
- Review. A person reads the plan. Any signed-in account can plan, review and apply, so one person or several can share the steps (`running-a-sync.mdx:21-25`). A second-person review before a write reaches the default branch is the branch review of a schedule (`running-a-sync.mdx:24-25`; `docs/docs/automated-syncs/orchestration.mdx`, "Branch review").
- Verify (optional). Runs every check that apply runs before its first write, against the destination, and writes nothing. It records no approval. Sources: `running-a-sync.mdx:439-441`, `467-470`. Approval is removed (ADR 0071; `deploy/install/compose-deployment.mdx:1646-1647`), so the page does not mention approval.
- Apply. Writes exactly the saved plan, named by its checksum. It does not read the source again. It reads the destination schema again and refuses to write a field that is no longer writable. When the plan left records out, it needs the reader's confirmation. Sources: `running-a-sync.mdx:482-483`, `499-515`, `522-526`; `dev/knowledge/sync-architecture.md:64-69`.
- Run record. Each sync is recorded as a run. The same word appears in the `runs` commands and in the Runs page of the web interface. The product run is one record; planning, verifying and applying can each have their own Prefect execution (`dev/knowledge/sync-architecture.md:51-54`). The page says only that a run holds the plan, the result and the history. Link target for history and recovery: "Sync history and recovery" is not in the sidebar (`docs/sidebars.ts`), so no link until the page exists.

### Syncs with no review step (short)

- `sync` plans and applies in one run with no stop for review, after the person confirms the destination and branch. When the plan leaves out records, the run stops after the plan. Sources: `running-a-sync.mdx:962-996`.
- A schedule starts `sync` runs on a cron cadence. Source: `docs/docs/automated-syncs/orchestration.mdx` (linked, not described). Pointer only.
- Flag: the plan entry does not list this section. Recommendation: include these two sentences, because a reader who sees "plan, review, apply" needs to know the other route exists before choosing how the team syncs ("Adjacent choices" in the plan, line 598).

### What stays the same and what needs a person

- Short list, each item with its source:
  - Write order: kinds are written in an order computed from the mapping's references, unless the configuration sets `order` (`reference/config.mdx:29`, `33-47`, `71-79`).
  - Schema: each sync reads the Infrahub schema when it starts, so a schema change needs no extra step and no generated file. A configuration that maps a kind the destination does not declare is refused before anything is written (`infrahub_sync/runtime_schema/worker.py:1-8`, `195-200`).
  - Deletions are never applied (`running-a-sync.mdx` is silent on the rule in one place; stated in `reference/incremental-extraction.mdx:43-49`, `deploy/install/compose-deployment.mdx:1269`, `platforms-and-limits.mdx:48`).
  - A write that stops: resume when the result is `apply-interrupted` or `sync-interrupted` and a `verify` passed; make a new plan when it is `apply-failed`. With `INFRAHUB_SYNC_AUTOMATIC_RESUME` set to on, the Sync API verifies and resumes by itself after a worker disappears (`running-a-sync.mdx:743-763`; `deploy/observe/day-2-operations.mdx:190-210`).
- Flag: the plan says the schema-mismatch case "stops before it writes anything" (plan line 587). The code confirms this for a missing kind. For a missing attribute or relationship the code path was not read for this outline. The page limits the claim to what is confirmed: a mapped kind the destination does not declare. See question 4.

### Where to go next

- Links: "Architecture" (which service performs each stage), "Ways to work with Infrahub Sync", the Plan and apply overview and "Write a configuration" (`docs/docs/mapping/write-a-configuration.mdx`). Link only to pages that exist in the sidebar when the page is drafted.

## Mapping back to sources

| Section | Sources |
|---|---|
| Opening | `running-a-sync.mdx:5-16`; `dev/knowledge/sync-architecture.md:7-9`; Notion capabilities page and roadmap (not opened) |
| Parts | `readme.mdx:43-49`; `reference/config.mdx:29`; `integrations/credentials.mdx:9-14`; `running-a-sync.mdx:949-957` |
| Stages | `running-a-sync.mdx:164-173, 255-290, 433-541`; `potenda/__init__.py:787-826`; `reference/incremental-extraction.mdx:16-26, 43-49`; `dev/knowledge/sync-architecture.md:49-84` |
| No review step | `running-a-sync.mdx:962-996`; `automated-syncs/orchestration.mdx` |
| Stays the same and needs a person | `reference/config.mdx:33-79`; `runtime_schema/worker.py:1-8, 195-200`; `running-a-sync.mdx:743-812`; `deploy/observe/day-2-operations.mdx:190-210` |

## Items removed or moved from the current readme

- `readme.mdx:39-90` ("How it works", "Choose a client") is replaced by this page and "Ways to work with Infrahub Sync".
- The V2 diagram `infrahub_sync_process.excalidraw.svg` shows a "Generate python files" step and does not fit 3.0 (plan line 604). This page uses a text diagram.
- `readme.mdx:11-14` names the branch and the word "candidate"; the plan says to remove them from the section overview (plan line 544). Not part of this page.

## Open questions (also appended to the Notion page)

1. RESOLVED from code (round 3): the page now says both reads run at the same time (`potenda/__init__.py:967-996`; nothing in `infrahub_sync` sets `concurrent_load` to False). Was: may the page state that the source and Infrahub are read at the same time? The code does it by default (`potenda/__init__.py:787-826`), and a constructor option turns it off. (Plan open question 19.)
2. V2 contrast: are the statements that V2 can apply changes that differ from the reviewed ones, and that V2 needs generated Python files after a schema change, correct to publish? The sources are Notion pages that this outline did not open (plan line 555).
3. RESOLVED from code and sibling pages (round 3): `runtime_schema/worker.py` `_destination_classes` accepts Infrahub or an installed adapter version; `integrations/overview.mdx` and `integrations/peering-manager.mdx` state the `destination` role and that Peering Manager has no branches. The page now says so. Was: Direction: `readme.mdx:5-9` says Infrahub Sync synchronizes "between Infrahub and other systems", while the destination classes are fixed to the Infrahub adapter (`runtime_schema/worker.py:209-211`) and every adapter row except Infrahub reads "X to Infrahub" (`readme.mdx:107-116`). Does the page say that Infrahub is the only destination in 3.0, or leave destinations unstated? (Plan lines 545 and open question 25.)
4. PARTLY RESOLVED (round 3): apply compares a fingerprint of the schema semantics the mapping consumes and refuses before reading the source or writing (`service/flow.py:508-527`, `plan/errors.py:474`). Plan-time behavior for a mapped attribute or relationship stays open. Was: Schema change: for a mapped attribute or relationship that the destination schema no longer holds, which stage refuses, and does anything get written before it? The code read for this outline confirms only the missing-kind case (`runtime_schema/worker.py:195-200`).

## Gate summaries

These stand in for the confirmations the process asks the user for. The user was not available; each summary is recorded and the work continued, as the brief instructs.

### Triage

- Kind of work: new feature docs (a new page; the sources are the code and an approved plan).
- Have: approved plan entry, current pages, the code. Missing: the Notion capabilities page, roadmap and NetBox discovery brief were not opened (token budget); the "why" layer rests on the plan's text, which cites them.
- Route: 1, 2, 2.5 (plan is the agreed structure), 2.7, 3.
- Pull requests: not decided here.
- Rules read since the start: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`, `03-patterns/comparison-page.md`. Not read, with the reason: `03-patterns/decision-rules.md`, `03-patterns/single-page-merge.md`, `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `03-patterns/tutorial-extraction.md`, `01-principles/tutorial-shape-test.md` (the approved plan already sets single pages and no tutorial), `03-patterns/section-wide-migration.md` (the brief scopes this run to three pages). Draft, Build and Ship rows are not needed for an outline.

### Audit of existing content

- Existing source for this page: `readme.mdx:39-90` (concepts and register-plan-review-apply, with commands) and `plan-and-apply/running-a-sync.mdx`. Both describe the same stages with commands; this page keeps the stages and drops the commands.
- Inconsistencies reported, not fixed: `readme.mdx:104-105` says a Compose worker cannot trust a custom certificate authority yet; `deploy/install/private-ca.mdx` and `compose-deployment.mdx:550-585` describe the setting that does it. `readme.mdx:88-90` ends with the words "see Prefect remote run" with no link.
- Inbound links to the stages: `running-a-sync.mdx:18` links the web interface page; no page links to a "how it works" page yet.
- Rules read: as listed in the triage summary; none new.

### Comparable docs and gap list

- Comparable products (class: data sync / integration, named in `step-2.7-content-audit.md`): Airbyte, Meltano and Fivetran were not read for this outline (no network access budget). The plan's model page is the Infrahub `events/overview.mdx`. Statement: the comparison step was not done, and the structure rests on the plan's model page.
- Sourced and proposed: the three corrections and the "no review step" section above.
- Not sourceable: the V2 contrast (question 2); the direction (question 3); the schema-change edge case (question 4).
- Rules read: none new.

### Outline

- Placement: Introduction, per the navigation map. Pattern: single page. Why-layer: stated in the plan, partly sourced (code for the flow) and partly from Notion pages not opened (the V2 contrast). Tutorial verdict: not applicable.
- Rules read: none new.

## Round 3 gate summary
- Work: revision of an existing page; every statement re-checked against the code at branch head (see the checks file, section Round 3).
- Comparable products (Airbyte, Meltano, Fivetran): not read; no network research budget in this run. The structure rests on the plan's model page.
- Notion pages (capabilities, roadmap, question page 431228b8...): not opened in this round.
- Rules read since the last gate: all files of the Start, Research, Plan, Draft, Build and Ship rows of the smaller-update column, plus `03-patterns/overview-page-content.md`; `02-workflow/step-2.5-spec-review.md` and `_checklist.md` not re-read (outline was the plan entry, already checked in round 1).
