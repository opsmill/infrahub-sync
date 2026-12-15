# Why

A reader who wants Infrahub to stay current without starting each sync found one long page, `automated-syncs/orchestration.mdx`, that mixed creating a schedule, reviewing what it writes, managing it and starting syncs from other tools. After this change, the section has four pages, one for each decision: which way to start syncs, how to create a schedule, how to manage one, and how to start syncs from cron, CI or an orchestrator.

Pattern: hub with three how-to spokes.

Out of scope (deferred):

- Sidebar entries, removal of `orchestration.mdx` and redirects: done once at merge, because other branches change the sidebar in parallel.
- Review of the Proposed Change that a scheduled sync opens, and sync history and recovery: other sections' pages, whose paths are not known (TODO comments).
- "Plan only" schedules, the cases where a start has no Prefect flow run, the adapter-refused warning, and what a schedule writes to a destination other than Infrahub: left out of the prose until the product owner answers (TODO comments).
- The Prefect section of `orchestration.mdx` (flow-run log, artifact, retired direct deployment) and the descriptions of each web interface screen (`orchestration.mdx` lines 295-453): not copied.

## What changed

**Sidebar placement:** Automated syncs, in this order: overview (category link), Schedule syncs, Manage schedules, Start syncs from cron, CI or an orchestrator. The category needs `link: { type: 'doc', id: 'automated-syncs/overview' }`. `docs/sidebars.ts` is not changed in this branch.

| File | Type | Covers | Replaces (remove and redirect at merge) | TODO comments |
|---|---|---|---|---|
| `automated-syncs/overview.mdx` | Concept hub | The situation, the ways to start syncs and when each fits, how often to sync, what is not sent | New page; the choice text comes from `orchestration.mdx` lines 475-540, 609-628 | 5 |
| `automated-syncs/schedule.mdx` | How-to, tabs for CLI, web interface, HTTP API | What a schedule holds, owner, write target, overlap, missed starts, stops, creation, refusal codes | `orchestration.mdx` lines 10-223 | 5 |
| `automated-syncs/manage-schedules.mdx` | How-to, tabs | Actions and what each keeps, newer versions, stop reasons, checking that a schedule ran | `orchestration.mdx` lines 225-293, 455-473 | 4 |
| `automated-syncs/external-schedulers.mdx` | How-to, tabs | Starting a sync from a tool, `--yes`, waiting, retry key, interval | `orchestration.mdx` lines 475-540, 609-650 | 3 |

`automated-syncs/orchestration.mdx` stays in place in this branch. At merge, remove it and redirect its URL to the overview.

What stayed the same: every product fact comes from `orchestration.mdx`, the CLI code, or the reference pages; no new behavior is described. The tab order (CLI, web interface, HTTP API) follows the plan's order for reader actions; the Infrahub docs put the web interface first, and no sibling page in this section fixes the order. Confirm the order.

## How to review

### What needs reviewer attention

- **`overview.mdx`:12-18**: the situation paragraph (V2 scripts and drift) is reasoned from the plan's reading of the roadmap and the capabilities page, which were not opened. A TODO comment marks it.
- **`schedule.mdx`**, section "Where the sync writes": one sentence that a person's edit on a schedule's branch is deleted by the next sync (`orchestration.mdx` lines 116-119).
- **`manage-schedules.mdx`**, opening: every signed-in account can act on any schedule and becomes the owner on resume, take over or change (`orchestration.mdx` lines 234-248; `infrahub_sync/account_roles.py` lines 82-96). PR #463 was still open on 8 December 2026.
- **`external-schedulers.mdx`**, CLI, Python and HTTP tabs: the sync request fields come from `docs/docs/reference/sync-http-api.mdx` lines 1003 and 2011-2012 and `infrahub_sync/client/models.py` lines 173-181; the `--yes` exit code 2 from `infrahub_sync/cli.py` lines 2210-2218; the wait of 30 minutes from `infrahub_sync/cli.py` line 131.

### Open questions for the reviewer or SME

- [ ] **Write target for other destinations** — what a schedule writes to when the destination is not Infrahub. Please answer (TODO in `overview.mdx` and `schedule.mdx`).
- [ ] **"Plan only" schedules** — `orchestration.mdx` lines 225-253 describe them; confirm whether the overview and the schedule page cover them.
- [ ] **Start with no Prefect flow run** — `orchestration.mdx` lines 202-223; which page carries it.
- [ ] **Branch review details** — permissions, the `main` default branch, branch name, replacement of the earlier Proposed Change: which page owns them (`orchestration.mdx` lines 78-137).
- [ ] **Owner model** — confirm for the 3.0 release (PR #463, PR #466).
- [ ] **Adapter-refused warning** — whether `manage-schedules.mdx` describes it (`orchestration.mdx` lines 265-272).
- [ ] **Examples for a named CI system and orchestrator** — none was run; please supply one that was run, or confirm the generic wording.
- [ ] **Prefect section** — where the flow-run log and artifact description goes (`orchestration.mdx` lines 511-607).
- [ ] **Page paths** — "Review changes in a Proposed Change", "Sync history and recovery", "View sync history", "Recover a failed sync", "Script syncs with the Python client", "Call the Sync HTTP API".
- [ ] **Planned pages** — INFP-657 and INFP-658 named or left out of the catalog.
- [ ] **Screenshots** — wanted for the Schedules page?

Resolved by the reference pages, so no longer questions: the HTTP routes for pause, resume, delete and take over (`sync-http-api.mdx` lines 1542-1545) and the body of `POST /runs` for a sync (`sync-http-api.mdx` line 1003 and `client/models.py` 173-181).

## How to test

```bash
cd docs && pnpm run build
```

Verification:

- Build: passed (`[SUCCESS] Generated static files`; broken links throw, none reported).
- Lint: `uv run rumdl check` on the four pages, no issues; Vale, 0 errors, 0 warnings, 0 suggestions in 4 files.
- Step 9 audit: factual (each claim against `orchestration.mdx`, the code or the reference pages, listed above), placement (matches the outline), customer data (no customer name, record count or real address; example names are from the existing docs), voice failure modes, terminology, corrections ledger (empty), overview page content, thin input (the situation paragraph is reasoned and marked).
- Subject walk: 167 sentences listed, 0 rewritten for actor errors. Verb walk: 55 verbs listed, 9 replaced or removed. Both in `dev/specs/docs/automated-syncs-*.checks.md`.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `step-0.5-detect-repo.md`, `step-1-preflight.md`, `step-2-audit.md`, `step-2.7-content-audit.md`, `step-3-outline.md`, `step-4-create-files.md`, `step-6-build-verify.md`, `step-9-pre-pr-audit.md`, `step-10-pr-description.md`, `01-principles/no-customer-pii.md`, `corrections-ledger.md`, `product-terminology.md`, `voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`, `03-patterns/overview-page-content.md`, `decision-rules.md`, `hub-and-spokes.md`, `hub-and-spoke-scope.md`, `04-infrahub/domain-lifecycles.md`, `docs-navigation-map.md`.
- Not read: `01-principles/audit-rigor.md`, `spec-drift.md`, `02-workflow/step-8-cross-reference.md`, `step-11-lint-commit-push.md`, `_checklist.md`, `03-patterns/single-page-merge.md`, `tutorial-extraction.md`, `comparison-page.md`, `01-principles/tutorial-shape-test.md`. Steps 5 (sidebar), 7 (redirects) and 8 (inbound links) are skipped in this branch: they are done once at merge.

## Impact & rollout

- **Backward compatibility:** no URL changes in this branch. At merge, the URL of `automated-syncs/orchestration` redirects to `automated-syncs/overview`.

## Checklist

Keep the repository template's checklist. Changelog: not needed, documentation-only change.
