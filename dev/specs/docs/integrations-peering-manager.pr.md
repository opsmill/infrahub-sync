Title: docs: rewrite the Peering Manager adapter page

# Why

A reader who connects Peering Manager could not find out from the current page what the adapter reads, which token it needs, which defaults differ from the Generic REST API adapter, or why a sync returns fewer records than Peering Manager holds. The page started with the configuration and documented environment variables that a registered sync does not read. After this change, the page says what the adapter reads, lists what to prepare, gives the stored credential fields, a 3.0 sync configuration, the settings with their Peering Manager defaults, an example mapping with Peering Manager field names, the limits, and troubleshooting by finding code.

Pattern: single page, on the adapter-page template of the Infrahub Sync 3.0 documentation plan.

Out of scope (deferred):

- The destination role. Writing to Peering Manager is being built separately; the page has a `TODO(spec 036)` comment where that section goes.
- `docs/docs/integrations/git-runtime.md` lines 118–125 and the "Choose an adapter" table row (`overview.mdx` line 23) belong to other pages.
- A 3.0 `package.yml` for `examples/peering-manager_to_infrahub/`. Adding one changes the example baseline that `tests/configuration/test_declaration_parity.py` compares against, and the examples are being redone later.
- `docs/docs/media/peering-manager-api.png` is no longer used by any page. It is kept, so the reviewer can choose whether to delete it.

## What changed

**Sidebar placement:** Integrations > Peering Manager adapter (unchanged, `docs/sidebars.ts` line 50).

| File | Type | Covers |
| --- | --- | --- |
| `docs/docs/integrations/peering-manager.mdx` | Reference, with short how-to sections | What the adapter reads, direction, what to prepare, the stored credential, an example sync configuration, settings, an example mapping, limits, troubleshooting |

- **Opening**: rewritten. What the adapter reads and how it resolves related objects, in place of the vendor description.
- **Direction**: rewritten. Source role of version 1.1.0, from the adapter declaration; the finding name `adapter-role-mismatch` in place of "the capability error".
- **Before you start**: new. Adapter install from `opsmill/infrahub-sync-adapters` with a tag, a token without write access, network access and a private certificate authority, and the example schema.
- **Stored credential**: new table of `auth_method` values, headers and credential fields.
- **Settings**: rewritten as a table with the Peering Manager defaults. Corrects the statement that the adapter takes the Generic REST API adapter's settings unchanged: `api_endpoint` defaults to `/api` and `response_key_pattern` to `results`.
- **Limits** and **Troubleshooting**: new.
- **Removed**: the environment variables for running the adapter outside a registered sync, the schema download script (the schema files are linked), the paragraph about shared REST code, and the screenshot of the Peering Manager API.

No URL changed.

## How to review

### What needs reviewer attention

- **`peering-manager.mdx` "Limits"**: a sync reads only the first page of each Peering Manager list endpoint. Sources: `adapters/genericrestapi/infrahub_sync_genericrestapi/adapter.py` lines 101–113 at `opsmill/infrahub-sync-adapters@ed49176` (one request, no paging); `adapters/peeringmanager/infrahub-sync-adapter.json` lines 9–19 at `ed49176` (`params` not allowed); `infrahub_sync/adapter_files/declaration.py` lines 85–119 (no query string in a mapping); the [Peering Manager REST API documentation](https://docs.peering-manager.net/integrations/rest-api/) (`PAGINATE_COUNT`, 50 by default). Whether this behavior is intended is tracked separately.
- **"Settings" defaults**: `adapters/peeringmanager/infrahub_sync_peeringmanager/adapter.py` lines 22–35 at `ed49176`; `timeout` and `verify_ssl` from the Generic REST API adapter, lines 73–74.
- **"Stored credential" table**: `infrahub-sync-adapter.json` lines 25–49 at `ed49176`; `infrahub_sync/adapters/rest_api_client.py` lines 32–50.
- **Install command**: `opsmill/infrahub-sync-adapters` declares version 1.1.0 of this adapter at `ed49176`, and the command uses `v1.1.0`. The tag is not published.

### Open questions for the reviewer or SME

- [ ] **Tag name**: confirm the tag of version 1.1.0 of the Peering Manager adapter in `opsmill/infrahub-sync-adapters` (page comment `TODO(release)`).
- [ ] **Install at this Sync commit**: at `ed49176`, the adapter's lock takes `genericrestapi` from `../genericrestapi`. `infrahub_sync/adapter_files/lock.py` lines 61–70 refuse a `directory` source with `adapter-source-local-path`. Please confirm that the Sync release accepts this lock, or the install command on the page fails.
- [ ] **Reader situation**: the sentence that says when to choose the adapter is reasoned from the V2 page and the example mapping, not from a brief. Please confirm or correct it (page comment).
- [ ] **Other authentication methods**: the Peering Manager API documentation describes only `Authorization: Token`. Please say whether Peering Manager accepts `x-auth-token`, `api-key`, `key` and `basic` (page comment).
- [ ] **Load report**: please name where a reader views the load report entries for records whose references were not read (`infrahub_sync/adapters/references.py` lines 1–19; page comment).
- [ ] **3.0 example**: `examples/peering-manager_to_infrahub/config.yml` is a V2 file. Please confirm it is replaced by a 3.0 example before the release.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: `pnpm run build` reports `[SUCCESS] Generated static files in "build"`, with no broken link or anchor (`onBrokenLinks: 'throw'`).
- Lint: `uv run rumdl check docs/docs/integrations/peering-manager.mdx`: no issues. `vale docs/docs/integrations/peering-manager.mdx`: 0 errors, 0 warnings (one sentence-case warning on a heading was fixed). Manual word check for `simple`, `simply`, `easy`, `easily`, `just`: no match.
- Step 9 audit: factual, placement, customer data, voice failure modes, terminology, corrections ledger, overview page content and thin input passes; findings in the outline file.
- Subject walk: 74 sentences listed, 4 rewritten. Verb walk: 36 verbs listed, 1 replaced. Both in `dev/specs/docs/integrations-peering-manager.checks.md`.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`, `03-patterns/single-page-merge.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.

## Impact & rollout

- **Backward compatibility:** no URL changed. No page linked to an anchor of this page.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
