# Outline: Use the web interface

Page: `docs/docs/introduction/web-interface.mdx`. Plan entry: plan.txt line 705. Kind of work: rewrite of an existing page. Pattern: overview of the web interface, one short section per page of the interface (model: Infrahub `overview/explore.mdx`).

## Decision

- Reader: an operator or reviewer who works without a terminal, or an administrator (plan.txt lines 709-711). Reader question: which page of the web interface do I open for each task?
- Length target 80 to 120 lines, one section and one screenshot per page, no CLI commands because each task page has a CLI tab (plan.txt line 746). The old page has 175 lines, of which 60 lines are CLI command blocks.
- The CLI blocks move out. Their target pages exist and show the same commands: `mapping/register-and-validate.mdx`, `plan-and-apply/create-review-apply.mdx`, `integrations/credentials.mdx`, `deploy/security/accounts.mdx`. Not re-checked page by page whether every command listed on the old page is on its target page; noted in `intro.questions.md`.

## Facts checked at the branch head

1. Main menu, in order (`frontend/src/routes/__root.tsx` lines 521-582): Configurations, Runs, Schedules, Adapters, Credentials, Accounts. The plan lists no Adapters page; the code has one, so the page gets a section for it. Adapters is shown when the account has `read-adapters`, which every human account has (`infrahub_sync/account_roles.py` lines 69-98).
2. Credentials: every account views names and fields (`read-credentials`); creating, changing and deleting needs `manage-credentials`, which the Credential Manager role and administrators hold (`account_roles.py` lines 62-67). The plan says "only an administrator changes them"; the code and the vocabulary list say Credential Manager or administrator. The page follows the code.
3. Accounts page: shown with `manage-accounts` (Account Manager role or administrator; `account_roles.py` line 66).
4. Health page: opens from the status menu of the header (`__root.tsx` lines 278-287), heading "Health" (`HealthPage.tsx` line 79).
5. My account: opens from the account menu with Sign out (`__root.tsx` lines 300-360).
6. Start a sync: "Start run" on a configuration's page opens "Start a run" with "Plan for review" and "Sync without review"; the buttons are "Create plan" and "Sync now" (`StartRunDialog.tsx` lines 55-60, 184, 255; `ConfigurationPage.tsx` line 313).
7. A run's page: "Check the plan", "Apply", "Resume the sync" or "Resume the apply" (`RunActions.tsx` lines 57-63, 483, 704), "Cancel run" (vocabulary list). "Review" opens the plan for a run whose plan awaits review, otherwise the button reads "View changes" (`ChangesDock.tsx` line 227).
8. Sign-in: heading "Sign in to Infrahub Sync" (`sign-in.tsx` line 61), one refusal message (`sign-in.tsx` line 12). Idle period `INFRAHUB_SYNC_SESSION_IDLE_SECONDS`, default 28800 seconds (`infrahub_sync/service/settings.py` lines 72 and 93).

## Sections

1. Opening: what the web interface is and who it is for; the address and the sign-in.
2. Menu pages, in menu order: Configurations, Runs, Schedules, Adapters, Credentials, Accounts. Each states what the reader does there and links to the task page. The Configurations section includes where a sync starts. The Runs section includes the actions of a run's page.
3. Pages outside the menu: Health, My account.
4. Who sees what (roles).
5. Open the web interface (anchor `open-the-web-interface`, kept): the address, sign-in, sessions.
6. Anchors kept because other pages link to them: `manage-accounts`, `manage-credentials`, `open-the-web-interface`.

## Not moved

- Registration by drop area: stays as one sentence here; the full text is in `mapping/register-and-validate.mdx#web-interface-checks-and-refusals`.
- The sentence about requests outside `/api` and `INFRAHUB_SYNC_API_URL` (old lines 170-175) belongs to the HTTP API and CLI pages. Not placed on a target page by this rewrite, so one sentence stays under "Open the web interface" with a link to the HTTP API page.


# Gate summaries, second round (full process, written in place of live gates; the user is not available)

Rules read for this round, all by the Read tool: SKILL.md; `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `02-workflow/step-2.5-spec-review.md` (no recommendations document; the approved plan entry is the structure), `03-patterns/decision-rules.md`, the pattern files, `01-principles/tutorial-shape-test.md`, `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (no tutorial, no new page, no sidebar or URL change). Step 7 skipped: the URL does not change. Step 5 skipped: the sidebar does not change. Step 11 push and pull request skipped by the brief.

## Step 0 gate: kind of work

A smaller update to an existing page, with a full re-check of every statement against the code. The page was rewritten in an earlier round and only its front matter was changed in the first pass of this round, which was not enough. Route: Step 1 to Step 2 to Step 3 (no recommendations document). One pull request, made by the coordinator. Remote is `opsmill/infrahub-sync` (docs in `docs/docs/`, Docusaurus sidebar, build `pnpm run build`, lint `rumdl` and Vale); the Infrahub-main defaults of Step 0.5 do not apply, and the equivalents are the ones the brief names.

## Step 2 gate: audit of the page

Read the whole page, section by section (113 sentences and list items after the edit). Findings, section by section, each checked in `frontend/src/features/` or `frontend/src/routes/__root.tsx`:

- Configurations: the search matched "name, source system, destination, branch or mapped kind"; the code matches names, IDs, systems, hosts, branches and kinds (`ConfigurationsPage.tsx` line 661). The groups are "Needs your attention", "Running", "No current plan" and "In sync" (lines 286-317). Corrected.
- Start a sync: the dialog also has a destination branch field that is fixed when the version sets a branch and absent when the destination has no branches, an optional Reason field, and a confirmation that "Sync now" requires (`StartRunDialog.tsx` lines 164-446). Only the latest version can be synced without review: an earlier version shows "Plan version N" (`ConfigurationPage.tsx` lines 305-319). Corrected.
- Runs: filters are All, Needs action, Running, Failed, Applied, plus a search over configuration, version, run ID, branch, state and the account (`RunsPage.tsx` lines 57-63 and 467). "Review" appears only when the plan awaits review, otherwise "View changes" (`ChangesDock.tsx` line 227). "Apply" shows the number of changes and asks for the destination branch to be typed; a plan can be applied once (`RunActions.tsx` lines 423-440; `RunPage.tsx` line 646). "Cancel run" reads "Withdraw plan" on a finished plan (`RunPage.tsx` line 627). "Plan again" and "Plan version N" exist (line 657). The sections of a run page are Timeline, Files kept for this run, Credentials used and Details (`RunTimeline.tsx` line 586, `run-sections.tsx` lines 141 and 290, `CredentialsUsed.tsx` line 78); the page said "results". Corrected.
- Schedules: groups Needs action, Active, Paused and a Deleted tab; actions Change, Pause, Resume, Take over, Delete; the form has Configuration, Cadence (a helper that writes the cron expression), Runs and Writing (`SchedulesPage.tsx`, `ScheduleFormDialog.tsx` lines 98-150, `CadenceField.tsx` line 81). The page named only create, pause and delete. Corrected.
- Adapters: a side list filters by adapter source; an Adapter Manager installs and updates, an administrator adds sources (`AdaptersPage.tsx` lines 1-6 and 537-579). Corrected.
- Credentials: search by name, description or account; the row shows description, fields, revision and who changed it; actions Change value, Edit description, Delete (`CredentialsPage.tsx` lines 37-39, 118, 177). Page said "revisions" only; added the description and the delete action.
- Accounts: a row shows administrator or not, the roles, and Active or Disabled; role requests are listed under the table (`accounts.tsx` lines 381-388 and 253). The page said "level". Corrected.
- Health: opens from the status popover with the link "Open the Health page" (`__root.tsx` lines 207-283). My account: Access (roles and permissions), Password, API tokens; `admin` sees a read-only token list (`account.tsx` lines 62-90 and 260-263). Corrected.
- Sign in: three messages, not one (`sign-in.tsx` lines 11-15); the `401` for a refused sign-in and for a refused name is one message (`account_actions.py` line 316). Corrected.
- Roles: the Credential Manager also deletes credentials, and an Account Manager manages only accounts that are not administrators (`documentation-vocabulary.md` roles; `deploy/security/accounts.mdx` built-in roles). Corrected.
- Statements that the code confirmed without change: the main menu order and the permissions that show each entry (`__root.tsx` lines 521-582); every account holds the plan, sync, apply and resume permissions (`account_roles.py` lines 69-98); the idle period default 28800 seconds (`settings.py` line 93); an administrator's new password and a disable end the sessions, and a self password change keeps the current session (`account_actions.py` lines 878 and 1136-1176); the session token is stored in `localStorage` and shared by tabs (`api/token.ts`); the web interface is served at the root and the Sync API under `/api` (`web.py`; `docker-compose.yml` line 334).

Anchors that other pages link to are kept: `open-the-web-interface`, `manage-credentials`, `manage-accounts`. Inbound links (grep): `mapping/register-and-validate.mdx`, `introduction/architecture.mdx`, `deploy/install/configure.mdx`, `get-started/install.mdx` all use `#open-the-web-interface`.

## Step 2.7 gate: comparable docs and gaps

Lightweight pass for a page that lists the screens of an interface. The closest page in our own docs is the plan's model, `overview/explore.mdx` in the Infrahub documentation (one section per screen, each linking to the task page); not re-read, as the structure was agreed in the plan. Sourceable gaps were all closed from the code (above). Not sourceable, kept as placeholders: the four screenshots that do not exist. Lifecycle check (domain-lifecycles has no row for this domain): the page now covers start, plan, check, apply, resume, cancel and withdraw for a run, and create, change, pause, resume, delete and take over for a schedule. Missing from the page by design: configuration deletion (the code has no such action in the features read), and the run artifacts, which the task pages cover.

## Step 3 gate: outline

Unchanged from the first round: placement `introduction/web-interface.mdx`, overview of the web interface (one section per screen), no CLI blocks. What the research changed: each section now names the labels the screen shows and what the reader decides there, so the reader can find a button by its name. Scope: the requested change was "check every statement against the code"; the fuller rework (restructure) was not needed, because the audit found no structural weakness. Left out and why: step-by-step tasks (they are on the task pages, with web interface tabs); the Prefect status text of the header (internal).

## Step 4 self-review

Subject walk, verb walk and naturalness read: `dev/specs/docs/introduction-web-interface.checks.md` (113 sentences, 3 rewritten; 34 verbs, 2 replaced). Absence questions: the page names the situation (an operator who works without a terminal) in its opening; every `##` opener says what the section is for; after reading, the reader can decide which page to open and why a button is missing.

## Step 9 audit

Factual pass: every label above was re-read in the component that renders it, after the edit. Placement: file path unchanged. Customer data: none; the only addresses are `127.0.0.1:8001`. Voice failure modes: no absence-values, no marketing; "illustrative data" kept as the screenshots' caveat. Terminology: "sync" in text, "run" only for the Runs page, the "Cancel run" button, "Start run" and "Start a run"; "sync configuration" then "configuration"; "stored credential"; "adapter source"; "administrator". Corrections ledger: no corrections in this session. Overview content check: part 2 (situation) is in the opening; part 4 (paths) is the menu order with one line each; part 5 is the links in each section. Thin-input tell: not triggered.

## Step 10: verification line for the coordinator

Build and lint: see the report. Rules read: the list at the top of this section. Open items: four screenshot placeholders remain because the screenshots do not exist.
