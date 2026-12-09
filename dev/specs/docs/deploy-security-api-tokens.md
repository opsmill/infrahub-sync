# Outline: Create API tokens (`docs/docs/deploy/security/api-tokens.mdx`)

Plan entry: plan.txt line 3290 (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93).
Branch: `docs/outline-section-deploy-b`, built on `docs/v3-adapter-pages` (24b945dac). The page does not exist yet (plan status `[rewrite]`); its content is in `docs/docs/deploy/security/accounts.mdx` today.

## Decision

- Kind of work: new page that moves and rewrites content from accounts.mdx. Page type: how-to, with a tab for the web interface and a tab for the CLI.
- Length: 50 to 90 lines (plan line 3333). One example for each interface; no output beyond the columns of `tokens list`.
- Pattern: single page. Placement: Deployment, security (docs-navigation-map.md, "User Management & Security", which lists API tokens).
- What the research changed: the plan's sources (accounts.mdx lines 116-240 at the old path) cover only the CLI. In the current accounts.mdx the sections are "Give a script an API token" (359-405), "View and delete the tokens of another account" (406-420), "Manage accounts in the web interface" (263-309, with **My account** at 271-285) and "Disable an account" (465-487). Because of the roles of #466, an Account Manager, not only an administrator, views and deletes another account's tokens (accounts.mdx:406-409), and a new account needs no role to plan and apply (accounts.mdx:384-388). The plan says "administrator" only.
- Pull request scope: one pull request for the four pages of this group.

## Reader and situation

- Reader: a person who writes a script, a CI job or an integration that calls Infrahub Sync, or an administrator or Account Manager who deletes a token that may be known to someone else.
- Reader question: how do I give a script its own access to Infrahub Sync, and remove it without affecting anyone else?
- Why-layer (sourced): before 3.0 every caller used one shared token written in the deployment file; each script now gets its own token, each sync names the account that started it, and a token can be deleted without affecting others. Source: roadmap, INFP-779, "Why now" and Customer Impact (https://app.notion.com/p/422228b830258110acc4c9b44af1b9cc), as cited in plan line 3297.

## Sections

| # | Heading | What the section states | Sources |
|---|---|---|---|
| 1 | Opening | An API token is a value that a script sends instead of a password. It acts as the account that created it, and Infrahub Sync records each action with that account's name. The CLI, the Python client and the HTTP API accept a token; the web interface does not. | accounts.mdx:359-361, 380; reference/python-api.mdx:15-31; reference/sync-http-api.mdx (Authorization header; line to be found again) |
| 2 | Choose the account | A script that should keep working when a person leaves needs an account of its own, such as `ci-nightly`, because disabling an account deletes all its tokens. A new account has no role and needs none to plan and apply; a role is granted only when the script manages a resource, for example the Configuration Manager role to register configuration versions. | accounts.mdx:401-405, 384-388, 465-478 |
| 3 | Create a token (tabs: CLI, web interface) | CLI: `infrahub-sync tokens create NAME`; the value is the only line printed on standard output; the Sync API does not show it again. `--expires 2027-01-31` sets the last day, in UTC; without it the token does not expire. Web interface: **My account**, create a token with an optional expiry; a date alone means 23:59:59 UTC; the value is shown once with a **Copy** action. Store the value in the secret store of the system that runs the script. | accounts.mdx:359-383, 271-285 |
| 4 | Use the token | CLI and Python client read `INFRAHUB_SYNC_API_TOKEN`; the Python client also takes the token when it is created; the HTTP API takes `Authorization: Bearer <token>`. `infrahub-sync whoami` prints the account that owns the token, with its roles. | accounts.mdx:368-381; reference/python-api.mdx:15-31; reference/sync-http-api.mdx |
| 5 | View and delete your tokens | `tokens list` shows name, token ID, creation date, expiry date and date of last use, never the value; `tokens delete TOKEN_ID` deletes one; the Sync API then refuses the value. Web interface: view and delete on **My account**. | accounts.mdx:385-404, 271-285 |
| 6 | Delete the token of another account | An administrator or an Account Manager runs `infrahub-sync accounts tokens ACCOUNT` and `infrahub-sync accounts delete-token ACCOUNT TOKEN_ID`, without signing in as the account; the other tokens and sessions of the account keep working. | accounts.mdx:406-420 |
| 7 | What Infrahub Sync does on its own | Shows the value once; refuses a deleted or expired token; deletes every token of a disabled account; records the date each token was last used. | accounts.mdx:385-404, 465-478 |
| 8 | Related pages | Manage accounts; Call the Sync HTTP API; Script syncs with the Python client; Start syncs from cron, CI or an orchestrator. Elsewhere: the `admin` token (Configure Infrahub Sync), the `worker` token (Protect stored credentials and secrets), the `--json` output (CLI reference). | plan lines 3326-3332 |

Flagged in the outline:

- Section 2: the roles are the result of #466 (merged into the #463 branch, per plan line 3098). If #463 changes the role names before 3.0, section 2 and 6 change.
- Section 4: "the Python client takes the token when it is created, or reads the same variable" comes from the plan; verified only against the reference page lines 15-31, not against client code.

## Corrections ledger

No corrections from the user yet.

## Gate summaries

Step 0 (triage). Kind of work: new page that moves content out of accounts.mdx. Missing: nothing blocks the outline. Route: Step 1, 2, 2.7, 3. Pull requests: one. Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

Step 2 (audit). Read: accounts.mdx 194-210, 263-309, 359-420, 465-487; reference/python-api.mdx 15-45 by search. Finding: the web-interface path (**My account**) already has text in accounts.mdx; the page must carry both tabs. Inbound links: accounts.mdx sections will point to the new page; the full list is not searched. Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

Step 2.7 (comparable docs and code). Comparable page: the plan's model page (Infrahub `managing-api-tokens.mdx`); no external product page read. Code checked: cli_accounts.py (`tokens` commands, `--expires`, lines 81, 235-254, 349-365). Differences from the plan: Account Manager can delete another account's tokens; no role is needed to plan and apply. Domain lifecycle (tokens): create, view, use, expire, delete, and deletion by account disable, all covered. Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

Step 3 (outline). Scope: new page, sections 1 to 8. Placement: Deployment, security. Pattern: single page. Why-layer: sourced. Tutorial verdict: not applicable. Pull request scope: one. Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`.

## Open questions (only the user, the product owner or a maintainer can answer)

1. Will tokens get a scope of their own? Not known. With the roles of #466 the Sync API reads an account's roles at each request, so a revoked role is refused at the next request of its tokens. Source: plan line 3337.
2. After #463 reaches the V3 branch, do the role names used in sections 2 and 6 stay the same? Source: plan line 3098.
3. Should accounts.mdx keep its "Give a script an API token" section as a short pointer, or lose it? Source: accounts.mdx:359-420.
