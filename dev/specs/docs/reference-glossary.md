# Outline: Glossary

- Path: `docs/docs/reference/glossary.mdx`
- Page type: reference. Proposed length: 80 to 140 lines, one or two sentences per term, no examples.
- Work type: new feature docs (the page does not exist; terms come from the plan and the vocabulary list).
- Plan entry: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), plan.txt lines 3949 to 3996.
- Main source: the Notion page "Infrahub Sync documentation vocabulary" (https://app.notion.com/p/430228b83025814f8ca6e2d7c500c9bc). This outline did not read it, so the term list below comes from the plan entry and from checks in the code and the web interface source.
- Pull request scope: one pull request for all five pages of this group, to confirm.

## Decision (scope, placement, pattern)

- Scope: the plan's page. Terms marked Proposed or Not decided in the vocabulary page are not final (plan line 3996) and are marked on the page only after the vocabulary page is read at the draft step.
- Placement: "Reference", `reference/glossary.mdx`. Pattern: one alphabetical reference page, with each entry linking to the page that covers the term.
- Left out: how a plan, a sync or a schedule works (section overviews); the fields of each resource (reference pages); Infrahub terms such as branch, kind and Proposed Change, which link to the Infrahub documentation (plan line 3982).

## Page shape

Opening: "Each entry gives the term this documentation uses, a short definition, the names the web interface, the CLI and the HTTP API show for it, and the page that covers it." Source: plan lines 3954 and 3957.

### Entries

Format of one entry (plan line 3957): term, definition in one or two sentences, other names in the web interface, CLI and HTTP API, link.

1. Terms of the current plan entry (plan line 3962): source system, adapter, sync configuration, version, sync, run, plan, verify, apply, stored credential, schedule, worker.
2. Terms to add (plan line 3977, recommendation, source the vocabulary page): validate, mapping, left out, kept, problem and finding, deletions that are listed and not applied, resume, cancel and withdraw a plan, human-friendly ID, revision, API token, account and administrator, Sync API and Sync service, web interface, review branch and Proposed Change, Health page, the log of a sync, Prefect, checksum and idempotency key.
3. Names that differ between surfaces, each checked:
   - "Check the plan" (web interface button) is the `verify` operation. Source: `frontend/src/features/runs/RunActions.tsx` lines 57 and 62. The mapping to `verify` is from the plan; the handler was not read.
   - "Sync configurations" is the heading of the web interface page, and its empty-page text says "configuration package". Source: `frontend/src/features/configurations/ConfigurationsPage.tsx` lines 602 and 635. The plan cites lines 599 and 632 at an earlier commit. The CLI help wording (`infrahub_sync/cli.py` lines 176 to 177 in the plan) was not re-checked.
   - "Review branch": a heading in the schedule settings of the web interface (`frontend/src/features/schedules/ScheduleSettings.tsx` line 102); the API name `branch-review` is from the plan; the route is not checked. There is a module `infrahub_sync/service/branch_review.py`.
   - "Cancel run" and "Withdraw plan": the run page of the web interface shows "Withdraw plan" when the action withdraws a finished, unapplied plan and "Cancel run" otherwise (`frontend/src/features/runs/RunPage.tsx` line 622); the CLI asks "Cancel run <id>? A finished plan is withdrawn" (`infrahub_sync/cli.py` line 2544). The plan says only that "Cancel run" withdraws a plan; the interface has two labels.
   - "Cadence" (web interface) and `cron` (CLI and API): "Cadence" appears in the web interface source only as code names (`cadence-draft.ts`); a visible label with that text was not confirmed in this outline. See question 4.
   - A version is `registry_version` in the API (`infrahub_sync/service/models.py` line 309), and the plan says a stored credential has revisions.
   - An account is `actor` in API fields and CLI output: from the plan, not checked in code. A deleted account shows as `Deleted account <short identifier>` (`infrahub_sync/service/presentation.py` line 72).
4. The two vocabulary decisions (plan line 3967): "sync configuration" is the file a reader writes and registers (Configurations page, `configs` commands, `/configs` routes); older pages and V2 say "sync project"; the CLI help and the web interface also say "configuration package". Each sync is recorded as a run (Runs page, `runs` commands, `/runs` routes). The terms of the HTTP API reference (`docs/docs/reference/sync-http-api.mdx` lines 23 to 38) define configuration, configuration version, run, plan and stage; the glossary links to it and does not use "configuration version" for the internal digest that an architecture decision record names (plan line 3995).
5. V2 names: "diff" is a hidden, deprecated alias of `plan` (`infrahub_sync/cli.py` line 2181). Whether it gets an entry is question 2.
6. "Record" names what the source system returns. "Node" or "object" for what a sync creates in Infrahub is not decided; the glossary follows the decision (plan line 3982). Not known which one the glossary uses.

### What Infrahub Sync does without the reader
- None (plan line 3986).

## What the research changed

- The "Cancel run" statement in the plan gets a second label ("Withdraw plan").
- The "Cadence" label is not confirmed in the interface source.
- No comparable product glossary read; the plan's model page is Infrahub's concepts page, which defines each concept in a few sentences and links to the page that covers it.

## Adjacent mechanisms

"How Infrahub Sync works" explains how the terms fit together; the glossary does not (plan line 3988).

## Domain lifecycle check

Not applicable: a glossary has no operations. Terms for each part of the run lifecycle (plan, verify, apply, sync, resume, cancel, withdraw) are all in the entry list.

## Source mapping

| Part | Sources |
| --- | --- |
| Term list | plan lines 3957 to 3985; the vocabulary page (not read) |
| Surface names | `frontend/src/features/runs/RunActions.tsx` 57 to 63; `RunPage.tsx` 622; `ConfigurationsPage.tsx` 602, 635; `ScheduleSettings.tsx` 102; `infrahub_sync/cli.py` 2181, 2544; `infrahub_sync/service/models.py` 309, `presentation.py` 72 |
| Terms in the HTTP API | `docs/docs/reference/sync-http-api.mdx` 23 to 38 |

## Corrections ledger

None yet.

## Gate summaries

### Step 0 (triage)
- Work type: new feature docs. Missing: the vocabulary page was not read; two vocabulary decisions are unconfirmed (plan line 3992). The situation paragraph is a recommendation (plan line 3955 says no source describes it).
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Step 2 (audit)
- Read: nothing existing; the page is new. Read the HTTP API "Terms" section and the interface strings above.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`

### Step 2.7 (comparable docs, code accuracy)
- Code and interface strings checked: "Check the plan", "Sync configurations", "configuration package", "Review branch", "Cancel run"/"Withdraw plan", the hidden `diff` alias, `registry_version`, `Deleted account`. Not confirmed: "Cadence" as a visible label, `branch-review`, `actor`.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Step 2.5 not read: no recommendations document.

### Step 3 (outline)
- Scope, placement and pattern as above. The why-layer is a recommendation (plan line 3955), to be confirmed. Pull requests: one.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md` (first 120 lines only), `01-principles/product-terminology.md`. Not read, with the reason: `03-patterns/*` (a reference page).

## Open questions

1. Does the product owner confirm the two vocabulary decisions ("sync configuration", and "run")? The plan records them as unconfirmed (plan line 3992, open questions 1 and 2 of the plan).
2. Should V2 names ("sync project", "diff") have entries that point to the 3.0 term? The CLI keeps `diff` as a hidden alias of `plan` (`infrahub_sync/cli.py` line 2181).
3. Does the documentation say "node" or "object" for what a sync creates in Infrahub? Not decided (plan line 3982).
4. Is "Cadence" a visible label in the web interface? Only code names were found (`frontend/src/features/schedules/cadence-draft.ts`).
5. Which terms marked Proposed or Not decided in the vocabulary page are final? This outline did not read the page.

## Revision in this round
- Work: reorganizing and extending an existing reference page (table to one heading per term, so each term has an anchor and appears in the page's table of contents). Source: the plan entry (plan lines 3949-3996), `dev/guidelines/documentation-vocabulary.md`, `frontend/src/`, `infrahub_sync/account_roles.py`, `infrahub_sync/cli.py`.
- Terms (36): account, adapter, adapter source, API token, apply, cancel, checksum, deletion, destination, finding, Health page, human-friendly ID, idempotency key, kept, left out, log of a sync, mapping, plan, Prefect, problem, Proposed Change, resume, review branch, revision, role, run, schedule, source system, stage, stored credential, sync, Sync API, sync configuration, Sync service, validate, verify, version, web interface, worker.
- Resolved from code: "node" (the vocabulary page now uses node); "Cadence" is a visible section title of the schedule form (`ScheduleFormDialog.tsx:876`); "configuration package" no longer appears in the CLI or frontend.
- Dropped: "writer instructions" ("write plan, not preview or diff"), the `record` entry as a heading (defined in the opening), "withdraw a plan" (inside Cancel), "mapping"-style table columns.
- Gate summaries (written without a user, each continued): scope = rewrite of the whole page; placement unchanged (Reference); no sidebar or URL change.
- Rules read: 01-principles/gate-discipline, 02-workflow/step-0-triage, step-0.5-detect-repo, step-1-preflight, step-2-audit, step-2.5-spec-review, step-2.7-content-audit, 04-infrahub/domain-lifecycles, 01-principles/no-customer-pii, corrections-ledger, 02-workflow/step-3-outline, 04-infrahub/docs-navigation-map, 01-principles/product-terminology, 02-workflow/step-4-create-files, 01-principles/voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, 02-workflow/step-6-build-verify, step-8-cross-reference, 01-principles/audit-rigor, spec-drift, 02-workflow/step-9-pre-pr-audit, step-10-pr-description, step-11-lint-commit-push. Not read: 03-patterns/overview-page-content (not an overview page), 02-workflow/step-5-sidebar and step-7-redirects (no sidebar or URL change).
