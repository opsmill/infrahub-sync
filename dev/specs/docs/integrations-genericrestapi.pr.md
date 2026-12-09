Title: docs: rewrite the Generic REST API adapter page

# Why

Before this change, the Generic REST API adapter page described running the adapter outside the
service with environment variables, said nothing about installing the adapter from Git beyond a link
to a development branch, stated one limit (pagination), and linked only V2 example files that
registration refuses. After it, a reader can check whether their API fits the adapter, install the
adapter, create the right stored credential, start from a 3.0 configuration package that validates,
and look up each registration finding and plan failure the adapter produces.

Pattern: single page (reference with short how-to sections), on the adapter template of the
documentation plan.

Out of scope (deferred):

- The settings and mappings for PeeringDB, LibreNMS, Observium and Device42: they move to the planned
  page `integrations/rest-api-examples.mdx`. The four current pages stay unchanged in this pull request.
- The step-by-step path from checking an API to a first applied plan: the planned guide
  `guides/rest-api-without-adapter.mdx`.
- Other pages that describe the Peering Manager and Webex dependency differently from
  `opsmill/infrahub-sync-adapters` `main`: `integrations/git-runtime.md` lines 118-126 and
  `integrations/authoring-adapters.mdx` lines 212-214. Each needs its own owner's review.
- `integrations/overview.mdx` lines 48-58 recommend this adapter for systems whose APIs may split
  records into pages; with no query parameters, such systems are read only in part. Left for the
  "Choose an adapter" rewrite.
- What `infrahub-sync` V2-to-V3 conversion does with a V2 `params` setting is not documented.

## What changed

**Sidebar placement:** Integrations > Generic REST API adapter (unchanged entry, `docs/sidebars.ts` line 41).

| File | Type | Covers |
| --- | --- | --- |
| `docs/docs/integrations/genericrestapi.mdx` | Reference with how-to sections | What the adapter reads and when it fits, direction, install, credential fields, example configuration, settings, example mapping, limits, troubleshooting |
| `examples/genericrestapi_to_infrahub/package.yml` | Example | A 3.0 configuration package that reads the PeeringDB `net` resource and maps networks with an AS number up to 1000 to `InfraAutonomousSystem` |
| `examples/genericrestapi_to_infrahub/config.yml` | Example | The same configuration block, as the repository's example convention requires (`tests/cli/test_parity_and_closure.py` line 489-490) |
| `examples/genericrestapi_to_infrahub/schema.yml` | Example | The one-node Infrahub schema the package writes to |
| `tests/data/declaration_parity/findings.json` | Test data | One new entry, `example/genericrestapi_to_infrahub`, with no finding; the parity test reads every `examples/*/package.yml` |

Page sections, by source:

- **What the adapter reads, and when to use it**: one `GET` request to `<url>/<api_endpoint>/<mapping>`
  per mapping entry, records from that one response (`adapter.py` 101-113 in
  `opsmill/infrahub-sync-adapters` `adapters/genericrestapi/` at `ed49176`; `infrahub_sync/adapters/rest_api_client.py` 62, 105-106).
- **Direction**: `"roles": ["source"]` (declaration lines 4-6); `adapter-role-mismatch` (`infrahub_sync/configuration/validation.py` 65).
- **Install the adapter** (anchor `#requirements` kept): the image includes only the Infrahub adapter
  (`infrahub_sync/adapter_files/declaration.py` 40-48); the maintained-adapter list is empty
  (`infrahub_sync/maintained_adapters.json`); `missing-adapter` and `adapter-not-installed`
  (`validation.py` 72; `infrahub_sync/adapter_files/loading.py` 134, 757).
- **The fields of the stored credential**: declaration `credential_fields`; headers from
  `rest_api_client.py` 32-47; `credential-not-used`, `credential-method-unknown`, `inline-credential-value`
  (`validation.py` 67, 284-307; `infrahub_sync/configuration/credential_admission.py` 38).
- **Settings** (anchor `#configuration-parameters` kept): defaults from `adapter.py` 63-74;
  `undeclared-setting`, `endpoint-not-absolute`, `endpoint-not-relative` (`validation.py` 55-76, 310-347);
  `unsafe-rest-request-endpoint` (`declaration.py` 94-119); response key logic (`adapter.py` 136-153).
- **Example mapping**: field, `static`, `reference` and identity behavior (`adapter.py` 155-204;
  `infrahub_sync/adapters/utils.py` 65-96).
- **Limits**: each from the code, listed under "What needs reviewer attention".
- **Troubleshooting**: findings above; run messages from `adapter.py` 106-113 and `rest_api_client.py` 87-103.

Removed from the page: "Direct adapter use" (the `GENERICRESTAPI_*` environment variables), "For
adapter developers" (a link to a development branch), the credential commands (they are on
"Manage stored credentials"), and "source only" wording.

What stayed the same:

- The page path and both anchors that other pages link to (`#requirements`, four links;
  `#configuration-parameters`, one link from `peering-manager.mdx`).

## How to review

### What needs reviewer attention

- **`genericrestapi.mdx` opening, lines 5-10**: the situation (a system with a REST API and no
  adapter, such as an in-house inventory service) is reasoned from the documentation plan, not from a
  product source. A `TODO` comment asks the product owner to confirm it.
- **`genericrestapi.mdx` "Limits"**: new. Each item from the code: no next-page link (`adapter.py`
  101-113); no query parameters (`params` is read at `adapter.py` 45 but absent from
  `allowed_settings`, refused with `undeclared-setting`, checked by validating a variant of the
  example); a top-level JSON array fails the read (checked by calling `list_records` with a client
  returning `[{"id": 1}]`); one top-level key (`adapter.py` 139-146); an identifier on every record
  (`utils.py` 83-96, `adapter.py` 163, and `infrahub_sync/__init__.py` 887-888 turn the error into
  a failed plan); no list attribute from a plain field (`adapter.py` 180-182); no Bearer, OAuth or
  session (`rest_api_client.py` 32-50); a missing peer (`infrahub_sync/adapters/references.py` 9-18;
  tests `test_missing_optional_scalar_peer_is_a_placeholder_and_a_load_report_entry` and
  `test_missing_required_scalar_peer_raises_peer_not_found`). The first-page-only read and the array
  case are stated as the current behavior of version 1.0.1.
- **`genericrestapi.mdx` "Install the adapter"**: the command uses the tag `genericrestapi/v1.0.1`,
  which is not published; a `TODO(release)` comment marks it. `<source>` replaces the adapter source
  name because a start of the Sync API records the repository as `opsmill`
  (`managing-adapters.mdx` line 87) and the web interface's "Add the OpsMill repository" records it
  as `opsmill-infrahub-sync-adapters` (`frontend/src/features/adapters/AdaptersPage.test.tsx` lines 56, 466).
- **`examples/genericrestapi_to_infrahub/`**: new. PeeringDB was chosen because its public API
  returns every network in one JSON object under `data`, each record with an `id`, and accepts the
  `api-key` header the adapter sends (`rest_api_client.py` 38-39). The filter keeps the 249 networks
  with an AS number up to 1000 (counted from the API response on 2026-12-09).

### Open questions for the reviewer or SME

- [ ] **The opening situation**: confirm or replace the reasoned situation in the opening (the
  `TODO` at line 10).
- [ ] **Tag name**: confirm the tag of `genericrestapi` 1.0.1 in `opsmill/infrahub-sync-adapters`
  once the release workflow publishes it (`TODO(release)` in "Install the adapter").
- [ ] **Messages printed by a failed plan**: the troubleshooting table quotes the adapter's own
  messages (`API request failed: 401`, `Response content is not valid JSON`, `No suitable identifier
  key found in object`). Whether `plan` and `runs show` print those messages or only the error class
  was not checked on a running deployment (`TODO` after the table).
- [ ] **`params`**: the code reads a `params` setting that the declaration refuses. Either the
  declaration allows it in a later version, or the page keeps stating it as a limit.
- [ ] **Length**: the page is 290 lines, against 80-150 in the documentation plan. About 90 lines
  are code blocks (the example configuration, the example mapping and its response, the install and
  `curl` commands). Say whether to shorten the example configuration to a link.
- [ ] **Changelog**: this pull request adds an example and docs only. Apply `ci/skip-changelog`, or
  ask for a fragment for the new example.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: `pnpm run build` in `docs/` passed (`[SUCCESS] Generated static files`), no broken link or anchor reported.
- Lint: `uv run rumdl check docs/docs/integrations/genericrestapi.mdx`: no issues. `vale docs/docs/integrations/genericrestapi.mdx`: 0 errors, 0 warnings, 0 suggestions. Manual word check (`simple`, `simply`, `easy`, `easily`, `just`) over the page and the example files: no match. `yamllint examples/genericrestapi_to_infrahub/`: exit 0.
- Example package: validated with `collect_findings` and `validate_for_adapter` from `infrahub_sync/configuration/validation.py`, using the declaration of `adapters/genericrestapi` at `ed49176` read the way an install reads it (`infrahub_sync/adapter_files/source_archive.py` `_source_declaration`) and the packaged Infrahub declaration: no finding, `valid: True`. Nine variants (a `params` setting, an inline token, a full-URL mapping, a mapping with a query string, `none` with a credential, `bearer`, a relative `url`, an absolute `api_endpoint`, `genericrestapi` as destination) returned the finding codes the page names.
- Live read: the adapter code read `https://www.peeringdb.com/api/net` once without a key; a later anonymous request was refused with HTTP 429, which the package comment covers by naming a stored API key.
- Tests: `tests/cli/test_parity_and_closure.py`, `tests/configuration/test_declaration_parity.py`, `tests/test_generated_examples.py`, `tests/test_no_pinned_candidate_version.py`, `tests/test_nightly_v2_gate.py`: 483 passed.
- Step 9 audit: factual, placement, customer data, voice failure modes, terminology, corrections ledger, overview page content and thin input passes, recorded in the outline under "Gate summaries".
- Subject walk: 75 sentences and table rows listed, 7 rewritten. Verb walk: 41 verbs listed, 5 replaced. Both in `dev/specs/docs/integrations-genericrestapi.checks.md`.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`, `03-patterns/single-page-merge.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-5-sidebar.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-7-redirects.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`, `_checklist.md`.

## Impact & rollout

- **Backward compatibility:** no URL changed, and both anchors that other pages link to are kept.
  Step 5 (sidebar) and Step 7 (redirects) did not apply: the page path is unchanged, and this
  repository has no redirects mechanism.

## Checklist

- [ ] I have reviewed AI generated content
- [ ] Changelog: not needed for the docs; see the open question about the new example

🤖 Generated with [Claude Code](https://claude.com/claude-code)
