# docs: rewrite the Microsoft Graph adapter page

## Why

The Microsoft Graph adapter page described the adapter in the section order of the V2 page. It opened with how the adapter is packaged, kept a section on running the adapter outside the Sync service, which 3.0 does not support, and quoted two adapter messages that a registered sync configuration never reaches. After this change, the page opens with what the adapter reads, then gives its direction, its requirements with the install command, the stored credential, an example, the settings, the mapping rules, the limits and the troubleshooting, in the order of the adapter template of the documentation plan.

Pattern: one reference page with short how-to sections.

Out of scope (deferred):

- The `msgraphsync` row in the table of the fields each adapter needs, in `docs/docs/integrations/credentials.mdx` lines 90-95. It goes to the backlog with that page.
- A `package.yml` for `examples/msgraphsync_to_infrahub/`. All examples are redone later; the page carries a TODO comment.
- The link in the adapter repository's `README.md` to the old page path, which is in another repository.

## What changed

**Sidebar placement:** Integrations > Microsoft Graph adapter (unchanged; `docs/sidebars.ts` line 46).

| File | Type | Covers |
| --- | --- | --- |
| `docs/docs/integrations/msgraph.mdx` | Reference with short how-to sections | What the adapter reads, direction, requirements and install, the stored credential, an example, settings, mapping, limits, troubleshooting |

Section by section:

- **Opening and "What the adapter reads"**: rewritten. Users, groups and group membership, `GET` requests only, full reads on every sync (`infrahub-sync-adapter.json` line 30). The paragraph on when a team uses the adapter is a recommendation, marked with a TODO comment for the product owner.
- **Sync directions supported**: a table, and the registration finding `adapter-role-mismatch` (`infrahub_sync/configuration/validation.py` lines 464-473) in place of the adapter's own message.
- **Requirements**: new. The install from `opsmill/infrahub-sync-adapters` (`adapters sources create`, `adapters install --ref msgraphsync/v1.0.1 --directory adapters/msgraphsync`), the compiled libraries and the mount they need (`docs/docs/integrations/managing-adapters.mdx` lines 295-311 and 404-409), and the Entra ID application registration.
- **Store the client secret**: `tenant_id` and `client_id` in the settings, the client secret in the `token` field of the stored credential (declaration lines 21-29, `adapter.py` lines 255-291). New: registration refuses a literal `client_secret` with `inline-credential-value` (`validation.py` lines 284-306) and a block that names a credential and states `auth`, at parse time (`infrahub_sync/configuration/models.py` lines 245-262).
- **Settings**: the `auth` and `client_secret` rows are removed.
- **Direct adapter use**: removed, with every `MSGRAPH_*` variable.
- **Example mapping**: the example `config.yml`, with the destination block left out and the `IdentityServiceAccount` entry shortened.
- **Troubleshooting**: two entries added (`adapter-not-installed`, `adapter-unpack-dir-noexec`; `infrahub_sync/adapter_files/loading.py` lines 134 and 142). Removed: `ModuleNotFoundError`, which applies only to the adapter project's tests, and the "Error initializing" prefix, which was not checked against 3.0. The access token entry no longer quotes the message, because the message names environment variables that a registered sync does not read.

What stayed the same: the page path and its URL; the facts on permissions, collections, advanced queries, membership, dropped members, load order, retries and timeouts, re-checked against `adapters/msgraphsync/infrahub_sync_msgraphsync/adapter.py` at `ed49176` of `opsmill/infrahub-sync-adapters`.

## How to review

### What needs reviewer attention

- **`msgraph.mdx` lines 9-10: when a team uses the adapter.** A recommendation; no source states it.
- **`msgraph.mdx` lines 40-52: the install commands.** The tag form `msgraphsync/v1.0.1` follows the adapter repository's `README.md` line 85; no tag is published yet.
- **`msgraph.mdx` lines 66-89: the stored credential and the two registration findings.**
- **`msgraph.mdx` line 242: `AZURE_AUTHORITY_HOST`.** The `azure-identity` library reads it in a registered sync too (adapter `README.md`, "Limit: `azure-identity` reads the environment").

### Open questions for the reviewer or SME

- [ ] **Tag name** — confirm the tag of adapter version 1.0.1 in `opsmill/infrahub-sync-adapters` (TODO comment at line 44).
- [ ] **When a team uses the adapter** — confirm or replace the recommendation at lines 9-10. Airbyte and Fivetran describe their Entra ID connectors by the streams they read, without this paragraph; please supply it or confirm the page goes without it.
- [ ] **Example package** — the example needs a 3.0 `package.yml` when the examples are redone (TODO comment at line 104).
- [ ] **Other Microsoft clouds** — is a tenant in a Microsoft cloud other than the public one supported, and how is the worker set up for it (TODO comment at line 244)?
- [ ] **Large tenants** — the largest tenant a 3.0 sync has completed with, or a link to the planned "Run large syncs" page (TODO comment at line 245).

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: `pnpm run build` passed (`[SUCCESS] Generated static files in "build"`), no broken links or anchors reported.
- Lint: `uv run rumdl check docs/docs/integrations/msgraph.mdx`: no issues. Vale (`vale docs/docs/integrations/msgraph.mdx`): 0 errors, 4 `Infrahub.sentence-case` warnings, on headings that hold the proper nouns Entra ID, Microsoft Graph and HTTP. Manual word check (`simple`, `simply`, `easy`, `easily`, `just`): no matches. The repository has no `docs.lint` task with Vale; `invoke docs.lint` runs rumdl.
- Step 9 audit: factual, placement, customer data, voice failure modes, terminology, corrections ledger, overview page content, thin input.
- Subject walk: 24 items rewritten during drafting; the final walk lists 168 items, 0 rewritten. Verb walk: 8 verbs replaced during drafting; the final walk lists 122 distinct verbs, 0 replaced. Both in `dev/specs/docs/integrations-msgraph.checks.md`.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`, `03-patterns/single-page-merge.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-5-sidebar.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-7-redirects.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`, `_checklist.md`.

## Impact & rollout

- **Backward compatibility:** no URL changed. No other page links to an anchor of this page.

## Checklist

- [ ] Changelog fragment: not needed, documentation-only change.
- [ ] I have reviewed AI generated content.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
