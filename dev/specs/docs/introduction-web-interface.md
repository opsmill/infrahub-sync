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
