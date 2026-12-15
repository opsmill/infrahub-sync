# Outline: A tutorial on the OpsMill Styrmin demo

Page: path proposed `docs/docs/tutorials/netbox-styrmin-demo.mdx` (the plan leaves the path open, plan.txt line 940). Plan entry: [plan.txt line 938](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93). Branch: `docs/outline-section-get-started`. Status: outline only. This page cannot be drafted yet; see the decision.

## Decision

- Kind of work: new feature docs, tutorial.
- Recommendation: do not draft this page until the Styrmin demo exists and an owner answers open questions 1 to 4. The plan entry itself says the content is "not known until the Styrmin demo exists" (plan.txt line 945). Every product claim on the page would be invented otherwise.
- Scope proposed once it can be drafted: the same scenario as `tutorials/netbox-demo-to-infrahub.mdx` (import NetBox demo data into an Infrahub branch, review it, apply it), on a demo that OpsMill operates. Everything below the "Sections" heading is conditional on question 1.
- Proposed path: `tutorials/netbox-styrmin-demo.mdx`. Reason: the Tutorials section holds `tutorials/netbox-demo-to-infrahub.mdx` (`docs/sidebars.ts` lines 26-28), and the name states the system and the demo. The product name "Styrmin" would appear in a file name; whether Styrmin may be named in public documentation is open question 5.
- Proposed length once drafted: 150 to 250 lines, shorter than the 350 to 450 lines of the public-demo tutorial (plan.txt line 930), because the demo prepares the schema and configuration (marked as a recommendation; depends on question 3). Not known otherwise.
- Pull request scope: this outline only; the page ships in a later pull request, after the demo exists.

## What the research found

1. The specification exists and is merged: `dev/specs/024-demo-ready-netbox/spec.md` (merged in #438, commit `ded0fcc5e`). It says OpsMill solution architects and sales engineers try the NetBox demo first, "on their laptop or on a Styrmin deployment next to the other OpsMill demos" (lines 9-11). So the Styrmin deployment is for OpsMill staff and customer demos, not for public readers, as far as the specification says.
2. The Styrmin deployment and its NetBox driver are built later, in the `styrmin` repository, not in this one (spec lines 35-38 and 49-52). Nothing in this repository describes the deployed demo: its address, its sign-in, its data or its availability. Not known.
3. The specification's pinned dataset applies to customer demos; colleagues read the public `demo.netbox.dev` (spec lines 49-52). So a Styrmin demo for colleagues reads the same shared public data as the current tutorial. The reason the product owner gave (plan.txt line 953) for preferring the Styrmin demo is that the public data is shared; that holds only for the pinned-dataset variant.
4. A dedicated Infrahub holds only the destination schema in the Styrmin setup (spec lines 53-54), so a reader on that demo would not load the schema. The current tutorial teaches schema loading (`tutorials/netbox-demo-to-infrahub.mdx` heading "Load a schema into Infrahub", line 99). A tutorial on the Styrmin demo would skip that step, so it teaches less about the first problem a new reader meets (plan.txt line 846). This is a reason to decide before drafting whether the page replaces the existing tutorial or adds to it (plan question 24).
5. The setup command already takes any NetBox address: `infrahub-sync demo prepare netbox` (`AGENTS.md` CLI list; `docs/docs/get-started/demo.mdx` lines 109-188). A Styrmin demo that has run that command needs the reader only to plan and apply (`demo.mdx` lines 189-260).
6. Tutorial shape test: the scenario (import a NetBox into Infrahub and review it) is a scenario a reader would recognize, so it passes, as the existing tutorial does. A tutorial that only repeats the existing one on another host would be the same content with another address; that fails the test and belongs in a how-to or a section of the existing tutorial. Source: `tutorial-shape-test.md`.

## Sections (conditional on the demo existing)

### Opening

- "By the end of this tutorial…" with what the reader has: NetBox demo data in an Infrahub branch of the Styrmin Infrahub, reviewed and applied. Source for shape: plan.txt line 941 (model page). Not known: how long it takes.

### Before you start

- Not known: how a reader gets access to the Styrmin demo, what account they use, and which Sync accounts exist on it. Questions 1 and 2.

### Steps (one check after each)

1. Open the Sync web interface of the demo and sign in. Not known.
2. View the prepared configuration. The demo prepares the configuration with `infrahub-sync demo prepare netbox` (`demo.mdx` lines 109-188): source NetBox, destination Infrahub, stored credentials `netbox-token` and `infrahub-token`.
3. Create a plan and review it: counts by action and kind, `left_out`, and what Sync leaves out. Source: `running-a-sync.mdx` lines 157-184, 346-372.
4. Apply the plan on a branch. Source: `running-a-sync.mdx` lines 472-482.
5. View the data in Infrahub and open a Proposed Change. Source for the review: `tutorials/netbox-demo-to-infrahub.mdx` lines 387-434 (headings "Verify the imported data").
6. Read what happened: a short summary that names which part of Sync did what. Source: `tutorials/netbox-demo-to-infrahub.mdx` lines 435-448.
7. Next steps: "Run your first sync" for the reader's own system; the demo page for running everything locally.

### What the demo does for the reader

- Prepared schema, configuration and credentials. Source: `dev/specs/024-demo-ready-netbox/spec.md` lines 44-54 and `demo.mdx` lines 109-188. Not known for the deployed Styrmin demo.

## Placement

- Section: Tutorials, after `tutorials/netbox-demo-to-infrahub` (`docs/sidebars.ts` lines 26-28). The Infrahub documentation shows OpsMill demos in its "Infrahub demos" section (plan.txt line 941, `overview/explore.mdx` lines 58-108, in the Infrahub repository, not read here). A link from the Get started demo page is the alternative. Open question 6.
- Cross-repo: the demo itself lives in the `styrmin` repository. The tutorial belongs here because it teaches Sync; the demo's own setup text belongs in `styrmin`.

## Sources mapping

- Plan entry: plan.txt lines 938-960; open question 24 at plan.txt line 4165; open question 14 at line 4146 (the demo runs from the container image without the source code).
- `dev/specs/024-demo-ready-netbox/spec.md` lines 9-11, 35-38, 44-54.
- `docs/docs/get-started/demo.mdx` lines 1-47, 109-260; `docs/docs/tutorials/netbox-demo-to-infrahub.mdx` lines 41-449.
- `docs/sidebars.ts` lines 17-28.

## Corrections ledger

- Do not describe the Styrmin demo as available to the public until question 1 is answered.
- No personal names or the product owner's quote in the page (the plan cites one; it stays in the plan).
- Approval is not mentioned (ADR 0071).

## Open questions (only the product owner or a maintainer can answer)

1. Can readers outside OpsMill use the Styrmin demo, what data does it hold, and when is it available? (plan question 24; spec lines 9-11, 49-52.)
2. What does a reader do to get an account on it, and which Sync role does that account have?
3. Does the demo come with the schema loaded and the configuration registered, so the tutorial starts at planning?
4. Does this tutorial replace `tutorials/netbox-demo-to-infrahub.mdx`, or sit next to it? If it replaces it, where does the page that teaches schema loading go?
5. May the documentation name "Styrmin" in a page title or file name?
6. Does the tutorial go in the Tutorials section, or does the demo page link to it?

## Gate summaries

### Triage

- Kind of work: new feature docs (a new tutorial). What is missing: nearly everything about the deployed demo (plan.txt lines 945-951). Specific questions: items 1 to 6.
- Route: Step 1, then 2, then 3. One pull request for the section; this page's draft waits.
- Rules read since the start: the same files as in the first-sync outline's Triage gate (`01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `01-principles/tutorial-shape-test.md`). Not read: the pattern files in `03-patterns/`, because the page is a single tutorial and the budget is tight.

### Audit (Step 2)

- Nothing exists to audit. Read the nearest tutorial by headings (`tutorials/netbox-demo-to-infrahub.mdx`) and the demo page's opening (`demo.mdx` lines 1-47). The Infrahub model tutorial `learn/tutorials/build-your-first-schema.mdx` is in another repository and was not read.
- Rules read since the last gate: none.

### Comparable docs and code accuracy (Step 2.7)

- Code accuracy: not possible for the deployed demo; it is not in this repository. Checked the merged specification instead.
- Comparables: not read, because the content is not known and the budget is tight.
- Gaps: not sourceable, listed as open questions 1 to 6.
- Rules read since the last gate: none.
