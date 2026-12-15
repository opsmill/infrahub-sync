# Outline: Ways to work with Infrahub Sync

Page: `docs/docs/introduction/interfaces.mdx` (new file). Page type: comparison page, a page that helps the reader choose between options.
Plan entry: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), plan.txt lines 660-704.
Repository state read: branch `docs/v3-adapter-pages` at `24b945dac`.

## Decision

- Kind of work: new feature docs. The page replaces the "Choose a client" table of `docs/docs/readme.mdx` (lines 79-90), which lists three clients.
- Scope asked for: the five statements of the plan entry. Scope this outline proposes: the five, with two corrections to statement 4 found in the code (see "What the research changed").
- Left out on purpose: commands, methods and routes (the reference pages), how to do a task in each interface, signing in and tokens (plan line 699).
- Pull request scope: not decided here (outline run only).

## What the research changed

1. Plan statement 4 says "The Python client can resume a sync and manage schedules". The client does much more. `SyncClient` has methods for configurations, plans, runs, resume, cancel, schedules, events, stored credentials, adapters, adapter sources, accounts, roles, tokens, logs and artifacts (`infrahub_sync/client/client.py:439-1700`; method list read for this outline). `docs/docs/reference/python-api.mdx:5-10` says it is the supported Python interface for the Sync HTTP API. The page says the Python client calls the same Sync API as the CLI and the web interface; the capability table is built from the CLI reference and the client methods at drafting time, so no row guesses. Whether the client covers every route of the HTTP API is not confirmed here (`readme.mdx:84` says "typed access to every Sync API resource"; the routes were not compared with the methods).
2. The web interface has an Adapters page that the plan does not list. The main menu holds Configurations, Runs, Schedules, Adapters (shown with the `read-adapters` permission), Credentials (`read-credentials`) and Accounts (`manage-accounts`), plus Health and My account from the header menus (`frontend/src/routes/__root.tsx:520-580`; the two header menus at `__root.tsx:300-360`). The page `docs/docs/introduction/web-interface.mdx` has sections for configurations, runs, plan review, credentials and accounts, and none for schedules or adapters (headings at lines 12, 34, 54, 81, 99). This is outside this page but the capability statement for the web interface depends on it; see question 3.
3. The run page shows logs only when the account holds the `read-logs` permission (`frontend/src/features/runs/RunPage.tsx:678`). Recovery actions exist in the web interface: "Cancel run" or "Withdraw plan", "Resume the sync" and "Resume the apply" (`frontend/src/features/runs/RunActions.tsx:522-538`, `674`). The plan says the capabilities page note ("were not built in the earlier branch check") is out of date (plan line 703); this agrees with the code.
4. Two CLI commands do not call the Sync API as a request that another interface repeats: `configs convert` reads a V1 or V2 file and writes a package on the computer where it runs, and `demo prepare` prepares a demonstration (`dev/knowledge/repository-tour.md`, command surface; `docs/docs/reference/cli.mdx:415`, `950-968`). They are CLI only. The table notes them.
5. The CLI has a JSON output option on 20 options across its commands (`docs/docs/reference/cli.mdx`, `--json` lines, for example 707, 1032, 1067, 1091, 1159). This is the answer to the plan's situation sentence about teams that parse the text output of the V2 CLI. The page names that a JSON option exists and links the CLI reference; which commands have it is for the reference.
6. Approval is removed (ADR 0071; `deploy/install/compose-deployment.mdx:1646-1647`), so the page does not mention approval, `whoami` approval fields or `INFRAHUB_SYNC_REQUIRE_APPROVAL`.
7. `readme.mdx:84` lists "Direct Prefect deployment" as a way to use Infrahub Sync. Direct Prefect planning is retired in 3.0 and refuses every request (`readme.mdx:88-90`; `dev/knowledge/repository-tour.md`, Execution routes). The page lists four interfaces and does not mention it.

## Reader and the situation

- Reader: a person who plans how their team operates Infrahub Sync and chooses, for each person and tool, between the web interface, commands or calls from their own software (plan line 664, a recommendation based on messaging-brief personas that this outline did not open).
- Question: which interface should I use: the web interface, the CLI, the Python client or the HTTP API?
- Situation: teams start syncs from their change management tools, orchestrators and platforms, not only from a terminal. An operator who does not use the CLI needs to confirm that scheduled syncs ran, find out why one failed, and resume or cancel it. The plan cites the capabilities page, roadmap INFP-646 and the messaging brief (Notion, not opened); the plan states that INFP-646 names two customers, and this outline leaves the customers out. The repository supports the operator tasks: runs, results, logs and resume are in all of the interfaces below (`client.py:1455-1700`, `cli.mdx` run commands, `RunActions.tsx`).

## Pattern and placement

- Pattern: comparison page (`03-patterns/comparison-page.md`). Model page: `objects/create-objects.mdx` in the Infrahub documentation (plan line 663; not available in this repository).
- Placement: Introduction, per the plan. Canonical home is this repository (the navigation map: how Infrahub Sync works lives in the satellite repository).
- Length: 60 to 90 lines. No command or code examples (plan line 700).
- Deviation from the comparison-page rule: the rule asks for one example throughout, shown in each option, and the plan asks for no examples because each reference page has them. This outline follows the plan. If the user wants one example, the candidate is "start a plan run", which the four interfaces share (`client.py:601`, `cli.mdx:114`, the Configuration page "Start run" in `frontend/src/features/configurations/`, the HTTP API). Question 4.
- Tabs: not used for the structure of the page, as the rule says. The task pages use tabs, one per interface (plan line 699).

## Section by section

### Opening (no heading)

- States: Infrahub Sync has four interfaces: the web interface, the CLI, the Python client and the HTTP API. All four call the same Sync API, so a sync started in one is listed in the others, and the reader does not have to choose one interface for the whole team. Sources: `docs/docs/plan-and-apply/running-a-sync.mdx:5-7`, `18-19`; `docs/docs/introduction/web-interface.mdx:6-8`; `docs/docs/reference/python-api.mdx:5-8`.
- States who can do what: each person and each script acts as an account. A person signs in with a name and password; a script presents an API token that an account created. The Sync API records each run and change with the name of the account. What a person can do depends on the account, not on the interface. Sources: `docs/docs/deploy/security/accounts.mdx:5-9`; `compose-deployment.mdx:829-846`; `running-a-sync.mdx:21-38`.
- Flag: the plan says all interfaces "use the same Sync API". The sources for the web interface and the client agree; confirmed above.

### Choosing by who or what starts the work (three groups, in the order simplest to most automated)

Group names say what separates the options from the reader's point of view. Proposed names: "A person at a browser", "A person or a script at a terminal", "Your own software". The first holds the web interface, the second the CLI, the third the Python client and the HTTP API. A summary of the groups with one line each, linked to the sections, comes first (the rule's step 2).

Each section has the same three parts: when to use it, what it can do, where its reference page is.

1. Web interface.
   - When: to review plans and follow syncs without a terminal (plan line 675). Labelled as a recommendation in the plan.
   - Can do: register a configuration (an administrator or a Configuration Manager drops a package file onto the page), start a run ("Start a run" dialog), verify and apply a plan, resume or cancel, manage schedules, adapters, credentials and accounts; some actions need a role or an administrator account. Sources: `frontend/src/routes/__root.tsx:520-580`; `frontend/src/features/runs/RunActions.tsx:45-75`, `142-270`, `522-538`, `674`; `frontend/src/features/configurations/PackageDropArea.tsx`; `docs/docs/introduction/web-interface.mdx:12-35`.
   - Reference: "Use the web interface" (`docs/docs/introduction/web-interface.mdx`, exists).
2. CLI.
   - When: for operators and shell scripts (plan line 676). Recommendation.
   - Can do: every command group of `configs`, `runs`, `plan`, `verify`, `sync`, `apply`, `events`, `whoami`, `login`, `logout`, `password`, `tokens`, `accounts`, `credentials`, `schedules`, `adapters` and `demo`; JSON output on 20 options; two commands run locally (`configs convert`, `demo prepare`). `INFRAHUB_SYNC_API_TOKEN` takes precedence over a saved session (project guide `AGENTS.md`, CLI Commands, `login`/`logout`). Sources: `dev/knowledge/repository-tour.md` (command surface); `docs/docs/reference/cli.mdx`, headings and `--json` lines.
   - Reference: `docs/docs/reference/cli.mdx`.
3. Python client.
   - When: for an orchestrator or a service written in Python (plan line 677). Recommendation.
   - Can do: same as the HTTP API, through typed requests and resources; no adapter loading and no local execution; TLS verification on and redirects refused. Sources: `reference/python-api.mdx:5-10`, `13-25`; `client/client.py` method list.
   - Reference: `docs/docs/reference/python-api.mdx`.
4. HTTP API.
   - When: from any other system, for example a platform that cannot import Python (plan line 678; recommendation).
   - Can do: every route of the Sync API: the other three interfaces are clients of it. Source: `docs/docs/reference/sync-http-api.mdx` (174 kB; route list not read in full for this outline); `dev/knowledge/repository-tour.md` (CLI is "a client of the Sync HTTP API").
   - Reference: `docs/docs/reference/sync-http-api.mdx`.

### What each interface can do (the table)

- One table, tasks in rows and the four interfaces in columns, cells "yes", "no" or a short qualifier. A table is acceptable under the comparison-page rule because the cells are short and directly comparable.
- Rows proposed (each filled and checked against the sources at drafting): register or add a version of a configuration; plan, `sync`, verify, apply; read a plan, results, logs, artifacts; resume, cancel, withdraw; schedules; events; stored credentials; adapters and adapter sources; accounts, roles and tokens; convert a V1 or V2 file; prepare the NetBox demonstration.
- Verified for this outline: the CLI and Python client columns for configurations, runs, resume, cancel, schedules, events, credentials, adapters, accounts and tokens (`cli.mdx` headings, `client.py` method list). Not yet verified: the web interface for events and tokens (no events page; the schedule history component reads events, `frontend/src/features/schedules/ScheduleHistory.tsx`); the HTTP API column (follows the client).
- Flag: the plan says the CLI commands and "API actions they use" are listed in one table. This outline reads that as the table above, not a mapping of each command to its route. See question 5.

### What applies whichever interface you choose

- Account and permissions: described in the opening; one sentence and a link to "Manage accounts" (`docs/docs/deploy/security/accounts.mdx`) and "Manage stored credentials" (`docs/docs/integrations/credentials.mdx`).
- Where each task is described: the task pages, with one tab per interface (plan line 699).

### Related

- Links to existing pages only: "Use the web interface", the CLI reference, the Python API reference, the Sync HTTP API reference, "Automate syncs" (`docs/docs/automated-syncs/orchestration.mdx`). The plan's adjacent pages "Script syncs with the Python client", "Call the Sync HTTP API" and "Start syncs from cron, CI or an orchestrator" are not in `docs/sidebars.ts`; the comparison-page rule says to leave out options that do not exist yet, so the page links no planned page.

## Mapping back to sources

| Section | Sources |
|---|---|
| Opening | `running-a-sync.mdx:5-7, 18-38`; `deploy/security/accounts.mdx:5-9`; `reference/python-api.mdx:5-10`; `compose-deployment.mdx:829-846` |
| Web interface | `frontend/src/routes/__root.tsx:300-360, 520-580`; `frontend/src/features/runs/RunActions.tsx:45-75, 142-270, 522-538, 674`; `introduction/web-interface.mdx` |
| CLI | `reference/cli.mdx`; `dev/knowledge/repository-tour.md` (command surface) |
| Python client | `reference/python-api.mdx:5-25`; `infrahub_sync/client/client.py:439-1700` |
| HTTP API | `reference/sync-http-api.mdx`; `dev/knowledge/repository-tour.md` |
| Table | `cli.mdx`; `client.py`; `frontend/src/features/*`; `__root.tsx` |

## Open questions (also appended to the Notion page)

1. When-to-use sentences: the four "when to use" lines are recommendations in the plan (plan lines 673-678). Does the product owner confirm them, in particular "the HTTP API for any other system" and "the CLI for operators and shell scripts"? The sources for them (roadmap INFP-646 and INFP-664, the web interface pull request) were not opened.
2. Python client coverage: does `SyncClient` cover every route of the Sync HTTP API? `readme.mdx:84` says "every Sync API resource"; the plan says the client "can resume a sync and manage schedules" (plan line 687, from an answer to open question 16). The client has far more methods (`client.py:439-1700`).
3. Web interface page: `introduction/web-interface.mdx` has no sections for the Schedules and Adapters pages, which exist in the web interface (`__root.tsx:520-580`). Is the rewrite of that page planned to add them? The plan lists "Configurations, Runs, Schedules, Credentials and Accounts, Health, My account" and no Adapters (plan line 718).
4. One example: the comparison-page rule asks for one example in every option; the plan asks for none. Keep none?
5. The table: does "listed in one table" mean the tasks per interface (this outline) or each CLI command beside its API route (plan line 687)?

## Gate summaries

### Triage

- Kind of work: new feature docs (comparison page). Have: approved plan entry, the CLI reference, the client, the web interface code. Missing: Notion capabilities page, roadmap and messaging brief not opened; the "when to use" sentences rest on the plan.
- Route: 1, 2, 2.5, 2.7, 3. Pull requests: not decided here.
- Rules read since the start: the same fifteen files listed in the triage summary of `dev/specs/docs/introduction-how-it-works.md`, including `03-patterns/comparison-page.md`.

### Audit of existing content

- Sources read: `readme.mdx:79-90`, `introduction/web-interface.mdx` (headings and first 30 lines), `reference/python-api.mdx:1-40`, the client method list, the CLI reference headings, the web interface menu and run actions.
- Inconsistencies reported, not fixed: `readme.mdx:84` (direct Prefect as a way to use Infrahub Sync); `introduction/web-interface.mdx` (no Schedules or Adapters section); `readme.mdx:84-85` (client requirements column names `service` extra, Prefect, a work pool and a worker for the HTTP API, which a person calling the API of an installed service does not need).
- Inbound links: `running-a-sync.mdx:18` links "Use the web interface"; no page links to an interfaces page yet.
- Rules read: none new.

### Comparable docs and gap list

- Comparable products (the rule names Kubernetes Object Management and NetBox Populating Data): not read for this outline; the plan's model page is `objects/create-objects.mdx`. Statement: the comparison step was not done. The groups proposed (a person at a browser, a person or script at a terminal, your own software) follow the comparison-page rule's advice to group by what separates the options for the reader.
- Sourced and proposed: items 1 to 7 under "What the research changed".
- Not sourceable: questions 1 to 5.
- Rules read: none new.

### Outline

- Placement: Introduction, per the plan and the navigation map. Pattern: comparison page. Why-layer: from the plan, with the repository confirming the operator tasks; the V2 contrast is not repeated. Tutorial verdict: not applicable.
- Rules read: none new.

## Revision round (page-introduction-interfaces)
- Resolved from the code: question 3 (web-interface.mdx now has Schedules and Adapters sections), question 2 (the client has no method for `POST /schedules/next-starts`; every other route has one, checked by route path), question 5 (the table keeps tasks per interface; rows added for run logs and events, with an HTTP API sentence instead of a column).
- Left open: question 1 (when-to-use sentences need the product owner).
- Rules read: none new in this round.

### Gate summaries, revision round (rules read in full this round)
- Triage: smaller update to a comparison page (existing page, plan entry exists). Route: 2, 2.5 (plan as recommendations doc), 2.7, 3. One pull request, the coordinator's.
- Audit: the page was read in full. Findings fixed: two false sentences (`demo prepare` and `configs convert` both call the Sync API; "Every action of the other three" overclaimed because the conversion is CLI-only), one figurative verb, one "who or what decides" sentence, headings not in sentence case, missing links to now-existing pages (`automate/python-client.mdx`, `automate/http-api.mdx`, `automated-syncs/external-schedulers.mdx`). Inbound links to this page: architecture.mdx:55, web-interface.mdx:5, how-it-works.mdx:75, readme.mdx:31; none uses an anchor.
- Comparable docs: Kubernetes Object Management and NetBox Populating Data were not re-read this round (not available to this agent); the page keeps the comparison-page structure of the earlier round. The comparison step is not done again.
- Gap list: sourceable items resolved in the page; not sourceable: question 1 (when-to-use sentences). Per the guardrail the sentences stay, marked with a TODO.
- Outline: unchanged structure (three groups, same three parts per interface, tasks table, next steps).
- Rules read since the last gate: all files in the Start, Research, Plan, Draft, Build and Ship rows of SKILL.md "Required reads" for a smaller update, plus `02-workflow/step-2.5-spec-review.md` and `03-patterns/comparison-page.md`. Not read: `02-workflow/step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change), `03-patterns/decision-rules.md` and the single-page-merge, hub, tutorial files (not a new-feature or reorganization page), `01-principles/tutorial-shape-test.md` (no tutorial in scope), `_checklist.md` and `_sections.md` (indexes).
