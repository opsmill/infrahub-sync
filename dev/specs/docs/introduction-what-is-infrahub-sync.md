# Outline: What is Infrahub Sync?

Page: `docs/docs/readme.mdx`. Plan entry: plan.txt line 500. Branch: `docs/rewrite-intro`. Kind of work: rewrite of an existing page (reorganization of its content). Pattern: single overview page.

## Decision

- The page is read by an engineer who evaluates or adopts Infrahub and whose data is in another system. It states what Infrahub Sync does, the situations it is for, why a plan comes first, what 3.0 does not do, and where each next task is (plan.txt lines 505-536).
- Length target 70 to 100 lines, no commands, no configuration examples (plan.txt line 541). The old page has 172 lines of which most are commands and tables that belong to other pages.
- Pull request scope: the coordinator merges the branch into PR 476. No decision is needed from the user.

## What the audit of the old page found

1. Lines 11-14 name the branch `feature/v3-develop` and the word "candidate". Removed (plan.txt line 543).
2. Lines 55-67 give the register, plan, review and apply commands. They belong to "Plan and apply a sync" and the CLI reference. Removed.
3. Lines 79-90 compare three clients and name "Direct Prefect deployment" as a fifth way. The Architecture page says direct Prefect submission is internal; the plan says the page lists four interfaces. Replaced by one sentence that links "Ways to work with Infrahub Sync".
4. Lines 130-159 answer six questions that other pages answer. Removed; each link goes to the page that owns it.
5. The old text "A plan records destination objects that have no match in the source as deletes, and apply never executes them" is kept as one sentence in the "what 3.0 does not do" section.
6. Direction: the old page says "between Infrahub and other systems". `docs/docs/integrations/overview.mdx` states that every adapter except Infrahub and Peering Manager is a source only. The new page says Infrahub is the usual destination and that Peering Manager can also be a destination. Whether other destinations will follow is not known (TODO in the page).

## Sections

### Opening (no heading)

- First sentence: Infrahub Sync loads data into Infrahub from the systems a team already uses, and names the adapters. Source: plan.txt line 509; `docs/docs/integrations/overview.mdx` lines 13-25.
- Second sentence: the situations it is for. Source: plan.txt lines 514-519.

### Situations Infrahub Sync is for

Four bullets, each a concrete situation (plan.txt lines 515-519): keep Infrahub current from a system another team owns; move from NetBox or Nautobot one model at a time; build inventory from IP Fabric or Slurp'it; load real data into a trial Infrahub. Each links to the guide or the demo.

### Review every change before it is written

- A sync saves a plan before it writes. A person reviews the plan and applies exactly the plan that was reviewed. Source: `docs/docs/introduction/how-it-works.mdx`; vocabulary "Plan" and "Apply".
- The page states the reader-side effect: the team can place the review inside its own change process. Marked as reasoned, not sourced (plan.txt line 525 gives this as the reason).

### What Infrahub Sync does not do in 3.0

- The plan lists deletions and apply never executes them. Source: `documentation-vocabulary.md` "Deletion".
- Peering Manager can be a destination (#479). Other destinations: not known (TODO).

### Ways to work with Infrahub Sync

One sentence: web interface, CLI, Python client and HTTP API use the same Sync API. Source: `docs/docs/introduction/interfaces.mdx`.

### Where to go next

One annotated line per section, starting with "Get started" (plan.txt line 533). Section pages: `get-started/install.mdx`, `integrations/overview.mdx`, `mapping/overview.mdx`, `plan-and-apply/overview.mdx`, `automated-syncs/overview.mdx`, `history-and-recovery/overview.mdx`, `guides/overview.mdx`.

## Not moved

Nothing moved to another page, because the target pages already carry the content: configuration concepts (`mapping/`), adapters (`integrations/`), schedules (`automated-syncs/`), recovery (`history-and-recovery/`).

## Why-layer claims

The sentence about the situation of a team that writes its own code around a V2 command comes from the plan (line 507). It is a reasoned statement of the plan author, so the page carries it as a plain statement of the V2 behavior only, without the claim about the team's code.

## Round 2 (branch `docs/page-readme`, from `origin/docs/v3-sidebar-sections`)

### Gate 0 (kind of work and inputs)

Kind of work: a smaller update to an existing page, after the full rewrite of round 1. The inputs are the plan entry (plan.txt lines 500-536), the code at the branch head, `dev/guidelines/documentation-vocabulary.md` and `docs/docs/integrations/overview.mdx`. Nothing is missing that the page needs. One pull request: the coordinator merges the branch into PR 476. Repository: infrahub-sync, docs in `docs/docs/`, Docusaurus sidebar in `docs/sidebars.ts`, build `pnpm run build`, lint `uv run rumdl check`. No redirects mechanism is needed because no URL changes (Step 7 skipped for that reason).
Rules read since the start: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Gate 2 (audit of the page as it stood)

Findings, each checked against the code at the branch head:

1. The heading "Review every change before it is written" and the sentence "Nothing is written to Infrahub until a person reviews the plan and applies it" are false for a one-step sync, which creates a plan and applies it without a pause (`docs/docs/plan-and-apply/sync-without-review.mdx`; `infrahub_sync/service/service.py` lines 542-546, `operation == "sync"` with `confirm_writes`; `infrahub_sync/service/flow.py` line 273 comment: the sync saves its plan and checksum before its write). Fixed.
2. The opening named 7 adapters. The adapter table in `docs/docs/integrations/overview.mdx` also has Webex, Microsoft Graph (Microsoft Entra ID; `adapters/msgraphsync/infrahub-sync-adapter.json` in the adapters repo) and Infrahub. Added.
3. "Every other adapter ... is a source only" is true of the adapters repo manifests (`roles: ["source"]`) except Peering Manager (`adapters/peeringmanager/infrahub-sync-adapter.json` has `destination`). Reworded to "reads from its system and does not write to it" to avoid "source only" shorthand.
4. "Where to go next" had no line for the Tutorials, Deployment and management, Development resources and Reference sections (`docs/sidebars.ts`). Added one line for the demo, one for Deployment and management, one for Development resources and Reference.
5. The adapters repo holds a `djangorestapi` adapter (source role) that `docs/docs/integrations/overview.mdx` does not list. Not on this page; reported as a change needed elsewhere.
6. The apply checks the plan checksum (`infrahub_sync/service/flow.py` line 503, `manifest.plan_checksum != expected_checksum`). Stated on the page.
7. Deletions: `infrahub_sync/service/flow.py` line 1958 and `infrahub_sync/plan/review.py` line 136: the apply never executes a delete. Page statement kept.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `04-infrahub/domain-lifecycles.md` (domain: sync; the operations plan, review, apply, one-step sync, deletions and destinations are each stated or linked), `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md` (lightweight pass: Airbyte and Meltano were not read for this round; no external research was possible without network use that the brief allows, so the page follows the plan entry and the model page named in it).

### Gate 3 (outline)

Scope: the change asked for is a check of the page against the code. The fuller rework is not needed: the page has the five parts of the overview model (capability lead, situations, concepts needed to decide, where to go next; there are no paths to choose between). Recommendation: the five edits above, about 10 lines. Left out: the 70 to 100 line target of the plan, because the plan marks it as recommended and the page says everything the plan list requires in 60 lines.
Placement: unchanged (Introduction, first page; `docs/sidebars.ts` line 9), per the navigation map (Get started > Introduction, a single concept page).
Pattern: single overview page. Why-layer: the sentence about a change process stays labelled as reasoned (TODO in the page).
Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`, `01-principles/voice-and-tone.md`, `01-principles/right-altitude.md`, `01-principles/actors-and-causality.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`.

### Gate 9 (pre-pull-request audit)

Passes: factual (see Gate 2, each claim against code), placement (no file moved), customer data (grep for names, `@`, IP literals: none), voice failure modes, terminology ("sync configuration", "plan", "apply", "node"; no "package"), corrections ledger (no user corrections in this round; round 1 corrections, the branch name and "candidate", are absent), overview content (five parts), thin input (the page carries one reasoned sentence, labelled). Walks: see `introduction-what-is-infrahub-sync.checks.md`.
Rules read since the last gate: `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.
Not read, with the reason: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (no sidebar or URL change); `03-patterns/decision-rules.md`, `single-page-merge.md`, `hub-and-spokes.md`, `hub-and-spoke-scope.md`, `tutorial-extraction.md`, `comparison-page.md`, `01-principles/tutorial-shape-test.md`, `03-patterns/section-wide-migration.md` (the page is one overview page, not a new feature, a comparison, a tutorial or a reorganization of several features).
Step 10 (pull request body): not written; the coordinator opens the pull request.
