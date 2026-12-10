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
