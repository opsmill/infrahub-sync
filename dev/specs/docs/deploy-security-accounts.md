# Outline: Manage accounts (`docs/docs/deploy/security/accounts.mdx`)

Plan entry: plan.txt line 3230. Page type: how-to, with a tab for the web interface and a tab for the CLI. Kind of work: rewrite (604 lines before). The plan's target is 120 to 180 lines. The roles of spec 034 (four management roles, role requests and the credential handoff, all in the code at the branch head) add content that the plan entry describes only in its last bullet, so this page is longer than the target.
Gate summaries (the user is not available):

- Step 0 triage: rewrite in place. The page already describes the four roles and no plan approval. Its faults are length, content that belongs elsewhere (the `admin` and `worker` accounts, signing in, tokens, `--json`), and a repository-checkout note.
- Step 2 audit against the code: `infrahub_sync/account_roles.py` (four roles and the permissions of every account), `infrahub_sync/cli_accounts.py` (the commands `list`, `create`, `set-password`, `unlock`, `disable`, `enable`, `roles`, `grant-role`, `revoke-role`, `role-requests`, `decide-role-request`, `handoff`, `set-level`, `delete`, `tokens`, `delete-token`), `frontend/src/routes/accounts.tsx` (the **Create an account** button and the Actions menu labels). Both agree with the old page.
- Step 2.5 and 2.7: the plan entry is the approved structure. The roles come from spec 034 and the code. No Notion access.

## Reader and situation

- Reader: an administrator of Infrahub Sync, or an Account Manager.
- Reader question: how do I give each person on my team their own sign-in, and remove it when they leave?

## Sections

| # | Heading | States | Source |
|---|---|---|---|
| 1 | Opening | An account has a name, a password, the administrator level or not, and roles. Changes need no edit of `.env`, except for `admin`. | old page lines 5-14 |
| 2 | Built-in roles (anchor kept) | What every account can do; table of four roles; combination rules; actions that need an administrator. | account_roles.py; old page lines 20-66 |
| 3 | Sign in from a workstation (anchor kept) | Short: `infrahub-sync login`, the session, the idle period. Links to Install Infrahub Sync for the rest. | old page lines 211-243 |
| 4 | The `admin` account (anchor kept) and the `worker` account | Short; link to "Configure Infrahub Sync" and "Manage stored credentials". | old page lines 172-209 |
| 5 | Add a person (tabs) | Create with a first password of 12 to 1,024 characters; the person replaces it. | cli_accounts.py; accounts.tsx |
| 6 | Change what an account can do | Table of actions by interface. Grant and revoke a role, role requests, credential handoff, administrator level. | old page lines 68-170, 488-504 |
| 7 | When a person cannot sign in | Lost password; refusal after 5 failed sign-ins in 15 minutes (anchor kept). | old page lines 421-463 |
| 8 | Disable an account (anchor kept) and Delete an account | Which to choose; what a deletion removes and keeps. | old page lines 465-554 |
| 9 | Give a script an API token (anchor kept) | One short section that links to "Create API tokens". | api-tokens.mdx |
| 10 | What someone who knows an account name can do | Security review facts. | old page lines 556-574 |

Left out: the `--json` list (the CLI reference), "uv run" note (contributors), the long web-interface walkthrough (the web interface page), the pages of **My account** (the API tokens page).

## Open points

- Whether the defaults (5 failed sign-ins, 15 minutes, 8-hour idle session) suit customer policies is not known.
- Single sign-on is planned after 3.0.

## Round 2 gate summaries (rewrite pass against code at branch head)

- Kind of work: smaller update to a page that was already rewritten. Read: whole page, plan entry (plan.txt 3230-3290), all callers of its anchors (`built-in-roles`, `sign-in-from-a-workstation`, `the-admin-account`, `end-a-refusal-after-repeated-failed-sign-ins`, `disable-an-account`, `give-a-script-an-api-token`; all kept).
- Findings against code: (1) `grant-role`, `revoke-role`, `decide-role-request` have no `--reason` (`cli_accounts.py` 552-606), so "each command accepts --reason" was false. (2) Name rule is 1-64 of letters, digits, `. _ @ -`, first a letter or digit, case-insensitive, four reserved names (`account_actions.py` 96-110, `client/models.py:123`); the web hint "without spaces" is looser. (3) The worker has three routes at head (`credential_routes.py` 178, 198, 219); the page described only run credentials. (4) Handoff needs a password different from the current one (`account_actions.py:1069`). (5) Own password change keeps the current session (`account_actions.py:1176`). (6) Deletion keeps role requests and decisions (`cli_accounts.py:656`). (7) The web interface lists role requests with Approve and Decline (`RoleRequests.tsx`). (8) Added Python client and HTTP API tabs to "Add a person"; the reference pages document the methods and routes.
- Rules read since the last gate: all files of the Start, Research, Plan (smaller update), Draft, Build and Ship rows (`01-principles/gate-discipline.md`, `no-customer-pii.md`, `corrections-ledger.md`, `product-terminology.md`, `voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`, `audit-rigor.md`, `spec-drift.md`; `02-workflow/step-0`, `0.5`, `1`, `2`, `2.7`, `3`, `4`, `6`, `8`, `9`, `10`, `11`; `04-infrahub/domain-lifecycles.md`, `docs-navigation-map.md`). Not read: `03-patterns/overview-page-content.md`, `comparison-page.md` (page is neither), `step-2.5-spec-review.md` (no outline handed over beyond the plan entry), `step-5`, `step-7` (no sidebar or URL change).
