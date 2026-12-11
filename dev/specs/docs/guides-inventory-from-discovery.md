# Outline: Build inventory from IP Fabric or Slurp'it

Page: `docs/docs/guides/inventory-from-discovery.mdx`. Plan entry: lines 2560-2604 of the plan text.
Second pass, after the adapter pages were revised. Kind of work: new feature docs, revised.

## Decision

Scope chosen: a how-to guide of about 100 lines, one tab for each tool, linking the adapter pages for settings and mapping tables. The
audit of the earlier draft found:

| Section | Today | After |
| --- | --- | --- |
| Before you start | Listed four items; no Infrahub destination or credential; one role. | Adds the Infrahub destination and its credential, and names who records the adapter source, installs, stores the credential and registers. |
| Install tabs | Ran `sources create` without `--public` or a token, which prompts for a token while the repository is private; IP Fabric tab omitted the package index. | `sources create` moves to a link (administrator only); the IP Fabric tab states the package index and `adapter-library-no-wheel`. |
| Links | "Manage adapter versions", "Run a sync", "Schedule sync runs" are not page titles; the schedule link pointed at the overview. | Titles used as link text; schedule links point at `automated-syncs/schedule.mdx`. |
| Plan | Said only "check the nodes appear". | Adds the left-out records and `duplicate_source_identity`, and where a failure message is. |
| Schedule | "start time". | A cron expression; the overlap policy `reject` skips a start. |
| Ownership TODO | Open question 21. | Answered from code: a sync writes only mapped fields (`plan/derive.py` 848-852; `adapters/infrahub.py` 1961-2036); who last changed a value is `runs plan --detail`. |

## Gate summaries

Triage: new feature docs, revised. Route 1, 2, 2.7, 3; Step 2.5 skipped (the plan is the approved structure). One pull request.
Rules read: gate-discipline, step-0-triage, step-0.5-detect-repo.

Pre-flight: `opsmill/infrahub-sync`, docs in `docs/docs/`, base `docs/v3-sidebar-sections`, branch `docs/page-guides-inventory-from-discovery`.
Rules read: step-1-preflight.

Audit: read the page, `integrations/ipfabric.mdx`, `integrations/slurpit.mdx`, `automated-syncs/schedule.mdx`,
`plan-and-apply/create-review-apply.mdx`, `deploy/install/adapters.mdx`, `guides/keep-in-sync.mdx`, `guides/overview.mdx`.
Inbound links to the page: `readme.mdx`:13, `integrations/overview.mdx`:62, `guides/overview.mdx`:23, `sidebars.ts`:103. No heading anchors are linked.
Rules read: step-2-audit.

Comparable docs and lifecycle: class data sync (Airbyte, Meltano), not re-read. Lifecycle of the adapter (record source, install, list, remove)
and of the sync (plan, apply, schedule, deletes) was checked against the code; the guide covers install, plan, apply, schedule and deletes and links the rest.
Adjacent mechanism: "Keep Infrahub current from a system another team owns" (same schedule, other source).
Rules read: step-2.7-content-audit, domain-lifecycles, no-customer-pii, corrections-ledger.

Outline gate (user unavailable; continued): step-3-outline, docs-navigation-map, product-terminology, overview-page-content.

Draft and ship rules read: step-4-create-files, voice-and-tone, actors-and-causality, right-altitude, explain-and-describe,
steps-vs-sections, failure-modes, checking-prose, step-6-build-verify, step-8-cross-reference, audit-rigor, spec-drift,
step-9-pre-pr-audit, step-10-pr-description, step-11-lint-commit-push, _checklist.
Not read: decision-rules, single-page-merge (a single existing page, no pattern change); step-5-sidebar, step-7-redirects (sidebar and URL unchanged); section-wide-migration (one page).

Corrections ledger: no user corrections.

## Sections

1. Situation (CLAUDE RECOMMENDED, reasoned from the plan, plan lines 2566-2567).
2. What you have at the end; one way only (`ipfabric.mdx`:12, `slurpit.mdx`:31).
3. Before you start.
4. Install the adapter and store the credential, tabs.
5. Map the discovered devices and interfaces (links to the example mappings).
6. Create, review and apply the first plan.
7. Schedule the sync after each discovery.
8. What a sync changes and what it leaves.
9. Related pages.

## Open questions (all already on the Notion questions page)

- IP Fabric token permissions (`ipfabric.mdx`:44).
- Private certificate authority for both adapters.
- Tag names of the adapter versions.
- Slurp'it planning slugs and columns are the same in every installation (on `slurpit.mdx`).
- Does `sources create` need `--public` once the repository is public, and do the adapter pages show it (new, see report).
