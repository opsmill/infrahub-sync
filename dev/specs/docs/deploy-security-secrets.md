# Outline: Protect stored credentials and secrets (`docs/docs/deploy/security/secrets.mdx`)

Plan entry: plan.txt line 3341 (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93).
Branch: `docs/page-deploy-security-secrets`, from `origin/docs/v3-sidebar-sections` (PR #476, fa4d86ae5). Second pass: the page was drafted in an earlier round.

## Decision

- Kind of work: reworking an existing page (a smaller update that grows into a rework). Page type: how-to.
- Scope options. (a) The change that was asked for: correct the worker route count (2 to 3) and add the facts that the configure page dropped on the path of the worker's request, about 12 lines. (b) The fuller rework: (a) plus the audit findings below, about 25 lines changed and 15 removed. Recommendation: (b). Reason: the same facts about changing the key, the worker token and the `admin` token appear in three places on the page (lines 63-65, 79-101 and 123-127 of the base version), so a correction made once leaves two stale copies.
- Pattern: single page. Placement: Deployment > User Management and Security (docs-navigation-map.md); no sidebar or URL change.
- Length: plan line 3391 sets 80 to 120 lines. The base version has 133. The new section on the worker's request adds lines; the merge of the three change sections removes more.
- What the research changed:
  - the worker routes are three, not two (`infrahub_sync/service/credential_routes.py` 178, 198, 219);
  - a worker needs the worker token and the proof of a claim for the two routes that return values (`credential_actions.py` 458-537; `store.py` 6870-6897);
  - the plan's item 4 (path of the worker's request) is missing from the base version.

## Reader and situation

- Reader: the person who runs Infrahub Sync, preparing it for production or answering their security team about where the passwords and tokens of the systems a sync reads from and writes to are kept.
- Reader question: where does Infrahub Sync keep the passwords and tokens of our systems, who can read them, and what must I protect?
- Why-layer (sourced): in V2 the token settings of a configuration named environment variables (`deploy/maintain/v2-to-v3.mdx` line 19); in 3.0 an administrator or a Credential Manager stores the values in the Sync API and no value is in a configuration file (`integrations/credentials.mdx` line 8). A team preparing for production must show that and know which few values protect the rest: the encryption key and the worker token. Plan line 3347 and roadmap INFP-779 "Why now" (https://app.notion.com/p/422228b830258110acc4c9b44af1b9cc) give the same situation.

## Sections

| # | Heading | What the section states | Sources |
|---|---|---|---|
| 1 | Opening | What is stored, that no value is in a configuration file, that two values protect the rest, and what the reader finds here. | `credentials.mdx` 8; plan 3347 |
| 2 | Where the values are kept | Administrator or Credential Manager stores each value; the Sync API encrypts it with the key; a configuration names it; only `sync-api` holds the key; only `worker` receives a value; no role reads one. | `account_roles.py` 62-98; `docker-compose.yml` 306 |
| 3 | Keep a copy of the encryption key (anchor kept) | 32 bytes, base64; generate; keep a copy; changing it is not supported. | `settings.py` 286-300; `docker-compose.yml` 301-306 |
| 4 | If you lose the encryption key | New key; `credentials list` and `show` work; a stage fails before reading the source with the cause that names the key; set every credential again. | `credential_actions.py` 310-330, 851; `failure_cause.py` 835-839 |
| 5 | Protect the worker token (anchor kept) | One shared token; rules; account properties; three routes; claim proof; a worker holding another value fails the stage. | `settings.py` 311-360; `auth.py` 231-253; `credential_routes.py` 178-229; `failure_cause.py` 823-826 |
| 6 | Keep the worker's requests on a network you trust | Compose: plain HTTP; the worker routes answer on the published port; keep `INFRAHUB_SYNC_BIND_ADDRESS` on `127.0.0.1` or put TLS in front; Kubernetes: `worker.apiUrl` with `https://`. | `docker-compose.yml` 333-334, 373; configure.mdx 535-560; overview.mdx 120-136 |
| 7 | Protect the files that hold the values | `.env`; the Secret in `credentials.existingSecret`; never `source` `.env`; no value on a command line. | `docker-compose.yml` 1-40; infrahub-helm PR 129 `secret.yaml`, `api.yaml` |
| 8 | Change a protected value | One table: where each value lives, how to change it, what restarts. | configure.mdx 93-131, 943-1000; accounts.mdx 175-215 |
| 9 | What is hidden in logs and saved plans | Replaced values; six-character limit; the internal checkpoint is not replaced and is not served. | `execution.py` 135, 274, 383-426; `store.py` 10524-10537; durable-product-records.mdx 458-472 |
| 10 | Related pages | Annotated links. | |

## Corrections ledger

No corrections from the user yet.

## Gate summaries

Step 0 (triage). Kind of work: a rework of an existing page, reclassified from a smaller update because the audit found the same statement in three places. What is missing: the credential a worker receives when the destination is not Infrahub (open question 1). Route: Step 1, 2, 2.7, 3. One pull request, coordinated by the caller. Rules read since the start: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

Step 2 (audit). Read the whole page and the neighbours `configure.mdx`, `accounts.mdx`, `credentials.mdx`, `overview.mdx`. Findings: (1) line 59 says two worker routes, the code registers three; (2) lines 79-115 and 93 and 123-127 repeat the same three facts; (3) the configure page's passages on the plain HTTP request and the published port are missing here; (4) "Compose deployment guide" link text names a page that is now "Install overview" (`install/overview.mdx`); (5) the `admin` paragraph belongs on the configure page; (6) the situation paragraph claims "on the host that ran it", which no docs page says. Inbound anchors that stay: `#keep-a-copy-of-the-encryption-key` (configure.mdx 543), `#protect-the-worker-token` (accounts.mdx 85). Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`.

Step 2.7 (comparable docs and code). Comparable page: the plan's model page (Infrahub production deployment overview). Code checked: routes, claim proof, token rules, key rules, Compose ports and URL, redaction, roles (references in the table above). Domain lifecycle (stored credentials): create, change, delete and use are on "Store source credentials"; this page covers key, worker token, transport, files, change and loss. Gaps sourced: the claim proof, the worker-token-refused cause, the Kubernetes tab. Gaps not sourceable: question 1 and 3 below. Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

Step 3 (outline). Scope: option (b). Placement: Deployment, security; no sidebar change. Pattern: single page. Why-layer: sourced. Tutorial verdict: not applicable. Pull request scope: one, coordinated by the caller. Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `_checklist.md`. Not read: `03-patterns/overview-page-content.md` (the page is not an overview), `03-patterns/comparison-page.md` (not a comparison page), `02-workflow/step-5-sidebar.md` and `step-7-redirects.md` (no sidebar or URL change).

Step 9 (pre-PR audit). Factual pass: every claim re-checked against the code at the lines in the sections table (three worker routes at `credential_routes.py` 178, 198, 219; claim proof at `store.py` 6870-6897; token rules at `settings.py` 311-360; Compose URL and port at `docker-compose.yml` 333-334, 373; chart Secret keys at infrahub-helm PR 129 `api.yaml`, `worker.yaml`). Placement pass: no file moved; the anchors `#keep-a-copy-of-the-encryption-key` and `#protect-the-worker-token` are kept. Customer-data pass: no names, no addresses outside the docs' own examples. Voice, terminology and corrections-ledger passes: subject walk 64 sentences and 6 table rows, 5 rewritten; verb walk 17 verbs, 2 replaced (`dev/specs/docs/deploy-security-secrets.checks.md`). Thin-input check: the why-layer comes from `v2-to-v3.mdx` line 19 and `credentials.mdx` line 8. Spec drift: the outline's table now lists the three worker routes and the claim proof; both were found at Step 2.7. Rules read since the last gate: `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `_checklist.md`. Steps 10 and 11: no pull request body or push (the caller merges); lint by name: rumdl 0 issues, Vale 0 errors, word check 0 matches, docs build SUCCESS.

## Open questions (only the product owner or a maintainer can answer)

1. Which credential does a worker receive at each stage when the destination is not Infrahub (Peering Manager, #479), and is it stored the same way? Not known. Source: plan line 3397.
2. Is a procedure to rotate the database and object store credentials planned? "No tested procedure" (`configure.mdx` 80). Not known.
3. Can the internal checkpoint of a run, which Infrahub Sync stores without replacing values and never serves, hold a credential value? This decides who may read the object storage. Not known. Source: `durable-product-records.mdx` 458-472, 564-572.
4. Does hiding values of any length (SYNC-82) ship before 3.0? Not known.
5. Does an Ingress or Gateway API route of the unpublished chart expose the worker routes? The chart templates point the Ingress and the HTTPRoute at the Sync API Service on every path under the prefix (infrahub-helm PR 129, `ingress.yaml`, `httproute.yaml`); the page states it with a TODO until the chart is published.
