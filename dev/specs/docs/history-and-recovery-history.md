# Outline: View sync history

File: `docs/docs/history-and-recovery/history.mdx`. Plan entry: plan.txt line 2119 ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
Source paths are at branch `docs/v3-adapter-pages`.

## Decision

- Kind of work: merge of existing material into a new page. Page type: how-to (task quadrant), with a tab for each interface (web interface, CLI). Model: the Infrahub activity-log page (where the list is, how to filter it, what an entry shows).
- Scope option 1 (recommended): 70 to 110 lines as in the plan. One example of the list and one of a record. No description of every field.
- Scope option 2: add a field-by-field table. Not recommended: the HTTP API reference holds it (`reference/sync-http-api.mdx`).
- Placement: Sync repo, section "Sync history and recovery". Pull request: one for the section.
- What the research changed: `--reason` is not accepted by `runs logs` and `events` (see Corrections), so statement 5 changes.

## Page structure

1. Opening: a team finds a past sync, and reads who started it, with which version, what it planned and how it ended. Sources: plan.txt 2124-2126.
2. "What the history holds" (statement 1). One paragraph: every sync, started by a person or a schedule, with the configuration and version (`CONFIG_ID@VERSION`), destination branch, phase, outcome, the account and the start time. The web interface and the commands call each sync a "run". Sources: `running-a-sync.mdx:555-560`.
3. "Find a sync" (statements 2 and 3), tabs.
   - Web interface tab. The **Runs** page has the tabs All, Needs action, Running, Failed and Applied (`RunsPage.tsx:57-62`), a search by configuration, version, run ID, branch, state or account (`RunsPage.tsx:467`), a filter by configuration (`:451`) and, for an account that may list schedules, a filter by schedule (`:454-460`). It loads recent syncs only: "Older runs are not loaded, so search and filters do not cover them" (`RunsPage.tsx:340`).
   - CLI tab. `runs list` prints one line per sync, newest first. `--config` and `--version` (requires `--config`) filter; `--trigger-type` (manual or scheduled) and `--schedule` also filter (`cli.py:2465-2467`). It prints 50 at a time, `--limit` up to 200, `--all` reads every page (`running-a-sync.mdx:563-575`). Example: the command and two lines of output, from the page at `:560-575`. Output lines not re-run; copy from the existing page.
   - Latest sync per version: `configs versions CONFIG_ID` shows `latest_run` and `latest_applied_run`. The latest applied sync can be an older plan applied after a newer one (`running-a-sync.mdx:573-584`).
4. "Read one sync's record" (statement 4), tabs.
   - Web interface: the page of a sync shows its timeline, files, credentials used and results, and for a scheduled sync the schedule and start time (`introduction/web-interface.mdx:34-38`; `RunTimeline.tsx`, `CredentialsUsed.tsx`; orchestration.mdx:446-450).
   - CLI: `runs show`, `runs results`, `runs artifacts`, `runs plan` for the saved plan (`web-interface.mdx:47-66`). One example of `runs show` output, taken from `running-a-sync.mdx:787-792` only if it shows who started the sync; otherwise open question 4.
5. "Read the log and the events" (statement 5). `runs logs RUN_ID` with `--stage` and `--follow`, and `events --run-id`, read through the Sync API and need no access to Prefect (`cli.py:2853-2856, 2934`; `running-a-sync.mdx:721-722`; `reference/sync-http-api.mdx:1536-1537`).
   - Correction: the plan says the reason given with `--reason` is recorded with each request. `--reason` is accepted by `configs register`, `configs version`, `plan`, `verify`, `sync`, `apply` and `runs cancel` (`running-a-sync.mdx:1026-1031`) and `runs resume` (`cli.py:2568`), not by `runs logs` or `events`. The page says that the service records every request with the account and, when one is given, the reason.
6. "Find the Prefect flow runs of a sync" (statement 6). For a person who operates Prefect: tags `run:`, `config:`, `config-version:`, `stage:`; `prefect_flow_run_url` in `runs show` when the Sync API has a Prefect UI address. Source: `running-a-sync.mdx:601-621`. Keep to five lines and link to the Prefect section of the orchestration page.
7. "What does not survive" (one sentence). A reset or an upgrade deletes the history (`compose-deployment.mdx:1625-1627`). Link to the overview.
8. Next: "Recover a failed sync" and "Manage schedules" (history of a schedule, including skipped and missed starts; `orchestration.mdx:431-445`).

## Corrections to the plan entry

- Plan approval fields are not mentioned (PR #471, ADR 0071).
- `runs list --trigger-type` and `--schedule` are in the code (`cli.py:2465-2467`) and the CLI reference, not in `running-a-sync.mdx`.
- Lines of the plan's sources moved: the current entry's `running-a-sync.mdx:579-643` is `:555-621` here.

## Gate summaries

### Step 0 (triage)
- Kind of work: new page assembled from existing material (merge). Route: Step 1, 2, 2.7, 3. One pull request for the section.
- Missing: the product owner's answers to the questions below; none blocks the outline.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Step 2 (audit)
- Source pages read: `plan-and-apply/running-a-sync.mdx:555-660`, `introduction/web-interface.mdx:34-66`, `automated-syncs/orchestration.mdx:431-450`.
- Inbound links to fix at Step 8 (not done now): `introduction/web-interface.mdx`, `running-a-sync.mdx` ("Find runs").
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Step 2.7 (comparable docs and code check)
- Comparable docs: not read again here (token budget). The Infrahub activity-log page is the model named in the plan.
- Code checked: `RunsPage.tsx:50-62, 340, 451-467`; `cli.py:2465-2467, 2853-2856, 2934`.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Step 3 (outline)
- Pattern: single page with tabs per interface, as in the plan.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`. The comparison-page and decision-rules files are not required for a how-to.

## Open questions

1. How many syncs does the web interface load before it says older ones are not loaded? Not stated in `RunsPage.tsx:340`; not checked further.
2. What does the list and the record show for a sync whose destination is not Infrahub, which has no branch? Source: plan.txt 2177.
3. Does the Runs page filter by schedule for every account? The code shows it only for accounts that may list schedules (`RunsPage.tsx:120`). The page should name the permission; the exact role name is not checked.
4. Does `runs show` print the account that started a sync? The list prints "the actor" (`running-a-sync.mdx:556`); `runs show` output is not confirmed in the sources read.
5. Which retention statement should the page make: none, or the roadmap's "Records are kept until a retention policy exists"? Source: plan.txt 2117.
