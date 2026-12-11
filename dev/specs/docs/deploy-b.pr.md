# Why

The documentation of Infrahub Sync 3.0 has no page for checking health, reading logs, creating API tokens or protecting secrets as one task each. The content sits in compose-deployment.mdx, day-2-operations.mdx, accounts.mdx and credentials.mdx. This change adds four how-to pages under Deployment, observe and security, and leaves the old pages in place.

Pattern: four single pages. The sidebar entries, removals and redirects are done once at merge.

Out of scope (deferred):

- Removing or shortening the old sections that these pages replace (listed below), because other work runs in parallel.
- Editing `docs/sidebars.ts` and `docs/docusaurus.config.ts`.
- A Kubernetes procedure for health and service logs: no source exists (see the TODO comments).

## What changed

| File | Type | Covers |
|---|---|---|
| `docs/docs/deploy/observe/health.mdx` | How-to (web interface, HTTP API, Python client tabs) | What the health check covers, how to read each result, and how to monitor it |
| `docs/docs/deploy/observe/logs.mdx` | How-to (interface tabs, Compose and Kubernetes tabs) | The log of one sync, the logs of the services, what is hidden, how long sync logs are kept |
| `docs/docs/deploy/security/api-tokens.mdx` | How-to (web interface and CLI tabs) | Create, use, view and delete tokens, and delete another account's token |
| `docs/docs/deploy/security/secrets.mdx` | How-to | Where values are kept, the encryption key, the worker token, the files, what is hidden |

Sidebar entry each page needs (section, position):

- `health.mdx`: Deployment, Run and observe, first, before "Read logs".
- `logs.mdx`: Deployment, Run and observe, after "Check health".
- `api-tokens.mdx`: Deployment, User management and security, after "Manage accounts".
- `secrets.mdx`: Deployment, User management and security, after "Create API tokens".

Old content each page replaces (for removal and redirects):

- Health: `deploy/observe/day-2-operations.mdx` lines 11-44 and `deploy/install/compose-deployment.mdx` lines 1368-1464. Three further pages that the plan counts are not known.
- Logs: `deploy/install/compose-deployment.mdx` lines 1465-1524; the sentence at `automated-syncs/orchestration.mdx` line 638 ("Forward the worker's logs to your logging system.").
- API tokens: `deploy/security/accounts.mdx` lines 359-420.
- Secrets: `integrations/credentials.mdx` lines 286-365 and `deploy/observe/day-2-operations.mdx` lines 135-172 are kept; the new page links to them.

## How to review

### What needs reviewer attention

- **`health.mdx` lines 8-14:** the situation paragraph is reasoned from the shaping brief, not quoted.
- **`logs.mdx` lines 15-19:** the situation paragraph is reasoned from the Comprehensive Discovery Brief.
- **`api-tokens.mdx` lines 10-17:** the situation paragraph is reasoned from the roadmap, INFP-779.
- **`secrets.mdx` lines 8-14:** the situation paragraph is reasoned from the roadmap and the capabilities page.
- The new pages differ from the plan in two places: an Account Manager can delete another account's tokens, and a new account needs no role to plan and apply (accounts.mdx:384-409).

### Open questions for the reviewer or SME

TODO comments (17 in the four pages), each a question that only the product owner or a maintainer can answer:

- [ ] **health.mdx**: confirm the situation paragraph; whether to name the `adapters` check (`infrahub_sync/service/health.py:7-11`); the Kubernetes health check; notifications on failed syncs (INFP-777).
- [ ] **logs.mdx**: confirm the situation paragraph; the Kubernetes service-log procedure; Kubernetes flow-run retention; hiding values of any length (SYNC-82).
- [ ] **api-tokens.mdx**: confirm the situation paragraph; token scope; role names after PR 463 reaches the V3 branch.
- [ ] **secrets.mdx**: confirm the situation paragraph; the credential a worker receives for a destination other than Infrahub; two or three worker routes (code registers two: `credential_routes.py:172` and `:192`; `credentials.mdx:310` and `accounts.mdx:202` say three); the files paragraph for Kubernetes; the six-character limit; rotation of database and object storage credentials.

## How to test

```bash
cd docs && pnpm run build
```

Verification:

- Build: passed (`pnpm run build`, SUCCESS line, no broken links). The pages are not in the sidebar yet, so the build checks their links but not their navigation.
- Lint: `rumdl check` 0 issues on the four pages; Vale 0 errors after one fix (a lowercase product name in a comment); grep for simple, easy and just: 0 matches.
- Step 9 audit: factual, placement, customer data, voice failure modes, terminology, corrections ledger, overview content and thin input were each run by reading the final text against the sources. Result: lengths of `logs.mdx` (135 lines) and `api-tokens.mdx` (120 lines) exceed the plan's 110 and 90 because of the tabs; a decision for the reviewer.
- Subject and verb walks: health 31 subjects and 8 verbs (2 replaced); logs 29 and 7 (1); API tokens 33 and 6 (0); secrets 39 and 7 (3). Files: `dev/specs/docs/deploy-observe-health.checks.md`, `deploy-observe-logs.checks.md`, `deploy-security-api-tokens.checks.md`, `deploy-security-secrets.checks.md`.
- Rules read: gate-discipline, step-0-triage, step-0.5-detect-repo, step-1-preflight, step-2-audit, step-2.7-content-audit, domain-lifecycles, no-customer-pii, corrections-ledger, step-3-outline, docs-navigation-map, product-terminology, overview-page-content, step-4-create-files, voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, step-6-build-verify, step-8-cross-reference, step-9-pre-pr-audit, step-10-pr-description, step-11-lint-commit-push, audit-rigor, spec-drift. Not read: step-5-sidebar and step-7-redirects (the sidebar and redirects are done at merge).

## Impact & rollout

- **Backward compatibility:** no URLs changed; the old pages stay.

## Checklist

Left as the repository template has it. Changelog: not needed, documentation-only change.
