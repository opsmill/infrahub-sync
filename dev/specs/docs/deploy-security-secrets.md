# Outline: Protect stored credentials and secrets (`docs/docs/deploy/security/secrets.mdx`)

Plan entry: plan.txt line 3340 (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93).
Branch: `docs/outline-section-deploy-b`, built on `docs/v3-adapter-pages` (24b945dac). The page does not exist yet (plan status `[merge]`).

## Decision

- Kind of work: new page that merges content from credentials.mdx, compose-deployment.mdx, kubernetes.mdx and day-2-operations.mdx. Page type: how-to.
- Length: 80 to 120 lines (plan line 3381). No list of routes, and no detail of how values are replaced in text.
- Pattern: single page. Placement: Deployment, security (docs-navigation-map.md, "User Management & Security").
- What the research changed: plan line numbers point at old paths. Current sources: `docs/docs/integrations/credentials.mdx` ("The `worker` account" 286-326, "The encryption key" 327-365), `docs/docs/deploy/install/compose-deployment.mdx` (104, 192, 228, 361-375), `docs/docs/deploy/install/kubernetes.mdx` (145-224, 359-390), `docs/docs/deploy/observe/day-2-operations.mdx` ("Change credentials" 135-172).
- Code and docs disagree on the worker routes: the plan says "two routes only", credentials.mdx:310 and accounts.mdx:202 say "three", and the code registers two (infrahub_sync/service/credential_routes.py:172 and 192). The page states two and the other two pages need a correction (question 1).
- Pull request scope: one pull request for the four pages of this group.

## Reader and situation

- Reader: the person who runs Infrahub Sync, preparing it for production or answering their security team about where the passwords of the systems a sync reads from and writes to are kept.
- Reader question: where does Infrahub Sync keep the passwords and tokens of our systems, who can read them, and what must I protect?
- Why-layer (sourced): V2 read source tokens from environment variables on the host that ran the sync, and people signed in with a shared token in clear text in the deployment file. A team preparing for production must show that no password or token is in a configuration file or in version control, and know which few values protect the rest: the encryption key and the worker token. Sources: roadmap INFP-779 "Why now" (https://app.notion.com/p/422228b830258110acc4c9b44af1b9cc); capabilities page "Store credentials encrypted" (https://app.notion.com/p/ad3228b830258330bc3a81fe0bb242ab); deploy/maintain/v2-to-v3.mdx.

## Sections

| # | Heading | What the section states | Sources |
|---|---|---|---|
| 1 | Opening | Where each secret is kept and what the reader must protect: the encryption key, the worker token, the files that hold them. | plan line 3343 |
| 2 | Where values are kept | An administrator or a Credential Manager stores each password and token of a system that a sync reads from or writes to; the Sync API encrypts it with the encryption key. A configuration names the credential and never holds a value. Only `sync-api` holds the key. Only the `worker` account receives a value, for a run in progress; no role, the administrator level included, lets a person read one. | credentials.mdx:41-75, 327-330; accounts.mdx:57-58, 202-206; compose-deployment.mdx:361 |
| 3 | The encryption key | 32 bytes, base64-encoded, `INFRAHUB_SYNC_ENCRYPTION_KEY`; generate with `head -c 32 /dev/urandom \| base64`. Keep a copy outside the installation: a database copy without the key reveals no value, and a restored database is of no use without the key it was written with. Changing the key is not supported in this version. | credentials.mdx:327-348; compose-deployment.mdx:104, 375 |
| 4 | If the key is lost | `credentials list` and `credentials show` still work; a run that needs a value fails before reading the source with `credential-undecryptable`; a Credential Manager or an administrator runs `credentials set NAME` for every name. No package is registered again. | credentials.mdx:349-365 |
| 5 | The `worker` token | Workers read the values of a stage from the Sync API with one shared token, `INFRAHUB_SYNC_WORKER_TOKEN`, set on `sync-api` and every `sync-worker`; at least 16 printable ASCII characters; must not equal the `admin` token. The account has no password, cannot sign in, is not an administrator, holds no role, and calls two worker routes. A worker receives values only for a stage it has claimed and that has not finished; an apply, a verify and a resume get the destination credential only. One worker cannot be revoked alone. To change the token: edit it, then recreate `sync-api` and every worker. | credentials.mdx:286-326; infrahub_sync/service/credential_routes.py:172, 192; accounts.mdx:194-209 |
| 6 | What is hidden in logs and saved plans | Passwords and tokens are replaced in logs and saved plans, except values shorter than six characters, which still appear. | infrahub_sync/execution.py:135, 274; plan line 3347 |
| 7 | The files that hold the values | Docker Compose: `.env`. Kubernetes: the Secret named in `credentials.existingSecret`. Never load `.env` into a shell with `source`; never put a credential on a command line. Restrict access to these files; keep the Sync API on 127.0.0.1 or behind TLS. | compose-deployment.mdx:182-256 (to be re-read at drafting); kubernetes.mdx:145-224; day-2-operations.mdx:135-172 |
| 8 | Related pages | Store source credentials (create, change); Manage accounts and Create API tokens (people and scripts); Configure Infrahub Sync (the `admin` account). An external secret store is planned after 3.0 (INFP-780) and is not documented. | plan lines 3372-3380 |

Flagged in the outline:

- Section 7: the statements on `source`, command lines and 127.0.0.1 come from the plan; the exact current lines in compose-deployment.mdx were not re-read for this outline.
- Section 5: "calls two worker routes" follows the code, not credentials.mdx.

## Corrections ledger

No corrections from the user yet.

## Gate summaries

Step 0 (triage). Kind of work: new page assembled from existing content. Missing: nothing blocks the outline. Route: Step 1, 2, 2.7, 3. Pull requests: one. Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

Step 2 (audit). Read: credentials.mdx 41-75, 286-365; accounts.mdx 194-209; compose-deployment.mdx 104, 361-375; kubernetes.mdx 145-224 by search. Findings: the worker route count is inconsistent across three places; credentials.mdx names a Credential Manager role that the plan's item 1 predates. Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

Step 2.7 (comparable docs and code). Comparable page: the plan's model page (Infrahub production-deployment `overview.mdx`); no external product page read. Code checked: credential_routes.py (two worker routes), execution.py (six characters). Domain lifecycle (credentials): create, change, delete and use are on "Store source credentials"; this page covers key, worker token, files and loss. Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

Step 3 (outline). Scope: new page, sections 1 to 8. Placement: Deployment, security. Pattern: single page. Why-layer: sourced. Tutorial verdict: not applicable. Pull request scope: one. Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`.

## Open questions (only the user, the product owner or a maintainer can answer)

1. Which is right, two or three worker routes? The code registers two; credentials.mdx:310 and accounts.mdx:202 say three. Source: infrahub_sync/service/credential_routes.py:172, 192.
2. Which credential does a worker receive at each stage when the destination is not Infrahub, and is it stored the same way? Source: plan line 3374 (roadmap discussion of 8 December 2026 and the design for removing plan approval).
3. Can the internal files of a sync, which Infrahub Sync stores without replacing values, hold a credential value? This decides who may read the object storage. Not known. Source: plan line 3373 (durable-product-records.mdx 541-546).
4. Is a procedure to rotate the database and object store credentials planned? "This release has no tested procedure" (plan line 3372, day-2-operations.mdx). Not known.
5. The six-character limit appears only in the contributor guide and on the capabilities page. Should this customer page state it? Source: plan line 3371.
6. SYNC-82 (hiding values of any length) is planned. Does it ship before 3.0? Source: plan line 3370.
